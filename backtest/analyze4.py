#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分量拆解：T 分五个条件各自的信息量，以及权重是否合理。"""
import json, os, glob, statistics as st
from collections import defaultdict

RAW = os.path.dirname(os.path.abspath(__file__)) + "/raw"
snap = defaultdict(dict); idx = {}
for f in sorted(glob.glob(RAW + "/*-a.json") + glob.glob(RAW + "/*-b.json")):
    d = os.path.basename(f).split("-a.json")[0].split("-b.json")[0]
    for c, r in json.load(open(f)).get("data", {}).items(): snap[d][c] = r
for f in glob.glob(RAW + "/*-idx.json"):
    d = os.path.basename(f).replace("-idx.json", "")
    for k, v in json.load(open(f)).get("data", {}).items(): idx[d] = v.get("price")
dates = sorted(snap.keys())

for i, d in enumerate(dates):
    for c, r in snap[d].items():
        ma = r.get("ma") or {}
        cl, m5 = r.get("closePrice"), ma.get("MA_5")
        r["_adj"] = m5 if (cl and m5 and abs(cl/m5-1) > 0.25) else cl

# Historical research only. See 复盘/口径勘误-2026-11-14.md.
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))

def comps(code, i):
    r = snap[dates[i]].get(code) or {}
    ma, macd, cl = r.get("ma") or {}, r.get("macd") or {}, r.get("_adj")
    m20, m60, m120 = ma.get("MA_20"), ma.get("MA_60"), ma.get("MA_120")
    if not cl or None in (m20, m60, m120) or not macd: return None
    c = {}
    c["C1 多头排列(10)"] = 1 if cl > m20 > m60 > m120 else 0
    c["C2 站上MA60(6)"] = 1 if cl > m60 else 0
    prev = (snap[dates[i-1]].get(code) or {}).get("ma", {}).get("MA_60") if i > 0 else None
    c["C3 MA60斜率(5)"] = 1 if (prev and m60 > prev) else 0
    dif, dea = macd.get("DIF"), macd.get("DEA")
    c["C4 MACD零轴上(5)"] = 1 if (dif is not None and dea is not None and dif > 0 and dif > dea) else 0
    hist = [(snap[dates[j]].get(code) or {}).get("_adj") for j in range(max(0, i-11), i+1)]
    hist = [x for x in hist if x]
    c["C5 距高点<25%(4)"] = 1 if (hist and cl/max(hist)-1 > -0.25) else 0
    c["_dev"] = cl/m20 - 1
    return c

W = {"C1 多头排列(10)": 10, "C2 站上MA60(6)": 6, "C3 MA60斜率(5)": 5, "C4 MACD零轴上(5)": 5, "C5 距高点<25%(4)": 4}
data = []
for i in range(len(dates)-1):
    d, dn = dates[i], dates[i+1]
    if not idx.get(d) or not idx.get(dn): continue
    br = idx[dn]/idx[d]-1
    win = []
    for code, rec in snap[d].items():
        r2 = snap[dn].get(code) or {}
        c1, c2 = rec.get("closePrice"), r2.get("closePrice")
        m51 = (rec.get("ma") or {}).get("MA_5"); m52 = (r2.get("ma") or {}).get("MA_5")
        cc = comps(code, i)
        if not c1 or not c2 or cc is None: continue
        cr = c2/c1; mr = (m52/m51) if (m51 and m52) else None
        rr = (mr-1) if (mr and abs(mr/cr-1) > 0.15) else (cr-1)
        if abs(rr) > 1.5: continue
        win.append((cc, rr))
    if len(win) >= 50:
        um = st.mean([w[1] for w in win])
        data.append((d, br, um, win))

obs = [(d, br, um, cc, r, r-um) for d, br, um, win in data for cc, r in win]
print("=" * 80)
print(f"样本 {len(obs)} 观测 / {len(data)} 窗口")
print("=" * 80)

print("\n一、每个条件单独看：满足 vs 不满足 的未来超额差")
print(f"  {'条件':<18}{'满足n':>7}{'满足超额':>10}{'不满足n':>8}{'不满足超额':>11}{'差额':>9}")
for k in W:
    a = [o[5] for o in obs if o[3][k] == 1]; b = [o[5] for o in obs if o[3][k] == 0]
    print(f"  {k:<18}{len(a):>7}{st.mean(a):>9.2%}{len(b):>8}{st.mean(b):>10.2%}{st.mean(a)-st.mean(b):>8.2%}")

print("\n二、条件同向叠加（满足几个条件）vs 超额")
print(f"  {'满足条数':<10}{'观测':>7}{'平均超额':>10}{'胜率':>8}")
for n in range(6):
    g = [o[5] for o in obs if sum(o[3][k] for k in W) == n]
    if len(g) > 30:
        print(f"  {n:<10}{len(g):>7}{st.mean(g):>9.2%}{sum(1 for x in g if x>0)/len(g):>8.0%}")

print("\n三、现行权重 vs 等权重 的信息量对比（逐窗口 Rank IC）")
def spear(xs, ys):
    def rank(v):
        o = sorted(range(len(v)), key=lambda i: v[i]); rk = [0.0]*len(v); i = 0
        while i < len(o):
            j = i
            while j+1 < len(o) and v[o[j+1]] == v[o[i]]: j += 1
            a = (i+j)/2+1
            for k2 in range(i, j+1): rk[o[o and k2]] = a
            i = j+1
        return rk
    rx, ry = rank(xs), rank(ys); n = len(xs)
    mx, my = sum(rx)/n, sum(ry)/n
    num = sum((a-mx)*(b-my) for a, b in zip(rx, ry))
    den = (sum((a-mx)**2 for a in rx)*sum((b-my)**2 for b in ry))**0.5
    return num/den if den else 0.0

def ic_series(score_fn):
    out = []
    for d, br, um, win in data:
        xs = [score_fn(cc) for cc, r in win]; ys = [r-um for cc, r in win]
        out.append(spear(xs, ys))
    return out

for nm, fn in [("现行权重 10/6/5/5/4", lambda cc: sum(W[k]*cc[k] for k in W)),
               ("等权 1/1/1/1/1", lambda cc: sum(cc[k] for k in W)),
               ("只用 C1 多头排列", lambda cc: cc["C1 多头排列(10)"]),
               ("只用 C2 站上MA60", lambda cc: cc["C2 站上MA60(6)"]),
               ("C1+C2 (16分制)", lambda cc: cc["C1 多头排列(10)"]+cc["C2 站上MA60(6)"]),
               ("C2+C5 趋势+离高点近", lambda cc: cc["C2 站上MA60(6)"]+cc["C5 距高点<25%(4)"])]:
    v = ic_series(fn)
    m, s = st.mean(v), st.stdev(v)
    print(f"  {nm:<24} 平均IC {m:+.3f}  t={m/(s/len(v)**0.5):+.2f}")

print("\n四、极端组合：五项全满足 vs 五项全不满足")
a = [o[5] for o in obs if sum(o[3][k] for k in W) == 5]
b = [o[5] for o in obs if sum(o[3][k] for k in W) == 0]
print(f"  五项全满足  n={len(a):>5}  平均绝对 {st.mean([o[4] for o in obs if sum(o[3][k] for k in W)==5]):+.2%}  超额 {st.mean(a):+.2%}")
print(f"  五项全不满足 n={len(b):>5}  平均绝对 {st.mean([o[4] for o in obs if sum(o[3][k] for k in W)==0]):+.2%}  超额 {st.mean(b):+.2%}")

print("\n五、稳健性：分年度看 T>=21 相对等权池的超额")
by_year = defaultdict(list)
for d, br, um, win in data:
    g = [w[1] for w in win if sum(W[k]*w[0][k] for k in W) >= 21]
    if g: by_year[d[:4]].append(st.mean(g)-um)
for y in sorted(by_year):
    v = by_year[y]
    print(f"  {y} 年  {len(v)} 个窗口  月均超额 {st.mean(v):+7.3%}  累计 {(__import__('math').prod([1+x for x in v])-1):+8.2%}")
