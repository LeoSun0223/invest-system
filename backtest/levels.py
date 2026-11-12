#!/usr/bin/env python3
"""价位表生成器 —— 核心池买点 / 目标价 / 持仓卖出价。

用法: python3 backtest/levels.py [--date 2026-11-06]
读 state.json + 最近一份 signals.json + ledger/trades.jsonl，输出三张表。
只读，不写任何文件，不改 state。

口径来源：系统规则 §2 闸门3/4、§3.1 六格、§5.1–5.7、§4.10、§6
"""
import argparse, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, 'state.json')
TRADES = os.path.join(ROOT, 'ledger', 'trades.jsonl')
SNAPDIR = os.path.join(ROOT, 'backtest', 'snap')


def latest_signal(date=None):
    if date:
        p = os.path.join(SNAPDIR, date, 'signals.json')
        if os.path.exists(p):
            return json.load(open(p))
    cands = sorted(d for d in os.listdir(SNAPDIR) if os.path.exists(os.path.join(SNAPDIR, d, 'signals.json')))
    if not cands:
        return None
    return json.load(open(os.path.join(SNAPDIR, cands[-1], 'signals.json')))


def load_cards():
    cards = {}
    if not os.path.exists(TRADES):
        return cards
    for line in open(TRADES):
        r = json.loads(line)
        c = r.get('code')
        if not c:
            continue
        st = r.get('status')
        if st == 'VOID' or r.get('action') == 'CARD_VOID':
            cards.pop(c, None)          # 2026-11-12：作废卡不进价位表
            continue
        if st in ('READY', 'OPEN', 'PENDING_FILL', 'PENDING_STOP'):
            cards[c] = r
        elif st == 'CORRECTION' and c in cards:
            # 2026-11-10：更正行可能补任何字段，不只 position_pct/amount
            # status/action/id 不能覆盖，否则 OPEN 卡会被改成 CORRECTION
            cards[c].update({k: v for k, v in r.items()
                             if v is not None and k not in ('status', 'action', 'id')})
    return cards


def plan(close, ma20, ma60, price=None):
    """返回买点区间、止损、三档目标、仓位。price 为空时用 ma20 作买点参考。"""
    if not (ma20 and ma60):
        return None
    p = price or ma20
    lo = max(ma60, ma20 * 0.97)
    hi = ma20 * 1.03
    stop = max(p * 0.92, ma60 * 0.97)
    if stop >= p:
        stop = min(p * 0.92, ma60 * 0.97)
    risk = 1 - stop / p
    base = 2.0 / (risk * 100) * 100 if risk > 0 else 0     # 2% ÷ 止损幅度，单位 %
    base = min(base, 10.0)                                  # 先截断到 10%
    buf = (ma20 / ma60 - 1) * 100
    coef = 0.6 if buf < 2 else 1.0
    pos = base * coef
    return dict(buy=p, lo=lo, hi=hi, stop=stop, risk=risk * 100,
                t1=p * 1.20, t2=p * 1.40, ratio_target=p + 2 * (p - stop),
                base=base, buf=buf, coef=coef, pos=pos)


def fmt(x, n=2):
    return '-' if x is None else f'{x:.{n}f}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--date')
    a = ap.parse_args()
    st = json.load(open(STATE))
    sig = latest_signal(a.date)
    rows = {r['code']: r for r in (sig['rows'] if sig else [])}
    data_date = sig['date'] if sig else '未知'
    cards = load_cards()
    total = st['meta']['total_capital']

    base = st['meta'].get('paper_capital') or total
    cash = st['meta'].get('cash') or 0
    print(f'价位表 · 数据时点 {data_date} · 模式 {st["meta"].get("mode")}')
    print(f'模拟盘基准 {base:,.0f} ｜ 净值(总资金) {total:,.0f} ｜ 现金 {cash:,.0f}（{cash/total*100:.1f}%）')
    print(f'（买点价 = MA20；实际成交价 = 信号日次一交易日开盘价，不是这里的数字）\n')

    # ---------- 1. 核心池 ----------
    print('【一、核心池 — 现在能不能买、在哪买、买到哪】')
    if not st['core']:
        print('  空')
    for it in st['core']:
        r = rows.get(it['code'], {})
        p = plan(r.get('close'), r.get('ma20'), r.get('ma60'))
        if not p:
            print(f"  {it['code']} {it['name']} 数据不足")
            continue
        card = cards.get(it['code'])
        gap = (r['close'] / p['buy'] - 1) * 100 if r.get('close') else 0
        print(f"  {it['code']} {it['name']}   现价 {fmt(r.get('close'),3)}")
        rel = '还需回落 %.2f%%' % gap if gap > 0 else '已在买点上方 %.2f%%（可买区）' % (-gap)
        print(f"    买点参考(MA20) {fmt(p['buy'],3)}   可买区间 [{fmt(p['lo'],2)} – {fmt(p['hi'],2)}]   现价距买点 {gap:+.2f}%（{rel}）")
        print(f"    止损 {fmt(p['stop'],2)}（-{p['risk']:.2f}%）  减仓1 {fmt(p['t1'],2)}(+20%)  减仓2 {fmt(p['t2'],2)}(+40%)")
        print(f"    仓位 {p['pos']:.1f}% = {total*p['pos']/100:,.0f} 元（基础 {p['base']:.1f}% × 缓冲系数 {p['coef']}；MA20 距 MA60 {p['buf']:+.2f}%）")
        sigs = r.get('signals') or []
        vol = r.get('vol_ratio')
        need = []
        if 'A' not in sigs:
            if vol is not None and vol >= 0.8:
                need.append(f'量比 {vol:.2f} ≥ 0.8，未缩量')
            else:
                need.append('未出现 A 信号（需最低价触及 MA20 且收盘站上 + 缩量）')
        print(f"    A 信号：{'成立' if 'A' in sigs else '未成立 → ' + '；'.join(need)}")
        if card:
            print(f"    交易卡 {card.get('id')} status={card.get('status')} 仓位 {card.get('position_pct')}%")
        print()

    # ---------- 2. 主题池 / 收件箱 ----------
    print('【二、主题池 — 等回落到哪】')
    if not st['theme']:
        print('  空')
    for it in st['theme']:
        r = rows.get(it['code'], {})
        if not r.get('ma20'):
            continue
        target = r['ma20'] * 1.03
        print(f"  {it['code']} {it['name']:<8} 现价 {fmt(r.get('close'),3)}  距MA20 {r.get('d20_pct'):+.2f}%  "
              f"→ 回落到 ≤{fmt(target,2)} 才进核心池（还需 A 信号）")
    print()

    # ---------- 3. 持仓卖出 ----------
    print('【三、持仓 — 卖出价】')
    open_cards = [c for c in cards.values() if c.get('status') in ('OPEN', 'PENDING_STOP', 'PENDING_FILL')]
    if open_cards:
        for c in open_cards:
            r = rows.get(c['code'], {})
            fp = c.get('fill_price') or c.get('entry_ref_price')
            tag = '' if c.get('status') == 'OPEN' else f"  [{c.get('status')}]"
            print(f"  {c['code']} {c['name']:<8} 成本 {fmt(fp,3)}  现价 {fmt(r.get('close'),3)}{tag}")
            print(f"    止损 {fmt(c.get('stop_loss'),2)}（min(止损价,当日开盘价) 成交）  "
                  f"减1 {fmt(c.get('first_trim'),2)}  减2 {fmt(c.get('second_trim'),2)}")
            print(f"    复核日 {c.get('review_due')}")
            print(f"    满40交易日：浮盈<+20% 清仓｜浮盈>=+20% 转移动止盈(高点回撤10%，最长120日)")
            print(f"    破MA60三日清 | MA20下穿MA60清")
            if c.get('status') == 'PENDING_FILL':
                print(f"    待成交：{c.get('gap_rule')}")
    else:
        print('  OPEN 卡：0 张（还没有任何一笔成交，模拟盘 2026-11-09 起始）')

    ra = st.get('real_account') or {}
    legacy = ra.get('positions') or [h for h in st['holdings'] if not h.get('card_id')]
    n_hold = len(legacy)
    print(f"\n  真实账户（模拟盘外）{n_hold} 只 ETF — 成本 {ra.get('cost_total', 0):,.0f} "
          f"市值 {ra.get('market_value', 0):,.0f} 浮亏 {(ra.get('unrealized_pnl_pct') or 0) * 100:+.1f}%")
    print(f"    （用户 2026-11-06 指令：先不动，复核日 2026-12-04，不建卡；"
          f"2026-11-10 起不计入模拟盘总资金与风控）")
    for h in legacy:
        ma = h.get('ma', {})
        ma60 = ma.get('ma60')
        px = h.get('price')
        trend = '破MA60' if (ma60 and px and px < ma60) else 'MA60之上'
        print(f"    {h['code']} {h['name']:<12} 成本 {h['cost']:.3f} 现价 {fmt(px,3)} "
              f"({h['pnl_pct']*100:+.1f}%)  止损 {h['stop_loss']:.2f}  {trend}"
              f"  减仓线 {h['cost']*1.2:.2f} / {h['cost']*1.4:.2f}")
    print('    → 按 §5.7 趋势位已在 MA60 下的有清仓信号，但 override 延后至 12-04，此处只列不报。')

    # ---------- 4. 收息池 ----------
    print('\n【四、收息池 — 股息率线（不套用趋势止损）】')
    for i in st['income']:
        d = i.get('div_ttm')
        tag = '达标' if (d is not None and d >= 3.3) else '低于3.3%准入线'
        warn = '  ← 零缓冲' if (d is not None and 3.3 <= d < 3.4) else ''
        print(f"  {i['code']} {i['name']:<8} 股息率 {fmt(d,2)}%  {tag}  减半线 2.5%（连续20日）{warn}")


if __name__ == '__main__':
    main()
