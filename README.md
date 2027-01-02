# Late Night Grids

Jazz Fest late-night club and theater shows, collected automatically from venue calendars, ticketing sites and artist tour pages.

- `index.html`: the app
- `collector/`: the script that finds the shows (setup guide in `collector/README.md`)
- `.github/workflows/collect.yml`: runs the collector every 4 hours and publishes the app

## One-time setup on GitHub

1. **Turn on publishing.** In the repo, open Settings → Pages and set Source to **GitHub Actions**.
2. **Add your keys.** In Settings → Secrets and variables → Actions → New repository secret, add any you have:
   - `ANTHROPIC_API_KEY`: from console.anthropic.com. This turns on the AI reader for venues without structured calendars.
   - `TICKETMASTER_API_KEY`: from developer.ticketmaster.com. This is for the Civic. It is also a second source for Tipitina's, Chickie Wah Wah, Howlin' Wolf, Snug Harbor, House of Blues, Joy and The Fillmore (read from Live Nation's public pages without it) and the Saenger (read from its own ticket seller).
   - `BANDSINTOWN_APP_ID`: from Bandsintown's artist platform. This adds artists' own tour listings.

   The collector runs without these keys. It just skips those sources, and the run page marks them "needs setup".
3. **Run it once.** Open Actions → Collect late-night shows → Run workflow. When it finishes, the app's link appears on the run page and under Settings → Pages.

## Usage counts (one-time setup on Cloudflare)

The app can keep anonymous totals: shows saved, ticket links tapped, posters made, and where people came from. They are off until you do this in the [Cloudflare dashboard](https://dash.cloudflare.com/):

1. **Make the database.** Open D1 SQL database, select Create Database, name it `late-night-grids-counts`.
2. **Connect it.** In Workers & Pages → late-night-grids → Settings → Bindings → Add → D1 database, use the variable name `DB` and pick that database.
3. **Choose a password.** In the same Settings page, under Variables and Secrets, add a secret named `STATS_PASSWORD`. Make it long, and don't reuse one.
4. **Publish again.** The next update to `main` turns it on.

Then open `https://latenightgrids.com/stats` (any user name, your password). That page also lists the links to use on Instagram and posters.

## Every week or so

Open the latest run under **Actions**. Its page shows two things:

- **Venue status:** which venues worked, and which ones found nothing or hit an error. A venue that suddenly finds nothing usually means its site changed.
- **Needs review:** shows read by AI, shows found only on an artist's page, and listings with no time.

To confirm, fix, add or hide a show, edit `collector/overrides.csv` right on GitHub (open the file, then the pencil icon). Your changes go live on the next run.

## Costs

GitHub Actions is free for public repositories, and the live site runs on Cloudflare Pages' free plan. The AI reader sends each calendar page to Claude only when the page has changed since the last run.
