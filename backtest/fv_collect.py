#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 1 归集器（2026-11-06）

用途：MCP 大返回被工具层自动落盘到 tool-results/*.txt 后，本脚本扫描这些文件、
按股票代码合并重组，写入 raw/ 下的分组文件。原始 JSON 全程不进主会话。

子命令：
  groups   生成「待采 F 组」codes_fx{N}.txt（剔除试点 g1/g8 已采的 31 只）
  fin      合并所有 data_finance 落盘 → raw/fin-f{1..15}.json
  val      合并所有 data_quote 落盘（按 time 分窗口）→ raw/{D}-val-all.json
           + raw/{D}-val-{1..15}.json
  check    全量校验：覆盖率、字段填充、3 窗口 × 3 只 PE 反推无未来函数
  status   打印当前进度（已落盘文件数、已生成 raw 文件数）

设计要点：
- 按代码重组，不按原始调用分组。试点 g1/g8 的分组顺序与 codes_f{N} 不同，
  直接改名会张冠李戴；按代码合并后重组才能零错配复用。
- 同一股票出现在多个落盘文件时，取期数最多的那份。
- 幂等：重复执行只会覆盖同名输出文件，不会累积。
"""
import json
import glob
import os
import sys
import collections

BASE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(BASE, 'raw')
TOOLGLOB = '/Users/leo/.workbuddy/projects/Users-leo-AI-Invest/*/tool-results/mcp-westock-mcp-*.txt'

PILOT_FIN = [
    '/Users/leo/.workbuddy/projects/Users-leo-AI-Invest/97d0d14b-da26-4955-a7a5-425f9f4842c4/tool-results/mcp-westock-mcp-data_finance-1793967846961-09e442.txt',
    '/Users/leo/.workbuddy/projects/Users-leo-AI-Invest/97d0d14b-da26-4955-a7a5-425f9f4842c4/tool-results/mcp-westock-mcp-data_finance-1793967967885-58a47a.txt',
]

GROUPS = {}
for _i in range(1, 16):
    _p = os.path.join(BASE, f'codes_f{_i}.txt')
    GROUPS[_i] = [c for c in open(_p, encoding='utf-8').read().strip().split(',') if c]

ALL300 = [c for _i in range(1, 16) for c in GROUPS[_i]]
KEY_FIELDS = ['TORGrowRate', 'NPParentCompanyYOY', 'ROETTM', 'InfoPublDate']


def load(p):
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception as e:
        print(f'  [skip] 无法解析 {os.path.basename(p)[:45]}: {e}')
        return None


def unwrap(j):
    """data_quote -> j['data']；data_finance -> j['data']['data']"""
    d = j.get('data', j)
    if isinstance(d, dict) and isinstance(d.get('data'), dict) and 'msg' in d:
        return d['data']
    return d


def tool_files(kind):
    return sorted(glob.glob(TOOLGLOB)) if kind == 'all' else [
        p for p in sorted(glob.glob(TOOLGLOB))
        if f'data_{kind}' in os.path.basename(p)
    ]


def pilot_codes():
    s = set()
    for p in PILOT_FIN:
        if not os.path.exists(p):
            continue
        j = load(p)
        if j:
            s |= set(unwrap(j).keys())
    return s


def cmd_groups():
    done = pilot_codes()
    todo = [c for c in ALL300 if c not in done]
    print(f'试点已采 {len(done)} 只；待采 {len(todo)} 只')
    n = 0
    for i in range(0, len(todo), 20):
        n += 1
        grp = todo[i:i + 20]
        open(os.path.join(BASE, f'codes_fx{n}.txt'), 'w').write(','.join(grp))
        print(f'fx{n:02d} ({len(grp):2d}只): ' + ','.join(grp))
    # 清理上次可能留下的多余 fx 文件
    for p in glob.glob(os.path.join(BASE, 'codes_fx*.txt')):
        num = int(os.path.basename(p)[8:-4])
        if num > n:
            os.remove(p)
    print(f'共 {n} 次 F 调用')


def cmd_fin():
    merged = {}
    for p in tool_files('finance'):
        j = load(p)
        if not j:
            continue
        d = unwrap(j)
        cnt = 0
        for c, rows in d.items():
            if not isinstance(rows, list):
                continue
            if c not in merged or len(rows) > len(merged[c]):
                merged[c] = rows
            cnt += 1
        print(f'  {os.path.basename(p)[:46]}: {cnt} 只')
    print(f'财务合并覆盖: {len(merged)} / 300 只')
    missing_all = []
    for i, codes in GROUPS.items():
        out = {c: merged[c] for c in codes if c in merged}
        json.dump(out, open(os.path.join(RAW, f'fin-f{i}.json'), 'w', encoding='utf-8'),
                  ensure_ascii=False)
        miss = [c for c in codes if c not in merged]
        missing_all += miss
        print(f'fin-f{i:02d}: {len(out):2d}/20 只' + (f'  缺 {miss}' if miss else ''))
    if missing_all:
        print(f'!! 共 {len(missing_all)} 只缺报表: {missing_all}')
    return merged


def cmd_val():
    by_date = collections.defaultdict(dict)
    for p in tool_files('quote'):
        j = load(p)
        if not j:
            continue
        d = unwrap(j)
        cnt = 0
        for c, row in d.items():
            if not isinstance(row, dict) or not row.get('time'):
                continue
            t = row['time']
            by_date[t][c] = {k: row.get(k) for k in
                             ('time', 'price', 'pe_ratio', 'dividend_ratio_ttm') if k in row}
            cnt += 1
        print(f'  {os.path.basename(p)[:46]}: {cnt} 只')
    print(f'估值窗口: {len(by_date)} 个日期')
    for D in sorted(by_date):
        rows = by_date[D]
        json.dump(rows, open(os.path.join(RAW, f'{D}-val-all.json'), 'w', encoding='utf-8'),
                  ensure_ascii=False)
        sizes = []
        for i, codes in GROUPS.items():
            slim = {c: {'pe_ratio': rows[c].get('pe_ratio'),
                        'dividend_ratio_ttm': rows[c].get('dividend_ratio_ttm')}
                    for c in codes if c in rows}
            json.dump(slim, open(os.path.join(RAW, f'{D}-val-{i}.json'), 'w', encoding='utf-8'),
                      ensure_ascii=False)
            sizes.append(len(slim))
        print(f'  {D}: {len(rows):3d}/300 只 -> 15 组 {sizes}')


def cmd_status():
    print('落盘 data_finance:', len(tool_files('finance')), '| data_quote:', len(tool_files('quote')))
    print('raw/fin-f*:', len(glob.glob(os.path.join(RAW, 'fin-f*.json'))))
    print('raw/*-val-*:', len(glob.glob(os.path.join(RAW, '*-val-*.json'))))


def cmd_check():
    print('=== 1. F 文件校验 ===')
    fin = {}
    for i in range(1, 16):
        p = os.path.join(RAW, f'fin-f{i}.json')
        if not os.path.exists(p):
            print(f'  !! fin-f{i}.json 缺失')
            continue
        d = json.load(open(p, encoding='utf-8'))
        fin.update(d)
    print(f'  财务覆盖 {len(fin)}/300 只')
    short = [c for c, rows in fin.items() if len(rows) < 8]
    print(f'  报表期数 <8 的: {len(short)} 只 {short[:10]}')
    fill = {k: sum(1 for rows in fin.values() for r in rows if r.get(k) not in (None, ''))
            for k in KEY_FIELDS}
    tot = sum(len(r) for r in fin.values())
    print(f'  总报表条数 {tot}；关键字段填充: ' +
          ', '.join(f'{k} {v}/{tot}' for k, v in fill.items()))
    pubs = [r['InfoPublDate'][:10] for rows in fin.values() for r in rows if r.get('InfoPublDate')]
    print(f'  InfoPublDate 范围: {min(pubs)} ~ {max(pubs)}')

    print('=== 2. V 文件校验 ===')
    dates = sorted({os.path.basename(p).replace('-val-all.json', '')
                    for p in glob.glob(os.path.join(RAW, '*-val-all.json'))})
    print(f'  整池窗口 {len(dates)} 个: {dates[0]} ~ {dates[-1]}')
    miss_files = [f'{D}-val-{i}.json' for D in dates for i in range(1, 16)
                  if not os.path.exists(os.path.join(RAW, f'{D}-val-{i}.json'))]
    print(f'  分组文件缺失: {len(miss_files)} 个 {miss_files[:5]}')
    pe_ok = pe_all = 0
    per_date = {}
    for D in dates:
        rows = json.load(open(os.path.join(RAW, f'{D}-val-all.json'), encoding='utf-8'))
        good = sum(1 for v in rows.values() if v.get('pe_ratio') is not None)
        pe_ok += good
        pe_all += len(rows)
        per_date[D] = (good, len(rows))
    print(f'  pe_ratio 非 null: {pe_ok}/{pe_all} = {pe_ok/pe_all*100:.2f}%')
    low = [(D, g, n) for D, (g, n) in per_date.items() if g / n < 0.9]
    print(f'  有效率 <90% 的窗口: {len(low)} {low[:5]}')

    print('=== 3. PE 反推无未来函数（3 窗口 × 3 只）===')
    sample_dates = [D for D in ['2025-03-31', '2025-12-31', '2026-06-30'] if D in dates]
    sample_codes = [c for c in ['sh600460', 'sh601901', 'sz000100'] if c in fin]
    for D in sample_dates:
        rows = json.load(open(os.path.join(RAW, f'{D}-val-all.json'), encoding='utf-8'))
        for c in sample_codes:
            if c not in rows or rows[c].get('pe_ratio') in (None, 0):
                continue
            price = rows[c].get('price')
            implied = price / rows[c]['pe_ratio'] if price else None
            avail = [r for r in fin[c] if r.get('InfoPublDate', '')[:10] <= D]
            if not avail:
                continue
            latest = max(avail, key=lambda r: r['EndDate'])
            eps = float(latest['EPSTTM']) if latest.get('EPSTTM') not in (None, '') else None
            if eps and eps > 0 and implied:
                diff = abs(implied - eps)
                flag = 'OK' if diff < max(0.002, eps * 0.02) else '!! 偏差大'
                print(f'  {D} {c}: 隐含EPS {implied:.4f} vs 当时可得 {latest["EndDate"]} '
                      f'EPSTTM {eps:.4f} | 差 {diff:.5f} {flag}')
            else:
                print(f'  {D} {c}: 隐含EPS {implied} / EPSTTM {eps}（负或缺失，跳过）')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'status'
    {'groups': cmd_groups, 'fin': cmd_fin, 'val': cmd_val,
     'check': cmd_check, 'status': cmd_status}[cmd]()
