import json, re, os, concurrent.futures as cf, sys
sys.path.insert(0,'.'); from crawl_get import get
from filter_util import strip
BASE='https://sourcify.dev/server/v2'
u=json.load(open('./uniq.json'))+json.load(open('./uniq_dexname.json'))
def load(x):
    p=f"./src/{x['chain']}_{x['address']}.json"
    if os.path.exists(p): return json.load(open(p))
    d=get(f"{BASE}/contract/{x['chain']}/{x['address']}?fields=sources,compilation"); json.dump(d,open(p,'w')); return d
def main_part(x,d):
    code=strip('\n'.join(v.get('content','') for v in (d.get('sources') or {}).values()))
    k=code.rfind('contract '+(x['name'] or ''))
    return code[k:] if k>=0 else code
with cf.ThreadPoolExecutor(8) as ex: ds=list(ex.map(load,u))
rows=[]
for x,d in zip(u,ds):
    m=main_part(x,d)
    ov=re.search(r'function\s+(_transfer|_update|transfer|_beforeTokenTransfer)\s*\([^)]*\)[^{]*\{', m)
    body=m[ov.start():ov.start()+2500] if ov else ''
    tags=[]
    if re.search(r'/\s*(100|1000|10000|10\*\*\d|1e\d)\b', body) or re.search(r'percent|bps|fee|tax',body,re.I): tags.append('fee-in-transfer')
    if re.search(r'burn',body,re.I): tags.append('burn-in-transfer')
    if re.search(r'max|limit',body,re.I): tags.append('limit-in-transfer')
    if re.search(r'block\.(number|timestamp)',body): tags.append('time-in-transfer')
    if re.search(r'pair|dex|amm|exchange|pool',body,re.I): tags.append('pair-cond')
    if re.search(r'black|frozen|bot',body,re.I): tags.append('blacklist-in-transfer')
    if re.search(r'paused|whenNotPaused',m): tags.append('pause')
    if re.search(r'function\s+mint\w*\s*\(',m,re.I): tags.append('mint')
    x['tags']=tags; x['main_len']=len(m)
    if tags: rows.append(x)
for x in sorted(rows,key=lambda r:(-len(r['tags']))):
    print(x['chain'],x['address'],x['name'],x['compiler'][:6],x['main_len'],','.join(x['tags']))
json.dump(u,open('./uniq_all.json','w'),indent=1)
