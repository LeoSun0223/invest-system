#!/usr/bin/env python3
"""Compatibility entry. Shared v2 scanner; dated snapshots never fall forward."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from invest.market import load as _load, merge
from invest.signals import sma,status_of,judge
from invest.io import ROOT
DAILY=str(ROOT/'backtest/daily')
def load_daily(code):return _load(Path(DAILY)/(code+'.json'))
def main():
    from invest.__main__ import main as cli
    return cli(['scan']+sys.argv[1:])
if __name__=='__main__':sys.exit(main())
