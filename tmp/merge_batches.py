import json, sys, os

UNIVERSE = json.load(open('data/universe.json'))['active_codes']
BATCHES = json.load(open('tmp/batches.json'))
DATE = sys.argv[1] if len(sys.argv) > 1 else '2026-11-20'

def load_items(path):
    d = json.load(open(path))
    inner = d.get('data', d)
    items = inner.get('data') if isinstance(inner, dict) else inner
    errs = inner.get('errors') if isinstance(inner, dict) else []
    return items, errs

def by_symbol(items):
    out = {}
    if isinstance(items, dict):
        items = [{ 'symbol': k, **(v if isinstance(v, dict) else {'data': v}) } for k, v in items.items()]
    for it in items:
        sym = it.get('symbol') or it.get('code')
        out[sym] = it.get('data', it)
    return out

total_ok = True
merged_all = {}
for i in range(1, 5):
    parts = []
    for g in (1, 2):
        p = f'tmp/batch{i}_g{g}.json'
        if not os.path.exists(p):
            print(f'batch{i} MISSING {p}')
            total_ok = False
            continue
        items, errs = load_items(p)
        m = by_symbol(items)
        print(f'  batch{i}_g{g}: {len(m)} codes, errors={errs if errs else "[]"}')
        parts.append(m)
    if len(parts) != 2:
        continue
    merged = {}
    dup = []
    for m in parts:
        for k, v in m.items():
            if k in merged:
                dup.append(k)
            merged[k] = v
    expected = set(BATCHES[i-1])
    got = set(merged.keys())
    extra = got - expected
    miss = expected - got
    print(f'batch{i}: got={len(got)} expected={len(expected)} set_equal={got==expected} dup_across_agents={len(dup)} extra={sorted(extra)} miss={sorted(miss)}')
    if got != expected or dup:
        total_ok = False
    for k, v in merged.items():
        if k in merged_all:
            print('CROSS-BATCH COLLISION', k)
            total_ok = False
        merged_all[k] = v

print('---')
print('merged unique', len(merged_all), 'universe', len(UNIVERSE), 'set_equal', set(merged_all) == set(UNIVERSE))
if set(merged_all) != set(UNIVERSE):
    print('extra', sorted(set(merged_all) - set(UNIVERSE))[:10])
    print('missing', sorted(set(UNIVERSE) - set(merged_all))[:10])
    total_ok = False

# 当日 bar / 字段完整性
no_bar, no_amount, no_exch, short = [], [], [], []
for k, v in merged_all.items():
    nodes = v.get('nodes') or []
    if len(nodes) != 25:
        short.append((k, len(nodes)))
    d0 = next((n for n in nodes if n.get('date') == DATE), None)
    if not d0:
        no_bar.append(k)
        continue
    if not d0.get('amount'):
        no_amount.append(k)
    if not d0.get('exchange'):
        no_exch.append(k)
print('no_bar', len(no_bar), no_bar[:5])
print(f'{DATE} amount missing', len(no_amount), no_amount[:5])
print(f'{DATE} exchange missing', len(no_exch), no_exch[:5])
print('nodes != 25', len(short), short[:5])
# 20 根窗口 amount 覆盖
win_missing = []
for k, v in merged_all.items():
    nodes = (v.get('nodes') or [])[:20]
    if len(nodes) < 20 or any(not n.get('amount') for n in nodes):
        win_missing.append((k, sum(1 for n in nodes if n.get('amount'))))
print('20-window amount incomplete', len(win_missing), win_missing[:5])

json.dump(merged_all, open('tmp/merged_%s.json' % DATE.replace('-', ''), 'w'), ensure_ascii=False)
print('TOTAL_OK' if total_ok else 'TOTAL_FAIL')
