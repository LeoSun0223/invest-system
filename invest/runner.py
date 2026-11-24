"""Reviewable daily plans. Actual broker actions are never performed here."""
from copy import deepcopy
from . import CALCULATOR_VERSION
from .io import ROOT,read_json,read_jsonl,atomic_json,digest,transact
from .calendar import sessions,elapsed,after,blackout
from .policy import load_policy,for_card
from .market import load
from .ledger import load_cards
from .scanner import scan
from .signals import judge
from .pools import classify,income_check
from .risk import eligibility,exposure,size_order,instrument,price_plan,lifecycle_guard
from .engine import Position
from .sync import outbox

MIN_HOLDINGS=6  # 系统规则 §6「同时持仓 6–10 只」；§3.3.1 建仓期豁免（现金>50% 且每日≤2 只推进）

def stop_history(root):
    """Closed exits in date order: trailing consecutive-stop streak and whether a stop ever filled."""
    rows=[r for r in read_jsonl(root/'ledger/trades.jsonl')
          if r.get('status')=='CLOSED' and (r.get('action') in ('SELL','PARTIAL_SELL','STOP_FILLED') or r.get('exit_reason'))]
    rows.sort(key=lambda r:(str(r.get('exit_date') or r.get('date') or ''),str(r.get('event_id') or '')))
    streak=0;last=None;ever=False
    for r in rows:
        if r.get('exit_reason')=='STOP':
            streak+=1;ever=True;last=str(r.get('exit_date') or r.get('date') or '')[:10]
        else:streak=0
    return streak,last,ever

def derived_meta(state, day, calendar, p, holdings, nav, cash, exposure_now, root=ROOT):
    """Account metadata is derived, never hand-maintained. Stale copies are a bug, not a note."""
    cost=round(sum(h['shares']*h['cost'] for h in holdings),2)
    market=round(sum(h['market_value'] for h in holdings),2)
    pnl=round(market-cost,2)
    cash_ratio=cash/nav if nav else 0.0
    streak,last_stop,ever_stop=stop_history(root)
    flags=dict(state['meta'].get('risk_flags') or {})
    flags['consecutive_stops']=streak
    flags['trading_paused_until']=after(last_stop,p['pause_sessions'],calendar) if streak>=p['consecutive_stop_pause'] and last_stop else None
    flags['stop_loss_never_executed']=not ever_stop
    flags['single_over_limit']=sorted(c for c,w in exposure_now['single'].items() if w>p['position_cap'])
    over={t:round(w,4) for t,w in sorted(exposure_now['themes'].items()) if w>p['theme_cap']}
    flags['theme_over_limit']=over or None
    below=len(holdings)<MIN_HOLDINGS
    flags['position_below_min']=below
    sessions=elapsed(state['meta'].get('paper_start'),day,calendar) or 0
    if not below:
        note=f'持仓 {len(holdings)} 只，达到 §6 下限 {MIN_HOLDINGS} 只'
    elif cash_ratio>0.5:
        note=f'持仓 {len(holdings)} 只 < §6 下限 {MIN_HOLDINGS} 只；建仓第 {sessions} 个交易日，现金 {cash_ratio:.1%}>50%，建仓期豁免（每日≤2 只推进，超 10 个交易日未补足才报）'
    else:
        note=f'持仓 {len(holdings)} 只 < §6 下限 {MIN_HOLDINGS} 只；现金 {cash_ratio:.1%}≤50%，建仓第 {sessions} 个交易日'+(f'，已超 10 个交易日仍未补足 → 违规' if (sessions or 0)>10 else '，未超 10 个交易日')
    flags['position_below_min_note']=note
    return {'updated':day,'cost_total':cost,'unrealized_pnl':pnl,
            'unrealized_pnl_pct':(pnl/cost if cost else 0.0),
            'snapshot_source':f'data_kline {day} 收盘',
            'capital_note':f'模拟盘净值 {nav} = 现金 {cash} + 持仓市值 {market}',
            'cash_floor_note':f'2026-11-10 基准改为 10 万纯现金；当前现金 {cash_ratio:.2%}，红线 {p["cash_floor"]:.0%}',
            'risk_flags':flags}

def make_plan(day, root=ROOT):
    state=read_json(root/'state.json');p=load_policy(root=root);calendar=sessions(root)
    if day<str(state['updated'])[:10]:raise ValueError('cannot mutate present state from historical replay')
    if day not in calendar:raise ValueError('closed or unverified date')
    reg=read_json(root/'data/instruments.json');facts_path=root/'data/facts.json'
    facts=read_json(facts_path) if facts_path.exists() else {}
    snap=scan(day,root);rows={r['code']:r for r in snap['rows']}
    cards=load_cards(root/'ledger/trades.jsonl',day)
    active_ids={c['id'] for c in cards.values() if c.get('status') in ('OPEN','PENDING_STOP') and c.get('account_id','paper')=='paper'}
    if active_ids!={h.get('card_id') for h in state['holdings']}:raise ValueError('state/ledger holding IDs diverged; reconcile before running')
    updated=deepcopy(state);events={'ledger/trades.jsonl':[],'ledger/signals.jsonl':[],'ledger/pools.jsonl':[]}
    diagnostics=[];holdings=[];cash=state['meta']['cash'];cash_open=cash
    open_positions=deepcopy(state['holdings'])
    for h in open_positions:
        today=load(root/'backtest/daily'/f'{h["code"]}.json',day)[-1]
        h['price']=today['open'];h['market_value']=h['shares']*today['open']
        h['theme']=reg[h['code']]['theme']
    prices={}
    # Apply only newly observed deterministic paper executions; never recast original fills.
    for c in cards.values():
        if c.get('account_id','paper')!='paper' or c.get('status') not in ('OPEN','PENDING_STOP'):continue
        bars=load(root/'backtest/daily'/f'{c["code"]}.json',day);prices[c['code']]=bars[-1]['close']
        pos=Position(c,for_card(c,root),instrument(c['code'],reg))
        hist=[b for b in bars if b['date']<=c['fill_date']];bm={b['date']:b for b in bars}
        from .risk import logic_exit
        logic=logic_exit(facts.get(c['code'],{}),day)
        if logic:bm[day]={**bm[day],'logic_exit':logic}
        # A logic break is a closing decision: it must fill at the *next* open. The queue
        # lives only inside this replay, so the decision taken at the last session's close
        # is reconstructed here; otherwise it is re-queued every day and never fills.
        prev_session=next((d for d in reversed(calendar) if d<day),None)
        if prev_session and prev_session==str(state['updated'])[:10] and prev_session in bm:
            prev_logic=logic_exit(facts.get(c['code'],{}),prev_session)
            if prev_logic:bm[prev_session]={**bm[prev_session],'logic_exit':prev_logic}
        for d in calendar:
            if not c['fill_date']<d<=day:continue
            if d in bm:hist.append(bm[d])
            pos.step(d,bm.get(d),hist)
        # No automatic historical backfill into money. Recovery requires a separate reviewed plan.
        unrecorded=[e for e in pos.events if e['date']>str(state['updated'])[:10] and not e.get('actual')]
        stale=[e for e in pos.events if e['date']<=str(state['updated'])[:10] and not e.get('actual')]
        if any(e.get('actual') and e['date']>str(state['updated'])[:10] for e in pos.events):
            diagnostics.append({'card_id':c['id'],'issue':'actual_ledger_event_not_in_state_requires_reconciliation'})
        if stale:diagnostics.append({'card_id':c['id'],'issue':'historical_execution_requires_reconciliation','events':stale})
        for e in unrecorded:
            eid='execution-'+digest([c['id'],e])[:20]
            ev={'event_id':eid,'id':c['id'],'card_id':c['id'],'code':c['code'],'date':e['date'],'ts':e['date']+'T15:35:00+08:00',
                'action':'SELL','status':'CLOSED' if pos.remaining==0 and e==unrecorded[-1] else 'OPEN',
                'sold_shares':e['shares'],'raw_exit_price':e['raw_price'],'net_exit_price':e['net_price'],'exit_date':e['date'],
                'exit_reason':e['reason'],'phase':e['phase'],'account_id':'paper','rule_version':c.get('rule_version'),
                'trigger_date':e.get('trigger_date',e['date']),'delay_sessions':e.get('delay_sessions',0),
                'calculator_version':CALCULATOR_VERSION,'schema_version':2}
            events['ledger/trades.jsonl'].append(ev);cash=round(cash+e['shares']*e['net_price'],2)
            if e['phase']=='OPEN':
                cash_open=round(cash_open+e['shares']*e['net_price'],2)
                for h in open_positions:
                    if h.get('card_id')==c['id']:
                        h['shares']-=e['shares'];h['market_value']=h['shares']*h['price']
        if pos.remaining:
            if pos.pending and pos.pending[0]=='STOP' and not any(r.get('action')=='PENDING_STOP' and r.get('trigger_date')==pos.pending_since for r in c.get('_events',[])):
                events['ledger/trades.jsonl'].append({'event_id':'pending-stop-'+digest([c['id'],pos.pending_since])[:20],
                    'id':c['id'],'card_id':c['id'],'code':c['code'],'date':day,'trigger_date':pos.pending_since,'status':'PENDING_STOP','action':'PENDING_STOP',
                    'stop_loss':pos.stop,'account_id':'paper','rule_version':c.get('rule_version'),'calculator_version':CALCULATOR_VERSION,'schema_version':2})
            original=next((h for h in state['holdings'] if h.get('card_id')==c['id']),{})
            h={**original,'code':c['code'],'name':c.get('name'),'card_id':c['id'],'shares':pos.remaining,'cost':c['fill_price'],
               'price':prices[c['code']],'market_value':round(pos.remaining*prices[c['code']],2),'stop_loss':pos.stop,
               'theme':reg[c['code']]['theme'],'holding_days':elapsed(c['fill_date'],day,calendar),'status':'PENDING_STOP' if pos.pending and pos.pending[0]=='STOP' else 'OPEN'}
            if c.get('strategy')=='income' or c.get('bucket')=='income':
                # 成交即离开候选池，改由持仓组承载，并在自选备注上打「收息」。
                h.update(strategy='income',note='收息',first_fill_date=c.get('first_fill_date') or c['fill_date'])
            holdings.append(h)
    open_positions=[h for h in open_positions if h['shares']>0]
    # Pending cards use only opening cash. Today's intraday/closing proceeds cannot fund them.
    pending=[c for c in cards.values() if c.get('status') in ('READY','PENDING_FILL') and c.get('account_id','paper')=='paper']
    for c in sorted(pending,key=lambda x:(x.get('fill_due',''),x['id'])):
        due=c.get('fill_due') or after(c['signal_date'],1,calendar)
        if due>day:continue
        if due<day:
            diagnostics.append({'card_id':c['id'],'issue':'missed_fill_day_requires_reconciliation'});continue
        code=c['code'];spec=instrument(code,reg);bar=load(root/'backtest/daily'/f'{code}.json',day)[-1]
        previous=next(d for d in reversed(calendar) if d<day)
        priorbars=load(root/'backtest/daily'/f'{code}.json',previous)
        from .market import liquidity
        from .engine import tradable
        reason=[]
        # 收息卡不看 F19/评分卡/均线：闸门是 income_check 本身（v1.9.4）。
        if c.get('strategy')=='income' or c.get('bucket')=='income':
            src=facts.get(code,{}).get('income') or {}
            yh=[r for r in read_jsonl(root/'ledger/income.jsonl') if str(r.get('date'))<=previous]
            res=income_check(src.get('facts') or {},yh,previous,calendar,c.get('first_fill_date')) if src.get('facts') else {'state':'UNKNOWN'}
            if res.get('state')!='PASS':reason.append('FILL_INCOME_'+str(res.get('state')))
        else:
            gate=eligibility(facts.get(code,{}),previous,calendar,p,liquidity(priorbars),spec['type']=='etf')
            if gate['state']!='PASS':reason.append('FILL_ELIGIBILITY_'+gate['state'])
        if bar['open']>c.get('gap_void_line',c.get('signal_close',priorbars[-1]['close'])*1.03):reason.append('GAP_VOID')
        if not tradable(bar,'buy',priorbars[-1]['close'],spec):reason.append('BUY_NOT_TRADABLE')
        window=blackout(day,calendar,p,facts.get(code,{}).get('next_disclosure'),spec['type']=='etf')
        if window:reason.append(window)
        open_nav=cash_open+sum(h['market_value'] for h in open_positions)
        fill_price=bar['open']*(1+p['cost_buy'])
        size=size_order({'code':code,'theme':reg[code]['theme'],'price':fill_price,'stop_loss':c['stop_loss'],'buffer_factor':c.get('buffer_factor',1)},open_positions,cash_open,open_nav,p,spec,daily_count=sum(1 for r in events['ledger/trades.jsonl'] if r.get('action')=='OPENED'))
        reason+=size['reasons']
        ev={'event_id':'fill-'+digest([c['id'],day])[:20],'id':c['id'],'card_id':c['id'],'code':code,'date':day,'ts':day+'T15:35:00+08:00',
            'account_id':'paper','rule_version':c.get('rule_version'),'policy_version':c.get('policy_version','1.8.1-frozen'),
            'schema_version':2,'calculator_version':CALCULATOR_VERSION}
        if reason:
            ev.update(status='VOID',action='CARD_VOID',reasons=reason)
        else:
            # Reservation is an upper bound; a cheaper open may not increase the approved amount.
            from .risk import buy_quantity
            q=buy_quantity(min(size['amount'],c.get('amount',size['amount'])),fill_price,spec)
            if not q:
                ev.update(status='VOID',action='CARD_VOID',reasons=['RESERVATION_BELOW_LEGAL_LOT'])
                events['ledger/trades.jsonl'].append(ev);continue
            amount=round(q*fill_price,2);cash_open=round(cash_open-amount,2);cash=round(cash-amount,2)
            ev.update(status='OPEN',action='OPENED',fill_date=day,fill_price=fill_price,raw_fill_price=bar['open'],shares=q,amount=amount,
                      first_trim=fill_price*1.2,second_trim=fill_price*1.4,review_due=after(day,20,calendar),stop_loss=c['stop_loss'])
            h={'code':code,'name':c.get('name'),'card_id':c['id'],'shares':q,'cost':fill_price,'price':bar['close'],
               'market_value':round(q*bar['close'],2),'theme':reg[code]['theme'],'stop_loss':c['stop_loss'],'holding_days':0,'status':'OPEN','entry_date':day}
            if c.get('strategy')=='income' or c.get('bucket')=='income':
                h.update(strategy='income',note='收息',first_fill_date=c.get('first_fill_date') or day)
            holdings.append(h);open_positions.append({**h,'price':bar['open'],'market_value':q*bar['open']})
        events['ledger/trades.jsonl'].append(ev)
    updated['holdings']=holdings
    nav=round(cash+sum(h['market_value'] for h in holdings),2)
    reservations=[{**c,'theme':reg[c['code']]['theme']} for c in pending if (c.get('fill_due') or after(c['signal_date'],1,calendar))>day]
    new_count=len(reservations);pool_items=[(k,x) for k in ('core','theme','inbox') for x in state.get(k,[])]
    for k in ('core','theme','inbox'):updated[k]=[]
    known={x['code'] for _,x in pool_items}|{h['code'] for h in holdings}
    # New A faces enter inbox first; do not bypass two complete sessions.
    for code,row in rows.items():
        if code not in known and 'A' in row['official_signals']:
            pool_items.append(('inbox',{'code':code,'name':reg[code]['name'],'first_seen':day,'inbox_first_seen_date':day}))
    pool_items.sort(key=lambda pair:(abs(rows[pair[1]['code']].get('d20_pct') or 0),pair[1]['code']))
    for old_pool,item in pool_items:
        code=item['code'];row=rows[code];spec=instrument(code,reg)
        # status 是 scanner 写入的旧同义字段；池内重算时须与 price_state 同步，否则 state 会长期留着过期形态。
        item={**item,'bucket':old_pool,'theme':spec.get('theme'),'price_state':row['price_state'],'status':row['price_state']}
        gate=eligibility(facts.get(code,{}),day,calendar,p,row['liquidity'],spec['type']=='etf')
        history=[]
        for d in [d for d in calendar if d<day][-1:]:
            past=load(root/'backtest/daily'/f'{code}.json',d)
            if past and past[-1]['date']==d:history.append(judge(code,past,d))
        new=classify(item,row,day,calendar,gate,history)
        new.update(close=row['close'],ma20=row['ma20'],ma60=row['ma60'],d20=(row['d20_pct'] or 0)/100,eligibility=gate)
        # Daily hard exclusions, stale inbox and prolonged distance are explicit exits.
        streak=0;bars=load(root/'backtest/daily'/f'{code}.json',day)
        expected=list(reversed([d for d in calendar if d<=day][-20:]))
        for offset,j in enumerate(range(len(bars)-1,max(-1,len(bars)-21),-1)):
            if offset>=len(expected) or bars[j]['date']!=expected[offset]:break
            rj=judge(code,bars[:j+1])
            if rj['price_state']!='远离MA20':break
            streak+=1
        new['far_days']=streak
        if streak>=20 or new['phase_days'] is not None and new['phase_days']>=30 and new['bucket']=='inbox':
            new['bucket']='rejected';new['exit_reason']='FAR_20D' if streak>=20 else 'INBOX_30D'
        if code in {h['code'] for h in holdings}:continue
        if new['bucket']=='rejected':updated.setdefault('rejected',[]).append(new)
        else:updated[new['bucket']].append(new)
        pool_event={'event_id':'pool-'+digest([day,code,p['rule_version']])[:20],'date':day,'code':code,'from':old_pool,'to':new['bucket'],
                    'price_state':row['price_state'],'eligibility_state':gate['state'],'rule_version':p['rule_version'],'account_id':'paper','schema_version':2}
        events['ledger/pools.jsonl'].append(pool_event)
        if 'A' not in row['official_signals']:continue
        reasons=[]
        if not new['can_create_card']:reasons.append('WAIT_POOL_OR_ELIGIBILITY')
        if day<p['effective_from']:reasons.append('POLICY_NOT_EFFECTIVE')
        window=blackout(day,calendar,p,facts.get(code,{}).get('next_disclosure'),spec['type']=='etf')
        if window:reasons.append(window)
        cooldown=lifecycle_guard(code,day,cards,calendar,p)
        if cooldown:reasons.append(cooldown)
        levels=price_plan(row['close'],row['ma20'],row['ma60'],row['close'],p)
        if levels is None:reasons.append('INVALID_PRICE_PLAN')
        size={'shares':0,'amount':0,'reasons':[]}
        if not reasons:
            candidate={'code':code,'theme':spec['theme'],'price':row['close']*(1+p['cost_buy']),'stop_loss':levels['stop'],'buffer_factor':levels['coef']}
            size=size_order(candidate,holdings,cash,nav,p,spec,reservations,new_count);reasons+=size['reasons']
        signal={'event_id':'signal-'+digest([day,code,p['rule_version']])[:20],'date':day,'signal':'A','signal_type':'A','code':code,
                'signal_close':row['close'],'stop_loss':None if levels is None else levels['stop'],'account_id':'paper','cohort':'formal_A',
                'decision':'REJECTED' if reasons else 'READY','reasons':reasons,'rule_version':p['rule_version'],'schema_version':2}
        events['ledger/signals.jsonl'].append(signal)
        if reasons:continue
        cid='T'+digest([day,code,p['rule_version']])[:16]
        card={'id':cid,'card_id':cid,'event_id':'ready-'+cid,'date':day,'ts':day+'T15:35:00+08:00','code':code,'name':reg[code]['name'],
              'status':'READY','action':'BUY_READY','signal':'A','signal_date':day,'signal_close':row['close'],
              'stop_loss':levels['stop'],'entry_ref_price':row['close'],'amount':size['amount'],'shares_hint':size['shares'],
              'fill_due':after(day,1,calendar),'gap_void_line':row['close']*(1+p['gap_limit']),
              'theme':spec['theme'],'buffer_factor':levels['coef'],'rule_version':p['rule_version'],'policy_version':p['rule_version'],'policy_hash':digest(p),
              'account_id':'paper','calculator_version':CALCULATOR_VERSION,'schema_version':2}
        events['ledger/trades.jsonl'].append(card);reservations.append(card);new_count+=1
    # The income grace clock follows actual account history, not candidate rows.
    from .ledger import fold
    confirmed,_=fold(read_jsonl(root/'ledger/trades.jsonl')+events['ledger/trades.jsonl'],day)
    from .risk import income_build_origin
    build_start=income_build_origin(holdings,confirmed.values(),state['meta'].get('income_build_start_date'))
    if build_start and build_start<=day and build_start in calendar:
        updated['meta']['income_build_start_date']=build_start
    from .risk import income_concentration
    updated['meta']['income_concentration']=income_concentration(holdings,p,day,calendar,build_start)
    # Income branch stays independent and never silently buys from an unverified old yield.
    yield_history=read_jsonl(root/'ledger/income.jsonl')
    for item in updated.get('income',[]):
        code=item['code'];source=facts.get(code,{}).get('income')
        actual=[c for c in confirmed.values() if c.get('code')==code
                and (c.get('strategy')=='income' or c.get('bucket')=='income')
                and c.get('account_id','paper')=='paper'
                and c.get('status') in ('OPEN','PENDING_STOP','CLOSED') and c.get('fill_date')]
        fill_dates=sorted({c['fill_date'] for c in actual})
        code_start=income_build_origin([h for h in holdings if h['code']==code],actual)
        if code_start and code_start not in fill_dates:fill_dates=sorted(fill_dates+[code_start])
        first_fill=fill_dates[0] if fill_dates else None
        second_fill=fill_dates[1] if len(fill_dates)>1 else None
        if first_fill:item['first_fill_date']=first_fill
        if second_fill:item['second_fill_date']=second_fill
        # 已成交的成员仍留在账上（第二批/减半/退出要读历史），但不再占「待买」位。
        item['held']=code in {h['code'] for h in holdings}
        if not source or not source.get('source') or not source.get('asof') or source['asof']>day or elapsed(source['asof'],day,calendar)>p['fact_expiry_sessions']:
            item['income_eligibility']={'state':'UNKNOWN','action':'WAIT_DATA'};continue
        income_facts=source['facts'];history=[r for r in yield_history if r.get('code')==code]
        action=income_check(income_facts,history,day,calendar,first_fill,second_fill=second_fill)
        if action['action'] in ('FIRST_5_PERCENT','SECOND_5_PERCENT'):
            from .risk import income_size
            action['order_preview']=income_size(code,income_facts['industry'],rows[code]['close']*(1+p['cost_buy']),holdings,cash,nav,p,instrument(code,reg),day=day,calendar=calendar,build_start=build_start)
        # 2026-11-24 用户授权：首批不再只出预览，生成真实纸面卡（v1.9.4）。
        # 只做首批；第二批仍只出 order_preview——加仓路径要 allow_add 语义，未验证前不开口子。
        if p.get('income_order_enabled') and action['action']=='FIRST_5_PERCENT':
            preview=action.get('order_preview') or {}
            live=[c for c in cards.values() if c.get('code')==code
                  and (c.get('strategy')=='income' or c.get('bucket')=='income')
                  and c.get('status') in ('READY','PENDING_FILL','OPEN','PENDING_STOP')]
            blockers=list(preview.get('reasons') or [])
            if live:blockers.append('INCOME_CARD_ALREADY_LIVE')
            if not preview.get('shares'):blockers.append('INCOME_SIZE_ZERO')
            if new_count>=p['daily_new_limit']:blockers.append('DAILY_NEW_LIMIT')
            if blockers:
                action['card_blocked']=blockers
            else:
                cid='I'+digest([day,code,p['rule_version']])[:16]
                stop=round(rows[code]['close']*(1+p['cost_buy'])*(1-p['income_order_stop_pct']),4)
                card={'id':cid,'card_id':cid,'event_id':'ready-'+cid,'date':day,'ts':day+'T15:35:00+08:00',
                      'code':code,'name':reg[code]['name'],'status':'READY','action':'BUY_READY','signal':'INCOME',
                      'signal_date':day,'signal_close':rows[code]['close'],'stop_loss':stop,'entry_ref_price':rows[code]['close'],
                      'amount':preview['amount'],'shares_hint':preview['shares'],'fill_due':after(day,1,calendar),
                      'gap_void_line':rows[code]['close']*(1+p['income_order_gap_limit']),
                      'theme':income_facts['industry'],'buffer_factor':1.0,'strategy':'income','bucket':'income',
                      'rule_version':p['rule_version'],'policy_version':p['rule_version'],'policy_hash':digest(p),
                      'account_id':'paper','calculator_version':CALCULATOR_VERSION,'schema_version':2}
                events['ledger/trades.jsonl'].append(card);reservations.append(card);new_count+=1
                action['card_id']=cid
        item['income_eligibility']=action;item['div_below_25_days']=action.get('low_days')
    # A FAIL is an event, not a label on a card nobody reads.
    from .pools import income_exits
    held_codes={h['code'] for h in holdings}
    keep,gone=income_exits(updated.get('income',[]),facts,yield_history,day,calendar,held_codes,p)
    if gone:
        updated['income']=keep
        updated.setdefault('rejected',[]).extend(gone)
        for r in gone:
            events['ledger/pools.jsonl'].append({'event_id':'pool-'+digest([day,r['code'],'income-exit'])[:20],'date':day,'code':r['code'],
                'from':'income','to':'rejected','price_state':'n/a','eligibility_state':'FAIL',
                'rule_version':p['rule_version'],'account_id':'paper','schema_version':2})
    updated['meta'].update(cash=cash,market_value=round(nav-cash,2),total_capital=nav,position_ratio=(nav-cash)/nav)
    ex=exposure(holdings,nav,reservations)
    updated['meta'].update(derived_meta(state,day,calendar,p,holdings,nav,cash,ex,root))
    for h in holdings:h['weight']=h['market_value']/nav;h['pnl_pct']=h['price']/h['cost']-1
    updated['holding_count']=len(holdings);updated['pool_counts']={k:len(updated[k]) for k in ('core','theme','inbox','income')}
    updated['pending_delete_note']=delete_note(updated)
    updated['updated']=day;updated['rule_version']=p['rule_version']
    updated['meta']['risk']=ex
    input_paths=list((root/'backtest/daily').glob('*.json'))+list((root/'policies').glob('*.json'))+list((root/'data').glob('*.json'))+[root/'ledger/trades.jsonl',root/'ledger/income.jsonl']
    input_files={str(path.relative_to(root)):digest(path.read_bytes()) if path.exists() else None for path in input_paths}
    plan={'run_id':f'daily-{day}-{CALCULATOR_VERSION.replace(".","-")}','asof':day,'read_only_replay':day<p['effective_from'],'input_state_hash':digest(state),'policy_hash':digest(p),'input_files':input_files,
          'data_hash':digest(snap),'state':updated,'events':events,'outbox':outbox(updated),
          'diagnostics':diagnostics,'requires_reconciliation':bool(diagnostics)}
    return plan

def delete_note(state):
    """Derived prose, rewritten every plan. A hand-written count went stale for days."""
    rejected=state.get('rejected') or []
    return (f'系统判定淘汰 {len(rejected)} 只见 state.rejected；凡已在自选分组里被淘汰的标的（收息 FAIL、收件箱淘汰、'
            '核心降级淘汰）同步时移入「待删除」分组，是否从自选彻底删除仍由人工决定（清单见 data/archive/manual-removals.json）；'
            '本行由 make_plan 每次重算，禁止手写，也禁止在简报里把人工删除的标的称作「已淘汰」')


def apply_plan(plan,root=ROOT):
    if plan.get('read_only_replay'):raise ValueError('policy not effective at replay date; review only')
    if plan.get('requires_reconciliation'):raise ValueError('historical execution reconciliation required')
    if plan['asof']<read_json(root/'state.json')['updated'][:10]:raise ValueError('stale date')
    if (root/'runs'/f'{plan["run_id"]}.json').exists():return transact(root,plan)
    for rel,sha in plan.get('input_files',{}).items():
        if '..' in __import__('pathlib').Path(rel).parts or __import__('pathlib').Path(rel).is_absolute():raise ValueError('invalid input file path')
        actual=digest((root/rel).read_bytes()) if (root/rel).exists() else None
        if actual!=sha:raise ValueError('input file changed after planning: '+rel)
    return transact(root,plan)

def repair_meta(day=None, root=ROOT, dry_run=False):
    """Rewrite derived account metadata on the current state only. No events, no ledger bytes."""
    from .io import assert_writable
    state=read_json(root/'state.json');today=str(state['updated'])[:10]
    day=day or today
    if day!=today:raise ValueError('repair touches only the current state date')
    p=load_policy(root=root);calendar=sessions(root)
    if day not in calendar:raise ValueError('closed or unverified date')
    holdings=state['holdings'];cash=state['meta']['cash']
    nav=round(cash+sum(h['market_value'] for h in holdings),2)
    ex=exposure(holdings,nav)
    new=derived_meta(state,day,calendar,p,holdings,nav,cash,ex,root)
    changed={k:[state['meta'].get(k),v] for k,v in new.items() if state['meta'].get(k)!=v}
    # The real account is never traded here, but its marks must still be today's closes.
    # Stale marks silently understate the loss and the 12-04 review reads them.
    real=state.get('real_account') or {}
    positions=real.get('positions') or []
    if positions:
        cost_real=0.0;mv_real=0.0;mark=[]
        for pos in positions:
            bars=load(root/'backtest/daily'/f"{pos['code']}.json",day)
            if not bars or bars[-1]['date']!=day:raise ValueError('real position mark unavailable: '+pos['code'])
            px=bars[-1]['close']
            if pos.get('price')!=px:mark.append([pos['code'],pos.get('price'),px])
            pos['price']=px;pos['market_value']=round(pos['shares']*px,2);pos['pnl_pct']=px/pos['cost']-1
            cost_real+=pos['shares']*pos['cost'];mv_real+=pos['market_value']
        cash_real=real.get('cash_withdrawable') or 0.0;total_real=mv_real+cash_real
        for pos in positions:pos['weight']=pos['market_value']/total_real if total_real else 0.0
        real.update(cost_total=round(cost_real,2),market_value=round(mv_real,2),unrealized_pnl=round(mv_real-cost_real,2),
                    unrealized_pnl_pct=(mv_real/cost_real-1) if cost_real else 0.0,
                    snapshot_source=f'data_kline {day} 收盘',total_assets=round(total_real,2))
        state['real_account']=real
        if mark:changed['real_account.marks']=[len(mark),mark[:8]]
    note=delete_note(state);note_diff=state.get('pending_delete_note')!=note
    if (changed or note_diff) and not dry_run:
        assert_writable(root)
        state['meta'].update(new);state['meta']['risk']=ex
        if note_diff:
            changed['pending_delete_note']=[state.get('pending_delete_note'),note];state['pending_delete_note']=note
        atomic_json(root/'state.json',state)
        atomic_json(root/'runs'/f'repair-meta-{day}.json',
                    {'run_id':f'repair-meta-{day}','asof':day,'changed':sorted(changed),'before_after':changed,
                     'nav':nav,'note':'仅重算派生元数据与真实账户盯市；未追加账本事件、未改持仓数量与现金','calculator_version':CALCULATOR_VERSION})
    return {'date':day,'changed':sorted(changed),'before_after':changed,'nav':nav,'dry_run':dry_run}

def weekly_plan(day,root=ROOT):
    state=read_json(root/'state.json');updated=deepcopy(state);events=[]
    p=load_policy(root=root)
    # Capacity is policy, not code: v1.9.2 raised core 10 -> 15. Older snapshots carry no
    # pool_caps, so keep the v1.9.1 numbers as the fallback for replay of those dates.
    caps=p.get('pool_caps') or {'core':10,'theme':20,'inbox':30}
    for pool,cap in [(k,caps[k]) for k in ('core','theme','inbox')]:
        items=sorted(updated[pool],key=lambda x:(abs(x.get('d20',float('inf'))),x['code']))
        keep,remove=items[:cap],items[cap:];updated[pool]=keep
        for x in remove:
            updated.setdefault('rejected',[]).append({**x,'exit_reason':'WEEKLY_CAPACITY','exit_date':day})
            events.append({'event_id':'capacity-'+digest([day,pool,x['code']])[:20],'date':day,'code':x['code'],'from':pool,'to':'rejected','action':'CAPACITY_EXIT','account_id':'paper','rule_version':state['rule_version'],'schema_version':2})
    updated['pool_counts']={k:len(updated[k]) for k in ('core','theme','inbox','income')}
    return {'run_id':'weekly-'+day,'asof':day,'read_only_replay':day<load_policy(root=root)['effective_from'],'input_state_hash':digest(state),'state':updated,'events':{'ledger/pools.jsonl':events},'outbox':outbox(updated),
            'requires_reconciliation':False,'note':'周日容量与有效结算单独执行；总分流水线暂停。'}


def apply_income_exits(day=None, root=ROOT, dry_run=False):
    """Same-day roster cleanup when a plan is already committed.

    Reuses pools.income_exits, appends a pool event and rewrites state atomically through
    the normal transaction path. It never touches positions, cash or cards.
    """
    from .pools import income_exits
    state=read_json(root/'state.json');today=str(state['updated'])[:10]
    day=day or today
    if day!=today:raise ValueError('income-exit touches only the current state date')
    from .policy import version_for_day
    p=version_for_day(day,root);calendar=sessions(root)
    if day not in calendar:raise ValueError('closed or unverified date')
    facts=read_json(root/'data/facts.json');yields=read_jsonl(root/'ledger/income.jsonl')
    held={h['code'] for h in state['holdings']}
    keep,gone=income_exits(state['income'],facts,yields,day,calendar,held,p)
    if not gone:
        return {'day':day,'exits':[],'income':len(state['income']),'dry_run':dry_run,
                'note':'no member fails its required items'}
    updated=deepcopy(state);updated['income']=keep
    updated.setdefault('rejected',[]).extend(gone)
    updated['pool_counts']={k:len(updated[k]) for k in ('core','theme','inbox','income')}
    updated['pending_delete_note']=delete_note(updated)
    rows=[{'event_id':'pool-'+digest([day,r['code'],'income-exit'])[:20],'date':day,'code':r['code'],
           'from':'income','to':'rejected','price_state':'n/a','eligibility_state':'FAIL',
           'rule_version':p['rule_version'],'account_id':'paper','schema_version':2} for r in gone]
    if dry_run:
        return {'day':day,'exits':[r['code'] for r in gone],'income':len(keep),'dry_run':True}
    plan={'run_id':f'income-exit-{day}','asof':day,'read_only_replay':False,
          'input_state_hash':digest(state),'policy_hash':digest(p),'input_files':{},
          'state':updated,'events':{'ledger/pools.jsonl':rows},'outbox':outbox(updated),
          'diagnostics':[],'requires_reconciliation':False}
    result=transact(root,plan)
    return {'day':day,'exits':[r['code'] for r in gone],'income':len(keep),
            'status':result.get('status'),'dry_run':False}
