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
UA = "LateNightGridsBot/0.1 (+https://latenightgrids.com)"
SOURCE_RANK = {"manual": 4, "venue": 3, "ticketing": 2, "artist": 1, "promoter": 1}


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
        self.dated = set()  # pages the AI read that do show dates, so an empty answer means nothing is posted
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

    def render(self, url, calendar=False):
        """Opens a page in a headless browser and returns the HTML after its
        scripts have run, for tour widgets and calendars that load with
        JavaScript. With calendar=True it also reads embedded calendars (frames)
        and gives a slow one up to 12 more seconds to show some dates. Needs: pip install playwright; python -m playwright install chromium"""
        if self.fixtures:
            return self.get(url)
        ck = "render:" + url
        if ck in self.cache:
            return self.cache[ck]
        if getattr(self, "_browser", None) is None:
            try:
                from playwright.sync_api import sync_playwright
            except ImportError:
                raise SetupNeeded("install the headless browser: pip install playwright; python -m playwright install chromium")
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch()
            self._ctx = self._browser.new_context(extra_http_headers={"From": UA})
        wait = 1.0 - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        page = self._ctx.new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            if resp is not None and resp.status >= 400:
                raise IOError(f"HTTP Error {resp.status}")
            page.wait_for_timeout(4000)  # let tour widgets finish loading
            body = page.content()
            for _ in range(6 if calendar else 0):
                body = "\n".join([page.content()] + [frame_html(f) for f in page.frames[1:]])
                if DATED.search(page_text(body, url)):
                    break
                page.wait_for_timeout(2000)
        finally:
            page.close()
            self.last = time.time()
        self.cache[ck] = body
        return body

    def cached(self, url):
        """A page already read this run (plain or rendered), or None."""
        return self.cache.get(url) or self.cache.get("render:" + url)

    def close(self):
        if getattr(self, "_browser", None) is not None:
            self._browser.close()
            self._pw.stop()
            self._browser = None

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


def frame_html(frame):
    """An embedded frame's HTML, or nothing if it went away while loading."""
    try:
        return frame.content()
    except Exception:
        return ""


class SetupNeeded(Exception):
    """A source that can't run until a key or id is filled in."""


class PartRead(Exception):
    """A calendar that only showed its first dates. `got` holds what it did show."""

    def __init__(self, got, why):
        super().__init__(why)
        self.got = got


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


# Ticket status: "" on sale, "sold", "soon" (not on sale yet), "ended", "check"
# (not selling, reason unknown). Only "sold" may be labeled sold out.
STATUS_RANK = {"": 0, "check": 1, "ended": 2, "soon": 3, "sold": 4}
CALLED_OFF = {"cancelled": "cancelled", "canceled": "cancelled", "postponed": "postponed"}
# "CANCELED: X", "X (Cancelled)" or a shouted "CANCELED X", but not a band whose name has the word
OFF_TITLE = re.compile(r"^\W*((?i:cancell?ed|postponed))\s*[^\w\s'’&]\W*|^\W*(CANCELL?ED|POSTPONED)\s+(?=.*[a-z])"
                       r"|\s*[^\w\s'’&]\s*((?i:cancell?ed|postponed))\W*$|(?<=[a-z])\s+(CANCELL?ED|POSTPONED)\W*$")


def ticketmaster_status(ev, now):
    """(status, on-sale time) for a Ticketmaster event. "offsale" alone never
    means sold out: it also covers shows that aren't on sale yet or have closed."""
    pub = ev.get("sales", {}).get("public", {})
    opens, closes = parse_dt(pub.get("startDateTime"), now.tzinfo), parse_dt(pub.get("endDateTime"), now.tzinfo)
    if isinstance(opens, datetime) and opens > now and not pub.get("startTBD"):
        return "soon", opens.isoformat()
    if ev.get("dates", {}).get("status", {}).get("code", "") != "offsale":
        return "", ""
    if pub.get("startTBD"):
        return "soon", ""
    if isinstance(closes, datetime) and closes <= now:
        return "ended", ""
    return "check", ""


# Ticket sellers' event pages. Only these count as a direct ticket link.
SELLER_RE = re.compile(r"""^https?://(?:[\w-]+\.)*(?:
    (?:ticketmaster|livenation)\.com/(?:[^?#]*/)?event/\w+ | ticketweb\.com/event/[^/?#]+ | tixr\.com/(?:groups/[^/]+/)?e(?:vents)?/[^/?#]+ |
    etix\.com/ticket/[^?#]+ | axs\.com/(?:[\w-]+/)?events/\d+ | eventbrite\.com/e/[^/?#]+ | dice\.fm/(?:event|partner)/[^?#]+ |
    seetickets\.us/(?:event/)?[^/?#]+/ | showclix\.com/event/[^/?#]+ | showpass\.com/[^/?#]+ | prekindle\.com/event/[^/?#]+ |
    freshtix\.com/events/[^/?#]+ | bigtickets\.com/e(?:vents)?/[^?#]+ | simpletix\.com/e/[^/?#]+ | holdmyticket\.com/event/\d+ |
    atgtickets\.com/events/[^?#]+ | universe\.com/events/[^/?#]+ | ticketleap\.com/[^/?#]+ | tickettailor\.com/events/[^?#]+ | eventim\.us/event/[^?#]+ )""", re.I | re.X)
ANY_URL = re.compile(r"https?:(?:\\?/){2}[^\s\"'<>]+", re.I)


def is_seller(u):
    return bool(SELLER_RE.match(u or ""))


def seller_links(body):
    """Every ticket-seller event link in a page's HTML, wherever it sits, in page order."""
    out = {}
    for u in ANY_URL.findall(html.unescape(body)):
        u = u.replace("\\/", "/").rstrip("\\.,;)")
        if is_seller(u):
            out.setdefault(u.split("#")[0].split("?")[0].rstrip("/").lower(), u)
    return list(out.values())


def names_show(u, artist):
    """Does the link's address name this artist? .../events/voodoo-dead-217449 -> Voodoo Dead"""
    slug = set(aname(urllib.parse.unquote(urllib.parse.urlparse(u).path)).split())
    words = aname(re.split(r"(?i)\s+(?:w/|with|feat\.?|featuring|perform(?:s|ing)?|presents?)\s|[:(]", artist)[0]).split()
    return bool(words) and all(w in slug for w in words)


def mentions_date(text, night):
    mon = night.strftime("%B")
    return bool(re.search(rf"\b{mon[:3]}(?:{mon[3:]})?\.?\s+0?{night.day}\b(?!:)|\b0?{night.month}/0?{night.day}\b|{night.isoformat()}", text, re.I))


PRICE_WORDS = re.compile(r"\b(ga|general admission|adv(?:ance)?|tickets?|price|admission|cover|(?:at the )?door|day of(?: show)?)\b", re.I)
NOT_TICKET = re.compile(r"\b(vip|table|bottle|parking|meet|fee|minimum|gift|merch|dinner|save|off|"
                        r"(?:from|of) (?:every|each)|goes? to|proceeds|donat\w+|benefit\w*|charit\w+)\b", re.I)


def page_price(text):
    """The lowest ticket price a show's own page states: "$52.50", or "$20 at the door"."""
    found = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        for m in re.finditer(r"\$\s?(\d{1,3}(?:\.\d\d)?)(?![\d,])", line):
            near = " ".join(lines[max(0, i - 1):i + 1])[-120 - len(line):]
            if float(m.group(1)) >= 5 and PRICE_WORDS.search(near) and not NOT_TICKET.search(near):
                found.append((float(m.group(1)), bool(re.search(r"\bdoor\b", line, re.I))))
    if not found:
        return ""
    low, door = min(found)
    return money(low) + (" at the door" if door and all(d for _, d in found) else "")


def money(v):
    v = float(v)
    return "$%d" % v if v == int(v) else "$%.2f" % v


def add_ticket_links(items, src, fx, tz, cfg):
    """Fills in the seller's link, the show's own page and its price for festival
    shows, from the venue's pages. Links the venue doesn't clearly tie to the
    show (by address, or by being the only one on its page) are left out."""
    nights = {d["date"] for d in cfg["days"]}
    for it in items:
        st = it.get("start")
        if not st or it["source"] != "venue":
            continue
        night = st.astimezone(tz).date() if isinstance(st, datetime) else st
        if isinstance(st, datetime) and st.astimezone(tz).hour < cfg["late_night_cutoff_hour"]:
            night -= timedelta(days=1)
        if night.isoformat() not in nights:
            continue
        try:
            own = it["url"] if it["url"].rstrip("/") != src.get("url", "").rstrip("/") else ""
            body = fx.cached(it["url"])
            if body is None:
                continue
            if not own:  # a calendar page: find this show's page, then its seller link
                pages = find_links(body, src["url"], lambda u, t: names_show(u, it["artist"]), 6)
                dated = []
                for u in pages:
                    try:
                        b = fx.get(u)
                    except Exception as e:
                        print(f"  ! show page {u}: {e}", file=sys.stderr)
                        continue
                    if mentions_date(page_text(b, u), night):
                        dated.append((u, b))
                if len(dated) == 1:
                    own, own_body = dated[0]
                else:
                    links = [u for u in seller_links(body) if names_show(u, it["artist"])]
                    if len(links) == 1 and not is_seller(it.get("tickets")):
                        it["tickets"] = links[0]
                    continue
            else:
                own_body = body
            it["page"] = own
            links = seller_links(own_body)
            named = [u for u in links if names_show(u, it["artist"])]
            pick = links if len(links) == 1 else named if len(named) == 1 else []
            if pick and not is_seller(it.get("tickets")):
                it["tickets"] = pick[0]
            it["price"] = it.get("price") or page_price(page_text(own_body, own))
        except Exception as e:  # never lose a show over its ticket link
            print(f"  ! ticket link for {it.get('artist')}: {e}", file=sys.stderr)


def offer_info(offers):
    offers = offers if isinstance(offers, list) else [offers] if offers else []
    price, url, avail, starts = "", "", [], []
    for o in offers:
        if not isinstance(o, dict):
            continue
        p = o.get("price") or o.get("lowPrice")
        if p not in (None, "") and not price:
            try:
                price = "Free" if float(p) == 0 else money(p)
            except (TypeError, ValueError):
                price = str(p)
        opens = str(o.get("validFrom") or "")
        if len(opens) > 10 and parse_dt(opens, ZoneInfo("America/Chicago")):
            starts.append(parse_dt(opens, ZoneInfo("America/Chicago")))
        else:
            starts.append(None)
        avail.append("SoldOut" in str(o.get("availability", "")))
        url = url or o.get("url", "")
    # one sold-out tier (VIP, early bird) doesn't make the show sold out
    if avail and all(avail):
        return price, "sold", url, ""
    if starts and all(starts) and min(starts) > datetime.now(starts[0].tzinfo):  # nothing on sale yet
        return price, "soon", url, min(starts).isoformat()
    return price, "", url, ""


def performer_links(ev):
    """[(performer name, url)] from an event's performer data: its own site and sameAs links."""
    perf = ev.get("performer") or []
    out = []
    for p in perf if isinstance(perf, list) else [perf]:
        if not isinstance(p, dict):
            continue
        urls = [p.get("url")] + (p.get("sameAs") if isinstance(p.get("sameAs"), list) else [p.get("sameAs")])
        out += [(str(p.get("name") or ""), u) for u in urls if isinstance(u, str) and u.startswith("http")]
    return out


def read_jsonld(src, fx, tz):
    pages = [src["url"]]
    if src.get("follow"):
        body = fx.get(src["url"])
        links = {urllib.parse.urljoin(src["url"], html.unescape(h)) for h in HREF_RE.findall(body)}
        pages += sorted(l for l in links if src["follow"] in l and not (src.get("skip") and src["skip"] in l))[:src.get("max_follow", 150)]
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
                price, status, turl, on_sale = offer_info(ev.get("offers"))
                own = [u for u in (turl, ev.get("url", "")) if isinstance(u, str) and u.startswith("http")]
                direct = next((u for u in own if is_seller(u)), "")
                begins = parse_dt(ev.get("startDate"), tz)
                if status == "soon" and isinstance(begins, datetime) and parse_dt(on_sale, tz) >= begins:
                    status, on_sale = "", ""  # some sites put the show time where the on-sale time goes
                state = str(ev.get("eventStatus", ""))
                off = "cancelled" if "EventCancelled" in state else "postponed" if "EventPostponed" in state else ""
                loc = ev.get("location") or {}
                loc = loc[0] if isinstance(loc, list) and loc else loc
                out.append(dict(artist=html.unescape(ev.get("name", "")).strip(), links=performer_links(ev),
                                start=parse_dt(ev.get("startDate"), tz), end=parse_dt(ev.get("endDate"), tz),
                                price=price, status=status, on_sale=on_sale, off=off, tickets=direct, page="" if direct else next(iter(own), ""),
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
        full = urllib.parse.urljoin(src["url"], it.get("fullUrl", ""))
        links = seller_links(it.get("body", "") + " " + it.get("excerpt", "") + " " + str(it.get("sourceUrl") or ""))
        door = " at the door" if m and re.search(r"\bdoor\b", text[m.end():m.end() + 25], re.I) else ""
        out.append(dict(artist=html.unescape(it.get("title", "")).strip(), start=start, end=end,
                        price=("$" + m.group(1) + door) if m else ("Free" if re.search(r"\bfree\b", text, re.I) else ""),
                        status="sold" if re.search(r"sold\s*out", text, re.I) else "",
                        tickets=links[0] if len(links) == 1 else "", page=full,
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
        pr = (ev.get("priceRanges") or [{}])[0]
        lo, hi = pr.get("min"), pr.get("max")
        code = ev.get("dates", {}).get("status", {}).get("code", "")
        status, on_sale = ticketmaster_status(ev, datetime.now(tz))
        links = [(at.get("name", ""), h.get("url", "")) for at in ev.get("_embedded", {}).get("attractions", [])
                 for h in (at.get("externalLinks", {}).get("homepage") or []) if h.get("url", "").startswith("http")]
        out.append(dict(artist=ev.get("name", ""), start=start, end=None, links=links,
                        price=(("From " if hi and hi > lo else "") + money(lo)) if lo else "", status=status, on_sale=on_sale, off=CALLED_OFF.get(code, ""),
                        tickets=ev.get("url", ""), venue_hint="", source="ticketing", url="ticketmaster"))
    return out


NEXT_DATA = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')
LN_PAGE = 48  # a venue page shows at most this many events, soonest first
DAY_PASS = re.compile(r"(?i)\b(?:\d|two|three|four)[- ]day\b|not a concert ticket")


def tidy_title(t):
    """Shortens a ticket seller's long billing to the act: "X (Late Show Friday)" -> "X"."""
    t = re.sub(r"\s*\([^)]*\blate (?:show|night)\b[^)]*\)", "", " ".join(t.split()), flags=re.I)
    t = re.sub(r"^(?:the )?grammy[- ]winning\s+", "", t.replace("*", ""), flags=re.I)
    t = re.split(r"(?i)\s+with (?:special )?(?:support|guests?)\b|\s+[-\u2013]\s+featuring\b", t)[0]
    if len(t) > 60:
        t = re.split(r"(?i)\s*\(?\bfeat(?:uring|\.)?\s", t)[0]
    while len(t) > 60 and re.search(r"\s[-\u2013]\s", t):
        t = re.split(r"\s[-\u2013]\s(?!.*\s[-\u2013]\s)", t)[0]
    if re.fullmatch(r'["\u201c][^"\u201c\u201d]*["\u201d]', t):
        t = t[1:-1]
    return t.strip()


def read_livenation(src, fx, tz, cfg):
    """A venue's public Live Nation page. It also lists TicketWeb and Ticketmaster
    shows, with their ticket links, and says when one is canceled or postponed.
    It never says "sold out": "offsale" only means tickets aren't selling."""
    data = "".join(json.loads(x) for x in NEXT_DATA.findall(fx.get(src["url"])))
    now, out, seen, dec, last = datetime.now(tz), [], set(), json.JSONDecoder(), None
    for m in re.finditer(r'\{"event_data_type"', data):
        try:
            ev, _ = dec.raw_decode(data, m.start())
        except ValueError:
            continue
        name, eid = ev.get("name") or "", ev.get("discovery_id") or ev.get("url")
        day, at = ev.get("start_date_local"), ev.get("start_time_local")
        if not name or not day or eid in seen:
            continue
        seen.add(eid)
        last = max(last or day, day)
        if ev.get("span_multiple_days") or DAY_PASS.search(name):
            continue
        code = str(ev.get("status_code") or "").lower()
        opens = parse_dt(ev.get("sales_start_datetime_utc"), tz)
        status = "check" if code == "offsale" else ""
        on_sale = ""
        if isinstance(opens, datetime) and opens > now:
            status, on_sale = "soon", opens.isoformat()
        out.append(dict(artist=tidy_title(name), start=parse_dt(f"{day}T{at}" if at else day, tz), end=None, links=[],
                        price="", status=status, on_sale=on_sale, off=CALLED_OFF.get(code, ""),
                        tickets=ev.get("url") or "", venue_hint="", source="ticketing", url=src["url"]))
    if not seen:
        raise IOError("no listings on the Live Nation page")
    if len(seen) >= LN_PAGE and last <= window(cfg)[1].isoformat():
        raise PartRead(out, f"the page only lists shows through {last}")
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
    # \x01 and \x02 stand in for < and > so the links survive the tag removal below
    keep = lambda u: f"\x01{u}\x02" if is_seller(u) or re.search(r"/(events?|shows?|tickets?|calendar)/.", u) else ""
    body = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", body)
    body = re.sub(r'(?is)<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
                  lambda m: f" {m.group(2)} {keep(urllib.parse.urljoin(base, html.unescape(m.group(1))))} ", body)
    body = re.sub(r'(?is)<img\b[^>]*alt=["\']([^"\']+)["\'][^>]*>', r" [image: \1] ", body)
    body = TAG_BREAK.sub("\n", body)
    text = html.unescape(re.sub(r"<[^>]+>", " ", body)).replace("\x01", "<").replace("\x02", ">")
    lines = [" ".join(l.split()) for l in text.splitlines()]
    text = "\n".join(l for l in lines if l)[:60000]
    return text.encode("utf-8", "replace").decode("utf-8")


AI_PROMPT = """Below is the text of the live-music calendar page for {venue}, a venue in New Orleans. Today is {today}.

List every show on this page dated from {d0} through {d1}. Reply with only a JSON array, no other words. Each item:
{{"artist": "...", "date": "YYYY-MM-DD", "start": "HH:MM" or null, "end": "HH:MM" or null, "price": "$20" or "Free" or null, "sold_out": true/false, "on_sale": "YYYY-MM-DDTHH:MM" or null, "ticket_url": "..." or null}}

Rules:
- "date" is the night the venue lists the show under. "start" is the show time, not doors, 24-hour; a set after midnight is written like "01:00" on the same night's date.
- If a listing has no year, use the next such date after today.
- "on_sale": only if the page says tickets go on sale to the public at a later date and time; otherwise null.
- "ticket_url": the show's own ticket link or event page link, never the calendar page.
- Copy only what the page says. Never guess an artist, time or price; use null instead.
- Skip non-music events (trivia, brunch, private events, comedy). If there are no shows in range, reply [].

PAGE TEXT:
{text}"""


def ask_ai(prompt, cache_id, fx, cfg, fixture_key):
    """Sends one prompt to Claude and returns the JSON array it replies with.
    Cached by prompt content, so an unchanged page costs nothing next run."""
    k = key(cfg, "anthropic")
    if not k:
        raise SetupNeeded("add ANTHROPIC_API_KEY for the AI reader")
    h = hashlib.sha256(f"{cache_id}|{prompt}".encode()).hexdigest()[:16]
    if h in fx.ai_cache:
        rows = fx.ai_cache[h]
    else:
        resp = fx.post_json("https://api.anthropic.com/v1/messages",
                            {"model": cfg.get("ai_model", "claude-haiku-5-5"), "max_tokens": 8000,
                             "messages": [{"role": "user", "content": prompt}]},
                            {"x-api-key": k, "anthropic-version": "2023-06-01"}, fixture_key)
        reply = "".join(c.get("text", "") for c in resp.get("content", []))
        m = re.search(r"\[.*\]", reply, re.S)
        try:
            rows = json.loads(m.group(0)) if m else []
        except ValueError:
            rows = []
        fx.ai_cache[h] = rows
    fx.ai_used.add(h)
    return rows


MONTHS = r"(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*"
DATED = re.compile(rf"\b{MONTHS}\.?,?\s+\d{{1,2}}\b|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTHS}\b|\b\d{{1,2}}/\d{{1,2}}\b|\b20\d\d-\d\d-\d\d\b", re.I)


def read_ai(src, venue, fx, tz, cfg):
    """Reads a calendar that has no structured data (plain text, Wix pages,
    flyer captions) with Claude."""
    if not key(cfg, "anthropic"):
        raise SetupNeeded("add ANTHROPIC_API_KEY for the AI reader")
    html_ = fx.render(src["url"], calendar=True) if src.get("render") else fx.get(src["url"])
    text = page_text(html_, src["url"])
    if DATED.search(text):
        fx.dated.add(src["url"])
    d0, d1 = window(cfg)
    prompt = AI_PROMPT.format(venue=venue["name"], today=date.today().isoformat(), d0=d0, d1=d1, text=text)
    rows = ask_ai(prompt, venue["id"], fx, cfg, "ai:" + src["url"])
    if isinstance(rows, list):  # last year's page still up: the weekday or year beside the date gives it away
        rows = [r for r in rows if not (isinstance(r, dict) and wrong_year(text, r.get("date")))]
    return rows_to_listings(real_links(rows, text) if isinstance(rows, list) else rows, src["url"], "venue", tz, cfg, ai=True)


def rows_to_listings(rows, url, source, tz, cfg, ai=False):
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        try:
            night = date.fromisoformat(r["date"])
        except (KeyError, TypeError, ValueError):
            continue
        start = end = None
        if r.get("start") and re.match(r"^\d{1,2}:\d{2}", str(r["start"])):
            sh, sm = map(int, r["start"].split(":")[:2])
            start = datetime.combine(night, datetime.min.time(), tz).replace(hour=sh, minute=sm)
            if sh < cfg["late_night_cutoff_hour"]:
                start += timedelta(days=1)
            if r.get("end") and re.match(r"^\d{1,2}:\d{2}", str(r["end"])):
                eh, em = map(int, r["end"].split(":")[:2])
                end = start.replace(hour=eh, minute=em)
                if end <= start:
                    end += timedelta(days=1)
        turl = str(r.get("ticket_url") or "")
        host = lambda u: urllib.parse.urlparse(u).netloc.lower().replace("www.", "")
        own = source == "venue" and turl.startswith("http") and host(turl) == host(url) and turl.rstrip("/") != url.rstrip("/")
        opens = parse_dt(r.get("on_sale"), tz)
        soon = isinstance(opens, datetime) and opens > datetime.now(tz)
        out.append(dict(artist=str(r.get("artist") or ""), start=start or night, end=end,
                        price=str(r.get("price") or ""), status="sold" if r.get("sold_out") else "soon" if soon else "",
                        on_sale=opens.isoformat() if soon and not r.get("sold_out") else "",
                        tickets=turl if is_seller(turl) else "", page=turl if own else "",
                        venue_hint=str(r.get("venue") or ""),
                        source=source, url=url, ai=ai))
    return out


# ---------------------------------------------------------------- watchlist
# Artists who regularly play late-night shows, and the promoters who book
# them, are checked for New Orleans dates during the festival. Their pages are
# opened in a headless browser (most tour lists load with scripts), and only
# pages that mention New Orleans are sent to the AI, so most checks are free.

NOLA_RE = re.compile(r"new orleans|\bnola\b|tipitina|maple leaf|frenchmen|jazz ?fest|metairie", re.I)
LINK_RE = re.compile(r'(?is)<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>')
TOUR_WORDS = re.compile(r"\b(tour|shows|dates|live|events|concerts|calendar)\b", re.I)

WATCH_PROMPT = """Below is text from {label}: {what}. Today is {today}.

List every performance in New Orleans, Louisiana from {d0} through {d1}. Reply with only a JSON array, no other words. Each item:
{{"artist": "...", "venue": "...", "date": "YYYY-MM-DD", "start": "HH:MM" or null, "end": "HH:MM" or null, "price": "$20" or "Free" or null, "sold_out": true/false, "on_sale": "YYYY-MM-DDTHH:MM" or null, "ticket_url": "..." or null}}

Rules:
- "artist": {artist_rule}
- "venue": the venue name as written. Skip sets at the Jazz Fest Fair Grounds (the festival itself) and anything outside New Orleans.
- "date" is the night the show is listed under; a set after midnight is written like "01:00" on that same night's date. "start" is the show time, not doors, 24-hour.
- {year_rule}
- If the text gives a weekday with a date, the date must fall on that weekday; if it doesn't, skip the listing.
- "on_sale": only if the text says tickets go on sale to the public at a later date and time; otherwise null.
- Copy only what the text says. Never guess; use null. If there is nothing in range, reply [].

TEXT:
{text}"""

YEAR_UPCOMING = ("In a list of upcoming shows, a date with no year is the next such date after today. But a social media post, "
                 "news item or announcement may be from an earlier year: use its date only if the text shows it is for {year}, and otherwise skip it.")
YEAR_ARTICLE = ("This may be a news article: a date with no year belongs to the year the article was published. "
                "If you can't tell the year, skip the listing.")


RULES = hashlib.sha256((WATCH_PROMPT + YEAR_UPCOMING + YEAR_ARTICLE).encode()).hexdigest()[:8]  # new rules: read every page again


def confirms_year(text, day):
    """True when the page shows the year, or the weekday that date has that year, beside the date."""
    try:
        d = date.fromisoformat(str(day))
    except ValueError:
        return False
    mon, dow = d.strftime("%B"), d.strftime("%A")
    when = rf"\b{mon[:3]}(?:{mon[3:]})?\.?\s+0?{d.day}(?:st|nd|rd|th)?\b|\b0?{d.month}[/.]0?{d.day}\b|{d.isoformat()}"
    proof = rf"\b{d.year}\b|\b{dow[:3]}(?:{dow[3:]})?\b|\b0?{d.month}[/.]0?{d.day}[/.]{d.year % 100}\b"
    return any(re.search(proof, text[max(0, m.start() - 40):m.end() + 40], re.I) for m in re.finditer(when, text, re.I))


def wrong_year(text, day):
    """True when the page shows this date only beside a weekday or year that doesn't fit it,
    as on a calendar left over from an earlier year."""
    try:
        d = date.fromisoformat(str(day))
    except ValueError:
        return False
    if confirms_year(text, day):
        return False
    mon = d.strftime("%B")
    when = rf"\b{mon[:3]}(?:{mon[3:]})?\.?\s+0?{d.day}(?:st|nd|rd|th)?\b|\b0?{d.month}/0?{d.day}\b"
    other = r"\b20\d\d\b|\b(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?\b"
    near = [text[max(0, m.start() - 14):m.end() + 14] for m in re.finditer(when, text, re.I)]
    return bool(near) and all(re.search(other, n, re.I) for n in near)


def real_links(rows, text):
    """Drops any ticket link the AI gave that isn't on the page it read."""
    for r in rows:
        if isinstance(r, dict) and r.get("ticket_url") and str(r["ticket_url"]) not in text:
            r["ticket_url"] = None
    return rows


def find_links(body, base, pattern, limit):
    """Links on the page whose address matches pattern, in page order, same site."""
    host = urllib.parse.urlparse(base).netloc.replace("www.", "")
    seen, out = set(), []
    for href, text in LINK_RE.findall(body):
        u = urllib.parse.urljoin(base, html.unescape(href)).split("#")[0]
        if host not in urllib.parse.urlparse(u).netloc or u in seen or u.rstrip("/") == base.rstrip("/"):
            continue
        if pattern(u, re.sub("<[^>]+>", " ", text)):
            seen.add(u)
            out.append(u)
        if len(out) >= limit:
            break
    return out


# Official merch: bands link their own store from their homepage, so the
# collector reads that link instead of guessing. A link in artists.json wins.
STORE_WORDS = re.compile(r"\b(merch|merchandise|store|shop)\b", re.I)
STORE_HOSTS = re.compile(r"(^|\.)(merch|store|shop)\.|myshopify\.com|themerchcollective\.com|kontrabandmerch|merchnow\.com|"
                         r"bravadousa|bandcamp\.com/merch|levelmusic|backstreetmerch|mrchtbl|merchtable\.com|indiemerch|"
                         r"musictoday\.com|fanbase|bigcartel\.com|square\.site|threadless\.com|spring\.com|bonfire\.com", re.I)
NOT_STORES = re.compile(r"facebook|instagram|twitter|x\.com|tiktok|youtube|spotify|apple\.com|amazon\.|google\.|"
                        r"ticketmaster|livenation|axs\.com|eventbrite|seetickets|dice\.fm|bandsintown|songkick|"
                        r"etix|ticketweb|mailchimp|linktr\.ee|wikipedia", re.I)


def merch_links(body, base):
    """The band's official store and Bandcamp page, from links on its own site."""
    home = urllib.parse.urlparse(base).netloc.replace("www.", "")
    stores, bandcamp = [], ""
    for href, text in LINK_RE.findall(body or ""):
        u = urllib.parse.urljoin(base, html.unescape(href)).split("#")[0]
        pu = urllib.parse.urlparse(u)
        if pu.scheme not in ("http", "https"):
            continue
        host, t = pu.netloc.replace("www.", ""), re.sub("<[^>]+>", " ", text)
        if host.endswith("bandcamp.com") and not bandcamp and host != "bandcamp.com":
            bandcamp = f"https://{host}"
        if NOT_STORES.search(host):
            continue
        if not (STORE_WORDS.search(t) or STORE_HOSTS.search(host + pu.path) or re.search(r"/(merch|store|shop)\b", pu.path, re.I)):
            continue
        rank = (0 if host != home and host.endswith(home.split(".", 1)[-1] if home.count(".") > 1 else home) else
                1 if host == home else 2 if STORE_HOSTS.search(host + pu.path) else 3)
        stores.append((rank, u))
    stores.sort(key=lambda x: x[0])
    return {"merch": stores[0][1] if stores else "", "bandcamp": bandcamp}


def watch_pages(item, fx):
    """The pages to read for one watchlist entry: [(url, text)]."""
    if item["kind"] == "artist":
        start = item.get("tour") or item["site"]
        body = fx.render(start)
        pages = [(start, page_text(body, start))]
        if item.get("site"):
            item["_links"] = merch_links(body if start == item["site"] else fx.render(item["site"]), item["site"])
        if not item.get("tour"):  # find the tour page from the homepage
            for u in find_links(body, start, lambda u, t: bool(TOUR_WORDS.search(t) or TOUR_WORDS.search(u.rsplit("/", 1)[-1])), 1):
                pages.append((u, page_text(fx.render(u), u)))
        return pages
    body = fx.render(item["url"]) if item.get("render") else fx.get(item["url"])
    pages = [(item["url"], page_text(body, item["url"]))]
    if item.get("follow"):
        rx = re.compile(item["follow"], re.I)
        for u in find_links(body, item["url"], lambda u, t: bool(rx.search(u)), item.get("max_follow", 8)):
            try:
                pages.append((u, page_text(fx.render(u) if item.get("render") else fx.get(u), u)))
            except Exception as e:
                print(f"  ! skip {u}: {e}", file=sys.stderr)
    return pages


def watch_one(item, fx, tz, cfg):
    d0, d1 = window(cfg)
    rows, mentions = [], 0
    for url, text in watch_pages(item, fx):
        if not NOLA_RE.search(text):
            continue
        mentions += 1
        if item["kind"] == "artist":
            label, what = f"{item['name']}'s website", "the artist's tour dates or homepage"
            rule = (f'use "{item["name"]}" unless the listing bills the show differently '
                    "(a tribute, a superjam, a special-guest show); then use that billing.")
            year = YEAR_UPCOMING.format(year=d0.year)
        else:
            label, what = item["name"], "a concert promoter's page or a music news article"
            rule = "the billed act or show name as written."
            year = YEAR_ARTICLE
        prompt = WATCH_PROMPT.format(label=label, what=what, today=date.today().isoformat(), d0=d0, d1=d1,
                                     artist_rule=rule, year_rule=year, text=text)
        got = [dict(r, _url=url) for r in ask_ai(prompt, "watch", fx, cfg, "ai:" + url) if isinstance(r, dict)]
        if item["kind"] == "artist" and not item.get("tour") and url == item["site"]:
            # a homepage can carry last year's posts: the page itself must confirm the year
            for r in [r for r in got if not confirms_year(text, r.get("date"))]:
                print(f"  ! {item['name']}: {r.get('date')} skipped, the homepage doesn't confirm the year", file=sys.stderr)
                got.remove(r)
        rows += real_links(got, text)
    status = "found shows" if rows else ("no festival-week dates" if mentions else "no New Orleans dates")
    return rows, status


def collect_watch(cfg, venues, watch, fx, outdir):
    """Checks the watchlist. Each entry is rechecked at most every
    watch_every_hours; in between, its last results are reused."""
    tz = ZoneInfo(cfg["timezone"])
    if not key(cfg, "anthropic"):
        print("- watchlist: needs ANTHROPIC_API_KEY, skipped", file=sys.stderr)
        return [], []
    state_path = os.path.join(outdir, "watch_state.json")
    state = {}
    if os.path.exists(state_path):
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    every = timedelta(hours=cfg.get("watch_every_hours", 12))
    now = datetime.now(tz)
    items = ([dict(a, kind="artist") for a in watch.get("artists", []) if a.get("site") or a.get("tour")] +
             [dict(p, kind="promoter") for p in watch.get("promoters", [])])
    raw, report, new_state = [], [], {}
    for it in items:
        sid = it["kind"] + ":" + it["name"]
        old = state.get(sid)
        fresh = old and old.get("rules") == RULES and now - datetime.fromisoformat(old["checked"]) < every and not fx.fixtures
        if fresh:
            rows, status, err = old["rows"], old["status"], old.get("error", "")
            new_state[sid] = old
            it["_links"] = old.get("links", {})
        else:
            print(f"- watch {it['kind']}: {it['name']}", file=sys.stderr)
            err = ""
            try:
                rows, status = watch_one(it, fx, tz, cfg)
            except SetupNeeded:
                raise
            except Exception as e:
                rows, status, err = (old or {}).get("rows", []), "error", str(e)[:200]
                print(f"  ! {e}", file=sys.stderr)
            links = it.get("_links") or (old or {}).get("links", {})
            new_state[sid] = {"checked": now.isoformat(timespec="minutes"), "rows": rows, "status": status, "error": err, "links": links, "rules": RULES}
            it["_links"] = links
        src = "artist" if it["kind"] == "artist" else "promoter"
        got = []
        for r in rows:
            got += rows_to_listings([r], r.get("_url", ""), src, tz, cfg)
        for g in got:
            g["venue"] = match_venue(g["venue_hint"], venues) or ("other" if g["venue_hint"] else None)
        raw += got
        report.append({"name": it["name"], "kind": it["kind"], "status": status, "listings": len(got),
                       "error": err, "checked": new_state[sid]["checked"]} |
                      ({"merch": it.get("_links", {}).get("merch", ""), "bandcamp": it.get("_links", {}).get("bandcamp", "")}
                       if it["kind"] == "artist" else {}))
    os.makedirs(outdir, exist_ok=True)
    with open(state_path, "w", encoding="utf-8") as f:
        json.dump(new_state, f, indent=1, ensure_ascii=False)
    return raw, report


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
    if t == "livenation":
        return read_livenation(src, fx, tz, cfg)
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
            failed = False
            try:
                got = read_source(src, v, fx, tz, cfg)
            except PartRead as e:
                print(f"  ! {v['name']} {src['type']}: {e}", file=sys.stderr)
                hv["errors"].append(f"{src['type']}: {e}")
                hv["partial"] = True
                got = e.got
            except SetupNeeded as e:
                if src.get("optional"):  # another source covers this venue until the key arrives
                    continue
                print(f"  - needs setup: {e}", file=sys.stderr)
                hv.setdefault("setup", []).append(f"{src['type']}: {e}")
                got, failed = [], src["type"] == "ticketmaster"
            except Exception as e:
                print(f"  ! {v['name']} {src['type']} failed: {e}", file=sys.stderr)
                hv["errors"].append(f"{src['type']}: {e}")
                got, failed = [], src["type"] == "ticketmaster"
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
            add_ticket_links(got, src, fx, tz, cfg)
            hv["listings"] += len(got)
            # Did this source really show us a calendar? An empty answer from a page with no dates did not.
            if not hv.get("partial") and (got or not failed and (src["type"] == "ticketmaster" or src.get("url") in fx.dated)):
                hv["read"] = True
            for g in got:
                # A venue page can list shows at other rooms; trust its venue tag when present.
                g["venue"] = match_venue(g["venue_hint"], venues) or v["id"] if g["venue_hint"] else v["id"]
            raw += got
            print(f"  {len(got)} listings", file=sys.stderr)
    for a in artists:
        got = read_bandsintown(a, fx, tz, cfg)
        for g in got:
            g["venue"] = match_venue(g["venue_hint"], venues) or ("other" if g["venue_hint"] else None)
        raw += got
    return raw


def build(raw, cfg, venues, fx_now=None):
    tz = ZoneInfo(cfg["timezone"])
    days = {d["date"]: d["id"] for d in cfg["days"]}
    skip = [w.lower() for w in cfg.get("skip_words", [])]
    shows, review = [], []
    for it in raw:
        it.setdefault("reasons", [])
        called = OFF_TITLE.search(it["artist"])
        if called:  # "CANCELED: Galactic" on a venue's calendar
            it["off"] = CALLED_OFF[next(g for g in called.groups() if g).lower()]
            it["artist"] = OFF_TITLE.sub("", it["artist"])
        it["artist"] = clean_title(it["artist"])
        if not it["artist"] or any(w in it["artist"].lower() for w in skip):
            continue
        st = it["start"]
        if isinstance(st, date) and not isinstance(st, datetime):
            if st.isoformat() not in days:
                continue
            if not it.get("venue"):
                it["reasons"].append("no start time or venue posted")
                review.append(it)
                continue
            # announced with a date but no time: show it as "time TBA" at a placeholder 10pm
            it["start"] = datetime.combine(st, datetime.min.time(), tz).replace(hour=22)
            it["tba"] = True
            it["reasons"].append("time not announced yet")
        p = place(it, cfg, tz)
        if not p:
            continue
        night, smin, emin = p
        if night.isoformat() not in days:
            continue
        # daytime events aren't late shows, unless they're known to run into the evening
        if smin < cfg.get("earliest_hour", 0) * 60 and (it.get("est_end") or emin < 21 * 60):
            continue
        if not it.get("venue"):
            review.append(it)
            continue
        it.update(night=night.isoformat(), day=days[night.isoformat()], s=smin, e=emin)
        shows.append(it)

    off = [it for it in shows if it.get("off")]
    shows = [it for it in shows if not it.get("off")]

    # merge duplicates: same venue + night, similar name, starts within 3h
    merged = []
    for it in sorted(shows, key=lambda x: -SOURCE_RANK[x["source"]]):
        hit = None
        for m in merged:
            if same_show(m, it) and not two_sets(m, it):
                hit = m
                break
        if hit:
            hit["sources"].append(it["source"])
            hit["ai"] = hit.get("ai") and it.get("ai")
            if hit["s"] != it["s"] and not hit.get("tba") and not it.get("tba") and not any(r.startswith("times disagree") for r in hit["reasons"]):
                hit["reasons"].append(f"times disagree ({it['source']} says {fmt(it['s'])})")
            for f in ("price", "tickets", "page"):
                if not hit.get(f) and it.get(f):
                    hit[f] = it[f]
            if is_seller(it.get("tickets")) and not is_seller(hit["tickets"]):
                hit["tickets"] = it["tickets"]
            if STATUS_RANK.get(it.get("status", ""), 0) > STATUS_RANK.get(hit.get("status", ""), 0):
                hit["status"], hit["on_sale"] = it["status"], it.get("on_sale", "")
            if it["source"] == "ticketing" and it.get("tickets"):
                hit["tickets"] = it["tickets"]
            if hit.get("tba") and not it.get("tba"):  # a source with a real time wins
                hit["s"], hit["e"], hit["tba"] = it["s"], it["e"], False
                hit["reasons"] = [r for r in hit["reasons"] if r != "time not announced yet" and not r.startswith("times disagree")]
            if hit.get("est_end") and not it.get("est_end"):
                hit["e"], hit["est_end"] = it["e"], False
        else:
            it["sources"] = [it["source"]]
            merged.append(it)
    # A cancellation wins over other sources that still list the show, unless the
    # source that called it off also lists it live (an early and a late show, say).
    called_off = []
    for it in off:
        live = [m for m in merged if calls_off(it, m)]
        if any(it["source"] in m["sources"] for m in live):
            continue
        for m in live:
            merged.remove(m)
        if live:
            it["reasons"].append(f"{it['off']} according to {it['source']}, but still listed by {'+'.join(sorted({x for m in live for x in m['sources']}))}")
            review.append(it)
        called_off.append(it)
    for m in merged:
        if set(m["sources"]) <= {"artist", "promoter"}:
            where = "the artist's site" if "artist" in m["sources"] else "a promoter's page"
            m["reasons"].append(f"found on {where}; the venue hasn't listed it yet")
        if m["venue"] == "other":
            m["reasons"].append(f"venue '{m['venue_hint']}' isn't on the grid's venue list")
        if m.get("ai"):
            m["reasons"].append("read by AI from the venue's page; check the details")
    return merged, review, called_off


def same_place(a, b):
    return a["venue"] == b["venue"] and (a["venue"] != "other" or norm(a.get("venue_hint", "")) == norm(b.get("venue_hint", "")))


def similar(a, b):
    a, b = norm(a), norm(b)
    return a == b or bool(a and b and (a in b or b in a)) or difflib.SequenceMatcher(None, a, b).ratio() > 0.75


def same_show(a, b):
    return same_place(a, b) and a["night"] == b["night"] and abs(a["s"] - b["s"]) <= 180 and similar(a["artist"], b["artist"])


def two_sets(a, b):
    """An early and a late show by one act: one page sells each on its own ticket link."""
    return bool(a.get("url") and a.get("url") == b.get("url") and a["s"] != b["s"]
                and is_seller(a.get("tickets")) and is_seller(b.get("tickets")) and a["tickets"] != b["tickets"])


def calls_off(off, show):
    """Does this cancellation mean that show? One posted without a time matches on the exact name."""
    return same_show(off, show) or (bool(off.get("tba")) and same_place(off, show) and off["night"] == show["night"]
                                    and aname(off["artist"]) == aname(show["artist"]))


# ---------------------------------------------------------------- permanent show ids
# People save shows by id, so an id must survive a new name, time or venue.
# out/show_ids.json remembers every festival show ever listed.
def app_key(day, venue, venue_hint, artist):
    """The key the app used for saved shows before ids (and still uses in old links)."""
    name = (venue_hint if venue == "other" else "") + "|" + artist
    return "|".join([day, venue, re.sub(r"[^a-z0-9|]+", "", name.lower())])


def assign_ids(shows, called_off, cfg, venues, health, outdir):
    """Gives each show its permanent id and returns the shows that are gone:
    cancelled, postponed, unlisted, or unchecked (their venue couldn't be read)."""
    path = os.path.join(outdir, "show_ids.json")
    nights = {d["date"]: d["id"] for d in cfg["days"]}
    now = datetime.now(ZoneInfo(cfg["timezone"])).isoformat(timespec="minutes")
    book = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            book = json.load(f)
    book = {i: r for i, r in book.items() if r["night"] in nights}

    def new_id(s):
        base, n = "|".join([s["night"], s["venue"], norm(s.get("venue_hint", "")) if s["venue"] == "other" else "", aname(s["artist"])]), 0
        while True:
            i = "s-" + hashlib.sha256(f"{base}|{n}".encode()).hexdigest()[:10]
            if i not in book:
                return i
            n += 1

    def checked(r):
        """Was this show's source read this run? If not, its absence means nothing."""
        if set(r["sources"]) <= {"artist", "promoter", "manual"}:
            return True
        h = health.get(r["venue"], {})
        return bool(h.get("listings") or h.get("read")) and not h.get("errors") and not h.get("setup")

    # best matches first: same place and name, then similar name, then same name at a new venue
    pairs = []
    for n, s in enumerate(shows):
        for i, r in book.items():
            if r["night"] != s["night"]:
                continue
            gap, exact = abs(r["s"] - s["s"]), aname(r["artist"]) == aname(s["artist"])
            if same_place(r, s) and exact:
                pairs.append((0, gap, n, i))
            elif same_show(r, s):
                pairs.append((1, gap, n, i))
            elif exact and gap <= 180 and checked(r):
                pairs.append((2, gap, n, i))
    ids, used = {}, set()
    for _, _, n, i in sorted(pairs):
        if n not in ids and i not in used:
            ids[n] = i
            used.add(i)
    for n, s in enumerate(shows):
        i = ids.get(n) or new_id(s)
        k = app_key(s["day"], s["venue"], s.get("venue_hint", ""), s["artist"])
        s["id"] = i
        s["was"] = [x for x in book.get(i, {}).get("keys", []) if x != k]
        book[i] = {"night": s["night"], "venue": s["venue"], "venue_hint": s.get("venue_hint", "") if s["venue"] == "other" else "",
                   "artist": s["artist"], "s": s["s"], "tba": bool(s.get("tba")), "sources": sorted(set(s["sources"])),
                   "keys": s["was"] + [k], "seen": now, "gone": ""}
        used.add(i)

    gone = []
    for i, r in book.items():
        if i in used:
            continue
        twin = next((s for s in shows if same_show(r, s)), None)
        if twin:  # two listings turned out to be one show
            twin["was"] += [i] + [k for k in r["keys"] if k not in twin["was"]]
            continue
        off = next((o for o in called_off if calls_off(o, r)), None)
        if off:
            r["gone"] = off["off"]
        elif r["gone"] not in ("cancelled", "postponed"):
            r["gone"] = "unlisted" if checked(r) else "unchecked"
        gone.append({"id": i, "was": r["keys"], "day": nights[r["night"]], "venue": r["venue"], "venue_name": r["venue_hint"],
                     "artist": r["artist"], "start": r["s"], "time_tba": r["tba"], "why": r["gone"], "seen": r["seen"]})
    os.makedirs(outdir, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(book, f, indent=1, ensure_ascii=False, sort_keys=True)
    return gone


def keep_unread(shows, gone, cfg, health, outdir, overrides=""):
    """A venue that blocks us, is down or reads as an empty page (often a block without an
    error code) says nothing about its shows, so the last good listing
    stays up, marked `unread` with when it was last seen. Returns (kept, still gone).
    A page that did show dates (`read`) but no Fest shows was really read, so nothing is kept.
    Not kept: shows the owner hid, shows now listed elsewhere, and shows unseen for too long."""
    path = os.path.join(outdir, "shows.json")
    if not os.path.exists(path):
        return [], gone
    with open(path, encoding="utf-8") as f:
        before = {s["id"]: s for s in json.load(f)["shows"]}
    hidden = set()
    if overrides and os.path.exists(overrides):
        with open(overrides, newline="", encoding="utf-8") as f:
            hidden = {(r["night"].strip(), r["venue"].strip(), norm(r["artist"])) for r in csv.DictReader(f)
                      if (r["action"] or "").strip() == "hide"}
    dates = {d["id"]: d["date"] for d in cfg["days"]}
    oldest = datetime.now(ZoneInfo(cfg["timezone"])) - timedelta(days=cfg.get("keep_unread_days", 14))
    kept, rest = [], []
    for g in gone:
        s = before.get(g["id"])
        h = health.get(g["venue"], {})
        moved = any(x["day"] == g["day"] and aname(x["artist"]) == aname(g["artist"]) and abs(x["s"] - g["start"]) <= 180 for x in shows)
        if (s and g["why"] == "unchecked" and (h.get("errors") or not (h.get("listings") or h.get("read"))) and not moved
                and (dates[g["day"]], g["venue"], norm(g["artist"])) not in hidden
                and datetime.fromisoformat(g["seen"]) >= oldest):
            kept.append(s | {"was": [k for k in g["was"] if k != app_key(g["day"], g["venue"], g["venue_name"], g["artist"])], "unread": g["seen"]})
        else:
            rest.append(g)
    return kept, rest


def fmt(m):
    h, mm = divmod(m, 60)
    h %= 24
    return f"{h % 12 or 12}:{mm:02d}{'a' if h < 12 else 'p'}"


def hm(t):
    h, m = map(int, t.split(":"))
    return h * 60 + m


def apply_overrides(shows, cfg, path):
    """overrides.csv wins over anything collected. add = a show not online,
    fix = correct fields on a collected show, hide = drop a collected show,
    rename = correct a misspelled name (the new one goes in the rename column)."""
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
        if r["action"] in ("hide", "fix", "ok", "rename") and not target:
            print(f"  ! overrides.csv: no collected show matches {r['action']} {r['night']} {r['venue']} {r['artist']}",
                  file=sys.stderr)
        if r["action"] == "hide":
            shows = [s for s in shows if s not in target]
        elif r["action"] == "rename":  # a misspelled name; everything else stays as collected
            for s in target:
                s["artist"] = r.get("rename") or s["artist"]
        elif r["action"] == "ok":  # checked it; clear the review flag
            for s in target:
                s["reasons"] = []
        elif r["action"] == "fix":
            for s in target:
                for fld in ("price", "status", "tickets"):
                    if r[fld]:
                        s[fld] = r[fld]
                if r["status"]:
                    s["on_sale"] = ""
                if r["start"]:
                    s["s"] = nm(r["start"])
                if r["end"]:
                    s["e"], s["est_end"] = end_of(r["end"], s["s"]), False
                s["sources"].append("manual")
                s["reasons"] = []
        elif r["action"] == "add" and target:
            continue  # the collector has found it by itself since; no need for a second copy
        elif r["action"] == "add" and r["night"] in days:
            s0 = nm(r["start"])
            e0 = end_of(r["end"], s0) if r["end"] else s0 + cfg["default_set_minutes"]
            shows.append(dict(artist=r["artist"], venue=r["venue"], night=r["night"], day=days[r["night"]],
                              s=s0, e=e0, est_end=not r["end"], price=r["price"], status=r["status"], tickets=r["tickets"],
                              sources=["manual"], reasons=[]))
    return shows


def aname(s):
    """Artist names for matching: keeps words like "feat" that norm() drops."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(the|and)\b|&", " ", s)
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


def artist_links(artists, found):
    """name -> {merch, bandcamp}: links set in artists.json win over links found on the band's site."""
    out = {}
    for a in artists:
        f = found.get(a["name"], {})
        links = {k: a.get(k) or f.get(k, "") for k in ("merch", "bandcamp")}
        for n in [a["name"]] + a.get("aliases", []):
            out[aname(n)] = links
    return out


def find_artist(amap, billed):
    """Exact name first, then the longest artist name the billing starts with
    ("Little Feat & Friends perform ..." -> Little Feat)."""
    b = aname(billed)
    if b in amap:
        return amap[b]
    best = max((n for n in amap if n and (b + " ").startswith(n + " ")), key=len, default="")
    return amap.get(best, {})


def find_new_merch(shows, raw, artists, found, fx, outdir, every_days=7):
    """Merch for newly listed bands that aren't in artists.json. Their website
    comes from the listing itself (the venue's performer data or Ticketmaster's
    artist homepage); the page must name the band, so a lapsed domain that now
    points somewhere else is never linked. Results are cached in
    merch_found.json and rechecked every week."""
    amap = artist_links(artists, found)
    hints = {}
    for r in raw:
        for name, u in r.get("links") or []:
            hints.setdefault(aname(clean_title(r.get("artist", ""))), []).append((name, u))
    path = os.path.join(outdir, "merch_found.json")
    cache = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
    now, out = datetime.now(), {}
    for s in shows:
        key_ = aname(s["artist"])
        if key_ in out or any(find_artist(amap, s["artist"]).values()):
            continue
        old = cache.get(key_)
        if old and not fx.fixtures and now - datetime.fromisoformat(old["checked"]) < timedelta(days=every_days):
            out[key_] = old
            continue
        res = {"name": s["artist"], "site": "", "merch": "", "bandcamp": "", "checked": now.isoformat(timespec="minutes")}
        for pname, u in hints.get(key_, []):
            host = urllib.parse.urlparse(u).netloc.replace("www.", "")
            if host.endswith("bandcamp.com") and host != "bandcamp.com":
                res["bandcamp"] = res["bandcamp"] or f"https://{host}"
                continue
            if NOT_STORES.search(host) or res["site"]:
                continue
            try:
                body = fx.get(u)
            except Exception:
                try:
                    body = fx.render(u)
                except Exception as e:
                    print(f"  ! merch: can't open {u}: {e}", file=sys.stderr)
                    continue
            who = aname(pname or s["artist"])
            if who and who not in aname(page_text(body, u)):
                print(f"  ! merch: {u} doesn't mention {pname or s['artist']}; not linking it", file=sys.stderr)
                continue
            got = merch_links(body, u)
            res.update(site=u, merch=got["merch"], bandcamp=res["bandcamp"] or got["bandcamp"])
        if res["merch"] or res["bandcamp"]:
            print(f"- merch for new band {s['artist']}: {res['merch'] or res['bandcamp']}", file=sys.stderr)
        out[key_] = res
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
    return out


def follow_list(artists):
    """Artists the app offers to follow: the watchlist plus the Fest lineup (lineup.json)."""
    out = {aname(a["name"]): {"n": a["name"], "al": a.get("aliases", [])} for a in artists}
    path = os.path.join(CONF, "lineup.json")
    for n in load("lineup.json")["artists"] if os.path.exists(path) else []:
        out.setdefault(aname(n), {"n": n, "al": []})
    return sorted(out.values(), key=lambda a: re.sub(r"^the ", "", a["n"].lower()))


def calendar_state(v, health):
    """What an empty row means: "ok" the calendar was read and lists nothing for the Fest,
    "no" it couldn't be read this run, "none" the venue has no calendar we know of."""
    if not v.get("sources"):
        return "none"
    return "ok" if health.get(v["id"], {}).get("read") else "no"


def write_out(shows, review, cfg, venues, artists, outdir, sample=False, found=None, new_merch=None, gone=(), kept=(), health=None):
    os.makedirs(outdir, exist_ok=True)
    amap = artist_links(artists, found or {})
    for k, v in (new_merch or {}).items():  # artists.json and the watchlist win
        amap.setdefault(k, {"merch": v.get("merch", ""), "bandcamp": v.get("bandcamp", "")})
    shows.sort(key=lambda s: (s["night"], s["venue"], s["s"]))
    doc = {
        "generated": datetime.now(ZoneInfo(cfg["timezone"])).isoformat(timespec="minutes"),
        "sample": sample,
        "days": cfg["days"],
        "venues": [{k: v[k] for k in ("id", "name", "area", "site")} | {"merch": v.get("merch", ""), "address": v.get("address", ""), "geo": v.get("geo", []),
                    "calendar": calendar_state(v, health or {})} for v in venues] +
                  ([{"id": "other", "name": "Other venues", "area": "Around town", "site": "", "merch": ""}]
                   if any(s["venue"] == "other" for s in shows) else []),
        "shows": [{
            "id": s["id"], "was": s["was"], "day": s["day"], "venue": s["venue"], "artist": s["artist"],
            "venue_name": s.get("venue_hint", "") if s["venue"] == "other" else "",
            "start": s["s"], "end": s["e"], "end_estimated": bool(s.get("est_end")), "time_tba": bool(s.get("tba")), "price": s.get("price", ""), "status": s.get("status", ""), "on_sale": s.get("on_sale", ""),
            "tickets": s.get("tickets", ""), "page": s.get("page", ""), "sources": sorted(set(s["sources"]), key=lambda x: -SOURCE_RANK[x]),
            "review": s["reasons"],
            "merch": {k: find_artist(amap, s["artist"]).get(k, "") for k in ("merch", "bandcamp")},
        } for s in shows],
        "gone": list(gone),
        "artists": follow_list(artists),
        "report": cfg.get("report_url", ""),
    }
    if kept:
        order = {d["id"]: n for n, d in enumerate(cfg["days"])}
        doc["shows"] = sorted(doc["shows"] + list(kept), key=lambda s: (order[s["day"]], s["venue"], s["start"]))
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
    print(f"\n{len(shows) + len(kept)} shows written to {outdir}/shows.json ({len(kept)} not rechecked); {flagged} items in review.csv", file=sys.stderr)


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
    watch = load("artists.json")
    try:
        got, watch_report = collect_watch(cfg, venues, watch, fx, a.out)
    finally:
        fx.close()
    raw += got
    with open(os.path.join(a.out, "watch.json"), "w", encoding="utf-8") as f:
        json.dump(watch_report, f, indent=1, ensure_ascii=False)
    shows, review, called_off = build(raw, cfg, venues)
    shows = apply_overrides(shows, cfg, os.path.join(CONF, "overrides.csv"))
    os.makedirs(a.out, exist_ok=True)
    gone = assign_ids(shows, called_off, cfg, venues, health, a.out)
    kept, gone = keep_unread(shows, gone, cfg, health, a.out, os.path.join(CONF, "overrides.csv"))
    found = {r["name"]: r for r in watch_report if r.get("kind") == "artist"}
    fx2 = Fetcher(a.fixtures)
    try:
        new_merch = find_new_merch(shows, raw, artists, found, fx2, a.out)
    finally:
        fx2.close()
    write_out(shows, review, cfg, venues, artists, a.out, sample=bool(a.fixtures), found=found, new_merch=new_merch, gone=gone, kept=kept, health=health)
    with open(cache_path, "w", encoding="utf-8") as f:  # keep only pages seen this run
        json.dump({h: r for h, r in fx.ai_cache.items() if h in fx.ai_used}, f, indent=1)
    report_health(health, shows, venues, a.out, kept)


def report_health(health, shows, venues, outdir, kept=()):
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
        rows.append({"venue": v["name"], "state": state, "calendar": calendar_state(v, health), "listings_read": h["listings"],
                     "festival_shows": n, "errors": h["errors"], "setup": h.get("setup", []),
                     "kept": sum(1 for s in kept if s["venue"] == v["id"])})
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
