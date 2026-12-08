"""Read-only look at what Colnect's API returns, so StampyCat's client can be built on real formats.
Reads COLNECT_APP_ID and COLNECT_API_KEY from the environment; never prints them."""
import hashlib, hmac, json, os, sys, time
import httpx

APP_ID, KEY = os.environ.get("COLNECT_APP_ID", ""), os.environ.get("COLNECT_API_KEY", "")
BASE = os.environ.get("COLNECT_BASE", "https://api.colnect.net")
if not APP_ID or not KEY:
    sys.exit("Set COLNECT_APP_ID and COLNECT_API_KEY in .env first")
client = httpx.Client(http2=BASE.startswith("https"), timeout=30,
                      headers={"User-Agent": "StampyCat/0.1 (+https://github.com/devoidx/stampycat)",
                               "Accept": "application/json"})

def get(rest):
    path = f"/en/api/{APP_ID}{rest}"
    ts = str(int(time.time()))
    sig = hmac.new(KEY.encode(), f"{path}>|<{ts}".encode(), hashlib.sha256).hexdigest()
    r = client.get(BASE + path, headers={"Capi-Timestamp": ts, "Capi-Hash": sig})
    print(f"\n=== GET {rest}  →  HTTP {r.status_code} ({r.http_version})")
    try:
        return r.json()
    except ValueError:
        print(r.text[:500]); return None

def show(data, n=3, limit=1500):
    if isinstance(data, list):
        print(f"[list of {len(data)}] first {n}:")
        data = data[:n]
    elif isinstance(data, dict) and len(data) > n:
        print(f"[dict of {len(data)} keys] first {n}:")
        data = dict(list(data.items())[:n])
    print(json.dumps(data, ensure_ascii=False)[:limit])

show(get("/request_count"))
countries = get("/countries/cat/stamps"); show(countries)
gb = None
rows = countries.items() if isinstance(countries, dict) else (countries or [])
for row in rows:
    text = json.dumps(row, ensure_ascii=False)
    if "Britain" in text or "United Kingdom" in text:
        print("GB match:", text)
        if gb is None:
            gb = row[0] if isinstance(row, (list, tuple)) else row.get("id") if isinstance(row, dict) else row
if gb is None:
    sys.exit("Couldn't find Great Britain in the countries list; paste the output so far.")
show(get(f"/years/cat/stamps/country/{gb}"), n=5)
show(get("/field_titles/cat/stamps"), n=40)
items = get(f"/list/cat/stamps/country/{gb}/year/1953"); show(items)
if isinstance(items, dict):
    first = next(iter(items), None)
elif items:
    first = items[0][0] if isinstance(items[0], list) else items[0].get("id") if isinstance(items[0], dict) else items[0]
else:
    first = None
if first is not None:
    show(get(f"/item/cat/stamps/id/{first}"), n=60, limit=3000)
    show(get(f"/item/cat/stamps/id/{first}/include_details/1"), n=60, limit=3000)
show(get(f"/series/cat/stamps/country/{gb}"), n=5)
show(get("/catalogs/cat/stamps"), n=10)
print("\nDone: 9 read-only requests.")
