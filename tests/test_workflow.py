import unittest,tempfile,subprocess,sys,json
from pathlib import Path
from unittest.mock import patch
from copy import deepcopy
from invest.research import replay
from invest.policy import load_policy
from invest.risk import instrument
from invest.io import ROOT,atomic_json,append_events,read_jsonl
from invest.scanner import scan
from test_invariants import days,bar,pin_policy

class WorkflowTests(unittest.TestCase):
    def test_legacy_deferred_A_is_in_shadow_and_B_is_not(self):
        from invest.settlement import shadow_cards
        rows=[{'date':'2026-11-12','code':'sh600000','action':'DEFERRED','reason':'A 信号，等待观察期','rule_version':'1.8.1'},
              {'date':'2026-11-12','code':'sh600000','signal':'A','price':100,'stop_loss':90,'rule_version':'1.8.1'},
              {'date':'2026-11-12','code':'sh600001','action':'REJECTED','reason':'B 突破仅诊断','rule_version':'1.8.1'}]
        cards,missing,meta=shadow_cards(rows,lambda c:{'2026-11-13':bar('2026-11-13')},['2026-11-12','2026-11-13'])
        self.assertEqual(meta['formal_A_signals'],1);self.assertEqual(meta['raw_A_rows'],2);self.assertEqual(len(cards),1);self.assertFalse(missing)
    def test_intraday_sale_cannot_fund_same_open_and_refused_symbol_can_return(self):
        ds=days(70);p={**load_policy(),'min_pool_sessions':0,'blackout_fallback_months':[],
                       'position_cap':1,'theme_cap':1,'cash_floor':0,'risk_budget':1,'buffer_factor':1,'max_holdings':10}
        data={c:{d:bar(d) for d in ds} for c in ['sh600000','sh600001']}
        data['sh600000'][ds[64]]=bar(ds[64],100,high=100,low=90)
        registry={c:{**instrument(c),'theme':c} for c in data}
        def synthetic_signal(code,bars,asof=None):
            d=bars[-1]['date'];active=(code=='sh600000' and d==ds[61]) or (code=='sh600001' and d in (ds[63],ds[64]))
            return {'official_signals':['A'] if active else [],'close':100,'ma20':100,'ma60':97,'liquidity':{'state':'PASS'},'d20_pct':0}
        with patch('invest.research.judge',side_effect=synthetic_signal),patch('invest.research.eligibility',return_value={'state':'PASS'}):
            result=replay(data,ds,p,registry,{})
        fills=result['fill_records'];self.assertEqual(len(fills),2)
        b=[c for c in fills if c['code']=='sh600001'];self.assertEqual(b[0]['fill_date'],ds[65])
        self.assertTrue(any(r['date']==ds[64] and r['code']=='sh600001' for r in result['refused_records']))
    def test_scanner_missing_date_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            r=Path(td);atomic_json(r/'data/universe.json',{'active_codes':['x']})
            ds=days(65);atomic_json(r/'data/calendar.json',{'sessions':ds+[days()[65]]})
            atomic_json(r/'backtest/daily/sh510300.json',[bar(d) for d in ds])
            atomic_json(r/'backtest/daily/x.json',[bar(d) for d in ds])
            out=r/'bad.json'
            with self.assertRaises(ValueError):scan(days()[65],r,out=out)
            self.assertFalse(out.exists())
            result=scan(ds[60],r,out=out);self.assertEqual(result['rows'][0]['date'],ds[60])
    def test_torn_append_completes_only_matching_journal_prefix(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'ledger.jsonl';event={'event_id':'e','note':'中文事件'}
            raw=json.dumps(event,ensure_ascii=False).encode();prefix=raw[:-6];p.write_bytes(prefix)
            append_events(p,[event]);self.assertTrue(p.read_bytes().startswith(prefix));self.assertEqual(read_jsonl(p),[event])
            p.write_bytes(b'{"unrelated":')
            with self.assertRaises(ValueError):append_events(p,[event])
    def test_retired_collectors_and_dated_scripts_have_no_import_side_effects(self):
        files=['backtest/L3_collect.py','backtest/fv_collect.py','tmp/apply_20261112.py','tmp/ledger_20261112.py']
        for rel in files:
            code="import runpy; runpy.run_path("+repr(str(ROOT/rel))+")"
            result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,(rel,result.stderr))
    def test_explicit_missing_snapshot_and_malformed_ledger_fail(self):
        result=subprocess.run([sys.executable,str(ROOT/'backtest/levels.py'),'--date','1999-01-01'],capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'bad.jsonl';p.write_text('{bad}\n')
            result=subprocess.run([sys.executable,str(ROOT/'backtest/settle.py'),'--asof','2026-11-13','--trades',str(p),'--dry-run'],capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)
    def test_daily_partial_sale_then_next_run_does_not_duplicate_or_drop_holding(self):
        from invest.runner import make_plan,apply_plan
        from invest.calendar import sessions
        from invest.io import read_json
        with tempfile.TemporaryDirectory() as td:
            r=Path(td);(r/'policies').mkdir()
            for p in (ROOT/'policies').glob('*.json'):(r/'policies'/p.name).write_bytes(p.read_bytes())
            pin_policy(r,'1.9.1')
            ds=[d for d in sessions() if '2026-07-01'<=d<='2026-11-17']
            bs=[bar(d,120 if d>='2026-11-16' else 100,high=121 if d>='2026-11-16' else 100) for d in ds]
            for code in ['sh600000','sh510300']:atomic_json(r/'backtest/daily'/f'{code}.json',bs)
            atomic_json(r/'data/calendar.json',{'sessions':sessions()});atomic_json(r/'data/universe.json',{'active_codes':['sh600000']})
            atomic_json(r/'data/instruments.json',{'sh600000':{**instrument('sh600000'),'theme':'bank','name':'fixture'}})
            atomic_json(r/'data/facts.json',{})
            c={'id':'c','code':'sh600000','status':'OPEN','rule_version':'1.8.1','fill_date':'2026-11-13','fill_price':100.15,'raw_fill_price':100,'shares':600,'stop_loss':90,'first_trim':120.18,'second_trim':140.21,'date':'2026-11-13'}
            (r/'ledger').mkdir();(r/'ledger/trades.jsonl').write_text(json.dumps(c)+'\n')
            s={'updated':'2026-11-13','rule_version':'1.8.1','meta':{'cash':40000,'total_capital':100000},
               'holdings':[{'code':'sh600000','card_id':'c','shares':600,'cost':100.15,'price':100,'market_value':60000,'theme':'bank','stop_loss':90}],
               'core':[],'theme':[],'inbox':[],'income':[],'rejected':[],'real_account':{'positions':[]}}
            atomic_json(r/'state.json',s)
            plan=make_plan('2026-11-16',r);self.assertFalse(plan['requires_reconciliation']);apply_plan(plan,r);apply_plan(plan,r)
            current=read_json(r/'state.json');self.assertEqual(current['holdings'][0]['shares'],400)
            rows=read_jsonl(r/'ledger/trades.jsonl');self.assertEqual(len([x for x in rows if x.get('action')=='SELL']),1)
            second=make_plan('2026-11-17',r);self.assertFalse(second['requires_reconciliation'])
            self.assertEqual(second['state']['holdings'][0]['shares'],400)
            self.assertEqual(second['events']['ledger/trades.jsonl'],[])
    def test_settlement_reads_all_rows_and_appends_correction_on_price_revision(self):
        from invest.settlement import settle
        from invest.io import read_json
        from invest.calendar import sessions
        with tempfile.TemporaryDirectory() as td:
            r=Path(td);(r/'policies').mkdir()
            for p in (ROOT/'policies').glob('*.json'):(r/'policies'/p.name).write_bytes(p.read_bytes())
            pin_policy(r,'1.9.1')
            ds=[d for d in sessions() if '2026-07-01'<=d<='2026-11-16'];bs=[bar(d) for d in ds]
            for code in ['sh600000','sh510300']:atomic_json(r/'backtest/daily'/f'{code}.json',bs)
            atomic_json(r/'data/instruments.json',{'sh600000':instrument('sh600000')})
            c={'id':'c','code':'sh600000','status':'OPEN','rule_version':'1.8.1','fill_date':'2026-11-06','fill_price':100.15,'raw_fill_price':100,'shares':600,'stop_loss':90,'first_trim':120,'second_trim':140,'date':'2026-11-06'}
            (r/'ledger').mkdir();(r/'ledger/trades.jsonl').write_text(json.dumps(c)+'\n')
            first=settle('2026-11-13',r,write=True);self.assertEqual(first['new_rows'],1)
            repeat=settle('2026-11-16',r,write=True);self.assertEqual(repeat['new_rows'],0);self.assertEqual(repeat['summary']['total_effective_rows'],1)
            revised=[bar(b['date'],110) if b['date']=='2026-11-13' else b for b in bs]
            atomic_json(r/'backtest/daily/sh600000.json',revised)
            correction=settle('2026-11-16',r,write=True)
            self.assertEqual(correction['new_rows'],1);self.assertIn('correction_of',correction['rows'][0])
            self.assertEqual(correction['summary']['total_effective_rows'],1);self.assertEqual(len(read_jsonl(r/'ledger/outcomes.jsonl')),2)
    def test_pending_fill_checks_actual_open_lots_cost_and_gap(self):
        from invest.runner import make_plan,apply_plan
        from invest.calendar import sessions
        for opening in (10,11):
            with self.subTest(opening=opening),tempfile.TemporaryDirectory() as td:
                r=Path(td);(r/'policies').mkdir()
                for p in (ROOT/'policies').glob('*.json'):(r/'policies'/p.name).write_bytes(p.read_bytes())
                pin_policy(r,'1.9.1')
                ds=[d for d in sessions() if '2026-07-01'<=d<='2026-11-17']
                bs=[bar(d,10,open=opening if d=='2026-11-17' else 10,high=opening if d=='2026-11-17' else 10) for d in ds]
                for code in ['sh600000','sh510300']:atomic_json(r/'backtest/daily'/f'{code}.json',bs)
                atomic_json(r/'data/calendar.json',{'sessions':sessions()});atomic_json(r/'data/universe.json',{'active_codes':['sh600000']})
                atomic_json(r/'data/instruments.json',{'sh600000':{**instrument('sh600000'),'theme':'bank','name':'fixture'}})
                facts={k:{'value':v,'asof':'2026-11-16','source':'test fixture'} for k,v in [('not_st',True),('not_delisting',True),('f19',19),('pledge_pct',0),('unlock_pct',0),('goodwill_pct',0)]};facts['f19']['basis']='quarterly'
                atomic_json(r/'data/facts.json',{'sh600000':facts})
                c={'id':'c','code':'sh600000','status':'READY','rule_version':'1.9.0','policy_version':'1.9.0','signal_date':'2026-11-16','signal_close':10.02,'date':'2026-11-16','fill_due':'2026-11-17','stop_loss':9.2,'amount':10000,'buffer_factor':1}
                (r/'ledger').mkdir();(r/'ledger/trades.jsonl').write_text(json.dumps(c)+'\n')
                atomic_json(r/'state.json',{'updated':'2026-11-16','rule_version':'1.9.0','meta':{'cash':100000,'total_capital':100000},'holdings':[],'core':[],'theme':[],'inbox':[],'income':[],'rejected':[]})
                plan=make_plan('2026-11-17',r);events=plan['events']['ledger/trades.jsonl']
                if opening==10:
                    self.assertEqual(events[0]['status'],'OPEN');self.assertEqual(events[0]['shares'],900)
                    self.assertAlmostEqual(events[0]['first_trim'],10.015*1.2);self.assertEqual(plan['state']['meta']['cash'],90986.5)
                else:
                    self.assertEqual(events[0]['status'],'VOID');self.assertIn('GAP_VOID',events[0]['reasons']);self.assertEqual(plan['state']['meta']['cash'],100000)
                apply_plan(plan,r);apply_plan(plan,r);self.assertEqual(len(read_jsonl(r/'ledger/trades.jsonl')),2)

if __name__=='__main__':unittest.main()
