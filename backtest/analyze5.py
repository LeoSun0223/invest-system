#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""M 资金分验证（M1：最近5日主力净流入为正，8分）。

数据：raw/{D}-fg*.json（每日主力净流入，D-9 起）
      raw/{D}-a.json / {D}-b.json（价格快照）、raw/{D}-idx.json（沪深300）
前向收益：D → 下一个快照日，剔除市场与等权池均值。
统计口径：t 值按独立窗口算，不按观测数。
"""
import json, glob, os, statistics as st, math
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")

# ---------- 1. 读价格快照 ----------
snap = defaultdict(dict)
for f in glob.glob(RAW + "/*-a.json") + glob.glob(RAW + "/*-b.json"):
    b = os.path.basename(f)
    d = b.split("-a.json")[0].split("-b.json")[0]
    for c, r in json.load(open(f)).get("data", {}).items():
        snap[d][c] = r
idx = {}
for f in glob.glob(RAW + "/*-idx.json"):
    d = os.path.basename(f).replace("-idx.json", "")
    for k, v in json.load(open(f)).get("data", {}).items():
        idx[d] = v.get("price")
dates = sorted(snap.keys())

# 复权口径对齐：closePrice 不复权、MA 前复权；偏差 >25% 判定为除权，改用 MA_5
for d in snap:
    for c, r in snap[d].items():
        ma = r.get("ma") or {}
        cl, m5 = r.get("closePrice"), ma.get("MA_5")
        r["_adj"] = m5 if (cl and m5 and abs(cl / m5 - 1) > 0.25) else cl

# ---------- 2. 读资金流，算 M1 ----------
windows = []
for d in dates[:-1]:
    fs = sorted(glob.glob(RAW + f"/{d}-fg*.json"))
    if len(fs) < 8:
        continue
    flow = {}
    for f in fs:
        for c, v in json.load(open(f)).get("data", {}).items():
            rows = [x for x in v.get("data", []) if x.get("date", "") <= d]
            rows.sort(key=lambda x: x["date"])
            if len(rows) < 4:
                continue
            last5 = rows[-5:]
            net = sum(float(x.get("MainNetFlow") or 0) for x in last5)
            turn = sum(float(x.get("MainInFlow") or 0) + float(x.get("MainOutFlow") or 0)
                       for x in last5)
            flow[c] = (net, turn, len(last5))
    windows.append((d, flow))

# ---------- 3. 前向收益 + 超额 ----------
data = []  # (D, [(code, m1, m_score, t_score, excess, ret)])
for d, flow in windows:
    i = dates.index(d)
    if i + 1 >= len(dates):
        continue
    dn = dates[i + 1]
    rows = []
    for c, (net, turn, n5) in flow.items():
        r1 = snap[d].get(c) or {}
        r2 = snap[dn].get(c) or {}
        p1, p2 = r1.get("_adj"), r2.get("_adj")
        if not p1 or not p2:
            continue
        ret = p2 / p1 - 1
        if abs(ret) > 1.5:
            continue
        ma = r1.get("ma") or {}
        macd = r1.get("macd") or {}
        m20, m60, m120 = ma.get("MA_20"), ma.get("MA_60"), ma.get("MA_120")
        t = None
        if m20 and m60 and m120 and macd:
            p1ref = r1.get("_adj")
            t = 0
            t += 10 if (p1ref > m20 > m60 > m120) else 0
            t += 6 if p1ref > m60 else 0
            prev60 = (snap[dates[i - 1]].get(c) or {}).get("ma", {}).get("MA_60") if i > 0 else None
            t += 5 if (prev60 and m60 > prev60) else 0
            dif, dea = macd.get("DIF"), macd.get("DEA")
            t += 5 if (dif is not None and dea is not None and dif > 0 and dif > dea) else 0
        rows.append([c, 1 if net > 0 else 0, net / turn if turn > 0 else 0.0, t, net, n5])
    if len(rows) < 80:
        continue
    rets = []
    for rr in rows:
        r1 = snap[d].get(rr[0]) or {}
        r2 = snap[dn].get(rr[0]) or {}
        rets.append(r2["_adj"] / r1["_adj"] - 1)
    um = st.mean(rets)
    for rr, r_ in zip(rows, rets):
        rr.append(r_ - um)
    data.append((d, dn, um, rows))

obs = [rr for d, dn, um, rows in data for rr in rows]
nwin = len(data)
print("=" * 78)
print(f"样本 {len(obs)} 观测 / {nwin} 个独立窗口")
print("窗口:", ", ".join(d for d, _, _, _ in data))
print("=" * 78)


# Historical research only. See 复盘/口径勘误-2026-11-14.md.
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))

def spear(x, y):
    def rk(v):
        o = sorted(range(len(v)), key=lambda i: v[i]); r = [0.0] * len(v); i = 0
        while i < len(o):
            j = i
            while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
                j += 1
            a = (i + j) / 2 + 1
            for k in range(i, j + 1):
                r[o[k]] = a
            i = j + 1
        return r
    rx, ry = rk(x), rk(y); n = len(x)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return num / den if den else 0.0


def tstat(v):
    if len(v) < 3:
        return float("nan")
    m, s = st.mean(v), st.stdev(v)
    return m / (s / math.sqrt(len(v))) if s else 0.0


print("\n一、逐窗口明细（超额 = 个股月收益 − 当窗口等权池均值）")
print(f"  {'窗口':<12}{'n':>5}{'净流入为正':>9}{'M1超额':>9}{'非M1超额':>10}{'差额':>8}{'IC':>7}")
series_diff, series_ic = [], []
for d, dn, um, rows in data:
    a = [r[6] for r in rows if r[1] == 1]
    b = [r[6] for r in rows if r[1] == 0]
    ic = spear([r[2] for r in rows], [r[6] for r in rows])
    diff = st.mean(a) - st.mean(b)
    series_diff.append(diff); series_ic.append(ic)
    print(f"  {d:<12}{len(rows):>5}{len(a)/len(rows):>8.0%}{st.mean(a):>9.2%}"
          f"{st.mean(b):>10.2%}{diff:>8.2%}{ic:>7.3f}")

print(f"\n  M1满足组减持超额: 均值 {st.mean(series_diff):+.2%}  "
      f"t={tstat(series_diff):+.2f}  胜率 {sum(1 for x in series_diff if x>0)}/{nwin}")
print(f"  流量强度 Rank IC: 均值 {st.mean(series_ic):+.3f}  t={tstat(series_ic):+.2f}")

print("\n二、横截面汇总（全部观测合并）")
a = [r[6] for r in obs if r[1] == 1]
b = [r[6] for r in obs if r[1] == 0]
print(f"  M1 满足   n={len(a):>4}  超额 {st.mean(a):+.2%}  胜率 {sum(1 for x in a if x>0)/len(a):.0%}")
print(f"  M1 不满足 n={len(b):>4}  超额 {st.mean(b):+.2%}  胜率 {sum(1 for x in b if x>0)/len(b):.0%}")
print(f"  差额 {st.mean(a)-st.mean(b):+.2%}（注意：合并观测会高估显著性，以逐窗口 t 为准）")

print("\n三、M 是不是 T 的影子")
pair = [(r[1], r[3]) for r in obs if r[3] is not None]
hi = [x[0] for x in pair if x[1] >= 15]
lo = [x[0] for x in pair if x[1] <= 7]
print(f"  T 高分(>=15) 中 M1 满足比例 {sum(hi)/len(hi):.0%} (n={len(hi)})")
print(f"  T 低分(<=7)  中 M1 满足比例 {sum(lo)/len(lo):.0%} (n={len(lo)})")
print(f"  相关：M1 是 0/1、T 是 0-26，列联已足够判断重叠度")

print("\n四、同口径下 T 分的对照（仅这 9 个窗口）")
t_series = []
for d, dn, um, rows in data:
    t_series.append(spear([r[3] if r[3] is not None else -1 for r in rows], [r[6] for r in rows]))
print(f"  T 分 Rank IC 均值 {st.mean(t_series):+.3f}  t={tstat(t_series):+.2f}")
print(f"  M 分 Rank IC 均值 {st.mean(series_ic):+.3f}  t={tstat(series_ic):+.2f}")

print("\n四之二、留一法：逐个剔掉窗口后 M1 差额的 t 值（查是否单个窗口撑起结论）")
for k in range(nwin):
    v = series_diff[:k] + series_diff[k+1:]
    vic = series_ic[:k] + series_ic[k+1:]
    print(f"  剔除 {data[k][0]}  →  差额均值 {st.mean(v):+7.2%}  t={tstat(v):+5.2f}   IC {st.mean(vic):+7.3f}  t={tstat(vic):+5.2f}")

print("\n五、分档：按 5 日净流入强度（net/turnover）五等分")
q = sorted(r[2] for r in obs)
cuts = [q[int(len(q) * p)] for p in (0.2, 0.4, 0.6, 0.8)]
print(f"  {'档':<6}{'n':>6}{'超额':>9}{'胜率':>7}")
for k in range(5):
    lo_ = -1e9 if k == 0 else cuts[k - 1]
    hi_ = 1e9 if k == 4 else cuts[k]
    g = [r[6] for r in obs if lo_ < r[2] <= hi_]
    if g:
        print(f"  Q{k+1:<5}{len(g):>6}{st.mean(g):>8.2%}{sum(1 for x in g if x>0)/len(g):>7.0%}")
