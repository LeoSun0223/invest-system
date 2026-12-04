from collections import Counter,defaultdict
import re
from . import CALCULATOR_VERSION
from .io import ROOT,read_jsonl,atomic_json,digest,append_events,assert_writable
from .ledger import load_cards,effective_rows
from .market import load
from .policy import for_card
from .engine import simulate
from .risk import instrument

def summarize(rows):
    active,duplicates=effective_rows(rows,('card_id','window','account_id','cohort','rule_version','calculator_version'))
    groups=defaultdict(list)
    for r in active:
        groups[(r.get('account_id'),r.get('cohort'),r.get('rule_version'),r.get('calculator_version'),r.get('window'))].append(r)
    out=[]
    for key,rs in sorted(groups.items(),key=str):
        n=len(rs);row={'group':list(key),'n':n,'mean_ret_pct':sum(r['ret_pct'] for r in rs)/n,'wins':sum(r['excess_pct']>0 for r in rs)}
        row['win_rate']=row['wins']/n if n>=30 else None
        row['inference']='仅计数；笔数不是独立时间窗口数' if n<30 else '描述统计；检验仍需独立时间窗口'
        out.append(row)
    return {'groups':out,'duplicate_business_keys':len(duplicates),'total_effective_rows':len(active)}

def shadow_cards(signals, daily, calendar, registry=None):
    """Formal A only, including rejected/deferred signals. Not a paper account."""
    cards={};missing=[];groups=defaultdict(list);awaiting=0
    for r in signals:
        label=str(r.get('signal') or r.get('signal_type') or '')
        reason=str(r.get('reason',''))
        legacy_A=not label and r.get('action') in ('BUY_READY','DEFERRED','REJECTED') and re.search(r'(?<![A-Za-z])A(?![A-Za-z])',reason) and not re.search(r'(?<![A-Za-z])B(?![A-Za-z])',reason)
        if not (label=='A' or '闸门3-A' in label or legacy_A):continue
        day=(r.get('signal_date') or r.get('date') or r.get('ts',''))[:10];code=r.get('code')
        groups[(code,day,r.get('rule_version'))].append(r)
    for (code,day,version),group in groups.items():
        r=group[0];sid='formal-A-'+digest([code,day,version])[:20]
        values={k:{x[k] for x in group if x.get(k) is not None} for k in ('stop_loss','signal_close','price')}
        if any(len(v)>1 for v in values.values()):
            missing.append({'signal_id':sid,'reason':'ambiguous_formal_A_records'});continue
        r={**r,**{k:next(iter(v)) for k,v in values.items() if v}}
        nextday=next((d for d in calendar if d>day),None)
        if not nextday:awaiting+=1;continue
        bars=daily(code);bar=bars.get(nextday)
        stop=r.get('stop_loss');close=r.get('signal_close',r.get('price'))
        if not bar or not stop or not close:
            missing.append({'signal_id':sid,'reason':'missing_next_open_or_precommitted_stop_or_signal_close'});continue
        from .engine import tradable
        if not tradable(bar,'buy',close,instrument(code,registry)):
            missing.append({'signal_id':sid,'reason':'shadow_entry_not_tradable'});continue
        if bar['open']>close*1.03 or stop>=bar['open']:
            missing.append({'signal_id':sid,'reason':'shadow_gap_or_invalid_stop'});continue
        version=str(r.get('rule_version') or '1.8.1')
        # Shadow cards are reconstructed from signals, which carry no policy binding;
        # without it for_card() refuses and the whole shadow cohort cannot settle.
        policy_version='1.8.1-frozen' if version.startswith('1.8') else version
        cards[sid]={'id':sid,'code':code,'fill_date':nextday,'fill_price':bar['open']*1.0015,'raw_fill_price':bar['open'],
                    'shares':1,'stop_loss':stop,'first_trim':r.get('first_trim') or bar['open']*1.0015*1.2,
                    'second_trim':r.get('second_trim') or bar['open']*1.0015*1.4,
                    'rule_version':version,'policy_version':policy_version,'account_id':'shadow','cohort':'signal_shadow','status':'OPEN'}
    return cards,missing,{'formal_A_signals':len(groups),'raw_A_rows':sum(len(v) for v in groups.values()),'reconstructed_entries':len(cards),'entry_gaps':len(missing),'awaiting_next_session':awaiting}

def settle(asof, root=ROOT, trades=None, out=None, write=False, cohort='paper'):
    trades=trades or root/'ledger/trades.jsonl';out=out or root/'ledger/outcomes.jsonl'
    cache={}
    def bars(code):
        if code not in cache:cache[code]={b['date']:b for b in load(root/'backtest/daily'/f'{code}.json',asof)}
        return cache[code]
    bench=bars('sh510300');calendar=sorted(bench)
    if not calendar or calendar[-1]!=asof:raise ValueError('benchmark asof unavailable')
    missing=[];shadow_meta=None
    registry=__import__('invest.io',fromlist=['read_json']).read_json(root/'data/instruments.json')
    if cohort=='signal_shadow':cards,missing,shadow_meta=shadow_cards(read_jsonl(root/'ledger/signals.jsonl'),bars,calendar,registry)
    else:cards=load_cards(trades,asof)
    old=read_jsonl(out);active,_=effective_rows(old,('card_id','window','account_id','cohort','rule_version','calculator_version'))
    prior={tuple(r.get(k) for k in ('card_id','window','account_id','cohort','rule_version','calculator_version')):r for r in active}
    new=[];tracked=[]
    for cid,card in cards.items():
        if card.get('status') not in ('OPEN','CLOSED','PENDING_STOP') or not card.get('fill_date'):continue
        if cohort=='paper' and card.get('account_id','paper')!='paper':continue
        if cohort=='live' and card.get('account_id') not in ('live','real'):continue
        p=for_card(card,root);stock=bars(card['code'])
        data_hash=digest({'stock':stock,'benchmark':bench})
        results=simulate(card,calendar,stock,bench,p,spec=instrument(card['code'],registry))
        held=sum(1 for d in calendar if d>card['fill_date'])
        upcoming=[w for w in sorted(p['windows']) if w>held]
        tracked.append({'card_id':cid,'code':card['code'],'status':card.get('status'),'fill_date':card['fill_date'],
                        'sessions_held':held,'windows_done':sorted(results),'next_window':upcoming[0] if upcoming else None,
                        'sessions_to_next':(upcoming[0]-held) if upcoming else None})
        for window,result in results.items():
            key=(cid,window,card.get('account_id','paper'),cohort,card.get('rule_version'),CALCULATOR_VERSION)
            row={**result,'card_id':cid,'code':card['code'],'account_id':key[2],'cohort':cohort,'rule_version':card.get('rule_version'),
                 'policy_version':p['rule_version'],'policy_hash':digest(p),'calculator_version':CALCULATOR_VERSION,
                 'schema_version':2,'data_hash':data_hash,'card_events_hash':digest(card.get('_events',card)),
                 'calculated_asof':asof}
            prev=prior.get(key)
            # Repeated later settlement must not recalculate identity solely because asof advanced.
            identity={k:v for k,v in row.items() if k not in ('calculated_asof','data_hash')}
            comparable={k:v for k,v in (prev or {}).items() if k not in ('calculated_asof','data_hash','event_id','correction_of')}
            # Compare canonically: `pending` comes back from JSONL as lists while the fresh
            # run holds tuples, so `==` reported a change every session and appended a
            # spurious correction row for the same card/window (2026-12-04).
            if prev and digest(identity)==digest(comparable):continue
            if prev:row['correction_of']=prev.get('event_id') or 'legacy:'+digest(prev)
            row['event_id']='outcome-'+digest(row)[:24];new.append(row)
    if write:
        assert_writable(root);append_events(out,new)
    stats=summarize(old+new)
    return {'asof':asof,'new_rows':len(new),'existing_rows':len(old),'shadow_unresolved':missing,'shadow_coverage':shadow_meta,
            'tracked_cards':len(tracked),'awaiting_window':[t for t in tracked if t['next_window']],'tracked':tracked,
            'summary':stats,'rows':new}
