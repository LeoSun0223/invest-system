"""Daily yield refresh for the income pool.

Without this step `income_check` can never leave WAIT_YIELD_HISTORY: the 20/40-session
counters need one observation per session, and nothing else in the pipeline writes them.
The module is deliberately narrow — it only records what the provider actually returns,
never infers a yield, and never touches pool membership or positions.
"""
from pathlib import Path

import json
import os

from .io import ROOT, read_json, atomic_json, digest, assert_writable
from .pools import MIN_YIELD

MIN_SANE, MAX_SANE = 0.0, 50.0

# 与 pools.income_check 的 required 同源：缺任何一项都是 UNKNOWN，不是 FAIL。
REQUIRED = ('years_dividend', 'dividend_totals', 'yield_ttm', 'three_year_yield_median',
            'not_st', 'liquidity_pass', 'is_hs300', 'industry')

REVIEW_SOURCE = 'data/facts.json 的 income facts（income-refresh 自动重算，勿手改）'
REVIEW_NOTE = ('只反映输入侧门槛（yield/3年中位数/分红连续性/ST/流动性/沪深300/交叉验证差）；'
               '买什么、买多少看 state.income[].income_eligibility，动作不在这里复制')


def review(state, facts, day):
    """Derive state.income_review from today's facts.

    The block used to be hand-written and rotted: the 2026-11-18 copy still listed
    中远海控 after it left the pool and quoted yields five sessions old. It is a
    mirror of inputs only — duplicating buy actions here would just create a second
    version of income_check that can disagree with the real one.
    """
    rows = []
    for item in state.get('income', []):
        code = item['code'] if isinstance(item, dict) else item
        name = item.get('name') if isinstance(item, dict) else None
        entry = (facts.get(code) or {}).get('income') or {}
        f = entry.get('facts') or {}
        y, med = f.get('yield_ttm'), f.get('three_year_yield_median')
        totals = f.get('dividend_totals') if isinstance(f.get('dividend_totals'), list) else []
        cross = f.get('yield_cross') or {}
        cut = len(totals) >= 3 and totals[-2] < totals[-3] * .85 and totals[-1] < totals[-2] * .85
        missing = [k for k in REQUIRED if f.get(k) is None]
        if missing:
            verdict = 'UNKNOWN'
        elif cross.get('state') == 'DIVERGENT':
            verdict = 'WAIT_YIELD_CROSS'
        elif (f.get('not_st') is False or (f.get('years_dividend') or 0) < 5
              or f.get('liquidity_pass') is False or f.get('is_hs300') is False or cut):
            verdict = 'FAIL_INPUT'
        elif y < MIN_YIELD:
            verdict = 'WAIT_BELOW_MIN_YIELD'
        elif y < med:
            verdict = 'WAIT_BELOW_MEDIAN'
        else:
            verdict = 'PASS'
        rows.append({'code': code, 'name': name, 'yield_ttm': y, 'median_3y': med,
                     'min_yield': MIN_YIELD, 'cross_gap_pp': cross.get('gap_pp'),
                     'asof': entry.get('asof'), 'verdict': verdict})
    dates = {r['asof'] for r in rows if r['asof']}
    return {'last_date': day, 'data_date': day if dates <= {day} else max(dates),
            'source': REVIEW_SOURCE, 'note': REVIEW_NOTE, 'result': rows}


def _provider_rows(data):
    """Accept both the raw provider envelope and a flat {code: {...}} map."""
    if isinstance(data, dict) and isinstance(data.get('data'), dict) and 'ok' in data:
        data = data['data']
    if not isinstance(data, dict):
        raise ValueError('quote capture must be an object keyed by code')
    rows = {}
    for code, row in data.items():
        if not isinstance(row, dict):
            raise ValueError(f'{code}: quote row is not an object')
        value = row.get('dividend_ratio_ttm')
        if value is None:
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError(f'{code}: dividend_ratio_ttm not numeric')
        if not (MIN_SANE <= value <= MAX_SANE):
            raise ValueError(f'{code}: dividend_ratio_ttm out of range ({value})')
        rows[code] = {'yield_ttm': round(value, 4), 'price': row.get('price') or row.get('last')}
    return rows


def apply(source, day, root=ROOT, write=True, ingested=None):
    source = Path(source)
    data = _provider_rows(read_json(source))
    state = read_json(root / 'state.json')
    pool = [x['code'] if isinstance(x, dict) else x for x in state.get('income', [])]
    if not pool:
        raise ValueError('income pool is empty; nothing to refresh')

    missing = [c for c in pool if c not in data]
    if missing:
        raise ValueError('quote capture misses pool members: ' + ','.join(missing))

    inc = root / 'ledger' / 'income.jsonl'
    seen = set()
    if inc.exists():
        for line in inc.read_text(encoding='utf-8').splitlines():
            if line.strip():
                r = json.loads(line)
                seen.add((r.get('code'), r.get('date')))

    names = {x['code']: x.get('name') for x in state.get('income', []) if isinstance(x, dict)}
    new_rows = []
    for code in pool:
        if (code, day) in seen:
            continue
        new_rows.append({'date': day, 'code': code, 'name': names.get(code),
                         'yield_ttm': data[code]['yield_ttm'], 'price': data[code]['price'],
                         'source': 'data_quote.dividend_ratio_ttm', 'asof': day,
                         'ingested': ingested or day})

    src = {'path': str(source), 'sha256': digest(source.read_bytes())}
    facts = read_json(root / 'data/facts.json')
    touched, stale = [], []
    for code in pool:
        entry = facts.setdefault(code, {}).get('income')
        if not entry or not entry.get('facts'):
            stale.append({'code': code, 'reason': 'no_income_facts_yet'})
            continue
        if entry.get('asof') and entry['asof'] > day:
            stale.append({'code': code, 'reason': 'local_fact_is_newer'})
            continue
        entry['facts']['yield_ttm'] = data[code]['yield_ttm']
        entry['asof'] = day
        entry['ingested'] = ingested or day
        entry['price_source'] = src
        touched.append(code)

    block = review(state, facts, day)
    if write:
        assert_writable(root)
        if new_rows:
            inc.parent.mkdir(parents=True, exist_ok=True)
            with inc.open('a', encoding='utf-8') as fh:
                for row in new_rows:
                    fh.write(json.dumps(row, ensure_ascii=False) + '\n')
                fh.flush(); os.fsync(fh.fileno())
        atomic_json(root / 'data/facts.json', facts)
        state['income_review'] = block
        atomic_json(root / 'state.json', state)
    return {'day': day, 'pool': len(pool), 'rows_added': len(new_rows),
            'facts_touched': touched, 'skipped': stale, 'wrote': bool(write),
            'review': {r['code']: r['verdict'] for r in block['result']}}
