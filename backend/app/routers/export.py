from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..db import get_db
from ..models import Album, Item
from ..services.album_pdf import Options, build_pdf

router = APIRouter(prefix="/api/export", tags=["export"])


@router.get("/album.pdf")
def album_pdf(
    # what to include
    album_id: int | None = None,
    country: str | None = None,
    include_unconfirmed: bool = False,
    # cover and grouping
    title: str | None = Query(None, max_length=120),
    cover: bool = True,
    group_by: Literal["album_country", "country"] = "album_country",
    # layout
    page_size: Literal["a4", "letter"] = "a4",
    orientation: Literal["portrait", "landscape"] = "portrait",
    per_row: int = Query(3, ge=2, le=5),
    album_look: bool = False,
    # caption lines
    show_refs: bool = True,
    show_condition: bool = True,
    show_quantity: bool = True,
    include_values: bool = False,
    show_notes: bool = False,
    db: Session = Depends(get_db),
):
    """Printable album. Defaults: confirmed items only, A4 portrait, 3 per row, no values."""
    albums = {a.id: a.name for a in db.scalars(select(Album)).all()}
    if album_id is not None and album_id not in albums:
        raise HTTPException(404, "Album not found")

    stmt = select(Item).options(selectinload(Item.images))
    if not include_unconfirmed:
        stmt = stmt.where(Item.status == "confirmed")
    if album_id is not None:
        stmt = stmt.where(Item.album_id == album_id)
    if country:
        stmt = stmt.where(Item.country == country)
    items = list(db.scalars(stmt).all())

    final_title = (title or "").strip() or (albums[album_id] if album_id is not None else "Stamp album")
    subtitle = " · ".join(p for p in (country or "", "including unidentified items" if include_unconfirmed else "") if p)
    opts = Options(title=final_title, subtitle=subtitle, currency=get_settings().value_currency,
                   page_size=page_size, orientation=orientation, per_row=per_row, album_look=album_look,
                   show_refs=show_refs, show_condition=show_condition, show_quantity=show_quantity,
                   show_values=include_values, show_notes=show_notes, cover=cover, group_by=group_by)
    pdf = build_pdf(items, albums, opts)
    safe = "".join(c if c.isalnum() else "-" for c in final_title.lower()).strip("-") or "album"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="stampycat-{safe}-{date.today()}.pdf"'})
