"""Generate a synthetic ruled-table PDF, extract it with pdfplumber, and build a coordinate ledger.

Usage: run.py WORKDIR   (the PDF and overlay PNG are written there, outside the repository)
Prints one JSON document.
"""
import hashlib
import json
import sys
from importlib.metadata import version
from pathlib import Path

import pdfplumber
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

ROWS = [
    ["Item", "Quantity", "Note"],
    ["Widget", "1,250", "ok"],
    ["Gadget", "", "blank quantity"],
    ["Gizmo", "-", "dash quantity"],
    ["Total", "1,250", ""],
]
SETTINGS = {"vertical_strategy": "lines", "horizontal_strategy": "lines"}


def build_pdf(path):
    page = canvas.Canvas(str(path), pagesize=letter, invariant=1)
    page.setFont("Helvetica", 11)
    page.drawString(72, 740, "Synthetic stock report (generated fixture)")
    table = Table(ROWS, colWidths=[120, 100, 160], rowHeights=[22] * len(ROWS))
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.75, colors.black),
                               ("FONT", (0, 0), (-1, -1), "Helvetica", 10)]))
    table.wrapOn(page, 0, 0)
    table.drawOn(page, 72, 600)
    page.save()


def main():
    workdir = Path(sys.argv[1])
    workdir.mkdir(parents=True, exist_ok=True)
    pdf_path = workdir / "synthetic-table.pdf"
    build_pdf(pdf_path)

    ledger, problems = [], []
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[0]
        tables = page.find_tables(table_settings=SETTINGS)
        table = tables[0]
        extracted = table.extract()
        for r, (row, texts) in enumerate(zip(table.rows, extracted)):
            for c, (bbox, text) in enumerate(zip(row.cells, texts)):
                entry = {"page": page.page_number, "table": 0, "row": r, "column": c,
                         "bbox": None if bbox is None else [round(v, 2) for v in bbox],
                         "coordinate_system": "x0-top-x1-bottom-pdf-points", "raw_text": text}
                if bbox is None:
                    problems.append(f"cell {r},{c} has no geometry")
                else:
                    x0, top, x1, bottom = bbox
                    inside_page = 0 <= x0 < x1 <= page.width and 0 <= top < bottom <= page.height
                    inside_table = (table.bbox[0] <= x0 and table.bbox[1] <= top
                                    and x1 <= table.bbox[2] and bottom <= table.bbox[3])
                    recovered = page.crop(bbox).extract_text()
                    entry["text_from_bbox"] = recovered
                    if not (inside_page and inside_table):
                        problems.append(f"cell {r},{c} bbox escapes page or table")
                    if recovered != (text or ""):
                        problems.append(f"cell {r},{c} text does not round-trip through its bbox")
                ledger.append(entry)

        # Negative control: a bbox shifted one row down must not reproduce the cell text.
        target = next(e for e in ledger if e["row"] == 1 and e["column"] == 1)
        x0, top, x1, bottom = target["bbox"]
        shifted = page.crop((x0, bottom, x1, bottom + (bottom - top))).extract_text()

        widget_word = next(w for w in page.extract_words() if w["text"] == "1,250")
        first_char = page.chars[0]
        overlay = workdir / "overlay.png"
        page.to_image(resolution=72).debug_tablefinder(SETTINGS).save(str(overlay))

        report = {
            "versions": {n: version(n) for n in ("pdfplumber", "pdfminer.six", "pypdfium2", "reportlab")},
            "pdf_sha256": hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
            "page": {"page_number": page.page_number, "width": float(page.width),
                     "height": float(page.height), "rotation": page.rotation,
                     "bbox": [float(v) for v in page.bbox],
                     "lines": len(page.lines), "rects": len(page.rects), "chars": len(page.chars)},
            "table_settings": SETTINGS,
            "tables_found": len(tables),
            "table_bbox": [round(v, 2) for v in table.bbox],
            "shape": [len(extracted), len(extracted[0])],
            "extracted_rows": extracted,
            "matches_source_rows": extracted == ROWS,
            "blank_cell_value": extracted[2][1],
            "dash_cell_value": extracted[3][1],
            "ledger_cells": len(ledger),
            "ledger_sample": target,
            "problems": problems,
            "negative_control": {"shifted_bbox_text": shifted,
                                 "differs_from_cell": shifted != target["raw_text"]},
            "coordinate_probe": {
                "word_1250": {k: round(float(widget_word[k]), 2) for k in ("x0", "top", "x1", "bottom")},
                "first_char_keys": {k: round(float(first_char[k]), 2) for k in ("top", "bottom", "y0", "y1")},
                "top_equals_height_minus_y1": abs(first_char["top"] - (float(page.height) - first_char["y1"])) < 1e-6,
            },
            "overlay_written": overlay.exists(),
        }
    report["every_cell_traces_to_coordinates"] = (not problems and report["ledger_cells"] == 15
                                                  and report["negative_control"]["differs_from_cell"])
    print(json.dumps(report, indent=2))
    return 0 if report["every_cell_traces_to_coordinates"] else 1


if __name__ == "__main__":
    sys.exit(main())
