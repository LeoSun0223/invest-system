from .calendar import elapsed

# 收息准入的绝对下限。income_check 与 income_refresh 的 review 镜像共用同一个常数，
# 避免两处各写 3.3 后其中一处改了口径而另一处不动。
MIN_YIELD=3.3

def classify(item, row, day, calendar, eligibility, history=()):
    """Price tier and admissibility are separate. Core may wait for today's A."""
    first=item.get('first_seen') or item.get('inbox_first_seen_date')
    age=elapsed(first,day,calendar)
    if age is None:age=0
    state=row['price_state'];old=item.get('bucket','inbox')
    if eligibility['state']=='FAIL':tier='rejected'
    # runtime.md §19：资格 UNKNOWN 只能观察 —— 不占核心/主题位，事实补齐后重走 2 个交易日
    elif eligibility['state']!='PASS':tier='inbox'
    elif age<2:tier='inbox'
    elif state=='回踩MA20':tier='core'
    elif state=='贴近MA20':
        previous=[r for r in history if r.get('date')<day]
        yesterday=max((d for d in calendar if d<day),default=None)
        consecutive=bool(previous and previous[-1].get('date')==yesterday and previous[-1].get('price_state',previous[-1].get('status'))=='贴近MA20')
        tier='theme' if old=='core' or consecutive else 'inbox'
    else:tier='inbox'
    entered=item.get('phase_entered') if tier==old else day
    if eligibility['state']=='UNKNOWN':action='等待资格事实'
    elif tier=='core' and 'A' not in row['official_signals']:action='等待A信号'
    else:action='观察'
    return {**item,'bucket':tier,'first_seen':first or day,'days_in_pool':age,'phase_entered':entered,
            'phase_days':elapsed(entered,day,calendar) if entered else None,
            'price_state':state,'eligibility_state':eligibility['state'],
            'can_create_card':tier=='core' and eligibility['state']=='PASS' and 'A' in row['official_signals'],
            'action':action}

def income_check(facts, yields, day, calendar, first_fill=None, low_days=0, second_fill=None):
    """Independent income branch. Yield is annual dividend / current price."""
    required=('years_dividend','dividend_totals','yield_ttm','three_year_yield_median','not_st','liquidity_pass','is_hs300','industry')
    missing=[k for k in required if facts.get(k) is None]
    if missing:return {'state':'UNKNOWN','missing':missing,'action':'WAIT_DATA'}
    # 2026-11-24 用户授权的交叉验证：provider 的 TTM 是按除权日滚动 365 天，
    # 半年度分红跨窗口时会把真实票息压掉一半。两个口径差超过阈值时既不建首批，
    # 也不累计低息天数——那个数字是窗口边界造成的，不是基本面。
    cross=facts.get('yield_cross') or {}
    if cross.get('state')=='DIVERGENT':
        return {'state':'UNKNOWN','action':'WAIT_YIELD_CROSS','low_days':None,
                'yield_cross':{k:cross.get(k) for k in ('ttm_window_pct','forward_pct','gap_pp','provider_pct')}}
    totals=facts['dividend_totals'];cut=len(totals)>=3 and totals[-2]<totals[-3]*.85 and totals[-1]<totals[-2]*.85
    if not facts['not_st'] or facts['years_dividend']<5 or cut or not facts['liquidity_pass'] or not facts['is_hs300']:
        return {'state':'FAIL','action':'EXIT_OR_REJECT'}
    history=[x for x in yields if x['date']<=day]
    streak=0
    # Consecutive observed sessions only. Gaps make the counter uncertain.
    for d in reversed([d for d in calendar if d<=day]):
        match=next((x for x in reversed(history) if x['date']==d),None)
        if match is None:return {'state':'UNKNOWN','action':'WAIT_YIELD_HISTORY','confirmed_low_days':streak}
        if match['yield_ttm']>=2.5:break
        streak+=1
    if streak>=40:return {'state':'PASS','action':'EXIT','low_days':streak}
    if streak>=20:return {'state':'PASS','action':'HALVE','low_days':streak}
    passes=facts['yield_ttm']>=MIN_YIELD and facts['yield_ttm']>=facts['three_year_yield_median']
    action='WAIT'
    if passes:action='HOLD_FULL' if second_fill else 'SECOND_5_PERCENT' if first_fill and elapsed(first_fill,day,calendar)>=20 else 'FIRST_5_PERCENT' if not first_fill else 'WAIT_SECOND'
    return {'state':'PASS','action':action,'low_days':streak}


def income_exits(items, facts, yields, day, calendar, held=(), p=None):
    """Split the income roster into keep / exit on facts, never on price.

    A member that fails its own required items leaves the roster (2026-11-23 request:
    FAIL must produce an event, not just a label). Held positions never leave silently:
    the roster keeps them and the exit becomes a position decision, because selling is
    not a pool edit.
    """
    keep, removed = [], []
    for item in items:
        code = item['code']
        source = (facts.get(code) or {}).get('income')
        if not source or not source.get('source') or not source.get('asof'):
            keep.append(item); continue
        if source['asof'] > day:
            keep.append(item); continue
        if p and elapsed(source['asof'], day, calendar) > p['fact_expiry_sessions']:
            keep.append(item); continue
        res = income_check(source['facts'], yields, day, calendar, None)
        if res['state'] != 'FAIL':
            keep.append(item); continue
        if code in held:
            item = {**item, 'income_exit_required': {'state': 'FAIL', 'needs_position_decision': True, 'on': day}}
            keep.append(item); continue
        removed.append({**item, 'from': 'income', 'to': 'rejected', 'bucket': 'rejected',
                        'eligibility_state': 'FAIL', 'exit_reason': 'INCOME_FAIL',
                        'income_fail_on': day, 'action': 'EXIT_OR_REJECT'})
    return keep, removed
