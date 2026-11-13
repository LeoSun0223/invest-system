#!/usr/bin/env python3
"""Compatibility entry. Default read-only; writing requires --write."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from invest.io import ROOT
from invest.market import load
from invest.ledger import load_cards
from invest.engine import simulate as _simulate
from invest.policy import load_policy
DAILY=str(ROOT/'backtest/daily');WINDOWS=(5,10,20,40,60,80,100,120)
def load_daily(code):return {b['date']:b for b in load(Path(DAILY)/(code+'.json'))}
def calendar():return sorted(load_daily('sh510300'))
def simulate(card,dates,stock,bench,max_window):
    return _simulate(card,dates,stock,bench,load_policy('1.8.1-frozen'),max_window)
def main():
    from invest.__main__ import main as cli
    return cli(['settle']+sys.argv[1:])
if __name__=='__main__':sys.exit(main())
