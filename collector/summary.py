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
        notes = "; ".join(r.get("errors", []) + r.get("setup", []))[:160].replace("|", "/")
        print(f"| {r['venue']} | {r['state']} | {r['listings_read']} | {r['festival_shows']} | {notes} |")
except FileNotFoundError:
    print("No status file: the collector stopped before finishing. See the log above.")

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
