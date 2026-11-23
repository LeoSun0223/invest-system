"""Backfill point-in-time F19 from data_finance income captures.

The legacy collector wrote TORGrowRate_Q; the data_finance income table returns the
same quarterly revenue growth as OperatingRevenueGrowRate_Q. Without that mapping the
whole row scored None and eligibility stayed UNKNOWN even though 12 report periods
were already on disk. Every written fact keeps the capture path, its sha256 and the
disclosure date, so eligibility can expire it like any other fact.
"""
import json
from pathlib import Path
from .io import ROOT, read_json, atomic_json, digest
from .fundamentals import f19, report_pair, num
from .facts import stamp, capture_day

REVENUE_Q = ('TORGrowRate_Q', 'OperatingRevenueGrowRate_Q', 'OperatingRevenueGrowRate')
ALIASES = {'TORGrowRate_Q': REVENUE_Q, 'NPParentCompanyYOY_Q': ('NPParentCompanyYOY_Q',),
           'ROETTM': ('ROETTM',), 'TORGrowRate': ('TORGrowRate',), 'NPParentCompanyYOY': ('NPParentCompanyYOY',)}


def normalize(rows):
    out = []
    for row in rows:
        fixed = dict(row)
        for target, names in ALIASES.items():
            if fixed.get(target) is not None:
                continue
            for name in names:
                if row.get(name) is not None:
                    fixed[target] = row[name]
                    break
        out.append(fixed)
    return out


def symbols_of(data):
    payload = data.get('data') if isinstance(data, dict) and 'data' in data else data
    if not isinstance(payload, dict):
        return
    for code, rows in payload.items():
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            yield code, rows


def scoring_of(root=ROOT):
    """Scoring rule comes from the active policy, never from the caller's mood."""
    from .policy import load_policy
    return load_policy(root=root).get('f19_scoring') or 'legacy'


def apply(root=ROOT, capture=None, asof=None, write=True, basis='quarterly', scoring=None):
    path = Path(capture) if capture else root / 'backtest/raw/fin-income-20261115.json'
    if not path.is_absolute():
        path = root / path
    raw = read_json(path)
    asof = asof or str(read_json(path).get('captured', ''))[:10] or '2026-11-15'
    facts = read_json(root / 'data/facts.json')
    src = {'path': str(path.relative_to(root)), 'sha256': digest(path.read_bytes())}
    loaded = capture_day(raw)
    written, gaps = [], []
    for code, rows in symbols_of(raw):
        rows = normalize(rows)
        cur, prev = report_pair(rows, asof)
        score, npg = f19(rows, asof, basis, scoring or scoring_of(root))
        if score is None or not cur:
            gaps.append({'code': code, 'reason': 'insufficient_fields_or_periods',
                         'has_cur': bool(cur), 'has_prev': bool(prev)})
            continue
        when = cur['InfoPublDate'][:10]
        entry = facts.setdefault(code, {})
        prior = entry.get('f19')
        if prior and str(prior.get('asof', '')) > when:
            gaps.append({'code': code, 'reason': 'local_fact_is_newer'})
            continue
        entry['f19'] = {'value': score, 'basis': basis, 'asof': when, 'report_period': cur['EndDate'][:10],
                        'ingested': stamp(prior, when, loaded),
                        'source': src, 'components': {
                            'revenue_growth_q': num(cur.get('TORGrowRate_Q')),
                            'net_profit_growth_q': num(cur.get('NPParentCompanyYOY_Q')),
                            'previous_net_profit_growth_q': num(prev.get('NPParentCompanyYOY_Q')) if prev else None,
                            'roe_ttm': num(cur.get('ROETTM')),
                            'previous_report_period': prev.get('EndDate')[:10] if prev else None}}
        entry['logic'] = {'npg': npg, 'roe_ttm': num(cur.get('ROETTM')), 'asof': when,
                          'ingested': stamp(entry.get('logic'), when, loaded), 'source': src}
        written.append({'code': code, 'f19': score, 'asof': when, 'period': cur['EndDate'][:10]})
    if write:
        atomic_json(root / 'data/facts.json', facts)
    return {'capture': str(path.relative_to(root)), 'written': written, 'gaps': gaps, 'wrote_facts': bool(write)}


if __name__ == '__main__':
    print(json.dumps(apply(), ensure_ascii=False, indent=1))
