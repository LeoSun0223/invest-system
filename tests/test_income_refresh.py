import json
import tempfile
import unittest
from pathlib import Path

from invest.income_refresh import apply


def scaffold(root, pool=('sh601988', 'sz000651')):
    root = Path(root)
    (root / 'ledger').mkdir(parents=True, exist_ok=True)
    (root / 'data').mkdir(exist_ok=True)
    state = {'updated': '2026-11-18',
             'income': [{'code': c, 'name': 'N-' + c} for c in pool]}
    (root / 'state.json').write_text(json.dumps(state), encoding='utf-8')
    facts = {c: {'income': {'asof': '2026-11-17', 'facts': {'yield_ttm': 1.0}}} for c in pool}
    (root / 'data/facts.json').write_text(json.dumps(facts), encoding='utf-8')
    return root


def capture(root, rows):
    p = Path(root) / 'quotes.json'
    p.write_text(json.dumps({'ok': True, 'data': rows}), encoding='utf-8')
    return p


class IncomeRefreshTests(unittest.TestCase):
    def test_appends_one_row_per_pool_member_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as t:
            root = scaffold(t)
            src = capture(root, {'sh601988': {'price': 7.34, 'dividend_ratio_ttm': 3.08},
                                 'sz000651': {'price': 40.75, 'dividend_ratio_ttm': 7.35}})
            first = apply(src, '2026-11-18', root=root)
            self.assertEqual(first['rows_added'], 2)
            rows = [json.loads(l) for l in (root / 'ledger/income.jsonl').read_text().splitlines()]
            self.assertEqual(sorted(r['code'] for r in rows), ['sh601988', 'sz000651'])
            self.assertTrue(all(str(r['code']).startswith(('sh', 'sz')) for r in rows))
            second = apply(src, '2026-11-18', root=root)
            self.assertEqual(second['rows_added'], 0)
            self.assertEqual(len((root / 'ledger/income.jsonl').read_text().splitlines()), 2)

    def test_missing_pool_member_is_an_error_not_a_silent_gap(self):
        with tempfile.TemporaryDirectory() as t:
            root = scaffold(t)
            src = capture(root, {'sh601988': {'price': 7.34, 'dividend_ratio_ttm': 3.08}})
            with self.assertRaises(ValueError) as ctx:
                apply(src, '2026-11-18', root=root)
            self.assertIn('sz000651', str(ctx.exception))

    def test_facts_yield_is_updated_and_median_preserved(self):
        with tempfile.TemporaryDirectory() as t:
            root = scaffold(t)
            facts = json.loads((root / 'data/facts.json').read_text())
            for v in facts.values():
                v['income']['facts']['three_year_yield_median'] = 4.0
            (root / 'data/facts.json').write_text(json.dumps(facts))
            src = capture(root, {'sh601988': {'price': 7.34, 'dividend_ratio_ttm': 3.08},
                                 'sz000651': {'price': 40.75, 'dividend_ratio_ttm': 7.35}})
            apply(src, '2026-11-18', root=root)
            out = json.loads((root / 'data/facts.json').read_text())
            self.assertEqual(out['sh601988']['income']['facts']['yield_ttm'], 3.08)
            self.assertEqual(out['sh601988']['income']['facts']['three_year_yield_median'], 4.0)
            self.assertEqual(out['sh601988']['income']['asof'], '2026-11-18')

    def test_out_of_range_yield_is_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            root = scaffold(t)
            src = capture(root, {'sh601988': {'price': 7.34, 'dividend_ratio_ttm': 320.0},
                                 'sz000651': {'price': 40.75, 'dividend_ratio_ttm': 7.35}})
            with self.assertRaises(ValueError):
                apply(src, '2026-11-18', root=root)


if __name__ == '__main__':
    unittest.main()
