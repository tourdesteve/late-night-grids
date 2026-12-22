# Late Night Grids collector

This script collects Jazz Fest late-night shows from venue calendars, ticketing sites and artist tour listings. It merges duplicates, applies your own corrections, and writes:

- `out/shows.json`: the data the app reads
- `out/review.csv`: shows to check before you trust them (open it in Excel or Google Sheets)
- `out/health.json`: one line per venue saying whether it worked, found nothing, or hit an error

It needs Python 3.9 or newer and nothing else.

## First run

```
cd collector
python3 collect.py run
```

Venues that publish standard event data (TicketWeb pages, many WordPress and Squarespace sites) work without any setup. Three sources need keys:

| Source | What it adds | Key |
|---|---|---|
| AI reader | Venues whose calendars are plain text or built with Wix, like Spotted Cat and Rock 'n' Bowl, plus a backup for any venue whose structured read finds nothing | console.anthropic.com, then `export ANTHROPIC_API_KEY=...` |
| Ticketmaster | House of Blues, Joy Theater, Saenger and Civic, plus TicketWeb venues Tipitina's, Chickie Wah Wah, Howlin' Wolf and Snug Harbor | Sign up at developer.ticketmaster.com, then `export TICKETMASTER_API_KEY=...` |
| Bandsintown | Shows an artist has announced before the venue posts them | Request an app ID from Bandsintown's artist platform, then `export BANDSINTOWN_APP_ID=...` |

After you have the Ticketmaster key, find each venue's ID and paste it into `venues.json` where it says `SET_ME`:

```
python3 collect.py find-venue "House of Blues"
python3 collect.py find-venue "Joy Theater"
python3 collect.py find-venue "Saenger"
python3 collect.py find-venue "Civic"
python3 collect.py find-venue "Tipitinas"
python3 collect.py find-venue "Chickie Wah Wah"
python3 collect.py find-venue "Howlin Wolf"
python3 collect.py find-venue "Snug Harbor"
```

At the end of each run the script prints a table of every venue and its status. A venue marked "needs setup" is waiting for a key or ID.

## Venues included (18)

Tipitina's, Maple Leaf, Chickie Wah Wah, Howlin' Wolf, Republic, House of Blues, Joy Theater, Saenger, Civic, Orpheum, Toulouse Theatre, d.b.a., Blue Nile, Snug Harbor, Spotted Cat, Preservation Hall and Rock 'n' Bowl. Le Bon Temps is listed for shows you add by hand.

## The AI reader

Some calendars have no structured data: plain text, Wix pages, or a list of image captions. For these, the script sends the page text to Claude (the model is set in `config.json`), which returns each show's artist, night, times, price and ticket link. It's told to copy only what the page says and never guess.

- Every AI-read show is flagged for review until you confirm it, or until another source (a ticket site, say) lists the same show.
- Results are saved in `out/ai_cache.json`, so an unchanged page isn't sent again. Most runs cost nothing.
- `"fallback": "ai"` on a source means: try the structured read first, and use the AI only if that finds nothing.

## The files you edit

- **venues.json**: one entry per room. `sources` says where to look. `aliases` are the other spellings ticketing and artist sites use ("Tipitinas", "The Wolf"), so their listings land on the right row. To add a venue, copy an entry. If its calendar page lists shows with links to individual event pages, add `"follow": "part-of-the-event-link"` so the script opens each one.
- **artists.json**: artists to check on Bandsintown, plus their verified `merch` and `bandcamp` links. Every show by that artist gets those buttons.
- **overrides.csv**: your word is final. `ok` = you checked a flagged show and it's right. `add` = a show that isn't online anywhere. `fix` = correct the price, time, sold-out status or ticket link on a collected show. `hide` = drop a listing that isn't a real show. Times are 24-hour, and 02:00 means 2am that night. If an `ok`, `fix` or `hide` row doesn't match any collected show, the script warns you.
- **config.json**: festival dates, which words mark non-music events to skip ("trivia", "brunch"), and the default set length when a venue posts no end time.

## How it decides things

- **Which night?** A show starting before 6am counts as the previous night, so a 1:30am Saturday set appears on Friday's grid as 1:30a.
- **Duplicates.** The same venue and night, a similar name, and starts within 3 hours count as one show. Its source badges are combined, ticket links prefer the ticketing site, and if two sources give different times the show is flagged.
- **Canceled shows.** A show marked canceled or postponed by its venue or ticket seller leaves the listings, and anyone who saved it is told. If that's wrong, put it back with an `add` row in `overrides.csv`.
- **Sold out or not on sale?** Only a source that says "sold out" gets that label. Otherwise the app says when sales open, that they have ended, or to check.
- **Permanent show IDs.** `out/show_ids.json` remembers every show, so people's saved shows survive a new name, time or venue. Don't delete it.
- **What gets flagged for review:** a show found only on an artist's or promoter's page, a show at a venue not on the grid, a show read by AI, a show found only on an artist's tour page, a venue name the script doesn't recognize, a listing with a date but no time, or sources that disagree on the time.

## The watchlist: artists and promoters

Many late-night shows are announced by the band or the promoter before the venue lists them. `artists.json` holds a watchlist of about 35 artists who regularly play Jazz Fest late nights, plus the promoters who book the big series (Nolafunk, Live For Live Music's Fest by Nite, and OffBeat's news coverage).

- **Artists:** the collector opens each artist's site in a headless browser (most tour lists load with scripts) and finds the tour page. If the page mentions New Orleans, the AI pulls out festival-week shows. Pages that don't mention New Orleans are never sent to the AI.
- **Promoters:** the collector reads the promoter's page and its newest matching articles (`follow`). The AI is told to skip dates whose year it can't confirm, so last year's recaps aren't mistaken for this year's shows.
- **Rechecks:** each entry is checked at most every 12 hours (`watch_every_hours` in `config.json`).
- **Flags:** shows found this way are flagged "found on the artist's site / a promoter's page" until the venue or a ticket site lists them too, at which point the sources merge.
- **Other venues:** a show at a venue that isn't on the grid (Cafe Istanbul, say) appears in an "Other venues" row with the venue's name.

To add an artist, copy an entry and set `site`. If the collector can't find the tour page on its own, add `tour` too. The run page lists any site it couldn't read.

## Merch product previews

If an artist's or venue's merch link is a Shopify store, this saves up to four products (name, price, link) to `out/merch.json`:

```
python3 collect.py merch
```

Stores on other platforms keep their plain link.

## Running it on a schedule

The included GitHub workflow (`.github/workflows/collect.yml`) runs the collector every 4 hours, saves the results, publishes the app, and shows the venue status and review list on each run's page. Setup steps are in the main README.

To run it on your own machine instead, use cron:

```
23 */4 * * * cd /path/to/collector && python3 collect.py run
```

## Testing without the internet

```
python3 tests/make_fixtures.py
TICKETMASTER_API_KEY=test BANDSINTOWN_APP_ID=test ANTHROPIC_API_KEY=test python3 collect.py --config-dir tests/cfg run --fixtures tests/fixtures --out tests/out
```

This uses saved sample pages with made-up shows, in each source's real format, plus saved AI replies. Venues without a sample page show as errors in this test, which is expected.

## Be a good neighbor

The script makes at most one request per second and identifies itself. Put your contact email in the `UA` line at the top of `collect.py`. Check each site's terms before you rely on it, and ask the venues directly: most are glad to be listed and will tell you the best feed to use.
