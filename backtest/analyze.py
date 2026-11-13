#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""影子回测 v2：300只沪深300成分股 × 24个月末快照，按规则原文算 T 分，检验其对未来约21个交易日收益的预测力。"""
import json, os, glob, statistics as st
from collections import defaultdict

RAW = os.path.dirname(os.path.abspath(__file__)) + "/raw"

# Historical research only. See 复盘/口径勘误-2026-11-14.md.
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))

def load():
    snap = defaultdict(dict)   # date -> code -> rec
    idx = {}                   # date -> index price
    for f in sorted(glob.glob(RAW + "/*-a.json") + glob.glob(RAW + "/*-b.json")):
        date = os.path.basename(f).split("-a.json")[0].split("-b.json")[0]
        d = json.load(open(f))
        for code, rec in d.get("data", {}).items():
            snap[date][code] = rec
    for f in glob.glob(RAW + "/*-idx.json"):
        date = os.path.basename(f).replace("-idx.json", "")
        d = json.load(open(f))
        for k, v in d.get("data", {}).items():
            idx[date] = v.get("price")
    return snap, idx

snap, idx = load()
dates = sorted(snap.keys())
print("=" * 74)
print(f"一、数据完整性  快照日期 {len(dates)} 个：{dates[0]} → {dates[-1]}")
print("=" * 74)
tot = 0
for d in dates:
    n = len(snap[d])
    tot += n
    bad = sum(1 for r in snap[d].values() if not r.get("ma") or not r.get("macd") or not r.get("closePrice"))
    print(f"  {d}  {n:4d} 只  异常记录 {bad}")
print(f"  合计观测 {tot} 个（单日平均 {tot/len(dates):.0f} 只）")
print(f"  指数收盘：{dates[0]} {idx.get(dates[0])} → {dates[-1]} {idx.get(dates[-1])}")

# ---------- 完整性交叉检查：MA250 月环比跳变 ----------
print("\n" + "=" * 74)
print("二、转录完整性抽检（MA250 月环比变动 >30% 视为可疑，正常应 <10%）")
print("=" * 74)
suspect = []
for i in range(1, len(dates)):
    p, c = dates[i-1], dates[i]
    for code in snap[c]:
        a = (snap[p].get(code) or {}).get("ma", {}).get("MA_250")
        b = (snap[c].get(code) or {}).get("ma", {}).get("MA_250")
        if a and b and a > 0:
            ch = b / a - 1
            if abs(ch) > 0.30:
                suspect.append((c, code, a, b, ch))
print(f"  可疑记录 {len(suspect)} 条 / 共 {sum(len(snap[d]) for d in dates[1:])} 次比较")
for s in suspect[:10]:
    print("   ", s)

# ---------- 计算 T 分 ----------
def T_score(code, i):
    """按 系统规则.md §2 原文计算趋势分（满分30）"""
    d = dates[i]
    r = snap[d].get(code) or {}
    ma, macd, cl = r.get("ma"), r.get("macd"), r.get("closePrice")
    if not ma or not macd or not cl:
        return None
    m5, m20, m60, m120 = ma.get("MA_5"), ma.get("MA_20"), ma.get("MA_60"), ma.get("MA_120")
    if None in (m20, m60, m120):
        return None
    t = 0
    # 1) 收盘 > MA20 > MA60 > MA120 多头排列
    if m20 and cl > m20 > m60 > m120:
        t += 10
    # 2) 站上 MA60
    if cl > m60:
        t += 6
    # 3) MA60 近20日斜率为正（用上月快照约21个交易日近似）
    if i > 0:
        prev = (snap[dates[i-1]].get(code) or {}).get("ma", {}).get("MA_60")
        if prev and m60 > prev:
            t += 5
    # 4) MACD 零轴上方且未死叉
    dif, dea = macd.get("DIF"), macd.get("DEA")
    if dif is not None and dea is not None and dif > 0 and dif > dea:
        t += 5
    # 5) 距 52 周高点回撤 <25%（用最近12个月末收盘高点近似）
    hist = []
    for j in range(max(0, i - 11), i + 1):
        rr = snap[dates[j]].get(code) or {}
        if rr.get("closePrice"):
            hist.append(rr["closePrice"])
    if hist and cl / max(hist) - 1 > -0.25:
        t += 4
    return t

obs = []   # (date_i, code, T, fwd_ret, bench_ret, excess, dev_ma20, ma20_pos)
for i in range(len(dates) - 1):
    d, dn = dates[i], dates[i+1]
    if not idx.get(d) or not idx.get(dn):
        continue
    br = idx[dn] / idx[d] - 1
    for code, rec in snap[d].items():
        nxt = (snap[dn].get(code) or {}).get("closePrice")
        cl = rec.get("closePrice")
        if not cl or not nxt:
            continue
        t = T_score(code, i)
        if t is None:
            continue
        r = nxt / cl - 1
        ma20 = (rec.get("ma") or {}).get("MA_20")
        obs.append((d, code, t, r, br, r - br, (cl / ma20 - 1) if ma20 else None))

print("\n" + "=" * 74)
print(f"三、样本：{len(obs)} 个观测（{len(dates)-1} 个月度窗口 × 约 {len(obs)//(len(dates)-1)} 只）")
print("=" * 74)
print(f"  每个窗口平均持有 {21} 个交易日；同期沪深300 累计 {idx[dates[-1]]/idx[dates[0]]-1:+.2%}")

# ---------- 分档 ----------
def bucket(t):
    if t <= 9:  return "T  0-9  弱"
    if t <= 20: return "T 10-20 中"
    return "T 21-30 强"

print("\n" + "=" * 74)
print("四、趋势分档 vs 未来收益（全样本）")
print("=" * 74)
print(f"{'档位':<12}{'观测':>6}{'平均收益':>10}{'中位':>9}{'胜率':>8}{'平均超额':>10}{'超额胜率':>9}")
allr = [o[3] for o in obs]
print(f"{'全样本':<12}{len(obs):>6}{st.mean(allr):>9.2%}{st.median(allr):>9.2%}"
      f"{sum(1 for x in allr if x>0)/len(allr):>8.1%}{0:>10.2%}{'—':>9}")
for lab in ["T  0-9  弱", "T 10-20 中", "T 21-30 强"]:
    g = [o for o in obs if bucket(o[2]) == lab]
    if not g: continue
    r = [x[3] for x in g]; e = [x[5] for x in g]
    print(f"{lab:<12}{len(g):>6}{st.mean(r):>9.2%}{st.median(r):>9.2%}"
          f"{sum(1 for x in r if x>0)/len(r):>8.1%}{st.mean(e):>10.2%}{sum(1 for x in e if x>0)/len(e):>9.1%}")

# ---------- 逐窗口 IC ----------
def spearman(xs, ys):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        rk = [0.0]*len(v); i = 0
        while i < len(order):
            j = i
            while j+1 < len(order) and v[order[j+1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j+1):
                rk[order[k]] = avg
            i = j + 1
        return rk
    rx, ry = rank(xs), rank(ys)
    n = len(xs)
    mx, my = sum(rx)/n, sum(ry)/n
    num = sum((a-mx)*(b-my) for a, b in zip(rx, ry))
    den = (sum((a-mx)**2 for a in rx) * sum((b-my)**2 for b in ry)) ** 0.5
    return num/den if den else 0.0

by_date = defaultdict(list)
for o in obs:
    by_date[o[0]].append(o)

print("\n" + "=" * 74)
print("五、逐窗口 Rank IC（趋势分 vs 未来超额收益）—— 这才是统计上正确的做法")
print("=" * 74)
ics = []
print(f"{'窗口':<12}{'样本':>6}{'IC(超额)':>10}{'IC(绝对)':>10}{'指数当月':>10}")
for d in sorted(by_date):
    g = by_date[d]
    if len(g) < 20: continue
    ic = spearman([x[2] for x in g], [x[5] for x in g])
    ic2 = spearman([x[2] for x in g], [x[3] for x in g])
    ics.append(ic)
    print(f"{d:<12}{len(g):>6}{ic:>10.3f}{ic2:>10.3f}{st.mean([x[4] for x in g]):>10.2%}")
m, s = st.mean(ics), st.stdev(ics)
tstat = m / (s / len(ics) ** 0.5)
print(f"\n  平均 IC = {m:+.3f}   标准差 {s:.3f}   t = {tstat:+.2f}   (n={len(ics)} 个独立窗口)")
print(f"  IC>0 的窗口 {sum(1 for x in ics if x>0)}/{len(ics)} = {sum(1 for x in ics if x>0)/len(ics):.0%}")
print(f"  判读：|t| < 1.96 → 与 0 无显著差异；IC 平均值为负 → 趋势分越高，未来超额越低")

# ---------- 分位 ----------
print("\n" + "=" * 74)
print("六、窗口内分组（每个窗口按 T 分排序，等分5组，看超额）")
print("=" * 74)
quin = defaultdict(list)
for d in sorted(by_date):
    g = sorted(by_date[d], key=lambda x: x[2])
    if len(g) < 25: continue
    k = len(g) // 5
    for qi in range(5):
        part = g[qi*k:(qi+1)*k] if qi < 4 else g[4*k:]
        quin[qi].append(st.mean([x[5] for x in part]))
for qi in range(5):
    v = quin[qi]
    tag = "(T最低)" if qi == 0 else ("(T最高)" if qi == 4 else "")
    print(f"  Q{qi+1} {tag:<8} 平均超额 {st.mean(v):+7.2%}  胜率 {sum(1 for x in v if x>0)/len(v):5.0%}")
print(f"  多空（Q5-Q1）：{st.mean(quin[4]) - st.mean(quin[0]):+.2%} / 窗口")

# ---------- 过热检验 ----------
print("\n" + "=" * 74)
print("七、过热检验：信号日收盘价距 MA20 偏离度 vs 未来超额")
print("=" * 74)
for lo, hi, lab in [(-99, 0, "低于 MA20"), (0, 0.05, "0~+5%"), (0.05, 0.10, "+5~10%"),
                    (0.10, 0.15, "+10~15%"), (0.15, 0.25, "+15~25%"), (0.25, 99, ">+25%")]:
    g = [o for o in obs if o[6] is not None and lo <= o[6] < hi]
    if len(g) < 10: continue
    print(f"  偏离 {lab:<12} n={len(g):>5}  绝对 {st.mean([x[3] for x in g]):+7.2%}  超额 {st.mean([x[5] for x in g]):+7.2%}")

# ---------- 组合模拟 ----------
print("\n" + "=" * 74)
print("八、组合模拟：每月末按规则选股，等权持有一个月，连续 23 个月")
print("=" * 74)
def simulate(sel):
    nav, bnav = 1.0, 1.0
    monthly = []
    for d in sorted(by_date):
        g = sel(by_date[d])
        if not g: continue
        r = st.mean([x[3] for x in g])
        br = g[0][4]
        nav *= (1 + r); bnav *= (1 + br)
        monthly.append((d, r, br, len(g)))
    return nav, bnav, monthly

for name, fn in [
    ("全样本等权（基准）", lambda g: g),
    ("T>=21 买入（核心池门槛）", lambda g: [x for x in g if x[2] >= 21]),
    ("T<=9 买入（反向）", lambda g: [x for x in g if x[2] <= 9]),
    ("T>=21 且偏离MA20<10%", lambda g: [x for x in g if x[2] >= 21 and x[6] is not None and x[6] < 0.10]),
]:
    nav, bnav, mm = simulate(fn)
    print(f"  {name:<26} 累计 {nav-1:+8.2%}   沪深300 {bnav-1:+8.2%}   超额 {(nav-bnav):+8.2%}   月均持仓 {st.mean([x[3] for x in mm]):.0f} 只")

# ---------- 牛熊分段 ----------
print("\n" + "=" * 74)
print("九、按市场状态分段（窗口内沪深300涨/跌）")
print("=" * 74)
for sign, lab in [(1, "指数上涨的窗口"), (-1, "指数下跌的窗口")]:
    sel = [o for o in obs if (o[4] > 0) == (sign > 0)]
    if not sel: continue
    print(f"  {lab}（{len(sel)} 观测）")
    for b in ["T  0-9  弱", "T 10-20 中", "T 21-30 强"]:
        g = [o for o in sel if bucket(o[2]) == b]
        if len(g) < 10: continue
        print(f"    {b:<12} n={len(g):>5}  绝对 {st.mean([x[3] for x in g]):+7.2%}  超额 {st.mean([x[5] for x in g]):+7.2%}")
