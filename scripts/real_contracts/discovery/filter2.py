import json, re, glob, hashlib, concurrent.futures as cf, sys
sys.path.insert(0,'.'); from crawl_get import get
from filter_util import pragma_ok, strip
BASE='https://sourcify.dev/server/v2'
c=[]
for f in glob.glob('./cands_*.json'): c+=json.load(open(f))
FAMOUS=re.compile(r'usd|tether|shib|pepe|link|weth|wbtc|dai|uni|doge|trump|elon|btc|eth|bnb',re.I)
def chk(x):
    d=get(f"{BASE}/contract/{x['chain']}/{x['address']}?fields=sources")
    srcs=d.get('sources') or {}
    allsrc='\n'.join(v.get('content','') for v in srcs.values())
    code=strip(allsrc)
    flags=[]
    if re.search(r'\bassembly\b',code): flags.append('assembly')
    if re.search(r'\.(call|delegatecall|staticcall)\s*[\{\(]',code): flags.append('lowlevel')
    if re.search(r'router|uniswap|pancake|\bpair|swap|oracle|aggregator|chainlink',code,re.I): flags.append('dex/oracle')
    if re.search(r'\bimport\b[^;]*\bas\b',code) : flags.append('alias-import')
    if not pragma_ok(allsrc): flags.append('pragma')
    feats=[]
    lc=code.lower()
    for k,pat in [('fee',r'fee|tax'),('burn',r'burn'),('maxwallet',r'maxwallet|max_wallet|maxholding'),('maxtx',r'maxtx|max_tx|maxtransaction|maxtransfer'),('cooldown',r'cooldown'),('mint',r'function\s+mint'),('pause',r'paused|pause\('),('blacklist',r'blacklist|blocklist|isbot|frozen|freeze'),('owner',r'onlyowner')]:
        if re.search(pat,lc): feats.append(k)
    x.update(flags=flags, feats=feats, n_sources=len(srcs), src_len=len(allsrc), famous=bool(FAMOUS.search(x.get('name') or '')),
             h=hashlib.sha1(re.sub(r'\s+','',code).encode()).hexdigest()[:10])
    return x
with cf.ThreadPoolExecutor(8) as ex: res=list(ex.map(chk,c))
json.dump(res,open('./filtered2.json','w'),indent=1)
ok=[r for r in res if not r['flags'] and not r['famous']]
seen=set(); uniq=[]
for r in ok:
    if r['h'] in seen: continue
    seen.add(r['h']); uniq.append(r)
from collections import Counter
print('total',len(res),'clean',len(ok),'unique',len(uniq)); print(Counter(f for r in res for f in r['flags']))
json.dump(uniq,open('./uniq.json','w'),indent=1)
for r in sorted(uniq,key=lambda r:-len(r['feats'])):
    if len(r['feats'])>=1:
        print(r['chain'],r['address'],r['name'],r['compiler'][:6],r['n_sources'],r['src_len'],','.join(r['feats']))
