"""Build data/hearings.json: upcoming federal + Texas committee hearings with official links.
Sources: Congress.gov API (committee-meeting), Open States events (Texas), committee URLs from congress-legislators.
Env: CONGRESS_API_KEY, OPENSTATES_API_KEY. A failed source keeps its previously saved hearings."""
import os, json, time, datetime, urllib.request, urllib.error
import yaml

CK = os.environ["CONGRESS_API_KEY"].strip(); OK = os.environ["OPENSTATES_API_KEY"].strip()
now = datetime.datetime.now(datetime.timezone.utc); today = now.date().isoformat()
CONGRESS = (now.year - 1789) // 2 + 1
TLO = "https://capitol.texas.gov/Committees/MeetingsUpcoming.aspx?Chamber="

DAILY = False   # set once Open States reports its per-day limit, so we stop spending requests

def nap():
    if not DAILY: time.sleep(7)   # Open States allows 10 requests/min

def get(url, headers=None, raw=False):
    global DAILY
    if DAILY and "openstates" in url: return None
    req = urllib.request.Request(url, headers={"User-Agent": "tamucr-tracker", **(headers or {})})
    for n in range(5):   # Open States allows 10 requests/min: back off on 429
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                b = r.read(); return b if raw else json.loads(b)
        except urllib.error.HTTPError as e:
            body = e.read()[:300].decode("utf-8", "replace")
            if e.code == 429 and "/day" in body:
                DAILY = True; print("Open States daily limit reached; keeping previously saved data"); return None
            if e.code == 429 and n < 4:
                print(f"429 rate limited; waiting {20*(n+1)}s"); time.sleep(20 * (n + 1)); continue
            if e.code != 404: print(f"HTTP {e.code} {url.split('?')[0]}")
            return None
        except Exception as e:
            print("ERR", url.split("?")[0], e); return None
    return None

def federal():
    cs = yaml.safe_load(get("https://raw.githubusercontent.com/unitedstates/congress-legislators/main/committees-current.yaml", raw=True) or b"[]")
    curl = {c["thomas_id"]: c.get("url", "") for c in cs}
    since = (now - datetime.timedelta(days=120)).strftime("%Y-%m-%dT00:00:00Z")
    d = get(f"https://api.congress.gov/v3/committee-meeting/{CONGRESS}?api_key={CK}&format=json&limit=250&fromDateTime={since}")
    if d is None: return None
    items = sorted(d.get("committeeMeetings", []), key=lambda x: x.get("updateDate", ""), reverse=True)[:120]
    out = []
    for it in items:
        ch = it.get("chamber", ""); eid = it.get("eventId")
        x = get(f"https://api.congress.gov/v3/committee-meeting/{CONGRESS}/{ch.lower()}/{eid}?api_key={CK}&format=json")
        time.sleep(0.2)
        m = (x or {}).get("committeeMeeting") or {}
        if str(m.get("date", ""))[:10] < today: continue
        cm = (m.get("committees") or [{}])[0]; code = (cm.get("systemCode") or "")[:4].upper()
        loc = m.get("location") or {}
        links = []
        if ch == "House": links.append({"t": "Hearing details", "u": f"https://docs.house.gov/Committee/Calendar/ByEvent.aspx?EventID={eid}"})
        links.append({"t": "Committee site", "u": curl.get(code) or "https://www.congress.gov/committee-schedule"})
        out.append({"jur": "US", "chamber": ch, "date": m["date"], "title": m.get("title", ""), "committee": cm.get("name", ""),
                    "location": ", ".join(filter(None, [loc.get("room"), loc.get("building")])), "status": m.get("meetingStatus", ""),
                    "bills": [{"id": f'{b.get("type","")} {b.get("number","")}'} for b in (m.get("relatedItems") or {}).get("bills", [])],
                    "links": links})
    return out

def texas():
    out = []
    for page in range(1, 4):
        d = get(f"https://v3.openstates.org/events?jurisdiction=Texas&after={today}&include=agenda&per_page=20&page={page}", {"X-API-KEY": OK})
        nap()
        if d is None: return None if not out else out
        for e in d.get("results", []):
            name = e.get("name", ""); low = name.lower()
            chamber = "S" if "senate" in low else "H" if "house" in low else ""
            bills = {r.get("name", "") for a in e.get("agenda", []) for r in a.get("related_entities", []) if r.get("entity_type") == "bill"}
            src = next((s.get("url") for s in e.get("sources", []) if str(s.get("url", "")).startswith("https://")), "")
            links = ([{"t": "Hearing notice", "u": src}] if src else []) + [{"t": "Texas Legislature Online", "u": TLO + (chamber or "H")}]
            if chamber != "S": links.append({"t": "House witness registration", "u": "https://house.texas.gov/committees/witness-registration"})
            out.append({"jur": "TX", "chamber": chamber, "date": e.get("start_date", ""), "title": name, "committee": name,
                        "location": (e.get("location") or {}).get("name", ""), "status": e.get("status", ""),
                        "bills": [{"id": b} for b in sorted(bills) if b], "links": links})
        if page >= d.get("pagination", {}).get("max_page", 1): break
    return out

prev = json.load(open("data/hearings.json")) if os.path.exists("data/hearings.json") else {"hearings": []}
old = lambda j: [h for h in prev["hearings"] if h["jur"] == j and str(h["date"])[:10] >= today]
f, t = federal(), texas()
rows = (old("US") if f is None else f) + (old("TX") if t is None else t)
os.makedirs("data", exist_ok=True)
with open("data/hearings.json", "w") as fh:
    json.dump({"updated": now.isoformat(), "hearings": rows}, fh, indent=1)
print(len(rows), "upcoming hearings")
