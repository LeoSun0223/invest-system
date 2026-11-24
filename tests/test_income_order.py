"""v1.9.4：收息首批真建卡 + 质押上界补充来源 + yield 交叉验证。

三条都是 2026-11-24 21:26 用户当场授权的。这里测的是「行为边界」，不是语法：
- 开关关掉时必须一张卡都不出（否则等于偷偷改政策）；
- 开关打开、且 income_size 有合法手数时才出卡，且卡必须带 strategy=income 与止损；
- 质押补充来源只在前十大持股够高、上界低于闸门时才写 0，否则必须留 UNKNOWN；
- yield 两口径差超过阈值时必须 WAIT_YIELD_CROSS，且不能累计低息天数。
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invest.calendar import sessions
from invest.income_cross import compute
from invest.io import ROOT, atomic_json, read_json
from invest.pledge import apply as pledge_apply
from invest.policy import load_policy
from invest.pools import income_check
from invest.risk import instrument
from test_invariants import bar, pin_policy

DAY = '2026-11-16'


def _root(td, policy='1.9.4', income_facts=None):
    r = Path(td)
    (r / 'policies').mkdir()
    for p in (ROOT / 'policies').glob('*.json'):
        (r / 'policies' / p.name).write_bytes(p.read_bytes())
    pin_policy(r, policy)
    ds = [d for d in sessions() if '2026-07-01' <= d <= DAY]
    bs = [bar(d) for d in ds]
    for code in ('sh600000', 'sh510300'):
        atomic_json(r / 'backtest/daily' / f'{code}.json', bs)
    atomic_json(r / 'data/calendar.json', {'sessions': sessions()})
    atomic_json(r / 'data/universe.json', {'active_codes': ['sh600000']})
    atomic_json(r / 'data/instruments.json', {'sh600000': {**instrument('sh600000'), 'theme': '银行', 'name': 'fixture'}})
    facts = income_facts if income_facts is not None else {'years_dividend': 5, 'dividend_totals': [1, 1, 1],
                                                           'yield_ttm': 7.4, 'three_year_yield_median': 6.2,
                                                           'not_st': True, 'liquidity_pass': True,
                                                           'is_hs300': True, 'industry': '银行'}
    atomic_json(r / 'data/facts.json', {'sh600000': {'income': {
        'facts': facts, 'asof': DAY, 'ingested': DAY,
        'source': {'path': 'fixture', 'sha256': 'fixture', 'provider': 'fixture'}}}})
    (r / 'ledger').mkdir()
    (r / 'ledger/trades.jsonl').write_text('')
    (r / 'ledger/income.jsonl').write_text('')
    atomic_json(r / 'state.json', {'updated': DAY, 'rule_version': policy,
                                   'meta': {'cash': 100000, 'total_capital': 100000},
                                   'holdings': [], 'core': [], 'theme': [], 'inbox': [],
                                   'income': [{'code': 'sh600000', 'name': 'fixture'}], 'rejected': [],
                                   'real_account': {'positions': []}})
    return r


class IncomeCardTests(unittest.TestCase):
    def _plan(self, r):
        from invest.runner import make_plan
        with patch('invest.runner.income_check', return_value={'state': 'PASS', 'action': 'FIRST_5_PERCENT'}), \
             patch('invest.risk.income_size', return_value={'shares': 100, 'amount': 1000.0, 'reasons': []}):
            return make_plan(DAY, r)

    def test_switch_off_creates_no_card(self):
        with tempfile.TemporaryDirectory() as td:
            plan = self._plan(_root(td, policy='1.9.3'))
            cards = [e for e in plan['events']['ledger/trades.jsonl'] if e.get('strategy') == 'income']
            self.assertEqual(cards, [])
            # 预览仍然要在，规则没被删掉，只是不落地
            item = plan['state']['income'][0]
            self.assertEqual(item['income_eligibility']['action'], 'FIRST_5_PERCENT')

    def test_switch_on_creates_ready_card_with_stop_and_amount(self):
        with tempfile.TemporaryDirectory() as td:
            plan = self._plan(_root(td, policy='1.9.4'))
            cards = [e for e in plan['events']['ledger/trades.jsonl'] if e.get('strategy') == 'income']
            self.assertEqual(len(cards), 1)
            c = cards[0]
            self.assertEqual(c['status'], 'READY')
            self.assertEqual(c['signal'], 'INCOME')
            self.assertEqual(c['amount'], 1000.0)
            self.assertEqual(c['fill_due'], '2026-11-17')
            p = load_policy('1.9.4', root=Path(td))
            expected = round(100 * (1 + p['cost_buy']) * (1 - p['income_order_stop_pct']), 4)
            self.assertAlmostEqual(c['stop_loss'], expected, places=4)
            self.assertEqual(plan['state']['income'][0]['income_eligibility']['card_id'], c['id'])

    def test_zero_size_blocks_card_and_says_why(self):
        from invest.runner import make_plan
        with tempfile.TemporaryDirectory() as td:
            r = _root(td, policy='1.9.4')
            with patch('invest.runner.income_check', return_value={'state': 'PASS', 'action': 'FIRST_5_PERCENT'}), \
                 patch('invest.risk.income_size', return_value={'shares': 0, 'amount': 0.0, 'reasons': ['INCOME_CAP_OR_INDUSTRY_LIMIT']}):
                plan = make_plan(DAY, r)
            self.assertEqual([e for e in plan['events']['ledger/trades.jsonl'] if e.get('strategy') == 'income'], [])
            blocked = plan['state']['income'][0]['income_eligibility']['card_blocked']
            self.assertIn('INCOME_CAP_OR_INDUSTRY_LIMIT', blocked)

    def test_live_income_card_is_not_duplicated(self):
        with tempfile.TemporaryDirectory() as td:
            r = _root(td, policy='1.9.4')
            existing = {'id': 'I001', 'card_id': 'I001', 'code': 'sh600000', 'status': 'READY',
                        'strategy': 'income', 'bucket': 'income', 'date': DAY, 'fill_due': '2026-11-17',
                        'signal_date': DAY, 'signal_close': 100, 'stop_loss': 92, 'amount': 1000,
                        'theme': '银行', 'fill_price': 100}
            (r / 'ledger/trades.jsonl').write_text(json.dumps(existing) + '\n')
            plan = self._plan(r)
            self.assertEqual([e for e in plan['events']['ledger/trades.jsonl'] if e.get('strategy') == 'income'], [])
            self.assertIn('INCOME_CARD_ALREADY_LIVE', plan['state']['income'][0]['income_eligibility']['card_blocked'])


class IncomeCrossTests(unittest.TestCase):
    def test_window_artifact_is_detected(self):
        # 南京银行真实形态：中期分红除权日 11-25 落在窗口外一天，2025-11-20 那次已滑出
        plans = [{'exDiviDate': '20261125', 'cashDiviRMB': '3.31'},
                 {'exDiviDate': '20260615', 'cashDiviRMB': '2.23'},
                 {'exDiviDate': '20251120', 'cashDiviRMB': '3.06'},
                 {'exDiviDate': '20250623', 'cashDiviRMB': '1.99'}]
        res = compute(plans, 13.50, '2026-11-24')
        self.assertAlmostEqual(res['ttm_window_pct'], 1.65, places=2)
        self.assertAlmostEqual(res['forward_pct'], 4.10, places=2)

    def test_divergent_yield_blocks_action_and_does_not_count_low_days(self):
        ds = [d for d in sessions() if d <= '2026-11-24'][-25:]
        facts = {'years_dividend': 5, 'dividend_totals': [1, 1, 1], 'yield_ttm': 1.65,
                 'three_year_yield_median': 7.23, 'not_st': True, 'liquidity_pass': True,
                 'is_hs300': True, 'industry': '银行',
                 'yield_cross': {'state': 'DIVERGENT', 'gap_pp': 2.45, 'ttm_window_pct': 1.65,
                                 'forward_pct': 4.10, 'provider_pct': 1.65}}
        yields = [{'date': d, 'yield_ttm': 1.6} for d in ds]
        out = income_check(facts, yields, ds[-1], ds)
        self.assertEqual(out['state'], 'UNKNOWN')
        self.assertEqual(out['action'], 'WAIT_YIELD_CROSS')
        self.assertIsNone(out['low_days'])
        facts.pop('yield_cross')
        self.assertEqual(income_check(facts, yields, ds[-1], ds).get('low_days') is not None, True)


class PledgeFallbackTests(unittest.TestCase):
    def _capture(self, td, code, top10, unpledged=True, asof='2026-10-31'):
        r = Path(td)
        (r / 'policies').mkdir(exist_ok=True)
        for p in (ROOT / 'policies').glob('*.json'):
            (r / 'policies' / p.name).write_bytes(p.read_bytes())
        pin_policy(r, '1.9.4')
        atomic_json(r / 'data/facts.json', {code: {}})
        cap = r / 'cap.json'
        cap.write_text(json.dumps({'captured': '2026-11-24', 'source': 'fixture',
                                   'codes': {code: {'top10_pct': top10, 'all_unpledged': unpledged, 'asof': asof}}}, ensure_ascii=False))
        return r, cap

    def test_bound_below_gate_is_written_with_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            r, cap = self._capture(td, 'sh600009', 67.70)
            out = pledge_apply(cap, r)
            self.assertEqual([w['code'] for w in out['written']], ['sh600009'])
            fact = read_json(r / 'data/facts.json')['sh600009']['pledge_pct']
            self.assertEqual(fact['value'], 0.0)
            self.assertEqual(fact['basis'], 'report_top10_bound')
            self.assertIn('32.30', fact['note'])  # 上界写在事实里，不会被当成实测 0

    def test_bound_above_gate_stays_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            r, cap = self._capture(td, 'sh600009', 30.0)
            out = pledge_apply(cap, r)
            self.assertEqual(out['written'], [])
            self.assertNotIn('pledge_pct', read_json(r / 'data/facts.json')['sh600009'])

    def test_pledge_present_in_report_is_not_overwritten_with_zero(self):
        with tempfile.TemporaryDirectory() as td:
            r, cap = self._capture(td, 'sh600009', 67.70, unpledged=False)
            out = pledge_apply(cap, r)
            self.assertEqual(out['written'], [])
            self.assertEqual(out['skipped'][0]['reason'], 'report_does_not_state_unpledged')


if __name__ == '__main__':
    unittest.main()
