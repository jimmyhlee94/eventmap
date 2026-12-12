# QA handoff: Triangle events (branch `event-feeds`)

Build under test: 2026-12-12T14:30:25-05:00. 349 events (248 with map pins), dates 2026-12-12 to 2026-12-18 plus later hand-picked ones.
68 local college games through January 31 are in `GAMES.csv`.

## Setup
    git clone -b event-feeds https://github.com/jimmyhlee94/eventmap.git
    cd eventmap/feeds
    python3 -m http.server 8000
Open http://localhost:8000. Needs Python 3.9+ and internet (map tiles). No API key needed to view.

## Test cases
| # | Do | Expect | Pass/Fail |
|---|---|---|---|
| 1 | Load the page | List and map appear, no blank screen | |
| 2 | Pick another day in the day menu | List, count and pins change | |
| 3 | Switch to Weekly | Seven day headings, 2026-12-12 to 2026-12-18 | |
| 4 | Type "basketball" in Search, Weekly view | Only matching events | |
| 5 | Choose an area in the area menu | List narrows to that area's sources | |
| 6 | Tick "Show ongoing" | Multi-day events appear | |
| 7 | Click a map pin | Popup shows name and venue | |
| 8 | Click an event title | Source page opens in a new tab | |
| 9 | Narrow the window below 700 px | List and map stack vertically | |
| 10 | Open `GAMES.csv` and `ALL_EVENTS.csv` | Columns line up, text readable | |
| 11 | Compare 5 events with their source pages | Date, time and venue match | |
| 12 | Run `python3 scripts/build_events.py 7` | Finishes with a total; only Ticketmaster reports FAILED (no key) | |

## Known issues (do not file again)
- Some events have no pin, including the Duke University calendar events
- Visitor bureau listings show "See link for time", and later days are thin
- Church events, job fairs, blood drives, food trucks and donation spots are in the documents, not on the map
- High school game schedules are not included; restaurants are not included
- "Area" means the source's area, not necessarily where the event is

## Reporting a bug
Test number, what you did, what you expected, what happened, browser, screenshot.
