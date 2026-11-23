"""Code-set reconciliation. Never mark cloud success from local counts.

2026-11-23 用户拍板：收息池只放「待买」候选；成交后由持仓组承载，并在自选备注上打
「收息」。所以 income 组的期望集合要扣掉已持仓的成员，否则同一只票会在候选池里永远
挂着，还会被当成尚未建首批重复推荐。
"""
from .io import digest

INCOME_TAG = '收息'


def income_holdings(state):
    return [h for h in (state.get('holdings') or [])
            if h.get('strategy') == 'income' or h.get('bucket') == 'income']


def expected_sets(state):
    held = {h['code'] for h in (state.get('holdings') or [])}
    groups = {k: {x['code'] for x in state.get(k, [])} for k in ('core', 'theme', 'inbox', 'holdings')}
    groups['income'] = {x['code'] for x in state.get('income', []) if x['code'] not in held}
    groups['real_holdings'] = {x['code'] for x in state.get('real_account', {}).get('positions', [])}
    return {k: sorted(v) for k, v in groups.items()}


def watchlist_notes(state):
    """Cloud watchlist notes that cannot be derived from code sets alone."""
    return {h['code']: (h.get('note') or INCOME_TAG) for h in income_holdings(state)}


def diff(expected, remote):
    return {g: {'add': sorted(set(v) - set(remote.get(g, []))), 'remove': sorted(set(remote.get(g, [])) - set(v))}
            for g, v in expected.items()}


def outbox(state, remote=None):
    expected = expected_sets(state)
    return {'status': 'awaiting_remote_snapshot' if remote is None else 'awaiting_apply_and_readback',
            'expected': expected, 'expected_hash': digest(expected),
            'notes': watchlist_notes(state),
            'diff': None if remote is None else diff(expected, remote)}


def acknowledge(box, remote):
    if any(x['add'] or x['remove'] for x in diff(box['expected'], remote).values()):
        raise ValueError('remote code-set mismatch')
    return {**box, 'status': 'verified',
            'remote_hash': digest({g: sorted(set(remote.get(g, []))) for g in box['expected']})}
