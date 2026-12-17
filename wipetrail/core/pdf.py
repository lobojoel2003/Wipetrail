"""Shared look for every PDF Wipetrail produces (certificates, reports, labels)."""

from __future__ import annotations

from django.conf import settings
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    NextPageTemplate,
    PageTemplate,
    Paragraph,
    Table,
    TableStyle,
)

BRAND = colors.HexColor("#0f766e")
BRAND_DARK = colors.HexColor("#0b4f4a")
BRAND_LIGHT = colors.HexColor("#99f6e4")
INK = colors.HexColor("#0b2e33")
MUTED = colors.HexColor("#5b7076")
LINE = colors.HexColor("#d6e0e3")
PANEL = colors.HexColor("#f2f7f7")
OK = colors.HexColor("#15803d")
WARN = colors.HexColor("#b45309")
BAD = colors.HexColor("#b91c1c")

MARGIN = 18 * mm


def page_size():
    return A4 if str(settings.WIPETRAIL.get("PAPER", "letter")).lower() == "a4" else letter


def styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=9.5, leading=13.5, textColor=INK, alignment=TA_LEFT)
    return {
        "base": base,
        "small": ParagraphStyle("small", parent=base, fontSize=8, leading=10.5, textColor=MUTED),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8, leading=10),
        "cell_muted": ParagraphStyle("cell_muted", parent=base, fontSize=7.5, leading=9.5, textColor=MUTED),
        "mono": ParagraphStyle("mono", parent=base, fontName="Courier", fontSize=7.5, leading=9.5),
        "title": ParagraphStyle("title", parent=base, fontName="Helvetica-Bold", fontSize=24, leading=28),
        "subtitle": ParagraphStyle("subtitle", parent=base, fontSize=11.5, leading=15, textColor=MUTED),
        "h2": ParagraphStyle(
            "h2", parent=base, fontName="Helvetica-Bold", fontSize=13, leading=16, spaceBefore=14, spaceAfter=6
        ),
        "fact_value": ParagraphStyle(
            "fact_value", parent=base, fontName="Helvetica-Bold", fontSize=20, leading=23, textColor=BRAND_DARK
        ),
        "fact_label": ParagraphStyle("fact_label", parent=base, fontSize=8, leading=10, textColor=MUTED),
    }


def draw_logo(canvas, x: float, y: float, size: float) -> None:
    """The Wipetrail mark: a trail of dots ending in a check. (x, y) is the lower-left corner."""
    s = size / 64.0

    def p(px: float, py: float) -> tuple[float, float]:
        return x + px * s, y + (64 - py) * s

    canvas.saveState()
    canvas.setFillColor(BRAND)
    canvas.roundRect(x, y, size, size, 14 * s, stroke=0, fill=1)
    canvas.setFillColor(BRAND_LIGHT)
    for cx, cy in ((13, 51), (21, 44)):
        canvas.circle(*p(cx, cy), 3 * s, stroke=0, fill=1)
    canvas.setStrokeColor(colors.white)
    canvas.setLineWidth(6.5 * s)
    canvas.setLineCap(1)
    canvas.setLineJoin(1)
    path = canvas.beginPath()
    path.moveTo(*p(27, 36))
    path.lineTo(*p(35, 44))
    path.lineTo(*p(51, 22))
    canvas.drawPath(path, stroke=1, fill=0)
    canvas.restoreState()


def qr_drawing(value: str, size: float) -> Drawing:
    widget = QrCodeWidget(value, barLevel="M")
    x0, y0, x1, y1 = widget.getBounds()
    drawing = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    drawing.add(widget)
    return drawing


class NumberedCanvas(rl_canvas.Canvas):
    """Adds "Page x of y" by deferring page output until the total is known."""

    footer_left = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_pages: list[dict] = []

    def showPage(self):  # noqa: N802 - ReportLab API
        self._saved_pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved_pages)
        for state in self._saved_pages:
            self.__dict__.update(state)
            self._draw_footer(total)
            super().showPage()
        super().save()

    def _draw_footer(self, total: int) -> None:
        width, _ = self._pagesize
        self.saveState()
        self.setStrokeColor(LINE)
        self.setLineWidth(0.6)
        self.line(MARGIN, 13 * mm, width - MARGIN, 13 * mm)
        self.setFont("Helvetica", 7.5)
        self.setFillColor(MUTED)
        self.drawString(MARGIN, 9 * mm, self.footer_left)
        self.drawRightString(width - MARGIN, 9 * mm, f"Page {self._pageNumber} of {total}")
        self.restoreState()


def make_doc(buf, *, title: str, author: str, first_top: float, later_top: float, on_first, on_later):
    """A document whose first page leaves room for a full header and later pages a slim one.
    Start the story with ``NextPageTemplate("later")``."""
    pagesize = page_size()
    width, height = pagesize
    bottom = 20 * mm
    doc = BaseDocTemplate(buf, pagesize=pagesize, title=title, author=author, leftMargin=MARGIN, rightMargin=MARGIN)
    frame = {"leftPadding": 0, "rightPadding": 0, "topPadding": 0, "bottomPadding": 0}
    doc.addPageTemplates(
        [
            PageTemplate(
                "first",
                [Frame(MARGIN, bottom, width - 2 * MARGIN, height - bottom - first_top, **frame)],
                onPage=on_first,
            ),
            PageTemplate(
                "later",
                [Frame(MARGIN, bottom, width - 2 * MARGIN, height - bottom - later_top, **frame)],
                onPage=on_later,
            ),
        ]
    )
    return doc, NextPageTemplate("later")


def numbered_canvas(footer: str):
    return type("FooterCanvas", (NumberedCanvas,), {"footer_left": footer})


def facts_table(facts: list[tuple[str, str]], width: float) -> Table:
    """A row of big numbers with small labels."""
    st = styles()
    col = width / len(facts)
    cells = []
    for value, label in facts:
        cell = Table([[Paragraph(value, st["fact_value"])], [Paragraph(label, st["fact_label"])]], colWidths=[col - 20])
        cell.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]
            )
        )
        cells.append(cell)
    table = Table([cells], colWidths=[col] * len(facts))
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), PANEL),
                ("LINEAFTER", (0, 0), (-2, -1), 1.5, colors.white),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    return table


def data_table(rows: list[list], col_widths: list[float], header_rows: int = 1) -> Table:
    table = Table(rows, colWidths=col_widths, repeatRows=header_rows)
    style = [
        ("FONTNAME", (0, 0), (-1, header_rows - 1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("TEXTCOLOR", (0, 0), (-1, header_rows - 1), MUTED),
        ("LINEBELOW", (0, header_rows - 1), (-1, header_rows - 1), 0.8, INK),
        ("LINEBELOW", (0, header_rows), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    for i in range(header_rows, len(rows)):
        if (i - header_rows) % 2 == 1:
            style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f8fbfb")))
    table.setStyle(TableStyle(style))
    return table


class MapFlowable(Flowable):
    """A map of towns, drawn natively so it stays sharp at any zoom."""

    def __init__(self, points, width: float, height: float):
        super().__init__()
        self.points = points
        self.width = width
        self.height = height

    def wrap(self, available_width, available_height):
        return self.width, self.height

    def draw(self):
        from wipetrail.geo.maps import draw_on_canvas

        draw_on_canvas(self.canv, self.points, 0, 0, self.width, self.height)
