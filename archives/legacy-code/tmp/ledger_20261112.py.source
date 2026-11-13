#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2026-11-12 账本追加：trades.jsonl（OPENED / READY / CARD_VOID）+ signals.jsonl（全量信号）。"""
import json, os

ROOT = '/Users/leo/AI/Invest'
TS = '2026-11-12T15:35:00+08:00'
RV = '1.8.1'
st = json.load(open(os.path.join(ROOT, 'state.json')))
TOTAL = st['meta']['total_capital']
sig = json.load(open(os.path.join(ROOT, 'backtest/snap/2026-11-12/signals.json')))
rows = {r['code']: r for r in sig['rows']}

trades, signals = [], []

# ---------- A. 恒瑞医药 成交 ----------
trades.append({
    'id': 'T60027620261111', 'ts': TS, 'date': '2026-11-12', 'rule_version': RV,
    'status': 'OPEN', 'action': 'OPENED',
    'code': 'sh600276', 'name': '恒瑞医药',
    'signal_date': '2026-11-11', 'signal_close': 48.22,
    'fill_date': '2026-11-12', 'raw_fill_price': 47.90, 'fill_price': 47.9719,
    'shares': 100, 'amount': 4797.19, 'position_pct': 4.81,
    'gap_void_line': 49.67, 'gap_check': '开盘 47.90 ≤ 49.67，未跳空；非涨停（48.22×1.095=52.80）',
    'stop_loss': 45.74, 'first_trim': 57.53, 'second_trim': 67.12,
    'target_price': 52.34,
    'review_due': '2026-12-10',
    'reentry': False, 'prev_card_id': None, 'rule_break': False, 'late_fill': False,
    'note': '六格目标仓位 6.0%=5,988 元，1 手=100 股受整数手约束只能买 100 股（4,797.19 元 = 4.81%），不足 6%；200 股=9,594 元超 6% 目标故不取',
})

# ---------- B. 两张新卡 ----------
NEW = [
    dict(code='sh600674', name='sh600674', cname='川投能源', buy=17.514, close=17.52,
         stop=16.11, t1=21.02, t2=24.52, tgt=18.92, pos=10.0, gap=18.05,
         thesis='A 回踩MA20 缩量确认（量比0.63，最低17.22触及MA20 17.514后收在17.52/16.50两线之上），F19=19；故回踩不破 MA20 则趋势延续，走出 +20% 减仓位'),
    dict(code='sh601658', name='sh601658', cname='邮储银行', buy=5.616, close=5.62,
         stop=5.24, t1=6.74, t2=7.86, tgt=6.37, pos=10.0, gap=5.79,
         thesis='A 回踩MA20 缩量确认（量比0.74，最低5.57触MA20 5.616后收在5.62/5.40两线之上），F19=6（过线）；故回踩不破则趋势延续，走出 +20% 减仓位'),
]
for _i, n in enumerate(NEW, 1):
    amt = round(TOTAL * n['pos'] / 100, 2)
    cid = 'T' + n['code'][2:] + '20261112'
    trades.append({
        'id': cid, 'ts': TS, 'date': '2026-11-12', 'rule_version': RV,
        'code': n['code'], 'name': n['cname'],
        'status': 'READY', 'action': 'BUY_READY',
        'signal_date': '2026-11-12', 'signal_type': '闸门3-A 回踩确认',
        'buy_point': n['buy'], 'signal_close': n['close'],
        'amount': amt, 'position_pct': n['pos'],
        'stop_loss': n['stop'],
        'stop_loss_basis': 'max(买点%.3f×0.92, MA60×0.97) 两者均低于买点取高者' % n['buy'],
        'first_trim': n['t1'], 'second_trim': n['t2'],
        'target_price': n['tgt'],
        'target_note': '2:1 盈亏比参考位，不参与卖出决策',
        'review_due': '2026-12-11',
        'fill_due': '2026-11-13', 'gap_void_line': n['gap'],
        'reentry': False, 'prev_card_id': None, 'rule_break': False, 'late_fill': False,
        'thesis': n['thesis'],
    })
    signals.append({
        'ts': TS, 'date': '2026-11-12', 'rule_version': RV,
        'code': n['code'], 'name': n['cname'], 'pool': 'core', 'action': 'BUY_READY',
        'price': n['close'], 'stop_loss': n['stop'], 'target': n['t1'],
        'position_pct': n['pos'], 'executed': None,
        'reason': 'A 成立（距MA20 %+.2f%%、量比 %s），四道检查全过；当日 2 个新仓额度第 %d 个'
                  % (rows[n['code']]['d20_pct'], rows[n['code']]['vol_ratio'], _i),
    })

# ---------- C. 两张 v1.8.1 前遗留预备卡作废 ----------
for cid, code, cname, why in [
    ('Tb47bb6a3', 'sh600406', '国电南瑞',
     'v1.8.1 前遗留预备卡（2026-11-07 建，信号基于 11-06 收盘），仅有 stop_loss/amount，'
     '缺 first_trim/second_trim/review_due 三格，按 §3.1「填不出六格 → 不建卡」本不该成立；'
     '2026-11-09 重扫未重发 A 信号，卡片已无对应有效信号，作废'),
    ('Tb1242640', 'sz000333', '美的集团',
     '同上：2026-11-07 遗留预备卡，六格不全（缺 first_trim/second_trim/review_due），'
     '2026-11-09 重扫未重发 A 信号，作废'),
]:
    trades.append({
        'id': cid, 'ts': TS, 'date': '2026-11-12', 'rule_version': RV,
        'status': 'VOID', 'action': 'CARD_VOID',
        'code': code, 'name': cname,
        'reason': why, 'executed': False,
        'note': '只追加作废标记，不删除原行；作废不产生成交，不改现金',
    })

with open(os.path.join(ROOT, 'ledger', 'trades.jsonl'), 'a') as f:
    for r in trades:
        f.write(json.dumps(r, ensure_ascii=False) + '\n')
with open(os.path.join(ROOT, 'ledger', 'signals.jsonl'), 'a') as f:
    for r in signals:
        f.write(json.dumps(r, ensure_ascii=False) + '\n')

# ---------- D. 4 只新面孔：DEFERRED（停留期未满） ----------
DEF = [
    ('sh600803', '新奥股份', 11, 0.95, 'F19=11（营收Q+5.45得6/净利Q-22.92得0/ROETTM18.20得5）；质押19.73%≤50%、无未来解禁'),
    ('sh601998', '中信银行', 19, 0.43, 'F19=19（营收Q+3.90得6/净利Q+4.60较上季3.15加速得8/ROETTM8.21得5）；质押0.17%、无解禁'),
    ('sz300760', '迈瑞医疗', 11, 0.02, 'F19=11（营收Q+2.85得6/净利Q-4.55得0/ROETTM18.81得5）；质押5.54%、无解禁'),
    ('sz300832', '新产业', 11, 1.52, 'F19=11（营收Q+3.03得6/净利Q+20.55较上季27.63减速得0/ROETTM19.21得5）；质押13.56%、无解禁'),
]
extra = []
for code, name, f19, d20, detail in DEF:
    extra.append({
        'ts': TS, 'date': '2026-11-12', 'rule_version': RV,
        'code': code, 'name': name, 'pool': 'new', 'action': 'DEFERRED',
        'price': rows[code]['close'], 'stop_loss': None, 'target': None,
        'position_pct': None, 'executed': False,
        'reason': 'A 成立但为全新面孔，2026-11-12 首次入池，§4.5「新标的入池最少停留 2 个交易日」未满，'
                  '最早 2026-11-16 才可建卡；' + detail,
    })
with open(os.path.join(ROOT, 'ledger', 'signals.jsonl'), 'a') as f:
    for r in extra:
        f.write(json.dumps(r, ensure_ascii=False) + '\n')

print('trades 追加', len(trades), '行：', [t['action'] for t in trades])
print('signals 追加', len(signals) + len(extra), '行')
