# -*- coding: utf-8 -*-
"""交易成本模拟：把前面所有结论从"毛收益"换成"净收益"

背景：analyze7/8 的 F 排除器、门槛组合、Q5 全都是毛收益，一次换手成本都没扣。
月频调仓，单边成本 c（佣金+印花税+滑点），一次全换手成本 = 2c。

方法：
  1. 按窗口生成组合持仓（等权）
  2. 相邻窗口算真实换手：
       卖出比例 S = |A\\B| / n_A        （旧持仓中不再持有的部分）
       买入比例 B = |B\\A| / n_B        （新持仓中新增的部分）
       该期成本率 = c * (S + B)        ；全换手时 = 2c
  3. 净收益 = 毛收益 - 成本率，逐窗口算超额、t

策略：
  - 全样本等权（基准，换手≈0）
  - F>5 排除器（唯一有重复证据的发现）
  - F<=5（被排除的那一端，对照）
  - 得分率 >= 55/65/75%
  - Q5（得分率前 20%）
"""
import importlib.util, os, statistics as st, math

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


STRATS = [
    ("全样本等权", lambda x: True),
    ("F>5 排除器", lambda x: x[2] is not None and x[2] > 5),
    ("F<=5 被排除", lambda x: x[2] is not None and x[2] <= 5),
    ("得分率>=55%", lambda x: (s := total96(x)) is not None and s / 96 * 100 >= 55),
    ("得分率>=65%", lambda x: (s := total96(x)) is not None and s / 96 * 100 >= 65),
    ("得分率>=75%", lambda x: (s := total96(x)) is not None and s / 96 * 100 >= 75),
]

COSTS = (0.0, 0.0005, 0.0010, 0.0015, 0.0025)   # 单边成本（不含税则更低的券商佣金+滑点起）


def run(layer, nm, q5=True):
    data = a7.build(layer)
    print(f"\n{'#'*70}\n# {nm}   窗口 {len(data)}")

    # 逐窗口持仓 + 毛收益
    strats = list(STRATS)
    # Q5 需要全样本分位，单独构造
    picks = {}   # name -> [(window, [codes], gross_ret)]
    for name, cond in strats:
        picks[name] = []
    picks["Q5 前20%"] = []

    bench = []   # 全样本毛收益（逐窗口）
    for D, rec in data:
        codes_all = [x[0] for x in rec]
        s_all = [total96(x) for x in rec]
        ok = [(x[0], x[5], s) for x, s in zip(rec, s_all) if s is not None]
        bench.append(st.mean([x[5] for x in rec]))
        ps = sorted(s for _, _, s in ok)
        q5cut = ps[int(len(ps) * 0.8)] if ps else None
        for name, cond in strats:
            sel = [x for x in rec if cond(x)]
            if len(sel) < 3:
                picks[name].append((D, None, None))
                continue
            picks[name].append((D, [x[0] for x in sel], st.mean([x[5] for x in sel])))
        if q5:
            sel = [(x[0], x[5]) for x in rec if (s := total96(x)) is not None and s >= q5cut]
            picks["Q5 前20%"].append((D, [c for c, _ in sel], st.mean([r for _, r in sel])) if len(sel) >= 3 else (D, None, None))

    print(f"\n{'策略':<14}{'只数':>6}{'毛超额':>9}{'月换手':>8}{'毛t':>7}", end="")
    for c in COSTS[1:]:
        print(f"{'净'+f'{c*100:.2f}%':>10}", end="")
    print(f"{'盈亏平衡':>9}")

    for name, _ in list(strats) + ([("Q5 前20%", None)] if q5 else []):
        rows = picks[name]
        gross_ex, net_by_c = [], {c: [] for c in COSTS}
        turn = []
        prev = None
        for i, (D, codes, r) in enumerate(rows):
            if codes is None:
                prev = None
                continue
            # Actual pre-rebalance weights drift with prior returns; initial entry is one side.
            from invest.stats import rebalance_turnover,drift_weights
            target={c:1/len(codes) for c in codes}
            t=rebalance_turnover(prev or {},target)/2
            return_map={x[0]:x[5] for x in data[i][1]}
            prev=drift_weights(target,return_map)
            turn.append(t)
            ex = r - bench[i]
            gross_ex.append(ex)
            for c in COSTS:
                net_by_c[c].append(ex - c * (2 * t))
        if not gross_ex:
            continue
        line = (f"{name:<14}{st.mean([len(r[1]) for r in rows if r[1]]):>6.1f}"
                f"{st.mean(gross_ex):>8.2%}{st.mean(turn):>8.1%}{tstat(gross_ex):>7.2f}")
        be = None
        for c in COSTS[1:]:
            ne = net_by_c[c]
            line += f"{st.mean(ne):>9.2%}"
            if be is None and st.mean(ne) <= 0 < st.mean(gross_ex):
                be = c
        # 精确盈亏平衡点
        bex = st.mean(gross_ex) / (2 * st.mean(turn)) if st.mean(turn) else float("inf")
        print(line + f"{bex*100:>8.2f}%")

    print("注：换手含首次建仓（记满仓一次）。净超额已按逐窗口真实换手扣成本；"
          "\n    盈亏平衡 = 毛超额 / (2*平均换手)，含义是单边成本超过该值时策略归零。")


if __name__ == "__main__":
    print("历史研究口径，不能作为现行策略证据；请先读复盘/口径勘误-2026-11-14.md",file=_sys.stderr)
    run("L1", "L1 沪深300")
    run("L3", "L3 中证1000")
