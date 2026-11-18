"""Invariant probes for errors that already happened once.

Every check here encodes a defect that actually shipped and was found by the user
rather than by the system. They are cheap, read-only, and must fail loudly: a check
that silently passes when its guard is removed is worse than no check at all.
"""
from pathlib import Path

from .io import ROOT, read_json, digest
from .pools import income_check

# 2026-11-19: two version fields sat at stale values while rule_version had moved on.
DEPRECATED_STATE_KEYS = ('policy_version', 'policy_effective_from')

# Clauses that must survive any prompt edit. Losing one re-opens a closed defect.
REQUIRED_PROMPT_CLAUSES = {
    'automations/daily.md': [
        # 2026-11-18 fetch agents were assigned 40 codes while batches are 80.
        '第N批只由第2N-1、2N个代理承担',
        # 2026-11-16..18 income pool was wrongly gated by F19.
        '收息池资格不套F19',
        # Daily runs must self-check before writing the report.
        'python3 -m invest selfcheck',
        # 2026-11-19: yield counters need one ledger row per session.
        'python3 -m invest income-refresh',
    ],
}

INCOME_KEYS = ('years_dividend', 'dividend_totals', 'yield_ttm', 'three_year_yield_median',
               'not_st', 'liquidity_pass', 'is_hs300', 'industry')


def _ok(name, detail=''):
    return {'check': name, 'state': 'PASS', 'detail': detail}


def _fail(name, detail):
    return {'check': name, 'state': 'FAIL', 'detail': detail}


def check_state_schema(root=ROOT):
    state = read_json(root / 'state.json')
    bad = [k for k in DEPRECATED_STATE_KEYS if k in state]
    if bad:
        return _fail('state_schema', 'deprecated top-level keys present: ' + ','.join(bad))
    if not state.get('rule_version'):
        return _fail('state_schema', 'state.rule_version missing; policy status cannot be judged')
    return _ok('state_schema', 'rule_version=' + str(state['rule_version']))


def check_prompt_hashes(root=ROOT):
    path = root / 'automations' / 'deployment.json'
    if not path.exists():
        return _fail('prompt_hashes', 'automations/deployment.json missing')
    dep = read_json(path)
    problems = []
    for task in dep.get('tasks') or []:
        local = task.get('local_prompt')
        recorded = task.get('local_sha256')
        if not local or not recorded:
            problems.append(f'{task.get("id")}: missing local_prompt/local_sha256')
            continue
        p = root / local
        if not p.exists():
            problems.append(f'{local}: file missing')
            continue
        actual = digest(p.read_bytes())
        if actual != recorded:
            problems.append(f'{local}: hash {actual[:12]} != recorded {str(recorded)[:12]} '
                            '(prompt edited without updating deployment.json)')
    if problems:
        return _fail('prompt_hashes', '; '.join(problems))
    return _ok('prompt_hashes', f'{len(dep.get("tasks") or [])} task(s) match')


def check_prompt_clauses(root=ROOT):
    problems = []
    for rel, clauses in REQUIRED_PROMPT_CLAUSES.items():
        p = root / rel
        if not p.exists():
            problems.append(rel + ': file missing')
            continue
        text = p.read_text(encoding='utf-8')
        for clause in clauses:
            if clause not in text:
                problems.append(f'{rel}: missing clause "{clause}"')
    if problems:
        return _fail('prompt_clauses', '; '.join(problems))
    return _ok('prompt_clauses', 'all guard clauses present')


def check_income_gate_ignores_f19():
    """The income pool never uses F19. Feed a failing F19 and expect a buy action anyway."""
    import inspect
    if 'f19' in inspect.getsource(income_check).lower():
        return _fail('income_gate_isolated', 'income_check source references f19')
    day, calendar = '2026-11-18', ['2026-11-18']
    facts = {'years_dividend': 6, 'dividend_totals': [1.0, 1.0, 1.0], 'yield_ttm': 4.0,
             'three_year_yield_median': 3.5, 'not_st': True, 'liquidity_pass': True,
             'is_hs300': True, 'industry': '银行',
             'f19': {'value': 0}, 'npg': -88.9, 'roe_ttm': 2.3}
    out = income_check(facts, [{'date': day, 'yield_ttm': 4.0}], day, calendar)
    if out.get('action') != 'FIRST_5_PERCENT':
        return _fail('income_gate_isolated',
                     f'expected FIRST_5_PERCENT, got {out.get("action")}')
    return _ok('income_gate_isolated', 'complete income facts pass with F19=0 present')


def run(root=ROOT):
    checks = [check_state_schema(root), check_prompt_hashes(root),
              check_prompt_clauses(root), check_income_gate_ignores_f19()]
    failed = [c for c in checks if c['state'] != 'PASS']
    return {'ok': not failed, 'failed': len(failed), 'checks': checks}
