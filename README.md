# Triangle Pulse

A living map of events across the Triangle (Raleigh, Durham, Cary, Chapel Hill) that you scrub through time,
from about a month back to two weeks ahead. Built for the Claude + Tavily Build Day (Open lane).

- **Dots** are events. Size = crowd (reported attendance for past events, a capacity-based estimate for upcoming ones). Glow = hype.
- **Wiggle**: the few upcoming events most in the zeitgeist shake; shake speed follows buzz momentum. Past events sit still at their actual size.
- **Weather tint** per area (Open-Meteo archive for the past, forecast for the future) and **park haze** where popular parks will likely be busy (an estimate).
- **Insights** come from Datalog rules over facts gathered by Tavily and Claude. Every insight shows the rule that fired, with its values filled in.
- **Planning**: give a free window, a start point and anchors ("at Koka Booth by 5 PM"); Datalog chains up to 3 events that fit, the top plans are drawn as real road routes, and the slider plays the day along them.
- **Agent control**: the server holds the view state and the browser follows over a WebSocket. The same tools are exposed as an HTTP API, an MCP server and a CLI, so Claude can scrub, fly, highlight and pin a rule on the map while you watch.

## Run it

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env        # add ANTHROPIC_API_KEY, and TAVILY_API_KEY unless you use `tvly login`
.venv/bin/python pulse.py ingest     # writes data/pulse.json (searches are cached in data/cache)
.venv/bin/python pulse.py serve      # http://localhost:8765
```

Tavily works with either `TAVILY_API_KEY` or the Tavily CLI's saved login (`tvly login`); with the CLI, page text
comes from a cached `tvly extract` call per page. `--search-only` runs and caches just the Tavily part.

`ingest` options: `--days-back 30 --days-ahead 14 --hype-limit 80 --results 8`. A full run makes about 35 listing
searches plus 2 buzz searches per event, and about 40 Claude calls (extraction per week and city, hype scoring, plan
explanations). Lower `--hype-limit` or the day range for a cheaper run. Only `ingest` and the one-line plan
explanations need keys; weather (Open-Meteo), geocoding (Nominatim) and drive times (OSRM) are free and keyless.

The repo includes a snapshot, `data/pulse.json` (729 events, Nov 12 – Dec 26 2026, gathered Dec 12), so
`pulse.py serve` works right after cloning, with no keys. Run `ingest` again for fresh data.

MapLibre GL JS 5.6.0 (BSD-3-Clause) and deck.gl 9.1.14 (MIT) are bundled in `vendor/` with their licenses and
served by `pulse.py`, so the page needs no CDN. Map tiles still come from OpenFreeMap.

## How it works

```
Tavily search ──► Claude (structured output) ──► facts ──► Datalog ──► insights + plans ──► map
  listings per week × city            event(E, Name, Area, Day, Start, End, Kind, Outdoor)
  venue/visitor calendars             crowd/expected/actual, hype(E, Score, Momentum)
  buzz per event (news + local)   Open-Meteo ──► weather(Day, Area, Code, TMax, Rain)
                                  OSRM ──► drive(Pin, E, Minutes), travel(From, To, Minutes)
```

**Hype** per event: result volume, mentions in local sources (WRAL, News & Observer, INDY Week, Axios Raleigh,
r/raleigh, r/bullcity, Chapelboro, WUNC), momentum (articles in the last 7 days vs the 7 before, measured before the
event for past ones) and text signals (sold out, lines, added shows). Claude scores it 1–5 with a one-line reason.

**Datalog** (`pulse.py` has a small engine: stratified negation, arithmetic, aggregates, provenance):

| Rule | Meaning |
|---|---|
| `overlap(A, B)` | two big events, same area and day, nearby venues, overlapping times |
| `crunch(Area, Day, Load)` | the evening crowd in an area passes 8,000: parking and traffic warning |
| `overhyped(E)` / `sleeper(E)` | was the hype right: buzz vs actual turnout for past events |
| `rain_risk(E, R)` | outdoor event on a day with ≥50% rain |
| `likely_busy(Park, Day)` | nice weather + weekend/holiday + popular park (an estimate) |
| `easy_for_group(E)` | every pinned place within 30 minutes; `group_load(E, sum(M))` |
| `fits(E)`, `next(A, B)` | planning chains of up to 3 events between the start and the final anchor |

Try one from the shell: `.venv/bin/python pulse.py query "crunch(Area, Day, Load)"`.

## Agent control

Tools: `fly_to`, `set_time`, `play`, `pause`, `highlight`, `annotate`, `filter`, `add_pin`, `remove_pin`, `plan`,
`get_view`, `list_visible_events`, `query`, `rules`.

- **MCP**: `.mcp.json` registers `pulse.py mcp` for Claude Code in this folder; it starts the map server if needed.
  `CLAUDE.md` tells Claude how to set the project up and how to answer questions on the map.
- **CLI**: `.venv/bin/python pulse.py ctl set_time time=2026-12-19T19:30`
- **HTTP**: `POST /api/cmd {"tool": "fly_to", "args": {"place": "DPAC", "zoom": 13}}`

Demo moment: ask Claude "Where will Saturday be jammed?" It queries `crunch` and `overlap`, scrubs to Saturday night,
flies to the area, highlights the collision and pins the rule on the map.

## Demo video

**[Watch the 75-second demo](demo/triangle-pulse-demo.mp4)** (recorded with sample events labeled TEST while the live Tavily ingest ran).

`demo/shots.json` is a shot list for the companion demo-video tool (Playwright + ffmpeg): it records the running map
with captions and eased zooms.

## What's next

Turnout for "was the hype right" from more sources, live traffic for crunch nights, transit routing, per-person
group plans, and a public deployment.
