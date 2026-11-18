import json
import tempfile
import unittest
from pathlib import Path

from invest.selfcheck import run, check_income_gate_ignores_f19


def scaffold(root, state=None,
             prompt=('clause 收息池资格不套F19 第N批只由第2N-1、2N个代理承担 '
                     'python3 -m invest selfcheck python3 -m invest income-refresh')):
    root = Path(root)
    (root / 'automations').mkdir(parents=True, exist_ok=True)
    state = state if state is not None else {'rule_version': '1.9.2'}
    (root / 'state.json').write_text(json.dumps(state), encoding='utf-8')
    p = root / 'automations/daily.md'
    p.write_text(prompt, encoding='utf-8')
    from invest.io import digest
    dep = {'tasks': [{'id': 'x', 'local_prompt': 'automations/daily.md',
                      'local_sha256': digest(p.read_bytes())}]}
    (root / 'automations/deployment.json').write_text(json.dumps(dep), encoding='utf-8')
    return root


def by_name(result, name):
    return next(c for c in result['checks'] if c['check'] == name)


class SelfcheckTests(unittest.TestCase):
    def test_clean_tree_passes(self):
        with tempfile.TemporaryDirectory() as t:
            r = run(scaffold(t))
            self.assertTrue(r['ok'], r)

    def test_deprecated_state_key_fails(self):
        with tempfile.TemporaryDirectory() as t:
            r = run(scaffold(t, state={'rule_version': '1.9.2', 'policy_version': '1.9.1'}))
            self.assertFalse(r['ok'])
            self.assertEqual(by_name(r, 'state_schema')['state'], 'FAIL')

    def test_prompt_edited_without_deployment_update_fails(self):
        with tempfile.TemporaryDirectory() as t:
            root = scaffold(t)
            p = root / 'automations/daily.md'
            p.write_text(p.read_text(encoding='utf-8') + '\nnew line', encoding='utf-8')
            r = run(root)
            self.assertFalse(r['ok'])
            self.assertEqual(by_name(r, 'prompt_hashes')['state'], 'FAIL')

    def test_missing_guard_clause_fails(self):
        with tempfile.TemporaryDirectory() as t:
            r = run(scaffold(t, prompt='收息池资格不套F19 与 python3 -m invest selfcheck 都在，但缺取数分工'))
            self.assertFalse(r['ok'])
            self.assertEqual(by_name(r, 'prompt_clauses')['state'], 'FAIL')

    def test_income_gate_probe_passes_with_failing_f19(self):
        c = check_income_gate_ignores_f19()
        self.assertEqual(c['state'], 'PASS', c)


if __name__ == '__main__':
    unittest.main()
