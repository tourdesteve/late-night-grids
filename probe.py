import re,json,time,urllib.request
from collect import UA
def get(u):
    time.sleep(1.2)
    try:
        with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":UA,"Accept":"text/html,application/json"}),timeout=20) as r: return r.status,r.read().decode("utf-8","replace")
    except urllib.error.HTTPError as e: return e.code,""
    except Exception as e: return 0,repr(e)
def ctx(b,w,a,z,n=1):
    for m in list(re.finditer(w,b))[:n]: print("  ~",repr(b[max(0,m.start()-a):m.end()+z]))
s,b=get("https://tipitinas.com/calendar/"); print("TIPS",s); ctx(b,"Dragon Smoke",900,1500); ctx(b,r"(?i)sold.?out",300,200,5); print("dates",sorted(set(re.findall(r"tipitinas\.com/event/\d+/[\w-]+",b)))[-12:]); print("next",re.findall(r'href="([^"]*(?:page|paged)[^"]*)"',b)[:6])
s,b=get("https://chickiewahwah.com/calendar/"); print("CHICK",s); ctx(b,"Zachary Richard",900,1300); print(len(set(re.findall(r"tm-event/[\w-]+",b))))
s,b=get("https://chickiewahwah.com/tm-event/zachary-richard/"); print("CHICKEV",s,len(b)); ctx(b,r"(?i)ticketweb\.com/event",400,300,2); ctx(b,r"May 1",200,200,2)
s,b=get("https://tipitinas.com/event/14330224/dragon-smoke/"); print("TIPEV",s,len(b)); ctx(b,r"(?i)ticketweb\.com",400,300,2); ctx(b,r"(?i)sold.?out|eventStatus",150,150,3)
s,b=get("https://www.livenation.com/venue/KovZpZAE6vtA/house-of-blues-new-orleans-events"); print("LN",s); ctx(b,r"Steel Pulse",700,1300,3); print({w:len(re.findall(w,b)) for w in("soldOut","sold_out","status_code","offsale","onsale","cancelled","canceled","is_sold")}); ctx(b,r"(?i)cancel",150,150,4)
s,b=get("https://us.atgtickets.com/events/beck/saenger-theatre/"); ctx(b,r"(?i)sold|cancel",100,120,6)
