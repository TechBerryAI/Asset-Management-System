"""Synthetic bills in several real-world layouts, used to measure the reader."""
import io
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

S = getSampleStyleSheet()


def build(story):
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=30, rightMargin=30, topMargin=30, bottomMargin=30).build(story)
    return buf.getvalue()


def grid(rows, widths):
    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def p(text):
    return Paragraph(text, S["BodyText"])


def gst_table_invoice():
    """Indian GST invoice: table with HSN, Qty, Rate, Taxable, CGST, SGST, Total; wrapped description; serials below."""
    head = [p("<b>TECHNO WORLD SOLUTIONS PVT LTD</b><br/>12, MG Road, Pune 411001<br/>GSTIN: 27AABCT1234F1ZP"), p("<b>TAX INVOICE</b><br/>Invoice No: TW/25-26/1187<br/>Invoice Date: 14-Nov-2026<br/>Buyer's Order No: PO-2231")]
    story = [grid([head], [300, 230]), Spacer(1, 8), p("Bill To: TechBerry AI Pvt Ltd, Mumbai. GSTIN: 27AAKCT9999K1Z2"), Spacer(1, 8)]
    rows = [["Sr", "Description of Goods", "HSN/SAC", "Qty", "Rate", "Taxable Value", "CGST 9%", "SGST 9%", "Amount"],
            ["1", p("HP ProBook 450 G10 Laptop<br/>Intel Core i5-1335U, 16GB DDR4 RAM, 512GB NVMe SSD, 15.6 inch FHD, Windows 11 Pro<br/>3 Years Onsite Warranty"), "847130", "1 Nos", "58,900.00", "58,900.00", "5,301.00", "5,301.00", "69,502.00"],
            ["", p("Serial No: 5CG4123ABC"), "", "", "", "", "", "", ""]]
    story += [grid(rows, [20, 190, 45, 35, 55, 55, 45, 45, 55]), Spacer(1, 8)]
    story += [p("Sub Total: 58,900.00<br/>CGST: 5,301.00<br/>SGST: 5,301.00<br/><b>Grand Total: Rs. 69,502.00</b>")]
    return build(story)


def simple_monitor_invoice():
    head = [p("<b>Sai Computers</b><br/>Shop 4, Nehru Place, Delhi"), p("<b>INVOICE</b><br/>Bill No: SC/0098<br/>Date: 03/11/2026")]
    rows = [["S.No", "Item", "Qty", "Price", "Amount"],
            ["1", "Dell P2422H 24 inch Monitor", "2", "11,200.00", "22,400.00"],
            ["", "S/N: CN0ABC12345, CN0ABC12346", "", "", ""]]
    story = [grid([head], [300, 230]), Spacer(1, 8), grid(rows, [30, 270, 40, 80, 80]), Spacer(1, 8), p("Total: 22,400.00<br/>Warranty: 3 years")]
    return build(story)


def plain_lines_invoice():
    story = [p("<b>Vision Infotech</b>"), p("Invoice Number: VI-7781"), p("Invoice Date: 21 November 2026"),
             p("Lenovo ThinkPad E14 Gen 5 Laptop - Ryzen 5 7530U, 16 GB RAM, 512 GB SSD"), p("Qty: 1 Unit Price: Rs. 62,500/-"), p("Serial Number: PF3XYZ77"), p("Warranty: 12 months"), p("Total Amount: Rs. 73,750.00 (incl. GST 18%)")]
    return build(story)


def mouse_invoice():
    rows = [["#", "Description", "Qty", "Rate", "Total"], ["1", "Logitech M221 Wireless Mouse", "10", "650.00", "6,500.00"]]
    story = [p("<b>Gadget Hub</b>"), p("Invoice No: GH-221 Dated: 05/11/2026"), grid(rows, [20, 300, 40, 80, 80]), p("Grand Total: 6,500.00")]
    return build(story)


ALL = {"gst_table": gst_table_invoice, "monitor": simple_monitor_invoice, "plain": plain_lines_invoice, "mouse": mouse_invoice}
