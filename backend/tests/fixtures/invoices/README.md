# Synthetic invoice corpus (plan item 6)

Every PDF here is **made up**: fictional vendors and customers, GSTINs that contain the word `TEST`, placeholder
bank details, and a footer on each page that says so. Nothing is copied from a real invoice.

`manifest.json` holds the values each invoice was drawn from (computed from the same figures), so the tests compare
what the invoice import reads with what was printed. `generate_invoices.py` rebuilds the files. The digital PDFs come
back byte for byte; the two scans (E, F) are rendered images and are not byte-reproducible, so the tests always use
the files as committed.

| File | What it tests |
| --- | --- |
| `inv_a_text_standard.pdf` | Digital text PDF, plain layout, CGST + SGST, three item lines, per-unit serial numbers |
| `inv_b_text_sidepanel.pdf` | Different layout: vendor top right, a side panel with the invoice details, buyer below, a 5% line discount; text written out of reading order |
| `inv_c_gst_cgst_sgst.pdf` | GST table: HSN/SAC, taxable value, CGST and SGST each with rate and amount, a service line |
| `inv_d_gst_igst.pdf` | Inter-state sale: IGST only (CGST and SGST empty), rupee sign, round-off |
| `inv_e_scan_clean.pdf` | Scanned image only (no text layer): the real OCR path, CGST + SGST |
| `inv_f_scan_degraded.pdf` | Scanned image, low resolution, blur, skew and JPEG damage: the reader gets values wrong and must say so |
| `inv_g_total_mismatch.pdf` | Digital, deliberately inconsistent: one tax amount and the grand total do not add up |
| `inv_h_no_invoice_number.pdf` | Digital, the invoice number is not on the page |
| `inv_i_not_an_invoice.pdf` | Digital, not an invoice (a meeting note) |
| `inv_j_usd_no_tax.pdf` | Digital, US dollars, no GST |
