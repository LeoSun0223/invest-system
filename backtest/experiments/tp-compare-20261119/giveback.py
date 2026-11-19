"""针对「涨到+19%再回落到+5%」这一具体情形，量化不同出场规则的差异。"""
import copy, importlib.util, statistics, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from invest.io import ROOT
from invest.market import load
from invest.policy import load_policy
from invest.risk import instrument
from invest.engine import Position

spec = importlib.util.spec_from_file_location('ex', Path(__file__).with_name('experiment.py'))
ex = importlib.util.module_from_spec(spec); spec.loader.exec_module(ex)

p = load_policy()
rows = []
for f in sorted((ROOT / 'backtest/daily').glob('*.json')):
    bars = load(f)
    if len(bars) < 200:
        continue
    for i in ex.find_signals(bars, f.stem):
        rec = {'code': f.stem, 'date': bars[i]['date']}
        for cfg in ex.CONFIGS:
            entry = bars[i + 1]['open'] * 1.0015
            po = copy.deepcopy(p)
            if cfg['lock']:
                po['profit_lock'] = cfg['lock']
            card = {'fill_price': entry, 'stop_loss': bars[i]['close'] * .92, 'shares': 1,
                    'first_trim': entry * (1 + cfg['tp1']), 'second_trim': entry * (1 + cfg['tp2']),
                    'fill_date': bars[i + 1]['date'], 'cohort': 'signal_shadow', 'code': f.stem}
            pos = Position(card, po, instrument(f.stem))
            hist = list(bars[:i + 2])
            for j in range(i + 2, min(len(bars), i + 2 + 125)):
                hist.append(bars[j]); pos.step(bars[j]['date'], bars[j], hist)
                if pos.remaining <= 1e-9:
                    break
            rec[cfg['name']] = (pos.cash + pos.remaining * pos.last_price) / entry - 1
            rec['mfe'] = pos.mfe
        rows.append(rec)

names = [c['name'] for c in ex.CONFIGS]
print(f'总样本 {len(rows)}')
for lo, hi in ((.19, 9), (.15, .19), (-9, .05)):
    g = [r for r in rows if lo <= r['mfe'] < hi]
    if not g:
        continue
    print(f"\n峰值区间 [{lo:+.0%}, {hi if hi<9 else 99:+.0%}) 共 {len(g)} 笔，占 {len(g)/len(rows)*100:.1f}%")
    for n in names:
        v = [r[n] for r in g]
        print(f"  {n:34s} 均值 {sum(v)/len(v)*100:+.2f}%  中位 {statistics.median(v)*100:+.2f}%  "
              f"亏钱占比 {sum(1 for x in v if x<0)/len(v)*100:.0f}%")

# 回吐案例：峰值≥19% 且最终收益≤5%
give = [r for r in rows if r['mfe'] >= .19 and r['BASE 现规则 20/40'] <= .05]
print(f"\n「冲高≥+19% 后回落到 ≤+5%」的实际发生 {len(give)} 笔，占峰值≥19%样本的 "
      f"{len(give)/max(1,len([r for r in rows if r['mfe']>=.19]))*100:.0f}%")
for n in names:
    v = [r[n] for r in give]
    print(f"  {n:34s} 在这批里均值 {sum(v)/len(v)*100:+.2f}%")
