from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_read, require_read_or_write, require_write
from app.models.asset import Asset, AssetHistory, AssetType
from app.models.user import User
from app.models.vendor import Vendor
from app.schemas.vendor import (
    VendorAssetSummary,
    VendorCreate,
    VendorDetail,
    VendorHistoryEvent,
    VendorListOut,
    VendorOut,
    VendorUpdate,
)
from app.services.codes import next_vendor_code
from app.services.labels import format_asset_type_name
from app.services.vendors import vendor_has_supplied_assets, vendor_supplied_counts

router = APIRouter(prefix="/api/vendors", tags=["vendors"])


@router.get("", response_model=list[VendorListOut])
def list_vendors(
    q: str | None = Query(None),
    status: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_read_or_write("vendors", "repairs")),
):
    query = db.query(Vendor)
    if q:
        like = f"%{q}%"
        query = query.filter(
            (Vendor.name.ilike(like))
            | (Vendor.vendor_code.ilike(like))
            | (Vendor.contact_person.ilike(like))
            | (Vendor.phone.ilike(like))
            | (Vendor.email.ilike(like))
            | (Vendor.status.ilike(like))
        )
    if status:
        query = query.filter(Vendor.status == status)
    vendors = query.order_by(Vendor.name).all()
    counts = vendor_supplied_counts(db)
    result = []
    for vendor in vendors:
        row = VendorListOut.model_validate(vendor)
        row.has_supplied_assets = counts.get(vendor.id, 0) > 0
        result.append(row)
    return result


@router.post("", response_model=VendorOut, status_code=201)
def create_vendor(
    body: VendorCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_write("vendors")),
):
    code = body.vendor_code or next_vendor_code(db)
    if db.query(Vendor).filter(Vendor.vendor_code == code).first():
        raise HTTPException(status_code=400, detail="Vendor code already exists")
    vendor = Vendor(
        vendor_code=code,
        name=body.name,
        contact_person=body.contact_person,
        email=body.email,
        phone=body.phone,
        address=body.address,
        gst_number=body.gst_number,
        status=body.status,
        repair_email=body.repair_email,
        sales_email=body.sales_email,
        cc_emails=body.cc_emails,
        expected_reply_days=body.expected_reply_days,
    )
    db.add(vendor)
    db.commit()
    db.refresh(vendor)
    return vendor


@router.get("/{vendor_id}", response_model=VendorDetail)
def get_vendor(
    vendor_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("vendors")),
):
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    asset_rows = (
        db.query(Asset, AssetType)
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .filter(Asset.vendor_id == vendor_id)
        .order_by(AssetType.name, Asset.asset_code)
        .all()
    )
    history_rows = (
        db.query(AssetHistory, Asset, AssetType)
        .join(Asset, Asset.id == AssetHistory.asset_id)
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .filter(
            Asset.vendor_id == vendor_id,
            AssetHistory.action.in_(("PURCHASED", "RECEIVED")),
        )
        .order_by(AssetHistory.created_at.desc())
        .all()
    )
    return VendorDetail(
        id=vendor.id,
        vendor_code=vendor.vendor_code,
        name=vendor.name,
        contact_person=vendor.contact_person,
        email=vendor.email,
        phone=vendor.phone,
        address=vendor.address,
        gst_number=vendor.gst_number,
        status=vendor.status,
        created_at=vendor.created_at,
        assets=[
            VendorAssetSummary(
                asset_id=asset.id,
                asset_code=asset.asset_code,
                asset_type_name=format_asset_type_name(atype.name),
                brand=asset.brand,
                model=asset.model,
                purchase_date=asset.purchase_date.isoformat() if asset.purchase_date else None,
                status=asset.status,
            )
            for asset, atype in asset_rows
        ],
        history=[
            VendorHistoryEvent(
                id=event.id,
                asset_id=asset.id,
                asset_code=asset.asset_code,
                asset_type_name=format_asset_type_name(atype.name),
                brand=asset.brand,
                model=asset.model,
                action=event.action,
                description=event.description,
                performed_by=event.performed_by,
                timestamp=event.created_at,
            )
            for event, asset, atype in history_rows
        ],
    )


@router.put("/{vendor_id}", response_model=VendorOut)
def update_vendor(
    vendor_id: int,
    body: VendorUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_write("vendors")),
):
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    data = body.model_dump(exclude_unset=True)
    if "vendor_code" in data:
        code = (data["vendor_code"] or "").strip()
        if not code:
            raise HTTPException(status_code=400, detail="Vendor code is required")
        exists = (
            db.query(Vendor)
            .filter(Vendor.vendor_code == code, Vendor.id != vendor_id)
            .first()
        )
        if exists:
            raise HTTPException(status_code=400, detail="Vendor code already exists")
        data["vendor_code"] = code
    for key, value in data.items():
        setattr(vendor, key, value)
    db.commit()
    db.refresh(vendor)
    return vendor


@router.delete("/{vendor_id}", status_code=204)
def delete_vendor(
    vendor_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_write("vendors")),
):
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")

    if (vendor.status or "").strip().lower() != "inactive":
        raise HTTPException(
            status_code=400,
            detail="Set this vendor to Inactive before deleting them.",
        )

    if vendor_has_supplied_assets(db, vendor_id):
        raise HTTPException(
            status_code=400,
            detail="This vendor supplied assets. Keep the record for purchase history.",
        )

    db.delete(vendor)
    db.commit()
