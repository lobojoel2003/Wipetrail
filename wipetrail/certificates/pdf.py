"""The donor certificate PDF, rendered entirely from the signed payload so the
document and its embedded manifest can never disagree."""

from __future__ import annotations

import io
from datetime import datetime
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import CondPageBreak, KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

from wipetrail.core import pdf as kit
from wipetrail.geo.maps import MapPoint

OUTCOME_LABELS = {"handed_off": "Handed off", "recycled": "Recycled", "refurbishing": "Refurbishing"}


def _date(value: str, fmt: str = "%B %-d, %Y") -> str:
    if not value:
        return ""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if parsed.tzinfo is not None:
        parsed = timezone.localtime(parsed)
    return parsed.strftime(fmt)


def _e(value) -> str:
    return escape(str(value or ""))


def _statement(payload: dict) -> str:
    summary = payload["summary"]
    donor = _e(payload["donor"]["name"])
    batch = payload["batch"]
    count = summary["devices"]
    site = f" at {_e(batch['pickup_site'])}" if batch.get("pickup_site") else ""
    categories = summary.get("categories", {})
    sentences = [
        f"This certifies that every storage device found in the {count} computer{'s' if count != 1 else ''} "
        f"collected from <b>{donor}</b>{site} on {_date(batch['pickup_date'])} was sanitized before the "
        "computers were refurbished or recycled."
    ]
    if categories.get("Clear"):
        sentences.append(
            "Drives were overwritten with nwipe and, unless noted below, read back afterwards to verify the overwrite."
        )
    if categories.get("Destroy"):
        sentences.append("Drives that could not be reused were physically destroyed.")
    if categories.get("Purge"):
        sentences.append("Some drives were purged with the drive's own sanitize command or by degaussing.")
    sentences.append(
        "Methods are reported with their NIST SP 800-88 sanitization category (Clear, Purge or Destroy). "
        "Each computer's chain of custody, from pickup to its final outcome, is recorded in a tamper-evident log."
    )
    return " ".join(sentences)


def _header(canvas, doc, payload: dict) -> None:
    width, height = doc.pagesize
    issuer = payload["issuer"]
    canvas.saveState()
    canvas.setFillColor(kit.BRAND)
    canvas.rect(0, height - 5, width, 5, stroke=0, fill=1)
    kit.draw_logo(canvas, kit.MARGIN, height - 26 * mm, 11 * mm)
    canvas.setFillColor(kit.INK)
    canvas.setFont("Helvetica-Bold", 12)
    canvas.drawString(kit.MARGIN + 14 * mm, height - 19 * mm, issuer["name"])
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(kit.MUTED)
    details = " · ".join(x for x in (issuer.get("address"), issuer.get("email"), issuer.get("website")) if x)
    canvas.drawString(kit.MARGIN + 14 * mm, height - 23.5 * mm, details[:110])

    box_w, box_h = 52 * mm, 14 * mm
    bx, by = width - kit.MARGIN - box_w, height - 27 * mm
    canvas.setFillColor(kit.PANEL)
    canvas.roundRect(bx, by, box_w, box_h, 4, stroke=0, fill=1)
    canvas.setFillColor(kit.MUTED)
    canvas.setFont("Helvetica", 7)
    canvas.drawString(bx + 4 * mm, by + box_h - 4.5 * mm, "CERTIFICATE NO.")
    canvas.drawString(bx + 30 * mm, by + box_h - 4.5 * mm, "ISSUED")
    canvas.setFillColor(kit.INK)
    canvas.setFont("Helvetica-Bold", 9.5)
    canvas.drawString(bx + 4 * mm, by + 3.5 * mm, payload["number"])
    canvas.drawString(bx + 30 * mm, by + 3.5 * mm, _date(payload["issued_at"], "%b %-d, %Y"))
    canvas.restoreState()


def _later_header(canvas, doc, payload: dict) -> None:
    width, height = doc.pagesize
    canvas.saveState()
    canvas.setFillColor(kit.BRAND)
    canvas.rect(0, height - 5, width, 5, stroke=0, fill=1)
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(kit.MUTED)
    canvas.drawString(kit.MARGIN, height - 12 * mm, f"{payload['issuer']['name']} · Certificate of Data Sanitization")
    canvas.drawRightString(width - kit.MARGIN, height - 12 * mm, payload["number"])
    canvas.restoreState()


def _device_rows(payload: dict, st: dict) -> list[list]:
    rows = [["#", "Computer", "Storage", "Method", "Verified", "Completed", "Outcome"]]
    for i, device in enumerate(payload["devices"], start=1):
        computer = f"<b>{_e(device['serial'])}</b>"
        name = " ".join(x for x in (device.get("make"), device.get("model")) if x)
        if name:
            computer += f"<br/><font color='#5b7076'>{_e(name)}</font>"
        if device.get("asset_tag"):
            computer += f"<br/><font color='#5b7076'>Asset {_e(device['asset_tag'])}</font>"
        storage, methods, verified, completed = [], [], [], []
        for wipe in device["sanitization"]:
            drive = wipe.get("drive_serial") or wipe.get("drive_model") or "—"
            if wipe["category"] == "No storage":
                drive = "None present"
            size = f" ({_e(wipe['drive_size'])})" if wipe.get("drive_size") else ""
            storage.append(f"{_e(drive)}{size}")
            rounds = f", {wipe['rounds']} round{'s' if wipe['rounds'] != 1 else ''}" if wipe.get("rounds") else ""
            category = wipe["category"] if wipe["category"] != "No storage" else ""
            methods.append(
                f"{_e(wipe['method'])}{rounds}"
                + (f"<br/><font color='#5b7076'>{_e(category)}</font>" if category else "")
            )
            if wipe["category"] == "Clear":
                verified.append(_e(wipe.get("verification") or "none").capitalize())
            else:
                witness = wipe.get("witness")
                verified.append(f"Witness: {_e(witness)}" if witness else "Attested")
            completed.append(_date(wipe.get("completed_at", ""), "%Y-%m-%d"))
        outcome = OUTCOME_LABELS.get(device["outcome"], device["outcome"])
        if device.get("town"):
            outcome += f"<br/><font color='#5b7076'>{_e(device['town'])}</font>"
        rows.append(
            [
                Paragraph(str(i), st["cell_muted"]),
                Paragraph(computer, st["cell"]),
                Paragraph("<br/>".join(storage) or "—", st["cell"]),
                Paragraph("<br/>".join(methods) or "—", st["cell"]),
                Paragraph("<br/>".join(verified) or "—", st["cell"]),
                Paragraph("<br/>".join(completed) or "—", st["cell"]),
                Paragraph(outcome, st["cell"]),
            ]
        )
    return rows


def _signature_block(payload: dict, signature: str, key_id: str, width: float, st: dict) -> Table:
    lines = [
        f"<b>Issued by</b> {_e(payload['issuer']['name'])}"
        + (f", authorized by {_e(payload['issued_by'])}" if payload.get("issued_by") else ""),
        f"<b>Issued</b> {_date(payload['issued_at'], '%B %-d, %Y at %H:%M %Z')}",
        f"<b>Signature</b> Ed25519, key {_e(key_id)}",
        f"<b>Verify</b> {_e(payload['verify_url'])}",
    ]
    text = [Paragraph(line, st["base"]) for line in lines]
    text.append(Spacer(1, 4))
    text.append(
        Paragraph(
            "This PDF carries its signed manifest as an embedded file (wipetrail-certificate.json). Upload the PDF "
            "to the verification page, or check the manifest offline against the published public key.",
            st["small"],
        )
    )
    text.append(Spacer(1, 3))
    text.append(Paragraph(_e(signature), st["mono"]))
    qr = kit.qr_drawing(payload["verify_url"], 28 * mm)
    table = Table([[text, [qr, Paragraph("Scan to verify", st["small"])]]], colWidths=[width - 36 * mm, 36 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.8, kit.LINE),
                ("LINEBEFORE", (0, 0), (0, -1), 3, kit.BRAND),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#fbfdfd")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
            ]
        )
    )
    return table


def render_certificate_pdf(payload: dict, *, signature: str, key_id: str) -> bytes:
    """Page 1 is the certificate itself; Schedule A lists every computer and
    Schedule B maps where they went."""
    st = kit.styles()
    buf = io.BytesIO()
    doc, later = kit.make_doc(
        buf,
        title=f"Certificate of Data Sanitization {payload['number']}",
        author=payload["issuer"]["name"],
        first_top=34 * mm,
        later_top=22 * mm,
        on_first=lambda c, d: _header(c, d, payload),
        on_later=lambda c, d: _later_header(c, d, payload),
    )
    width = doc.pagesize[0] - 2 * kit.MARGIN
    summary = payload["summary"]
    batch = payload["batch"]
    towns = summary.get("towns", [])

    story = [later]
    story.append(Paragraph("Certificate of Data Sanitization", st["title"]))
    story.append(Spacer(1, 4))
    story.append(
        Paragraph(
            f"Issued to <b>{_e(payload['donor']['name'])}</b> for pickup {_e(batch['reference'])} "
            f"on {_date(batch['pickup_date'])}",
            st["subtitle"],
        )
    )
    story.append(Spacer(1, 12))
    story.append(
        kit.facts_table(
            [
                (str(summary["devices"]), "computers received"),
                (str(summary["drives"]), "drives sanitized"),
                (str(summary["handed_off"]), "computers in use by families"),
                (str(len(towns)), "towns reached"),
            ],
            width,
        )
    )
    story.append(Spacer(1, 12))
    story.append(Paragraph(_statement(payload), st["base"]))

    if summary.get("methods"):
        story.append(Paragraph("Sanitization methods", st["h2"]))
        categories = {}
        for device in payload["devices"]:
            for wipe in device["sanitization"]:
                categories.setdefault(wipe["method"], wipe["category"])
        rows = [["Method", "NIST SP 800-88 category", "Drives"]]
        rows += [[m, categories.get(m, ""), str(n)] for m, n in summary["methods"].items()]
        story.append(kit.data_table(rows, [width * 0.5, width * 0.35, width * 0.15]))
    story.append(Spacer(1, 6))
    story.append(
        Paragraph(
            f"Schedule A lists all {summary['devices']} computers with their storage and sanitization records. "
            "Schedule B shows where they went.",
            st["small"],
        )
    )
    story.append(Spacer(1, 10))
    story.append(KeepTogether([_signature_block(payload, signature, key_id, width, st)]))

    story.append(PageBreak())
    story.append(Paragraph(f"Schedule A · Computers ({summary['devices']})", st["h2"]))
    story.append(
        kit.data_table(_device_rows(payload, st), [w * width for w in (0.04, 0.2, 0.2, 0.2, 0.11, 0.11, 0.14)])
    )

    block = [Paragraph("Schedule B · Where these computers went", st["h2"])]
    if towns:
        points = [MapPoint(t["name"], t["latitude"], t["longitude"], t["devices"]) for t in towns]
        block.append(kit.MapFlowable(points, width, 92 * mm))
        block.append(Spacer(1, 8))
        refurbishing = summary.get("refurbishing", 0)
        note = (
            f"{summary['handed_off']} computer{'s' if summary['handed_off'] != 1 else ''} reached families in "
            f"{len(towns)} town{'s' if len(towns) != 1 else ''}."
        )
        if summary.get("recycled"):
            note += f" {summary['recycled']} could not be reused and were recycled responsibly."
        if refurbishing:
            note += f" {refurbishing} {'are' if refurbishing != 1 else 'is'} still being refurbished."
        note += " Wipetrail records towns only, never family names or addresses."
        block.append(Paragraph(note, st["small"]))
    else:
        block.append(
            Paragraph(
                "None of these computers has been handed off yet. A re-issued certificate will include the map.",
                st["small"],
            )
        )
    story.append(CondPageBreak(125 * mm))
    story.extend(block)
    if towns:
        story.append(Spacer(1, 8))
        rows = [["Town", "Computers"]] + [[t["name"], str(t["devices"])] for t in towns]
        story.append(kit.data_table(rows, [width * 0.8, width * 0.2]))

    footer = f"{payload['number']} · Verify at {payload['verify_url']}"
    doc.build(story, canvasmaker=kit.numbered_canvas(footer))
    return buf.getvalue()
