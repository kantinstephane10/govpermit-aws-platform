"""Bounded PDF text extraction in a separate Linux process, plus sample certificates."""

import io
import subprocess
import sys
import textwrap
from pathlib import Path


def certificate(case):
    from reportlab.pdfgen.canvas import Canvas

    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(612, 792))
    c.setTitle("GovPermit | " + case["id"])
    c.setFillColorRGB(0.05, 0.18, 0.26)
    c.rect(0, 630, 612, 162, fill=1, stroke=0)
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(44, 742, "GOVPERMIT    /    CITY OF NORTHBRIDGE")
    c.setFont("Helvetica-Bold", 30)
    c.drawString(44, 676, "Permit approval")
    y = 584
    for label, field in [
        ("Reference", "id"),
        ("Permit category", "category"),
        ("Project", "title"),
        ("Site", "address"),
        ("Applicant", "applicant"),
        ("Decision date (UTC)", "updated"),
    ]:
        c.setFillColorRGB(0.02, 0.42, 0.41)
        c.setFont("Helvetica-Bold", 11)
        c.drawString(44, y, label.upper())
        c.setFont("Helvetica", 14)
        c.setFillColorRGB(0.05, 0.18, 0.26)
        for line in textwrap.wrap(case[field], 42):
            y -= 19
            c.drawString(44, y, line)
        y -= 32
    c.setFont("Helvetica-Bold", 12)
    c.drawString(44, 52, "TRAINING COPY ONLY    /    NO LEGAL VALIDITY")
    c.save()
    return buf.getvalue()


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (4, 4))
    from pypdf import PdfReader

    reader = PdfReader(sys.stdin.buffer if sys.stdin.buffer.seekable() else io.BytesIO(sys.stdin.buffer.read()))
    if reader.is_encrypted or len(reader.pages) != 1:
        sys.exit(1)
    if sys.argv[-1] == "validate":
        sys.exit(0)
    sys.stdout.buffer.write(reader.pages[0].extract_text()[:6000].encode())


def inspect_upload(source, filename, size, digest, managed):
    import codecs
    import re

    from .store import CHUNK

    pdf = filename.lower().endswith(".pdf")
    decoder = codecs.getincrementaldecoder("utf-8-sig")()
    preview = ""
    while True:
        block = source.read(CHUNK)
        if block:
            digest.update(block)
        if not pdf:
            text = decoder.decode(block, final=not block)
            if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
                raise ValueError("Invalid text")
            if len(preview) < 6000:
                preview += (text if preview else text.lstrip())[:6000-len(preview)]
        if not block:
            break
    source.seek(0)
    if not pdf:
        if not preview:
            raise ValueError("Empty text")
        return preview.rstrip() or preview
    # Use the seekable spool directly. Large PDFs bypass synchronous Textract.
    remote = managed and size <= 2 * 1024**2
    result = subprocess.run(
        [sys.executable, "-I", str(Path(__file__).resolve()),
         "validate" if remote else "extract"],
        stdin=source, capture_output=True, timeout=15, check=True,
    )
    source.seek(0)
    if remote:
        return None
    preview = result.stdout.decode().strip()
    if not preview:
        raise ValueError("No selectable text")
    return preview[:6000]
