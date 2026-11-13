# -*- coding: utf-8 -*-
"""粗化版影子回测：用 24 个月末快照，模拟 v1.8 的「回踩MA20 买入 + 止损 + 分批止盈」

【三个必须知道的简化】
1. 月频，判不了日线信号。入场只看「回踩MA20」，无法验证 A 的缩量、B 的放量、C 的振幅条件。
2. 止损只在月末检查。中途跌破又收回的，月频看不见 → 会**高估**收益。
3. 不模拟时间止损（20个交易日±5%减半）。月持有期正好≈20交易日，加入会系统性压低收益，留待完整版验证。

【规则（与 v1.8 一致）】
  入场：收盘 ≥ MA60、MA20 > MA60、距MA20 ≤ +3%（回踩区）
  止损：max(买入价×0.92, MA60×0.97)，月末收盘 ≤ 止损价即按止损价结算
  止盈：≥+20% 减1/3、≥+40% 再减1/3，剩余按月末价
  持有：1 个月（下一个月末结算）
  不计成本（F 类标的换手低，成本影响已在 analyze9 验证过）

【输出】逐月组合收益、单笔胜率、出场分布、vs 全样本超额、t 值、最大回撤
"""
import importlib.util, os, statistics as st, math
from collections import Counter

spec = importlib.util.spec_from_file_location("a7", os.path.join(os.path.dirname(os.path.abspath(__file__)), "analyze7.py"))
a7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a7)


# Historical research only. See 复盘/口径勘误-2026-11-14.md.
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))

def tstat(v):
    if len(v) < 3:
        return float("nan")
    m, s = st.mean(v), st.stdev(v)
    return m / (s / math.sqrt(len(v))) if s else 0.0


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def run(layer, nm):
    if layer == "L1":
        snap, dates, _ = a7.load_L1()
    else:
        snap, dates = a7.load_L3()
    for D in snap:
        for c, r in snap[D].items():
            r["_adj"] = a7.adj_px(r)

    trades = []          # (D, code, ret, exit, d20, buf)
    port = []            # 逐月：策略组合收益
    bench = []           # 逐月：全样本等权收益
    cnt = []
    for i in range(len(dates) - 1):
        D, Dn = dates[i], dates[i + 1]
        allr = [r["_adj"] for r in snap[D].values() if r.get("_adj")]
        if len(allr) < 60:
            continue
        bench.append(st.mean([snap[Dn][c]["_adj"] / snap[D][c]["_adj"] - 1
                              for c in snap[D] if snap[D][c].get("_adj") and snap.get(Dn, {}).get(c, {}).get("_adj")]))
        picks = []
        for c, r in snap[D].items():
            p = r.get("_adj")
            ma = r.get("ma") or {}
            m20, m60 = num(ma.get("MA_20")), num(ma.get("MA_60"))
            rn = snap.get(Dn, {}).get(c)
            if not (p and m20 and m60 and rn and rn.get("_adj")):
                continue
            if p < m60 or m20 <= m60:
                continue
            d20 = p / m20 - 1
            if d20 > 0.03 or d20 < -0.05:
                continue
            pn = rn["_adj"]
            stop = max(p * 0.92, m60 * 0.97)
            if pn <= stop:
                ret, ex = stop / p - 1, "止损"
            elif pn >= p * 1.4:
                ret, ex = ((pn / p - 1) + 0.20 + 0.40) / 3, "二档"
            elif pn >= p * 1.2:
                ret, ex = ((pn / p - 1) * 2 + 0.20) / 3, "一档"
            else:
                ret, ex = pn / p - 1, "到期"
            picks.append((c, ret, ex, d20, p / m60 - 1))
        cnt.append(len(picks))
        if picks:
            port.append(st.mean([x[1] for x in picks]))
            for x in picks:
                trades.append((D, x[0], x[1], x[2], x[3], x[4]))
        else:
            port.append(0.0)

    n = min(len(port), len(bench))
    port, bench = port[:n], bench[:n]
    ex = [a - b for a, b in zip(port, bench)]

    print(f"\n{'#'*72}\n# {nm}")
    print(f"窗口 {n} ｜ 总笔数 {len(trades)} ｜ 平均每窗口 {st.mean(cnt):.1f} 只")
    if not trades:
        print("没有合格入场，无法评估")
        return
    rets = [t[2] for t in trades]
    print(f"\n单笔：平均 {st.mean(rets):+.2%}  中位 {st.median(rets):+.2%}  "
          f"胜率 {sum(1 for r in rets if r > 0)/len(rets):.0%}  "
          f"最好 {max(rets):+.1%}  最差 {min(rets):+.1%}")
    print(f"出场分布：{dict(Counter(t[3] for t in trades))}")
    print(f"\n逐月组合（等权买入当月全部符合条件的标的）：")
    print(f"  策略月均 {st.mean(port):+.2%} ｜ 全样本月均 {st.mean(bench):+.2%} ｜ "
          f"超额 {st.mean(ex):+.2%}  t={tstat(ex):+.2f}  正窗口 {sum(1 for x in ex if x>0)}/{len(ex)}")
    nav = 1.0
    for r in port:
        nav *= 1 + r
    navb = 1.0
    for r in bench:
        navb *= 1 + r
    print(f"  累计净值：策略 {nav:.3f}（{nav-1:+.1%}） vs 全样本 {navb:.3f}（{navb-1:+.1%}）")
    peak = mdd = 0
    c = 1.0
    for r in port:
        c *= 1 + r
        peak = max(peak, c)
        mdd = min(mdd, c / peak - 1)
    print(f"  最大回撤 {mdd:.1%}")
    vol = st.stdev(port) * math.sqrt(12)
    print(f"  年化波动 {vol:.1%} ｜ 夏普(无风险0) {st.mean(port)*12/vol:.2f}")


if __name__ == "__main__":
    print("历史研究口径，不能作为现行策略证据；请先读复盘/口径勘误-2026-11-14.md",file=_sys.stderr)
    run("L1", "L1 沪深300（大盘 300 只）")
    run("L3", "L3 中证1000（小盘 100 只）")
    print("""
注：本回测为粗化版，三个已知偏差——
  1. 判不了日线成交量/振幅条件（闸门3 的 A/B/C 实际口径未验证）
  2. 止损只在月末检查，中途跌破又收回的看不见 → 高估收益
  3. 未模拟时间止损（20交易日±5%减半）
""")
