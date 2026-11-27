"""Regenerate the synthetic reconciliation corpus using ReportLab."""

import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1] / "backend/tests/fixtures/phase3"
ROOT.mkdir(parents=True, exist_ok=True)
PRIMARY = {
    "invoice_number": "SYN-INV-030", "issued_on": "2026-11-25", "due_on": "2026-12-25",
    "currency": "USD", "reported_total": "3000.00", "terms": "30 days",
    "lines": [{"item_code": "IT-01", "description": "Equipos verificados", "unit": "EACH", "quantity": "30",
               "unit_cost": "100.00", "discount_rate": "0", "tax_rate": "0", "order_position": "1", "extra": "0"}],
}
ALTERNATE = {
    "invoice_number": "SYN-TAX-010", "issued_on": "2026-11-25", "due_on": "2026-12-25", "currency": "CRC",
    "reported_total": "118.65", "terms": "30 dias",
    "lines": [{"item_code": "SERV-1", "description": "Servicio sintetico", "unit": "HOUR", "quantity": "2.500",
               "unit_cost": "44.00", "discount_rate": "5", "tax_rate": "13", "order_position": "2", "extra": "0.50"}],
}
MISSING = {name: value for name, value in PRIMARY.items() if name != "due_on"}
MISSING["invoice_number"] = "SYN-FALTANTE"


def render(filename, data, variant="english"):
    pdf = canvas.Canvas(str(ROOT / filename), pagesize=letter, invariant=1)
    pdf.setTitle("Synthetic financial document")
    pdf.setFillColor(colors.HexColor("#10364a"))
    pdf.rect(0, 711, 612, 81, fill=1, stroke=0)
    pdf.setFillColor(colors.white)
    pdf.setFont("Helvetica-Bold", 21)
    pdf.drawString(48, 750, "SYNTHETIC SUPPLIER INVOICE" if variant == "english" else "FACTURA SINTETICA")
    pdf.setFont("Helvetica", 10)
    pdf.drawString(48, 730, "ProcureSphere QA corpus | No tax or payment effect")
    pdf.setFillColor(colors.HexColor("#173248"))
    labels = ("Invoice number", "Issued", "Due", "Currency", "Total", "Terms") if variant == "english" else (
        "Factura", "Emision", "Vence", "Moneda", "Total", "Condiciones")
    header = ("invoice_number", "issued_on", "due_on", "currency", "reported_total", "terms")
    y = 670
    for key, label in zip(header, labels, strict=True):
        if key in data:
            pdf.drawString(48 if variant == "english" else 75, y, f"{label}: {data[key]}")
            y -= 21
    if variant == "conflicting":
        pdf.drawString(75, y, "Total: 3010.00")
        y -= 21
    y -= 16
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(48, y, "LINE EVIDENCE")
    pdf.setFont("Helvetica", 8)
    for line in data["lines"]:
        y -= 24
        pdf.drawString(48, y, "ITEM|" + "|".join(line.values()))
    pdf.showPage()
    pdf.save()


render("complete.pdf", PRIMARY)
render("discount-tax.pdf", ALTERNATE, "spanish")
render("missing-date.pdf", MISSING, "spanish")
render("conflicting-total.pdf", PRIMARY, "conflicting")
scan = canvas.Canvas(str(ROOT / "image-only.pdf"), pagesize=letter, invariant=1)
scan.setStrokeColor(colors.grey)
for x in range(50, 540, 8):
    scan.line(x, 100, x, 680)
scan.showPage()
scan.save()
(ROOT / "complete.json").write_text(json.dumps(PRIMARY, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
(ROOT / "valid.xml").write_text(
    """<Invoice xmlns="urn:procuresphere:invoice:1">
  <invoice_number>SYN-XML-010</invoice_number><issued_on>2026-11-25</issued_on><due_on>2026-12-25</due_on>
  <currency>USD</currency><reported_total>118.65</reported_total>
  <lines><line><item_code>SERV-1</item_code><description>Servicio sintetico</description><unit>HOUR</unit>
    <quantity>2.500</quantity><unit_cost>44.00</unit_cost><discount_rate>5</discount_rate><tax_rate>13</tax_rate>
    <order_position>2</order_position><extra>0.50</extra></line></lines>
</Invoice>
""", encoding="utf-8")
(ROOT / "invalid.xml").write_text("<Invoice", encoding="utf-8")
(ROOT / "corrupt.pdf").write_bytes(b"%PDF-1.7\n")
expected_xml = {**{name: value for name, value in ALTERNATE.items() if name != "terms"}, "invoice_number": "SYN-XML-010", "currency": "USD"}
manifest = {
    "complete.pdf": {"state": "EXTRACTED", "fields": PRIMARY},
    "discount-tax.pdf": {"state": "EXTRACTED", "fields": ALTERNATE},
    "missing-date.pdf": {"state": "REVIEW_REQUIRED", "fields": {**MISSING, "due_on": None}},
    "conflicting-total.pdf": {"state": "REVIEW_REQUIRED", "fields": PRIMARY},
    "image-only.pdf": {"state": "UNSUPPORTED", "fields": {}},
    "complete.json": {"state": "EXTRACTED", "fields": PRIMARY},
    "valid.xml": {"state": "EXTRACTED", "fields": expected_xml},
    "invalid.xml": {"state": "FAILED", "fields": {}},
    "corrupt.pdf": {"state": "FAILED", "fields": {}},
}
(ROOT / "expected.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
