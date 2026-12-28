#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""周线 RSV（144 周）· 周更任务

为什么单独跑：144 周 ≈ 3 年，需 750+ 根日线，westock 单只只给 250 根。
本脚本用同花顺全历史日线（后复权），全市场约 12~20 分钟，故每周跑一次、存盘复用。

输出：
  outputs/weekly_rsv_144.csv   code,name,w_rsv144,w_pos144,weeks,last_week
  outputs/weekly_rsv_144.md    摘要（强势/弱势分布）

用法：
  python3 quant_scripts/weekly_rsv_144.py --limit 300 --out outputs          # 抽样验证
  python3 quant_scripts/weekly_rsv_144.py --universe all --out outputs       # 全量
"""
import argparse
import csv
import json
import os
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

import sys

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
THS = "https://d.10jqka.com.cn/v6/line/hs_{}/02/all.js"
# 2026-12-28：同花顺 all.js 已要求 Referer，不带直接 403（12-26/12-28 两次全市场 0 有效）
THS_HEADERS = {"User-Agent": UA, "Referer": "https://stockpage.10jqka.com.cn/"}
SINA_LIST = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData?page={}&num=100&sort=symbol&asc=1&node=hs_a")
SINA_COUNT = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
              "Market_Center.getHQNodeStockCount?node=hs_a")


def http_get(url, timeout=25, headers=None):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def parse_ths(d):
    """同花顺 4 数差分编码 → date/close"""
    pf = float(d.get("priceFactor") or 100)
    raw = [int(x) for x in d["price"].split(",") if x.strip() != ""]
    dates = [x for x in d["dates"].split(",") if x.strip()]
    years = []
    for y, n in d["sortYear"]:
        years.extend([int(y)] * int(n))
    n = min(len(raw) // 4, len(dates), len(years))
    out = []
    for i in range(n):
        b = 4 * i
        low = raw[b] / pf
        mmdd = dates[i]
        out.append(("%04d-%02d-%02d" % (years[i], int(mmdd[:2]), int(mmdd[2:])),
                    low + raw[b + 3] / pf))
    return out


def sina_total():
    try:
        t = http_get(SINA_COUNT)
        m = re.search(r"(\d{3,6})", t)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def sina_pool():
    out, seen = [], set()
    for page in range(1, 70):
        for _ in range(3):
            try:
                arr = json.loads(http_get(SINA_LIST.format(page)))
                break
            except Exception:
                arr = None
                time.sleep(0.8)
        if not arr:
            continue
        for it in arr:
            c = str(it.get("code", ""))
            if len(c) == 6 and c.isdigit() and c not in seen:
                seen.add(c)
                out.append((c, str(it.get("name", ""))))
        if len(arr) < 100:
            break
    return out


import threading
STAT = {"t0": time.time(), "budget": 2400, "fb": 0}
_FB_LOCK = threading.Lock()
FALLBACK_MAX = 400          # 腾讯兜底最多尝试只数（避免退市股拖死整个 job）


def over_budget():
    return STAT["budget"] > 0 and (time.time() - STAT["t0"]) > STAT["budget"]


def fetch_one_tx(code):
    """兜底：腾讯 fqkline 800 根日线（≈3.2 年 ≥144 周），前复权。"""
    with _FB_LOCK:
        STAT["fb"] += 1
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from fetch import ext_fqkline
        d = ext_fqkline([code], period="day", count=800, fq="qfq", workers=1)
        bars = None
        for v in (d or {}).values():
            bars = v
            break
        if bars and len(bars) >= 500:
            return [(b["date"], b["close"]) for b in bars if b.get("close")]
    except Exception:
        pass
    return None


def fetch_one(code):
    """主源=腾讯 qfq 800 日线（≈171 周 ≥144 周）；同花顺作兜底。
    2026-12-28：同花顺 all.js 对 GitHub runner IP 返回 403（12-26/12-28 全市场 0 有效），故主副调换。"""
    if over_budget():                       # 超时预算 → 快速跳过，保住已有结果（不拖死 job）
        return code, None
    rows = fetch_one_tx(code)
    if rows:
        return code, rows
    for k in range(2):
        try:
            s = http_get(THS.format(code), headers=THS_HEADERS)
            i, j = s.find("("), s.rfind(")")
            rows = parse_ths(json.loads(s[i + 1:j]))
            if len(rows) >= 120:
                return code, rows
        except Exception:
            time.sleep(0.5 + k)
    return code, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="all", help="all=新浪沪深全A（含北交所）；或 csv")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--weeks", type=int, default=144)
    ap.add_argument("--out", default="outputs")
    ap.add_argument("--budget", type=int, default=2400, help="扫描软预算(秒)，超时后跳过剩余股票，用已有结果出报告")
    args = ap.parse_args()
    STAT["budget"] = args.budget
    STAT["t0"] = time.time()

    if args.universe == "all":
        pool = sina_pool()
        total = sina_total()
        print("新浪 hs_a 总数 %s ｜ 实取 %d ｜ 缺失 %d" % (total or "?", len(pool), max(0, (total or len(pool)) - len(pool))), flush=True)
    else:
        pool = []
        with open(args.universe, encoding="utf-8-sig") as f:
            for row in csv.reader(f):
                for cell in row:
                    m = re.search(r"(\d{6})", str(cell))
                    if m:
                        pool.append((m.group(1), ""))
                        break
        print("池文件 %d 只" % len(pool), flush=True)

    if args.limit > 0:
        pool = pool[:args.limit]

    rows, fail = [], 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_one, c): (c, n) for c, n in pool}
        for i, f in enumerate(as_completed(futs), 1):
            code, recs = f.result()
            if recs is None:
                fail += 1
            else:
                try:
                    df = pd.DataFrame(recs, columns=["date", "close"])
                    df["date"] = pd.to_datetime(df["date"])
                    w = df.set_index("date")["close"].resample("W-FRI").last().dropna()
                    if len(w) < 20:
                        fail += 1
                    else:
                        seg = w.tail(args.weeks)
                        lo, hi = float(seg.min()), float(seg.max())
                        if hi > lo:
                            rows.append({"code": code,
                                         "w_rsv144": round((float(w.iloc[-1]) - lo) / (hi - lo) * 100, 1),
                                         "w_pos144": round(len(seg) / float(args.weeks) * 100, 1),
                                         "weeks": int(len(w)),
                                         "last_week": str(w.index[-1].date()),
                                         "last_day": str(df["date"].max().date())})
                        else:
                            fail += 1
                except Exception:
                    fail += 1
            if i % 300 == 0:
                print("  %d/%d 成功 %d 失败 %d %.0fs" % (i, len(pool), len(rows), fail, time.time() - t0), flush=True)

    print("完成：%d 只有效 / %d 只，失败 %d，%.0fs" % (len(rows), len(pool), fail, time.time() - t0), flush=True)
    if len(rows) < 30 or (len(pool) > 200 and len(rows) < len(pool) * 0.4):
        print("::error:: 有效样本过少（有效 %d / 池 %d / 失败 %d），放弃写入并保留旧报告" % (len(rows), len(pool), fail))
        sys.exit(1)

    out = pd.DataFrame(rows).merge(pd.DataFrame(pool, columns=["code", "name"]), on="code", how="left")

    # 2026-12-28：补「现价」列（腾讯快照，不复权真实价；同花顺是后复权价不可用）供低价标红
    px = {}
    try:
        import sys as _sys
        _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from fetch import quote as _fq
        _q = _fq(sorted(out["code"].astype(str).tolist()))
        px = {str(k)[-6:]: v.get("price") for k, v in _q.items() if v.get("price")}
        print("现价快照 %d / %d" % (len(px), len(out)), flush=True)
    except Exception as e:
        print("现价获取失败（不影响 RSV 结果）：%s" % e, flush=True)
    out["close"] = out["code"].astype(str).map(lambda c: px.get(c))

    os.makedirs(args.out, exist_ok=True)
    p_csv = os.path.join(args.out, "weekly_rsv_144.csv")
    out.to_csv(p_csv, index=False, encoding="utf-8-sig")

    s = out["w_rsv144"]
    L = ["# 周线 RSV（144 周）· %s" % out["last_day"].max(), "",
         "- 样本：%d 只（失败 %d）｜口径：周收盘在最近 144 周的区间位置（前复权·腾讯 800 日线）" % (len(out), fail),
         "- 分档：≥85 强（3 年高位）/ 65~85 偏强 / 35~65 中枢 / <35 弱", "",
         "| 区间 | 只数 | 占比 |", "|---|---|---|"]
    for lab, m in [("≥85 三年高位", s >= 85), ("65~85", (s >= 65) & (s < 85)),
                   ("35~65", (s >= 35) & (s < 65)), ("<35 三年低位", s < 35)]:
        L.append("| %s | %d | %.1f%% |" % (lab, int(m.sum()), m.mean() * 100))
    L.append("")
    L.append("**周线最强 15 只**：")
    L.append("")
    L.append("⚠️ 现价标红：🔴 = 现价 < 15 元")
    L.append("")
    L.append("| 代码 | 名称 | 现价 | 周RSV144 | 周数 |")
    L.append("|---|---|---|---|---|")
    for r in out.nlargest(15, "w_rsv144").itertuples():
        p = getattr(r, "close", None)
        pt = ("%.2f" % p) if isinstance(p, float) and p == p else "—"
        L.append("| %s | %s | %s | %.1f | %d |" % (r.code, r.name, pt, r.w_rsv144, r.weeks))
    md = "\n".join(L)
    try:
        from md_hl import hl_prices_in_md
        md = hl_prices_in_md(md)
    except Exception as e:
        print("md_hl 跳过：%s" % e, flush=True)
    open(os.path.join(args.out, "weekly_rsv_144.md"), "w", encoding="utf-8").write(md)
    print("周线RSV144 → %s（中位 %.1f）" % (p_csv, s.median()))


if __name__ == "__main__":
    main()
