# -*- coding: utf-8 -*-
"""第二批检验：A股最经典的几个异象，在现有数据上重跑一遍

为什么做这件事：前一轮只验了「四维评分卡」这一套自建指标。用户问「这么多数据总能找到赚钱的方法吧」，
这一轮换一批**学界和业界公认**的经典异象来测，仍然沿用同一套纪律（23 个独立窗口、Bonferroni）。

四个异象（全部只用已有价格数据，0 次接口调用）：
  1. REV1    过去 1 个月收益的负值 —— 分数越高代表过去越弱，预期 IC 为正
  2. MOM6    过去 6 个月收益 —— 动量效应，预期符号为正
  3. LOWVOL  过去 6 个月月度收益波动率（取负号，即低波动好）—— 低波动异象
  4. NEARHI  当前价 / 过去6个月7个月末收盘最高值 - 1 —— 非52周日线高点

口径与前几轮完全一致：
  - 价格用 _adj（|close/MA5-1|>25% 时用 MA5，规避不复权/前复权混用）
  - 前向收益 = 下一时点 _adj / 本时点 _adj - 1，剔除 |ret|>150%
  - 超额 = 减当窗口横截面等权均值
  - IC 用 Spearman，t 值按**逐窗口序列**算（n=窗口数，不是观测数）
  - 4 异象 × 2 层 = 8 次检验 → df=22、双侧 Bonferroni 临界 t=3.0231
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


def series(layer):
    if layer == "L1":
        return a7.load_L1()[0], a7.load_L1()[1]
    s, d = a7.load_L3()
    return s, d


def build(layer):
    snap, dates = series(layer)
    # 每只股票的价格序列（按 dates 索引）
    px = {}
    for i, D in enumerate(dates):
        for c, r in snap[D].items():
            v = r.get("_adj")
            if v:
                px.setdefault(c, {})[i] = v
    ma250 = {}
    for i, D in enumerate(dates):
        for c, r in snap[D].items():
            v = (r.get("ma") or {}).get("MA_250")
            try:
                ma250.setdefault(c, {})[i] = float(v)
            except (TypeError, ValueError):
                pass

    rows = []
    for i in range(6, len(dates) - 1):
        Dn = dates[i + 1]
        rec = []
        for c, s in px.items():
            need = [s.get(i), s.get(i - 1), s.get(i - 3), s.get(i - 6), s.get(i + 1)]
            if any(v is None for v in need):
                continue
            p0, p1, p3, p6, pn = need
            fwd = pn / p0 - 1
            if abs(fwd) > 1.5:
                continue
            r1 = p0 / p1 - 1
            r6 = p0 / p6 - 1
            # 过去 6 个月月度收益的波动（6 个点：i-6..i）
            ms = [s.get(k) for k in range(i - 6, i + 1)]
            if any(v is None for v in ms):
                continue
            mret = [ms[k + 1] / ms[k] - 1 for k in range(len(ms) - 1)]
            vol = st.stdev(mret) if len(mret) > 2 else None
            if vol is None:
                continue
            hi = max(ms)
            near = p0 / hi - 1 if hi else None
            m250 = ma250.get(c, {}).get(i)
            rec.append([c, -r1, r6, -vol, near, fwd, (p0 / m250 - 1) if m250 else None])
        if len(rec) < 50:
            continue
        um = st.mean([x[5] for x in rec])
        for x in rec:
            x[5] -= um
        rows.append((dates[i], rec))
    return rows


FACTORS = [
    (1, "REV1 短期反转(-过去1月)", "预期正号"),
    (2, "MOM6 中期动量(+过去6月)", "预期正号"),
    (3, "LOWVOL 低波动(-6月波动)", "预期正号"),
    (4, "NEARHI 距6个月月末高点", "预期正号"),
]


def run(layer, nm):
    rows = build(layer)
    print(f"\n{'#'*72}\n# {nm}   可用窗口 {len(rows)}（前 6 个窗口因需 6 个月回看被跳过）")
    print(f"{'因子':<26}{'观测':>7}{'IC':>8}{'IC t':>7}{'极端20%差':>11}{'t':>7}{'正窗口':>8}")
    for idx, name, note in FACTORS:
        ics, diffs, ups = [], [], []
        nobs = 0
        for D, rec in rows:
            g = rec
            nobs += len(g)
            ic = a7.spearman([x[idx] for x in g], [x[5] for x in g])
            if ic is not None:
                ics.append(ic)
            g2 = sorted(g, key=lambda x: x[idx])
            k = max(5, int(len(g2) * 0.2))
            diffs.append(st.mean([x[5] for x in g2[-k:]]) - st.mean([x[5] for x in g2[:k]]))
            ups.append(1 if diffs[-1] > 0 else 0)
        print(f"{name:<26}{nobs:>7}{st.mean(ics):>+8.3f}{tstat(ics):>+7.2f}"
              f"{st.mean(diffs):>+10.2%}{tstat(diffs):>+7.2f}{sum(ups):>5}/{len(ups)}")

    # 最好的那个做组合模拟（毛/净）
    print(f"\n组合模拟（每期多头极端组等权持有 1 个月，毛收益 vs 全样本）")
    for idx, name, _ in FACTORS:
        pr, ar, turn, prev = [], [], [], None
        for D, rec in rows:
            g2 = sorted(rec, key=lambda x: x[idx])
            k = max(5, int(len(g2) * 0.2))
            sel = [x[0] for x in g2[-k:]]
            pr.append(st.mean([x[5] for x in g2[-k:]]))
            ar.append(0.0)
            if prev is not None:
                sa, sb = set(prev), set(sel)
                turn.append((len(sa - sb) / len(prev) + len(sb - sa) / len(sel)) / 2)
            prev = sel
        ex = pr
        print(f"  {name:<26} 只数 {k:>3}  月超额 {st.mean(ex):+7.2%}  t={tstat(ex):+5.2f}  "
              f"月换手 {st.mean(turn) if turn else 0:5.1%}  净(0.15%单边) {st.mean(ex)-0.0015*2*(st.mean(turn) if turn else 0):+7.2%}")


if __name__ == "__main__":
    print("历史研究口径，不能作为现行策略证据；请先读复盘/口径勘误-2026-11-14.md",file=_sys.stderr)
    run("L1", "L1 沪深300（大盘 300 只）")
    run("L3", "L3 中证1000（小盘 100 只）")
    print("\n注：8 次检验，n=23、8个主检验双侧Bonf临界t=3.0231；若同时把IC和组合各作主检验则16次，t=3.3181。不到线的一律当噪音，不许挑解释。")
