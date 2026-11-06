#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""资金流采集进度检查（只读文件系统，不调用任何接口）。

用法：python3 backtest/check_fg.py
输出：23 个回测窗口的采集完整度 + 剩余待采单元清单。
不打印任何原始数据，适合在采集会话里反复运行。
"""
import json
import glob
import os
import re
import statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
NEED_GROUPS = 8            # codes_g1..g8
NEED_ROWS = 5              # 每股至少 5 个交易日（M1 取最近 5 日）
KNOWN_EMPTY = {"sz001280"}  # 长期停牌/退市，所有窗口都是 0 行，不算采集缺失


def window_dates():
    """价格快照日 = 回测窗口日；最后一个快照日没有前向收益，不算窗口。"""
    ds = []
    for f in glob.glob(os.path.join(RAW, "*-idx.json")):
        ds.append(os.path.basename(f).replace("-idx.json", ""))
    ds = sorted(set(ds))
    return ds[:-1], ds[-1]


def scan(d):
    """返回 (有此窗口的组号列表, 股票数, 行数中位数, 问题列表)。"""
    groups, stocks, rows_all, bad = [], 0, [], []
    for f in sorted(glob.glob(os.path.join(RAW, f"{d}-fg*.json"))):
        m = re.search(r"-fg(\d+)\.json$", f)
        if not m:
            continue
        n = int(m.group(1))
        try:
            j = json.load(open(f))
        except Exception as e:
            bad.append(f"fg{n} 解析失败:{str(e)[:30]}")
            continue
        data = j.get("data") or {}
        if not data:
            bad.append(f"fg{n} data 为空")
            continue
        groups.append(n)
        stocks += len(data)
        for c, v in data.items():
            rows = [x for x in (v.get("data") or []) if x.get("date", "") <= d]
            rows_all.append(len(rows))
            if len(rows) < NEED_ROWS and c not in KNOWN_EMPTY:
                bad.append(f"fg{n}:{c} 仅{len(rows)}行")
    med = st.median(rows_all) if rows_all else 0
    return sorted(groups), stocks, med, bad


def main():
    windows, last = window_dates()
    print(f"窗口日 {len(windows)} 个（{windows[0]} … {windows[-1]}）；末端快照 {last} 不参与回测")
    print(f"{'窗口':<12}{'组':>6}{'股票':>6}{'行中位':>7}  状态")
    done, todo = 0, []
    for d in windows:
        g, s, med, bad = scan(d)
        miss = [i for i in range(1, NEED_GROUPS + 1) if i not in g]
        if not miss and not bad:
            state = "OK"
            done += 1
        else:
            parts = []
            if miss:
                parts.append("缺 " + ",".join(f"fg{i}" for i in miss))
                todo += [(d, i) for i in miss]
            if bad:
                parts.append(f"异常{len(bad)}处:" + "; ".join(bad[:3]))
            state = " | ".join(parts)
        print(f"{d:<12}{len(g)}/{NEED_GROUPS:<5}{s:>6}{med:>7.0f}  {state}")
    print(f"\n完整窗口 {done}/{len(windows)}   剩余待采单元 {len(todo)}")
    if todo:
        by_date = {}
        for d, i in todo:
            by_date.setdefault(d, []).append(i)
        for d in sorted(by_date):
            print(f"  {d}: " + ",".join(f"fg{i}" for i in by_date[d]))
    else:
        print("  全部采完，可以跑 analyze5.py 了")


if __name__ == "__main__":
    main()
