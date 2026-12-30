import sys,json,re,collections
sys.path.insert(0,"collector")
import collect as c
from datetime import datetime
cfg=c.load("config.json"); V=c.load("venues.json")["venues"]
W=[v for v in V if v["id"] in("tips","chick","wolf","hob","joy","fill","snug","civic","saen")]
fx=c.Fetcher(); h={}
raw=c.collect(cfg,W,[],fx,h)
print("HEALTH",json.dumps(h))
print("STATUS",collections.Counter((r["venue"],r["status"],r.get("off","")) for r in raw))
for r in raw:
    if r["status"] or r.get("off"): print("ODD",r["venue"],r["artist"],r["start"],r["status"],r["on_sale"],r["off"])
for u,b in fx.cache.items():
    if "livenation" in u:
        d="".join(json.loads(x) for x in c.NEXT_DATA.findall(b)); print("CODES",u[-40:],collections.Counter(re.findall(r'"status_code":"(\w+)',d)),re.findall(r'"totalPages":\d+',d)[:1])
        ld=re.findall(r'"name":"([^"]*(?:Jammy|Horns|River Eckert|Radiators|Sylvan)[^"]*)"',b+d); print("  names",sorted(set(ld))[:8])
json.dump([{**r,"start":r["start"].isoformat() if r["start"] else None,"end":r["end"].isoformat() if r.get("end") else None} for r in raw],open("/tmp/raw.json","w"))
shows,review,off=c.build(raw,cfg,V)
print("RAWSTART")
for s in sorted(shows,key=lambda s:(s["venue"],s["night"],s["s"])): print("SHOW",json.dumps({k:s.get(k) for k in("venue","night","s","artist","status","price","tickets","page","reasons")}))
