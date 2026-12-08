# Invoice import guide (plan item 6)

Upload a vendor invoice PDF → the system reads it into a draft → a person checks and corrects it → only on approval are the assets created, one per serial number, in one transaction.

The reader never "fixes" an invoice. When the numbers on a PDF do not agree with each other, or the scan is hard to read, the draft says so and a person decides.

## Using it

1. **Assets → Invoice imports → Upload invoice PDF** (module `invoices`; Read to view drafts, Write to upload and register). The same upload is reachable from **Assets → Add asset → From an invoice PDF**, where an asset type can be chosen to fill the units the invoice does not classify. (**Add asset from a bill** is the separate single-asset autofill and is unchanged.)
2. **Upload invoice PDF** (PDF only, up to 10 MB). The file is kept unchanged with its SHA-256 checksum.
3. The review screen (`/assets/invoices/:id`) shows the original PDF beside the fields:
   - Invoice details: vendor (matched by GSTIN, then name), invoice number, invoice date, due date, PO number, currency, taxable value, CGST, SGST, IGST, total tax, invoice total. Each row shows the value read from the PDF and a badge: *Read from invoice*, *Check*, *Needs fixing*, *Entered* (typed by a person), *Not on invoice* (nothing was read and nothing was typed, for example IGST on a CGST + SGST invoice).
   - **Also read from the PDF (not saved as fields)**: the party billed, payment terms, discount, round off. They are shown so the numbers can be compared; they are not stored as fields.
   - Units: one row per unit with asset type, brand, model, serial number, unit price, tax, warranty months, processor, RAM, storage. Values the reader guessed are shaded amber.
   - Problems ("errors") block registration; "warnings" ask for a check. A warning names every field it is about, and each of them shows *Check*.
4. Correct anything, **Save corrections** (validation runs again), then **Register N assets**. Or **Reject** with a reason. After registration the fields are locked. A value a person has typed or changed is kept as *Entered* and is no longer treated as a guess.

## Which PDF field fills which field

| On the invoice | Extracted field | Saved in (`invoice_imports`) | Review screen |
|---|---|---|---|
| Supplier name, GSTIN | `vendor_name`, `vendor_gstin` | `vendor_id` (matched to the vendor list) | Vendor |
| Invoice No / Invoice Number / Bill No | `invoice_no` | `invoice_no` | Invoice number |
| Invoice Date | `invoice_date` | `invoice_date` | Invoice date |
| Due Date / Payment due | `due_date` | `due_date` | Due date |
| PO No / Purchase Order | `po_number` | `po_number` | PO number |
| ₹ / Rs / INR / $ / USD … | `currency` | `currency` (INR when the invoice does not say, with a warning) | Currency |
| Taxable value / Sub total | `subtotal` | `subtotal` | Taxable value |
| CGST, SGST, IGST amounts | `cgst`, `sgst`, `igst` | `cgst`, `sgst`, `igst` | CGST, SGST, IGST |
| Total GST / Total tax | `tax_total` | `tax_total` | Total tax |
| Grand Total / Amount payable | `grand_total` | `grand_total` | Invoice total |
| Table rows, serial numbers | `lines`, `serial_numbers` | `invoice_import_items` (one row per unit) | Units |

A value is read only from beside its own label (or directly under it, when the layout prints labels above values). "Invoice No: INV-2026-0042" fills Invoice number only; "Grand Total ₹1,18,000" fills Invoice total, never the taxable value or tax. Customer details are read only under a heading such as *Bill to* / *Buyer* and are never used as the vendor.

## Checks

Blocking: same file uploaded before; vendor not in the vendor list; invoice number or date missing; date in the future; same vendor + invoice number already imported; no units; a unit without serial number, asset type, brand/model or unit price; a serial repeated on the invoice or already belonging to an asset.

A document that is not an invoice (no invoice number, date, total or tax number found) is opened as a manual draft: "This does not look like an invoice", nothing is guessed, and registering stays disabled until the missing fields are entered.

Warnings (the invoice's own arithmetic; nothing is corrected, the values involved are named):

- quantity × rate (less any line discount) differs from the line amount;
- the items found add up to less than the taxable value (a service or freight line, or an item that was not read), or to more than it;
- CGST + SGST + IGST differ from the tax total;
- CGST and SGST are not equal; IGST appears together with CGST/SGST;
- a tax amount differs from its printed rate × taxable value;
- taxable value + tax (+ printed round off) differs from the invoice total by more than ₹1. When the taxable value was not read, the value implied by the tax lines is used for the comparison (and is never stored);
- unit count differs from the quantities on the invoice; warranty not found; currency not stated.

Scanned invoices: every field read by OCR carries the reader's own score. Fields below 88%, and any text that could be read two ways (0/O, 1/l/I, 5/S, 8/B), are marked *Check* with "was read unclearly from the scan". When the whole scan averages below 85% every field is marked *Check* and the review says so. A value read from a poor scan is never presented as trusted.

Database guard: an invoice can become assets only once per vendor (unique index on vendor + invoice number for approved imports).

## What gets created

Per unit: asset with the next asset code for its type, vendor, brand, model, serial, purchase and received date = invoice date, purchase cost = unit price + unit tax, warranty months and expiry, status Available, condition New, specifications (processor/RAM/storage). Its history says "Added from invoice … approved by …" and stores the extracted and approved values. The audit trail records the upload, each correction, and the approval with the list of asset codes and the extracted vs approved header.

Each asset keeps its link to the invoice (`invoice_import_items.asset_id`). The asset page shows **Registered from invoice …** in its Attachments section with the vendor, date and import reference; people with Invoices read access can **View invoice** (the original PDF), download it or open the import. People with only Assets access see the reference but not the PDF, as before. The PDF is stored once (in `files`), not copied onto each asset.

An asset registered from an invoice cannot be deleted (the invoice refers to it); retire it with Dump. The same applies to an asset named in an approval request or a ticket.

## Which asset type a unit gets

The reader names the **kind** of each item from its description: laptop, desktop, monitor, mouse or keyboard. The company's master list of asset types has its own codes, so the kind is looked up there, never compared with a code by hand (`backend/app/services/invoice_asset_types.py`):

1. the active type whose code is the kind (`LAPTOP`, `DESKTOP`, `MONITOR`, `MOUSE`);
2. a code the kind is known to be stored under: a keyboard is the type **`KEYBD`** (named KEYBOARD);
3. the one active type whose name is the kind.

| Read from the invoice | Asset type chosen (seeded master list) |
|---|---|
| laptop, notebook, ThinkPad, Latitude … | `LAPTOP` (Laptop) |
| desktop, workstation, OptiPlex … | `DESKTOP` (Desktop) |
| monitor, display | `MONITOR` (Monitor) |
| mouse | `MOUSE` (Mouse) |
| keyboard | `KEYBD` (Keyboard) |

Nothing is guessed. The unit is left on **Choose…** (and registering is blocked until a person picks) when the invoice names a product that is not one of these kinds (a network switch, webcam, headset, printer), when the item is an accessory (laptop bag, battery or charger, monitor stand or arm, mouse pad, keyboard cover) or a set (keyboard and mouse combo), when the master list has no active type for the kind, or when two active types have the kind's name. Nothing is created in the master list and no type is renamed. A type picked on **Add asset** fills only the units the reader did not classify; a person's own choice on the review screen is kept. The same lookup compares the type chosen on the single-asset bill autofill with what the bill lists.

## What each item carries (warranty and serial numbers)

The warranty and the serial numbers printed under an item belong to that item, both for the multi-unit import and for the single-asset bill autofill (`item_blocks` in `invoice_lines.py`; `ExtractedLine.serials`):

- a warranty statement under an item ("3 Years on-site warranty", "36 months warranty", "Warranty: 1 year") is read for that item only; an item with no statement keeps **no warranty** and is reported as "Warranty period not found" (a warning), it never takes the one of the item above;
- a description that carries on in a line of its own (for example "Switch" under a switch model) stays part of the item above it, together with the serial numbers and warranty written below;
- the bill autofill fills the serial number printed under the item it chose, never one printed under another item. When the serial numbers are printed under other items it says so and leaves the field empty;
- the autofill adds a note when the item it chose is a guess: several lines of the chosen type, or no line the reader could recognise as that type (for example a network switch while Router is selected). The type the person chose is never changed.

## Reading technology (provider-independent)

| Step | Default | Optional |
|---|---|---|
| Text from a digital PDF | `pypdfium2` text rectangles, grouped into rows by position and spaced into columns (no fixed coordinates, so different layouts read the same way); `pypdf` is the fallback | — |
| Text from a scanned PDF or photo | `rapidocr-onnxruntime` (pure pip, no system program) on pages drawn by `pypdfium2`. Pages are processed in memory: no temporary files are written | Tesseract (`pytesseract`, `pdf2image`) is used instead if RapidOCR is not installed |
| Fields from the text | built-in rule-based reader (labels such as "Invoice No", GSTIN, "Serial No", "Grand Total"); nothing leaves the server | `INVOICE_AI_PROVIDER=local_http` sends the text to `INVOICE_AI_URL` (an approved internal model server) |

**AI provider: none by default.** The rule-based path works on its own and is the only one tested. No cloud AI provider is built in, and no key or credential is needed. Sending invoices to an external AI service needs a management decision and a data-handling policy first. The `local_http` provider expects this JSON back:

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

## File handling and access

- Only real PDFs are accepted (the file must start with `%PDF-`); anything else is refused with a plain message. Maximum size 10 MB (`max_upload_bytes`).
- A damaged PDF, a password-protected PDF, and an OCR failure each produce a clear message ("could not be opened", "password protected", "looks like a scanned invoice, enter by hand"). No stack trace or file path is returned.
- The uploaded name is reduced to its file name (no folders, no `..`). The PDF is stored in the database (`files`), not on disk, so there is no path to escape.
- Everything needs a signed-in user with the `invoices` module (Read to view, Write to upload, correct, register or reject). The original PDF follows the same rule.

## Vendor Asset Information Requirement Form

**Vendor requirement form** on the Invoice import page downloads a one-page PDF (`GET /api/invoice-imports/requirement-form`) listing what every invoice must carry: vendor GSTIN, invoice number and date, our PO number, description/brand/model, quantity, unit price, tax, totals, **the serial number of every unit**, warranty period and start date, and for laptops/desktops processor, RAM and storage. Send it to vendors before relying on automatic reading.

## Test invoices

`backend/tests/fixtures/invoices/` holds ten **synthetic** PDFs (invented companies, GSTINs containing "TEST", no real vendor, customer, bank or invoice data) and `manifest.json` with the expected values of every field. They are regenerated by `generate_invoices.py` and described in its `README.md`: a standard text invoice, a side-panel layout, CGST + SGST with HSN/SAC, IGST, a clean scan and a degraded scan (both through the real OCR), a total mismatch, a missing invoice number, a non-invoice and a USD invoice without tax.

Tests: `backend/tests/unit/test_invoice_fields.py` and `test_invoice_checks.py` (reading and arithmetic), `test_invoice_item_details.py` (warranty and serial numbers per item, which item the autofill uses), `backend/tests/integration/test_invoice_corpus.py` (upload → review → correct → register for every PDF, field-swap guards, file handling), `test_invoice_import.py`, `test_invoice_asset_link.py`, `test_invoice_migration.py`, `test_invoice_tax_migration.py`; frontend `InvoiceReview.test.tsx` and `InvoiceImports.test.tsx`.

## Limits and next steps

- Accuracy has been measured only on the synthetic invoices above. Collect about 20 real invoices from the main vendors and measure field accuracy before go-live (plan target, for example 90%). Real layouts will differ; new label wordings are added to the rule-based reader.
- OCR can misread a digit on a poor scan. The reader flags it (low score, tax arithmetic, missing fields) but cannot know the true value; a person must check against the PDF.
- Multi-page tables, invoices with serials in a separate Excel attachment, and scanned invoices that cannot be read at all need manual entry.

## Status and future enhancements

Task 6 was approved as **completed in development** on 7 December 2026. The validation rules in *Checks* are final: the extra proposals (due date against invoice date, zero or missing totals, vendor GSTIN comparison, active asset type at approval, blocking on arithmetic mismatches with an IT Admin override and its audit workflow) were declined and are not built.

Recorded as future enhancements only, none approved:

| Ref | Enhancement |
|---|---|
| C1 | Show invoice number, PO and quantity on the single-asset Add asset form |
| C2 | Fill nothing from a line of another recognised kind when no line matches the chosen type |
| C3 | Record the unit cost net of discount |
| C4 | Currency note on the single-asset bill autofill (for example a USD bill) |
| C5 | Better brand and model reading, more product kinds (printer, switch, webcam), more vendor layouts, faster OCR |
| C6 | Take serial numbers per item when the multi-unit import creates assets |
- Migration `a9d4b7e1c3f5` adds due date, CGST, SGST and IGST to `invoice_imports`; it must be applied to a database before this version runs against it.
