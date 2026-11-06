#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
L3（中证1000 100 只）采集归集器 · 2026-11-06

用途：MCP 大返回被工具层自动落盘后，本脚本扫描 tool-results、按日期/代码组
重组，写入 raw/。原始 JSON 全程不进主会话。

子命令：
  A       归集段 A：data_technical 落盘 -> raw/L3-{D}-t{1..5}.json（原样保留全部字段）
  B       归集段 B：data_finance  落盘 -> raw/L3-fin-s{1..5}.json
  C       归集段 C：data_quote    落盘 -> raw/L3-{D}-val.json（只取 4 字段）
  D       归集段 D：data_fund_flow 落盘 -> raw/L3-{D}-fg{1..5}.json
  check   段 A 验收（文件数、时点、字段非空率）；全段完成后补防未来函数抽查
  status  打印当前进度

设计要点：
- 段 A 实际按「100 只一次」调用（24 次），不是任务卡原计划的 20 只 × 5 组（120 次）；
  归集后仍拆成 5 组文件，产物与原设计完全一致。原因见 L3_meta.json。
- 同一时点可能有多个落盘文件（20 只试点 + 100 只试点），按代码合并，后扫到的覆盖。
- 幂等：重复执行只覆盖同名输出文件，不累积。
- 所有输出先写 *.tmp 再 os.replace。
"""
import json
import glob
import os
import sys
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(BASE, 'raw')
TOOLROOT = '/Users/leo/.workbuddy/projects/Users-leo-AI-Invest'
# 子代理的工具结果落在 */subagents/<id>/tool-results/ 下，必须一并扫描
TOOLGLOBS = [TOOLROOT + '/*/tool-results/*',
             TOOLROOT + '/*/subagents/*/tool-results/*']

DATES = [
    '2024-11-29', '2024-12-31', '2025-01-27', '2025-02-28', '2025-03-31', '2025-04-30',
    '2025-05-30', '2025-06-30', '2025-07-31', '2025-08-29', '2025-09-30', '2025-10-31',
    '2025-11-28', '2025-12-31', '2026-01-30', '2026-02-27', '2026-03-31', '2026-04-30',
    '2026-05-29', '2026-06-30', '2026-07-31', '2026-08-31', '2026-09-30', '2026-10-30',
]
SIGNAL_DATES = DATES[:23]

GROUPS = {}
for _i in range(1, 6):
    GROUPS[_i] = [c for c in open(os.path.join(BASE, f'codes_s{_i}.txt'), encoding='utf-8').read().strip().split(',') if c]
ALL100 = [c for _i in range(1, 6) for c in GROUPS[_i]]
ALLSET = set(ALL100)  # 过滤掉别的层（L1）落在同一 tool-results 目录里的同日期文件


def load_any(p):
    """兼容两种落盘：纯 JSON、以及 {"content": "<转义JSON>"} 的 render 文件。"""
    try:
        j = json.load(open(p, encoding='utf-8'))
    except Exception:
        return None
    if isinstance(j, dict) and isinstance(j.get('content'), str) and 'data' not in j:
        try:
            j = json.loads(j['content'])
        except Exception:
            return None
    return j


def unwrap(j):
    d = j.get('data', j)
    if isinstance(d, dict) and isinstance(d.get('data'), dict) and 'msg' in d:
        d = d['data']
    return d


def tool_files(kind):
    paths = set()
    for g in TOOLGLOBS:
        paths |= set(glob.glob(g))
    return [p for p in sorted(paths)
            if f'data_{kind}' in os.path.basename(p) and os.path.basename(p).startswith('mcp-westock-mcp-')]


def write_json(path, obj):
    tmp = path + '.tmp'
    json.dump(obj, open(tmp, 'w', encoding='utf-8'), ensure_ascii=False)
    os.replace(tmp, path)


def cmd_A():
    by_date = collections.defaultdict(dict)
    for p in tool_files('technical'):
        j = load_any(p)
        if not j:
            continue
        d = unwrap(j)
        if not isinstance(d, dict):
            continue
        d = {c: v for c, v in d.items() if c in ALLSET}
        if not d:
            continue
        ds = {v.get('date') for v in d.values() if isinstance(v, dict) and v.get('date')}
        if len(ds) != 1:
            print(f'  [skip] 日期不唯一 {os.path.basename(p)[:50]}: {ds}')
            continue
        D = ds.pop()
        if D not in DATES:
            continue
        by_date[D].update(d)
        print(f'  {os.path.basename(p)[:50]}: {len(d)} 只 -> {D}')
    print(f'落盘覆盖 {len(by_date)}/24 个时点')
    missing_dates = [D for D in DATES if D not in by_date]
    if missing_dates:
        print('  !! 缺时点:', missing_dates)
    total = 0
    for D in DATES:
        rows = by_date.get(D, {})
        sizes = []
        for i in range(1, 6):
            grp = {c: rows[c] for c in GROUPS[i] if c in rows}
            write_json(os.path.join(RAW, f'L3-{D}-t{i}.json'), grp)
            sizes.append(len(grp))
            total += len(grp)
        print(f'  {D}: {len(rows):3d}/100 只 -> 5 组 {sizes}')
    print(f'段 A 归集完成：{len(by_date) * 5} 个文件，{total} 条股票记录')


def cmd_B():
    merged = {}
    paths = tool_files('finance')
    # 返回未超限时没有 mcp-* 落盘，只有 chatcmpl-tool-*-render.txt，必须一并扫
    for g in TOOLGLOBS:
        paths += glob.glob(os.path.join(os.path.dirname(g), '*.txt'))
    for p in sorted(set(paths)):
        j = load_any(p)
        if not j:
            continue
        d = unwrap(j)
        if not isinstance(d, dict):
            continue
        n = 0
        for c, rows in d.items():
            if c not in ALLSET or not isinstance(rows, list):
                continue
            if c not in merged or len(rows) > len(merged[c]):
                merged[c] = rows
            n += 1
        if n:
            print(f'  {os.path.basename(p)[:50]}: {n} 只')
    print(f'财务合并覆盖 {len(merged)}/100 只')
    for i in range(1, 6):
        out = {c: merged[c] for c in GROUPS[i] if c in merged}
        write_json(os.path.join(RAW, f'L3-fin-s{i}.json'), out)
        print(f'  L3-fin-s{i}: {len(out):2d}/20 只')


def cmd_C():
    by_date = collections.defaultdict(dict)
    paths = tool_files('quote')
    # 返回未超限时只有 chatcmpl-tool-*.txt / *-render.txt，必须一并扫（含子代理二级目录）
    for g in TOOLGLOBS:
        paths += glob.glob(os.path.join(os.path.dirname(g), '*.txt'))
    for p in sorted(set(paths)):
        j = load_any(p)
        if not j:
            continue
        d = unwrap(j)
        if not isinstance(d, dict):
            continue
        n = 0
        for c, row in d.items():
            if c not in ALLSET or not isinstance(row, dict) or not row.get('time'):
                continue
            by_date[row['time']][c] = {k: row.get(k) for k in
                                       ('time', 'price', 'pe_ratio', 'dividend_ratio_ttm')}
            n += 1
        if n:
            print(f'  {os.path.basename(p)[:50]}: {n} 只')
    done = 0
    for D in sorted(by_date):
        if D not in SIGNAL_DATES:
            print(f'  [skip] 非信号日 {D}')
            continue
        write_json(os.path.join(RAW, f'L3-{D}-val.json'), by_date[D])
        print(f'  {D}: {len(by_date[D])} 只')
        done += 1
    print(f'段 C 归集完成：{done} 个窗口文件')


def cmd_D():
    """段 D 归集：落盘文件名不含窗口日，用返回行里的最大 date 映射到窗口日 D，
    再按 codes_s{1..5} 拆成 5 个文件。只收 ALLSET 里的 L3 代码，避开 L1 历史文件。"""
    import datetime
    by_date = collections.defaultdict(dict)
    paths = tool_files('fund_flow')
    for g in TOOLGLOBS:
        paths += glob.glob(os.path.join(os.path.dirname(g), '*.txt'))
    for p in sorted(set(paths)):
        j = load_any(p)
        if not j:
            continue
        d = unwrap(j)
        if not isinstance(d, dict):
            continue
        recs = {}
        dates = []
        for c, v in d.items():
            if c not in ALLSET or not isinstance(v, dict):
                continue
            rows = v.get('data')
            if not isinstance(rows, list):
                continue
            recs[c] = rows
            dates += [r['date'][:10] for r in rows
                      if isinstance(r, dict) and r.get('date')]
        if not recs or not dates:
            continue
        mx = max(dates)
        mn = min(dates)
        # 段 D 每次调用 start=D-10、end=D，跨度 <=11 天；历史 L1 资金流文件跨度
        # 常在 20 天以上，若不过滤会按「行数最多」覆盖掉本次采集的真实数据
        if (datetime.date.fromisoformat(mx) - datetime.date.fromisoformat(mn)).days > 25:
            continue
        cand = [D for D in SIGNAL_DATES if D >= mx]
        if not cand or (datetime.date.fromisoformat(min(cand)) -
                        datetime.date.fromisoformat(mx)).days > 6:
            continue
        D = min(cand)
        for c, rows in recs.items():
            if c not in by_date[D] or len(rows) > len(by_date[D][c]):
                by_date[D][c] = rows
        print(f'  {os.path.basename(p)[:46]}: {len(recs):2d} 只 -> {D}')
    print(f'资金流覆盖 {len(by_date)}/23 个窗口')
    total = 0
    for D in SIGNAL_DATES:
        rows = by_date.get(D, {})
        sizes = []
        for i in range(1, 6):
            grp = {c: rows[c] for c in GROUPS[i] if c in rows}
            write_json(os.path.join(RAW, f'L3-{D}-fg{i}.json'), grp)
            sizes.append(len(grp))
            total += len(grp)
        print(f'  {D}: {len(rows):3d}/100 只 -> 5 组 {sizes}')
    print(f'段 D 归集完成：{len(SIGNAL_DATES) * 5} 个文件，{total} 条股票记录')


def cmd_status():
    for name, pat in [('A 价格MA', 'L3-*-t[1-5].json'), ('B 财报', 'L3-fin-s*.json'),
                      ('C 估值', 'L3-*-val.json'), ('D 资金流', 'L3-*-fg[1-5].json')]:
        print(f'{name}: {len(glob.glob(os.path.join(RAW, pat)))} 个文件')
    print('tool-results: technical', len(tool_files('technical')),
          '| finance', len(tool_files('finance')),
          '| quote', len(tool_files('quote')),
          '| fund_flow', len(tool_files('fund_flow')))


def cmd_check():
    """段 A 验收（§6）。防未来函数抽查需等段 C 完成后另跑。"""
    print('=== 段 A 验收 ===')
    missing = []
    per_date = {}
    fill = collections.Counter()
    total = 0
    for D in DATES:
        recs = {}
        for i in range(1, 6):
            p = os.path.join(RAW, f'L3-{D}-t{i}.json')
            if not os.path.exists(p):
                missing.append(f'{D}-t{i}')
                continue
            recs.update(json.load(open(p, encoding='utf-8')))
        per_date[D] = len(recs)
        total += len(recs)
        for v in recs.values():
            if v.get('closePrice') is not None: fill['closePrice'] += 1
            ma = v.get('ma') or {}
            for k in ('MA_20', 'MA_60', 'MA_120'):
                if ma.get(k) is not None: fill[k] += 1
            if (v.get('macd') or {}).get('DIF') is not None: fill['macd.DIF'] += 1
        ds = {v.get('date') for v in recs.values()}
        if ds != {D}:
            print(f'  !! {D} 内部 date 不一致: {ds}')
    print(f'  文件缺失 {len(missing)} 个 {missing[:5]}')
    print(f'  时点 {len(per_date)}/24，股票记录合计 {total}')
    print(f'  每时点只数 min {min(per_date.values())} / max {max(per_date.values())}')
    for k in ('closePrice', 'MA_20', 'MA_60', 'MA_120', 'macd.DIF'):
        print(f'  {k}: {fill[k]}/{total} = {fill[k] / total * 100:.2f}%')
    # 跨日期差异：证明 date 不是改标签的当日值
    sample = ALL100[0]
    vals = []
    for D in DATES:
        for i in range(1, 6):
            p = os.path.join(RAW, f'L3-{D}-t{i}.json')
            if os.path.exists(p):
                rec = json.load(open(p, encoding='utf-8')).get(sample)
                if rec: vals.append((D, rec.get('closePrice'), (rec.get('ma') or {}).get('MA_60')))
    uniq_px = {v[1] for v in vals}
    print(f'  跨日期校验 {sample}: {len(vals)} 个时点，closePrice 不同值 {len(uniq_px)} 个')
    print(f'    首 {vals[0]} / 末 {vals[-1]}')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'status'
    {'A': cmd_A, 'B': cmd_B, 'C': cmd_C, 'D': cmd_D,
     'check': cmd_check, 'status': cmd_status}[cmd]()
