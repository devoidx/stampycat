from tests.test_api import client, stamp_png, upload  # noqa: F401 - sets up the test app and DB first


def _confirm(client, seed, **fields):
    item_id = upload(client, stamp_png(seed), identify="false").json()["id"]
    r = client.post(f"/api/items/{item_id}/confirm", json={"overrides": fields})
    assert r.status_code == 200, r.text
    return r.json()


ROYAL_VISIT = dict(country="Canada", title="Royal Visit 1939 2c", year=1939, denomination="2c")


def test_copies_share_one_entry_and_are_counted(client):
    a = _confirm(client, 50, **ROYAL_VISIT)
    b = _confirm(client, 51, **{**ROYAL_VISIT, "title": "royal visit 1939  2C", "denomination": "2 cents"})
    assert a["catalogue_entry_id"] == b["catalogue_entry_id"]  # same variety despite spelling
    assert b["owned"]["count"] == 1 and b["owned"]["items"][0]["id"] == a["id"]
    c = _confirm(client, 52, **ROYAL_VISIT, quantity=3)
    again = client.get(f"/api/items/{a['id']}").json()
    assert again["owned"]["count"] == 4  # b (1) + c (quantity 3), not counting itself
    assert {i["id"] for i in again["owned"]["items"]} == {b["id"], c["id"]}


def test_same_colnect_id_shares_entry_even_if_titles_differ(client):
    a = _confirm(client, 53, country="Testland", title="Queen definitive ½d", year=1953, denomination="½d",
                 catalogue_refs={"Colnect": "777"})
    b = _confirm(client, 54, country="Testland", title="Wilding half penny", year=1953, denomination="½d",
                 catalogue_refs={"Colnect": "777"})
    assert a["catalogue_entry_id"] == b["catalogue_entry_id"]


def test_different_varieties_get_separate_entries(client):
    a = _confirm(client, 55, country="Testland", title="Queen definitive ½d", year=1953, denomination="½d")
    b = _confirm(client, 56, country="Testland", title="Queen definitive ½d", year=1955, denomination="½d")
    assert a["catalogue_entry_id"] != b["catalogue_entry_id"]


def test_matches_and_same_as_this_one(client):
    first = _confirm(client, 57, country="Canada", title="Mufti 2c brown", year=1937, denomination="2c",
                     catalogue_refs={"SG": "358"})
    new_id = upload(client, stamp_png(58), identify="false").json()["id"]
    hits = client.get(f"/api/items/{new_id}/catalogue-matches",
                      params={"country": "canada", "denomination": "2 CENTS", "year": 1939}).json()
    titles = [h["title"] for h in hits]
    assert "Royal Visit 1939 2c" in titles and "Mufti 2c brown" in titles  # same country and value
    assert titles.index("Royal Visit 1939 2c") < titles.index("Mufti 2c brown")  # nearest year first
    mufti = next(h for h in hits if h["title"] == "Mufti 2c brown")
    assert mufti["owned"]["count"] == 1

    item = client.post(f"/api/items/{new_id}/catalogue/apply", json={"entry_id": mufti["entry_id"]}).json()
    assert item["title"] == "Mufti 2c brown" and item["catalogue_refs"] == {"SG": "358"}
    assert item["field_sources"]["title"] == "previous"
    confirmed = client.post(f"/api/items/{new_id}/confirm", json={}).json()
    assert confirmed["catalogue_entry_id"] == first["catalogue_entry_id"]
    assert confirmed["owned"]["count"] == 1


def test_colnect_entry_copied_stays_colnect(client):
    from app.db import SessionLocal
    from app.models import CatalogueEntry
    a = _confirm(client, 59, country="Otherland", title="Bird 5c", year=1960, denomination="5c")
    with SessionLocal() as db:
        db.get(CatalogueEntry, a["catalogue_entry_id"]).source = "colnect"
        db.commit()
    new_id = upload(client, stamp_png(60), identify="false").json()["id"]
    item = client.post(f"/api/items/{new_id}/catalogue/apply", json={"entry_id": a["catalogue_entry_id"]}).json()
    assert set(item["field_sources"].values()) == {"colnect"}


def test_reidentified_item_does_not_keep_old_entry(client):
    a = _confirm(client, 61, country="Otherland", title="Bird 5c", year=1961, denomination="5c")
    edited = client.post(f"/api/items/{a['id']}/confirm",
                         json={"overrides": {"title": "Fish 7c", "denomination": "7c"}}).json()
    assert edited["catalogue_entry_id"] != a["catalogue_entry_id"]
