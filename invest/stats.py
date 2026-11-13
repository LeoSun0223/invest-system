"""Inference units are independent dates/windows, never pooled stock observations."""
import math,statistics

def _betacf(a,b,x):
    qab=a+b;qap=a+1;qam=a-1;c=1.;d=1-qab*x/qap
    if abs(d)<1e-300:d=1e-300
    d=1/d;h=d
    for m in range(1,301):
        m2=2*m;aa=m*(b-m)*x/((qam+m2)*(a+m2));d=1+aa*d
        if abs(d)<1e-300:d=1e-300
        c=1+aa/c
        if abs(c)<1e-300:c=1e-300
        d=1/d;h*=d*c;aa=-(a+m)*(qab+m)*x/((a+m2)*(qap+m2));d=1+aa*d
        if abs(d)<1e-300:d=1e-300
        c=1+aa/c
        if abs(c)<1e-300:c=1e-300
        d=1/d;delta=d*c;h*=delta
        if abs(delta-1)<3e-14:return h
    raise ArithmeticError('beta convergence')

def _ibeta(a,b,x):
    if x<=0:return 0.
    if x>=1:return 1.
    bt=math.exp(math.lgamma(a+b)-math.lgamma(a)-math.lgamma(b)+a*math.log(x)+b*math.log1p(-x))
    if x<(a+1)/(a+b+2):return bt*_betacf(a,b,x)/a
    return 1-bt*_betacf(b,a,1-x)/b

def t_cdf(t,df):
    if df<=0:raise ValueError('df must be positive')
    tail=.5*_ibeta(df/2,.5,df/(df+t*t))
    return 1-tail if t>=0 else tail

def bonferroni(n_windows, comparisons, alpha=.05):
    if n_windows<2 or comparisons<1:raise ValueError('invalid test family')
    target=1-alpha/(2*comparisons);lo=0.;hi=1000.
    for _ in range(90):
        mid=(lo+hi)/2
        if t_cdf(mid,n_windows-1)<target:lo=mid
        else:hi=mid
    return (lo+hi)/2

def window_test(series, comparisons):
    """Pass one value per independent window. Overlapping weekly returns are not independent."""
    n=len(series);critical=bonferroni(n,comparisons)
    sd=statistics.stdev(series)
    t=statistics.mean(series)/(sd/math.sqrt(n)) if sd else None
    return {'independent_windows':n,'comparisons':comparisons,'df':n-1,'bonferroni_critical':critical,'t':t,
            'supported':bool(t is not None and abs(t)>critical)}

def binomial_two_sided(wins,n,p=.5):
    if not 0<=wins<=n or not 0<p<1:raise ValueError('invalid binomial input')
    probs=[math.comb(n,k)*p**k*(1-p)**(n-k) for k in range(n+1)]
    threshold=probs[wins]
    return min(1,sum(v for v in probs if v<=threshold*(1+1e-12)))

def extreme_weights(scores, fraction=.2, high=True):
    """Fractional boundary allocation makes ties permutation-invariant."""
    target=len(scores)*fraction
    if not 0<target<=len(scores):raise ValueError('invalid group fraction')
    groups={}
    for code,score in scores.items():groups.setdefault(score,[]).append(code)
    remain=target;out={}
    for score in sorted(groups,reverse=high):
        group=groups[score];mass=min(remain,len(group))
        for code in sorted(group):out[code]=mass/len(group)/target
        remain-=mass
        if remain<=1e-12:break
    return out

def portfolio_metrics(nav, dates=None, periods=252):
    if len(nav)<2:raise ValueError('need NAV series including initial capital')
    returns=[b/a-1 for a,b in zip(nav,nav[1:])];peak=nav[0];dd=0
    for value in nav:peak=max(peak,value);dd=min(dd,value/peak-1)
    annual=statistics.mean(returns)*periods
    years=(__import__('datetime').date.fromisoformat(dates[-1])-__import__('datetime').date.fromisoformat(dates[0])).days/365.25 if dates else len(returns)/periods
    vol=statistics.stdev(returns)*math.sqrt(periods) if len(returns)>1 else None
    return {'total_return':nav[-1]/nav[0]-1,'arithmetic_annual_mean':annual,'cagr':(nav[-1]/nav[0])**(1/years)-1 if years else None,
            'daily_max_drawdown':dd,'annual_volatility':vol,'sharpe_zero_rf':annual/vol if vol else None}

def rebalance_turnover(previous_weights,target_weights):
    """One-way notional traded: initial entry=1, liquidation=1; cost=turnover*side_cost."""
    return sum(abs(target_weights.get(k,0)-previous_weights.get(k,0)) for k in sorted(set(previous_weights)|set(target_weights)))

def drift_weights(weights,returns):
    total=sum(w*(1+returns.get(k,0)) for k,w in weights.items())
    return {k:w*(1+returns.get(k,0))/total for k,w in weights.items()}
