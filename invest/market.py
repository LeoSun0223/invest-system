"""Preserve provider fields; never silently turn unknown trading data into zero."""
import math
from datetime import date
from pathlib import Path
from .io import read_json, digest, atomic_json

def normalize(bar):
    b = dict(bar)
    b['date'] = str(b['date'])[:10]; date.fromisoformat(b['date'])
    b['close'] = b.get('close') if b.get('close') is not None else b.get('last')
    if b['close'] is None: raise ValueError('missing close')
    for key in ('open','high','low','close','volume','amount','exchange'):
        if b.get(key) is not None:
            x = float(b[key])
            if not math.isfinite(x) or x < 0: raise ValueError(f'invalid {key}')
            b[key] = x if isinstance(b[key],str) else b[key]
    if b['close'] <= 0: raise ValueError('nonpositive close')
    if all(b.get(k) is not None for k in ('open','high','low')):
        if not b['low'] <= min(b['open'], b['close']) <= max(b['open'], b['close']) <= b['high']:
            raise ValueError(f'OHLC inconsistent {b["date"]}')
    if 'last' in b: b['last'] = b['close']
    return b

def rows_of(data):
    if isinstance(data, list): return data
    for key in ('rows','bars','nodes','data'):
        if isinstance(data.get(key), list): return data[key]
    raise ValueError('unknown bar container')

def load(path, asof=None):
    if not Path(path).exists(): return []
    bars = [normalize(b) for b in rows_of(read_json(path))]
    if len({b['date'] for b in bars}) != len(bars): raise ValueError(f'duplicate dates {path}')
    return sorted((b for b in bars if asof is None or b['date'] <= asof), key=lambda b:b['date'])

def merge(bars, incoming, source=None, allow_rebase=False):
    old = {b['date']:normalize(b) for b in bars}
    inc = [normalize(b) for b in incoming]
    if len({b['date'] for b in inc}) != len(inc): raise ValueError('duplicate incoming date')
    ratios = [b['close']/old[b['date']]['close'] for b in inc if b['date'] in old]
    # Repeated proportional historical price revisions are a qfq vintage change.
    if len(ratios) >= 2 and all(abs(r-1) > .0001 for r in ratios) and max(ratios)-min(ratios) < .001:
        if not allow_rebase: raise ValueError('QFQ_REBASE: replace complete vintage explicitly; no partial splice')
        if not set(old).issubset({b['date'] for b in inc}): raise ValueError('rebase needs complete history')
    for b in inc:
        prior = old.get(b['date'], {})
        new = {**prior, **{k:v for k,v in b.items() if v is not None}}
        if source and any(prior.get(k) != v for k,v in new.items() if k != '_source'):
            new['_source'] = source
        old[b['date']] = new
    return sorted(old.values(), key=lambda b:b['date'])

def save(path, bars):
    path = Path(path)
    old = read_json(path) if path.exists() else {}
    original_rows=rows_of(old) if old else []
    use_last=bool(original_rows and 'last' in original_rows[0] and 'close' not in original_rows[0])
    if use_last:
        bars=[{**{k:v for k,v in b.items() if k!='close'},'last':b['close']} for b in bars]
    if isinstance(old, dict):
        for k in ('rows','bars','data','nodes'): old.pop(k, None)
        old['rows'] = bars
    else: old = bars
    atomic_json(path, old, indent=None)

def liquidity(bars, n=20, minimum=50_000_000):
    win = bars[-n:]
    coverage = sum(b.get('amount') is not None for b in win)
    if len(win) != n or coverage != n: return {'state':'UNKNOWN', 'coverage':coverage, 'required':n, 'mean':None}
    avg = sum(b['amount'] for b in win)/n
    return {'state':'PASS' if avg >= minimum else 'FAIL', 'coverage':coverage,'required':n,'mean':avg}

def require_fresh(bars, asof):
    if not bars or bars[-1]['date'] != asof: raise ValueError(f'stale or missing bar for {asof}')

def provider_batches(data):
    """Decode local Westock envelopes and normalized snapshots without printing raw data."""
    if isinstance(data, dict):
        if 'symbol' in data and isinstance(data.get('data'), dict) and 'nodes' in data['data']:
            yield data['symbol'], data['data']['nodes']; return
        if 'code' in data and ('bars' in data or 'rows' in data):
            yield data['code'], data.get('bars', data.get('rows')); return
        for key in ('data','result','content'):
            if isinstance(data.get(key), (dict,list)): yield from provider_batches(data[key])
    elif isinstance(data, list):
        for item in data: yield from provider_batches(item)
