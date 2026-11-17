# -*- coding: utf-8 -*-
"""诊断三：把门槛从「F19>5」改成「至少两项得分」。

诊断二的 8 档拆解显示：L1·quarterly 的「8 分＝仅净利加速」档超额 −2.08%，
t=−3.66（6/23 窗口为正）。这一档正是保利发展 T672c06f 的画像：
营收负增长、ROE 0.30%，只靠「净利由负转正」凑够 8 分过门槛。

V3（否决 rev<=0 或 roe<=0）t 值很低，是因为它把 13 分档（净利加速+ROE>8，
但营收负）也一起砍了，而那一档在 L1·quarterly 是 +0.49%。逐档拆开后重新测：
  V4 只排除 score==8（其余照旧 >5）
  V5 门槛提到 score>=11（至少两项得分）
  V6 门槛提到 score>=14

t 按独立时间窗口算（23 个不重叠月末窗口）。3 个变体 × 4 个口径 = 12 次检验，
Bonferroni 临界 t≈2.9。诊断二做了 8 档 × 4 口径 = 32 次比较，那里的临界 t≈3.6，
所以 −3.66 只是刚过线，不能当成铁证。
"""
import math
import statistics as st

from analyze16 import build


def tstat(v):
    if len(v) < 3:
        return float('nan')
    m, s = st.mean(v), st.stdev(v)
    return m / (s / math.sqrt(len(v))) if s else 0.0


VARIANTS = {
    'V4 只排 8 分档': lambda s: s > 5 and s != 8,
    'V5 门槛 >=11': lambda s: s >= 11,
    'V6 门槛 >=14': lambda s: s >= 14,
}


def run(layer, basis):
    data = build(layer, basis)
    base_keep, base_n, total_n = [], [], []
    rows_keep = {}
    keep_n = {}
    for name in VARIANTS:
        rows_keep[name] = []
        keep_n[name] = []
    veto_by = {name: [] for name in VARIANTS}
    veto_n = {name: [] for name in VARIANTS}

    for day, rows in data:
        scored = [x for x in rows if x[2] is not None]
        passed = [x for x in scored if x[2]['score'] > 5]
        failed = [x for x in scored if x[2]['score'] <= 5]
        if len(passed) < 5 or len(failed) < 5:
            continue
        base_keep.append(st.mean([x[1] for x in passed]))
        base_n.append(len(passed))
        total_n.append(len(scored))
        for name, rule in VARIANTS.items():
            k = [x for x in passed if rule(x[2]['score'])]
            v = [x for x in passed if not rule(x[2]['score'])]
            if len(k) >= 5:
                rows_keep[name].append(st.mean([x[1] for x in k]))
                keep_n[name].append(len(k))
            if len(v) >= 3:
                veto_by[name].append(st.mean([x[1] for x in v]))
                veto_n[name].append(len(v))

    print(f"\n{'=' * 74}\n{layer} · {basis} · {len(base_keep)} 窗口")
    print(f"  基线 F19>5：{st.mean(base_keep):+.2%}  t={tstat(base_keep):+.2f}  "
          f"入池 {st.mean(base_n):.0f}/{st.mean(total_n):.0f}"
          f" ({st.mean(base_n) / st.mean(total_n):.0%})")
    for name in VARIANTS:
        k = rows_keep[name]
        if len(k) < 3:
            print(f"  {name}: 窗口不足 {len(k)}")
            continue
        line = (f"  {name:<16} 保留 {st.mean(k):+.2%}  t={tstat(k):+.2f}  "
                f"正窗口 {sum(1 for x in k if x > 0)}/{len(k)}  "
                f"入池 {st.mean(keep_n[name]):.0f}/{st.mean(total_n):.0f}"
                f" ({st.mean(keep_n[name]) / st.mean(total_n):.0%})")
        print(line)
        if len(veto_by[name]) >= 3:
            v = veto_by[name]
            print(f"  {'':<16} 排除组 {st.mean(v):+.2%}  t={tstat(v):+.2f}  "
                  f"（{st.mean(veto_n[name]):.0f} 只/窗口）")
            n = min(len(k), len(v))
            dd = [k[i] - v[i] for i in range(n)]
            print(f"  {'':<16} 保留 减 排除 {st.mean(dd):+.2%}  t={tstat(dd):+.2f}  "
                  f"正窗口 {sum(1 for x in dd if x > 0)}/{len(dd)}")


if __name__ == '__main__':
    for layer in ('L1', 'L3'):
        for basis in ('cumulative', 'quarterly'):
            try:
                run(layer, basis)
            except Exception as exc:
                print(f"\n[{layer} · {basis}] 失败：{type(exc).__name__}: {exc}")
