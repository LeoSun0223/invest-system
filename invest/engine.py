"""One event clock for daily replay, settlement and current-policy research.

OPEN (previous close orders) -> intraday precommitted orders -> CLOSE decisions.
Unknown daily paths use stop-first. Closing decisions never fill at that day's open.
"""
from copy import deepcopy
from .ledger import initial_card,event_date
from .risk import instrument,sell_quantity
from .signals import sma

def tradable(bar, side, previous_close=None, spec=None):
    if not bar or bar.get('volume') is None or bar['volume']<=0 or bar.get('open') is None: return False
    if bar.get('suspended') or bar.get(f'{side}_blocked'): return False
    flag='limit_down' if side=='sell' else 'limit_up'
    if bar.get(flag) is True and bar.get('high')==bar.get('low'):return False
    rate=(spec or {}).get('limit_rate')
    if rate is None and bar.get('high')==bar.get('low') and (spec or {}).get('type')=='etf':return False
    if previous_close and rate and bar.get('high')==bar.get('low'):
        move=bar['close']/previous_close-1
        if side=='sell' and move<=-rate+.002:return False
        if side=='buy' and move>=rate-.002:return False
    return True

class Position:
    def __init__(self, card, policy, spec=None):
        self.card=initial_card(card);self.policy=policy;self.spec=spec or instrument(card['code'])
        c=self.card;self.entry=c['fill_price'];self.fill_date=c['fill_date']
        self.original=c.get('shares',1);self.remaining=self.original
        self.fractional=c.get('cohort')=='signal_shadow'
        self.stop=c['stop_loss'];self.targets=[c.get('first_trim',self.entry*1.2),c.get('second_trim',self.entry*1.4)]
        self.hit=[False,False];self.pending=None;self.pending_since=None;self.pending_k=None
        self.cash=0.;self.events=[];self.k=0;self.last_price=c.get('raw_fill_price',self.entry/(1+policy['cost_buy']))
        self.peak_close=self.last_price;self.mfe=0.;self.mae=0.;self.nav_peak=self.original*self.entry;self.mdd=0.
        self.exit_date=None;self.exit_reason=None;self.exempt=False;self.under60=0;self.prev_ma=None
        self.lock_armed=False  # 仅供 policy['profit_lock'] 实验配置使用；默认政策无此键，行为不变
        self.nav=[];self.warnings=[];self.actual=False;self.stagnation_done=False
        self.applied=set();self.patch_events=card.get('_events',[])
        self.actual_history_until=max((r.get('exit_date') or event_date(r) for r in self.patch_events if r.get('action') in ('SELL','PARTIAL_SELL','STOP_FILLED') or r.get('status')=='CLOSED'),default='')

    def sell(self, day, phase, raw_price, qty, reason, net_price=None):
        qty=min(qty,self.remaining)
        if qty<=0:return
        net=raw_price*(1-self.policy['cost_sell']) if net_price is None else net_price
        self.mfe=max(self.mfe,raw_price/self.entry-1);self.mae=min(self.mae,raw_price/self.entry-1)
        if reason in ('TP1','TP2'):self.hit[int(reason[-1])-1]=True
        self.cash+=qty*net;self.remaining-=qty
        self.events.append({'date':day,'phase':phase,'shares':qty,'raw_price':raw_price,'net_price':net,'reason':reason})
        if self.remaining<=1e-8:
            self.remaining=0;self.exit_date=day;self.exit_reason=reason;self.pending=None

    def quantity(self, fraction, full=False):
        if self.fractional:return self.remaining if full else min(self.remaining,self.original*fraction)
        return sell_quantity(self.original*fraction,self.remaining,self.spec,full)

    def queue(self, reason, day, fraction=1):
        priority={'STOP':100,'LOGIC_REVERSAL':90,'FUNDAMENTAL_BREAK':90,'PROFIT_LOCK':85,'TIME_120D':80,'MA60_3D':70,'MA_CROSS':70,'TIME_40D':60,'TIME_REVIEW':55,'TRAIL_10':50,'STAGNATION_20D':20,'TP1':10,'TP2':10}
        if self.pending and priority.get(reason,0)<=priority.get(self.pending[0],0):return
        self.pending=(reason,fraction);self.pending_since=day;self.pending_k=self.k

    def _patches(self, day, bar):
        for i,r in enumerate(self.patch_events):
            when=event_date(r)
            if i in self.applied or when>day:continue
            # Unqualified timestamps are close decisions: active the following day.
            phase=r.get('effective_phase','NEXT_OPEN')
            if when==day and phase!='OPEN' and r.get('status')!='CLOSED' and r.get('action') not in ('SELL','PARTIAL_SELL','STOP_FILLED'):continue
            action=r.get('action','').upper();patch=r.get('changes',r)
            if when>=self.fill_date and (action in ('STOP_RAISE','STOP_LOWER') or r.get('status')=='CORRECTION'):
                if patch.get('stop_loss') is not None:self.stop=patch['stop_loss']
                for n,key in enumerate(('first_trim','second_trim')):
                    if patch.get(key) is not None:self.targets[n]=patch[key]
            if action in ('SELL','PARTIAL_SELL','STOP_FILLED') or r.get('status')=='CLOSED':
                actual_day=r.get('exit_date',r.get('fill_date') if action=='STOP_FILLED' else None) or when
                if actual_day>day:continue
                if actual_day<day and actual_day<self.fill_date:raise ValueError('sale before entry')
                raw=r.get('raw_exit_price') or r.get('exit_price')
                if raw is None:raise ValueError('actual sale missing exit price')
                qty=r.get('sold_shares',self.remaining if r.get('status')=='CLOSED' or action=='STOP_FILLED' else None)
                if qty is None:raise ValueError('partial actual sale missing sold_shares')
                before=len(self.events)
                self.sell(actual_day,r.get('phase','ACTUAL'),raw,qty,r.get('exit_reason','ACTUAL_CLOSE'),r.get('net_exit_price'))
                if len(self.events)>before:
                    self.events[-1]['actual']=True;self.events[-1]['source_event_id']=r.get('event_id')
                self.actual=True
            self.applied.add(i)

    def step(self, day, bar, history):
        if day<=self.fill_date:return
        self.k+=1
        self._patches(day,bar)
        active=self.remaining>0
        if active and bar:
            m20=sma([b['close'] for b in history],20);m60=sma([b['close'] for b in history],60)
            can_sell=tradable(bar,'sell',self.last_price,self.spec)
            if day>self.actual_history_until:
                if self.pending and can_sell:
                    reason,f=self.pending;trigger=self.pending_since;delay=self.k-self.pending_k;self.pending=None
                    if reason=='TIME_REVIEW':
                        # Missing deadline bar: decide at first available close, never skip forever.
                        self.pending=('TIME_REVIEW',1)
                    else:
                        before=len(self.events);self.sell(day,'OPEN',bar['open'],self.quantity(f,full=f==1),reason)
                        if len(self.events)>before:self.events[-1].update(trigger_date=trigger,delay_sessions=delay)
                if self.remaining and self.policy['execution_mode']=='intraday_conditional':
                    # The opening print establishes order when a target is already exceeded.
                    # These conditional proceeds remain unavailable to simultaneous opening buys.
                    if can_sell and bar['open']>self.stop:
                        for i,t in enumerate(self.targets):
                            if self.remaining and not self.hit[i] and bar['open']>=t:
                                self.sell(day,'OPEN_CONDITIONAL',bar['open'],self.quantity(1/3),f'TP{i+1}');self.hit[i]=True
                    if bar.get('low') is None or bar.get('high') is None:
                        self.warnings.append(day+':UNKNOWN_INTRADAY_RANGE')
                    elif self.remaining and bar['low']<=self.stop:
                        if can_sell:self.sell(day,'INTRADAY',min(self.stop,bar['open']),self.remaining,'STOP')
                        else:self.queue('STOP',day)
                    if self.remaining and self.pending is None and can_sell:
                        for i,t in enumerate(self.targets):
                            if not self.hit[i] and bar['high']>=t:
                                self.sell(day,'INTRADAY',max(t,bar['open']),self.quantity(1/3),f'TP{i+1}');self.hit[i]=True
                                if not self.remaining:break
                if self.remaining:
                    if bar.get('logic_exit'):self.queue(bar['logic_exit'],day)
                    if self.policy['execution_mode']=='close_next_open':
                        if bar['close']<=self.stop:self.queue('STOP',day)
                        else:
                            for i,t in enumerate(self.targets):
                                if not self.hit[i] and bar['close']>=t:
                                    self.queue(f'TP{i+1}',day,1/3);self.hit[i]=True;break
                    self.under60=self.under60+1 if m60 and bar['close']<m60 else 0
                    if self.under60>=3:self.queue('MA60_3D',day)
                    if self.prev_ma and m20 and m60 and self.prev_ma[0]>=self.prev_ma[1] and m20<m60:self.queue('MA_CROSS',day)
                    # Optional early profit lock. Dormant unless the policy carries
                    # 'profit_lock' ({"peak_pct","dd","fraction"}); v1.9.2 has no such key.
                    lock=self.policy.get('profit_lock')
                    if lock and not any(self.hit):
                        if not self.lock_armed and bar['close']>=self.entry*(1+lock['peak_pct']):self.lock_armed=True
                        if self.lock_armed and bar['close']<=self.peak_close*(1-lock['dd']):
                            self.queue('PROFIT_LOCK',day,lock['fraction']);self.lock_armed=False
                    if self.k>=20 and not self.stagnation_done:
                        self.stagnation_done=True
                        if not any(self.hit) and abs(bar['close']/self.entry-1)<=self.policy['stagnation_band']:self.queue('STAGNATION_20D',day,.5)
                    review=self.k>=40 and not self.exempt and (self.k==40 or self.pending and self.pending[0]=='TIME_REVIEW')
                    if review:
                        self.pending=None if self.pending and self.pending[0]=='TIME_REVIEW' else self.pending
                        if bar['close']/self.entry-1>=self.policy['time_exempt_return']:self.exempt=True
                        else:self.queue('TIME_40D',day)
                    # Only prior closing peak may trigger a close-derived trailing order.
                    if self.exempt and bar['close']<=self.peak_close*(1-self.policy['trailing_drawdown']):self.queue('TRAIL_10',day)
                    if self.k>=120:self.queue('TIME_120D',day)
            if self.remaining:
                self.mfe=max(self.mfe,(bar.get('high') or bar['close'])/self.entry-1)
                self.mae=min(self.mae,(bar.get('low') or bar['close'])/self.entry-1)
                self.peak_close=max(self.peak_close,bar['close'])
            elif self.events and self.exit_date==day:
                # High/low after an intraday exit are unknowable; use executed exit prices.
                raw=self.events[-1]['raw_price'];self.mfe=max(self.mfe,raw/self.entry-1);self.mae=min(self.mae,raw/self.entry-1)
            self.last_price=bar['close'];self.prev_ma=(m20,m60) if m20 and m60 else None
        elif active:
            self.under60=0 # Missing observations do not establish consecutive closing breaches.
            self.warnings.append(day+':MISSING_BAR')
            if self.k==40:self.queue('TIME_REVIEW',day)
            if self.k>=120:self.queue('TIME_120D',day)
        value=self.cash+self.remaining*self.last_price
        self.nav_peak=max(self.nav_peak,value);self.mdd=min(self.mdd,value/self.nav_peak-1)
        self.nav.append({'date':day,'value':value,'stale':bool(self.remaining and not bar)})

    def result(self):
        value=self.cash+self.remaining*self.last_price
        return {'ret_pct':(value/(self.original*self.entry)-1)*100,'max_gain_pct':self.mfe*100,'mae_pct':self.mae*100,
                'max_dd_pct':self.mdd*100,'still_open':bool(self.remaining),'remaining_shares':self.remaining,
                'exit_date':self.exit_date,'exit_reason':self.exit_reason,'hit_stop':any('STOP' in e['reason'] for e in self.events),
                'hit_target':any(self.hit),'time_exempt':self.exempt,'pending':self.pending,'pending_since':self.pending_since if self.pending else None,
                'events':deepcopy(self.events),'warnings':sorted(set(self.warnings)),'holding_sessions':self.k}

def simulate(card, calendar, stock, benchmark, policy, max_window=120, spec=None):
    pos=Position(card,policy,spec);results={}
    fill=card['fill_date']
    if fill not in stock or fill not in benchmark or not benchmark[fill].get('open'):
        raise ValueError('missing entry/benchmark open')
    base=benchmark[fill]['open']*(1+policy['cost_buy'])
    history=[stock[d] for d in sorted(stock) if d<=fill]
    for day in calendar:
        if day<=fill:continue
        bar=stock.get(day)
        if bar:history.append(bar)
        pos.step(day,bar,history)
        if pos.k in policy['windows']:
            r=pos.result();bench=benchmark.get(day)
            if not bench:raise ValueError('missing benchmark at '+day)
            r['benchmark_ret_pct']=(bench['close']/base-1)*100
            r['benchmark_ret_net_liquidation_pct']=(bench['close']*(1-policy['cost_sell'])/base-1)*100
            r['excess_pct']=r['ret_pct']-r['benchmark_ret_pct']
            r['verdict']=('支持' if r['excess_pct']>0 else '不支持') if pos.k==20 else None
            r['window']=pos.k;r['asof']=day;r['carried']=bool(pos.exit_date and pos.exit_date<day)
            results[pos.k]=r
        if pos.k>=max_window:break
    return results
