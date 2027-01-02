"""The headline cases again with 800 seasons, and with at least 20 shared rounds before anybody can be proven better. Also by part of the season."""
import numpy as np, champion as C
g = C.g; N = 800
def go(keys, how, kw, mn):
    o = []
    src = C.payout
    for _ in range(N):
        H = g.choice(C.POOL, (C.R, 3)); O = np.repeat(g.choice(C.POOL, (C.R, 1)), keys, 1) if how == 'copies' else g.choice(C.POOL, (C.R, keys)); S = np.hstack([H, O]) + g.random((C.R, 3 + keys)) * 1e-6
        p = PAY(S, kw, mn, np.concatenate([g.permutation(4), np.arange(4, 3 + keys)]).astype(int))[:, 3:].sum(1); o.append([p[19:].mean(), p[19:100].mean(), p[100:200].mean(), p[200:].mean()])
    return np.array(o)
def PAY(S, a, mn, order, W=60):
    n, k = S.shape; P = np.zeros((n, k)); champ = order[0]
    for r in range(mn - 1, n):
        lo = max(0, r + 1 - W); D = S[lo:r + 1] - S[lo:r + 1, [champ]]; m = len(D); x = D.mean(0) - C.T99[a][m] * D.std(0, ddof=1) / m**.5; x[champ] = 0.; b = int(np.argmax(x))
        if x[b] > 0: champ = b
        P[r, champ] = 1
    return P
for mn in (10, 20):
    for how, keys in (('separate', 1), ('separate', 4), ('separate', 10), ('copies', 10)):
        v = go(keys, how, .001, mn); print(f'at least {mn} rounds | {how:9}{keys:3} keys | owner {v[:, 0].mean():.1%} +-{v[:, 0].std() / N**.5:.1%} | rounds 20-100 {v[:, 1].mean():.0%}, 101-200 {v[:, 2].mean():.0%}, 201-400 {v[:, 3].mean():.0%}', flush=True)
