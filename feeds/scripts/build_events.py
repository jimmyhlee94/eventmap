#!/usr/bin/env python3
"""Pull Triangle event feeds into data/events.json (+ .js, .geojson). Stdlib only.
Usage: python3 scripts/build_events.py [days]"""
import json, os, re, sys, time, html, hashlib, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/New_York")
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UA = "eventmap-research/0.1"
DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 7
FIRST = datetime.now(TZ).date()
LAST = FIRST + timedelta(days=DAYS - 1)
SOURCES = json.loads((DATA / "sources.json").read_text())["verified"]
GEO_CACHE = DATA / "geocode_cache.json"
geo_cache = json.loads(GEO_CACHE.read_text()) if GEO_CACHE.exists() else {}

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")

def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()

def num(v):
    try: return float(v)
    except (TypeError, ValueError): return None

def ev(title, start, end=None, all_day=False, venue="", address="", lat=None, lng=None, url="", cats=()):
    return dict(title=clean(title), start=start, end=end, all_day=all_day, venue=clean(venue),
                address=clean(address), lat=num(lat), lng=num(lng), url=url or "", categories=list(cats))

def localist(src):
    page = 1
    while True:
        d = json.loads(get(f"{src['url']}?start={FIRST}&end={LAST}&pp=100&page={page}"))
        for w in d["events"]:
            e = w["event"]; g = e.get("geo") or {}
            cats = [t["name"] for t in (e.get("filters") or {}).get("event_types", [])]
            for i in e["event_instances"]:
                i = i["event_instance"]
                yield ev(e["title"], datetime.fromisoformat(i["start"]),
                         datetime.fromisoformat(i["end"]) if i.get("end") else None, i.get("all_day", False),
                         e.get("location_name"), e.get("address"), g.get("latitude"), g.get("longitude"),
                         e.get("localist_url"), cats)
        if page >= d["page"]["total"]: return
        page += 1

def utc(s):
    return datetime.strptime(s, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone(TZ)

def bedework(src):  # Duke
    for w in json.loads(get(f"{src['url']}?future_days={DAYS}"))["events"]:
        e = w["event"]; s = e["start"]; n = e.get("end") or {}
        loc = e.get("location") or {}
        yield ev(e["summary"], utc(s["utcdate"]), utc(n["utcdate"]) if n.get("utcdate") else None,
                 s.get("allday") == "true", loc.get("address"), "", url=e.get("eventlink") or e.get("link"))

def libcal(src):
    page, got = 1, 0
    while True:
        d = json.loads(get(f"{src['url']}&perpage=48&page={page}"))
        rows = d.get("results") or []
        for e in rows:
            when = lambda v: datetime.fromisoformat(v).replace(tzinfo=TZ) if v else None
            campus = e.get("campus") or ""
            m = re.match(r"(.*?)\s*\((.*)\)\s*$", campus)
            venue, addr = (m.group(1), m.group(2) + ", Durham, NC") if m else (campus or e.get("location"), "")
            yield ev(e["title"], when(e["startdt"]), when(e.get("enddt")), e.get("all_day", False), venue, addr,
                     url=e.get("url"), cats=["Library"])
        got += len(rows)
        if not rows or got >= d.get("total_results", 0): return
        page += 1
        time.sleep(0.5)

def civicplus(src):
    root = ET.fromstring(get(src["url"]).lstrip("﻿ \r\n"))
    for item in root.iter("item"):
        f = {c.tag.split("}")[-1]: (c.text or "") for c in item}
        dates = re.findall(r"[A-Z][a-z]+ \d{1,2}, \d{4}", f.get("EventDates", ""))
        if not dates: continue
        times = re.findall(r"\d{1,2}:\d{2} [AP]M", f.get("EventTimes", ""))
        def at(d, t): return datetime.strptime(f"{d} {t}", "%B %d, %Y %I:%M %p").replace(tzinfo=TZ)
        start = at(dates[0], times[0] if times else "12:00 AM")
        end = at(dates[-1], times[1]) if len(times) > 1 and times[1] != "11:59 PM" else None
        if not end and len(dates) > 1: end = at(dates[-1], "11:59 PM")
        parts = [clean(p) for p in re.split(r"<br\s*/?>", f.get("Location", "")) if clean(p)]
        yield ev(f.get("title"), start, end, not times, "", ", ".join(parts), url=f.get("link"), cats=["Government"])

def simpleview(src):  # tourism bureaus: RSS for the list, event page JSON-LD for place
    for item in ET.fromstring(get(src["url"]).strip()).iter("item"):
        link = item.findtext("link", "")
        dates = [datetime.strptime(d, "%m/%d/%Y").replace(tzinfo=TZ)
                 for d in re.findall(r"\d{2}/\d{2}/\d{4}", item.findtext("description", ""))]
        if not dates or dates[0].date() > LAST or dates[-1].date() < FIRST: continue
        venue = address = ""; lat = lng = None
        try:
            page = get(link); time.sleep(1)
            for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
                d = json.loads(raw)
                for node in d.get("@graph", [d]):
                    if "Event" in str(node.get("@type")) and node.get("location"):
                        loc = node["location"]; loc = loc[0] if isinstance(loc, list) else loc
                        a = loc.get("address") or {}; g = loc.get("geo") or {}
                        venue = loc.get("name", "")
                        address = a if isinstance(a, str) else ", ".join(
                            x for x in [a.get("streetAddress"), a.get("addressLocality"), a.get("postalCode")] if x)
                        lat, lng = g.get("latitude"), g.get("longitude")
        except Exception as e:
            print("  detail failed:", link, e)
        yield ev(item.findtext("title"), dates[0], dates[-1], True, venue, address, lat, lng, link,
                 [c.text.strip() for c in item.findall("category") if c.text])

def curated(src):  # hand-checked list in data/starter_events.json
    for x in json.loads((DATA / "starter_events.json").read_text()):
        at = lambda v: datetime.fromisoformat(v).replace(tzinfo=TZ) if v else None
        r = ev(x["title"], at(x["start"]), at(x["end"]), not x["time_known"], x["venue"], x["address"], url=x["url"], cats=[x["category"]])
        r["time_known"] = x["time_known"]
        yield r

def tm_key():
    """TICKETMASTER_API_KEY from the environment or ../.env/.env (kept outside the repo)."""
    f = next((d / ".env" / ".env" for d in ROOT.parents if (d / ".env" / ".env").is_file()), ROOT / "missing")
    if os.environ.get("TICKETMASTER_API_KEY"): return os.environ["TICKETMASTER_API_KEY"]
    m = re.search(r"^TICKETMASTER_API_KEY=(\S+)", f.read_text(), re.M) if f.is_file() else None
    return m.group(1) if m else None

def ticketmaster(src):
    key = tm_key()
    if not key: raise RuntimeError("no TICKETMASTER_API_KEY, skipped")
    zulu = lambda d, t: datetime.combine(d, t, TZ).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    page = 0
    while True:
        q = urllib.parse.urlencode(dict(apikey=key, geoPoint="dnrv", radius=35, unit="miles", size=200, page=page,
            sort="date,asc", startDateTime=zulu(FIRST, datetime.min.time()), endDateTime=zulu(LAST, datetime.max.time())))
        d = json.loads(get(f"{src['url']}?{q}"))
        for e in d.get("_embedded", {}).get("events", []):
            s = e["dates"]["start"]
            if not s.get("localDate") or e["dates"].get("status", {}).get("code") in ("cancelled", "postponed"): continue
            start = datetime.fromisoformat(f"{s['localDate']}T{s.get('localTime', '00:00:00')}").replace(tzinfo=TZ)
            v = (e.get("_embedded", {}).get("venues") or [{}])[0]; loc = v.get("location") or {}
            addr = ", ".join(x for x in [(v.get("address") or {}).get("line1"), (v.get("city") or {}).get("name"), v.get("postalCode")] if x)
            r = ev(e["name"], start, None, "localTime" not in s, v.get("name"), addr, loc.get("latitude"), loc.get("longitude"),
                   e.get("url"), [c["segment"]["name"] for c in e.get("classifications", [])[:1] if c.get("segment")])
            r["time_known"] = "localTime" in s
            yield r
        page += 1
        if page >= d.get("page", {}).get("totalPages", 0) or page >= 5: return
        time.sleep(0.3)

LOCAL = r"(Durham|Chapel Hill|Raleigh|Cary), (N\.?C\.?),?\s*"

def venue_point(name, city):
    """OpenStreetMap Nominatim, only for a handful of athletics venues: cached, at most 1 request a second."""
    key = f"venue:{name}, {city}"
    if key not in geo_cache:
        time.sleep(1.1)
        q = urllib.parse.urlencode(dict(q=f"{name}, {city}, NC", format="json", limit=1))
        try:
            hit = json.loads(get("https://nominatim.openstreetmap.org/search?" + q))
        except Exception as e:
            print("  venue lookup failed:", name, e); return None
        geo_cache[key] = [float(hit[0]["lat"]), float(hit[0]["lon"])] if hit else None
    return geo_cache[key]

def athletics(src):  # university athletics iCal; local venues only
    text = re.sub(r"\r?\n[ \t]", "", get(src["url"]))
    for block in text.split("BEGIN:VEVENT")[1:]:
        f = {}
        for line in block.split("END:VEVENT")[0].splitlines():
            k, sep, v = line.partition(":")
            if sep: f.setdefault(k.split(";")[0], v.replace("\\,", ",").replace("\\n", " "))
        loc, when = f.get("LOCATION", ""), f.get("DTSTART", "")
        m = re.match(LOCAL + r"(.*)", loc)
        if not m or not when: continue
        timed = "T" in when
        start = utc(when) if timed else datetime.strptime(when, "%Y%m%d").replace(tzinfo=TZ)
        city, venue = m.group(1), m.group(3).strip()
        pt = venue_point(venue, city) if venue else None
        r = ev(re.sub(r"^\[[A-Z]\]\s*", "", f.get("SUMMARY", "")), start, None, not timed, venue or city, "",
               pt[0] if pt else None, pt[1] if pt else None, html.unescape(f.get("URL", "")), ["College sports"])
        r["time_known"] = timed
        yield r

PARSERS = dict(athletics=athletics, ticketmaster=ticketmaster, curated=curated, localist=localist, bedework=bedework, libcal=libcal, civicplus=civicplus, simpleview=simpleview)

def geocode(address):
    """US Census geocoder (free, no key). Only for real street addresses."""
    if not re.match(r"\d+ ", address): return None
    if address not in geo_cache:
        q = urllib.parse.urlencode(dict(address=address, benchmark="Public_AR_Current", format="json"))
        try:
            m = json.loads(get("https://geocoding.geo.census.gov/geocoder/locations/onelineaddress?" + q))["result"]["addressMatches"]
        except Exception as e:
            print("  geocode failed:", address, e); return None
        geo_cache[address] = [m[0]["coordinates"]["y"], m[0]["coordinates"]["x"]] if m else None
    return geo_cache[address]

events, seen, report = [], {}, {}
for src in [dict(name="Starter list", type="curated", area="Starter list")] + SOURCES:
    n = 0
    try:
        for e in PARSERS[src["type"]](src):
            if not e["start"] or not e["title"] or re.match(r"(?i)\W*(cancell?ed|postponed)", e["title"]): continue
            first = e["start"].astimezone(TZ).date()
            last = (e["end"] or e["start"]).astimezone(TZ).date()
            if last < FIRST or (first > LAST and src["type"] != "curated"): continue
            n += 1
            e["ongoing"] = (last - first).days > 1
            key = (re.sub(r"[^a-z0-9]", "", e["title"].lower()), None if e["ongoing"] else e["start"].isoformat())
            if src["type"] == "athletics":  # both schools list the same game
                key = ("game", e["start"].isoformat(), e["venue"][-12:])
            if key in seen:
                old = seen[key]
                if src["name"] not in old["sources"]: old["sources"].append(src["name"])
                if old["lat"] is None: old.update(lat=e["lat"], lng=e["lng"])
                continue
            e.update(sources=[src["name"]], area=src["area"], time_known=e.get("time_known", src["type"] != "simpleview"))
            seen[key] = e; events.append(e)
        report[src["name"]] = n
    except Exception as ex:
        report[src["name"]] = f"FAILED: {ex}"
    print(src["name"], report[src["name"]], flush=True)

for e in events:
    if e["lat"] is None:
        hit = geocode(e["address"])
        if hit: e["lat"], e["lng"] = hit
    # drop coordinates far outside the Triangle (bad source data, online events)
    if e["lat"] is not None and not (35.4 < e["lat"] < 36.4 and -79.6 < (e["lng"] or 0) < -78.2):
        e["lat"] = e["lng"] = None
    e["id"] = hashlib.sha1(f"{e['title']}|{e['start']}".encode()).hexdigest()[:12]
    e["start"] = e["start"].astimezone(TZ).isoformat()
    e["end"] = e["end"].astimezone(TZ).isoformat() if e["end"] else None
events.sort(key=lambda e: e["start"])
GEO_CACHE.write_text(json.dumps(geo_cache, indent=1))
out = dict(generated=datetime.now(TZ).isoformat(timespec="seconds"), first=str(FIRST), last=str(LAST),
           source_counts=report, events=events)
(DATA / "events.json").write_text(json.dumps(out, indent=1))
(DATA / "events.js").write_text("window.EVENT_DATA=" + json.dumps(out) + ";")
(DATA / "events.geojson").write_text(json.dumps(dict(type="FeatureCollection", features=[
    dict(type="Feature", geometry=dict(type="Point", coordinates=[e["lng"], e["lat"]]), properties=e)
    for e in events if e["lat"] is not None])))
print(f"total {len(events)}, mapped {sum(e['lat'] is not None for e in events)}, {FIRST} to {LAST}")
