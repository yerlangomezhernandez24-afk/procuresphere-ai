"""Process a bounded text-only PDF request. Invoked as a short-lived child."""

import io
import json
import sys

from pypdf import PdfReader


def extract(blob):
    reader = PdfReader(io.BytesIO(blob), strict=True)
    if reader.is_encrypted:
        return {"issues": ["encrypted_pdf"], "pages": []}
    if len(reader.pages) > 15:
        return {"issues": ["page_limit"], "pages": []}
    pages = []
    for page in reader.pages:
        content = page.get_contents()
        if content is not None and len(content.get_data()) > 1_048_576:
            return {"issues": ["content_limit"], "pages": []}
        pages.append((page.extract_text() or "")[:16000])
    return {"pages": pages, "issues": [] if any(page.strip() for page in pages) else ["scan_manual_review"]}


if __name__ == "__main__":
    try:
        result = extract(sys.stdin.buffer.read(2_097_153))
    except Exception:
        result = {"issues": ["malformed_pdf"], "pages": []}
    sys.stdout.write(json.dumps(result, ensure_ascii=True))
