"""Identification pipeline.

1. Local matches against items you've already confirmed:
   a. perceptual hash: a near-identical photo (the same photo, or one taken moments later);
   b. design matching (design_match.py): a different copy of the same design, whatever the
      postmark, background or lighting. Same design and colour → offered as "matches your stamp";
      same design, different colour → reported as "probably another value in the same series".
   A same-colour hit becomes the top candidate and flags the item as a possible duplicate.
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
from . import design_match, images, provenance
from .catalogue import get_providers
from .vision import VisionError, get_vision, normalise_value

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
                  "matched_item_id": other.id,
                  "reasoning": f"Image matches item #{other.id} you already confirmed (hash distance {dist})."},
            questions=[],
        ))
        if len(out) >= 3:
            break
    return out


def _match_data(other: Item, reasoning: str) -> dict:
    return {"country": other.country, "title": other.title, "year": other.year,
            "denomination": other.denomination, "catalogue_refs": other.catalogue_refs,
            "value_low": other.value_low, "value_high": other.value_high,
            "catalogue_entry_id": other.catalogue_entry_id,
            "field_sources": dict(other.field_sources or {}),
            "matched_item_id": other.id, "reasoning": reasoning}


def _design_matches(db: Session, item: Item, front: Image, skip_ids: set[int]) -> tuple[list, list]:
    """(same design and colour, same design but different colour) candidates, best first."""
    if not get_settings().design_matching:
        return [], []
    mine = design_match.features_for(front.path)
    if mine is None:
        return [], []
    rows = db.execute(
        select(Image, Item).join(Item, Image.item_id == Item.id)
        .where(Item.status == "confirmed", Item.id != item.id, Image.side == "front")
        .order_by(Item.id.desc())
    ).all()
    seen_entries: set[int] = set()
    same, other_colour = [], []
    for img, other in rows:
        if other.id in skip_ids:
            continue
        # One representative photo per catalogue entry is enough, and keeps this fast
        if other.catalogue_entry_id is not None:
            if other.catalogue_entry_id in seen_entries:
                continue
            seen_entries.add(other.catalogue_entry_id)
        theirs = design_match.features_for(img.path)
        if theirs is None:
            continue
        m = design_match.compare(mine, theirs)
        if not design_match.is_same_design(m):
            continue
        (same if m.same_colour else other_colour).append((m, other))

    same.sort(key=lambda t: -t[0].details)
    other_colour.sort(key=lambda t: -t[0].details)
    strong = []
    for m, other in same[:3]:
        if item.possible_duplicate_of is None:
            item.possible_duplicate_of = other.id
        strong.append(Candidate(
            source="local_match", confidence=round(min(1.0, m.details / 200), 3),
            data=_match_data(other, f"Same printed design and colour as item #{other.id}, which you "
                                    f"confirmed ({m.details} matching details)."),
            questions=[]))
    related = [Candidate(
        source="design_match", confidence=round(min(1.0, m.details / 200), 3),
        data={"country": other.country, "title": other.title, "year": other.year,
              "matched_item_id": other.id,
              "reasoning": f"Same printed design as your \u201c{other.title}\u201d (item #{other.id}) but a "
                           "different colour: probably another value in the same series. Check the "
                           "denomination and colour."},
        questions=[]) for m, other in other_colour[:2]]
    return strong, related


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
            if best.get("source") == provenance.COLNECT:  # keep Colnect data tracked as Colnect's
                data["field_sources"] = {"catalogue_refs": provenance.COLNECT}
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


VALUE_CHECK_ROTATIONS = (90, 180, 270)


def _value_check(front: Image, candidates: list, hints: dict) -> None:
    """Read the value again from three rotated copies. Disagreement is a real sign the AI can't read it.

    Each extra reading is a short, value-only prompt (about half a second locally). Agreement across
    all readings is good evidence the value is readable, though not proof it's right.
    """
    vision_cands = [c for c in candidates if c.source == "vision"]
    if not get_settings().value_check or not vision_cands or "denomination" in hints:
        return
    first = vision_cands[0].data.get("denomination") or ""
    if not first:
        return
    vision = get_vision()
    extra, answered = [], 0
    for deg in VALUE_CHECK_ROTATIONS:
        try:
            reading = str(vision.read_value(images.work_jpeg(front.path, rotate_cw=deg)).get("denomination") or "")
        except VisionError as exc:
            log.info("value check reading at %s° skipped: %s", deg, exc)
            continue
        answered += 1
        if reading.strip():
            extra.append(reading.strip())

    if not answered:
        return  # every extra call failed: that says nothing about the value, so show no verdict
    if not extra:
        check = {"readings": [first], "agree": None, "count": 1}  # couldn't get a second reading
    else:
        distinct, seen = [], set()
        for r in [first, *extra]:
            key = normalise_value(r)
            if key not in seen:
                seen.add(key)
                distinct.append(r)
        check = {"readings": distinct, "agree": len(distinct) == 1, "count": 1 + len(extra)}
    for c in vision_cands:
        c.data = {**c.data, "value_check": check}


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
        hash_hits = {c.data.get("matched_item_id") for c in candidates} | {item.possible_duplicate_of}
        design_same, design_related = _design_matches(db, item, front, {i for i in hash_hits if i})
        candidates += design_same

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

        _value_check(front, candidates, hints)
        candidates += design_related  # informational, after the AI's suggestions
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
