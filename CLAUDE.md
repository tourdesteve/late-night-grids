# Late Night Grids: notes for Claude

Read this first. It's the project's memory between chat sessions. The owner (Steve, GitHub `tourdesteve`) keeps a human-facing hub doc too: https://claude.ai/artifact/3KD6gp5ZwCPR3ngJAbx1dt. Keep both up to date when something important changes, and add a line to the log at the bottom of this file.

## What this is

A fan app listing New Orleans Jazz Fest late-night club and theater shows (Weekend 1, the Daze Between, Weekend 2), similar in purpose to jazzfestgrids.com, but filled in automatically instead of by hand. Every show links to tickets, the venue's calendar and merch.

- Live: https://latenightgrids.com/ (GitHub Pages custom domain, set Dec 22, 2026; also https://tourdesteve.github.io/late-night-grids/). Domain registered at GoDaddy for 3 years (to Dec 2029).
- Festival dates are in `collector/config.json` (2027: Apr 22–25, Daze Apr 26–28, Apr 29–May 2)

## Layout

- `index.html`: the whole app (one file). It loads `shows.json` from the same folder. Views: Tonight (default; on now / up next, swipe or arrows between nights), Grid (venues × time), List (show cards plus search), Calendar (all nights), Whole Fest (desktop only: venues × all 11 nights) and My Shows (saved in localStorage `lng-saved`: show id → what it looked like when saved, so changes and cancellations are explained; the older `lng-stars` is only read once to migrate; clash warnings, .ics export, share). Filters (area, my shows, hide sold out, confirmed only, empty venues), What's New since last visit (localStorage `lng-seen`), links via `#view=…&night=…` and `#show=<id>` (old key links still work), print layout, `?now=2027-04-30T22:40` to test Tonight. Phones get a bottom tab bar.
- Phone grid (`renderPhoneGrid`, 760px and narrower; desktop keeps `renderGrid`): the night and the hours stay pinned as the page scrolls down, venues stay pinned as the hours scroll sideways. The hours are a separate row moved by `follow()`, because a sideways-scrolling box can't pin its header to the page. Opens at the current time tonight, or at the first show on other nights. Red = saved, outline = listed, stripes = sold out, dashed = not confirmed. Venues with nothing left (or posted) fold behind one button. Small header with a search icon (body classes `pg`, `srch`); tapping the date opens the Calendar. Owner picked this layout Dec 22 (canvas row "Phone grid", Grid 1).
- Night plan (My Shows): `festPlan` is all 11 nights on one screen, and tapping one opens `nightPlan` stop by stop (`#view=mine&night=<id>`, Back returns). Overlapping shows become a "PICK THIS" choice. Picking never unsaves anything: on the saved entry in `lng-saved`, `bk` = kept as backup to that show id, `ok` = ids it overlaps that the fan kept anyway, `got` = has tickets. A backup returns to the plan by itself if the picked show is canceled, unsaved or moved (`backupTo`). Backups stay out of sharing and calendar export. Travel times (`DRIVE`, by neighborhood) are our own rough guesses and say so in the app; a venue in a new neighborhood needs a row there. On phones My Shows uses the same small header as the grid (`smallHead`).
- Plan links (`readPlan`, `renderFriend`, view `friend`): the plan is in the link after the #, so nothing is stored on a server. `#plan=` = show ids only, for friends (no backups, tickets or follows). `#backup=` = base64url JSON of all saved shows with tickets and picks, plus followed artists. Opening a link saves nothing until a button is tapped, and adding never changes what is already saved. iPhones keep a Home Screen app's storage apart from Safari's, so My Shows has "Open a plan link" to paste one in (`openPaste`). Links people already sent must keep working: never change these formats, only add to them.
- Search (`finder`, `search`): any word order, no punctuation, nicknames (`NICK` venues, `HOOD` neighborhoods, artist `aliases` and initials), nights ("Saturday", "May 1", "4/30", "weekend 2", "tonight"), near spellings only when nothing matches exactly. A venue or night with nothing posted says so.
- Back button: views, open shows, the Follow panel and searches are history steps (`nav`, `syncHash`, `syncSearch`, `showSheet`, `onPop`); changing night or filter is not. Call `nav()` before switching view in new code. Step state is `{sheet, q, y}`.
- Clock (`tick`, every 30s and on return to the app): redraws only when a show starts, ends or gets within an hour, never under an open show or a search. Listings are fetched again on return after 30 minutes (`refresh`). Tonight is split into Also on now, Starting soon (60 min), Later tonight and Time not announced.
- Getting there: GET AN UBER (`uber`, universal link m.uber.com/ul, needs the venue's `address` and `geo` [lat, lon] from venues.json; opens in the same tab so iPhones hand it to the app) plus a small walking link (`walk`). Owner's choice Dec 22. No Uber client_id, so no Uber account or key is involved. A new venue needs an `address` and `geo` (from Overture Maps places, S3 open data); without `geo` the button falls back to Google Maps directions. The first version sent only the address and failed on the owner's phone.
- Style: poster-accurate show card. Day: royal blue `#1F3FA6` and vermilion `#D63A22` on aged card `#F1E6CC`. Night (dark mode, follows the device's light/dark setting only; no switch): card `#0F1A4A`, ink `#F1E6CC`, accent `#F0674C`, taken from the reference posters' inks. Fonts Anton, Oswald, Ultra (Clarendon-style dates), Zilla Slab, Archivo. Double rules, stars, ovals, slight misregistration, halftone burst.
- Type scale: 11 (dense grid/planner cells only), 12, 14, 16, 20, 26, 34px; tracking .04em for Oswald labels, .14em for kickers. Spacing scale 4/8/12/16/24px. Roles: Anton = names/display, Oswald = labels/buttons, Ultra = dates/times, Zilla Slab = details/notes/stamps, Archivo = small print/inputs. Keep new UI on these. Decorative ovals (IN PERSON, ON NOW, WHAT'S NEW, SOLD OUT) are printed double-ring outlines, never filled, so they don't read as buttons; buttons are rectangles, filter chips are pills. Search is a rounded pill (icon, clear ×, "/" shortcut). Tab icons are inline SVG. `og.png` is the share preview (copied by the workflow).
- `sw.js`, `manifest.webmanifest`, `icons/` (app icon: cream fleur-de-lis inside a coral double-ring oval on midnight `#0F1A4A`, design canvas option H4; maskable versions shrink it to 80%; bump `CACHE` in sw.js when assets change): offline support and Add to Home Screen. The workflow copies them into the Pages site. The artwork is original: never use the Tipitina's name, logo or poster art, or artist photos.
- `collector/collect.py`: the collector (stdlib plus optional Playwright). `python3 collector/collect.py run --out collector/out`
- `collector/venues.json`: venues and their sources (`jsonld` with `follow`, `squarespace`, `ticketmaster` (needs `venue_id`), `ai`, `fallback: ai`, `render: true`)
- `collector/artists.json`: watchlist of artists (`site`, optional `tour`, `merch`, `bandcamp`, `aliases`) and promoters (`url`, `follow` regex). Merch: a link set here wins; otherwise the collector reads the store and Bandcamp links from the band's homepage (`merch_links`). Bands not on the list get merch from their listing's own links (JSON-LD performer url/sameAs, Ticketmaster attraction homepage), only if that page names the band (guards lapsed domains); cached in `out/merch_found.json`, rechecked weekly (`find_new_merch`). Billings like "X & Friends perform …" match X. squirrelnutzippers.com redirects to an unrelated site: never link it.
- `collector/lineup.json`: names from the official Fest lineup, offered in the app's Follow list with the watchlist (`follow_list` → `artists` in shows.json). Refresh it each year. Lineup names are matched to listings only; the collector does not read those bands' own sites.
- `collector/overrides.csv`: the owner's corrections, which always win (`add`, `fix`, `ok`, `hide`)
- `collector/config.json`: dates, skip words, `ai_model`, `watch_every_hours`
- `collector/out/`: run outputs committed by CI: `shows.json`, `review.csv`, `health.json`, `watch.json`, `ai_cache.json`, `watch_state.json`, `show_ids.json` (permanent show ids: never delete or edit, people's saved shows depend on it)
- `collector/summary.py`: writes the run-page summary
- `collector/tests/`: offline fixtures. `python3 collector/tests/make_fixtures.py`, then `TICKETMASTER_API_KEY=t BANDSINTOWN_APP_ID=t ANTHROPIC_API_KEY=t python3 collector/collect.py --config-dir collector/tests/cfg run --fixtures collector/tests/fixtures --out collector/tests/out` (delete `tests/out` afterwards). Run `python3 collector/tests/test_saved_shows.py` after any change to ids, merging or ticket status, and `python3 collector/tests/test_tickets.py` after any change to ticket links, prices or on-sale times.
- `.github/workflows/collect.yml`: every 4 hours, plus a manual run. Installs Playwright, collects, commits `collector/out`, deploys `index.html` + `shows.json` to Pages.

## How the collector decides

- A start before 6am belongs to the previous night (1:30am Sat → Fri night, minute 1530 after Fri midnight).
- Duplicates are the same venue and night, a similar name and a start within 3 hours. Sources merge; ticket links prefer ticketing.
- Flags (`review` reasons, shown dashed in the app): read by AI, found only on an artist's or promoter's page, a venue not on the grid ("Other venues" row), time not announced (`time_tba`, placeholder 10pm), times disagree.
- The AI reader (Claude Haiku via the Anthropic API) runs only on changed pages (cached by content). Watchlist pages go to the AI only if they mention New Orleans. Each watchlist entry is rechecked every 12h.
- Article prompts skip dates whose year can't be confirmed, so old recaps are never misread as next year's shows.

- Show ids (`assign_ids`): a show keeps its id when its name, time or (same night, exact name) venue changes; `was` in shows.json lists its earlier app keys and merged ids. Shows that disappear go in the separate `gone` list: `cancelled`, `postponed`, `unlisted`, or `unchecked` when the venue couldn't be read, so a blocked site never looks like a cancellation.
- Blocked venue (`keep_unread`): when a venue's site returns errors or suddenly reads as empty, its last known shows stay in `shows.json` with `unread` (when last seen), and the app marks them "Not rechecked since …" and dashed. Dropped after 14 days unseen (`keep_unread_days`), if hidden in overrides, or if the same act turns up elsewhere that night. The block itself is respected: nothing is retried in disguise.
- Empty rows (`calendar_state`, venue `calendar` in shows.json): `ok` = a source returned listings, or the page read did show dates; `no` = blocked, waiting on a key, or a page with no dates on it; `none` = no calendar online (Vaughan's, Le Bon Temps). The app (`whyEmpty`) says "No Fest shows posted yet" only for `ok`; otherwise it says it can't read the calendar and links the venue.
- Daytime events: a start before `earliest_hour` (5 P.M., config.json) is dropped unless a posted end time is 9 P.M. or later. `overrides.csv` rows are exempt.
- "Tell us about a show" shows only when `report_url` in config.json is set (https or mailto). Never use the owner's personal email there; the site is public.
- Cancellations (either spelling, from Ticketmaster, JSON-LD or the title) remove the show even if another source still lists it, and that conflict goes to `review.csv`. If it's wrong, put the show back with an `add` row in `overrides.csv`.
- Ticket `status`: empty (on sale), `sold`, `soon` (with `on_sale`), `ended`, `check`. Ticketmaster's `offsale` alone never means sold out. Only `sold` gets the SOLD OUT label.
- Ticket links (`add_ticket_links`): `tickets` is a known seller's event page (`SELLER_RE`; add new sellers there and to `SELLERS` in index.html), `page` is the show's own page on the venue's site. A link counts only when the page is clearly that show's (name in the address plus the date, or the only seller link on its page). An AI-given link must be on the page it read. Prices come from the venue's page and may leave out fees.
- A date on an artist's homepage counts only if the year or weekday beside it matches (`confirms_year`): old Instagram posts once put a 2026 Motet show on the 2027 grid. Changing the AI rules rereads every watchlist page (`RULES`).
- App buttons (`buy(s)`): "Buy at <seller>", "Tickets on the venue's site", "Pay at the door", or "Find tickets" (web search) when there is no link. "Remind me" makes an .ics with an alert 15 minutes before the sale. No affiliate links (owner's open choice).
- Following (`FOLLOW`, localStorage `lng-follow`: name key → name, aliases, show ids already pointed out): `billed()` matches a followed name to how a show is billed. One-word names must stand alone ("Train" is not "Soul Train") and tributes don't count. There is no server, so fans hear about a new show when they next open the app; real push or email alerts would need one.

## Secrets and access

- GitHub secrets: `ANTHROPIC_API_KEY` (set), `TICKETMASTER_API_KEY` (pending Ticketmaster developer approval), `BANDSINTOWN_APP_ID` (not set). Never ask the owner to paste keys into chat.
- Once the Ticketmaster key exists, run `python3 collector/collect.py find-venue "<name>"` and fill `venue_id` for Tipitina's, Chickie Wah Wah, Howlin' Wolf, Snug Harbor (all TicketWeb), House of Blues, Joy, Saenger and Civic. Confirm TicketWeb venues really appear in the Discovery API (the docs disagree).
- From Claude's sandbox, the GitHub API refuses the Pages and secrets settings paths, so the owner changes those in the GitHub UI. Pushing to the repo and dispatching the workflow both work.

## Decisions to respect

- Don't disguise the collector (user agent, residential proxies) to get past sites that block it. Use official feeds, ask the venue, or add shows by hand. Republic and Toulouse Theatre block it at times.
- No copying of other sites' or posters' artwork or branding.
- Keep hosting free (GitHub Pages). Don't move the app to Squarespace or GoDaddy hosting, which would break the auto-updates.

## Open items (Dec 22, 2026)

1. DONE Dec 22: GoDaddy DNS (A @ → 185.199.108.153 / .109.153 / .110.153 / .111.153, CNAME www → tourdesteve.github.io) and custom domain saved in Pages settings. DNS check passed and Enforce HTTPS is on. The owner's Chrome (Claude in Chrome extension) is signed in to GoDaddy and GitHub, which is how these settings were changed.
2. Ticketmaster key, then the venue IDs (above).
3. From Feb 21, 2027: transfer the domain to Squarespace (a chat reminder is scheduled). Squarespace refused to register this name before, so the transfer may fail too.
4. Ideas in reserve: move tourdesteve.com off Squarespace onto free GitHub hosting, an in-app review screen, My Schedule, alerts, an official-lineup tie-in, affiliate links.

## Log

- 2026-12-23: 13 more venues from the 2026 guides and local calendars (31 in all): The Fillmore, Broadside, Jazz & Blues Market, Rabbit Hole, Dew Drop Inn, Gasa Gasa, NOLA Brewing, Carrollton Station, The Maison, Cafe Istanbul, Hi-Ho Lounge (was No Dice), Vaughan's, Music Box Village. New neighborhoods Central City, St. Claude and Bywater. Ticketmaster ids for The Fillmore, Saenger and Civic come from their Live Nation page addresses: confirm them once the key works. gasagasa.com and gasagasanola.com are stale, so Gasa Gasa is read from AXS. Not added because they had one or two early shows: JAMNOLA, Champions Square, Marigny Opera House.
- 2026-12-22: Shareable plans: a friend can open a plan link and add its shows, and a backup link restores saved shows and followed artists on another device. Owner confirmed the second Uber button works.
- 2026-12-22: Uber links now carry each venue's map position and open in the same tab (the first version failed on the owner's phone).
- 2026-12-22: When a venue blocks the collector (Republic) or its page suddenly reads as empty (Civic), its last known shows stay listed, marked "Not rechecked".
- 2026-12-22: Quick fixes from the UX review: smarter search, Back button, live On now with sections, Uber button and walking link in place of Directions.
- 2026-12-22: Night plan in My Shows (second half of step 4 of the UX review): whole-Fest overview, stop-by-stop nights, picks with backups, "got tickets", rough travel times.
- 2026-12-22: Pinned phone grid (first half of step 4 of the UX review). Owner also picked the night plan: whole-Fest overview (Plan 3) opening stop by stop (Plan 1).
- 2026-12-22: Follow an artist (step 3 of the UX review): Follow buttons on shows and in search, a list in My Shows, and a FOLLOWING notice when a followed artist gets a late show.
- 2026-12-22: Direct ticket links, prices, seller-named buttons and on-sale reminders (step 2 of the UX review). Page text sent to the AI had been losing its links; fixed.
- 2026-12-22: Saved shows survive listing changes (permanent ids, change and cancellation notes in My Shows). Ticketmaster "offsale" no longer shows as SOLD OUT; both spellings of canceled handled. Step 1 of the UX review: https://claude.ai/artifact/SCeSssp7BNX9wcM85RQYnj
- 2026-12-22: App icon changed to H4 (fleur-de-lis in the printed oval, midnight). Install splash background midnight. Icon options live on design canvas rows F, G, H.
- 2026-12-22: Removed the header badge row and the day/night switch (colors follow the device). Offline shows a notice only when offline, plus a one-time "saved for offline" toast. Add to Home Screen is a card offered on a 2nd visit or after the first saved show (phones only, snoozed 14 days on Not now; iOS gets Safari steps), with a footer link as the permanent way in.
- 2026-12-22: Tagline centered on a grid with a printed (non-button) IN PERSON oval; all decorative ovals outlined. Rounded search, SVG tab icons, sheet grab handle + swipe-down + focus trap, compact What's New, share preview image (og.png), swipe hint only on touch.
- 2026-12-22: New app icon (ticket stub, maskable set). Typography and spacing snapped to one scale. Results push retries after a rebase.
- 2026-12-22: Merch buttons go to each band's official store (read from band sites, verified stores for The Motet, MMW, Little Feat; Bandcamp fallback). New bands get merch automatically from their listings.
- 2026-12-22: Poster-accurate restyle plus dark mode (night print palette). New Tonight, My Shows and Whole Fest views, filters, What's New, share, calendar export, print, offline install. Design canvas rows D and E.

- 2026-12-22: latenightgrids.com connected (GoDaddy DNS + Pages custom domain + HTTPS). Domain bought (GoDaddy, 3 yr). Show-card redesign plus Calendar view live. Watchlist (35 artists, 3 promoters) plus headless rendering. "Time TBA" shows. AI key added. Hub doc and this file created.
- 2026-12-21: Repo created, Pages live, first real run. Grid lists every venue. TicketWeb venues moved to the Ticketmaster feed.
- 2026-11-27: Prototype app and collector (7 venues) built.
