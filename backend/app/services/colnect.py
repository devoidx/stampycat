"""Optional Colnect catalogue (CAPI) client.

Used only when COLNECT_APP_ID and COLNECT_API_KEY are set, and only on the collector's request
(a "Look up in Colnect" click), as described in the CAPI access request. If the key is missing,
wrong or expired, every call raises ColnectUnavailable and the app carries on without it.

Licence terms this module keeps to (Colnect Terms of Service, section 10):
- B: only the goals in the access request: catalogue enrichment and series lists. No market
  prices, no image search.
- D: the key stays in .env; it's never logged or returned by the API.
- E: Colnect owns content derived from it. Anything copied onto an item is marked as source
  "colnect" (services/provenance.py) so `python -m app.purge colnect` can remove it all.
- G: the attribution is shown in the UI and the PDF wherever Colnect data appears.
- Filter IDs (countries, series, years) are Colnect-internal and shouldn't be cached for more
  than 24 hours. Responses are stored in the database (models.ColnectCache) so repeat lookups
  don't spend API calls: list results for at most COLNECT_LIST_CACHE_HOURS (capped below 24),
  stamp records for COLNECT_ITEM_CACHE_DAYS. Only what the collector looked up is stored.

Protocol (from a working session against the live API): base
https://api.colnect.net/{lang}/api/{appId}, HTTP/2 only, requests signed with
Capi-Timestamp and Capi-Hash = HMAC-SHA256(key, path + ">|<" + timestamp).
"""

import hashlib
import hmac
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)

BASE = "https://api.colnect.net"
USER_AGENT = "StampyCat/0.2 (+https://github.com/devoidx/stampycat)"
CACHE_TTL_S = 6 * 3600  # in-memory layer; the database layer below has its own lifetimes
LIST_PREFIXES = ("/countries/", "/list/", "/series/", "/years/")  # responses holding filter IDs
MAX_LIST_HOURS = 23.5  # Colnect: don't keep filter IDs for more than 24 hours
MAX_ITEMS_PER_CALL = 50
ATTRIBUTION = "Catalog information courtesy of Colnect, an online collectors community."
ATTRIBUTION_URL = "https://colnect.com/en/stamps"

# Our country names → how Colnect names them, where they differ
COUNTRY_ALIASES = {
    "great britain": "United Kingdom of Great Britain & Northern Ireland",
    "united kingdom": "United Kingdom of Great Britain & Northern Ireland",
    "uk": "United Kingdom of Great Britain & Northern Ireland",
    "gb": "United Kingdom of Great Britain & Northern Ireland",
    "england": "United Kingdom of Great Britain & Northern Ireland",
    "usa": "United States of America",
    "united states": "United States of America",
    "us": "United States of America",
}

# Catalogue prefixes in Colnect's "Catalog Codes" → the names used on our items
CATALOGUE_NAMES = {"sg": "SG", "sn": "Scott", "mi": "Michel", "yt": "Yvert", "un": "Unificato", "afa": "AFA"}


class ColnectUnavailable(RuntimeError):
    """Not configured, key rejected, network trouble or unexpected response."""


@dataclass
class Variant:
    """One Colnect stamp record, with the fields StampyCat uses."""
    colnect_id: int
    name: str
    country: str
    series: str
    catalogue_refs: dict[str, str]
    issued: str            # YYYY-MM-DD, possibly partial
    year: int | None
    face_value: str        # e.g. "½", "2"
    currency: str          # e.g. "d", "c"
    denomination: str      # face value + currency, e.g. "½d"
    colours: list[str]
    emission: str          # Definitive, Commemorative...
    perforation: str
    printing: str
    gum: str
    paper: str
    watermark: str
    variant: str
    description: str
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__ if k != "extra"}


def enabled() -> bool:
    s = get_settings()
    return bool(s.colnect_app_id.strip() and s.colnect_api_key.strip())


def parse_catalogue_codes(raw: str) -> dict[str, str]:
    """'Mi:XX 10X, Sn:XX 20, Sg:XX 30' → {'Michel': 'XX 10X', 'Scott': '20', 'SG': '30'}.
    A leading country prefix that repeats for every catalogue (e.g. 'GB ') is dropped for SG/Scott,
    where collectors don't write it."""
    refs = {}
    for part in (raw or "").split(","):
        if ":" not in part:
            continue
        prefix, code = part.split(":", 1)
        name = CATALOGUE_NAMES.get(prefix.strip().lower(), prefix.strip())
        code = code.strip()
        if name in ("SG", "Scott"):
            code = re.sub(r"^[A-Z]{2,3}\s+", "", code)
        if code:
            refs[name] = code
    return refs


def _currency_code(raw: str) -> str:
    """'d - British penny (old)' → 'd'; 'c - Canadian cent' → 'c'."""
    return (raw or "").split(" - ", 1)[0].strip()


class _Cache:
    def __init__(self):
        self._data: dict[str, tuple[float, object]] = {}
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._data.get(key)
            if hit and time.monotonic() - hit[0] < CACHE_TTL_S:
                return hit[1]
            return None

    def put(self, key, value):
        with self._lock:
            self._data[key] = (time.monotonic(), value)

    def clear(self):
        with self._lock:
            self._data.clear()


_cache = _Cache()


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # stored naive, in UTC


FOREVER = timedelta(days=36500)


def _lifetime(key: str) -> timedelta | None:
    """How long a stored response stays usable, or None if it shouldn't be stored.
    A setting of 0 means keep it until purged."""
    s = get_settings()
    if key.startswith("item:"):
        return FOREVER if s.colnect_item_cache_days <= 0 else timedelta(days=s.colnect_item_cache_days)
    if key.startswith("get:/field_titles/"):
        return timedelta(days=7)
    if key.startswith(tuple("get:" + p for p in LIST_PREFIXES)):
        if s.colnect_list_cache_hours <= 0:
            return FOREVER  # explicitly chosen in .env; goes beyond Colnect's 24-hour guidance
        return timedelta(hours=min(s.colnect_list_cache_hours, MAX_LIST_HOURS))
    return None


def _today() -> str:
    return _now().date().isoformat()


def usage_today() -> int:
    from ..db import SessionLocal
    from ..models import ColnectUsage
    with SessionLocal() as db:
        row = db.get(ColnectUsage, _today())
        return row.requests if row else 0


def _count_request() -> None:
    from ..db import SessionLocal
    from ..models import ColnectUsage
    with SessionLocal() as db:
        row = db.get(ColnectUsage, _today())
        if row is None:
            db.add(ColnectUsage(day=_today(), requests=1))
        else:
            row.requests += 1
        db.commit()


def clear_stored() -> int:
    """Delete stored Colnect responses (not the Colnect data copied onto stamps). Returns rows deleted."""
    from ..db import SessionLocal
    from ..models import ColnectCache
    with SessionLocal() as db:
        n = db.query(ColnectCache).delete()
        db.commit()
    _cache.clear()
    return n


def _stored(key: str):
    life = _lifetime(key)
    if life is None:
        return None
    from ..db import SessionLocal
    from ..models import ColnectCache
    with SessionLocal() as db:
        row = db.get(ColnectCache, key)
        if row is not None and _now() - row.fetched_at < life:
            return row.payload
    return None


def _store(key: str, payload) -> None:
    if _lifetime(key) is None:
        return
    from ..db import SessionLocal
    from ..models import ColnectCache
    with SessionLocal() as db:
        db.merge(ColnectCache(key=key, payload=payload, fetched_at=_now()))
        db.commit()


def stored_counts() -> dict:
    from sqlalchemy import func, select
    from ..db import SessionLocal
    from ..models import ColnectCache
    with SessionLocal() as db:
        items = db.scalar(select(func.count()).select_from(ColnectCache).where(ColnectCache.key.like("item:%")))
        total = db.scalar(select(func.count()).select_from(ColnectCache))
    return {"stamp_records": items or 0, "lists": (total or 0) - (items or 0)}


class ColnectClient:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        s = get_settings()
        if not enabled():
            raise ColnectUnavailable("Colnect is not configured (COLNECT_APP_ID / COLNECT_API_KEY)")
        self._app = s.colnect_app_id.strip()
        self._key = s.colnect_api_key.strip()
        self._prefix = f"/{s.colnect_language}/api/{self._app}"
        self.calls = 0  # requests actually sent to Colnect by this client
        self.stopped_early: str | None = None  # why a lookup returned incomplete results, if it did
        self._http = httpx.Client(base_url=BASE, http2=transport is None, transport=transport, timeout=30,
                                  headers={"User-Agent": USER_AGENT, "Accept": "application/json"})

    def _get(self, rest: str, cache: bool = True):
        if cache and (hit := _cache.get(rest)) is not None:
            return hit
        if cache and (hit := _stored(f"get:{rest}")) is not None:
            _cache.put(rest, hit)
            return hit
        limit = get_settings().colnect_daily_limit
        if limit > 0 and usage_today() >= limit:
            raise ColnectUnavailable(
                f"Daily Colnect limit reached ({limit} requests today, UTC). Stored results still work; "
                "new lookups will be possible tomorrow.")
        self.calls += 1
        _count_request()
        path = f"{self._prefix}{rest}"
        ts = str(int(time.time()))
        sig = hmac.new(self._key.encode(), f"{path}>|<{ts}".encode(), hashlib.sha256).hexdigest()
        try:
            r = self._http.get(path, headers={"Capi-Timestamp": ts, "Capi-Hash": sig})
        except httpx.HTTPError as exc:
            raise ColnectUnavailable(f"Couldn't reach Colnect: {type(exc).__name__}") from exc
        if r.status_code in (401, 403):
            try:
                msg = r.json().get("error", "")
            except ValueError:
                msg = ""
            raise ColnectUnavailable(f"Colnect rejected the key ({r.status_code}{': ' + msg if msg else ''})")
        if r.status_code != 200:
            raise ColnectUnavailable(f"Colnect returned HTTP {r.status_code}")
        try:
            data = r.json()
        except ValueError as exc:
            raise ColnectUnavailable("Colnect returned something that isn't JSON") from exc
        if cache:
            _cache.put(rest, data)
            _store(f"get:{rest}", data)
        return data

    # --- lookups -------------------------------------------------------------------------------

    def status(self) -> dict:
        """Cheap check that the key works; also reports recent usage if Colnect returns it."""
        usage = self._get("/request_count", cache=False)
        return {"ok": True, "usage": usage}

    def countries(self) -> list[tuple[int, str, int]]:
        return [(int(r[0]), str(r[1]), int(r[2]) if len(r) > 2 else 0) for r in self._get("/countries/cat/stamps")]

    def country_id(self, name: str) -> tuple[int, str] | None:
        """Our country name → (Colnect ID, Colnect name). Picks the main entry over sub-entries
        such as 'United Kingdom: Revenue Stamps'."""
        want = COUNTRY_ALIASES.get(name.strip().lower(), name.strip())
        rows = self.countries()
        for cid, cname, _ in rows:
            if cname.lower() == want.lower():
                return cid, cname
        starts = [r for r in rows if r[1].lower().startswith(want.lower()) and ":" not in r[1]]
        if starts:
            cid, cname, _ = max(starts, key=lambda r: r[2])
            return cid, cname
        return None

    def items(self, ids: list[int], allow_partial: bool = False) -> list[Variant]:
        """Stamp records, from storage where possible; only missing ones are fetched (50 per call).
        With allow_partial, a failure part-way returns what was fetched and sets self.stopped_early."""
        found: dict[int, Variant] = {}
        missing = []
        for cid in ids:
            hit = _stored(f"item:{cid}")
            if hit is not None:
                found[cid] = Variant(**hit)
            else:
                missing.append(cid)
        if missing:
            try:
                self._fetch_items(missing, found)
            except ColnectUnavailable as exc:
                if not allow_partial:
                    raise
                self.stopped_early = str(exc)
        return [found[c] for c in ids if c in found]

    def _fetch_items(self, missing: list[int], found: dict) -> None:
        if missing:
            titles = self._get("/field_titles/cat/stamps")
            for i in range(0, len(missing), MAX_ITEMS_PER_CALL):
                chunk = missing[i:i + MAX_ITEMS_PER_CALL]
                data = self._get(f"/item/cat/stamps/id/{','.join(map(str, chunk))}/include_details/1", cache=False)
                if len(chunk) == 1:
                    rows = [data]
                elif isinstance(data, dict):  # keyed by item ID: don't rely on order
                    rows = [data.get(str(cid), data.get(cid)) for cid in chunk]
                else:
                    rows = data
                for cid, row in zip(chunk, rows):
                    if isinstance(row, list):
                        v = _variant(cid, titles, row)
                        found[cid] = v
                        _store(f"item:{cid}", v.as_dict())

    def list_rows(self, *filters: tuple[str, object], expected: int | None = None) -> list[tuple[int, int | None]]:
        """(item ID, series ID) for a filter path, e.g. ("country", 224), ("year", 1953).

        Colnect pages long lists. Asking for a next page that turns out empty costs a request, so
        when the expected count is known (from the years or series index) another page is only
        requested while records are still missing. Without a count, another page is only requested
        after a page of 50 or more."""
        path = "".join(f"/{k}/{v}" for k, v in filters)
        out, seen, page = [], set(), 1
        while page <= 20:  # a sane bound on any one list
            rows = self._get(f"/list/cat/stamps{path}" + (f"/page/{page}" if page > 1 else ""))
            new = [r for r in rows or [] if int(r[0]) not in seen]
            if not new:  # empty page, or the same records again: the list is complete
                break
            for r in new:
                seen.add(int(r[0]))
                series = r[1] if len(r) > 1 and isinstance(r[1], int) else None
                out.append((int(r[0]), series))
            if expected is not None and len(out) >= expected:
                break
            if expected is None and len(rows) < 50:
                break
            page += 1
        return out

    def year_count(self, country_id: int, year: int) -> int | None:
        for row in self._get(f"/years/cat/stamps/country/{country_id}") or []:
            if int(row[0]) == year:
                return int(row[1]) if len(row) > 1 else None
        return 0  # Colnect lists no stamps for that year

    def series_count(self, country_id: int, series_id: int) -> int | None:
        for row in self._get(f"/series/cat/stamps/country/{country_id}") or []:
            if int(row[0]) == series_id:
                return int(row[2]) if len(row) > 2 else None
        return None

    def remaining_today(self) -> int | None:
        limit = get_settings().colnect_daily_limit
        return None if limit <= 0 else max(0, limit - usage_today())

    def find_variants(self, country: str, year: int, denomination: str = "") -> tuple[str, list[Variant], list[str]]:
        """Colnect records for a country and year, narrowed to the denomination if given.

        A design is often reissued for years with a different watermark, paper or phosphor (the
        ½d Wilding ran 1953-1967), and every printing looks the same in a photo. So when the
        year search finds the stamp, the search widens to the whole series across all years,
        still filtered to the same value. Returns (Colnect country name, variants, series widened to).

        If the widening is cut short (daily limit, network or Colnect error), what was found is
        returned and self.stopped_early says why; everything fetched is stored, so a later lookup
        only requests what's missing.
        """
        from .vision import normalise_value

        # Don't start a lookup that can't get anywhere: one with nothing stored needs at least the
        # countries list (or the year list) plus one stamp-record request.
        remaining = self.remaining_today()
        if remaining is not None and remaining < 2 and _stored("get:/countries/cat/stamps") is None:
            raise ColnectUnavailable(
                f"Only {remaining} Colnect request{'s' if remaining != 1 else ''} left today; a lookup needs at "
                "least 2. Try again tomorrow (UTC).")
        found = self.country_id(country)
        if not found:
            raise ColnectUnavailable(f"Colnect has no country matching {country!r}")
        cid, cname = found
        year_key = f"get:/list/cat/stamps/country/{cid}/year/{year}"  # stored → no request needed
        remaining = self.remaining_today()
        if remaining is not None and remaining < 2 and _stored(year_key) is None:
            raise ColnectUnavailable(
                f"Only {remaining} Colnect request{'s' if remaining != 1 else ''} left today, not enough to search "
                f"{year}. Try again tomorrow (UTC).")
        want = normalise_value(denomination) if denomination else ""

        def keep(v: Variant) -> bool:
            return not want or normalise_value(v.denomination) == want

        expected = self.year_count(cid, year)
        if expected == 0:
            return cname, [], []
        year_rows = self.list_rows(("country", cid), ("year", year), expected=expected)
        series_of = dict(year_rows)
        matches = [v for v in self.items([i for i, _ in year_rows], allow_partial=True) if keep(v)]
        if not want or self.stopped_early:
            return cname, matches, []  # no value to narrow by, or out of requests already

        widened, by_id = [], {v.colnect_id: v for v in matches}
        try:
            for sid in list(dict.fromkeys(series_of.get(v.colnect_id) for v in matches
                                          if series_of.get(v.colnect_id)))[:3]:
                listed = self.list_rows(("country", cid), ("series", sid), expected=self.series_count(cid, sid))
                series_ids = [i for i, _ in listed if i not in by_id]
                extra = [v for v in self.items(series_ids, allow_partial=True) if keep(v)]
                for v in extra:
                    by_id[v.colnect_id] = v
                widened += sorted({v.series for v in matches + extra if v.series})
                if self.stopped_early:
                    break
        except ColnectUnavailable as exc:
            self.stopped_early = str(exc)
        variants = sorted(by_id.values(), key=lambda v: (v.issued or "9999", v.colnect_id))
        return cname, variants, list(dict.fromkeys(widened))


def _variant(cid: int, titles: list[str], row: list) -> Variant:
    f = {t: (row[i] if i < len(row) else "") for i, t in enumerate(titles)}

    def text(key) -> str:
        v = f.get(key, "")
        return ", ".join(map(str, v)) if isinstance(v, list) else str(v or "")

    issued = text("Issued on")
    year = int(issued[:4]) if issued[:4].isdigit() else None
    face, currency = text("FaceValue"), _currency_code(text("Currency"))
    colours = f.get("Colors")
    colours = [str(c) for c in colours] if isinstance(colours, list) else []
    return Variant(
        colnect_id=cid, name=text("Name"), country=text("Country"), series=text("Series"),
        catalogue_refs=parse_catalogue_codes(text("Catalog Codes")), issued=issued, year=year,
        face_value=face, currency=currency, denomination=f"{face}{currency}" if face else "",
        colours=colours, emission=text("Emission"), perforation=text("Perforation"),
        printing=text("Printing"), gum=text("Gum"), paper=text("Paper"), watermark=text("Watermark"),
        variant=text("Variant") if not text("Variant").isdigit() else "", description=text("Description"),
    )


# Fields that tell variants of the same stamp apart, in the order collectors usually check them
DISTINGUISHING = (("series", "Issue"), ("watermark", "Watermark"), ("perforation", "Perforation"), ("gum", "Gum"),
                  ("paper", "Paper"), ("printing", "Printing"), ("colours", "Colour"), ("issued", "Issued"),
                  ("variant", "Variant"))


def differences(variants: list[Variant]) -> list[dict]:
    """The fields whose values differ between variants: the real questions to ask the collector."""
    out = []
    for attr, label in DISTINGUISHING:
        values = []
        for v in variants:
            val = getattr(v, attr)
            val = ", ".join(val) if isinstance(val, list) else val
            if val and val not in values:
                values.append(val)
        if len(values) > 1:
            out.append({"field": attr, "label": label, "options": values})
    return out
