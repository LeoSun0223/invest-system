"""Ingestion clock for sourced facts.

`asof` says when the data became public. `ingested` says when this machine first
held it. Every replay re-reads the *current* facts file, so without `ingested` a
fact loaded tonight is silently treated as known on every earlier decision date —
that is hindsight, and it moves sells one session earlier than reality allows.

A fact may drive a decision dated on or after both stamps.
"""
from datetime import date

from .io import ROOT, read_json, atomic_json


def today():
    return date.today().isoformat()


def stamp(prior, asof, day=None):
    """First day we held this value locally; re-merging the same asof keeps it."""
    day = day or today()
    if isinstance(prior, dict) and str(prior.get('asof') or '') == str(asof) and prior.get('ingested'):
        return min(str(prior['ingested'])[:10], day)
    return day


def capture_day(raw, fallback=None):
    """A capture file records when it was pulled; prefer it over the merge day."""
    when = str((raw or {}).get('captured') or '')[:10]
    return when if len(when) == 10 and when[4] == '-' else (fallback or today())


def backfill(root=ROOT, write=False):
    """Legacy facts carry no `ingested`. Assume the disclosure date: never later."""
    path = root / 'data/facts.json'
    facts = read_json(path)
    touched, already = [], []
    for code, entry in facts.items():
        if not isinstance(entry, dict):
            continue
        for field, fact in entry.items():
            if not isinstance(fact, dict) or not fact.get('asof'):
                continue
            if fact.get('ingested'):
                already.append({'code': code, 'field': field})
                continue
            fact['ingested'] = str(fact['asof'])[:10]
            touched.append({'code': code, 'field': field, 'ingested': fact['ingested']})
    if write:
        atomic_json(path, facts)
    return {'touched': len(touched), 'already': len(already), 'wrote': bool(write),
            'sample': touched[:5]}
