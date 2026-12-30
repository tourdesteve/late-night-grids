import re,json,time,urllib.request,urllib.error
from collect import UA
def get(u):
    time.sleep(1.1)
    try:
        with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":UA,"Accept":"text/html,application/json"}),timeout=20) as r: return r.status,re.sub(r"\s+"," ",r.read().decode("utf-8","replace"))
    except urllib.error.HTTPError as e: return e.code,""
    except Exception as e: return 0,repr(e)
L="https://www.livenation.com"
def dates(b): d=re.findall(r'"startDate":"([^"]+)',b); return len(d),d[:1],d[-1:]
s,b=get(L+"/venue/rZ7HnEZ174zuz/snug-harbor-jazz-bistro-events"); print("SNUG",s,dates(b)); print("PAGER",sorted(set(re.findall(r'href="([^"]*page=[^"]*)"',b)))[:5],[b[m.start()-60:m.end()+80] for m in list(re.finditer(r'(?i)total(_pages|Pages|_count|Count|_results)|load.?more|"offset|has_?next',b))[:8]])
s,b=get(L+"/venue/rZ7HnEZ174zuz/snug-harbor-jazz-bistro-events?page=2"); print("SNUG2",s,dates(b))
s,b=get(L+"/venue/KovZ917AYuy/chickie-wah-wah-events"); 
i=b.find('Louisiana Calling'); 
for m in re.finditer(r'\{\\"event_data_type\\"',b):
    x=b[m.start():m.start()+1400]
    if "2027-04-2" in x or "2027-05-0" in x: print("EV",{k:re.findall(r'\\"%s\\":\\"([^\\]*)'%k,x)[:1] for k in("name","url","start_date_local","start_time_local","status_code","type")})
for q in ("/search?q=Tipitina%27s","/search?query=Tipitinas","/artist/K8vZ9175Zq0/galactic-events"):
    s,b=get(L+q); print("Q",q,s,len(b),sorted(set(re.findall(r'(?:venue/|discovery_id\\":\\")[^"\\]*ipitin[^"\\]*',b)))[:5], sorted(set(re.findall(r'/artist/[^"\\]*(?:galactic|dragon-smoke|broken-bones)[^"\\]*',b)))[:5])
