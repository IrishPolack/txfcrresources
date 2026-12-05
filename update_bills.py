"""Fetch federal + Texas bills and write data/bills.json.
Env vars: CONGRESS_API_KEY (api.congress.gov), OPENSTATES_API_KEY (openstates.org, free)."""
import os, json, time, datetime, urllib.request, urllib.error

CONGRESS_KEY = os.environ["CONGRESS_API_KEY"].strip()
OPENSTATES_KEY = os.environ["OPENSTATES_API_KEY"].strip()
LIMIT = 150

# Bills the chapter wants pinned/highlighted. Spaces are ignored. Edit freely.
WATCH = {
    "TX": {"HB 1", "SB 1"},
    "US": {"HR 1", "S 1"},
}

now = datetime.datetime.now(datetime.timezone.utc)
CONGRESS = (now.year - 1789) // 2 + 1  # 2026 -> 119, 2027 -> 120

SLUGS = {"HR": "house-bill", "S": "senate-bill", "HJRES": "house-joint-resolution",
         "SJRES": "senate-joint-resolution", "HCONRES": "house-concurrent-resolution",
         "SCONRES": "senate-concurrent-resolution", "HRES": "house-resolution",
         "SRES": "senate-resolution"}


def _get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "tamucr-tracker", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        # Print the server's explanation (it never contains the key) to make failures easy to diagnose
        e.body = e.read()[:300].decode('utf-8', 'replace')
        print(f"HTTP {e.code} from {url.split('?')[0]}: {e.body}")
        print(f"Congress key length: {len(CONGRESS_KEY)} (expected 40)")
        raise


def get(url, headers=None):
    for n in range(5):   # Open States allows 10 requests/min: back off on 429
        try:
            return _get(url, headers)
        except urllib.error.HTTPError as e:
            if "/day" in getattr(e, "body", ""):
                raise SystemExit("Open States daily request limit reached; data left unchanged. It will retry on the next scheduled run.")
            if e.code != 429 or n == 4: raise
            print(f"429 rate limited; waiting {20*(n+1)}s"); time.sleep(20 * (n + 1))

def ordinal(n):
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def key(s):
    return s.replace(" ", "").upper()


def federal():
    d = get(f"https://api.congress.gov/v3/bill/{CONGRESS}?api_key={CONGRESS_KEY}"
            f"&format=json&limit={LIMIT}&sort=updateDate+desc")
    watch = {key(w) for w in WATCH["US"]}
    out = []
    for b in d.get("bills", []):
        t, n = b.get("type", ""), str(b.get("number", ""))
        la = b.get("latestAction") or {}
        out.append({
            "jur": "US", "id": f"{t} {n}", "title": b.get("title", ""),
            "status": la.get("text", ""), "date": la.get("actionDate", ""),
            "url": f"https://www.congress.gov/bill/{ordinal(CONGRESS)}-congress/{SLUGS.get(t, 'bill')}/{n}",
            "watch": key(f"{t}{n}") in watch,
        })
    return out


def texas():
    watch = {key(w) for w in WATCH["TX"]}
    out = []
    for page in range(1, 5):  # 4 pages x 20 = 80 most recently updated bills
        d = get(f"https://v3.openstates.org/bills?jurisdiction=Texas&sort=updated_desc"
                f"&per_page=20&page={page}", {"X-API-KEY": OPENSTATES_KEY})
        for b in d.get("results", []):
            ident = b.get("identifier", "")
            out.append({
                "jur": "TX", "id": ident, "title": b.get("title", ""),
                "status": b.get("latest_action_description") or "",
                "date": (b.get("latest_action_date") or "")[:10],
                "url": b.get("openstates_url", ""), "watch": key(ident) in watch,
            })
        time.sleep(7)  # stay well under the free-tier rate limit
    return out


bills = federal() + texas()
os.makedirs("data", exist_ok=True)
with open("data/bills.json", "w") as f:
    json.dump({"updated": now.isoformat(), "bills": bills}, f, indent=1)
print(f"Wrote {len(bills)} bills")
