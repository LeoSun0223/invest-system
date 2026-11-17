# -*- coding: utf-8 -*-
"""诊断：给 F19 加「绝对水平否决」后，池子剩多少、超额有没有改善。

背景：保利发展(T672c06f) 以 F19=8 通过门槛，实际是营收 −8.4%、ROE 0.30%，
靠「净利由负转正」单条拿到 8 分。全池 356 只有完整组件，246 只 F19>5 通过(69%)，
其中 8 只是「营收≤0 且 ROE≤8」纯粹靠净利加速过关，包括 ROE −90.75% 的万科。

本脚本不改任何规则，只在既有 23 个窗口上测三种否决口径：
  V1 只否决 ROE≤0          （净资产收益率为负，不管净利怎么"加速"）
  V2 只否决 营收负增长      （业务在萎缩）
  V3 两个都要满足才保留     （交集）

统计口径沿用 analyze7：月末快照、前向约 21 交易日、超额 = 相对当窗口全池等权。
t 值按独立时间窗口算（23 个），不按观测数。
三种口径 × 两层 × 两种财报 basis = 12 次检验，Bonferroni 临界 t≈2.9，低于它的不算证据。

历史研究口径，不能作为现行策略证据。
"""
import json
import math
import os
import statistics as st
from collections import defaultdict

import analyze7 as A
from invest.fundamentals import report_pair, num

BASIS = {'cumulative': ('TORGrowRate', 'NPParentCompanyYOY', 'ROETTM'),
         'quarterly': ('TORGrowRate_Q', 'NPParentCompanyYOY_Q', 'ROETTM')}


def components(rows, day, basis):
    fields = BASIS[basis]
    cur, prev = report_pair(rows, day)
    if not cur:
        return None
    rev, npg, roe = (num(cur.get(k)) for k in fields)
    prior = num(prev.get(fields[1])) if prev else None
    if None in (rev, npg, roe, prior):
        return None
    score = (6 if rev > 0 else 0) + (8 if npg > 0 and npg > prior else 0) + (5 if roe > 8 else 0)
    return {'rev': rev, 'npg': npg, 'prior': prior, 'roe': roe, 'score': score}


def build(layer, basis):
    if layer == 'L1':
        snap, dates, _ = A.load_L1()
        fin = A.load_fin('f')
    else:
        snap, dates = A.load_L3()
        fin = A.load_fin_s()
    out = []
    for i, day in enumerate(dates[:-1]):
        nxt = dates[i + 1]
        rec = []
        for code in snap[day]:
            r1, r2 = snap[day][code], snap.get(nxt, {}).get(code)
            if not r1 or not r2:
                continue
            p1, p2 = r1.get('_adj'), r2.get('_adj')
            if not p1 or not p2:
                continue
            ret = p2 / p1 - 1
            if abs(ret) > 1.5:
                continue
            rec.append((code, ret, components(fin.get(code, []), day, basis)))
        if len(rec) < 60:
            continue
        mean_ret = st.mean([x[1] for x in rec])
        out.append((day, [(c, r - mean_ret, comp) for c, r, comp in rec]))
    return out


def tstat(v):
    if len(v) < 3:
        return float('nan')
    m, s = st.mean(v), st.stdev(v)
    return m / (s / math.sqrt(len(v))) if s else 0.0


VARIANTS = {
    'V1 否决 ROE<=0': lambda k: k['roe'] > 0,
    'V2 否决 营收<=0': lambda k: k['rev'] > 0,
    'V3 两项都要正': lambda k: k['roe'] > 0 and k['rev'] > 0,
}


def analyse(layer, basis):
    data = build(layer, basis)
    print(f"\n{'#' * 74}\n# {layer} · F19 {basis} · {len(data)} 个独立窗口")

    base_keep, base_veto, base_pass_n, base_total_n = [], [], [], []
    for day, rows in data:
        scored = [x for x in rows if x[1] is not None and x[2] is not None]
        passed = [x for x in scored if x[2]['score'] > 5]
        failed = [x for x in scored if x[2]['score'] <= 5]
        if len(passed) < 5 or len(failed) < 5:
            continue
        base_keep.append(st.mean([x[1] for x in passed]))
        base_veto.append(st.mean([x[1] for x in failed]))
        base_pass_n.append(len(passed))
        base_total_n.append(len(scored))

    print(f"\n[基线] 现行门槛 F19>5")
    print(f"  通过组超额 {st.mean(base_keep):+.2%}  t={tstat(base_keep):+.2f}")
    print(f"  未过组超额 {st.mean(base_veto):+.2%}  t={tstat(base_veto):+.2f}")
    d = [a - b for a, b in zip(base_keep, base_veto)]
    print(f"  通过 减 未过 {st.mean(d):+.2%}  t={tstat(d):+.2f}  "
          f"正窗口 {sum(1 for x in d if x > 0)}/{len(d)}")
    print(f"  平均入池数 {st.mean(base_pass_n):.0f} / {st.mean(base_total_n):.0f}"
          f"  ({st.mean(base_pass_n) / st.mean(base_total_n):.0%})")

    for name, rule in VARIANTS.items():
        keep, veto, kn, vn = [], [], [], []
        for day, rows in data:
            scored = [x for x in rows if x[2] is not None]
            passed = [x for x in scored if x[2]['score'] > 5]
            k = [x for x in passed if rule(x[2])]
            v = [x for x in passed if not rule(x[2])]
            if len(k) < 5:
                continue
            keep.append(st.mean([x[1] for x in k]))
            kn.append(len(k))
            if len(v) >= 3:
                veto.append(st.mean([x[1] for x in v]))
                vn.append(len(v))

        print(f"\n[{name}]")
        print(f"  保留组超额 {st.mean(keep):+.2%}  t={tstat(keep):+.2f}  "
              f"正窗口 {sum(1 for x in keep if x > 0)}/{len(keep)}")
        print(f"  平均保留 {st.mean(kn):.0f} 只（现行门槛下 {st.mean(base_pass_n):.0f} 只，"
              f"剔除 {1 - st.mean(kn) / st.mean(base_pass_n):.0%}）")
        if len(veto) >= 3:
            print(f"  被否决组超额 {st.mean(veto):+.2%}  t={tstat(veto):+.2f}  "
                  f"（{st.mean(vn):.0f} 只/窗口）")
            n = min(len(keep), len(veto))
            if n >= 3:
                dd = [keep[i] - veto[i] for i in range(n)]
                print(f"  保留 减 否决 {st.mean(dd):+.2%}  t={tstat(dd):+.2f}  "
                      f"正窗口 {sum(1 for x in dd if x > 0)}/{len(dd)}")
        else:
            print(f"  被否决组窗口不足（{len(veto)}），无法检验")


if __name__ == '__main__':
    A.__dict__.setdefault('_', None)
    for layer in ('L1', 'L3'):
        for basis in ('cumulative', 'quarterly'):
            try:
                analyse(layer, basis)
            except Exception as exc:
                print(f"\n[{layer} · {basis}] 失败：{type(exc).__name__}: {exc}")
