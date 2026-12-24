from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

ALLOWED_WARRANTY_MONTHS = frozenset({3, 6, 12, 24, 36, 60})


class AssetTypeOut(BaseModel):
    id: int
    code: str
    name: str
    useful_life_years: Decimal | None = None
    track_lifecycle: bool = True
    asset_count: int = 0

    model_config = {"from_attributes": True}


class AssetTypeUpdate(BaseModel):
    """Partial update: only the fields sent are changed."""

    useful_life_years: Decimal | None = None
    track_lifecycle: bool | None = None

    @field_validator("track_lifecycle")
    @classmethod
    def track_lifecycle_not_null(cls, value: bool | None) -> bool:
        if value is None:
            raise ValueError("Track lifecycle must be true or false")
        return value

    @field_validator("useful_life_years", mode="before")
    @classmethod
    def blank_useful_life(cls, value: object) -> object:
        if value == "":
            return None
        return value

    @field_validator("useful_life_years")
    @classmethod
    def positive_useful_life(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        quantized = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if quantized <= 0:
            raise ValueError("Useful life must be greater than 0")
        if quantized > Decimal("999.99"):
            raise ValueError("Useful life must be 999.99 years or less")
        return quantized


def _blank_date(value: object) -> object:
    if value == "":
        return None
    return value


def _reject_future_date(value: date | None, label: str) -> date | None:
    if value is not None and value > date.today():
        raise ValueError(f"{label} cannot be in the future")
    return value


class AssetSpecBase(BaseModel):
    processor: str | None = None
    generation: str | None = None
    ram: str | None = None
    ram_type: str | None = None
    storage: str | None = None
    storage_type: str | None = None
    gpu: str | None = None
    gpu_memory: str | None = None
    operating_system: str | None = None
    screen_size: str | None = None
    resolution: str | None = None
    panel_type: str | None = None
    ports: str | None = None
    connection_type: str | None = None
    storage_capacity: str | None = None
    interface: str | None = None
    cable_type: str | None = None
    length: str | None = None
    connector: str | None = None
    other_details: dict[str, Any] | None = None


class AssetSpecOut(AssetSpecBase):
    id: int
    asset_id: int

    model_config = {"from_attributes": True}


def _validate_warranty_months(value: object) -> int | None:
    if value is None or value == "":
        return None
    months = int(value) if not isinstance(value, bool) else value
    if months not in ALLOWED_WARRANTY_MONTHS:
        raise ValueError("Warranty period must be 3, 6, 12, 24, 36, or 60 months")
    return months


class AttachmentOut(BaseModel):
    id: int
    kind: str
    original_filename: str
    content_type: str
    size_bytes: int
    uploaded_by: str | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class SourceInvoiceOut(BaseModel):
    """The invoice an asset was registered from (Assets → Add asset → From an invoice PDF)."""

    import_id: int
    reference_no: str | None = None
    invoice_no: str | None = None
    invoice_date: date | None = None
    vendor_name: str | None = None


class AssetCreate(BaseModel):
    asset_type_id: int
    custom_asset_type_name: str | None = None
    vendor_id: int | None = None
    brand: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    serial_number: str = Field(..., min_length=1)
    purchase_date: date | None = None
    purchase_cost: Decimal | None = None
    received_date: date | None = None
    first_active_date: date | None = None
    in_service_date: date | None = None
    manufacturing_date: date | None = None
    location: str | None = None
    condition: str = "New"
    notes: str | None = None
    warranty_months: int | None = None
    specifications: AssetSpecBase | None = None

    @field_validator("warranty_months", mode="before")
    @classmethod
    def validate_create_warranty(cls, value: object) -> int | None:
        return _validate_warranty_months(value)

    @field_validator("first_active_date", "in_service_date", "manufacturing_date", mode="before")
    @classmethod
    def blank_create_lifecycle_dates(cls, value: object) -> object:
        return _blank_date(value)

    @field_validator("first_active_date")
    @classmethod
    def create_first_active_not_future(cls, value: date | None) -> date | None:
        return _reject_future_date(value, "First active date")

    @field_validator("in_service_date")
    @classmethod
    def create_in_service_not_future(cls, value: date | None) -> date | None:
        return _reject_future_date(value, "In-service date")

    @field_validator("manufacturing_date")
    @classmethod
    def create_manufacturing_not_future(cls, value: date | None) -> date | None:
        return _reject_future_date(value, "Manufacturing date")


class AssetUpdate(BaseModel):
    # Required when the edit is sensitive (purchase cost, purchase date or warranty
    # changed, or the condition made worse). Recorded in the audit trail.
    change_reason: str | None = Field(default=None, max_length=1000)
    vendor_id: int | None = None
    brand: str | None = None
    model: str | None = None
    serial_number: str | None = None
    purchase_date: date | None = None
    purchase_cost: Decimal | None = None
    received_date: date | None = None
    first_active_date: date | None = None
    in_service_date: date | None = None
    manufacturing_date: date | None = None
    location: str | None = None
    condition: str | None = None
    notes: str | None = None
    warranty_months: int | None = None
    specifications: AssetSpecBase | None = None

    @field_validator("warranty_months", mode="before")
    @classmethod
    def validate_update_warranty(cls, value: object) -> int | None:
        return _validate_warranty_months(value)

    @field_validator("first_active_date", "in_service_date", "manufacturing_date", mode="before")
    @classmethod
    def blank_update_lifecycle_dates(cls, value: object) -> object:
        return _blank_date(value)

    @field_validator("first_active_date")
    @classmethod
    def update_first_active_not_future(cls, value: date | None) -> date | None:
        return _reject_future_date(value, "First active date")

    @field_validator("in_service_date")
    @classmethod
    def update_in_service_not_future(cls, value: date | None) -> date | None:
        return _reject_future_date(value, "In-service date")

    @field_validator("manufacturing_date")
    @classmethod
    def update_manufacturing_not_future(cls, value: date | None) -> date | None:
        return _reject_future_date(value, "Manufacturing date")


class ServerRoomUpdate(BaseModel):
    asset_ids: list[int]
    assigned: bool
    in_use: bool | None = None


class AssetListItem(BaseModel):
    id: int
    asset_code: str
    asset_type_code: str
    asset_type_name: str
    brand: str
    model: str
    # None only for assets added from a stock count, until the serial is recorded.
    serial_number: str | None = None
    vendor_name: str | None = None
    status: str
    condition: str
    location: str | None = None
    in_server_room: bool = False
    server_room_in_use: bool = False
    purchase_date: date | None = None
    warranty_expiry_date: date | None = None
    warranty_status: str = "NONE"
    current_employee_name: str | None = None
    current_employee_code: str | None = None
    health_status: str | None = None
    health_reason: str | None = None
    # What the current holder was given with the asset, for the return form.
    issued_accessories: dict[str, bool] | None = None
    # True only for a record that was never used, which may be deleted; otherwise dump it.
    can_delete: bool = False

    model_config = {"from_attributes": True}


class AssignmentMemberOut(BaseModel):
    id: int
    employee_code: str
    name: str


class CurrentAssignmentOut(BaseModel):
    id: int
    assignment_code: str
    assignment_kind: str = "employee"
    team_department: str | None = None
    employee_id: int | None = None
    employee_code: str | None = None
    employee_name: str | None = None
    assigned_date: date
    condition: str | None = None
    remarks: str | None = None
    accessories: dict[str, bool] | None = None
    members: list[AssignmentMemberOut] = []


class HistoryOut(BaseModel):
    id: int
    action: str
    description: str
    performed_by: str | None = None
    # The signed-in account behind the entry; None for System and older entries.
    performed_by_email: str | None = None
    timestamp: datetime
    from_employee_name: str | None = None
    to_employee_name: str | None = None

    model_config = {"from_attributes": True}


class RepairSummaryOut(BaseModel):
    """Totals derived from asset_repairs. Not stored on the asset row."""

    count: int = 0
    total_cost: Decimal | None = None


class AssetHealthIndicatorOut(BaseModel):
    rule: str
    level: Literal["ATTENTION", "CRITICAL"]
    message: str


class AssetHealthOut(BaseModel):
    """Calculated from condition, status, completed repairs, and optional age.

    OUT_OF_SERVICE is used for dumped or lost assets, where health rules do not apply.
    missing_data lists checks that could not run because source values are not recorded.
    lifecycle_tracked is False for asset types that skip age, expected life and value.
    open_repair_cost is the recorded cost of a repair still in progress, for display only.
    Warranty is shown in the asset snapshot and never affects health.
    """

    asset_id: int
    status: Literal["HEALTHY", "ATTENTION", "CRITICAL", "OUT_OF_SERVICE"]
    summary: str
    reasons: list[str]
    indicators: list[AssetHealthIndicatorOut]
    missing_data: list[str] = Field(default_factory=list)
    repair_count: int
    recent_repair_count: int = 0
    repairs_without_cost: int = 0
    repair_cost: Decimal | None = None
    purchase_cost: Decimal | None = None
    current_value: Decimal | None = None
    open_repair_cost: Decimal | None = None
    lifecycle_tracked: bool = True
    asset_age_years: Decimal | None = None
    age_source: Literal["FIRST_ACTIVE_DATE", "IN_SERVICE_DATE", "PURCHASE_DATE"] | None = None
    age_date: date | None = None
    useful_life_years: Decimal | None = None


class AssetDetail(BaseModel):
    id: int
    asset_code: str
    asset_type: AssetTypeOut
    vendor_id: int | None = None
    vendor_name: str | None = None
    brand: str
    model: str
    serial_number: str | None = None
    purchase_date: date | None = None
    purchase_cost: Decimal | None = None
    received_date: date | None = None
    first_active_date: date | None = None
    in_service_date: date | None = None
    manufacturing_date: date | None = None
    location: str | None = None
    in_server_room: bool = False
    server_room_in_use: bool = False
    status: str
    condition: str
    notes: str | None = None
    warranty_months: int | None = None
    warranty_expiry_date: date | None = None
    warranty_status: str = "NONE"
    warranty_days_remaining: int | None = None
    dumped_at: date | None = None
    dump_reason: str | None = None
    lost_at: date | None = None
    lost_reason: str | None = None
    repair_summary: RepairSummaryOut = Field(default_factory=RepairSummaryOut)
    specifications: AssetSpecOut | None = None
    current_assignment: CurrentAssignmentOut | None = None
    attachments: list[AttachmentOut] = []
    source_invoice: SourceInvoiceOut | None = None
    history: list[HistoryOut] = []


AssetCondition = Literal["New", "Refurbished", "Fair", "Damaged", "Beyond Repair", "Obsolete"]


def _blank_to_none(value: object) -> object:
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _clean_accessories(value: dict | None) -> dict | None:
    from app.services.accessories import AccessoryError, normalize_accessories

    if value is None:
        return None
    try:
        return normalize_accessories(value)
    except AccessoryError as exc:
        raise ValueError(str(exc)) from exc


class AssignRequest(BaseModel):
    # Condition check with photos taken for this step (plan item 5).
    inspection_id: int | None = None
    # IT Admin only: why the photos cannot be provided. The step then goes ahead without them and the
    # override is recorded with the person, time, stage and this reason.
    photo_override_reason: str | None = Field(default=None, max_length=500)
    asset_id: int
    kind: Literal["employee", "team"] = "employee"
    employee_id: int | None = None
    team_department: str | None = None
    member_ids: list[int] = Field(default_factory=list)
    assigned_date: date
    # None keeps the asset's current condition.
    condition: AssetCondition | None = None
    remarks: str | None = None
    # Items handed out with the asset, e.g. {"charger": true, "bag": false}.
    # Omitted means the checklist was not recorded. An object, even an empty one, is explicit.
    accessories: dict[str, bool] | None = None

    @field_validator("accessories")
    @classmethod
    def clean_accessories(cls, value: dict | None) -> dict | None:
        return _clean_accessories(value)

    @field_validator("condition", mode="before")
    @classmethod
    def blank_condition(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("assigned_date")
    @classmethod
    def assigned_date_not_future(cls, value: date) -> date:
        return _reject_future_date(value, "Assigned date")

    @field_validator("employee_id", mode="before")
    @classmethod
    def empty_employee_id(cls, value: object) -> object:
        if value == "" or value is False:
            return None
        return value

    @field_validator("member_ids", mode="before")
    @classmethod
    def clean_member_ids(cls, value: object) -> object:
        if value is None:
            return []
        if not isinstance(value, list):
            return value
        cleaned: list[object] = []
        for item in value:
            if item is None or item == "":
                continue
            cleaned.append(item)
        return cleaned

    @model_validator(mode="after")
    def validate_target(self):
        if self.kind == "employee":
            if not self.employee_id:
                raise ValueError("employee_id is required")
            self.member_ids = []
            self.team_department = None
        else:
            if not (self.team_department or "").strip():
                raise ValueError("team_department is required")
            if not self.member_ids:
                raise ValueError("Select at least one team member")
            self.employee_id = None
        return self


class ReturnRequest(BaseModel):
    # Condition check with photos taken for this step (plan item 5).
    inspection_id: int | None = None
    # IT Admin only: why the photos cannot be provided. The step then goes ahead without them and the
    # override is recorded with the person, time, stage and this reason.
    photo_override_reason: str | None = Field(default=None, max_length=500)
    asset_id: int
    return_date: date
    # None keeps the asset's current condition.
    condition: AssetCondition | None = None
    accessories: dict[str, bool] | None = None
    remarks: str | None = None

    @field_validator("accessories")
    @classmethod
    def clean_accessories(cls, value: dict | None) -> dict | None:
        return _clean_accessories(value)

    @field_validator("condition", mode="before")
    @classmethod
    def blank_condition(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("return_date")
    @classmethod
    def return_date_not_future(cls, value: date) -> date:
        return _reject_future_date(value, "Return date")


class ReassignRequest(BaseModel):
    asset_id: int
    kind: Literal["employee", "team"] = "employee"
    new_employee_id: int | None = None
    team_department: str | None = None
    member_ids: list[int] = Field(default_factory=list)
    reassignment_date: date
    reason: str | None = None
    condition: AssetCondition | None = None

    @field_validator("condition", mode="before")
    @classmethod
    def blank_condition(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("reassignment_date")
    @classmethod
    def reassignment_date_not_future(cls, value: date) -> date:
        return _reject_future_date(value, "Reassignment date")

    @field_validator("new_employee_id", mode="before")
    @classmethod
    def empty_employee_id(cls, value: object) -> object:
        if value == "" or value is False:
            return None
        return value

    @field_validator("member_ids", mode="before")
    @classmethod
    def clean_member_ids(cls, value: object) -> object:
        if value is None:
            return []
        if not isinstance(value, list):
            return value
        return [item for item in value if item is not None and item != ""]

    @model_validator(mode="after")
    def validate_target(self):
        if self.kind == "employee":
            if not self.new_employee_id:
                raise ValueError("new_employee_id is required")
            self.member_ids = []
            self.team_department = None
        else:
            if not (self.team_department or "").strip():
                raise ValueError("team_department is required")
            if not self.member_ids:
                raise ValueError("Select at least one team member")
            self.new_employee_id = None
        return self


class UpdateMembersRequest(BaseModel):
    member_ids: list[int] = Field(..., min_length=1)


class RepairCreate(BaseModel):
    # Condition check with photos taken for this step (plan item 5).
    inspection_id: int | None = None
    # IT Admin only: why the photos cannot be provided. The step then goes ahead without them and the
    # override is recorded with the person, time, stage and this reason.
    photo_override_reason: str | None = Field(default=None, max_length=500)
    asset_id: int
    repair_date: date
    problem: str
    repair_vendor: str | None = None
    repair_cost: Decimal | None = Field(default=None, ge=0)
    remarks: str | None = None

    @field_validator("repair_date")
    @classmethod
    def repair_date_not_future(cls, value: date) -> date:
        return _reject_future_date(value, "Repair date")

    @field_validator("problem")
    @classmethod
    def problem_required(cls, value: str) -> str:
        return _required_text(value, "Problem")


class RepairComplete(BaseModel):
    # Condition check with photos taken for this step (plan item 5).
    inspection_id: int | None = None
    # IT Admin only: why the photos cannot be provided. The step then goes ahead without them and the
    # override is recorded with the person, time, stage and this reason.
    photo_override_reason: str | None = Field(default=None, max_length=500)
    returned_date: date
    repair_cost: Decimal | None = Field(default=None, ge=0)
    # Kept for older clients. A repair is cancelled through its own endpoint.
    status: Literal["Completed"] = "Completed"
    remarks: str | None = None
    # None: give the asset back to its holder when it was assigned before the repair.
    # True: give it back if the assignment is still open. False: record a return.
    restore_to_employee: bool | None = None
    # Required when restore_to_employee is false and the assignment stored a checklist.
    accessories: dict[str, bool] | None = None

    @field_validator("returned_date")
    @classmethod
    def returned_date_not_future(cls, value: date) -> date:
        return _reject_future_date(value, "Returned date")

    @field_validator("accessories")
    @classmethod
    def clean_accessories(cls, value: dict | None) -> dict | None:
        return _clean_accessories(value)


class RepairCancel(BaseModel):
    cancel_date: date
    reason: str
    restore_to_employee: bool | None = None
    accessories: dict[str, bool] | None = None

    @field_validator("cancel_date")
    @classmethod
    def cancel_date_not_future(cls, value: date) -> date:
        return _reject_future_date(value, "Cancel date")

    @field_validator("reason")
    @classmethod
    def cancel_reason_required(cls, value: str) -> str:
        return _required_text(value, "Reason")

    @field_validator("accessories")
    @classmethod
    def clean_accessories(cls, value: dict | None) -> dict | None:
        return _clean_accessories(value)


class RepairUpdate(BaseModel):
    repair_date: date | None = None
    problem: str | None = None
    repair_vendor: str | None = None
    repair_cost: Decimal | None = Field(default=None, ge=0)
    remarks: str | None = None

    @field_validator("repair_date")
    @classmethod
    def repair_date_not_future(cls, value: date | None) -> date | None:
        return _reject_future_date(value, "Repair date")


class DumpRequest(BaseModel):
    # Condition check with photos taken for this step (plan item 5).
    inspection_id: int | None = None
    # IT Admin only: why the photos cannot be provided. The step then goes ahead without them and the
    # override is recorded with the person, time, stage and this reason.
    photo_override_reason: str | None = Field(default=None, max_length=500)
    asset_id: int
    dump_date: date
    reason: str
    # None keeps the asset's current condition.
    condition: AssetCondition | None = None
    remarks: str | None = None

    @field_validator("condition", mode="before")
    @classmethod
    def blank_condition(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("dump_date")
    @classmethod
    def dump_date_not_future(cls, value: date) -> date:
        return _reject_future_date(value, "Dump date")

    @field_validator("reason")
    @classmethod
    def dump_reason_required(cls, value: str) -> str:
        return _required_text(value, "Reason")


def _required_text(value: str, label: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ValueError(f"{label} is required")
    return text


def _optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    return value.strip() or None


class LostRequest(BaseModel):
    asset_id: int
    lost_date: date
    reason: str
    remarks: str | None = None

    @field_validator("lost_date")
    @classmethod
    def lost_date_not_future(cls, value: date) -> date:
        return _reject_future_date(value, "Lost date")

    @field_validator("reason")
    @classmethod
    def lost_reason_required(cls, value: str) -> str:
        return _required_text(value, "Reason")

    @field_validator("remarks")
    @classmethod
    def lost_remarks_trimmed(cls, value: str | None) -> str | None:
        return _optional_text(value)


class FoundRequest(BaseModel):
    asset_id: int
    found_date: date
    # Why the asset is being marked found (where and how it turned up). Required.
    reason: str | None = Field(default=None, max_length=1000)
    condition: Literal["New", "Refurbished", "Fair", "Damaged", "Beyond Repair", "Obsolete"] | None = None
    remarks: str | None = None

    @field_validator("condition", mode="before")
    @classmethod
    def blank_condition(cls, value: object) -> object:
        if value == "":
            return None
        return value

    @field_validator("found_date")
    @classmethod
    def found_date_not_future(cls, value: date) -> date:
        return _reject_future_date(value, "Found date")

    @field_validator("remarks")
    @classmethod
    def found_remarks_trimmed(cls, value: str | None) -> str | None:
        return _optional_text(value)


class AssignmentOut(BaseModel):
    id: int
    assignment_code: str
    asset_id: int
    asset_code: str
    asset_type_name: str | None = None
    brand: str
    model: str
    assignment_kind: str = "employee"
    team_department: str | None = None
    employee_id: int | None = None
    employee_code: str | None = None
    employee_name: str | None = None
    members: list[AssignmentMemberOut] = []
    assigned_date: date
    returned_date: date | None = None
    assigned_by: str | None = None
    condition: str | None = None
    remarks: str | None = None
    accessories: dict[str, bool] | None = None
    is_current: bool


class ReturnOut(BaseModel):
    id: int
    asset_id: int
    asset_code: str
    employee_id: int | None = None
    employee_name: str
    team_department: str | None = None
    return_date: date
    condition: str | None = None
    accessories: dict[str, Any] | None = None
    missing_accessories: list[str] = []
    unexpected_accessories: list[str] = []
    remarks: str | None = None


class RepairOut(BaseModel):
    id: int
    asset_id: int
    asset_code: str
    brand: str
    model: str
    repair_date: date
    problem: str
    repair_vendor: str | None = None
    repair_cost: Decimal | None = None
    returned_date: date | None = None
    status: str
    previous_status: str | None = None
    remarks: str | None = None
    issued_accessories: dict[str, bool] | None = None
