"""Vision-model identification.

The model is asked for *candidates plus the questions a photo cannot answer* (perf gauge,
watermark, phosphor, plate number...), not for a single confident answer. Catalogue numbers
it returns are treated as suggestions: models routinely invent plausible SG/Scott numbers.
"""

import base64
import json
import logging
import re
from typing import Protocol

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)


class VisionError(RuntimeError):
    pass


PROMPT = """You are an expert philatelist helping catalogue a personal collection.
The collector mainly collects: {countries}.
The user says this item is a: {kind}.

Work in this order:
1. OBSERVE: read every piece of printed text (country name, currency, value, inscriptions) and
   describe the portrait or design style. Write this in "observations" BEFORE deciding anything.
2. IDENTIFY: only then propose candidates that are consistent with every observation.

Reference cues (use them, they are reliable):
- Great Britain stamps carry NO country name, only the monarch's head.
- GB currency: values in "d" (pence) or "s" (shillings) are pre-decimal, so issued before
  15 Feb 1971. Values in "p" are decimal, 1971 or later. "1st"/"2nd" with no value are 1989 or later.
- Reading pre-decimal values (GB and Commonwealth):
  * Numbers printed one ABOVE the other are a fraction: a small 1 over a 2 is ½, so it reads
    "½d", never "1d 1/2" or "1d". Likewise 1½d, 2½d, 4½d: a whole number, then a stacked ½.
  * A slash between two numbers is shillings/pence, not a fraction: "2/6" is 2s 6d (two shillings
    and sixpence), "1/3" is 1s 3d. Write the denomination exactly as printed, e.g. "2/6".
  * The same value is often printed in two corners; read both and make sure they agree.
- GB Queen Elizabeth II definitives:
  * Wilding series (1952-1967): photographic portrait of the young Queen inside an ornate printed
    frame with floral emblems (rose, thistle, shamrock, daffodil). Values in d or s.
  * Machin series (1967 onward): plain sculpted profile facing left on a solid single-colour
    background, value in a corner, no other text. Pre-decimal Machins (values in d) are 1967-1970.
- Earlier GB monarchs by portrait: Victoria (1840-1901), Edward VII (1902-1910),
  George V (1911-1936), Edward VIII (1936), George VI (1937-1952).
- GB definitive vs special issue: in a definitive (Wilding, Machin) the portrait IS the design.
  A GB stamp showing a picture or scene with a SMALL Queen's head (often a silhouette) in a corner
  is a special/commemorative issue, not a definitive. Name the set (e.g. a landscapes, birds or
  anniversary issue) and its own year; do not call it a Machin or Wilding.
- Dating GB special issues by the Queen's head: from 1966 onward they show a small plain
  silhouette (cameo) of the Queen's head; from 1953 to 1965 they show a photographic portrait of
  the Queen instead. So a GB special issue with a silhouette head is 1966 or later.
- If you do not actually know the exact year of an issue, give your best estimate within the range
  these cues allow, say in "reasoning" that it is an estimate, and keep confidence below 0.6.
- Text printed on an album page or mount around the stamp may describe it; use it as evidence
  but check it against the stamp itself.
- Canada, USA, Australia and New Zealand stamps print the country name; read it.

Return ONLY a JSON object with these keys:
- "observations": string, what you can actually see (text, currency, portrait style, colour, perforations, postmark).
- "kind": one of {kinds}.
- "condition_guess": one of "unknown", "used", "unused", "cto". Judge only what the front shows:
  "used" if any postmark or cancellation is visible; "unused" if none is; "cto" only for a neat,
  complete cancel on a stamp that otherwise looks unused; "unknown" if you cannot tell. You cannot
  see gum or hinge marks, so never claim mint-never-hinged.
- "cancel_description": postmark text and type if visible, otherwise "".
- "pack_or_card_number": pack or PHQ card number if visible, otherwise "".
- "rotation": degrees to rotate the image CLOCKWISE so the stamp's design and text read upright:
  0, 90, 180 or 270. Judge by the stamp (portrait, lettering), not by any album page around it.
- "candidates": a list of 1 to 3 objects, most likely first, each with:
  - "country": issuing country ("Great Britain" for UK issues)
  - "title": series or set name and the specific stamp, e.g. "Machin definitive 3d violet"
  - "year": the first year of issue for THIS stamp, as an integer
  - "denomination": face value exactly as printed
  - "catalogue_refs": object of catalogue numbers you are certain of; use {{}} if unsure (usually)
  - "value_low", "value_high": numbers, rough retail value in {currency} for the condition seen
  - "confidence": number from 0 to 1; use below 0.6 unless the identification is unambiguous
  - "reasoning": one sentence linking the observations to this candidate
  - "questions": list of things the collector must check that the photo cannot show, each
    {{"question": ..., "options": [...], "why": ...}} with real, specific options
    (e.g. phosphor band count, watermark type, perforation gauge, gum type). Use [] if none.

Never copy these instructions as values. Every string must describe THIS item.
For presentation packs and first day covers, describe the item as a whole and note whether the
FDC address is printed, handwritten or absent and whether the postmark is a special handstamp or CDS.
"""


def _extract_json(text: str) -> dict:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end == -1:
            raise VisionError("Model returned no JSON")
        text = text[start:end + 1]
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise VisionError(f"Model returned invalid JSON: {exc}") from exc


class VisionProvider(Protocol):
    def identify(self, jpeg: bytes, kind: str, hints: dict | None = None) -> dict: ...

    def read_value(self, jpeg: bytes) -> dict: ...


def _prompt(kind: str, hints: dict | None = None) -> str:
    from ..models import ITEM_KINDS
    s = get_settings()
    prompt = PROMPT.format(countries=s.focus_countries, kind=kind, kinds=list(ITEM_KINDS),
                           currency=s.value_currency)
    if hints:
        facts = "\n".join(f"- {k}: {v}" for k, v in hints.items())
        prompt += ("\nThe collector has CONFIRMED these facts by examining the physical item. They are "
                   "correct even if the image seems to disagree (small images are often misread). Use them "
                   "exactly in every candidate and identify the rest consistently with them:\n" + facts + "\n")
    return prompt


# Second, independent reading of just the face value, used to detect when the model can't read it.
# The image it gets is rotated, so the two readings aren't simply the same pass twice.
VALUE_PROMPT = """Read the face value (denomination) printed on this postage stamp. The photo may be
rotated; read the stamp's own lettering in whatever direction it runs.

Rules for pre-decimal values: numbers printed one ABOVE the other are a fraction (a small 1 over a 2
is ½, so "½d"); a slash between numbers is shillings/pence ("2/6" is 2s 6d). The value is usually
printed in one or more corners; read them all.

Return ONLY a JSON object: {"denomination": "the value exactly as printed, e.g. ½d, 4d, 2/6, 3p, 2 CENTS, $2"}
If you cannot read it, return {"denomination": ""}."""


class AnthropicVision:
    URL = "https://api.anthropic.com/v1/messages"

    def _ask(self, jpeg: bytes, prompt: str, max_tokens: int) -> dict:
        s = get_settings()
        if not s.anthropic_api_key:
            raise VisionError("ANTHROPIC_API_KEY not set")
        body = {
            "model": s.anthropic_model,
            "max_tokens": max_tokens,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": base64.b64encode(jpeg).decode()}},
                    {"type": "text", "text": prompt},
                ],
            }],
        }
        headers = {"x-api-key": s.anthropic_api_key, "anthropic-version": "2023-06-01",
                   "content-type": "application/json"}
        r = httpx.post(self.URL, json=body, headers=headers, timeout=s.vision_timeout_s)
        if r.status_code != 200:
            raise VisionError(f"Anthropic API {r.status_code}: {r.text[:300]}")
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        return _extract_json(text)

    def identify(self, jpeg: bytes, kind: str, hints: dict | None = None) -> dict:
        return self._ask(jpeg, _prompt(kind, hints), 2048)

    def read_value(self, jpeg: bytes) -> dict:
        return self._ask(jpeg, VALUE_PROMPT, 100)


class OllamaVision:
    def _ask(self, jpeg: bytes, prompt: str, max_tokens: int | None = None) -> dict:
        s = get_settings()
        options = {"num_ctx": s.ollama_num_ctx, "temperature": 0.1}
        if max_tokens:
            options["num_predict"] = max_tokens
        body = {
            "model": s.ollama_model,
            "stream": False,
            "format": "json",
            "options": options,
            "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(jpeg).decode()]}],
        }
        try:
            r = httpx.post(f"{s.ollama_url.rstrip('/')}/api/chat", json=body, timeout=s.vision_timeout_s)
        except httpx.HTTPError as exc:
            raise VisionError(f"Ollama unreachable: {exc}") from exc
        if r.status_code != 200:
            raise VisionError(f"Ollama {r.status_code}: {r.text[:300]}")
        return _extract_json(r.json().get("message", {}).get("content", ""))

    def identify(self, jpeg: bytes, kind: str, hints: dict | None = None) -> dict:
        return self._ask(jpeg, _prompt(kind, hints))

    def read_value(self, jpeg: bytes) -> dict:
        return self._ask(jpeg, VALUE_PROMPT, 100)


class StubVision:
    """Offline provider: returns an empty result so items land in 'candidates' for manual entry."""

    def identify(self, jpeg: bytes, kind: str, hints: dict | None = None) -> dict:
        return {"kind": kind, "condition_guess": "unknown", "cancel_description": "",
                "pack_or_card_number": "", "candidates": []}

    def read_value(self, jpeg: bytes) -> dict:
        return {"denomination": ""}


def get_vision() -> VisionProvider:
    name = get_settings().vision_provider.lower()
    return {"anthropic": AnthropicVision, "ollama": OllamaVision, "stub": StubVision}.get(name, StubVision)()


def normalise_value(v) -> str:
    """Loose form for comparing two readings of the same value: '1/2 d' == '½d', '2 CENTS' == '2c'."""
    s = str(v or "").lower().strip()
    for a, b in (("1/2", "½"), (" 1/2", "½"), ("cents", "c"), ("cent", "c"), ("pence", "d"),
                 ("penny", "d"), ("¢", "c"), (".", ""), (" ", "")):
        s = s.replace(a, b)
    return s
