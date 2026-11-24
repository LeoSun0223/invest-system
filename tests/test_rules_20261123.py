"""Regressions for the 2026-11-23 decisions.

1. Theme->core no longer requires same-day A (documentation aligned to behaviour).
2. An income member that fails its own required items leaves the roster with an event;
   held positions are never removed silently.
3. F19 v2 does not price a sign flip as acceleration.
"""
import json
import tempfile
import unittest
from pathlib import Path

from invest.fundamentals import f19
from invest.pools import income_exits
from invest.calendar import sessions
from invest.policy import load_policy
from invest.sync import expected_sets, outbox, watchlist_notes, acknowledge


def rows(cur, prev):
    return [{'EndDate': prev['EndDate'], 'InfoPublDate': prev['InfoPublDate'], **prev},
            {'EndDate': cur['EndDate'], 'InfoPublDate': cur['InfoPublDate'], **cur}]


POSITIVE_BASE = rows({'EndDate': '2026-09-30', 'InfoPublDate': '2026-10-27', 'TORGrowRate_Q': 2,
                      'NPParentCompanyYOY_Q': 30, 'ROETTM': 10},
                     {'EndDate': '2026-06-30', 'InfoPublDate': '2026-08-20', 'TORGrowRate_Q': 1,
                      'NPParentCompanyYOY_Q': 10, 'ROETTM': 9})
NEGATIVE_BASE = rows({'EndDate': '2026-09-30', 'InfoPublDate': '2026-10-27', 'TORGrowRate_Q': -7.4,
                      'NPParentCompanyYOY_Q': 117.36, 'ROETTM': -92.89},
                     {'EndDate': '2026-06-30', 'InfoPublDate': '2026-08-20', 'TORGrowRate_Q': -3,
                      'NPParentCompanyYOY_Q': -50.40, 'ROETTM': -20})


class F19ScoringTests(unittest.TestCase):
    def test_legacy_still_scores_sign_flip(self):
        score, _ = f19(NEGATIVE_BASE, '2026-11-23', 'quarterly', 'legacy')
        self.assertEqual(score, 8)

    def test_v2_refuses_acceleration_off_negative_base(self):
        score, _ = f19(NEGATIVE_BASE, '2026-11-23', 'quarterly', 'same_sign_accel_v2')
        self.assertEqual(score, 0)

    def test_v2_keeps_genuine_acceleration(self):
        score, _ = f19(POSITIVE_BASE, '2026-11-23', 'quarterly', 'same_sign_accel_v2')
        self.assertEqual(score, 6 + 8 + 5)

    def test_active_policy_carries_the_scoring_flag(self):
        # 断言的是「生效政策带着 v2 口径」，不是某个版本号被冻死；
        # 1.9.3 自身作为历史快照单独钉住，避免以后每加一版就改测试。
        p = load_policy()
        self.assertEqual(p['f19_scoring'], 'same_sign_accel_v2')
        self.assertGreaterEqual(p['effective_from'], '2026-11-24')
        frozen = load_policy('1.9.3')
        self.assertEqual(frozen['effective_from'], '2026-11-24')
        self.assertEqual(frozen['rule_version'], '1.9.3')
        self.assertEqual(frozen['f19_scoring'], 'same_sign_accel_v2')


class IncomeExitTests(unittest.TestCase):
    def facts(self, years):
        return {'years_dividend': years, 'dividend_totals': [1.9, 0.75, 1.59], 'yield_ttm': 4.94,
                'three_year_yield_median': 10.47, 'not_st': True, 'liquidity_pass': True,
                'is_hs300': True, 'industry': '交通运输'}

    def wrapper(self, yield_value=4.94, asof='2026-11-23'):
        return {'income': {'facts': {**self.facts(4), 'yield_ttm': yield_value},
                           'asof': asof, 'source': {'path': 'x', 'sha256': 'y'}}}

    def test_fail_leaves_roster_with_event(self):
        cal = sessions()
        keep, gone = income_exits([{'code': 'sh601919', 'name': '中远海控'}],
                                  {'sh601919': self.wrapper()}, [], '2026-11-23', cal, set(), load_policy())
        self.assertEqual(keep, [])
        self.assertEqual([g['code'] for g in gone], ['sh601919'])
        self.assertEqual(gone[0]['exit_reason'], 'INCOME_FAIL')
        self.assertEqual(gone[0]['bucket'], 'rejected')

    def test_held_member_is_flagged_not_removed(self):
        cal = sessions()
        keep, gone = income_exits([{'code': 'sh601919'}], {'sh601919': self.wrapper()},
                                  [], '2026-11-23', cal, {'sh601919'}, load_policy())
        self.assertEqual(gone, [])
        self.assertTrue(keep[0]['income_exit_required']['needs_position_decision'])

    def test_stale_facts_do_not_trigger_an_exit(self):
        cal = sessions()
        keep, gone = income_exits([{'code': 'sh601919'}], {'sh601919': self.wrapper(asof='2026-09-01')},
                                  [], '2026-11-23', cal, set(), load_policy())
        self.assertEqual(gone, [])
        self.assertEqual(len(keep), 1)

    def test_missing_income_facts_stay_as_unknown(self):
        cal = sessions()
        keep, gone = income_exits([{'code': 'sh601919'}], {}, [], '2026-11-23', cal, set(), load_policy())
        self.assertEqual(gone, [])
        self.assertEqual(len(keep), 1)


class IncomePoolIsCandidatesOnlyTests(unittest.TestCase):
    """2026-11-23 用户拍板：收息池只放待买；成交后转持仓组并打「收息」备注。"""

    def state(self, held=False):
        holdings = ([{'code': 'sz000651', 'shares': 100, 'cost': 40.0, 'price': 40.65,
                      'market_value': 4065.0, 'strategy': 'income', 'note': '收息'}] if held else [])
        return {'core': [{'code': 'sh600036'}], 'theme': [], 'inbox': [],
                'income': [{'code': 'sz000651'}, {'code': 'sh601088'}],
                'holdings': holdings, 'real_account': {'positions': []}}

    def test_unheld_member_stays_in_income_group(self):
        self.assertEqual(expected_sets(self.state())['income'], ['sh601088', 'sz000651'])

    def test_held_member_leaves_income_group_and_enters_holdings(self):
        sets = expected_sets(self.state(held=True))
        self.assertEqual(sets['income'], ['sh601088'])
        self.assertEqual(sets['holdings'], ['sz000651'])

    def test_income_holding_carries_watchlist_note(self):
        self.assertEqual(watchlist_notes(self.state(held=True)), {'sz000651': '收息'})
        self.assertEqual(watchlist_notes(self.state()), {})

    def test_outbox_publishes_notes_alongside_sets(self):
        box = outbox(self.state(held=True))
        self.assertIn('notes', box)
        self.assertEqual(box['notes'], {'sz000651': '收息'})

    def test_ack_accepts_remote_after_income_buy_moves_code(self):
        state = self.state(held=True)
        remote = {'core': ['sh600036'], 'theme': [], 'inbox': [],
                  'income': ['sh601088'], 'holdings': ['sz000651'], 'real_holdings': []}
        box = outbox(state, remote)
        self.assertTrue(all(not (v['add'] or v['remove']) for v in box['diff'].values()))
        self.assertEqual(acknowledge(box, remote)['status'], 'verified')


if __name__ == '__main__':
    unittest.main()
