from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import hash_password
from app.models.asset import Asset, AssetCategory, AssetLifecycleEvent, Attachment, AuditLog, Notification, StatusHistory
from app.models.budget import BudgetLineItem, BudgetPlan
from app.models.core import Department, Location, Role, SystemSetting, User, Vendor
from app.models.operations import AssetMovement, InventoryTransaction, MaintenanceTicket, MaintenanceUpdate
from app.models.service_history import ServiceEvent, ServiceEventPart
from app.models.spare_parts import SpareCategory, SparePart, SpareStockTransaction
from app.services.qr_service import build_qr_payload, ensure_asset_qr_file


NEW_ASSET_SPECS = [
    {
        "s_no": 1,
        "name": "HP ProBook 440 G4",
        "asset_id": "CMRL-LAPTOP-001",
        "serial_number": "D747TR4G1",
        "mfg": "HP",
        "model": "ProBook 440 G4",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 10",
        "emp_id": "ARMTECH",
        "user": "VETRIVEL",
        "dsgn": "TECH ENGG.",
        "dept": "IT",
        "workstation": "26",
        "location": "HQ-2F",
        "monitor": None,
        "printer": None,
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-HPE",
        "purchase_cost": 72000,
        "days_ago": 720,
        "warranty_days": 375,
    },
    {
        "s_no": 2,
        "name": "HP ProBook 440 G4",
        "asset_id": "CMRL-LAPTOP-002",
        "serial_number": "D747TR4G2",
        "mfg": "HP",
        "model": "ProBook 440 G4",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 10",
        "emp_id": "1265",
        "user": "SAKTHIVEERAVEL (TEMP*)",
        "dsgn": "SE",
        "dept": "OPERATION",
        "workstation": "65",
        "location": "HQ-6F",
        "monitor": "DELL - LK-32SUII",
        "printer": None,
        "remark": "TEMP* GIVEN",
        "status": "WORKING",
        "vendor": "VND-HPE",
        "purchase_cost": 72000,
        "days_ago": 700,
        "warranty_days": 395,
    },
    {
        "s_no": 3,
        "name": "HP PROBOOK 440 G6",
        "asset_id": "CMRL-LAPTOP-003",
        "serial_number": "D747TR4G3",
        "mfg": "HP",
        "model": "ProBook 440 G6",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 10",
        "emp_id": None,
        "user": "IT STOCK",
        "dsgn": None,
        "dept": "IT",
        "workstation": None,
        "location": "HQ-2F-STR",
        "monitor": None,
        "printer": None,
        "remark": "STORE S17",
        "status": "IN_STORE",
        "vendor": "VND-HPE",
        "purchase_cost": 76000,
        "days_ago": 480,
        "warranty_days": 615,
    },
    {
        "s_no": 4,
        "name": "HP PROBOOK 440 G6",
        "asset_id": "CMRL-LAPTOP-004",
        "serial_number": "D747TR4G4",
        "mfg": "HP",
        "model": "ProBook 440 G6",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 10",
        "emp_id": "BARATH IT",
        "user": "SUJITH",
        "dsgn": "SUPPORT ENGINEER",
        "dept": "IT",
        "workstation": "98",
        "location": "DEPOT-IT",
        "monitor": None,
        "printer": "HP LJ 126NW",
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-HPE",
        "purchase_cost": 76000,
        "days_ago": 450,
        "warranty_days": 645,
    },
    {
        "s_no": 5,
        "name": "HP ProBook 380 G6",
        "asset_id": "CMRL-LAPTOP-005",
        "serial_number": "D747TR4G5",
        "mfg": "HP",
        "model": "ProBook 380 G6",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 10",
        "emp_id": None,
        "user": None,
        "dsgn": None,
        "dept": "IT",
        "workstation": None,
        "location": "HQ-2F-STR",
        "monitor": None,
        "printer": None,
        "remark": None,
        "status": "IN_STORE",
        "vendor": "VND-HPE",
        "purchase_cost": 71000,
        "days_ago": 520,
        "warranty_days": 575,
    },
    {
        "s_no": 6,
        "name": "HP PROBOOK 430 G8",
        "asset_id": "CMRL-LAPTOP-006",
        "serial_number": "D747TR4G6",
        "mfg": "HP",
        "model": "ProBook 430 G8",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "CIEL",
        "user": "VISHWA",
        "dsgn": "APPRENTICE",
        "dept": "IT",
        "workstation": "12",
        "location": "HQ-4F",
        "monitor": None,
        "printer": None,
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-HPE",
        "purchase_cost": 82000,
        "days_ago": 310,
        "warranty_days": 785,
    },
    {
        "s_no": 7,
        "name": "HP PROBOOK 430 G8",
        "asset_id": "CMRL-LAPTOP-007",
        "serial_number": "D747TR4G7",
        "mfg": "HP",
        "model": "ProBook 430 G8",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": None,
        "user": "SCRAP",
        "dsgn": None,
        "dept": "IT",
        "workstation": None,
        "location": "HQ-SCRAP",
        "monitor": None,
        "printer": None,
        "remark": "SCRAP ROOM",
        "status": "RETIRED",
        "vendor": "VND-HPE",
        "purchase_cost": 82000,
        "days_ago": 920,
        "warranty_days": -180,
    },
    {
        "s_no": 8,
        "name": "DELL VOSTRO 14 440",
        "asset_id": "CMRL-LAPTOP-008",
        "serial_number": "D747TR4G8",
        "mfg": "Dell",
        "model": "Vostro 14 440",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "1586",
        "user": "RATHNAVELAN C",
        "dsgn": "DM",
        "dept": "ARCH",
        "workstation": "32",
        "location": "HQ-2F",
        "monitor": None,
        "printer": "HP LJ 126NW",
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-DEL",
        "purchase_cost": 78000,
        "days_ago": 290,
        "warranty_days": 805,
    },
    {
        "s_no": 9,
        "name": "HP ProBook 440 G4",
        "asset_id": "CMRL-LAPTOP-009",
        "serial_number": "D747TR4G9",
        "mfg": "HP",
        "model": "ProBook 440 G4",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": None,
        "user": "SCRAP",
        "dsgn": None,
        "dept": "IT",
        "workstation": None,
        "location": "HQ-SCRAP",
        "monitor": None,
        "printer": None,
        "remark": "SCRAP ROOM",
        "status": "RETIRED",
        "vendor": "VND-HPE",
        "purchase_cost": 69000,
        "days_ago": 1150,
        "warranty_days": -420,
    },
    {
        "s_no": 10,
        "name": "HP PAVILLION GAMING-15",
        "asset_id": "CMRL-LAPTOP-010",
        "serial_number": "D747TR4G10",
        "mfg": "HP",
        "model": "Pavilion Gaming-15",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": None,
        "user": "SCRAP",
        "dsgn": None,
        "dept": "IT",
        "workstation": None,
        "location": "HQ-SCRAP",
        "monitor": None,
        "printer": None,
        "remark": "SCRAP ROOM",
        "status": "RETIRED",
        "vendor": "VND-HPE",
        "purchase_cost": 89000,
        "days_ago": 960,
        "warranty_days": -230,
    },
    {
        "s_no": 11,
        "name": "HP PAVILLION GAMING-15",
        "asset_id": "CMRL-LAPTOP-011",
        "serial_number": "D747TR4G11",
        "mfg": "HP",
        "model": "Pavilion Gaming-15",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "1678",
        "user": "SHARMILA BANU",
        "dsgn": "SR.TECH",
        "dept": "IT",
        "workstation": "68",
        "location": "HQ-4F",
        "monitor": "ACER - QWE003391915",
        "printer": None,
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-HPE",
        "purchase_cost": 89000,
        "days_ago": 260,
        "warranty_days": 835,
    },
    {
        "s_no": 12,
        "name": "HP PAVILLION GAMING-15",
        "asset_id": "CMRL-LAPTOP-012",
        "serial_number": "D747TR4G12",
        "mfg": "HP",
        "model": "Pavilion Gaming-15",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": None,
        "user": "SCRAP",
        "dsgn": None,
        "dept": "IT",
        "workstation": None,
        "location": "HQ-SCRAP",
        "monitor": None,
        "printer": None,
        "remark": "SCRAP ROOM",
        "status": "RETIRED",
        "vendor": "VND-HPE",
        "purchase_cost": 89000,
        "days_ago": 940,
        "warranty_days": -210,
    },
    {
        "s_no": 13,
        "name": "HP PAVILLION GAMING-15",
        "asset_id": "CMRL-LAPTOP-013",
        "serial_number": "D747TR4G13",
        "mfg": "HP",
        "model": "Pavilion Gaming-15",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "1358",
        "user": "VALARMATHI",
        "dsgn": "TYPIST",
        "dept": "HR",
        "workstation": "54",
        "location": "HQ-1F",
        "monitor": None,
        "printer": None,
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-HPE",
        "purchase_cost": 89000,
        "days_ago": 240,
        "warranty_days": 855,
    },
    {
        "s_no": 14,
        "name": "LENOVO THINKPAD",
        "asset_id": "CMRL-LAPTOP-014",
        "serial_number": "D747TR4G14",
        "mfg": "Lenovo",
        "model": "ThinkPad",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "1585",
        "user": "IT STOCK",
        "dsgn": None,
        "dept": "IT",
        "workstation": None,
        "location": "HQ-2F-STR",
        "monitor": None,
        "printer": None,
        "remark": "STORE S17",
        "status": "IN_STORE",
        "vendor": "VND-LEN",
        "purchase_cost": 92000,
        "days_ago": 180,
        "warranty_days": 915,
    },
    {
        "s_no": 15,
        "name": "DELL Inspiron15- 5501",
        "asset_id": "CMRL-LAPTOP-015",
        "serial_number": "D747TR4G15",
        "mfg": "Dell",
        "model": "Inspiron 15 5501",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "1765",
        "user": "ARUL RADHA (TEMP*)",
        "dsgn": "SE",
        "dept": "OPERATION",
        "workstation": "23",
        "location": "HQ-6F",
        "monitor": None,
        "printer": None,
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-DEL",
        "purchase_cost": 85000,
        "days_ago": 210,
        "warranty_days": 885,
    },
    {
        "s_no": 16,
        "name": "DELL Inspiron15- 5502",
        "asset_id": "CMRL-LAPTOP-016",
        "serial_number": "D747TR4G16",
        "mfg": "Dell",
        "model": "Inspiron 15 5502",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "1358",
        "user": "SATHYA SAINATH",
        "dsgn": "MANAGER",
        "dept": "CIVIL",
        "workstation": "38",
        "location": "HQ-3F",
        "monitor": None,
        "printer": "EPSON ECO TANK L6270",
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-DEL",
        "purchase_cost": 86000,
        "days_ago": 190,
        "warranty_days": 905,
    },
    {
        "s_no": 17,
        "name": "DELL Inspiron15- 5503",
        "asset_id": "CMRL-LAPTOP-017",
        "serial_number": "D747TR4G17",
        "mfg": "Dell",
        "model": "Inspiron 15 5503",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "1245",
        "user": "DINAKARAN",
        "dsgn": "DGM",
        "dept": "CIVIL",
        "workstation": "67",
        "location": "HQ-3F",
        "monitor": None,
        "printer": None,
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-DEL",
        "purchase_cost": 88000,
        "days_ago": 160,
        "warranty_days": 935,
    },
    {
        "s_no": 18,
        "name": "HP 348 G4 Notebook",
        "asset_id": "CMRL-LAPTOP-018",
        "serial_number": "D747TR4G18",
        "mfg": "HP",
        "model": "348 G4 Notebook",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "1489",
        "user": "THIVAKAR RAJ",
        "dsgn": "ADGM",
        "dept": "IT",
        "workstation": "12",
        "location": "HQ-4F",
        "monitor": None,
        "printer": None,
        "remark": "RETAINED",
        "status": "WORKING",
        "vendor": "VND-HPE",
        "purchase_cost": 74000,
        "days_ago": 410,
        "warranty_days": 685,
    },
    {
        "s_no": 19,
        "name": "HP ELITEBOOK 640 G10",
        "asset_id": "CMRL-LAPTOP-019",
        "serial_number": "D747TR4G19",
        "mfg": "HP",
        "model": "EliteBook 640 G10",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": "JOHNSON",
        "user": "VIGNESH",
        "dsgn": "NETWORK ENGG.",
        "dept": "IT",
        "workstation": "2",
        "location": "HQ-12F",
        "monitor": "HP ELITE - 12845271R5X",
        "printer": None,
        "remark": None,
        "status": "WORKING",
        "vendor": "VND-HPE",
        "purchase_cost": 115000,
        "days_ago": 80,
        "warranty_days": 1015,
    },
    {
        "s_no": 20,
        "name": "HP ELITEBOOK 640 G10",
        "asset_id": "CMRL-LAPTOP-020",
        "serial_number": "D747TR4G20",
        "mfg": "HP",
        "model": "EliteBook 640 G10",
        "ram": "8GB",
        "disk": "250SSD+1TB",
        "cpu": "I7",
        "os": "WIN 11",
        "emp_id": None,
        "user": "SCRAP",
        "dsgn": None,
        "dept": "IT",
        "workstation": None,
        "location": "HQ-SCRAP",
        "monitor": None,
        "printer": None,
        "remark": "SCRAP ROOM",
        "status": "RETIRED",
        "vendor": "VND-HPE",
        "purchase_cost": 115000,
        "days_ago": 980,
        "warranty_days": -275,
    },
]


def seed_demo_data(db: Session, force: bool = False) -> bool:
    """Seeds official CMRL IT asset data into database."""
    # Check if legacy demo data (e.g. CMRL-IT-*) exists in database
    has_legacy = db.query(Asset).filter(Asset.asset_id.like("CMRL-IT-%")).first() is not None
    if has_legacy:
        force = True

    existing_assets = db.query(func.count(Asset.id)).scalar() or 0
    if existing_assets > 0 and not force:
        return False

    if force:
        purge_operational_demo_records(db)

    today = date.today()
    now = datetime.now(timezone.utc)

    # 1. Roles
    role_defs = [
        ("ADMIN", "System Administrator with full access across CMRL ITAM", {"all": True}),
        ("TECHNICIAN", "IT Maintenance Technician handling fault tickets and repairs", {"tickets": True, "repair": True}),
        ("STORE_KEEPER", "HQ Central IT Store Keeper managing inventory, stock-in, issue & returns", {"store": True, "movements": True}),
        ("FINANCE", "Finance & Procurement Officer managing budgets, forecasts, and replacement capex", {"budgets": True, "replacement": True}),
        ("VIEWER", "Management / Viewer with read-only dashboard and reports access", {"readonly": True}),
    ]
    roles: dict[str, Role] = {}
    for name, desc, perms in role_defs:
        r = db.query(Role).filter(Role.name == name).first()
        if not r:
            r = Role(name=name, description=desc, permissions=perms)
            db.add(r)
            db.flush()
        roles[name] = r

    # 2. Departments
    dept_defs = [
        ("IT", "Information Technology", "HQ Enterprise IT, Data Centre, Helpdesk, and Core Network"),
        ("OPERATION", "Operations", "Train Operations, Station Operations & Service Planning Wing"),
        ("ARCH", "Architecture & Design", "Architectural planning, CAD design & station infrastructure"),
        ("HR", "Human Resources", "Human resources, staff recruitment & employee administration"),
        ("CIVIL", "Civil Engineering", "Metro viaduct, tunnel, track & structural engineering design"),
        ("ENG", "Engineering & Systems", "Civil, Electrical, Rolling Stock & Signalling HQ Design Wings"),
        ("TEL", "Telecom & Surveillance", "HQ NOC, CCTV monitoring, access control & IP telephony"),
        ("AFC", "AFC & Revenue Systems", "Fare collection clearinghouse, audit & ticketing backoffice"),
        ("FIN", "Finance, HR & Administration", "Corporate administration, procurement, payroll & executive office"),
    ]
    depts: dict[str, Department] = {}
    for code, name, desc in dept_defs:
        d = db.query(Department).filter(Department.code == code).first()
        if not d:
            d = Department(code=code, name=name, description=desc)
            db.add(d)
            db.flush()
        depts[code] = d

    # 3. Locations
    loc_defs = [
        ("HQ-5F-EXEC", "5F — MD & Executive Boardrooms", "OFFICE", "NONE", 260, 92, 1, "MetroS HQ, 5th Floor West Wing, Nandanam, Chennai", "Managing Director office, Director suites & Boardroom AV/IT"),
        ("HQ-5F-OPS", "5F — Operations & Planning Wing", "OFFICE", "NONE", 740, 92, 2, "MetroS HQ, 5th Floor East Wing, Nandanam, Chennai", "Corporate Operations Planning, Scheduling & MIS Workstations"),
        ("HQ-4F-ENG", "4F — Engineering & Systems Wing", "OFFICE", "NONE", 260, 178, 3, "MetroS HQ, 4th Floor West Wing, Nandanam, Chennai", "CAD, Signalling & Systems Engineering Design Workstations"),
        ("HQ-4F-NOC", "4F — Telecom & Surveillance NOC", "DATA_CENTRE", "NONE", 740, 178, 4, "MetroS HQ, 4th Floor East Wing, Nandanam, Chennai", "HQ Network Operations Centre, Video Wall & Security NVR Hub"),
        ("HQ-3F-ADM", "3F — HR & Corporate Admin Wing", "OFFICE", "NONE", 260, 264, 5, "MetroS HQ, 3rd Floor West Wing, Nandanam, Chennai", "Human Resources, Legal & General Administration Wing"),
        ("HQ-3F-FIN", "3F — Finance & Procurement Wing", "OFFICE", "NONE", 740, 264, 6, "MetroS HQ, 3rd Floor East Wing, Nandanam, Chennai", "Corporate Finance, ERP Billing, Tender & Procurement Wing"),
        ("HQ-2F-HLP", "2F — IT Helpdesk & Repair Lab", "OTHER", "NONE", 260, 350, 7, "MetroS HQ, 2nd Floor West Wing, Nandanam, Chennai", "IT Support Workbench, Diagnostics & Hardware Repair Bay"),
        ("HQ-2F-STR", "2F — HQ Central IT Store (STORE S17)", "CENTRAL_STORE", "NONE", 740, 350, 8, "MetroS HQ, 2nd Floor East Wing, Nandanam, Chennai", "Central Spare IT Asset Buffer & Store S17"),
        ("HQ-GF-SEC", "GF — Reception & Security IT", "OFFICE", "NONE", 260, 436, 9, "MetroS HQ, Ground Floor Lobby, Nandanam, Chennai", "Main Lobby Reception, Visitor Kiosks & Biometric Gate Control"),
        ("HQ-B1-DC", "B1 — MetroS Data Centre Core", "DATA_CENTRE", "NONE", 740, 436, 10, "MetroS HQ, Basement B1 Server Vault, Nandanam, Chennai", "Primary HQ Server Racks, Core Switches, Firewall & Precision UPS"),
        ("HQ-1F", "1ST FL — HR & Admin Wing", "OFFICE", "NONE", 260, 436, 11, "MetroS HQ, 1st Floor, Nandanam, Chennai", "1st Floor Human Resources and Admin"),
        ("HQ-2F", "2ND FL — IT & Architecture", "OFFICE", "NONE", 260, 350, 12, "MetroS HQ, 2nd Floor, Nandanam, Chennai", "2nd Floor IT & Architecture Departments"),
        ("HQ-3F", "3RD FL — Civil Engineering", "OFFICE", "NONE", 740, 264, 13, "MetroS HQ, 3rd Floor, Nandanam, Chennai", "3rd Floor Civil Engineering Wing"),
        ("HQ-4F", "4TH FL — IT & Systems", "OFFICE", "NONE", 260, 178, 14, "MetroS HQ, 4th Floor, Nandanam, Chennai", "4th Floor IT & Systems Wing"),
        ("HQ-6F", "6TH FL — Operations Wing", "OFFICE", "NONE", 740, 92, 15, "MetroS HQ, 6th Floor, Nandanam, Chennai", "6th Floor Train & Station Operations Wing"),
        ("HQ-12F", "12TH FL — Network & Telecom", "DATA_CENTRE", "NONE", 260, 92, 16, "MetroS HQ, 12th Floor, Nandanam, Chennai", "12th Floor Network & Telecom Infrastructure"),
        ("DEPOT-IT", "DEPO — Metro Depot IT", "DEPOT", "NONE", 100, 500, 17, "CMRL Depot IT Facility, Chennai", "Metro Depot Rolling Stock & Maintenance IT Center"),
        ("HQ-SCRAP", "SCRAP ROOM — IT Disposal", "OTHER", "NONE", 900, 500, 18, "MetroS HQ, Decommissioning & Scrap Room", "Obsolete, scrapped & decommissioned IT assets buffer"),
    ]
    locs: dict[str, Location] = {}
    for code, name, ltype, line, mx, my, seq, addr, desc in loc_defs:
        loc = db.query(Location).filter(Location.location_code == code).first()
        if not loc:
            loc = Location(
                location_code=code,
                name=name,
                location_type=ltype,
                metro_line=line,
                map_x=mx,
                map_y=my,
                sequence_order=seq,
                address=addr,
                description=desc,
            )
            db.add(loc)
            db.flush()
        locs[code] = loc

    # 4. Standard Administrative Users
    user_defs = [
        ("CMRL-EMP-1001", "Karthikeyan Natarajan", "admin", "admin@cmrl-itam.local", "CmrlAdmin@2026", "9840010001", "ADMIN", "IT", "HQ-2F-HLP"),
        ("CMRL-EMP-1042", "Meenakshi Sundaram", "tech", "tech@cmrl-itam.local", "CmrlTech@2026", "9840010042", "TECHNICIAN", "IT", "HQ-2F-HLP"),
        ("CMRL-EMP-1055", "Prakash Rajendran", "tech2", "tech2@cmrl-itam.local", "CmrlTech@2026", "9840010055", "TECHNICIAN", "TEL", "HQ-4F-NOC"),
        ("CMRL-EMP-1088", "Lakshmi Narayanan", "store", "store@cmrl-itam.local", "CmrlStore@2026", "9840010088", "STORE_KEEPER", "IT", "HQ-2F-STR"),
        ("CMRL-EMP-1120", "Anitha Venkatesh", "viewer", "viewer@cmrl-itam.local", "CmrlViewer@2026", "9840010120", "VIEWER", "FIN", "HQ-5F-EXEC"),
    ]
    users: dict[str, User] = {}
    for emp_id, full_name, uname, email, raw_pw, phone, rname, dcode, lcode in user_defs:
        u = db.query(User).filter(User.username == uname).first()
        if not u:
            u = User(
                employee_id=emp_id,
                full_name=full_name,
                username=uname,
                email=email,
                password_hash=hash_password(raw_pw),
                phone=phone,
                role_id=roles[rname].id,
                department_id=depts[dcode].id,
                location_id=locs[lcode].id,
                is_active=True,
            )
            db.add(u)
            db.flush()
        users[uname] = u

    # 5. Asset Categories
    cat_defs = [
        ("LAP", "Laptops", "Executive, engineering & staff corporate laptops", 2),
        ("PC", "Desktops & Workstations", "Wing workstations, CAD & ERP office terminals", 2),
        ("SW", "Network Switches", "Floor IDF PoE switches & Data Centre core aggregation switches", 2),
        ("CCTV", "CCTV & NVR Systems", "HQ perimeter & lobby surveillance NVRs & IP dome cameras", 2),
        ("UPS", "UPS & Power Backup", "Data Centre & floor IDF online uninterruptible power supplies", 2),
        ("PRN", "Printers & Scanners", "Wing multifunction network printers & barcode label printers", 1),
        ("SRV", "Enterprise Servers", "MetroS Data Centre application, ERP & backup rack servers", 1),
        ("OTH", "Other IT Equipment", "Next-gen firewalls, boardroom AV & biometric access controllers", 1),
    ]
    cats: dict[str, AssetCategory] = {}
    for code, name, desc, thresh in cat_defs:
        c = db.query(AssetCategory).filter(AssetCategory.code == code).first()
        if not c:
            c = AssetCategory(code=code, name=name, description=desc, low_stock_threshold=thresh)
            db.add(c)
            db.flush()
        cats[code] = c

    # 6. Vendors
    vendor_defs = [
        ("VND-HPE", "Hewlett Packard Enterprise / HP India", "Vikram Subramanian", "hpe-care@hp-partner.example", "044-22205500", "OMR Perungudi, Chennai", "33AAACH7890K1Z4"),
        ("VND-DEL", "Dell Technologies India", "Raghavan Menon", "support@dell-partner.example", "044-22501100", "Guindy Industrial Estate, Chennai", "33AAACD1234F1Z5"),
        ("VND-LEN", "Lenovo India Private Limited", "Arun Kumar", "support@lenovo-cmrl.example", "044-24508800", "Guindy, Chennai", "33AAACL8890M1Z3"),
        ("VND-CIS", "Cisco Systems Enterprise Partner", "Deepak Iyer", "noc@cisco-partner.example", "044-28152200", "Tidel Park, Taramani, Chennai", "33AABCC5678G1Z2"),
        ("VND-HIK", "Hikvision Surveillance Solutions", "Suresh Babu", "service@hik-partner.example", "044-24343300", "Nungambakkam High Rd, Chennai", "33AAACH9012H1Z8"),
        ("VND-APC", "Schneider Electric APC", "Kavitha Krishnan", "apc-care@schneider.example", "044-26214400", "Ambattur Industrial Estate, Chennai", "33AAACS3456J1Z1"),
    ]
    vendors: dict[str, Vendor] = {}
    for code, name, cp, em, ph, addr, gst in vendor_defs:
        v = db.query(Vendor).filter(Vendor.code == code).first()
        if not v:
            v = Vendor(code=code, name=name, contact_person=cp, email=em, phone=ph, address=addr, gst_number=gst)
            db.add(v)
            db.flush()
        vendors[code] = v

    # 7. System Settings
    setting_defs = [
        ("organization_name", "Chennai Metro Rail Limited (CMRL) - Nandanam Head Office", "GENERAL", "Organization display header"),
        ("warranty_alert_days", "30", "ALERTS", "Days before warranty expiry to trigger alert"),
        ("warranty_warning_tiers", "30,60,90", "ALERTS", "Comma-separated warning period tiers in days (e.g. 30,60,90)"),
        ("ticket_sla_hours_critical", "4", "MAINTENANCE", "SLA hours for CRITICAL fault tickets"),
        ("ticket_sla_hours_standard", "48", "MAINTENANCE", "SLA hours for standard fault tickets"),
        ("replacement_max_repair_cost_ratio_pct", "60", "REPLACEMENT", "Max accumulated repair cost % of replacement cost"),
        ("replacement_annual_repair_threshold_pct", "35", "REPLACEMENT", "Max 12-month repair cost % of replacement cost"),
        ("replacement_max_unplanned_repairs", "4", "REPLACEMENT", "Max unplanned repairs before replacement review"),
        ("replacement_max_downtime_hours", "72", "REPLACEMENT", "Max cumulative downtime hours before replacement review"),
        ("replacement_useful_life_years_default", "5", "REPLACEMENT", "Default IT asset useful life in years"),
        ("replacement_cost_inflation_pct", "8", "REPLACEMENT", "Annual hardware replacement cost escalation %"),
        ("high_cost_maintenance_alert_inr", "25000", "ALERTS", "Single service event cost threshold (INR) for alert"),
        ("budget_alert_threshold_pct", "85", "ALERTS", "Budget utilization % threshold for alert"),
        ("alert_scan_interval_minutes", "60", "ALERTS", "Automatic background alert scan interval in minutes (1-1440)"),
        ("transfer_approval_threshold_inr", "100000", "APPROVALS", "Purchase cost threshold (INR) requiring Admin approval for transfers"),
        ("procurement_approval_threshold_inr", "100000", "APPROVALS", "Purchase cost threshold (INR) requiring Admin approval for procurement"),
        ("enforce_budget_dual_control", "false", "APPROVALS", "Require a different user from creator to approve submitted budgets"),
        ("enable_email_notifications", "false", "NOTIFICATIONS", "External email relay toggle (disabled in local mode)"),
        ("enable_sms_notifications", "false", "NOTIFICATIONS", "External SMS gateway toggle (disabled in local mode)"),
    ]
    for k, val, cat, desc in setting_defs:
        if not db.query(SystemSetting).filter(SystemSetting.key == k).first():
            db.add(SystemSetting(key=k, value=val, category=cat, description=desc))

    # 8. Clean up any previous QR codes if directory exists
    qr_dir = settings.qr_path
    if qr_dir.exists():
        for f in qr_dir.glob("*.png"):
            try:
                f.unlink()
            except OSError:
                pass

    # 9. Register the 20 official assets
    assets: dict[str, Asset] = {}
    for spec in NEW_ASSET_SPECS:
        aid = spec["asset_id"]
        cat_code = "LAP"
        mfg = spec["mfg"]
        model = spec["model"]
        sn = spec["serial_number"]
        loc_code = spec["location"]
        dept_code = spec["dept"]
        vnd_code = spec["vendor"]
        status_val = spec["status"]
        cost = spec["purchase_cost"]
        days_ago = spec["days_ago"]
        w_days = spec["warranty_days"]

        # Build comprehensive hardware description
        desc_parts = [
            f"RAM: {spec['ram']}",
            f"Disk: {spec['disk']}",
            f"Processor: {spec['cpu']}",
            f"OS: {spec['os']}",
        ]
        if spec["workstation"]:
            desc_parts.append(f"Workstation: {spec['workstation']}")
        if spec["monitor"]:
            desc_parts.append(f"Add-on Monitor: {spec['monitor']}")
        if spec["printer"]:
            desc_parts.append(f"Add-on Printer: {spec['printer']}")
        description = " | ".join(desc_parts)

        # Build remarks
        rem_parts = []
        if spec["remark"]:
            rem_parts.append(spec["remark"])
        if spec["emp_id"]:
            rem_parts.append(f"Emp ID: {spec['emp_id']}")
        if spec["dsgn"]:
            rem_parts.append(f"Designation: {spec['dsgn']}")
        remarks = " | ".join(rem_parts) if rem_parts else "Official CMRL IT Asset"

        assigned_to = spec["user"] if spec["user"] else None

        p_date = today - timedelta(days=days_ago)
        w_start = p_date
        w_end = today + timedelta(days=w_days)
        qr_img_url = ensure_asset_qr_file(aid, cat_code)

        lc_stage = "DAMAGED" if status_val == "NOT_WORKING" else status_val
        seq = spec["s_no"]
        asset = Asset(
            asset_id=aid,
            name=spec["name"],
            category_id=cats[cat_code].id,
            manufacturer=mfg,
            model=model,
            serial_number=sn,
            purchase_date=p_date,
            purchase_cost=Decimal(str(cost)),
            warranty_start=w_start,
            warranty_end=w_end,
            warranty_provider=vendors[vnd_code].name,
            warranty_type="OEM_ONSITE" if cost >= 100000 else "CARRY_IN",
            warranty_coverage="Hardware parts, labor & next-business-day support",
            warranty_contact=f"{vendors[vnd_code].contact_person} ({vendors[vnd_code].phone})",
            vendor_id=vendors[vnd_code].id,
            location_id=locs[loc_code].id,
            department_id=depts[dept_code].id if dept_code in depts else depts["IT"].id,
            assigned_to_name=assigned_to,
            status=status_val,
            lifecycle_stage=lc_stage,
            procurement_request_date=p_date - timedelta(days=14),
            purchase_order_ref=f"CMRL-PO-{p_date.year}-{seq:03d}",
            requisition_number=f"REQ-HQ-{cat_code}-{seq:03d}",
            received_date=p_date,
            receiving_inspector="Lakshmi Narayanan",
            commissioning_date=p_date + timedelta(days=2) if status_val != "IN_STORE" else None,
            deployment_date=p_date + timedelta(days=3) if status_val in {"WORKING", "NOT_WORKING", "UNDER_REPAIR"} else None,
            retirement_date=(today - timedelta(days=15)) if status_val == "RETIRED" else None,
            retirement_reason="End-of-life decommissioned and marked for HQ e-waste disposal" if status_val == "RETIRED" else None,
            retirement_approved_by=users["admin"].id if status_val == "RETIRED" else None,
            description=description,
            remarks=remarks,
            qr_code_data=build_qr_payload(aid),
            qr_image_path=qr_img_url,
            created_by=users["admin"].id,
            created_at=now - timedelta(days=min(days_ago, 180)),
        )
        db.add(asset)
        db.flush()
        assets[aid] = asset

        # Build realistic Asset Journey & Lifecycle history
        reg_time = now - timedelta(days=min(days_ago, 120), hours=4)
        db.add(
            AssetLifecycleEvent(
                asset_id=asset.id,
                previous_stage=None,
                new_stage="RECEIVED",
                location_id=locs["HQ-2F-STR"].id,
                location_name=locs["HQ-2F-STR"].name,
                actor_id=users["store"].id,
                actor_name=users["store"].full_name,
                approved_by_id=users["store"].id,
                approved_by_name=users["store"].full_name,
                approval_status="COMPLETED",
                reference_number=asset.purchase_order_ref,
                remarks="Received & inspected at 2F Central IT Store",
                event_at=reg_time - timedelta(hours=2),
            )
        )
        db.add(
            AssetLifecycleEvent(
                asset_id=asset.id,
                previous_stage="RECEIVED",
                new_stage="IN_STORE",
                location_id=locs["HQ-2F-STR"].id,
                location_name=locs["HQ-2F-STR"].name,
                actor_id=users["store"].id,
                actor_name=users["store"].full_name,
                approval_status="COMPLETED",
                remarks="Registered into CMRL Nandanam HQ Central IT Store",
                event_at=reg_time,
            )
        )
        if lc_stage != "IN_STORE":
            db.add(
                AssetLifecycleEvent(
                    asset_id=asset.id,
                    previous_stage="IN_STORE",
                    new_stage=lc_stage,
                    location_id=locs[loc_code].id,
                    location_name=locs[loc_code].name,
                    custodian_name=assigned_to,
                    actor_id=users["admin"].id,
                    actor_name=users["admin"].full_name,
                    approval_status="COMPLETED",
                    remarks=f"Deployed and active in stage {lc_stage} at {locs[loc_code].name}",
                    event_at=reg_time + timedelta(days=2),
                )
            )

        # Status History / Asset Journey
        db.add(
            StatusHistory(
                asset_id=asset.id,
                previous_status=None,
                new_status="IN_STORE",
                changed_by=users["store"].id,
                remarks="Registered into CMRL Central IT Store (STORE S17)",
                changed_at=reg_time,
            )
        )
        if status_val == "WORKING":
            db.add(
                StatusHistory(
                    asset_id=asset.id,
                    previous_status="IN_STORE",
                    new_status="WORKING",
                    changed_by=users["store"].id,
                    remarks=f"Issued to {assigned_to} at {locs[loc_code].name}",
                    changed_at=reg_time + timedelta(days=2),
                )
            )
        elif status_val == "RETIRED":
            db.add(
                StatusHistory(
                    asset_id=asset.id,
                    previous_status="IN_STORE",
                    new_status="RETIRED",
                    changed_by=users["admin"].id,
                    remarks="Decommissioned and transferred to Scrap Room",
                    changed_at=reg_time + timedelta(days=10),
                )
            )

    # 10. Operational Maintenance Tickets
    ticket_specs = [
        ("CMRL-TKT-0001", "CMRL-LAPTOP-002", "Peripheral Config", "Secondary Dell monitor LK-32SUII calibration for 6F Operations station.", "LOW", "RESOLVED", "admin", "tech", 5, -20, "Configured dual display and HDMI audio output."),
        ("CMRL-TKT-0002", "CMRL-LAPTOP-007", "Hardware Scrap Inspection", "Motherboard and screen damage verified; asset approved for scrap room transfer.", "MEDIUM", "CLOSED", "store", "tech2", 15, -120, "Hardware decommission approved and archived."),
        ("CMRL-TKT-0003", "CMRL-LAPTOP-011", "Display / Monitor", "Acer external monitor driver update on 4th floor IT workstation 68.", "LOW", "RESOLVED", "tech", "tech", 8, -48, "Display driver updated and tested with Acer monitor."),
    ]
    for tnum, aid, fcat, desc, prio, tstatus, rep_u, ass_u, days_ago, due_offset_hrs, res_sum in ticket_specs:
        asset = assets[aid]
        rep_dt = now - timedelta(days=days_ago)
        due_dt = now + timedelta(hours=due_offset_hrs)
        resolved_dt = now - timedelta(days=max(days_ago - 1, 1))

        tkt = MaintenanceTicket(
            ticket_number=tnum,
            asset_id=asset.id,
            location_id=asset.location_id,
            fault_category=fcat,
            description=desc,
            priority=prio,
            status=tstatus,
            reported_by=users[rep_u].id,
            assigned_to=users[ass_u].id if ass_u else None,
            reported_at=rep_dt,
            due_date=due_dt,
            resolved_at=resolved_dt,
            closed_at=resolved_dt if tstatus == "CLOSED" else None,
            resolution_summary=res_sum,
            remarks="Operational maintenance log",
        )
        db.add(tkt)
        db.flush()

        db.add(
            MaintenanceUpdate(
                ticket_id=tkt.id,
                updated_by=users[rep_u].id,
                previous_status=None,
                new_status="OPEN",
                repair_notes=f"Fault ticket logged: {desc}",
                created_at=rep_dt,
            )
        )
        if ass_u:
            db.add(
                MaintenanceUpdate(
                    ticket_id=tkt.id,
                    updated_by=users[ass_u].id,
                    previous_status="OPEN",
                    new_status=tstatus,
                    repair_notes=res_sum or f"Technician {users[ass_u].full_name} resolved task.",
                    spare_parts_used="HDMI Cable / DisplayPort Adapter" if "monitor" in desc.lower() else None,
                    created_at=resolved_dt,
                )
            )

    # 11. Asset Movements
    mov_specs = [
        ("CMRL-MOV-0001", "CMRL-LAPTOP-002", "HQ-2F-STR", "HQ-6F", 40, "SAKTHIVEERAVEL (TEMP*)", "store", "admin", "COMPLETED", "Temporary issue to 6th Floor Operations"),
        ("CMRL-MOV-0002", "CMRL-LAPTOP-004", "HQ-2F-STR", "DEPOT-IT", 30, "SUJITH", "store", "admin", "COMPLETED", "Support engineer laptop deployment at Metro Depot"),
        ("CMRL-MOV-0003", "CMRL-LAPTOP-007", "HQ-4F", "HQ-SCRAP", 20, "Scrap Officer", "store", "admin", "COMPLETED", "Decommissioned unit transferred to Scrap Room"),
        ("CMRL-MOV-0004", "CMRL-LAPTOP-019", "HQ-2F-STR", "HQ-12F", 10, "VIGNESH", "store", "admin", "COMPLETED", "High-spec EliteBook issued to 12F Network Engineering"),
    ]
    for mnum, aid, fl, tl, d_ago, iss, req_u, app_u, mstat, reason in mov_specs:
        db.add(
            AssetMovement(
                movement_number=mnum,
                asset_id=assets[aid].id,
                from_location_id=locs[fl].id,
                to_location_id=locs[tl].id,
                transfer_date=today - timedelta(days=d_ago),
                issued_to=iss,
                requested_by=users[req_u].id,
                approved_by=users[app_u].id if app_u else None,
                approval_status=mstat,
                reason=reason,
                remarks="Permanent CMRL Asset ID retained across transfer",
            )
        )

    # 12. Inventory Transactions
    inv_specs = [
        ("CMRL-TXN-0001", "CMRL-LAPTOP-003", "HQ-2F-STR", "STOCK_IN", None, "store", "HP ProBook 440 G6 received into Central Store S17"),
        ("CMRL-TXN-0002", "CMRL-LAPTOP-005", "HQ-2F-STR", "STOCK_IN", None, "store", "HP ProBook 380 G6 received into Central Store S17"),
        ("CMRL-TXN-0003", "CMRL-LAPTOP-014", "HQ-2F-STR", "STOCK_IN", None, "store", "Lenovo ThinkPad received into Central Store S17"),
        ("CMRL-TXN-0004", "CMRL-LAPTOP-001", "HQ-2F", "ISSUE", "VETRIVEL", "store", "Issued to Vetrivel (Tech Engg, IT, 2nd Fl)"),
        ("CMRL-TXN-0005", "CMRL-LAPTOP-004", "DEPOT-IT", "ISSUE", "SUJITH", "store", "Issued to Sujith (Support Engineer, Metro Depot)"),
        ("CMRL-TXN-0006", "CMRL-LAPTOP-019", "HQ-12F", "ISSUE", "VIGNESH", "store", "Issued to Vignesh (Network Engg, 12th Fl)"),
    ]
    for xnum, aid, lcode, xtype, iss, perf_u, rem in inv_specs:
        asset = assets[aid]
        db.add(
            InventoryTransaction(
                transaction_number=xnum,
                asset_id=asset.id,
                category_id=asset.category_id,
                location_id=locs[lcode].id,
                transaction_type=xtype,
                quantity=1,
                issued_to=iss,
                performed_by=users[perf_u].id,
                remarks=rem,
                created_at=now - timedelta(days=12),
            )
        )

    # 13. Notifications
    notif_specs = [
        ("Operational Asset Register Live", "CMRL ITAM initialized with 20 official laptops across Nandanam HQ floors, Depot and Store.", "SYSTEM", "INFO", "REPORT", "asset_register", "ADMIN", 1),
        ("Spare Stock In Store S17", "3 laptops currently buffered in Central IT Store S17 (CMRL-LAPTOP-003, 005, 014).", "LOW_STOCK", "INFO", "INVENTORY", "HQ-2F-STR", "STORE_KEEPER", 3),
        ("Decommissioned Units in Scrap Room", "5 laptops decommissioned and retired to Scrap Room.", "ASSET_STATUS", "WARNING", "LOCATION", "HQ-SCRAP", "TECHNICIAN", 6),
    ]
    for title, msg, ntype, sev, etype, eid, trole, hrs_ago in notif_specs:
        db.add(
            Notification(
                target_role=trole,
                title=title,
                message=msg,
                notification_type=ntype,
                severity=sev,
                entity_type=etype,
                entity_id=eid,
                is_read=False,
                created_at=now - timedelta(hours=hrs_ago),
            )
        )

    # 14. Audit Logs
    audit_specs = [
        ("OFFICIAL_DATA_SEEDED", "SYSTEM", "ASSETS", "20 CMRL official laptops registered into ITAM", {"count": 20}, "admin", 1),
        ("ASSET_ISSUED", "ASSET", "CMRL-LAPTOP-001", "Asset issued to Vetrivel | 2ND FL IT", {"location": "2ND FL"}, "store", 3),
        ("ASSET_ISSUED", "ASSET", "CMRL-LAPTOP-002", "Temporary laptop given to Sakthiveeravel | 6TH FL", {"location": "6TH FL"}, "store", 4),
        ("ASSET_DECOMMISSIONED", "ASSET", "CMRL-LAPTOP-007", "Asset retired to Scrap Room", {"location": "SCRAP ROOM"}, "admin", 8),
        ("STOCK_REGISTERED", "ASSET", "CMRL-LAPTOP-014", "Lenovo ThinkPad buffered at Store S17", {"location": "STORE S17"}, "store", 12),
    ]
    for action, etype, eid, summary, details, uname, hrs_ago in audit_specs:
        db.add(
            AuditLog(
                user_id=users[uname].id,
                username=uname,
                action=action,
                entity_type=etype,
                entity_id=eid,
                summary=summary,
                details=details,
                created_at=now - timedelta(hours=hrs_ago),
            )
        )

    # 14. Spare Categories, Spare Parts & Initial Transactions
    spare_cat_defs = [
        ("SC-PWR", "Power Supplies & Batteries", "PSU modules, UPS VRLA battery packs, adapters"),
        ("SC-NET", "Networking & Optics", "SFP+ transceivers, PoE injectors, Cat6A patch cords"),
        ("SC-STR", "Storage & Memory", "Enterprise NVMe/SATA drives, DDR5/DDR4 ECC RAM"),
        ("SC-DISP", "Displays & Peripherals", "LCD panels, thermal printheads, cables"),
    ]
    spare_cats: dict[str, SpareCategory] = {}
    for code, name, desc in spare_cat_defs:
        sc = db.query(SpareCategory).filter(SpareCategory.code == code).first()
        if not sc:
            sc = SpareCategory(code=code, name=name, description=desc)
            db.add(sc)
            db.flush()
        spare_cats[code] = sc

    spare_part_defs = [
        ("CMRL-SPR-PWR-0001", "BC-SPR-1001", "Cisco 125WAC Hot-Swap PoE PSU", "SC-PWR", "Cisco", "PWR-C5-125WAC", "PCS", 18500, 3, 0, 2, 4, "VND-CIS", "Bin A-01", ["SW"], ["Catalyst 9200L-24P", "Catalyst 9200L-48P"]),
        ("CMRL-SPR-PWR-0002", "BC-SPR-1002", "APC Smart-UPS 12V 9Ah Battery Cartridge", "SC-PWR", "APC", "APCRBC140", "SET", 14200, 2, 0, 2, 5, "VND-APC", "Bin A-04", ["UPS"], ["Smart-UPS SRT 5kVA", "Smart-UPS SRT 6kVA"]),
        ("CMRL-SPR-NET-0001", "BC-SPR-2001", "10GBASE-SR SFP+ Optical Transceiver", "SC-NET", "Cisco", "SFP-10G-SR-S", "PCS", 7800, 8, 1, 3, 6, "VND-CIS", "Bin B-02", ["SW", "SRV"], ["Catalyst 9300-48P", "ProLiant DL380 Gen11"]),
        ("CMRL-SPR-STR-0001", "BC-SPR-3001", "1.92TB Enterprise SAS/SATA SSD", "SC-STR", "HPE", "P40499-B21", "PCS", 26500, 1, 0, 2, 4, "VND-HPE", "Bin C-01", ["SRV", "CCTV"], ["ProLiant DL380 Gen11", "PowerEdge R550", "DS-9664NI-M8"]),
        ("CMRL-SPR-STR-0002", "BC-SPR-3002", "512GB M.2 NVMe Gen4 Workstation SSD", "SC-STR", "Dell", "SNP22512G", "PCS", 5400, 6, 0, 2, 5, "VND-DEL", "Bin C-05", ["LAP", "PC"], ["OptiPlex 7010", "Latitude 5440", "Latitude 7440"]),
        ("CMRL-SPR-DISP-0001", "BC-SPR-4001", "HP Thermal Printhead & Cutter Kit", "SC-DISP", "HP", "T88-KIT-01", "SET", 6800, 2, 0, 1, 3, "VND-HPE", "Bin D-03", ["PRN"], ["Engage Thermal T88"]),
    ]
    spare_parts: dict[str, SparePart] = {}
    for sku, bcode, pname, sccode, mfg, pno, uom, ucost, qoh, qres, min_s, reord, vnd_code, sbin, comp_cats, comp_mods in spare_part_defs:
        sp = db.query(SparePart).filter(SparePart.sku == sku).first()
        if not sp:
            sp = SparePart(
                sku=sku,
                barcode=bcode,
                name=pname,
                spare_category_id=spare_cats[sccode].id,
                manufacturer=mfg,
                part_number=pno,
                unit_of_measure=uom,
                unit_cost=Decimal(str(ucost)),
                quantity_on_hand=qoh,
                reserved_quantity=qres,
                minimum_stock=min_s,
                maximum_stock=20,
                reorder_quantity=reord,
                preferred_vendor_id=vendors[vnd_code].id,
                location_id=locs["HQ-2F-STR"].id,
                storage_location="2F — HQ Central IT Store",
                shelf_bin=sbin,
                compatible_categories=comp_cats,
                compatible_models=comp_mods,
                created_by=users["store"].id,
            )
            db.add(sp)
            db.flush()
            db.add(
                SpareStockTransaction(
                    transaction_number=f"CMRL-SPT-{len(spare_parts) + 1:04d}",
                    spare_part_id=sp.id,
                    transaction_type="STOCK_IN",
                    quantity=qoh,
                    quantity_before=0,
                    quantity_after=qoh,
                    reserved_before=0,
                    reserved_after=qres,
                    unit_cost=Decimal(str(ucost)),
                    total_cost=Decimal(str(ucost * qoh)),
                    to_location_id=locs["HQ-2F-STR"].id,
                    approval_status="COMPLETED",
                    performed_by=users["store"].id,
                    approved_by=users["admin"].id,
                    remarks="Initial spare parts inventory seed balance",
                    created_at=now - timedelta(days=30),
                )
            )
        spare_parts[sku] = sp

    # 15. Service History Events (inspections, preventive maintenance, repairs, warranty claims, calibration)
    if db.query(func.count(ServiceEvent.id)).scalar() == 0:
        srv_specs = [
            ("CMRL-SRV-0001", "CMRL-LAPTOP-001", "PREVENTIVE_MAINTENANCE", "Quarterly Laptop BIOS & Thermal Audit", "Completed BIOS, SSD health, and cooling fan inspection on 2nd Floor IT laptop.", "All hardware metrics nominal; battery health 91%", "Updated BIOS bundle & cleaned intake vents", 90, "COMPLETED", "tech", "VND-HPE", 2500, 0, 45, "WORKING", "WORKING", False, 25),
            ("CMRL-SRV-0002", "CMRL-LAPTOP-002", "REPAIR", "Battery Pack Replacement & Power Test", "Replaced swelling battery pack after runtime drop.", "Battery cell wear exceeded 70%", "Replaced Li-Ion battery & ran 30-min discharge test", -5, "COMPLETED", "tech2", "VND-HPE", 3500, 14200, 240, "NOT_WORKING", "WORKING", True, 40),
            ("CMRL-SRV-0003", "CMRL-LAPTOP-004", "INSPECTION", "Follow-up Thermal & Cooling Fan Inspection", "Thermal throttling inspection for Depot support laptop.", "Heatsink thermal paste dried under field use", "Scheduled preventive repaste & chassis clean", 5, "PARTIAL", "tech", "VND-HPE", 4000, 5400, 180, "WORKING", "WORKING", True, 6),
            ("CMRL-SRV-0004", "CMRL-LAPTOP-006", "WARRANTY_CLAIM", "USB-C Dock & Display Port RMA Claim", "Diagnosed intermittent Type-C charging controller on HP ProBook.", "Power controller IC fault under OEM warranty", "Opened OEM RMA case RMA-HPE-8821", 10, "PENDING", "tech", "VND-HPE", 1800, 0, 120, "WORKING", "WORKING", True, 3),
            ("CMRL-SRV-0005", "CMRL-LAPTOP-011", "COMPONENT_REPLACEMENT", "512GB NVMe SSD Upgrade & Clone", "Replaced failing boot SSD and verified OS image.", "SMART reallocated sector threshold exceeded", "Installed NVMe SSD & verified domain join", 60, "COMPLETED", "tech", "VND-DEL", 2200, 5400, 120, "UNDER_REPAIR", "WORKING", True, 20),
            ("CMRL-SRV-0006", "CMRL-LAPTOP-019", "CALIBRATION", "12F Network Workstation Security & Patch Update", "Applied baseline CMRL security patches and calibrated dual-display profile.", "BIOS & TPM firmware patched", "Applied CMRL baseline patch bundle", 120, "COMPLETED", "tech", None, 1500, 0, 90, "WORKING", "WORKING", False, 44),
            ("CMRL-SRV-0007", "CMRL-LAPTOP-007", "DISPOSAL", "Laptop End-of-Life Decommissioning", "Decommissioned damaged legacy laptop for Scrap Room transfer.", "Motherboard and hinge assembly unserviceable", "Moved to HQ Scrap Room staging area", None, "COMPLETED", "admin", "VND-HPE", 0, 0, 0, "WORKING", "RETIRED", False, 15),
        ]
        for snum, aid, etype, title, desc, findings, actions, next_d_offset, res, tech_u, vnd_code, lcost, pcost, dt_min, sb, sa, unpl, d_ago in srv_specs:
            if aid not in assets:
                continue
            asset = assets[aid]
            ev_ts = now - timedelta(days=d_ago)
            se = ServiceEvent(
                service_number=snum,
                asset_id=asset.id,
                event_type=etype,
                event_timestamp=ev_ts,
                title=title,
                description=desc,
                findings=findings,
                actions_performed=actions,
                next_service_date=(today + timedelta(days=next_d_offset)) if next_d_offset is not None else None,
                work_result=res,
                technician_id=users[tech_u].id,
                vendor_id=vendors[vnd_code].id if vnd_code else None,
                service_provider=vendors[vnd_code].name if vnd_code else "Internal CMRL IT Support",
                labor_cost=Decimal(str(lcost)),
                parts_cost=Decimal(str(pcost)),
                total_cost=Decimal(str(lcost + pcost)),
                downtime_start=ev_ts - timedelta(minutes=dt_min) if dt_min else None,
                downtime_end=ev_ts if dt_min else None,
                downtime_minutes=dt_min,
                status_before=sb,
                status_after=sa,
                is_unplanned=unpl,
                created_by=users[tech_u].id,
                updated_by=users[tech_u].id,
            )
            db.add(se)
            db.flush()
            if pcost == 26500:
                sp = spare_parts["CMRL-SPR-STR-0001"]
                db.add(
                    ServiceEventPart(
                        service_event_id=se.id,
                        spare_part_id=sp.id,
                        part_name=sp.name,
                        part_number=sp.part_number,
                        quantity=1,
                        unit_cost=Decimal("26500"),
                        total_cost=Decimal("26500"),
                    )
                )

    # 16. Budget Plans & Line Items
    if db.query(func.count(BudgetPlan.id)).scalar() == 0:
        fy = today.year
        annual = BudgetPlan(
            budget_code=f"CMRL-BGT-{fy}-01",
            title=f"Nandanam HQ Annual IT Capex & Opex Budget FY {fy}",
            fiscal_year=fy,
            period_type="ANNUAL",
            version=1,
            status="APPROVED",
            planned_procurement_budget=Decimal("1850000.00"),
            maintenance_budget=Decimal("420000.00"),
            replacement_budget=Decimal("950000.00"),
            spare_parts_budget=Decimal("280000.00"),
            warranty_renewal_budget=Decimal("240000.00"),
            inflation_rate_pct=Decimal("6.50"),
            growth_rate_pct=Decimal("3.00"),
            approved_budget_total=Decimal("3740000.00"),
            assumptions={"currency": "INR", "warranty_renewal_pct": 12, "contingency_pct": 5},
            notes="Approved annual IT infrastructure budget for CMRL MetroS Head Office",
            created_by=users["admin"].id,
            approved_by=users["admin"].id,
            approved_at=now - timedelta(days=20),
        )
        db.add(annual)
        db.flush()
        db.add_all([
            BudgetLineItem(budget_plan_id=annual.id, item_type="PROCUREMENT", department_id=depts["IT"].id, category_id=cats["LAP"].id, description="New staff corporate laptops (10 units)", planned_quantity=10, unit_cost=Decimal("95000"), planned_amount=Decimal("950000"), fiscal_quarter=2),
            BudgetLineItem(budget_plan_id=annual.id, item_type="REPLACEMENT", department_id=depts["IT"].id, category_id=cats["UPS"].id, description="EOL UPS & Switch replacement reserve", planned_quantity=3, unit_cost=Decimal("200000"), planned_amount=Decimal("600000"), fiscal_quarter=3),
            BudgetLineItem(budget_plan_id=annual.id, item_type="MAINTENANCE", department_id=depts["TEL"].id, category_id=cats["CCTV"].id, description="NOC & Data Centre AMC / repair labor", planned_quantity=1, unit_cost=Decimal("240000"), planned_amount=Decimal("240000"), fiscal_quarter=1),
            BudgetLineItem(budget_plan_id=annual.id, item_type="SPARE_PARTS", department_id=depts["IT"].id, description="Central store spare PSU, SSD & battery buffer", planned_quantity=1, unit_cost=Decimal("280000"), planned_amount=Decimal("280000"), fiscal_quarter=1),
        ])

        q_num = ((today.month - 1) // 3) + 1
        q_plan = BudgetPlan(
            budget_code=f"CMRL-BGT-{fy}-02",
            title=f"IT Department Q{q_num} FY {fy} Operational Forecast",
            fiscal_year=fy,
            period_type="QUARTERLY",
            quarter=q_num,
            version=1,
            status="SUBMITTED",
            department_id=depts["IT"].id,
            planned_procurement_budget=Decimal("450000.00"),
            maintenance_budget=Decimal("125000.00"),
            replacement_budget=Decimal("275000.00"),
            spare_parts_budget=Decimal("95000.00"),
            warranty_renewal_budget=Decimal("65000.00"),
            inflation_rate_pct=Decimal("6.00"),
            growth_rate_pct=Decimal("2.00"),
            approved_budget_total=Decimal("1010000.00"),
            assumptions={"currency": "INR", "emergency_buffer_pct": 10},
            notes="Quarterly operational & replacement forecast for IT wing",
            created_by=users["admin"].id,
        )
        db.add(q_plan)

    db.commit()
    return True


def purge_operational_demo_records(db: Session) -> dict[str, int]:
    """Wipes all demo operational records, leaving core CMRL master data pristine for official production use."""
    counts = {
        "service_parts": db.query(ServiceEventPart).delete(),
        "service_events": db.query(ServiceEvent).delete(),
        "lifecycle_events": db.query(AssetLifecycleEvent).delete(),
        "updates": db.query(MaintenanceUpdate).delete(),
        "tickets": db.query(MaintenanceTicket).delete(),
        "movements": db.query(AssetMovement).delete(),
        "transactions": db.query(InventoryTransaction).delete(),
        "status_history": db.query(StatusHistory).delete(),
        "attachments": db.query(Attachment).delete(),
        "assets": db.query(Asset).delete(),
        "notifications": db.query(Notification).delete(),
        "audit_logs": db.query(AuditLog).delete(),
    }
    org = db.query(SystemSetting).filter(SystemSetting.key == "organization_name").first()
    if org:
        org.value = "Chennai Metro Rail Limited (CMRL) - Nandanam Head Office"

    # Also clean QR images in storage
    qr_dir = settings.qr_path
    if qr_dir.exists():
        for f in qr_dir.glob("*.png"):
            try:
                f.unlink()
            except OSError:
                pass

    db.commit()
    return counts
