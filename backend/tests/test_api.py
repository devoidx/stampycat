import io
import os
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["MEDIA_ROOT"] = f"{_tmp}/media"
os.environ["VISION_PROVIDER"] = "stub"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from app.main import app  # noqa: E402
from app.services import identify  # noqa: E402


def stamp_png(seed: int = 0) -> bytes:
    seed = seed % 15  # keep the drawing coordinates valid
    img = Image.new("RGB", (300, 360), (200, (30 + seed * 40) % 256, 40))
    d = ImageDraw.Draw(img)
    d.ellipse((60 + seed * 10, 80, 240, 260), fill=(240, 230, 200))
    d.rectangle((20, 300, 120 + seed * 30, 340), fill=(20, 20, 20))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class FakeVision:
    last_hints = None
    second_reading = "3p"  # agrees with the candidate below unless a test changes it

    def read_value(self, jpeg):
        return {"denomination": self.second_reading}

    def identify(self, jpeg, kind, hints=None):
        FakeVision.last_hints = hints
        return {
            "kind": kind, "condition_guess": "used", "cancel_description": "Wavy line machine cancel",
            "pack_or_card_number": "",
            "candidates": [{
                "country": "Great Britain", "title": "Machin definitive 3p ultramarine", "year": 1971,
                "denomination": "3p", "catalogue_refs": {"SG": "X855"}, "value_low": 0.05, "value_high": 0.2,
                "confidence": 0.7, "reasoning": "Machin head, decimal 3p",
                "questions": [{"question": "How many phosphor bands?", "options": ["1 centre", "2"],
                               "why": "Separates the varieties"}],
            }],
        }


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(identify, "get_vision", lambda: FakeVision())
    with TestClient(app) as c:
        yield c


def upload(client, data, **form):
    return client.post("/api/items", files={"front": ("s.png", data, "image/png")},
                       data={"kind": "stamp", **form})


def test_full_flow(client):
    album = client.post("/api/albums", json={"name": "GB Machins"}).json()
    r = upload(client, stamp_png(0), album_id=album["id"])
    assert r.status_code == 201, r.text
    item_id = r.json()["id"]

    item = client.get(f"/api/items/{item_id}").json()
    assert item["status"] == "candidates"
    assert item["condition"] == "used"
    assert "Wavy" in item["cancel_notes"]
    cand = item["candidates"][0]
    assert cand["source"] == "vision" and cand["questions"]

    r = client.post(f"/api/items/{item_id}/confirm",
                    json={"candidate_id": cand["id"], "answers": {"How many phosphor bands?": "2"}})
    assert r.status_code == 200, r.text
    item = r.json()
    assert item["status"] == "confirmed" and item["catalogue_entry_id"]
    assert "phosphor bands?: 2" in item["notes"]

    # Thumbnail served
    assert client.get(f"/api/images/{item['images'][0]['id']}?thumb=1").status_code == 200

    # Same image again → local match ranked first, duplicate flagged, reuses catalogue entry
    item2 = client.get(f"/api/items/{upload(client, stamp_png(0)).json()['id']}").json()
    assert item2["candidates"][0]["source"] == "local_match"
    assert item2["possible_duplicate_of"] == item_id
    confirmed2 = client.post(f"/api/items/{item2['id']}/confirm",
                             json={"candidate_id": item2["candidates"][0]["id"]}).json()
    assert confirmed2["catalogue_entry_id"] == item["catalogue_entry_id"]
    # A copy from an earlier confirmation keeps that item's sources, not "previous"
    assert confirmed2["field_sources"]["title"] == "model"

    # Vision candidate for a different image gets enriched from the local catalogue
    item3 = client.get(f"/api/items/{upload(client, stamp_png(3)).json()['id']}").json()
    vision_c = [c for c in item3["candidates"] if c["source"] == "vision"][0]
    assert vision_c["data"].get("matched_from") == "local"

    stats = client.get("/api/stats").json()
    assert stats["items"] == 3 and stats["confirmed"] == 2
    assert stats["by_country"]["Great Britain"] == 2
    assert stats["value_high"] == pytest.approx(0.4)

    albums = client.get("/api/albums").json()
    assert albums[0]["item_count"] == 1

    assert client.delete(f"/api/items/{item3['id']}").status_code == 204
    assert client.get(f"/api/items/{item3['id']}").status_code == 404


def test_rejects_non_image(client):
    r = client.post("/api/items", files={"front": ("x.png", b"not an image", "image/png")})
    assert r.status_code == 422


def test_manual_confirm_requires_fields(client):
    item_id = upload(client, stamp_png(1), identify="false").json()["id"]
    assert client.post(f"/api/items/{item_id}/confirm", json={}).status_code == 422
    r = client.post(f"/api/items/{item_id}/confirm",
                    json={"overrides": {"country": "Canada", "title": "Maple leaf 1c", "value_low": 0.1}})
    assert r.status_code == 200
    assert r.json()["value_source"] == "manual"


def test_vision_failure_marks_failed(client, monkeypatch):
    from app.services.vision import VisionError

    class Broken:
        def identify(self, jpeg, kind, hints=None):
            raise VisionError("boom")

    monkeypatch.setattr(identify, "get_vision", lambda: Broken())
    item_id = upload(client, stamp_png(2)).json()["id"]
    item = client.get(f"/api/items/{item_id}").json()
    assert item["status"] == "failed" and "boom" in item["error"]


def test_clean_questions_drops_template_echo():
    from app.services.identify import _clean_questions
    qs = [
        {"question": "what the collector should check", "options": ["a", "b"], "why": "x"},
        {"question": "How many phosphor bands?", "options": ["a", "b"], "why": "varieties"},
        {"question": "Watermark?", "options": ["none", "multiple crowns"], "why": "dates the printing"},
        "junk",
    ]
    out = _clean_questions(qs)
    assert [q["question"] for q in out] == ["How many phosphor bands?", "Watermark?"]
    assert out[0]["options"] == []  # single-letter options removed, falls back to free text
    assert out[1]["options"] == ["none", "multiple crowns"]


def test_prompt_renders():
    from app.services.vision import _prompt
    p = _prompt("stamp")
    assert "Machin" in p and "observations" in p and "{" not in p.split("FDC address")[0].split("e.g.")[0][-5:]


def test_reidentify_with_corrections(client):
    item_id = upload(client, stamp_png(4)).json()["id"]
    r = client.post(f"/api/items/{item_id}/identify?use_hints=true",
                    json={"denomination": "½d", "year": 1953, "country": "Great Britain"})
    assert r.status_code == 200, r.text
    assert FakeVision.last_hints == {"country": "Great Britain", "denomination": "½d", "year": 1953}
    item = client.get(f"/api/items/{item_id}").json()
    vision = [c for c in item["candidates"] if c["source"] == "vision"][0]
    # The fake model says 3p / 1971; the user's confirmed facts must override it
    assert vision["data"]["denomination"] == "½d" and vision["data"]["year"] == 1953
    assert item["denomination"] == "½d"  # corrections were saved on the item

    # Plain re-identify sends no hints
    client.post(f"/api/items/{item_id}/identify")
    assert FakeVision.last_hints is None


def test_prompt_includes_hints():
    from app.services.vision import _prompt
    p = _prompt("stamp", {"denomination": "2/6"})
    assert "CONFIRMED" in p and "- denomination: 2/6" in p
    assert "CONFIRMED" not in _prompt("stamp")


def test_manual_rotate(client):
    item = upload(client, stamp_png(0), identify="false").json()
    img = item["images"][0]
    assert (img["width"], img["height"]) == (300, 360)
    r = client.post(f"/api/images/{img['id']}/rotate?degrees=90")
    assert r.status_code == 200, r.text
    new = r.json()["images"][0]
    assert (new["width"], new["height"]) == (360, 300)
    assert new["v"] != img["v"]
    assert client.get(f"/api/images/{img['id']}").status_code == 200
    assert client.post(f"/api/images/{img['id']}/rotate?degrees=45").status_code == 422


def test_rotation_is_suggested_not_applied(client, monkeypatch):
    class Sideways(FakeVision):
        def identify(self, jpeg, kind, hints=None):
            return {**super().identify(jpeg, kind, hints), "rotation": 270}

    monkeypatch.setattr(identify, "get_vision", lambda: Sideways())
    item = client.get(f"/api/items/{upload(client, stamp_png(5)).json()['id']}").json()
    img = item["images"][0]
    assert (img["width"], img["height"]) == (300, 360)  # photo untouched
    vision = [c for c in item["candidates"] if c["source"] == "vision"][0]
    assert vision["data"]["suggested_rotation"] == 270

    # Accepting it (rotating the front) clears the suggestion
    item = client.post(f"/api/images/{img['id']}/rotate?degrees=270").json()
    assert (item["images"][0]["width"], item["images"][0]["height"]) == (360, 300)
    assert all("suggested_rotation" not in c["data"] for c in item["candidates"])

    # Dismissing clears it without touching the photo
    item = client.get(f"/api/items/{upload(client, stamp_png(6)).json()['id']}").json()
    item = client.post(f"/api/items/{item['id']}/dismiss-rotation").json()
    assert all("suggested_rotation" not in c["data"] for c in item["candidates"])
    assert (item["images"][0]["width"], item["images"][0]["height"]) == (300, 360)


def test_auto_rotate_when_enabled(client, monkeypatch):
    from app.config import get_settings

    class Sideways(FakeVision):
        def identify(self, jpeg, kind, hints=None):
            return {**super().identify(jpeg, kind, hints), "rotation": 90}

    monkeypatch.setattr(identify, "get_vision", lambda: Sideways())
    monkeypatch.setattr(get_settings(), "auto_rotate", True)
    item = client.get(f"/api/items/{upload(client, stamp_png(7)).json()['id']}").json()
    assert (item["images"][0]["width"], item["images"][0]["height"]) == (360, 300)
    vision = [c for c in item["candidates"] if c["source"] == "vision"][0]
    assert vision["data"]["auto_rotated"] == 90


def test_provenance_model_then_user_correction(client):
    item_id = upload(client, stamp_png(6)).json()["id"]
    item = client.get(f"/api/items/{item_id}").json()
    # identification guessed condition and cancel
    assert item["field_sources"] == {"condition": "model", "cancel_notes": "model"}
    cand = [c for c in item["candidates"] if c["source"] == "vision"][0]

    item = client.post(f"/api/items/{item_id}/confirm",
                       json={"candidate_id": cand["id"], "overrides": {"year": 1972}}).json()
    fs = item["field_sources"]
    assert fs["country"] == fs["title"] == fs["denomination"] == fs["value"] == "model"
    assert fs["year"] == "user"  # overridden at confirm

    # Sending unchanged values (the UI posts the whole form) must not claim them as the user's
    item = client.patch(f"/api/items/{item_id}", json={"country": item["country"], "notes": "x"}).json()
    assert item["field_sources"]["country"] == "model"


def test_provenance_hints_are_user(client):
    item_id = upload(client, stamp_png(7), identify="false").json()["id"]
    client.post(f"/api/items/{item_id}/identify?use_hints=true", json={"denomination": "½d"})
    item = client.get(f"/api/items/{item_id}").json()
    cand = [c for c in item["candidates"] if c["source"] == "vision"][0]
    item = client.post(f"/api/items/{item_id}/confirm", json={"candidate_id": cand["id"]}).json()
    assert item["field_sources"]["denomination"] == "user"
    assert item["field_sources"]["title"] == "model"


def test_purge_clears_only_that_source(client):
    from app.db import SessionLocal
    from app.models import CatalogueEntry, Item
    from app.services import provenance

    item_id = upload(client, stamp_png(8), identify="false").json()["id"]
    client.post(f"/api/items/{item_id}/confirm",
                json={"overrides": {"country": "Canada", "title": "Jubilee $2", "year": 1897}})
    with SessionLocal() as db:
        item = db.get(Item, item_id)
        # pretend Colnect supplied the catalogue numbers and a catalogue entry
        item.catalogue_refs = {"SG": "140"}
        provenance.mark(item, ["catalogue_refs"], provenance.COLNECT)
        entry = CatalogueEntry(country="Canada", issue_name="Jubilee $2", source="colnect")
        db.add(entry)
        db.flush()
        item.catalogue_entry_id = entry.id
        db.commit()

        result = provenance.purge_source(db, provenance.COLNECT)
        assert {k: result[k] for k in ("items_changed", "fields_cleared", "catalogue_entries_deleted")} == \
            {"items_changed": 1, "fields_cleared": 1, "catalogue_entries_deleted": 1}

    item = client.get(f"/api/items/{item_id}").json()
    assert item["catalogue_refs"] == {} and "catalogue_refs" not in item["field_sources"]
    assert item["catalogue_entry_id"] is None
    assert item["title"] == "Jubilee $2" and item["field_sources"]["title"] == "user"  # untouched
    assert item["status"] == "confirmed"


def test_purge_unconfirms_items_that_lose_identity(client):
    from app.db import SessionLocal
    from app.models import Item
    from app.services import provenance

    item_id = upload(client, stamp_png(9), identify="false").json()["id"]
    client.post(f"/api/items/{item_id}/confirm", json={"overrides": {"country": "USA", "title": "X"}})
    with SessionLocal() as db:
        item = db.get(Item, item_id)
        provenance.mark(item, ["title"], provenance.COLNECT)
        db.commit()
        provenance.purge_source(db, provenance.COLNECT)
    item = client.get(f"/api/items/{item_id}").json()
    assert item["title"] == "" and item["status"] == "candidates"


@pytest.mark.parametrize("said,stored", [("mnh", "unused"), ("mounted_mint", "unused"), ("fine_used", "used"),
                                         ("cto", "cto"), ("nonsense", "unknown")])
def test_model_condition_limited_to_photo(client, monkeypatch, said, stored):
    class Says(FakeVision):
        def identify(self, jpeg, kind, hints=None):
            return {**super().identify(jpeg, kind, hints), "condition_guess": said}

    monkeypatch.setattr(identify, "get_vision", lambda: Says())
    item = client.get(f"/api/items/{upload(client, stamp_png(10)).json()['id']}").json()
    assert item["condition"] == stored
    if stored != "unknown":
        assert item["field_sources"]["condition"] == "model"


def test_prompt_condition_rules():
    from app.services.vision import _prompt
    p = _prompt("stamp")
    assert '"unknown", "used", "unused", "cto"' in p and "never claim mint-never-hinged" in p


def test_user_can_still_set_mnh(client):
    item_id = upload(client, stamp_png(11), identify="false").json()["id"]
    r = client.patch(f"/api/items/{item_id}", json={"condition": "mnh"})
    assert r.status_code == 200 and r.json()["field_sources"]["condition"] == "user"


def _pdf_text(content: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(content)).pages)


def _confirmed(client, seed, **fields):
    item_id = upload(client, stamp_png(seed), identify="false").json()["id"]
    r = client.post(f"/api/items/{item_id}/confirm", json={"overrides": fields})
    assert r.status_code == 200, r.text
    return r.json()


def test_pdf_album(client):
    album = client.post("/api/albums", json={"name": "Commonwealth"}).json()
    _confirmed(client, 12, country="Canada", title="Diamond Jubilee $2", year=1897, denomination="$2",
               condition="used", value_low=150, value_high=250, album_id=album["id"])
    _confirmed(client, 13, country="Great Britain", title="Wilding ½d orange-red", year=1953,
               denomination="½d", condition="mnh", catalogue_refs={"SG": "515"})
    upload(client, stamp_png(14), identify="false")  # unconfirmed: left out by default

    r = client.get("/api/export/album.pdf")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
    assert "attachment" in r.headers["content-disposition"]
    text = _pdf_text(r.content)
    assert "Diamond Jubilee $2" in text and "Wilding ½d orange-red" in text
    assert "SG 515" in text and "MNH" in text and "1897" in text
    assert "Unidentified" not in text
    assert "£" not in text  # no values unless asked
    assert "Colnect" not in text  # no Colnect data, so no attribution
    assert text.index("Commonwealth") < text.index("Unfiled")  # named albums before Unfiled

    text = _pdf_text(client.get("/api/export/album.pdf?include_values=true&include_unconfirmed=true").content)
    assert "~£150.00–£250.00" in text and "Unidentified stamp" in text and "Rough value" in text

    text = _pdf_text(client.get(f"/api/export/album.pdf?album_id={album['id']}").content)
    assert "Diamond Jubilee" in text and "Wilding" not in text

    assert client.get("/api/export/album.pdf?album_id=99999").status_code == 404


def test_pdf_empty_and_colnect_attribution(client):
    assert "No items match" in _pdf_text(client.get("/api/export/album.pdf?country=Atlantis").content)

    from app.db import SessionLocal
    from app.models import Item
    from app.services import provenance
    item = _confirmed(client, 15, country="New Zealand", title="Kiwi 1c", year=1967, denomination="1c")
    with SessionLocal() as db:
        provenance.mark(db.get(Item, item["id"]), ["catalogue_refs"], provenance.COLNECT)
        db.commit()
    text = _pdf_text(client.get("/api/export/album.pdf?country=New Zealand").content)
    assert "Catalog information courtesy of Colnect, an online collectors community." in text


def test_pdf_options(client):
    from pypdf import PdfReader
    album = client.post("/api/albums", json={"name": "Options test"}).json()
    for seed, t in ((16, "Alpha"), (17, "Beta"), (18, "Gamma"), (19, "Delta"), (20, "Epsilon")):
        _confirmed(client, seed, country="Australia", title=t, year=1960, denomination="5d",
                   condition="used", notes="Plate flaw top left" if t == "Alpha" else "",
                   catalogue_refs={"SG": "300"}, album_id=album["id"])
    base = f"/api/export/album.pdf?album_id={album['id']}"

    page = PdfReader(io.BytesIO(client.get(base + "&page_size=letter&orientation=landscape").content)).pages[0]
    w, h = float(page.mediabox.width), float(page.mediabox.height)
    assert (round(w), round(h)) == (792, 612)  # US Letter landscape, in points

    text = _pdf_text(client.get(base + "&show_refs=false&show_condition=false&show_notes=true"
                                       "&title=My%20Aussies&cover=false").content)
    assert "SG 300" not in text and "Used" not in text and "Plate flaw top left" in text
    assert "My Aussies" in text and "5 items from" not in text  # no cover page

    reader = PdfReader(io.BytesIO(client.get(base + "&cover=false&per_row=5").content))
    assert len(reader.pages) == 1  # five in one row, no cover

    assert client.get(base + "&album_look=true").status_code == 200
    assert client.get(base + "&group_by=country").status_code == 200
    assert client.get(base + "&per_row=7").status_code == 422
    assert client.get(base + "&page_size=a3").status_code == 422


def test_prompt_denomination_reading_rules():
    from app.services.vision import _prompt
    p = _prompt("stamp")
    assert 'never "1d 1/2"' in p and '"2/6" is 2s 6d' in p



def _photo_bytes(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def test_design_matching_end_to_end(client, monkeypatch):
    from tests.test_design_match import design, photograph

    class Silent(FakeVision):  # no AI candidates, so only matches show
        def identify(self, jpeg, kind, hints=None):
            return {**super().identify(jpeg, kind, hints), "candidates": []}

    monkeypatch.setattr(identify, "get_vision", lambda: Silent())
    first = upload(client, _photo_bytes(photograph(design(101), seed=1))).json()["id"]
    client.post(f"/api/items/{first}/confirm",
                json={"overrides": {"country": "Great Britain", "title": "Wilding ½d orange-red", "year": 1953,
                                    "denomination": "½d"}})

    # A different copy of the same stamp: different postmark, background, rotation
    copy = client.get(f"/api/items/{upload(client, _photo_bytes(photograph(design(101), seed=2, rotate=90, background=(190, 190, 180)))).json()['id']}").json()
    top = copy["candidates"][0]
    assert top["source"] == "local_match" and "Same printed design" in top["data"]["reasoning"]
    assert top["data"]["denomination"] == "½d" and top["data"]["matched_item_id"] == first
    assert copy["possible_duplicate_of"] == first
    confirmed = client.post(f"/api/items/{copy['id']}/confirm", json={"candidate_id": top["id"]}).json()
    assert confirmed["title"] == "Wilding ½d orange-red"

    # Same design in another colour: reported as the same series, and can't be confirmed as it
    blue = client.get(f"/api/items/{upload(client, _photo_bytes(photograph(design(101, colour=(40, 60, 190)), seed=3))).json()['id']}").json()
    assert [c["source"] for c in blue["candidates"]] == ["design_match"]
    assert "different colour" in blue["candidates"][0]["data"]["reasoning"]
    assert blue["possible_duplicate_of"] is None
    r = client.post(f"/api/items/{blue['id']}/confirm", json={"candidate_id": blue["candidates"][0]["id"]})
    assert r.status_code == 422

    # An unrelated design matches nothing
    other = client.get(f"/api/items/{upload(client, _photo_bytes(photograph(design(202), seed=4))).json()['id']}").json()
    assert other["candidates"] == []


def _vision_cand(item):
    return [c for c in item["candidates"] if c["source"] == "vision"][0]


def test_value_check_agree_and_disagree(client, monkeypatch):
    item = client.get(f"/api/items/{upload(client, stamp_png(21)).json()['id']}").json()
    assert _vision_cand(item)["data"]["value_check"] == {"readings": ["3p"], "agree": True, "count": 4}

    class Unsure(FakeVision):  # the three extra readings: two agree with the first, one doesn't
        def __init__(self):
            self.answers = iter(["3p", "5p", "3 p"])

        def read_value(self, jpeg):
            return {"denomination": next(self.answers)}
    monkeypatch.setattr(identify, "get_vision", lambda: Unsure())
    item = client.get(f"/api/items/{upload(client, stamp_png(22)).json()['id']}").json()
    assert _vision_cand(item)["data"]["value_check"] == {"readings": ["3p", "5p"], "agree": False, "count": 4}

    class Blank(FakeVision):
        second_reading = ""
    monkeypatch.setattr(identify, "get_vision", lambda: Blank())
    item = client.get(f"/api/items/{upload(client, stamp_png(23)).json()['id']}").json()
    assert _vision_cand(item)["data"]["value_check"]["agree"] is None


def test_value_check_skipped_when_user_gave_value_or_disabled(client, monkeypatch):
    calls = []

    class Counting(FakeVision):
        def read_value(self, jpeg):
            calls.append(1)
            return {"denomination": "9p"}
    monkeypatch.setattr(identify, "get_vision", lambda: Counting())
    item_id = upload(client, stamp_png(24), identify="false").json()["id"]
    client.post(f"/api/items/{item_id}/identify?use_hints=true", json={"denomination": "½d"})
    assert calls == []  # the user's value is a fact; no point second-guessing it

    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "value_check", False)
    item = client.get(f"/api/items/{upload(client, stamp_png(25)).json()['id']}").json()
    assert calls == [] and "value_check" not in _vision_cand(item)["data"]


def test_value_check_survives_model_failure(client, monkeypatch):
    from app.services.vision import VisionError

    class Flaky(FakeVision):
        def read_value(self, jpeg):
            raise VisionError("timeout")
    monkeypatch.setattr(identify, "get_vision", lambda: Flaky())
    item = client.get(f"/api/items/{upload(client, stamp_png(26)).json()['id']}").json()
    assert item["status"] == "candidates" and "value_check" not in _vision_cand(item)["data"]


@pytest.mark.parametrize("a,b,same", [("½d", "1/2d", True), ("1/2 d", "½D", True), ("2 CENTS", "2c", True),
                                      ("1½d", "½d", False), ("2/6", "2½", False), ("$2", "$2.", True)])
def test_normalise_value(a, b, same):
    from app.services.vision import normalise_value
    assert (normalise_value(a) == normalise_value(b)) is same
