#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""指数中期信号（陶博士体系 · 日线红绿灯 + 周线四周新高）

来源：
  《陶博士指数中期信号再优化》（鹰兔牛熊眼 2024-03-09）
  《手把手教你设置指数中期信号》（鹰兔牛熊眼 2024-11-24）

口径：
  日线版：收盘后统计「指数站上 EMA(C,20)」的个数（红）；红数 > 半数 → 信号成立
  周线版：每周末统计「指数创四周新高」的个数；> 半数 → 信号成立（用于验证确认）
  原文为 27 个指数、阈值 >14；通达信自编板块指数（880821 大盘股/880823 微盘股/
  880802 QFII/880801 基金重仓/880721 北向/8808205 高股息）外部取不到，
  本实现用 19 个可公开获取的指数，阈值按半数等比（≥10/19）。

注意：原文明确「中期信号对震荡行情不适用」，只用于规避主跌段。

输出：
  outputs/market_timing.json / .md
"""
# ⛔ 已停用（2026-12-12）：本脚本的「日线 EMA20 红绿灯 + 周线四周新高」口径已并入
#    quant_scripts/mid_signal.py v3（唯一实现）。quant_scan 不再调用本脚本；
#    保留仅为历史对照，产物 outputs/market_timing.json 已无消费方。
import argparse
import json
import os
import time
import urllib.request

import numpy as np
import pandas as pd

try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:
    def _hlmd(x):
        return x

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
THS = "https://d.10jqka.com.cn/v6/line/hs_{}/01/all.js"

IDX = [
    ("000001", "sh000001", "上证指数"), ("399001", "sz399001", "深证成指"),
    ("399106", "sz399106", "深证综指"), ("399006", "sz399006", "创业板指"),
    ("399102", "sz399102", "创业板综"), ("000016", "sh000016", "上证50"),
    ("000300", "sh000300", "沪深300"), ("399905", "sz399905", "中证500"),
    ("000852", "sh000852", "中证1000"), ("932000", "sh932000", "中证2000"),
    ("399005", "sz399005", "中小100"), ("399101", "sz399101", "中小综指"),
    ("399330", "sz399330", "深证100"), ("000688", "sh000688", "科创50"),
    ("000698", "sh000698", "科创100"), ("930050", "sh930050", "中证A50"),
    ("000922", "sh000922", "中证红利"), ("000159", "sh000159", "沪股通"),
    ("899050", "bj899050", "北证50"),
]

SINA_K = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
          "?symbol={}&scale=240&ma=no&datalen=320")


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def parse_ths(d):
    pf = float(d.get("priceFactor") or 100)
    raw = [int(x) for x in d["price"].split(",") if x.strip() != ""]
    dates = [x for x in d["dates"].split(",") if x.strip()]
    years = []
    for y, n in d["sortYear"]:
        years.extend([int(y)] * int(n))
    n = min(len(raw) // 4, len(dates), len(years))
    rows = []
    for i in range(n):
        b = 4 * i
        mmdd = dates[i]
        rows.append(("%04d-%02d-%02d" % (years[i], int(mmdd[:2]), int(mmdd[2:])),
                     raw[b] / pf + raw[b + 3] / pf))
    return rows


def fetch(code):
    for k in range(3):
        try:
            s = http_get(THS.format(code))
            i, j = s.find("("), s.rfind(")")
            rows = parse_ths(json.loads(s[i + 1:j]))
            if len(rows) >= 60:
                return pd.Series(dict(rows)).sort_index()
        except Exception:
            time.sleep(0.4 * (k + 1))
    return None


def fetch_sina(sym):
    try:
        arr = json.loads(http_get(SINA_K.format(sym)))
        if not arr:
            return None
        s = pd.Series({r["day"]: float(r["close"]) for r in arr}).sort_index()
        return s if len(s) >= 60 else None
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="outputs")
    args = ap.parse_args()

    daily, weekly, newlows, detail = [], [], [], []
    for code, sina_sym, name in IDX:
        s = fetch(code)
        src = "ths"
        if s is None or len(s) < 30:
            s = fetch_sina(sina_sym)
            src = "sina"
        if s is None or len(s) < 30:
            detail.append({"code": code, "name": name, "ok": False})
            continue
        s.index = pd.to_datetime(s.index)
        c = s.astype(float)
        ema20 = c.ewm(span=20, adjust=False).mean()
        red = bool(c.iloc[-1] >= ema20.iloc[-1])
        daily.append(red)

        w = c.resample("W-FRI").last().dropna()
        newhigh = newlow = False
        if len(w) >= 6:
            prev4hi = w.shift(1).rolling(4).max().iloc[-1]
            prev4lo = w.shift(1).rolling(4).min().iloc[-1]
            if pd.notna(prev4hi):
                newhigh = bool(w.iloc[-1] > prev4hi)
            if pd.notna(prev4lo):
                newlow = bool(w.iloc[-1] < prev4lo)
        weekly.append(newhigh)
        newlows.append(newlow)

        detail.append({"code": code, "name": name, "ok": True, "red": red,
                       "newhigh": newhigh, "newlow": newlow, "src": src, "close": round(float(c.iloc[-1]), 2),
                       "ema20": round(float(ema20.iloc[-1]), 2),
                       "dist_ema_pct": round((c.iloc[-1] / ema20.iloc[-1] - 1) * 100, 2),
                       "date": str(c.index[-1].date())})

    n = len(daily)
    if n < 8:
        print("可用指数过少（%d），放弃" % n)
        return
    red_n = int(sum(daily))
    nh_n = int(sum(weekly))
    nl_n = int(sum(newlows))
    half = n / 2.0

    d_on = red_n > half
    w_on = nh_n > half
    if d_on and w_on:
        state, light = "🟢 双确认（日线+周线均成立）", "GREEN"
    elif d_on and not w_on:
        state, light = "🟡 日线成立·周线待确认", "YELLOW"
    elif not d_on and w_on:
        state, light = "🟡 周线成立·日线已破", "YELLOW"
    else:
        state, light = "🔴 双未成立（回避/空仓区）", "RED"

    payload = {"date": detail[0].get("date") if detail else "",
               "n_index": n, "red_n": red_n, "newhigh_n": nh_n, "newlow_n": nl_n,
               "threshold": round(half, 1), "daily_on": d_on, "weekly_on": w_on,
               "light": light, "state": state, "detail": detail}
    os.makedirs(args.out, exist_ok=True)
    json.dump(payload, open(os.path.join(args.out, "market_timing.json"), "w",
                            encoding="utf-8"), ensure_ascii=False, indent=1)

    L = ["# 指数中期信号 · %s" % payload["date"], "",
         "> 陶博士体系（鹰兔牛熊眼版）：日线看站上 EMA20 的指数个数，周线看创四周新高的指数个数，过半即成立。",
         "> 原文 27 个指数（含通达信自编板块指数），本实现 19 个可公开获取的指数，阈值等比取半数。",
         "> **注意：中期信号不适用于震荡市，只用于规避主跌段。**", "",
         "## 结论", "",
         "| 项目 | 数值 | 成立？ |", "|---|---|---|",
         "| 日线：站上 EMA20 | %d/%d | %s |" % (red_n, n, "✅ 是" if d_on else "❌ 否"),
         "| 周线：创四周新高 | %d/%d | %s |" % (nh_n, n, "✅ 是" if w_on else "❌ 否"),
         "| 周线：创四周新低 | %d/%d | 参考（越低越弱） |" % (nl_n, n),
         "| 阈值 | >%.1f 个 | — |" % half, "",
         "**当前状态：%s**" % state, "",
         "## 明细", "",
         "| 指数 | 收盘 | EMA20 | 距 EMA | 日线 | 周线新高 | 周线新低 | 源 |",
         "|---|---|---|---|---|---|---|---|"]
    for r in detail:
        if not r.get("ok"):
            L.append("| %s | — | — | — | 无数据 | — |" % r["name"])
            continue
        L.append("| %s | %.2f | %.2f | %+.2f%% | %s | %s | %s | %s |"
                 % (r["name"], r["close"], r["ema20"], r["dist_ema_pct"],
                    "🔴红" if r["red"] else "🟢绿",
                    "新高" if r["newhigh"] else "—",
                    "新低" if r["newlow"] else "—", r.get("src", "")))
    open(os.path.join(args.out, "market_timing.md"), "w", encoding="utf-8").write(_hlmd("\n".join(L)))
    print("中期信号：日线 %d/%d、周线新高 %d/%d、周线新低 %d/%d → %s"
          % (red_n, n, nh_n, n, nl_n, n, state))
    print("→ %s" % os.path.join(args.out, "market_timing.md"))


if __name__ == "__main__":
    main()
