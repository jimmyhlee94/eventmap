# Triangle events app: team handoff (December 12, 2026)

## What is in this folder

- `HANDOFF.md`: this summary and the hand-picked listings
- `ALL_EVENTS.csv`: all 340 events in the calendar data (opens in Excel or Google Sheets)
- `index.html`: the calendar and map
- `scripts/build_events.py`: refreshes the event data

The church, job fair, blood drive, food truck and donation listings below are **not yet on the map or in the CSV**.

## How to test

You need Python 3.9 or newer and an internet connection.

1. Open a terminal in this folder.
2. Run `python3 -m http.server 8000`
3. Open http://localhost:8000
4. Check that:
   - Daily view lists events and shows pins on the map
   - Weekly view shows seven days
   - Picking another day changes the list
   - Search narrows the list
   - Clicking a pin shows the event name and venue
   - Event links open the source page
5. To refresh the data: `python3 scripts/build_events.py 7` (takes a few minutes)
6. Stop the server with Ctrl+C.

## Known limits

- Some events have no map pin, including the Duke ones
- The Raleigh and Chapel Hill visitor feeds only list 30 items each, so later days are thin
- Ticketmaster is off until there is an API key (Jimmy to handle)
- Check each source's terms of use before publishing

## Work so far

- Built a script that pulls events from public feeds (cities, universities, library, visitor bureaus)
- Built a daily and weekly calendar with a map: about 340 events for December 12-18, about 240 mapped
- Added a hand-picked list: nightlife, grand openings, meetups, markets, New Year's, Eventbrite picks
- Collected public church events, food truck rodeos, job fairs, blood drives, and food banks
- Added Ticketmaster support (needs a free API key; not tested live)
- Saved in the `feeds/` folder on a local branch, `event-feeds`; not yet shared with the repo

**Still open:** restaurant list, Ticketmaster key, permission to push to the repo, source terms of use

## Nightclubs and DJs

- **Paul van Dyk**
  Sat Dec 12, 2026, 9:00 PM
  The Fruit, Durham
  https://www.jambase.com/show/paul-van-dyk-the-fruit-20261212
- **MOODBOARD: Nile Ashton, Miss Ashley, Mas Culina, Damola**
  Sat Dec 19, 2026, 9:00 PM
  BOOM Club, 600 Foster Street, Durham, NC 27701
  https://ra.co/events/2587878
- **New Year's Eve at Legends with DJ Kyle House** (18+, cover charge)
  Thu Dec 31, 2026, 7:00 PM
  Legends Nightclub Complex, 316 W Cabarrus Street, Raleigh, NC 27601
  https://www.instagram.com/p/DgI3rkAhvZT

## Grand openings

- **Wolfside Urban Market ribbon cutting**
  Thu Dec 17, 2026, 11:30 AM
  Wolfside Urban Market, 149 E Davie St, Raleigh, NC 27601
  https://downtownraleigh.org/do/wolfside-urban-market-grand-opening-and-ribbon-cutting
- **Grand opening: Community Center climbing wall**
  Sat Dec 19, 2026, 12:00 PM
  Chapel Hill Community Center, 120 South Estes Drive, Chapel Hill, NC 27514
  https://www.chapelhillnc.gov/News/Climbing-Wall-Complete

## Meetups, networking and speakers

- **Claude Community x Tavily Build Day (Durham)** (Kickoff noon; venue on the registration page)
  Sat Dec 12, 2026, 12:00 PM
  Venue: see link
  https://luma.com/claude-3xkc
- **All Things AI Holiday Social with All Things Open**
  Tue Dec 15, 2026, 6:00 PM
  The Carolina Theatre, 309 W Morgan St, Durham, NC 27701
  https://allthingsopen.org/events/list
- **AMA Triangle Holiday Social** (Ticketed)
  Wed Dec 16, 2026, 6:00 PM
  Lynnwood Brewing Concern, 1053 East Whitaker Mill Road, Raleigh, NC 27604
  https://www.eventbrite.com/e/ama-triangles-2026-holiday-social-tickets-2005428006151
- **GTG Raleigh Holiday Party**
  Sun Dec 20, 2026, 5:00 PM
  Red Phone Booth, Durham
  https://www.eventbrite.com/e/2026-gtg-raleigh-holiday-party-tickets-2005560816390
- **A Conversation with Larry David** (A talk, not a motivational speaker)
  Sun Feb 21, 2027, time: see link
  DPAC, Durham
  https://www.broadwayworld.com/raleigh/article/Larry-David-Will-Come-to-DPAC-in-February-20261118

## Markets and festivals

- **Moore Square Winterfaire (last day Dec 13)**
  Sun Dec 13, 2026, 10:00 AM
  Moore Square Park, 201 S Blount St, Raleigh, NC 27601
  https://nceatandplay.com/play/triangle-christmas-markets-2026-holiday-markets-craft-fairs-and-tree-lightings
- **Holiday Patchwork Market**
  Sun Dec 13, 2026, 12:00 PM
  Durham Armory, 220 Foster St, Durham, NC 27701
  https://nceatandplay.com/play/triangle-christmas-markets-2026-holiday-markets-craft-fairs-and-tree-lightings
- **Triangle Pop-Up Handcrafted Holiday Market** (Also Sunday Dec 20, 10 AM to 3 PM)
  Sat Dec 19, 2026, 10:00 AM
  NC State Fairgrounds, 4285 Trinity Rd, Raleigh, NC 27607
  https://nceatandplay.com/play/triangle-christmas-markets-2026-holiday-markets-craft-fairs-and-tree-lightings

## New Year's Eve

- **First Night Raleigh** (Ticketed)
  Thu Dec 31, 2026, 2:00 PM
  City Plaza, Fayetteville Street, 400 Fayetteville Street, Raleigh, NC 27601
  https://thisisraleigh.com/new-years-eve-raleigh
- **New Year's Eve at The Westin** (Ticketed)
  Thu Dec 31, 2026, 8:00 PM
  The Westin Raleigh-Durham Airport, 3931 Macaw Street, Raleigh, NC 27617
  https://www.eventbrite.com/e/new-years-eve-at-the-westin-raleigh-tickets-1999201401208

## Church events open to the public

- **O Holy Night, Vocal Arts Ensemble of Durham** (free, donations accepted)
  Sat Dec 12, 2026, 4:00 PM
  Trinity United Methodist Church, 215 N Church Street, Durham
  https://triangleonthecheap.com/vocal-arts-ensemble-durham
- **Christmas Cantata** (free)
  Sun Dec 13, 2026, 8:30 AM and 11:00 AM
  Soapstone United Methodist Church, 12837 Norwood Road, Raleigh
  https://triangleonthecheap.com/soapstone-united-methodist-church
- **Live Drive-Through Nativity** (free)
  Mon Dec 14, 2026, 6:30-7:30 PM
  Soapstone United Methodist Church, 12837 Norwood Road, Raleigh
  https://triangleonthecheap.com/soapstone-united-methodist-church
- **Christmas at Calvary Raleigh**
  Sun Dec 20, 5:30 PM and Thu Dec 24, 4:00 PM
  Address: not found
  https://calvaryraleigh.com
- **Christmas Eve service**
  Thu Dec 24, 2026, 5:00 PM
  Triangle Baptist Church, 9713 Old Stage Road, Raleigh
  https://tribaptist.com/2026/11/09/christmas-eve-service-5pm

## Food truck rodeos and meetups

- **Food Truck Fridays** (weekly, free entry)
  Fridays 5-8 PM, next listed Dec 18
  The Glass Jug Beer Lab, 5410 NC Hwy 55, Suite V, Durham 27713
  https://www.glass-jug.com/rtp-food-trucks
- **Trucks for the Park** (private mini rodeo, check tickets)
  Sun Mar 14, 2027, 4:00 PM
  Durham Central Park, 501 Foster St, Durham 27701
  https://www.eventbrite.com/e/trucks-for-the-park-2026-tickets-1998244481034
- **Durham Central Park Food Truck Rodeo** (several times a year)
  2027 dates: not found yet
  501 Foster St, Durham 27701
  https://durhamcentralpark.org/events/food-truck-rodeo-info
- **Pay-What-You-Can Food Truck Rodeo, A Place at the Table** (yearly)
  Last found April 19, 2026; 2027 date not found yet
  300 W Hargett St, Raleigh 27601
  https://abc11.com/post/pay-what-can-food-truck-rodeo-returns-downtown-raleigh-sunday-hargett-street/18907552

## Job fairs and recruitment

- **Durham Career Fair** (all industries, incl. healthcare and education)
  Tue Jan 12, 2027, 9:30 AM-12:30 PM. Venue: see link
  https://careerfairconnection.com?tribe_events=durham-career-fair
- **OneDuke All-Industry Career Fair** (Duke students; check eligibility)
  Thu Jan 21, 2027, 10 AM-2 PM, 107 Union Drive, Durham
  https://careerhub.students.duke.edu/events/2027/01/21/2027-oneduke-all-industry-career-fair-in-person
- **NC State Engineering Career Fair** (engineering students)
  Tue Feb 2, 2027, 9:30 AM-4 PM, McKimmon Center, Raleigh
  https://engr.ncsu.edu/careerfair
- **Raleigh All Professions Career Fair** (free; incl. healthcare and skilled trades)
  Wed Feb 3, 2027, 9 AM-12 PM, McKimmon Center, 1101 Gorman Street, Raleigh
  https://www.superiorcareerfairs.com/raleigh-2-3-27
- **UNC Health Professions Fair** (UNC students; school admissions and recruiters)
  Tue Mar 30, 2027, 11 AM-4 PM, Rams Head Rec Center, Chapel Hill
  https://careers.unc.edu/resource/career-fairs-unc
- **Wake Tech Skilled Trades Career Fair**
  Tue Apr 6, 2027, 10 AM-1 PM, 9101 Fayetteville Road, Raleigh
  https://www.ncdps.gov/news/events/wake-technical-community-college-spring-2027-skilled-trades-career-fair

**Nursing hiring events:** Duke Health posts nursing hiring events; dates not confirmed
https://careers.dukehealth.org/us/en/events

## Blood drives and donation centers

- **Christmas Eve Blood Drive, American Red Cross**
  Thu Dec 24, 2026, 9 AM-1 PM, Aloft Durham Downtown
  https://americantobacco.co/events/christmas-eve-blood-drive-red-cross
- **Red Cross Durham Donation Center** (walk in or book; check hours)
  4737 University Dr, Durham. 1-800-RED CROSS
  https://www.redcrossblood.org/local-homepage/location/durham-american-red-cross.html
- **Red Cross Raleigh Donation Center**
  100 North Peartree Lane, Raleigh. 1-800-RED CROSS
  https://www.redcross.org/content/redcrossblood/en/local-homepage/location/raleigh-american-red-cross.html
- **The Blood Connection, Raleigh Donor Center** (open 7 days)
  5925 Glenwood Avenue, Suite 150, Raleigh. 800-392-6551
  https://www.thebloodconnection.org/north-carolina/raleigh

## Food banks and donation drop-offs

- **Food Bank of Central & Eastern NC, Raleigh** (donate or volunteer)
  1924 Capital Boulevard, Raleigh. 919-875-0707. Mon-Fri 8:30 AM-4 PM
  https://foodbankcenc.org/locations/raleigh
- **Food Bank of Central & Eastern NC, Durham** (donate or volunteer)
  1607 Hamlin Rd, Building F, Durham. 919-956-2513. Mon-Fri 8:30 AM-4 PM
  https://foodbankcenc.org/locations/durham
- **Urban Ministries of Durham** (food, clothing and goods)
  410 Liberty Street, Durham
  https://umdurham.org/food-pantry
- **TABLE** (food for local children; food drop box)
  209 E. Main St, Carrboro
  https://foodforunc.web.unc.edu/givehelp

No upcoming clothing or coat drive with a confirmed date and place has been added yet.

## Found through LinkedIn

- **Wire Raleigh-Durham: Advancing Women in Research** (free registration; business attire donations accepted)
  Tue Dec 15, 2026, evening. Venue: see registration link in the post
  https://www.linkedin.com/posts/suanngriffin_please-join-us-december-15th-at-the-next-activity-7525963446501265408-PhU4
- **Triangle Startup Collective with Jon Klinger** (100 seats, food provided)
  Mon Feb 8, 2027, 6-8 PM, Raleigh Founded, 509 W North St, Suite 224, Raleigh
  https://www.meetup.com/triangle-startup-collective/events/317319911/

## School games

68 home and local college games (Duke, UNC, NC State, NC Central) through January 31: see `GAMES.csv`.
High school schedules are not included yet.

## Restaurants

To be added.

## Ticketmaster

Not included yet. The code is ready and needs a free API key: https://developer-account.ticketmaster.com

## Event types to add next

Weekly recurring events are the best place to start.

- Trivia, karaoke and open mic nights
- Run clubs, group rides, yoga in the park
- Farmers markets and pop-up vendor markets
- Pickup sports and rec leagues
- Brewery and taproom nights
- College and high school games
- Volunteer days and fundraisers
- Cultural and heritage festivals
- Car meets and art walks
- Job fairs and small business expos

Already started: nightlife, grand openings, meetups, speakers, markets, church events, food trucks, job fairs,
blood drives, food banks.

## Data sources

Events per source in the current data (December 12-18, plus later dates from the hand-picked list):

- Starter list: 15
- Visit Raleigh: 29
- Visit Chapel Hill: 30
- NC State: 18
- UNC: 4
- Duke: 54
- Durham County Library: 105
- City of Durham: 9
- Town of Apex: 11
- Town of Carrboro: 11
- Town of Holly Springs: 58
- Orange County: 0

- **Needs a key or payment:** Ticketmaster (free key), Meetup, Eventbrite
- **Blocked automated access:** City of Raleigh, Town of Chapel Hill, Town of Cary, Town of Morrisville, Town of Garner, Town of Hillsborough
- **No feed found yet:** Wake County and Wake libraries, Durham County government, Discover Durham, Town of Wake Forest, GovEvents
- **General sites for browsing:** https://www.govevents.com/calendar (government events), https://www.durhamnc.gov/AgendaCenter (Durham meeting records)

## Public meetings (Durham City Council)

City Hall, 101 City Hall Plaza, Durham. Open to the public.

- Mon Dec 21, 7 PM: regular meeting
- Mon Jan 4, 10 AM: work session; 7 PM: regular meeting
- Thu Jan 7, 1 PM: work session
- Tue Jan 19, 7 PM: regular meeting
- https://www.durhamnc.gov/3072/City-Council-Meeting-Dates-for-2026

## The repo

- github.com/jimmyhlee94/eventmap now contains Jimmy's app, Triangle Pulse: a time-scrubbed event map with insights
  and agent control. It needs Tavily and Anthropic API keys.
- Our work is in `feeds/` on the local branch `event-feeds`. It has not been pushed. The newest list and handoff
  files are not committed.
- Suggested next step: offer our feeds and lists to Jimmy's app as an extra data source.

## Open items

1. Ask Jimmy for permission to push our branch and open a pull request.
2. API keys, including Ticketmaster: Jimmy to handle.
3. Add the restaurant list (not received yet).
4. Put church events, job fairs, blood drives, food trucks and donation spots on the map.
5. Add a small venue lookup so Duke events get map pins.
6. Check each source's terms of use.
