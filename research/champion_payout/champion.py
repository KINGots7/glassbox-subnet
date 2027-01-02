"""Swift Bot Labs, 2 Jan 2027: a fourth payout for GlassBox's own table (scripts/payout_sim.py, same score pool, 3 equal honest miners, same two owner behaviours).
champion: one miner is paid and keeps the pay until another one is PROVEN better: same rounds compared one by one, over the newest rounds both could answer (at least 10, at most W),
mean lead minus t * standard error above 0. Seasons run for 400 rounds from empty, everybody starts on day one, first champion = first registered; registration order of the operators is random,
an owner's extra keys register after everybody's first key. Pay is counted from round 10 on. Simple model, same limits as theirs."""
import numpy as np
from scipy.stats import t as T
POOL = np.array([.94, .40, .50, .955, .955]); BETTER = np.array([.94, .97, .955, .955, .50]); WEAK = np.array([.5, .5, .4, .5, .4])
R, START = 400, 10
def payout(S, rule, W=60, a=.001, order=None, joined=None):
    """S: rounds x keys scores (a missed or not yet joined round = 0). returns rounds x keys pay"""
    n, k = S.shape; P = np.zeros((n, k)); order = np.arange(k) if order is None else order; joined = np.zeros(k, int) if joined is None else joined; champ = order[np.argmin(joined[order])]
    for r in range(START - 1, n):
        if rule in ('now', 'best'):
            m = S[max(0, r - 9):r + 1].sum(0) / 10
            if rule == 'now': P[r] = m**3 / (m**3).sum()
            else: P[r, np.argmax(m)] = 1
            continue
        b, lead = champ, 0.
        for h in order:
            if h == champ: continue
            lo = max(0, r + 1 - W, joined[h], joined[champ])
            if r + 1 - lo < 10: continue
            d = S[lo:r + 1, h] - S[lo:r + 1, champ]; g = d.mean() - T99[a][len(d)] * d.std(ddof=1) / len(d)**.5
            if g > lead: b, lead = h, g
        champ = b; P[r, champ] = 1
    return P
T99 = {a: {n: float(T.ppf(1 - a, n - 1)) for n in range(2, 121)} for a in (.01, .001)}
g = np.random.default_rng(7); RULES = [('now', {}), ('best', {}), ('champion 1%, 60', dict(a=.01)), ('champion 0.1%, 60', dict(a=.001)), ('champion 0.1%, 120', dict(a=.001, W=120))]
def run(S, name, kw, **o): return payout(S, name if name in ('now', 'best') else 'champion', **kw, **o)
if __name__ == '__main__':
    N = 120; print("owner's share against 3 equal honest miners (fair 25%)")
    for how in ('copies', 'separate'):
        for keys in (1, 4, 10):
            out = {n: [] for n, _ in RULES}
            for _ in range(N):
                H = g.choice(POOL, (R, 3)); O = np.repeat(g.choice(POOL, (R, 1)), keys, 1) if how == 'copies' else g.choice(POOL, (R, keys))
                S = np.hstack([H, O]); S += g.random(S.shape) * 1e-6; first = g.permutation([0, 1, 2, 3]); order = np.concatenate([first, np.arange(4, 3 + keys)]).astype(int)
                for n, kw in RULES: out[n].append(run(S, n, kw, order=order)[START - 1:, 3:].sum(1).mean())
            print(f'{how:9}{keys:3} keys  ' + '  '.join(f'{n} {np.mean(v):.1%} (+-{np.std(v) / N**.5:.1%})' for n, v in out.items()), flush=True)
    print('\na new miner joins at round 100: its share in rounds 1-30 / 31-60 / 61-120 / 121-300 after joining; 3 equal miners were there first')
    for lab, pool in (('better (mean .864 against .75)', BETTER), ('equal', POOL), ('weaker (mean .46)', WEAK)):
        for n, kw in RULES:
            a = []
            for _ in range(N):
                S = np.hstack([g.choice(POOL, (R, 3)), g.choice(pool, (R, 1))]); S[:100, 3] = 0; S += g.random(S.shape) * 1e-6
                p = run(S, n, kw, order=g.permutation(3).tolist() + [3], joined=np.array([0, 0, 0, 100]))[100:, 3]; a.append([p[x:y].mean() for x, y in ((0, 30), (30, 60), (60, 120), (120, 300))])
            print(f'{lab:32}{n:20}' + ' / '.join(f'{v:.0%}' for v in np.mean(a, 0)), flush=True)
    print('\nthe paid miner stops answering at round 200: rounds it is still paid (median, worst of 120)')
    for n, kw in RULES[1:]:
        a = []
        for _ in range(N):
            S = g.choice(POOL, (R, 4)) + g.random((R, 4)) * 1e-6; p = run(S, n, kw); w = int(np.argmax(p[199])); S[200:, w] = 0; p = run(S, n, kw); a.append(p[200:, w].sum())
        print(f'{n:20}{np.median(a):.0f}  {max(a):.0f}', flush=True)
