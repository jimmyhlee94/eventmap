# Event feeds

Daily and weekly calendar and map of events in the North Carolina Triangle.

## Run
From this `feeds` folder:

    python3 scripts/build_events.py 7     # refresh data for the next 7 days
    python3 -m http.server 8000           # then open http://localhost:8000

## Files
- `data/sources.json`: feeds that work, ones needing a key or payment, blocked sites, gaps
- `data/events.json`, `events.geojson`, `events.js`: generated events
- `data/geocode_cache.json`: cached US Census geocoder results

## Event fields
`id, title, start, end, all_day, ongoing, venue, address, lat, lng, categories, url, sources, area, time_known`
Times are America/New_York. `lat`/`lng` are null when the location is unknown.

## Before launch
- Check each source's terms of use, especially the two visitor bureaus.
- `area` comes from the source, not the event's actual location.
- Duplicate removal only matches identical titles.
- OpenStreetMap's public map tiles have a usage policy; pick a tile provider for production.
- Visitor bureau feeds give dates only. A multi-day listing shows on every day in its range, even if the event runs only some of them.
- `data/starter_events.json` is a hand-kept list (nightlife, openings, meetups, speakers). Edit it to add events; dates beyond the current week appear in the daily view.
- Ticketmaster: add `TICKETMASTER_API_KEY=...` to the `.env` file outside the repo.
