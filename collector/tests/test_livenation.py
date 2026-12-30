"""Checks that a venue's Live Nation page is read correctly when a show moves, is
canceled or drops off:  python3 collector/tests/test_livenation.py"""
import json, os, tempfile, unittest

from test_saved_shows import CFG, TZ, VENUES, c

URL = "https://www.livenation.com/venue/X/tipitinas-events"
SRC = {"type": "livenation", "url": URL}


def ev(name="Galactic", day="2027-04-24", at="21:00:00", code="onsale", n=1, **kw):
    return dict({"event_data_type": "discovery", "discovery_id": f"id{n}", "name": name, "start_date_local": day, "start_time_local": at, "status_code": code,
                 "url": f"https://www.ticketweb.com/event/show-tickets/{n}", "sales_start_datetime_utc": "2026-01-01T16:00:00Z"}, **kw)


def page(*events):
    text = 'a:["$","div",null,' + json.dumps({"events": list(events)}, separators=(",", ":")) + "]"
    cut = len(text) // 2  # the real page splits its data across script tags
    return "".join(f"<script>self.__next_f.push([1,{json.dumps(t)}])</script>" for t in (text[:cut], text[cut:]))


class Fx:
    fixtures, dated = None, set()

    def __init__(self, body):
        self.body = body

    def get(self, u):
        return self.body

    def cached(self, u):
        return self.body


class LiveNation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.venues = [dict(next(v for v in VENUES if v["id"] == "tips"), sources=[SRC, {"type": "ticketmaster", "venue_id": "X", "optional": True}])]

    def run_once(self, *events, body=None):
        self.health = {}
        cfg = dict(CFG, api_keys={})
        raw = c.collect(cfg, self.venues, [], Fx(page(*events) if body is None else body), self.health)
        shows, _, off = c.build(raw, cfg, self.venues)
        gone = c.assign_ids(shows, off, cfg, self.venues, self.health, self.tmp.name)
        kept, self.gone = c.keep_unread(shows, gone, cfg, self.health, self.tmp.name)
        c.write_out(shows, [], cfg, self.venues, [], self.tmp.name, gone=self.gone, kept=kept, health=self.health)
        with open(os.path.join(self.tmp.name, "shows.json"), encoding="utf-8") as f:
            return json.load(f)["shows"]

    def test_moved_to_a_new_time(self):
        a, = self.run_once(ev())
        b, = self.run_once(ev(at="22:30:00"))
        self.assertEqual((a["id"], a["start"], b["start"]), (b["id"], 1260, 1350))
        self.assertEqual((b["tickets"], b["review"]), ("https://www.ticketweb.com/event/show-tickets/1", []))

    def test_moved_to_another_night(self):
        self.run_once(ev())
        b, = self.run_once(ev(day="2027-04-25"))
        self.assertEqual(b["day"], "w1-sun")
        self.assertEqual([g["why"] for g in self.gone], ["unlisted"])

    def test_canceled_postponed_and_dropped(self):
        for code, why in (("cancelled", "cancelled"), ("canceled", "cancelled"), ("postponed", "postponed"), (None, "unlisted")):
            with self.subTest(code=code):
                self.setUp()
                other = ev("The Dip", "2027-04-23", n=2)
                self.assertEqual(len(self.run_once(ev(), other)), 2)
                left = self.run_once(*([ev(code=code)] if code else []), other)
                self.assertEqual([s["artist"] for s in left], ["The Dip"])
                self.assertEqual([g["why"] for g in self.gone], [why])

    def test_rescheduled_stays_and_offsale_is_not_sold_out(self):
        a, b = self.run_once(ev(code="rescheduled"), ev("The Dip", "2027-04-23", code="offsale", n=2))
        self.assertEqual({a["artist"]: a["status"], b["artist"]: b["status"]}, {"Galactic": "", "The Dip": "check"})

    def test_blocked_page_keeps_shows(self):
        self.run_once(ev())
        s, = self.run_once(body="<html>Access denied</html>")
        self.assertTrue(s["unread"])
        self.assertEqual(self.gone, [])

    def test_full_page_that_stops_before_the_fest_keeps_shows(self):
        self.run_once(ev())
        early = [ev(f"Band {i}", "2027-01-10", n=100 + i) for i in range(c.LN_PAGE)]
        s, = self.run_once(*early)
        self.assertTrue(s["unread"])
        with open(os.path.join(self.tmp.name, "shows.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["venues"][0]["calendar"], "no")

    def test_early_and_late_sets_stay_two_shows(self):
        early, late = ev(at="20:00:00"), ev(at="22:30:00", n=2)
        ids = [s["id"] for s in self.run_once(early, late)]
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual([s["id"] for s in self.run_once(early, late)], ids)

    def test_passes_are_left_out_and_long_names_trimmed(self):
        self.assertEqual(self.run_once(ev("Mt. Joy 2027 Tour - 2 Day", at="00:00:01"), ev("Fast Lane - Not A Concert Ticket", n=2)), [])
        for long, short in (("Pollo Asado - A New Orleans WEEN Tribute - The 2nd Annual Boca Phil Latenight (Late Show Thursday Night)", "Pollo Asado - A New Orleans WEEN Tribute"),
                            ("The Grammy Winning Hot 8 Brass Band", "Hot 8 Brass Band"), ("Neal Francis *Late Show*", "Neal Francis Late Show"),
                            ("Durand Jones with support from Kam Franklin's Tribute to Luther Vandross", "Durand Jones"), ("moe.", "moe."),
                            ("FiyaPowa! - Featuring Members of Dumpstaphunk & Galactic", "FiyaPowa!")):
            self.assertEqual(c.tidy_title(long), short)

    def test_optional_source_without_a_key_is_quiet(self):
        self.run_once(ev())
        self.assertNotIn("setup", self.health["tips"])


class SaengerPage(unittest.TestCase):
    def test_sold_out_and_on_sale(self):
        u = "https://us.atgtickets.com/events/beck/saenger-theatre/"

        def status(avail):
            e = {"@type": "MusicEvent", "name": "Beck", "startDate": "2027-04-30T00:30:00.000Z", "url": u, "eventStatus": "https://schema.org/EventScheduled",
                 "offers": {"@type": "Offer", "url": u + "tickets/1/", "availability": "https://schema.org/" + avail, "validFrom": "2027-04-30T00:30:00.000Z"}}
            got, = c.read_jsonld({"url": u}, Fx(f'<script type="application/ld+json">{json.dumps(e)}</script>'), TZ)
            return got["status"], got["on_sale"], got["tickets"]
        self.assertEqual(status("InStock"), ("", "", u + "tickets/1/"))  # validFrom is the show time, not an on-sale time
        self.assertEqual(status("SoldOut")[0], "sold")


if __name__ == "__main__":
    unittest.main()
