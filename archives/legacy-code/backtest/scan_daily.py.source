#!/usr/bin/env python3
"""每日形态判定 — 读本地日线，算三池状态与闸门3 A/B/C/D。不调接口。

用法:
  python3 backtest/scan_daily.py --date 2026-11-06
  python3 backtest/scan_daily.py --date 2026-11-06 --snap backtest/snap/2026-11-06/kline.json

输入:
  backtest/daily/{code}.json     已有日线，字段 date/open/high/low/last/volume/amount
  --snap 指定的增量文件          可选，格式见下

增量文件格式（由采集方归一化后落盘，只这两种形态都接受）:
  [{"code":"sh600406","bars":[{"date":"2026-11-06","open":23.5,"high":24.0,"low":23.2,"close":23.86,"volume":123456}]}]
  或 {"data":[{"code":..., "bars":[...]}]}
  bars[].last 与 bars[].close 等价，两者都认。

输出:
  backtest/snap/{date}/signals.json  — 三池状态 + 信号，给主会话读的小文件
"""
import argparse, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAILY = os.path.join(ROOT, 'backtest', 'daily')
HS300 = os.path.join(ROOT, 'backtest', 'hs300_list.json')
STATE = os.path.join(ROOT, 'state.json')

# 闸门3 阈值（与 系统规则.md §2 闸门3 一致）
NEAR_MA20 = 0.03          # A 信号：距 MA20 <=3%
THEME_MA20 = 0.07         # 主题池上限
INBOX_MA20 = 0.15         # 收件箱上限
SHRINK = 0.8              # 缩量：量 < 前5日均量 * 0.8
EXPAND = 1.5              # 放量：量 > 前5日均量 * 1.5
HIGH_LOOKBACK = 60


def load_daily(code):
    p = os.path.join(DAILY, code + '.json')
    if not os.path.exists(p):
        return []
    d = json.load(open(p))
    bars = (d if isinstance(d, list)
            else d.get('bars') or d.get('data') or d.get('rows') or [])
    out = []
    for b in bars:
        c = b.get('last', b.get('close'))
        if c is None or b.get('date') is None:
            continue
        out.append({
            'date': str(b['date'])[:10],
            'open': b.get('open'), 'high': b.get('high'), 'low': b.get('low'),
            'close': c, 'last': c, 'volume': b.get('volume') or 0,
            'amount': b.get('amount'), 'exchange': b.get('exchange'),
        })
    out.sort(key=lambda x: x['date'])
    return out


def merge(bars, inc):
    have = {b['date'] for b in bars}
    for b in inc:
        if b['date'] not in have:
            bars.append(b)
    bars.sort(key=lambda x: x['date'])
    return bars


def sma(vals, n):
    if len(vals) < n:
        return None
    return sum(vals[-n:]) / n


def status_of(close, ma20, ma60):
    """§4.2.1 顺序不可颠倒。d20 始终返回，破MA60 也要有（容量淘汰要用）"""
    if ma20 is None or ma60 is None:
        return '数据不足', None
    d20 = close / ma20 - 1
    if close < ma60:
        return '破MA60', d20
    if ma20 <= ma60:
        return '均线未金叉', d20
    if d20 <= NEAR_MA20:
        return '回踩MA20', d20
    if d20 <= THEME_MA20:
        return '贴近MA20', d20
    if d20 <= INBOX_MA20:
        return '偏离MA20', d20
    return '远离MA20', d20


def judge(code, bars):
    closes = [b['close'] for b in bars]
    vols = [b['volume'] for b in bars]
    close = closes[-1]
    ma5, ma10 = sma(closes, 5), sma(closes, 10)
    ma20, ma60 = sma(closes, 20), sma(closes, 60)

    # 除权口径异常保护（closePrice 不复权 vs MA 前复权的经典坑）
    flag = None
    if ma5 and abs(close / ma5 - 1) > 0.25:
        flag = 'MA口径异常(>25%)，形态跳过'

    st, d20 = status_of(close, ma20, ma60)

    prev5 = vols[-6:-1] if len(vols) >= 6 else []
    vr = (vols[-1] / (sum(prev5) / len(prev5))) if prev5 and sum(prev5) > 0 else None
    highs = [b['high'] for b in bars[:-1] if b['high'] is not None]
    high60 = max(highs[-HIGH_LOOKBACK:]) if highs else None

    sig = []
    if flag is None and None not in (ma20, ma60, vr):
        uptrend = close >= ma60 and ma20 > ma60
        touched = bars[-1]['low'] is not None and bars[-1]['low'] <= max(ma20, ma60)
        above = close > ma20 and close > ma60
        # A 回踩确认：主力信号
        if uptrend and d20 is not None and d20 <= NEAR_MA20 and touched and above and vr < SHRINK:
            sig.append('A')
        # B 突破确认：未重测，不得单独作为买入依据
        if uptrend and high60 and close > high60 and vr > EXPAND:
            sig.append('B')

    return {
        'code': code, 'date': bars[-1]['date'], 'close': round(close, 3),
        'ma5': None if ma5 is None else round(ma5, 4),
        'ma20': None if ma20 is None else round(ma20, 4),
        'ma60': None if ma60 is None else round(ma60, 4),
        'd20_pct': None if d20 is None else round(d20 * 100, 2),
        'ma20_gt_ma60': None if (ma20 is None or ma60 is None) else ma20 > ma60,
        'vol_ratio': None if vr is None else round(vr, 2),
        'high60': None if high60 is None else round(high60, 3),
        'status': st, 'signals': sig, 'warning': flag,
        'bars': len(bars),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date', required=True, help='数据时点 YYYY-MM-DD')
    ap.add_argument('--snap', help='增量日线文件')
    ap.add_argument('--write-daily', action='store_true', help='把增量并回 daily/')
    a = ap.parse_args()

    inc_map = {}
    if a.snap and os.path.exists(a.snap):
        raw = json.load(open(a.snap))
        arr = raw if isinstance(raw, list) else (raw.get('data') or raw.get('result') or [])
        for it in arr:
            code = it.get('code')
            bars = it.get('bars') or []
            norm = []
            for b in bars:
                c = b.get('last', b.get('close'))
                if c is None or not b.get('date'):
                    continue
                norm.append({'date': str(b['date'])[:10], 'open': b.get('open'),
                             'high': b.get('high'), 'low': b.get('low'),
                             'close': c, 'volume': b.get('volume') or 0})
            if code and norm:
                inc_map[code] = norm
        print(f'增量: {len(inc_map)} 只', file=sys.stderr)

    pool = [x['code'] for x in json.load(open(HS300))['stocks']]
    try:
        st = json.load(open(STATE))
        # 2026-11-10：真实持仓已从 holdings 移到 real_account，取 ETF 池时两处都要读
        items = [i for k in ('core', 'theme', 'inbox', 'holdings') for i in st.get(k, [])]
        items += st.get('real_account', {}).get('positions', [])
        etfs = sorted({i['code'] for i in items if i['code'][:5] in
                       ('sh510', 'sh511', 'sh512', 'sh513', 'sh515', 'sh516', 'sh518',
                        'sh560', 'sh561', 'sh562', 'sh563', 'sh588', 'sz159')})
    except Exception:
        etfs = []
    codes = pool + [c for c in etfs if c not in pool]

    rows, missing = [], []
    for code in codes:
        bars = load_daily(code)
        if code in inc_map:
            bars = merge(bars, inc_map[code])
        if a.write_daily and bars:
            os.makedirs(DAILY, exist_ok=True)
            dst = os.path.join(DAILY, code + '.json')
            meta = {}
            if os.path.exists(dst):
                old = json.load(open(dst))
                if isinstance(old, dict):
                    meta = {k: v for k, v in old.items() if k != 'rows'}
            if meta:
                # 回写时保持 daily/ 原字段名：last（不是 close），并保留 amount/exchange 位
                meta['rows'] = [{
                    'date': b['date'], 'open': b.get('open'), 'high': b.get('high'),
                    'low': b.get('low'), 'last': b.get('last', b.get('close')),
                    'volume': b.get('volume'), 'amount': b.get('amount'),
                    'exchange': b.get('exchange'),
                } for b in bars]
                json.dump(meta, open(dst, 'w'))
            else:
                json.dump(bars, open(dst, 'w'))
        if not bars or len(bars) < 60:
            missing.append(code)
            continue
        rows.append(judge(code, bars))

    outdir = os.path.join(ROOT, 'backtest', 'snap', a.date)
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, 'signals.json')
    json.dump({'date': a.date, 'scanned': len(rows), 'no_data': missing,
               'rows': rows}, open(out, 'w'), ensure_ascii=False, indent=1)

    from collections import Counter
    print(f'扫描 {len(rows)} 只，缺数据 {len(missing)} 只 -> {out}', file=sys.stderr)
    print('状态分布:', dict(Counter(r['status'] for r in rows)), file=sys.stderr)
    ag = [r for r in rows if 'A' in r['signals']]
    bg = [r for r in rows if 'B' in r['signals']]
    print(f'A 信号 {len(ag)} 只: {[(r["code"], r["d20_pct"]) for r in ag][:20]}', file=sys.stderr)
    print(f'B 信号 {len(bg)} 只: {[(r["code"], r["close"], r["high60"]) for r in bg][:20]}', file=sys.stderr)


if __name__ == '__main__':
    main()
