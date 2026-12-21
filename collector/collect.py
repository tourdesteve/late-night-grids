#!/usr/bin/env python3
"""Late Night Grids collector.

Gathers Jazz Fest-season club shows from venue calendars, ticketing sites and
artist tour listings, merges duplicates, applies your hand corrections, and
writes shows.json for the app plus review.csv for anything that needs a look.

    python collect.py run                    # collect everything -> out/
    python collect.py run --fixtures fixtures   # offline test with saved pages
    python collect.py find-venue "Joy Theater"  # look up a Ticketmaster venue id
    python collect.py merch                  # pull products from Shopify merch stores

Standard library only (Python 3.9+).
"""
import argparse, csv, difflib, hashlib, html, json, os, re, sys, time, unicodedata
import urllib.parse, urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
CONF = HERE  # folder holding config.json, venues.json, artists.json, overrides.csv
UA = "LateNightGridsBot/0.1 (+contact: you@example.com)"  # put your real contact here
SOURCE_RANK = {"manual": 4, "venue": 3, "ticketing": 2, "artist": 1}


def load(name):
    with open(os.path.join(CONF, name), encoding="utf-8") as f:
        return json.load(f)


def key(cfg, name):
    v = cfg["api_keys"].get(name, "")
    return os.environ.get(v[4:], "") if v.startswith("env:") else v


# ---------------------------------------------------------------- fetching
class Fetcher:
    """Fetches URLs politely (1 request/sec per run, cached). With --fixtures,
    reads saved files listed in fixtures/index.json instead of the network."""

    def __init__(self, fixtures=None):
        self.fixtures, self.cache, self.last = fixtures, {}, 0.0
        self.map, self.ai_cache, self.ai_used = {}, {}, set()
        if fixtures:
            with open(os.path.join(fixtures, "index.json"), encoding="utf-8") as f:
                self.map = json.load(f)

    def get(self, url):
        if url in self.cache:
            return self.cache[url]
        if self.fixtures:
            base = url.split("?")[0] if url not in self.map else url
            name = self.map.get(url) or self.map.get(base)
            if not name:
                raise IOError("no fixture for " + url)
            with open(os.path.join(self.fixtures, name), encoding="utf-8") as f:
                body = f.read()
        else:
            wait = 1.0 - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                body = r.read().decode(r.headers.get_content_charset() or "utf-8", "replace")
            self.last = time.time()
        self.cache[url] = body
        return body

    def json(self, url):
        return json.loads(self.get(url))

    def post_json(self, url, payload, headers, fixture_key):
        if self.fixtures:
            name = self.map.get(fixture_key)
            if not name:
                raise IOError("no fixture for " + fixture_key)
            with open(os.path.join(self.fixtures, name), encoding="utf-8") as f:
                return json.load(f)
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                     headers={"content-type": "application/json", **headers})
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.loads(r.read())


class SetupNeeded(Exception):
    """A source that can't run until a key or id is filled in."""


# ---------------------------------------------------------------- readers
# Each reader returns raw listings: dict(artist, start (aware datetime or date),
# end, price, status, tickets, venue_hint, source, url)

LD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.I)
EVENT_TYPES = {"Event", "MusicEvent", "Festival", "TheaterEvent", "ComedyEvent"}


def parse_dt(s, tz):
    if not s:
        return None
    s = str(s).strip().replace("Z", "+00:00")
    try:
        if len(s) == 10:
            return date.fromisoformat(s)
        d = datetime.fromisoformat(s)
        return d.astimezone(tz) if d.tzinfo else d.replace(tzinfo=tz)
    except ValueError:
        return None


def walk_ld(node):
    if isinstance(node, list):
        for n in node:
            yield from walk_ld(n)
    elif isinstance(node, dict):
        t = node.get("@type")
        types = set(t) if isinstance(t, list) else {t}
        if types & EVENT_TYPES:
            yield node
        for k in ("@graph", "itemListElement", "item", "subEvent", "event", "events"):
            if k in node:
                yield from walk_ld(node[k])


def offer_info(offers):
    offers = offers if isinstance(offers, list) else [offers] if offers else []
    price, status, url = "", "", ""
    for o in offers:
        if not isinstance(o, dict):
            continue
        p = o.get("price") or o.get("lowPrice")
        if p not in (None, "") and not price:
            try:
                price = "Free" if float(p) == 0 else "$%g" % float(p)
            except (TypeError, ValueError):
                price = str(p)
        if "SoldOut" in str(o.get("availability", "")):
            status = "sold"
        url = url or o.get("url", "")
    return price, status, url


def read_jsonld(src, fx, tz):
    pages = [src["url"]]
    if src.get("follow"):
        body = fx.get(src["url"])
        links = {urllib.parse.urljoin(src["url"], html.unescape(h)) for h in HREF_RE.findall(body)}
        pages += sorted(l for l in links if src["follow"] in l)[:src.get("max_follow", 150)]
    out = []
    for p in pages:
        try:
            body = fx.get(p)
        except Exception as e:
            print("  ! skip", p, e, file=sys.stderr)
            continue
        for blob in LD_RE.findall(body):
            try:
                data = json.loads(html.unescape(blob.strip()))
            except ValueError:
                continue
            for ev in walk_ld(data):
                price, status, turl = offer_info(ev.get("offers"))
                if "EventCancelled" in str(ev.get("eventStatus", "")):
                    continue
                loc = ev.get("location") or {}
                loc = loc[0] if isinstance(loc, list) and loc else loc
                out.append(dict(artist=html.unescape(ev.get("name", "")).strip(),
                                start=parse_dt(ev.get("startDate"), tz), end=parse_dt(ev.get("endDate"), tz),
                                price=price, status=status, tickets=turl or ev.get("url", ""),
                                venue_hint=(loc.get("name", "") if isinstance(loc, dict) else ""),
                                source="ticketing" if "ticketweb" in p or "ticketmaster" in p else "venue", url=p))
    return out


def read_squarespace(src, fx, tz):
    data = fx.json(src["url"] + ("&" if "?" in src["url"] else "?") + "format=json")
    out = []
    for it in data.get("upcoming", []) + data.get("items", []):
        ms = it.get("startDate")
        if not ms:
            continue
        start = datetime.fromtimestamp(ms / 1000, tz)
        end = datetime.fromtimestamp(it["endDate"] / 1000, tz) if it.get("endDate") else None
        text = re.sub("<[^>]+>", " ", it.get("excerpt", "") + " " + it.get("body", ""))
        m = re.search(r"\$\s?(\d+)", text)
        out.append(dict(artist=html.unescape(it.get("title", "")).strip(), start=start, end=end,
                        price=("$" + m.group(1)) if m else ("Free" if re.search(r"\bfree\b", text, re.I) else ""),
                        status="sold" if re.search(r"sold\s*out", text, re.I) else "",
                        tickets=urllib.parse.urljoin(src["url"], it.get("fullUrl", "")),
                        venue_hint="", source="venue", url=src["url"]))
    return out


def read_ticketmaster(src, fx, tz, cfg):
    k = key(cfg, "ticketmaster")
    if not k:
        raise SetupNeeded("add TICKETMASTER_API_KEY")
    if src.get("venue_id", "SET_ME") == "SET_ME":
        raise SetupNeeded("fill in venue_id (python collect.py find-venue)")
    d0, d1 = window(cfg)
    q = urllib.parse.urlencode({"venueId": src["venue_id"], "apikey": k, "size": 200,
                                "startDateTime": f"{d0}T00:00:00Z", "endDateTime": f"{d1 + timedelta(days=1)}T12:00:00Z"})
    data = fx.json("https://app.ticketmaster.com/discovery/v2/events.json?" + q)
    out = []
    for ev in data.get("_embedded", {}).get("events", []):
        st = ev.get("dates", {}).get("start", {})
        if st.get("localTime"):
            start = datetime.fromisoformat(st["localDate"] + "T" + st["localTime"]).replace(tzinfo=tz)
        else:
            start = parse_dt(st.get("localDate"), tz)
        pr = (ev.get("priceRanges") or [{}])[0].get("min")
        code = ev.get("dates", {}).get("status", {}).get("code", "")
        if code in ("cancelled", "postponed"):
            continue
        out.append(dict(artist=ev.get("name", ""), start=start, end=None,
                        price=("$%g" % pr) if pr else "", status="sold" if code == "offsale" else "",
                        tickets=ev.get("url", ""), venue_hint="", source="ticketing", url="ticketmaster"))
    return out


def read_bandsintown(artist, fx, tz, cfg):
    k = key(cfg, "bandsintown")
    if not k:
        return []
    d0, d1 = window(cfg)
    url = ("https://rest.bandsintown.com/artists/" + urllib.parse.quote(artist["name"], safe="") +
           "/events?" + urllib.parse.urlencode({"app_id": k, "date": f"{d0},{d1 + timedelta(days=1)}"}))
    try:
        data = fx.json(url)
    except Exception as e:
        print("  ! bandsintown", artist["name"], e, file=sys.stderr)
        return []
    out = []
    for ev in data if isinstance(data, list) else []:
        v = ev.get("venue", {})
        if "new orleans" not in v.get("city", "").lower():
            continue
        offers = ev.get("offers") or [{}]
        out.append(dict(artist=artist["name"], start=parse_dt(ev.get("datetime"), tz), end=None, price="",
                        status="sold" if "sold" in str(offers[0].get("status", "")).lower() else "",
                        tickets=offers[0].get("url", "") or ev.get("url", ""),
                        venue_hint=v.get("name", ""), source="artist", url="bandsintown"))
    return out


TAG_BREAK = re.compile(r"<(br|/p|/div|/li|/h\d|/tr|/article|/section)\b[^>]*>", re.I)


def page_text(body, base):
    """Turns a calendar page into plain text, keeping link targets so the
    AI can return ticket links."""
    body = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", body)
    body = re.sub(r'(?is)<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                  lambda m: f" {m.group(2)} <{urllib.parse.urljoin(base, html.unescape(m.group(1)))}> ", body)
    body = re.sub(r'(?is)<img\b[^>]*alt=["\']([^"\']+)["\'][^>]*>', r" [image: \1] ", body)
    body = TAG_BREAK.sub("\n", body)
    text = html.unescape(re.sub(r"<[^>]+>", " ", body))
    lines = [" ".join(l.split()) for l in text.splitlines()]
    return "\n".join(l for l in lines if l)[:60000]


AI_PROMPT = """Below is the text of the live-music calendar page for {venue}, a venue in New Orleans. Today is {today}.

List every show on this page dated from {d0} through {d1}. Reply with only a JSON array, no other words. Each item:
{{"artist": "...", "date": "YYYY-MM-DD", "start": "HH:MM" or null, "end": "HH:MM" or null, "price": "$20" or "Free" or null, "sold_out": true/false, "ticket_url": "..." or null}}

Rules:
- "date" is the night the venue lists the show under. "start" is the show time, not doors, 24-hour; a set after midnight is written like "01:00" on the same night's date.
- If a listing has no year, use the next such date after today.
- Copy only what the page says. Never guess an artist, time or price; use null instead.
- Skip non-music events (trivia, brunch, private events, comedy). If there are no shows in range, reply [].

PAGE TEXT:
{text}"""


def read_ai(src, venue, fx, tz, cfg):
    """Reads a calendar that has no structured data (plain text, Wix pages,
    flyer captions) with Claude. Results are cached by page content, so an
    unchanged page costs nothing on the next run."""
    k = key(cfg, "anthropic")
    if not k:
        raise SetupNeeded("add ANTHROPIC_API_KEY for the AI reader")
    text = page_text(fx.get(src["url"]), src["url"])
    d0, d1 = window(cfg)
    h = hashlib.sha256(f"{venue['id']}|{d0}|{d1}|{text}".encode()).hexdigest()[:16]
    if h in fx.ai_cache:
        rows = fx.ai_cache[h]
    else:
        prompt = AI_PROMPT.format(venue=venue["name"], today=date.today().isoformat(), d0=d0, d1=d1, text=text)
        resp = fx.post_json("https://api.anthropic.com/v1/messages",
                            {"model": cfg.get("ai_model", "claude-haiku-5-5"), "max_tokens": 8000,
                             "messages": [{"role": "user", "content": prompt}]},
                            {"x-api-key": k, "anthropic-version": "2023-06-01"}, "ai:" + src["url"])
        reply = "".join(c.get("text", "") for c in resp.get("content", []))
        m = re.search(r"\[.*\]", reply, re.S)
        rows = json.loads(m.group(0)) if m else []
        fx.ai_cache[h] = rows
    fx.ai_used.add(h)
    out = []
    for r in rows:
        try:
            night = date.fromisoformat(r["date"])
        except (KeyError, TypeError, ValueError):
            continue
        start = end = None
        if r.get("start"):
            sh, sm = map(int, r["start"].split(":")[:2])
            start = datetime.combine(night, datetime.min.time(), tz).replace(hour=sh, minute=sm)
            if sh < cfg["late_night_cutoff_hour"]:
                start += timedelta(days=1)
            if r.get("end"):
                eh, em = map(int, r["end"].split(":")[:2])
                end = start.replace(hour=eh, minute=em)
                if end <= start:
                    end += timedelta(days=1)
        url = r.get("ticket_url") or ""
        out.append(dict(artist=str(r.get("artist") or ""), start=start or night, end=end,
                        price=r.get("price") or "", status="sold" if r.get("sold_out") else "",
                        tickets=url if url.startswith("http") else "", venue_hint="",
                        source="venue", url=src["url"], ai=True))
    return out


# ---------------------------------------------------------------- normalizing
def window(cfg):
    ds = [date.fromisoformat(d["date"]) for d in cfg["days"]]
    return min(ds), max(ds)


def norm(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(the|presents?|live|w/|with|feat\.?|featuring|and|&|\+)\b", " ", s)
    s = re.sub(r"\(.*?\)|[^a-z0-9 ]", " ", s)
    return " ".join(s.split())


def clean_title(t):
    t = re.sub(r"\s+", " ", t).strip(" -|")
    t = re.sub(r"(?i)\s*[-|:]\s*(tickets?|new orleans|nola|at tipitina'?s|live at .*)$", "", t)
    return t


def match_venue(hint, venues):
    h = norm(hint)
    if not h:
        return None
    for v in venues:
        for name in [v["name"]] + v.get("aliases", []):
            n = norm(name)
            if n and (n == h or n in h or h in n):
                return v["id"]
    return None


def place(item, cfg, tz):
    """Assigns a festival night and minutes-after-midnight-of-that-night.
    A 1:30am Saturday start belongs to Friday night (start 25:30)."""
    st = item["start"]
    if not isinstance(st, datetime):  # missing, or a date with no time (handled in build)
        return None
    st = st.astimezone(tz)
    night = st.date() - timedelta(days=1) if st.hour < cfg["late_night_cutoff_hour"] else st.date()
    base = datetime.combine(night, datetime.min.time(), tz)
    smin = int((st - base).total_seconds() // 60)
    en = item.get("end")
    if isinstance(en, datetime) and en > st:
        emin = int((en.astimezone(tz) - base).total_seconds() // 60)
    else:
        emin = smin + cfg["default_set_minutes"]
        item["est_end"] = True
    return night, smin, min(emin, 30 * 60)


def read_source(src, v, fx, tz, cfg):
    t = src["type"]
    if t == "jsonld":
        return read_jsonld(src, fx, tz)
    if t == "squarespace":
        return read_squarespace(src, fx, tz)
    if t == "ticketmaster":
        return read_ticketmaster(src, fx, tz, cfg)
    if t == "ai":
        return read_ai(src, v, fx, tz, cfg)
    print(f"  ! unknown source type {t}", file=sys.stderr)
    return []


def collect(cfg, venues, artists, fx, health):
    tz = ZoneInfo(cfg["timezone"])
    raw = []
    for v in venues:
        hv = health.setdefault(v["id"], {"venue": v["name"], "listings": 0, "errors": []})
        for src in v.get("sources", []):
            print(f"- {v['name']}: {src['type']}", file=sys.stderr)
            try:
                got = read_source(src, v, fx, tz, cfg)
            except SetupNeeded as e:
                print(f"  - needs setup: {e}", file=sys.stderr)
                hv.setdefault("setup", []).append(f"{src['type']}: {e}")
                got = []
            except Exception as e:
                print(f"  ! {v['name']} {src['type']} failed: {e}", file=sys.stderr)
                hv["errors"].append(f"{src['type']}: {e}")
                got = []
            if not got and src.get("fallback") == "ai":
                print("  nothing structured found; trying the AI reader", file=sys.stderr)
                try:
                    got = read_ai(src, v, fx, tz, cfg)
                except SetupNeeded as e:
                    hv.setdefault("setup", []).append(f"ai: {e}")
                    got = []
                except Exception as e:
                    hv["errors"].append(f"ai: {e}")
                    got = []
            hv["listings"] += len(got)
            for g in got:
                # A venue page can list shows at other rooms; trust its venue tag when present.
                g["venue"] = match_venue(g["venue_hint"], venues) or v["id"] if g["venue_hint"] else v["id"]
            raw += got
            print(f"  {len(got)} listings", file=sys.stderr)
    for a in artists:
        got = read_bandsintown(a, fx, tz, cfg)
        for g in got:
            g["venue"] = match_venue(g["venue_hint"], venues)
            if not g["venue"]:
                g["reasons"] = [f"unknown venue '{g['venue_hint']}'"]
        raw += got
    return raw


def build(raw, cfg, venues, fx_now=None):
    tz = ZoneInfo(cfg["timezone"])
    days = {d["date"]: d["id"] for d in cfg["days"]}
    skip = [w.lower() for w in cfg.get("skip_words", [])]
    shows, review = [], []
    for it in raw:
        it.setdefault("reasons", [])
        it["artist"] = clean_title(it["artist"])
        if not it["artist"] or any(w in it["artist"].lower() for w in skip):
            continue
        st = it["start"]
        if isinstance(st, date) and not isinstance(st, datetime):
            if st.isoformat() in days:
                it["reasons"].append("no start time posted")
                review.append(it)
            continue
        p = place(it, cfg, tz)
        if not p:
            continue
        night, smin, emin = p
        if night.isoformat() not in days:
            continue
        if not it.get("venue"):
            review.append(it)
            continue
        it.update(night=night.isoformat(), day=days[night.isoformat()], s=smin, e=emin)
        shows.append(it)

    # merge duplicates: same venue + night, similar name, starts within 3h
    merged = []
    for it in sorted(shows, key=lambda x: -SOURCE_RANK[x["source"]]):
        hit = None
        for m in merged:
            if m["venue"] == it["venue"] and m["night"] == it["night"] and abs(m["s"] - it["s"]) <= 180:
                a, b = norm(m["artist"]), norm(it["artist"])
                if a == b or a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() > 0.75:
                    hit = m
                    break
        if hit:
            hit["sources"].append(it["source"])
            hit["ai"] = hit.get("ai") and it.get("ai")
            if hit["s"] != it["s"] and not any(r.startswith("times disagree") for r in hit["reasons"]):
                hit["reasons"].append(f"times disagree ({it['source']} says {fmt(it['s'])})")
            for f in ("price", "tickets", "status"):
                if not hit.get(f) and it.get(f):
                    hit[f] = it[f]
            if it["source"] == "ticketing" and it.get("tickets"):
                hit["tickets"] = it["tickets"]
            if hit.get("est_end") and not it.get("est_end"):
                hit["e"], hit["est_end"] = it["e"], False
        else:
            it["sources"] = [it["source"]]
            merged.append(it)
    for m in merged:
        if m["sources"] == ["artist"]:
            m["reasons"].append("only on artist's tour page; venue hasn't posted it")
        if m.get("ai"):
            m["reasons"].append("read by AI from the venue's page; check the details")
    return merged, review


def fmt(m):
    h, mm = divmod(m, 60)
    h %= 24
    return f"{h % 12 or 12}:{mm:02d}{'a' if h < 12 else 'p'}"


def hm(t):
    h, m = map(int, t.split(":"))
    return h * 60 + m


def apply_overrides(shows, cfg, path):
    """overrides.csv wins over anything collected. add = a show not online,
    fix = correct fields on a collected show, hide = drop a collected show."""
    if not os.path.exists(path):
        return shows
    days = {d["date"]: d["id"] for d in cfg["days"]}
    cut = cfg["late_night_cutoff_hour"] * 60

    def nm(t):  # "02:00" on a night -> 26:00 as minutes
        m = hm(t)
        return m + 1440 if m < cut else m

    def end_of(t, s):
        e = nm(t)
        return e + 1440 if e <= s else e

    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r = {k: (v or "").strip() for k, v in r.items()}
        target = [s for s in shows if s["night"] == r["night"] and s["venue"] == r["venue"]
                  and norm(s["artist"]) == norm(r["artist"])]
        if r["action"] in ("hide", "fix", "ok") and not target:
            print(f"  ! overrides.csv: no collected show matches {r['action']} {r['night']} {r['venue']} {r['artist']}",
                  file=sys.stderr)
        if r["action"] == "hide":
            shows = [s for s in shows if s not in target]
        elif r["action"] == "ok":  # checked it; clear the review flag
            for s in target:
                s["reasons"] = []
        elif r["action"] == "fix":
            for s in target:
                for fld in ("price", "status", "tickets"):
                    if r[fld]:
                        s[fld] = r[fld]
                if r["start"]:
                    s["s"] = nm(r["start"])
                if r["end"]:
                    s["e"], s["est_end"] = end_of(r["end"], s["s"]), False
                s["sources"].append("manual")
                s["reasons"] = []
        elif r["action"] == "add" and r["night"] in days:
            s0 = nm(r["start"])
            e0 = end_of(r["end"], s0) if r["end"] else s0 + cfg["default_set_minutes"]
            shows.append(dict(artist=r["artist"], venue=r["venue"], night=r["night"], day=days[r["night"]],
                              s=s0, e=e0, est_end=not r["end"], price=r["price"], status=r["status"], tickets=r["tickets"],
                              sources=["manual"], reasons=[]))
    return shows


def write_out(shows, review, cfg, venues, artists, outdir, sample=False):
    os.makedirs(outdir, exist_ok=True)
    amap = {norm(a["name"]): a for a in artists}
    shows.sort(key=lambda s: (s["night"], s["venue"], s["s"]))
    doc = {
        "generated": datetime.now(ZoneInfo(cfg["timezone"])).isoformat(timespec="minutes"),
        "sample": sample,
        "days": cfg["days"],
        "venues": [{k: v[k] for k in ("id", "name", "area", "site")} | {"merch": v.get("merch", "")} for v in venues],
        "shows": [{
            "id": f"{s['day']}-{s['venue']}-{i}", "day": s["day"], "venue": s["venue"], "artist": s["artist"],
            "start": s["s"], "end": s["e"], "end_estimated": bool(s.get("est_end")), "price": s.get("price", ""), "status": s.get("status", ""),
            "tickets": s.get("tickets", ""), "sources": sorted(set(s["sources"]), key=lambda x: -SOURCE_RANK[x]),
            "review": s["reasons"],
            "merch": {k: amap.get(norm(s["artist"]), {}).get(k, "") for k in ("merch", "bandcamp")},
        } for i, s in enumerate(shows)],
    }
    with open(os.path.join(outdir, "shows.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False)
    with open(os.path.join(outdir, "review.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["night", "venue", "artist", "start", "sources", "why", "link"])
        for s in shows:
            if s["reasons"]:
                w.writerow([s["night"], s["venue"], s["artist"], fmt(s["s"]), "+".join(s["sources"]),
                            "; ".join(s["reasons"]), s.get("tickets", "")])
        for r in review:
            st = r.get("start")
            w.writerow([st.isoformat()[:10] if st else "", r.get("venue") or r.get("venue_hint", ""), r["artist"], "",
                        r["source"], "; ".join(r.get("reasons", [])), r.get("tickets", "")])
    flagged = sum(1 for s in shows if s["reasons"]) + len(review)
    print(f"\n{len(shows)} shows written to {outdir}/shows.json; {flagged} items in review.csv", file=sys.stderr)


# ---------------------------------------------------------------- commands
def cmd_run(a):
    cfg, venues, artists = load("config.json"), load("venues.json")["venues"], load("artists.json")["artists"]
    fx = Fetcher(a.fixtures)
    cache_path = os.path.join(a.out, "ai_cache.json")
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            fx.ai_cache = json.load(f)
    health = {}
    raw = collect(cfg, venues, artists, fx, health)
    shows, review = build(raw, cfg, venues)
    shows = apply_overrides(shows, cfg, os.path.join(CONF, "overrides.csv"))
    os.makedirs(a.out, exist_ok=True)
    write_out(shows, review, cfg, venues, artists, a.out, sample=bool(a.fixtures))
    with open(cache_path, "w", encoding="utf-8") as f:  # keep only pages seen this run
        json.dump({h: r for h, r in fx.ai_cache.items() if h in fx.ai_used}, f, indent=1)
    report_health(health, shows, venues, a.out)


def report_health(health, shows, venues, outdir):
    """Per-venue summary, so a venue that quietly stops working gets noticed."""
    rows = []
    for v in venues:
        h = health.get(v["id"], {"venue": v["name"], "listings": 0, "errors": []})
        n = sum(1 for s in shows if s["venue"] == v["id"])
        if not v.get("sources"):
            state = "manual only"
        elif h["listings"]:
            state = "ok" if not h["errors"] else "partly ok"
        elif h["errors"]:
            state = "error"
        elif h.get("setup"):
            state = "needs setup"
        else:
            state = "nothing found"
        rows.append({"venue": v["name"], "state": state, "listings_read": h["listings"],
                     "festival_shows": n, "errors": h["errors"], "setup": h.get("setup", [])})
    with open(os.path.join(outdir, "health.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1)
    print("\nVenue              State          Read  Fest shows", file=sys.stderr)
    for r in rows:
        print(f"{r['venue'][:18]:<18} {r['state']:<14} {r['listings_read']:>4}  {r['festival_shows']:>10}", file=sys.stderr)


def cmd_find_venue(a):
    cfg = load("config.json")
    k = key(cfg, "ticketmaster")
    if not k:
        sys.exit("Set TICKETMASTER_API_KEY first (free key at developer.ticketmaster.com).")
    q = urllib.parse.urlencode({"keyword": a.name, "stateCode": "LA", "apikey": k})
    data = Fetcher().json("https://app.ticketmaster.com/discovery/v2/venues.json?" + q)
    for v in data.get("_embedded", {}).get("venues", []):
        print(v["id"], "|", v["name"], "|", v.get("city", {}).get("name", ""))


def cmd_merch(a):
    """For artists/venues whose merch link is a Shopify store, saves up to 4
    products (title, price, link) to out/merch.json for the app to show."""
    fx = Fetcher(a.fixtures)
    items = load("artists.json")["artists"] + load("venues.json")["venues"]
    res = {}
    for it in items:
        url = it.get("merch", "")
        if not url:
            continue
        root = "{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(url))
        try:
            prods = fx.json(root + "/products.json?limit=4").get("products", [])
        except Exception:
            continue  # not Shopify, or blocked; the plain link still works
        res[it["name"]] = [{"title": p["title"], "price": (p.get("variants") or [{}])[0].get("price", ""),
                            "url": f"{root}/products/{p['handle']}"} for p in prods[:4]]
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "merch.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, ensure_ascii=False)
    print(f"merch for {len(res)} stores -> {a.out}/merch.json", file=sys.stderr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("--fixtures"); r.add_argument("--out", default=os.path.join(HERE, "out"))
    r.set_defaults(fn=cmd_run)
    f = sub.add_parser("find-venue"); f.add_argument("name"); f.set_defaults(fn=cmd_find_venue)
    m = sub.add_parser("merch"); m.add_argument("--fixtures"); m.add_argument("--out", default=os.path.join(HERE, "out"))
    m.set_defaults(fn=cmd_merch)
    ap.add_argument("--config-dir", default=HERE, help="folder with config.json, venues.json, artists.json, overrides.csv")
    args = ap.parse_args()
    CONF = args.config_dir
    args.fn(args)
