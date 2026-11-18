import json,tempfile,unittest
from pathlib import Path
from invest.policy_status import status

def build(root, active, effective_from, state_version, state_updated, cards=()):
    root=Path(root);(root/'policies').mkdir(parents=True,exist_ok=True);(root/'ledger').mkdir(exist_ok=True)
    (root/'policies/index.json').write_text(json.dumps({'active':active,'snapshots':{}}),encoding='utf-8')
    (root/'policies'/f'v{active}.json').write_text(json.dumps({'rule_version':active,'effective_from':effective_from}),encoding='utf-8')
    (root/'state.json').write_text(json.dumps({'rule_version':state_version,'policy_version':state_version,'updated':state_updated}),encoding='utf-8')
    with (root/'ledger/trades.jsonl').open('w',encoding='utf-8') as f:
        for c in cards:
            f.write(json.dumps(c,ensure_ascii=False)+'\n')

class PolicyStatusTests(unittest.TestCase):
    def test_new_policy_before_next_plan_is_pending_not_broken(self):
        with tempfile.TemporaryDirectory() as t:
            build(t,'1.9.2','2026-11-18','1.9.1','2026-11-18')
            r=status(Path(t))
            self.assertEqual(r['sync_state'],'pending_upgrade')
            self.assertTrue(r['ok'])
            self.assertEqual(r['policies_active'],'1.9.2')
            self.assertEqual(r['state_rule_version'],'1.9.1')

    def test_same_version_is_in_sync(self):
        with tempfile.TemporaryDirectory() as t:
            build(t,'1.9.2','2026-11-18','1.9.2','2026-11-18')
            self.assertEqual(status(Path(t))['sync_state'],'in_sync')

    def test_state_predating_policy_is_historical_not_error(self):
        with tempfile.TemporaryDirectory() as t:
            build(t,'1.9.2','2026-11-18','1.9.1','2026-11-17')
            r=status(Path(t))
            self.assertEqual(r['sync_state'],'historical')
            self.assertTrue(r['ok'])

    def test_state_ahead_of_index_is_flagged(self):
        with tempfile.TemporaryDirectory() as t:
            build(t,'1.9.1','2026-11-16','1.9.2','2026-11-18')
            r=status(Path(t))
            self.assertEqual(r['sync_state'],'state_ahead')
            self.assertFalse(r['ok'])

    def test_open_cards_are_listed_with_their_own_policy_snapshot(self):
        cards=[
            {'card_id':'A1','code':'sh600276','status':'OPEN','rule_version':'1.8.1','policy_version':'1.8.1-frozen','fill_date':'2026-11-12'},
            {'card_id':'A2','code':'sh600674','status':'CLOSED','rule_version':'1.8.1','policy_version':'1.8.1-frozen','fill_date':'2026-11-13'},
        ]
        with tempfile.TemporaryDirectory() as t:
            build(t,'1.9.2','2026-11-18','1.9.1','2026-11-18',cards)
            r=status(Path(t))
            self.assertEqual(r['open_card_count'],1)
            self.assertEqual([c['card_id'] for c in r['open_cards']],['A1'])
            # 已持有卡绑旧快照是设计行为，不算缺陷
            self.assertEqual(r['cards_on_older_policy'],['A1'])
            self.assertTrue(r['ok'])

if __name__=='__main__':
    unittest.main()
