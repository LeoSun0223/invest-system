# -*- coding: utf-8 -*-
"""第三批：把评价标准从「收益差」换成「风险调整后收益」

为什么补这一项：前两批 16 次检验全在看「哪组赚得多」，但用户真正的痛点是回撤
（从浮盈高点 -46.3%）。有些因子可能赚得不显著，但能把回撤砍掉一半——那对用户是正价值，
而前面的检验口径完全看不见这件事。

对每个因子取极端 20% 组，等权持有 1 个月，逐月滚出净值，算：
  年化收益、年化波动、最大回撤、夏普（无风险利率按 0）
"""
import importlib.util, os, statistics as st, math

spec = importlib.util.spec_from_file_location("a7", os.path.join(os.path.dirname(os.path.abspath(__file__)), "analyze7.py"))
a7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a7)

FACT = [("T 趋势", 1), ("F 基本", 2), ("V 估值", 3), ("M 资金", 4)]


# Historical research only. See 复盘/口径勘误-2026-11-14.md.
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))

def stats(rets):
    n = len(rets)
    if n < 6:
        return None
    ann_r = st.mean(rets) * 12
    ann_v = st.stdev(rets) * math.sqrt(12)
    nav, peak, mdd = 1.0, 1.0, 0.0
    for r in rets:
        nav *= (1 + r)
        peak = max(peak, nav)
        mdd = min(mdd, nav / peak - 1)
    shp = ann_r / ann_v if ann_v else float("nan")
    return ann_r, ann_v, mdd, shp


def run(layer, nm):
    data = a7.build(layer)
    print(f"\n{'#'*74}\n# {nm}   窗口 {len(data)}")
    base = [st.mean([x[5] for x in rec]) for _, rec in data]
    b = stats(base)
    print(f"{'组合':<16}{'年化均值':>10}{'年化波动':>10}{'月末回撤':>10}{'夏普':>8}{'月胜率':>8}")
    print(f"{'全样本等权':<16}{b[0]:>9.1%}{b[1]:>10.1%}{b[2]:>10.1%}{b[3]:>8.2f}"
          f"{sum(1 for r in base if r > 0)/len(base):>8.0%}")
    for name, idx in FACT:
        for side in ("高分组", "低分组"):
            rets = []
            for D, rec in data:
                g = [x for x in rec if x[idx] is not None]
                if len(g) < 40:
                    rets.append(0.0)
                    continue
                from invest.stats import extreme_weights
                weights=extreme_weights({x[0]:x[idx] for x in g},.2,side=='高分组')
                returns={x[0]:x[5] for x in g}
                rets.append(sum(w*returns[c] for c,w in weights.items()))
            s = stats(rets)
            if s:
                print(f"{name+' '+side:<16}{s[0]:>9.1%}{s[1]:>10.1%}{s[2]:>10.1%}{s[3]:>8.2f}"
                      f"{sum(1 for r in rets if r > 0)/len(rets):>8.0%}")


if __name__ == "__main__":
    print("历史研究口径，不能作为现行策略证据；请先读复盘/口径勘误-2026-11-14.md",file=_sys.stderr)
    run("L1", "L1 沪深300（大盘 300 只）")
    run("L3", "L3 中证1000（小盘 100 只）")
    print("\n注：单月等权、不扣成本。夏普按无风险利率 0 算，与基金业常用口径不同，只做横向比较。")

# 月末样本不支持日频最大回撤；stats()[0]是算术年化均值，非CAGR。
