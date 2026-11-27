import json
import re
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

from .models import ExtractedField, ExtractionResult

NAMESPACE = "urn:procuresphere:invoice:1"
HEADERS = ("invoice_number", "fiscal_key", "issued_on", "due_on", "currency", "terms", "reported_total")
LINE_FIELDS = ("item_code", "description", "unit", "quantity", "unit_cost", "discount_rate", "tax_rate", "order_position", "extra")
REQUIRED = {"invoice_number", "issued_on", "due_on", "currency", "reported_total"}
UNSAFE_XML = re.compile(r"<\s*!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
PDF_FIELDS = {
    "invoice number": "invoice_number", "factura": "invoice_number",
    "issued": "issued_on", "emision": "issued_on", "due": "due_on", "vence": "due_on",
    "currency": "currency", "moneda": "currency", "terms": "terms", "condiciones": "terms",
    "total": "reported_total", "fiscal key": "fiscal_key",
}


def decode(blob: bytes) -> str:
    text = blob.decode("utf-8-sig")
    if "\x00" in text:
        raise ValueError("utf8_required")
    return text


def scalar(item):
    if type(item) in (str, int) and len(str(item)) <= 2000:
        return str(item)
    raise ValueError("unsupported_field_value")


def field(name, value, method, page=None, fragment=None):
    return ExtractedField(field=name, original=value, normalized=value.strip(),
                          page=page, fragment=fragment or value, method=method)


def result(payload, evidence, method, pages=None, issues=None):
    findings = issues or []
    if not REQUIRED <= payload.keys():
        findings.extend(sorted("missing:" + name for name in REQUIRED - payload.keys()))
    if not payload.get("lines"):
        findings.append("missing:lines")
    return ("REVIEW_REQUIRED" if findings else "EXTRACTED", method,
            ExtractionResult(fields=evidence, payload=payload, pages=pages or [], issues=findings))


def structured(data, method):
    if not isinstance(data, dict) or data.keys() - set(HEADERS) - {"lines"}:
        raise ValueError("unsupported_structure")
    rows = data.get("lines", [])
    if not isinstance(rows, list) or len(rows) > 50:
        raise ValueError("line_limit")
    payload = {key: scalar(data[key]) for key in HEADERS if data.get(key) is not None}
    evidence = [field(key, value, method) for key, value in payload.items()]
    payload["lines"] = []
    for row in rows:
        if not isinstance(row, dict) or row.keys() - set(LINE_FIELDS):
            raise ValueError("unsupported_line")
        clean = {key: scalar(value) for key, value in row.items() if value is not None}
        index = len(payload["lines"]) + 1
        evidence.extend(field(f"lines.{index}.{name}", value, method) for name, value in clean.items())
        payload["lines"].append(clean)
    return result(payload, evidence, method)


def reject_duplicates(entries):
    data = dict(entries)
    if len(data) != len(entries):
        raise ValueError("duplicate_field")
    return data


def xml_data(blob):
    text = decode(blob)
    if UNSAFE_XML.search(text):
        raise ValueError("xml_declarations_forbidden")
    root = ET.fromstring(text)
    if root.tag != f"{{{NAMESPACE}}}Invoice":
        return None
    if root.attrib or sum(1 for _ in root.iter()) > 530:
        raise ValueError("unsupported_structure")
    prefix = f"{{{NAMESPACE}}}"

    def name(element):
        if not element.tag.startswith(prefix) or element.attrib:
            raise ValueError("unsupported_structure")
        return element.tag[len(prefix):]

    def value(element):
        if len(element):
            raise ValueError("unsupported_structure")
        return element.text or ""

    values = []
    for element in root:
        key = name(element)
        if key == "lines":
            line_rows = []
            for line in element:
                if name(line) != "line":
                    raise ValueError("unsupported_structure")
                line_rows.append(reject_duplicates([(name(entry), value(entry)) for entry in line]))
            values.append((key, line_rows))
        else:
            values.append((key, value(element)))
    return reject_duplicates(values)


def pdf_data(blob):
    worker = Path(__file__).with_name("pdf_worker.py")
    try:
        done = subprocess.run([sys.executable, "-I", str(worker)], input=blob, capture_output=True,
                              check=True, timeout=6, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        output = json.loads(done.stdout)
    except subprocess.TimeoutExpired:
        return "FAILED", "pdf_text_v1", ExtractionResult(issues=["processing_timeout"])
    except (OSError, subprocess.CalledProcessError, ValueError):
        return "FAILED", "pdf_text_v1", ExtractionResult(issues=["processing_failed"])
    method = "pdf_text_v1"
    pages, findings = output["pages"], output["issues"]
    if findings:
        return ("UNSUPPORTED" if findings == ["scan_manual_review"] else "FAILED",
                method, ExtractionResult(pages=pages, issues=findings))
    payload = {"lines": []}
    evidence = []
    for number, page in enumerate(pages, 1):
        for fragment in page.splitlines():
            label, delimiter, value = fragment.partition(":")
            key = PDF_FIELDS.get(label.strip().casefold())
            if key and delimiter and value.strip():
                if key in payload and payload[key] != value.strip():
                    findings.append("conflicting:" + key)
                elif key not in payload:
                    payload[key] = value.strip()
                evidence.append(field(key, value, method, number, fragment))
            if fragment.startswith("ITEM|") and len(payload["lines"]) < 50:
                parts = fragment.split("|")[1:]
                if len(parts) not in (7, 8, 9):
                    findings.append("invalid:line")
                    continue
                line = dict(zip(LINE_FIELDS, map(str.strip, parts), strict=False))
                line = {key: value for key, value in line.items() if value}
                index = len(payload["lines"]) + 1
                payload["lines"].append(line)
                evidence.extend(field(f"lines.{index}.{name}", value, method, number, fragment)
                                for name, value in line.items())
    return result(payload, evidence, method, pages, findings)


def parse_document(mime: str, blob: bytes):
    if mime == "application/pdf":
        return pdf_data(blob)
    method = "xml_synthetic_v1" if mime == "application/xml" else "json_synthetic_v1"
    try:
        data = (xml_data(blob) if mime == "application/xml"
                else json.loads(decode(blob), parse_float=str, parse_constant=lambda _: None,
                                object_pairs_hook=reject_duplicates))
        if data is None and mime == "application/xml":
            return "UNSUPPORTED", method, ExtractionResult(issues=["xml_schema_not_supported"])
        return structured(data, method)
    except ET.ParseError:
        return "FAILED", method, ExtractionResult(issues=["malformed_xml"])
    except (json.JSONDecodeError, UnicodeError, RecursionError):
        return "FAILED", method, ExtractionResult(issues=["malformed_document"])
    except ValueError as error:
        return "FAILED", method, ExtractionResult(issues=[str(error)])
