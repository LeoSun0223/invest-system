# -*- coding: utf-8 -*-
"""诊断五：凭什么区别对待 8 分档和 6 分档。

用户的质疑成立：F19 取值为 6/8/5 三项之和，门槛 >5 等价于 >=6，
只排除 0 分和 5 分档，其余六档全过。任何一项（非 ROE）得分就能进。

那"只排 8 分档"就不是排"任一单项"，而是排一个特定组合：
  8 分 = 营收负增长 + 净利加速 + ROE<=8   ← 收入在掉，利润在涨，回报极低
  6 分 = 营收正增长 + 净利不加速 + ROE<=8  ← 平庸，但收入没掉

若是前者确实更差，说明区别对待有依据；若两者无差别，说明我在挑数据。

同时测：把「净利加速」这个条件去掉、只按「营收<=0 且 ROE<=8」排除，
效果会不会一样好。若一样好，规则就可以写得更简单、更不依赖打分权重。
"""
import math
import statistics as st

from analyze16 import build


def tstat(v):
    if len(v) < 3:
        return float('nan')
    m, s = st.mean(v), st.stdev(v)
    return m / (s / math.sqrt(len(v))) if s else 0.0


def pair(data, sel_a, sel_b, min_a=3, min_b=3):
    a, b = [], []
    for day, rows in data:
        ga = [x[1] for x in rows if x[2] is not None and sel_a(x[2])]
        gb = [x[1] for x in rows if x[2] is not None and sel_b(x[2])]
        if len(ga) >= min_a and len(gb) >= min_b:
            a.append(st.mean(ga))
            b.append(st.mean(gb))
    return a, b


def show(name, a, b, la, lb):
    n = min(len(a), len(b))
    if n < 3:
        print(f"  {name}: 窗口不足 {n}")
        return
    d = [a[i] - b[i] for i in range(n)]
    print(f"  {name}")
    print(f"    {la:<10} {st.mean(a):+.2%}  (n={len(a)} 窗口)")
    print(f"    {lb:<10} {st.mean(b):+.2%}  (n={len(b)} 窗口)")
    print(f"    差 {st.mean(d):+.2%}  t={tstat(d):+.2f}  "
          f"正窗口 {sum(1 for x in d if x > 0)}/{n}")


if __name__ == '__main__':
    for layer in ('L1', 'L3'):
        for basis in ('quarterly', 'cumulative'):
            data = build(layer, basis)
            print(f"\n{'=' * 72}\n{layer} · {basis} · {len(data)} 窗口")

            s8 = lambda k: k['score'] == 8
            s6 = lambda k: k['score'] == 6
            s0 = lambda k: k['score'] == 0
            low = lambda k: k['rev'] <= 0 and k['roe'] <= 8
            ok = lambda k: k['score'] > 5

            a, b = pair(data, s8, s6)
            show('8 分档 减 6 分档', a, b, '8 仅净利加速', '6 仅营收正')

            a, b = pair(data, s8, s0)
            show('8 分档 减 0 分档', a, b, '8 仅净利加速', '0 全无')

            # 把「净利加速」去掉，只按营收<=0 且 ROE<=8 排除
            a, b = pair(data, lambda k: not low(k), low, 5, 3)
            show('营收<=0且ROE<=8 排除后 减 被排除', a, b, '保留', '被排除')

            keep = [x[1] for day, rows in data for x in rows
                    if x[2] is not None and x[2]['score'] > 5 and not low(x[2])]
            veto = [x[1] for day, rows in data for x in rows
                    if x[2] is not None and x[2]['score'] > 5 and low(x[2])]
            print(f"  [参考] 池内占比：排除条件命中 "
                  f"{len(veto) / (len(veto) + len(keep)):.1%}")
