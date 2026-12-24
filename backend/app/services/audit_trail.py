"""Audit trail: one permanent record per action, with old -> new values and a reason.

How it fits together
- Services name an action with log_event(). append_history() and
  append_software_history() call it for every timeline entry, so every existing
  lifecycle action is covered without each one being changed.
- A session hook captures field changes on tracked records automatically
  (before_flush), so an edit cannot skip the trail by forgetting to log it.
- When the transaction commits, the actions and field changes that concern the
  same asset (or the same vendor, employee, software product, ...) become one
  audit_log row, added in that same transaction: both are saved or neither is.
- The actor always comes from the sign-in token (app.core.actor), never from a
  request body. Work outside a request is recorded as System.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.core.actor import current_actor_email, current_source
from app.models.audit_log import AuditLog

_STATE_KEY = "audit_trail_state"
_REASON_KEY = "audit_trail_reason"

# Never copied into the trail: timestamps the row already has, file bytes and secrets.
_SKIP_FIELDS = frozenset(
    {
        "created_at",
        "updated_at",
        "file_data",
        "thumbnail_data",
        "hashed_password",
        "token_version",
        "raw_text",
        "stored_filename",
    }
)

Scope = tuple[str, int | None]

# Scopes whose rows belong to an asset (its History tab). A scope of its own keeps an action in a
# row of its own instead of merging it into the action that happened in the same transaction.
ASSET_SCOPES = frozenset({"asset", "asset_override"})


@dataclass(frozen=True)
class TrackSpec:
    entity_type: str
    scope: Callable[[Any], Scope]
    skip: frozenset[str] = frozenset()


_TRACKED: dict[type, TrackSpec] = {}


def track(
    model: type,
    entity_type: str,
    scope: Callable[[Any], Scope] | None = None,
    skip: Iterable[str] = (),
) -> None:
    """Capture field changes on this model automatically.

    scope says which record the change belongs to, so all changes made by one
    action on one asset land in a single audit row. The default is the record itself.
    """
    _TRACKED[model] = TrackSpec(
        entity_type=entity_type,
        scope=scope or (lambda obj, _t=entity_type: (_t, obj.id)),
        skip=frozenset(skip),
    )


def asset_scope(obj: Any) -> Scope:
    return ("asset", getattr(obj, "asset_id", None))


def _spec_for(obj: Any) -> TrackSpec | None:
    for cls in type(obj).__mro__:
        spec = _TRACKED.get(cls)
        if spec is not None:
            return spec
    return None


@dataclass
class _Action:
    scope: Scope
    entity_type: str
    entity_id: int | None
    action: str
    summary: str | None = None
    reason: str | None = None
    details: dict | None = None
    file_ids: list | None = None
    reference_no: str | None = None
    performed_by: str | None = None
    obj: Any = None
    # Where the action came from when it happened (the commit may run later).
    source: str | None = None
    # Field changes a service already knows (a model the hook does not track, or a bulk delete).
    field_changes: list | None = None
    # The person who started the work, snapshotted for a background job. A signed-in
    # request still wins: these are used only when no token identifies the actor.
    actor_user_id: int | None = None
    actor_email: str | None = None


@dataclass
class _State:
    actions: list[_Action] = field(default_factory=list)
    created: list[Any] = field(default_factory=list)
    created_ids: set[int] = field(default_factory=set)
    # id(obj) -> (obj, {field: (old, new)})
    updated: dict[int, tuple[Any, dict[str, tuple[Any, Any]]]] = field(default_factory=dict)
    deleted: list[tuple[TrackSpec, Scope, int | None, dict[str, Any]]] = field(default_factory=list)

    def empty(self) -> bool:
        return not (self.actions or self.created or self.updated or self.deleted)


def _state(session: Session) -> _State:
    state = session.info.get(_STATE_KEY)
    if state is None:
        state = _State()
        session.info[_STATE_KEY] = state
    return state


def jsonable(value: Any) -> Any:
    """A value the audit row can store as JSON and an auditor can read."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return format(value.normalize(), "f") if value == value.to_integral() else str(value)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return None
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [jsonable(v) for v in value]
    return str(value)


# A secret is a whole key, or a piece of one (smtp_password, api_key). Ordinary words that merely
# contain those letters, such as "bypass", are left alone.
_SECRET_KEY = re.compile(
    r"(^|_)(pass(?:word|wd)?|pwd|secret|token|api[_-]?key|authorization)($|_)",
    re.IGNORECASE,
)
REDACTED = "[hidden]"


def _secret_key(key: object) -> bool:
    return _SECRET_KEY.search(str(key)) is not None


def redact_sensitive(value: Any) -> Any:
    """A copy of an audit value with secret keys replaced. The stored row is not changed."""
    if isinstance(value, dict):
        return {key: REDACTED if _secret_key(key) else redact_sensitive(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    return value


def redact_changes(changes: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for change in changes or []:
        copied = dict(change)
        if _secret_key(copied.get("field")):
            if copied.get("old") not in (None, ""):
                copied["old"] = REDACTED
            if copied.get("new") not in (None, ""):
                copied["new"] = REDACTED
        else:
            copied["old"] = redact_sensitive(copied.get("old"))
            copied["new"] = redact_sensitive(copied.get("new"))
        out.append(copied)
    return out


def _column_keys(obj: Any, spec: TrackSpec) -> list[str]:
    return [
        attr.key
        for attr in inspect(obj).mapper.column_attrs
        if attr.key not in _SKIP_FIELDS and attr.key not in spec.skip
    ]


def _snapshot(obj: Any, spec: TrackSpec) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in _column_keys(obj, spec):
        try:
            value = getattr(obj, key)
        except Exception:  # noqa: BLE001 - a value that cannot be loaded is left out
            continue
        if value is not None and key != "id":
            out[key] = jsonable(value)
    return out


def _diff(obj: Any, spec: TrackSpec) -> dict[str, tuple[Any, Any]]:
    insp = inspect(obj)
    out: dict[str, tuple[Any, Any]] = {}
    for key in _column_keys(obj, spec):
        history = insp.attrs[key].history
        if not history.has_changes():
            continue
        old = history.deleted[0] if history.deleted else None
        new = history.added[0] if history.added else None
        if old == new:
            continue
        out[key] = (old, new)
    return out


def _before_flush(session: Session, _flush_context, _instances) -> None:
    if not _TRACKED:
        return
    state: _State | None = session.info.get(_STATE_KEY)
    for obj in session.new:
        spec = _spec_for(obj)
        if spec is None:
            continue
        state = state or _state(session)
        if id(obj) not in state.created_ids:
            state.created_ids.add(id(obj))
            state.created.append(obj)
    for obj in session.dirty:
        spec = _spec_for(obj)
        if spec is None:
            continue
        state = state or _state(session)
        if id(obj) in state.created_ids:
            continue  # its final values are recorded as a creation
        diff = _diff(obj, spec)
        if not diff:
            continue
        _obj, existing = state.updated.get(id(obj), (obj, {}))
        for key, (old, new) in diff.items():
            if key in existing:
                existing[key] = (existing[key][0], new)  # keep the value before the first change
            else:
                existing[key] = (old, new)
        state.updated[id(obj)] = (obj, existing)
    for obj in session.deleted:
        spec = _spec_for(obj)
        if spec is None:
            continue
        state = state or _state(session)
        if id(obj) in state.created_ids:
            state.created_ids.discard(id(obj))
            state.created = [o for o in state.created if o is not obj]
            continue
        state.updated.pop(id(obj), None)
        state.deleted.append((spec, spec.scope(obj), getattr(obj, "id", None), _snapshot(obj, spec)))


@dataclass
class _Group:
    scope: Scope
    actions: list[_Action] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    ops: list[tuple[str, str, int | None]] = field(default_factory=list)


def _actor(session: Session) -> tuple[int | None, str | None, str | None]:
    email = current_actor_email()
    if not email:
        return None, None, None
    from app.models.user import User

    user = session.query(User).filter(User.email == email).first()
    if user is None:
        return None, None, email
    return user.id, user.full_name, email


def _auto_summary(group: _Group) -> str:
    parts: list[str] = []
    for op, entity_type, entity_id in group.ops:
        label = entity_type.replace("_", " ")
        fields = [
            c["field"].replace("_", " ")
            for c in group.changes
            if c["entity"] == entity_type and c.get("id") == entity_id and op == "UPDATED"
        ]
        if op == "UPDATED" and fields:
            parts.append(f"Updated {label}: " + ", ".join(dict.fromkeys(fields)))
        else:
            parts.append(f"{op.capitalize()} {label}")
    return " · ".join(dict.fromkeys(parts))


def _build_rows(session: Session, state: _State, reason: str | None) -> list[AuditLog]:
    groups: dict[Scope, _Group] = {}

    def group(scope: Scope) -> _Group:
        if scope not in groups:
            groups[scope] = _Group(scope=scope)
        return groups[scope]

    for action in state.actions:
        if action.obj is not None:
            if action.entity_id is None:
                action.entity_id = getattr(action.obj, "id", None)
            if action.scope[1] is None:
                action.scope = (action.scope[0], action.entity_id)
        g = group(action.scope)
        g.actions.append(action)
        for change in action.field_changes or []:
            g.changes.append(jsonable(change))

    for obj in state.created:
        spec = _spec_for(obj)
        if spec is None:
            continue
        entity_id = getattr(obj, "id", None)
        g = group(spec.scope(obj))
        g.ops.append(("CREATED", spec.entity_type, entity_id))
        for key, value in _snapshot(obj, spec).items():
            g.changes.append(
                {"entity": spec.entity_type, "id": entity_id, "field": key, "old": None, "new": value}
            )

    for obj, diff in state.updated.values():
        spec = _spec_for(obj)
        if spec is None:
            continue
        entity_id = getattr(obj, "id", None)
        g = group(spec.scope(obj))
        g.ops.append(("UPDATED", spec.entity_type, entity_id))
        for key, (old, new) in diff.items():
            g.changes.append(
                {
                    "entity": spec.entity_type,
                    "id": entity_id,
                    "field": key,
                    "old": jsonable(old),
                    "new": jsonable(new),
                }
            )

    for spec, scope, entity_id, snapshot in state.deleted:
        g = group(scope)
        g.ops.append(("DELETED", spec.entity_type, entity_id))
        for key, value in snapshot.items():
            g.changes.append(
                {"entity": spec.entity_type, "id": entity_id, "field": key, "old": value, "new": None}
            )

    if not groups:
        return []

    token_id, token_name, token_email = _actor(session)
    commit_source = current_source() or ("web" if token_email else "system")
    rows: list[AuditLog] = []
    for scope, g in groups.items():
        if not g.actions and not g.changes:
            continue
        primary = g.actions[0] if g.actions else None
        if primary is not None:
            action_name = primary.action
            entity_type, entity_id = primary.entity_type, primary.entity_id
            summary = " · ".join(dict.fromkeys(a.summary for a in g.actions if a.summary)) or None
        else:
            op, entity_type, entity_id = g.ops[0]
            action_name = f"{entity_type.upper()}_{op}"
            summary = _auto_summary(g)
        details: dict[str, Any] = {}
        for a in g.actions:
            if a.details:
                details.update(jsonable(a.details))
        if len(g.actions) > 1:
            details["actions"] = [a.action for a in g.actions]
        file_ids: list[int] = []
        for a in g.actions:
            for fid in a.file_ids or []:
                if fid not in file_ids:
                    file_ids.append(fid)
        row_reason = next((a.reason for a in g.actions if a.reason), None) or reason
        performed_by = next((a.performed_by for a in g.actions if a.performed_by), None)
        source = next((a.source for a in g.actions if a.source), None) or commit_source
        # The signed-in account always identifies a web request. A background job can
        # name the person who queued the work; that name is the one saved at the time.
        if token_email:
            actor_id, actor_name, actor_email = token_id, token_name or performed_by, token_email
        else:
            explicit = next((a for a in g.actions if a.actor_user_id is not None or a.actor_email), None)
            if explicit is not None:
                actor_id = explicit.actor_user_id
                actor_email = explicit.actor_email
                actor_name = performed_by or explicit.actor_email or "System"
            else:
                actor_id, actor_email = None, None
                actor_name = performed_by or "System"
        rows.append(
            AuditLog(
                entity_type=entity_type,
                entity_id=entity_id,
                asset_id=scope[1] if scope[0] in ASSET_SCOPES else None,
                action=action_name[:60],
                summary=summary,
                changes=g.changes or None,
                reason=row_reason,
                details=details or None,
                actor_user_id=actor_id,
                actor_name=actor_name,
                actor_email=actor_email,
                source=source,
                reference_no=next((a.reference_no for a in g.actions if a.reference_no), None),
                file_ids=file_ids or None,
            )
        )
    return rows


def _before_commit(session: Session) -> None:
    if session.new or session.dirty or session.deleted:
        session.flush()
    state: _State | None = session.info.pop(_STATE_KEY, None)
    reason = session.info.pop(_REASON_KEY, None)
    if state is None or state.empty():
        return
    with session.no_autoflush:
        rows = _build_rows(session, state, reason)
    session.add_all(rows)


def _after_rollback(session: Session) -> None:
    session.info.pop(_STATE_KEY, None)
    session.info.pop(_REASON_KEY, None)


def log_event(
    db: Session,
    action: str,
    *,
    entity_type: str,
    entity_id: int | None = None,
    asset_id: int | None = None,
    scope: Scope | None = None,
    summary: str | None = None,
    reason: str | None = None,
    details: dict[str, Any] | None = None,
    file_ids: list[int] | None = None,
    reference_no: str | None = None,
    performed_by: str | None = None,
    obj: Any = None,
    field_changes: list[dict[str, Any]] | None = None,
    actor_user_id: int | None = None,
    actor_email: str | None = None,
) -> None:
    """Name the action this transaction performs. Written when the transaction commits.

    asset_id ties the record to an asset's History tab. obj lets a record that has
    no id yet (not flushed) be named; its id is read at commit.
    """
    if scope is None:
        scope = ("asset", asset_id) if asset_id is not None else (entity_type, entity_id)
    _state(db).actions.append(
        _Action(
            scope=scope,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            summary=summary,
            reason=(reason or "").strip() or None,
            details=details,
            file_ids=list(file_ids) if file_ids else None,
            reference_no=reference_no,
            performed_by=performed_by,
            obj=obj,
            source=current_source(),
            field_changes=list(field_changes) if field_changes else None,
            actor_user_id=actor_user_id,
            actor_email=actor_email,
        )
    )


def set_reason(db: Session, reason: str | None) -> None:
    """The person's reason for this transaction's changes (sensitive edits, deletes)."""
    cleaned = (reason or "").strip()
    if cleaned:
        db.info[_REASON_KEY] = cleaned


_installed = False


def install() -> None:
    """Attach the session hooks and register which records are tracked. Safe to call twice."""
    global _installed
    if _installed:
        return
    _installed = True
    event.listen(Session, "before_flush", _before_flush)
    event.listen(Session, "before_commit", _before_commit)
    event.listen(Session, "after_rollback", _after_rollback)
    _register_core_models()


def _software_scope_from_subscription(obj: Any) -> Scope:
    return ("software", getattr(obj, "product_id", None))


def _software_scope_from_allocation(obj: Any) -> Scope:
    subscription = getattr(obj, "subscription", None)
    return ("software", getattr(subscription, "product_id", None))


def _register_core_models() -> None:
    from app.models.asset import (
        Asset,
        AssetAssignment,
        AssetAttachment,
        AssetRepair,
        AssetReturn,
        AssetSpecification,
        AssetType,
        AssignmentMember,
    )
    from app.models.employee import Employee
    from app.models.files import AppSetting, AssetInspection
    from app.models.software import SoftwareAllocation, SoftwareProduct, SoftwareSubscription
    from app.models.vendor import Vendor

    track(Asset, "asset", scope=lambda obj: ("asset", obj.id))
    track(AssetSpecification, "specification", scope=asset_scope)
    track(AssetAssignment, "assignment", scope=asset_scope)
    track(
        AssignmentMember,
        "assignment_member",
        scope=lambda obj: ("asset", getattr(getattr(obj, "assignment", None), "asset_id", None)),
    )
    track(AssetReturn, "return", scope=asset_scope)
    track(AssetRepair, "repair", scope=asset_scope)
    track(AssetAttachment, "attachment", scope=asset_scope)
    track(AssetType, "asset_type")
    track(AssetInspection, "inspection", scope=asset_scope)
    track(AppSetting, "setting", scope=lambda obj: ("setting", None))
    from app.models.integration import AssetTicket

    track(
        AssetTicket,
        "ticket",
        scope=lambda obj: ("asset", obj.asset_id) if obj.asset_id else ("ticket", obj.id),
    )
    track(Vendor, "vendor")
    track(Employee, "employee")
    track(SoftwareProduct, "software", scope=lambda obj: ("software", obj.id))
    track(SoftwareSubscription, "subscription", scope=_software_scope_from_subscription)
    track(SoftwareAllocation, "allocation", scope=_software_scope_from_allocation)


install()
