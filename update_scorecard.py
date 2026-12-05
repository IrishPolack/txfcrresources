"""Build data/scorecard.json: committees, sponsored bills and recorded votes for Texas's U.S. delegation
and Texas legislators. Run update_roster.py first (it supplies bioguide/lis/Open States ids).
Sources: Congress.gov API, House Clerk + Senate.gov roll-call XML, unitedstates/congress-legislators, Open States.
Env: CONGRESS_API_KEY, OPENSTATES_API_KEY. Failures are non-fatal: previously saved data is kept."""
import os, json, time, datetime, urllib.request, urllib.error, xml.etree.ElementTree as ET
import yaml

CK = os.environ["CONGRESS_API_KEY"].strip(); OK = os.environ["OPENSTATES_API_KEY"].strip()
now = datetime.datetime.now(datetime.timezone.utc)
CONGRESS = (now.year - 1789) // 2 + 1; SESSION = 1 if now.year % 2 else 2
MAXROLL, CAP, OS = 120, 400, "https://v3.openstates.org"   # roll calls fetched per chamber per run; votes kept
LG = "https://raw.githubusercontent.com/unitedstates/congress-legislators/main/"
SLUGS = {"HR": "house-bill", "S": "senate-bill", "HJRES": "house-joint-resolution", "SJRES": "senate-joint-resolution",
         "HCONRES": "house-concurrent-resolution", "SCONRES": "senate-concurrent-resolution",
         "HRES": "house-resolution", "SRES": "senate-resolution"}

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

def ordinal(n):
    return f"{n}th" if 10 <= n % 100 <= 20 else f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"

def iso(s):
    s = (s or "").strip()
    for f, t in (("%d-%b-%Y", s), ("%B %d, %Y", ",".join(s.split(",")[:2]).strip()), ("%Y-%m-%d", s[:10])):
        try: return datetime.datetime.strptime(t, f).date().isoformat()
        except ValueError: pass
    return ""

prev = json.load(open("data/scorecard.json")) if os.path.exists("data/scorecard.json") else {}
R = json.load(open("data/roster.json"))
if not any(p.get("bioguide") for p in R["federal"]):
    raise SystemExit("roster.json lacks bioguide/id fields: run the updated update_roster.py first")
people = [{"key": p["bioguide"], "jur": "US", "name": p["name"], "party": p["party"].replace("Democratic", "Democrat"), "url": p["url"],
           "label": "U.S. Senator" if p["title"] == "Senator" else f"U.S. Representative, TX-{p['district']}"} for p in R["federal"]]
people += [{"key": p["id"], "jur": "TX", "name": p["name"], "party": p["party"].replace("Democratic", "Democrat"), "url": p["url"],
            "label": f"Texas {'Senator' if p['chamber']=='upper' else 'Representative'}, District {p['district']}"} for p in R["texas"] if p.get("id")]
info = prev.get("info", {})

# ---- federal committees (public domain data)
def fed_committees():
    names, out = {}, {}
    cs = yaml.safe_load(get(LG + "committees-current.yaml", raw=True) or b"[]")
    for c in cs:
        names[c["thomas_id"]] = c["name"]
        for s in c.get("subcommittees", []): names[c["thomas_id"] + s["thomas_id"]] = f'{c["name"]}: {s["name"]}'
    mem = yaml.safe_load(get(LG + "committee-membership-current.yaml", raw=True) or b"{}")
    ids = {p["key"] for p in people if p["jur"] == "US"}
    for cid, ms in mem.items():
        for m in ms:
            if m.get("bioguide") in ids:
                out.setdefault(m["bioguide"], []).append({"name": names.get(cid, cid), "role": m.get("title", "Member")})
    return out

def fed_sponsored(b):
    d = get(f"https://api.congress.gov/v3/member/{b}/sponsored-legislation?api_key={CK}&format=json&limit=10")
    if d is None: return None
    rec = [{"id": f'{x.get("type","")} {x.get("number","")}', "title": x.get("title", ""), "date": x.get("introducedDate", ""),
            "url": f'https://www.congress.gov/bill/{ordinal(x.get("congress", CONGRESS))}-congress/{SLUGS.get(x.get("type",""), "bill")}/{x.get("number","")}'}
           for x in d.get("sponsoredLegislation", [])]
    return {"count": d.get("pagination", {}).get("count", len(rec)), "recent": rec}

# ---- federal roll calls (House Clerk / Senate.gov XML), incremental, Texas members only
def roll_calls(ch, old, ids, lis):
    n = max([v["n"] for v in old if v["c"] == ch and v["y"] == now.year], default=0); new = []
    for _ in range(MAXROLL):
        n += 1
        u = (f"https://clerk.house.gov/evs/{now.year}/roll{n:03d}.xml" if ch == "H" else
             f"https://www.senate.gov/legislative/LIS/roll_call_votes/vote{CONGRESS}{SESSION}/vote_{CONGRESS}_{SESSION}_{n:05d}.xml")
        b = get(u, raw=True)
        if not b: break
        try: root = ET.fromstring(b)
        except ET.ParseError: break
        v = {"c": ch, "y": now.year, "n": n, "v": {}}
        if ch == "H":
            md = root.find("vote-metadata")
            v.update(date=iso(md.findtext("action-date")), bill=md.findtext("legis-num") or "", q=md.findtext("vote-question") or "",
                     d=(md.findtext("vote-desc") or "")[:200], r=md.findtext("vote-result") or "")
            for rv in root.iter("recorded-vote"):
                l = rv.find("legislator"); k = l.get("name-id") if l is not None else None
                if k in ids: v["v"][k] = rv.findtext("vote") or ""
        else:
            v.update(date=iso(root.findtext("vote_date")), bill=root.findtext("document/document_name") or "",
                     q=root.findtext("vote_question_text") or "", d=(root.findtext("vote_title") or "")[:200],
                     r=root.findtext("vote_result_text") or root.findtext("vote_result") or "")
            for m in root.iter("member"):
                k = lis.get(m.findtext("lis_member_id"))
                if k in ids: v["v"][k] = m.findtext("vote_cast") or ""
        new.append(v); time.sleep(0.2)
    return new

# ---- Texas via Open States
def os_get(path): return get(OS + path, {"X-API-KEY": OK})

def tx_committees():
    out, page = {}, 1
    while True:
        d = os_get(f"/committees?jurisdiction=Texas&include=memberships&per_page=20&page={page}")
        if not d: break
        for c in d.get("results", []):
            for m in c.get("memberships", []):
                pid = (m.get("person") or {}).get("id")
                if pid: out.setdefault(pid, []).append({"name": c.get("name", ""), "role": m.get("role") or "Member"})
        nap()
        if page >= d.get("pagination", {}).get("max_page", 1): break
        page += 1
    return out

def tx_sponsored(pid):
    d = os_get(f"/bills?jurisdiction=Texas&sponsor={pid}&sort=updated_desc&per_page=10")
    nap()
    if d is None: return None
    rec = [{"id": b.get("identifier", ""), "title": b.get("title", ""), "date": (b.get("first_action_date") or "")[:10],
            "url": b.get("openstates_url", "")} for b in d.get("results", [])]
    return {"count": d.get("pagination", {}).get("total_items", len(rec)), "recent": rec}

def tx_votes(tx, old):
    ch = {p["id"]: p["chamber"] for p in tx}; full = {p["name"].lower(): p["id"] for p in tx}; last = {}
    for p in tx: last.setdefault(p["last"].lower(), []).append(p["id"])
    seen = {(v["bill"], v["date"], v["q"]): v for v in old}
    for page in range(1, 6):
        d = os_get(f"/bills?jurisdiction=Texas&sort=updated_desc&include=votes&per_page=10&page={page}")
        nap()
        if not d: break
        for b in d.get("results", []):
            for ve in b.get("votes", []):
                cls = (ve.get("organization") or {}).get("classification")
                v = {"c": "TX", "bill": b.get("identifier", ""), "q": ve.get("motion_text", ""), "d": (b.get("title") or "")[:200],
                     "date": (ve.get("start_date") or "")[:10], "r": ve.get("result", ""), "v": {}}
                for x in ve.get("votes", []):
                    nm = (x.get("voter_name") or "").strip().lower()
                    pid = (x.get("voter") or {}).get("id") or full.get(nm)
                    if not pid:
                        c = [i for i in last.get(nm.split(",")[0].strip(), []) if cls not in ("upper", "lower") or ch[i] == cls]
                        pid = c[0] if len(c) == 1 else None
                    if pid in ch: v["v"][pid] = x.get("option", "")
                if v["v"]: seen[(v["bill"], v["date"], v["q"])] = v
    return sorted(seen.values(), key=lambda v: v["date"], reverse=True)[:CAP]

fed = [p for p in R["federal"] if p.get("bioguide")]; ids = {p["bioguide"] for p in fed}
lis = {p["lis"]: p["bioguide"] for p in fed if p.get("lis")}
fc = fed_committees()
for p in fed:
    i = info.setdefault(p["bioguide"], {}); i["committees"] = fc.get(p["bioguide"]) or i.get("committees", [])
    i["sponsored"] = fed_sponsored(p["bioguide"]) or i.get("sponsored"); time.sleep(0.2)
fv = prev.get("fed_votes", [])
for ch in ("H", "S"): fv += roll_calls(ch, fv, ids, lis)
fv = sorted(fv, key=lambda v: (v["date"], v["n"]), reverse=True)[:CAP * 2]
tx = [p for p in R["texas"] if p.get("id")]
tc = tx_committees()
BATCH = 40   # Texas legislators refreshed per run (oldest first): Open States allows only 250 requests/day
for p in tx:
    i = info.setdefault(p["id"], {}); i["committees"] = tc.get(p["id"]) or i.get("committees", [])
for p in sorted(tx, key=lambda p: info[p["id"]].get("sp_at", ""))[:BATCH]:
    sp = tx_sponsored(p["id"])
    if sp: info[p["id"]]["sponsored"] = sp; info[p["id"]]["sp_at"] = now.date().isoformat()
tv = tx_votes(tx, prev.get("tx_votes", []))
os.makedirs("data", exist_ok=True)
with open("data/scorecard.json", "w") as f:
    json.dump({"updated": now.isoformat(), "people": people, "info": info, "fed_votes": fv, "tx_votes": tv}, f, separators=(",", ":"))
print(len(people), "people;", len(fv), "federal votes;", len(tv), "Texas votes")
