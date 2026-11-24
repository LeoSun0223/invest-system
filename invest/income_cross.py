"""Independent cross-check of the income yield from actual dividend records.

`data_quote.dividend_ratio_ttm` is a trailing-365-day window over *ex-dividend dates*.
For a semiannual payer that straddles the window boundary this produces a number that
is arithmetically correct and economically useless: on 2026-11-24 南京银行 showed
1.65% because the 2026-11-25 interim sat one day outside the window while the
2025-11-20 interim had already dropped out. The true forward run-rate was ~4.1%.

So this module recomputes the yield from `data_dividend` cash records and reports the
gap between "window value" and "window + next 90 days". A gap above the policy
threshold means the provider number is boundary-distorted, and the caller must not act
on it — neither to buy the first tranche nor to accumulate low-yield days toward the
halve/exit counters.

Nothing here overwrites `yield_ttm`. The provider value stays the single gating number
until a human decides which definition to adopt; this module only blocks actions when
the two definitions disagree.
"""
from datetime import date, timedelta
from pathlib import Path

from .io import ROOT, read_json, atomic_json, digest
from .policy import load_policy


def _cash_rows(plans):
    rows = []
    for plan in plans or []:
        ex = str(plan.get('exDiviDate') or '')[:10]
        cash = plan.get('cashDiviRMB')
        if not ex or cash in (None, ''):
            continue
        try:
            per_share = float(cash) / 10.0
        except (TypeError, ValueError):
            continue
        rows.append((ex, per_share))
    rows.sort()
    return rows


def compute(plans, price, day, forward_days=90):
    if not price or price <= 0:
        raise ValueError('price must be positive')
    d0 = date.fromisoformat(day) - timedelta(days=365)
    d1 = date.fromisoformat(day) + timedelta(days=forward_days)
    rows = _cash_rows(plans)
    window = sum(v for d, v in rows if d0 < date.fromisoformat(d) <= date.fromisoformat(day))
    forward = sum(v for d, v in rows if d0 < date.fromisoformat(d) <= d1)
    return {'ttm_window_pct': round(window / price * 100, 2),
            'forward_pct': round(forward / price * 100, 2),
            'window_ps': round(window, 4), 'forward_ps': round(forward, 4),
            'payments_in_window': sum(1 for d, _ in rows if d0 < date.fromisoformat(d) <= date.fromisoformat(day)),
            'payments_in_forward': sum(1 for d, _ in rows if d0 < date.fromisoformat(d) <= d1)}


def apply(capture, day, root=ROOT, write=True):
    path = Path(capture)
    if not path.is_absolute():
        path = root / path
    raw = read_json(path)
    p = load_policy(root=root)
    limit = float(p['yield_cross_gap_pp'])
    facts = read_json(root / 'data/facts.json')
    src = {'path': str(path.relative_to(root)), 'sha256': digest(path.read_bytes()),
           'provider': raw.get('source') or 'westock-mcp data_dividend'}
    checked = []
    for code, row in (raw.get('codes') or {}).items():
        entry = facts.get(code, {}).get('income')
        if not entry or not entry.get('facts'):
            checked.append({'code': code, 'state': 'NO_INCOME_FACTS'})
            continue
        res = compute(row.get('plans'), row.get('price'), day)
        gap = round(res['forward_pct'] - res['ttm_window_pct'], 2)
        state = 'DIVERGENT' if gap > limit else 'OK'
        entry['facts']['yield_cross'] = {
            'state': state, 'gap_pp': gap,
            'ttm_window_pct': res['ttm_window_pct'], 'forward_pct': res['forward_pct'],
            'provider_pct': entry['facts'].get('yield_ttm'),
            'price': row.get('price'), 'asof': day, 'ingested': day,
            'source': src, 'forward_days': 90,
        }
        if state == 'DIVERGENT':
            entry['asof'] = max(str(entry.get('asof') or day), day)
        checked.append({'code': code, 'state': state, 'gap_pp': gap,
                        'ttm_window_pct': res['ttm_window_pct'], 'forward_pct': res['forward_pct'],
                        'provider_pct': entry['facts'].get('yield_ttm')})
    if write:
        atomic_json(root / 'data/facts.json', facts)
    return {'day': day, 'checked': checked, 'limit_pp': limit, 'wrote': bool(write)}
