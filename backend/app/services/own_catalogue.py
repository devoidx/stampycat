"""The collector's own catalogue: one entry per stamp variety they've confirmed, with copies counted.

Confirming a stamp attaches it to a catalogue entry. Two copies of the same variety should share
one entry, so counts are right and the entry can be offered first next time (no Colnect request).
An existing entry is reused when:
- it has the same Colnect record ID (the most precise), or
- country, title, year and value all match (ignoring case and value spelling, e.g. 1/2d = ½d).
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import CatalogueEntry, Item
from .vision import normalise_value


def _norm(s) -> str:
    return " ".join(str(s or "").lower().split())


def find_existing(db: Session, country: str, title: str, year: int | None, denomination: str,
                  catalogue_refs: dict | None) -> CatalogueEntry | None:
    colnect_id = str((catalogue_refs or {}).get("Colnect") or "")
    rows = db.scalars(select(CatalogueEntry).where(func.lower(CatalogueEntry.country) == _norm(country))).all()
    if colnect_id:
        for e in rows:
            if str((e.catalogue_refs or {}).get("Colnect") or "") == colnect_id:
                return e
    for e in rows:
        if (_norm(e.issue_name) == _norm(title) and e.year == year
                and normalise_value(e.denomination) == normalise_value(denomination)):
            return e
    return None


def describes(entry: CatalogueEntry, item: Item) -> bool:
    """Whether a catalogue entry still describes this item (it may have been edited since)."""
    colnect_id = str((item.catalogue_refs or {}).get("Colnect") or "")
    if colnect_id and str((entry.catalogue_refs or {}).get("Colnect") or "") == colnect_id:
        return True
    return (_norm(entry.country) == _norm(item.country) and _norm(entry.issue_name) == _norm(item.title)
            and entry.year == item.year
            and normalise_value(entry.denomination) == normalise_value(item.denomination))


def owned(db: Session, entry_id: int, exclude_item_id: int | None = None) -> dict:
    """Confirmed copies of a catalogue entry: how many (counting quantities) and which items."""
    items = db.scalars(select(Item).where(Item.catalogue_entry_id == entry_id, Item.status == "confirmed")
                       .order_by(Item.id)).all()
    items = [i for i in items if i.id != exclude_item_id]
    return {
        "count": sum(max(1, i.quantity or 1) for i in items),
        "items": [{"id": i.id, "title": i.title, "condition": i.condition, "quantity": i.quantity,
                   "thumb_image_id": i.images[0].id if i.images else None} for i in items],
    }


def matches(db: Session, country: str, year: int | None, denomination: str, limit: int = 10) -> list[dict]:
    """Entries in the collector's catalogue with this country and value, nearest year first.
    The year isn't required to match: later printings of a design carry their own issue year."""
    want = normalise_value(denomination)
    rows = db.scalars(select(CatalogueEntry).where(func.lower(CatalogueEntry.country) == _norm(country))).all()
    hits = [e for e in rows if not want or normalise_value(e.denomination) == want]
    hits.sort(key=lambda e: (abs((e.year or 0) - (year or 0)) if year and e.year else 9999, e.id))
    out = []
    for e in hits[:limit]:
        o = owned(db, e.id)
        if o["count"] == 0:
            continue  # an entry whose stamps were all deleted: nothing to offer
        out.append({"entry_id": e.id, "country": e.country, "title": e.issue_name, "year": e.year,
                    "denomination": e.denomination, "catalogue_refs": e.catalogue_refs, "source": e.source,
                    "owned": o})
    return out
