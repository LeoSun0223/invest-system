"""Give financial-statement facts their own expiry.

`fact_expiry_sessions=20` exists so that ST, delisting, pledge and unlock flags are
re-checked often: those change without warning. Financial statements do not. A
quarterly report stays the latest available statement until the next reporting
season's disclosure deadline, which is roughly five months later. Expiring it after
20 sessions made every stock in the pool flip to UNKNOWN once a quarter and stay
there until the next report - a scheduled five-month shutdown that has nothing to
do with data quality.

The fix is not a longer stale window in policy. It writes an explicit `expires` on
facts that come from a balance sheet or income statement, computed from the statutory
disclosure calendar, and leaves fast-moving facts on the 20-session rule:

  2026-03-31 (Q1)   -> 2026-08-31  (interim report deadline)
  2026-06-30 (H1)   -> 2026-10-31  (Q3 report deadline)
  2026-09-30 (Q3)   -> 2027-04-30  (annual report deadline)
  2026-12-31 (FY)   -> 2027-08-31  (interim report deadline)

`expires` is honoured by `risk.eligibility` ahead of the session count, so a fact
carrying it is judged on its own calendar and nothing else.
"""
import json
from datetime import date, timedelta

from .io import ROOT, read_json, atomic_json, digest

# Fields sourced from a balance sheet or income statement: slow-moving, quarterly.
FINANCIAL_FIELDS = ('f19', 'goodwill_pct')

QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))

# Deadline for the *next* report, i.e. the date after which this one is superseded.
NEXT_DEADLINE = {(3, 31): ((8, 31), 0), (6, 30): ((10, 31), 0),
                 (9, 30): ((4, 30), 1), (12, 31): ((8, 31), 1)}


def report_period(day):
    """Latest quarter end on or before `day`."""
    d = date.fromisoformat(str(day)[:10])
    for month, dom in reversed(QUARTER_ENDS):
        if (d.month, d.day) >= (month, dom):
            return date(d.year, month, dom)
    return date(d.year - 1, 12, 31)


def deadline(period):
    """Statutory disclosure deadline of the report that follows `period`."""
    key = (period.month, period.day)
    (month, dom), year_offset = NEXT_DEADLINE[key]
    return date(period.year + year_offset, month, dom).isoformat()


def expires_for(fact):
    """Expiry for one financial fact, or None when it has nothing to anchor on."""
    if not isinstance(fact, dict):
        return None
    stated = fact.get('report_period')
    anchor = stated or fact.get('asof')
    if not anchor:
        return None
    return deadline(report_period(anchor))


def backfill(root=ROOT, write=False):
    path = root / 'data/facts.json'
    facts = read_json(path)
    before = digest(facts)
    touched, already, skipped = [], [], []
    for code, entry in facts.items():
        if not isinstance(entry, dict):
            continue
        for field in FINANCIAL_FIELDS:
            fact = entry.get(field)
            if not isinstance(fact, dict):
                continue
            value = expires_for(fact)
            if not value:
                skipped.append({'code': code, 'field': field, 'reason': 'no_report_period_or_asof'})
                continue
            if fact.get('expires') == value:
                already.append(f'{code}.{field}')
                continue
            fact['expires'] = value
            fact['expiry_basis'] = 'statutory_report_deadline'
            touched.append({'code': code, 'field': field, 'asof': fact.get('asof'),
                            'report_period': fact.get('report_period') or report_period(fact['asof']).isoformat(),
                            'expires': value})
    if write and touched:
        atomic_json(path, facts)
    return {'touched': len(touched), 'already': len(already), 'skipped': skipped,
            'wrote': bool(write and touched), 'changed': before != digest(facts),
            'sample': touched[:12]}


if __name__ == '__main__':
    import sys
    print(json.dumps(backfill(write='--apply' in sys.argv), ensure_ascii=False, indent=2))
