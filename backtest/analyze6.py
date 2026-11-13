#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""F 基本面 / V 估值的有效性验证（L1：沪深300 300 只 × 23 个月末窗口）

数据：
  raw/fin-f*.json     季报 12 期（含 InfoPublDate，按公告日过滤防未来函数）
  raw/{D}-val-*.json  每窗口的 pe_ratio / dividend_ratio_ttm
  raw/{D}-a/b.json    价格快照（算前向收益，复权口径对齐）
  raw/{D}-idx.json    沪深300

口径（与系统规则 v1.6 的规则一致，但只取有数据源的子项）：
  F（19 分制）：营收同比>0 得6；净利同比>0且较上期提升 得8；ROE(TTM)>8 得5
  V（7 分制）： PEG<1.5 得4；股息率>2% 得3
统计：逐窗口 Rank IC + 五档分组 + 逐窗口 t。t 按独立窗口算，不按观测数。
"""
import json, glob, os, re, statistics as st, math
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")


# Historical research only. See 复盘/口径勘误-2026-11-14.md.
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))

def load_price():
    snap = defaultdict(dict)
    for f in glob.glob(RAW + "/*-a.json") + glob.glob(RAW + "/*-b.json"):
        d = os.path.basename(f).split("-a.json")[0].split("-b.json")[0]
        for c, r in json.load(open(f)).get("data", {}).items():
            snap[d][c] = r
    for d in snap:
        for c, r in snap[d].items():
            ma = r.get("ma") or {}
            cl, m5 = r.get("closePrice"), ma.get("MA_5")
            r["_adj"] = m5 if (cl and m5 and abs(cl / m5 - 1) > 0.25) else cl
    return snap


def load_fin():
    out = {}
    for f in glob.glob(RAW + "/fin-f*.json"):
        out.update(json.load(open(f)))
    for c in out:
        out[c].sort(key=lambda r: r.get("EndDate") or "")
    return out


def load_val():
    byD = defaultdict(dict)
    for f in glob.glob(RAW + "/*-val-[0-9]*.json"):
        m = re.match(r"(\d{4}-\d{2}-\d{2})-val-\d+\.json$", os.path.basename(f))
        if m:
            byD[m.group(1)].update(json.load(open(f)))
    return byD


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def f_score(rows, D):
    """按公告日过滤，取 D 当日可得的最新一期 + 上一期。返回 19 分制分数与净利增速。"""
    avail = [r for r in rows if (r.get("InfoPublDate") or "")[:10] <= D]
    if not avail:
        return None, None
    cur = avail[-1]
    prev = avail[-2] if len(avail) >= 2 else None

    rev = num(cur.get("TORGrowRate"))
    npg = num(cur.get("NPParentCompanyYOY"))
    roe = num(cur.get("ROETTM"))
    s = 0.0
    if rev is not None and rev > 0:
        s += 6
    if npg is not None and npg > 0 and prev is not None:
        p = num(prev.get("NPParentCompanyYOY"))
        if p is not None and npg > p:
            s += 8
    if roe is not None and roe > 8:
        s += 5
    return s, npg


def v_score(val_row, npg):
    """7 分制：PEG<1.5 得4；股息率>2% 得3。"""
    if not val_row:
        return None
    pe = num(val_row.get("pe_ratio"))
    dv = num(val_row.get("dividend_ratio_ttm"))
    s = 0.0
    if pe and npg and npg > 0:
        if pe / npg < 1.5:
            s += 4
    if dv is not None and dv > 2:
        s += 3
    return s


def spear(x, y):
    def rk(v):
        o = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(o):
            j = i
            while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
                j += 1
            a = (i + j) / 2 + 1
            for k in range(i, j + 1):
                r[o[k]] = a
            i = j + 1
        return r
    rx, ry = rk(x), rk(y)
    n = len(x)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
    return num / den if den else 0.0


def tstat(v):
    if len(v) < 3:
        return float("nan")
    m, s = st.mean(v), st.stdev(v)
    return m / (s / math.sqrt(len(v))) if s else 0.0


def quintiles(obs, key, ykey="excess"):
    q = sorted(o[key] for o in obs)
    cuts = [q[int(len(q) * p)] for p in (0.2, 0.4, 0.6, 0.8)]
    res = []
    for k in range(5):
        lo = -1e9 if k == 0 else cuts[k - 1]
        hi = 1e9 if k == 4 else cuts[k]
        g = [o[ykey] for o in obs if lo < o[key] <= hi]
        res.append((len(g), st.mean(g) if g else float("nan")))
    return res


def main():
    snap = load_price()
    fin = load_fin()
    val = load_val()
    dates = sorted(snap.keys())

    data = []
    for i, d in enumerate(dates[:-1]):
        dn = dates[i + 1]
        rec = []
        for c in snap[d]:
            r1, r2 = snap[d][c], snap.get(dn, {}).get(c)
            if not r2 or not r1.get("_adj") or not r2.get("_adj"):
                continue
            ret = r2["_adj"] / r1["_adj"] - 1
            if abs(ret) > 1.5:
                continue
            f, npg = f_score(fin.get(c, []), d)
            v = v_score(val.get(d, {}).get(c), npg)
            if f is None or v is None:
                continue
            rec.append([c, f, v, ret])
        if len(rec) < 80:
            continue
        um = st.mean([x[3] for x in rec])
        for x in rec:
            x.append(x[3] - um)
        data.append((d, dn, um, rec))

    obs = [x for _, _, _, rec in data for x in rec]
    nw = len(data)
    print("=" * 78)
    print(f"F/V 有效性验证（L1 沪深300）：{len(obs)} 观测 / {nw} 个独立窗口")
    print("=" * 78)

    for idx, name, mx in ((1, "F 基本面（19 分制）", 19), (2, "V 估值（7 分制）", 7)):
        ic, diff = [], []
        for d, dn, um, rec in data:
            ic.append(spear([x[idx] for x in rec], [x[4] for x in rec]))
            hi = [x[4] for x in rec if x[idx] > mx * 0.6]
            lo = [x[4] for x in rec if x[idx] < mx * 0.4]
            if hi and lo:
                diff.append(st.mean(hi) - st.mean(lo))
        print(f"\n【{name}】")
        print(f"  逐窗口 Rank IC：均值 {st.mean(ic):+.3f}   t={tstat(ic):+.2f}   "
              f"正窗口 {sum(1 for x in ic if x>0)}/{len(ic)}")
        print(f"  高分档减低分档：{st.mean(diff):+.2%}   t={tstat(diff):+.2f}   n={len(diff)} 窗口")

    # F+V 合成
    tot_ic, tot_diff = [], []
    for d, dn, um, rec in data:
        sc = [(x[1] / 19 + x[2] / 7) / 2 for x in rec]
        ex = [x[4] for x in rec]
        tot_ic.append(spear(sc, ex))
        q = sorted(sc)
        c80, c20 = q[int(len(q) * 0.8)], q[int(len(q) * 0.2)]
        hi = [e for s, e in zip(sc, ex) if s > c80]
        lo = [e for s, e in zip(sc, ex) if s <= c20]
        if hi and lo:
            tot_diff.append(st.mean(hi) - st.mean(lo))
    print(f"\n【F+V 标准化合成】")
    print(f"  逐窗口 Rank IC：均值 {st.mean(tot_ic):+.3f}   t={tstat(tot_ic):+.2f}")
    print(f"  最高 20% 减最低 20%：{st.mean(tot_diff):+.2%}   t={tstat(tot_diff):+.2f}")

    print("\n【F 分五档（合并观测，仅供参考，显著性以逐窗口 t 为准）】")
    print(f"  {'档':<5}{'n':>6}{'月超额':>10}{'胜率':>8}")
    q = sorted(o[1] for o in obs)
    cuts = [q[int(len(q) * p)] for p in (0.2, 0.4, 0.6, 0.8)]
    for k in range(5):
        lo = -1e9 if k == 0 else cuts[k - 1]
        hi = 1e9 if k == 4 else cuts[k]
        g = [o[4] for o in obs if lo < o[1] <= hi]
        if g:
            print(f"  Q{k+1:<4}{len(g):>6}{st.mean(g):>9.2%}{sum(1 for x in g if x>0)/len(g):>8.0%}")

    print("\n【V 分五档】")
    q = sorted(o[2] for o in obs)
    cuts = [q[int(len(q) * p)] for p in (0.2, 0.4, 0.6, 0.8)]
    for k in range(5):
        lo = -1e9 if k == 0 else cuts[k - 1]
        hi = 1e9 if k == 4 else cuts[k]
        g = [o[4] for o in obs if lo < o[2] <= hi]
        if g:
            print(f"  Q{k+1:<4}{len(g):>6}{st.mean(g):>9.2%}{sum(1 for x in g if x>0)/len(g):>8.0%}")

    print("\n【逐窗口明细】")
    print(f"  {'窗口':<12}{'n':>5}{'F-IC':>8}{'V-IC':>8}{'FV-IC':>8}")
    for d, dn, um, rec in data:
        print(f"  {d:<12}{len(rec):>5}"
              f"{spear([x[1] for x in rec], [x[4] for x in rec]):>8.3f}"
              f"{spear([x[2] for x in rec], [x[4] for x in rec]):>8.3f}"
              f"{spear([(x[1]/19+x[2]/7) for x in rec], [x[4] for x in rec]):>8.3f}")


if __name__ == "__main__":
    print("历史研究口径，不能作为现行策略证据；请先读复盘/口径勘误-2026-11-14.md",file=_sys.stderr)
    main()
