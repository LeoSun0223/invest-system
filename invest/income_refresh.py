"""Daily yield refresh for the income pool.

Without this step `income_check` can never leave WAIT_YIELD_HISTORY: the 20/40-session
counters need one observation per session, and nothing else in the pipeline writes them.
The module is deliberately narrow — it only records what the provider actually returns,
never infers a yield, and never touches pool membership or positions.
"""
from pathlib import Path

import json
import os

from .io import ROOT, read_json, atomic_json, digest

MIN_SANE, MAX_SANE = 0.0, 50.0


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

    if write:
        if new_rows:
            inc.parent.mkdir(parents=True, exist_ok=True)
            with inc.open('a', encoding='utf-8') as fh:
                for row in new_rows:
                    fh.write(json.dumps(row, ensure_ascii=False) + '\n')
                fh.flush(); os.fsync(fh.fileno())
        atomic_json(root / 'data/facts.json', facts)
    return {'day': day, 'pool': len(pool), 'rows_added': len(new_rows),
            'facts_touched': touched, 'skipped': stale, 'wrote': bool(write)}
