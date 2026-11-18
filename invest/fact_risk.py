"""Merge provider risk facts (pledge/unlock/goodwill/labels) into data/facts.json.

Only symbols present in the local capture are touched. Anything absent keeps its
prior value or stays UNKNOWN. A missing provider field is never written as zero:
the capture itself records whether the balance sheet simply has no goodwill line.
Every written fact carries source path, sha256 and asof so eligibility can expire it.
"""
from collections import Counter
from pathlib import Path
from .io import ROOT, read_json, atomic_json, digest
from .facts import stamp, capture_day

GROUPS = {'pledge': 'pledge_pct', 'unlock': 'unlock_pct', 'goodwill': 'goodwill_pct'}
LABELS = {'not_st': 'st', 'not_delisting': 'delisting'}


def latest_capture(root):
    files = sorted((root / 'backtest/raw').glob('risk-*.json'))
    if not files:
        raise ValueError('no risk capture under backtest/raw')
    return files[-1]


def apply(root=ROOT, capture=None, write=True):
    path = Path(capture) if capture else latest_capture(root)
    if not path.is_absolute():
        path = root / path
    raw = read_json(path)
    facts = read_json(root / 'data/facts.json')
    src = {'path': str(path.relative_to(root)), 'sha256': digest(path.read_bytes())}
    loaded = capture_day(raw)
    counts = Counter(); skipped = []

    for group, field in GROUPS.items():
        for code, row in (raw.get(group) or {}).items():
            value = row.get('value'); asof = row.get('asof')
            if value is None or not asof:
                skipped.append({'code': code, 'field': field, 'reason': 'value_or_asof_missing'})
                continue
            entry = facts.setdefault(code, {})
            prior = entry.get(field)
            if prior and str(prior.get('asof', '')) > str(asof):
                skipped.append({'code': code, 'field': field, 'reason': 'local_fact_is_newer'})
                continue
            patch = {'value': float(value), 'asof': asof, 'ingested': stamp(prior, asof, loaded),
                     'source': src, 'basis': 'provider_' + group}
            if row.get('note'):
                patch['note'] = row['note']
            entry[field] = patch
            counts[field] += 1

    labels = raw.get('labels') or {}
    for code in raw.get('checked_labels') or []:
        entry = facts.setdefault(code, {})
        for field, key in LABELS.items():
            label = labels.get(key) or {}
            if not label.get('date'):
                skipped.append({'code': code, 'field': field, 'reason': 'label_date_missing'})
                continue
            prior = entry.get(field)
            if prior and str(prior.get('asof', '')) > str(label['date']):
                skipped.append({'code': code, 'field': field, 'reason': 'local_fact_is_newer'})
                continue
            entry[field] = {'value': code not in set(label.get('hit') or []),
                            'asof': label['date'], 'ingested': stamp(prior, label['date'], loaded),
                            'source': src,
                            'basis': 'provider_label_absent_' + key}
            counts[field] += 1

    if write:
        atomic_json(root / 'data/facts.json', facts)
    return {'capture': str(path.relative_to(root)), 'symbols_touched': len(raw.get('checked_labels') or []),
            'written': dict(counts), 'skipped': skipped, 'wrote_facts': bool(write)}


if __name__ == '__main__':
    import json
    print(json.dumps(apply(), ensure_ascii=False, indent=2))
