#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
入牛时点 · 月×周×日 三重滤网（主板 + 价格<15）
=============================================
口径（2026-12-10 定稿）：
  月线：用**上一个完整月**判定（不含本月未完成K）
  周线：用**上一个完整周**判定
  日线：用**最新交易日**（进行中）
  入牛：MA5/10/20/30 全向上 且 DIF(EMA10−EMA22) 向上
  筛选：仅主板（all_mainboard.csv）· 真实价格 < --max-price（默认 15）

数据源：
  月线/周线：同花顺 v6 全历史（后复权）
  日线 + 现价：westock kline 250 根（真实价）

用法：
  python3 quant_scripts/inbull_triple.py --max-price 15 --out outputs
"""
import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch import ext_ths_kline, kline  # noqa

try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:
    def _hlmd(x):
        return x

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ema(s, n):
    a = 2.0 / (n + 1)
    o = np.empty(len(s))
    p = s[0]
    o[0] = p
    for i in range(1, len(s)):
        p = p + a * (s[i] - p)
        o[i] = p
    return o


def bull_series(C):
    C = np.asarray(C, float)
    n = len(C)
    out = np.zeros(n, bool)
    if n < 35:
        return out
    s = pd.Series(C)
    ma = {k: s.rolling(k).mean().values for k in (5, 10, 20, 30)}
    dif = ema(C, 10) - ema(C, 22)
    ok = np.ones(n - 1, bool)
    for k in (5, 10, 20, 30):
        a, b = ma[k][1:], ma[k][:-1]
        ok &= np.where(np.isnan(a) | np.isnan(b), True, a > b)
    ok &= (dif[1:] > dif[:-1])
    out[1:] = ok
    return out


def last_entry(bs, idx):
    ev = [idx[i] for i in range(len(bs)) if bs[i] and (i == 0 or not bs[i - 1])]
    return ev[-1] if ev else None


def _pref(c):
    return ("sh" if c[:2] in ("60", "68") else "sz") + c


def load_universe(path):
    df = pd.read_csv(path, dtype=str)
    col = "code" if "code" in df.columns else df.columns[0]
    nm = "name" if "name" in df.columns else (df.columns[1] if len(df.columns) > 1 else None)
    out = []
    for _, r in df.iterrows():
        c = str(r[col]).strip()
        c6 = c[-6:]
        if c6[:2] not in ("60", "00"):
            continue
        out.append((c6, str(r[nm]).strip() if nm else c6))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-price", type=float, default=15.0)
    ap.add_argument("--out", default="outputs")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--universe", default="")
    args = ap.parse_args()
    t0 = time.time()

    uni_path = args.universe or os.path.join(ROOT, "all_mainboard.csv")
    uni = load_universe(uni_path)
    if args.limit:
        uni = uni[:args.limit]
    print("主板 %d 只" % len(uni), flush=True)
    codes = [c for c, _ in uni]
    nm = dict(uni)

    def grab_m(c):
        try:
            b = ext_ths_kline(c, period="month", fq="hfq", timeout=30, retries=3)
            return c, b
        except Exception:
            return c, None

    def grab_w(c):
        try:
            b = ext_ths_kline(c, period="week", fq="hfq", timeout=30, retries=3)
            return c, b
        except Exception:
            return c, None

    # ---- 月线 ----
    M = {}
    with ThreadPoolExecutor(args.workers) as ex:
        for n, (c, b) in enumerate(ex.map(grab_m, codes), 1):
            if b and len(b) >= 40:
                M[c] = b
            if n % 500 == 0:
                print("  月线 %d/%d（有效 %d）%.0fs" % (n, len(codes), len(M), time.time() - t0), flush=True)
    print("月线完成 %d 只 %.0fs" % (len(M), time.time() - t0), flush=True)

    # ---- 周线 ----
    W = {}
    with ThreadPoolExecutor(args.workers) as ex:
        for n, (c, b) in enumerate(ex.map(grab_w, codes), 1):
            if b and len(b) >= 40:
                W[c] = b
            if n % 500 == 0:
                print("  周线 %d/%d（有效 %d）%.0fs" % (n, len(codes), len(W), time.time() - t0), flush=True)
    print("周线完成 %d 只 %.0fs" % (len(W), time.time() - t0), flush=True)

    # ---- 日线（westock 批量 100）----
    D = {}
    for i in range(0, len(codes), 100):
        chunk = codes[i:i + 100]
        try:
            got = kline([_pref(c) for c in chunk], period="day", limit=250)
        except Exception:
            got = {}
        for c in chunk:
            bars = (got or {}).get(_pref(c)) or (got or {}).get(c)
            if bars and len(bars) >= 150:
                D[c] = bars
        if (i // 100 + 1) % 10 == 0:
            print("  日线 %d/%d（有效 %d）%.0fs" % (min(i + 100, len(codes)), len(codes), len(D), time.time() - t0), flush=True)
        time.sleep(0.15)
    print("日线完成 %d 只 %.0fs" % (len(D), time.time() - t0), flush=True)

    # ---- 判定 ----
    rows = []
    for c in codes:
        bm, bw, bd = M.get(c), W.get(c), D.get(c)
        if not bd:
            continue
        cm = [x["close"] for x in bm] if bm else None
        cw = [x["close"] for x in bw] if bw else None
        cd = [float(x.get("close") or x.get("last") or 0) for x in bd]
        if not cd or cd[-1] <= 0:
            continue
        m_cur = m_done = w_cur = w_done = False
        em = ew = None
        if cm and len(cm) >= 40:
            bs = bull_series(cm)
            m_cur, m_done = bool(bs[-1]), bool(bs[-2])
            em = last_entry(bs, [x["date"] for x in bm])
        if cw and len(cw) >= 40:
            bs = bull_series(cw)
            w_cur, w_done = bool(bs[-1]), bool(bs[-2])
            ew = last_entry(bs, [x["date"] for x in bw])
        bsd = bull_series(cd)
        d_cur = bool(bsd[-1])
        rows.append(dict(code=c, name=nm.get(c, c), close=round(cd[-1], 2),
                         m_cur=m_cur, m_done=m_done, w_cur=w_cur, w_done=w_done, d_cur=d_cur,
                         em=em, ew=ew, date=bd[-1].get("date")))
    df = pd.DataFrame(rows)
    if df.empty:
        print("[ERR] 无有效样本")
        return 1

    A = df[(df.m_done) & (df.w_done) & (df.d_cur) & (df.close < args.max_price)]
    B = df[(df.m_cur) & (df.w_cur) & (df.d_cur) & (df.close < args.max_price)]
    allA = df[(df.m_done) & (df.w_done) & (df.d_cur)]
    print("样本 %d｜三周期(全部) %d｜价格<%.0f 后 %d｜旧口径(全当前K) %d"
          % (len(df), len(allA), args.max_price, len(A), len(B)), flush=True)

    os.makedirs(args.out, exist_ok=True)
    d0 = str(df["date"].max())
    A.to_csv(os.path.join(args.out, "入牛三重滤网_%s.csv" % d0), index=False, encoding="utf-8-sig")

    L = ["# 入牛时点 · 月×周×日（三重滤网）· 主板·价格<%.0f元 · %s" % (args.max_price, d0), ""]
    L.append("> 月线=上一个完整月 + 周线=上一完整周 + 日线=最新交易日；入牛=MA5/10/20/30全向上 且 DIF向上")
    L.append("> 数据：同花顺后复权月/周线全历史 + westock 日线 250 根（价格用真实收盘价）")
    L.append("")
    L.append("## 一、三周期共振 + 价格<%.0f（%d 只）" % (args.max_price, len(A)))
    L.append("")
    if len(A):
        L.append("| # | 代码 | 名称 | 收盘 | 入牛月 | 入牛周 |")
        L.append("|---:|---|---|---:|---:|:---|")
        for i, r in enumerate(A.sort_values("close").itertuples(), 1):
            L.append("| %d | %s | %s | %.2f | %s | %s |" % (i, r.code, r.name, r.close, r.em or "—", r.ew or "—"))
    else:
        L.append("（无）")
    L.append("")
    L.append("## 二、三周期共振但不满足价格条件（%d 只）" % len(allA[allA.close >= args.max_price]))
    L.append("")
    hi = allA[allA.close >= args.max_price].sort_values("close")
    if len(hi):
        L.append("| 代码 | 名称 | 收盘 | 入牛月 | 入牛周 |")
        L.append("|---|---|---:|---:|:---|")
        for r in hi.head(40).itertuples():
            L.append("| %s | %s | %.2f | %s | %s |" % (r.code, r.name, r.close, r.em or "—", r.ew or "—"))
    else:
        L.append("（无）")
    L.append("")
    L.append("## 三、口径与限制")
    L.append("")
    L.append("- 月/周线用上一完整周期，避免\"三根末K共用同一当前价\"的伪独立")
    L.append("- 价格用真实收盘价（非复权价）筛选")
    L.append("- 日线入牛对 DIF 转向敏感，当日 ✓ 次日可能 ❌")
    L.append("")
    p = os.path.join(args.out, "入牛三重滤网_%s.md" % d0)
    open(p, "w", encoding="utf-8").write(_hlmd("\n".join(L)))
    print("[OK] %s" % p)
    try:
        print(A.head(20)[["code", "name", "close", "em", "ew"]].to_string(index=False))
    except Exception:
        pass
    print("总耗时 %.0fs" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
