"""Printable device labels (30 per US Letter sheet, Avery 5160 layout)."""

from __future__ import annotations

import io

from reportlab.graphics import renderPDF
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas as rl_canvas

from . import pdf as kit

COLUMNS, ROWS = 3, 10
LABEL_W, LABEL_H = 2.625 * inch, 1.0 * inch
LEFT, TOP = 0.1875 * inch, 0.5 * inch
GAP_X = 0.125 * inch


def render_labels(devices, base_url: str) -> bytes:
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=letter)
    c.setTitle("Wipetrail device labels")
    _, height = letter
    base = base_url.rstrip("/")
    for i, device in enumerate(devices):
        slot = i % (COLUMNS * ROWS)
        if i and slot == 0:
            c.showPage()
        col, row = slot % COLUMNS, slot // COLUMNS
        x = LEFT + col * (LABEL_W + GAP_X)
        y = height - TOP - (row + 1) * LABEL_H
        qr_size = LABEL_H - 0.16 * inch
        renderPDF.draw(kit.qr_drawing(base + device.get_absolute_url(), qr_size), c, x + 0.06 * inch, y + 0.08 * inch)
        tx = x + qr_size + 0.14 * inch
        c.setFillColor(kit.INK)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(tx, y + LABEL_H - 0.3 * inch, device.serial_number[:22])
        c.setFont("Helvetica", 7.5)
        c.setFillColor(kit.MUTED)
        c.drawString(tx, y + LABEL_H - 0.47 * inch, device.batch.reference)
        name = " ".join(p for p in (device.make, device.model) if p)
        if name:
            c.drawString(tx, y + LABEL_H - 0.62 * inch, name[:30])
        c.setFillColor(kit.BRAND)
        c.setFont("Helvetica-Bold", 6.5)
        c.drawString(tx, y + 0.14 * inch, "WIPETRAIL · SCAN FOR CUSTODY LOG")
    if not devices:
        c.setFont("Helvetica", 11)
        c.drawString(LEFT, height - TOP - 20, "No devices in this batch yet.")
    c.showPage()
    c.save()
    return buf.getvalue()
