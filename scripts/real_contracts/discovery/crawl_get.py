import json, time, urllib.request
def get(url, tries=4):
    err=None
    for i in range(tries):
        try:
            req=urllib.request.Request(url, headers={'User-Agent':'glassbox-real-contracts/1.0'})
            with urllib.request.urlopen(req, timeout=30) as r: return json.load(r)
        except Exception as e:
            err=e; time.sleep(1.5*(i+1))
    return {'_error': str(err)}
