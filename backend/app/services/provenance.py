"""Where each item field came from.

Item.field_sources maps a tracked field to one of SOURCES. A field missing from the map has an
unknown source (for example items created before provenance was recorded).

This exists for two reasons:
- Trust: the UI shows whether a value was typed by you, guessed by the model or taken from an
  earlier confirmation.
- Licensing: data from an external catalogue (Colnect) must be removable on its own if that
  licence ends. purge_source() clears exactly the fields that came from a given source.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CatalogueEntry, Item

USER = "user"          # typed or corrected by the collector
MODEL = "model"        # proposed by the vision model
PREVIOUS = "previous"  # copied from an item the collector had already confirmed (image match)
COLNECT = "colnect"    # catalogue data from Colnect (CAPI)
SOURCES = (USER, MODEL, PREVIOUS, COLNECT)

# "value" covers value_low and value_high together
TRACKED = ("country", "title", "year", "denomination", "catalogue_refs", "value", "condition", "cancel_notes")

_FIELD_ATTRS = {"value": ("value_low", "value_high")}
_EMPTY = {"country": "", "title": "", "year": None, "denomination": "", "catalogue_refs": {},
          "value_low": None, "value_high": None, "condition": "unknown", "cancel_notes": ""}


def attrs_for(field: str) -> tuple[str, ...]:
    return _FIELD_ATTRS.get(field, (field,))


def field_for_attr(attr: str) -> str | None:
    for field in TRACKED:
        if attr in attrs_for(field):
            return field
    return None


def mark(item: Item, fields, source: str) -> None:
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}")
    # Reassign rather than mutate so SQLAlchemy notices the JSON change
    item.field_sources = {**(item.field_sources or {}), **{f: source for f in fields if f in TRACKED}}


def purge_source(db: Session, source: str) -> dict:
    """Clear every item field whose recorded source is `source`, and delete catalogue entries from it.

    Fields are reset to empty rather than to an older value: older values aren't kept, and a
    blank field is honest about what's left. Affected confirmed items go back to 'candidates' if
    they lose their country or title, so they show up for review.
    """
    items_changed = fields_cleared = 0
    for item in db.scalars(select(Item)).all():
        sources = dict(item.field_sources or {})
        hit = [f for f, s in sources.items() if s == source]
        if not hit:
            continue
        for field in hit:
            for attr in attrs_for(field):
                setattr(item, attr, _EMPTY[attr] if not isinstance(_EMPTY[attr], dict) else {})
            del sources[field]
            fields_cleared += 1
        item.field_sources = sources
        if item.status == "confirmed" and (not item.country or not item.title):
            item.status = "candidates"
        items_changed += 1

    entries = db.scalars(select(CatalogueEntry).where(CatalogueEntry.source == source)).all()
    entry_ids = {e.id for e in entries}
    if entry_ids:
        for item in db.scalars(select(Item).where(Item.catalogue_entry_id.in_(entry_ids))).all():
            item.catalogue_entry_id = None
        for e in entries:
            db.delete(e)
    result = {"items_changed": items_changed, "fields_cleared": fields_cleared,
              "catalogue_entries_deleted": len(entry_ids)}
    if source == COLNECT:  # stored Colnect responses are Colnect's content too
        from ..models import ColnectCache
        result["stored_responses_deleted"] = db.query(ColnectCache).delete()
    db.commit()
    return result
