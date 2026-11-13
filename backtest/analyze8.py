# -*- coding: utf-8 -*-
"""门槛验证：得分率 55% / 65% / 75% 这三条线有没有意义

口径（与 v1.6 一致）：
  total96 = T(26) + [M1(8 或 0) + 8.5 中性] + [F19 + 3 中性] + [V7 + 6.5 中性]
  分母恒 96。缺项中性分 = 满分 50%。
  注意：回测口径下理论最高只有 26+16.5+22+13.5 = 78 分 → 得分率上限 81.3%，这是数据可得性决定的，不是股票不行。

检验三件事：
  A. 门槛二分类：pct>=X 组 vs <X 组，后续一个月超额差
  B. 单调性：pct 五等分，看是否单调
  C. 组合模拟：只买 pct>=X 的股票，等权持有一个月，逐窗口算收益与超额，对比全样本
"""
import importlib.util, os, statistics as st, math
from collections import defaultdict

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


def total96(x):
    t, f, v, m1 = x[1], x[2], x[3], x[4]
    if t is None or f is None or v is None or m1 is None:
        return None
    return t + ((8 if m1 > 0 else 0) + 8.5) + (f + 3) + (v + 6.5)


def run(layer, nm):
    data = a7.build(layer)
    rows = []          # (window, pct, excess, ret, raw_ret)
    for D, rec in data:
        for x in rec:
            s = total96(x)
            if s is None:
                continue
            rows.append((D, s / 96 * 100, x[7], x[5]))
    print(f"\n{'#'*64}\n# {nm}   窗口 {len(data)}  观测 {len(rows)}")
    pcts = sorted(r[1] for r in rows)
    print(f"得分率分布：min {pcts[0]:.1f}%  p25 {pcts[len(pcts)//4]:.1f}%  中位 {pcts[len(pcts)//2]:.1f}%  "
          f"p75 {pcts[len(pcts)*3//4]:.1f}%  p90 {pcts[len(pcts)*9//10]:.1f}%  max {pcts[-1]:.1f}%")
    print(f"（回测口径上限 81.3%：M 缺 4 子项、F 缺一致预期、V 缺 PE 分位）")

    # A. 门槛二分类
    print(f"\nA. 门槛二分类（逐窗口算，n=窗口数）")
    print(f"  {'门槛':<8}{'进组数':>8}{'进组超额':>10}{'其余超额':>10}{'差':>9}{'t':>7}{'正窗口':>8}")
    for th in (50, 55, 60, 65, 70, 75):
        d, ins, outs = [], [], []
        for D, rec in data:
            g = [(s / 96 * 100, x[7]) for x in rec if (s := total96(x)) is not None]
            if len(g) < 30:
                continue
            hi = [e for p, e in g if p >= th]
            lo = [e for p, e in g if p < th]
            if len(hi) < 3 or len(lo) < 3:
                continue
            d.append(st.mean(hi) - st.mean(lo))
            ins += hi
            outs += lo
        if d:
            print(f"  ≥{th}%{'':<4}{len(ins):>8}{st.mean(ins):>9.2%}{st.mean(outs):>10.2%}"
                  f"{st.mean(d):>8.2%}{tstat(d):>7.2f}{sum(1 for x in d if x>0)}/{len(d):<6}")

    # B. 五等分单调性
    print(f"\nB. 得分率五等分（合并观测）")
    print(f"  {'档':<6}{'区间':>16}{'n':>7}{'超额':>9}{'胜率':>7}")
    borders = [pcts[int(len(pcts) * k / 5)] for k in range(1, 5)]
    buckets = defaultdict(list)
    for D, p, e, r in rows:
        k = sum(1 for b in borders if p >= b)
        buckets[k].append(e)
    for k in range(5):
        g = buckets[k]
        lo_ = "-inf" if k == 0 else f"{borders[k-1]:.1f}"
        hi_ = "inf" if k == 4 else f"{borders[k]:.1f}"
        print(f"  Q{k+1:<5}{lo_+'~'+hi_:>16}{len(g):>7}{st.mean(g):>8.2%}{sum(1 for y in g if y>0)/len(g):>7.0%}")

    # C. 组合模拟
    print(f"\nC. 组合模拟：只买 pct>=X 的股票，等权持有一个月")
    print(f"  {'门槛':<8}{'平均只数':>9}{'组合月收益':>11}{'全样本月收益':>13}{'超额':>9}{'t':>7}")
    for th in (0, 50, 55, 60, 65, 70, 75):
        pr, ar, cnt = [], [], []
        for D, rec in data:
            g = [(x[5], x[7], total96(x)) for x in rec if total96(x) is not None]
            if len(g) < 30:
                continue
            sel = [x[0] for x in g if x[2] / 96 * 100 >= th]
            if len(sel) < 3:
                continue
            pr.append(st.mean(sel))
            ar.append(st.mean([x[0] for x in g]))
            cnt.append(len(sel))
        if pr:
            ex = [p - a for p, a in zip(pr, ar)]
            lab = "全样本" if th == 0 else f"≥{th}%"
            print(f"  {lab:<8}{st.mean(cnt):>9.1f}{st.mean(pr):>10.2%}{st.mean(ar):>13.2%}"
                  f"{st.mean(ex):>8.2%}{tstat(ex):>7.2f}")


if __name__ == "__main__":
    print("历史研究口径，不能作为现行策略证据；请先读复盘/口径勘误-2026-11-14.md",file=_sys.stderr)
    run("L1", "L1 沪深300")
    run("L3", "L3 中证1000")
