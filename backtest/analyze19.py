# -*- coding: utf-8 -*-
"""诊断四：V4（排除 F19==8 档）的稳健性。

诊断三给出：L1·quarterly 上「保留 减 排除」+2.68%，t=+3.19，20/23 窗口为正。
但这个信号是在 8 档 × 4 口径的扫描里事后发现的，不是事前假设，
真实显著性必须打折。三种办法看它是不是真的：

  1. 留一窗口法：逐个去掉一个窗口重算 t，看会不会塌
  2. 分半：前 11 窗口 vs 后 12 窗口，两半方向是否一致
  3. 逐窗口明细：负的窗口集中在哪段时间，是否只是某段行情的产物
"""
import math
import statistics as st

from analyze16 import build


def tstat(v):
    if len(v) < 3:
        return float('nan')
    m, s = st.mean(v), st.stdev(v)
    return m / (s / math.sqrt(len(v))) if s else 0.0


def series(layer, basis):
    data = build(layer, basis)
    days, diff, keep, veto = [], [], [], []
    for day, rows in data:
        scored = [x for x in rows if x[2] is not None]
        k = [x for x in scored if x[2]['score'] > 5 and x[2]['score'] != 8]
        v = [x for x in scored if x[2]['score'] == 8]
        if len(k) < 5 or len(v) < 3:
            continue
        days.append(day)
        keep.append(st.mean([x[1] for x in k]))
        veto.append(st.mean([x[1] for x in v]))
        diff.append(keep[-1] - veto[-1])
    return days, keep, veto, diff


if __name__ == '__main__':
    days, keep, veto, diff = series('L1', 'quarterly')
    n = len(diff)
    print(f"L1 · quarterly · {n} 个窗口")
    print(f"差值均值 {st.mean(diff):+.2%}  t={tstat(diff):+.2f}  "
          f"正窗口 {sum(1 for x in diff if x > 0)}/{n}")
    print(f"中位数 {st.median(diff):+.2%}  最差 {min(diff):+.2%}  最好 {max(diff):+.2%}")

    print("\n[留一窗口法] 去掉单个窗口后的 t")
    out = []
    for i in range(n):
        rest = diff[:i] + diff[i + 1:]
        out.append((tstat(rest), days[i]))
    out.sort()
    print(f"  t 区间 {out[0][0]:+.2f}（去掉 {out[0][1]}）~ {out[-1][0]:+.2f}（去掉 {out[-1][1]}）")
    print(f"  全部仍为正：{all(t > 0 for t, _ in out)}；"
          f"低于 2.0 的窗口数 {sum(1 for t, _ in out if t < 2.0)}")

    print("\n[分半检验]")
    half = n // 2
    for name, seg, segd in (('前半', diff[:half], days[:half]), ('后半', diff[half:], days[half:])):
        print(f"  {name} {len(seg)} 窗口（{segd[0]} ~ {segd[-1]}）："
              f"{st.mean(seg):+.2%}  t={tstat(seg):+.2f}  "
              f"正 {sum(1 for x in seg if x > 0)}/{len(seg)}")

    print("\n[逐窗口明细]")
    for i, d in enumerate(days):
        flag = '' if diff[i] > 0 else '  <-- 负'
        print(f"  {d}  保留 {keep[i]:+.2%}  排除 {veto[i]:+.2%}  差 {diff[i]:+.2%}{flag}")
