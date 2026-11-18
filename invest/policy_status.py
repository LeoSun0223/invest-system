"""只读报告：state 与未平仓卡绑定的政策版本 vs 当前生效政策。

`state.rule_version` 是 `runner.make_plan` 写入的**历史标记**（runner.py:279
`updated['rule_version']=p['rule_version']`），只有跑过 plan 才会变。所以在一个
新政策的 `effective_from` 之后、下一次 plan 之前，它必然落后于
`policies/index.json:active` —— 这是正常的过渡态，不是数据损坏。

加这个命令是为了让这个差距可以被自动报出来，而不是靠人眼看两个数字不同就误判。
"""
from .io import ROOT, read_json
from .ledger import load_cards

EXPLAIN = {
    'in_sync': 'state 与当前生效政策一致，无需处理。',
    'historical': 'state 早于当前政策生效日，属历史快照，保持原样。',
    'pending_upgrade': ('当前政策已生效但还没跑过 plan，state 仍绑旧版本。'
                        '跑一次 plan 即自动升级；在此之前账本继续按旧版标记，'
                        '符合「规则改动不追溯历史买卖决策」。'),
    'state_ahead': 'state 版本高于 policies/index.json 的 active，环境异常，需人工核对。',
    'unknown': '状态无法判定，需人工核对。',
}


def _v(text):
    """宽松版本比较：只取数字段，忽略 -frozen 之类后缀。"""
    base = str(text or '').split('-')[0]
    out = []
    for part in base.split('.'):
        num = ''.join(ch for ch in part if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out)


def status(root=ROOT):
    index = read_json(root / 'policies/index.json')
    active = str(index['active'])
    active_policy = read_json(root / 'policies' / f'v{active}.json')
    effective_from = str(active_policy.get('effective_from') or '')[:10]

    st = read_json(root / 'state.json')
    state_rule_version = str(st.get('rule_version') or '')
    state_policy_version = str(st.get('policy_version') or '')
    state_updated = str(st.get('updated') or '')[:10]

    if state_rule_version == active:
        verdict = 'in_sync'
    elif _v(state_rule_version) > _v(active):
        verdict = 'state_ahead'
    elif state_updated and effective_from and state_updated < effective_from:
        verdict = 'historical'
    elif state_rule_version:
        verdict = 'pending_upgrade'
    else:
        verdict = 'unknown'

    open_cards = []
    path = root / 'ledger' / 'trades.jsonl'
    if path.exists():
        for cid, card in load_cards(path).items():
            if card.get('status') not in ('OPEN', 'PENDING_STOP'):
                continue
            open_cards.append({
                'card_id': cid,
                'code': card.get('code'),
                'status': card.get('status'),
                'rule_version': card.get('rule_version'),
                'policy_version': card.get('policy_version') or '(未绑定)',
                'fill_date': card.get('fill_date'),
            })
    open_cards.sort(key=lambda c: (str(c.get('fill_date') or ''), str(c.get('code'))))

    older = [c['card_id'] for c in open_cards if c['policy_version'] != active]

    return {
        'ok': verdict in ('in_sync', 'historical', 'pending_upgrade'),
        'policies_active': active,
        'policies_active_effective_from': effective_from,
        'state_rule_version': state_rule_version,
        'state_policy_version': state_policy_version,
        'state_updated': state_updated,
        'sync_state': verdict,
        'explanation': EXPLAIN[verdict],
        'open_card_count': len(open_cards),
        'open_cards': open_cards,
        'cards_on_older_policy': older,
        'cards_note': ('已持有卡按其建仓时的政策快照结算，不随 active 变更，'
                       '因此 cards_on_older_policy 非空是设计如此，不是缺陷。'),
    }
