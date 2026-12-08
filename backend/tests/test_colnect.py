"""Colnect integration against a fake CAPI.

The fake returns responses in the same shapes as the real API but with invented content: Colnect's
licence doesn't allow its catalogue data to be published, and this repository is public.
"""

from tests.test_api import client, stamp_png, upload  # noqa: F401 - sets up the test app and DB first

import hashlib
import hmac
import json

import httpx
import pytest

from app.services import colnect

_ORIGINAL = colnect.ColnectClient

TITLES = ["Name", "Country", "Series", "Catalog Codes", "Issued on", "Expiry date", "Print run", "Variant",
          "FrontPicture", "Score", "Accuracy", "Currency", "FaceValue", "BackPicture", "Format", "Emission",
          "Perforation", "Printing", "Gum", "Paper", "Watermark", "Width", "Height", "Overprint Variant",
          "Colors", "Designers", "Printers", "Issuers", "Tags", "Description"]


def row(name, series, codes, issued, face, currency, perf, gum, wmk, colours):
    values = dict.fromkeys(TITLES, "")
    values.update({"Name": name, "Country": "Testland", "Series": series, "Catalog Codes": codes,
                   "Issued on": issued, "Currency": currency, "FaceValue": face, "Emission": "Definitive",
                   "Perforation": perf, "Printing": "Photogravure", "Gum": gum, "Watermark": wmk,
                   "Colors": colours, "Variant": 99})
    return [values[t] for t in TITLES]


ITEMS = {
    9001: row("Test Queen Definitive", "Test Queen Definitive", "Mi:TL 10X, Sn:TL 20, Sg:TL 30", "1953-08-31",
              "½", "d - Test penny (old)", "comb 15 x 14", "Arabic", "Crown A Multiple", ["Orange red"]),
    9002: row("Test Queen Definitive", "Test Queen Definitive", "Mi:TL 11X, Sg:TL 31", "1955-06-01",
              "½", "d - Test penny (old)", "comb 15 x 14", "Arabic", "Crown B Multiple", ["Orange red"]),
    9003: row("Test Queen Definitive", "Test Queen Definitive", "Sg:TL 32", "1953-08-31",
              "1", "d - Test penny (old)", "comb 15 x 14", "Arabic", "Crown A Multiple", ["Ultramarine"]),
}
COUNTRIES = [[7, "Testland: Revenue Stamps", 50], [5, "Testland", 900], [8, "Otherland", 10]]


class FakeCapi:
    def __init__(self, key="sekret", app="app1"):
        self.key, self.app, self.calls = key, app, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(path)
        expect = hmac.new(self.key.encode(), f"{path}>|<{request.headers['Capi-Timestamp']}".encode(),
                          hashlib.sha256).hexdigest()
        if f"/api/{self.app}/" not in path:
            return httpx.Response(401, json={"error": "Invalid appId!"})
        if request.headers.get("Capi-Hash") != expect:
            return httpx.Response(401, json={"error": "Invalid hash"})
        assert "StampyCat" in request.headers["User-Agent"]
        rest = path.split(f"/api/{self.app}", 1)[1]
        if rest == "/request_count":
            return httpx.Response(200, json=[])
        if rest == "/countries/cat/stamps":
            return httpx.Response(200, json=COUNTRIES)
        if rest == "/years/cat/stamps/country/5":
            return httpx.Response(200, json=[[1955, 1], [1953, 2]])
        if rest == "/series/cat/stamps/country/5":
            return httpx.Response(200, json=[[1, "Test Queen Definitive", 3], [2, "Something else", 4]])
        if rest == "/field_titles/cat/stamps":
            return httpx.Response(200, json=TITLES)
        if rest == "/list/cat/stamps/country/5/year/1953":
            return httpx.Response(200, json=[[9001, 1, 5, 0, 0, "", "", "x"], [9003, 1, 5, 0, 0, "", "", "x"]])
        if rest == "/list/cat/stamps/country/5/series/1":  # the whole series, every year
            return httpx.Response(200, json=[[9001, 1, 5, 0, 0, "", "", "x"], [9002, 1, 5, 0, 0, "", "", "x"],
                                             [9003, 1, 5, 0, 0, "", "", "x"]])
        if rest.startswith("/list/"):
            return httpx.Response(200, json=[])
        if rest.startswith("/item/cat/stamps/id/"):
            ids = [int(i) for i in rest.split("/id/")[1].split("/")[0].split(",")]
            data = ITEMS[ids[0]] if len(ids) == 1 else [ITEMS[i] for i in ids]
            return httpx.Response(200, content=json.dumps(data).encode())
        return httpx.Response(404, json={"error": "unknown"})


@pytest.fixture
def capi(monkeypatch):
    from app.config import get_settings
    s = get_settings()
    monkeypatch.setattr(s, "colnect_app_id", "app1")
    monkeypatch.setattr(s, "colnect_api_key", "sekret")
    colnect._cache.clear()
    fake = FakeCapi()
    monkeypatch.setattr(colnect, "ColnectClient", lambda: _ORIGINAL(transport=httpx.MockTransport(fake)))
    yield fake
    colnect._cache.clear()


def test_parse_catalogue_codes():
    refs = colnect.parse_catalogue_codes("Mi:TL 101X, Sn:TL 202, Yt:TL 303, Sg:TL 404, AFA:TL 505")
    assert refs == {"Michel": "TL 101X", "Scott": "202", "Yvert": "TL 303", "SG": "404", "AFA": "TL 505"}


def test_disabled_without_key(client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "colnect_app_id", "")
    assert client.get("/api/colnect/status").json() == {"enabled": False, "ok": False, "error": "Not configured"}
    assert client.get("/api/meta").json()["colnect_enabled"] is False
    item_id = _new_item(client)
    r = client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Testland", "year": 1953})
    assert r.status_code == 503


def test_status_and_bad_key(client, capi, monkeypatch):
    st = client.get("/api/colnect/status").json()
    assert st["enabled"] and st["ok"] and st["error"] == "" and "stored" in st
    capi.key = "different"  # key no longer matches (e.g. membership lapsed and key rotated)
    st = client.get("/api/colnect/status").json()
    assert st["ok"] is False and "rejected the key" in st["error"]
    assert "sekret" not in json.dumps(st)


def test_lookup_narrows_by_value_and_lists_differences(client, capi):
    item_id = _new_item(client)
    r = client.post(f"/api/items/{item_id}/colnect/lookup",
                    json={"country": "Testland", "year": 1953, "denomination": "1/2d"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["colnect_country"] == "Testland"  # main entry chosen over "Testland: Revenue Stamps"
    # 9002 is the same ½d reissued in 1955 with another watermark: found by widening to the series.
    # The 1d (9003) is filtered out.
    assert [v["colnect_id"] for v in body["variants"]] == [9001, 9002]
    assert body["widened_to_series"] == ["Test Queen Definitive"]
    diff = {d["field"]: d["options"] for d in body["differences"]}
    assert diff["watermark"] == ["Crown A Multiple", "Crown B Multiple"]
    v = body["variants"][0]
    assert v["denomination"] == "½d" and v["catalogue_refs"]["SG"] == "30" and v["watermark"] == "Crown A Multiple"
    assert v["colours"] == ["Orange red"] and v["year"] == 1953 and v["url"].endswith("/9001")
    assert body["attribution"].startswith("Catalog information courtesy of Colnect")
    # Nothing was stored by looking
    item = client.get(f"/api/items/{item_id}").json()
    assert item["catalogue_refs"] == {} and "colnect" not in item["field_sources"].values()


def test_differences():
    vs = [colnect._variant(9001, TITLES, ITEMS[9001]), colnect._variant(9002, TITLES, ITEMS[9002])]
    diff = {d["field"]: d["options"] for d in colnect.differences(vs)}
    assert diff["watermark"] == ["Crown A Multiple", "Crown B Multiple"]
    assert "perforation" not in diff and "gum" not in diff  # same on both, so not a question


def test_apply_tags_fields_and_purge_removes_them(client, capi):
    item_id = _new_item(client)
    r = client.post(f"/api/items/{item_id}/colnect/apply", json={"colnect_id": 9001})
    assert r.status_code == 200, r.text
    item = r.json()["item"]
    assert item["catalogue_refs"] == {"Michel": "TL 10X", "Scott": "20", "SG": "30", "Colnect": "9001"}
    assert item["title"] == "Test Queen Definitive ½d orange red" and item["year"] == 1953
    fs = item["field_sources"]
    assert fs["catalogue_refs"] == fs["title"] == fs["year"] == fs["denomination"] == "colnect"
    assert item["country"] == "Great Britain" and fs.get("country") != "colnect"  # user's country kept

    confirmed = client.post(f"/api/items/{item_id}/confirm", json={}).json()
    assert confirmed["status"] == "confirmed"

    from app.db import SessionLocal
    from app.models import CatalogueEntry
    from app.services import provenance
    with SessionLocal() as db:
        assert db.get(CatalogueEntry, confirmed["catalogue_entry_id"]).source == "colnect"
        result = provenance.purge_source(db, "colnect")
    assert result["catalogue_entries_deleted"] >= 1
    after = client.get(f"/api/items/{item_id}").json()
    assert after["catalogue_refs"] == {} and after["title"] == "" and after["status"] == "candidates"
    assert after["country"] == "Great Britain"  # the user's own field survives


def test_lookup_reports_unknown_country_and_unreachable(client, capi, monkeypatch):
    item_id = _new_item(client)
    r = client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Atlantis", "year": 1953})
    assert r.status_code == 502 and "no country matching" in r.json()["detail"]

    def down(request):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(colnect, "ColnectClient", lambda: _ORIGINAL(transport=httpx.MockTransport(down)))
    colnect._cache.clear()
    r = client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Testland", "year": 1953})
    assert r.status_code == 502 and "Couldn't reach Colnect" in r.json()["detail"]


def _new_item(client):
    item_id = upload(client, stamp_png(40), identify="false").json()["id"]
    client.patch(f"/api/items/{item_id}", json={"country": "Great Britain"})
    return item_id


def test_colnect_numbers_reused_by_local_catalogue_stay_tagged(client, monkeypatch):
    """Clause E: Colnect-derived numbers copied into a later identification must stay purgeable."""
    from app.db import SessionLocal
    from app.models import CatalogueEntry
    from app.services import identify
    from tests.test_api import FakeVision

    class Unique(FakeVision):  # a stamp no other test confirms, so only the Colnect entry matches
        def identify(self, jpeg, kind, hints=None):
            r = super().identify(jpeg, kind, hints)
            r["candidates"][0].update({"country": "Testland", "title": "Unique Test Issue 7d violet",
                                       "year": 1961, "denomination": "7d", "catalogue_refs": {}})
            return r

        def read_value(self, jpeg):
            return {"denomination": "7d"}
    monkeypatch.setattr(identify, "get_vision", lambda: Unique())
    with SessionLocal() as db:  # an entry built from a Colnect record
        db.add(CatalogueEntry(country="Testland", issue_name="Unique Test Issue 7d violet",
                              year=1961, denomination="7d", catalogue_refs={"SG": "X999", "Colnect": "123"},
                              source="colnect"))
        db.commit()
    item_id = upload(client, stamp_png(41)).json()["id"]
    item = client.get(f"/api/items/{item_id}").json()
    vision = [c for c in item["candidates"] if c["source"] == "vision"][0]
    assert vision["data"]["catalogue_refs"]["Colnect"] == "123"
    confirmed = client.post(f"/api/items/{item_id}/confirm", json={"candidate_id": vision["id"]}).json()
    assert confirmed["field_sources"]["catalogue_refs"] == "colnect"
    assert confirmed["field_sources"]["title"] == "model"



def test_lookup_without_value_stays_within_the_year(client, capi):
    item_id = _new_item(client)
    body = client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Testland", "year": 1953}).json()
    assert sorted(v["colnect_id"] for v in body["variants"]) == [9001, 9003]
    assert body["widened_to_series"] == []
    assert not any("/series/" in c for c in capi.calls)



def test_repeat_lookup_uses_stored_results(client, capi, monkeypatch):
    from datetime import timedelta
    item_id = _new_item(client)
    ask = {"country": "Testland", "year": 1953, "denomination": "½d"}
    first = client.post(f"/api/items/{item_id}/colnect/lookup", json=ask).json()
    assert first["api_calls"] > 0

    colnect._cache.clear()  # as if the container had restarted: only the database remains
    again = client.post(f"/api/items/{item_id}/colnect/lookup", json=ask).json()
    assert again["api_calls"] == 0 and again["variants"] == first["variants"]

    # A day later the lists (Colnect's filter IDs) must be fetched again, but stamp records are reused
    real_now = colnect._now
    monkeypatch.setattr(colnect, "_now", lambda: real_now() + timedelta(hours=25))
    colnect._cache.clear()
    capi.calls.clear()
    later = client.post(f"/api/items/{item_id}/colnect/lookup", json=ask).json()
    assert later["api_calls"] > 0 and later["variants"] == first["variants"]
    assert any("/list/" in c for c in capi.calls)
    assert not any("/item/" in c for c in capi.calls)

    # Lists are never kept beyond Colnect's 24-hour limit, whatever the setting says
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "colnect_list_cache_hours", 100)
    assert colnect._lifetime("get:/list/cat/stamps/country/5/year/1953") <= timedelta(hours=24)


def test_purge_deletes_stored_colnect_responses(client, capi):
    from app.db import SessionLocal
    from app.models import ColnectCache
    from app.services import provenance
    item_id = _new_item(client)
    client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Testland", "year": 1953, "denomination": "½d"})
    with SessionLocal() as db:
        assert db.query(ColnectCache).count() > 0
        result = provenance.purge_source(db, "colnect")
        assert result["stored_responses_deleted"] > 0
        assert db.query(ColnectCache).count() == 0


def test_daily_limit_stops_new_requests_but_not_stored_answers(client, capi, monkeypatch):
    from app.config import get_settings
    from app.db import SessionLocal
    from app.models import ColnectUsage
    with SessionLocal() as db:
        db.query(ColnectUsage).delete()
        db.commit()
    colnect.clear_stored()
    item_id = _new_item(client)
    ask = {"country": "Testland", "year": 1953, "denomination": "½d"}
    first = client.post(f"/api/items/{item_id}/colnect/lookup", json=ask).json()
    used = first["requests_today"]
    assert used == first["api_calls"] > 0
    assert client.get("/api/colnect/usage").json()["requests_today"] == used

    monkeypatch.setattr(get_settings(), "colnect_daily_limit", used)  # limit now reached
    colnect._cache.clear()
    again = client.post(f"/api/items/{item_id}/colnect/lookup", json=ask)
    assert again.status_code == 200 and again.json()["api_calls"] == 0  # stored answers still work

    other = client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Otherland", "year": 1953})
    assert other.status_code == 502 and "Only 0 Colnect requests left today" in other.json()["detail"]
    assert client.get("/api/colnect/usage").json()["requests_today"] == used  # nothing was sent


def test_lists_kept_forever_only_when_chosen(monkeypatch):
    from datetime import timedelta
    from app.config import get_settings
    key = "get:/list/cat/stamps/country/5/year/1953"
    assert colnect._lifetime(key) <= timedelta(hours=24)  # default respects Colnect's guidance
    assert colnect._lifetime("item:9001") == colnect.FOREVER  # stamp records: until purged
    monkeypatch.setattr(get_settings(), "colnect_list_cache_hours", 0)
    assert colnect._lifetime(key) == colnect.FOREVER


def test_clear_stored_and_purge_endpoints(client, capi):
    item_id = _new_item(client)
    client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Testland", "year": 1953, "denomination": "½d"})
    client.post(f"/api/items/{item_id}/colnect/apply", json={"colnect_id": 9001})
    assert client.get("/api/colnect/usage").json()["stored"]["stamp_records"] > 0

    r = client.post("/api/colnect/clear-stored").json()
    assert r["stored_responses_deleted"] > 0
    assert client.get("/api/colnect/usage").json()["stored"] == {"stamp_records": 0, "lists": 0}
    assert client.get(f"/api/items/{item_id}").json()["catalogue_refs"]["Colnect"] == "9001"  # stamp untouched

    assert client.post("/api/colnect/purge", json={"confirm": "yes"}).status_code == 422
    r = client.post("/api/colnect/purge", json={"confirm": "REMOVE"})
    assert r.status_code == 200 and r.json()["fields_cleared"] >= 1
    assert client.get(f"/api/items/{item_id}").json()["catalogue_refs"] == {}



def _fresh_budget():
    from app.db import SessionLocal
    from app.models import ColnectUsage
    with SessionLocal() as db:
        db.query(ColnectUsage).delete()
        db.commit()
    colnect.clear_stored()


def test_out_of_requests_part_way_returns_partial_results(client, capi, monkeypatch):
    """The year search works, then the budget runs out while widening to the whole series."""
    from app.config import get_settings
    _fresh_budget()
    # countries, years index, year list, field titles, year items = 5; the series index would be the 6th
    monkeypatch.setattr(get_settings(), "colnect_daily_limit", 5)
    item_id = _new_item(client)
    r = client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Testland", "year": 1953, "denomination": "½d"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [v["colnect_id"] for v in body["variants"]] == [9001]  # found in the year search
    assert "stopped early" in body["incomplete"] and "Daily Colnect limit reached" in body["incomplete"]
    assert body["api_calls"] == 5 and body["requests_today"] == 5

    # Next day (fresh budget, same storage): only the missing requests are made, and the list is complete
    from app.db import SessionLocal
    from app.models import ColnectUsage
    with SessionLocal() as db:
        db.query(ColnectUsage).delete()
        db.commit()
    colnect._cache.clear()
    capi.calls.clear()
    body = client.post(f"/api/items/{item_id}/colnect/lookup",
                       json={"country": "Testland", "year": 1953, "denomination": "½d"}).json()
    assert body["incomplete"] == "" and [v["colnect_id"] for v in body["variants"]] == [9001, 9002]
    assert not any("/year/" in c or "/countries/" in c for c in capi.calls)  # those came from storage


def test_network_failure_while_widening_returns_partial(client, capi, monkeypatch):
    _fresh_budget()
    original = capi.__call__

    def flaky(request):
        if "/series/" in request.url.path:
            raise httpx.ReadTimeout("slow")
        return original(request)
    monkeypatch.setattr(colnect, "ColnectClient", lambda: _ORIGINAL(transport=httpx.MockTransport(flaky)))
    item_id = _new_item(client)
    body = client.post(f"/api/items/{item_id}/colnect/lookup",
                       json={"country": "Testland", "year": 1953, "denomination": "½d"}).json()
    assert [v["colnect_id"] for v in body["variants"]] == [9001]
    assert "Couldn't reach Colnect" in body["incomplete"]


def test_refuses_up_front_when_too_few_requests_left(client, capi, monkeypatch):
    from app.config import get_settings
    _fresh_budget()
    monkeypatch.setattr(get_settings(), "colnect_daily_limit", 1)
    item_id = _new_item(client)
    capi.calls.clear()
    r = client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Testland", "year": 1953})
    assert r.status_code == 502 and "Only 1 Colnect request left today" in r.json()["detail"]
    assert capi.calls == []  # the last request wasn't spent on a lookup that couldn't finish



def test_no_wasted_page_requests(client, capi):
    """Known counts mean no request for an empty 'next page'."""
    _fresh_budget()
    item_id = _new_item(client)
    capi.calls.clear()
    client.post(f"/api/items/{item_id}/colnect/lookup", json={"country": "Testland", "year": 1953, "denomination": "½d"})
    assert not any("/page/" in c for c in capi.calls), capi.calls
    lists = [c for c in capi.calls if "/list/" in c]
    assert len(lists) == 2  # the year list and the series list, one request each


def test_differences_lead_with_the_issue_when_it_differs():
    a = colnect._variant(9001, TITLES, ITEMS[9001])
    b = colnect._variant(9002, TITLES, ITEMS[9002])
    b.series = 'Test Queen Definitive - Perforated "OHMS"'
    diff = colnect.differences([a, b])
    assert diff[0]["field"] == "series" and diff[0]["label"] == "Issue"
    assert 'Test Queen Definitive - Perforated "OHMS"' in diff[0]["options"]
