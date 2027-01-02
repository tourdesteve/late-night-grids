// The owner's private page of usage counts, at /stats. Asks for the password kept in the
// Cloudflare secret STATS_PASSWORD (any user name works). With no password set it stays shut.
import { nolaDay } from "./api/tally.js";

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const HEAD = { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", "X-Robots-Tag": "noindex", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer" };
const SOURCES = { instagram: "Instagram link", "ig-story": "Instagram story", poster: "Poster scan code", "home-screen": "Home Screen app", "shared-plan": "A plan or poster a fan shared", "shared-show": "A show a fan shared", other: "Typed in, bookmarked or unknown" };
const LINKS = [["Instagram profile", "instagram"], ["Instagram stories", "ig-story"], ["Poster scan code", "poster"]];
const RANGES = [["7", "7 days"], ["30", "30 days"], ["all", "All time"]];

async function same(a, b) { // compares hashes, so timing says nothing about the password
  const h = async x => new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(x)));
  const [x, y] = await Promise.all([h(a), h(b)]);
  return x.reduce((d, v, i) => d | (v ^ y[i]), 0) === 0;
}
async function allowed(request, password) {
  const m = /^Basic (.+)$/i.exec(request.headers.get("Authorization") || "");
  if (!m) return false;
  try {
    const t = new TextDecoder().decode(Uint8Array.from(atob(m[1]), c => c.charCodeAt(0)));
    return await same(t.slice(t.indexOf(":") + 1), password);
  } catch (e) { return false; }
}
const page = (body, status = 200, more = {}) => new Response(`<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>Late Night Grids counts</title><style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#0E2B24;color:#F4E8CC;font:16px/1.45 system-ui,sans-serif}main{max-width:760px;margin:auto;padding:24px 16px 48px}
h1{font-size:26px;margin:0}h2{font-size:20px;margin:32px 0 8px}p{margin:8px 0}.m{color:#A9C4B6;font-size:14px}a{color:#FFA544}
nav{display:flex;gap:8px;margin:16px 0}nav a,button{display:inline-block;min-height:44px;padding:10px 14px;border:2px solid #F4E8CC;color:#F4E8CC;background:none;text-decoration:none;font:600 14px/20px system-ui,sans-serif;cursor:pointer}nav a[aria-current]{background:#F4E8CC;color:#0E2B24}
:focus-visible{outline:3px solid #FFA544;outline-offset:2px}
dl{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:0}dl div{border:1px solid #5d7a6e;padding:12px;display:flex;flex-direction:column-reverse;justify-content:flex-end}dt{font-size:14px;color:#A9C4B6}dd{margin:0;font-size:34px;font-weight:600;line-height:1.1}@media(max-width:560px){dl{grid-template-columns:1fr 1fr}}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:8px 8px 8px 0;border-bottom:1px solid #35564a;vertical-align:top}th{font-size:14px;color:#A9C4B6}.n{text-align:right;font-variant-numeric:tabular-nums;padding-right:0;padding-left:12px}td small{display:block;color:#A9C4B6;font-size:14px}code{font-size:14px;overflow-wrap:anywhere}
</style></head><body><main>${body}</main></body></html>`, { status, headers: { ...HEAD, ...more } });

const table = (heads, rows, empty) => rows.length
  ? `<table><thead><tr>${heads.map((h, i) => `<th scope="col"${i ? ' class="n"' : ""}>${h}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr>${r.map((c, i) => `<td${i ? ' class="n"' : ""}>${i ? Number(c).toLocaleString("en-US") : c}</td>`).join("")}</tr>`).join("")}</tbody></table>`
  : `<p class="m">${empty}</p>`;

export async function onRequestGet({ request, env }) {
  if (!env.STATS_PASSWORD) return page("<h1>Not set up yet</h1><p>Add the STATS_PASSWORD secret in Cloudflare, then publish again.</p>", 503);
  if (!await allowed(request, env.STATS_PASSWORD)) return page("<h1>Password needed</h1>", 401, { "WWW-Authenticate": 'Basic realm="Late Night Grids counts", charset="UTF-8"' });
  if (!env.DB) return page("<h1>Almost there</h1><p>The password works, but the database isn't connected. Add the D1 binding named DB in Cloudflare, then publish again.</p>", 503);

  const pick = new URL(request.url).searchParams.get("days"), range = RANGES.some(r => r[0] === pick) ? pick : "30";
  // noon UTC keeps the day count right across the clock changes
  const since = range === "all" ? "" : new Date(Date.parse(nolaDay() + "T12:00:00Z") - (range - 1) * 864e5).toISOString().slice(0, 10);
  let sums = [], days = [];
  try {
    const [a, b] = await env.DB.batch([
      env.DB.prepare("SELECT what, item, SUM(n) AS n FROM tally WHERE day >= ?1 GROUP BY what, item").bind(since),
      env.DB.prepare("SELECT day, what, SUM(n) AS n FROM tally WHERE day >= ?1 GROUP BY day, what ORDER BY day DESC").bind(since)]);
    sums = a.results; days = b.results;
  } catch (e) { if (!/no such table/i.test(String(e))) { console.error("stats", String(e)); return page("<h1>The counts couldn't load</h1><p>Try again in a minute.</p>", 500); } }

  const get = (w, i) => (sums.find(r => r.what === w && r.item === i) || {}).n || 0;
  const total = w => sums.filter(r => r.what === w).reduce((t, r) => t + r.n, 0);
  let list = {};
  try { list = await (await env.ASSETS.fetch(new URL("/shows.json", request.url))).json(); } catch (e) { /* names fall back below */ }
  const names = {}, venue = Object.fromEntries((list.venues || []).map(v => [v.id, v.name])), night = Object.fromEntries((list.days || []).map(d => [d.id, d.date]));
  const when = d => d ? new Date(d + "T12:00:00Z").toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" }) : "";
  [...(list.gone || []), ...(list.shows || [])].forEach(s => [s.id, ...(s.was || [])].forEach(id => names[id] = s));
  // a show that was merged into another is counted under the one that is listed now
  const shows = {};
  sums.filter(r => ["save", "unsave", "ticket"].includes(r.what)).forEach(r => {
    const id = (names[r.item] || {}).id || r.item, x = shows[id] = shows[id] || { id, save: 0, unsave: 0, ticket: 0 };
    x[r.what] += r.n;
  });
  const title = id => { const s = names[id]; return s ? `${esc(s.artist)}<small>${esc(s.venue_name || venue[s.venue] || "")}, ${esc(when(night[s.day]))}</small>` : `A show no longer listed<small>${esc(id)}</small>`; };
  const top = (k, other) => Object.values(shows).filter(x => x[k]).sort((a, b) => b[k] - a[k] || b[other] - a[other]).slice(0, 25);
  const from = sums.filter(r => r.what === "from").sort((a, b) => b.n - a.n);
  const byDay = [...new Set(days.map(r => r.day))], on = (d, w) => (days.find(r => r.day === d && r.what === w) || {}).n || 0;
  const home = new URL(request.url).origin;

  return page(`<h1>Late Night Grids counts</h1><p class="m">Totals only. Nothing here says who did what. New Orleans days.</p>
<nav aria-label="Dates">${RANGES.map(([v, t]) => `<a href="?days=${v}"${v === range ? ' aria-current="page"' : ""}>${t}</a>`).join("")}</nav>
<dl>${[["Times opened", total("from")], ["Shows saved", total("save")], ["Ticket links tapped", total("ticket")], ["Posters made", get("poster", "made")]].map(([t, n]) => `<div><dt>${t}</dt><dd>${n.toLocaleString("en-US")}</dd></div>`).join("")}</dl>
<h2>Where people came from</h2>${table(["Source", "Times opened"], from.slice(0, 40).map(r => [esc(Object.hasOwn(SOURCES, r.item) ? SOURCES[r.item] : r.item), r.n]), "Nobody counted yet.")}
<h2>Most saved shows</h2>${table(["Show", "Saved", "Removed"], top("save", "ticket").map(x => [title(x.id), x.save, x.unsave]), "No saves counted yet.")}
<h2>Most tapped ticket links</h2>${table(["Show", "Taps"], top("ticket", "save").map(x => [title(x.id), x.ticket]), "No ticket taps counted yet.")}
<h2>Posters</h2>${table(["", "Times"], [["Made", get("poster", "made")], ["Shared", get("poster", "shared")], ["Saved as a picture", get("poster", "saved")]])}
<h2>Day by day</h2>${table(["Day", "Opened", "Saved", "Tickets", "Posters"], byDay.slice(0, 60).map(d => [esc(when(d)), on(d, "from"), on(d, "save"), on(d, "ticket"), on(d, "poster")]), "Nothing counted yet.")}
<p class="m">Posters here adds up made, shared and saved.</p>
<h2>Links to use</h2><p>Use these so each place gets its own line above. For one post or flyer of its own, change the last word, such as <code>?from=ig-first-post</code> (small letters, numbers and dashes).</p>
${LINKS.map(([t, s]) => `<p>${t}<br><code>${esc(home)}/?from=${s}</code></p>`).join("")}
<h2>Your own taps</h2><p id="me">Your own visits are counted too, unless you turn that off in each browser you use.</p><button id="b" type="button" aria-describedby="me">Don't count this browser</button><p role="status" id="s" class="m"></p>
<script>{const b=document.getElementById("b"),k="lng-uncounted",on=()=>localStorage.getItem(k)==="1",show=()=>b.textContent=on()?"Count this browser again":"Don't count this browser";show();
b.onclick=()=>{on()?localStorage.removeItem(k):localStorage.setItem(k,"1");show();document.getElementById("s").textContent=on()?"This browser is no longer counted.":"This browser is counted again."}}</script>`);
}
