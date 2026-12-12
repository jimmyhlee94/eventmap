#!/usr/bin/env python3
"""
Triangle Pulse: a living, time-scrubbable map of events across the Triangle
(Raleigh, Durham, Cary, Chapel Hill).

  ingest   Tavily finds events (a month back to two weeks ahead) and their buzz,
           Claude turns pages into structured facts and scores hype,
           Open-Meteo adds weather, Nominatim/OSRM add places and drive times.
           -> data/pulse.json
  serve    HTTP + WebSocket server: serves index.html, holds the shared view state,
           runs the Datalog insights and planner, exposes the agent tool API.
  mcp      stdio MCP server whose tools drive the live map (proxy to `serve`).
  ctl      the same tools from the command line:  python pulse.py ctl set_time time=2026-12-19T19:00
  query    run a Datalog query against the data:  python pulse.py query "crunch(Area, Day, Load)"

Keys come from .env (TAVILY_API_KEY, ANTHROPIC_API_KEY); only `ingest` needs them.
"""

import argparse
import base64
import hashlib
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal, Optional

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("PULSE_DATA", ROOT / "data" / "pulse.json"))
CACHE = ROOT / "data" / "cache"
MODEL = "claude-opus-5-5"
UA = "triangle-pulse/0.1 (hackathon demo)"
TZ = "America/New_York"

AREAS = {"Raleigh": (35.7796, -78.6382), "Durham": (35.9940, -78.8986),
         "Cary": (35.7915, -78.7811), "Chapel Hill": (35.9132, -79.0558)}
BBOX = (-79.35, 35.50, -78.40, 36.20)                      # west, south, east, north
DEFAULT_PINS = [("Duke Chapel", 36.0019, -78.9403), ("Old Well", 35.9121, -79.0512),
                ("NC State Belltower", 35.7863, -78.6633), ("Koka Booth Amphitheatre", 35.7292, -78.7954)]
# Popularity 1-5 is our own estimate (labeled as such in the UI).
PARKS = [("Umstead State Park", "Raleigh", 35.8907, -78.7505, 5), ("Dorothea Dix Park", "Raleigh", 35.7672, -78.6631, 5),
         ("Pullen Park", "Raleigh", 35.7783, -78.6618, 4), ("Lake Johnson Park", "Raleigh", 35.7642, -78.7166, 3),
         ("Sarah P. Duke Gardens", "Durham", 36.0022, -78.9330, 5), ("Eno River State Park", "Durham", 36.0761, -79.0050, 4),
         ("American Tobacco Trail", "Durham", 35.9620, -78.9050, 3), ("Bond Park", "Cary", 35.7820, -78.8150, 4),
         ("Jordan Lake", "Cary", 35.7400, -79.0300, 4), ("NC Botanical Garden", "Chapel Hill", 35.8990, -79.0310, 3),
         ("Carolina North Forest", "Chapel Hill", 35.9370, -79.0580, 2)]
LOCAL_SOURCES = {"wral.com": "WRAL", "newsobserver.com": "News & Observer", "indyweek.com": "INDY Week",
                 "axios.com/local/raleigh": "Axios Raleigh", "reddit.com/r/raleigh": "r/raleigh",
                 "reddit.com/r/bullcity": "r/bullcity", "chapelboro.com": "Chapelboro", "wunc.org": "WUNC"}
CALENDAR_DOMAINS = ["visitraleigh.com", "discoverdurham.com", "visitcary.org", "visitchapelhill.org", "indyweek.com",
                    "dpacnc.com", "carolinatheatre.org", "catscradle.com", "boothamphitheatre.com", "lenovocenter.com",
                    "redhatamphitheater.com", "raleighmag.com", "chapelboro.com"]
CATEGORIES = ["music", "arts", "food", "sports", "family", "outdoors", "community", "market", "nightlife", "talk"]


def log(msg):
    print(f"[pulse] {msg}", file=sys.stderr, flush=True)


def load_env():
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            m = re.match(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)\s*$", line)
            val = m.group(2).strip().strip('"').strip("'") if m else ""
            if m and val and not val.endswith("...") and not os.environ.get(m.group(1)):   # skip template placeholders
                os.environ[m.group(1)] = val


class TavilyCLI:
    """Tavily through the `tvly` CLI and its saved login (`tvly login`), for when no TAVILY_API_KEY is set."""
    FLAGS = {"search_depth": "--depth", "max_results": "--max-results", "topic": "--topic", "time_range": "--time-range",
             "start_date": "--start-date", "end_date": "--end-date", "include_raw_content": "--include-raw-content",
             "include_domains": "--include-domains", "exclude_domains": "--exclude-domains", "country": "--country"}

    def __init__(self, exe):
        self.exe = exe
        # the CLI needs a recent Node: prefer the one installed next to it
        self.env = {**os.environ, "PATH": os.path.dirname(os.path.abspath(exe)) + os.pathsep + os.environ.get("PATH", "")}

    def _run(self, args):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "r.json")
            r = subprocess.run([self.exe, *args, "-o", out], env=self.env, capture_output=True, text=True, timeout=240)
            if r.returncode or not os.path.exists(out):
                raise RuntimeError((r.stderr or r.stdout).strip()[-300:])
            return json.loads(Path(out).read_text())

    def search(self, query, **kw):
        # The CLI login can't return page text with a search, so full pages come from a second `extract` call.
        raw = kw.pop("include_raw_content", None)
        args = ["search", query, "--include-published-date"]
        for k, v in kw.items():
            if v is None or k not in self.FLAGS:
                continue
            args += [self.FLAGS[k], ",".join(v) if isinstance(v, (list, tuple)) else str(v)]
        return self._run(args)

    def extract(self, urls, **kw):
        return self._run(["extract", *urls, "--format", "markdown"])


def tavily_client():
    if os.environ.get("TAVILY_API_KEY"):
        from tavily import TavilyClient
        return TavilyClient(api_key=os.environ["TAVILY_API_KEY"]), "API key"
    exe = shutil.which("tvly")
    if exe:
        return TavilyCLI(exe), "tvly CLI login"
    return None, None


def slug(s, n=48):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:n] or "x"


def hhmm(m):
    m = int(round(m))
    return f"{m // 60 % 24:02d}:{m % 60:02d}"


def to_min(s):
    h, m = (s or "00:00").split(":")[:2]
    return int(h) * 60 + int(m)


def haversine_km(a, b):
    (la1, lo1), (la2, lo2) = a, b
    p = math.pi / 180
    h = math.sin((la2 - la1) * p / 2) ** 2 + math.cos(la1 * p) * math.cos(la2 * p) * math.sin((lo2 - lo1) * p / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def in_bbox(lat, lng):
    return BBOX[1] <= lat <= BBOX[3] and BBOX[0] <= lng <= BBOX[2]


def nearest_area(lat, lng):
    return min(AREAS, key=lambda a: haversine_km((lat, lng), AREAS[a]))


def http_json(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def cached(name, fn, max_age_h=None):
    """JSON file cache under data/cache."""
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"{name}.json"
    if p.exists() and (max_age_h is None or time.time() - p.stat().st_mtime < max_age_h * 3600):
        return json.loads(p.read_text())
    v = fn()
    p.write_text(json.dumps(v))
    return v


# =========================================================================== data cleaning

NAME_STOP = {"the", "a", "an", "and", "of", "at", "in", "on", "for", "with", "annual", "nc", "presents", "live", "event",
             "2025", "2026", "2027"}
NAME_SYN = {"championship": "final", "championships": "final", "finals": "final", "fest": "festival", "xmas": "christmas",
            "womens": "women", "mens": "men"}


def name_tokens(name):
    toks = re.findall(r"[a-z0-9]+", name.lower().replace("'", ""))
    out = set()
    for t in toks:
        if t in NAME_STOP or re.fullmatch(r"\d+(st|nd|rd|th)", t):
            continue
        out.add(NAME_SYN.get(t, t))
    return out


def same_event(a, b):
    """Two listings of one event: same day, nearby, and nearly the same name. One name contained in the other
    allows up to 3 km (parade routes, campuses); a one-word name must be at the same spot."""
    if a["date"] != b["date"]:
        return False
    km = haversine_km((a["lat"], a["lng"]), (b["lat"], b["lng"]))
    ta, tb = name_tokens(a["name"]), name_tokens(b["name"])
    if not ta or not tb or km > 8:
        return False
    small, big = sorted((ta, tb), key=len)
    reach = 8 if len(small) >= 3 else 3 if len(small) == 2 else 0.3    # longer shared names may sit further apart
    if small <= big and len(big) <= len(small) + 2 and km <= reach:
        return True
    return km <= 1.0 and len(ta & tb) / len(ta | tb) >= 0.6


def simplify_venue(v):
    v = re.split(r"\s+(?:at|@)\s+|\s+[-–(]\s*|,", v, maxsplit=1)[0]
    return v.strip()


def clean_events(events, relocate=False):
    """One position per venue (OpenStreetMap when found, else the median of Claude's guesses), then merge
    duplicate listings of the same event. With relocate=True, venues only Claude placed are looked up again
    in OpenStreetMap by a simpler name (1 request/second, cached)."""
    by_venue = defaultdict(list)
    for e in events:
        by_venue[slug(e["venue"], 40)].append(e)
    moved = 0
    for vid, evs in by_venue.items():
        osm = [e for e in evs if e.get("geo") == "osm"]
        if osm:
            la, lo, geo = osm[0]["lat"], osm[0]["lng"], "osm"
        else:
            lats, lngs = sorted(e["lat"] for e in evs), sorted(e["lng"] for e in evs)
            la, lo, geo = lats[len(lats) // 2], lngs[len(lngs) // 2], "claude"
            if relocate:
                name, area = simplify_venue(evs[0]["venue"]), evs[0]["area"]
                for q in (f"{name}, {area}, NC", f"{evs[0]['venue']}, NC"):
                    try:
                        _, gla, glo = geocode(q)
                    except Exception:
                        continue
                    if in_bbox(gla, glo) and haversine_km((gla, glo), (la, lo)) < 25:
                        la, lo, geo = gla, glo, "osm"
                        break
        town = re.match(r"\s*downtown (raleigh|durham|cary|chapel hill)\b", evs[0]["venue"].lower())
        if town:                                            # "Downtown X ..." belongs downtown, whatever a lookup says
            center = AREAS[town.group(1).title()]
            if haversine_km(center, (la, lo)) > 2:
                la, lo, geo = center[0], center[1], "downtown"
        for e in evs:
            if (round(e["lat"], 5), round(e["lng"], 5)) != (round(la, 5), round(lo, 5)):
                moved += 1
            e["lat"], e["lng"], e["geo"] = la, lo, geo
    # merge duplicates: keep the listing with the most hype, then the biggest crowd
    rank = lambda e: ((e.get("hype") or {}).get("score", 1), e.get("crowd_expected") or 0, len(json.dumps(e)))
    by_day = defaultdict(list)
    for e in events:
        by_day[e["date"]].append(e)
    kept, merged = [], 0
    for day, evs in by_day.items():
        groups = []
        for e in sorted(evs, key=rank, reverse=True):
            g = next((g for g in groups if same_event(g[0], e)), None)
            if g:
                g.append(e)
                merged += 1
            else:
                groups.append([e])
        for g in groups:
            keep = dict(g[0])
            if len(g) > 1:
                keep["merged_from"] = sorted({x["name"] for x in g[1:]} - {keep["name"]})
            kept.append(keep)
    return sorted(kept, key=lambda e: (e["date"], e["start"])), moved, merged


def clean_cmd(args):
    path = Path(args.data) if args.data else DATA
    db = json.loads(path.read_text())
    n = len(db["events"])
    db["events"], moved, merged = clean_events(db["events"], relocate=True)
    path.write_text(json.dumps(db, indent=1))
    log(f"{n} -> {len(db['events'])} events ({merged} duplicates merged, {moved} event positions corrected); wrote {path}")


# =========================================================================== Datalog
# A small bottom-up Datalog engine: stratified negation, arithmetic, comparisons,
# head aggregates (sum/count/max/min) and a few generator builtins. Every derived
# fact remembers the rule and bindings that produced it, so the UI can show *why*.

TIME_VARS = {"T", "A", "L", "S", "En", "W0", "W1", "By", "SA", "SB", "EA", "EB", "Leave"}
DUR_VARS = {"M", "D", "Slack", "W", "Worst", "Drive"}
VAR_RE = re.compile(r"^[A-Z_][A-Za-z0-9_]*$")


def _split_top(s, sep=","):
    out, depth, q, cur = [], 0, False, ""
    for ch in s:
        if ch == '"':
            q = not q
        if not q:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == sep and depth == 0:
                out.append(cur.strip())
                cur = ""
                continue
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


class Datalog:
    BUILTINS = {}

    def __init__(self):
        self.facts = defaultdict(set)
        self.rules = []
        self.prov = {}
        self._idx = {}
        self._anon = 0

    # ---------------------------------------------------------------- parsing
    def _arg(self, a):
        a = a.strip()
        if a == "_":
            self._anon += 1
            return ("var", f"_{self._anon}")
        m = re.match(r"^(sum|count|max|min)\((\w+)\)$", a)
        if m:
            return ("agg", m.group(1), m.group(2))
        if VAR_RE.match(a):
            return ("var", a)
        if a.startswith('"'):
            return ("const", a[1:-1])
        try:
            return ("const", int(a))
        except ValueError:
            try:
                return ("const", float(a))
            except ValueError:
                return ("const", a)

    def _atom(self, s):
        m = re.match(r"^([a-z_][a-z0-9_]*)\((.*)\)$", s.strip(), re.S)
        if not m:
            raise ValueError(f"bad atom: {s}")
        return m.group(1), [self._arg(x) for x in _split_top(m.group(2))]

    def _literal(self, s):
        s = s.strip()
        if s.startswith("not "):
            p, args = self._atom(s[4:])
            return {"t": "atom", "pred": p, "args": args, "neg": True, "src": s}
        if re.match(r"^[a-z_][a-z0-9_]*\(.*\)$", s, re.S):
            p, args = self._atom(s)
            return {"t": "atom", "pred": p, "args": args, "neg": False, "src": s}
        q = False
        for i, ch in enumerate(s):
            if ch == '"':
                q = not q
            if q:
                continue
            for op in ("<=", ">=", "!=", "==", "<", ">", "="):
                if s.startswith(op, i):
                    lhs, rhs = s[:i].strip(), s[i + len(op):].strip()
                    return {"t": "cmp", "op": op, "lhs": lhs, "rhs": rhs, "src": s,
                            "lc": self._expr(lhs), "rc": self._expr(rhs)}
        raise ValueError(f"bad literal: {s}")

    @staticmethod
    def _expr(e):
        parts = re.split(r'("[^"]*")', e)
        for i in range(0, len(parts), 2):
            parts[i] = re.sub(r"\b([A-Z_][A-Za-z0-9_]*)\b", r"B['\1']", parts[i])
        return compile("".join(parts), "<rule>", "eval")

    def add_rules(self, text):
        doc = []
        for stmt in re.split(r"\.\s*(?:\n|$)", text):
            lines = []
            for line in stmt.strip().splitlines():
                if line.strip().startswith("%"):
                    doc.append(line.strip().lstrip("% "))
                elif line.strip():
                    lines.append(line.strip())
            if not lines:
                continue
            src = " ".join(lines)
            head, _, body = src.partition(":-")
            hp, hargs = self._atom(head)
            rule = {"head": hp, "hargs": hargs, "body": [self._literal(b) for b in _split_top(body)] if body else [],
                    "src": src + ".", "doc": " ".join(doc), "agg": any(a[0] == "agg" for a in hargs)}
            self.rules.append(rule)
            doc = []

    def add(self, pred, *args):
        self.facts[pred].add(tuple(args))

    # ---------------------------------------------------------------- evaluation
    def _index(self, pred, pos):
        key = (pred, pos)
        n = len(self.facts[pred])
        hit = self._idx.get(key)
        if hit and hit[0] == n:
            return hit[1]
        d = defaultdict(list)
        for f in self.facts[pred]:
            d[tuple(f[i] for i in pos)].append(f)
        self._idx[key] = (n, d)
        return d

    @staticmethod
    def _eval(code, b):
        return eval(code, {"__builtins__": {}, "max": max, "min": min, "abs": abs, "round": round}, {"B": b})

    def _solve(self, body, i, b):
        if i == len(body):
            yield b
            return
        lit = body[i]
        if lit["t"] == "cmp":
            op, lhs, rhs = lit["op"], lit["lhs"], lit["rhs"]
            if op == "=" and VAR_RE.match(lhs) and lhs not in b:
                nb = dict(b)
                nb[lhs] = self._eval(lit["rc"], b)
                yield from self._solve(body, i + 1, nb)
                return
            if op == "=" and VAR_RE.match(rhs) and rhs not in b:
                nb = dict(b)
                nb[rhs] = self._eval(lit["lc"], b)
                yield from self._solve(body, i + 1, nb)
                return
            l, r = self._eval(lit["lc"], b), self._eval(lit["rc"], b)
            ok = {"<": l < r, "<=": l <= r, ">": l > r, ">=": l >= r, "!=": l != r, "==": l == r, "=": l == r}[op]
            if ok:
                yield from self._solve(body, i + 1, b)
            return
        args = lit["args"]
        vals = [a[1] if a[0] == "const" else b.get(a[1], None) if a[0] == "var" else None for a in args]
        bound = [a[0] == "const" or (a[0] == "var" and a[1] in b) for a in args]
        if lit["pred"] in self.BUILTINS:
            for tup in self.BUILTINS[lit["pred"]](vals, bound):
                nb = self._bind(args, tup, b)
                if nb is not None:
                    yield from self._solve(body, i + 1, nb)
            return
        pos = tuple(k for k, bd in enumerate(bound) if bd)
        cands = self._index(lit["pred"], pos).get(tuple(vals[k] for k in pos), [])
        if lit["neg"]:
            if not cands:
                yield from self._solve(body, i + 1, b)
            return
        for f in cands:
            nb = self._bind(args, f, b)
            if nb is not None:
                yield from self._solve(body, i + 1, nb)

    @staticmethod
    def _bind(args, tup, b):
        if len(tup) != len(args):
            return None
        nb = None
        for a, v in zip(args, tup):
            if a[0] == "var":
                cur = (nb or b).get(a[1], _MISSING)
                if cur is _MISSING:
                    nb = nb or dict(b)
                    nb[a[1]] = v
                elif cur != v:
                    return None
            elif a[0] == "const" and a[1] != v:
                return None
        return nb if nb is not None else b

    def _strata(self):
        st = defaultdict(int)
        for _ in range(len(self.rules) + 2):
            changed = False
            for r in self.rules:
                for lit in r["body"]:
                    if lit["t"] == "atom" and lit["pred"] not in self.BUILTINS:
                        need = st[lit["pred"]] + (1 if lit["neg"] or r["agg"] else 0)
                        if need > st[r["head"]]:
                            st[r["head"]] = need
                            changed = True
            if not changed:
                break
        return st

    def run(self):
        st = self._strata()
        for level in sorted({st[r["head"]] for r in self.rules}):
            rules = [(i, r) for i, r in enumerate(self.rules) if st[r["head"]] == level]
            for i, r in rules:
                if r["agg"]:
                    self._run_agg(i, r)
            plain = [(i, r) for i, r in rules if not r["agg"]]
            while True:
                new = []
                for i, r in plain:
                    for b in self._solve(r["body"], 0, {}):
                        head = tuple(a[1] if a[0] == "const" else b[a[1]] for a in r["hargs"])
                        if head not in self.facts[r["head"]] and (r["head"], head) not in self.prov:
                            self.prov[(r["head"], head)] = (i, {k: v for k, v in b.items() if not k.startswith("_")})
                            new.append((r["head"], head))
                if not new:
                    break
                for p, h in new:
                    self.facts[p].add(h)

    def _run_agg(self, i, r):
        groups = defaultdict(dict)
        for b in self._solve(r["body"], 0, {}):
            key = tuple(None if a[0] == "agg" else (a[1] if a[0] == "const" else b[a[1]]) for a in r["hargs"])
            groups[key][tuple(sorted(b.items()))] = b
        for key, sols in groups.items():
            head = list(key)
            for k, a in enumerate(r["hargs"]):
                if a[0] == "agg":
                    xs = [s[a[2]] for s in sols.values()]
                    head[k] = {"sum": sum, "count": len, "max": max, "min": min}[a[1]](xs)
            head = tuple(head)
            self.facts[r["head"]].add(head)
            self.prov[(r["head"], head)] = (i, {"n": len(sols)})

    # ---------------------------------------------------------------- queries & proofs
    def query(self, text, limit=200):
        p, args = self._atom(text)
        lit = {"t": "atom", "pred": p, "args": args, "neg": False}
        out = []
        for b in self._solve([lit], 0, {}):
            fact = tuple(a[1] if a[0] == "const" else b[a[1]] for a in args)
            out.append({"fact": fact, "bindings": {k: v for k, v in b.items() if not k.startswith("_")}})
            if len(out) >= limit:
                break
        return out

    @staticmethod
    def fmt(var, v):
        if isinstance(v, (int, float)) and var in TIME_VARS:
            return hhmm(v)
        if isinstance(v, (int, float)) and var in DUR_VARS:
            return f"{int(v)}m"
        if isinstance(v, str):
            return f'"{v}"' if (not re.match(r"^[a-z][a-z0-9_-]*$", v) or "-" in v) and len(v) < 60 else v
        return str(v)

    def explain(self, pred, fact):
        """The rule that derived a fact, with its variables filled in."""
        hit = self.prov.get((pred, tuple(fact)))
        if not hit:
            return {"fact": f"{pred}({', '.join(map(str, fact))})", "rule": None, "ground": None, "doc": "input fact"}
        i, b = hit
        r = self.rules[i]
        ground = r["src"]
        if not r["agg"]:
            ground = re.sub(r'("[^"]*")|\b([A-Z][A-Za-z0-9]*)\b',
                            lambda m: m.group(1) or (self.fmt(m.group(2), b[m.group(2)]) if m.group(2) in b else m.group(2)),
                            r["src"])
        return {"fact": f"{pred}({', '.join(self.fmt('', x) for x in fact)})", "rule": r["src"], "ground": ground,
                "doc": r["doc"], "name": r["head"]}


_MISSING = object()


def _bi_unvisited(vals, bound):
    e, path = vals
    if e not in path.split("/"):
        yield (e, path)


def _bi_member(vals, bound):
    for e in [x for x in vals[1].split("/") if x]:
        yield (e, vals[1])


def _bi_edge(vals, bound):
    xs = [x for x in vals[0].split("/") if x]
    for a, b in zip(xs, xs[1:]):
        yield (vals[0], a, b)


Datalog.BUILTINS = {"unvisited": _bi_unvisited, "member": _bi_member, "edge": _bi_edge}

# Insights over the whole time range. Facts come from Claude + Tavily (events, crowds, hype),
# Open-Meteo (weather), OSRM (drive times) and the pins on the map.
INSIGHT_RULES = r"""
% Two big events (800+ each, 4,000+ together) within 800 m of each other, same day, overlapping times.
overlap(A, B) :- event(A, _, Ar, Day, SA, EA, _, _), event(B, _, Ar, Day, SB, EB, _, _), A < B, SA < EB, SB < EA, close(A, B), crowd(A, CA), crowd(B, CB), CA >= 800, CB >= 800, CA + CB >= 4000.

% Everyone out in one area on one evening (events ending after 6 PM).
night_load(Ar, Day, sum(C)) :- event(E, _, Ar, Day, _, En, _, _), En >= 1080, crowd(E, C).

% A crunch: the evening crowd in an area passes 8,000 people. Expect parking and traffic trouble.
crunch(Ar, Day, Load) :- night_load(Ar, Day, Load), Load >= 8000.

% Was the hype right? Big buzz, much smaller crowd than expected.
overhyped(E) :- past(E), hype(E, H, _), H >= 4, expected(E, X), actual(E, Y), Y * 10 < X * 6.

% Little buzz, but people showed up anyway.
sleeper(E) :- past(E), hype(E, H, _), H <= 2, expected(E, X), actual(E, Y), Y >= X.

% Outdoor event on a day with likely rain.
rain_risk(E, R) :- event(E, _, Ar, Day, _, _, _, yes), weather(Day, Ar, _, _, R), R >= 50.

% A nice day: dry and mild.
nice_day(Day, Ar) :- weather(Day, Ar, _, Temp, R), R < 30, Temp >= 58, Temp <= 88.

% Popular parks on nice weekend days or holidays (an estimate, not a measurement).
likely_busy(P, Day) :- park(P, Ar, Pop), Pop >= 3, nice_day(Day, Ar), weekend(Day).

% Group logistics from the pinned places.
group_worst(E, max(M)) :- pin(P), drive(P, E, M).
group_load(E, sum(M)) :- pin(P), drive(P, E, M).
easy_for_group(E) :- upcoming(E), group_worst(E, Worst), Worst <= 30.
"""

# Planning: chains of up to three events between a start point and a final anchor.
PLAN_RULES = r"""
% You leave the start point when your free window opens.
pos(P, W0, "", 0, start) :- start(P), window(W0, _).

% Drive from where you are to event E (plus 10 minutes to park and walk in). Up to 3 stops, no repeats.
arrive(Path, N, Prev, E, A) :- pos(P, T, Path, N, Prev), N < 3, slot(E, V, _, _, _), unvisited(E, Path), travel(P, V, M), A = T + M + 10.

% fits, fixed-time event: get there before it starts and stay to the end.
stop(Path2, N2, Prev, E, A, L) :- arrive(Path, N, Prev, E, A), slot(E, _, S, En, fixed), A <= S, L = En, Path2 = Path + "/" + E, N2 = N + 1.

% fits, open-window event: get there while it is open, with time for a visit.
stop(Path2, N2, Prev, E, A, L) :- arrive(Path, N, Prev, E, A), slot(E, _, S, En, window), visit(E, D), L = max(A, S) + D, L <= En, Path2 = Path + "/" + E, N2 = N + 1.

% After a stop you leave from that venue.
pos(V, L, Path, N, E) :- stop(Path, N, _, E, _, L), slot(E, V, _, _, _).

% A chain is valid if the final anchor is still reachable in time.
valid(Path, N, Slack) :- pos(V, L, Path, N, _), N >= 1, final(X, By), travel(V, X, M), Slack = By - L - M, Slack >= 0.

% fits(E): E is on some valid chain.  next(A, B): you can leave A and reach B in time.
fits(E) :- valid(Path, _, _), member(E, Path).
next(A, B) :- valid(Path, _, _), edge(Path, A, B).
"""


# =========================================================================== geo services

def geocode(text):
    """Free-text place -> (name, lat, lng). Pins, "lat,lng", then Nominatim within the Triangle."""
    t = text.strip()
    for name, la, lo in DEFAULT_PINS:
        if t.lower() in name.lower():
            return name, la, lo
    m = re.match(r"^\s*(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)\s*$", t)
    if m:
        return t, float(m.group(1)), float(m.group(2))

    def fetch():
        w, s, e, n = BBOX
        q = urllib.parse.urlencode({"q": t, "format": "json", "limit": 1, "viewbox": f"{w},{n},{e},{s}", "bounded": 1})
        time.sleep(1.1)                                   # Nominatim usage policy: 1 request/second
        return http_json(f"https://nominatim.openstreetmap.org/search?{q}")
    try:
        res = cached("geo-" + hashlib.sha1(t.lower().encode()).hexdigest()[:16], fetch)
    except Exception as ex:
        log(f"geocode failed for {t!r}: {ex}")
        res = []
    if res:
        return t, float(res[0]["lat"]), float(res[0]["lon"])
    raise ValueError(f"could not find {t!r} in the Triangle")


def drive_matrix(sources, dests):
    """Minutes from each source to each destination: OSRM, falling back to straight-line / 30 mph."""
    def fallback(a, b):
        return round(haversine_km(a, b) * 1.35 / 48 * 60 + 3)
    out = [[fallback(a, b) for b in dests] for a in sources]
    try:
        for d0 in range(0, len(dests), 80):
            chunk = dests[d0:d0 + 80]
            coords = ";".join(f"{lo:.5f},{la:.5f}" for la, lo in list(sources) + list(chunk))
            src = ";".join(str(i) for i in range(len(sources)))
            dst = ";".join(str(len(sources) + i) for i in range(len(chunk)))
            key = "osrm-" + hashlib.sha1((coords + src + dst).encode()).hexdigest()[:20]
            res = cached(key, lambda: http_json(
                f"https://router.project-osrm.org/table/v1/driving/{coords}?sources={src}&destinations={dst}&annotations=duration"))
            for i, row in enumerate(res["durations"]):
                for j, sec in enumerate(row):
                    if sec is not None:
                        out[i][d0 + j] = max(1, round(sec / 60))
    except Exception as ex:
        log(f"OSRM unavailable, using straight-line estimates: {ex}")
    return out


def route_line(a, b):
    """Road geometry between two (lat, lng) points; straight line if OSRM is unavailable."""
    try:
        url = f"https://router.project-osrm.org/route/v1/driving/{a[1]:.5f},{a[0]:.5f};{b[1]:.5f},{b[0]:.5f}?overview=simplified&geometries=geojson"
        res = cached("route-" + hashlib.sha1(url.encode()).hexdigest()[:20], lambda: http_json(url))
        return res["routes"][0]["geometry"]["coordinates"]
    except Exception:
        return [[a[1], a[0]], [b[1], b[0]]]


def fetch_weather(d0, d1):
    """Daily weather per area: Open-Meteo archive for the past, forecast (with recent past days) after."""
    lats = ",".join(str(AREAS[a][0]) for a in AREAS)
    lngs = ",".join(str(AREAS[a][1]) for a in AREAS)
    out = defaultdict(dict)
    today = date.today()
    arch_end = min(d1, today - timedelta(days=6))
    if d0 <= arch_end:
        url = (f"https://archive-api.open-meteo.com/v1/archive?latitude={lats}&longitude={lngs}&start_date={d0}&end_date={arch_end}"
               f"&daily=weather_code,temperature_2m_max,precipitation_sum,precipitation_hours&timezone={TZ}&temperature_unit=fahrenheit")
        for area, loc in zip(AREAS, http_json(url, 40)):
            dl = loc["daily"]
            for k, day in enumerate(dl["time"]):
                mm, hrs = dl["precipitation_sum"][k] or 0, dl["precipitation_hours"][k] or 0
                rain = 90 if mm >= 2 else 60 if mm >= 0.5 else min(40, int(hrs * 8))
                out[day][area] = {"code": dl["weather_code"][k], "tmax": dl["temperature_2m_max"][k], "rain": rain,
                                  "mm": mm, "source": "archive"}
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={lats}&longitude={lngs}&past_days=7&forecast_days=16"
           f"&daily=weather_code,temperature_2m_max,precipitation_probability_max,precipitation_sum&timezone={TZ}&temperature_unit=fahrenheit")
    for area, loc in zip(AREAS, http_json(url, 40)):
        dl = loc["daily"]
        for k, day in enumerate(dl["time"]):
            if day in out and area in out[day]:
                continue
            past = day < today.isoformat()
            mm = dl["precipitation_sum"][k] or 0
            rain = (90 if mm >= 2 else 60 if mm >= 0.5 else 10) if past else (dl["precipitation_probability_max"][k] or 0)
            out[day][area] = {"code": dl["weather_code"][k], "tmax": dl["temperature_2m_max"][k], "rain": rain,
                              "mm": mm, "source": "observed" if past else "forecast"}
    return {d: v for d, v in out.items() if str(d0) <= d <= str(d1)}


def weekend_or_holiday(d):
    if d.weekday() >= 5:
        return True
    fixed = {(1, 1), (6, 19), (7, 4), (11, 11), (12, 24), (12, 25), (12, 31)}
    if (d.month, d.day) in fixed:
        return True
    nth = lambda month, wd, n: (d.month == month and d.weekday() == wd and (d.day - 1) // 7 == n - 1)
    last_mon_may = d.month == 5 and d.weekday() == 0 and d.day + 7 > 31
    return nth(1, 0, 3) or nth(9, 0, 1) or nth(11, 3, 4) or (d.month == 11 and d.weekday() == 4 and (d.day - 2) // 7 == 3) or last_mon_may


# =========================================================================== ingest (Tavily + Claude)

def ingest(args):
    load_env()
    import anthropic
    from pydantic import BaseModel, Field

    tv, how = tavily_client()
    if not tv:
        sys.exit(f"no Tavily access: set TAVILY_API_KEY in {ROOT / '.env'} or log in with `tvly login`")
    log(f"Tavily via {how}")
    claude = None
    if not args.search_only:
        try:
            claude = anthropic.Anthropic()
        except Exception:
            sys.exit("no Anthropic credentials: run `ant auth login` or set ANTHROPIC_API_KEY in .env "
                     "(or use --search-only to fetch and cache the Tavily searches now)")
    today = date.fromisoformat(args.today) if args.today else date.today()
    d0, d1 = today - timedelta(days=args.days_back), today + timedelta(days=args.days_ahead)

    class EventX(BaseModel):
        name: str
        venue: str
        address: str
        area: Literal["Raleigh", "Durham", "Cary", "Chapel Hill", "Other"]
        date: str = Field(description="YYYY-MM-DD")
        start: str = Field(description="24h HH:MM")
        end: str = Field(description="24h HH:MM, estimated from the typical length if not stated")
        kind: Literal["fixed", "window"] = Field(description="fixed = show/game/talk with a start time; window = open hours you can drop into")
        outdoor: bool
        category: Literal["music", "arts", "food", "sports", "family", "outdoors", "community", "market", "nightlife", "talk"]
        lat: float
        lng: float
        crowd_expected: int = Field(description="expected attendance, from venue capacity or past editions")
        crowd_actual: Optional[int] = Field(description="reported attendance if the event is past and a source says it, else null")
        crowd_source: str = Field(description="where the crowd number comes from, e.g. 'DPAC capacity 2,700' or 'WRAL: 40,000 attended'")
        parking: str = Field(description="one short line on parking")
        transit: str = Field(description="one short line on transit or walking, e.g. GoRaleigh route, Bull City Connector")
        url: str
        summary: str = Field(description="one sentence")

    class Extraction(BaseModel):
        events: list[EventX]

    class HypeX(BaseModel):
        id: str
        score: int = Field(description="1-5")
        reason: str = Field(description="one line, under 15 words")
        signals: list[str] = Field(description="text signals found, e.g. 'sold out', 'lines', 'added show'")

    class HypeOut(BaseModel):
        items: list[HypeX]

    def ask(schema, system, user, max_tokens=32000):
        # streamed so long extractions never hit request timeouts
        with claude.beta.messages.stream(
                model=MODEL, max_tokens=max_tokens, system=system, output_format=schema,
                messages=[{"role": "user", "content": user}],
                betas=["server-side-fallback-2026-07-01"], fallbacks="default") as stream:
            resp = stream.get_final_message()
        if getattr(resp, "parsed_output", None) is None and resp.stop_reason not in ("refusal", "max_tokens"):
            text = next((b.text for b in resp.content if b.type == "text"), "")
            resp.parsed_output = schema.model_validate_json(text)
        if resp.stop_reason == "refusal":
            raise RuntimeError("Claude declined the request")
        if resp.stop_reason == "max_tokens":
            log("warning: Claude hit max_tokens; some events may be missing")
        return resp.parsed_output

    def search(**kw):
        key = "tavily-" + hashlib.sha1(json.dumps(kw, sort_keys=True).encode()).hexdigest()[:20]
        try:
            return cached(key, lambda: tv.search(**kw), max_age_h=args.cache_hours)
        except Exception as ex:
            log(f"tavily search failed ({kw.get('query')!r}): {ex}")
            return {"results": []}

    # 1. Event listings per week and city, plus venue/visitor calendars.
    weeks = []
    w = d0
    while w <= d1:
        weeks.append((w, min(w + timedelta(days=6), d1)))
        w += timedelta(days=7)
    jobs = []
    for a, b in weeks:
        span = f"{a:%B %-d} to {b:%B %-d, %Y}"
        for city in AREAS:
            jobs.append(((a, b), city, dict(query=f"events in {city} NC {span}: concerts, festivals, games, markets, shows",
                                            search_depth="advanced", max_results=args.results, include_raw_content="markdown")))
        jobs.append(((a, b), "calendars", dict(query=f"Triangle NC events calendar {span}", search_depth="advanced",
                                               max_results=args.results, include_raw_content="markdown",
                                               include_domains=CALENDAR_DOMAINS)))
    log(f"searching {len(jobs)} listings ({d0} to {d1}) ...")
    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(lambda j: search(**j[2]), jobs))

    # 2. Claude turns the pages into structured events. Each unique page is read once, for the whole range;
    #    pages are packed into batches of about --batch-chars characters.
    def extract(pages):
        docs = [f"<page url=\"{r.get('url')}\" title=\"{r.get('title', '')}\">\n"
                f"{(r.get('raw_content') or r.get('content') or '')[: args.page_chars]}\n</page>" for r in pages]
        system = ("You extract real, dated events in the Research Triangle of North Carolina (Raleigh, Durham, Cary, "
                  "Chapel Hill and nearby) from web pages. Only include events that the pages say happen between "
                  f"{d0} and {d1}, with a specific date; list a recurring or multi-day event once per date in that "
                  f"range (at most 7 dates). Today is {today}. Never invent events or numbers: estimate "
                  "crowd_expected from venue capacity or past editions and say so in crowd_source; set crowd_actual "
                  "only when a page reports attendance. Use your best knowledge of each venue's coordinates. "
                  "Skip events outside the Triangle, online-only events and listings without a date.")
        try:
            return [e.model_dump() for e in ask(Extraction, system, "Pages:\n\n" + "\n\n".join(docs), 64000).events]
        except Exception as ex:
            log(f"extraction failed for a batch of {len(pages)} pages: {str(ex)[:200]}")
            return []
    # Page text: the API returns it with the search; the CLI login needs an extract call (cached per page).
    missing = sorted({r["url"] for res in results for r in res.get("results", []) if r.get("url") and not r.get("raw_content")})
    if missing:
        log(f"fetching full text for {len(missing)} pages ...")

        def page(url):
            key = "page-" + hashlib.sha1(url.encode()).hexdigest()[:20]
            try:
                return url, cached(key, lambda: (tv.extract(urls=[url]).get("results") or [{}])[0].get("raw_content") or "",
                                   max_age_h=args.cache_hours * 7)
            except Exception as ex:
                log(f"extract failed for {url[:80]}: {str(ex)[:100]}")
                return url, ""
        with ThreadPoolExecutor(8) as ex:
            texts = dict(ex.map(page, missing))
        for res in results:
            for r in res.get("results", []):
                if not r.get("raw_content"):
                    r["raw_content"] = texts.get(r.get("url"), "")
    n_pages = sum(len(r.get("results", [])) for r in results)
    log(f"{n_pages} pages from {len(jobs)} searches")
    if args.search_only:
        (CACHE / "listings.json").write_text(json.dumps([{"week": [str(j[0][0]), str(j[0][1])], "focus": j[1],
                                                           "query": j[2]["query"], "results": r.get("results", [])}
                                                          for j, r in zip(jobs, results)], indent=1))
        log(f"search-only: listings cached; summary in {CACHE / 'listings.json'}")
        return
    unique = {}
    for res in results:
        for r in res.get("results", []):
            if r.get("url") and len(r.get("raw_content") or r.get("content") or "") > 200:
                unique.setdefault(r["url"], r)
    packs, cur, size = [], [], 0
    for r in sorted(unique.values(), key=lambda r: r["url"]):
        n = min(len(r.get("raw_content") or r.get("content") or ""), args.page_chars)
        if cur and size + n > args.batch_chars:
            packs.append(cur)
            cur, size = [], 0
        cur.append(r)
        size += n
    if cur:
        packs.append(cur)
    log(f"extracting events with Claude: {len(unique)} pages in {len(packs)} batches ...")
    with ThreadPoolExecutor(args.claude_workers) as ex:
        batches = list(ex.map(extract, packs))

    events = {}
    for e in (e for bt in batches for e in bt):
        try:
            day = date.fromisoformat(e["date"])
            to_min(e["start"]), to_min(e["end"])
        except Exception:
            continue
        if not (d0 <= day <= d1) or e["area"] == "Other" and not in_bbox(e["lat"], e["lng"]):
            continue
        eid = f"{slug(e['name'], 36)}-{day:%m%d}"
        old = events.get(eid)
        if old is None or len(json.dumps(e)) > len(json.dumps(old)):
            events[eid] = {**e, "id": eid}
    log(f"{len(events)} unique events")

    # 3. Venue coordinates: Nominatim when it finds the venue, Claude's estimate otherwise.
    for e in events.values():
        try:
            _, la, lo = geocode(f"{e['venue']}, {e['address']}" if e["address"] else f"{e['venue']}, {e['area']} NC")
            if haversine_km((la, lo), (e["lat"], e["lng"])) < 5 or not in_bbox(e["lat"], e["lng"]):
                e["lat"], e["lng"], e["geo"] = la, lo, "osm"
        except Exception:
            e["geo"] = "claude"
        if e["area"] == "Other":
            e["area"] = nearest_area(e["lat"], e["lng"])
    events = {k: e for k, e in events.items() if in_bbox(e["lat"], e["lng"])}
    cleaned, moved, merged = clean_events(list(events.values()), relocate=True)
    events = {e["id"]: e for e in cleaned}
    log(f"{len(events)} events after merging {merged} duplicates ({moved} positions corrected)")

    # 4. Buzz per event: volume, local mentions, momentum (last 7 days vs the 7 before), text signals.
    ranked = sorted(events.values(), key=lambda e: (-(e["crowd_expected"] or 0)))[: args.hype_limit]

    def buzz(e):
        day = date.fromisoformat(e["date"])
        ref = min(day, today)
        win0, mid = ref - timedelta(days=14), ref - timedelta(days=7)
        q = f"\"{e['name']}\" {e['venue']} {e['area']}"
        news = search(query=q, topic="news", start_date=str(win0), end_date=str(ref), max_results=20)
        local = search(query=q, start_date=str(win0), end_date=str(ref), max_results=15,
                       include_domains=["wral.com", "newsobserver.com", "indyweek.com", "axios.com", "reddit.com",
                                        "chapelboro.com", "wunc.org"])
        hits = news.get("results", []) + local.get("results", [])
        urls = {r.get("url", "") for r in hits}
        mentions = sorted({name for u in urls for dom, name in LOCAL_SOURCES.items() if dom in u})
        recent = prev = 0
        for r in news.get("results", []):
            try:
                pd = datetime.strptime(r.get("published_date", "")[:16], "%a, %d %b %Y").date() if "," in r.get("published_date", "") \
                    else date.fromisoformat(r.get("published_date", "")[:10])
            except Exception:
                continue
            recent += pd > mid
            prev += win0 <= pd <= mid
        snippets = [f"- {r.get('title', '')}: {(r.get('content') or '')[:240]}" for r in hits[:8]]
        return e["id"], {"volume": len(urls), "local_mentions": mentions, "recent": recent, "prev": prev,
                         "momentum": round(max(-1, min(1, math.log2((recent + 1) / (prev + 1)) / 2)), 2),
                         "snippets": snippets}
    log(f"measuring buzz for {len(ranked)} events ...")
    with ThreadPoolExecutor(8) as ex:
        stats = dict(ex.map(buzz, ranked))

    # 5. Claude scores hype 1-5 with a reason.
    scored = {}
    items = list(stats.items())
    for k in range(0, len(items), 30):
        chunk = items[k:k + 30]
        user = "\n\n".join(
            f"id: {eid}\nevent: {events[eid]['name']} at {events[eid]['venue']} on {events[eid]['date']}\n"
            f"results: {s['volume']}, local sources: {', '.join(s['local_mentions']) or 'none'}, "
            f"articles last 7 days: {s['recent']}, the 7 days before: {s['prev']}\n" + "\n".join(s["snippets"])
            for eid, s in chunk)
        system = ("Score how much each Triangle NC event is in the local zeitgeist, 1 (barely mentioned) to 5 "
                  "(everyone is talking about it), from the search evidence given. Look for signals like sold out, "
                  "lines, added shows, traffic warnings. Keep the reason to one plain line.")
        try:
            for h in ask(HypeOut, system, user, 8000).items:
                scored[h.id] = h.model_dump()
        except Exception as ex:
            log(f"hype scoring failed: {ex}")
    for eid, e in events.items():
        s, h = stats.get(eid), scored.get(eid)
        e["hype"] = {"score": max(1, min(5, h["score"])) if h else 1, "reason": h["reason"] if h else "No buzz measured.",
                     "signals": h["signals"] if h else [], "volume": s["volume"] if s else 0,
                     "local_mentions": s["local_mentions"] if s else [], "momentum": s["momentum"] if s else 0,
                     "recent": s["recent"] if s else 0, "prev": s["prev"] if s else 0}

    # 6. Weather.
    log("weather ...")
    weather = fetch_weather(d0, d1)
    db = {"generated": datetime.now().isoformat(timespec="seconds"), "today": str(today), "range": [str(d0), str(d1)],
          "events": sorted(events.values(), key=lambda e: (e["date"], e["start"])), "weather": weather}
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(db, indent=1))
    log(f"wrote {DATA} ({len(events)} events)")


# =========================================================================== world model

class World:
    """Loaded data + pins + the Datalog insights over them."""

    def __init__(self, path=DATA):
        self.db = json.loads(Path(path).read_text())
        self.db["events"], moved, merged = clean_events(self.db["events"])
        if moved or merged:
            log(f"cleaned on load: {merged} duplicates merged, {moved} positions unified (run `pulse.py clean` to save)")
        self.today = date.fromisoformat(self.db["today"])
        self.events = {e["id"]: e for e in self.db["events"]}
        for e in self.events.values():
            e["venue_id"] = slug(e["venue"], 40)
            e["crowd"] = e.get("crowd_actual") or e.get("crowd_expected") or 100
            e["past"] = e["date"] < str(self.today)
        self.pins = [{"name": n, "lat": la, "lng": lo} for n, la, lo in DEFAULT_PINS]
        self.drive = {}
        self.lock = threading.RLock()
        self.refresh_drives()
        self.rebuild()

    def refresh_drives(self):
        venues = {}
        for e in self.events.values():
            venues.setdefault(e["venue_id"], (e["lat"], e["lng"]))
        vids = list(venues)
        todo = [p for p in self.pins if p["name"] not in self.drive]
        if todo and vids:
            m = drive_matrix([(p["lat"], p["lng"]) for p in todo], [venues[v] for v in vids])
            for p, row in zip(todo, m):
                self.drive[p["name"]] = dict(zip(vids, row))

    def base_facts(self, dl):
        for e in self.events.values():
            dl.add("event", e["id"], e["name"], e["area"], e["date"], to_min(e["start"]), max(to_min(e["end"]), to_min(e["start"]) + 30),
                   e["kind"], "yes" if e["outdoor"] else "no")
            dl.add("venue_of", e["id"], e["venue_id"])
            dl.add("crowd", e["id"], int(e["crowd"]))
            dl.add("expected", e["id"], int(e.get("crowd_expected") or 0))
            if e.get("crowd_actual"):
                dl.add("actual", e["id"], int(e["crowd_actual"]))
            h = e.get("hype") or {}
            dl.add("hype", e["id"], int(h.get("score", 1)), float(h.get("momentum", 0)))
            dl.add("past" if e["past"] else "upcoming", e["id"])
        same_day = defaultdict(list)
        for e in self.events.values():
            same_day[e["date"]].append(e)
        for evs in same_day.values():                       # close(A, B): events within 800 m on the same day
            for i, a in enumerate(evs):
                for b in evs[i + 1:]:
                    if haversine_km((a["lat"], a["lng"]), (b["lat"], b["lng"])) <= 0.8:
                        dl.add("close", a["id"], b["id"])
                        dl.add("close", b["id"], a["id"])
        for day, areas in self.db["weather"].items():
            for ar, w in areas.items():
                dl.add("weather", day, ar, w["code"], round(w["tmax"] or 0), int(w["rain"] or 0))
        d0, d1 = (date.fromisoformat(x) for x in self.db["range"])
        d = d0
        while d <= d1:
            if weekend_or_holiday(d):
                dl.add("weekend", str(d))
            d += timedelta(days=1)
        for name, ar, la, lo, pop in PARKS:
            dl.add("park", name, ar, pop)
        for p in self.pins:
            dl.add("pin", p["name"])
            for e in self.events.values():
                m = self.drive.get(p["name"], {}).get(e["venue_id"])
                if m is not None:
                    dl.add("drive", p["name"], e["id"], m)

    def rebuild(self):
        with self.lock:
            dl = Datalog()
            dl.add_rules(INSIGHT_RULES)
            self.base_facts(dl)
            t0 = time.time()
            dl.run()
            self.dl = dl
            log(f"datalog: {sum(len(v) for v in dl.facts.values())} facts in {time.time() - t0:.2f}s")

    def insights(self):
        dl, out = self.dl, []
        for f in sorted(dl.facts["crunch"]):
            night = [e for e in self.events.values() if e["area"] == f[0] and e["date"] == f[1] and to_min(e["end"]) >= 1080]
            out.append({"kind": "crunch", "day": f[1], "area": f[0], "load": f[2], **dl.explain("crunch", f),
                        "events": [e["id"] for e in sorted(night, key=lambda e: -e["crowd"])[:6]]})
        for f in sorted(dl.facts["overlap"]):
            a, b = self.events[f[0]], self.events[f[1]]
            out.append({"kind": "overlap", "day": a["date"], "area": a["area"], "events": list(f), **dl.explain("overlap", f)})
        for k in ("overhyped", "sleeper"):
            for f in sorted(dl.facts[k]):
                out.append({"kind": k, "day": self.events[f[0]]["date"], "events": [f[0]], **dl.explain(k, f)})
        for f in sorted(dl.facts["rain_risk"]):
            out.append({"kind": "rain_risk", "day": self.events[f[0]]["date"], "events": [f[0]], "rain": f[1], **dl.explain("rain_risk", f)})
        for f in sorted(dl.facts["likely_busy"]):
            out.append({"kind": "likely_busy", "day": f[1], "park": f[0], **dl.explain("likely_busy", f)})
        for f in sorted(dl.facts["easy_for_group"]):
            out.append({"kind": "easy_for_group", "day": self.events[f[0]]["date"], "events": [f[0]], **dl.explain("easy_for_group", f)})
        return out

    def payload(self):
        evs = []
        for e in self.events.values():
            x = {k: v for k, v in e.items()}
            x["drive"] = {p["name"]: self.drive.get(p["name"], {}).get(e["venue_id"]) for p in self.pins}
            gl = [f for f in self.dl.facts["group_load"] if f[0] == e["id"]]
            x["group_load"] = gl[0][1] if gl else None
            evs.append(x)
        return {"today": self.db["today"], "range": self.db["range"], "generated": self.db.get("generated"),
                "events": evs, "weather": self.db["weather"], "areas": AREAS,
                "parks": [{"name": n, "area": a, "lat": la, "lng": lo, "pop": p} for n, a, la, lo, p in PARKS],
                "pins": self.pins, "insights": self.insights(), "rules": INSIGHT_RULES, "plan_rules": PLAN_RULES}

    # ------------------------------------------------------------------ planning
    def plan(self, day, start, end, start_place, anchors=(), visit_minutes=75):
        """Chains of up to 3 events on `day` between `start` and the final anchor; returns the top plans."""
        w0, w1 = to_min(start), to_min(end)
        sname, sla, slo = geocode(start_place)
        anchors = [dict(a) for a in anchors] or [{"place": start_place, "time": end}]
        for a in anchors:
            a["name"], a["lat"], a["lng"] = geocode(a["place"])
            a["by"] = to_min(a["time"])
        anchors.sort(key=lambda a: a["by"])
        final, musts = anchors[-1], anchors[:-1]
        day_events = [e for e in self.events.values() if e["date"] == day
                      and to_min(e["end"]) > w0 and to_min(e["start"]) < w1]
        places = {"start": (sla, slo), "final": (final["lat"], final["lng"])}
        for k, a in enumerate(musts):
            places[f"anchor{k + 1}"] = (a["lat"], a["lng"])
        for e in day_events:
            places.setdefault(e["venue_id"], (e["lat"], e["lng"]))
        ids = list(places)
        mat = drive_matrix([places[i] for i in ids], [places[i] for i in ids])

        dl = Datalog()
        dl.add_rules(PLAN_RULES)
        dl.add("start", "start")
        dl.add("window", w0, w1)
        dl.add("final", "final", final["by"])
        for i, a in enumerate(ids):
            for j, b in enumerate(ids):
                dl.add("travel", a, b, 0 if a == b else mat[i][j])
        for e in day_events:
            s, en = to_min(e["start"]), max(to_min(e["end"]), to_min(e["start"]) + 30)
            dl.add("slot", e["id"], e["venue_id"], s, en, e["kind"])
            dl.add("visit", e["id"], min(visit_minutes, en - s))
        for k, a in enumerate(musts):
            aid = f"anchor{k + 1}"
            dl.add("slot", aid, aid, a["by"], a["by"] + int(a.get("stay", 30)), "fixed")
        t0 = time.time()
        dl.run()
        log(f"plan datalog: {len(dl.facts['valid'])} valid chains in {time.time() - t0:.2f}s")

        rain = {f[0]: f[1] for f in self.dl.facts["rain_risk"]}
        stops_of = {}
        for f in dl.facts["stop"]:
            stops_of[f[0]] = f
        cands = []
        for path, n, slack in dl.facts["valid"]:
            ids_ = [x for x in path.split("/") if x]
            if any(f"anchor{k + 1}" not in ids_ for k in range(len(musts))):
                continue
            stops, drive_total, prev_place, prefix, wait = [], 0, "start", "", 0
            for x in ids_:
                prefix += "/" + x
                st = stops_of[prefix]
                e = self.events.get(x)
                place = e["venue_id"] if e else x
                m = mat[ids.index(prev_place)][ids.index(place)]
                drive_total += m
                s = to_min(e["start"]) if e else None
                wait += max(0, (s or st[4]) - st[4]) if e and e["kind"] == "fixed" else 0
                stops.append({"id": x, "arrive": st[4], "leave": st[5], "drive": m, "event": bool(e)})
                prev_place = place
            last = mat[ids.index(prev_place)][ids.index("final")]
            drive_total += last
            evs = [self.events[s["id"]] for s in stops if s["event"]]
            hype = sum((e.get("hype") or {}).get("score", 1) for e in evs)
            rainp = sum(1 for e in evs if e["id"] in rain)
            variety = len({e["category"] for e in evs})
            score = hype * 12 - drive_total * 0.5 - rainp * 18 + max(0, variety - 1) * 6 - wait * 0.15
            cands.append({"path": path, "ids": ids_, "stops": stops, "score": round(score, 1), "slack": slack,
                          "final_drive": last, "breakdown": {"hype": hype * 12, "driving": -round(drive_total * 0.5, 1),
                                                             "rain": -rainp * 18, "variety": max(0, variety - 1) * 6,
                                                             "waiting": -round(wait * 0.15, 1)},
                          "drive_total": drive_total})
        cands.sort(key=lambda c: -c["score"])
        chosen = []
        for c in cands:
            ev = {i for i in c["ids"] if not i.startswith("anchor")}
            if all(len(ev & {i for i in o["ids"] if not i.startswith("anchor")}) / max(1, len(ev)) < 0.5 for o in chosen):
                chosen.append(c)
            if len(chosen) >= 3:
                break

        plans = []
        for k, c in enumerate(chosen):
            pts = [("start", (sla, slo), w0)]
            for s in c["stops"]:
                e = self.events.get(s["id"])
                pts.append((s["id"], (e["lat"], e["lng"]) if e else places[s["id"]], s))
            legs, trip, t = [], [], w0
            prev = (sla, slo)
            for s in c["stops"]:
                e = self.events.get(s["id"])
                to = (e["lat"], e["lng"]) if e else places[s["id"]]
                line = route_line(prev, to)
                t_arr = s["arrive"] - 10
                t_dep = t_arr - s["drive"]
                trip += _timed(line, t_dep, t_arr)
                trip.append([to[1], to[0], s["leave"]])
                legs.append(line)
                prev, t = to, s["leave"]
            line = route_line(prev, (final["lat"], final["lng"]))
            trip += _timed(line, t, t + c["final_drive"])
            legs.append(line)
            proof = [dl.explain("stop", stops_of["/".join([""] + c["ids"][:i + 1])]) for i in range(len(c["ids"]))]
            proof.append(dl.explain("valid", (c["path"], len(c["ids"]), c["slack"])))
            for x in c["ids"]:
                if x in rain:
                    proof.append(self.dl.explain("rain_risk", (x, rain[x])))
            plans.append({"id": f"plan{k + 1}", **c, "legs": legs, "trip": trip, "proof": proof,
                          "names": [self.events[i]["name"] if i in self.events else next(
                              a["name"] for j, a in enumerate(musts) if f"anchor{j + 1}" == i) for i in c["ids"]]})
        explain_plans(plans, self.events, day, start, end, sname, final)
        return {"day": day, "start": start, "end": end, "start_place": {"name": sname, "lat": sla, "lng": slo},
                "anchors": [{k: a[k] for k in ("name", "lat", "lng", "by", "place")} for a in anchors],
                "candidates": len(cands), "fits": sorted(f[0] for f in dl.facts["fits"]),
                "next": sorted(dl.facts["next"]), "plans": plans}


def _timed(line, t0, t1):
    if len(line) < 2:
        return [[line[0][0], line[0][1], t0]]
    seg = [0.0]
    for a, b in zip(line, line[1:]):
        seg.append(seg[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total = seg[-1] or 1
    return [[p[0], p[1], t0 + (t1 - t0) * s / total] for p, s in zip(line, seg)]


def explain_plans(plans, events, day, start, end, start_name, final):
    """Claude writes one line per plan; falls back to a plain summary without a key."""
    for p in plans:
        p["explanation"] = (f"{len([s for s in p['stops'] if s['event']])} stops, {p['drive_total']} min driving, "
                            f"{p['slack']} min to spare before {hhmm(final['by'])}.")
    load_env()
    if not plans or not os.environ.get("ANTHROPIC_API_KEY"):
        return
    try:
        import anthropic
        from pydantic import BaseModel

        class Line(BaseModel):
            plan_id: str
            line: str

        class Lines(BaseModel):
            lines: list[Line]
        desc = "\n".join(
            f"{p['id']}: " + " -> ".join(
                f"{events[s['id']]['name']} ({events[s['id']]['category']}, hype {events[s['id']]['hype']['score']}, "
                f"{hhmm(s['arrive'])}-{hhmm(s['leave'])})" if s["event"] else f"anchor at {hhmm(s['arrive'])}"
                for s in p["stops"]) + f"; {p['drive_total']} min driving, {p['slack']} min slack" for p in plans)
        resp = anthropic.Anthropic().beta.messages.parse(
            model=MODEL, max_tokens=2000, output_format=Lines, output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            system="Write one friendly, concrete line (under 22 words) per plan saying why it is a good pick. No emojis.",
            messages=[{"role": "user", "content": f"{day}, free {start}-{end} from {start_name}, must reach {final['name']} by {hhmm(final['by'])}.\n{desc}"}])
        if resp.stop_reason != "refusal" and resp.parsed_output:
            for ln in resp.parsed_output.lines:
                for p in plans:
                    if p["id"] == ln.plan_id:
                        p["explanation"] = ln.line
    except Exception as ex:
        log(f"plan explanations unavailable: {ex}")


# =========================================================================== shared view state + agent tools

def visibility(e, t):
    """How visible an event is at time t: appears ~3 days before, peaks while on, fades over 2 days."""
    day = datetime.fromisoformat(e["date"])
    s = day + timedelta(minutes=to_min(e["start"]))
    en = day + timedelta(minutes=max(to_min(e["end"]), to_min(e["start"]) + 30))
    if t < s:
        return max(0.0, 1 - (s - t).total_seconds() / 3600 / 72) * 0.75
    if t <= en:
        return 1.0
    return max(0.0, 1 - (t - en).total_seconds() / 3600 / 48)


class Hub:
    def __init__(self, world):
        self.world = world
        self.clients = []
        self.lock = threading.Lock()
        now = datetime.now().replace(minute=0, second=0, microsecond=0)
        self.state = {"center": [-78.82, 35.88], "zoom": 9.6, "pitch": 0, "bearing": 0, "bounds": None,
                      "time": now.isoformat(timespec="minutes"), "playing": False, "speed": 6,
                      "highlights": [], "annotations": [], "filters": {}, "plan": None}

    def broadcast(self, msg):
        data = json.dumps(msg)
        with self.lock:
            for c in list(self.clients):
                try:
                    c.send(data)
                except Exception:
                    self.clients.remove(c)

    # Each tool returns JSON-able data and tells browsers what to do.
    def call(self, tool, args):
        fn = getattr(self, "t_" + tool, None)
        if not fn:
            raise ValueError(f"unknown tool {tool!r}; tools: {', '.join(TOOLS)}")
        result = fn(**(args or {}))
        self.broadcast({"type": "cmd", "tool": tool, "args": args or {}, "state": self.state, "result": result})
        return result

    def _event_pos(self, eid):
        e = self.world.events.get(eid)
        if not e:
            raise ValueError(f"no event {eid!r}")
        return e

    def t_fly_to(self, lat=None, lng=None, zoom=12, place=None, event_id=None, pitch=None):
        if event_id:
            e = self._event_pos(event_id)
            lat, lng = e["lat"], e["lng"]
        elif place:
            _, lat, lng = geocode(place)
        self.state.update(center=[lng, lat], zoom=zoom)
        if pitch is not None:
            self.state["pitch"] = pitch
        return {"center": self.state["center"], "zoom": zoom}

    def t_set_time(self, time):
        t = datetime.fromisoformat(time)
        self.state.update(time=t.isoformat(timespec="minutes"), playing=False)
        return {"time": self.state["time"]}

    def t_play(self, speed=6, until=None):
        self.state.update(playing=True, speed=speed, until=until)
        return {"playing": True, "speed_hours_per_second": speed}

    def t_pause(self):
        self.state["playing"] = False
        return {"playing": False}

    def t_highlight(self, event_ids=(), clear=False):
        self.state["highlights"] = [] if clear else list(event_ids)
        return {"highlights": self.state["highlights"]}

    def t_annotate(self, text, lat=None, lng=None, event_id=None, rule=None, clear=False):
        if clear:
            self.state["annotations"] = []
            return {"annotations": []}
        if event_id:
            e = self._event_pos(event_id)
            lat, lng = e["lat"], e["lng"]
        note = {"id": f"note{len(self.state['annotations']) + 1}", "text": text, "lat": lat, "lng": lng, "rule": rule}
        self.state["annotations"].append(note)
        return note

    def t_filter(self, categories=None, min_hype=None, area=None, text=None, clear=False):
        self.state["filters"] = {} if clear else {k: v for k, v in dict(categories=categories, min_hype=min_hype,
                                                                       area=area, text=text).items() if v}
        return {"filters": self.state["filters"]}

    def t_add_pin(self, name, lat=None, lng=None):
        if lat is None:
            name, lat, lng = geocode(name)
        w = self.world
        with w.lock:
            w.pins = [p for p in w.pins if p["name"] != name] + [{"name": name, "lat": lat, "lng": lng}]
            w.refresh_drives()
            w.rebuild()
        self.broadcast({"type": "data", "payload": w.payload()})
        return {"pins": w.pins}

    def t_remove_pin(self, name):
        w = self.world
        with w.lock:
            w.pins = [p for p in w.pins if p["name"] != name]
            w.rebuild()
        self.broadcast({"type": "data", "payload": w.payload()})
        return {"pins": w.pins}

    def t_plan(self, day, start, end, start_place, anchors=(), visit_minutes=75):
        res = self.world.plan(day, start, end, start_place, anchors, visit_minutes)
        self.state["plan"] = res
        self.state.update(time=f"{day}T{start}", playing=False)
        return {"day": day, "candidates": res["candidates"],
                "plans": [{"id": p["id"], "score": p["score"], "names": p["names"], "explanation": p["explanation"],
                           "stops": [{"id": s["id"], "arrive": hhmm(s["arrive"]), "leave": hhmm(s["leave"])} for s in p["stops"]],
                           "slack_min": p["slack"], "drive_min": p["drive_total"]} for p in res["plans"]]}

    def t_get_view(self):
        return {k: v for k, v in self.state.items() if k != "plan"} | {"plan_day": (self.state["plan"] or {}).get("day")}

    def t_list_visible_events(self, limit=25):
        t = datetime.fromisoformat(self.state["time"])
        b = self.state.get("bounds")
        out = []
        for e in self.world.events.values():
            v = visibility(e, t)
            if v <= 0.05 or (b and not (b[0] <= e["lng"] <= b[2] and b[1] <= e["lat"] <= b[3])):
                continue
            out.append({"id": e["id"], "name": e["name"], "venue": e["venue"], "area": e["area"], "date": e["date"],
                        "start": e["start"], "end": e["end"], "crowd": e["crowd"], "hype": e["hype"]["score"],
                        "visibility": round(v, 2), "past": e["past"]})
        out.sort(key=lambda x: (-x["visibility"], -x["hype"], -x["crowd"]))
        return {"time": self.state["time"], "count": len(out), "events": out[:limit]}

    def t_query(self, q, limit=50):
        dl = self.world.dl
        rows = dl.query(q, limit)
        p = q.split("(")[0].strip()
        return {"query": q, "count": len(rows),
                "rows": [{"fact": r["fact"], "bindings": r["bindings"], "why": dl.explain(p, r["fact"])} for r in rows]}

    def t_rules(self):
        return {"insights": INSIGHT_RULES, "planning": PLAN_RULES}


TOOLS = {
    "fly_to": "Move the map. Args: lat, lng, zoom (default 12) | place (name) | event_id; optional pitch.",
    "set_time": "Scrub the time slider. Args: time (ISO local, e.g. 2026-12-19T19:00).",
    "play": "Animate time. Args: speed (hours per second, default 6), until (ISO, optional).",
    "pause": "Stop the animation.",
    "highlight": "Ring events on the map. Args: event_ids (list) | clear=true.",
    "annotate": "Pin a note on the map. Args: text, and lat+lng or event_id; rule (Datalog text to show); clear=true removes all.",
    "filter": "Filter events. Args: categories (list), min_hype (1-5), area, text | clear=true.",
    "add_pin": "Pin a place for drive times and group load. Args: name (geocoded), or name+lat+lng.",
    "remove_pin": "Remove a pinned place. Args: name.",
    "plan": "Plan a day. Args: day (YYYY-MM-DD), start (HH:MM), end (HH:MM), start_place, anchors [{place, time}], visit_minutes.",
    "get_view": "Current map view, time, filters, highlights and annotations.",
    "list_visible_events": "Events visible at the current time inside the current view. Args: limit.",
    "query": "Run a Datalog query and get each answer with the rule that fired. Args: q, e.g. 'crunch(Area, Day, Load)', 'overlap(A, B)'.",
    "rules": "The Datalog programs.",
}


# =========================================================================== HTTP + WebSocket server

class WSClient:
    def __init__(self, sock):
        self.sock = sock
        self.lock = threading.Lock()

    def send(self, text):
        data = text.encode()
        n = len(data)
        head = bytes([0x81]) + (bytes([n]) if n < 126 else bytes([126]) + n.to_bytes(2, "big") if n < 65536
                                else bytes([127]) + n.to_bytes(8, "big"))
        with self.lock:
            self.sock.sendall(head + data)

    def recv(self):
        def read(k):
            buf = b""
            while len(buf) < k:
                chunk = self.sock.recv(k - len(buf))
                if not chunk:
                    raise ConnectionError
                buf += chunk
            return buf
        msg = b""
        while True:
            b1, b2 = read(2)
            op, n = b1 & 0x0F, b2 & 0x7F
            n = int.from_bytes(read(2), "big") if n == 126 else int.from_bytes(read(8), "big") if n == 127 else n
            mask = read(4) if b2 & 0x80 else b"\0\0\0\0"
            payload = bytes(c ^ mask[i % 4] for i, c in enumerate(read(n)))
            if op == 8:
                raise ConnectionError
            if op == 9:
                with self.lock:
                    self.sock.sendall(bytes([0x8A, len(payload)]) + payload)
                continue
            msg += payload
            if b1 & 0x80:
                return msg.decode()


def make_handler(hub):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj, default=list).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path
            if path in ("/", "/index.html"):
                body = (ROOT / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path.startswith("/vendor/"):                   # bundled MapLibre + deck.gl (no CDN needed)
                f = (ROOT / "vendor" / path[len("/vendor/"):]).resolve()
                if f.parent != (ROOT / "vendor").resolve() or not f.is_file():
                    return self._json({"error": "not found"}, 404)
                body = f.read_bytes()
                types = {".js": "application/javascript", ".css": "text/css", ".txt": "text/plain"}
                self.send_response(200)
                self.send_header("Content-Type", types.get(f.suffix, "application/octet-stream") + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(body)
            elif path == "/api/data":
                with hub.world.lock:
                    self._json(hub.world.payload())
            elif path == "/api/state":
                self._json(hub.state)
            elif path == "/api/tools":
                self._json(TOOLS)
            elif path == "/ws":
                self._websocket()
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if path == "/api/cmd":
                try:
                    self._json({"ok": True, "result": hub.call(body["tool"], body.get("args") or {})})
                except Exception as ex:
                    self._json({"ok": False, "error": str(ex)}, 400)
            else:
                self._json({"error": "not found"}, 404)

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def _websocket(self):
            key = self.headers.get("Sec-WebSocket-Key")
            if not key:
                return self._json({"error": "websocket only"}, 400)
            accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", accept)
            self.end_headers()
            self.wfile.flush()
            c = WSClient(self.connection)
            with hub.lock:
                hub.clients.append(c)
            c.send(json.dumps({"type": "state", "state": hub.state}))
            try:
                while True:
                    msg = json.loads(c.recv())
                    if msg.get("type") == "view":        # the browser reports what the user is looking at
                        for k in ("center", "zoom", "bounds", "time", "pitch", "bearing"):
                            if k in msg:
                                hub.state[k] = msg[k]
                    elif msg.get("type") == "cmd":       # UI actions that go through the same tools
                        try:
                            hub.call(msg["tool"], msg.get("args") or {})
                        except Exception as ex:
                            c.send(json.dumps({"type": "error", "error": str(ex), "tool": msg.get("tool")}))
            except (ConnectionError, OSError, ValueError):
                pass
            finally:
                with hub.lock:
                    if c in hub.clients:
                        hub.clients.remove(c)
                self.close_connection = True
    return H


def serve(args):
    load_env()
    path = Path(args.data) if args.data else DATA
    if not path.exists():
        sys.exit(f"no data yet: run `python pulse.py ingest` first (writes {path})")
    hub = Hub(World(path))
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(hub))
    srv.daemon_threads = True
    log(f"Triangle Pulse on http://localhost:{args.port}")
    srv.serve_forever()


# =========================================================================== MCP + CLI

def api_call(tool, args, port):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/cmd", data=json.dumps({"tool": tool, "args": args}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)["result"]
    except urllib.error.HTTPError as ex:
        raise RuntimeError(json.load(ex).get("error"))
    except urllib.error.URLError:
        raise RuntimeError(f"Triangle Pulse is not running on port {port}: start it with `python pulse.py serve`")


def ensure_server(port):
    """Start `pulse.py serve` in the background if nothing answers on the port."""
    def up():
        try:
            http_json(f"http://127.0.0.1:{port}/api/state", 2)
            return True
        except Exception:
            return False
    if up():
        return
    if not DATA.exists():
        raise RuntimeError(f"No event data yet. Run `.venv/bin/python pulse.py ingest` first (needs TAVILY_API_KEY and "
                           f"ANTHROPIC_API_KEY in .env); it writes {DATA}.")
    DATA.parent.mkdir(parents=True, exist_ok=True)
    with open(ROOT / "data" / "serve.log", "a") as out:     # never write to the MCP stdio channel
        subprocess.Popen([sys.executable, str(ROOT / "pulse.py"), "serve", "--port", str(port)], cwd=ROOT,
                         stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(60):
        time.sleep(0.5)
        if up():
            return
    raise RuntimeError(f"The map server did not start; see {ROOT / 'data' / 'serve.log'}")


def mcp_server(args):
    from mcp.server.mcpserver import MCPServer
    port = args.port
    srv = MCPServer("triangle-pulse", instructions=(
        f"Drive the live Triangle Pulse map (events across Raleigh, Durham, Cary, Chapel Hill) open at "
        f"http://localhost:{port}; the user's browser follows every call. Answer questions with query() first "
        "(Datalog: crunch, overlap, rain_risk, likely_busy, overhyped, sleeper, easy_for_group, group_load, event, "
        "hype, weather, drive), then show the answer: set_time, one fly_to, highlight the events, and annotate with "
        "a short finding plus the rule's filled-in text (why.ground). Clear old highlights and notes before a new "
        "topic. Times are local ISO without timezone (2026-12-19T19:30). Upcoming crowds and park haze are "
        "estimates; say so. The map server starts on the first call if it is not running."))
    started = []

    def call(tool, **kw):
        if not started:
            ensure_server(port)
            started.append(True)
        return api_call(tool, {k: v for k, v in kw.items() if v is not None}, port)

    @srv.tool(description=TOOLS["fly_to"])
    def fly_to(lat: Optional[float] = None, lng: Optional[float] = None, zoom: float = 12, place: Optional[str] = None,
               event_id: Optional[str] = None, pitch: Optional[float] = None) -> dict:
        return call("fly_to", lat=lat, lng=lng, zoom=zoom, place=place, event_id=event_id, pitch=pitch)

    @srv.tool(description=TOOLS["set_time"])
    def set_time(time: str) -> dict:
        return call("set_time", time=time)

    @srv.tool(description=TOOLS["play"])
    def play(speed: float = 6, until: Optional[str] = None) -> dict:
        return call("play", speed=speed, until=until)

    @srv.tool(description=TOOLS["pause"])
    def pause() -> dict:
        return call("pause")

    @srv.tool(description=TOOLS["highlight"])
    def highlight(event_ids: list[str] = [], clear: bool = False) -> dict:
        return call("highlight", event_ids=event_ids, clear=clear)

    @srv.tool(description=TOOLS["annotate"])
    def annotate(text: str = "", lat: Optional[float] = None, lng: Optional[float] = None, event_id: Optional[str] = None,
                 rule: Optional[str] = None, clear: bool = False) -> dict:
        return call("annotate", text=text, lat=lat, lng=lng, event_id=event_id, rule=rule, clear=clear)

    @srv.tool(description=TOOLS["filter"])
    def filter(categories: Optional[list[str]] = None, min_hype: Optional[int] = None, area: Optional[str] = None,
               text: Optional[str] = None, clear: bool = False) -> dict:
        return call("filter", categories=categories, min_hype=min_hype, area=area, text=text, clear=clear)

    @srv.tool(description=TOOLS["add_pin"])
    def add_pin(name: str, lat: Optional[float] = None, lng: Optional[float] = None) -> dict:
        return call("add_pin", name=name, lat=lat, lng=lng)

    @srv.tool(description=TOOLS["remove_pin"])
    def remove_pin(name: str) -> dict:
        return call("remove_pin", name=name)

    @srv.tool(description=TOOLS["rules"])
    def rules() -> dict:
        return call("rules")

    @srv.tool(description=TOOLS["plan"])
    def plan(day: str, start: str, end: str, start_place: str, anchors: Optional[list[dict]] = None,
             visit_minutes: int = 75) -> dict:
        return call("plan", day=day, start=start, end=end, start_place=start_place, anchors=anchors or [],
                    visit_minutes=visit_minutes)

    @srv.tool(description=TOOLS["get_view"])
    def get_view() -> dict:
        return call("get_view")

    @srv.tool(description=TOOLS["list_visible_events"])
    def list_visible_events(limit: int = 25) -> dict:
        return call("list_visible_events", limit=limit)

    @srv.tool(description=TOOLS["query"])
    def query(q: str, limit: int = 50) -> dict:
        return call("query", q=q, limit=limit)

    srv.run("stdio")


def ctl(args):
    kv = {}
    for item in args.kv:
        k, _, v = item.partition("=")
        try:
            kv[k] = json.loads(v)
        except json.JSONDecodeError:
            kv[k] = v
    print(json.dumps(api_call(args.tool, kv, args.port), indent=2, default=list))


def query_cli(args):
    w = World()
    for r in w.dl.query(args.q, args.limit):
        why = w.dl.explain(args.q.split("(")[0].strip(), r["fact"])
        print(why["fact"])
        if why["ground"]:
            print("   because", why["ground"])


def main():
    ap = argparse.ArgumentParser(description="Triangle Pulse")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest", help="find events, buzz and weather (needs TAVILY_API_KEY, ANTHROPIC_API_KEY)")
    p.add_argument("--days-back", type=int, default=30)
    p.add_argument("--days-ahead", type=int, default=14)
    p.add_argument("--today", help="pretend today is YYYY-MM-DD")
    p.add_argument("--results", type=int, default=8, help="Tavily results per listing search")
    p.add_argument("--page-chars", type=int, default=20000, help="max characters read per page")
    p.add_argument("--batch-chars", type=int, default=60000, help="characters of pages per Claude call")
    p.add_argument("--hype-limit", type=int, default=80, help="events to measure buzz for (2 searches each)")
    p.add_argument("--claude-workers", type=int, default=6)
    p.add_argument("--cache-hours", type=float, default=24)
    p.add_argument("--search-only", action="store_true", help="only run and cache the Tavily listing searches")
    p.set_defaults(fn=ingest)
    p = sub.add_parser("clean", help="fix venue positions and merge duplicate events in the data file")
    p.add_argument("--data", help="dataset (default data/pulse.json)")
    p.set_defaults(fn=clean_cmd)
    p = sub.add_parser("serve")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--data", help="dataset to serve (default data/pulse.json)")
    p.set_defaults(fn=serve)
    p = sub.add_parser("mcp", help="stdio MCP server that drives a running `serve`")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(fn=mcp_server)
    p = sub.add_parser("ctl", help="call an agent tool: ctl set_time time=2026-12-19T19:00")
    p.add_argument("tool", choices=list(TOOLS))
    p.add_argument("kv", nargs="*")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(fn=ctl)
    p = sub.add_parser("query", help='Datalog query over the data, e.g. "overlap(A, B)"')
    p.add_argument("q")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(fn=query_cli)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
