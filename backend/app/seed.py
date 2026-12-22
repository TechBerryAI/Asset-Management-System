import secrets
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.identity import normalize_email
from app.core.passwords import password_problem
from app.core.security import hash_password
from app.models.asset import Asset, AssetAssignment, AssetSpecification, AssetType
from app.models.employee import Employee
from app.models.user import User
from app.models.vendor import Vendor
from app.services.history import append_history

# Unique asset types (duplicates from source list removed)
ASSET_TYPES = [
    ("HDD", "HARD DISK"),
    ("PWRCABLE", "POWER CABLE"),
    ("HDMITV", "HDMI CABLE TV"),
    ("R45", "R45 CABLE"),
    ("TEL", "TELEPHONE"),
    ("MOBILE", "Mobile Phone"),
    ("PRINTER", "Printer"),
    ("CAMERA", "Camera"),
    ("TV", "TV"),
    ("SERVER", "Server"),
    ("DLINKCAT", "D LINK CABLE CAT"),
    ("NETCABLE", "NET CABLE"),
    ("RAM", "RAM"),
    ("CHARGE", "CHARGE"),
    ("MONITOR", "monitor"),
    ("KEYBD", "KEYBOARD"),
    ("DOORLOCK", "MAIN DOOR LOCK"),
    ("ADAPTER", "Adapter"),
    ("TVFITBOX", "TV FITING BOX"),
    ("PS2PIN", "POWER SUPPLY 2 PIN"),
    ("PS3PIN", "POWER SUPPLY 3 PIN"),
    ("VGA", "VGA CABLE"),
    ("SSD", "SSD"),
    ("JIOBOX", "JIO SET BOX"),
    ("ROUTER", "ROUTER"),
    ("PSUGEN", "POWER SUPPLY ()"),
    ("MOUSE", "mouse"),
    ("SPKTV", "speaker (tv)"),
    ("POESW", "PoE Switch"),
    ("MSOFFPP", "Mircosoft office pp"),
    ("LAPBATT", "laptop battery"),
    ("PSU", "power supply"),
    ("CPUFAN", "cpu fan"),
    ("TPLINKADP", "TP LINK NETWORK ADAPTER"),
    ("DVDWR", "DVD WRITER"),
    ("WIFIUSB", "WIFI ADAPTER USB"),
    ("WIN10PRO", "windows 10 pro"),
    ("DLINKPP", "D LINK 24 PORT PATCH PANEL"),
    ("BLUESPK", "blue speaker"),
    ("CART2PK", "cartridges 2 pack"),
    ("CPU", "CPU"),
    ("LAPTOP", "Laptop"),
    ("DESKTOP", "Desktop"),
    ("OTHER", "Other"),
]

# Default expected useful life (years). Applied only when the seed creates a type,
# so an admin's later change or clearing is never overwritten.
# Existing databases receive empty values once via sql/default_useful_life.sql
# and sql/default_useful_life_v2.sql. Keep both lists in step with this map.
# 5 years: computers, storage, servers, printers, cameras, network gear, PC power
# supplies, and set-top boxes. 7 years: displays and desk phones. 3 years: phones,
# chargers, keyboards, and mice. 2 years: laptop batteries.
# Cables, licenses, cartridges, and parts without a standard life stay empty.
DEFAULT_USEFUL_LIFE_YEARS = {
    "LAPTOP": Decimal("5.00"),
    "DESKTOP": Decimal("5.00"),
    "CPU": Decimal("5.00"),
    "SERVER": Decimal("5.00"),
    "RAM": Decimal("5.00"),
    "HDD": Decimal("5.00"),
    "SSD": Decimal("5.00"),
    "DVDWR": Decimal("5.00"),
    "PRINTER": Decimal("5.00"),
    "CAMERA": Decimal("5.00"),
    "MONITOR": Decimal("7.00"),
    "TV": Decimal("7.00"),
    "TEL": Decimal("7.00"),
    "KEYBD": Decimal("3.00"),
    "MOUSE": Decimal("3.00"),
    "MOBILE": Decimal("3.00"),
    "CHARGE": Decimal("3.00"),
    "ROUTER": Decimal("5.00"),
    "WIFIUSB": Decimal("5.00"),
    "TPLINKADP": Decimal("5.00"),
    "PSU": Decimal("5.00"),
    "JIOBOX": Decimal("5.00"),
    "LAPBATT": Decimal("2.00"),
}

# Consumables start with lifecycle tracking off: no age, expected life or value checks.
# Applied only when the seed creates a type. Existing databases receive the same
# list once via sql/health_tracking.sql. Keep both lists in step.
DEFAULT_UNTRACKED_TYPES = frozenset(
    {
        "PWRCABLE",
        "HDMITV",
        "R45",
        "DLINKCAT",
        "NETCABLE",
        "VGA",
        "ADAPTER",
        "CHARGE",
        "PS2PIN",
        "PS3PIN",
        "PSUGEN",
        "PSU",
        "MSOFFPP",
        "WIN10PRO",
        "DOORLOCK",
        "CART2PK",
        "TVFITBOX",
        "POESW",
    }
)

RETIRED_TYPE_MERGES = (
    ("ADAPTER", "Adapter", ("ADAC5V", "ADAC12")),
    ("CHARGE", "CHARGE", ("LENVCHG",)),
    ("MOUSE", "mouse", ("MOUSEWL",)),
)


def _new_asset_type(code: str, name: str) -> AssetType:
    tracked = code not in DEFAULT_UNTRACKED_TYPES
    return AssetType(
        code=code,
        name=name,
        is_active=True,
        # Untracked types do not use a useful life. Storing one would look active and then be ignored.
        useful_life_years=DEFAULT_USEFUL_LIFE_YEARS.get(code) if tracked else None,
        track_lifecycle=tracked,
    )


def _merge_retired_asset_types(db: Session) -> None:
    for keep_code, keep_name, old_codes in RETIRED_TYPE_MERGES:
        keep = db.query(AssetType).filter(AssetType.code == keep_code).first()
        if keep is None:
            keep = _new_asset_type(keep_code, keep_name)
            db.add(keep)
            db.flush()
        else:
            keep.is_active = True
            if keep_code == "ADAPTER":
                keep.name = keep_name
        for old_code in old_codes:
            old = db.query(AssetType).filter(AssetType.code == old_code).first()
            if old is None:
                continue
            db.query(Asset).filter(Asset.asset_type_id == old.id).update(
                {Asset.asset_type_id: keep.id},
                synchronize_session=False,
            )
            db.delete(old)
    db.flush()


def _ensure_first_admin(db: Session, email: str, password: str) -> None:
    """Create the bootstrap Admin only on a database that has no Admin at all.

    A deleted or renamed bootstrap account is never recreated, so ADMIN_EMAIL and
    ADMIN_PASSWORD cannot reopen a way in later. Without ADMIN_PASSWORD a random
    temporary password is printed once.
    """
    email = normalize_email(email)
    if not email:
        return
    if db.query(User).filter(User.role == "Admin").first():
        return
    if db.query(User).filter(func.lower(User.email) == email).first():
        return
    temporary = not password
    if temporary:
        password = secrets.token_urlsafe(12)
        while password_problem(password, email):
            password = secrets.token_urlsafe(12)
    else:
        problem = password_problem(password, email)
        if problem:
            print(f"[seed] Admin account was not created: {problem}")
            return
    db.add(
        User(
            email=email,
            full_name="Unmesh Tari" if email.startswith("unmesh.tari@") else "Admin",
            hashed_password=hash_password(password),
            role="Admin",
            permissions={},
            is_active=True,
        )
    )
    if temporary:
        print(
            f"[seed] Created Admin {email} with temporary password: {password}\n"
            "[seed] Sign in and change it in Settings. It is not shown again."
        )


def _correct_poe_switch_type(db: Session) -> None:
    """Stock records stored this type as pope switch / POPESW."""
    misspelled = db.query(AssetType).filter(AssetType.code == "POPESW").first()
    correct = db.query(AssetType).filter(AssetType.code == "POESW").first()
    if misspelled is not None and correct is None:
        misspelled.code = "POESW"
        misspelled.name = "PoE Switch"
        correct = misspelled
    elif misspelled is not None and correct is not None:
        db.query(Asset).filter(Asset.asset_type_id == misspelled.id).update(
            {Asset.asset_type_id: correct.id},
            synchronize_session=False,
        )
        misspelled.is_active = False
    if correct is not None and correct.name.strip().lower() in {"pope switch", "poe switch"}:
        correct.name = "PoE Switch"


def run_seed(db: Session, with_demo: bool | None = None) -> None:
    settings = get_settings()
    if with_demo is None:
        with_demo = settings.seed_demo_data

    _ensure_first_admin(db, settings.admin_email, settings.admin_password)

    _correct_poe_switch_type(db)
    db.flush()

    for code, name in ASSET_TYPES:
        if not db.query(AssetType).filter(AssetType.code == code).first():
            db.add(_new_asset_type(code, name))
    # The session does not autoflush: write the new types first, or the merge below
    # cannot see a type added just now and adds it a second time on a fresh database.
    db.flush()

    _merge_retired_asset_types(db)
    db.commit()

    # Employees come from the app or from an Admin running `python -m app.import_employees`.
    # Startup never reads the HR spreadsheet, so it can never overwrite edits made in the app.

    if with_demo and db.query(Employee).count() == 0:
        _seed_demo(db)


def _seed_demo(db: Session) -> None:
    today = date.today()
    employees = [
        Employee(
            employee_code="EMP00125",
            name="Rahul Sharma",
            email="rahul.sharma@company.com",
            department="Development",
            designation="Software Engineer",
            location="Mumbai",
            joining_date=today - timedelta(days=400),
            status="Active",
        ),
        Employee(
            employee_code="EMP00148",
            name="Priya Shah",
            email="priya.shah@company.com",
            department="Development",
            designation="Senior Engineer",
            location="Mumbai",
            joining_date=today - timedelta(days=800),
            status="Active",
        ),
        Employee(
            employee_code="EMP00201",
            name="Amit Kumar",
            email="amit.kumar@company.com",
            department="IT Support",
            designation="IT Executive",
            location="Pune",
            joining_date=today - timedelta(days=200),
            status="Active",
        ),
    ]
    db.add_all(employees)

    vendor = Vendor(
        vendor_code="VEN-001",
        name="ABC Technologies",
        contact_person="Rajesh Kumar",
        email="rajesh@abctech.com",
        phone="9876543210",
        address="Mumbai",
        gst_number="27AAAAA0000A1Z5",
        status="Active",
    )
    db.add(vendor)
    db.flush()

    types = {t.code: t for t in db.query(AssetType).all()}
    # Demo uses a few common types if present
    lap = types.get("LAP") or types.get("CPU") or next(iter(types.values()))
    mon = types.get("MONITOR") or types.get("MON") or lap
    mou = types.get("MOUSE") or types.get("MOU") or lap
    key = types.get("KEYBD") or types.get("KEY") or lap

    demo_assets = [
        ("AST-LAP-00045", lap, "Dell", "Latitude 5440", "DL123456", Decimal("72000"), "AVAILABLE"),
        ("AST-MON-00023", mon, "Dell", '24" Monitor', "MN998877", Decimal("15000"), "AVAILABLE"),
        ("AST-MOU-00125", mou, "Logitech", "M331", "MO445566", Decimal("800"), "AVAILABLE"),
        ("AST-LAP-00032", lap, "HP", "EliteBook 840", "HP778899", Decimal("85000"), "UNDER_REPAIR"),
        ("AST-KEY-00010", key, "Logitech", "K380", "KB112233", Decimal("2500"), "AVAILABLE"),
    ]

    created: list[Asset] = []
    for code, atype, brand, model, serial, cost, status in demo_assets:
        asset = Asset(
            asset_code=code,
            asset_type_id=atype.id,
            vendor_id=vendor.id,
            brand=brand,
            model=model,
            serial_number=serial,
            purchase_date=today - timedelta(days=30),
            purchase_cost=cost,
            received_date=today - timedelta(days=25),
            location="Mumbai Office",
            status=status,
            condition="Refurbished",
        )
        db.add(asset)
        db.flush()
        if atype.code in ("LAP", "LAPTOP", "CPU"):
            db.add(
                AssetSpecification(
                    asset_id=asset.id,
                    processor="Intel Core i5-1345U",
                    generation="13th Gen",
                    ram="16 GB",
                    storage="512 GB",
                    storage_type="NVMe SSD",
                    gpu="Intel Iris Xe",
                    operating_system="Windows 11 Pro",
                )
            )
        elif atype.code in ("MONITOR", "MON"):
            db.add(
                AssetSpecification(
                    asset_id=asset.id,
                    screen_size="24 inch",
                    resolution="1920x1080",
                    panel_type="IPS",
                )
            )
        elif atype.code in ("MOUSE", "MOU"):
            db.add(AssetSpecification(asset_id=asset.id, connection_type="Wireless"))
        elif atype.code in ("KEYBD", "KEY"):
            db.add(AssetSpecification(asset_id=asset.id, connection_type="Bluetooth"))

        append_history(
            db,
            asset_id=asset.id,
            action="PURCHASED",
            description=f"Purchased from {vendor.name}",
            performed_by="IT Admin",
        )
        append_history(
            db,
            asset_id=asset.id,
            action="RECEIVED",
            description="Received into inventory",
            performed_by="IT Admin",
        )
        append_history(
            db,
            asset_id=asset.id,
            action="ADDED_TO_INVENTORY",
            description="Added to available inventory",
            performed_by="IT Admin",
        )
        created.append(asset)

    rahul = employees[0]
    for asset in created[:3]:
        db.add(
            AssetAssignment(
                assignment_code=f"ASN-{asset.id:05d}",
                asset_id=asset.id,
                employee_id=rahul.id,
                assigned_date=today - timedelta(days=5),
                assigned_by="IT Admin",
                condition="Refurbished",
                remarks="Demo assignment",
            )
        )
        asset.status = "ASSIGNED"
        append_history(
            db,
            asset_id=asset.id,
            action="ASSIGNED",
            description=f"Assigned to {rahul.name} ({rahul.employee_code})",
            performed_by="IT Admin",
            to_employee_id=rahul.id,
        )

    repair_asset = created[3]
    append_history(
        db,
        asset_id=repair_asset.id,
        action="SENT_FOR_REPAIR",
        description="Sent for repair: Laptop not charging",
        performed_by="IT Admin",
    )

    db.commit()
