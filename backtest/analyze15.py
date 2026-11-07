# -*- coding: utf-8 -*-
"""资金约束版回测：最多 8 只并发持仓、单只 1/8 资金、按真实换手扣成本。
回答两个问题：①每天扫描是否产生交易成本 ②实盘换手率对应的真实月成本是多少。
"""
import json, glob, os, statistics as st, math
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
DAILY = os.path.join(BASE, "daily")
MAXHOLD = 20
SLOTS = 8          # 最多 8 只并发持仓（规则：持仓 6-10 只）
UNIT = 1.0 / SLOTS


def load():
    out = {}
    for f in glob.glob(os.path.join(DAILY, "*.json")):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        r = d.get("rows") or []
        if len(r) < 80:
            continue
        out[d["code"]] = dict(layer=d.get("layer"), name=d.get("name"),
                              rows=sorted(r, key=lambda x: x["date"]))
    return out


def series(rows):
    c = [x["last"] for x in rows]
    h = [x["high"] for x in rows]
    l = [x["low"] for x in rows]
    v = [x["volume"] for x in rows]
    n = len(c)
    ma20 = [None] * n
    ma60 = [None] * n
    vma5 = [None] * n
    hh60 = [None] * n
    for i in range(n):
        if i >= 19:
            ma20[i] = sum(c[i - 19:i + 1]) / 20
        if i >= 59:
            ma60[i] = sum(c[i - 59:i + 1]) / 60
        if i >= 5:
            vma5[i] = sum(v[i - 5:i]) / 5
        if i >= 60:
            hh60[i] = max(h[i - 60:i])
    return c, h, l, v, ma20, ma60, vma5, hh60


def detailed(data, layer, stop_mult=0.92, ma_mult=0.97):
    """返回每笔完整事件流：入场日/买入价/分批卖出事件/每日收盘。"""
    raw = []
    for code, d in data.items():
        if d["layer"] != layer:
            continue
        rows = d["rows"]
        dates = [x["date"] for x in rows]
        op = [x["open"] for x in rows]
        c, h, l, v, ma20, ma60, vma5, hh60 = series(rows)
        n = len(c)
        busy, prev = -1, False
        for i in range(61, n - 2):
            m20, m60, vm, hh = ma20[i], ma60[i], vma5[i], hh60[i]
            if not (m20 and m60 and vm):
                prev = False
                continue
            pre = (c[i] >= m60) and (m20 > m60) and (c[i] / m20 - 1 <= 0.03)
            hit = False
            if pre and i > busy:
                a = ((l[i] <= m20 and c[i] > m20) or (l[i] <= m60 and c[i] > m60)) and v[i] < 0.8 * vm
                b = bool(hh) and c[i] > hh and v[i] > 1.5 * vm
                dd = prev and l[i] > l[i - 1]
                hit = a or b or dd
                if hit:
                    bi = i + 1
                    if bi >= n:
                        prev = False
                        continue
                    buy = op[bi]
                    if not buy:
                        prev = False
                        continue
                    stop = min(max(buy * stop_mult, m60 * ma_mult), buy * 0.995)
                    t1, t2 = buy * 1.20, buy * 1.40
                    events = []          # [(date_idx, frac, price)]
                    left, peak = 1.0, buy
                    h1 = h2 = False
                    kind = "到期"
                    li = min(bi + MAXHOLD, n - 1)
                    for j in range(bi + 1, li + 1):
                        if l[j] <= stop:
                            px = min(stop, op[j])
                            events.append((j, left, px))
                            left = 0.0
                            kind = "止损"
                            break
                        peak = max(peak, h[j])
                        if not h1 and h[j] >= t1:
                            events.append((j, 1 / 3, t1))
                            left -= 1 / 3
                            h1 = True
                        if h1 and not h2 and h[j] >= t2:
                            events.append((j, 1 / 3, t2))
                            left -= 1 / 3
                            h2 = True
                            kind = "二档"
                        if left > 0 and h1 and l[j] <= peak * 0.90:
                            events.append((j, left, peak * 0.90))
                            left = 0.0
                            kind = "移动止盈"
                            break
                    if left > 0:
                        events.append((li, left, c[li]))
                    exit_idx = events[-1][0]
                    raw.append(dict(
                        code=code, entry_date=dates[bi], buy=buy, kind=kind, sig="A" if a else ("B" if b else "D"),
                        events=[(dates[j], f, px) for j, f, px in events],
                        exit_date=dates[exit_idx],
                        closes={dates[k]: c[k] for k in range(bi, exit_idx + 1)},
                    ))
                    busy = i + MAXHOLD
            prev = hit
    return raw


def simulate(raw, pxmap, alldates, slots=SLOTS, cost=0.0015):
    """cost = 单边成本（买入和卖出各扣一次）。返回日净值、成交/放弃笔数、月换手。"""
    raw = sorted(raw, key=lambda x: (x["entry_date"], x["code"]))
    cash = 1.0
    unit = 1.0 / slots
    open_pos = []
    taken = skipped = 0
    navs = {}
    buy_by_day = defaultdict(float)
    sell_by_day = defaultdict(float)
    entry_by_day = defaultdict(list)
    for t in raw:
        entry_by_day[t["entry_date"]].append(t)

    for d in alldates:
        # 1) 卖出事件
        for p in list(open_pos):
            for (ed, frac, price) in p["t"]["events"]:
                if ed == d:
                    proceeds = p["shares"] * frac * price * (1 - cost)
                    cash += proceeds
                    sell_by_day[d] += p["shares"] * frac * price
                    p["sold"] += frac
            if p["sold"] >= 1 - 1e-9:
                open_pos.remove(p)
        # 2) 开仓
        for t in entry_by_day.get(d, []):
            if len(open_pos) >= slots or cash < unit * 0.999:
                skipped += 1
                continue
            cash -= unit
            shares = unit * (1 - cost) / t["buy"]
            open_pos.append({"t": t, "shares": shares, "sold": 0.0})
            buy_by_day[d] += unit
            taken += 1
        # 3) 净值
        mv = 0.0
        for p in open_pos:
            c = p["t"]["closes"].get(d)
            if c is None:
                c = p["t"]["buy"]
            mv += p["shares"] * (1 - p["sold"]) * c
        navs[d] = cash + mv
    return navs, taken, skipped, buy_by_day, sell_by_day


def monthly_nav(navs):
    """日净值 → 月末净值序列。"""
    last = {}
    for d, v in navs.items():
        last[d[:7]] = v
    ms = sorted(last)
    vals = [last[m] for m in ms]
    rets = [vals[0] - 1.0] + [vals[i] / vals[i - 1] - 1 for i in range(1, len(vals))]
    return ms, rets, vals


def stat(v):
    nav = 1.0
    for x in v:
        nav *= 1 + x
    pk = cc = 1.0
    mdd = 0.0
    for x in v:
        cc *= 1 + x
        pk = max(pk, cc)
        mdd = min(mdd, cc / pk - 1)
    vol = st.stdev(v) * math.sqrt(12) if len(v) > 2 else 0
    return st.mean(v), nav - 1, mdd, vol, (st.mean(v) * 12 / vol if vol else 0)


if __name__ == "__main__":
    data = load()
    alldates = sorted({x["date"] for d in data.values() for x in d["rows"]})
    print(f"载入 {len(data)} 只，交易日 {len(alldates)} 个（{alldates[0]} → {alldates[-1]}）\n")

    for layer, nm in (("L1", "沪深300"), ("L3", "中证1000")):
        raw = detailed(data, layer)
        pxmap = {c: {x["date"]: x["last"] for x in d["rows"]} for c, d in data.items() if d["layer"] == layer}
        print(f"=== {nm}：信号 {len(raw)} 笔，平均每月 {len(raw)/21:.1f} 笔（全信号理想口径）===\n")
        print(f"{'单边成本':<10}{'成交':>6}{'放弃':>6}{'执行率':>7}{'月均':>8}{'累计':>8}{'回撤':>8}{'夏普':>7}{'月换手':>8}{'月成本':>8}")
        for cost in (0.0, 0.0005, 0.0010, 0.0015, 0.0020):
            navs, taken, skipped, buy, sell = simulate(raw, pxmap, alldates, cost=cost)
            ms, rets, vals = monthly_nav(navs)
            s = stat(rets)
            # 月换手 = 月卖出金额 / 平均净值
            turn = []
            mc = []
            for i, m in enumerate(ms):
                sv = sum(v for k, v in sell.items() if k[:7] == m)
                av = vals[i]
                turn.append(sv / av if av else 0)
                mc.append(sv / av * cost if av else 0)
            print(f"{cost*100:<10.2f}{taken:>6}{skipped:>6}{taken/(taken+skipped):>7.0%}"
                  f"{s[0]:>+8.2%}{s[1]:>+8.1%}{s[2]:>8.1%}{s[4]:>7.2f}{st.mean(turn):>8.1%}{st.mean(mc):>8.2%}")
        print()

    # 基准：L1 全样本等权，同样扣成本（买入持有，只在首尾各一次）
    print("=== 基准对照 ===")
    l1 = [d for d in data.values() if d["layer"] == "L1"]
    byday = defaultdict(list)
    for d in l1:
        rows = d["rows"]
        for i in range(1, len(rows)):
            if rows[i - 1]["last"]:
                byday[rows[i]["date"]].append(rows[i]["last"] / rows[i - 1]["last"] - 1)
    ds = sorted(byday)
    dr = [st.mean(byday[x]) for x in ds]
    bnav = {}
    v = 1.0
    for d, r in zip(ds, dr):
        v *= 1 + r
        bnav[d] = v
    ms, rets, vals = monthly_nav(bnav)
    s = stat(rets)
    print(f"L1 全样本等权（买入持有）      月均 {s[0]:+.2%}  累计 {s[1]:+.1%}  回撤 {s[2]:.1%}  夏普 {s[4]:.2f}")
    print(f"  若首尾各扣一次 0.15%：累计 {(1+s[1])*(1-0.003)-1:+.1%}  年化成本约 0.30%/12×次数")
