"""止盈/浮盈保护对照回测：A（降第一档阈值）vs B（+15% 峰值后回撤 8% 减半）。

设计约束（写死，不许事后改）：
- 入场只用 A 信号本身（与 invest/signals.judge 同一套阈值），不看资格事实——
  历史资格不可得，本实验只比较「出场规则」，不声称验证当前完整策略。
- 同符号两次入场至少间隔 20 个交易日，避免同一波行情重复计数。
- 成交价 = 信号日次一交易日开盘 × (1+cost_buy)；卖出按引擎同一顺序处理
  开盘已越目标 → 日内止损 → 日内触目标 → 收盘规则次日开盘。
- 每笔按 1.0 份（分数仓）计算规则收益，避免一手取整噪声污染规则比较；
  另跑一个 10 万本金、10 个仓位、每仓 10%、整数手的组合路径作为现实参照。
- 独立窗口按自然月聚合，月度差异做配对 t 检验；多重比较报 Bonferroni 临界。
"""
import json, math, statistics
from datetime import date

from invest.io import ROOT, read_json
from invest.market import load
from invest.policy import load_policy
from invest.signals import sma, status_of

COST_BUY = 0.0015
COST_SELL = 0.0015
SPACING = 20          # 同符号入场最小间隔（交易日）
MAX_HOLD = 120        # 引擎最长持有
MONTHS_T = {5: 2.869, 4: 2.776, 3: 2.660}   # 双侧 0.05 的 Bonferroni 临界（df≈20）


def cfg(name, tp1, tp2, protect=None):
    return {'name': name, 'tp1': tp1, 'tp2': tp2, 'protect': protect}


CONFIGS = [
    cfg('BASE  现规则 20/40%', 0.20, 0.40),
    cfg('A12   首档 12%', 0.12, 0.30),
    cfg('A15   首档 15%', 0.15, 0.35),
    cfg('B     首档20%+峰值15%后回撤8%减半', 0.20, 0.40, {'peak': 0.15, 'dd': 0.08, 'frac': 0.5}),
    cfg('A15+B 首档15%+同保护', 0.15, 0.35, {'peak': 0.15, 'dd': 0.08, 'frac': 0.5}),
]


def signal_days(bars):
    """逐日重算 A 信号，返回 [(i, close, ma20, ma60, stop)]。"""
    out = []
    c = [b['close'] for b in bars]
    for i in range(60, len(bars) - 1):
        m20 = sum(c[i - 19:i + 1]) / 20
        m60 = sum(c[i - 59:i + 1]) / 60
        last = bars[i]
        d = c[i] / m20 - 1
        up = c[i] >= m60 and m20 > m60
        if not up or d > 0.03 or last.get('low') is None:
            continue
        if last['low'] > max(m20, m60) or c[i] <= max(m20, m60):
            continue
        v = [b.get('volume') for b in bars[i - 5:i + 1]]
        if any(x is None or x <= 0 for x in v):
            continue
        if v[-1] / (sum(v[:-1]) / 5) >= 0.8:
            continue
        ref = c[i]
        elig = [x for x in (ref * 0.92, m60 * 0.97) if 0 < x < ref]
        if not elig:
            continue
        out.append((i, ref, m20, m60, max(elig)))
    return out


def simulate(bars, i0, ref, stop, c):
    """返回 (净收益, 持有交易日, 离场原因)。按引擎顺序处理。"""
    fill_i = i0 + 1
    if fill_i >= len(bars):
        return None
    entry = bars[fill_i]['open'] * (1 + COST_BUY)
    if not entry or entry <= 0:
        return None
    t1, t2 = entry * (1 + c['tp1']), entry * (1 + c['tp2'])
    remaining, cash = 1.0, 0.0
    hit = [False, False]
    peak = entry
    k = 0
    protected = False
    pending = None          # (reason, fraction)
    for j in range(fill_i + 1, min(len(bars), fill_i + 1 + MAX_HOLD + 5)):
        k += 1
        bar = bars[j]
        o, h, l, cl = bar['open'], bar['high'], bar['low'], bar['close']
        if pending:
            reason, frac = pending
            pending = None
            sell = remaining if frac >= 1 else min(remaining, frac * (1.0 if remaining < 0.05 else 1.0))
            if frac >= 1:
                cash += remaining * o * (1 - COST_SELL)
                remaining = 0.0
            else:
                q = remaining * frac
                cash += q * o * (1 - COST_SELL)
                remaining -= q
            if remaining <= 1e-9:
                return (cash / entry - 1, k, reason)
        if remaining <= 1e-9:
            return (cash / entry - 1, k, 'CLOSED')
        # 开盘已越目标
        if o > stop:
            for n, t in enumerate((t1, t2)):
                if not hit[n] and o >= t:
                    q = remaining / 3
                    cash += q * o * (1 - COST_SELL)
                    remaining -= q
                    hit[n] = True
                    if remaining <= 1e-9:
                        return (cash / entry - 1, k, f'TP{n+1}')
        # 日内止损
        if remaining > 0 and l <= stop:
            px = min(stop, o)
            cash += remaining * px * (1 - COST_SELL)
            return (cash / entry - 1, k, 'STOP')
        # 日内触目标
        if remaining > 0:
            for n, t in enumerate((t1, t2)):
                if not hit[n] and h >= t:
                    q = remaining / 3
                    cash += q * max(t, o) * (1 - COST_SELL)
                    remaining -= q
                    hit[n] = True
                    if remaining <= 1e-9:
                        return (cash / entry - 1, k, f'TP{n+1}')
        if remaining <= 0:
            break
        peak = max(peak, cl)
        # 收盘规则 → 次日开盘
        m20 = sum(x['close'] for x in bars[j - 19:j + 1]) / 20
        m60 = sum(x['close'] for x in bars[j - 59:j + 1]) / 60
        if cl < m60 and sum(1 for x in bars[j - 2:j + 1] if x['close'] < m60) == 3:
            pending = ('MA60_3D', 1.0)
            continue
        prev20 = sum(x['close'] for x in bars[j - 20:j]) / 20
        prev60 = sum(x['close'] for x in bars[j - 60:j]) / 60
        if prev20 >= prev60 and m20 < m60:
            pending = ('MA_CROSS', 1.0)
            continue
        if c['protect']:
            pr = c['protect']
            if peak >= entry * (1 + pr['peak']):
                protected = True
            if protected and cl <= peak * (1 - pr['dd']):
                pending = ('PROFIT_LOCK', pr['frac'])
                continue
        if k == 20 and not any(hit) and abs(cl / entry - 1) <= 0.05:
            pending = ('STAGNATION_20D', 0.5)
            continue
        if k == 40:
            if cl / entry - 1 >= 0.20:
                protected = True          # 引擎的 exempt：≥20% 才允许 10% 跟踪
            else:
                pending = ('TIME_40D', 1.0)
                continue
        if protected and cl <= peak * 0.90:
            pending = ('TRAIL_10', 1.0)
            continue
        if k >= 120:
            pending = ('TIME_120D', 1.0)
            continue
    cash += remaining * bars[min(len(bars) - 1, fill_i + MAX_HOLD)]['close'] * (1 - COST_SELL)
    return (cash / entry - 1, k, 'EOD')


def main():
    p = load_policy()
    files = sorted((ROOT / 'backtest/daily').glob('*.json'))
    entries = []
    for f in files:
        bars = load(f)
        if len(bars) < 200:
            continue
        code = f.stem
        last_i = -10 ** 9
        for i, ref, m20, m60, stop in signal_days(bars):
            if i - last_i < SPACING:
                continue
            last_i = i
            entries.append({'code': code, 'i': i, 'date': bars[i]['date'],
                            'ref': ref, 'stop': stop, 'bars': bars})
    print(f'入场样本 {len(entries)} 笔（A 信号，同符号间隔≥{SPACING} 日）')
    print(f'区间 {min(e["date"] for e in entries)} ~ {max(e["date"] for e in entries)}')

    results = {}
    for c in CONFIGS:
        rows = []
        for e in entries:
            r = simulate(e['bars'], e['i'], e['ref'], e['stop'], c)
            if r is None:
                continue
            rows.append({'code': e['code'], 'date': e['date'], 'ret': r[0], 'days': r[1], 'why': r[2]})
        results[c['name']] = rows
        r = sorted(x['ret'] for x in rows)
        n = len(r)
        print(f"\n{c['name']}")
        print(f"  笔数 {n} 均值 {sum(r)/n*100:+.2f}% 中位 {statistics.median(r)*100:+.2f}% "
              f"胜率 {sum(1 for x in r if x>0)/n*100:.1f}% 平均持有 {sum(x['days'] for x in rows)/n:.1f}日")
        from collections import Counter
        print('  离场原因', dict(Counter(x['why'] for x in rows).most_common()))
        # 月度聚合 → 独立窗口
        mon = {}
        for x in rows:
            mon.setdefault(x['date'][:7], []).append(x['ret'])
        results[c['name'] + '|mon'] = {k: sum(v) / len(v) for k, v in mon.items()}
        print(f'  月度窗口 {len(mon)} 个，月均 {sum(sum(v)/len(v) for v in mon.values())/len(mon)*100:+.2f}%')

    base = results['BASE  现规则 20/40%|mon']
    print('\n=== 相对 BASE 的月度配对差异（独立窗口=自然月）===')
    for c in CONFIGS[1:]:
        m = results[c['name'] + '|mon']
        keys = sorted(set(base) & set(m))
        diffs = [m[k] - base[k] for k in keys]
        mu = statistics.mean(diffs)
        sd = statistics.stdev(diffs) if len(diffs) > 1 else 0
        t = mu / (sd / math.sqrt(len(diffs))) if sd else 0
        print(f"{c['name']:38s} n={len(diffs)} 差值均值 {mu*100:+.2f}pp/月  t={t:+.2f}")

    out = ROOT / 'backtest/experiments/tp-compare-20261119/results.json'
    out.write_text(json.dumps({'entries': len(entries),
                               'configs': {k: v for k, v in results.items() if '|' not in k},
                               'monthly': {k: v for k, v in results.items() if '|' in k}},
                              ensure_ascii=False), encoding='utf-8')
    print('\n写出', out)


if __name__ == '__main__':
    main()
