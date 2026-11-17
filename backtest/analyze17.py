# -*- coding: utf-8 -*-
"""诊断二：F19 的分数档本身是否单调对应未来收益。

F19 只有 8 种取值（6/8/5 三项的幂集），门槛 >5 实际只排除了 0 分和 5 分。
如果分数越高收益越好，那这套权重成立；如果 8 分（仅净利加速）跑不过 6 分
（仅营收正）甚至跑不过 0 分，说明权重给了错的东西。

保利发展 T672c06f 就是 8 分档：营收 −8.4%、ROE 0.30%，只靠「净利由负转正」过关。

t 值按独立时间窗口算（23 个），同一窗口内多只股票不算独立观测。
三种口径 × 两层 = 待检验次数见文末，Bonferroni 临界 t≈2.9。
"""
import math
import statistics as st

import analyze7 as A
from analyze16 import build


def tstat(v):
    if len(v) < 3:
        return float('nan')
    m, s = st.mean(v), st.stdev(v)
    return m / (s / math.sqrt(len(v))) if s else 0.0


LABEL = {19: '19 三项全得', 14: '14 营收正+净利加速', 13: '13 净利加速+ROE>8',
         11: '11 营收正+ROE>8', 8: '8 仅净利加速', 6: '6 仅营收正', 5: '5 仅ROE>8', 0: '0 全无'}


def run(layer, basis):
    data = build(layer, basis)
    buckets = {}
    for day, rows in data:
        by = {}
        for code, excess, comp in rows:
            if comp is None:
                continue
            by.setdefault(comp['score'], []).append(excess)
        for score, vals in by.items():
            if len(vals) >= 3:
                buckets.setdefault(score, []).append((st.mean(vals), len(vals)))
    print(f"\n{'=' * 74}\n{layer} · {basis} · {len(data)} 窗口")
    print(f"  {'档':<22}{'窗口':>5}{'均只数':>8}{'超额':>9}{'t':>7}{'正窗口':>9}")
    for score in sorted(buckets, reverse=True):
        pairs = buckets[score]
        v = [p[0] for p in pairs]
        pos = sum(1 for x in v if x > 0)
        print(f"  {LABEL.get(score, str(score)):<22}{len(v):>5}{st.mean([p[1] for p in pairs]):>8.1f}"
              f"{st.mean(v):>8.2%}{tstat(v):>7.2f}{pos:>6}/{len(v)}")
    return buckets


if __name__ == '__main__':
    for layer in ('L1', 'L3'):
        for basis in ('cumulative', 'quarterly'):
            try:
                run(layer, basis)
            except Exception as exc:
                print(f"\n[{layer} · {basis}] 失败：{type(exc).__name__}: {exc}")
