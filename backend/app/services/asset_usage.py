"""Whether an asset has been used, and removing one that was added by mistake."""

from sqlalchemy.orm import Session

from app.models.asset import (
    Asset,
    AssetAssignment,
    AssetAttachment,
    AssetHistory,
    AssetRepair,
    AssetReturn,
    AssetSpecification,
)
from app.models.approval import ApprovalRequest
from app.models.files import AssetInspection
from app.models.integration import AssetTicket
from app.models.invoice import InvoiceImportItem

# History written while an asset is only being registered and corrected.
SETUP_HISTORY_ACTIONS = ("PURCHASED", "RECEIVED", "ADDED_TO_INVENTORY", "UPDATED", "HEALTH_CHANGED")


def assets_in_use(db: Session, assets: list[Asset]) -> set[int]:
    """Ids of assets that have been used, so they must be dumped rather than deleted.

    An asset is in use when it is not AVAILABLE, or has any assignment, return, repair,
    condition check or lifecycle history, or when an invoice import, approval request or
    ticket refers to it (deleting it would break those records). One grouped query per
    table covers any number of assets.
    """
    ids = [a.id for a in assets]
    if not ids:
        return set()
    used = {a.id for a in assets if a.status != "AVAILABLE"}
    for column, extra in (
        (AssetAssignment.asset_id, ()),
        (AssetReturn.asset_id, ()),
        (AssetRepair.asset_id, ()),
        # A condition check is kept for ever, so an inspected asset is retired, not deleted.
        (AssetInspection.asset_id, ()),
        (AssetHistory.asset_id, (AssetHistory.action.notin_(SETUP_HISTORY_ACTIONS),)),
        # Records elsewhere that name the asset: the invoice it came from, requests and tickets.
        (InvoiceImportItem.asset_id, ()),
        (ApprovalRequest.asset_id, ()),
        (AssetTicket.asset_id, ()),
    ):
        rows = db.query(column).filter(column.in_(ids), *extra).distinct().all()
        used.update(row[0] for row in rows)
    return used


def delete_unused_asset(db: Session, asset: Asset) -> None:
    """Remove an asset and its setup history. The caller checks assets_in_use and commits."""
    db.query(AssetHistory).filter(AssetHistory.asset_id == asset.id).delete(synchronize_session=False)
    db.query(AssetSpecification).filter(AssetSpecification.asset_id == asset.id).delete(synchronize_session=False)
    db.query(AssetAttachment).filter(AssetAttachment.asset_id == asset.id).delete(synchronize_session=False)
    db.delete(asset)
