# Invoice import guide (plan item 6)

Upload a vendor invoice PDF → the system reads it into a draft → a person checks and corrects it → only on approval are the assets created, one per serial number, in one transaction.

## Using it

1. **Assets → Add asset → From an invoice PDF** (module `invoices`; Read to view drafts, Write to upload and register). Optionally choose an asset type: it fills the units the invoice does not classify. All past imports: **Assets → Invoice imports** (`/assets/invoices`).
2. **Upload invoice PDF** (PDF only, up to 10 MB). The file is kept unchanged with its SHA-256 checksum.
3. The review screen (`/assets/invoices/:id`) shows the original PDF beside the fields:
   - Invoice details: vendor (matched by GSTIN, then name), invoice number, date, PO number, taxable value, tax, total — each with the value read from the PDF and a validation badge (*Read from invoice*, *Check*, *Needs fixing*, *Entered*).
   - Units: one row per unit with asset type, brand, model, serial number, unit price, tax, warranty months, processor, RAM, storage. Values the reader guessed are shaded amber.
   - Problems ("errors") block registration; "warnings" ask for a check.
4. Correct anything, **Save corrections** (validation runs again), then **Register N assets**. Or **Reject** with a reason. After registration the fields are locked.

## Checks

Blocking: same file uploaded before; vendor not in the vendor list; invoice number or date missing; date in the future; same vendor + invoice number already imported; a unit without serial number, asset type, brand/model or unit price; a serial repeated on the invoice or already belonging to an asset.

Warnings: unit count differs from the quantities on the invoice; units + tax differ from the invoice total by more than ₹1; warranty not found; a header field that was guessed.

Database guard: an invoice can become assets only once per vendor (unique index on vendor + invoice number for approved imports).

## What gets created

Per unit: asset with the next asset code for its type, vendor, brand, model, serial, purchase and received date = invoice date, purchase cost = unit price + unit tax, warranty months and expiry, status Available, condition New, specifications (processor/RAM/storage). Its history says "Added from invoice … approved by …" and stores the extracted and approved values. The audit trail records the upload, each correction, and the approval with the list of asset codes and the extracted vs approved header.

Each asset keeps its link to the invoice (`invoice_import_items.asset_id`). The asset page shows **Registered from invoice …** in its Attachments section with the vendor, date and import reference; people with Invoices read access can **View invoice** (the original PDF), download it or open the import. People with only Assets access see the reference but not the PDF, as before. The PDF is stored once (in `files`), not copied onto each asset.

An asset registered from an invoice cannot be deleted (the invoice refers to it); retire it with Dump. The same applies to an asset named in an approval request or a ticket.

## Reading technology (provider-independent)

| Step | Default | Optional |
|---|---|---|
| Text from a digital PDF | `pypdf` (added to `requirements.txt`) | — |
| Text from a scanned PDF | marked **Enter by hand** | OCR runs automatically if `pytesseract`, `pdf2image` and the Tesseract program are installed |
| Fields from the text | built-in rule-based reader (labels such as "Invoice No", GSTIN, "Serial No", "Grand Total"); nothing leaves the server | `INVOICE_AI_PROVIDER=local_http` sends the text to `INVOICE_AI_URL` (an approved internal model server) |

No cloud AI provider is built in. Sending invoices to an external AI service needs a management decision and a data-handling policy first. The `local_http` provider expects this JSON back:

```json
{
  "vendor_name": "...", "vendor_gstin": "...", "invoice_no": "...", "invoice_date": "dd/mm/yyyy",
  "po_number": "...", "subtotal": "157000.00", "tax_total": "28260.00", "grand_total": "185260.00",
  "lines": [{"description": "...", "quantity": 2, "unit_price": "78500.00", "amount": "157000.00",
             "brand": "Dell", "model": "Latitude 5450", "asset_type": "LAPTOP", "warranty_months": 36}],
  "serial_numbers": ["ABC1234", "ABC1235"]
}
```

Rule-based fields found next to their labels take priority; the model only fills gaps.

## Vendor Asset Information Requirement Form

**Vendor requirement form** on the Invoice import page downloads a one-page PDF (`GET /api/invoice-imports/requirement-form`) listing what every invoice must carry: vendor GSTIN, invoice number and date, our PO number, description/brand/model, quantity, unit price, tax, totals, **the serial number of every unit**, warranty period and start date, and for laptops/desktops processor, RAM and storage. Send it to vendors before relying on automatic reading.

## Limits and next steps

- Accuracy has been measured only on generated test invoices. Collect about 20 real invoices from the main vendors and measure field accuracy before go-live (plan target, for example 90%).
- Multi-page tables, invoices with serials in a separate Excel attachment, and scanned invoices without OCR need manual entry.
- `backend/tests/integration/test_invoice_import.py` (9 tests) and `test_invoice_migration.py` (2 tests).
