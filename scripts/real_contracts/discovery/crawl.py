import json, sys, time, urllib.request, concurrent.futures as cf, os
BASE='https://sourcify.dev/server/v2'
def get(url, tries=4):
    for i in range(tries):
        try:
            req=urllib.request.Request(url, headers={'User-Agent':'glassbox-real-contracts/1.0'})
            with urllib.request.urlopen(req, timeout=30) as r: return json.load(r)
        except Exception as e:
            err=e; time.sleep(1.5*(i+1))
    return {'_error': str(err)}
ERC20={'transfer','transferFrom','approve','balanceOf','allowance','totalSupply'}
def check(chain, addr):
    d=get(f'{BASE}/contract/{chain}/{addr}?fields=abi,compilation')
    abi=d.get('abi') or []
    names={e.get('name') for e in abi if e.get('type')=='function'}
    if not ERC20<=names: return None
    ctor=[e for e in abi if e.get('type')=='constructor']
    if ctor and ctor[0].get('inputs'): return None
    comp=d.get('compilation') or {}
    v=comp.get('compilerVersion','')
    if not v.startswith('0.8.'): return None
    fn=sorted(names)
    return {'chain':chain,'address':addr,'name':comp.get('name'),'compiler':v,'settings':comp.get('compilerSettings',{}).get('optimizer'),'evm':comp.get('compilerSettings',{}).get('evmVersion'),'fns':fn,'match':d.get('match')}
def main(chain, pages):
    out=[]; after=None; addrs=[]
    for p in range(pages):
        url=f'{BASE}/contracts/{chain}?limit=200&sort=desc'+(f'&afterMatchId={after}' if after else '')
        j=get(url); res=j.get('results') or []
        if not res: break
        addrs+= [r['address'] for r in res if r.get('creationMatch') in ('match','exact_match')]
        after=res[-1]['matchId']
    with cf.ThreadPoolExecutor(8) as ex:
        for r in ex.map(lambda a: check(chain,a), addrs):
            if r: out.append(r)
    json.dump(out, open(f'./cands_{chain}.json','w'), indent=1)
    print(chain, 'scanned', len(addrs), 'erc20 noarg 0.8', len(out))
main(sys.argv[1], int(sys.argv[2]))
