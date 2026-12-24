"""Email to vendors and IT (plan item 3): templates, an outbox, SMTP sending with
retries, reminders when a vendor does not reply, and escalation to the IT admin.

Every email is a row in email_outbox before it is sent, so nothing is lost when the
mail server is down: a failed send is retried (3 attempts), then marked FAILED and
the person who sent it, and nobody else, is told. Each step is written to the audit trail.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session, undefer

from app.core.actor import current_actor_email
from app.core.config import get_settings
from app.models.email import EmailOutbox, EmailTemplate
from app.models.files import StoredFile
from app.models.user import User
from app.models.vendor import Vendor
from app.services.app_settings import get_setting, put_setting
from app.services.audit_trail import log_event
from app.services.mail import Attachment, MailError, SmtpConfig, send_message, split_addresses

logger = logging.getLogger(__name__)

SMTP_KEY = "smtp"
MAX_ATTEMPTS = 3
# Wait after attempt 1 and attempt 2 before trying again.
RETRY_DELAYS = (timedelta(minutes=2), timedelta(minutes=10))
MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
IST = timezone(timedelta(hours=5, minutes=30))
_PLACEHOLDER = re.compile(r"{{\s*([a-z_]+)\s*}}")

VENDOR_TEMPLATES = ("REPAIR_REQUEST", "REPAIR_REMINDER", "QUOTATION_REQUEST", "PURCHASE_ORDER", "DELIVERY_FOLLOWUP")

DEFAULT_TEMPLATES: dict[str, dict[str, str]] = {
    "REPAIR_REQUEST": {
        "name": "Repair request",
        "subject": "[{{reference}}] Repair request – {{asset_name}}, SN {{serial_number}}",
        "body": (
            "Dear {{contact_person}},\n\n"
            "We would like to send the following asset to you for repair.\n\n"
            "Reference: {{reference}}\n"
            "Asset: {{asset_name}} ({{asset_code}})\n"
            "Serial number: {{serial_number}}\n"
            "Problem reported: {{problem}}\n"
            "Date sent: {{repair_date}}\n"
            "{{photo_note}}\n\n"
            "Please confirm the expected repair time and cost. Keep {{reference}} in the subject when you reply.\n\n"
            "Regards,\n{{sender_name}}\n{{company_name}}"
        ),
    },
    "REPAIR_REMINDER": {
        "name": "Repair reminder",
        "subject": "[{{reference}}] Reminder: repair request – {{asset_name}}, SN {{serial_number}}",
        "body": (
            "Dear {{contact_person}},\n\n"
            "We have not yet received a reply to our repair request {{reference}} sent on {{original_sent_on}} "
            "for {{asset_name}} (serial number {{serial_number}}).\n\n"
            "Please let us know the status and the expected repair time and cost.\n\n"
            "This is reminder {{reminder_number}}.\n\n"
            "Regards,\n{{company_name}}"
        ),
    },
    "QUOTATION_REQUEST": {
        "name": "Quotation request",
        "subject": "[{{reference}}] Request for quotation – {{item_description}}",
        "body": (
            "Dear {{contact_person}},\n\n"
            "Please send your best quotation for the following.\n\n"
            "Reference: {{reference}}\n"
            "Item: {{item_description}}\n"
            "Specifications: {{specifications}}\n"
            "Quantity: {{quantity}}\n"
            "Required by: {{required_by}}\n\n"
            "Please include unit price, taxes, delivery time and warranty. Keep {{reference}} in the subject "
            "when you reply.\n\n"
            "Regards,\n{{sender_name}}\n{{company_name}}"
        ),
    },
    "PURCHASE_ORDER": {
        "name": "Purchase order",
        "subject": "[{{reference}}] Purchase order {{po_number}} – {{item_description}}",
        "body": (
            "Dear {{contact_person}},\n\n"
            "Please supply the following as per your quotation.\n\n"
            "PO number: {{po_number}}\n"
            "Item: {{item_description}}\n"
            "Quantity: {{quantity}}\n"
            "Unit price: {{unit_price}}\n"
            "Total: {{total}}\n"
            "Delivery by: {{required_by}}\n\n"
            "The invoice must carry the serial number of every unit, the warranty start date and our PO number.\n\n"
            "Regards,\n{{sender_name}}\n{{company_name}}"
        ),
    },
    "DELIVERY_FOLLOWUP": {
        "name": "Delivery follow-up",
        "subject": "[{{reference}}] Delivery follow-up – {{item_description}}",
        "body": (
            "Dear {{contact_person}},\n\n"
            "The promised delivery date {{promised_date}} for {{item_description}} (PO {{po_number}}) has passed "
            "and we have not received the goods.\n\nPlease confirm the new delivery date.\n\n"
            "Regards,\n{{sender_name}}\n{{company_name}}"
        ),
    },
    "VENDOR_REMINDER": {
        "name": "Reminder (other emails)",
        "subject": "[{{reference}}] Reminder: {{original_subject}}",
        "body": (
            "Dear {{contact_person}},\n\n"
            "We have not yet received a reply to our email sent on {{original_sent_on}}:\n"
            "\"{{original_subject}}\".\n\nPlease reply at the earliest. This is reminder {{reminder_number}}.\n\n"
            "Regards,\n{{company_name}}"
        ),
    },
    "APPROVAL_REQUEST": {
        "name": "Approval needed (internal)",
        "subject": "[{{reference}}] Approval needed: {{request_type}} – {{title}}",
        "body": (
            "{{requested_by}} has raised a {{request_type}} request that needs a decision at the "
            "{{step_label}} stage.\n\n"
            "You are one of the approvers for this stage and can act now. The first person to approve, reject "
            "or send it back decides the stage; the others will see who acted.\n\n"
            "{{facts}}\n"
            "Please decide by {{due}}.\n\n"
            "Open the request: {{link}}\n\n"
            "{{company_name}}"
        ),
    },
    "APPROVAL_OVERDUE": {
        "name": "Approval not decided in time (to the requester)",
        "subject": "[{{reference}}] Still waiting for approval: {{title}}",
        "body": (
            "Your {{request_type}} request {{reference}} ({{title}}) has not been decided at the {{step_label}} "
            "stage within its deadline ({{due}}).\n\n"
            "Open the request and choose Resend to ask the approvers again: {{link}}\n\n"
            "{{company_name}}"
        ),
    },
    "APPROVAL_REASSIGNED": {
        "name": "Approval assigned to you (internal)",
        "subject": "[{{reference}}] Assigned to you for approval: {{title}}",
        "body": (
            "{{assigned_by}} has added you as an approver for the {{step_label}} stage of the {{request_type}} "
            "request {{reference}} ({{title}}), raised by {{requested_by}}.\n"
            "{{facts}}\nPlease decide by {{due}}.\n\n"
            "The first person to approve, reject or send it back decides the stage.\n"
            "Open the request: {{link}}\n\n{{company_name}}"
        ),
    },
    "APPROVAL_DECISION": {
        "name": "Approval decision to requester (internal)",
        "subject": "[{{reference}}] Your request was {{decision}}: {{title}}",
        "body": (
            "Your {{request_type}} request {{reference}} ({{title}}) was {{decision}} by {{decided_by}}.\n\n"
            "Comment: {{comment}}\n{{note}}\n\nOpen the request: {{link}}\n\n{{company_name}}"
        ),
    },
    "ESCALATION": {
        "name": "Escalation to IT admin (internal)",
        "subject": "[{{reference}}] No reply from {{vendor_name}} – escalated",
        "body": (
            "{{vendor_name}} has not replied to \"{{original_subject}}\" sent on {{original_sent_on}}, "
            "after {{reminder_count}} reminder(s).\n\nPlease follow up by phone or choose another vendor.\n\n"
            "Asset Management System"
        ),
    },
    "SEND_FAILED": {
        "name": "Email could not be sent (to the person who sent it)",
        "subject": "{{email_label}} Email Failed",
        "body": (
            "Your {{email_label}} email could not be sent.\n\n"
            "Reference: {{reference}}\n"
            "Vendor: {{vendor_name}}\n"
            "Sent to: {{to}}\n"
            "Email: {{original_subject}}\n"
            "Failed at: {{failed_at}} (after {{attempts}} attempts)\n"
            "Reason: {{error}}\n\n"
            "Please check the vendor's email address and the SMTP settings, then send it again from the "
            "application (the email history of the request, or Settings > Email > Outbox > Retry).\n\n"
            "You are receiving this because you sent the email. Nobody else was told.\n\n"
            "Asset Management System"
        ),
    },
}

PLACEHOLDERS: dict[str, list[str]] = {
    code: sorted(set(_PLACEHOLDER.findall(t["subject"] + t["body"]))) for code, t in DEFAULT_TEMPLATES.items()
}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def ist_date(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.astimezone(IST).strftime("%d/%m/%Y")


def render(text: str, context: dict[str, Any]) -> str:
    def value(match: re.Match[str]) -> str:
        item = context.get(match.group(1))
        return "" if item is None else str(item)

    rendered = _PLACEHOLDER.sub(value, text)
    # A line left empty by a missing value does not need to stay in the email.
    return re.sub(r"\n{3,}", "\n\n", rendered).strip()


# ----------------------------------------------------------------------- settings


def default_smtp() -> dict[str, Any]:
    env = get_settings()
    return {
        "host": env.smtp_host,
        "port": env.smtp_port,
        "use_tls": True,
        "username": env.smtp_user,
        "from_address": env.smtp_from_address,
        "from_name": "IT Asset Management",
        "company_name": "",
        "it_admin_email": "",
        "default_reply_days": 2,
        "max_reminders": 2,
    }


def smtp_settings(db: Session) -> dict[str, Any]:
    """Settings an admin sees and edits. The password is never here; it stays in backend/.env."""
    values = get_setting(db, SMTP_KEY, default_smtp())
    values["password_set"] = bool(get_settings().smtp_password)
    return values


def save_smtp_settings(db: Session, values: dict[str, Any], updated_by: str) -> dict[str, Any]:
    clean = default_smtp()
    for key in clean:
        if key in values and values[key] is not None:
            clean[key] = values[key]
    clean["port"] = int(clean["port"])
    if not 1 <= clean["port"] <= 65535:
        raise HTTPException(status_code=400, detail="Port must be 1 to 65535")
    clean["default_reply_days"] = max(1, min(60, int(clean["default_reply_days"])))
    clean["max_reminders"] = max(0, min(5, int(clean["max_reminders"])))
    for key in ("host", "username", "from_address", "from_name", "company_name", "it_admin_email"):
        clean[key] = str(clean[key] or "").strip()
    if "password" in values:
        raise HTTPException(status_code=400, detail="The SMTP password is set in backend/.env (SMTP_PASSWORD), not here")
    put_setting(db, SMTP_KEY, clean, updated_by)
    log_event(db, "SETTINGS_CHANGED", entity_type="setting", scope=("setting", None), summary="Changed email (SMTP) settings", performed_by=updated_by)
    db.commit()
    return smtp_settings(db)


def smtp_config(db: Session) -> SmtpConfig:
    values = get_setting(db, SMTP_KEY, default_smtp())
    return SmtpConfig(
        host=values["host"] or "",
        port=int(values["port"] or 587),
        use_tls=bool(values["use_tls"]),
        username=values["username"] or "",
        password=get_settings().smtp_password,
        from_address=values["from_address"] or values["username"] or "",
        from_name=values.get("from_name") or "",
    )


# ---------------------------------------------------------------------- templates


def get_template(db: Session, code: str) -> dict[str, Any]:
    if code not in DEFAULT_TEMPLATES:
        raise HTTPException(status_code=404, detail="Unknown email template")
    base = DEFAULT_TEMPLATES[code]
    row = db.query(EmailTemplate).filter(EmailTemplate.code == code).first()
    return {
        "code": code,
        "name": base["name"],
        "subject": row.subject if row else base["subject"],
        "body": row.body if row else base["body"],
        "active": row.active if row else True,
        "customized": row is not None,
        "placeholders": PLACEHOLDERS[code],
        "updated_by": row.updated_by if row else None,
        "updated_at": row.updated_at if row else None,
    }


def list_templates(db: Session) -> list[dict[str, Any]]:
    return [get_template(db, code) for code in DEFAULT_TEMPLATES]


def save_template(db: Session, code: str, *, subject: str, body: str, active: bool, updated_by: str) -> dict[str, Any]:
    if code not in DEFAULT_TEMPLATES:
        raise HTTPException(status_code=404, detail="Unknown email template")
    subject, body = subject.strip(), body.strip()
    if not subject or not body:
        raise HTTPException(status_code=400, detail="Subject and body are required")
    if "{{reference}}" not in subject.replace(" ", ""):
        raise HTTPException(status_code=400, detail="Keep {{reference}} in the subject so replies can be matched")
    unknown = sorted(set(_PLACEHOLDER.findall(subject + body)) - set(PLACEHOLDERS[code]))
    if unknown:
        raise HTTPException(status_code=400, detail="Unknown placeholder(s): " + ", ".join(unknown))
    row = db.query(EmailTemplate).filter(EmailTemplate.code == code).first()
    if row is None:
        row = EmailTemplate(code=code, name=DEFAULT_TEMPLATES[code]["name"], subject=subject, body=body)
        db.add(row)
    row.subject, row.body, row.active, row.updated_by = subject, body, active, updated_by
    log_event(db, "EMAIL_TEMPLATE_CHANGED", entity_type="email_template", scope=("email_template", None), summary=f"Changed email template {code}", performed_by=updated_by)
    db.commit()
    return get_template(db, code)


def reset_template(db: Session, code: str, updated_by: str) -> dict[str, Any]:
    row = db.query(EmailTemplate).filter(EmailTemplate.code == code).first()
    if row is not None:
        db.delete(row)
        log_event(db, "EMAIL_TEMPLATE_RESET", entity_type="email_template", scope=("email_template", None), summary=f"Reset email template {code} to the built-in text", performed_by=updated_by)
        db.commit()
    return get_template(db, code)


def rendered(db: Session, code: str, context: dict[str, Any]) -> tuple[str, str]:
    template = get_template(db, code)
    if not template["active"]:
        raise HTTPException(status_code=400, detail=f"The {template['name']} template is switched off")
    return render(template["subject"], context), render(template["body"], context)


# --------------------------------------------------------------------- recipients


def vendor_addresses(vendor: Vendor, purpose: str) -> tuple[list[str], list[str]]:
    """(to, cc) for a vendor: the repair or sales address first, the general one as fallback."""
    preferred = vendor.repair_email if purpose == "repair" else vendor.sales_email
    to = [a for a in [preferred or vendor.email] if a]
    cc = [a for a in split_addresses(vendor.cc_emails) if a not in to]
    return to, cc


def _domain(address: str) -> str:
    return address.rsplit("@", 1)[-1].lower() if "@" in address else ""


def check_recipients(db: Session, vendor: Vendor | None, to: Iterable[str], cc: Iterable[str]) -> tuple[list[str], list[str]]:
    """Mail goes only to the vendor's own addresses, plus copies inside the company.

    This stops the vendor email screen being used to send company mail to anyone.
    """
    to = [a.strip().lower() for a in to if a and a.strip()]
    cc = [a.strip().lower() for a in cc if a and a.strip()]
    if not to:
        raise HTTPException(status_code=400, detail="Add at least one recipient")
    known: set[str] = set()
    if vendor is not None:
        for addr in (vendor.email, vendor.repair_email, vendor.sales_email, *split_addresses(vendor.cc_emails)):
            if addr:
                known.add(addr.lower())
    settings = get_setting(db, SMTP_KEY, default_smtp())
    company = {_domain(settings.get("from_address") or ""), _domain(settings.get("username") or "")} - {""}
    staff = {e.lower() for (e,) in db.query(User.email).filter(User.is_active.is_(True))}
    for addr in to:
        if addr not in known:
            raise HTTPException(
                status_code=400,
                detail=f"{addr} is not one of this vendor's addresses. Add it to the vendor first.",
            )
    for addr in cc:
        if addr not in known and addr not in staff and _domain(addr) not in company:
            raise HTTPException(
                status_code=400, detail=f"{addr} can be copied only if it is the vendor's or a company address"
            )
    if len(to) + len(cc) > 15:
        raise HTTPException(status_code=400, detail="Too many recipients")
    return to, cc


# -------------------------------------------------------------------------- queue


def queue(
    db: Session,
    *,
    subject: str,
    body: str,
    to: list[str],
    cc: list[str] | None = None,
    template_code: str | None = None,
    kind: str = "ORIGINAL",
    reference_no: str | None = None,
    related_type: str | None = None,
    related_id: int | None = None,
    asset_id: int | None = None,
    vendor_id: int | None = None,
    parent_id: int | None = None,
    attachment_file_ids: list[int] | None = None,
    expects_reply: bool = False,
    created_by: str | None = None,
    created_by_email: str | None = None,
    created_by_user_id: int | None = None,
    row_id: int | None = None,
) -> EmailOutbox:
    row = EmailOutbox(
        id=row_id,
        reference_no=reference_no,
        template_code=template_code,
        kind=kind,
        to_addrs=", ".join(to),
        cc_addrs=", ".join(cc or []) or None,
        subject=subject[:300],
        body=body,
        attachment_file_ids=attachment_file_ids or None,
        related_type=related_type,
        related_id=related_id,
        asset_id=asset_id,
        vendor_id=vendor_id,
        parent_id=parent_id,
        status="QUEUED",
        next_attempt_at=now_utc(),
        expects_reply=expects_reply,
        created_by=created_by,
        created_by_email=created_by_email,
        created_by_user_id=created_by_user_id,
    )
    db.add(row)
    db.flush()
    log_event(
        db,
        "EMAIL_QUEUED",
        entity_type="email",
        entity_id=row.id,
        scope=("asset", asset_id) if asset_id else ("email", row.id),
        asset_id=asset_id,
        summary=f"Email queued to {row.to_addrs}: {row.subject}",
        reference_no=reference_no,
        file_ids=attachment_file_ids,
        performed_by=created_by,
    )
    return row


def reserve_id(db: Session) -> int:
    """The id the next outbox row will get, so its reference can be written into its subject."""
    from sqlalchemy import text

    return int(db.execute(text("SELECT nextval(pg_get_serial_sequence('email_outbox', 'id'))")).scalar())


def _attachments(db: Session, file_ids: list[int] | None) -> list[Attachment]:
    if not file_ids:
        return []
    rows = (
        db.query(StoredFile).options(undefer(StoredFile.file_data)).filter(StoredFile.id.in_(file_ids)).all()
    )
    total = 0
    out = []
    for row in rows:
        total += row.size_bytes
        if total > MAX_ATTACHMENT_BYTES:
            break
        name = f"{row.label}.jpg" if row.label and row.content_type == "image/jpeg" else row.file_name
        out.append(Attachment(filename=name.replace(" ", "_"), content_type=row.content_type, data=row.file_data))
    return out


def _job_actor(row: EmailOutbox) -> dict[str, Any]:
    """The person who queued an email, when a background job is the one sending it.

    A signed-in request keeps the token as the actor. The job keeps source "system"
    and records that the process, not the person, performed the send.
    """
    details = {
        "initiated_by_user_id": row.created_by_user_id,
        "initiated_by_name": row.created_by,
        "initiated_by_email": row.created_by_email,
        "processed_by": "system",
    }
    if current_actor_email():
        return {}
    named = row.created_by if row.created_by and row.created_by != "System" else None
    if named or row.created_by_email or row.created_by_user_id is not None:
        return {
            "performed_by": named or row.created_by_email,
            "actor_user_id": row.created_by_user_id,
            "actor_email": row.created_by_email,
            "details": details,
        }
    return {"performed_by": "System", "details": details}


def _log_delivery(db: Session, row: EmailOutbox, action: str, summary: str, *, file_ids: list[int] | None = None) -> None:
    scope = ("asset", row.asset_id) if row.asset_id else ("email", row.id)
    actor = _job_actor(row)
    details = actor.pop("details", None)
    log_event(
        db,
        action,
        entity_type="email",
        entity_id=row.id,
        scope=scope,
        asset_id=row.asset_id,
        summary=summary,
        reference_no=row.reference_no,
        file_ids=file_ids,
        details=details,
        **actor,
    )


def attempt(db: Session, row: EmailOutbox, config: SmtpConfig | None = None, *, sender: Callable | None = None) -> bool:
    """Try to send one queued email now. The caller commits."""
    if row.status != "QUEUED":
        return row.status == "SENT"
    config = config or smtp_config(db)
    sender = sender or send_message
    row.attempts += 1
    try:
        sender(
            config,
            to=split_addresses(row.to_addrs),
            cc=split_addresses(row.cc_addrs),
            subject=row.subject,
            body=row.body,
            attachments=_attachments(db, row.attachment_file_ids),
            reply_to=row.created_by_email,
        )
    except MailError as exc:
        row.last_error = _safe_error(str(exc))  # no credential is ever kept with the error
        if row.attempts >= MAX_ATTEMPTS:
            row.status = "FAILED"
            row.next_attempt_at = None
            _log_delivery(db, row, "EMAIL_FAILED", f"Email failed after {row.attempts} attempts: {row.subject}. {row.last_error}")
            _alert_failure(db, row)
        else:
            row.next_attempt_at = now_utc() + RETRY_DELAYS[min(row.attempts - 1, len(RETRY_DELAYS) - 1)]
            _log_delivery(db, row, "EMAIL_RETRY_SCHEDULED", f"Attempt {row.attempts} failed, will retry: {row.subject}. {row.last_error}")
        return False
    row.status = "SENT"
    row.sent_at = now_utc()
    row.last_error = None
    row.next_attempt_at = None
    if row.expects_reply and row.kind == "ORIGINAL":
        row.next_reminder_at = row.sent_at + timedelta(days=_reply_days(db, row))
    _log_delivery(db, row, "EMAIL_SENT", f"Email sent to {row.to_addrs}: {row.subject}", file_ids=row.attachment_file_ids)
    return True


def _reply_days(db: Session, row: EmailOutbox) -> int:
    vendor = db.get(Vendor, row.vendor_id) if row.vendor_id else None
    if vendor is not None and vendor.expected_reply_days:
        return vendor.expected_reply_days
    return int(get_setting(db, SMTP_KEY, default_smtp())["default_reply_days"])


def _it_admin(db: Session) -> str:
    return (get_setting(db, SMTP_KEY, default_smtp()).get("it_admin_email") or "").strip()


EMAIL_LABELS = {
    "PURCHASE_ORDER": "Purchase Order",
    "QUOTATION_REQUEST": "Quotation Request",
    "DELIVERY_FOLLOWUP": "Delivery Follow-up",
    "REPAIR_REQUEST": "Repair Request",
    "REPAIR_REMINDER": "Vendor Reminder",
    "VENDOR_REMINDER": "Vendor Reminder",
}
_ADDRESS = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]{2,}$")
_SECRET = re.compile(r"(?i)\b(pass(?:word|wd)?|pwd|secret|token|api[_-]?key|authorization)\b\s*[:=]\s*\S+")


def _safe_error(text: str | None) -> str:
    """The reason for a failure, with anything that looks like a credential taken out and kept short."""
    cleaned = re.sub(r"\s+", " ", _SECRET.sub(r"\1: [hidden]", (text or "").strip()))
    return cleaned[:300] or "No details were given"


def _alert_failure(db: Session, row: EmailOutbox) -> None:
    """Tell the person who sent an email that it failed for good. Only that person; once per failure.

    The recipient is the account saved on the email (created_by_user_id), looked up now, so it can not
    be chosen by a request. If that person cannot be told, this is written to the audit trail and
    nobody else is told in their place. A failed alert is never alerted about again.
    """
    reference = row.reference_no or f"AM-EML-{row.id:05d}"

    def record(action: str, summary: str, **details: Any) -> None:
        # Its own audit record, so the outcome of the alert is easy to find next to the failure it follows.
        log_event(db, action, entity_type="email", entity_id=row.id, scope=("email_alert", row.id), asset_id=row.asset_id, summary=summary, reference_no=row.reference_no, details=details or None, performed_by="System")

    if row.kind == "ALERT":
        record("EMAIL_FAILURE_ALERT_UNDELIVERED", f"The failure alert {reference} could not be delivered ({_safe_error(row.last_error)}). No further alert is sent.")
        return
    if row.kind == "TEST" or row.failure_alerted_at is not None:
        return
    row.failure_alerted_at = now_utc()

    initiator = db.get(User, row.created_by_user_id) if row.created_by_user_id else None
    address = (initiator.email or "").strip() if initiator is not None else ""
    if row.created_by_user_id is None:
        reason = "no sending user is recorded for this email"
    elif initiator is None:
        reason = "the user who sent it no longer exists"
    elif not initiator.is_active:
        reason = f"{initiator.full_name} is no longer active"
    elif not _ADDRESS.match(address):
        reason = f"{initiator.full_name} has no valid email address"
    else:
        reason = ""
    if reason:
        record("EMAIL_FAILURE_ALERT_NOT_SENT", f"Failure alert for {reference} not sent: {reason}. Nobody else was told.", reason=reason)
        return

    vendor = db.get(Vendor, row.vendor_id) if row.vendor_id else None
    try:
        subject, body = rendered(
            db,
            "SEND_FAILED",
            {
                "email_label": EMAIL_LABELS.get(row.template_code or "", "Vendor"),
                "reference": reference,
                "vendor_name": vendor.name if vendor else "not available",
                "to": row.to_addrs,
                "original_subject": row.subject,
                "failed_at": now_utc().astimezone(IST).strftime("%d/%m/%Y %H:%M IST"),
                "attempts": row.attempts,
                "error": _safe_error(row.last_error),
            },
        )
    except HTTPException:
        record("EMAIL_FAILURE_ALERT_NOT_SENT", f"Failure alert for {reference} not sent: the failure template is switched off. Nobody else was told.", reason="template off")
        return
    alert = queue(
        db, subject=subject, body=body, to=[address], template_code="SEND_FAILED", kind="ALERT", reference_no=row.reference_no,
        related_type=row.related_type, related_id=row.related_id, asset_id=row.asset_id, parent_id=row.id, created_by="System",
    )
    record("EMAIL_FAILURE_ALERT_QUEUED", f"Failure alert for {reference} queued to {initiator.full_name}.", alert_email_id=alert.id)


def send_now(db: Session, row: EmailOutbox) -> EmailOutbox:
    attempt(db, row)
    db.commit()
    db.refresh(row)
    return row


def retry(db: Session, row: EmailOutbox, by: str) -> EmailOutbox:
    if row.status not in ("FAILED", "QUEUED"):
        raise HTTPException(status_code=400, detail="Only a failed or queued email can be retried")
    row.status = "QUEUED"
    row.attempts = 0
    row.failure_alerted_at = None  # a new terminal failure after this retry is reported once more
    row.next_attempt_at = now_utc()
    log_event(db, "EMAIL_RETRY", entity_type="email", entity_id=row.id, scope=("asset", row.asset_id) if row.asset_id else ("email", row.id), asset_id=row.asset_id, summary=f"Retry requested: {row.subject}", reference_no=row.reference_no, performed_by=by)
    db.flush()
    return send_now(db, row)


def cancel(db: Session, row: EmailOutbox, by: str) -> EmailOutbox:
    if row.status != "QUEUED" and not (row.status == "FAILED"):
        raise HTTPException(status_code=400, detail="Only a queued or failed email can be cancelled")
    row.status = "CANCELLED"
    row.next_attempt_at = None
    log_event(db, "EMAIL_CANCELLED", entity_type="email", entity_id=row.id, scope=("asset", row.asset_id) if row.asset_id else ("email", row.id), asset_id=row.asset_id, summary=f"Email cancelled: {row.subject}", reference_no=row.reference_no, performed_by=by)
    db.commit()
    return row


def mark_replied(db: Session, row: EmailOutbox, by: str) -> EmailOutbox:
    root = db.get(EmailOutbox, row.parent_id) if row.parent_id else row
    if root.replied_at is not None:
        return root
    root.replied_at = now_utc()
    root.replied_by = by
    root.next_reminder_at = None
    log_event(db, "VENDOR_REPLIED", entity_type="email", entity_id=root.id, scope=("asset", root.asset_id) if root.asset_id else ("email", root.id), asset_id=root.asset_id, summary=f"Vendor reply recorded for: {root.subject}", reference_no=root.reference_no, performed_by=by)
    db.commit()
    return root


# ---------------------------------------------------------------------------- jobs


def process_due(db: Session, limit: int = 20) -> int:
    """Send queued emails whose time has come. Each one commits on its own."""
    rows = (
        db.query(EmailOutbox)
        .filter(EmailOutbox.status == "QUEUED", EmailOutbox.next_attempt_at <= now_utc())
        .order_by(EmailOutbox.next_attempt_at, EmailOutbox.id)
        .with_for_update(skip_locked=True)
        .limit(limit)
        .all()
    )
    config = smtp_config(db) if rows else None
    sent = 0
    for row in rows:
        if attempt(db, row, config):
            sent += 1
        db.commit()
    return sent


def _context_for_reminder(db: Session, root: EmailOutbox) -> dict[str, Any]:
    vendor = db.get(Vendor, root.vendor_id) if root.vendor_id else None
    context: dict[str, Any] = {
        "reference": root.reference_no or f"AM-EML-{root.id:05d}",
        "original_subject": root.subject,
        "original_sent_on": ist_date(root.sent_at),
        "reminder_number": root.reminder_count + 1,
        "reminder_count": root.reminder_count,
        "vendor_name": vendor.name if vendor else "The vendor",
        "contact_person": (vendor.contact_person if vendor else None) or "Sir/Madam",
        "company_name": get_setting(db, SMTP_KEY, default_smtp()).get("company_name") or "",
    }
    if root.related_type == "repair" and root.related_id:
        from app.models.asset import AssetRepair

        repair = db.get(AssetRepair, root.related_id)
        if repair is not None:
            context.update(repair_context(db, repair, vendor, sender_name=None))
            context["reminder_number"] = root.reminder_count + 1
            context["original_sent_on"] = ist_date(root.sent_at)
    return context


def process_reminders(db: Session) -> int:
    """Remind vendors who have not replied; after the last reminder, escalate to the IT admin."""
    settings = get_setting(db, SMTP_KEY, default_smtp())
    max_reminders = int(settings["max_reminders"])
    due = (
        db.query(EmailOutbox)
        .filter(
            EmailOutbox.kind == "ORIGINAL",
            EmailOutbox.status == "SENT",
            EmailOutbox.expects_reply.is_(True),
            EmailOutbox.replied_at.is_(None),
            EmailOutbox.escalated_at.is_(None),
            EmailOutbox.next_reminder_at <= now_utc(),
        )
        .with_for_update(skip_locked=True)
        .limit(50)
        .all()
    )
    actions = 0
    for root in due:
        context = _context_for_reminder(db, root)
        if root.reminder_count < max_reminders:
            code = "REPAIR_REMINDER" if root.related_type == "repair" else "VENDOR_REMINDER"
            subject, body = rendered(db, code, context)
            queue(db, subject=subject, body=body, to=split_addresses(root.to_addrs), cc=split_addresses(root.cc_addrs), template_code=code, kind="REMINDER", reference_no=root.reference_no, related_type=root.related_type, related_id=root.related_id, asset_id=root.asset_id, vendor_id=root.vendor_id, parent_id=root.id, created_by="System", created_by_user_id=root.created_by_user_id)
            root.reminder_count += 1
            root.next_reminder_at = now_utc() + timedelta(days=_reply_days(db, root))
        else:
            root.escalated_at = now_utc()
            root.next_reminder_at = None
            admin = _it_admin(db)
            if admin:
                subject, body = rendered(db, "ESCALATION", context)
                queue(db, subject=subject, body=body, to=[admin], template_code="ESCALATION", kind="ESCALATION", reference_no=root.reference_no, related_type=root.related_type, related_id=root.related_id, asset_id=root.asset_id, vendor_id=root.vendor_id, parent_id=root.id, created_by="System")
            actor = _job_actor(root)
            details = actor.pop("details", None)
            log_event(db, "VENDOR_ESCALATED", entity_type="email", entity_id=root.id, scope=("asset", root.asset_id) if root.asset_id else ("email", root.id), asset_id=root.asset_id, summary=f"No reply from {context['vendor_name']} after {root.reminder_count} reminder(s); escalated to the IT admin", reference_no=root.reference_no, details=details, **actor)
        db.commit()
        actions += 1
    return actions


# ---------------------------------------------------------------------- contexts


def repair_context(db: Session, repair, vendor: Vendor | None, *, sender_name: str | None, photo_count: int = 0) -> dict[str, Any]:
    from app.services.references import reference_no

    asset = repair.asset
    settings = get_setting(db, SMTP_KEY, default_smtp())
    return {
        "reference": reference_no("repair", repair.id),
        "asset_code": asset.asset_code,
        "asset_name": f"{asset.brand} {asset.model}".strip(),
        "asset_type": asset.asset_type.name if asset.asset_type else "",
        "serial_number": asset.serial_number or "not recorded",
        "problem": repair.problem,
        "repair_date": repair.repair_date.strftime("%d/%m/%Y") if repair.repair_date else "",
        "remarks": repair.remarks or "",
        "vendor_name": vendor.name if vendor else (repair.repair_vendor or ""),
        "contact_person": (vendor.contact_person if vendor else None) or "Sir/Madam",
        "sender_name": sender_name or settings.get("from_name") or "",
        "company_name": settings.get("company_name") or "",
        "photo_note": f"{photo_count} photo(s) of the asset's condition are attached." if photo_count else "",
    }
