"""Checks that each show gets its own ticket link, price and on-sale time, and never
another show's:  python3 collector/tests/test_tickets.py"""
import json, unittest
from datetime import date, datetime, timedelta

from test_saved_shows import CFG, TZ, c, item

CAL = "https://republicnola.com/calendar/upcoming-shows/"
TIXR = "https://www.tixr.com/groups/republic/events/"
SHOW = "https://republicnola.com/event/"


class Pages:
    """Stands in for the collector's page fetcher."""
    fixtures = None

    def __init__(self, pages):
        self.pages = pages

    def get(self, u):
        if u not in self.pages:
            raise IOError("404")
        return self.pages[u]

    render = get

    def cached(self, u):
        return self.pages.get(u)


def fill(pages, *items, url=CAL):
    c.add_ticket_links(list(items), {"url": url}, Pages(pages), TZ, CFG)
    return items


def on(artist, start, url=CAL):
    return item(artist, start, "repub", url=url)


class Tickets(unittest.TestCase):
    def test_calendar_page_to_show_page_to_seller(self):
        cal = (f'<a href="{SHOW}voodoo-dead-12/">Voodoo Dead</a><a href="{TIXR}voodoo-dead-217449">Buy</a>'
               f'<a href="{SHOW}dead-feat-6/">Dead Feat</a><a href="{TIXR}dead-feat-217452">Buy</a>')
        page = f'<h1>Voodoo Dead</h1><p>Saturday, April 24, 2027</p><p>GA</p><p>$52.50</p><a href="{TIXR}voodoo-dead-217449?utm=x">Buy Tickets</a>'
        a, b = fill({CAL: cal, SHOW + "voodoo-dead-12/": page}, on("Voodoo Dead", "2027-04-24T22:00"), on("Dead Feat", "2027-04-29T22:00"))
        self.assertEqual((a["tickets"], a["price"], a["page"]), (TIXR + "voodoo-dead-217449?utm=x", "$52.50", SHOW + "voodoo-dead-12/"))
        self.assertEqual((b["tickets"], b["price"]), (TIXR + "dead-feat-217452", ""))  # its own page failed to load

    def test_wrong_night_is_not_linked(self):
        two = f'<a href="{SHOW}galactic-1/">Galactic</a><a href="{TIXR}galactic-1">Buy</a><a href="{TIXR}galactic-2">Buy</a>'
        a, = fill({CAL: two, SHOW + "galactic-1/": f'April 23, 2027 <a href="{TIXR}galactic-1">Buy</a>'}, on("Galactic", "2027-04-24T22:00"))
        self.assertEqual(a["tickets"], "")

    def test_after_midnight_uses_the_night_it_is_billed(self):
        a, = fill({CAL: f'<a href="{SHOW}galactic-1/">Galactic</a>', SHOW + "galactic-1/": f'Fri April 23 <a href="{TIXR}galactic-1">Buy</a>'},
                  on("Galactic", "2027-04-24T01:00"))
        self.assertEqual(a["tickets"], TIXR + "galactic-1")

    def test_show_page_with_one_seller_link_or_several(self):
        u, tm = "https://orpheumnola.com/event/mmw/", "https://www.ticketmaster.com/event/1B006548C1E7992C"
        one = f'<a href="{tm}">NOW!</a><a href="{tm}">Buy Tickets Now</a><a href="https://www.livenation.com">Live Nation</a>'
        self.assertEqual(fill({u: one}, on("Medeski Martin & Wood", "2027-04-23T21:00", u))[0]["tickets"], tm)
        several = one + '<a href="https://www.ticketmaster.com/event/AAAA">Another show</a>'
        self.assertEqual(fill({u: several}, on("Medeski Martin & Wood", "2027-04-23T21:00", u))[0]["tickets"], "")

    def test_only_event_pages_count_as_sellers(self):
        for u in ("https://www.ticketmaster.com/event/1B00", "https://www.ticketmaster.com/galactic-new-orleans/event/1B00", "https://www.ticketweb.com/event/a-b-tickets/1001",
                  "https://www.etix.com/ticket/p/111", "https://www.axs.com/events/1735358/voodoo-dead-tickets", TIXR + "x-1"):
            self.assertTrue(c.is_seller(u), u)
        for u in ("https://www.livenation.com", "https://www.ticketmaster.com/the-howlin-wolf-tickets/venue/221728", "https://notticketmaster.com/event/1",
                  "https://evil.test/https://www.tixr.com/groups/a/events/b", "https://www.tixr.com/groups/republic", "", None):
            self.assertFalse(c.is_seller(u), u)

    def test_prices(self):
        for text, want in (("GA\n$52.50", "$52.50"), ("Tickets: $20 advance, $25 day of show", "$20"), ("$20 at the door", "$20 at the door"),
                           ("VIP table\n$500", ""), ("Bottle service $250", ""), ("Save $10 on drinks", ""), ("Raised $25,000", ""), ("$1 from every ticket sold goes to Eddie's Hugs.", ""),
                           ("$10 of each ticket is donated", ""), ("no price", "")):
            self.assertEqual(c.page_price(text), want, text)

    def test_on_sale_time(self):
        opens = (datetime.now(TZ) + timedelta(days=9)).replace(microsecond=0)
        self.assertEqual(c.offer_info({"price": 40, "validFrom": opens.isoformat()})[1::2], ("soon", opens.isoformat()))
        self.assertEqual(c.offer_info({"price": 40, "validFrom": "2026-01-01T10:00:00-06:00"})[1], "")
        self.assertEqual(c.offer_info([{"price": 40, "validFrom": opens.isoformat()}, {"price": 50}])[1], "")
        ev = {"dates": {"status": {"code": "onsale"}}, "sales": {"public": {"startDateTime": opens.isoformat()}}}
        self.assertEqual(c.ticketmaster_status(ev, datetime.now(TZ))[0], "soon")
        row = {"artist": "A", "date": "2027-04-23", "start": "22:00", "on_sale": opens.strftime("%Y-%m-%dT%H:%M")}
        self.assertEqual(c.rows_to_listings([row], "https://x.test/", "venue", TZ, CFG)[0]["status"], "soon")

    def test_ai_link_must_be_on_the_page(self):
        rows = [{"ticket_url": "https://www.etix.com/ticket/p/111"}, {"ticket_url": "https://www.etix.com/ticket/p/999"}]
        self.assertEqual([r["ticket_url"] for r in c.real_links(rows, "Tickets <https://www.etix.com/ticket/p/111>")], ["https://www.etix.com/ticket/p/111", None])

    def test_page_text_keeps_ticket_links(self):
        got = c.page_text(f'<p><b>Galactic</b> <a href="{TIXR}galactic-1?a=1&amp;b=2">Buy</a> <a href="/about">About</a></p>', CAL)
        self.assertEqual(got, f"Galactic Buy <{TIXR}galactic-1?a=1&b=2> About")

    def test_old_homepage_post_is_not_this_years_show(self):
        post = "virtual insanity is coming to New Orleans during Jazzfest late night on Apr 30th at @thehowlinwolfnola"
        self.assertFalse(c.confirms_year(post, "2027-04-30"))
        self.assertFalse(c.confirms_year("Thu Apr 30, 2026 The Howlin' Wolf", "2027-04-30"))
        for t in ("Fri Apr 30 New Orleans", "April 30, 2027", "Friday, April 30th", "4/30/27"):
            self.assertTrue(c.confirms_year(t, "2027-04-30"), t)

    def test_merge_keeps_the_seller_link(self):
        venue = item("Galactic", tickets="", page="https://tipitinas.com/galactic", price="$45")
        band = item("Galactic", source="artist", tickets=TIXR + "galactic-1")
        shows, _, _ = c.build([venue, band], CFG, __import__("test_saved_shows").VENUES)
        self.assertEqual((len(shows), shows[0]["tickets"], shows[0]["page"], shows[0]["price"]), (1, TIXR + "galactic-1", "https://tipitinas.com/galactic", "$45"))


if __name__ == "__main__":
    unittest.main()
