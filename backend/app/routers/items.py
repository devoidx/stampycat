from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import CONDITIONS, ITEM_KINDS, Album, CatalogueEntry, Candidate, Image, Item
from ..schemas import ConfirmIn, ItemOut, ItemPatch, ItemSummary, Stats
from ..services import images, own_catalogue, provenance
from ..services.identify import run_identification

router = APIRouter(prefix="/api", tags=["items"])

MAX_UPLOAD_BYTES = 25 * 1024 * 1024


def _v(img: Image) -> str:
    return img.path.rsplit("/", 1)[-1][:10]


def _summary(item: Item) -> ItemSummary:
    s = ItemSummary.model_validate(item)
    if item.images:
        s.thumb_image_id, s.thumb_v = item.images[0].id, _v(item.images[0])
    return s


def _out(item: Item) -> ItemOut:
    o = ItemOut.model_validate(item)
    if item.images:
        o.thumb_image_id, o.thumb_v = item.images[0].id, _v(item.images[0])
    for out_img, img in zip(o.images, item.images):
        out_img.v = _v(img)
    if item.catalogue_entry_id:
        from sqlalchemy.orm import object_session
        db = object_session(item)
        if db is not None:
            o.owned = own_catalogue.owned(db, item.catalogue_entry_id, exclude_item_id=item.id)
    return o


def _get(db: Session, item_id: int) -> Item:
    item = db.get(Item, item_id)
    if not item:
        raise HTTPException(404, "Item not found")
    return item


def _apply_patch(item: Item, patch: ItemPatch) -> None:
    data = patch.model_dump(exclude_unset=True)
    if "kind" in data and data["kind"] not in ITEM_KINDS:
        raise HTTPException(422, f"kind must be one of {ITEM_KINDS}")
    if "condition" in data and data["condition"] not in CONDITIONS:
        raise HTTPException(422, f"condition must be one of {CONDITIONS}")
    changed = set()
    for k, v in data.items():
        if getattr(item, k) != v:
            changed.add(k)
        setattr(item, k, v)
    # Only values that actually changed count as the user's (the UI sends the whole form)
    provenance.mark(item, {provenance.field_for_attr(k) for k in changed} - {None}, provenance.USER)
    if changed & {"value_low", "value_high"}:
        item.value_source = "manual"


async def _read_upload(f: UploadFile) -> bytes:
    data = await f.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Image too large (25MB max)")
    return data


@router.post("/items", response_model=ItemOut, status_code=201)
async def create_item(
    background: BackgroundTasks,
    front: UploadFile = File(...),
    back: UploadFile | None = File(None),
    kind: str = Form("stamp"),
    album_id: int | None = Form(None),
    identify: bool = Form(True),
    db: Session = Depends(get_db),
):
    if kind not in ITEM_KINDS:
        raise HTTPException(422, f"kind must be one of {ITEM_KINDS}")
    if album_id is not None and not db.get(Album, album_id):
        raise HTTPException(404, "Album not found")

    stored = []
    try:
        for side, f in (("front", front), ("back", back)):
            if f is None or not f.filename:
                continue
            stored.append((side, images.store_upload(await _read_upload(f))))
    except ValueError as exc:
        for _, s in stored:
            images.delete_files(s.path, s.thumb_path)
        raise HTTPException(422, str(exc)) from exc

    item = Item(kind=kind, album_id=album_id, value_currency=get_settings().value_currency)
    for side, s in stored:
        item.images.append(Image(side=side, path=s.path, thumb_path=s.thumb_path, phash=s.phash,
                                 width=s.width, height=s.height))
    db.add(item)
    db.commit()
    if identify:
        background.add_task(run_identification, item.id)
    return _out(item)


@router.get("/items", response_model=list[ItemSummary])
def list_items(
    album_id: int | None = None,
    country: str | None = None,
    status: str | None = None,
    kind: str | None = None,
    q: str | None = None,
    limit: int = 200,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    stmt = select(Item).order_by(Item.created_at.desc(), Item.id.desc())
    if album_id is not None:
        stmt = stmt.where(Item.album_id == album_id)
    if country:
        stmt = stmt.where(Item.country == country)
    if status:
        stmt = stmt.where(Item.status == status)
    if kind:
        stmt = stmt.where(Item.kind == kind)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Item.title.ilike(like), Item.notes.ilike(like), Item.denomination.ilike(like)))
    return [_summary(i) for i in db.scalars(stmt.limit(min(limit, 1000)).offset(offset)).all()]


@router.get("/items/{item_id}", response_model=ItemOut)
def get_item(item_id: int, db: Session = Depends(get_db)):
    return _out(_get(db, item_id))


@router.patch("/items/{item_id}", response_model=ItemOut)
def patch_item(item_id: int, patch: ItemPatch, db: Session = Depends(get_db)):
    item = _get(db, item_id)
    _apply_patch(item, patch)
    db.commit()
    return _out(item)


@router.post("/items/{item_id}/identify", response_model=ItemOut)
def reidentify(item_id: int, background: BackgroundTasks, use_hints: bool = False,
               corrections: ItemPatch | None = None, db: Session = Depends(get_db)):
    """Re-run identification. With use_hints, any corrections in the body are saved first and the
    item's country/denomination/year/title are given to the model as confirmed facts."""
    item = _get(db, item_id)
    if item.status == "identifying":
        raise HTTPException(409, "Already identifying")
    if corrections:
        _apply_patch(item, corrections)
    item.status = "pending"
    db.commit()
    background.add_task(run_identification, item.id, use_hints)
    return _out(item)


@router.post("/items/{item_id}/confirm", response_model=ItemOut)
def confirm(item_id: int, body: ConfirmIn, db: Session = Depends(get_db)):
    item = _get(db, item_id)

    entry_id = item.catalogue_entry_id  # set by "Same as this one", if used
    if body.candidate_id is not None:
        cand = db.get(Candidate, body.candidate_id)
        if not cand or cand.item_id != item.id:
            raise HTTPException(404, "Candidate not found for this item")
        if cand.source == "design_match":
            raise HTTPException(422, "That's a different stamp in the same series (different colour); "
                                     "enter this one's details instead")
        d = cand.data
        item.country = d.get("country") or ""
        item.title = d.get("title") or ""
        item.year = d.get("year")
        item.denomination = d.get("denomination") or ""
        item.catalogue_refs = d.get("catalogue_refs") or {}
        item.value_low, item.value_high = d.get("value_low"), d.get("value_high")
        item.value_source = "vision_estimate" if cand.source == "vision" else "previous_confirmation"
        entry_id = d.get("catalogue_entry_id")

        copied = ("country", "title", "year", "denomination", "catalogue_refs", "value")
        if cand.source == "local_match":
            # Keep the original item's sources (e.g. Colnect data stays Colnect data when copied)
            original = d.get("field_sources") or {}
            item.field_sources = {**(item.field_sources or {}),
                                  **{f: original.get(f, provenance.PREVIOUS) for f in copied}}
        else:
            provenance.mark(item, copied, provenance.MODEL)
            for f, src in (d.get("field_sources") or {}).items():  # e.g. refs enriched from Colnect data
                provenance.mark(item, [f], src)
        # Facts the user supplied as corrections were enforced on the candidate: they're the user's
        provenance.mark(item, (d.get("used_hints") or {}).keys(), provenance.USER)

    if body.overrides:
        _apply_patch(item, body.overrides)

    if not item.country or not item.title:
        raise HTTPException(422, "Country and title are required to confirm")

    if body.answers:
        lines = "\n".join(f"{q}: {a}" for q, a in body.answers.items())
        item.notes = (item.notes + "\n" + lines).strip()

    # Attach to the local catalogue (reuse an existing entry if the candidate came from one)
    entry = db.get(CatalogueEntry, entry_id) if entry_id else None
    if entry is not None and not own_catalogue.describes(entry, item):
        entry = None  # the stamp was re-identified or edited since: find or make the right entry
    if entry is None:  # one entry per variety: reuse it if this stamp is already in the catalogue
        entry = own_catalogue.find_existing(db, item.country, item.title, item.year, item.denomination,
                                            item.catalogue_refs)
    if entry is None:
        from_colnect = (item.field_sources or {}).get("catalogue_refs") == provenance.COLNECT
        entry = CatalogueEntry(country=item.country, issue_name=item.title, year=item.year,
                               denomination=item.denomination, catalogue_refs=item.catalogue_refs,
                               source=provenance.COLNECT if from_colnect else "confirmed")
        db.add(entry)
        db.flush()
    item.catalogue_entry_id = entry.id
    item.status = "confirmed"
    item.error = ""
    db.commit()
    return _out(item)


@router.get("/items/{item_id}/catalogue-matches")
def catalogue_matches(item_id: int, country: str, denomination: str = "", year: int | None = None,
                      db: Session = Depends(get_db)):
    """Your own catalogue entries with this country and value, with how many copies you hold.
    Checked before Colnect, so stamps you already have cost no requests."""
    _get(db, item_id)
    return own_catalogue.matches(db, country, year, denomination)


class FromCatalogueIn(BaseModel):
    entry_id: int


@router.post("/items/{item_id}/catalogue/apply", response_model=ItemOut)
def apply_from_catalogue(item_id: int, body: FromCatalogueIn, db: Session = Depends(get_db)):
    """'Same as this one': copy a catalogue entry's identity onto this stamp (then confirm as usual).
    Values built on Colnect data stay tagged as Colnect's."""
    item = _get(db, item_id)
    entry = db.get(CatalogueEntry, body.entry_id)
    if entry is None:
        raise HTTPException(404, "Catalogue entry not found")
    item.country, item.title, item.year = entry.country, entry.issue_name, entry.year
    item.denomination, item.catalogue_refs = entry.denomination, dict(entry.catalogue_refs or {})
    source = provenance.COLNECT if entry.source == provenance.COLNECT else provenance.PREVIOUS
    provenance.mark(item, ["country", "title", "year", "denomination", "catalogue_refs"], source)
    item.catalogue_entry_id = entry.id
    db.commit()
    return _out(item)


@router.delete("/items/{item_id}", status_code=204)
def delete_item(item_id: int, db: Session = Depends(get_db)):
    item = _get(db, item_id)
    paths = [p for img in item.images for p in (img.path, img.thumb_path)]
    db.delete(item)
    db.commit()
    images.delete_files(*paths)


@router.get("/images/{image_id}")
def get_image(image_id: int, thumb: bool = False, db: Session = Depends(get_db)):
    img = db.get(Image, image_id)
    if not img:
        raise HTTPException(404, "Image not found")
    return FileResponse(images.abs_path(img.thumb_path if thumb else img.path), media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=86400"})


@router.post("/images/{image_id}/rotate", response_model=ItemOut)
def rotate_image(image_id: int, degrees: int = 90, db: Session = Depends(get_db)):
    """Rotate clockwise by 90/180/270. Doesn't re-identify; do that separately if needed."""
    img = db.get(Image, image_id)
    if not img:
        raise HTTPException(404, "Image not found")
    try:
        stored = images.rotate_stored(img.path, img.thumb_path, degrees)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    img.path, img.thumb_path, img.phash = stored.path, stored.thumb_path, stored.phash
    img.width, img.height = stored.width, stored.height
    if img.side == "front":
        _clear_rotation_suggestion(db.get(Item, img.item_id))
    db.commit()
    return _out(db.get(Item, img.item_id))


def _clear_rotation_suggestion(item: Item) -> None:
    for cand in item.candidates:
        if "suggested_rotation" in (cand.data or {}):
            cand.data = {k: v for k, v in cand.data.items() if k != "suggested_rotation"}


@router.post("/items/{item_id}/dismiss-rotation", response_model=ItemOut)
def dismiss_rotation(item_id: int, db: Session = Depends(get_db)):
    """The photo is fine as it is: forget the model's rotation suggestion."""
    item = _get(db, item_id)
    _clear_rotation_suggestion(item)
    db.commit()
    return _out(item)


@router.get("/stats", response_model=Stats)
def stats(db: Session = Depends(get_db)):
    total = db.scalar(select(func.count(Item.id))) or 0
    confirmed = db.scalar(select(func.count(Item.id)).where(Item.status == "confirmed")) or 0
    by_country = dict(db.execute(
        select(Item.country, func.count(Item.id)).where(Item.country != "").group_by(Item.country)
    ).all())
    low, high = db.execute(select(
        func.coalesce(func.sum(Item.value_low * Item.quantity), 0),
        func.coalesce(func.sum(Item.value_high * Item.quantity), 0),
    ).where(Item.status == "confirmed")).one()
    return Stats(items=total, confirmed=confirmed, pending=total - confirmed, by_country=by_country,
                 value_low=round(float(low), 2), value_high=round(float(high), 2),
                 currency=get_settings().value_currency)


@router.get("/meta")
def meta():
    s = get_settings()
    from ..services import colnect
    return {"kinds": ITEM_KINDS, "conditions": CONDITIONS, "vision_provider": s.vision_provider,
            "colnect_enabled": colnect.enabled(), "colnect_attribution": colnect.ATTRIBUTION,
            "focus_countries": [c.strip() for c in s.focus_countries.split(",")],
            "currency": s.value_currency}
