"""Design matching on synthetic stamps.

A "design" is a deterministic engraving-like pattern (seeded). A "copy" re-photographs it with a
different background, a postmark, rotation, scale, lighting and noise, like two copies of the same
stamp photographed on different days.
"""

import io
import math
import random

import pytest
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

from app.services import design_match


def design(seed: int, colour=(205, 80, 40), size=(300, 360)) -> Image.Image:
    rnd = random.Random(seed)
    img = Image.new("RGB", size, (245, 240, 230))
    d = ImageDraw.Draw(img)
    d.rectangle((14, 14, size[0] - 14, size[1] - 14), fill=colour)
    for _ in range(140):  # engraving-like strokes and ornaments
        x, y = rnd.randint(20, size[0] - 20), rnd.randint(20, size[1] - 20)
        kind = rnd.random()
        tone = (250, 245, 235) if rnd.random() < 0.6 else (40, 30, 30)
        if kind < 0.4:
            d.line((x, y, x + rnd.randint(-40, 40), y + rnd.randint(-40, 40)), fill=tone, width=rnd.randint(1, 3))
        elif kind < 0.7:
            r = rnd.randint(3, 12)
            d.ellipse((x - r, y - r, x + r, y + r), outline=tone, width=2)
        else:
            d.rectangle((x, y, x + rnd.randint(4, 18), y + rnd.randint(4, 18)), outline=tone, width=2)
    for i in range(0, size[0], 12):  # perforation teeth
        d.ellipse((i, -5, i + 8, 5), fill=(30, 30, 30))
        d.ellipse((i, size[1] - 5, i + 8, size[1] + 5), fill=(30, 30, 30))
    return img


def photograph(stamp: Image.Image, seed: int, rotate=0, background=(20, 20, 25), scale=1.0) -> Image.Image:
    rnd = random.Random(seed)
    stamp = stamp.copy()
    d = ImageDraw.Draw(stamp)
    cx, cy = rnd.randint(40, 120), rnd.randint(60, 200)  # postmark: concentric arcs and wavy lines
    for r in (30, 38):
        d.arc((cx - r, cy - r, cx + r, cy + r), 0, 300, fill=(30, 30, 30), width=3)
    for k in range(3):
        y = cy + 50 + k * 10
        d.line([(x, y + 4 * math.sin(x / 7)) for x in range(cx, min(cx + 160, stamp.width), 4)], fill=(40, 40, 40), width=2)
    stamp = stamp.resize((int(stamp.width * scale), int(stamp.height * scale)))
    canvas = Image.new("RGB", (stamp.width + 120, stamp.height + 100), background)
    canvas.paste(stamp, (rnd.randint(20, 100), rnd.randint(20, 80)))
    canvas = canvas.rotate(rotate, expand=True, fillcolor=background)
    canvas = ImageEnhance.Brightness(canvas).enhance(rnd.uniform(0.8, 1.15))
    return canvas.filter(ImageFilter.GaussianBlur(0.6))


def feats(img: Image.Image, tmp_path, name: str):
    p = tmp_path / f"{name}.jpg"
    img.save(p, "JPEG", quality=88)
    return design_match.compute(p)


def test_same_design_different_copies_match(tmp_path):
    a = feats(photograph(design(1), seed=10), tmp_path, "a")
    b = feats(photograph(design(1), seed=11, rotate=90, background=(200, 200, 190), scale=0.8), tmp_path, "b")
    m = design_match.compare(a, b)
    assert design_match.is_same_design(m) and m.same_colour, m


def test_different_designs_do_not_match(tmp_path):
    a = feats(photograph(design(1), seed=10), tmp_path, "a")
    for other in (2, 3, 4):
        m = design_match.compare(a, feats(photograph(design(other), seed=12), tmp_path, f"o{other}"))
        assert not design_match.is_same_design(m), (other, m)


def test_same_design_other_colour_is_flagged_not_matched(tmp_path):
    orange = feats(photograph(design(1, colour=(205, 80, 40)), seed=10), tmp_path, "orange")
    blue = feats(photograph(design(1, colour=(40, 60, 190)), seed=13), tmp_path, "blue")
    m = design_match.compare(orange, blue)
    assert design_match.is_same_design(m) and not m.same_colour, m


def test_monochrome_photos_compare_on_design_only(tmp_path):
    grey = (110, 110, 110)
    a = feats(photograph(design(5, colour=grey), seed=1).convert("L").convert("RGB"), tmp_path, "g1")
    b = feats(photograph(design(5, colour=grey), seed=2, rotate=180).convert("L").convert("RGB"), tmp_path, "g2")
    m = design_match.compare(a, b)
    assert design_match.is_same_design(m) and m.same_colour, m


def test_cache_round_trip_and_cleanup(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.services import images
    monkeypatch.setattr(get_settings(), "media_root", tmp_path)
    buf = io.BytesIO()
    photograph(design(7), seed=3).save(buf, "PNG")
    stored = images.store_upload(buf.getvalue())
    f1 = design_match.features_for(stored.path)
    cache = tmp_path / "features" / (stored.path.split("/")[-1].rsplit(".", 1)[0] + ".npz")
    assert cache.exists()
    f2 = design_match.features_for(stored.path)  # from cache
    assert (f1.descriptors == f2.descriptors).all()
    images.delete_files(stored.path, stored.thumb_path)
    assert not cache.exists()
