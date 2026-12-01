"""Image storage, thumbnails and perceptual hashing."""

import io
import uuid
from dataclasses import dataclass
from pathlib import Path

import imagehash
from PIL import Image as PILImage
from PIL import ImageOps

from ..config import get_settings

THUMB_MAX_EDGE = 400


@dataclass
class StoredImage:
    path: str
    thumb_path: str
    phash: str
    width: int
    height: int


def _media_root() -> Path:
    root = get_settings().media_root
    (root / "originals").mkdir(parents=True, exist_ok=True)
    (root / "thumbs").mkdir(parents=True, exist_ok=True)
    return root


def store_upload(data: bytes) -> StoredImage:
    """Normalise orientation, store a JPEG original + thumbnail, compute pHash."""
    try:
        img = PILImage.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception as exc:  # noqa: BLE001 - Pillow raises a zoo of types
        raise ValueError(f"Not a readable image: {exc}") from exc

    root = _media_root()
    name = f"{uuid.uuid4().hex}.jpg"
    orig_rel = f"originals/{name}"
    thumb_rel = f"thumbs/{name}"

    img.save(root / orig_rel, "JPEG", quality=92)
    thumb = img.copy()
    thumb.thumbnail((THUMB_MAX_EDGE, THUMB_MAX_EDGE))
    thumb.save(root / thumb_rel, "JPEG", quality=85)

    return StoredImage(
        path=orig_rel,
        thumb_path=thumb_rel,
        phash=str(imagehash.phash(img)),
        width=img.width,
        height=img.height,
    )


def work_jpeg(rel_path: str, rotate_cw: int = 0) -> bytes:
    """Downscaled JPEG bytes for the vision model, optionally rotated clockwise (not stored)."""
    img = PILImage.open(_media_root() / rel_path)
    if rotate_cw:
        img = img.rotate(-rotate_cw, expand=True)
    edge = get_settings().vision_max_edge
    img.thumbnail((edge, edge))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def abs_path(rel_path: str) -> Path:
    return _media_root() / rel_path


def delete_files(*rel_paths: str) -> None:
    from .design_match import delete_cached  # local import: design_match imports this module
    for rel in rel_paths:
        (get_settings().media_root / rel).unlink(missing_ok=True)
    delete_cached(*rel_paths)


def hamming(a: str, b: str) -> int:
    return imagehash.hex_to_hash(a) - imagehash.hex_to_hash(b)


def rotate_stored(path: str, thumb_path: str, degrees_cw: int) -> StoredImage:
    """Rotate a stored original clockwise, write it under a new name with a fresh thumbnail and
    pHash, and delete the old files."""
    if degrees_cw % 360 not in (90, 180, 270):
        raise ValueError("degrees must be 90, 180 or 270")
    img = PILImage.open(_media_root() / path)
    img.load()
    rotated = img.rotate(-degrees_cw, expand=True)  # PIL rotates counter-clockwise
    buf = io.BytesIO()
    rotated.save(buf, "JPEG", quality=92)
    stored = store_upload(buf.getvalue())
    delete_files(path, thumb_path)
    return stored
