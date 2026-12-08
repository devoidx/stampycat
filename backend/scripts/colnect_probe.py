"""Try the plausible CAPI authentication arrangements against /request_count. Prints status codes
and Colnect's error text only; never prints the app ID or key."""
import hashlib, hmac, os, time
import httpx

APP_ID, KEY = os.environ.get("COLNECT_APP_ID", ""), os.environ.get("COLNECT_API_KEY", "")
BASE = os.environ.get("COLNECT_BASE", "https://api.colnect.net")

def describe(name, v):
    flags = [f"length {len(v)}"]
    if v[:1] in "\"'": flags.append("STARTS WITH A QUOTE")
    if v != v.strip(): flags.append("HAS SURROUNDING SPACES/LINE ENDING")
    if not v.replace("-", "").replace("_", "").isalnum(): flags.append("contains characters other than letters, digits, - and _")
    print(f"{name}: " + ", ".join(flags))

describe("COLNECT_APP_ID", APP_ID); describe("COLNECT_API_KEY", KEY)
app, key = APP_ID.strip().strip("\"'"), KEY.strip().strip("\"'")
client = httpx.Client(http2=BASE.startswith("https"), timeout=30,
                      headers={"User-Agent": "StampyCat/0.1 (+https://github.com/devoidx/stampycat)", "Accept": "application/json"})

def attempt(label, segment, secret):
    path = f"/en/api/{segment}/request_count"
    headers = {}
    if secret:
        ts = str(int(time.time()))
        headers = {"Capi-Timestamp": ts,
                   "Capi-Hash": hmac.new(secret.encode(), f"{path}>|<{ts}".encode(), hashlib.sha256).hexdigest()}
    try:
        r = client.get(BASE + path, headers=headers)
    except httpx.HTTPError as exc:
        print(f"{label:55s} request failed: {type(exc).__name__}")
        return
    body = r.text[:120].replace(segment, "<id>").replace(key, "<key>").replace(app, "<app>")
    print(f"{label:55s} HTTP {r.status_code}  {body}")

attempt("A. app ID in URL, signed with key (cleaned values)", app, key)
attempt("B. key in URL, signed with key", key, key)
attempt("C. key in URL, no signature", key, None)
attempt("D. key in URL, signed with app ID", key, app)
attempt("E. app ID in URL, signed with app ID (swapped?)", app, app)
