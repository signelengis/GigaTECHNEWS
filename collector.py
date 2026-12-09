"""GigaTECH / Zetta Solutions tracker: prime awards, subawards, news -> data/items.json"""
import json, re, hashlib, datetime as dt, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

OUT = Path("data/items.json")
ENTITIES = ["GIGATECH", "ZETTA SOLUTIONS"]          # matched by recipient name
GIGATECH_UEI = "GXKQE4SF13L5"
VEHICLES = {  # regex on award id / description / news text
    "T4NG2": r"T4NG2?|36C10B|TECHNOLOGY TRANSFORMATION NEXT GEN",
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
    return [v for v, rx in VEHICLES.items() if re.search(rx, text or "", re.I)]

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
                "prime": r.get("Prime Recipient Name"), "vehicles": tag(txt), "url": "https://www.usaspending.gov/search"})
    return items

def news():
    items, seen = [], set()
    queries = ['"GigaTECH" contract award', '"GigaTECH" SDVOSB', '"Zetta Solutions" T4NG2', '"Zetta Solutions" OASIS',
               '"Zetta Solutions" award', '"GigaTECH" FAA eFAST', '"GigaTECH" Sierra7']
    for q in queries:
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:1y") + "&hl=en-US&gl=US&ceid=US:en"
        try:
            root = ET.fromstring(urllib.request.urlopen(url, timeout=30).read())
        except Exception as e:
            print("news fail", q, e); continue
        for it in root.iter("item"):
            title, link = it.findtext("title", ""), it.findtext("link", "")
            if not re.search(r"giga\s?tech|zetta solutions", title + (it.findtext("description") or ""), re.I) or link in seen:
                continue
            seen.add(link)
            try: d = dt.datetime.strptime(it.findtext("pubDate", "")[:25], "%a, %d %b %Y %H:%M:%S").date().isoformat()
            except Exception: d = TODAY
            items.append({"id": iid("n", link), "kind": "news", "entity": "Zetta Solutions" if re.search("zetta", title, re.I) else "GigaTECH",
                "title": title, "agency": it.findtext("source", ""), "date": d, "vehicles": tag(title), "url": link})
    return items

if __name__ == "__main__":
    old = {i["id"]: i for i in (json.loads(OUT.read_text())["items"] if OUT.exists() else [])}
    for i in awards() + news():
        i["first_seen"] = old.get(i["id"], {}).get("first_seen", TODAY)
        old[i["id"]] = i
    items = sorted(old.values(), key=lambda i: i.get("date") or "", reverse=True)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"updated": dt.datetime.utcnow().isoformat() + "Z", "items": items}, indent=1))
    print(len(items), "items")
