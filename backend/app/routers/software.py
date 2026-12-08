from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_read, require_write
from app.models.user import User
from app.schemas.software import (
    AllocationCreate,
    AllocationOut,
    AllocationReassign,
    AllocationRevoke,
    AttachmentOut,
    HistoryOut,
    ProductCreate,
    ProductDetail,
    ProductListOut,
    ProductOut,
    ProductUpdate,
    RenewalRow,
    RenewRequest,
    SoftwareAnalytics,
    SoftwareSummary,
    SubscriptionCreate,
    SubscriptionDetail,
    SubscriptionOut,
    SubscriptionUpdate,
)
from app.schemas.software_usage import UsageEntryIn, UsageEntryOut
from app.services import software as service
from app.services import software_allocations as allocations
from app.services import software_usage as usage

router = APIRouter(prefix="/api/software", tags=["software"])


def _subscription_response(db: Session, sub) -> SubscriptionOut:
    return service.subscription_out(sub, allocations.open_allocation_quantity(db, sub.id))


# ------------------------------------------------------------------ reporting (read)


@router.get("/summary", response_model=SoftwareSummary)
def software_summary(
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    return service.get_summary(db)


@router.get("/renewals", response_model=list[RenewalRow])
def software_renewals(
    within_days: int = Query(30, ge=0, le=3650),
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    return service.list_renewals(db, within_days)


@router.get("/analytics", response_model=SoftwareAnalytics)
def software_analytics(
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    return service.get_analytics(db)


@router.get("/allocations", response_model=list[AllocationOut])
def software_allocations(
    employee_id: int | None = None,
    subscription_id: int | None = None,
    include_revoked: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    return service.list_allocations(
        db,
        employee_id=employee_id,
        subscription_id=subscription_id,
        include_revoked=include_revoked,
    )


# ---------------------------------------------------------------------------- products


@router.get("/products", response_model=list[ProductListOut])
def list_products(
    q: str | None = Query(None),
    category: str | None = None,
    vendor_id: int | None = None,
    status: str | None = None,
    billing_cycle: str | None = None,
    license_model: str | None = None,
    department: str | None = None,
    renewal_within_days: int | None = Query(None, ge=0, le=3650),
    assigned: bool | None = None,
    cost_min: Decimal | None = Query(None, ge=0),
    cost_max: Decimal | None = Query(None, ge=0),
    currency: str | None = Query(None, min_length=3, max_length=3),
    sort: str = Query("name", pattern="^(name|cost|renewal_date|utilization|vendor)$"),
    descending: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    return service.list_products(
        db,
        q=q,
        category=category,
        vendor_id=vendor_id,
        status=status,
        billing_cycle=billing_cycle,
        license_model=license_model,
        department=department,
        renewal_within_days=renewal_within_days,
        assigned=assigned,
        cost_min=cost_min,
        cost_max=cost_max,
        currency=currency,
        sort=sort,
        descending=descending,
    )


@router.post("/products", response_model=ProductOut, status_code=201)
def create_product(
    body: ProductCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    return service.product_out(service.create_product(db, body, current_user.full_name))


@router.get("/products/{product_id}", response_model=ProductDetail)
def get_product(
    product_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    return service.get_product_detail(db, product_id)


@router.put("/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int,
    body: ProductUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    return service.product_out(service.update_product(db, product_id, body, current_user.full_name))


@router.post("/products/{product_id}/archive", response_model=ProductOut)
def archive_product(
    product_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    return service.product_out(service.archive_product(db, product_id, current_user.full_name))


@router.delete("/products/{product_id}", status_code=204)
def delete_product(
    product_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_write("software")),
):
    service.delete_product(db, product_id)
    return Response(status_code=204)


@router.get("/products/{product_id}/history", response_model=list[HistoryOut])
def product_history(
    product_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    return service.list_product_history(db, product_id)


@router.post(
    "/products/{product_id}/subscriptions",
    response_model=SubscriptionOut,
    status_code=201,
)
def create_subscription(
    product_id: int,
    body: SubscriptionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    sub = service.create_subscription(db, product_id, body, current_user.full_name)
    return _subscription_response(db, sub)


# ------------------------------------------------------------------------ attachments


@router.post(
    "/products/{product_id}/attachments",
    response_model=AttachmentOut,
    status_code=201,
)
def upload_attachment(
    product_id: int,
    kind: str = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    return service.save_software_attachment(db, product_id, file, kind, current_user.full_name)


@router.get("/products/{product_id}/attachments/{attachment_id}")
def download_attachment(
    product_id: int,
    attachment_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    attachment = service.load_software_attachment(db, product_id, attachment_id)
    return Response(
        content=attachment.file_data,
        media_type=attachment.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{attachment.original_filename}"',
        },
    )


@router.delete("/products/{product_id}/attachments/{attachment_id}", status_code=204)
def remove_attachment(
    product_id: int,
    attachment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    service.delete_software_attachment(db, product_id, attachment_id, current_user.full_name)
    return Response(status_code=204)


# ---------------------------------------------------------------------- subscriptions


@router.get("/subscriptions/{subscription_id}", response_model=SubscriptionDetail)
def get_subscription(
    subscription_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    return service.get_subscription_detail(db, subscription_id)


@router.put("/subscriptions/{subscription_id}", response_model=SubscriptionOut)
def update_subscription(
    subscription_id: int,
    body: SubscriptionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    sub = service.update_subscription(db, subscription_id, body, current_user.full_name)
    return _subscription_response(db, sub)


@router.get("/subscriptions/{subscription_id}/usage", response_model=list[UsageEntryOut])
def list_subscription_usage(
    subscription_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_read("software")),
):
    return usage.list_usage(db, subscription_id)


@router.put("/subscriptions/{subscription_id}/usage/{month}", response_model=UsageEntryOut)
def record_subscription_usage(
    subscription_id: int,
    month: str,
    body: UsageEntryIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    """Record or correct what a usage-based plan was billed in one month (YYYY-MM)."""
    return usage.record_usage(db, subscription_id, month, body, current_user.full_name)


@router.delete("/subscriptions/{subscription_id}/usage/{month}", status_code=204)
def remove_subscription_usage(
    subscription_id: int,
    month: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    usage.remove_usage(db, subscription_id, month, current_user.full_name)
    return Response(status_code=204)


@router.post("/subscriptions/{subscription_id}/archive", response_model=SubscriptionOut)
def archive_subscription(
    subscription_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    sub = service.archive_subscription(db, subscription_id, current_user.full_name)
    return _subscription_response(db, sub)


@router.post("/subscriptions/{subscription_id}/renew", response_model=SubscriptionOut)
def renew_subscription(
    subscription_id: int,
    body: RenewRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    sub = service.renew_subscription(db, subscription_id, body, current_user.full_name)
    return _subscription_response(db, sub)


@router.post(
    "/subscriptions/{subscription_id}/assign",
    response_model=AllocationOut,
    status_code=201,
)
def assign_subscription(
    subscription_id: int,
    body: AllocationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    row = allocations.allocate(db, subscription_id, body, current_user.full_name)
    return service.allocation_out(row)


@router.post("/subscriptions/{subscription_id}/reassign", response_model=AllocationOut)
def reassign_subscription(
    subscription_id: int,
    body: AllocationReassign,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    row = allocations.reassign(db, subscription_id, body, current_user.full_name)
    return service.allocation_out(row)


@router.post("/subscriptions/{subscription_id}/revoke", response_model=AllocationOut)
def revoke_subscription(
    subscription_id: int,
    body: AllocationRevoke,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_write("software")),
):
    row = allocations.revoke(db, subscription_id, body, current_user.full_name)
    return service.allocation_out(row)
