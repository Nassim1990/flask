import json,urllib.request,gzip,sys
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,'.')
from oejd_pull import OEJD_FIR, point_in_poly, classify
def fetch(u):
    r=urllib.request.Request(u,headers={'User-Agent':'oejd/1.0'})
    raw=urllib.request.urlopen(r,timeout=90).read()
    if raw[:2]==b'\x1f\x8b': raw=gzip.decompress(raw)
    return json.loads(raw)
def one(a):
    day,h=a
    u=f"https://samples.adsbexchange.com/readsb-hist/{day.replace('-','/')}/{h:02d}0000Z.json.gz"
    try: doc=fetch(u)
    except Exception: return None
    tot=deep=0
    for ac in doc.get('aircraft',[]):
        la,lo=ac.get('lat'),ac.get('lon')
        if la is None or lo is None: continue
        if not point_in_poly(la,lo,OEJD_FIR): continue
        tot+=1
        if lo>42: deep+=1
    return tot,deep
days=['2025-01-01','2026-01-01','2026-05-01','2026-06-01','2026-07-01']
print("ALL-OPERATOR traffic inside OEJD (coverage control), 24 hourly snapshots/day\n")
print(f"{'day':12} {'all ac in FIR':>14} {'of which lon>42':>17}")
for d in days:
    with ThreadPoolExecutor(max_workers=12) as ex:
        res=[r for r in ex.map(one,[(d,h) for h in range(24)]) if r]
    print(f"{d:12} {sum(t for t,_ in res):14} {sum(x for _,x in res):17}   ({len(res)}/24 snapshots)")
