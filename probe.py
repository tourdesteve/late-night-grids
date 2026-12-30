import sys,json
sys.path.insert(0,"collector")
import collect as c
cfg=c.load("config.json"); V=c.load("venues.json")["venues"]; ids=("tips","chick","wolf","hob","joy","fill","snug","saen")
W=[v for v in V if v["id"] in ids]; o="collector/out"; live={s["id"]:s for s in json.load(open(o+"/shows.json"))["shows"] if s["venue"] in ids}
fx=c.Fetcher(); h={}; raw=c.collect(cfg,W,[],fx,h)
shows,rev,off=c.build(raw,cfg,V); auto=len(shows); shows=c.apply_overrides(shows,cfg,"collector/overrides.csv")
gone=c.assign_ids(shows,off,cfg,V,h,o); kept,gone=c.keep_unread(shows,gone,cfg,h,o,"collector/overrides.csv")
c.write_out(shows,rev,cfg,V,[],o,gone=gone,kept=kept,health=h)
new={s["id"]:s for s in json.load(open(o+"/shows.json"))["shows"] if s["venue"] in ids}
print("HEALTH",{k:(v["listings"],v["errors"],v.get("setup")) for k,v in h.items()})
print("TOTAL live",len(live),"new",len(new),"auto",auto,"requests",len(fx.cache))
print("LOST",[live[i]["artist"] for i in live if i not in new]); print("ADDED",[(s["venue"],s["day"],s["artist"]) for i,s in new.items() if i not in live])
print("GONE",[(g["venue"],g["artist"],g["why"]) for g in gone if g["venue"] in ids and g["id"] in live])
for i in live:
    if i in new:
        d={k:(live[i][k],new[i][k]) for k in("artist","day","start","price","status","tickets","review") if live[i][k]!=new[i][k]}
        if d: print("DIFF",json.dumps(d))
json.dump([s for s in new.values()],sys.stdout); print("\nEND")
