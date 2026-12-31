import json, re, os, concurrent.futures as cf, sys
sys.path.insert(0,'.'); from crawl_get import get
from filter_util import strip
BASE='https://sourcify.dev/server/v2'
res=json.load(open('./filtered2.json'))
sel=[r for r in res if r['flags']==['dex/oracle'] and not r['famous']]
os.makedirs('./src',exist_ok=True)
DEXCALL=re.compile(r'\.(createPair|swapExact\w*|swapTokens\w*|addLiquidity\w*|getReserves|latestRoundData|latestAnswer|getPair|WETH|factory|sync|skim|getAmountsOut|getAmountsIn)\s*\(')
def chk(x):
    p=f"./src/{x['chain']}_{x['address']}.json"
    if os.path.exists(p): d=json.load(open(p))
    else:
        d=get(f"{BASE}/contract/{x['chain']}/{x['address']}?fields=sources"); json.dump(d,open(p,'w'))
    code=strip('\n'.join(v.get('content','') for v in (d.get('sources') or {}).values()))
    x['dexcall']=bool(DEXCALL.search(code))
    return x
with cf.ThreadPoolExecutor(8) as ex: out=list(ex.map(chk,sel))
ok=[r for r in out if not r['dexcall']]
seen=set(); u=[]
for r in ok:
    if r['h'] in seen: continue
    seen.add(r['h']); u.append(r)
print(len(sel),'no dex call',len(ok),'unique',len(u))
json.dump(u,open('./uniq_dexname.json','w'),indent=1)
for r in sorted(u,key=lambda r:-len(r['feats'])):
    print(r['chain'],r['address'],r['name'],r['compiler'][:6],r['n_sources'],r['src_len'],','.join(r['feats']))
