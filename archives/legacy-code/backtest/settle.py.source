#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
settle.py — 交易卡到期结算（写 ledger/outcomes.jsonl，只追加）

规则依据：系统规则.md §7 账本与结算、§3.4 模拟成交口径、§5 卖出。
用法：
    python3 backtest/settle.py                 # 结算所有到期卡，追加 outcomes
    python3 backtest/settle.py --dry-run       # 只打印，不写账本
    python3 backtest/settle.py --asof 2026-11-20
    python3 backtest/settle.py --trades /tmp/x.jsonl --out /tmp/y.jsonl  # 测试用

口径（写死，不许改）：
1. 窗口 5 / 10 / 20 / 40 / 60 / 80 / 100 / 120 交易日，从成交日次一日起算。
2. 买入成本已在 fill_price 里（×1.0015）；卖出按 ×0.9985。
3. 收益用 fill_price 算，不用 raw_fill_price。
4. 止损：收盘价 ≤ 止损价 触发，成交价 = min(止损价, 当日开盘价)。止损后仓位清空，
   后续窗口沿用该结果并标 carried=true（仓位已不在了）。
5. 减仓：收盘 ≥ first_trim 卖 1/3、≥ second_trim 再卖 1/3，按当日收盘 ×0.9985。
6. 趋势出场：连续 3 日收盘 < MA60 → 清；MA20 下穿 MA60 → 清。
7. **满 40 交易日按浮盈分两类（§5.5 2026-11-09 修正）：**
   - 浮盈 <+20% → 无条件清仓，exit_reason=TIME_40D
   - 浮盈 ≥+20% → **豁免时间清算**，转移动止盈：自最高收盘回撤 10% → 清（TRAIL_10）；
     最长延到第 120 交易日强制清算（TIME_120D）。这类卡 `time_exempt=true`，且未离场前
     `still_open=true`，**不得当作已结算**。
8. verdict 只在 20 日窗口给（以超额正负为准），其余窗口 null。
9. 样本 < 30 笔只报笔数，不报胜率（§7）。
10. **§5.2「剩余仓位自最高点回撤 10% 清仓」只在 40 日豁免后生效（2026-11-09 实测决定，非疏漏）。**
    在 0–40 日也启用会使均值 -0.20pp（-5.5%）而 σ 仅降 6.4%，且把 +40% 第二档触发率从 12.52%
    压到 10.83%；翻倍以上样本均值 -27.32pp。详见 系统规则.md §5.2 的实测表。
"""

import json
import sys
import argparse
import os
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAILY = os.path.join(ROOT, 'backtest', 'daily')
BENCH = 'sh510300'
WINDOWS = (5, 10, 20, 40, 60, 80, 100, 120)
TIME_EXEMPT_YIELD = 0.20   # §5.5：满 40 日浮盈 ≥+20% 豁免时间清算
TRAIL_FROM_PEAK = 0.10     # §5.5：豁免后自最高收盘回撤 10% 清仓
MAX_HOLD_DAYS = 120        # §5.5：豁免仓位最长延到第 120 交易日
BUY_COST = 1.0015
SELL_COST = 0.9985
MIN_SAMPLE = 30


def load_daily(code):
    """返回 {date: bar}，bar 的收盘统一成 close。"""
    p = os.path.join(DAILY, code + '.json')
    if not os.path.exists(p):
        return None
    d = json.load(open(p))
    rows = d['rows'] if isinstance(d, dict) else d
    out = {}
    for r in rows:
        c = r.get('close', r.get('last'))
        if c is None:
            continue
        out[r['date']] = {
            'date': r['date'],
            'open': r.get('open', c),
            'high': r.get('high', c),
            'low': r.get('low', c),
            'close': c,
        }
    return out


def calendar():
    b = load_daily(BENCH)
    return sorted(b.keys())


def ma_series(dates, bars, n):
    """简单均线，缺数据返回 None。"""
    out = []
    closes = []
    for d in dates:
        bar = bars.get(d)
        closes.append(bar['close'] if bar else None)
    for i in range(len(closes)):
        if i + 1 < n:
            out.append(None)
            continue
        seg = closes[i - n + 1:i + 1]
        if any(x is None for x in seg):
            out.append(None)
        else:
            out.append(sum(seg) / n)
    return out


def load_cards(path):
    """按 id 折叠，后出现的记录覆盖先出现的字段。"""
    cards = {}
    if not os.path.exists(path):
        return cards
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        cid = rec.get('id')
        if not cid:
            continue
        if cid not in cards:
            if not rec.get('code'):
                continue          # 非交易卡记录（如 ACCOUNT_BASE_SET），不参与结算
            cards[cid] = dict(rec)
        else:
            patch = {k: v for k, v in rec.items() if v is not None}
            if rec.get('status') == 'CORRECTION':
                # 更正行只补字段，不许把 OPEN 改写成 CORRECTION
                for k in ('status', 'action', 'id'):
                    patch.pop(k, None)
            cards[cid].update(patch)
    return cards


def simulate(card, dates, stock, bench, max_window):
    """
    从成交日次一日起逐日走，返回 {window: result}。
    result 含 ret_pct / max_gain_pct / max_dd_pct / hit_stop / hit_target / exit_reason 等。
    """
    fill_date = card['fill_date']
    if fill_date not in dates:
        return None, '成交日 %s 不在交易日序列里' % fill_date
    i0 = dates.index(fill_date)

    entry = card['fill_price']
    stop = card.get('stop_loss')
    t1 = card.get('first_trim')
    t2 = card.get('second_trim')

    # 均线序列（整段算，取用窗口内）
    ma20 = ma_series(dates, stock, 20)
    ma60 = ma_series(dates, stock, 60)

    remain = 1.0
    proceeds = 0.0
    trims_done = 0
    stopped = False
    exited = False
    exit_reason = None
    exit_idx = None
    below_ma60_count = 0
    hit_target = False
    target_idx = None
    exit_px = None

    results = {}
    peak = entry
    trough = entry
    peak_close = entry
    time_exempt = False

    last_idx = min(i0 + max_window, len(dates) - 1)

    for k in range(1, max_window + 1):
        idx = i0 + k
        if idx >= len(dates):
            break
        d = dates[idx]
        bar = stock.get(d)
        if bar is None:
            # 停牌无数据：按上一有效价处理，不触发条件
            continue

        c, o, h, l = bar['close'], bar['open'], bar['high'], bar['low']
        peak = max(peak, h)
        peak_close = max(peak_close, c)
        trough = min(trough, l)

        if not exited:
            # 1) 止损（收盘价触发，成交价 min(止损, 开盘)）
            if stop is not None and c <= stop:
                px = min(stop, o)
                proceeds += remain * px * SELL_COST
                remain = 0.0
                stopped = True
                exited = True
                exit_reason = 'STOP'
                exit_idx = idx
                exit_px = px
            else:
                # 2) 减仓
                if t1 is not None and trims_done == 0 and c >= t1:
                    size = min(remain, 1.0 / 3)
                    proceeds += size * c * SELL_COST
                    remain -= size
                    trims_done = 1
                    hit_target = True
                    target_idx = target_idx or idx
                if t2 is not None and trims_done == 1 and c >= t2:
                    size = min(remain, 1.0 / 3)
                    proceeds += size * c * SELL_COST
                    remain -= size
                    trims_done = 2
                    hit_target = True
                    target_idx = target_idx or idx

                # 3) 趋势出场
                if remain > 0:
                    m60 = ma60[idx]
                    m20 = ma20[idx]
                    if m60 and c < m60:
                        below_ma60_count += 1
                    else:
                        below_ma60_count = 0
                    if below_ma60_count >= 3:
                        proceeds += remain * c * SELL_COST
                        remain = 0.0
                        exited = True
                        exit_reason = 'MA60_3D'
                        exit_idx = idx
                        exit_px = c
                    elif m20 and m60 and idx > 0 and ma20[idx - 1] and ma60[idx - 1] \
                            and ma20[idx - 1] > ma60[idx - 1] and m20 <= m60:
                        proceeds += remain * c * SELL_COST
                        remain = 0.0
                        exited = True
                        exit_reason = 'MA_DEATH_CROSS'
                        exit_idx = idx
                        exit_px = c

                # 4) 时间豁免期的移动止盈（§5.5：自最高收盘回撤 10% 清仓）
                if remain > 0 and time_exempt and c <= peak_close * (1 - TRAIL_FROM_PEAK):
                    proceeds += remain * c * SELL_COST
                    remain = 0.0
                    exited = True
                    exit_reason = exit_reason or 'TRAIL_10'
                    exit_idx = idx
                    exit_px = c

        if k in WINDOWS:
            # 满 40 日：按浮盈分两类（§5.5 2026-11-09 修正）
            if k == 40 and remain > 0:
                if (c / entry - 1) >= 0.20:
                    time_exempt = True          # 浮盈 ≥+20% → 豁免时间清算
                    peak_close = max(peak_close, c)
                else:
                    proceeds += remain * c * SELL_COST
                    remain = 0.0
                    exited = True
                    exit_reason = exit_reason or 'TIME_40D'
                    exit_idx = idx
                    exit_px = c
            # 满 120 日：强制清算（豁免仓位的硬上限）
            if k == 120 and remain > 0:
                proceeds += remain * c * SELL_COST
                remain = 0.0
                exited = True
                exit_reason = exit_reason or 'TIME_120D'
                exit_idx = idx
                exit_px = c
            realized = proceeds + remain * c * SELL_COST
            ret = realized / entry - 1
            b0 = bench.get(fill_date, {}).get('close')
            b1 = bench.get(d, {}).get('close')
            bench_ret = (b1 / b0 - 1) if (b0 and b1) else None
            results[k] = {
                'settle_date': d,
                'days_held': k,
                'exit_price': round(exit_px if exit_px else c, 3),
                'ret_pct': round(ret * 100, 2),
                'max_gain_pct': round((peak / entry - 1) * 100, 2),
                'max_dd_pct': round((trough / entry - 1) * 100, 2),
                'bench_ret_pct': round(bench_ret * 100, 2) if bench_ret is not None else None,
                'excess_pct': round((ret - bench_ret) * 100, 2) if bench_ret is not None else None,
                'hit_stop': stopped,
                'hit_target': hit_target,
                'stop_date': dates[exit_idx] if (stopped and exit_idx) else None,
                'target_date': dates[target_idx] if target_idx else None,
                'exit_reason': exit_reason,
                'carried': bool(exited and exit_idx and exit_idx < idx),
                'trims_done': trims_done,
                'time_exempt': time_exempt,
                'still_open': remain > 0,
            }
    return results, None


def already_settled(path):
    seen = set()
    if not os.path.exists(path):
        return seen
    for line in open(path, encoding='utf-8'):
        try:
            r = json.loads(line)
        except Exception:
            continue
        if 'card_id' in r and 'window' in r:
            seen.add((r['card_id'], r['window']))
    return seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--asof', default=None, help='截止交易日，默认取数据里最后一个交易日')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--trades', default=os.path.join(ROOT, 'ledger', 'trades.jsonl'))
    ap.add_argument('--out', default=os.path.join(ROOT, 'ledger', 'outcomes.jsonl'))
    args = ap.parse_args()

    dates = calendar()
    if not dates:
        print('没有沪深300基准日线，无法结算')
        return 1
    if args.asof:
        dates = [d for d in dates if d <= args.asof]

    bench = load_daily(BENCH)
    cards = load_cards(args.trades)
    seen = already_settled(args.out)

    pending, not_due, written, errors = [], [], [], []
    rows_out = []

    for cid, c in sorted(cards.items()):
        st = c.get('status')
        # 2026-11-11：剔除「孤儿更正行」——更正时必须用原卡 id 追加，若误用了新 id，
        # 该 id 折叠后只剩 status=CORRECTION，它不是一张卡，不能计入「待成交」。
        if st == 'CORRECTION':
            continue
        # 2026-11-12：作废卡（CARD_VOID）不是「待成交」，不能计入待成交张数
        if st == 'VOID' or c.get('action') == 'CARD_VOID':
            continue
        if st not in ('OPEN', 'CLOSED', 'PENDING_STOP'):
            pending.append(c)
            continue
        if not c.get('fill_date') or not c.get('fill_price'):
            pending.append(c)
            continue
        if c['fill_date'] >= dates[-1]:
            not_due.append(c)
            continue

        stock = load_daily(c['code'])
        if not stock:
            errors.append((cid, c['code'], '缺日线'))
            continue

        res, err = simulate(c, dates, stock, bench, max(WINDOWS))
        if err:
            errors.append((cid, c['code'], err))
            continue

        missing = 0
        for w in WINDOWS:
            if w not in res:
                missing += 1
                continue
            if (cid, w) in seen:
                continue
            r = dict(res[w])
            r.update({
                'ts': dates[-1] + 'T15:40:00+08:00',
                'card_id': cid,
                'code': c['code'],
                'name': c.get('name'),
                'rule_version': c.get('rule_version'),
                'window': w,
                'entry_date': c['fill_date'],
                'entry_price': c['fill_price'],
                'raw_entry_price': c.get('raw_fill_price'),
                'amount': c.get('amount'),
                'reentry': c.get('reentry', False),
                'prev_card_id': c.get('prev_card_id'),
                'rule_break': c.get('rule_break', False),
                'verdict': (('WIN' if (r['excess_pct'] or 0) > 0 else 'LOSS')
                            if w == 20 and r['excess_pct'] is not None else None),
            })
            rows_out.append(r)
            written.append(r)
        if missing:
            not_due.append(c)

    for r in rows_out:
        if not args.dry_run:
            with open(args.out, 'a', encoding='utf-8') as f:
                f.write(json.dumps(r, ensure_ascii=False) + '\n')

    # ---- 输出 ----
    print('结算日期基准：%s（最后一个交易日）' % dates[-1])
    n_cards = len([c for c in cards.values()
                    if c.get('status') not in ('CORRECTION', 'VOID') and c.get('action') != 'CARD_VOID'])
    print('卡总数 %d ｜ 本次新结算 %d 条 ｜ 未到期 %d 张 ｜ 待成交 %d 张 ｜ 错误 %d'
          % (n_cards, len(written), len(not_due), len(pending), len(errors)))
    print('')

    if written:
        print('%-9s %-8s %-4s %-10s %8s %8s %8s %-6s %-10s'
              % ('卡号', '名称', '窗口', '结算日', '收益%', '超额%', '回撤%', '出场', '判定'))
        for r in written:
            print('%-9s %-8s %-4s %-10s %8.2f %8s %8.2f %-6s %-10s'
                  % (r['card_id'], r['name'] or '', str(r['window']) + 'd', r['settle_date'],
                     r['ret_pct'],
                     ('%.2f' % r['excess_pct']) if r['excess_pct'] is not None else '-',
                     r['max_dd_pct'],
                     r['exit_reason'] or 'HOLD',
                     r['verdict'] or '-'))
        print('')

    # 汇总：<30 笔只报笔数，不报胜率（§7 硬约束）
    closed = [r for r in written if r['window'] == 20 and r['verdict']]
    n = len(closed)
    if n == 0:
        print('20 日窗口 0 笔，无胜率可报。')
    elif n < MIN_SAMPLE:
        wins = sum(1 for r in closed if r['verdict'] == 'WIN')
        print('20 日窗口已结算 %d 笔（其中 WIN %d / LOSS %d）——样本 < %d 笔，'
              '按 §7 不报胜率、不报 EV、不下有效性结论。' % (n, wins, n - wins, MIN_SAMPLE))
    else:
        wins = sum(1 for r in closed if r['verdict'] == 'WIN')
        avg_w = sum(r['ret_pct'] for r in closed if r['verdict'] == 'WIN') / max(wins, 1)
        avg_l = sum(r['ret_pct'] for r in closed if r['verdict'] == 'LOSS') / max(n - wins, 1)
        p = wins / n
        print('20 日窗口 %d 笔 ｜ 胜率 %.1f%% ｜ 平均盈利 %.2f%% ｜ 平均亏损 %.2f%% '
              '｜ EV %.2f%%' % (n, p * 100, avg_w, avg_l, p * avg_w + (1 - p) * avg_l))

    for cid, code, e in errors:
        print('错误 %s %s: %s' % (cid, code, e))

    if args.dry_run:
        print('\n[dry-run] 未写入账本')
    return 0


if __name__ == '__main__':
    sys.exit(main())
