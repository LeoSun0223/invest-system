import math
from .calendar import elapsed, blackout

def instrument(code, registry=None):
    if registry and code in registry: return registry[code]
    if code.startswith(('sh688','sh689')):
        return {'type':'stock','min_buy':200,'buy_step':1,'min_sell':200,'sell_step':1,'limit_rate':.20,'t_plus':1}
    if code.startswith(('sh60','sz00','sz30')):
        return {'type':'stock','min_buy':100,'buy_step':100,'min_sell':100,'sell_step':100,'limit_rate':.20 if code.startswith('sz30') else .10,'t_plus':1}
    # Unknown ETF trading characteristics are not guessed.
    return {'type':'unknown','min_buy':None,'buy_step':None,'min_sell':None,'sell_step':None,'limit_rate':None,'t_plus':1}

def buy_quantity(amount, price, spec):
    if not spec.get('buy_step') or price<=0: return 0
    q=math.floor((amount/price+1e-9)/spec['buy_step'])*spec['buy_step']
    return q if q>=spec['min_buy'] else 0

def sell_quantity(requested, remaining, spec, full=False):
    if full: return remaining
    step=spec.get('sell_step'); minimum=spec.get('min_sell')
    if not step or not minimum: raise ValueError('unknown selling lot')
    # Policy v1.9: nearest legal lot, at least one minimum; odd remainder exits in full.
    if remaining<=minimum: return remaining
    q=max(minimum, math.floor(requested/step+.5)*step)
    return min(q,remaining)

def price_plan(close, ma20, ma60, price=None, p=None):
    if not ma20 or not ma60: return None
    p=p or {'risk_budget':.02,'position_cap':.10,'buffer_threshold':.02,'buffer_factor':.6}
    ref=price if price is not None else ma20
    eligible=[x for x in (ref*.92,ma60*.97) if 0<x<ref]
    if not eligible: return None
    stop=max(eligible); distance=1-stop/ref
    base=min(p['risk_budget']/distance,p['position_cap'])
    coef=p['buffer_factor'] if ma20/ma60-1<p['buffer_threshold'] else 1
    return {'buy':ref,'lo':ma20,'hi':ma20*1.03,'stop':stop,'risk':distance*100,
            't1':ref*1.2,'t2':ref*1.4,'ratio_target':ref+2*(ref-stop),
            'base':base*100,'buf':(ma20/ma60-1)*100,'coef':coef,'pos':base*coef*100}

def exposure(positions, nav, reservations=()):
    themes={}; single={}; risk=0;current_risk=0;individual=[]
    for x in list(positions)+list(reservations):
        value=x.get('market_value',x.get('amount',0)); code=x['code']
        single[code]=single.get(code,0)+value
        theme=x.get('theme') or 'UNKNOWN'
        themes[theme]=themes.get(theme,0)+value
        q=x.get('shares',x.get('shares_hint',0)); price=x.get('price',x.get('fill_price',0)); stop=x.get('stop_loss',0)
        entry=x.get('cost',x.get('fill_price',x.get('entry_ref_price',price)))
        loss=q*max(entry-stop,0);risk+=loss;individual.append(loss/nav*100)
        current_risk+=q*max(price-stop,0)
    return {'single':{k:v/nav for k,v in single.items()},'themes':{k:v/nav for k,v in themes.items()},
            'planned_stop_loss_pct':risk/nav*100,'max_single_planned_loss_pct':max(individual,default=0),
            'current_to_stop_drawdown_pct':current_risk/nav*100}

def size_order(candidate, positions, cash, nav, p, spec, reservations=(), daily_count=0):
    reasons=[]
    if candidate.get('theme') in (None,'UNKNOWN'): reasons.append('UNKNOWN_THEME')
    if spec.get('type')=='unknown': reasons.append('UNKNOWN_INSTRUMENT')
    if daily_count>=p['daily_new_limit']: reasons.append('DAILY_LIMIT')
    active=list(positions)+list(reservations)
    held_codes={x['code'] for x in active};adding=candidate.get('allow_add',False) and candidate['code'] in held_codes
    if len(held_codes)>=p['max_holdings'] and not adding: reasons.append('HOLDING_LIMIT')
    if candidate['code'] in held_codes and not adding: reasons.append('ALREADY_HELD_OR_RESERVED')
    price=candidate['price']; stop=candidate['stop_loss']
    if not 0<stop<price: reasons.append('INVALID_STOP')
    if nav<=0 or cash<0: raise ValueError('invalid account balance')
    if reasons:return {'shares':0,'amount':0,'reasons':reasons}
    ex=exposure(positions,nav,reservations)
    reserved=sum(x.get('amount',0) for x in reservations)
    theme_remaining=max(0,p['theme_cap']-ex['themes'].get(candidate['theme'],0))*nav
    weight=min(p['risk_budget']/(1-stop/price),p['position_cap'])*candidate.get('buffer_factor',1)
    single_remaining=max(0,p['position_cap']-ex['single'].get(candidate['code'],0))*nav
    cap=min(nav*weight,single_remaining,theme_remaining,max(0,cash-reserved-nav*p['cash_floor']))
    q=buy_quantity(cap,price,spec);amount=round(q*price,2)
    if not q: reasons.append('INSUFFICIENT_LEGAL_LOT_OR_HEADROOM')
    return {'shares':q,'amount':amount,'position_pct':amount/nav*100,'planned_loss_pct':q*(price-stop)/nav*100,'reasons':reasons}

def eligibility(facts, day, calendar, p, liquidity, etf=False):
    """Facts carry explicit source/asof/expiry. Missing facts never mean PASS."""
    required=['not_st','not_delisting']+([] if etf else ['f19','pledge_pct','unlock_pct','goodwill_pct'])
    reasons=[];unknown=[]
    for k in required:
        f=facts.get(k)
        if not isinstance(f,dict) or f.get('value') is None or not f.get('source') or not f.get('asof'):
            unknown.append(k);continue
        # A fact that carries its own expiry (financial statements, anchored to the
        # statutory disclosure calendar) is judged on that alone. The 20-session rule
        # stays for flags that can change overnight: ST, delisting, pledge, unlock.
        if f['asof']>day or (day>f['expires'] if f.get('expires') else elapsed(f['asof'],day,calendar)>p['fact_expiry_sessions']):
            unknown.append(k+':stale');continue
        value=f['value']
        if k in ('not_st','not_delisting') and value is not True: reasons.append(k)
        if k=='f19' and (f.get('basis')!=p['f_basis'] or value<=p['f_min_exclusive']):
            (unknown if f.get('basis')!=p['f_basis'] else reasons).append(k)
        if k in ('pledge_pct','unlock_pct','goodwill_pct') and value>{'pledge_pct':50,'unlock_pct':10,'goodwill_pct':30}[k]: reasons.append(k)
    if liquidity['state']=='FAIL':reasons.append('liquidity')
    elif liquidity['state']!='PASS':unknown.append('liquidity')
    if not etf and logic_exit(facts,day):reasons.append('KNOWN_LOGIC_BREAK')
    return {'state':'FAIL' if reasons else 'UNKNOWN' if unknown else 'PASS','failures':reasons,'unknown':unknown}

def lifecycle_guard(code, day, cards, calendar, p):
    closed=sorted((c for c in cards.values() if c.get('status')=='CLOSED' and c.get('account_id','paper')=='paper' and c.get('exit_date') and c['exit_date']<=day),key=lambda c:c['exit_date'])
    recent=closed[-p['consecutive_stop_pause']:]
    if len(recent)==p['consecutive_stop_pause'] and all('STOP' in c.get('exit_reason','') for c in recent):
        if elapsed(recent[-1]['exit_date'],day,calendar)<p['pause_sessions']: return 'CONSECUTIVE_STOP_PAUSE'
    own=[c for c in closed if c['code']==code]
    if own:
        c=own[-1];n=p['cooldown_stop_sessions'] if 'STOP' in c.get('exit_reason','') else p['cooldown_other_sessions']
        if elapsed(c['exit_date'],day,calendar)<n:return 'COOLDOWN'
    return None

def logic_exit(facts,day):
    f=facts.get('logic')
    if not isinstance(f,dict) or not f.get('source') or not f.get('asof') or f['asof']>day:return None
    # Not knowable before we actually held it: a fact merged tonight may not decide
    # yesterday's close. Legacy facts without `ingested` fall back to `asof`.
    if str(f.get('ingested') or f['asof'])>day:return None
    if f.get('reversal') is True and f.get('event'):return 'LOGIC_REVERSAL'
    from .fundamentals import num
    npg,roe=num(f.get('npg')),num(f.get('roe_ttm'))
    if npg is not None and roe is not None and npg<0 and roe<8:return 'FUNDAMENTAL_BREAK'
    return None

def income_build_origin(holdings,cards=(),recorded=None):
    """Earliest confirmed paper-income fill, including positions already closed."""
    dates=[recorded] if recorded else []
    for c in cards:
        if ((c.get('strategy')=='income' or c.get('bucket')=='income')
                and c.get('account_id','paper')=='paper'
                and c.get('status') in ('OPEN','PENDING_STOP','CLOSED') and c.get('fill_date')):
            dates.append(c['fill_date'])
    for h in holdings:
        if h.get('account_id','paper')=='paper' and (h.get('strategy')=='income' or h.get('bucket')=='income'):
            d=h.get('first_fill_date') or h.get('entry_date') or h.get('fill_date')
            if d:dates.append(d)
    return min(dates) if dates else None

def income_concentration(holdings,p,day=None,calendar=None,build_start=None):
    """Account-level grace starts at a confirmed fill, never at a preview/retry.

    build_start is persisted by the caller from the earliest confirmed income
    card, including CLOSED cards. Emptying the current book does not renew it.
    """
    income=[h for h in holdings if h.get('strategy')=='income' or h.get('bucket')=='income']
    values={}
    for h in income:
        name=h.get('theme') or 'UNKNOWN'
        values[name]=values.get(name,0)+h['market_value']
    total=sum(values.values());cap=p['income_industry_cap']
    weights={k:v/total for k,v in values.items()} if total else {}
    breaches={k:w for k,w in weights.items() if w>cap+1e-12}
    result={'state':'DISABLED','waiver_eligible':False,'build_start':build_start,
            'elapsed_sessions':None,'expires_on':None,'industry_weights':weights,
            'breaches':breaches,'requires_rebalance':bool(breaches)}
    limit=p.get('income_industry_grace_sessions',0)
    if not limit:return result
    if not day or not calendar or day not in calendar:
        return {**result,'state':'UNKNOWN','reason':'INCOME_WAIVER_CALENDAR_UNKNOWN'}
    if day<p['effective_from']:return {**result,'state':'NOT_EFFECTIVE'}
    dates=[build_start] if build_start else []
    for h in income:
        date=h.get('first_fill_date') or h.get('entry_date') or h.get('fill_date')
        if date:dates.append(date)
        elif not build_start:
            return {**result,'state':'UNKNOWN','reason':'INCOME_BUILD_START_UNKNOWN'}
    if 'UNKNOWN' in values:
        return {**result,'state':'UNKNOWN','reason':'UNKNOWN_INCOME_INDUSTRY'}
    if any(d>day or d not in calendar for d in dates):
        return {**result,'state':'UNKNOWN','reason':'INCOME_BUILD_START_INVALID'}
    start=min(dates) if dates else None
    from .calendar import after
    try:expiry=after(start or day,limit,calendar)
    except ValueError:return {**result,'state':'UNKNOWN','reason':'INCOME_WAIVER_CALENDAR_UNKNOWN'}
    if start is None:
        # Permission for the proposed first tranche, not a recorded start date.
        return {**result,'state':'NOT_STARTED','waiver_eligible':True,'build_start':None,
                'projected_expires_on':expiry,'requires_rebalance':False}
    age=elapsed(start,day,calendar)
    active=start>=p['effective_from'] and age<limit
    return {**result,'state':'ACTIVE' if active else 'EXPIRED' if age>=limit else 'BEFORE_POLICY',
            'waiver_eligible':active,'build_start':start,'elapsed_sessions':age,
            'expires_on':expiry,'requires_rebalance':bool(breaches) and not active}

def income_size(code,industry,price,holdings,cash,nav,p,spec,*,day=None,calendar=None,build_start=None):
    income=[h for h in holdings if h.get('strategy')=='income' or h.get('bucket')=='income']
    guard=income_concentration(holdings,p,day,calendar,build_start)
    total=sum(h['market_value'] for h in income);same=sum(h['market_value'] for h in income if h.get('theme')==industry)
    # 50% concentration applies after this tranche, not to a hypothetical full 30% bucket.
    room_industry=max(0,(p['income_industry_cap']*total-same)/(1-p['income_industry_cap']))
    if not income and guard['waiver_eligible']:
        room_industry=nav*p['income_first_weight']
    room=min(nav*p['income_first_weight'],max(0,nav*p['income_cap']-total),room_industry)
    cand={'code':code,'theme':industry,'price':price,'stop_loss':price*.92,'buffer_factor':1,'allow_add':True}
    result=size_order(cand,holdings,cash,nav,p,spec)
    q=buy_quantity(min(room,result.get('amount',0)),price,spec)
    reasons=list(result['reasons'])
    if guard.get('reason')=='UNKNOWN_INCOME_INDUSTRY':
        q=0;reasons.append('UNKNOWN_INCOME_INDUSTRY')
    if guard['breaches'] and same and industry in guard['breaches']:
        q=0;reasons.append('INCOME_OVERWEIGHT_INDUSTRY_NO_ADDS')
    if not q:
        reasons.append(guard.get('reason') or ('INCOME_REQUIRES_DIVERSIFIED_BATCH' if not income else 'INCOME_CAP_OR_INDUSTRY_LIMIT'))
    amount=round(q*price,2)
    return {**result,'shares':q,'amount':amount,'position_pct':amount/nav*100,
            'planned_loss_pct':None,'concentration':guard,
            'waiver_applied':bool(q and not income and guard['waiver_eligible']),
            'reasons':reasons}
