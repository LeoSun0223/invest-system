"""校验：自写模拟器 vs invest.engine.Position 在 BASE 规则下逐笔是否一致。"""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from invest.io import ROOT
from invest.market import load
from invest.policy import load_policy
from invest.engine import Position
from invest.risk import instrument
import importlib.util

spec = importlib.util.spec_from_file_location('cmp', Path(__file__).with_name('compare.py'))
cmp = importlib.util.module_from_spec(spec); spec.loader.exec_module(cmp)

p = load_policy()
files = sorted((ROOT / 'backtest/daily').glob('*.json'))[:40]
checked = diff = 0
worst = []
for f in files:
    bars = load(f)
    if len(bars) < 200:
        continue
    code = f.stem
    dates = [b['date'] for b in bars]
    for i, ref, m20, m60, stop in cmp.signal_days(bars):
        if i + 3 >= len(bars):
            continue
        mine = cmp.simulate(bars, i, ref, stop, cmp.CONFIGS[0])
        if mine is None:
            continue
        entry = bars[i + 1]['open'] * 1.0015
        card = {'fill_price': entry, 'stop_loss': stop, 'shares': 1,
                'first_trim': entry * 1.2, 'second_trim': entry * 1.4,
                'fill_date': bars[i + 1]['date'], 'cohort': 'signal_shadow', 'code': code}
        pos = Position(card, p, instrument(code))
        hist = list(bars[:i + 2])
        for j in range(i + 2, len(bars)):
            hist.append(bars[j])
            pos.step(bars[j]['date'], bars[j], hist)
        eng = pos.result()
        eng_ret = (pos.cash + pos.remaining * pos.last_price) / entry - 1
        checked += 1
        d = abs(eng_ret - mine[0])
        if d > 2e-4:
            diff += 1
            worst.append((code, bars[i]['date'], round(mine[0] * 100, 3), round(eng_ret * 100, 3), mine[2], pos.exit_reason))
print(f'对比 {checked} 笔，不一致 {diff} 笔')
for w in sorted(worst, key=lambda x: -abs(x[2] - x[3]))[:10]:
    print('  ', w)
