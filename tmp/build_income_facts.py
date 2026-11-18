"""One-off: build income (收息) facts from provider dividend history + year-end yields.

Written 2026-11-19. Read-only inputs:
  /tmp/raw/div-20261119.json  data_dividend(codes=6, years=8, all=true)
  provider yield_ttm at 2023-12-29 / 2024-12-31 / 2025-12-31 / 2026-11-18 (data_quote)

Convention (documented in the fact's basis, must not drift):
  - 分红按**除权年份**归集，cashDiviRMB 是「每 10 股派现」，每股=÷10
  - yield_ttm / 3 年 yield 中位数 **全部取自 provider 的 dividend_ratio_ttm**，同一口径
  - 3 年 yield 中位数 = 2023/2024/2025 三个年末交易日的 dividend_ratio_ttm 中位数
  - dividend_totals = 最近三个完整除权年的每股分红总额（年化，含中期+年度）
"""
import json
import statistics
from pathlib import Path

from invest.io import ROOT, read_json, atomic_json, digest
from invest.pools import income_check

DAY = '2026-11-18'
CODES = {
    'sh601988': '中国银行', 'sz000651': '格力电器', 'sh601009': '南京银行',
    'sh600900': '长江电力', 'sh601088': '中国神华', 'sh601919': '中远海控',
}
# provider dividend_ratio_ttm, read from data_quote at each date
YIELD = {
    '2023-12-29': {'sh601988': 5.81, 'sz000651': 6.20, 'sh601009': 7.23, 'sh600900': 3.52, 'sh601088': 8.13, 'sh601919': 19.92},
    '2024-12-31': {'sh601988': 4.29, 'sz000651': 5.16, 'sh601009': 7.88, 'sh600900': 2.77, 'sh601088': 5.20, 'sh601919': 4.84},
    '2025-12-31': {'sh601988': 3.85, 'sz000651': 7.44, 'sh601009': 4.34, 'sh600900': 3.47, 'sh601088': 8.00, 'sh601919': 10.47},
    '2026-11-18': {'sh601988': 3.08, 'sz000651': 7.35, 'sh601009': 3.99, 'sh600900': 3.26, 'sh601088': 3.97, 'sh601919': 4.96},
}
CLOSE = {  # local qfq closes, used only for the TTM cross-check and context
    '2026-11-18': {'sh601988': 7.34, 'sz000651': 40.75, 'sh601009': 13.27, 'sh600900': 30.68, 'sh601088': 50.69, 'sh601919': 17.58},
    '2025-12-31': {'sh601988': 5.73, 'sz000651': 40.22, 'sh601009': 11.43, 'sh600900': 27.19, 'sh601088': 40.50, 'sh601919': 15.18},
    '2024-12-31': {'sh601988': 5.51, 'sz000651': 45.45, 'sh601009': 10.65, 'sh600900': 29.55, 'sh601088': 43.48, 'sh601919': 15.50},
    '2023-12-29': {'sh601988': 3.99, 'sz000651': 32.17, 'sh601009': 7.38, 'sh600900': 23.34, 'sh601088': 31.35, 'sh601919': 9.58},
}
INDUSTRY = {}
CODE_NAMES = {}

raw = json.load(open('/tmp/raw/div-20261119.json'))
inst = read_json(ROOT / 'data/instruments.json')
facts = read_json(ROOT / 'data/facts.json')
snap = read_json(ROOT / 'backtest/snap' / DAY / 'signals-v2.json')
liq = {r['code']: r['liquidity'] for r in snap['rows']}
SESSIONS_365 = '2025-11-18'


def norm(s):
    s = str(s)[:8]
    return f'{s[:4]}-{s[4:6]}-{s[6:8]}'


report = {}
for code, name in CODES.items():
    industry = inst[code]['theme']
    INDUSTRY[code] = industry
    paid = []
    for p in raw[code]['plans']:
        ex, cash = p.get('exDiviDate'), p.get('cashDiviRMB')
        if not ex or not cash:
            continue
        dt = norm(ex)
        if dt > DAY:
            continue
        paid.append((dt, float(cash) / 10))
    paid.sort()
    ttm = sum(ps for dt, ps in paid if dt > SESSIONS_365)
    computed_yield = ttm / CLOSE[DAY][code] * 100
    provider_yield = YIELD[DAY][code]
    delta = computed_yield - provider_yield
    by_year = {}
    for dt, ps in paid:
        by_year[dt[:4]] = by_year.get(dt[:4], 0.0) + ps
    years5 = [y for y in ('2021', '2022', '2023', '2024', '2025') if by_year.get(y, 0) > 0]
    totals = [round(by_year.get(y, 0.0), 4) for y in ('2023', '2024', '2025')]
    y3 = [YIELD[d][code] for d in ('2023-12-29', '2024-12-31', '2025-12-31')]
    median = round(statistics.median(y3), 2)
    report[code] = {
        'name': name, 'industry': industry, 'ttm_per_share': round(ttm, 4),
        'ttm_per_10': round(ttm * 10, 3), 'computed_yield': round(computed_yield, 2),
        'provider_yield': provider_yield, 'delta_pp': round(delta, 2),
        'years_with_dividend_5y': len(years5), 'totals_2325': totals,
        'yield_2325': y3, 'yield_median_3y': median,
        'liquidity': liq[code]['state'], 'is_hs300': True,
        'not_st': (facts.get(code, {}).get('not_st') or {}).get('value'),
        'not_st_asof': (facts.get(code, {}).get('not_st') or {}).get('asof'),
    }
    assert abs(delta) <= 0.06, f'{code} TTM 与行情不一致: {computed_yield:.2f} vs {provider_yield}'

print(json.dumps(report, ensure_ascii=False, indent=1))

# ---- write facts
src = {'path': 'backtest/raw/div-20261119.json', 'sha256': digest(Path('/tmp/raw/div-20261119.json').read_bytes()),
       'provider': 'westock-mcp data_dividend(years=8,all=true) + data_quote(dividend_ratio_ttm)'}
for code, r in report.items():
    f = r['facts'] = {
        'years_dividend': r['years_with_dividend_5y'],
        'dividend_totals': r['totals_2325'],
        'yield_ttm': r['provider_yield'],
        'three_year_yield_median': r['yield_median_3y'],
        'not_st': bool(r['not_st']),
        'liquidity_pass': r['liquidity'] == 'PASS',
        'is_hs300': True,
        'industry': r['industry'],
    }
    facts.setdefault(code, {})['income'] = {
        'asof': DAY, 'ingested': '2026-11-19', 'source': src,
        'basis': ('yield_ttm=行情 dividend_ratio_ttm；3年yield中位数=2023/2024/2025年末交易日 dividend_ratio_ttm 的中位数；'
                  '分红按除权年份归集（每10股派现÷10），dividend_totals 为 2023/2024/2025 每股年化总额；'
                  'years_dividend 为 2021-2025 有现金分红的年数'),
        'detail': {k: r[k] for k in ('ttm_per_share', 'computed_yield', 'delta_pp', 'yield_2325', 'yield_median_3y')},
        'facts': f,
    }
    out = income_check(f, [{'date': DAY, 'yield_ttm': r['provider_yield']}], DAY, ['2026-11-18'], None)
    r['income_check'] = out

print(json.dumps({c: r['income_check'] for c, r in report.items()}, ensure_ascii=False, indent=1))

if __import__('sys').argv[1:] == ['--write']:
    atomic_json(ROOT / 'data/facts.json', facts)

    # yield history for the 20/40-session counters; append-only, one row per code per session
    inc_path = ROOT / 'ledger' / 'income.jsonl'
    existing = set()
    if inc_path.exists():
        for line in inc_path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                r = json.loads(line)
                existing.add((r.get('code'), r.get('date')))
    rows = []
    for code, r in report.items():
        if (code, DAY) in existing:
            continue
        rows.append({'date': DAY, 'code': CODE_NAMES.get(code) or r['name'], 'yield_ttm': r['provider_yield'],
                     'yield_median_3y': r['yield_median_3y'], 'source': 'data_quote.dividend_ratio_ttm',
                     'asof': DAY, 'ingested': '2026-11-19', 'price': CLOSE[DAY][code]})
    if rows:
        with inc_path.open('a', encoding='utf-8') as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + '\n')

    # display cache only: no code reads state.income_review, but the daily report does
    state = read_json(ROOT / 'state.json')
    state['income_review'] = {
        'last_date': DAY, 'data_date': DAY,
        'source': 'data_quote.dividend_ratio_ttm（每只单独取，含历史年末值）',
        'note': '§4.10 每日刷新股息率。口径：yield=近12个月已除权每股派现÷收盘；3年中位数取2023/2024/2025年末 dividend_ratio_ttm 的中位数。',
        'result': [{'code': c, 'name': r['name'], 'div_ttm': r['provider_yield'],
                    'median_3y': r['yield_median_3y'], 'verdict': (
                        'FILTER_5Y' if r['years_with_dividend_5y'] < 5 else
                        '低于3.3%准入线' if r['provider_yield'] < 3.3 else
                        '低于自身3年中位数' if r['provider_yield'] < r['yield_median_3y'] else
                        '达标首批5%')} for c, r in report.items()],
    }
    atomic_json(ROOT / 'state.json', state)

    atomic_json(ROOT / 'runs' / 'income-facts-20261119.json', {
        'at': '2026-11-19T03:55+08:00', 'asof': DAY,
        'action': 'build_income_facts', 'codes': list(report),
        'inputs': ['/tmp/raw/div-20261119.json',
                   'data_quote 2023-12-29 / 2024-12-31 / 2025-12-31 / 2026-11-18'],
        'ttm_cross_check_max_delta_pp': max(abs(r['delta_pp']) for r in report.values()),
        'income_actions': {c: r['income_check']['action'] for c, r in report.items()},
        'ledger_rows_added': len(rows),
        'note': '只写 facts.income / ledger/income.jsonl / state.income_review 展示缓存；不动持仓、账本买卖、池成员。',
    })
    print('facts + income ledger + income_review written')
else:
    print('dry run (pass --write to persist)')
