import re,json,time,urllib.request,urllib.error,urllib.parse,urllib.robotparser
from collect import UA
print("UA",UA)
T="https://www.ticketweb.com"
U=[T+"/venue/tipitina-s-new-orleans-la/12711?page=2",T+"/venue/chickie-wah-wah-new-orleans-la/746974?page=2",T+"/venue/howlin-wolf-new-orleans-la/15005?page=4",T+"/venue/snug-harbor-jazz-bistro-new-orleans-la/578378?page=4",
T+"/event/galactic-tipitinas-tickets/14454504",T+"/event/moe-chickie-wah-wah-tickets/14349814",
"https://tipitinas.com/calendar/","https://chickiewahwah.com/calendar/","https://www.livenation.com/venue/KovZpZAE6vtA/house-of-blues-new-orleans-events","https://www.livenation.com/venue/KovZpa3tGe/the-joy-theater-events","https://www.livenation.com/venue/KovZ917ALJx/the-fillmore-new-orleans-events","https://www.livenation.com/venue/KovZpZA1nttA/the-howlin-wolf-events",
"https://us.atgtickets.com/venues/saenger-theatre/whats-on/","https://us.atgtickets.com/events/beck/saenger-theatre/","https://www.ticketmaster.com/the-civic-theatre-tickets-new-orleans/venue/338419"]
def get(u):
    time.sleep(1.2)
    try:
        with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":UA,"Accept":"text/html,application/json"}),timeout=20) as r: return r.status,r.read().decode("utf-8","replace")
    except urllib.error.HTTPError as e: return e.code,e.read().decode("utf-8","replace")[:300]
    except Exception as e: return 0,repr(e)
R={}
for u in U:
    h="{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(u))
    if h not in R:
        s,b=get(h+"/robots.txt"); p=None
        if s==200: p=urllib.robotparser.RobotFileParser(); p.parse(b.splitlines())
        R[h]=(s,p); print("\nROBOTS",h,s,repr(b[:700]))
    s,p=R[h]; ok=p.can_fetch(UA,u) if p else None
    if ok is False: print("\n==",u,"DISALLOWED by robots, not fetched"); continue
    s,b=get(u); lds=re.findall(r'<script[^>]*ld\+json[^>]*>(.*?)</script>',b,re.S)
    ev=[]
    def walk(x):
        if isinstance(x,list): [walk(i) for i in x]
        elif isinstance(x,dict):
            if "startDate" in x: ev.append(x)
            [walk(v) for v in x.values() if isinstance(v,(list,dict))]
    for l in lds:
        try: walk(json.loads(l))
        except Exception as e: print("bad ld",e)
    print("\n==",u,"robots",ok,"status",s,"len",len(b),"ld",len(lds),"events",len(ev))
    if s!=200 or not ev: print("  body",repr(re.sub(r"\s+"," ",b[:250])))
    for e in ev[:40]:
        if len(ev)<4 or re.search("2027-0[45]",str(e.get("startDate"))): print("  ",json.dumps({k:e.get(k) for k in("name","startDate","eventStatus","url","offers")})[:420])
    print("  words",{w:len(re.findall(w,b,re.I)) for w in("sold.?out","cancel","postpon","reschedul","off.?sale")})
