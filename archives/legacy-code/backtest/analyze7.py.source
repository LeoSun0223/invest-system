# -*- coding: utf-8 -*-
"""L1(沪深300) vs L3(中证1000) 分层验证：T / M1 / F / V
口径：
  - 价格用 _adj 序列（|close/MA5-1|>25% 时用 MA5 替代，规避不复权/前复权混用）
  - 前向收益 = 下一时点 _adj / 本时点 _adj - 1，剔除 |ret|>150%
  - 超额 = 当窗口横截面等权均值之差
  - T 的 MA60 斜率：L1 用 20 交易日前的 MA60（真值，原口径），L3 用上一时点 MA60 近似（约 21-23 交易日）
  - F 按 19 分制（缺一致预期 6 分），V 按 7 分制（缺 PE 分位 13 分），M 只验 M1（5 日）
"""
import json, glob, os, re, statistics as st, math
from collections import defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(BASE, "raw")


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def adj_px(rec):
    ma = rec.get("ma") or {}
    cl = num(rec.get("closePrice"))
    m5 = num(ma.get("MA_5"))
    if cl and m5 and abs(cl / m5 - 1) > 0.25:
        return m5
    return cl


# ---------------- L1 ----------------
def load_L1():
    snap = defaultdict(dict)
    for f in glob.glob(os.path.join(RAW, "*-a.json")) + glob.glob(os.path.join(RAW, "*-b.json")):
        b = os.path.basename(f)
        D = b.split("-a.json")[0].split("-b.json")[0]
        if len(D) != 10:
            continue
        try:
            for c, r in json.load(open(f)).get("data", {}).items():
                snap[D][c] = r
        except Exception:
            pass
    dates = sorted(snap.keys())
    # 20 个交易日前的 MA60（真斜率口径）
    m60_prev = {}
    for D in dates:
        f = os.path.join(RAW, f"{D}-m60p.json")
        if os.path.exists(f):
            m60_prev[D] = json.load(open(f))
    for D in snap:
        for c, r in snap[D].items():
            r["_adj"] = adj_px(r)
    return snap, dates, m60_prev


def load_fin(tag):
    fin = defaultdict(list)
    for f in glob.glob(os.path.join(RAW, f"fin-{tag}*.json")):
        try:
            j = json.load(open(f))
        except Exception:
            continue
        for c, rows in j.items():
            if isinstance(rows, list):
                fin[c] = rows
    return fin


def load_val_L1():
    byD = {}
    for f in glob.glob(os.path.join(RAW, "*-val-all.json")):
        D = os.path.basename(f)[:10]
        try:
            byD[D] = json.load(open(f))
        except Exception:
            pass
    return byD


def load_flow_L1():
    byD = defaultdict(dict)
    for f in glob.glob(os.path.join(RAW, "*-fg*.json")):
        m = re.match(r"(\d{4}-\d{2}-\d{2})-fg\d\.json", os.path.basename(f))
        if not m:
            continue
        D = m.group(1)
        try:
            for c, v in json.load(open(f)).get("data", {}).items():
                byD[D][c] = v
        except Exception:
            pass
    return byD


# ---------------- L3 ----------------
def load_L3():
    snap = defaultdict(dict)
    for f in glob.glob(os.path.join(RAW, "L3-*-t*.json")):
        m = re.match(r"L3-(\d{4}-\d{2}-\d{2})-t\d\.json", os.path.basename(f))
        if not m:
            continue
        D = m.group(1)
        try:
            for c, r in json.load(open(f)).items():
                if isinstance(r, dict):
                    snap[D][c] = r
        except Exception:
            pass
    dates = sorted(snap.keys())
    for D in snap:
        for c, r in snap[D].items():
            r["_adj"] = adj_px(r)
    return snap, dates


def load_val_L3():
    byD = {}
    for f in glob.glob(os.path.join(RAW, "L3-*-val.json")):
        D = re.match(r"L3-(\d{4}-\d{2}-\d{2})-val\.json", os.path.basename(f))
        if not D:
            continue
        try:
            byD[D.group(1)] = json.load(open(f))
        except Exception:
            pass
    return byD


def load_flow_L3():
    byD = defaultdict(dict)
    for f in glob.glob(os.path.join(RAW, "L3-*-fg*.json")):
        m = re.match(r"L3-(\d{4}-\d{2}-\d{2})-fg\d\.json", os.path.basename(f))
        if not m:
            continue
        D = m.group(1)
        try:
            j = json.load(open(f))
            for c, rows in j.items():
                if isinstance(rows, list):
                    byD[D][c] = rows
        except Exception:
            pass
    return byD


# ---------------- 评分 ----------------
def f_score(rows, D):
    usable = [r for r in rows if (r.get("InfoPublDate") or "")[:10] <= D]
    if not usable:
        return None, None
    usable.sort(key=lambda r: r["InfoPublDate"])
    cur = usable[-1]
    rev, npg, roe = num(cur.get("TORGrowRate")), num(cur.get("NPParentCompanyYOY")), num(cur.get("ROETTM"))
    if rev is None or npg is None or roe is None:
        return None, None
    prev = num(usable[-2].get("NPParentCompanyYOY")) if len(usable) > 1 else None
    s = 0
    if rev > 0:
        s += 6
    if npg > 0 and prev is not None and npg > prev:
        s += 8
    if roe > 8:
        s += 5
    return s, npg


def v_score(vrow, npg):
    if not vrow:
        return None
    pe, dv = num(vrow.get("pe_ratio")), num(vrow.get("dividend_ratio_ttm"))
    if pe is None or dv is None:
        return None
    s = 0
    if pe > 0 and npg is not None and npg > 0 and pe / npg < 1.5:
        s += 4
    if dv > 2:
        s += 3
    return s


def t_score(rec, m60_prev_val):
    ma = rec.get("ma") or {}
    macd = rec.get("macd") or {}
    p = rec.get("_adj")
    m20, m60, m120 = num(ma.get("MA_20")), num(ma.get("MA_60")), num(ma.get("MA_120"))
    if not (p and m20 and m60 and m120):
        return None
    s = 0
    if p > m20 > m60 > m120:
        s += 10
    if p > m60:
        s += 6
    if m60_prev_val and m60 > m60_prev_val:
        s += 5
    dif, dea = num(macd.get("DIF")), num(macd.get("DEA"))
    if dif is not None and dea is not None and dif > 0 and dif > dea:
        s += 5
    return s


def flow5(rows, D):
    if not rows:
        return None
    if isinstance(rows, dict):
        rows = rows.get("data") or []
    r = [x for x in rows if isinstance(x, dict) and (x.get("date") or "") <= D]
    if len(r) < 4:
        return None
    r.sort(key=lambda x: x["date"])
    s = 0.0
    for x in r[-5:]:
        v = num(x.get("MainNetFlow"))
        if v is not None:
            s += v
    return s


# ---------------- 统计 ----------------
def tstat(v):
    if len(v) < 3:
        return float("nan")
    m, s = st.mean(v), st.stdev(v)
    return m / (s / math.sqrt(len(v))) if s else 0.0


def spearman(x, y):
    n = len(x)
    if n < 5:
        return None

    def rank(a):
        idx = sorted(range(n), key=lambda i: a[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and a[idx[j + 1]] == a[idx[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                r[idx[k]] = avg
            i = j + 1
        return r

    rx, ry = rank(x), rank(y)
    mx, my = st.mean(rx), st.mean(ry)
    num_ = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num_ / den if den else None


def build(layer):
    if layer == "L1":
        snap, dates, m60p = load_L1()
        fin = load_fin("f")
        val = load_val_L1()
        flow = load_flow_L1()
        slope_exact = True
    else:
        snap, dates = load_L3()
        fin = load_fin_s()
        val = load_val_L3()
        flow = load_flow_L3()
        m60p = {}
        slope_exact = False

    data = []
    for i, D in enumerate(dates[:-1]):
        if i + 1 >= len(dates):
            break
        Dn = dates[i + 1]
        prevD = dates[i - 1] if i > 0 else None
        rec = []
        for c in snap[D]:
            r1, r2 = snap[D][c], snap.get(Dn, {}).get(c)
            if not r1 or not r2:
                continue
            p1, p2 = r1.get("_adj"), r2.get("_adj")
            if not p1 or not p2:
                continue
            ret = p2 / p1 - 1
            if abs(ret) > 1.5:
                continue
            # T
            if slope_exact:
                mp = num(((m60p.get(D) or {}).get(c) or {}).get("ma", {}).get("MA_60")) if m60p.get(D) else None
                if mp is None:
                    mp = num(((snap.get(prevD, {}).get(c, {}) or {}).get("ma") or {}).get("MA_60"))
            else:
                mp = num(((snap.get(prevD, {}).get(c, {}) or {}).get("ma") or {}).get("MA_60")) if prevD else None
            t = t_score(r1, mp)
            f, npg = f_score(fin.get(c, []), D)
            v = v_score((val.get(D) or {}).get(c), npg)
            m1 = flow5(flow.get(D, {}).get(c), D)
            rec.append([c, t, f, v, m1, ret, npg])
        if len(rec) < 60:
            continue
        um = st.mean([x[5] for x in rec])
        for x in rec:
            x.append(x[5] - um)
        data.append((D, rec))
    return data


def load_fin_s():
    fin = defaultdict(list)
    for f in glob.glob(os.path.join(RAW, "L3-fin-s*.json")):
        try:
            j = json.load(open(f))
        except Exception:
            continue
        for c, rows in j.items():
            if isinstance(rows, list):
                fin[c] = rows
    return fin


def report(name, data, idx, label, cut=0.2, minn=40):
    """idx: 分数在 rec 中的位置（2=T,3=F,4=V,5=M1）"""
    print(f"\n{'='*66}\n{name} · {label}  窗口 {len(data)}")
    obs = [x for _, rec in data for x in rec if x[idx] is not None]
    print(f"观测 {len(obs)}")
    if not obs:
        return
    vals = sorted(set(x[idx] for x in obs))
    print(f"取值 {vals[:12]}{'...' if len(vals) > 12 else ''}  (共 {len(vals)} 种)")

    ics, diffs, ups = [], [], []
    for D, rec in data:
        g = [x for x in rec if x[idx] is not None]
        if len(g) < minn:
            continue
        ic = spearman([x[idx] for x in g], [x[7] for x in g])
        if ic is not None:
            ics.append(ic)
        g2 = sorted(g, key=lambda x: x[idx])
        k = max(5, int(len(g2) * cut))
        lo = [x[7] for x in g2[:k]]
        hi = [x[7] for x in g2[-k:]]
        diffs.append(st.mean(hi) - st.mean(lo))
        ups.append(1 if st.mean(hi) > st.mean(lo) else 0)

    # 分档（按取值合并）
    print(f"  {'档':<10}{'n':>6}{'月超额':>9}{'胜率':>7}")
    buckets = defaultdict(list)
    for x in obs:
        buckets[round(x[idx], 1)].append(x[7])
    keys = sorted(buckets)
    for kk in keys:
        g = buckets[kk]
        if len(g) < 30:
            continue
        print(f"  {kk:<10.1f}{len(g):>6}{st.mean(g):>8.2%}{sum(1 for y in g if y>0)/len(g):>7.0%}")

    print(f"  IC 均值 {st.mean(ics):+.3f}  t={tstat(ics):+.2f}   |  "
          f"极端{int(cut*100)}%差 {st.mean(diffs):+.2%}  t={tstat(diffs):+.2f}  正窗口 {sum(ups)}/{len(diffs)}")
    if len(ics) > 5:
        lo_ = []
        for k in range(len(ics)):
            v = ics[:k] + ics[k + 1:]
            lo_.append(tstat(v))
        print(f"  留一法 IC t 区间 {min(lo_):+.2f} ~ {max(lo_):+.2f}")


def report_flow(data):
    print(f"\n{'='*66}\nM1（5 日主力净流入）")
    diffs, ups = [], []
    for D, rec in data:
        g = [x for x in rec if x[4] is not None]
        if len(g) < 60:
            continue
        pos = [x[7] for x in g if x[4] > 0]
        neg = [x[7] for x in g if x[4] <= 0]
        if len(pos) < 5 or len(neg) < 5:
            continue
        diffs.append(st.mean(pos) - st.mean(neg))
        ups.append(1 if st.mean(pos) > st.mean(neg) else 0)
    if diffs:
        print(f"  净流入组 减 净流出组：{st.mean(diffs):+.2%}  t={tstat(diffs):+.2f}  正窗口 {sum(ups)}/{len(diffs)}")
    for lab, cond in [("M1 满足(n>0)", lambda v: v > 0), ("M1 不满足(n<=0)", lambda v: v <= 0)]:
        g = [x[7] for _, rec in data for x in rec if x[4] is not None and cond(x[4])]
        if g:
            print(f"  {lab:<16} n={len(g):>5} 超额 {st.mean(g):+.2%} 胜率 {sum(1 for y in g if y>0)/len(g):.0%}")


if __name__ == "__main__":
    for layer in ("L1", "L3"):
        data = build(layer)
        nm = {"L1": "L1 沪深300", "L3": "L3 中证1000"}[layer]
        print(f"\n\n{'#'*66}\n# {nm}  {len(data)} 窗口")
        report(nm, data, 1, "T 趋势（26 分制，斜率口径见文件头）")
        report_flow(data)
        report(nm, data, 2, "F 基本（19 分制）")
        report(nm, data, 3, "V 估值（7 分制）")
