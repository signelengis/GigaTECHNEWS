"""GigaTECH / Zetta Solutions tracker: prime awards, subawards, news -> data/items.json"""
import json, re, hashlib, datetime as dt, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

OUT = Path("data/items.json")
ENTITIES = ["GIGATECH", "ZETTA SOLUTIONS"]          # matched by recipient name
ALLOWED_UEIS = {"GXKQE4SF13L5", "JM8MNHBJNML7"}    # GigaTECH LLC, Zetta Solutions LLC — skip others like XE
VEHICLES = {  # regex on award id / description / news text — ORDER MATTERS (T4NG2 before T4NG)
    "T4NG2": r"T4NG2|TRANSFORMATION TWENTY.ONE TOTAL TECHNOLOGY NEXT GEN",
    "T4NG":  r"T4NG(?!2)|36C10B18",                 # original T4NG vehicle prefix
    "OASIS+": r"OASIS|47QRCA",
    "FAA eFAST": r"EFAST|DTFAWA",
    "GSA MAS": r"\bMAS\b|MULTIPLE AWARD SCHEDULE|47QTCA|GS-35F",
}
API = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
TODAY = dt.date.today().isoformat()

def post(body):
    req = urllib.request.Request(API, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

def tag(text):
    hits = [v for v, rx in VEHICLES.items() if re.search(rx, text or "", re.I)]
    # If both T4NG and T4NG2 matched, keep only T4NG2 (the original regex is a subset)
    if "T4NG" in hits and "T4NG2" in hits:
        hits.remove("T4NG")
    return hits

def iid(*parts):
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:12]

def awards():
    items = []
    time = [{"start_date": "2016-01-01", "end_date": TODAY}]
    for name in ENTITIES:
        # prime contracts + IDVs
        for codes, fields in [
            (["A", "B", "C", "D"], ["Award ID", "Recipient Name", "Recipient UEI", "Start Date", "Award Amount", "Awarding Agency", "Description", "generated_internal_id"]),
            (["IDV_A", "IDV_B", "IDV_B_A", "IDV_B_B", "IDV_B_C", "IDV_C", "IDV_D", "IDV_E"], ["Award ID", "Recipient Name", "Recipient UEI", "Start Date", "Award Amount", "Awarding Agency", "Description", "generated_internal_id"]),
        ]:
            try:
                res = post({"filters": {"recipient_search_text": [name], "award_type_codes": codes, "time_period": time},
                            "fields": fields, "limit": 100, "sort": "Start Date", "order": "desc"})
            except Exception as e:
                print("prime fail", name, e); continue
            for r in res.get("results", []):
                uei = (r.get("Recipient UEI") or "").strip()
                if ALLOWED_UEIS and uei and uei not in ALLOWED_UEIS:
                    continue  # skip unrelated entities (e.g. GIGATECH XE LLC)
                txt = f'{r["Award ID"]} {r.get("Description")}'
                items.append({"id": iid("p", r["Award ID"]), "kind": "prime", "entity": r["Recipient Name"],
                    "title": r.get("Description") or r["Award ID"], "award_id": r["Award ID"],
                    "agency": r.get("Awarding Agency"), "amount": r.get("Award Amount"), "date": r.get("Start Date"),
                    "vehicles": tag(txt), "url": f'https://www.usaspending.gov/award/{r.get("generated_internal_id")}'})
        # subawards: GigaTECH/Zetta as the sub under someone else's prime
        try:
            res = post({"subawards": True, "filters": {"recipient_search_text": [name], "award_type_codes": ["A", "B", "C", "D"], "time_period": time},
                        "fields": ["Sub-Award ID", "Sub-Awardee Name", "Sub-Award Date", "Sub-Award Amount", "Sub-Award Description", "Prime Award ID", "Prime Recipient Name", "Awarding Agency"],
                        "limit": 100, "sort": "Sub-Award Date", "order": "desc"})
        except Exception as e:
            print("sub fail", name, e); continue
        for r in res.get("results", []):
            txt = f'{r.get("Prime Award ID")} {r.get("Sub-Award Description")}'
            items.append({"id": iid("s", r.get("Sub-Award ID"), r.get("Prime Award ID")), "kind": "sub", "entity": r.get("Sub-Awardee Name"),
                "title": r.get("Sub-Award Description") or "Subaward", "award_id": r.get("Prime Award ID"),
                "agency": r.get("Awarding Agency"), "amount": r.get("Sub-Award Amount"), "date": r.get("Sub-Award Date"),
                "prime": r.get("Prime Recipient Name"), "vehicles": tag(txt),
                "url": f'https://www.usaspending.gov/search/?searchHash=subaward&subawardee={urllib.parse.quote(r.get("Sub-Awardee Name") or "")}'})
    return items

def _parse_rss(url, timeout=30):
    """Fetch and parse an RSS feed, returning a list of (title, link, pubDate, source) tuples."""
    try:
        root = ET.fromstring(urllib.request.urlopen(url, timeout=timeout).read())
    except Exception as e:
        print("rss fail", url[:80], e); return []
    entries = []
    for it in root.iter("item"):
        entries.append((it.findtext("title", ""), it.findtext("link", ""),
                        it.findtext("pubDate", ""), it.findtext("source", "")))
    # Also handle Atom feeds (<entry> with <title>, <link href=...>, <updated>)
    for it in root.iter("{http://www.w3.org/2005/Atom}entry"):
        link_el = it.find("{http://www.w3.org/2005/Atom}link")
        entries.append((it.findtext("{http://www.w3.org/2005/Atom}title", ""),
                        link_el.get("href", "") if link_el is not None else "",
                        it.findtext("{http://www.w3.org/2005/Atom}updated", ""), ""))
    return entries

def _parse_date(raw):
    """Best-effort date string -> YYYY-MM-DD."""
    for fmt in ("%a, %d %b %Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try: return dt.datetime.strptime(raw.strip()[:25], fmt).date().isoformat()
        except Exception: pass
    return TODAY

ENTITY_RE = re.compile(r"giga\s?tech|zetta solutions", re.I)

def news():
    items, seen = [], set()

    # --- Washington Technology RSS (full feed, filtered for our entities) ---
    WT_FEED = "https://washingtontechnology.com/rss/all/"
    for title, link, pub, _src in _parse_rss(WT_FEED):
        text = title
        if not ENTITY_RE.search(text) or link in seen:
            continue
        seen.add(link)
        items.append({"id": iid("n", link), "kind": "news",
            "entity": "Zetta Solutions" if re.search("zetta", title, re.I) else "GigaTECH",
            "title": title, "agency": "Washington Technology",
            "date": _parse_date(pub), "vehicles": tag(title), "url": link})

    # --- Google News RSS (multiple keyword queries) ---
    queries = ['"GigaTECH" contract award', '"GigaTECH" SDVOSB', '"Zetta Solutions" T4NG2', '"Zetta Solutions" OASIS',
               '"Zetta Solutions" award', '"GigaTECH" FAA eFAST', '"GigaTECH" Sierra7',
               '"GigaTECH" "Washington Technology"', '"Zetta Solutions" "Washington Technology"']
    for q in queries:
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:1y") + "&hl=en-US&gl=US&ceid=US:en"
        for title, link, pub, src in _parse_rss(url):
            if not ENTITY_RE.search(title) or link in seen:
                continue
            seen.add(link)
            items.append({"id": iid("n", link), "kind": "news",
                "entity": "Zetta Solutions" if re.search("zetta", title, re.I) else "GigaTECH",
                "title": title, "agency": src or "", "date": _parse_date(pub),
                "vehicles": tag(title), "url": link})
    return items

if __name__ == "__main__":
    old = {i["id"]: i for i in (json.loads(OUT.read_text())["items"] if OUT.exists() else [])}
    for i in awards() + news():
        i["first_seen"] = old.get(i["id"], {}).get("first_seen", TODAY)
        old[i["id"]] = i
    items = sorted(old.values(), key=lambda i: i.get("date") or "", reverse=True)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"updated": dt.datetime.now(dt.timezone.utc).isoformat(), "items": items}, indent=1))
    print(len(items), "items")
