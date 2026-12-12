#!/usr/bin/env python3
"""Write GAMES.csv: local college games from today through the next 50 days."""
import csv, runpy, sys
from datetime import timedelta
from pathlib import Path

sys.argv = ["build", "1"]
src = (Path(__file__).parent / "build_events.py").read_text()
g = {"__file__": str(Path(__file__).parent / "build_events.py"), "__name__": "games"}
exec(compile(src.split("events, seen, report = [], {}, {}")[0], "build_events", "exec"), g)
last = g["FIRST"] + timedelta(days=50)
rows = []
for s in g["SOURCES"]:
    if s["type"] != "athletics": continue
    for e in g["athletics"](s):
        t = e["start"].astimezone(g["TZ"])
        if g["FIRST"] <= t.date() <= last:
            rows.append([t.strftime("%Y-%m-%d"), t.strftime("%H:%M") if e["time_known"] else "", e["title"], e["venue"], s["name"], e["url"]])
rows = sorted({(r[0], r[1], r[3][-12:]): r for r in rows}.values())
with open(g["ROOT"] / "GAMES.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f); w.writerow(["date", "time", "game", "venue", "source", "link"]); w.writerows(rows)
print(len(rows), "games,", g["FIRST"], "to", last)
for r in rows:
    if any(k in r[2] for k in ("Basketball", "Football")): print(r[0], r[1], r[2], "|", r[3])
