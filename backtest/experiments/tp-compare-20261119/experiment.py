"""止盈阈值 A（12/15/20%）与浮盈保护 B 的对照回测，直接调用 invest.engine.Position。

- 入场只用 A 信号（与 invest.signals.judge 同一判据，脚本内先做一致性校验）。
- 同符号两次入场至少间隔 20 个交易日。
- 每个配置只改「卡的目标位」与「政策是否带 profit_lock」，其余全部同代码路径。
- 独立窗口按自然月聚合，做月度配对 t；报告 Bonferroni 临界。

用法：python3 backtest/experiments/tp-compare-20261119/experiment.py
"""
import copy
import json
import math
import statistics
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from invest.engine import Position
from invest.io import ROOT
from invest.market import load
from invest.policy import load_policy
from invest.risk import instrument
from invest.signals import judge

SPACING = 20
MAX_STEPS = 125
COST_BUY = 0.0015

CONFIGS = [
    {'name': 'BASE 现规则 20/40', 'tp1': .20, 'tp2': .40, 'lock': None},
    {'name': 'A12 首档12%', 'tp1': .12, 'tp2': .30, 'lock': None},
    {'name': 'A15 首档15%', 'tp1': .15, 'tp2': .35, 'lock': None},
    {'name': 'B 20%+峰值15%后回撤8%减半', 'tp1': .20, 'tp2': .40, 'lock': {'peak_pct': .15, 'dd': .08, 'fraction': .5}},
    {'name': 'A15+B', 'tp1': .15, 'tp2': .35, 'lock': {'peak_pct': .15, 'dd': .08, 'fraction': .5}},
    {'name': 'NO_TP 不止盈（对照）', 'tp1': 9.9, 'tp2': 9.9, 'lock': None},
]


def find_signals(bars, code):
    """复用 judge() 判定 A；再按间隔去重。"""
    out, last = [], -10 ** 9
    for i in range(60, len(bars) - 1):
        try:
            r = judge(code, bars[:i + 1])
        except Exception:
            continue
        if 'A' not in r['official_signals']:
            continue
        if i - last < SPACING:
            continue
        last = i
        out.append(i)
    return out


def run_one(bars, i, cfg, base_policy, code, spec):
    entry = bars[i + 1]['open'] * (1 + COST_BUY)
    if not entry or entry <= 0:
        return None
    p = copy.deepcopy(base_policy)
    if cfg['lock']:
        p['profit_lock'] = cfg['lock']
    card = {'fill_price': entry, 'stop_loss': max(x for x in (bars[i]['close'] * .92,) if x < bars[i]['close']),
            'shares': 1, 'first_trim': entry * (1 + cfg['tp1']), 'second_trim': entry * (1 + cfg['tp2']),
            'fill_date': bars[i + 1]['date'], 'cohort': 'signal_shadow', 'code': code}
    m60 = sum(b['close'] for b in bars[i - 59:i + 1]) / 60
    alt = m60 * .97
    if 0 < alt < bars[i]['close']:
        card['stop_loss'] = max(card['stop_loss'], alt)
    pos = Position(card, p, spec)
    hist = list(bars[:i + 2])
    for j in range(i + 2, min(len(bars), i + 2 + MAX_STEPS)):
        hist.append(bars[j])
        pos.step(bars[j]['date'], bars[j], hist)
        if pos.remaining <= 1e-9:
            break
    value = pos.cash + pos.remaining * pos.last_price
    from collections import Counter
    ev = Counter(e['reason'] for e in pos.events)
    return {'code': code, 'date': bars[i]['date'], 'ret': value / entry - 1,
            'days': pos.k, 'why': pos.exit_reason or 'OPEN',
            'tp1': ev.get('TP1', 0), 'tp2': ev.get('TP2', 0), 'lock': ev.get('PROFIT_LOCK', 0)}


def main():
    base = load_policy()
    files = sorted((ROOT / 'backtest/daily').glob('*.json'))
    entries = []
    for f in files:
        bars = load(f)
        if len(bars) < 200:
            continue
        for i in find_signals(bars, f.stem):
            entries.append((f.stem, bars, i))
    print(f'入场样本 {len(entries)} 笔｜{min(b[i]["date"] for _, b, i in entries)} ~ {max(b[i]["date"] for _, b, i in entries)}')

    monthly = {}
    summary = {}
    for cfg in CONFIGS:
        rows = []
        for code, bars, i in entries:
            r = run_one(bars, i, cfg, base, code, instrument(code))
            if r:
                rows.append(r)
        rets = sorted(x['ret'] for x in rows)
        n = len(rets)
        summary[cfg['name']] = {
            'n': n, 'mean': sum(rets) / n, 'median': statistics.median(rets),
            'win': sum(1 for x in rets if x > 0) / n, 'days': sum(x['days'] for x in rows) / n,
            'pf': (sum(x for x in rets if x > 0) / abs(sum(x for x in rets if x < 0))) if any(x < 0 for x in rets) else None,
            'exits': dict(Counter(x['why'] for x in rows).most_common()),
            'tp1_trades': sum(1 for x in rows if x['tp1']), 'tp2_trades': sum(1 for x in rows if x['tp2']),
            'lock_trades': sum(1 for x in rows if x['lock']),
            'top10_share': (sum(sorted(rets)[-int(n*0.1):]) / sum(x for x in rets if x > 0)) if n and sum(x for x in rets if x > 0) > 0 else None,
        }
        mon = {}
        for x in rows:
            mon.setdefault(x['date'][:7], []).append(x['ret'])
        monthly[cfg['name']] = {k: sum(v) / len(v) for k, v in mon.items()}
        s = summary[cfg['name']]
        print(f"\n{cfg['name']}")
        print(f"  笔数 {n}｜均值 {s['mean']*100:+.2f}%｜中位 {s['median']*100:+.2f}%｜胜率 {s['win']*100:.1f}%｜"
              f"盈亏比 {s['pf']:.2f}｜平均持有 {s['days']:.1f} 日")
        print('  ', s['exits'])
        print(f"  触及首档 {s['tp1_trades']} 笔｜触及次档 {s['tp2_trades']} 笔｜保护触发 {s['lock_trades']} 笔｜"
              f"盈利前10%笔贡献 {s['top10_share']*100:.0f}% 的总盈利")
        print(f"  月度窗口 {len(mon)}｜月均 {sum(monthly[cfg['name']].values())/len(mon)*100:+.2f}%")

    b = monthly['BASE 现规则 20/40']
    print('\n=== 相对 BASE 的月度配对差异（自然月=独立窗口）===')
    out = {}
    for cfg in CONFIGS[1:]:
        m = monthly[cfg['name']]
        keys = sorted(set(b) & set(m))
        d = [m[k] - b[k] for k in keys]
        mu, sd = statistics.mean(d), statistics.stdev(d)
        t = mu / (sd / math.sqrt(len(d)))
        out[cfg['name']] = {'n': len(d), 'mean_pp': mu * 100, 't': t}
        print(f"  {cfg['name']:36s} n={len(d)}  月度差 {mu*100:+.2f}pp  t={t:+.2f}")

    path = ROOT / 'backtest/experiments/tp-compare-20261119/results.json'
    path.write_text(json.dumps({'entries': len(entries), 'summary': summary,
                                'monthly': monthly, 'vs_base': out}, ensure_ascii=False, indent=1), encoding='utf-8')
    print('\n写出', path)


if __name__ == '__main__':
    main()
