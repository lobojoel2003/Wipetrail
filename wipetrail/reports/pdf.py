"""Donor impact report PDF."""

from __future__ import annotations

import io
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, Spacer

from wipetrail.core import pdf as kit

from .impact import Impact


def render_impact_pdf(impact: Impact) -> bytes:
    st = kit.styles()
    org = settings.WIPETRAIL
    buf = io.BytesIO()
    pagesize = kit.page_size()
    donor_name = impact.donor.name if impact.donor else "All donors"
    width = pagesize[0] - 2 * kit.MARGIN

    def header(canvas, d):
        w, h = d.pagesize
        canvas.saveState()
        canvas.setFillColor(kit.BRAND)
        canvas.rect(0, h - 5, w, 5, stroke=0, fill=1)
        kit.draw_logo(canvas, kit.MARGIN, h - 22 * mm, 9 * mm)
        canvas.setFillColor(kit.INK)
        canvas.setFont("Helvetica-Bold", 11)
        canvas.drawString(kit.MARGIN + 12 * mm, h - 16 * mm, org["ORG_NAME"])
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(kit.MUTED)
        canvas.drawString(kit.MARGIN + 12 * mm, h - 20 * mm, "Impact report")
        canvas.drawRightString(w - kit.MARGIN, h - 16 * mm, timezone.localdate().strftime("%B %-d, %Y"))
        canvas.restoreState()

    period = ""
    if impact.start or impact.end:
        period = f" · {impact.start or '…'} to {impact.end or 'today'}"
    doc, later = kit.make_doc(
        buf,
        title=f"Impact report: {donor_name}",
        author=org["ORG_NAME"],
        first_top=30 * mm,
        later_top=30 * mm,
        on_first=header,
        on_later=header,
    )
    story = [
        later,
        Paragraph("What your computers did next", st["title"]),
        Spacer(1, 4),
        Paragraph(f"{escape(donor_name)}{escape(period)}", st["subtitle"]),
        Spacer(1, 12),
        kit.facts_table(
            [
                (str(impact.devices), "computers donated"),
                (str(impact.handed_off), "now with families"),
                (str(len(impact.towns)), "towns reached"),
                (f"{impact.kg_diverted:g} kg", "kept out of landfill (est.)"),
            ],
            width,
        ),
        Spacer(1, 12),
        Paragraph(
            f"Every one of the {impact.sanitized} computers that have been processed had its storage sanitized "
            f"before refurbishing: {impact.drives} drives in all. "
            + (
                f"{impact.recycled} computer{'s' if impact.recycled != 1 else ''} could not be reused and "
                f"{'were' if impact.recycled != 1 else 'was'} recycled. "
                if impact.recycled
                else ""
            )
            + (
                f"{impact.in_progress} {'are' if impact.in_progress != 1 else 'is'} still in the workshop."
                if impact.in_progress
                else ""
            ),
            st["base"],
        ),
        Paragraph("Where they went", st["h2"]),
    ]
    if impact.towns:
        story.append(kit.MapFlowable(impact.points, width, 100 * mm))
        story.append(Spacer(1, 8))
        rows = [["Town", "Computers"]] + [[t["label"], str(t["devices"])] for t in impact.towns]
        story.append(kit.data_table(rows, [width * 0.8, width * 0.2]))
    else:
        story.append(Paragraph("No computers have been handed off yet.", st["small"]))

    if any(impact.grades.values()):
        story.append(Paragraph("Condition after refurbishing", st["h2"]))
        labels = {"A": "A · like new", "B": "B · good", "C": "C · fair"}
        rows = [["Grade", "Computers"]] + [[labels[g], str(n)] for g, n in impact.grades.items()]
        story.append(kit.data_table(rows, [width * 0.8, width * 0.2]))
    if impact.partners:
        story.append(Paragraph("Delivered with", st["h2"]))
        rows = [["Partner", "Computers"]] + [[p["partner"], str(p["devices"])] for p in impact.partners]
        story.append(kit.data_table(rows, [width * 0.8, width * 0.2]))
    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            "Wipetrail records the town each computer went to, never a family's name or address. The landfill "
            f"figure assumes {org['AVERAGE_DEVICE_KG']:g} kg per reused computer.",
            st["small"],
        )
    )
    footer = f"{org['ORG_NAME']} · Impact report · {donor_name}"
    doc.build(story, canvasmaker=kit.numbered_canvas(footer))
    return buf.getvalue()
