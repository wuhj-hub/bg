#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HTR 情绪指标（CI 自包含版）— 供 quant_scan 在猛兽扫描前运行

输出：
  outputs/htr_latest.json   {"date","htr10","htr20","htr40","sample"}
  outputs/htr_report.md

口径（原文）：股价回撤 ≤ N 日最大单日张力(TR%) 的股票占比；87 沸腾 / 50 相变 / 13 冰点。
数据：同花顺 d.10jqka.com.cn 全历史日线（后复权）。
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

THS = "https://d.10jqka.com.cn/v6/line/hs_{code}/02/all.js"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def parse_ths(d):
    pf = float(d.get("priceFactor") or 100)
    raw = [int(x) for x in d["price"].split(",") if x.strip() != ""]
    dates = [x for x in d["dates"].split(",") if x.strip()]
    vols = d.get("volumn", "").split(",")
    years = []
    for y, n in d["sortYear"]:
        years.extend([int(y)] * int(n))
    n = min(len(raw) // 4, len(dates), len(years), len(vols))
    rows = []
    for i in range(n):
        b = 4 * i
        low = raw[b] / pf
        mmdd = dates[i]
        rows.append(("%04d-%02d-%02d" % (years[i], int(mmdd[:2]), int(mmdd[2:])),
                     low + raw[b + 2] / pf, low, low + raw[b + 3] / pf, low + raw[b + 1] / pf))
    df = pd.DataFrame(rows, columns=["date", "high", "low", "close", "open"])
    return df[df["close"] > 0].reset_index(drop=True)


def fetch(code):
    for k in range(2):
        try:
            s = http_get(THS.format(code=code))
            i, j = s.find("("), s.rfind(")")
            d = json.loads(s[i + 1:j])
            df = parse_ths(d)
            if len(df) >= 60:
                return code, df
        except Exception:
            time.sleep(0.3 + k)
    return code, None


def load_universe(path, limit):
    out = []
    if path and os.path.exists(path):
        try:
            with open(path, encoding="utf-8-sig") as f:
                for row in csv.reader(f):
                    for cell in row:
                        m = re.search(r"(\d{6})", str(cell))
                        if m:
                            out.append(m.group(1))
                            break
                    if len(out) >= limit:
                        break
        except Exception:
            pass
    if not out:
        try:
            for page in range(1, 12):
                u = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                     "Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1&node=hs_a" % page)
                req = urllib.request.Request(u, headers={"User-Agent": UA,
                                                         "Referer": "https://finance.sina.com.cn"})
                arr = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore"))
                if not arr:
                    break
                for it in arr:
                    c = str(it.get("code", ""))
                    if c[:2] in ("60", "00", "30", "68"):
                        out.append(c)
                if len(out) >= limit:
                    break
        except Exception:
            pass
    return out[:limit]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="all_mainboard.csv")
    ap.add_argument("--limit", type=int, default=800)
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--out", default="outputs")
    args = ap.parse_args()

    codes = load_universe(args.universe, args.limit)
    print("universe %d" % len(codes), flush=True)
    if not codes:
        print("no universe")
        return

    series = {10: [], 20: [], 40: []}
    ok = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(fetch, c) for c in codes]
        for i, f in enumerate(as_completed(futs), 1):
            c, df = f.result()
            if df is None:
                continue
            if len(df) > 420:
                df = df.tail(420)
            close = df["close"].astype(float)
            high = df["high"].astype(float)
            low = df["low"].astype(float)
            c1 = close.shift(1)
            tr = np.maximum(high - low, np.maximum((high - c1).abs(), (low - c1).abs())) / c1.replace(0, np.nan) * 100
            idx = df["date"].astype(str).values
            for N in (10, 20, 40):
                trn = tr.rolling(N, min_periods=N).max()
                hh = high.rolling(N, min_periods=N).max()
                dd = (hh - close) / hh.replace(0, np.nan) * 100
                keep = (dd <= trn).astype(float)
                series[N].append(pd.Series(keep.values, index=idx, name=c))
            ok += 1
            if i % 200 == 0:
                print("  %d/%d ok %d" % (i, len(codes), ok), flush=True)

    print("valid %d" % ok, flush=True)
    if ok < 30:
        print("too few samples")
        return

    out = pd.DataFrame()
    for N in (10, 20, 40):
        M = pd.concat(series[N], axis=1)
        out["HTR%d" % N] = M.mean(axis=1) * 100
    out = out.sort_index().dropna(how="all").tail(300)
    if out.empty:
        print("empty")
        return

    os.makedirs(args.out, exist_ok=True)
    last = out.iloc[-1]
    payload = {"date": str(out.index[-1]),
               "htr10": round(float(last["HTR10"]), 2),
               "htr20": round(float(last["HTR20"]), 2),
               "htr40": round(float(last["HTR40"]), 2),
               "sample": int(ok)}
    json.dump(payload, open(os.path.join(args.out, "htr_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    def state(x):
        if x >= 87:
            return "沸腾"
        if x <= 13:
            return "冰点"
        return "偏暖" if x >= 50 else "偏冷"

    lines = ["# TR 广度情绪（HTR10/20/40）\n",
             "- 数据日：%s｜样本：%d 只" % (payload["date"], ok),
             "- 定义：股价回撤 ≤ N 日最大单日张力(TR%%) 的股票占比\n",
             "| 指标 | 数值 | 状态 |", "|---|---|---|"]
    for N in (10, 20, 40):
        k = "HTR%d" % N
        lines.append("| %s | %.2f | %s |" % (k, last[k], state(last[k])))
    lines.append("\n## 近 10 日\n")
    lines.append("| 日期 | HTR10 | HTR20 | HTR40 |")
    lines.append("|---|---|---|---|")
    for d, r in out.tail(10).iterrows():
        lines.append("| %s | %.2f | %.2f | %.2f |" % (d, r["HTR10"], r["HTR20"], r["HTR40"]))
    open(os.path.join(args.out, "htr_report.md"), "w", encoding="utf-8").write("\n".join(lines))
    print("HTR10 %.2f HTR20 %.2f HTR40 %.2f -> %s" % (payload["htr10"], payload["htr20"],
                                                      payload["htr40"], args.out))


if __name__ == "__main__":
    main()
