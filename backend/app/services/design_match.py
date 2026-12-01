"""Matching photos by printed design rather than by whole-image similarity.

The perceptual hash in images.py only matches near-identical photos: a different copy of the same
stamp, with its own postmark, background or lighting, won't match. This module compares the
printed design itself:

- ORB keypoints (corners and edges of the engraving/print) matched between two photos, then
  RANSAC keeps only matches consistent with one rotation + scale + shift. Different copies of the
  same design share many such details; different designs share almost none. It's rotation- and
  scale-invariant, so sideways photos and different crops still match.
- A hue histogram of the coloured pixels. Definitives often reuse one design for several values
  in different colours (Wilding ½d orange-red, 1d ultramarine...), so a design match with a
  different colour is reported separately as "same design, different colour".

Measured on real photos while building this (details = RANSAC inliers, colour = histogram
intersection 0..1):
  same stamp, rotated photo        ~1000 details, colour 0.97
  different copies, same value       66-115 details, colour 0.90-0.93
  same design, recoloured           70-1100 details, colour 0.00
  different stamps                    2-24 details, colour 0.00-0.42

Features are cached next to the media files (data/media/features/) so each photo is analysed once.
No downloaded model is needed: this is classical computer vision (OpenCV), CPU only.
"""

import logging
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..config import get_settings

log = logging.getLogger(__name__)

WORK_EDGE = 512        # photos are analysed at this size
N_FEATURES = 2000
RATIO = 0.75           # Lowe's ratio test
# Thresholds; DESIGN_MATCH_MIN_DETAILS and DESIGN_MATCH_SAME_COLOUR in .env override them
MIN_DETAILS = 40       # RANSAC inliers needed to call it the same design
SAME_COLOUR = 0.6      # hue-histogram intersection needed to call it the same colour
COLOURLESS = 0.05      # below this share of coloured pixels, a photo counts as colourless

_orb = cv2.ORB_create(nfeatures=N_FEATURES)
_bf = cv2.BFMatcher(cv2.NORM_HAMMING)


@dataclass
class Features:
    points: np.ndarray        # (n, 2) float32 keypoint positions
    descriptors: np.ndarray   # (n, 32) uint8 ORB descriptors
    hue: np.ndarray           # (36,) float32 normalised hue histogram of coloured pixels
    coloured: float           # share of pixels that are coloured (not white/grey/black)


@dataclass
class Match:
    details: int
    colour: float
    same_colour: bool


def _cache_path(rel_path: str) -> Path:
    root = get_settings().media_root / "features"
    root.mkdir(parents=True, exist_ok=True)
    return root / (Path(rel_path).stem + ".npz")


def compute(abs_image_path: Path) -> Features:
    img = cv2.imread(str(abs_image_path))
    if img is None:
        raise ValueError(f"unreadable image {abs_image_path}")
    scale = WORK_EDGE / max(img.shape[:2])
    img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    grey = cv2.createCLAHE(2.0, (8, 8)).apply(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))  # evens out lighting
    kps, desc = _orb.detectAndCompute(grey, None)
    points = np.float32([k.pt for k in kps]) if kps else np.zeros((0, 2), np.float32)
    if desc is None:
        desc = np.zeros((0, 32), np.uint8)

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 60, 40), (180, 255, 255))  # coloured pixels only
    coloured = float(np.count_nonzero(mask)) / mask.size
    hist = cv2.calcHist([hsv], [0], mask, [36], [0, 180]).ravel().astype(np.float32)
    total = hist.sum()
    hue = hist / total if total else hist
    return Features(points, desc, hue, coloured)


def features_for(rel_path: str) -> Features | None:
    """Features for a stored image, computed once and cached. None if the image can't be read."""
    from . import images
    cache = _cache_path(rel_path)
    if cache.exists():
        try:
            z = np.load(cache)
            return Features(z["points"], z["descriptors"], z["hue"], float(z["coloured"]))
        except Exception:  # noqa: BLE001 - corrupt cache: recompute
            cache.unlink(missing_ok=True)
    try:
        f = compute(images.abs_path(rel_path))
    except (ValueError, cv2.error) as exc:
        log.warning("design features failed for %s: %s", rel_path, exc)
        return None
    np.savez_compressed(cache, points=f.points, descriptors=f.descriptors, hue=f.hue, coloured=f.coloured)
    return f


def delete_cached(*rel_paths: str) -> None:
    for rel in rel_paths:
        _cache_path(rel).unlink(missing_ok=True)


def compare(a: Features, b: Features) -> Match:
    details = 0
    if len(a.descriptors) >= 10 and len(b.descriptors) >= 10:
        pairs = _bf.knnMatch(a.descriptors, b.descriptors, k=2)
        good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < RATIO * n.distance]
        if len(good) >= 8:
            src = a.points[[m.queryIdx for m in good]]
            dst = b.points[[m.trainIdx for m in good]]
            _, mask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=6)
            details = int(mask.sum()) if mask is not None else 0

    if a.coloured < COLOURLESS and b.coloured < COLOURLESS:
        colour = 1.0  # both essentially monochrome (black, grey, sepia photos): colour can't tell them apart
    elif a.coloured < COLOURLESS or b.coloured < COLOURLESS:
        colour = 0.0
    else:
        colour = float(np.minimum(a.hue, b.hue).sum())
    same_colour_at = get_settings().design_match_same_colour or SAME_COLOUR
    return Match(details=details, colour=round(colour, 3), same_colour=colour >= same_colour_at)


def is_same_design(m: Match) -> bool:
    return m.details >= (get_settings().design_match_min_details or MIN_DETAILS)
