import json,unittest,tempfile,shutil
from pathlib import Path
from datetime import date,timedelta
from copy import deepcopy
from invest.io import ROOT,atomic_json,read_json,read_jsonl,append_events,digest,transact
from invest.market import normalize,merge,liquidity,require_fresh,load
from invest.signals import judge
from invest.ledger import fold,initial_card,effective_rows
from invest.policy import load_policy
from invest.engine import Position,simulate,tradable
from invest.risk import instrument,buy_quantity,sell_quantity,size_order,eligibility,exposure
from invest.pools import classify,income_check
from invest.stats import bonferroni,binomial_two_sided,extreme_weights,portfolio_metrics,rebalance_turnover,drift_weights
from invest.fundamentals import f19,report_pair
from invest.sync import outbox,acknowledge
from invest.calendar import elapsed,after,blackout
from invest.ingest import stage

P=load_policy()
def days(n=210):
    d=date(2026,1,1);out=[]
    while len(out)<n:
        if d.weekday()<5:out.append(d.isoformat())
        d+=timedelta(days=1)
    return out

def bar(day,close=100,**kw):
    return {'date':day,'open':close,'high':close,'low':close,'close':close,'volume':100,'amount':100_000_000,**kw}

def card(**kw):
    return {'id':'T1','code':'sh600000','status':'OPEN','rule_version':'1.9.0','policy_version':'1.9.0','fill_date':days()[65],
            'fill_price':100,'raw_fill_price':100/1.0015,'shares':600,'stop_loss':90,'first_trim':120,'second_trim':140,**kw}

class MarketTests(unittest.TestCase):
    def test_missing_volume_never_signal(self):
        ds=days(65);bs=[bar(d,99.9 if i<64 else 100,high=101,low=99,volume=100) for i,d in enumerate(ds)]
        bs[-1]['volume']=None
        self.assertNotIn('A',judge('x',bs)['signals'])
        bs[-1]['volume']=0;self.assertEqual(judge('x',bs)['signals'],[])
    def test_date_isolation_and_stale_failure(self):
        bs=[bar(d,100) for d in days(65)];future=bar(days()[65],1000,volume=1)
        result=judge('x',bs+[future],bs[-1]['date'])
        self.assertEqual(result['close'],100)
        with self.assertRaises(ValueError):judge('x',bs,days()[66])
    def test_same_date_revision_and_null_preservation(self):
        a=bar('2026-01-05',10,amount=100)
        b=bar('2026-01-05',20,amount=None)
        r=merge([a],[b],source='s');self.assertEqual(r[0]['close'],20);self.assertEqual(r[0]['amount'],100)
        self.assertEqual(r,merge(r,[b],source='s'))
    def test_qfq_splice_blocked(self):
        a=[bar(d,10) for d in days(3)];b=[bar(d,20) for d in days(2)]
        with self.assertRaisesRegex(ValueError,'QFQ_REBASE'):merge(a,b)
        with self.assertRaises(ValueError):merge(a,b,allow_rebase=True)
        self.assertEqual(merge(a,[bar(d,20) for d in days(3)],allow_rebase=True)[0]['close'],20)
    def test_liquidity_requires_twenty_values(self):
        bs=[bar(d) for d in days(20)];bs[-1]['amount']=None
        self.assertEqual(liquidity(bs)['state'],'UNKNOWN')
        bs[-1]['amount']=0;self.assertEqual(liquidity(bs)['state'],'PASS')
    def test_bad_ohlc_nonfinite_duplicate(self):
        with self.assertRaises(ValueError):normalize(bar('2026-01-01',low=101))
        with self.assertRaises(ValueError):normalize(bar('2026-01-01',volume=float('nan')))
        with self.assertRaises(ValueError):merge([], [bar('2026-01-01')]*2)
    def test_stage_empty_never_overwrites(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);atomic_json(p/'src.json',{});atomic_json(p/'dst.json',{'valuable':True})
            before=(p/'dst.json').read_bytes()
            with self.assertRaises(ValueError):stage(p/'src.json','2026-01-05',['x'],p/'dst.json')
            self.assertEqual(before,(p/'dst.json').read_bytes())

class LedgerTests(unittest.TestCase):
    def test_id_not_code_and_closed(self):
        rs=[{'id':'old','code':'x','status':'OPEN'},{'id':'new','code':'x','status':'OPEN'},
            {'id':'old','code':'x','status':'VOID'},{'id':'new','code':'x','status':'CLOSED'}]
        c,_=fold(rs);self.assertEqual(c['new']['status'],'CLOSED');self.assertEqual(c['old']['status'],'VOID')
    def test_ref_patch_and_stop_event(self):
        rs=[{'id':'x','code':'a','status':'OPEN','stop_loss':10},{'id':'correction','ref_id':'x','code':'a','status':'CORRECTION','amount':500},
            {'card_id':'x','code':'a','action':'STOP_RAISE','stop_loss':11}]
        c,issues=fold(rs);self.assertEqual(issues,[]);self.assertEqual(c['x']['status'],'OPEN');self.assertEqual(c['x']['stop_loss'],11)
        self.assertEqual(c['x']['amount'],500)
    def test_partial_sale_keeps_card_open(self):
        c,_=fold([{'id':'x','code':'a','status':'OPEN','shares':600},{'id':'x','code':'a','status':'PARTIAL','action':'PARTIAL_SELL','sold_shares':200}])
        self.assertEqual(c['x']['status'],'OPEN');self.assertEqual(c['x']['shares'],600)
    def test_strict_parse_and_idempotence(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'l.jsonl';r={'event_id':'1','value':2}
            self.assertEqual(append_events(p,[r,r]),1);self.assertEqual(append_events(p,[r]),0)
            with self.assertRaises(ValueError):append_events(p,[{'event_id':'1','value':3}])
            with p.open('a') as f:f.write('{bad}\n')
            with self.assertRaises(ValueError):read_jsonl(p)
    def test_correction_replaces_prior_outcome(self):
        a={'event_id':'a','card_id':'x','window':5};b={**a,'event_id':'b','correction_of':'a'}
        effective,dup=effective_rows([a,b],('card_id','window'));self.assertEqual(effective,[b]);self.assertFalse(dup)
    def test_journal_retry_and_stale_plan(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);atomic_json(p/'state.json',{'n':0})
            plan={'run_id':'run1','input_state_hash':digest({'n':0}),'state':{'n':1},'events':{'ledger/test.jsonl':[{'event_id':'1'}]}}
            transact(p,plan);transact(p,plan);self.assertEqual(len(read_jsonl(p/'ledger/test.jsonl')),1)
            plan2={**plan,'run_id':'run2'}
            with self.assertRaises(ValueError):transact(p,plan2)
    def test_crash_rollforward_and_maintenance(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);atomic_json(p/'state.json',{'n':0})
            plan={'run_id':'crash','input_state_hash':digest({'n':0}),'state':{'n':1},'events':{'ledger/x.jsonl':[{'event_id':'e'}]}}
            atomic_json(p/'runs/crash.json',{'status':'prepared','plan':plan});append_events(p/'ledger/x.jsonl',plan['events']['ledger/x.jsonl'])
            transact(p,plan);self.assertEqual(read_json(p/'state.json'),{'n':1});self.assertEqual(len(read_jsonl(p/'ledger/x.jsonl')),1)
            atomic_json(p/'maintenance.json',{})
            with self.assertRaises(ValueError):transact(p,plan)

class ExecutionTests(unittest.TestCase):
    def setUp(self):self.ds=days();self.bs={d:bar(d) for d in self.ds};self.c=card()
    def pos(self,p=None,c=None):return Position(c or self.c,p or P,instrument('sh600000'))
    def walk(self,pos,n=5):
        for d in self.ds[66:66+n]:pos.step(d,self.bs.get(d),[self.bs[x] for x in self.ds if x<=d and x in self.bs])
    def test_intraday_stop_even_recovered_close(self):
        self.bs[self.ds[66]]=bar(self.ds[66],105,open=100,low=89,high=106)
        pos=self.pos();self.walk(pos);self.assertEqual(pos.exit_reason,'STOP');self.assertEqual(pos.events[0]['raw_price'],90)
    def test_gap_stop_uses_open(self):
        self.bs[self.ds[66]]=bar(self.ds[66],89,open=85,low=84,high=89)
        pos=self.pos();self.walk(pos);self.assertEqual(pos.events[0]['raw_price'],85)
    def test_open_above_target_precedes_later_intraday_stop(self):
        self.bs[self.ds[66]]=bar(self.ds[66],100,open=130,high=150,low=89)
        pos=self.pos();self.walk(pos,1)
        self.assertEqual([e['reason'] for e in pos.events],['TP1','STOP'])
        self.assertEqual(pos.events[0]['phase'],'OPEN_CONDITIONAL');self.assertEqual(pos.events[0]['shares'],200)
    def test_close_mode_cannot_backfill_open(self):
        p={**P,'execution_mode':'close_next_open'}
        self.bs[self.ds[66]]=bar(self.ds[66],89,open=100,high=100,low=89)
        self.bs[self.ds[67]]=bar(self.ds[67],83,open=82,low=81,high=83)
        pos=self.pos(p);self.walk(pos);self.assertEqual(pos.events[0]['date'],self.ds[67]);self.assertEqual(pos.events[0]['raw_price'],82)
    def test_locked_limit_stop_pending(self):
        self.bs[self.ds[66]]=bar(self.ds[66],90,limit_down=True)
        self.bs[self.ds[67]]=bar(self.ds[67],81,limit_down=True)
        self.bs[self.ds[68]]=bar(self.ds[68],85,open=84,low=83,high=85)
        pos=self.pos();self.walk(pos);self.assertEqual(pos.events[0]['date'],self.ds[68]);self.assertEqual(pos.events[0]['raw_price'],84)
        self.assertEqual(pos.events[0]['trigger_date'],self.ds[66]);self.assertEqual(pos.events[0]['delay_sessions'],2)
    def test_twenty_day_half_next_open(self):
        pos=self.pos();self.walk(pos,21)
        self.assertEqual(pos.events[0]['reason'],'STAGNATION_20D');self.assertEqual(pos.events[0]['shares'],300)
        self.assertEqual(pos.events[0]['date'],self.ds[86])
    def test_profit_lock_dormant_without_policy_key(self):
        # v1.9.2 没有 profit_lock 键：涨 16% 再跌 10% 不得出现 PROFIT_LOCK
        ds=self.ds
        self.bs[ds[66]]=bar(ds[66],116,open=100,high=117,low=99)
        self.bs[ds[67]]=bar(ds[67],104,open=115,high=116,low=103)
        self.bs[ds[68]]=bar(ds[68],104,open=104,high=105,low=103)
        pos=self.pos();self.walk(pos,4)
        self.assertNotIn('PROFIT_LOCK',[e['reason'] for e in pos.events])

    def test_profit_lock_halves_after_peak_drawdown(self):
        # 带 profit_lock 的配置：峰值收盘 +16% 后回撤超 8%，次日开盘卖一半
        p={**P,'profit_lock':{'peak_pct':.15,'dd':.08,'fraction':.5}}
        ds=self.ds
        self.bs[ds[66]]=bar(ds[66],116,open=100,high=117,low=99)
        self.bs[ds[67]]=bar(ds[67],104,open=115,high=116,low=103)
        self.bs[ds[68]]=bar(ds[68],104,open=105,high=106,low=103)
        pos=self.pos(p);self.walk(pos,4)
        lock=[e for e in pos.events if e['reason']=='PROFIT_LOCK']
        self.assertEqual(len(lock),1);self.assertEqual(lock[0]['shares'],300)
        self.assertEqual(lock[0]['date'],ds[68]);self.assertEqual(lock[0]['phase'],'OPEN')

    def test_missing_day_forty_does_not_skip_exit(self):
        self.bs.pop(self.ds[105]);pos=self.pos();self.walk(pos,43)
        self.assertEqual(pos.exit_reason,'TIME_40D');self.assertEqual(pos.exit_date,self.ds[107])
    def test_stop_change_not_retroactive(self):
        c=card(_events=[{**self.c,'date':self.ds[65]}, {'id':'T1','code':'sh600000','action':'STOP_RAISE','stop_loss':102,'effective_at':self.ds[70]}])
        pos=self.pos(c=c);self.walk(pos,4);self.assertTrue(pos.remaining)
        self.walk_remaining(pos,4,8);self.assertEqual(pos.exit_date,self.ds[71])
    def walk_remaining(self,pos,a,b):
        for d in self.ds[66+a:66+b]:pos.step(d,self.bs[d],[self.bs[x] for x in self.ds if x<=d and x in self.bs])
    def test_actual_close_is_authoritative(self):
        c=card(_events=[{**self.c,'date':self.ds[65]}, {'id':'T1','code':'sh600000','status':'CLOSED','exit_date':self.ds[68],'date':self.ds[68],'exit_price':101,'exit_reason':'MANUAL'}])
        pos=self.pos(c=c);self.walk(pos);self.assertEqual(pos.exit_reason,'MANUAL');self.assertAlmostEqual(pos.cash,600*101*.9985)
    def test_excursions_freeze_after_exit(self):
        self.bs[self.ds[66]]=bar(self.ds[66],100,high=101,low=89)
        self.bs[self.ds[67]]=bar(self.ds[67],200,high=250,low=1)
        pos=self.pos();self.walk(pos);self.assertEqual(pos.mfe,0);self.assertAlmostEqual(pos.mae,-.1)
    def test_true_nav_drawdown_not_entry_trough(self):
        self.bs[self.ds[66]]=bar(self.ds[66],110);self.bs[self.ds[67]]=bar(self.ds[67],105)
        pos=self.pos();self.walk(pos,2);self.assertAlmostEqual(pos.mdd,105/110-1)
    def test_benchmark_entry_uses_same_open(self):
        bench=deepcopy(self.bs);bench[self.ds[65]]=bar(self.ds[65],200,open=100,low=100,high=200)
        r=simulate(self.c,self.ds[:71],self.bs,bench,P,5)[5]
        self.assertAlmostEqual(r['benchmark_ret_pct'],(100/100.15-1)*100)
    def test_stock_t_plus_one_no_entry_day_sell(self):
        pos=self.pos();pos.step(self.ds[65],bar(self.ds[65],100,low=80),[]);self.assertEqual(pos.events,[])
    def test_profitable_forty_day_exemption_and_120_close_decision(self):
        for d in self.ds[66:]:self.bs[d]=bar(d,125)
        pos=self.pos();self.walk(pos,121)
        self.assertTrue(pos.exempt);self.assertEqual(pos.exit_reason,'TIME_120D');self.assertEqual(pos.exit_date,self.ds[186])
    def test_documented_logic_decides_at_close_then_next_open(self):
        self.bs[self.ds[66]]['logic_exit']='FUNDAMENTAL_BREAK'
        self.bs[self.ds[67]]=bar(self.ds[67],95)
        pos=self.pos();self.walk(pos,2)
        self.assertEqual(pos.events[0]['phase'],'OPEN');self.assertEqual(pos.events[0]['date'],self.ds[67])

class RiskAndPolicyTests(unittest.TestCase):
    def test_legal_lots_and_small_trims(self):
        self.assertEqual(buy_quantity(1999,10,instrument('sh688001')),0)
        self.assertEqual(buy_quantity(2010,10,instrument('sh688001')),201)
        self.assertEqual(buy_quantity(1999,10,instrument('sh600000')),100)
        self.assertEqual(sell_quantity(100/3,100,instrument('sh600000')),100)
        self.assertEqual(sell_quantity(100,300,instrument('sh688001')),200)
    def test_posttrade_cash_theme_and_reservations(self):
        cand={'code':'sh600000','theme':'bank','price':10,'stop_loss':9.2}
        held=[{'code':'other','theme':'bank','market_value':29000}]
        result=size_order(cand,held,71000,100000,P,instrument('sh600000'))
        self.assertEqual(result['shares'],100)
        result=size_order(cand,[],15000,100000,P,instrument('sh600000'),reservations=[{'code':'r','theme':'x','amount':5000}])
        self.assertEqual(result['shares'],0)
    def test_unknown_facts_and_basis_never_pass(self):
        g=eligibility({},days()[100],days(),P,{'state':'PASS'})
        self.assertEqual(g['state'],'UNKNOWN')
        from invest.risk import logic_exit
        self.assertEqual(logic_exit({'logic':{'npg':'-10','roe_ttm':'7','source':'fixture','asof':days()[0]}},days()[1]),'FUNDAMENTAL_BREAK')
    def test_core_wait_signal_and_direct_path(self):
        ds=days();row={'price_state':'回踩MA20','official_signals':[]}
        r=classify({'first_seen':ds[0],'bucket':'inbox'},row,ds[2],ds,{'state':'PASS'})
        self.assertEqual(r['bucket'],'core');self.assertFalse(r['can_create_card']);self.assertEqual(r['days_in_pool'],2)
    def test_age_not_calendar_days(self):
        ds=['2026-11-12','2026-11-13','2026-11-16'];self.assertEqual(elapsed(ds[0],ds[2],ds),2)
    def test_no_real_account_exposure_leak(self):
        state={'holdings':[{'code':'p'}],'real_account':{'positions':[{'code':'r'}]}}
        box=outbox(state);self.assertEqual(box['expected']['holdings'],['p']);self.assertEqual(box['expected']['real_holdings'],['r'])
    def test_sync_exact_sets_not_equal_counts(self):
        box={'expected':{'a':['x']}}
        with self.assertRaises(ValueError):acknowledge(box,{'a':['y']})
        self.assertEqual(acknowledge(box,{'a':['x']})['status'],'verified')
    def test_income_unknown_and_two_tranches(self):
        self.assertEqual(income_check({},[],days()[20],days())['state'],'UNKNOWN')
        facts={'years_dividend':5,'dividend_totals':[10,10,10],'yield_ttm':4,'three_year_yield_median':3.5,'not_st':True,'liquidity_pass':True,'is_hs300':True,'industry':'bank'}
        ds=days();y=[{'date':ds[20],'yield_ttm':4}]
        self.assertEqual(income_check(facts,y,ds[20],ds,first_fill=ds[0])['action'],'SECOND_5_PERCENT')
        self.assertEqual(income_check(facts,y,ds[20],ds,first_fill=ds[0],second_fill=ds[20])['action'],'HOLD_FULL')
    def test_unknown_eligibility_does_not_confuse_price_tier_with_permission(self):
        # runtime.md §19：资格 UNKNOWN 只在收件箱观察，不占核心/主题位；价格档位不等于可建卡。
        ds=days();r=classify({'first_seen':ds[0],'bucket':'core','phase_entered':None},{'price_state':'回踩MA20','official_signals':['A']},ds[5],ds,{'state':'UNKNOWN'})
        self.assertEqual(r['bucket'],'inbox');self.assertFalse(r['can_create_card']);self.assertEqual(r['action'],'等待资格事实')
        ok=classify({'first_seen':ds[0],'bucket':'inbox','phase_entered':None},{'price_state':'回踩MA20','official_signals':[]},ds[5],ds,{'state':'PASS'})
        self.assertEqual(ok['bucket'],'core');self.assertFalse(ok['can_create_card']);self.assertEqual(ok['action'],'等待A信号')

class ResearchTests(unittest.TestCase):
    def test_exact_student_and_binomial(self):
        for m,expect in [(8,3.0231),(12,3.1965),(16,3.3181),(32,3.6076)]:self.assertAlmostEqual(bonferroni(23,m),expect,places=4)
        self.assertAlmostEqual(binomial_two_sided(20,30),.0987371467)
    def test_tied_extremes_order_invariant(self):
        a={'z':19,'a':19,'x':0,'y':0};b=dict(reversed(list(a.items())))
        self.assertEqual(extreme_weights(a),extreme_weights(b));self.assertAlmostEqual(extreme_weights(a)['z'],.5)
    def test_latest_report_period_not_publish_row_order(self):
        rows=[{'InfoPublDate':'2026-04-30','EndDate':'2025-12-31','TORGrowRate':-1,'NPParentCompanyYOY':2,'ROETTM':9},
              {'InfoPublDate':'2026-04-30','EndDate':'2026-03-31','TORGrowRate':1,'NPParentCompanyYOY':3,'ROETTM':9}]
        self.assertEqual(f19(rows,'2026-05-01'),(19,3));self.assertEqual(f19(list(reversed(rows)),'2026-05-01'),(19,3))
        self.assertEqual(f19(rows,'2026-04-29'),(None,None));self.assertEqual(f19(rows,'2026-05-01','quarterly'),(None,None))
        conflict=[rows[-1],{**rows[-1],'TORGrowRate':-1}]
        with self.assertRaises(ValueError):report_pair(conflict,'2026-05-01')
    def test_daily_mdd_cagr_and_cost_turnover(self):
        r=portfolio_metrics([100,120,90,110]);self.assertAlmostEqual(r['daily_max_drawdown'],-.25)
        self.assertNotEqual(r['cagr'],r['arithmetic_annual_mean'])
        self.assertEqual(rebalance_turnover({}, {'a':1}),1)
        self.assertEqual(drift_weights({'a':.5,'b':.5},{'a':1,'b':0}),{'a':2/3,'b':1/3})


def pin_policy(root,version):
    """Fixtures replay dates before the newest snapshot; bind the one in force then."""
    idx=json.loads((root/'policies/index.json').read_text());idx['active']=version
    (root/'policies/index.json').write_text(json.dumps(idx,ensure_ascii=False,indent=2))


class IngestClockTests(unittest.TestCase):
    """A fact merged tonight must not decide yesterday's close."""
    def fact(self,**kw):
        return {'logic':{'npg':-6.65,'roe_ttm':5.96,'asof':'2026-10-27','source':{'path':'fixture'},**kw}}
    def test_fact_loaded_after_decision_cannot_sell(self):
        from invest.risk import logic_exit
        f=self.fact(ingested='2026-11-18')
        self.assertIsNone(logic_exit(f,'2026-11-17'))
        self.assertEqual(logic_exit(f,'2026-11-18'),'FUNDAMENTAL_BREAK')
    def test_legacy_fact_without_ingest_falls_back_to_asof(self):
        from invest.risk import logic_exit
        self.assertEqual(logic_exit(self.fact(),'2026-11-16'),'FUNDAMENTAL_BREAK')
    def test_stamp_keeps_earliest_for_unchanged_asof(self):
        from invest.facts import stamp
        prior={'asof':'2026-10-27','ingested':'2026-11-01'}
        self.assertEqual(stamp(prior,'2026-10-27','2026-11-18'),'2026-11-01')
        self.assertEqual(stamp(prior,'2026-10-31','2026-11-18'),'2026-11-18')
        self.assertEqual(stamp(None,'2026-10-27','2026-11-18'),'2026-11-18')

class PoolCapTests(unittest.TestCase):
    """Capacity lives in the policy snapshot, so a date replay uses its own numbers."""
    def test_capacity_is_policy_not_code(self):
        self.assertEqual(load_policy('1.9.2')['pool_caps'],{'core':15,'theme':20,'inbox':30})
        self.assertNotIn('pool_caps',load_policy('1.9.1'))

if __name__=='__main__':unittest.main()
