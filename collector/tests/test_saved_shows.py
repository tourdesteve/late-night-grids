"""Checks that a saved show keeps its id when its listing changes, and that ticket
statuses are read correctly:  python3 collector/tests/test_saved_shows.py"""
import os, sys, tempfile, unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import collect as c

c.CONF = os.path.join(HERE, "cfg")
CFG, VENUES = c.load("config.json"), c.load("venues.json")["venues"]
TZ = ZoneInfo("America/Chicago")
OK = {v["id"]: {"listings": 5, "errors": []} for v in VENUES}


def item(artist="Galactic", start="2027-04-23T22:00", venue="tips", source="venue", **kw):
    when = datetime.fromisoformat(start)
    return dict(dict(artist=artist, start=when.replace(tzinfo=TZ) if "T" in start else when.date(), end=None, price="", status="",
                     tickets="", venue_hint="", source=source, url="", venue=venue), **kw)


class SavedShows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_once(self, *items, health=OK):
        shows, self.review, off = c.build(list(items), CFG, VENUES)
        self.gone = c.assign_ids(shows, off, CFG, VENUES, health, self.tmp.name)
        return shows

    def test_new_name_keeps_id_and_old_key(self):
        a, = self.run_once(item())
        b, = self.run_once(item("Galactic with Special Guests"))
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(b["was"], ["w1-fri|tips||galactic"])
        d, = self.run_once(item("Galactic with Special Guests"))
        self.assertEqual((d["id"], d["was"]), (b["id"], b["was"]))

    def test_new_time_keeps_id(self):
        a, = self.run_once(item())
        b, = self.run_once(item(start="2027-04-24T02:00"))
        self.assertEqual(a["id"], b["id"])

    def test_new_venue_keeps_id_only_if_old_venue_was_read(self):
        a, = self.run_once(item())
        blocked = dict(OK, tips={"listings": 0, "errors": ["403"]})
        b, = self.run_once(item(venue="maple"), health=blocked)
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual([g["why"] for g in self.gone], ["unchecked"])
        self.setUp()
        a, = self.run_once(item())
        b, = self.run_once(item(venue="maple"))
        self.assertEqual((a["id"], self.gone), (b["id"], []))

    def test_early_and_late_shows_stay_apart(self):
        a = {s["s"]: s["id"] for s in self.run_once(item(start="2027-04-23T19:00"), item(start="2027-04-24T00:30"))}
        self.assertEqual(len(set(a.values())), 2)
        b, = self.run_once(item(start="2027-04-24T01:00"))
        self.assertEqual(b["id"], a[24 * 60 + 30])

    def test_different_band_is_a_different_show(self):
        a, = self.run_once(item())
        b, = self.run_once(item("Rebirth Brass Band"))
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual([(g["id"], g["why"]) for g in self.gone], [(a["id"], "unlisted")])

    def test_show_comes_back_with_same_id(self):
        a, = self.run_once(item())
        self.run_once()
        b, = self.run_once(item())
        self.assertEqual((a["id"], self.gone), (b["id"], []))

    def test_two_listings_that_merge(self):
        a = self.run_once(item("Galactic"), item("Dumpstaphunk Funk Party"))
        b = self.run_once(item("Galactic and Dumpstaphunk Funk Party"))
        self.assertEqual(self.gone, [])
        self.assertTrue({s["id"] for s in a} <= {b[0]["id"], *b[0]["was"]})

    def test_canceled_every_way(self):
        ways = [item(off="cancelled"), item("CANCELED: Galactic"), item("Galactic - Cancelled"), item("Galactic (CANCELLED)"), item("CANCELED Galactic"), item("Galactic CANCELED"),
                item("CANCELED - Galactic", start="2027-04-23")]
        for w in ways:
            self.setUp()
            a, = self.run_once(item(start="2027-04-24T01:00") if w["start"] == ways[-1]["start"] else item())
            self.assertEqual(self.run_once(w), [], w["artist"])
            self.assertEqual([(g["id"], g["why"]) for g in self.gone], [(a["id"], "cancelled")], w["artist"])
            self.run_once()  # the venue then deletes the listing
            self.assertEqual(self.gone[0]["why"], "cancelled")

    def test_cancellation_beats_a_stale_source_and_is_flagged(self):
        self.run_once(item())
        self.assertEqual(self.run_once(item(), item(source="ticketing", off="cancelled")), [])
        self.assertIn("still listed by venue", self.review[0]["reasons"][0])

    def test_names_that_only_mention_canceled(self):
        for name in ("The Cancelled Flights Band", "Canceled Band", "Postponed Dreams"):
            self.setUp()
            s, = self.run_once(item(name))
            self.assertEqual(s["artist"], name)


class TicketStatus(unittest.TestCase):
    now = datetime(2027, 1, 10, 12, tzinfo=TZ)

    def tm(self, code, **public):
        return c.ticketmaster_status({"dates": {"status": {"code": code}}, "sales": {"public": public}}, self.now)

    def test_offsale_is_never_sold_out(self):
        self.assertEqual(self.tm("onsale"), ("", ""))
        self.assertEqual(self.tm("offsale", startDateTime="2027-01-15T16:00:00Z"), ("soon", "2027-01-15T10:00:00-06:00"))
        self.assertEqual(self.tm("offsale", startTBD=True), ("soon", ""))
        self.assertEqual(self.tm("offsale", startDateTime="2026-12-01T16:00:00Z", endDateTime="2027-01-01T16:00:00Z"), ("ended", ""))
        self.assertEqual(self.tm("offsale"), ("check", ""))

    def test_one_sold_out_tier(self):
        sold, open_ = {"availability": "https://schema.org/SoldOut"}, {"availability": "https://schema.org/InStock"}
        self.assertEqual(c.offer_info([sold, open_])[1], "")
        self.assertEqual(c.offer_info([sold, sold])[1], "sold")
        self.assertEqual(c.offer_info(None)[1], "")

    def test_both_spellings_from_ticketmaster(self):
        class Feed:
            def json(self, url):
                return {"_embedded": {"events": [
                    {"name": code, "dates": {"start": {"localDate": "2027-04-23", "localTime": "21:00:00"}, "status": {"code": code}}}
                    for code in ("cancelled", "canceled", "postponed", "rescheduled", "onsale")]}}
        os.environ["TICKETMASTER_API_KEY"] = "t"
        got = c.read_ticketmaster({"venue_id": "x"}, Feed(), TZ, CFG)
        self.assertEqual([g["off"] for g in got], ["cancelled", "cancelled", "postponed", "", ""])


if __name__ == "__main__":
    unittest.main()
