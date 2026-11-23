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

def f19(rows,asof,basis='cumulative',scoring='legacy'):
    """Legacy scoring prices a sign flip as acceleration: +117% against -50% scores 8.

    `same_sign_accel_v2` (v1.9.3, 2026-11-25) only credits acceleration when the prior
    period was not negative, because a growth rate measured off a negative base is not
    comparable to one measured off a positive base. Everything else is unchanged.
    """
    if scoring not in ('legacy','same_sign_accel_v2'):raise ValueError('unknown f19 scoring '+str(scoring))
    cur,prev=report_pair(rows,asof)
    if not cur:return None,None
    fields=('TORGrowRate','NPParentCompanyYOY','ROETTM') if basis=='cumulative' else ('TORGrowRate_Q','NPParentCompanyYOY_Q','ROETTM') if basis=='quarterly' else None
    if fields is None:raise ValueError('explicit basis required')
    rev,npg,roe=(num(cur.get(k)) for k in fields)
    prior=num(prev.get(fields[1])) if prev else None
    if None in (rev,npg,roe,prior):return None,npg
    accel=npg>0 and npg>prior and (scoring=='legacy' or prior>=0)
    score=(6 if rev>0 else 0)+(8 if accel else 0)+(5 if roe>8 else 0)
    return score,npg
