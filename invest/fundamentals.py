"""Point-in-time F19. Quarterly and cumulative evidence cannot be pooled."""
import math

def num(x):
    try:
        x=float(x);return x if math.isfinite(x) else None
    except (TypeError,ValueError):return None

def report_pair(rows,asof):
    disclosed=[r for r in rows if r.get('InfoPublDate') and r['InfoPublDate'][:10]<=asof and (r.get('EndDate') or r.get('ReportDate'))]
    byperiod={}
    for r in sorted(disclosed,key=lambda r:(r['InfoPublDate'],str(r.get('UpdateTime','')))):
        period=(r.get('EndDate') or r.get('ReportDate'))[:10]
        if period<=asof:
            prior=byperiod.get(period)
            if prior and prior['InfoPublDate']==r['InfoPublDate'] and not r.get('UpdateTime') and not prior.get('UpdateTime'):
                fields=('TORGrowRate','NPParentCompanyYOY','TORGrowRate_Q','NPParentCompanyYOY_Q','ROETTM')
                if any(prior.get(k)!=r.get(k) for k in fields):raise ValueError('ambiguous same-period revision without timestamp')
            byperiod[period]=r
    periods=sorted(byperiod)
    return (byperiod[periods[-1]],byperiod[periods[-2]] if len(periods)>1 else None) if periods else (None,None)

def f19(rows,asof,basis='cumulative'):
    cur,prev=report_pair(rows,asof)
    if not cur:return None,None
    fields=('TORGrowRate','NPParentCompanyYOY','ROETTM') if basis=='cumulative' else ('TORGrowRate_Q','NPParentCompanyYOY_Q','ROETTM') if basis=='quarterly' else None
    if fields is None:raise ValueError('explicit basis required')
    rev,npg,roe=(num(cur.get(k)) for k in fields)
    prior=num(prev.get(fields[1])) if prev else None
    if None in (rev,npg,roe,prior):return None,npg
    score=(6 if rev>0 else 0)+(8 if npg>0 and npg>prior else 0)+(5 if roe>8 else 0)
    return score,npg
