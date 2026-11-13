#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""影子回测 v3（修正口径版）
修正内容：
1) 收盘价为不复权、均线为前复权 → 用 MA5 作为「同口径收盘价」替代，消除拆股/送转造成的伪涨跌
2) MA 序列月环比跳变（>30%）判为脏数据，置空
3) 单月收益与 MA5 比值背离 >15% 判为除权事件，改用 MA5 比价计算收益
"""
import json, os, glob, statistics as st
from collections import defaultdict, Counter

RAW = os.path.dirname(os.path.abspath(__file__)) + "/raw"
snap = defaultdict(dict); idx = {}
for f in sorted(glob.glob(RAW + "/*-a.json") + glob.glob(RAW + "/*-b.json")):
    d = os.path.basename(f).split("-a.json")[0].split("-b.json")[0]
    for c, r in json.load(open(f)).get("data", {}).items():
        snap[d][c] = r
for f in glob.glob(RAW + "/*-idx.json"):
    d = os.path.basename(f).replace("-idx.json", "")
    for k, v in json.load(open(f)).get("data", {}).items():
        idx[d] = v.get("price")
dates = sorted(snap.keys())

# --- 清洗 ---
dup = 0; basis = 0
for i, d in enumerate(dates):
    for c, r in snap[d].items():
        ma = r.get("ma") or {}
        # 脏数据：MA250 月环比异常
        if i > 0:
            p = (snap[dates[i-1]].get(c) or {}).get("ma", {}).get("MA_250")
            b = ma.get("MA_250")
            if p and b and abs(b/p - 1) > 0.30:
                ma["MA_250"] = None; dup += 1
        cl, m5 = r.get("closePrice"), ma.get("MA_5")
        r["_adj"] = cl
        if cl and m5 and abs(cl/m5 - 1) > 0.25:
            r["_adj"] = m5          # 口径不同 → 用 MA5 代替同口径收盘
            basis += 1
print("=" * 78)
print("零、清洗")
print("=" * 78)
print(f"  脏数据置空（MA250 跳变）{dup} 条；收盘/均线口径不一致 {basis} 条已用 MA5 替代")

# Historical research only. See 复盘/口径勘误-2026-11-14.md.
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))

def T(code, i):
    r = snap[dates[i]].get(code) or {}
    ma, macd = r.get("ma"), r.get("macd")
    cl = r.get("_adj")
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
    hist = [(snap[dates[j]].get(code) or {}).get("_adj") for j in range(max(0, i-11), i+1)]
    hist = [x for x in hist if x]
    if hist and cl/max(hist) - 1 > -0.25: t += 4
    return t

rows = []; excluded = 0; fixed = 0
for i in range(len(dates)-1):
    d, dn = dates[i], dates[i+1]
    if not idx.get(d) or not idx.get(dn): continue
    br = idx[dn]/idx[d] - 1
    win = []
    for code, rec in snap[d].items():
        r2 = snap[dn].get(code) or {}
        c1, c2 = rec.get("closePrice"), r2.get("closePrice")
        m51 = (rec.get("ma") or {}).get("MA_5"); m52 = (r2.get("ma") or {}).get("MA_5")
        t = T(code, i)
        if not c1 or not c2 or t is None: continue
        cr = c2/c1
        mr = (m52/m51) if (m51 and m52) else None
        if mr and abs(mr/cr - 1) > 0.15:      # 除权/拆股
            rr = mr - 1; fixed += 1
        else:
            rr = cr - 1
        if abs(rr) > 1.5:                      # 仍异常则剔除
            excluded += 1; continue
        win.append((code, rec.get("name"), t, rr))
    if len(win) >= 50:
        rows.append((d, br, st.mean([w[3] for w in win]), win))

print(f"  除权修正 {fixed} 条；极端值(|收益|>150%)剔除 {excluded} 条；有效窗口 {len(rows)} 个")

def spear(xs, ys):
    def rank(v):
        o = sorted(range(len(v)), key=lambda i: v[i]); rk = [0.0]*len(v); i = 0
        while i < len(o):
            j = i
            while j+1 < len(o) and v[o[j+1]] == v[o[i]]: j += 1
            a = (i+j)/2 + 1
            for k in range(i, j+1): rk[o[k]] = a
            i = j+1
        return rk
    rx, ry = rank(xs), rank(ys); n = len(xs)
    mx, my = sum(rx)/n, sum(ry)/n
    num = sum((a-mx)*(b-my) for a, b in zip(rx, ry))
    den = (sum((a-mx)**2 for a in rx)*sum((b-my)**2 for b in ry))**0.5
    return num/den if den else 0.0

allobs = [(d, br, um, c, n, t, r) for d, br, um, win in rows for (c, n, t, r) in win]
print("\n" + "=" * 78)
print(f"一、样本：{len(allobs)} 个观测 = {len(rows)} 个独立月度窗口 × 约 {len(allobs)//len(rows)} 只沪深300成分股")
print(f"    区间 {rows[0][0]} → {rows[-1][0]}，每个窗口持有下一个自然月（约21个交易日）")
print(f"    同期沪深300 {idx[dates[-1]]/idx[dates[0]]-1:+.2%}，等权股票池 "
      f"{__import__('math').prod([1+x[2] for x in rows])-1:+.2%}")
print("=" * 78)

print("\n二、趋势分档（绝对收益 / 相对同窗口等权池的超额）")
print(f"  {'档位':<12}{'观测':>6}{'平均':>9}{'中位':>9}{'胜率':>7}{'平均超额':>10}{'超额胜率':>9}")
for lo, hi, lab in [(-1, 9, "T 0-9 弱"), (10, 20, "T 10-20 中"), (21, 30, "T 21-30 强")]:
    g = [o for o in allobs if lo <= o[5] <= hi]
    r = [x[6] for x in g]; e = [x[6]-x[2] for x in g]
    print(f"  {lab:<12}{len(g):>6}{st.mean(r):>8.2%}{st.median(r):>9.2%}"
          f"{sum(1 for x in r if x>0)/len(r):>7.1%}{st.mean(e):>10.2%}{sum(1 for x in e if x>0)/len(e):>9.1%}")
r = [x[6] for x in allobs]
print(f"  {'全样本':<12}{len(r):>6}{st.mean(r):>8.2%}{st.median(r):>9.2%}{sum(1 for x in r if x>0)/len(r):>7.1%}")

print("\n三、逐窗口 Rank IC（趋势分 vs 未来超额）")
ics = []; ics2 = []
for d, br, um, win in rows:
    ic = spear([w[2] for w in win], [w[3]-um for w in win]); ics.append(ic)
    ics2.append(spear([w[2] for w in win], [w[3] for w in win]))
m, s = st.mean(ics), st.stdev(ics)
print(f"  平均 IC(超额) {m:+.3f}   t = {m/(s/len(ics)**0.5):+.2f}   IC>0 的窗口 {sum(1 for x in ics if x>0)}/{len(ics)}")
print(f"  IC 区间 [{min(ics):+.3f}, {max(ics):+.3f}]  标准差 {s:.3f}")

print("\n四、窗口内分位组合（按 T 分等分五组，看相对等权池超额）")
for qi in range(5):
    v = []
    for d, br, um, win in rows:
        g = sorted(win, key=lambda x: x[2]); k = len(g)//5
        part = g[qi*k:(qi+1)*k] if qi < 4 else g[4*k:]
        v.append(st.mean([x[3] for x in part]) - um)
    tag = " (T最低)" if qi == 0 else (" (T最高)" if qi == 4 else "")
    print(f"  Q{qi+1}{tag:<8} 月均超额 {st.mean(v):+7.3%}  胜率 {sum(1 for x in v if x>0)/len(v):4.0%}")
ls = []
for d, br, um, win in rows:
    g = sorted(win, key=lambda x: x[2]); k = len(g)//5
    ls.append(st.mean([x[3] for x in g[4*k:]]) - st.mean([x[3] for x in g[:k]]))
print(f"  Q5-Q1 多空：月均 {st.mean(ls):+.3%}  t={st.mean(ls)/(st.stdev(ls)/len(ls)**0.5):+.2f}  胜率 {sum(1 for x in ls if x>0)/len(ls):.0%}")

print("\n五、核心池门槛 T>=21 相对等权池的月度超额")
v21 = []
for d, br, um, win in rows:
    g = [w for w in win if w[2] >= 21]
    if len(g) >= 5: v21.append((d, st.mean([w[3] for w in g]) - um, len(g)))
vv = [x[1] for x in v21]
print(f"  月均 {st.mean(vv):+.3%}  t={st.mean(vv)/(st.stdev(vv)/len(vv)**0.5):+.2f}  胜率 {sum(1 for x in vv if x>0)/len(vv):.0%}  n={len(vv)}")
worst = min(v21, key=lambda x: x[1]); best = max(v21, key=lambda x: x[1])
print(f"  最好 {best[0]} {best[1]:+.1%}（{best[2]}只）   最差 {worst[0]} {worst[1]:+.1%}（{worst[2]}只）")
ve = [x[1] for x in v21 if x[0] != worst[0]]
print(f"  剔除最差窗口后：月均 {st.mean(ve):+.3%}  t={st.mean(ve)/(st.stdev(ve)/len(ve)**0.5):+.2f}")

print("\n六、市场状态：趋势分是否只是变相做多贝塔")
for sg, lab in [(1, "指数上涨窗口"), (-1, "指数下跌窗口")]:
    sub = [x for x in rows if (x[1] > 0) == (sg > 0)]
    print(f"  {lab}（{len(sub)} 个）")
    for pred, nm in [(lambda t: t >= 21, "T>=21"), (lambda t: t <= 9, "T<=9")]:
        v = []
        for d, br, um, win in sub:
            g = [w for w in win if pred(w[2])]
            if g: v.append(st.mean([w[3] for w in g]) - um)
        print(f"    {nm:<7} 相对等权池月均超额 {st.mean(v):+7.3%}  n={len(v)}")

print("\n七、过热检验：距 MA20 偏离度 vs 未来超额")
for lo, hi, lab in [(-9, 0, "<0"), (0, .05, "0~5%"), (.05, .10, "5~10%"), (.10, .15, "10~15%"), (.15, .25, "15~25%"), (.25, 9, ">25%")]:
    g = []
    for d, br, um, win in rows:
        for c, n, t, r in win:
            rec = snap[d].get(c) or {}
            cl = rec.get("_adj"); m20 = (rec.get("ma") or {}).get("MA_20")
            if cl and m20:
                dev = cl/m20 - 1
                if lo <= dev < hi: g.append(r - um)
    if len(g) > 20:
        print(f"  偏离 {lab:<7} n={len(g):>5}  相对等权池超额 {st.mean(g):+6.2%}")

print("\n八、组合净值模拟（每月末换仓，等权，不计成本）")
def sim(pred, nm):
    nav = bm = uw = 1.0; monthly = []
    for d, br, um, win in rows:
        g = [w for w in win if pred(w[2])]
        if not g: continue
        r = st.mean([w[3] for w in g]); nav *= 1+r; bm *= 1+br; uw *= 1+um
        monthly.append(r)
    print(f"  {nm:<22} 累计 {nav-1:+8.2%}  沪深300 {bm-1:+7.2%}  等权池 {uw-1:+8.2%}  月胜率 {sum(1 for x in monthly if x>0)/len(monthly):.0%}")
sim(lambda t: True, "全池等权")
sim(lambda t: t >= 21, "T>=21（核心池门槛）")
sim(lambda t: t <= 9, "T<=9（反向验证）")
sim(lambda t: t >= 26, "T>=26（准满分）")
