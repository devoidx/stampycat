"""Colnect lookups. Only on the collector's request; nothing is stored until they choose a record."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Item
from ..services import colnect, provenance
from .items import _get, _out

router = APIRouter(prefix="/api", tags=["colnect"])


def _client() -> colnect.ColnectClient:
    try:
        return colnect.ColnectClient()
    except colnect.ColnectUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc


def item_url(colnect_id: int) -> str:
    return f"https://colnect.com/en/stamps/stamp/{colnect_id}"


@router.get("/colnect/status")
def status():
    """Whether Colnect is configured and the key works. Makes one cheap request when configured."""
    if not colnect.enabled():
        return {"enabled": False, "ok": False, "error": "Not configured"}
    try:
        colnect.ColnectClient().status()
        return {"enabled": True, "ok": True, "error": "", **_usage()}
    except colnect.ColnectUnavailable as exc:
        return {"enabled": True, "ok": False, "error": str(exc), **_usage()}


def _usage() -> dict:
    from ..config import get_settings
    s = get_settings()
    return {"stored": colnect.stored_counts(), "requests_today": colnect.usage_today(),
            "daily_limit": s.colnect_daily_limit,
            "lists_kept_forever": s.colnect_list_cache_hours <= 0}


@router.get("/colnect/usage")
def usage():
    """Today's request count and what's stored, without contacting Colnect."""
    return {"enabled": colnect.enabled(), **_usage()}


@router.post("/colnect/clear-stored")
def clear_stored():
    """Forget stored Colnect responses; the next lookups ask Colnect again. Stamps keep their details."""
    return {"stored_responses_deleted": colnect.clear_stored()}


class PurgeIn(BaseModel):
    confirm: str


@router.post("/colnect/purge")
def purge_all(body: PurgeIn, db: Session = Depends(get_db)):
    """Remove everything that came from Colnect: stored responses and Colnect-sourced fields on stamps
    (as required if the licence ends). Needs confirm="REMOVE"."""
    if body.confirm != "REMOVE":
        raise HTTPException(422, 'Send {"confirm": "REMOVE"} to remove all Colnect data')
    result = provenance.purge_source(db, provenance.COLNECT)
    colnect._cache.clear()
    return result


class LookupIn(BaseModel):
    country: str = Field(min_length=1)
    year: int = Field(ge=1840, le=2100)
    denomination: str = ""


@router.post("/items/{item_id}/colnect/lookup")
def lookup(item_id: int, body: LookupIn, db: Session = Depends(get_db)):
    """Colnect records for this country and year (narrowed to the denomination, if given), widened to
    every printing of the same series and value, plus the fields that tell them apart. Nothing is saved."""
    _get(db, item_id)
    client = _client()
    try:
        cname, variants, series = client.find_variants(body.country, body.year, body.denomination)
    except colnect.ColnectUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    return {
        "colnect_country": cname,
        "variants": [{**v.as_dict(), "url": item_url(v.colnect_id)} for v in variants],
        "differences": colnect.differences(variants),
        "widened_to_series": series,
        # Set when the search stopped part-way: the list may be missing records
        "incomplete": (f"The search stopped early ({client.stopped_early}). Some records may be missing. "
                       "Look up again later to complete it: what was already fetched won't be requested again.")
                      if client.stopped_early else "",
        "api_calls": client.calls,
        "requests_today": colnect.usage_today(),
        "attribution": colnect.ATTRIBUTION,
        "attribution_url": colnect.ATTRIBUTION_URL,
    }


class ApplyIn(BaseModel):
    colnect_id: int


def compose_title(v: colnect.Variant) -> str:
    base = v.series or v.name
    colour = v.colours[0] if v.colours else ""
    return " ".join(p for p in (base, v.denomination, colour.lower() if colour else "") if p)


@router.post("/items/{item_id}/colnect/apply")
def apply(item_id: int, body: ApplyIn, db: Session = Depends(get_db)):
    """Copy the chosen Colnect record's catalogue numbers, title, year and value onto the item,
    tagged as Colnect-sourced. The item still needs confirming."""
    item = _get(db, item_id)
    client = _client()
    try:
        found = client.items([body.colnect_id])
    except colnect.ColnectUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    if not found:
        raise HTTPException(404, "Colnect has no stamp with that ID")
    v = found[0]

    item.catalogue_refs = {**v.catalogue_refs, "Colnect": str(v.colnect_id)}
    changed = ["catalogue_refs"]
    for attr, value in (("title", compose_title(v)), ("year", v.year), ("denomination", v.denomination)):
        if value not in (None, ""):
            setattr(item, attr, value)
            changed.append(attr)
    if not item.country:
        item.country = v.country
        changed.append("country")
    provenance.mark(item, changed, provenance.COLNECT)
    db.commit()
    return {"item": _out(item), "url": item_url(v.colnect_id)}
