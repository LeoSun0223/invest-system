from datetime import date, timedelta
from .io import ROOT, read_json
from .market import load

def sessions(root=ROOT):
    """Observed benchmark dates plus explicitly verified exchange calendar dates."""
    observed=[b['date'] for b in load(root/'backtest/daily/sh510300.json')]
    path=root/'data/calendar.json'
    extra=read_json(path).get('sessions',[]) if path.exists() else []
    return sorted(set(observed+extra))

def elapsed(start, end, calendar):
    if not start: return None
    if end<start: raise ValueError('date before start')
    return sum(start<d<=end for d in calendar)

def after(start, n, calendar):
    arr=[d for d in calendar if d>start]
    if n<=0 or len(arr)<n: raise ValueError('calendar horizon insufficient')
    return arr[n-1]

def blackout(day, calendar, p, next_disclosure=None, etf=False):
    if etf: return None
    if next_disclosure:
        before=[d for d in calendar if d<next_disclosure][-5:]
        after_days=[d for d in calendar if d>=next_disclosure][:2]
        if day in before+after_days: return 'DISCLOSURE_WINDOW'
    elif int(day[5:7]) in p['blackout_fallback_months']: return 'DISCLOSURE_CALENDAR_FALLBACK'
    month=[d for d in calendar if d[:7]==day[:7]]
    if int(day[5:7]) in p['blackout_fallback_months'] and day in month[-5:]: return 'MARKET_REPORT_WINDOW'
    return None
