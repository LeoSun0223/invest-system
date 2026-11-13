"""Explicit staging -> validated publication; empty sources never replace assets."""
from pathlib import Path
from .io import ROOT,read_json,atomic_json,digest,lock,assert_writable
from .market import provider_batches,normalize,load,merge,save

def stage(source,day,codes,out):
    data=read_json(source);found={}
    for code,rows in provider_batches(data):
        if code in found:raise ValueError('duplicate source symbol')
        if not rows:raise ValueError('empty symbol response')
        bars=[normalize(b) for b in rows]
        if not any(b['date']==day for b in bars):raise ValueError('missing requested date '+code)
        found[code]=bars
    if set(found)!=set(codes):raise ValueError(f'source coverage mismatch: expected {len(codes)}, got {len(found)}')
    for bars in found.values():
        for b in bars:
            if any(b.get(k) is None for k in ('open','high','low','volume','amount')):raise ValueError('incomplete OHLCV/amount')
    packet={'date':day,'source_sha256':digest(Path(source).read_bytes()),'codes':sorted(codes),'bars':found}
    atomic_json(out,packet);return {'symbols':len(found),'sha256':digest(packet)}

def publish(packet_path,root=ROOT):
    assert_writable(root);packet=read_json(packet_path)
    if not packet.get('bars') or set(packet['bars'])!=set(packet['codes']):raise ValueError('invalid stage')
    staged={}
    for code,bars in packet['bars'].items():
        if not bars:raise ValueError('empty staged symbol')
        staged[code]=merge(load(root/'backtest/daily'/f'{code}.json'),bars,packet['source_sha256'])
    with lock(root/'data/.ingest.lock'):
        journal=root/'data/ingest-runs'/f'{digest(packet)}.json'
        atomic_json(journal,{'status':'prepared','packet':str(packet_path),'sha256':digest(packet),'codes':packet['codes']})
        for code,bars in staged.items():save(root/'backtest/daily'/f'{code}.json',bars)
        atomic_json(journal,{'status':'committed','packet':str(packet_path),'sha256':digest(packet),'codes':packet['codes']})
    return {'published':len(staged)}
