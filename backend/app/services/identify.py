"""Identification pipeline.

1. Local match: compare the front image's pHash against items you've already confirmed. A hit
   means "you've identified this design before"; it becomes the top candidate and the item is
   flagged as a possible duplicate.
2. Vision model: proposes candidates plus disambiguation questions.
3. Catalogue enrichment: each vision candidate is matched against the local catalogue (and any
   enabled external provider) to attach known catalogue refs.
"""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal
from ..models import MODEL_CONDITIONS, Candidate, Image, Item
from . import images, provenance
from .catalogue import get_providers
from .vision import VisionError, get_vision

log = logging.getLogger(__name__)


def _local_matches(db: Session, item: Item, front: Image) -> list[Candidate]:
    threshold = get_settings().duplicate_threshold
    rows = db.execute(
        select(Image, Item).join(Item, Image.item_id == Item.id)
        .where(Item.status == "confirmed", Item.id != item.id, Image.side == "front")
    ).all()
    hits = sorted(
        ((images.hamming(front.phash, img.phash), other) for img, other in rows),
        key=lambda t: t[0],
    )
    out = []
    for dist, other in hits:
        if dist > threshold:
            break
        if item.possible_duplicate_of is None:
            item.possible_duplicate_of = other.id
        out.append(Candidate(
            source="local_match",
            confidence=round(1 - dist / 64, 3),
            data={"country": other.country, "title": other.title, "year": other.year,
                  "denomination": other.denomination, "catalogue_refs": other.catalogue_refs,
                  "value_low": other.value_low, "value_high": other.value_high,
                  "catalogue_entry_id": other.catalogue_entry_id,
                  "field_sources": dict(other.field_sources or {}),
                  "reasoning": f"Image matches item #{other.id} you already confirmed (hash distance {dist})."},
            questions=[],
        ))
        if len(out) >= 3:
            break
    return out


def _enrich(db: Session, data: dict) -> dict:
    for provider in get_providers():
        try:
            hits = provider.lookup(db, country=data.get("country", ""), year=data.get("year"),
                                   denomination=data.get("denomination", ""), title=data.get("title", ""))
        except NotImplementedError:
            continue
        if hits:
            best = hits[0]
            refs = {**(data.get("catalogue_refs") or {}), **(best.get("catalogue_refs") or {})}
            data = {**data, "catalogue_refs": refs, "matched_from": provider.name}
            if "catalogue_entry_id" in best:
                data["catalogue_entry_id"] = best["catalogue_entry_id"]
            break
    return data


_PLACEHOLDER_HINTS = ("what the collector should check", "how the answer changes", "...")


def _clean_questions(qs) -> list:
    """Drop malformed or echoed-template questions that small models produce."""
    out = []
    for q in qs if isinstance(qs, list) else []:
        if not isinstance(q, dict) or not str(q.get("question", "")).strip():
            continue
        text = " ".join(str(q.get(k, "")) for k in ("question", "why")).lower()
        if any(h in text for h in _PLACEHOLDER_HINTS):
            continue
        opts = [str(o) for o in (q.get("options") or []) if str(o).strip()]
        if opts and all(len(o.strip()) <= 1 for o in opts):  # options like ["a", "b"]
            opts = []
        out.append({"question": str(q["question"]).strip(), "options": opts, "why": str(q.get("why", "")).strip()})
    return out


def _photo_condition(guess) -> str:
    """Map whatever the model said onto what a photo of the front can actually show."""
    g = str(guess or "").strip().lower()
    if g in MODEL_CONDITIONS:
        return g
    if g in ("mnh", "mounted_mint", "mint", "hinged", "mounted"):
        return "unused"  # it can see unused, not the gum or hinge
    if g in ("fine_used", "postally_used"):
        return "used"
    return "unknown"


def _coerce_year(v):
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


HINT_FIELDS = ("country", "denomination", "year", "title")


def _hints_from(item: Item) -> dict:
    return {f: getattr(item, f) for f in HINT_FIELDS if getattr(item, f) not in (None, "")}


def run_identification(item_id: int, use_hints: bool = False) -> None:
    """Entry point for background tasks; opens its own session.

    With use_hints, the item's current country/denomination/year/title (as corrected by the user)
    are passed to the model as confirmed facts and forced onto every vision candidate.
    """
    db = SessionLocal()
    try:
        item = db.get(Item, item_id)
        if item is None:
            return
        front = next((i for i in item.images if i.side == "front"), item.images[0] if item.images else None)
        if front is None:
            item.status, item.error = "failed", "No image"
            db.commit()
            return

        hints = _hints_from(item) if use_hints else {}
        item.status, item.error = "identifying", ""
        item.candidates.clear()
        item.possible_duplicate_of = None
        db.commit()

        candidates = _local_matches(db, item, front)

        try:
            result = get_vision().identify(images.work_jpeg(front.path), item.kind, hints or None)
        except VisionError as exc:
            log.warning("vision failed for item %s: %s", item_id, exc)
            result = None
            if not candidates:
                item.status, item.error = "failed", str(exc)
                db.commit()
                return
            item.error = f"Vision model failed ({exc}); showing local matches only."

        auto_rotated = suggested_rotation = 0
        if result:
            try:
                rot = int(result.get("rotation") or 0) % 360
            except (TypeError, ValueError):
                rot = 0
            if rot in (90, 180, 270):
                if get_settings().auto_rotate:
                    stored = images.rotate_stored(front.path, front.thumb_path, rot)
                    front.path, front.thumb_path, front.phash = stored.path, stored.thumb_path, stored.phash
                    front.width, front.height = stored.width, stored.height
                    auto_rotated = rot
                else:
                    suggested_rotation = rot  # offered in the UI; nothing changes unless accepted

        if result:
            guess = _photo_condition(result.get("condition_guess"))
            if item.condition == "unknown" and guess != "unknown":
                item.condition = guess
                provenance.mark(item, ["condition"], provenance.MODEL)
            if result.get("cancel_description") and not item.cancel_notes:
                item.cancel_notes = result["cancel_description"]
                provenance.mark(item, ["cancel_notes"], provenance.MODEL)
            if result.get("pack_or_card_number"):
                item.notes = (item.notes + f"\nPack/card no: {result['pack_or_card_number']}").strip()
            for c in (result.get("candidates") or [])[:5]:
                data = {
                    "country": c.get("country", ""), "title": c.get("title", ""),
                    "year": _coerce_year(c.get("year")), "denomination": str(c.get("denomination", "")),
                    "catalogue_refs": c.get("catalogue_refs") or {},
                    "value_low": c.get("value_low"), "value_high": c.get("value_high"),
                    "reasoning": c.get("reasoning", ""),
                    "observations": result.get("observations", ""),
                }
                for f in ("country", "denomination", "year"):  # user-confirmed facts always win
                    if f in hints:
                        data[f] = hints[f]
                if hints:
                    data["used_hints"] = hints
                if auto_rotated:
                    data["auto_rotated"] = auto_rotated
                if suggested_rotation:
                    data["suggested_rotation"] = suggested_rotation
                candidates.append(Candidate(
                    source="vision", confidence=float(c.get("confidence") or 0),
                    data=_enrich(db, data), questions=_clean_questions(c.get("questions")),
                ))

        for rank, cand in enumerate(candidates):
            cand.rank = rank
            item.candidates.append(cand)
        item.status = "candidates"
        db.commit()
    except Exception as exc:  # noqa: BLE001 - never leave an item stuck in 'identifying'
        log.exception("identification crashed for item %s", item_id)
        db.rollback()
        item = db.get(Item, item_id)
        if item:
            item.status, item.error = "failed", f"Internal error: {exc}"
            db.commit()
    finally:
        db.close()
