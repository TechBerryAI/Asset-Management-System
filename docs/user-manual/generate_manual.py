"""Build the Admin User Manual PDF from cropped app screenshots."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.colors import Color, HexColor, white
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    CondPageBreak,
    Image,
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parent
IMG = ROOT / "images" / "cropped"
OUT = ROOT / "Asset-Management-System-Admin-User-Manual.pdf"

NAVY = HexColor("#1B3A4B")
TEAL = HexColor("#2F6F8F")
LIGHT = HexColor("#E8F4FA")
PALE = HexColor("#F4FBFE")
LINE = HexColor("#C5D8E4")
MUTED = HexColor("#4A6270")
WARN = HexColor("#8A4B12")
WARN_BG = HexColor("#FFF4E5")

PAGE_W, PAGE_H = A4
LEFT = 16 * mm
RIGHT = 16 * mm
TOP = 18 * mm
BOTTOM = 16 * mm
CONTENT_W = PAGE_W - LEFT - RIGHT


def styles():
    base = getSampleStyleSheet()
    s = {
        "cover_kicker": ParagraphStyle(
            "cover_kicker",
            fontName="Times-Bold",
            fontSize=11,
            leading=14,
            textColor=TEAL,
            alignment=TA_CENTER,
            tracking=1,
        ),
        "cover_title": ParagraphStyle(
            "cover_title",
            fontName="Times-Bold",
            fontSize=28,
            leading=34,
            textColor=NAVY,
            alignment=TA_CENTER,
        ),
        "cover_sub": ParagraphStyle(
            "cover_sub",
            fontName="Times-Roman",
            fontSize=13,
            leading=18,
            textColor=MUTED,
            alignment=TA_CENTER,
        ),
        "h1": ParagraphStyle(
            "h1",
            fontName="Times-Bold",
            fontSize=18,
            leading=22,
            textColor=NAVY,
            spaceBefore=4,
            spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "h2",
            fontName="Times-Bold",
            fontSize=13.5,
            leading=17,
            textColor=TEAL,
            spaceBefore=10,
            spaceAfter=6,
        ),
        "body": ParagraphStyle(
            "body",
            fontName="Times-Roman",
            fontSize=11,
            leading=15,
            textColor=NAVY,
            alignment=TA_JUSTIFY,
            spaceAfter=7,
        ),
        "step": ParagraphStyle(
            "step",
            fontName="Times-Roman",
            fontSize=11,
            leading=15,
            textColor=NAVY,
            leftIndent=4,
        ),
        "caption": ParagraphStyle(
            "caption",
            fontName="Times-Italic",
            fontSize=9,
            leading=12,
            textColor=MUTED,
            alignment=TA_CENTER,
            spaceBefore=3,
            spaceAfter=10,
        ),
        "toc": ParagraphStyle(
            "toc",
            fontName="Times-Roman",
            fontSize=11.5,
            leading=18,
            textColor=NAVY,
        ),
        "note": ParagraphStyle(
            "note",
            fontName="Times-Roman",
            fontSize=10.5,
            leading=14,
            textColor=NAVY,
        ),
        "footer": ParagraphStyle(
            "footer",
            fontName="Times-Roman",
            fontSize=8.5,
            textColor=MUTED,
        ),
        "th": ParagraphStyle(
            "th",
            fontName="Times-Bold",
            fontSize=9.5,
            leading=12,
            textColor=white,
        ),
        "td": ParagraphStyle(
            "td",
            fontName="Times-Roman",
            fontSize=9.5,
            leading=12.5,
            textColor=NAVY,
        ),
    }
    return s


S = styles()


def header_footer(canvas, doc):
    canvas.saveState()
    if doc.page == 1:
        canvas.restoreState()
        return
    canvas.setFillColor(NAVY)
    canvas.rect(0, PAGE_H - 10 * mm, PAGE_W, 10 * mm, fill=1, stroke=0)
    canvas.setFillColor(white)
    canvas.setFont("Times-Roman", 8.5)
    canvas.drawString(LEFT, PAGE_H - 6.6 * mm, "Asset Management System  ·  Admin User Manual")
    canvas.setFillColor(LIGHT)
    canvas.rect(0, 0, PAGE_W, 10 * mm, fill=1, stroke=0)
    canvas.setFillColor(MUTED)
    canvas.setFont("Times-Roman", 8.5)
    canvas.drawString(LEFT, 4 * mm, "Internal use  ·  Keep this guide with the admin team")
    canvas.drawRightString(PAGE_W - RIGHT, 4 * mm, f"Page {doc.page}")
    canvas.restoreState()


def cover_page(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(NAVY)
    canvas.rect(0, PAGE_H - 42 * mm, PAGE_W, 42 * mm, fill=1, stroke=0)
    canvas.setFillColor(TEAL)
    canvas.rect(0, PAGE_H - 46 * mm, PAGE_W, 4 * mm, fill=1, stroke=0)
    canvas.setFillColor(white)
    canvas.setFont("Times-Bold", 12)
    canvas.drawCentredString(PAGE_W / 2, PAGE_H - 18 * mm, "TECHBERRY INFOTECH")
    canvas.setFont("Times-Roman", 10)
    canvas.drawCentredString(PAGE_W / 2, PAGE_H - 26 * mm, "Asset operations workspace")
    canvas.setFillColor(NAVY)
    canvas.rect(0, 0, PAGE_W, 22 * mm, fill=1, stroke=0)
    canvas.setFillColor(white)
    canvas.setFont("Times-Roman", 9)
    canvas.drawCentredString(PAGE_W / 2, 10 * mm, "Admin User Manual  ·  December 2026  ·  Internal use")
    canvas.restoreState()
    header_footer(canvas, doc)


def h1(text: str):
    return [CondPageBreak(55 * mm), Paragraph(text, S["h1"])]


def h2(text: str):
    return [CondPageBreak(40 * mm), Paragraph(text, S["h2"])]


def shot(name: str, caption: str):
    path = IMG / name
    probe = Image(str(path))
    draw_w = CONTENT_W
    draw_h = CONTENT_W * (probe.imageHeight / float(probe.imageWidth))
    max_h = 108 * mm
    if draw_h > max_h:
        draw_h = max_h
        draw_w = max_h * (probe.imageWidth / float(probe.imageHeight))
    img = Image(str(path), width=draw_w, height=draw_h)
    img.hAlign = "CENTER"
    return KeepTogether([img, Paragraph(caption, S["caption"])])


def note(text: str, warn: bool = False):
    bg = WARN_BG if warn else LIGHT
    border = WARN if warn else TEAL
    data = [[Paragraph(text, S["note"])]]
    t = Table(data, colWidths=[CONTENT_W])
    t.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), bg),
                ("BOX", (0, 0), (-1, -1), 0.6, border),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return KeepTogether([Spacer(1, 2), t, Spacer(1, 8)])


def steps(items: list[str]):
    flow = []
    for i, item in enumerate(items, 1):
        flow.append(Paragraph(f"<b>{i}.</b>  {item}", S["step"]))
        flow.append(Spacer(1, 3))
    flow.append(Spacer(1, 6))
    return flow


def bullets(items: list[str]):
    return ListFlowable(
        [ListItem(Paragraph(item, S["body"]), leftIndent=12) for item in items],
        bulletType="bullet",
        start="•",
        leftIndent=16,
        bulletFontName="Times-Roman",
        bulletFontSize=11,
        spaceAfter=8,
    )


def table(headers: list[str], rows: list[list[str]], widths: list[float] | None = None):
    head = [Paragraph(h, S["th"]) for h in headers]
    body = [[Paragraph(c, S["td"]) for c in row] for row in rows]
    if widths is None:
        widths = [CONTENT_W / len(headers)] * len(headers)
    t = Table([head] + body, colWidths=widths, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), white),
        ("BACKGROUND", (0, 1), (-1, -1), PALE),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [white, PALE]),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    t.setStyle(TableStyle(style))
    return KeepTogether([t, Spacer(1, 10)])


def build():
    story = []

    # Cover
    story.append(Spacer(1, 52 * mm))
    story.append(Paragraph("ADMIN USER MANUAL", S["cover_kicker"]))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("Asset Management System", S["cover_title"]))
    story.append(Spacer(1, 4 * mm))
    story.append(
        Paragraph(
            "A simple guide for admin users.<br/>How to sign in, manage assets, and run daily work.",
            S["cover_sub"],
        )
    )
    story.append(Spacer(1, 10 * mm))
    story.append(shot("login.png", "Figure 1. Sign-in screen of the Asset Management System."))
    story.append(PageBreak())

    # Contents
    story.append(Paragraph("Contents", S["h1"]))
    story.append(
        Paragraph(
            "Use this list to jump to the job you need. Each section uses short steps and a real screen from the app.",
            S["body"],
        )
    )
    toc = [
        "1.  Who this manual is for",
        "2.  Sign in and sign out",
        "3.  Find your way around",
        "4.  Dashboard",
        "5.  Assets and servers",
        "6.  Software and applications",
        "7.  Assign an asset",
        "8.  Return an asset",
        "9.  Repairs",
        "10. Tickets",
        "11. Employees",
        "12. Vendors",
        "13. Approvals",
        "14. Reports",
        "15. Audit log",
        "16. Agent Tracking",
        "17. Settings",
        "18. A simple daily routine",
        "19. If something goes wrong",
    ]
    for line in toc:
        story.append(Paragraph(line, S["toc"]))
    story.append(PageBreak())

    # 1
    story.extend(h1("1. Who this manual is for"))
    story.append(
        Paragraph(
            "This guide is for an <b>Admin</b>. An Admin can open every screen, add people, set who can see each area, and set approval rules.",
            S["body"],
        )
    )
    story.append(
        Paragraph(
            "The app keeps one record for every company asset. You can see where it is, who has it, if it is under repair, and what happened to it over time.",
            S["body"],
        )
    )
    story.extend(h2("What an Admin does most days"))
    story.append(
        bullets(
            [
                "Add new laptops, desktops, and other items to the register.",
                "Give an asset to an employee or a team, and take it back.",
                "Send a broken item for repair and close the repair when it returns.",
                "Keep the employee list and vendor list up to date.",
                "Create login accounts and choose what each person can open.",
                "Check reports, the audit log, and items that need attention.",
            ]
        )
    )
    story.append(
        note(
            "<b>Please note.</b> The pictures in this manual show live company data. Names, asset codes, and counts will change as work continues. Buttons and screen names stay the same."
        )
    )

    # 2
    story.extend(h1("2. Sign in and sign out"))
    story.append(Paragraph("Open the app in your web browser. You will see the sign-in screen.", S["body"]))
    story.append(shot("login.png", "Figure 2. Enter your work email and password, then click Sign in."))
    story.extend(h2("How to sign in"))
    story.extend(
        steps(
            [
                "Type your work email.",
                "Type your password. Use the eye icon if you want to see what you typed.",
                "Leave <b>Remember me</b> ticked if this is your own computer.",
                "Click <b>Sign in</b>.",
            ]
        )
    )
    story.extend(h2("If you forget your password"))
    story.extend(
        steps(
            [
                "Click <b>Forgot password?</b>",
                "Enter your email. A 6-digit code is sent to that inbox. Check spam if you do not see it.",
                "Enter the code, then set a new password.",
                "Sign in with the new password.",
            ]
        )
    )
    story.append(
        note(
            "A password must have at least 8 characters, with at least one letter and one number. Do not share your password."
        )
    )
    story.extend(h2("How to sign out"))
    story.append(
        Paragraph(
            "Click the red <b>Log out</b> button at the bottom of the left menu. Always log out on a shared computer.",
            S["body"],
        )
    )
    story.append(
        Paragraph(
            "If you stay idle for 2 hours, the app signs you out. Sign in again to continue.",
            S["body"],
        )
    )

    # 3
    story.extend(h1("3. Find your way around"))
    story.append(
        Paragraph(
            "After you sign in, the left menu is your map. Click a name to open that screen. The menu is grouped so related work sits together.",
            S["body"],
        )
    )
    story.append(
        table(
            ["Menu group", "What you will find"],
            [
                ["Dashboard", "A quick picture of all assets and items that need attention."],
                ["Inventory", "Assets/Servers and Software/Application."],
                ["Lifecycle", "Assignments, Returns, Repairs, and Tickets."],
                ["Directory", "Employees and Vendors."],
                ["Oversight", "Approvals, Reports, Audit log, and Agent Tracking."],
                ["Settings", "Your profile, user accounts, and approval rules."],
            ],
            [38 * mm, CONTENT_W - 38 * mm],
        )
    )
    story.append(
        Paragraph(
            "Most lists have a search box at the top. Type an asset code, a name, or a status. Use the filters next to search when you want a smaller list.",
            S["body"],
        )
    )
    story.append(
        note(
            "Some people see fewer menu items. That is normal. An Admin sees the full menu. Other users see only the areas you give them in Settings."
        )
    )

    # 4
    story.extend(h1("4. Dashboard"))
    story.append(
        Paragraph(
            "The Dashboard is the first screen after sign-in. It shows how many assets you have, and how many are available, assigned, under repair, dumped, or lost.",
            S["body"],
        )
    )
    story.append(shot("dashboard.png", "Figure 3. Dashboard with totals, quick links, and items that need attention."))
    story.extend(h2("How to use it"))
    story.extend(
        steps(
            [
                "Look at the top cards for a quick count.",
                "Use <b>Quick access</b> to jump to Add asset, Assignments, Repairs, Returns, or Reports.",
                "Read <b>Needs attention</b>. Critical and Attention items should be checked first.",
                "Click an asset in that list to open its page.",
            ]
        )
    )

    # 5
    story.extend(h1("5. Assets and servers"))
    story.append(
        Paragraph(
            "Open <b>Assets/Servers</b> in the left menu. This is the main register of physical items.",
            S["body"],
        )
    )
    story.append(
        KeepTogether(
            [
                Paragraph("5.1 Find an asset", S["h2"]),
                shot("assets.png", "Figure 4. Assets list. Search or filter, then click an asset code to open it."),
            ]
        )
    )
    story.extend(
        steps(
            [
                "Stay on the <b>Assets</b> tab.",
                "Type in the search box, or use Status, Health, Serial, and Type.",
                "Click the blue asset code to open the asset page.",
            ]
        )
    )
    story.extend(h2("5.2 Add a new asset"))
    story.append(
        Paragraph(
            "Click <b>Add asset</b>. First choose the asset type. The form then shows the fields that match that type.",
            S["body"],
        )
    )
    story.append(shot("add-asset.png", "Figure 5. Add asset starts by asking for the asset type."))
    story.extend(
        steps(
            [
                "Click <b>Add asset</b>.",
                "Choose the asset type, for example Laptop or Desktop.",
                "If you have the bill, upload it. The app can fill many fields from the bill. Check every field before you save.",
                "If you do not have a bill, type the details yourself: brand, model, serial number, vendor, dates, and location.",
                "Add photos or files if you have them.",
                "Save the asset. It now appears in the Assets list, usually as Available.",
            ]
        )
    )
    story.append(
        Paragraph(
            "You can also register several items from one vendor invoice. On Add asset, use the invoice PDF path. Upload the PDF, check each unit, then register the assets. Nothing is created until you confirm.",
            S["body"],
        )
    )
    story.append(
        Paragraph(
            "Use <b>Manage types</b> if you need a new asset type, such as a new kind of device.",
            S["body"],
        )
    )
    story.extend(h2("5.3 Open an asset page"))
    story.append(
        Paragraph(
            "The asset page is the full story of one item. You can see status, serial number, who has it, location, warranty, and health.",
            S["body"],
        )
    )
    story.append(shot("asset-detail.png", "Figure 6. Asset page for one laptop, with snapshot and health."))
    story.append(Paragraph("From this page an Admin can:", S["body"]))
    story.append(
        bullets(
            [
                "<b>Edit details</b> when a fact is wrong.",
                "<b>Assign</b> the item if it is available.",
                "<b>Return</b> or <b>Reassign</b> it if someone already has it.",
                "<b>Repair</b> it when it is broken.",
                "<b>Mark as lost</b> or <b>Mark as found</b>.",
                "<b>Dispose asset</b> when the item is retired. This needs photos, or an override reason.",
            ]
        )
    )
    story.append(
        Paragraph(
            "Scroll down on the asset page to see condition photos, attachments, requests, tickets, and the audit trail for that one asset.",
            S["body"],
        )
    )
    story.extend(h2("5.4 Servers"))
    story.append(
        Paragraph(
            "Click the <b>Servers</b> tab to see items kept in the server room. Use <b>Assign to server room</b> to move an asset there. You can also mark a server-room item as In use or not.",
            S["body"],
        )
    )
    story.append(shot("servers.png", "Figure 7. Servers tab, showing assets kept in the server room."))

    # 6
    story.extend(h1("6. Software and applications"))
    story.append(
        Paragraph(
            "Open <b>Software/Application</b> to track software the company pays for. This is separate from physical assets.",
            S["body"],
        )
    )
    story.append(shot("software.png", "Figure 8. Software list with plan, seats, cost, and renewal date."))
    story.extend(
        steps(
            [
                "Click <b>Add software</b> to record a new product and its subscription.",
                "Use search and filters for status, category, renewal, and billing.",
                "Open a product to edit seats, cost, or renewal details.",
                "Open the <b>AI spend</b> tab to review spend linked to software.",
            ]
        )
    )
    story.append(
        note("Watch the Renewal column. Items marked Upcoming need a decision before the date arrives.")
    )

    # 7
    story.extend(h1("7. Assign an asset"))
    story.append(
        Paragraph(
            "Use <b>Assignments</b> to give an available asset to an employee or a team. The list shows current and past assignments.",
            S["body"],
        )
    )
    story.append(shot("assignments.png", "Figure 9. Assignments list. Current means the item is still with that person or team."))
    story.extend(h2("How to assign"))
    story.extend(
        steps(
            [
                "Click <b>Assign asset</b>.",
                "Choose the available asset.",
                "Choose <b>Employee</b> or <b>Team</b>, then pick the person or team.",
                "Check the assignment date. Change it only if the hand-over was on another day.",
                "Set the condition if it changed. Add a remark if needed.",
                "Tick the accessories you gave with the item, such as Charger, Bag, or Mouse.",
                "Add at least one photo of the asset. Front, back, and serial label are good views.",
                "Click <b>Assign</b>.",
            ]
        )
    )
    story.append(shot("assign-form.png", "Figure 10. Assignment form. Choose the asset, the person, date, condition, and accessories."))
    story.append(shot("assign-photos.png", "Figure 11. Photo proof is required before you can save an assignment."))
    story.append(
        note(
            "<b>Photos are required</b> when you issue an asset. If you truly cannot take photos, tick <b>I cannot provide the photos (override)</b> and write a clear reason. The override is saved in the audit log with your name.",
            warn=True,
        )
    )
    story.append(
        Paragraph(
            "You can also start an assignment from the asset page by clicking <b>Assign</b>. The same form opens, with that asset already chosen.",
            S["body"],
        )
    )

    # 8
    story.extend(h1("8. Return an asset"))
    story.append(
        Paragraph(
            "Use <b>Returns</b> when an employee or team gives an item back. After a return, the asset can be assigned again, sent for repair, or kept in stock.",
            S["body"],
        )
    )
    story.append(shot("returns.png", "Figure 12. Returns list. Click Return asset to record a new return."))
    story.extend(
        steps(
            [
                "Click <b>Return asset</b>.",
                "Choose the assigned asset. The current holder is shown with it.",
                "Set the return date and the condition you see now.",
                "Add photos of the asset as it came back.",
                "Save the return.",
            ]
        )
    )
    story.append(
        Paragraph(
            "You can also return an item from its asset page with the <b>Return</b> button.",
            S["body"],
        )
    )

    # 9
    story.extend(h1("9. Repairs"))
    story.append(
        Paragraph(
            "Use <b>Repairs</b> to send a broken asset to a vendor and to track the work until it is done.",
            S["body"],
        )
    )
    story.append(shot("repairs.png", "Figure 13. Repairs list. In Progress means the item is still with the vendor."))
    story.extend(h2("Send an item for repair"))
    story.extend(
        steps(
            [
                "Click <b>Send for repair</b>.",
                "Choose the asset, the date, the vendor, and the problem.",
                "Add photos of the fault if you can.",
                "Save. The asset status becomes Under repair.",
            ]
        )
    )
    story.extend(h2("While the repair is open"))
    story.append(
        bullets(
            [
                "Click the pencil icon to update cost, notes, or status.",
                "Click <b>Email vendor</b> to write to the vendor from the app.",
                "Click <b>Emails</b> to see messages already sent for that repair.",
                "When the item comes back, mark the repair Completed and set the asset condition.",
            ]
        )
    )

    # 10
    story.extend(h1("10. Tickets"))
    story.append(
        Paragraph(
            "Tickets are asset issues. They can come from TasQBerry, or you can raise one here. Each ticket should be matched to the asset it is about.",
            S["body"],
        )
    )
    story.append(shot("tickets.png", "Figure 14. Asset tickets. Use Open, Needs asset match, and All."))
    story.extend(
        steps(
            [
                "Open <b>Tickets</b>.",
                "Use <b>Open</b> for live issues.",
                "Use <b>Needs asset match</b> when a ticket is not yet linked to an asset. Open it and choose the right asset.",
                "Click <b>New ticket</b> to raise an issue yourself.",
                "Open a ticket to update its status as work is done.",
            ]
        )
    )

    # 11
    story.extend(h1("11. Employees"))
    story.append(
        Paragraph(
            "The Employees list is the people who can hold assets. Add a person here before you assign anything to them.",
            S["body"],
        )
    )
    story.append(shot("employees.png", "Figure 15. Employees list with department, location, and assigned status."))
    story.extend(
        steps(
            [
                "Click <b>Add employee</b>.",
                "Enter the employee code, name, department, designation, location, and work device.",
                "Save. The person can now be chosen on the assignment form.",
                "Use the pencil icon to edit. Use the bin icon only if the record should be removed.",
                "Click a name to see which assets that person holds.",
            ]
        )
    )
    story.append(
        note(
            "An employee record is not the same as a login account. A person can hold a laptop without signing in to this app. Create a login only if they need to use the system."
        )
    )

    # 12
    story.extend(h1("12. Vendors"))
    story.append(
        Paragraph(
            "Vendors are the companies you buy from or send repairs to. Keep this list current so purchase and repair forms stay accurate.",
            S["body"],
        )
    )
    story.append(shot("vendors.png", "Figure 16. Vendors list. Add a vendor, or email vendors for a quotation."))
    story.extend(
        steps(
            [
                "Click <b>Add vendor</b> and enter the name, contact person, and phone.",
                "Save. The vendor can now be chosen on asset and repair forms.",
                "Click <b>Email vendors</b> when you need a quotation.",
                "Open a vendor to see past emails.",
            ]
        )
    )

    # 13
    story.extend(h1("13. Approvals"))
    story.append(
        Paragraph(
            "Approvals is the inbox for purchase and disposal requests. A request moves through the chain that an Admin sets in Settings.",
            S["body"],
        )
    )
    story.append(shot("approvals.png", "Figure 17. Approvals inbox. Waiting for me shows requests that need your decision."))
    story.extend(
        steps(
            [
                "Open <b>Approvals</b>.",
                "Use <b>Waiting for me</b> for requests you must decide.",
                "Use <b>My requests</b> for requests you raised.",
                "Use <b>All requests</b> to see the full list.",
                "Click <b>New request</b> to start a purchase or other request.",
                "Open a request, read the details, then approve or reject it. Add a reason if you reject.",
            ]
        )
    )
    story.append(
        Paragraph(
            "Everyone named on a stage can act. The first person to respond decides that stage.",
            S["body"],
        )
    )

    # 14
    story.extend(h1("14. Reports"))
    story.append(
        Paragraph(
            "Reports let you view and download operational lists. Use them for stock checks, audits, and management updates.",
            S["body"],
        )
    )
    story.append(shot("reports.png", "Figure 18. Reports. Choose a tab, filter the list, then click Download."))
    story.append(
        table(
            ["Report tab", "What it shows"],
            [
                ["All assets", "Every asset, with type, location, vendor, and status."],
                ["By employee", "Open assignments, one row per employee."],
                ["By Team", "Team assets that are still out."],
                ["By vendor", "Assets grouped by purchase vendor and cost."],
                ["Repairs", "Repair work, with problem, cost, and status."],
                ["Dumped", "Disposed assets and the dump reason."],
            ],
            [38 * mm, CONTENT_W - 38 * mm],
        )
    )
    story.extend(
        steps(
            [
                "Open <b>Reports</b>.",
                "Choose the tab you need.",
                "Search or filter if the list is long.",
                "Click <b>Download</b> to save the report.",
            ]
        )
    )

    # 15
    story.extend(h1("15. Audit log"))
    story.append(
        Paragraph(
            "The Audit log is the permanent history of changes. It shows who did what, when, the old value, the new value, and the reason. Records cannot be edited or deleted.",
            S["body"],
        )
    )
    story.append(shot("audit.png", "Figure 19. Audit log. Filter by asset, action, person, date, or text."))
    story.extend(
        steps(
            [
                "Open <b>Audit log</b>.",
                "Enter an asset code, or choose an action, a person, or a date range.",
                "Click <b>Apply</b>.",
                "Click <b>Export to Excel</b> if you need a file. The export keeps at most the 50,000 newest matching records.",
            ]
        )
    )
    story.append(
        Paragraph(
            "Times in the log are IST. You can also see the history of one asset on that asset’s page, under Audit trail.",
            S["body"],
        )
    )

    # 16
    story.extend(h1("16. Agent Tracking"))
    story.append(
        Paragraph(
            "Agent Tracking is for Admins. It shows Windows computers that have the company agent installed. You can see if the device is online, when it last checked in, and whether location was allowed.",
            S["body"],
        )
    )
    story.append(shot("agent-tracking.png", "Figure 20. Agent Tracking. Registered devices, last heartbeat, and location permission."))
    story.extend(
        steps(
            [
                "Open <b>Agent Tracking</b>.",
                "Search by hostname, asset, or employee.",
                "Click <b>Issue provisioning code</b> to bind a new computer to an asset.",
                "Give the code to the person who will install the agent. The code is shown once.",
                "A device stays empty of location until Windows location is allowed and the agent sends a fresh reading.",
            ]
        )
    )
    story.append(
        note(
            "Location is consent-based. If permission shows Denied, the app will not show a place for that device. Delete a device only if it should no longer be tracked.",
            warn=True,
        )
    )

    # 17
    story.extend(h1("17. Settings"))
    story.append(
        Paragraph(
            "Open <b>Settings</b> at the bottom of the left menu. An Admin sees three tabs: Profile, Users, and Approval rules.",
            S["body"],
        )
    )
    story.extend(h2("17.1 Profile and password"))
    story.append(
        Paragraph(
            "The Profile tab shows your name, email, and role. Use the Password box to change your own password. Enter the current password, then the new one, then click <b>Update password</b>.",
            S["body"],
        )
    )
    story.append(shot("settings.png", "Figure 21. Settings, Profile tab. Change your password here."))
    story.extend(h2("17.2 Users"))
    story.append(
        Paragraph(
            "The Users tab is where you create login accounts. Only Admins can do this.",
            S["body"],
        )
    )
    story.append(shot("settings-users.png", "Figure 22. Users tab. Search accounts, add a new one, or edit access."))
    story.extend(
        steps(
            [
                "Click <b>Add account</b>.",
                "Enter the person’s full name, email, and a starting password.",
                "Choose <b>User</b> or <b>Admin</b>. An Admin can open every module and manage accounts.",
                "For a User, choose the department. The app fills a starting set of access rights. Change any module to None, Read, or Write.",
                "Click <b>Create account</b>. Tell the person their email and starting password in a private way.",
                "Ask them to change the password after the first sign-in.",
            ]
        )
    )
    story.append(
        Paragraph(
            "Use the pencil icon to edit a user. You can set the account to Inactive if the person should not sign in. You cannot change your own role or status. Another Admin must do that.",
            S["body"],
        )
    )
    story.append(
        table(
            ["Access level", "What it means"],
            [
                ["None", "The person cannot open that module. It is hidden from them."],
                ["Read", "The person can look, but cannot add or change records."],
                ["Write", "The person can look and also add or change records."],
            ],
            [38 * mm, CONTENT_W - 38 * mm],
        )
    )
    story.extend(h2("17.3 Approval rules"))
    story.append(
        Paragraph(
            "Approval rules name who must approve each stage of a request. Set this before people start raising purchase requests.",
            S["body"],
        )
    )
    story.append(shot("settings-approvals.png", "Figure 23. Approval rules. Name the approvers, set late days, then save."))
    story.extend(
        steps(
            [
                "Open <b>Settings</b> and click <b>Approval rules</b>.",
                "For each chain, such as Procurement, set the stages in order.",
                "Name the approvers for each stage.",
                "Set <b>Late after (working days)</b> so a slow stage can be flagged.",
                "Use <b>Add stage</b> if a chain needs another step.",
                "Use <b>Add Disposal chain</b> or <b>Add Other asset request chain</b> if those requests also need approval.",
                "Tick the options you want, then click <b>Save approval rules</b>.",
            ]
        )
    )
    story.append(
        bullets(
            [
                "<b>Purchases need a recommended vendor quotation before approval</b> — keep this on if Accounts should see a quote first.",
                "<b>Tell the requester when a stage is late</b> — the person who raised the request is informed.",
                "<b>Disposing of an asset needs an approved request</b> — turn this on if disposal must wait for approval.",
            ]
        )
    )

    # 18
    story.extend(h1("18. A simple daily routine"))
    story.append(Paragraph("A short routine keeps the register true.", S["body"]))
    story.append(
        table(
            ["When", "What to do"],
            [
                ["Start of day", "Open the Dashboard. Check Critical and Attention items."],
                ["New purchase arrives", "Add the asset, or register it from the invoice PDF. Then assign it if it is going to a person."],
                ["Someone joins", "Add the employee. Create a login only if they need the app."],
                ["Someone leaves", "Return their assets. Set their login to Inactive if they had one."],
                ["A device breaks", "Send it for repair. Email the vendor if needed. Close the repair when it returns."],
                ["End of week", "Download the reports you need. Check Approvals and Tickets that are still open."],
                ["Any time a fact looks wrong", "Open the Audit log and search the asset code."],
            ],
            [42 * mm, CONTENT_W - 42 * mm],
        )
    )

    # 19
    story.extend(h1("19. If something goes wrong"))
    story.append(
        table(
            ["What you see", "What to try"],
            [
                [
                    "You cannot sign in",
                    "Check the email and password. Use Forgot password if needed. Ask another Admin if the account is Inactive.",
                ],
                [
                    "A menu item is missing",
                    "That account may not have access. An Admin can change this in Settings, Users.",
                ],
                [
                    "Assign will not save",
                    "Choose an available asset and a person. Add at least one photo, or use the photo override with a reason.",
                ],
                [
                    "The asset is not in the assign list",
                    "Only Available assets can be assigned. Return it, finish the repair, or check if it is dumped or lost.",
                ],
                [
                    "A ticket has no asset",
                    "Open Tickets, then Needs asset match, and link the ticket to the right asset.",
                ],
                [
                    "You were signed out",
                    "The session ends after 2 hours idle, or after a password change. Sign in again.",
                ],
                [
                    "A report looks empty",
                    "Clear the search and filters, then click Refresh.",
                ],
            ],
            [48 * mm, CONTENT_W - 48 * mm],
        )
    )
    story.append(
        note(
            "If a screen still fails, note the asset code, the button you clicked, and the message on the screen. Share that with the person who supports the app. Do not share passwords."
        )
    )
    story.append(Spacer(1, 8 * mm))
    story.append(Paragraph("End of the Admin User Manual", S["h2"]))
    story.append(
        Paragraph(
            "Thank you for keeping the asset register accurate. Clear records help every team find the right device, at the right time, with a clear history.",
            S["body"],
        )
    )

    doc = SimpleDocTemplate(
        str(OUT),
        pagesize=A4,
        leftMargin=LEFT,
        rightMargin=RIGHT,
        topMargin=TOP + 4 * mm,
        bottomMargin=BOTTOM + 2 * mm,
        title="Asset Management System — Admin User Manual",
        author="Techberry Infotech",
        subject="Admin user manual for the Asset Management System",
    )
    doc.build(story, onFirstPage=cover_page, onLaterPages=header_footer)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    build()
