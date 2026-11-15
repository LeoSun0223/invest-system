"""Frozen current-policy replay with opening-cash constraints and coverage gates."""
from copy import deepcopy
from . import CALCULATOR_VERSION
from collections import Counter
from pathlib import Path
from .io import ROOT,read_json,atomic_json,digest
from .market import load,liquidity
from .signals import judge
from .policy import load_policy
from .engine import Position,tradable
from .risk import eligibility,size_order,instrument,price_plan,lifecycle_guard,logic_exit
from .calendar import blackout,elapsed
from .stats import portfolio_metrics

def replay(data, calendar, p, registry, fact_history, diagnostic=False, capital=100000):
    cash=capital;positions={};pending=[];nav=[capital];nav_dates=[];fills=[];closed={};first_seen={};refused=[];coverage=Counter();history={c:[] for c in data}
    for day in calendar:
        def visible_facts(code):
            available=[r for r in fact_history.get(code,[]) if r.get('asof','')<=day]
            return max(available,key=lambda r:r['asof']).get('facts',{}) if available else {}
        # Existing positions generate phase-tagged sells. Only OPEN proceeds are released before buys.
        later_proceeds=0.;open_positions=[]
        for cid,pos in list(positions.items()):
            code=pos.card['code'];bar=data[code].get(day);before=len(pos.events)
            logic=logic_exit(visible_facts(code),day)
            if bar and logic:bar={**bar,'logic_exit':logic}
            hist=history[code]+([bar] if bar else [])
            shares_open=pos.remaining;pos.step(day,bar,hist)
            for e in pos.events[before:]:
                proceeds=e['shares']*e['net_price']
                if e['phase']=='OPEN':cash+=proceeds;shares_open-=e['shares']
                else:later_proceeds+=proceeds
            if shares_open:
                px=bar['open'] if bar else pos.last_price
                open_positions.append({'code':code,'shares':shares_open,'price':px,'market_value':shares_open*px,'theme':registry[code].get('theme'),'stop_loss':pos.stop})
            if not pos.remaining:
                closed[cid]={**pos.card,'status':'CLOSED','account_id':'paper','exit_date':pos.exit_date,'exit_reason':pos.exit_reason}
                del positions[cid]
        bought=0
        for signal in pending:
            code=signal['code'];bar=data[code].get(day);spec=instrument(code,registry)
            if not bar or not tradable(bar,'buy',history[code][-1]['close'] if history[code] else None,spec):
                refused.append({'date':day,'code':code,'reason':'NO_TRADABLE_OPEN'});continue
            if bar['open']>signal['signal_close']*(1+p['gap_limit']):
                refused.append({'date':day,'code':code,'reason':'GAP'});continue
            guard=lifecycle_guard(code,day,closed,calendar,p)
            if guard:refused.append({'date':day,'code':code,'reason':guard});continue
            open_nav=cash+sum(h['market_value'] for h in open_positions)
            price=bar['open']*(1+p['cost_buy'])
            order=size_order({'code':code,'theme':registry[code].get('theme'),'price':price,'stop_loss':signal['stop_loss'],'buffer_factor':signal['buffer_factor']},open_positions,cash,open_nav,p,spec,daily_count=bought)
            if order['reasons']:
                refused.append({'date':day,'code':code,'reason':','.join(order['reasons'])});continue
            card={**signal,'id':'research-'+digest([day,code])[:16],'fill_date':day,'fill_price':price,'raw_fill_price':bar['open'],'shares':order['shares'],
                  'first_trim':price*1.2,'second_trim':price*1.4,'rule_version':p['rule_version']}
            positions[card['id']]=Position(card,p,spec);cash-=order['amount'];bought+=1;fills.append(card)
            open_positions.append({'code':code,'shares':order['shares'],'price':bar['open'],'market_value':order['shares']*bar['open'],'theme':registry[code].get('theme'),'stop_loss':signal['stop_loss']})
        cash+=later_proceeds
        value=cash+sum(pos.remaining*(data[pos.card['code']].get(day) or {'close':pos.last_price})['close'] for pos in positions.values())
        nav.append(value);nav_dates.append(day);pending=[]
        held={pos.card['code'] for pos in positions.values()}
        for code,bars in data.items():
            b=bars.get(day)
            if not b:continue
            history[code].append(b)
            if len(history[code])<60:continue
            row=judge(code,history[code],day)
            if 'A' not in row['official_signals']:continue
            first_seen.setdefault(code,day)
            facts=visible_facts(code)
            gate=eligibility(facts,day,calendar,p,row['liquidity'],registry[code].get('type')=='etf')
            if gate['state']!='PASS':coverage['eligibility_'+gate['state']]+=1
            if registry[code].get('theme') in (None,'UNKNOWN'):coverage['unknown_theme']+=1
            if code in held:continue
            if not diagnostic and (gate['state']!='PASS' or registry[code].get('theme') in (None,'UNKNOWN')):continue
            if elapsed(first_seen[code],day,calendar)<p['min_pool_sessions']:continue
            if blackout(day,calendar,p,facts.get('next_disclosure'),registry[code].get('type')=='etf'):continue
            plan=price_plan(row['close'],row['ma20'],row['ma60'],row['close'],p)
            if plan:pending.append({'code':code,'signal_date':day,'signal_close':row['close'],'stop_loss':plan['stop'],'buffer_factor':plan['coef'],'theme':registry[code].get('theme')})
        pending.sort(key=lambda r:(abs(r['signal_close']/judge(r['code'],history[r['code']])['ma20']-1),r['code']))
    valid=not coverage and not diagnostic
    metrics=portfolio_metrics(nav) if len(nav)>1 else None
    return {'valid_current_policy_backtest':valid,'label':'诊断回放，不能作为当前策略收益证据' if not valid else '当前政策回放；仍需独立样本验证',
            'coverage_gaps':dict(coverage),'fills':len(fills),'refused':len(refused),'metrics':metrics if valid or diagnostic else None,
            'diagnostic_metrics':metrics if not valid else None,'nav':nav,'nav_dates':nav_dates,'fill_records':fills,'refused_records':refused}

def run(start,end,out,root=ROOT,codes=None,diagnostic=False):
    p=load_policy(root=root);registry=read_json(root/'data/instruments.json')
    codes=codes or read_json(root/'data/universe.json')['equity_codes']
    if len(codes)!=len(set(codes)):raise ValueError('duplicate universe')
    data={};hashes={}
    for code in codes:
        path=root/'backtest/daily'/f'{code}.json';hashes[code]=digest(path.read_bytes())
        data[code]={b['date']:b for b in load(path,end)}
    bench=load(root/'backtest/daily/sh510300.json',end);calendar=[b['date'] for b in bench if start<=b['date']<=end]
    if not calendar or calendar[0]!=start or calendar[-1]!=end:raise ValueError('date range not covered')
    # Warm-up must use only prices before each decision, not consume evaluation capital.
    evaluation={c:{d:b for d,b in bars.items() if start<=d<=end} for c,bars in data.items()}
    fact_path=root/'data/fact-history.json';facts=read_json(fact_path) if fact_path.exists() else {}
    manifest={'start':start,'end':end,'codes':codes,'universe_asof':read_json(root/'data/universe.json')['asof'],
              'survivorship_warning':'现成分股回溯；无历史退市/指数成员变更，不能声称全市场无偏',
              'policy':p,'policy_hash':digest(p),'data_hashes':hashes,'facts_hash':digest(facts),'calculator_version':CALCULATOR_VERSION,'diagnostic':diagnostic}
    manifest['source_hashes']={str(f.relative_to(root)):digest(f.read_bytes()) for f in sorted((root/'invest').glob('*.py'))}
    result=replay(evaluation,calendar,p,registry,facts,diagnostic)
    result['warmup_note']='区间前60个可用bar仅热身；无持仓。需要更长热身可把start向前移，报告必须披露实际首个信号日期。'
    bmap={b['date']:b for b in bench};bp=bmap[start]['open']*(1+p['cost_buy'])
    bnav=[100000]+[100000*bmap[d]['close']/bp for d in calendar]
    result['benchmark']='sh510300 qfq; same start open and buy cost; end marked to close'
    result['benchmark_metrics']=portfolio_metrics(bnav)
    out=Path(out)
    if out.exists() and any(out.iterdir()):raise ValueError('experiment directory already populated; use new experiment ID')
    out.mkdir(parents=True,exist_ok=True)
    atomic_json(out/'manifest.json',manifest);atomic_json(out/'result.json',result)
    return {k:v for k,v in result.items() if k not in ('nav','nav_dates','fill_records','refused_records')}
