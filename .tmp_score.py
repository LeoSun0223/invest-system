# -*- coding: utf-8 -*-
"""2026-11-06 收盘扫描：v1.4 四维评分 + 账本追加 + 简报生成"""
import json, os, datetime

BASE = '/Users/leo/AI/Invest'
DATE = '2026-11-06'
RV = '1.4'

# code, name, pool, kind, close, ma20, ma60, ma120, ma5, ma60_prev20,
# dif, hist, vr, turnover, d5(亿), d20(亿), amt20(亿), pe, divyld,
# chg5, chg20, chg60, fin(rev>0, np>0&accel, roe>8), peg
ROWS = [
    dict(code='sh588000', name='科创50ETF华夏', pool='holdings', kind='etf',
         close=1.326, ma20=1.373, ma60=1.606, ma120=1.768, ma5=1.300, ma60p=1.7632,
         dif=-0.082, hist=0.016, vr=0.70, to=9.04, d5=-15.215, d20=-129.950, amt=120.49,
         pe=0.0, dy=0.0, c5=7.98, c20=-13.95, c60=-26.09, fin=None),
    dict(code='sh588200', name='科创芯片ETF嘉实', pool='holdings', kind='etf',
         close=0.838, ma20=0.884, ma60=1.064, ma120=1.177, ma5=0.821, ma60p=1.1763,
         dif=-0.066, hist=0.009, vr=0.78, to=7.92, d5=0.542, d20=-13.096, amt=27.96,
         pe=0.0, dy=0.0, c5=8.13, c20=-17.76, c60=-28.98, fin=None),
    dict(code='sz159516', name='半导体设备ETF国泰', pool='holdings', kind='etf',
         close=0.522, ma20=0.531, ma60=0.647, ma120=0.688, ma5=0.486, ma60p=0.7092,
         dif=-0.044, hist=0.010, vr=1.10, to=14.71, d5=6.320, d20=-9.177, amt=27.61,
         pe=0.0, dy=0.0, c5=17.83, c20=-16.08, c60=-27.30, fin=None),
    dict(code='sh515880', name='通信ETF国泰', pool='holdings', kind='etf',
         close=0.405, ma20=0.490, ma60=0.606, ma120=0.687, ma5=0.422, ma60p=0.6609,
         dif=-0.053, hist=-0.009, vr=0.85, to=11.97, d5=-4.505, d20=-20.556, amt=30.41,
         pe=0.0, dy=0.0, c5=-6.25, c20=-31.59, c60=-37.88, fin=None),
    dict(code='sz159326', name='电网设备ETF华夏', pool='holdings', kind='etf',
         close=1.420, ma20=1.435, ma60=1.582, ma120=1.750, ma5=1.405, ma60p=1.6445,
         dif=-0.046, hist=0.014, vr=1.08, to=2.47, d5=-0.352, d20=0.139, amt=3.24,
         pe=0.0, dy=0.0, c5=5.81, c20=-7.67, c60=-15.27, fin=None),
    dict(code='sh518880', name='黄金ETF华安', pool='holdings', kind='etf',
         close=8.253, ma20=8.322, ma60=8.784, ma120=8.790, ma5=8.166, ma60p=8.8276,
         dif=-0.142, hist=0.045, vr=0.77, to=3.86, d5=1.757, d20=-17.303, amt=35.19,
         pe=0.0, dy=0.0, c5=1.70, c20=-4.22, c60=-6.16, fin=None),
    dict(code='sh513850', name='美国50ETF易方达', pool='holdings', kind='etf',
         close=1.794, ma20=1.883, ma60=1.863, ma120=1.811, ma5=1.840, ma60p=1.8267,
         dif=-0.012, hist=-0.020, vr=1.95, to=12.70, d5=-0.624, d20=-1.843, amt=1.54,
         pe=0.0, dy=0.0, c5=-3.39, c20=-8.19, c60=-2.66, fin=None),
    dict(code='hk06160', name='百济神州', pool='theme', kind='hk',
         close=244.60, ma20=222.87, ma60=219.073, ma120=200.171, ma5=231.16, ma60p=211.805,
         dif=4.971, hist=4.513, vr=1.64, to=0.53, d5=5.483, d20=8.105, amt=18.76,
         pe=52.52, dy=0.0, c5=10.48, c20=14.84, c60=12.93,
         fin=dict(rev=32.17, npy=385.29, npy_prev=17936.12, roe=9.77, growth=385.29)),
    dict(code='sz002315', name='焦点科技', pool='core', kind='stock',
         close=30.02, ma20=26.643, ma60=25.632, ma120=25.434, ma5=28.962, ma60p=24.9952,
         dif=1.111, hist=0.767, vr=0.89, to=5.67, d5=0.355, d20=0.369, amt=3.83,
         pe=24.09, dy=3.45, c5=14.71, c20=19.70, c60=11.10,
         fin=dict(rev=11.74, npy=2.7643, npy_prev=-11.7095, roe=18.1755, growth=2.7643)),
    dict(code='sz000333', name='美的集团', pool='core', kind='stock',
         close=89.60, ma20=86.061, ma60=85.186, ma120=82.405, ma5=88.448, ma60p=84.6625,
         dif=1.230, hist=0.787, vr=0.73, to=0.38, d5=-7.894, d20=-1.328, amt=26.88,
         pe=14.41, dy=4.70, c5=0.47, c20=8.66, c60=5.02,
         fin=dict(rev=-4.12, npy=9.2652, npy_prev=1.662, roe=21.231, growth=9.2652)),
    dict(code='sh600406', name='国电南瑞', pool='inbox', kind='stock',
         close=23.86, ma20=23.193, ma60=22.872, ma120=23.169, ma5=23.700, ma60p=22.9395,
         dif=0.301, hist=0.099, vr=1.49, to=0.85, d5=0.468, d20=3.193, amt=11.68,
         pe=22.99, dy=2.62, c5=3.02, c20=6.52, c60=-0.66,
         fin=dict(rev=12.41, npy=1.161, npy_prev=4.0816, roe=15.8548, growth=1.161)),
]

def score_t(r):
    t = 0
    if r['close'] > r['ma20'] > r['ma60'] > r['ma120']:
        t += 10
    if r['close'] > r['ma60']:
        t += 6
    if r['ma60'] > r['ma60p']:
        t += 5
    if r['dif'] > 0 and r['hist'] > 0:
        t += 5
    return t

def score_m(r):
    m = 0
    if r['d5'] > 0:
        m += 8
    if r['d20'] > 0:
        m += 7
    if r['vr'] > 1 and 2 <= r['to'] <= 15:
        m += 5
    if r['kind'] == 'etf':
        m += 2.5            # 无融资数据，中性 2.5（M 上限 25）
    return m

def score_f(r):
    if r['kind'] == 'etf':
        return 15
    f = 0
    fin = r['fin']
    if fin['rev'] > 0:
        f += 6
    if fin['npy'] > 0 and fin['npy'] > fin['npy_prev']:
        f += 8
    if fin['roe'] > 8:
        f += 5
    return f

def score_v(r):
    if r['kind'] == 'etf':
        return 10
    v = 0
    peg = r['pe'] / r['fin']['growth'] if r['fin']['growth'] > 0 else 999
    if peg < 1.5:
        v += 4
    if r['dy'] > 2:
        v += 3
    return v, peg

out = []
for r in ROWS:
    T = score_t(r); M = score_m(r); F = score_f(r)
    if r['kind'] == 'etf':
        V = 10; peg = None
    else:
        V, peg = score_v(r)
    mx = {'etf': 76, 'stock': 72, 'hk': 72}[r['kind']]
    tot = T + M + F + V
    pct = round(tot / mx * 100, 1)
    r.update(T=T, M=M, F=F, V=V, max=mx, total=tot, pct=pct, peg=peg,
             caliber=abs(r['close'] / r['ma5'] - 1))
    out.append(r)

print(f"{'code':10s}{'name':18s}{'pool':9s}{'T':>4}{'M':>6}{'F':>5}{'V':>4}{'total':>7}{'max':>5}{'pct':>7}{'cal':>7}")
for r in out:
    print(f"{r['code']:10s}{r['name']:18s}{r['pool']:9s}{r['T']:>4}{r['M']:>6.1f}{r['F']:>5}{r['V']:>4}{r['total']:>7.1f}{r['max']:>5}{r['pct']:>7.1f}{r['caliber']*100:>6.1f}%")

json.dump(out, open('/tmp/scan_out.json', 'w'), ensure_ascii=False)
print('\n口径校验(>25% 需替换为MA5): ', [r['code'] for r in out if r['caliber'] > 0.25] or '全部通过')
