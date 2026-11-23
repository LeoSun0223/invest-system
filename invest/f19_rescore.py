"""Recompute stored F19 from its own components after a scoring-rule change.

The score is a pure function of four numbers already stored alongside it, so a rule
change must not require re-fetching statements. This module rewrites only `value`,
never `asof`/`ingested`/`source`, and records the before/after in the fact itself so a
later reader can tell which rule produced the number.

Point-in-time caveat: the rewritten value applies from the policy's `effective_from`.
Facts are current-state caches, not a per-date series, so a replay before that date
reads the new score. Stored in the fact as `rescored.from_date` for exactly this reason.
"""
from .io import ROOT, read_json, atomic_json
from .fundamentals import num
from .policy import load_policy


def score_from_components(comp, scoring):
    rev = num(comp.get('revenue_growth_q'))
    npg = num(comp.get('net_profit_growth_q'))
    prior = num(comp.get('previous_net_profit_growth_q'))
    roe = num(comp.get('roe_ttm'))
    if None in (rev, npg, prior, roe):
        return None
    accel = npg > 0 and npg > prior and (scoring == 'legacy' or prior >= 0)
    return (6 if rev > 0 else 0) + (8 if accel else 0) + (5 if roe > 8 else 0)


def rescore(root=ROOT, scoring=None, day=None, write=True, out=None):
    p = load_policy(root=root)
    scoring = scoring or p.get('f19_scoring') or 'legacy'
    from_date = p.get('f19_scoring_from') or p['effective_from']
    facts = read_json(root / 'data/facts.json')
    changed, skipped, unchanged = [], [], 0
    for code, entry in facts.items():
        x = entry.get('f19')
        if not isinstance(x, dict):
            continue
        comp = x.get('components') or {}
        new = score_from_components(comp, scoring)
        if new is None:
            skipped.append({'code': code, 'reason': 'components_incomplete'})
            continue
        old = x.get('value')
        if old == new:
            unchanged += 1
            continue
        patch = {'from': old, 'to': new, 'scoring': scoring, 'from_date': from_date, 'on': day or str(read_json(root / 'state.json')['updated'])[:10]}
        if write:
            x['value'] = new
            x['rescored'] = patch
        changed.append({'code': code, **patch})
    report = {'scoring': scoring, 'from_date': from_date, 'facts_total': sum(1 for e in facts.values() if e.get('f19')),
              'changed': len(changed), 'unchanged': unchanged, 'skipped': skipped,
              'rows': sorted(changed, key=lambda r: r['code'])}
    if write:
        atomic_json(root / 'data/facts.json', facts)
    if out:
        atomic_json(out, report)
    return report
