#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""2026-11-12 收盘流程：更新 state.json（含换池、持仓、收息池、净值重算）。"""
import json, os, copy

ROOT = '/Users/leo/AI/Invest'
st = json.load(open(os.path.join(ROOT, 'state.json')))
sig = json.load(open(os.path.join(ROOT, 'backtest/snap/2026-11-12/signals.json')))
rows = {r['code']: r for r in sig['rows']}

# ---------- 1. 持仓：恒瑞医药成交（100 股） ----------
OPEN_PX = 47.90
FILL = round(OPEN_PX * 1.0015, 4)      # 47.9719
SHARES = 100
AMT = round(FILL * SHARES, 2)          # 4,797.19

st['holdings'] = [h for h in st['holdings'] if h['code'] != 'sh600276']
st['holdings'].append({
    'code': 'sh600276', 'name': '恒瑞医药', 'cost': FILL, 'shares': SHARES,
    'price': rows['sh600276']['close'], 'market_value': round(rows['sh600276']['close'] * SHARES, 2),
    'pnl_pct': round(rows['sh600276']['close'] / FILL - 1, 4),
    'entry_date': '2026-11-12', 'theme': '医药', 'bucket': '医药',
    'thesis': 'A 回踩MA20 缩量确认（量比0.62），F19=19',
    'stop_loss': 45.74, 'stop_loss_basis': 'max(买点47.941×0.92, MA60 47.1515×0.97)',
    'target': 52.34, 'card_id': 'T60027620261111', 'status': '持仓中',
    'holding_days': 0,
    'ma': {'ma20': rows['sh600276']['ma20'], 'ma60': rows['sh600276']['ma60']},
})

# 刷新已有持仓现价
for h in st['holdings']:
    r = rows.get(h['code'])
    if not r:
        continue
    h['price'] = r['close']
    h['market_value'] = round(r['close'] * h['shares'], 2)
    h['pnl_pct'] = round(r['close'] / h['cost'] - 1, 4)
    h['ma'] = {'ma20': r['ma20'], 'ma60': r['ma60']}
    h['weight'] = None  # 下面按净值统一算

# ---------- 2. 净值 ----------
cash = round(85312.94 - AMT, 2)
mv = round(sum(h['market_value'] for h in st['holdings']), 2)
total = round(cash + mv, 2)
cost_total = round(sum(h['cost'] * h['shares'] for h in st['holdings']), 2)
st['meta'].update({
    'updated': '2026-11-12',
    'total_capital': total, 'cash': cash, 'market_value': mv,
    'position_ratio': round(mv / total, 4),
    'cost_total': cost_total,
    'unrealized_pnl': round(mv - cost_total, 2),
    'unrealized_pnl_pct': round(mv / cost_total - 1, 4),
    'snapshot_source': 'data_kline 2026-11-12 收盘',
    'capital_note': '模拟盘净值 %s = 现金 %s + 持仓市值 %s' % (total, cash, mv),
})
for h in st['holdings']:
    h['weight'] = round(h['market_value'] / total, 4)

# ---------- 3. 三池：恒瑞出核心池；4 只新面孔入收件箱 ----------
def refresh(it, keep_pool=True):
    r = rows.get(it['code'])
    if not r:
        return it
    it['status'] = r['status']
    it['close'] = r['close']
    it['ma20'] = r['ma20']
    it['ma60'] = r['ma60']
    it['d20'] = r['d20_pct']
    it['d60'] = round((r['close'] / r['ma60'] - 1) * 100, 2) if r['ma60'] else None
    it['close_days'] = it.get('close_days', 1)
    return it

st['core'] = [refresh(x) for x in st['core'] if x['code'] != 'sh600276']
st['theme'] = [refresh(x) for x in st['theme']]
st['inbox'] = [refresh(x) for x in st['inbox']]

NEW = [
    ('sh600803', '新奥股份', 'A 回踩MA20 缩量确认（量比0.70），F19=11',
     {'rev': 6, 'np': 0, 'roe': 5, 'basis': '2026Q3单季同比',
      'note': '营收Q+5.45 / 净利Q-22.92(负,0分) / ROETTM 18.20'}, 11),
    ('sh601998', '中信银行', 'A 回踩MA20 缩量确认（量比0.79），F19=19',
     {'rev': 6, 'np': 8, 'roe': 5, 'basis': '2026Q3单季同比',
      'note': '营收Q+3.90 / 净利Q+4.60(上季3.15,加速) / ROETTM 8.21'}, 19),
    ('sz300760', '迈瑞医疗', 'A 回踩MA20 缩量确认（量比0.75），F19=11',
     {'rev': 6, 'np': 0, 'roe': 5, 'basis': '2026Q3单季同比',
      'note': '营收Q+2.85 / 净利Q-4.55(负,0分) / ROETTM 18.81'}, 11),
    ('sz300832', '新产业', 'A 回踩MA20 缩量确认（量比0.71），F19=11',
     {'rev': 6, 'np': 0, 'roe': 5, 'basis': '2026Q3单季同比',
      'note': '营收Q+3.03 / 净利Q+20.55(上季27.63,减速,0分) / ROETTM 19.21'}, 11),
]
for code, name, act, detail, f19 in NEW:
    r = rows[code]
    st['inbox'].append({
        'code': code, 'name': name, 'type': '个股', 'status': r['status'],
        'close': r['close'], 'ma20': r['ma20'], 'ma60': r['ma60'],
        'd20': r['d20_pct'], 'd60': round((r['close'] / r['ma60'] - 1) * 100, 2),
        'f19': f19, 'f19_detail': detail, 'action': '不可买（新入池停留期未满）',
        'inbox_first_seen_date': '2026-11-12', 'days_in_pool': 1, 'close_days': 1,
    })

# ---------- 4. 收息池股息率 ----------
DIV = {'sz000651': 7.71, 'sh601009': 4.21, 'sh601988': 3.21,
       'sh600900': 3.38, 'sh601088': 4.11, 'sh601919': 5.16}
res = []
for i in st['income']:
    d = DIV[i['code']]
    i['div_ttm'] = d
    i['income_review_date'] = '2026-11-12'
    i['div_below_25_days'] = 0 if d >= 2.5 else (i.get('div_below_25_days') or 0) + 1
    res.append({'code': i['code'], 'name': i['name'], 'div_ttm': d,
                'verdict': '达标' if d >= 3.3 else '低于3.3%准入线',
                'flag': '' if d >= 2.5 else '计入2.5%计数器'})
st['income_review'] = {'last_date': '2026-11-12', 'data_date': '2026-11-12',
                       'note': '§4.10 每日刷新股息率，计数器 div_below_25_days 维护（≥2.5% 归零）',
                       'result': res}

# ---------- 5. 计数 ----------
st['holding_count'] = len(st['holdings'])
st['pool_counts'] = {'core': len(st['core']), 'theme': len(st['theme']),
                     'inbox': len(st['inbox']), 'income': len(st['income'])}
st['meta']['risk_flags'].update({
    'single_over_limit': [],
    'position_below_min': True,
    'position_below_min_note': '持仓 %d 只 < §6 下限 6 只，建仓期豁免（现金 %.1f%%>50%% 且每日≤2 只推进，§3.3.1）'
                               % (len(st['holdings']), cash / total * 100),
    'stop_loss_never_executed': True,
})

json.dump(st, open(os.path.join(ROOT, 'state.json'), 'w'), ensure_ascii=False, indent=1)

print('恒瑞成交 fill=%s 股数=%d 金额=%s' % (FILL, SHARES, AMT))
print('现金 %.2f  市值 %.2f  净值 %.2f  仓位 %.2f%%  浮亏 %.2f (%.2f%%)'
      % (cash, mv, total, mv / total * 100, mv - cost_total, (mv / cost_total - 1) * 100))
print('三池 %d/%d/%d  收息 %d  持仓 %d'
      % (len(st['core']), len(st['theme']), len(st['inbox']), len(st['income']), len(st['holdings'])))
print('核心池:', [x['name'] for x in st['core']])
