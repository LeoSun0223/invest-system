from .market import liquidity, require_fresh

def sma(values, n):
    return sum(values[-n:])/n if len(values)>=n and all(x is not None for x in values[-n:]) else None

def status_of(close, ma20, ma60):
    if ma20 is None or ma60 is None: return '数据不足', None
    d = close/ma20-1
    if close < ma60: return '破MA60',d
    if ma20 <= ma60: return '均线未金叉',d
    if d <= .03: return '回踩MA20',d
    if d <= .07: return '贴近MA20',d
    if d <= .15: return '偏离MA20',d
    return '远离MA20',d

def judge(code, bars, asof=None):
    if asof:
        bars = [b for b in bars if b['date']<=asof]; require_fresh(bars, asof)
    if not bars: raise ValueError('empty bars')
    c = [b['close'] for b in bars]; last = bars[-1]
    m5,m20,m60 = (sma(c,n) for n in (5,20,60))
    st,d = status_of(c[-1],m20,m60)
    volumes = [b.get('volume') for b in bars[-6:]]
    vr = None
    if len(volumes)==6 and all(v is not None and v>0 for v in volumes):
        vr = volumes[-1]/(sum(volumes[:-1])/5)
    warning = 'MA口径异常(>25%)，形态跳过' if m5 and abs(c[-1]/m5-1)>.25 else None
    if last.get('volume') is None: warning = 'UNKNOWN_VOLUME'
    elif last['volume']==0: warning = 'SUSPENDED_OR_ZERO_VOLUME'
    highs = [b.get('high') for b in bars[-61:-1]]
    high60 = max(highs) if len(highs)==60 and all(x is not None for x in highs) else None
    sig = []
    if not warning and None not in (m20,m60,vr):
        up = c[-1]>=m60 and m20>m60
        if up and d<=.03 and last.get('low') is not None and last['low']<=max(m20,m60) and c[-1]>max(m20,m60) and vr<.8:
            sig.append('A')
        if up and high60 and c[-1]>high60 and vr>1.5: sig.append('B')
    return {'code':code,'date':last['date'],'close':c[-1], 'ma5':m5,'ma20':m20,'ma60':m60,
            'd20_pct':None if d is None else d*100, 'ma20_gt_ma60':None if m20 is None or m60 is None else m20>m60,
            'vol_ratio':vr,'high60':high60,'status':st,'price_state':st,'signals':sig,
            'official_signals':[s for s in sig if s=='A'], 'diagnostic_signals':[s for s in sig if s=='B'],
            'warning':warning,'bars':len(bars),'liquidity':liquidity(bars)}
