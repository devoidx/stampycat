"""Printable PDF album.

Layout: A4 portrait. A cover page, then items grouped by album and country, three to a row in
year order, each with its photo and a caption (which includes the year). Values are left out unless asked for: they're rough interest
figures, not something to print as if they were prices.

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
from reportlab.lib.pagesizes import A4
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

PAGE_W, PAGE_H = A4
MARGIN = 15 * mm
COLS = 3
CELL_W = (PAGE_W - 2 * MARGIN) / COLS
IMG_BOX = 48 * mm
IMG_MAX_PX = 600  # about 300 dpi at the box size; keeps the file a sensible size

CONDITION_LABELS = {
    "unknown": "", "unused": "Unused", "mnh": "MNH", "mounted_mint": "Mounted mint",
    "used": "Used", "fine_used": "Fine used", "cto": "CTO",
}


def _fonts() -> tuple[str, str]:
    """DejaVu covers ½, £ and accented names; fall back to the built-in Helvetica if it's missing."""
    base = Path("/usr/share/fonts/truetype/dejavu")
    try:
        pdfmetrics.registerFont(TTFont("DejaVu", str(base / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(base / "DejaVuSans-Bold.ttf")))
        return "DejaVu", "DejaVu-Bold"
    except Exception:  # noqa: BLE001 - font missing or unreadable
        return "Helvetica", "Helvetica-Bold"


@dataclass
class Options:
    title: str = "Stamp album"
    subtitle: str = ""
    include_values: bool = False
    currency: str = "GBP"


def _styles(font: str, bold: str) -> dict[str, ParagraphStyle]:
    return {
        "cover_title": ParagraphStyle("ct", fontName=bold, fontSize=28, leading=34, alignment=TA_CENTER),
        "cover_sub": ParagraphStyle("cs", fontName=font, fontSize=12, leading=16, alignment=TA_CENTER,
                                    textColor=colors.HexColor("#555555")),
        "album": ParagraphStyle("h1", fontName=bold, fontSize=20, leading=24, spaceAfter=4 * mm,
                                keepWithNext=True),
        "country": ParagraphStyle("h2", fontName=bold, fontSize=15, leading=19, spaceBefore=4 * mm,
                                  spaceAfter=2 * mm, keepWithNext=True),
        "years": ParagraphStyle("h3", fontName=font, fontSize=9, leading=12, spaceAfter=1 * mm,
                                keepWithNext=True, textColor=colors.HexColor("#842121")),
        "cap_title": ParagraphStyle("t", fontName=bold, fontSize=8.5, leading=10.5, alignment=TA_CENTER),
        "cap": ParagraphStyle("c", fontName=font, fontSize=7.5, leading=9.5, alignment=TA_CENTER,
                              textColor=colors.HexColor("#444444")),
    }


def _framed(flowable) -> Table:
    """Centre the photo in a fixed-height box so captions line up across a row."""
    t = Table([[flowable]], colWidths=[CELL_W - 4 * mm], rowHeights=[IMG_BOX])
    t.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    return t


def _image(item: Item):
    front = next((i for i in item.images if i.side == "front"), item.images[0] if item.images else None)
    if front is None:
        return Spacer(IMG_BOX, IMG_BOX)
    try:
        img = PILImage.open(images.abs_path(front.path))
        img.thumbnail((IMG_MAX_PX, IMG_MAX_PX))
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=85)
    except (OSError, ValueError):
        return Spacer(IMG_BOX, IMG_BOX)  # missing or unreadable file: leave the slot blank
    buf.seek(0)
    scale = min(IMG_BOX / img.width, IMG_BOX / img.height)
    return Image(buf, width=img.width * scale, height=img.height * scale)


def _fmt_money(v: float, currency: str) -> str:
    symbol = {"GBP": "£", "USD": "$", "EUR": "€", "CAD": "C$", "AUD": "A$", "NZD": "NZ$"}.get(currency, "")
    return f"{symbol}{v:,.2f}" if symbol else f"{v:,.2f} {currency}"


def _caption(item: Item, st, opts: Options) -> list:
    title = item.title or f"Unidentified {item.kind.replace('_', ' ')}"
    parts = [Paragraph(escape(title), st["cap_title"])]
    line = " · ".join(p for p in (str(item.year) if item.year else "", item.denomination) if p)
    if line:
        parts.append(Paragraph(escape(line), st["cap"]))
    refs = " ".join(f"{k} {v}" for k, v in (item.catalogue_refs or {}).items() if v)
    if refs:
        parts.append(Paragraph(escape(refs), st["cap"]))
    extra = [CONDITION_LABELS.get(item.condition, item.condition)]
    if item.quantity and item.quantity > 1:
        extra.append(f"×{item.quantity}")
    extra = " · ".join(e for e in extra if e)
    if extra:
        parts.append(Paragraph(escape(extra), st["cap"]))
    if opts.include_values and (item.value_low is not None or item.value_high is not None):
        lo, hi = item.value_low, item.value_high
        val = (_fmt_money(lo, opts.currency) if lo == hi or hi is None
               else _fmt_money(hi, opts.currency) if lo is None
               else f"{_fmt_money(lo, opts.currency)}–{_fmt_money(hi, opts.currency)}")
        parts.append(Paragraph(escape(f"~{val}"), st["cap"]))
    return parts


def _grid(items: list[Item], st, opts: Options) -> Table:
    cells = [[_framed(_image(it)), Spacer(1, 2 * mm), *_caption(it, st, opts)] for it in items]
    while len(cells) % COLS:
        cells.append("")
    rows = [cells[i:i + COLS] for i in range(0, len(cells), COLS)]
    t = Table(rows, colWidths=[CELL_W] * COLS)
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 3 * mm),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4 * mm),
    ]))
    return t


def _sort_key(item: Item):
    return (item.year is None, item.year or 0, item.title.lower(), item.id)


def build_pdf(items: list[Item], album_names: dict[int, str], opts: Options) -> bytes:
    font, bold = _fonts()
    st = _styles(font, bold)
    uses_colnect = any(COLNECT in (it.field_sources or {}).values() for it in items)

    # album → country → items
    tree: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for it in items:
        album = album_names.get(it.album_id, "Unfiled") if it.album_id else "Unfiled"
        tree[album][it.country or "Country not identified"].append(it)
    album_order = sorted(tree, key=lambda a: (a == "Unfiled", a.lower()))

    story: list = [Spacer(1, 70 * mm), Paragraph(escape(opts.title), st["cover_title"]), Spacer(1, 6 * mm)]
    if opts.subtitle:
        story.append(Paragraph(escape(opts.subtitle), st["cover_sub"]))
    countries = {it.country for it in items if it.country}
    summary = f"{len(items)} item{'s' if len(items) != 1 else ''}"
    if countries:
        summary += f" from {len(countries)} countr{'ies' if len(countries) != 1 else 'y'}"
    story += [Spacer(1, 4 * mm), Paragraph(escape(summary), st["cover_sub"])]
    if opts.include_values and items:
        lo = sum((it.value_low or 0) * (it.quantity or 1) for it in items)
        hi = sum((it.value_high or 0) * (it.quantity or 1) for it in items)
        story.append(Paragraph(escape(
            f"Rough value {_fmt_money(lo, opts.currency)}–{_fmt_money(hi, opts.currency)} "
            "(interest figures only, not a valuation)"), st["cover_sub"]))
    story.append(Paragraph(escape(f"Generated {date.today():%-d %B %Y}"), st["cover_sub"]))
    if not items:
        story += [Spacer(1, 10 * mm), Paragraph("No items match this export.", st["cover_sub"])]

    for album in album_order:
        story += [PageBreak(), Paragraph(escape(album), st["album"])]
        for country in sorted(tree[album], key=lambda c: (c == "Country not identified", c.lower())):
            entries = sorted(tree[album][country], key=_sort_key)
            if country.lower() != album.lower():  # "Great Britain" album → no second "Great Britain"
                story.append(Paragraph(escape(country), st["country"]))
            years = sorted({it.year for it in entries if it.year})
            if years:
                span = str(years[0]) if len(years) == 1 else f"{years[0]}–{years[-1]}"
                story.append(Paragraph(f"{span} · {len(entries)} item{'s' if len(entries) != 1 else ''}",
                                       st["years"]))
            story.append(_grid(entries, st, opts))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont(font, 7)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(MARGIN, 9 * mm, f"{opts.title} · generated by StampyCat")
        canvas.drawRightString(PAGE_W - MARGIN, 9 * mm, f"Page {doc.page}")
        if uses_colnect:
            canvas.drawCentredString(PAGE_W / 2, 5 * mm, COLNECT_ATTRIBUTION)
            w = canvas.stringWidth(COLNECT_ATTRIBUTION, font, 7)
            canvas.linkURL(COLNECT_URL, (PAGE_W / 2 - w / 2, 4 * mm, PAGE_W / 2 + w / 2, 8 * mm), relative=0)
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                            topMargin=MARGIN, bottomMargin=MARGIN + 5 * mm,
                            title=opts.title, author="StampyCat")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
