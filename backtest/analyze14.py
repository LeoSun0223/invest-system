# -*- coding: utf-8 -*-
"""完整版影子回测 · 最终统计口径（次日开盘买、止损跳空按开盘价成交）"""
import json, glob, os, statistics as st, math
from collections import Counter, defaultdict

BASE = os.path.dirname(os.path.abspath(__file__))
DAILY = os.path.join(BASE, "daily")
MAXHOLD = 20


# Historical research only. See 复盘/口径勘误-2026-11-14.md.
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))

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


def trades_for(data, layer, use_stop=True):
    res, bench = [], defaultdict(list)
    for code, d in data.items():
        rows = d["rows"]
        for i in range(1, len(rows)):
            if rows[i - 1]["last"]:
                bench[rows[i]["date"]].append(rows[i]["last"] / rows[i - 1]["last"] - 1)
        if d["layer"] != layer:
            continue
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
                    stop = min(max(buy * 0.92, m60 * 0.97), buy * 0.995)
                    t1, t2 = buy * 1.20, buy * 1.40
                    left, real, peak = 1.0, 0.0, buy
                    h1 = h2 = False
                    kind = "到期"
                    li = min(bi + MAXHOLD, n - 1)
                    for j in range(bi + 1, li + 1):
                        if use_stop and l[j] <= stop:
                            px = min(stop, op[j])
                            real += left * (px / buy - 1)
                            left = 0.0
                            kind = "止损"
                            break
                        peak = max(peak, h[j])
                        if not h1 and h[j] >= t1:
                            real += (1 / 3) * 0.20
                            left -= 1 / 3
                            h1 = True
                        if h1 and not h2 and h[j] >= t2:
                            real += (1 / 3) * 0.40
                            left -= 1 / 3
                            h2 = True
                            kind = "二档"
                        if left > 0 and h1 and l[j] <= peak * 0.90:
                            real += left * (peak * 0.90 / buy - 1)
                            left = 0.0
                            kind = "移动止盈"
                            break
                    if left > 0:
                        real += left * (c[li] / buy - 1)
                    res.append({"code": code, "date": dates[i], "ret": real, "exit": kind,
                                "sig": "A" if a else ("B" if b else "D"), "hold": li - bi})
                    busy = i + MAXHOLD
            prev = hit
    return res, bench


def monthly(ts):
    g = defaultdict(list)
    for t in ts:
        g[t["date"][:7]].append(t["ret"])
    ms = sorted(g)
    return ms, [st.mean(g[m]) for m in ms]


def bench_monthly(bench, months):
    out = []
    for m in months:
        vals = [r for k, v in bench.items() if k[:7] == m for r in v]
        out.append(st.mean(vals) if vals else 0.0)
    return out


def mstat(v):
    nav = 1.0
    for x in v:
        nav *= 1 + x
    pk = cc = 1.0
    mdd = 0.0
    for x in v:
        cc *= 1 + x
        pk = max(pk, cc)
        mdd = min(mdd, cc / pk - 1)
    vol = st.stdev(v) * math.sqrt(12)
    return st.mean(v), nav - 1, mdd, vol, (st.mean(v) * 12 / vol if vol else 0.0)


if __name__ == "__main__":
    print("历史研究口径，不能作为现行策略证据；请先读复盘/口径勘误-2026-11-14.md",file=_sys.stderr)
    data = load()
    print(f"载入 {len(data)} 只（L1 {sum(1 for d in data.values() if d['layer']=='L1')} / "
          f"L3 {sum(1 for d in data.values() if d['layer']=='L3')}）")
    print(f"\n{'层':<4}{'版本':<8}{'笔数':>6}{'胜率':>6}{'均笔':>8}{'持有':>6}{'月均':>8}{'累计':>8}{'回撤':>8}{'夏普':>6}{'超额':>8}{'t':>6}  正月")
    allv = {}
    for layer in ("L1", "L3"):
        ts_s, bench = trades_for(data, layer, True)
        ts_n, _ = trades_for(data, layer, False)
        vv = {}
        for lab, ts in (("有止损", ts_s), ("无止损", ts_n)):
            months, v = monthly(ts)
            bch = bench_monthly(bench, months)
            ex = [a - b for a, b in zip(v, bch)]
            s = mstat(v)
            rets = [t["ret"] for t in ts]
            tt = st.mean(ex) / (st.stdev(ex) / math.sqrt(len(ex))) if len(ex) > 2 else float("nan")
            vv[lab] = v
            print(f"{layer:<4}{lab:<8}{len(ts):>6}{sum(1 for r in rets if r>0)/len(rets):>5.0%}"
                  f"{st.mean(rets):>+8.2%}{st.mean([t['hold'] for t in ts]):>6.0f}"
                  f"{s[0]:>+8.2%}{s[1]:>+8.1%}{s[2]:>8.1%}{s[4]:>6.2f}{st.mean(ex):>+8.2%}{tt:>+6.2f}"
                  f"  {sum(1 for x in ex if x>0)}/{len(ex)}")
        dd = [a - b for a, b in zip(vv["有止损"], vv["无止损"])]
        print(f"     └ 止损贡献 {st.mean(dd):+.2%}/月  t={st.mean(dd)/(st.stdev(dd)/math.sqrt(len(dd))):+.2f}")
        print(f"     信号 {dict(Counter(t['sig'] for t in ts_s))} | 出场 {dict(Counter(t['exit'] for t in ts_s).most_common())}")
        allv[layer] = vv
    print("\n口径：次日开盘买入；止损跳空时按开盘价成交；最多持有 20 个交易日；未计交易成本。")
    from invest.stats import bonferroni
    print(f"探索比较至少6项（2层×有/无止损及止损差），有效月窗口{len(ex)}，双侧Bonf临界t={bonferroni(len(ex),6):.4f}；旧基准为同层等权，非现行ETF基准。")
