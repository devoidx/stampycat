"""Catalogue providers.

"local" is your own catalogue, built from identifications you've confirmed. It's the source of
truth for this app and works with no external dependency.

Colnect isn't a provider here: its licence allows lookups only when the collector asks, so it's
an explicit action on the item page (services/colnect.py), not part of automatic identification.
"""

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import CatalogueEntry


class CatalogueProvider(Protocol):
    name: str

    def lookup(self, db: Session, *, country: str, year: int | None, denomination: str,
               title: str) -> list[dict]: ...


def _norm(s: str) -> str:
    return " ".join((s or "").lower().replace("£", "").split())


class LocalCatalogue:
    name = "local"

    def lookup(self, db, *, country, year, denomination, title):
        q = select(CatalogueEntry).where(CatalogueEntry.country.ilike(country or ""))
        if year:
            q = q.where(CatalogueEntry.year.between(year - 1, year + 1))
        rows = db.scalars(q.limit(200)).all()
        want_denom, want_words = _norm(denomination), set(_norm(title).split())
        out = []
        for row in rows:
            score = 0.0
            if want_denom and _norm(row.denomination) == want_denom:
                score += 0.5
            words = set(_norm(row.issue_name).split())
            if want_words and words:
                score += 0.5 * len(want_words & words) / len(want_words | words)
            if score >= 0.5:
                out.append({"catalogue_entry_id": row.id, "score": score, "catalogue_refs": row.catalogue_refs,
                            "title": row.issue_name, "source": row.source})
        return sorted(out, key=lambda r: -r["score"])


_PROVIDERS = {"local": LocalCatalogue}


def get_providers() -> list[CatalogueProvider]:
    names = [n.strip() for n in get_settings().catalogue_providers.split(",") if n.strip()]
    if "local" not in names:
        names.insert(0, "local")
    return [_PROVIDERS[n]() for n in names if n in _PROVIDERS]
