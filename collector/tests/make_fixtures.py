"""Builds saved sample pages (made-up shows) in the formats each real source uses,
so the collector can be tested without the network:  python tests/make_fixtures.py"""
import json, os
from datetime import datetime
from zoneinfo import ZoneInfo

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
os.makedirs(D, exist_ok=True)
tz = ZoneInfo("America/Chicago")
idx = {}


def put(url, name, body):
    idx[url] = name
    with open(os.path.join(D, name), "w", encoding="utf-8") as f:
        f.write(body if isinstance(body, str) else json.dumps(body))


def ld(*events):
    return "".join(f'<script type="application/ld+json">{json.dumps(e)}</script>' for e in events)


def ev(name, start, end=None, price=None, sold=False, loc="Tipitina's", url=""):
    e = {"@context": "https://schema.org", "@type": "MusicEvent", "name": name, "startDate": start,
         "location": {"@type": "Place", "name": loc}, "url": url}
    if end:
        e["endDate"] = end
    if price is not None:
        e["offers"] = {"@type": "Offer", "price": price, "url": url,
                       "availability": "https://schema.org/SoldOut" if sold else "https://schema.org/InStock"}
    return e


# Tipitina's calendar: links out to TicketWeb event pages + one event inline
tw = "https://www.ticketweb.com/event/"
put("https://tipitinas.com/calendar/", "tips_calendar.html",
    f'<html><body><a href="{tw}galactic-tipitinas-tickets/1001">Galactic</a>'
    f'<a href="{tw}dumpstaphunk-tipitinas-tickets/1002">Dumpstaphunk</a>'
    f'<a href="{tw}trivia-night-tickets/1003">Trivia</a>'
    f'<a href="{tw}shakey-graves-tickets/1004">Dec show</a>'
    f'<a href="/about">About</a>'
    + ld(ev("Sunday Fais Do-Do", "2027-04-25T17:00:00-05:00", "2027-04-25T20:00:00-05:00", 15)) + "</body></html>")
put(tw + "galactic-tipitinas-tickets/1001", "tw_1001.html",
    ld(ev("Galactic - Tickets", "2027-04-22T22:00:00-05:00", "2027-04-23T01:30:00-05:00", 45, sold=True, url=tw + "galactic-tipitinas-tickets/1001")))
put(tw + "dumpstaphunk-tipitinas-tickets/1002", "tw_1002.html",
    ld(dict(ev("Dumpstaphunk w/ Special Guests", "2027-04-24T01:00:00-05:00", None, 40, url=tw + "dumpstaphunk-tipitinas-tickets/1002"),
            performer={"@type": "MusicGroup", "name": "Dumpstaphunk", "url": "https://lapsed.test/"})))
# a lapsed band domain that now shows something else: must not be linked
put("https://lapsed.test/", "lapsed_home.html", "<h1>Big casino bonus</h1><a href='/shop'>Shop</a>")
put(tw + "trivia-night-tickets/1003", "tw_1003.html", ld(ev("Trivia Night", "2027-04-27T19:00:00-05:00", None, 0)))
put(tw + "shakey-graves-tickets/1004", "tw_1004.html", ld(ev("Shakey Graves", "2026-12-02T20:00:00-06:00", None, 35)))

# Howlin' Wolf TicketWeb org page: a list page with event data in a @graph
put("https://www.ticketweb.com/events/org/13741?pl=howlin", "wolf_org.html",
    ld({"@context": "https://schema.org", "@graph": [
        ev("Tribute to the Meters", "2027-04-24T00:00:00-05:00", "2027-04-24T04:00:00-05:00", 35, loc="The Howlin' Wolf", url=tw + "meters/2001"),
        ev("Late Night Funk Throwdown", "2027-05-01T01:00:00-05:00", None, 45, loc="The Howlin' Wolf", url=tw + "funk/2002")]}))

# Joy Theater: Ticketmaster Discovery API response + a site page with no event data
put("https://app.ticketmaster.com/discovery/v2/events.json", "tm_joy.json", {"_embedded": {"events": [
    {"name": "Trombone Shorty & Friends", "url": "https://www.ticketmaster.com/event/A1",
     "dates": {"start": {"localDate": "2027-04-22", "localTime": "21:00:00"}, "status": {"code": "offsale"}},
     "priceRanges": [{"min": 65}]},
    {"name": "Dirty Dozen Brass Band", "url": "https://www.ticketmaster.com/event/A2",
     "dates": {"start": {"localDate": "2027-04-29", "localTime": "21:00:00"}, "status": {"code": "onsale"}},
     "priceRanges": [{"min": 45}]},
    {"name": "Private Event", "url": "", "dates": {"start": {"localDate": "2027-04-29", "localTime": "23:30:00"}, "status": {"code": "onsale"}}},
    {"name": "Cancelled Show", "url": "", "dates": {"start": {"localDate": "2027-04-30", "localTime": "21:00:00"}, "status": {"code": "cancelled"}}}]}})
put("https://thejoytheater.com/events", "joy_site.html", "<html><body>Shows</body></html>")


# d.b.a.: Squarespace events collection (?format=json)
def ms(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=tz).timestamp() * 1000)


put("https://www.dbaneworleans.com/shows", "dba_squarespace.json", {"upcoming": [
    {"title": "Walter &quot;Wolfman&quot; Washington", "startDate": ms("2027-04-22T22:00:00"), "endDate": ms("2027-04-23T01:00:00"),
     "fullUrl": "/shows/wolfman-0422", "excerpt": "<p>$20 at the door</p>"},
    {"title": "Little Freddie King", "startDate": ms("2027-05-01T22:00:00"), "endDate": ms("2027-05-02T01:00:00"),
     "fullUrl": "/shows/lfk-0501", "excerpt": "<p>SOLD OUT</p>"},
    {"title": "Tin Men", "startDate": ms("2027-04-24T19:00:00"), "endDate": ms("2027-04-24T21:00:00"),
     "fullUrl": "/shows/tinmen", "excerpt": "<p>Free show</p>"}]})

# Maple Leaf: one event posted with a date but no time
put("https://www.mapleleafbar.com/", "maple.html",
    ld({"@context": "https://schema.org", "@type": "Event", "name": "Rebirth Brass Band", "startDate": "2027-04-27",
        "location": {"@type": "Place", "name": "Maple Leaf Bar"},
        "performer": {"@type": "MusicGroup", "name": "Rebirth Brass Band", "url": "https://rebirth.test/",
                      "sameAs": ["https://www.facebook.com/rebirth", "https://rebirthbrass.bandcamp.com"]}}))
# a new band's site, found through the listing: has a store link
put("https://rebirth.test/", "rebirth_home.html",
    "<h1>Rebirth Brass Band</h1><a href='https://store.rebirth.test/'>Store</a>")

# Bandsintown artist feeds
bit = "https://rest.bandsintown.com/artists/"
put(bit + "Galactic/events", "bit_galactic.json", [
    {"datetime": "2027-04-22T22:00:00", "venue": {"name": "Tipitina's", "city": "New Orleans"},
     "offers": [{"url": "https://bandsintown.com/t/1", "status": "available"}]},
    {"datetime": "2027-04-30T23:00:00", "venue": {"name": "Tipitinas", "city": "New Orleans"}, "offers": []},
    {"datetime": "2027-05-08T20:00:00", "venue": {"name": "Stubb's", "city": "Austin"}, "offers": []}])
put(bit + "Jon%20Cleary/events", "bit_cleary.json", [
    {"datetime": "2027-04-24T21:00:00", "venue": {"name": "Chickie Wah Wah", "city": "New Orleans"}, "offers": []},
    {"datetime": "2027-04-28T22:00:00", "venue": {"name": "The Maple Leaf", "city": "New Orleans"}, "offers": []}])
for a in ["Dumpstaphunk", "Rebirth%20Brass%20Band", "Dirty%20Dozen%20Brass%20Band", "Tank%20and%20the%20Bangas"]:
    put(bit + a + "/events", "bit_empty.json", [])

with open(os.path.join(D, "index.json"), "w") as f:
    json.dump(idx, f, indent=1)
print(len(idx), "fixtures written to", D)


# ---- venues added in round 2 ----
def ai_reply(rows):
    return {"content": [{"type": "text", "text": json.dumps(rows)}]}


# Toulouse: calendar page with no structured data -> AI fallback
put("https://toulousetheatre.com/calendar/", "toul.html",
    "<html><body><h2>April 2027</h2><div>Fri Apr 30 - Jazz Fest Late Night: Brass-a-Holics - 11pm - $25 "
    "<a href='https://www.etix.com/ticket/p/111'>Tickets</a></div></body></html>")
idx["ai:https://toulousetheatre.com/calendar/"] = "ai_toul.json"
with open(os.path.join(D, "ai_toul.json"), "w") as f:
    json.dump(ai_reply([{"artist": "Brass-a-Holics", "date": "2027-04-30", "start": "23:00", "end": None,
                         "price": "$25", "sold_out": False, "ticket_url": "https://www.etix.com/ticket/p/111"}]), f)

# Spotted Cat: AI-only venue; includes a 1am set and a show with no time
put("https://www.spottedcatmusicclub.com/calendar", "cat.html",
    "<html><body><p>Sat Apr 24: Panorama Jazz Band 6pm, Shotgun Jazz Band 10pm, Late set: Jumbo Shrimp 1am</p>"
    "<p>Tue Apr 27: Washboard Chaz (time TBA)</p></body></html>")
idx["ai:https://www.spottedcatmusicclub.com/calendar"] = "ai_cat.json"
with open(os.path.join(D, "ai_cat.json"), "w") as f:
    json.dump(ai_reply([
        {"artist": "Panorama Jazz Band", "date": "2027-04-24", "start": "18:00", "end": None, "price": None, "sold_out": False, "ticket_url": None},
        {"artist": "Shotgun Jazz Band", "date": "2027-04-24", "start": "22:00", "end": None, "price": None, "sold_out": False, "ticket_url": None},
        {"artist": "Jumbo Shrimp", "date": "2027-04-24", "start": "01:00", "end": "03:00", "price": None, "sold_out": False, "ticket_url": None},
        {"artist": "Washboard Chaz", "date": "2027-04-27", "start": None, "end": None, "price": None, "sold_out": False, "ticket_url": None}]), f)

# Republic: list page linking to its own event pages, each with event data
put("https://republicnola.com/calendar/upcoming-shows/", "repub.html",
    '<a href="https://republicnola.com/event/rebirth-soul-rebels/">Rebirth &amp; Soul Rebels</a>')
put("https://republicnola.com/event/rebirth-soul-rebels/", "repub_1.html",
    ld(ev("Rebirth &amp; Soul Rebels", "2027-04-23T23:00:00-05:00", "2027-04-24T02:00:00-05:00", 35, loc="Republic NOLA",
          url="https://www.tixr.com/groups/republic/events/rebirth-soul-rebels-1")
       | {"performer": [{"@type": "MusicGroup", "name": "The Soul Rebels", "url": "https://lapsed.test/"},
                        {"@type": "MusicGroup", "name": "Rebirth Brass Band", "url": "https://rebirth.test/",
                         "sameAs": ["https://www.facebook.com/rebirth", "https://rebirthbrass.bandcamp.com"]}]}))

with open(os.path.join(D, "index.json"), "w") as f:
    json.dump(idx, f, indent=1)
print(len(idx), "fixtures total")


# ---- watchlist (round 3) ----
watch_cfg = {"artists": [
    {"name": "Galactic", "site": "https://galactic.test/", "merch": "", "bandcamp": ""},
    {"name": "Quiet Band", "site": "https://quiet.test/", "merch": "", "bandcamp": ""}],
  "promoters": [
    {"name": "Test Promoter", "url": "https://promo.test/tag/jazz-fest/", "follow": "promo\\.test/news/.*jazz-fest", "max_follow": 3}]}
with open(os.path.join(os.path.dirname(D), "cfg", "artists.json"), "w") as f:
    json.dump(watch_cfg, f, indent=1)
# artist homepage links to its tour page, which mentions New Orleans
put("https://galactic.test/", "galactic_home.html",
    '<a href="/about">About</a><a href="/tour">Tour</a><a href="https://www.instagram.com/galactic">Instagram</a>'
    '<a href="https://shop.galactic.test/collections/all">Merch</a><a href="https://galactic.bandcamp.com/album/x">Music</a>'
    '<p>Funk from New Orleans</p>')
put("https://galactic.test/tour", "galactic_tour.html",
    "<li>Apr 24, 2027 - Tipitina's - New Orleans, LA</li><li>May 1, 2027 - Cafe Istanbul - New Orleans, LA</li>"
    "<li>May 9, 2027 - Red Rocks - Morrison, CO</li>")
idx["ai:https://galactic.test/"] = "ai_none.json"
idx["ai:https://galactic.test/tour"] = "ai_galactic.json"
with open(os.path.join(D, "ai_none.json"), "w") as f:
    json.dump(ai_reply([]), f)
with open(os.path.join(D, "ai_galactic.json"), "w") as f:
    json.dump(ai_reply([
        {"artist": "Galactic", "venue": "Tipitina's", "date": "2027-04-24", "start": "02:00", "end": None, "price": None, "sold_out": False, "ticket_url": None},
        {"artist": "Galactic", "venue": "Cafe Istanbul", "date": "2027-05-01", "start": "22:00", "end": None, "price": None, "sold_out": False, "ticket_url": None}]), f)
# artist with no New Orleans dates: never sent to the AI (no fixture needed)
put("https://quiet.test/", "quiet_home.html", '<a href="/shows">Shows</a>')
put("https://quiet.test/shows", "quiet_shows.html", "<li>May 2, 2027 - Fillmore - Denver, CO</li>")
# promoter tag page linking to two articles; one this year, one old
put("https://promo.test/tag/jazz-fest/", "promo_tag.html",
    '<a href="https://promo.test/news/jazz-fest-2027-superjam">Superjam</a>'
    '<a href="https://promo.test/news/jazz-fest-2026-recap">Recap</a><a href="https://promo.test/shop">Shop</a>')
put("https://promo.test/news/jazz-fest-2027-superjam", "promo_a1.html",
    "<p>Published Dec 10, 2026. New Orleans superjam: Thursday, April 29 at the Joy Theater, 10pm, $45.</p>")
put("https://promo.test/news/jazz-fest-2026-recap", "promo_a2.html",
    "<p>Published May 5, 2026. Recap of New Orleans late nights: Thursday, April 30 at Tipitina's.</p>")
idx["ai:https://promo.test/tag/jazz-fest/"] = "ai_none.json"
idx["ai:https://promo.test/news/jazz-fest-2027-superjam"] = "ai_promo.json"
idx["ai:https://promo.test/news/jazz-fest-2026-recap"] = "ai_none.json"
with open(os.path.join(D, "ai_promo.json"), "w") as f:
    json.dump(ai_reply([{"artist": "Crescent City Superjam", "venue": "The Joy Theater", "date": "2027-04-29", "start": "22:00",
                         "end": None, "price": "$45", "sold_out": False, "ticket_url": None}]), f)

with open(os.path.join(D, "index.json"), "w") as f:
    json.dump(idx, f, indent=1)
print(len(idx), "fixtures total (with watchlist)")
