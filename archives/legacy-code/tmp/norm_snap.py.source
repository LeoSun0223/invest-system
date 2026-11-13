#!/usr/bin/env python3
"""把 MCP data_kline 的原始结果文件归一化为 backtest/snap/{date}/kline.json（只留当日 bar）。"""
import json, os, sys

TARGET_DATE = sys.argv[1] if len(sys.argv) > 1 else '2026-11-12'
BASE = '/Users/leo/.workbuddy/projects/Users-leo-AI-Invest/fc24c173-ed59-4394-8a59-0bdc3f981544/tool-results'
FILES = sys.argv[2:]

ROOT = '/Users/leo/AI/Invest'

out = {}
errs = []
for f in FILES:
    p = f if os.path.isabs(f) else os.path.join(BASE, f)
    raw = json.load(open(p))
    d = raw.get('data') or {}
    arr = d.get('data') or []
    for it in arr:
        code = it.get('symbol') or it.get('code')
        node = it.get('data') or {}
        nodes = node.get('nodes') or []
        bars = []
        for n in nodes:
            if str(n.get('date'))[:10] == TARGET_DATE:
                bars.append({'date': TARGET_DATE, 'open': n.get('open'), 'high': n.get('high'),
                             'low': n.get('low'), 'close': n.get('last'), 'volume': n.get('volume'),
                             'amount': n.get('amount'), 'exchange': n.get('exchange')})
        if code and bars:
            out[code] = bars
    for e in (d.get('errors') or []):
        errs.append(str(e)[:150])

dst = os.path.join(ROOT, 'backtest', 'snap', TARGET_DATE)
os.makedirs(dst, exist_ok=True)
res = [{'code': c, 'bars': b} for c, b in sorted(out.items())]
json.dump(res, open(os.path.join(dst, 'kline.json'), 'w'), ensure_ascii=False)
print('日期', TARGET_DATE, '| 有当日 bar 的标的', len(res), '| errors', len(errs))
if errs:
    print('错误样例:', errs[:5])
