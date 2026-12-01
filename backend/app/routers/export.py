from datetime import date

from fastapi import APIRouter, Depends, HTTPException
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
    album_id: int | None = None,
    country: str | None = None,
    include_values: bool = False,
    include_unconfirmed: bool = False,
    db: Session = Depends(get_db),
):
    """Printable album. By default only confirmed items, and no values."""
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

    title = albums[album_id] if album_id is not None else "Stamp album"
    subtitle = " · ".join(p for p in (country or "", "including unidentified items" if include_unconfirmed else "") if p)
    pdf = build_pdf(items, albums, Options(title=title, subtitle=subtitle, include_values=include_values,
                                           currency=get_settings().value_currency))
    safe = "".join(c if c.isalnum() else "-" for c in title.lower()).strip("-") or "album"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="stampycat-{safe}-{date.today()}.pdf"'})
