import re
def pragma_ok(src):
    ps=re.findall(r'pragma\s+solidity\s+([^;]+);', src)
    if not ps: return False
    for p in ps:
        p=p.strip()
        m=re.fullmatch(r'\^?\s*0\.8\.(\d+)', p)
        if m:
            if p.startswith('^') and int(m.group(1))<=20: continue
            if int(m.group(1))==20: continue
            return False
        m=re.fullmatch(r'>=\s*0\.8\.(\d+)(\s*<\s*0\.9\.0)?', p)
        if m and int(m.group(1))<=20: continue
        m=re.fullmatch(r'>=?\s*0\.(4|5|6|7)\.\d+(\s*<\s*0\.9\.0)?', p)
        if m: continue
        return False
    return True
def strip(src):
    src=re.sub(r'/\*.*?\*/','',src,flags=re.S); return re.sub(r'//[^\n]*','',src)
