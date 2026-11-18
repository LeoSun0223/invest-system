import unittest
import tempfile
import json
from pathlib import Path
from copy import deepcopy

from invest.calendar import after,sessions
from test_invariants import pin_policy
from invest.policy import load_policy
from invest.risk import income_size,income_concentration,income_build_origin,instrument


class IncomeGraceTests(unittest.TestCase):
    def setUp(self):
        self.p=load_policy('1.9.1');self.old=load_policy('1.9.0')
        self.cal=sessions();self.start='2026-11-16'
        self.bank={'code':'sh600000','strategy':'income','theme':'银行',
                   'market_value':5000,'shares':500,'cost':10,'price':10,
                   'entry_date':self.start,'stop_loss':0}

    def order(self,holdings=(),day=None,code='sh600000',industry='银行',**kw):
        return income_size(code,industry,10,list(holdings),kw.pop('cash',100000),100000,
                           kw.pop('p',self.p),instrument(code),day=day or self.start,
                           calendar=self.cal,**kw)

    def test_first_tranche_is_allowed_without_starting_a_clock_on_preview(self):
        before=deepcopy(self.p);r=self.order()
        self.assertEqual(r['shares'],500);self.assertEqual(r['amount'],5000)
        self.assertEqual(r['position_pct'],5);self.assertTrue(r['waiver_applied'])
        self.assertEqual(r['concentration']['state'],'NOT_STARTED')
        self.assertIsNone(r['concentration']['build_start']);self.assertEqual(before,self.p)
        self.assertEqual(r,self.order())

    def test_old_snapshot_still_refuses_a_concentrated_first_purchase(self):
        r=self.order(p=self.old)
        self.assertEqual(r['shares'],0);self.assertFalse(r['waiver_applied'])

    def test_window_ends_at_twentieth_trading_session_not_calendar_day(self):
        day19=after(self.start,19,self.cal);day20=after(self.start,20,self.cal)
        active=income_concentration([self.bank],self.p,day19,self.cal)
        expired=income_concentration([self.bank],self.p,day20,self.cal)
        self.assertEqual(active['state'],'ACTIVE');self.assertFalse(active['requires_rebalance'])
        self.assertEqual(expired['state'],'EXPIRED');self.assertTrue(expired['requires_rebalance'])
        self.assertEqual(expired['expires_on'],day20)
        self.assertEqual(income_concentration([self.bank],self.p,'2026-11-23',self.cal)['elapsed_sessions'],5)

    def test_overweight_industry_cannot_be_added_to_even_during_grace(self):
        r=self.order([self.bank],day=after(self.start,1,self.cal),code='sh601009')
        self.assertEqual(r['shares'],0)
        self.assertIn('INCOME_OVERWEIGHT_INDUSTRY_NO_ADDS',r['reasons'])

    def test_other_industry_can_diversify_during_and_after_window(self):
        for day in [after(self.start,1,self.cal),after(self.start,20,self.cal)]:
            r=self.order([self.bank],day=day,code='sh600900',industry='公用事业')
            self.assertGreater(r['shares'],0);self.assertLessEqual(r['amount'],5000)
        expired=self.order([self.bank],day=after(self.start,20,self.cal))
        self.assertEqual(expired['shares'],0)

    def test_empty_book_and_later_dates_do_not_reset_confirmed_start(self):
        r=self.order(day=after(self.start,21,self.cal),build_start=self.start)
        self.assertEqual(r['shares'],0);self.assertEqual(r['concentration']['state'],'EXPIRED')
        delayed=income_concentration([self.bank],self.p,after(self.start,21,self.cal),self.cal,
                                     build_start=after(self.start,19,self.cal))
        self.assertEqual(delayed['build_start'],self.start);self.assertFalse(delayed['waiver_eligible'])

    def test_closed_income_cards_keep_account_origin_and_real_ready_do_not_count(self):
        cards=[{'strategy':'income','account_id':'real','status':'OPEN','fill_date':'2026-11-06'},
               {'strategy':'income','status':'READY','fill_date':'2026-11-09'},
               {'strategy':'income','account_id':'paper','status':'CLOSED','fill_date':self.start}]
        self.assertEqual(income_build_origin([],cards),self.start)
        self.assertIsNone(income_build_origin([],cards[:2]))

    def test_unknown_start_or_calendar_cannot_create_unbounded_waiver(self):
        unknown={k:v for k,v in self.bank.items() if k!='entry_date'}
        r=self.order([unknown]);self.assertEqual(r['shares'],0)
        self.assertEqual(r['concentration']['state'],'UNKNOWN')
        r=income_size('sh600000','银行',10,[],100000,100000,self.p,instrument('sh600000'))
        self.assertEqual(r['shares'],0);self.assertFalse(r['waiver_applied'])
        short=income_concentration([],self.p,self.start,[self.start])
        self.assertEqual(short['state'],'UNKNOWN')

    def test_existing_caps_cash_and_unknown_industry_still_bind(self):
        self.assertEqual(self.order(cash=10000)['shares'],0)
        self.assertEqual(self.order(industry='UNKNOWN')['shares'],0)
        holdings=[{**self.bank,'code':'x','theme':'家电','market_value':15000},
                  {**self.bank,'code':'y','theme':'公用事业','market_value':15000}]
        self.assertEqual(self.order(holdings)['shares'],0)

    def test_permission_does_not_apply_before_effective_day_or_to_older_start(self):
        self.assertEqual(self.order(day='2026-11-13')['shares'],0)
        old={**self.bank,'entry_date':'2026-11-13'}
        r=income_concentration([old],self.p,self.start,self.cal)
        self.assertEqual(r['state'],'BEFORE_POLICY');self.assertFalse(r['waiver_eligible'])

    def test_expired_concentration_is_visible_in_daily_price_table(self):
        from invest.io import ROOT,atomic_json
        from invest.report import levels
        from unittest.mock import patch
        day=after(self.start,20,self.cal)
        guard=income_concentration([self.bank],self.p,day,self.cal)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            atomic_json(root/'state.json',{'updated':day,'meta':{'cash':100000,'total_capital':100000,
                        'income_concentration':guard},'holdings':[],'core':[],'theme':[],'inbox':[]})
            atomic_json(root/'backtest/snap'/day/'signals-v2.json',{'date':day,'rows':[]})
            with patch('invest.report.load_policy',return_value=self.p):text=levels(day,root)
            self.assertIn('收息同业超限待调仓',text);self.assertIn('银行',text)
            self.assertIn(day,text)

    def test_daily_preview_keeps_clock_unstarted_and_maintenance_still_blocks_apply(self):
        from invest.io import ROOT,atomic_json,read_json
        from invest.runner import make_plan,apply_plan
        from test_invariants import bar
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'policies').mkdir()
            for path in (ROOT/'policies').glob('*.json'):
                (root/'policies'/path.name).write_bytes(path.read_bytes())
            pin_policy(root,'1.9.1')
            ds=[d for d in self.cal if '2026-07-01'<=d<=self.start]
            for code in ['sh600000','sh510300']:
                atomic_json(root/'backtest/daily'/f'{code}.json',[bar(d,10) for d in ds])
            atomic_json(root/'data/calendar.json',{'sessions':self.cal})
            atomic_json(root/'data/universe.json',{'active_codes':['sh600000']})
            atomic_json(root/'data/instruments.json',{'sh600000':{**instrument('sh600000'),'theme':'银行','name':'fixture'}})
            facts={'years_dividend':5,'dividend_totals':[10,10,10],'yield_ttm':4,
                   'three_year_yield_median':3.5,'not_st':True,'liquidity_pass':True,
                   'is_hs300':True,'industry':'银行'}
            atomic_json(root/'data/facts.json',{'sh600000':{'income':{'source':'fixture',
                        'asof':self.start,'facts':facts}}})
            (root/'ledger').mkdir()
            (root/'ledger/income.jsonl').write_text('{"code":"sh600000","date":"2026-11-16","yield_ttm":4}\n')
            atomic_json(root/'state.json',{'updated':'2026-11-13','rule_version':'1.8.1',
                        'meta':{'cash':100000,'total_capital':100000},'holdings':[],
                        'core':[],'theme':[],'inbox':[],'income':[{'code':'sh600000'}],'rejected':[]})
            atomic_json(root/'maintenance.json',{'allow_writes':False})
            before=(root/'state.json').read_bytes()
            plan=make_plan(self.start,root);again=make_plan(self.start,root)
            preview=plan['state']['income'][0]['income_eligibility']['order_preview']
            self.assertTrue(preview['waiver_applied']);self.assertGreater(preview['shares'],0)
            self.assertNotIn('income_build_start_date',plan['state']['meta'])
            self.assertEqual(plan,again);self.assertEqual(before,(root/'state.json').read_bytes())
            with self.assertRaisesRegex(ValueError,'maintenance'):apply_plan(plan,root)
            # A subsequent confirmed fill starts the clock and must not be offered
            # another "first" tranche just because the candidate cache lacked dates.
            state=read_json(root/'state.json')
            state['updated']=self.start
            state['holdings']=[{**self.bank,'card_id':'income-1','shares':500,
                                'cost':10.015,'price':10,'stop_loss':9.2}]
            state['meta'].update(cash=94992.5,total_capital=99992.5)
            atomic_json(root/'state.json',state)
            c={'id':'income-1','code':'sh600000','strategy':'income','status':'OPEN',
               'rule_version':'1.9.1','policy_version':'1.9.1','fill_date':self.start,
               'date':self.start,'fill_price':10.015,'raw_fill_price':10,
               'shares':500,'stop_loss':9.2,'first_trim':12.018,'second_trim':14.021}
            (root/'ledger/trades.jsonl').write_text(json.dumps(c)+'\n')
            following=after(self.start,1,self.cal)
            for code in ['sh600000','sh510300']:
                atomic_json(root/'backtest/daily'/f'{code}.json',[bar(d,10) for d in ds+[following]])
            (root/'ledger/income.jsonl').write_text(json.dumps({'code':'sh600000','date':following,'yield_ttm':4})+'\n')
            subsequent=make_plan(following,root)
            self.assertEqual(subsequent['state']['meta']['income_build_start_date'],self.start)
            self.assertEqual(subsequent['state']['meta']['income_concentration']['elapsed_sessions'],1)
            self.assertEqual(subsequent['state']['income'][0]['income_eligibility']['action'],'WAIT_SECOND')


if __name__=='__main__':unittest.main()
