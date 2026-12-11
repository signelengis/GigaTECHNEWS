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
    """Fetch and parse an RSS feed, returning a list of (title, link, pubDate, source, description) tuples."""
    try:
        root = ET.fromstring(urllib.request.urlopen(url, timeout=timeout).read())
    except Exception as e:
        print("rss fail", url[:80], e); return []
    entries = []
    for it in root.iter("item"):
        desc = it.findtext("description", "") or ""
        # Strip HTML tags from description for text matching
        desc_text = re.sub(r"<[^>]+>", " ", desc)
        entries.append((it.findtext("title", ""), it.findtext("link", ""),
                        it.findtext("pubDate", ""), it.findtext("source", ""), desc_text))
    # Also handle Atom feeds (<entry> with <title>, <link href=...>, <updated>)
    for it in root.iter("{http://www.w3.org/2005/Atom}entry"):
        link_el = it.find("{http://www.w3.org/2005/Atom}link")
        summary = it.findtext("{http://www.w3.org/2005/Atom}summary", "") or ""
        entries.append((it.findtext("{http://www.w3.org/2005/Atom}title", ""),
                        link_el.get("href", "") if link_el is not None else "",
                        it.findtext("{http://www.w3.org/2005/Atom}updated", ""), "",
                        re.sub(r"<[^>]+>", " ", summary)))
    return entries

def _parse_date(raw):
    """Best-effort date string -> YYYY-MM-DD."""
    for fmt in ("%a, %d %b %Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try: return dt.datetime.strptime(raw.strip()[:25], fmt).date().isoformat()
        except Exception: pass
    return TODAY

ENTITY_RE = re.compile(r"giga\s?tech|zetta solutions", re.I)

# ---------------------------------------------------------------------------
# GovCon RSS feeds — each is scanned for GigaTECH / Zetta mentions
# ---------------------------------------------------------------------------
GOVCON_FEEDS = [
    ("https://washingtontechnology.com/rss/all/",  "Washington Technology"),
    ("https://www.govconwire.com/feed/",            "GovCon Wire"),
    ("https://www.executivegov.com/feed/",           "ExecutiveGov"),
    ("https://federalnewsnetwork.com/feed/",         "Federal News Network"),
]

def news():
    items, seen = [], set()

    # --- Direct RSS feeds from GovCon outlets ---
    for feed_url, source_name in GOVCON_FEEDS:
        for title, link, pub, _src, desc in _parse_rss(feed_url):
            text = title + " " + desc
            if not ENTITY_RE.search(text) or link in seen:
                continue
            seen.add(link)
            items.append({"id": iid("n", link), "kind": "news",
                "entity": "Zetta Solutions" if re.search("zetta", text, re.I) else "GigaTECH",
                "title": title, "agency": source_name,
                "date": _parse_date(pub), "vehicles": tag(text), "url": link})

    # --- Google News RSS (multiple keyword queries — catches everything else) ---
    queries = ['"GigaTECH" contract award', '"GigaTECH" SDVOSB', '"Zetta Solutions" T4NG2', '"Zetta Solutions" OASIS',
               '"Zetta Solutions" award', '"GigaTECH" FAA eFAST', '"GigaTECH" Sierra7',
               '"GigaTECH" "Washington Technology"', '"Zetta Solutions" "Washington Technology"',
               '"GigaTECH" GovCon', '"Zetta Solutions" GovCon']
    for q in queries:
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:1y") + "&hl=en-US&gl=US&ceid=US:en"
        for title, link, pub, src, desc in _parse_rss(url):
            if not ENTITY_RE.search(title + " " + desc) or link in seen:
                continue
            seen.add(link)
            items.append({"id": iid("n", link), "kind": "news",
                "entity": "Zetta Solutions" if re.search("zetta", title, re.I) else "GigaTECH",
                "title": title, "agency": src or "", "date": _parse_date(pub),
                "vehicles": tag(title + " " + desc), "url": link})
    return items

# ---------------------------------------------------------------------------
# FPDS Atom Feed — live contract actions filed for our entities
# ---------------------------------------------------------------------------
FPDS_ATOM = "https://www.fpds.gov/ezsearch/FEEDS/ATOM?s=FPDS.GOV&FEED_NAME=PUBLIC&q="

def fpds():
    """Pull recent contract actions from FPDS for our entities (last 90 days)."""
    items = []
    ninety_ago = (dt.date.today() - dt.timedelta(days=90)).strftime("%Y/%m/%d")
    today_str = dt.date.today().strftime("%Y/%m/%d")
    ns = {"at": "http://www.w3.org/2005/Atom", "ns1": "https://www.fpds.gov/FPDS"}

    for name in ENTITIES:
        query = f'VENDOR_FULL_NAME:"{name}" LAST_MOD_DATE:[{ninety_ago},{today_str}]'
        url = FPDS_ATOM + urllib.parse.quote(query)
        try:
            data = urllib.request.urlopen(url, timeout=60).read()
            root = ET.fromstring(data)
        except Exception as e:
            print("fpds fail", name, e); continue

        for entry in root.findall("at:entry", ns):
            title_el = entry.findtext("at:title", "", ns)
            link_el = entry.find("at:link", ns)
            link = link_el.get("href", "") if link_el is not None else ""

            # Extract key fields from the FPDS content
            content = entry.find("at:content", ns)
            award_el = content.find(".//ns1:awardContractID", ns) if content is not None else None
            vendor_el = content.find(".//ns1:vendorName", ns) if content is not None else None
            agency_el = content.find(".//ns1:contractingOfficeName", ns) if content is not None else None
            amount_el = content.find(".//ns1:obligatedAmount", ns) if content is not None else None
            date_el = content.find(".//ns1:signedDate", ns) if content is not None else None
            piid_el = content.find(".//ns1:PIID", ns) if content is not None else None
            desc_el = content.find(".//ns1:descriptionOfContractRequirement", ns) if content is not None else None

            piid = piid_el.text if piid_el is not None and piid_el.text else ""
            vendor = vendor_el.text if vendor_el is not None and vendor_el.text else name
            desc = desc_el.text if desc_el is not None and desc_el.text else title_el or piid
            agency = agency_el.text if agency_el is not None and agency_el.text else ""
            signed = date_el.text if date_el is not None and date_el.text else ""
            try: amount = float(amount_el.text) if amount_el is not None and amount_el.text else None
            except ValueError: amount = None

            # Filter by UEI if present in the feed
            uei_el = content.find(".//ns1:UEINumber", ns) if content is not None else None
            uei = uei_el.text.strip() if uei_el is not None and uei_el.text else ""
            if ALLOWED_UEIS and uei and uei not in ALLOWED_UEIS:
                continue

            txt = f"{piid} {desc}"
            d = signed[:10] if signed else ""
            items.append({"id": iid("fpds", piid, signed), "kind": "prime", "entity": vendor,
                "title": desc[:120] or piid, "award_id": piid,
                "agency": agency, "amount": amount, "date": d,
                "vehicles": tag(txt), "url": link or f"https://www.fpds.gov/ezsearch/search.do?q=PIID:{urllib.parse.quote(piid)}"})
    return items

# ---------------------------------------------------------------------------
# CMMC news — ALL Cybersecurity Maturity Model Certification coverage
# Industry-wide, not filtered to GigaTECH/Zetta specifically
# ---------------------------------------------------------------------------
CMMC_RE = re.compile(
    r"\bCMMC\b|cybersecurity maturity model|NIST\s*800-171|NIST SP 800-171"
    r"|DFARS\s*252\.204-7012|DFARS\s*7021|DFARS\s*cybersecurity"
    r"|\bC3PAO\b|cyber certification|cyber compliance"
    r"|controlled unclassified information|\bCUI\b.{0,20}(?:requirement|rule|compliance|program|marking)"
    r"|supply chain\s+cyber|zero trust\s+(?:federal|dod|defense|government|contractor)"
    r"|FedRAMP\s+(?:high|moderate|authorization|compliance)",
    re.I)

# ---------------------------------------------------------------------------
# CMMC RSS feeds — two tiers:
#   1. CMMC-specific tag/category feeds (almost every article is a hit)
#   2. Broad GovCon/federal-cyber feeds (filtered by CMMC_RE)
# ---------------------------------------------------------------------------
CMMC_TAG_FEEDS = [
    # Pre-filtered feeds — every article is CMMC-relevant, no regex needed
    ("https://federalnewsnetwork.com/category/technology/cybersecurity/feed/", "Federal News Network"),
    ("https://fedscoop.com/tag/cybersecurity/feed/",         "FedScoop"),
    ("https://www.steelcloud.com/tag/cmmc/feed/",            "SteelCloud"),
    ("https://www.insidegovernmentcontracts.com/feed/",      "Inside Gov Contracts"),
    ("https://smallgovcon.com/feed/",                        "SmallGovCon"),
]

CMMC_BROAD_FEEDS = [
    # General feeds — need CMMC_RE filtering
    ("https://washingtontechnology.com/rss/all/",            "Washington Technology"),
    ("https://www.govconwire.com/feed/",                     "GovCon Wire"),
    ("https://www.executivegov.com/feed/",                   "ExecutiveGov"),
    ("https://federalnewsnetwork.com/feed/",                 "Federal News Network"),
    ("https://www.nextgov.com/rss/all/",                     "Nextgov/FCW"),
    ("https://www.meritalk.com/feed/",                       "MeriTalk"),
    ("https://cyberscoop.com/feed/",                         "CyberScoop"),
    ("https://defensescoop.com/feed/",                       "DefenseScoop"),
    ("https://www.c4isrnet.com/arc/outboundfeeds/rss/category/cyber/?outputType=xml", "C4ISRNet"),
]

def cmmc():
    """Collect ALL CMMC / cyber-compliance news — industry-wide."""
    items, seen = [], set()

    # --- Tier 1: CMMC-specific tag feeds (trust the tag, light filter) ---
    for feed_url, source_name in CMMC_TAG_FEEDS:
        for title, link, pub, _src, desc in _parse_rss(feed_url):
            if not link or link in seen:
                continue
            # Light filter: accept anything from a CMMC-tagged feed that mentions
            # cyber, compliance, contractor, NIST, DFARS, DoD, etc.
            text = title + " " + desc
            if not re.search(r"cyber|CMMC|NIST|DFARS|compliance|contractor|DoD|CUI|FedRAMP|zero trust|C3PAO|audit", text, re.I):
                continue
            seen.add(link)
            items.append({"id": iid("cmmc", link), "kind": "cmmc",
                "entity": "", "title": title, "agency": source_name,
                "date": _parse_date(pub), "vehicles": [], "url": link})

    # --- Tier 2: Broad GovCon/cyber feeds filtered by CMMC regex ---
    for feed_url, source_name in CMMC_BROAD_FEEDS:
        for title, link, pub, _src, desc in _parse_rss(feed_url):
            if not link or link in seen:
                continue
            text = title + " " + desc
            if not CMMC_RE.search(text):
                continue
            seen.add(link)
            items.append({"id": iid("cmmc", link), "kind": "cmmc",
                "entity": "", "title": title, "agency": source_name,
                "date": _parse_date(pub), "vehicles": [], "url": link})

    # --- Tier 3: Google News RSS — broad CMMC queries, 6-month window ---
    cmmc_queries = [
        "CMMC compliance",
        "CMMC 2.0",
        "CMMC certification",
        "CMMC final rule",
        "CMMC small business contractors",
        "CMMC assessment C3PAO",
        "CMMC defense contractors",
        "CMMC VA veterans affairs",
        "CMMC SDVOSB",
        "NIST 800-171 compliance contractors",
        "DFARS cybersecurity requirements",
        "CMMC cost small business",
        "CMMC timeline implementation",
        "CMMC level 2 requirements",
        "zero trust federal contractors",
        "FedRAMP authorization defense",
        "CUI compliance defense contractors",
        "CMMC DoD rule 2024 2025 2026",
        "CMMC news",
        "CMMC contractor cybersecurity news",
    ]
    for q in cmmc_queries:
        url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q + " when:6m") + "&hl=en-US&gl=US&ceid=US:en"
        for title, link, pub, src, desc in _parse_rss(url):
            if not link or link in seen:
                continue
            text = title + " " + desc
            if not CMMC_RE.search(text):
                continue
            seen.add(link)
            items.append({"id": iid("cmmc", link), "kind": "cmmc",
                "entity": "", "title": title, "agency": src or "",
                "date": _parse_date(pub), "vehicles": [], "url": link})

    print(f"  cmmc: {len(items)} articles")
    return items

if __name__ == "__main__":
    old = {i["id"]: i for i in (json.loads(OUT.read_text())["items"] if OUT.exists() else [])}
    for i in awards() + fpds() + news() + cmmc():
        i["first_seen"] = old.get(i["id"], {}).get("first_seen", TODAY)
        old[i["id"]] = i
    items = sorted(old.values(), key=lambda i: i.get("date") or "", reverse=True)
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps({"updated": dt.datetime.now(dt.timezone.utc).isoformat(), "items": items}, indent=1))
    print(len(items), "items")
