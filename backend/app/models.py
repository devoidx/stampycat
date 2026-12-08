"""Data model.

An Item is one thing in the album: a single stamp, a block, a miniature sheet, a presentation
pack, a first day cover, etc. It has one or more Images (front/back), zero or more
Candidates proposed by the identifier, and once confirmed, a CatalogueEntry it points at.

CatalogueEntry is your *local* catalogue. It grows every time you confirm an identification,
so the second copy of a stamp you've already identified matches locally (via image hash)
without calling the vision model again.
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

ITEM_KINDS = (
    "stamp", "block", "miniature_sheet", "booklet", "presentation_pack",
    "fdc", "phq_card", "cover", "other",
)
CONDITIONS = ("unknown", "unused", "mnh", "mounted_mint", "used", "fine_used", "cto")
# What can be judged from a photo of the front. Hinging and gum are on the back, so the model may
# only say "unused"; the collector refines that to mnh or mounted_mint.
MODEL_CONDITIONS = ("unknown", "unused", "used", "cto")
STATUSES = ("pending", "identifying", "candidates", "confirmed", "failed")


class Album(Base):
    __tablename__ = "albums"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    items: Mapped[list["Item"]] = relationship(back_populates="album")


class CatalogueEntry(Base):
    __tablename__ = "catalogue_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    country: Mapped[str] = mapped_column(String(100), index=True)
    issue_name: Mapped[str] = mapped_column(String(300))
    year: Mapped[int | None] = mapped_column(Integer, index=True)
    denomination: Mapped[str] = mapped_column(String(50), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    # e.g. {"SG": "1234", "Scott": "567", "Colnect": "123456"}
    catalogue_refs: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(30), default="confirmed")  # confirmed | colnect | ...
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Item(Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(primary_key=True)
    album_id: Mapped[int | None] = mapped_column(ForeignKey("albums.id", ondelete="SET NULL"), index=True)
    catalogue_entry_id: Mapped[int | None] = mapped_column(ForeignKey("catalogue_entries.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30), default="stamp")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)

    # Denormalised display fields (copied from the confirmed candidate, editable)
    country: Mapped[str] = mapped_column(String(100), default="", index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    year: Mapped[int | None] = mapped_column(Integer, index=True)
    denomination: Mapped[str] = mapped_column(String(50), default="")
    catalogue_refs: Mapped[dict] = mapped_column(JSON, default=dict)

    condition: Mapped[str] = mapped_column(String(20), default="unknown")
    cancel_notes: Mapped[str] = mapped_column(Text, default="")  # postmark / handstamp detail
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    notes: Mapped[str] = mapped_column(Text, default="")
    acquired_from: Mapped[str] = mapped_column(String(200), default="")
    acquired_price: Mapped[float | None] = mapped_column(Float)

    # "Interest number" valuation, not a defensible price
    value_low: Mapped[float | None] = mapped_column(Float)
    value_high: Mapped[float | None] = mapped_column(Float)
    value_currency: Mapped[str] = mapped_column(String(3), default="GBP")
    value_source: Mapped[str] = mapped_column(String(30), default="")  # vision_estimate | catalogue | manual

    # Where each tracked field came from: {"country": "model", "year": "user", ...}. See services/provenance.py
    field_sources: Mapped[dict] = mapped_column(JSON, default=dict, server_default=text("'{}'"))

    possible_duplicate_of: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    album: Mapped[Album | None] = relationship(back_populates="items")
    images: Mapped[list["Image"]] = relationship(back_populates="item", cascade="all, delete-orphan",
                                                 order_by="Image.id")
    candidates: Mapped[list["Candidate"]] = relationship(back_populates="item", cascade="all, delete-orphan",
                                                         order_by="Candidate.rank")


class Image(Base):
    __tablename__ = "images"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True)
    side: Mapped[str] = mapped_column(String(10), default="front")  # front | back
    path: Mapped[str] = mapped_column(String(500))
    thumb_path: Mapped[str] = mapped_column(String(500))
    phash: Mapped[str] = mapped_column(String(32), index=True)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    item: Mapped[Item] = relationship(back_populates="images")


class Candidate(Base):
    __tablename__ = "candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"), index=True)
    rank: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(30))  # vision | local_match | colnect
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    # country, title, year, denomination, catalogue_refs, value_low, value_high, reasoning
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    # Things the photo can't settle: [{"question": "...", "options": [...], "why": "..."}]
    questions: Mapped[list] = mapped_column(JSON, default=list)
    item: Mapped[Item] = relationship(back_populates="candidates")


class ColnectCache(Base):
    """Stored Colnect responses, so repeat lookups don't spend API calls.

    Only what the collector looked up is stored (nothing is fetched in advance). List results hold
    Colnect's internal filter IDs, which mustn't be kept for more than 24 hours; stamp records last
    longer. All of it is Colnect's content: `python -m app.purge colnect` deletes the lot.
    """
    __tablename__ = "colnect_cache"
    key: Mapped[str] = mapped_column(String(300), primary_key=True)  # "item:1731" or "get:/list/..."
    payload: Mapped[dict | list] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class ColnectUsage(Base):
    """Requests this app has sent to Colnect, per UTC day, so it can stop before the daily limit."""
    __tablename__ = "colnect_usage"
    day: Mapped[str] = mapped_column(String(10), primary_key=True)  # YYYY-MM-DD (UTC)
    requests: Mapped[int] = mapped_column(Integer, default=0)
