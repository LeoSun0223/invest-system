# -*- coding: utf-8 -*-
"""完整版影子回测：日线级，四条买入信号 + 止损 + 分批止盈 + 移动止盈 + 时间止损

数据：backtest/daily/{code}.json（600 只，2024-11-01 ~ 2026-10-30，前复权）

【规则实现（严格按 系统规则.md v1.8）】
入场（三选一，只在"回踩MA20"状态下判）：
  A 回踩确认：最低价触及 MA20 或 MA60、收盘在均线上方、成交量 < 5日均量×0.8
  B 突破确认：收盘 > 前 60 日最高价、成交量 > 5日均量×1.5
  D 二次确认：昨日出现 A/B，今日最低价 > 昨日最低价
  前置：收盘 ≥ MA60 且 MA20 > MA60 且 距MA20 ≤ +3%
出场（事件驱动，最多持有 20 个交易日）：
  止损：最低价 ≤ max(买入价×0.92, MA60×0.97) → 全仓出，按止损价成交
  一档：最高价 ≥ 买入价×1.20 → 卖 1/3
  二档：最高价 ≥ 买入价×1.40 → 再卖 1/3
  移动止盈：剩余仓位自买入后最高价回撤 ≥10% → 清
  到期：第 20 个交易日按收盘价结清剩余
  同一只标的持仓期内不重复开仓

【对照组】
  无止损：同样入场、同样止盈，但去掉止损条件（看止损到底贡献多少）
  全样本：每日等权持有一层全部标的

【偏差说明】
  1. 买入价用信号日收盘价（实盘应是次日开盘），会略微高估
  2. 止损按止损价成交，实际可能跳空低开成交在更低价
  3. 未计佣金印花税滑点（F 类换手低，成本影响见 analyze9）
"""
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
            vma5[i] = sum(v[i - 5:i]) / 5          # 不含当日，避免量比被自身污染
        if i >= 60:
            hh60[i] = max(h[i - 60:i])              # 不含当日
    return c, h, l, v, ma20, ma60, vma5, hh60


def trades_for(code, d, use_stop=True):
    rows = d["rows"]
    dates = [x["date"] for x in rows]
    c, h, l, v, ma20, ma60, vma5, hh60 = series(rows)
    n = len(c)
    out = []
    busy_until = -1
    prev_sig = False
    for i in range(61, n - 1):
        sig = False
        m20, m60, vm, hh = ma20[i], ma60[i], vma5[i], hh60[i]
        if not (m20 and m60 and vm):
            prev_sig = False
            continue
        pre = (c[i] >= m60) and (m20 > m60) and (c[i] / m20 - 1 <= 0.03)
        if pre and i > busy_until:
            # A 回踩确认
            a = ((l[i] <= m20 and c[i] > m20) or (l[i] <= m60 and c[i] > m60)) and v[i] < 0.8 * vm
            # B 突破确认
            b = hh and c[i] > hh and v[i] > 1.5 * vm
            # D 二次确认
            dd = prev_sig and l[i] > l[i - 1]
            sig = a or b
            if sig or dd:
                buy = c[i]
                stop = max(buy * 0.92, m60 * 0.97)
                t1, t2 = buy * 1.20, buy * 1.40
                stop = min(stop, buy * 0.995)
                # 事件推进
                left = 1.0
                realized = 0.0
                peak = buy
                exit_kind = "到期"
                hit1 = hit2 = False
                last_i = min(i + MAXHOLD, n - 1)
                for j in range(i + 1, last_i + 1):
                    if use_stop and l[j] <= stop:
                        realized += left * (stop / buy - 1)
                        left = 0.0
                        exit_kind = "止损"
                        break
                    if h[j] > peak:
                        peak = h[j]
                    if not hit1 and h[j] >= t1:
                        realized += (1 / 3) * 0.20
                        left -= 1 / 3
                        hit1 = True
                    if hit1 and not hit2 and h[j] >= t2:
                        realized += (1 / 3) * 0.40
                        left -= 1 / 3
                        hit2 = True
                        exit_kind = "二档"
                    if left > 0 and hit1 and peak > 0 and l[j] <= peak * 0.90:
                        realized += left * (peak * 0.90 / buy - 1)
                        left = 0.0
                        exit_kind = "移动止盈"
                        break
                if left > 0:
                    realized += left * (c[last_i] / buy - 1)
                out.append(dict(code=code, layer=d["layer"], date=dates[i], buy=buy,
                                ret=realized, exit=exit_kind, hold=last_i - i,
                                sig="A" if a else ("B" if b else "D")))
                busy_until = i + MAXHOLD
        prev_sig = bool(sig)
        if i > busy_until:
            busy_until = busy_until
    return out


def bench_series(data, layer):
    """每日等权持有一层全部标的的收益序列（近似大盘）"""
    bydate = defaultdict(list)
    for code, d in data.items():
        if d["layer"] != layer:
            continue
        r = d["rows"]
        for i in range(1, len(r)):
            if r[i - 1]["last"]:
                bydate[r[i]["date"]].append(r[i]["last"] / r[i - 1]["last"] - 1)
    return {k: st.mean(v) for k, v in bydate.items() if v}


def report(data, layer, nm):
    withq = []
    nostop = []
    for code, d in data.items():
        if d["layer"] != layer:
            continue
        withq += trades_for(code, d, True)
        nostop += trades_for(code, d, False)
    print(f"\n{'='*74}\n{nm}   标的 {sum(1 for d in data.values() if d['layer']==layer)} 只")
    if not withq:
        print("无交易")
        return
    for label, ts in (("有止损", withq), ("无止损", nostop)):
        rets = [t["ret"] for t in ts]
        print(f"\n[{label}] 笔数 {len(ts)}  胜率 {sum(1 for r in rets if r>0)/len(rets):.0%}  "
              f"平均 {st.mean(rets):+.2%}  中位 {st.median(rets):+.2%}  "
              f"最好 {max(rets):+.1%}  最差 {min(rets):+.1%}  平均持有 {st.mean([t['hold'] for t in ts]):.1f} 日")
        print(f"  出场：{dict(Counter(t['exit'] for t in ts).most_common())}")
        print(f"  信号来源：{dict(Counter(t['sig'] for t in ts).most_common())}")

    # 逐月组合：把当月所有交易等权
    bym = defaultdict(list)
    for t in withq:
        bym[t["date"][:7]].append(t["ret"])
    bym_n = defaultdict(list)
    for t in nostop:
        bym_n[t["date"][:7]].append(t["ret"])
    months = sorted(bym)
    print(f"\n[逐月组合] 月份 {len(months)}")
    print(f"  {'月份':<9}{'有止损':>9}{'无止损':>9}{'笔数':>6}")
    for m in months:
        print(f"  {m:<9}{st.mean(bym[m]):>8.2%}{st.mean(bym_n[m]):>9.2%}{len(bym[m]):>6}")
    if len(months) > 3:
        def stat(v):
            nav = 1.0
            for x in v:
                nav *= 1 + x
            peak = cc = 1.0
            mdd = 0
            for x in v:
                cc *= 1 + x
                peak = max(peak, cc)
                mdd = min(mdd, cc / peak - 1)
            vol = st.stdev(v) * math.sqrt(12)
            return st.mean(v), nav - 1, mdd, vol, (st.mean(v) * 12 / vol if vol else 0)
        a = stat([st.mean(bym[m]) for m in months])
        b = stat([st.mean(bym_n[m]) for m in months])
        print(f"\n  有止损：月均 {a[0]:+.2%}  累计 {a[1]:+.1%}  回撤 {a[2]:.1%}  夏普 {a[4]:.2f}")
        print(f"  无止损：月均 {b[0]:+.2%}  累计 {b[1]:+.1%}  回撤 {b[2]:.1%}  夏普 {b[4]:.2f}")
        d = [st.mean(bym[m]) - st.mean(bym_n[m]) for m in months]
        print(f"  止损贡献：{st.mean(d):+.2%}/月  t={st.mean(d)/(st.stdev(d)/math.sqrt(len(d))):+.2f}")

    bs = bench_series(data, layer)
    ex = [st.mean(bym[m]) - st.mean([v for k, v in bs.items() if k[:7] == m] or [0]) for m in months]
    print(f"  超额 vs 全样本等权：{st.mean(ex):+.2%}/月  t={st.mean(ex)/(st.stdev(ex)/math.sqrt(len(ex))):+.2f}  正月份 {sum(1 for x in ex if x>0)}/{len(ex)}")


if __name__ == "__main__":
    print("历史研究口径，不能作为现行策略证据；请先读复盘/口径勘误-2026-11-14.md",file=_sys.stderr)
    print("加载日线数据…")
    data = load()
    print(f"载入 {len(data)} 只（L1 {sum(1 for d in data.values() if d['layer']=='L1')} / L3 {sum(1 for d in data.values() if d['layer']=='L3')}）")
    report(data, "L1", "L1 沪深300 300 只")
    report(data, "L3", "L3 中证1000 300 只")
