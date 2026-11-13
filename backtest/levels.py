#!/usr/bin/env python3
"""Read-only compatibility entry using the same card reducer and risk plan."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from invest.io import ROOT,read_json
from invest.ledger import load_cards as _cards
from invest.risk import price_plan as plan
SNAPDIR=str(ROOT/'backtest/snap');TRADES=str(ROOT/'ledger/trades.jsonl')
def latest_signal(date=None):
    if date:
        p=Path(SNAPDIR)/date/'signals-v2.json'
        if not p.exists():p=Path(SNAPDIR)/date/'signals.json'
        if not p.exists():raise FileNotFoundError(p)
    else:
        files=sorted(list(Path(SNAPDIR).glob('*/signals.json'))+list(Path(SNAPDIR).glob('*/signals-v2.json')),key=lambda p:(p.parent.name,p.name=='signals-v2.json'))
        if not files:raise FileNotFoundError('no snapshots')
        p=files[-1]
    return read_json(p)
def load_cards():return _cards(TRADES)
def main():
    from invest.__main__ import main as cli
    return cli(['levels']+sys.argv[1:])
if __name__=='__main__':sys.exit(main())
