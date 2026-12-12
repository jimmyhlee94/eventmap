# Triangle Pulse: instructions for Claude

Triangle Pulse is a live, time-scrubbable map of events across Raleigh, Durham, Cary and Chapel Hill. You help the
user explore it and plan around it. The map runs in their browser at http://localhost:8765 and follows every tool
call you make, so treat each call as something the user sees happen.

## First-time setup

Run these yourself if the user asks you to get it going (check each step first; skip what is already done):

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

- **Keys** live in `.env` (copy `.env.example`): `ANTHROPIC_API_KEY`, and `TAVILY_API_KEY` unless the user is
  logged in to the Tavily CLI (`tvly login`), which `ingest` uses automatically. Ask the user to add them
  to `.env` themselves. Never ask them to paste a key into the chat, and never print, log or commit `.env`.
- **Data**: the repo ships a snapshot in `data/pulse.json` (729 events, Nov 12 – Dec 26 2026), so the map works
  without keys. A fresh one is built by `.venv/bin/python pulse.py ingest`. It spends the user's Tavily and
  Anthropic credits (roughly 35 listing searches, 2 searches per event for buzz, and about 40 Claude calls), so say
  that and get a yes before running it. For a cheaper first run: `--days-back 7 --days-ahead 7 --hype-limit 20`.
  It takes several minutes; run it in the background. Searches are cached in `data/cache` for 24 hours.
- **Map server**: `.venv/bin/python pulse.py serve` (port 8765). The `triangle-pulse` MCP server in `.mcp.json`
  starts it for you on the first tool call if it is not running. Tell the user to open http://localhost:8765.

## Using the map tools (MCP `triangle-pulse`)

| Tool | Use it to |
|---|---|
| `query(q)` | ask the Datalog facts and rules; each answer comes with the rule that fired |
| `list_visible_events(limit)` | see what is on screen at the current time (gives event ids) |
| `get_view()` | read the current center, zoom, time, filters, highlights |
| `set_time(time)` | scrub to a local time, ISO without timezone: `2026-12-19T19:30` |
| `play(speed, until)` / `pause()` | animate time (`speed` = hours per second) |
| `fly_to(place \| lat+lng \| event_id, zoom)` | move the map; zoom ~10 for the region, 12–13 for a town, 14+ for a venue |
| `highlight(event_ids)` / `highlight(clear=true)` | ring events |
| `annotate(text, event_id \| lat+lng, rule)` / `annotate(clear=true)` | pin a note, ideally with the rule that explains it |
| `filter(categories, min_hype, area, text)` / `filter(clear=true)` | narrow what is shown |
| `add_pin(name)` / `remove_pin(name)` | places for drive times and group load (Duke Chapel, Old Well, NC State Belltower, Koka Booth by default) |
| `plan(day, start, end, start_place, anchors)` | chains of up to 3 events that fit a free window; anchors are `[{"place": ..., "time": "HH:MM"}]`, the latest is where the day ends |

How to answer well:

1. **Find the answer with `query` first, then show it.** For "Where will Saturday be jammed?": `query("crunch(Area, Day, Load)")`
   and `query("overlap(A, B)")`, pick Saturday's rows, then `set_time` to that evening, `fly_to` the area,
   `highlight` the events involved and `annotate` with a one-line finding and the rule's `ground` text from the
   query result.
2. **Show your reasoning on the map, not just in chat.** Every insight comes from a rule; quote it (the `why.ground`
   field has the values filled in) so the user can see why.
3. **Keep the map calm.** One `fly_to` per answer, clear old highlights and notes (`clear=true`) before a new topic,
   and don't `play` unless asked or when showing a plan.
4. **Use the user's words for places.** `fly_to(place=...)`, `add_pin(name=...)` and `plan(start_place=...)` accept
   names; pins and "lat,lng" work too. Places outside the Triangle will not resolve.
5. **Be honest about the data.** Upcoming crowds are estimates from venue capacity; past crowds are reported
   numbers only when a source said so. Park haze is an estimate. Hype is a 1–5 judgment from search evidence.
   Weather is a forecast for future days.

Datalog query patterns (variables are Capitalized, `_` is a wildcard):

```
crunch(Area, Day, Load)          overlap(A, B)            rain_risk(E, Rain)
likely_busy(Park, Day)           overhyped(E)             sleeper(E)
easy_for_group(E)                group_load(E, Minutes)   night_load(Area, Day, Load)
event(E, Name, Area, "2026-12-19", Start, End, Kind, Outdoor)   hype(E, Score, Momentum)
weather("2026-12-19", Area, Code, TempF, RainPct)               drive("Duke Chapel", E, Minutes)
```

Times inside facts are minutes after midnight (1140 = 7:00 PM). Days are `YYYY-MM-DD` strings.

No MCP? The same tools work from the shell: `.venv/bin/python pulse.py ctl <tool> key=value ...`
(for example `ctl query 'q=crunch(Area, Day, Load)'`), or `POST /api/cmd {"tool": ..., "args": {...}}`.

## Working on the code

- `pulse.py` holds everything on the Python side: ingest (Tavily + Claude structured outputs), weather (Open-Meteo),
  geocoding (Nominatim, 1 request/second, cached), drive times (OSRM), the Datalog engine, `World` (facts, insights,
  planner), `Hub` (view state + tools), the HTTP/WebSocket server, the MCP server and the CLI.
- `pulse.py clean` fixes venue positions and merges duplicate listings in `data/pulse.json` (ingest runs it
  too; the server also cleans on load without network lookups).
- `index.html` is the whole front end, no build step. MapLibre and deck.gl are bundled in `vendor/` and served by
  `pulse.py` (`/vendor/...`); keep it that way so the page works where CDNs are blocked.
- The rules are the `INSIGHT_RULES` and `PLAN_RULES` strings in `pulse.py`. A `%` comment line right above a rule
  becomes its description in the UI. After changing rules, check them with
  `.venv/bin/python pulse.py query "<pred>(...)"`.
- Adding a tool means a `t_<name>` method on `Hub`, an entry in `TOOLS`, a wrapper in `mcp_server`, and (if the
  browser should react) a case in `handle()` in `index.html`.
- Claude calls use `claude-opus-5-5` through `client.beta.messages.parse` with Pydantic schemas and the server-side
  refusal fallback. Keep that pattern.
- Verify front-end changes in a browser against a running `serve`; only the map tiles need network access.
