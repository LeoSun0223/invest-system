"""Secondary source for the pledge gate when the provider returns null.

The provider's `data_risk` endpoint returns `pledge: null` for some issuers, and the
rule has always been "never write zero when the source returns nothing". That left
three pool names stuck at UNKNOWN forever (sh600009, sh601607, sh603369), which also
made `check.ready_for_business_writes` false every day.

This module accepts a curated capture of the *periodic report* shareholder table — the
"质押、标记或冻结情况" column, which the provider does expose inside announcement text —
and turns it into a bounded claim, not a guess:

    if the top-10 holders total X% of shares and every one of them is unpledged,
    then total pledged shares <= 100 - X.

That bound is only written when it is **below the 50% gate**, i.e. when the evidence
alone decides the threshold. Above the bound the fact stays UNKNOWN. The written fact
carries `basis=report_top10_bound` and the bound in its note, so nobody can later
mistake it for a provider-measured 0%.
"""
from pathlib import Path

from .io import ROOT, read_json, atomic_json, digest
from .policy import load_policy


def apply(capture, root=ROOT, write=True):
    path = Path(capture)
    if not path.is_absolute():
        path = root / path
    raw = read_json(path)
    day = str(raw.get('captured') or '')[:10]
    if not day:
        raise ValueError('capture needs a captured date')
    p = load_policy(root=root)
    limit = float(p['pledge_fallback_min_share_pct'])
    facts = read_json(root / 'data/facts.json')
    src = {'path': str(path.relative_to(root)), 'sha256': digest(path.read_bytes()),
           'provider': raw.get('source') or 'periodic_report_top10_pledge_column'}
    written, skipped = [], []
    for code, row in (raw.get('codes') or {}).items():
        entry = facts.setdefault(code, {})
        prior = entry.get('pledge_pct')
        if prior and str(prior.get('asof', '')) > str(row.get('asof', '')):
            skipped.append({'code': code, 'reason': 'local_fact_is_newer'})
            continue
        if row.get('pledge_shares'):
            skipped.append({'code': code, 'reason': 'report_shows_pledge_use_value_directly'})
            continue
        top10 = row.get('top10_pct')
        if top10 is None:
            skipped.append({'code': code, 'reason': 'top10_pct_missing'})
            continue
        bound = round(100.0 - float(top10), 4)
        if row.get('all_unpledged') is not True:
            skipped.append({'code': code, 'reason': 'report_does_not_state_unpledged'})
            continue
        if bound >= limit:
            skipped.append({'code': code, 'reason': f'bound_not_below_gate({bound:.2f}>={limit:.0f})'})
            continue
        entry['pledge_pct'] = {
            'value': 0.0, 'asof': str(row['asof'])[:10], 'ingested': day,
            'source': src, 'basis': 'report_top10_bound',
            'note': (f'前十大股东合计 {float(top10):.2f}% 且质押栏全部为「无」→ '
                     f'全口径质押上界 {bound:.2f}% < {limit:.0f}% 闸门；'
                     f'非 provider 实测值，属上界推断'),
        }
        written.append({'code': code, 'bound': bound, 'top10_pct': float(top10)})
    if write:
        atomic_json(root / 'data/facts.json', facts)
    return {'capture': str(path.relative_to(root)), 'written': written, 'skipped': skipped,
            'wrote_facts': bool(write)}
