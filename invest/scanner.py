from pathlib import Path
from . import CALCULATOR_VERSION
from .io import ROOT,read_json,atomic_json,digest,assert_writable,lock
from .market import load,merge,provider_batches,require_fresh,save
from .signals import judge
from .calendar import sessions

def scan(day, root=ROOT, snap=None, write_daily=False, out=None):
    with lock(root/'data/.ingest.lock'):
        return _scan(day,root,snap,write_daily,out)

def _scan(day, root=ROOT, snap=None, write_daily=False, out=None):
    manifest=read_json(root/'data/universe.json')
    codes=manifest['active_codes']
    if day not in sessions(root):raise ValueError('unverified or closed exchange date: '+day)
    inc={}
    if snap:
        raw=read_json(snap)
        for c,b in provider_batches(raw):
            if c in inc:raise ValueError('duplicate symbol in increment')
            inc[c]=b
        if not inc:raise ValueError('empty or unsupported source')
    staged={};rows=[];missing=[]
    for code in codes:
        # Merge complete history first, then clip. Never erase future rows in historical replay.
        allbars=load(root/'backtest/daily'/f'{code}.json')
        if code in inc:allbars=merge(allbars,inc[code],source=digest(Path(snap).read_bytes()))
        bars=[b for b in allbars if b['date']<=day]
        try:require_fresh(bars,day)
        except ValueError:missing.append(code);continue
        if len(bars)<60:missing.append(code);continue
        if any(bars[-1].get(k) is None for k in ('open','high','low','close','volume')):
            missing.append(code);continue
        rows.append(judge(code,bars,day));staged[code]=allbars
    # A missing holding or candidate cannot be hidden by a coverage percentage.
    if missing:raise ValueError(f'{len(missing)} stale/missing symbols; no valid snapshot written: '+','.join(missing[:8]))
    result={'date':day,'scanned':len(rows),'no_data':[],'universe_hash':digest(manifest),'calculator_version':CALCULATOR_VERSION,
            'data_hash':digest({c:[b for b in bs if b['date']<=day] for c,bs in staged.items()}),'rows':rows}
    if write_daily:
        assert_writable(root)
        if not snap:raise ValueError('--write-daily needs --snap')
        for c,b in staged.items():save(root/'backtest/daily'/f'{c}.json',b)
    if out:atomic_json(out,result)
    return result
