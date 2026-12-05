"""Build data/roster.json: Texas's U.S. delegation + Texas legislators.
Federal: unitedstates/congress-legislators (public domain). Texas: Open States (OPENSTATES_API_KEY)."""
import os, json, time, datetime, urllib.request, urllib.error
import yaml  # pip install pyyaml

FED_URL = "https://raw.githubusercontent.com/unitedstates/congress-legislators/main/legislators-current.yaml"


def _get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "tamucr-tracker", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        e.body = e.read()[:300].decode("utf-8", "replace"); print(f"HTTP {e.code}: {e.body}")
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

def federal():
    out = []
    req = urllib.request.Request(FED_URL, headers={"User-Agent": "tamucr-tracker"})
    with urllib.request.urlopen(req, timeout=60) as r:
        people = yaml.safe_load(r.read())
    for p in people:
        t = p["terms"][-1]
        if t.get("state") != "TX":
            continue
        n = p["name"]
        out.append({
            "name": n.get("official_full") or f'{n.get("first","")} {n.get("last","")}'.strip(),
            "last": n.get("last", ""),
            "title": "Senator" if t["type"] == "sen" else "Representative",
            "district": int(t["district"]) if t["type"] == "rep" else None,
            "bioguide": p["id"].get("bioguide", ""), "lis": p["id"].get("lis", ""),
            "party": t.get("party", ""), "phone": t.get("phone", ""),
            "contact_form": t.get("contact_form", ""), "url": t.get("url", ""), "email": "",
        })
    return out


def texas():
    key = os.environ["OPENSTATES_API_KEY"].strip()
    out = []
    for chamber in ("upper", "lower"):
        page = 1
        while True:
            d = get("https://v3.openstates.org/people?jurisdiction=Texas"
                    f"&org_classification={chamber}&per_page=50&page={page}&include=offices",
                    {"X-API-KEY": key})
            for p in d.get("results", []):
                role = p.get("current_role") or {}
                phone = next((o.get("voice") for o in p.get("offices", []) if o.get("voice")), "")
                out.append({
                    "id": p.get("id", ""), "name": p.get("name", ""), "last": p.get("family_name") or p.get("name", "").split()[-1],
                    "chamber": chamber, "district": int(role.get("district") or 0),
                    "party": p.get("party", ""), "email": p.get("email") or "",
                    "phone": phone, "url": p.get("openstates_url", ""),
                })
            time.sleep(7)
            if page >= d.get("pagination", {}).get("max_page", 1):
                break
            page += 1
    return out


if __name__ == "__main__":
    data = {"updated": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "federal": federal(), "texas": texas()}
    os.makedirs("data", exist_ok=True)
    with open("data/roster.json", "w") as f:
        json.dump(data, f, indent=1)
    print(len(data["federal"]), "federal;", len(data["texas"]), "Texas")
