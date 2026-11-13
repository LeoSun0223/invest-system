#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补算：趋势分相对「等权股票池」的超额是否有统计显著性；剔除极端窗口后的稳健性。"""
import json, os, glob, statistics as st
from collections import defaultdict
import importlib.util

spec = importlib.util.spec_from_file_location("an", os.path.dirname(os.path.abspath(__file__)) + "/analyze.py")
# 直接复用 analyze.py 的逻辑太重，这里重算一遍核心量

RAW = os.path.dirname(os.path.abspath(__file__)) + "/raw"
snap = defaultdict(dict); idx = {}
for f in sorted(glob.glob(RAW + "/*-a.json") + glob.glob(RAW + "/*-b.json")):
    date = os.path.basename(f).split("-a.json")[0].split("-b.json")[0]
    for code, rec in json.load(open(f)).get("data", {}).items():
        snap[date][code] = rec
for f in glob.glob(RAW + "/*-idx.json"):
    date = os.path.basename(f).replace("-idx.json", "")
    for k, v in json.load(open(f)).get("data", {}).items():
        idx[date] = v.get("price")
dates = sorted(snap.keys())

# Historical research only. See 复盘/口径勘误-2026-11-14.md.
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))

def T(code, i):
    r = snap[dates[i]].get(code) or {}
    ma, macd, cl = r.get("ma"), r.get("macd"), r.get("closePrice")
    if not ma or not macd or not cl: return None
    m20, m60, m120 = ma.get("MA_20"), ma.get("MA_60"), ma.get("MA_120")
    if None in (m20, m60, m120): return None
    t = 0
    if cl > m20 > m60 > m120: t += 10
    if cl > m60: t += 6
    if i > 0:
        p = (snap[dates[i-1]].get(code) or {}).get("ma", {}).get("MA_60")
        if p and m60 > p: t += 5
    dif, dea = macd.get("DIF"), macd.get("DEA")
    if dif is not None and dea is not None and dif > 0 and dif > dea: t += 5
    hist = [(snap[dates[j]].get(code) or {}).get("closePrice") for j in range(max(0, i-11), i+1)]
    hist = [x for x in hist if x]
    if hist and cl/max(hist) - 1 > -0.25: t += 4
    return t

rows = []
for i in range(len(dates)-1):
    d, dn = dates[i], dates[i+1]
    if not idx.get(d) or not idx.get(dn): continue
    br = idx[dn]/idx[d] - 1
    win = []
    for code, rec in snap[d].items():
        nxt = (snap[dn].get(code) or {}).get("closePrice"); cl = rec.get("closePrice")
        t = T(code, i)
        if not cl or not nxt or t is None: continue
        win.append((code, t, nxt/cl - 1))
    if len(win) < 50: continue
    um = st.mean([w[2] for w in win])          # 窗口等权基准
    rows.append((d, br, um, win))

def series(pred, label):
    out = []
    for d, br, um, win in rows:
        g = [w for w in win if pred(w[1])]
        if len(g) < 5: continue
        out.append((d, st.mean([w[2] for w in g]) - um, len(g)))
    v = [x[1] for x in out]
    m, s = st.mean(v), st.stdev(v)
    t = m/(s/len(v)**0.5)
    print(f"  {label:<26} 月均超额 {m:+7.3%}  t={t:+5.2f}  "
          f"胜率 {sum(1 for x in v if x>0)/len(v):4.0%}  窗口 {len(v):2d}  "
          f"{'显著' if abs(t)>=2 else '不显著'}")
    return out

print("="*80)
print("十、相对「同窗口等权股票池」的月均超额（剥离等权/规模效应后的真实贡献）")
print("="*80)
s21 = series(lambda t: t >= 21, "T>=21（核心池门槛）")
s30 = series(lambda t: t >= 26, "T>=26（准满分）")
s10 = series(lambda t: t <= 9, "T<=9（弱趋势，反向）")
sq  = None

print("\n" + "="*80)
print("十一、逐窗口：T>=21 相对等权池的月度超额")
print("="*80)
print(f"{'窗口':<12}{'指数':>9}{'等权池':>9}{'T>=21':>9}{'超额':>9}{'只数':>6}")
for (d, ex, n) in s21:
    br = dict((x[0], x[1]) for x in rows)[d]
    um = dict((x[0], x[2]) for x in rows)[d]
    print(f"{d:<12}{br:>8.2%}{um:>9.2%}{um+ex:>9.2%}{ex:>9.2%}{n:>6}")

# 剔除最差窗口后的稳健性
v21 = [x[1] for x in s21]
worst = min(s21, key=lambda x: x[1])
v_ex = [x[1] for x in s21 if x[0] != worst[0]]
m, s = st.mean(v_ex), st.stdev(v_ex)
print(f"\n  剔除最差窗口 {worst[0]}（{worst[1]:+.2%}）后：月均 {m:+.3%}  "
      f"t={m/(s/len(v_ex)**0.5):+.2f}  n={len(v_ex)}")

# Q5-Q1 多空
print("\n" + "="*80)
print("十二、月度分位多空（Q5 - Q1），检验单调性是否稳定")
print("="*80)
ls = []
for d, br, um, win in rows:
    g = sorted(win, key=lambda x: x[1])
    k = len(g)//5
    ls.append((d, st.mean([x[2] for x in g[4*k:]]) - st.mean([x[2] for x in g[:k]])))
v = [x[1] for x in ls]
print(f"  月均 {st.mean(v):+.3%}  t={st.mean(v)/(st.stdev(v)/len(v)**0.5):+.2f}  "
      f"胜率 {sum(1 for x in v if x>0)/len(v):.0%}  n={len(v)}")
print(f"  最好 {max(ls, key=lambda x:x[1])}  最差 {min(ls, key=lambda x:x[1])}")

# 市场状态
print("\n" + "="*80)
print("十三、趋势分是不是「变相的做多贝塔」？按窗口指数涨跌分组，看相对等权池的超额")
print("="*80)
for sign, lab in [(1, "指数上涨窗口"), (-1, "指数下跌窗口")]:
    sub = [(d, br, um, win) for d, br, um, win in rows if (br > 0) == (sign > 0)]
    print(f"  {lab}（{len(sub)} 个窗口）")
    for pred, name in [(lambda t: t >= 21, "T>=21"), (lambda t: t <= 9, "T<=9")]:
        vv = []
        for d, br, um, win in sub:
            g = [w for w in win if pred(w[1])]
            if g: vv.append(st.mean([w[2] for w in g]) - um)
        if vv:
            print(f"    {name:<8} 月均超额 {st.mean(vv):+7.3%}  n={len(vv)}")

# 基准说明
print("\n" + "="*80)
print("十四、基准分解：为什么等权池跑赢沪深300 这么多")
print("="*80)
univ = 1.0; bm = 1.0
for d, br, um, win in rows:
    univ *= (1+um); bm *= (1+br)
print(f"  23个月：等权300只 累计 {univ-1:+.2%}   沪深300 {bm-1:+.2%}   差 {univ-bm:+.2%}")
print(f"  → 这部分是等权（小市值/均值回归）效应，与趋势分无关，不能算作规则的功劳。")
