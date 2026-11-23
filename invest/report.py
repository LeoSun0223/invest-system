from collections import Counter
from .io import ROOT,read_json,read_jsonl,digest
from .market import load
from .ledger import load_cards,fold
from .risk import exposure,price_plan
from .policy import load_policy
from .calendar import sessions,elapsed,after
from .scanner import scan
from .sync import expected_sets

def check(root=ROOT):
    state=read_json(root/'state.json');reg=read_json(root/'data/instruments.json');manifest=read_json(root/'data/universe.json')
    cards,issues=fold(read_jsonl(root/'ledger/trades.jsonl'));active=[c for c in cards.values() if c.get('status') in ('OPEN','PENDING_STOP') and c.get('account_id','paper')=='paper']
    errors=[];warnings=[];missing=Counter();bars_count=0
    if {c['id'] for c in active}!={x.get('card_id') for x in state['holdings']}:errors.append('state/ledger holding card IDs disagree')
    if len(manifest['active_codes'])!=len(set(manifest['active_codes'])):errors.append('duplicate active code')
    if sorted(c for batch in manifest['batches'] for c in batch)!=manifest['active_codes']:errors.append('batch manifest mismatch')
    observed_items=[x for k in ('holdings','core','theme','inbox','income') for x in state.get(k,[])]+state.get('real_account',{}).get('positions',[])
    expected={x['code'] for x in read_json(root/'backtest/hs300_list.json')['stocks']}|{x['code'] for x in observed_items if x['code'].startswith(('sh5','sz159'))}
    if expected!=set(manifest['active_codes']):errors.append('state/HS300 universe union changed; regenerate manifest explicitly')
    for code in manifest['active_codes']:
        bars=load(root/'backtest/daily'/f'{code}.json');bars_count+=len(bars)
        if not bars or bars[-1]['date']!=state['updated'][:10]:errors.append('stale '+code)
        for b in bars[-20:]:
            for k in ('volume','amount','exchange'):
                if b.get(k) is None:missing[k]+=1
    for c in active:
        from .policy import for_card
        for_card(c,root)
    p=load_policy(root=root)
    for name in ('signals','scores','outcomes','adjudications','pools'):read_jsonl(root/'ledger'/f'{name}.jsonl')
    signals=read_jsonl(root/'ledger/signals.jsonl')
    by_version=Counter(str(r.get('rule_version') or 'unknown') for r in signals)
    legacy=[r for r in signals if not r.get('cohort')]
    if legacy:warnings.append(f'signal ledger mixes {len(legacy)} pre-1.9.1 rows without cohort; compare A counts only inside one rule_version')
    meta=state['meta'];cost=round(sum(x['shares']*x['cost'] for x in state['holdings']),2)
    held=round(sum(x['market_value'] for x in state['holdings']),2)
    stale=[k for k,ok in (('cost_total',abs(meta.get('cost_total',0)-cost)<=0.02),
                          ('unrealized_pnl',abs(meta.get('unrealized_pnl',0)-(held-cost))<=0.02),
                          ('meta.updated',str(meta.get('updated',''))[:10]==state['updated'][:10]),
                          ('snapshot_source',state['updated'][:10] in str(meta.get('snapshot_source','')))) if not ok]
    if stale:warnings.append('derived meta stale ('+', '.join(stale)+'); run python3 -m invest repair-meta')
    real_positions=(state.get('real_account') or {}).get('positions') or []
    if real_positions:
        stale_marks=[]
        for x in real_positions:
            rb=load(root/'backtest/daily'/f"{x['code']}.json")
            if not rb or rb[-1]['date']!=state['updated'][:10] or rb[-1]['close']!=x.get('price'):
                stale_marks.append(x['code'])
        if stale_marks:warnings.append(f'real_account marks not at {state["updated"][:10]} close ({len(stale_marks)}): '+','.join(stale_marks[:6])+'; run python3 -m invest repair-meta')
    nav=state['meta']['cash']+sum(x['market_value'] for x in state['holdings'])
    if abs(nav-state['meta']['total_capital'])>.015:errors.append('NAV arithmetic mismatch')
    risk=exposure(state['holdings'],nav)
    if missing:warnings.append('missing fields block qualification; see data coverage')
    if not (root/'data/facts.json').exists() or not read_json(root/'data/facts.json'):warnings.append('sourced hard-risk facts not yet available')
    from .risk import eligibility
    fact_path=root/'data/facts.json';facts=read_json(fact_path) if fact_path.exists() else {}
    gates=Counter()
    for x in [i for k in ('core','theme','inbox') for i in state[k]]:
        from .market import liquidity
        gate=eligibility(facts.get(x['code'],{}),state['updated'][:10],sessions(root),p,liquidity(load(root/'backtest/daily'/f'{x["code"]}.json')),reg[x['code']]['type']=='etf')
        gates[gate['state']]+=1
    if gates['UNKNOWN']:warnings.append(f'{gates["UNKNOWN"]} pool names lack complete current qualification')
    if (root/'maintenance.json').exists():warnings.append('maintenance: business writes disabled')
    return {'ok':not errors,'ready_for_business_writes':not errors and not gates['UNKNOWN'] and not missing and not (root/'maintenance.json').exists(),
            'errors':errors,'warnings':warnings,'active_symbols':len(manifest['active_codes']),
            'active_bars':bars_count,'open_cards':len(active),'legacy_fold_issues':issues,'missing_recent_fields':dict(missing),
            'signal_rows_by_version':dict(sorted(by_version.items())),
            'qualification_states':dict(gates),'risk':risk,'policy_version':p['rule_version'],'state_hash':digest(state)}

def levels(day=None,root=ROOT):
    state=read_json(root/'state.json');day=day or state['updated'][:10]
    if day!=state['updated'][:10]:raise ValueError('price table needs state and snapshot at same date; historical state unavailable')
    # Explicit snapshot must exist; report never silently falls forward.
    path=root/'backtest/snap'/day/'signals-v2.json'
    if not path.exists():path=root/'backtest/snap'/day/'signals.json'
    if not path.exists():raise ValueError('requested snapshot missing: '+day)
    snap=read_json(path)
    if snap['date']!=day or any(r['date']!=day for r in snap['rows']):raise ValueError('snapshot date mismatch')
    if snap.get('data_hash') and scan(day,root)['data_hash']!=snap['data_hash']:raise ValueError('snapshot inputs revised; regenerate current scan')
    rows={r['code']:r for r in snap['rows']};cards=load_cards(root/'ledger/trades.jsonl',day);p=load_policy(root=root)
    lines=[f'价位表｜{day}｜纸面账户净值 {state["meta"]["total_capital"]:,.2f}｜现金 {state["meta"]["cash"]:,.2f}',
           '参考位不代表已可买；资格须PASS、观察满2交易日、当日A信号及组合风控同时通过。']
    for x in state['core']:
        r=rows.get(x['code']);plan=price_plan(r['close'],r['ma20'],r['ma60'],p=p) if r else None
        if not plan:lines.append(f'{x["code"]} 数据不足');continue
        gap=(r['close']/plan['buy']-1)*100
        direction='高于' if gap>=0 else '低于'
        lines.append(f'{x["code"]} {x["name"]} 现价{r["close"]:.3f}，{direction}MA20 {abs(gap):.2f}%；参考{plan["buy"]:.3f}；A={"A" in r["signals"]}；资格={x.get("eligibility_state","UNKNOWN")}')
    lines.append(f'主题池 {len(state["theme"])} / 收件箱 {len(state["inbox"])}；明细本地state.json。')
    for c in cards.values():
        if c.get('status') not in ('OPEN','PENDING_STOP'):continue
        tag='｜收息仓' if (c.get('strategy')=='income' or c.get('bucket')=='income') else ''
        lines.append(f'{c["id"]} {c["code"]} 持有{c.get("shares")}股；止损{c["stop_loss"]:.3f}；两档{c.get("first_trim")}/{c.get("second_trim")}；旧卡保留原锚点{tag}')
    risk=exposure(state['holdings'],state['meta']['total_capital'])
    lines.append(f'组合计划止损损失 {risk["planned_stop_loss_pct"]:.3f}%（跳空/跌停可能扩大实际损失）；真实7只ETF独立，12-04复核约定保留。')
    lines.append('小仓位减仓按最接近合法手数且至少一手，余量不足一手一次卖出；100股的第一档会全部卖出。')
    guard=state['meta'].get('income_concentration')
    if guard:
        labels={'NOT_STARTED':'尚未成交，豁免计时未启动','ACTIVE':'临时豁免期内',
                'EXPIRED':'临时豁免期已结束','NOT_EFFECTIVE':'新规则尚未生效',
                'BEFORE_POLICY':'原建仓不适用新豁免','UNKNOWN':'起点、行业或日历待核验',
                'DISABLED':'按同业50%上限检查'}
        lines.append('收息行业检查：'+labels.get(guard['state'],guard['state']))
        if guard.get('expires_on'):lines.append(f'  首次成交 {guard["build_start"]}；恢复50%上限日期 {guard["expires_on"]}。')
        if guard.get('requires_rebalance'):
            names='、'.join(f'{k} {w*100:.1f}%' for k,w in guard['breaches'].items())
            lines.append(f'  收息同业超限待调仓：{names}；禁止继续增加超额行业。')
    return '\n'.join(lines)
