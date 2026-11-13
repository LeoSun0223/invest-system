"""Recover only missing amount/turnover fields from retained local responses."""
from pathlib import Path
from collections import Counter
from .io import ROOT,read_json,atomic_json,digest
from .market import load,provider_batches,save

def recover_fields(root=ROOT, cache=None, apply=False):
    cache=Path(cache or Path.home()/'.workbuddy/projects/Users-leo-AI-Invest')
    sources=sorted(cache.rglob('*data_kline*.txt'))
    sources+=sorted((root/'backtest/snap').glob('*/kline.json'))
    proposals={};conflicts=[];counts=Counter();provenance={}
    for path in sources:
        try:data=read_json(path)
        except (ValueError,OSError):continue
        source_hash=digest(path.read_bytes())
        for code,bars in provider_batches(data):
            if not (root/'backtest/daily'/f'{code}.json').exists():continue
            if code not in proposals:proposals[code]={b['date']:b for b in load(root/'backtest/daily'/f'{code}.json')}
            for b in bars:
                day=str(b.get('date',''))[:10];old=proposals[code].get(day)
                if not old:continue
                close=b.get('close',b.get('last'))
                # Source and target must describe the same price vintage.
                if close is None or abs(float(close)-old['close'])>max(.00001,old['close']*.00001):
                    if any(old.get(k) is None and b.get(k) is not None for k in ('amount','exchange')):
                        conflicts.append({'code':code,'date':day,'source_hash':source_hash,'reason':'price_vintage_mismatch'})
                    continue
                for key in ('amount','exchange'):
                    value=b.get(key)
                    if old.get(key) is None and value is not None:
                        value=float(value)
                        if value<0:continue
                        old[key]=value;counts[key]+=1
                        provenance[f'{code}/{day}/{key}']={'source':str(path),'sha256':source_hash}
    changed=[]
    for code,bar_map in proposals.items():
        original=load(root/'backtest/daily'/f'{code}.json')
        merged=sorted(bar_map.values(),key=lambda b:b['date'])
        if original!=merged:
            changed.append(code)
            if apply:save(root/'backtest/daily'/f'{code}.json',merged)
    report={'mode':'applied' if apply else 'dry_run','local_sources':len(sources),'api_calls':0,'changed_symbols':len(changed),
            'restored_fields':dict(counts),'conflicts':conflicts,'provenance':provenance}
    if apply:atomic_json(root/'修复/2026-11-14/字段恢复.json',report)
    return {k:v for k,v in report.items() if k not in ('provenance','conflicts') }|{'price_vintage_conflicts':len(conflicts)}
