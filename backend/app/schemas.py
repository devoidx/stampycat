from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AlbumIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""


class AlbumOut(ORM):
    id: int
    name: str
    description: str
    item_count: int = 0


class ImageOut(ORM):
    id: int
    side: str
    width: int
    height: int
    v: str = ""  # changes when the image is rotated, for cache-busting


class CandidateOut(ORM):
    id: int
    rank: int
    source: str
    confidence: float
    data: dict
    questions: list


class ItemSummary(ORM):
    id: int
    album_id: int | None
    kind: str
    status: str
    country: str
    title: str
    year: int | None
    denomination: str
    condition: str
    quantity: int
    value_low: float | None
    value_high: float | None
    value_currency: str
    thumb_image_id: int | None = None
    thumb_v: str = ""
    created_at: datetime


class ItemOut(ItemSummary):
    catalogue_entry_id: int | None
    catalogue_refs: dict
    cancel_notes: str
    notes: str
    acquired_from: str
    acquired_price: float | None
    value_source: str
    field_sources: dict
    possible_duplicate_of: int | None
    error: str
    images: list[ImageOut]
    candidates: list[CandidateOut]
    owned: dict | None = None  # other confirmed copies of the same catalogue entry


class ItemPatch(BaseModel):
    album_id: int | None = None
    kind: str | None = None
    country: str | None = None
    title: str | None = None
    year: int | None = None
    denomination: str | None = None
    catalogue_refs: dict | None = None
    condition: str | None = None
    cancel_notes: str | None = None
    quantity: int | None = Field(default=None, ge=1)
    notes: str | None = None
    acquired_from: str | None = None
    acquired_price: float | None = None
    value_low: float | None = None
    value_high: float | None = None


class ConfirmIn(BaseModel):
    candidate_id: int | None = None  # None = confirm using the item's current (manually edited) fields
    # Answers to the candidate's disambiguation questions, kept in notes for reference
    answers: dict[str, str] = {}
    overrides: ItemPatch | None = None


class Stats(BaseModel):
    items: int
    confirmed: int
    pending: int
    by_country: dict[str, int]
    value_low: float
    value_high: float
    currency: str
