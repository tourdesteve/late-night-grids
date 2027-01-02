// The usage counter and the owner's stats page. Run: node collector/tests/test_tally.mjs
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { onRequestPost, clean, nolaDay } from "../../functions/api/tally.js";
import { onRequestGet } from "../../functions/stats.js";

const sql = new DatabaseSync(":memory:");
const stmt = (q, a = []) => ({ bind: (...b) => stmt(q, b), run: async () => sql.prepare(q).run(...a), all: async () => ({ results: sql.prepare(q).all(...a) }) });
const DB = { prepare: q => stmt(q), batch: l => Promise.all(l.map(s => s.all())) };
const shows = { days: [{ id: "w1-thu", date: "2027-04-22" }], venues: [{ id: "tip", name: "Tipitina's" }], gone: [],
  shows: [{ id: "s-aaaaaaaaaa", was: ["s-bbbbbbbbbb"], day: "w1-thu", venue: "tip", artist: "<b>Galactic</b>" }] };
const env = { DB, STATS_PASSWORD: "crawfish: étouffée", ASSETS: { fetch: async () => Response.json(shows) } };
const U = "https://latenightgrids.com";
const post = (body, e = env, origin = U) => onRequestPost({ env: e, request: new Request(U + "/api/tally", { method: "POST", headers: { Origin: origin }, body: typeof body === "string" ? body : JSON.stringify(body) }) });
const stats = (pw, e = env, q = "") => onRequestGet({ env: e, request: new Request(U + "/stats" + q, { headers: pw ? { Authorization: "Basic " + Buffer.from("steve:" + pw).toString("base64") } : {} }) });
const count = (w, i) => (sql.prepare("SELECT n FROM tally WHERE what=? AND item=?").get(w, i) || {}).n || 0;

assert.match(await (await stats("crawfish: étouffée")).text(), /Nobody counted yet/); // before the table exists
assert.equal((await post([["save", "s-aaaaaaaaaa"], ["from", "poster"]])).status, 204); // makes the table itself
await post([["save", "s-aaaaaaaaaa"], ["save", "s-aaaaaaaaaa"], ["save", "s-bbbbbbbbbb"]]); // a repeat in one message counts once
await post([["ticket", "s-aaaaaaaaaa"], ["unsave", "s-aaaaaaaaaa"], ["poster", "made"]]);
assert.equal(count("save", "s-aaaaaaaaaa"), 2);
assert.equal(count("from", "poster"), 1);

// anything else is refused or dropped
assert.deepEqual(clean([["from", "<script>"], ["toString", "x"], ["save", "Steve"], ["poster", "x"], ["from", 1], "x", null]), []);
assert.equal((await post([["from", "x"]], env, "https://elsewhere.example")).status, 403);
assert.equal((await post("nope")).status, 400);
assert.equal((await post(JSON.stringify([["from", "x".repeat(5000)]]))).status, 400);
assert.equal((await post([["from", "x"]], {})).status, 204); // not set up yet: quiet
assert.equal(count("from", "x"), 0);
// only the day, the thing and a number are kept
assert.deepEqual(sql.prepare("PRAGMA table_info(tally)").all().map(c => c.name), ["day", "what", "item", "n"]);

// the stats page is shut without the password
assert.equal((await stats()).status, 401);
assert.equal((await stats("wrong")).status, 401);
assert.equal((await stats("x", { DB })).status, 503);
const r = await stats("crawfish: étouffée"), html = await r.text();
assert.equal(r.status, 200);
assert.match(html, /&lt;b&gt;Galactic&lt;\/b&gt;<small>Tipitina&#39;s, Thu, Apr 22<\/small><\/td><td class="n">3<\/td><td class="n">1</); // the merged id counts too
assert.match(html, /Poster scan code<\/td><td class="n">1</);
// older days drop out of the 7-day view but stay in All time
sql.prepare("INSERT INTO tally VALUES ('2026-01-01','from','old-flyer',5)").run();
assert.doesNotMatch(await (await stats("crawfish: étouffée", env, "?days=7")).text(), /old-flyer/);
assert.match(await (await stats("crawfish: étouffée", env, "?days=all")).text(), /old-flyer/);
assert.equal(nolaDay(Date.parse("2027-04-30T04:30:00Z")), "2027-04-29");
console.log("usage counter: all checks passed");
