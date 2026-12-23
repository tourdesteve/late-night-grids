"""Prints the venue status and review list as Markdown, for the GitHub run page.
    python collector/summary.py collector/out"""
import csv, json, os, sys

out = sys.argv[1] if len(sys.argv) > 1 else "out"
print("## Venue status\n")
try:
    with open(os.path.join(out, "health.json"), encoding="utf-8") as f:
        rows = json.load(f)
    print("| Venue | Status | Listings read | Festival shows | Notes |\n|---|---|---:|---:|---|")
    for r in rows:
        kept = [f"{r['kept']} last known shows kept"] if r.get("kept") else []
        notes = "; ".join(kept + r.get("errors", []) + r.get("setup", []))[:160].replace("|", "/")
        print(f"| {r['venue']} | {r['state']} | {r['listings_read']} | {r['festival_shows']} | {notes} |")
except FileNotFoundError:
    print("No status file: the collector stopped before finishing. See the log above.")

print("\n## Watchlist (artists and promoters)\n")
try:
    with open(os.path.join(out, "watch.json"), encoding="utf-8") as f:
        w = json.load(f)
    found = [x for x in w if x["listings"]]
    broken = [x for x in w if x["status"] == "error"]
    print(f"{len(w)} checked: {len(found)} with festival-week shows, "
          f"{sum(1 for x in w if x['status'] == 'no festival-week dates')} with other New Orleans dates, "
          f"{len(broken)} couldn't be read.\n")
    if found:
        print("| Found shows | Listings |\n|---|---:|")
        for x in found:
            print(f"| {x['name']} | {x['listings']} |")
    arts = [x for x in w if x["kind"] == "artist"]
    print(f"\nMerch: official store found for {sum(1 for x in arts if x.get('merch'))} of {len(arts)} artists, "
          f"Bandcamp for {sum(1 for x in arts if x.get('bandcamp'))}. "
          "Artists without one fall back to their Bandcamp or a search.")
    if broken:
        print("\nCouldn't read these (fix or remove their site in `collector/artists.json`):\n")
        for x in broken:
            print(f"- {x['name']}: {x['error'][:120]}")
except FileNotFoundError:
    print("No watchlist results this run.")

try:
    with open(os.path.join(out, "merch_found.json"), encoding="utf-8") as f:
        nm = json.load(f)
    hit = [v for v in nm.values() if v.get("merch") or v.get("bandcamp")]
    print(f"\nNew bands (not on the watchlist): merch found for {len(hit)} of {len(nm)} from their listings' links.")
    for v in hit:
        print(f"- {v['name']}: {v.get('merch') or v.get('bandcamp')}")
except FileNotFoundError:
    pass

print("\n## Needs review\n")
try:
    with open(os.path.join(out, "review.csv"), newline="", encoding="utf-8") as f:
        items = list(csv.DictReader(f))
    if not items:
        print("Nothing to review.")
    else:
        print("| Night | Venue | Artist | Start | Why |\n|---|---|---|---|---|")
        for r in items:
            print(f"| {r['night']} | {r['venue']} | {r['artist'].replace('|', '/')} | {r['start']} | {r['why']} |")
        print("\nFix or confirm these in `collector/overrides.csv`.")
except FileNotFoundError:
    print("No review file.")
