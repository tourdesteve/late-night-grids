import re,json,time,urllib.request,urllib.error
from collect import UA
def get(u):
    time.sleep(1.1)
    try:
        with urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":UA,"Accept":"text/html,application/json"}),timeout=20) as r: return r.status,re.sub(r"\s+"," ",r.read().decode("utf-8","replace"))
    except urllib.error.HTTPError as e: return e.code,""
    except Exception as e: return 0,repr(e)
s,b=get("https://tipitinas.com/calendar/"); print("TIPS",s)
i=b.find("event/14454514/galactic"); print("BLOCK",b[i-300:i+6500])
for k in ("tw_soldout","radiators-20"): print("NAV",k,b.count(k))
for m in list(re.finditer(r"(?i)pagination|page-numbers|>\s*next|tw-page",b))[:6]: print("PG",b[max(0,m.start()-300):m.end()+300])
print("LINKS",len(re.findall(r"ticketweb\.com/event/[\w-]+/\d+",b)),len(set(re.findall(r"ticketweb\.com/event/[\w-]+/\d+",b))))
print("CLS",sorted(set(re.findall(r'tw-buy-tix-btn (\w+)"[^>]*>\s*([^<]*?)\s*<',b))))
s,b=get("https://chickiewahwah.com/calendar/"); print("CHICK",s); i=b.find("Louisiana Calling"); print("BLOCK",b[i-700:i+2600])
print("CLS",sorted(set(re.findall(r'button-primary (tw_\w+)">(.{0,80}?)</a>',b)))); print("PG",[b[m.start()-100:m.end()+150] for m in list(re.finditer(r"(?i)page-numbers|pagination",b))[:3]])
print("TWURL",len(set(re.findall(r"ticketweb\.com/event/[\w-]+/\d+",b))),len(set(re.findall(r"tm-event/[^\"/]+",b))))
s,b=get("https://us.atgtickets.com/venues/saenger-theatre/whats-on/"); print("ATG",s,sorted(set(re.findall(r'href="([^"]*events/[^"]*)"',b)))[:60])
for n in("KovZpZA1nttA/the-howlin-wolf-events","rZ7HnEZ174zuz/snug-harbor-jazz-bistro-events","KovZ917AYuy/chickie-wah-wah-events"):
    s,b=get("https://www.livenation.com/venue/"+n); ld=re.findall(r'ld\+json"[^>]*>(.*?)</script>',b); print("LN",n,s,len(ld),[x[:1500] for x in ld if "Hot 8" in x][:1]); st=re.findall(r'\\"status_code\\":\\"(\w+)',b); print({x:st.count(x) for x in set(st)}); print(re.findall(r'\\"url\\":\\"(https://www\.ticket[^\\]+)',b)[:3]); 
    ds=re.findall(r'"startDate":"([^"]+)',b); print(ds[:1],ds[-1:])
