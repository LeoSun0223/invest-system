"""Code-set reconciliation. Never mark cloud success from local counts."""
from .io import digest

def expected_sets(state):
    groups={k:{x['code'] for x in state.get(k,[])} for k in ('core','theme','inbox','income','holdings')}
    groups['real_holdings']={x['code'] for x in state.get('real_account',{}).get('positions',[])}
    return {k:sorted(v) for k,v in groups.items()}

def diff(expected, remote):
    return {g:{'add':sorted(set(v)-set(remote.get(g,[]))),'remove':sorted(set(remote.get(g,[]))-set(v))}
            for g,v in expected.items()}

def outbox(state, remote=None):
    expected=expected_sets(state)
    return {'status':'awaiting_remote_snapshot' if remote is None else 'awaiting_apply_and_readback',
            'expected':expected,'expected_hash':digest(expected),'diff':None if remote is None else diff(expected,remote)}

def acknowledge(box, remote):
    if any(x['add'] or x['remove'] for x in diff(box['expected'],remote).values()):raise ValueError('remote code-set mismatch')
    return {**box,'status':'verified','remote_hash':digest({g:sorted(set(remote.get(g,[]))) for g in box['expected']})}
