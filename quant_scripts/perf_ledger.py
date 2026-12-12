#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""perf_ledger.py —— 战绩账本（第 4 层扩容 · 让「没历史」的池也能攒 OOS）
=====================================================================
问题：体系有 20+ 个股池，但只有 6 个源有自带收益列/历史（pool_entries、wangzhe、
      reversal、jingjia、liangxue、双弦月度池）。其余池（乖离低买、一统建仓、
      双弦观察、信号仲裁、四维共振…）只有 latest 快照，**每天覆盖，不攒历史**
      → 永远算不出 OOS，也就无法判断哪个信号该留该砍。

做法：每个交易日把各池当日入池清单 append 到 data/perf_ledger.csv（追加型、去重），
      之后 perf_schema 统一回填收益 —— 时间越久，覆盖越全。

口径：只记录「当日入池」的 (date, source, code, name, price)，不记录理由/评分；
      收益由 perf_schema.trading_ret 统一算（入池日后第 h 个交易日收盘），
      与其它源同一口径，避免各自为政。

用法：
    python3 quant_scripts/perf_ledger.py                 # 用各 json 自带 date
    python3 quant_scripts/perf_ledger.py --date 2026-12-11
    python3 quant_scripts/perf_ledger.py --showsrc        # 只看各源今日条数
"""
import argparse
import csv
import json
import os
import sys
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LEDGER = "data/perf_ledger.csv"
COLS = ("date", "source", "code", "name", "price")

# (源名, 候选 json 路径, 列表键, 过滤函数)
ADAPTERS = [
    ("乖离低买", ["outputs/乖离低买_latest.json", "乖离低买_latest.json"], "hits", None),
    ("一统建仓", ["outputs/一统天下建仓区股池_latest.json", "一统天下建仓区股池_latest.json"],
     "results", lambda r: bool(r.get("in_now")) or (r.get("stars") or 0) >= 4),
    ("双弦观察", ["outputs/双弦观察池_latest.json", "双弦观察池_latest.json"], "entries",
     lambda r: (r.get("score") or 0) >= 60),
    ("信号仲裁", ["outputs/信号仲裁_latest.json", "信号仲裁_latest.json"], "ranked",
     lambda r: "★" in str(r.get("level") or "")),
    ("四维共振", ["outputs/四维共振_latest.json", "四维共振_latest.json"], "stocks",
     lambda r: "★★" in str(r.get("level") or "") or (r.get("score") or 0) >= 8),
    ("RSV强度", ["outputs/xihu_rsv_latest.json", "xihu_rsv_latest.json"], "top", None),
    ("涨停龙头", ["outputs/涨停概念排行_latest.json", "涨停概念排行_latest.json"], "leaders", None),
]


def norm_code(c):
    c = (c or "").strip()
    if c.startswith(("sh", "sz", "bj")) or c.startswith(("6", "0", "3", "8")):
        return c
    return c


def pick(d, *keys):
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return v
    return None


def extract(source, path, key, flt, force_date=None):
    if not os.path.exists(path):
        return [], None
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception:
        return [], None
    rows = d.get(key)
    if not isinstance(rows, list):
        rows = []
    dt = force_date or str(pick(d, "date", "data_date", "trade_date") or "")[:10]
    if not dt or len(dt) != 10:
        dt = force_date or datetime.date.today().isoformat()
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        try:
            if flt and not flt(r):
                continue
        except Exception:
            pass
        code = norm_code(str(pick(r, "code", "股票代码", "symbol") or ""))
        if not code:
            continue
        name = pick(r, "name", "股票名称", "stock_name")
        if not name and isinstance(r.get("risk"), dict):
            name = r["risk"].get("name")
        price = pick(r, "close", "price", "现价", "last")
        out.append({"date": dt, "source": source, "code": code,
                    "name": str(name or ""), "price": price if price is not None else ""})
    return out, dt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None, help="覆盖日期（默认取各 json 自带 date）")
    ap.add_argument("--out", default=LEDGER)
    ap.add_argument("--showsrc", action="store_true")
    a = ap.parse_args()

    old = []
    if os.path.exists(a.out):
        old = [_ for _ in csv.DictReader(open(a.out, encoding="utf-8-sig"))]
    seen = {(x["date"], x["source"], x["code"]) for x in old}
    new = []
    stat = []
    for source, paths, key, flt in ADAPTERS:
        rows, dt = [], None
        for p in paths:
            rows, dt = extract(source, p, key, flt, a.date)
            if rows:
                break
        added = 0
        for r in rows:
            k = (r["date"], r["source"], r["code"])
            if k in seen:
                continue
            seen.add(k)
            new.append(r)
            added += 1
        stat.append((source, len(rows), added, dt))

    print(f"{'源':8s} {'今日条数':>6s} {'新增':>4s}  日期")
    for s, n, ad, dt in stat:
        print(f"{s:8s} {n:>6d} {ad:>4d}  {dt or '—'}")
    print(f"账本合计新增 {len(new)} 条（原 {len(old)} 条）")

    if a.showsrc or not new:
        return 0
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    write_head = not os.path.exists(a.out)
    with open(a.out, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        if write_head:
            w.writeheader()
        for r in new:
            w.writerow({k: r.get(k, "") for k in COLS})
    print(f"→ {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
