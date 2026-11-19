"""稳健性：入场（A 信号）与止损（max(ref*.92, ma60*.97)）全程固定，
只在不同子样本上重测 A15 / B，看结论会不会翻转。

子样本：
  all        全部 1996 笔
  qualified  当前资格 PASS 的 32 只（事后视角，仅作稳健性参照）
  liq_hi/lo  按信号日前 20 日均额切上下半
  y2025/2026 按年份
"""
import copy, importlib.util, statistics, sys, math
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from invest.io import ROOT
from invest.market import load
from invest.policy import load_policy
from invest.risk import instrument
from invest.engine import Position

spec = importlib.util.spec_from_file_location('ex', Path(__file__).with_name('experiment.py'))
ex = importlib.util.module_from_spec(spec); spec.loader.exec_module(ex)

CFG = {c['name']: c for c in ex.CONFIGS}
USE = ['BASE 现规则 20/40', 'A15 首档15%', 'B 20%+峰值15%后回撤8%减半']


def run(bars, i, cfg, base, code, spec_):
    entry = bars[i + 1]['open'] * 1.0015
    p = copy.deepcopy(base)
    if cfg['lock']:
        p['profit_lock'] = cfg['lock']
    m60 = sum(b['close'] for b in bars[i - 59:i + 1]) / 60
    stop = bars[i]['close'] * .92
    if 0 < m60 * .97 < bars[i]['close']:
        stop = max(stop, m60 * .97)
    card = {'fill_price': entry, 'stop_loss': stop, 'shares': 1,
            'first_trim': entry * (1 + cfg['tp1']), 'second_trim': entry * (1 + cfg['tp2']),
            'fill_date': bars[i + 1]['date'], 'cohort': 'signal_shadow', 'code': code}
    pos = Position(card, p, spec_)
    hist = list(bars[:i + 2])
    for j in range(i + 2, min(len(bars), i + 2 + 125)):
        hist.append(bars[j]); pos.step(bars[j]['date'], bars[j], hist)
        if pos.remaining <= 1e-9:
            break
    value = pos.cash + pos.remaining * pos.last_price
    return {'ret': value / entry - 1, 'date': bars[i]['date'],
            'why': pos.exit_reason or 'OPEN', 'mfe': pos.mfe}


def show(tag, rows):
    if not rows:
        print(f'{tag}: 空')
        return
    line = f'{tag:22s} n={len(rows):5d}'
    for n in USE:
        v = [r[n]['ret'] for r in rows]
        line += f' | {n[:4]} {sum(v)/len(v)*100:+.2f}%'
    stops = sum(1 for r in rows if r[USE[0]]['why'] == 'STOP') / len(rows) * 100
    line += f' | 止损占 {stops:.0f}%'
    print(line)


def main():
    base = load_policy()
    state = ex.read_json(ROOT / 'state.json') if hasattr(ex, 'read_json') else __import__('invest.io', fromlist=['read_json']).read_json(ROOT / 'state.json')
    facts = __import__('invest.io', fromlist=['read_json']).read_json(ROOT / 'data/facts.json')
    from invest.risk import eligibility
    from invest.calendar import sessions
    cal = sessions(ROOT)
    qualified = set()
    for c, f in facts.items():
        if isinstance(f, dict) and f.get('f19') and f.get('pledge_pct') is not None:
            qualified.add(c)

    rows = []
    for f in sorted((ROOT / 'backtest/daily').glob('*.json')):
        bars = load(f)
        if len(bars) < 200:
            continue
        code = f.stem
        amts = [b.get('amount') or 0 for b in bars[-20:]]
        liq = sum(amts) / max(1, len(amts))
        for i in ex.find_signals(bars, code):
            r = {'code': code, 'liq': liq}
            for n in USE:
                r[n] = run(bars, i, CFG[n], base, code, instrument(code))
            rows.append(r)

    print(f'总样本 {len(rows)}')
    show('all', rows)
    med = statistics.median(r['liq'] for r in rows)
    show('liq_hi 上半', [r for r in rows if r['liq'] >= med])
    show('liq_lo 下半', [r for r in rows if r['liq'] < med])
    show('qualified 资格池', [r for r in rows if r['code'] in qualified])
    show('y2025', [r for r in rows if r[USE[0]]['date'] < '2026-01-01'])
    show('y2026', [r for r in rows if r[USE[0]]['date'] >= '2026-01-01'])

    print('\n=== 各子样本 A15 / B 相对 BASE 的月度配对差 ===')
    for tag, sub in (('all', rows), ('liq_hi', [r for r in rows if r['liq'] >= med]),
                     ('liq_lo', [r for r in rows if r['liq'] < med]),
                     ('qualified', [r for r in rows if r['code'] in qualified])):
        mon = {}
        for r in sub:
            for n in USE:
                mon.setdefault((n, r[n]['date'][:7]), []).append(r[n]['ret'])
        for n in USE[1:]:
            keys = sorted({k[1] for k in mon if k[0] == n} & {k[1] for k in mon if k[0] == USE[0]})
            d = [sum(mon[(n, k)]) / len(mon[(n, k)]) - sum(mon[(USE[0], k)]) / len(mon[(USE[0], k)]) for k in keys]
            if len(d) < 3:
                continue
            mu, sd = statistics.mean(d), statistics.stdev(d)
            t = mu / (sd / math.sqrt(len(d)))
            print(f'  {tag:10s} {n[:4]:6s} n={len(d):2d} 月差 {mu*100:+.2f}pp t={t:+.2f}')


if __name__ == '__main__':
    main()
