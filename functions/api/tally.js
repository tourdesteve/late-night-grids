// Anonymous usage counts. Each row is only "this day, this thing, this many times".
// Never store an IP address, a device, a cookie, a time of day or anything that ties two taps
// together. Needs the D1 binding DB (see README); without it, counts are quietly ignored.
const OK = {
  from: /^[a-z0-9][a-z0-9-]{0,23}$/, // where an opening came from: ?from=<this>
  save: /^s-[0-9a-f]{6,16}$/, unsave: /^s-[0-9a-f]{6,16}$/, ticket: /^s-[0-9a-f]{6,16}$/, // show ids
  poster: /^(made|shared|saved)$/,
};
const TABLE = "CREATE TABLE IF NOT EXISTS tally (day TEXT NOT NULL, what TEXT NOT NULL, item TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (day, what, item)) WITHOUT ROWID";
const ADD = `INSERT INTO tally (day, what, item, n)
  SELECT ?1, json_extract(value, '$[0]'), json_extract(value, '$[1]'), 1 FROM json_each(?2) WHERE true
  ON CONFLICT (day, what, item) DO UPDATE SET n = n + 1`;
export const nolaDay = (t = Date.now()) => new Intl.DateTimeFormat("en-CA", { timeZone: "America/Chicago" }).format(t);

export function clean(list) {
  if (!Array.isArray(list)) return [];
  const good = list.slice(0, 50).filter(e => Array.isArray(e) && e.length === 2 && Object.hasOwn(OK, e[0]) && typeof e[1] === "string" && OK[e[0]].test(e[1]));
  return [...new Set(good.map(e => JSON.stringify(e)))].map(x => JSON.parse(x));
}

export async function onRequestPost({ request, env }) {
  const done = new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
  // only from the app's own pages
  if (request.headers.get("Origin") !== new URL(request.url).origin) return new Response(null, { status: 403 });
  if (+request.headers.get("Content-Length") > 4096) return new Response(null, { status: 413 });
  let list;
  try { const body = await request.text(); if (body.length > 4096) throw 0; list = clean(JSON.parse(body)); } catch (e) { return new Response(null, { status: 400 }); }
  if (!env.DB || !list.length) return done;
  const add = () => env.DB.prepare(ADD).bind(nolaDay(), JSON.stringify(list)).run();
  try {
    try { await add(); } catch (e) {
      if (!/no such table/i.test(String(e))) throw e;
      await env.DB.prepare(TABLE).run(); await add();
    }
  } catch (e) { console.error("tally", String(e)); } // a lost count must never bother a fan
  return done;
}
