"""Printable PDF album.

A cover page (optional), then items grouped by album and country (or by country alone), in
year order, N to a row, each photo in a fixed-height frame with a caption underneath. Page size,
orientation, stamps per row, caption lines and a printed-album look (boxes and page border) are
all options. Values are left out unless asked for: they're rough interest figures.

If any item on the pages has Colnect-derived data, the Colnect attribution required by their API
terms is printed in the footer of every page.
"""

import io
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, LETTER, landscape, portrait
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

from ..models import Item
from . import images
from .provenance import COLNECT

COLNECT_ATTRIBUTION = "Catalog information courtesy of Colnect, an online collectors community."
COLNECT_URL = "https://colnect.com/en/stamps"

PAGE_SIZES = {"a4": A4, "letter": LETTER}
MARGIN = 15 * mm
NOTES_MAX = 120  # characters of notes shown in a caption

CONDITION_LABELS = {
    "unknown": "", "unused": "Unused", "mnh": "MNH", "mounted_mint": "Mounted mint",
    "used": "Used", "fine_used": "Fine used", "cto": "CTO",
}
CURRENCY_SYMBOLS = {"GBP": "£", "USD": "$", "EUR": "€", "CAD": "C$", "AUD": "A$", "NZD": "NZ$"}

BOX_COLOUR = colors.HexColor("#9a9a9a")
ACCENT = colors.HexColor("#842121")


@dataclass
class Options:
    title: str = "Stamp album"
    subtitle: str = ""
    currency: str = "GBP"
    # layout
    page_size: str = "a4"          # a4 | letter
    orientation: str = "portrait"  # portrait | landscape
    per_row: int = 3               # 2..5
    album_look: bool = False       # thin box round each stamp, border on each page
    # caption lines
    show_refs: bool = True
    show_condition: bool = True
    show_quantity: bool = True
    show_values: bool = False
    show_notes: bool = False
    # cover and grouping
    cover: bool = True
    group_by: str = "album_country"  # album_country | country

    def validate(self) -> None:
        if self.page_size not in PAGE_SIZES:
            raise ValueError(f"page_size must be one of {sorted(PAGE_SIZES)}")
        if self.orientation not in ("portrait", "landscape"):
            raise ValueError("orientation must be portrait or landscape")
        if not 2 <= self.per_row <= 5:
            raise ValueError("per_row must be between 2 and 5")
        if self.group_by not in ("album_country", "country"):
            raise ValueError("group_by must be album_country or country")


@dataclass
class _Geometry:
    page_w: float
    page_h: float
    cell_w: float
    img_box: float
    img_max_px: int


def _geometry(opts: Options) -> _Geometry:
    size = PAGE_SIZES[opts.page_size]
    page_w, page_h = landscape(size) if opts.orientation == "landscape" else portrait(size)
    cell_w = (page_w - 2 * MARGIN) / opts.per_row
    img_box = min(cell_w - 8 * mm, 85 * mm)
    img_max_px = int(img_box / mm / 25.4 * 300)  # about 300 dpi at the printed size
    return _Geometry(page_w, page_h, cell_w, img_box, img_max_px)


def _fonts() -> tuple[str, str]:
    """DejaVu covers ½, £ and accented names; fall back to the built-in Helvetica if it's missing."""
    base = Path("/usr/share/fonts/truetype/dejavu")
    try:
        pdfmetrics.registerFont(TTFont("DejaVu", str(base / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(base / "DejaVuSans-Bold.ttf")))
        return "DejaVu", "DejaVu-Bold"
    except Exception:  # noqa: BLE001 - font missing or unreadable
        return "Helvetica", "Helvetica-Bold"


def _styles(font: str, bold: str, per_row: int) -> dict[str, ParagraphStyle]:
    small = per_row >= 4  # narrower cells: slightly smaller captions
    return {
        "cover_title": ParagraphStyle("ct", fontName=bold, fontSize=28, leading=34, alignment=TA_CENTER),
        "cover_sub": ParagraphStyle("cs", fontName=font, fontSize=12, leading=16, alignment=TA_CENTER,
                                    textColor=colors.HexColor("#555555")),
        "album": ParagraphStyle("h1", fontName=bold, fontSize=20, leading=24, spaceAfter=4 * mm,
                                keepWithNext=True),
        "country": ParagraphStyle("h2", fontName=bold, fontSize=15, leading=19, spaceBefore=4 * mm,
                                  spaceAfter=2 * mm, keepWithNext=True),
        "years": ParagraphStyle("h3", fontName=font, fontSize=9, leading=12, spaceAfter=1 * mm,
                                keepWithNext=True, textColor=ACCENT),
        "cap_title": ParagraphStyle("t", fontName=bold, fontSize=7.5 if small else 8.5,
                                    leading=9.5 if small else 10.5, alignment=TA_CENTER),
        "cap": ParagraphStyle("c", fontName=font, fontSize=6.8 if small else 7.5,
                              leading=8.6 if small else 9.5, alignment=TA_CENTER,
                              textColor=colors.HexColor("#444444")),
    }


def _fmt_money(v: float, currency: str) -> str:
    symbol = CURRENCY_SYMBOLS.get(currency, "")
    return f"{symbol}{v:,.2f}" if symbol else f"{v:,.2f} {currency}"


def _plain_table(rows, col_w, row_h=None) -> Table:
    t = Table(rows, colWidths=col_w, rowHeights=row_h)
    t.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    return t


def _image(item: Item, geo: _Geometry):
    front = next((i for i in item.images if i.side == "front"), item.images[0] if item.images else None)
    if front is None:
        return Spacer(geo.img_box, geo.img_box)
    try:
        img = PILImage.open(images.abs_path(front.path))
        img.thumbnail((geo.img_max_px, geo.img_max_px))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=85)
    except (OSError, ValueError):
        return Spacer(geo.img_box, geo.img_box)  # missing or unreadable file: leave the slot blank
    buf.seek(0)
    scale = min(geo.img_box / img.width, geo.img_box / img.height)
    return Image(buf, width=img.width * scale, height=img.height * scale)


def _caption(item: Item, st, opts: Options) -> list:
    title = item.title or f"Unidentified {item.kind.replace('_', ' ')}"
    parts = [Paragraph(escape(title), st["cap_title"])]

    def line(text):
        if text:
            parts.append(Paragraph(escape(text), st["cap"]))

    line(" · ".join(p for p in (str(item.year) if item.year else "", item.denomination) if p))
    if opts.show_refs:
        line(" ".join(f"{k} {v}" for k, v in (item.catalogue_refs or {}).items() if v))
    extra = []
    if opts.show_condition:
        extra.append(CONDITION_LABELS.get(item.condition, item.condition))
    if opts.show_quantity and item.quantity and item.quantity > 1:
        extra.append(f"×{item.quantity}")
    line(" · ".join(e for e in extra if e))
    if opts.show_values and (item.value_low is not None or item.value_high is not None):
        lo, hi = item.value_low, item.value_high
        val = (_fmt_money(lo, opts.currency) if lo == hi or hi is None
               else _fmt_money(hi, opts.currency) if lo is None
               else f"{_fmt_money(lo, opts.currency)}–{_fmt_money(hi, opts.currency)}")
        line(f"~{val}")
    if opts.show_notes and item.notes.strip():
        note = " ".join(item.notes.split())
        line(note if len(note) <= NOTES_MAX else note[:NOTES_MAX - 1].rstrip() + "…")
    return parts


def _cell(item: Item, st, opts: Options, geo: _Geometry):
    inner_w = geo.cell_w - 4 * mm
    photo = _plain_table([[_image(item, geo)]], [inner_w], [geo.img_box])
    content = [photo, Spacer(1, 2 * mm), *_caption(item, st, opts)]
    if not opts.album_look:
        return content
    # Printed-album style: the stamp and caption sit in their own thin box
    box = Table([[c] for c in content], colWidths=[inner_w])
    box.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, BOX_COLOUR), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                             ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                             ("TOPPADDING", (0, 0), (0, 0), 2 * mm), ("BOTTOMPADDING", (0, -1), (-1, -1), 2 * mm)]))
    return box


def _grid(items: list[Item], st, opts: Options, geo: _Geometry) -> Table:
    cells = [_cell(it, st, opts, geo) for it in items]
    while len(cells) % opts.per_row:
        cells.append("")
    rows = [cells[i:i + opts.per_row] for i in range(0, len(cells), opts.per_row)]
    t = Table(rows, colWidths=[geo.cell_w] * opts.per_row)
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 3 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3 * mm if opts.album_look else 4 * mm),
    ]))
    return t


def _sort_key(item: Item):
    return (item.year is None, item.year or 0, item.title.lower(), item.id)


def _cover(items: list[Item], st, opts: Options) -> list:
    story: list = [Spacer(1, 60 * mm), Paragraph(escape(opts.title), st["cover_title"]), Spacer(1, 6 * mm)]
    if opts.subtitle:
        story.append(Paragraph(escape(opts.subtitle), st["cover_sub"]))
    countries = {it.country for it in items if it.country}
    summary = f"{len(items)} item{'s' if len(items) != 1 else ''}"
    if countries:
        summary += f" from {len(countries)} countr{'ies' if len(countries) != 1 else 'y'}"
    story += [Spacer(1, 4 * mm), Paragraph(escape(summary), st["cover_sub"])]
    if opts.show_values and items:
        lo = sum((it.value_low or 0) * (it.quantity or 1) for it in items)
        hi = sum((it.value_high or 0) * (it.quantity or 1) for it in items)
        story.append(Paragraph(escape(
            f"Rough value {_fmt_money(lo, opts.currency)}–{_fmt_money(hi, opts.currency)} "
            "(interest figures only, not a valuation)"), st["cover_sub"]))
    story.append(Paragraph(escape(f"Generated {date.today():%-d %B %Y}"), st["cover_sub"]))
    return story


def build_pdf(items: list[Item], album_names: dict[int, str], opts: Options) -> bytes:
    opts.validate()
    geo = _geometry(opts)
    font, bold = _fonts()
    st = _styles(font, bold, opts.per_row)
    uses_colnect = any(COLNECT in (it.field_sources or {}).values() for it in items)

    # group → country → items. Grouping by country alone uses a single unnamed group.
    tree: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for it in items:
        if opts.group_by == "country":
            group = ""
        else:
            group = album_names.get(it.album_id, "Unfiled") if it.album_id else "Unfiled"
        tree[group][it.country or "Country not identified"].append(it)

    story: list = _cover(items, st, opts) if opts.cover else [Paragraph(escape(opts.title), st["album"])]
    if not items:
        story.append(Paragraph("No items match this export.", st["cover_sub"]))

    for n, group in enumerate(sorted(tree, key=lambda a: (a == "Unfiled", a.lower()))):
        # A new page after the cover, and for each further album; without a cover the first
        # section starts straight under the title.
        if opts.cover or n > 0:
            story.append(PageBreak())
        if group:
            story.append(Paragraph(escape(group), st["album"]))
        for country in sorted(tree[group], key=lambda c: (c == "Country not identified", c.lower())):
            entries = sorted(tree[group][country], key=_sort_key)
            if country.lower() != group.lower():  # "Great Britain" album → no second "Great Britain"
                story.append(Paragraph(escape(country), st["country"]))
            years = sorted({it.year for it in entries if it.year})
            if years:
                span = str(years[0]) if len(years) == 1 else f"{years[0]}–{years[-1]}"
                story.append(Paragraph(f"{span} · {len(entries)} item{'s' if len(entries) != 1 else ''}",
                                       st["years"]))
            story.append(_grid(entries, st, opts, geo))

    def decorate(canvas, doc):
        canvas.saveState()
        if opts.album_look:
            canvas.setStrokeColor(BOX_COLOUR)
            canvas.setLineWidth(0.8)
            inset = MARGIN - 5 * mm
            canvas.rect(inset, inset + 6 * mm, geo.page_w - 2 * inset, geo.page_h - 2 * inset - 6 * mm)
        canvas.setFont(font, 7)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(MARGIN, 6 * mm, f"{opts.title} · generated by StampyCat")
        canvas.drawRightString(geo.page_w - MARGIN, 6 * mm, f"Page {doc.page}")
        if uses_colnect:
            canvas.drawCentredString(geo.page_w / 2, 3 * mm, COLNECT_ATTRIBUTION)
            w = canvas.stringWidth(COLNECT_ATTRIBUTION, font, 7)
            canvas.linkURL(COLNECT_URL, (geo.page_w / 2 - w / 2, 2 * mm, geo.page_w / 2 + w / 2, 6 * mm),
                           relative=0)
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=(geo.page_w, geo.page_h), leftMargin=MARGIN, rightMargin=MARGIN,
                            topMargin=MARGIN, bottomMargin=MARGIN + 2 * mm, title=opts.title, author="StampyCat")
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buf.getvalue()
