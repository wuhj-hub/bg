#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""breadth_long.py —— 广度长历史（均线占比族 + 新高新低差）回补器
====================================================================
用途：为「西湖广度」报告里的历史分位提供 10 年基数。
  吸收自「西湖区的孩纸·几个数据对照」(2026-11-26) 的图表口径（均线占比 / BTI / 新高新低差 / 11年分位），
  但口径由本体系自算，不引用原文数值。

口径：
  逐股（沪深主板）用同花顺前复权全历史日线，计算每日：
    站上 MA5 / MA20 / MA50 / MA120 / MA250 的布尔（分母=该日均线可计算的股票数）
    创 250 日新高（H≥HHV(H,250) 且上市>60日）/ 新低（L<前250日最低）
  再按日聚合为「占比 / 家数」，得到约 10~11 年日频序列。

产出：
  outputs/breadth_long_history.json   {date: {ma5,ma20,ma50,ma120,ma250,new_high,new_low,net,total}}
  outputs/breadth_long_latest.json    {date, series_n, start, pct_rank{}, level{}}

成本：全主板 3129 只、12 并发约 30 分钟（同花顺全历史单次约 500KB/只）；月度刷新足够。
检查点：--cache-dir 下逐只 json 落盘，可断点续跑（同日重跑＝秒级重合）。

用法：
  python3 quant_scripts/breadth_long.py --pool all_mainboard.csv --years 11 --workers 12
  python3 quant_scripts/breadth_long.py --if-new-month        # CI 月度守门：本月已更新则直接退出
"""
import argparse, csv, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("fetchmod", os.path.join(HERE, "fetch.py"))
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)

MAS = [5, 20, 50, 120, 250]


def stock_rows(bars, since="2015-01-01", years=11):
    """单只股票 → {date: bits}，bits 编码 10 个百分比标志 + 新高/新低。
    bit 2j  = 该日 MA_j 可计算(has)
    bit 2j+1= 该日 close > MA_j(above)
    bit 10  = 创250日新高; bit 11 = 创250日新低
    """
    n = len(bars)
    if n < 30:
        return {}
    D = [b["date"] for b in bars]
    C = np.array([b["close"] for b in bars], dtype=float)
    H = np.array([b["high"] for b in bars], dtype=float)
    L = np.array([b["low"] for b in bars], dtype=float)
    if years:
        cut = f"{2026 - years + 1}-01-01" if False else since
    cs = np.concatenate([[0.0], np.cumsum(C)])
    idx = {}
    lo_i = 0
    if since:
        while lo_i < n and D[lo_i] < since:
            lo_i += 1
    # 250日窗口 max/min
    w = 250
    from numpy.lib.stride_tricks import sliding_window_view
    hh = np.full(n, np.nan)
    lo_prev = np.full(n, np.nan)
    if n >= w:
        hh[w - 1:] = sliding_window_view(H, w).max(axis=1)
    Lp = L[:-1]
    if len(Lp) >= w:
        lo_prev[w:] = sliding_window_view(Lp, w).min(axis=1)
    out = {}
    for i in range(lo_i, n):
        bits = 0
        for j, k in enumerate(MAS):
            if i + 1 >= k:
                bits |= 1 << (2 * j)
                ma = (cs[i + 1] - cs[i + 1 - k]) / k
                if C[i] > ma:
                    bits |= 1 << (2 * j + 1)
        if n >= w and i + 1 > 60 and not np.isnan(hh[i]) and H[i] >= hh[i] - 1e-9:
            bits |= 1 << 10
        if not np.isnan(lo_prev[i]) and L[i] < lo_prev[i]:
            bits |= 1 << 11
        out[D[i]] = bits
    return out


def work(code, cache_dir, since, years):
    p = os.path.join(cache_dir, f"{code}.json")
    if os.path.exists(p):
        return "cached"
    bars = fetch.ext_ths_kline(code, period="day", fq="qfq")
    if not bars:
        return "empty"
    rows = stock_rows(bars, since=since, years=years)
    if not rows:
        return "short"
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"code": code, "rows": sorted(rows.items())}, f, separators=(",", ":"))
    os.replace(tmp, p)
    return "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", default="all_mainboard.csv")
    ap.add_argument("--years", type=int, default=11)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--cache-dir", default="data/.bl")
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--if-new-month", action="store_true",
                    help="本月已刷新过则直接退出 0（CI 月度守门）")
    a = ap.parse_args()
    since = f"{2026 - a.years + 1}-01-01"
    _latest = os.path.join(a.outdir, "breadth_long_latest.json")
    if a.if_new_month and os.path.exists(_latest):
        try:
            _l = json.load(open(_latest, encoding="utf-8"))
            import datetime as _dt
            if str(_l.get("date", ""))[:7] == _dt.datetime.now().strftime("%Y-%m"):
                print(f"[SKIP] 本月已刷新（{_l['date']}，{_l['series_n']}日）", flush=True)
                return
        except Exception:
            pass
    codes = []
    with open(a.pool, encoding="utf-8-sig") as f:
        for r in csv.reader(f):
            if r and r[0].strip() and r[0].strip() != "code":
                codes.append(r[0].strip())
    os.makedirs(a.cache_dir, exist_ok=True)
    print(f"[INFO] pool={len(codes)} since={since} workers={a.workers}", flush=True)
    t0 = time.time()
    stat = {}
    with ThreadPoolExecutor(a.workers) as ex:
        for i, r in enumerate(ex.map(lambda c: work(c, a.cache_dir, since, a.years), codes), 1):
            stat[r] = stat.get(r, 0) + 1
            if i % 100 == 0:
                print(f"[{i}/{len(codes)}] {stat} {round(time.time()-t0)}s", flush=True)
    print("[DONE]", stat, round(time.time() - t0), "s", flush=True)

    # 合并
    acc = {}
    for fn in os.listdir(a.cache_dir):
        if not fn.endswith(".json"):
            continue
        try:
            d = json.load(open(os.path.join(a.cache_dir, fn), encoding="utf-8"))
        except Exception:
            continue
        for date, bits in d["rows"]:
            a2 = acc.get(date)
            if a2 is None:
                a2 = acc[date] = [0] * 12
            for b in range(12):
                if bits >> b & 1:
                    a2[b] += 1
    # 剔除样本残缺的末日（盘中/数据未更新时只有部分股票有当日 bar）
    ks_all = sorted(acc)
    if len(ks_all) > 20:
        import statistics as _st
        med = _st.median([acc[d][0] for d in ks_all[-60:]])
        while ks_all and acc[ks_all[-1]][0] < 0.8 * med:
            print(f"[WARN] 剔除残缺交易日 {ks_all[-1]}（样本 {acc[ks_all[-1]][0]} < 0.8×中位 {med:.0f}）", flush=True)
            ks_all.pop()
    hist = {}
    for date in ks_all:
        v = acc[date]
        rec = {}
        for j, k in enumerate(MAS):
            has, above = v[2 * j], v[2 * j + 1]
            rec[f"ma{k}"] = round(above / has * 100, 2) if has else None
            rec[f"n{k}"] = has
        rec["new_high"] = v[10]
        rec["new_low"] = v[11]
        rec["net"] = v[10] - v[11]
        rec["total"] = v[0]
        hist[date] = rec
    os.makedirs(a.outdir, exist_ok=True)
    json.dump(hist, open(os.path.join(a.outdir, "breadth_long_history.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    # 分位
    ks = sorted(hist)
    last = ks[-1]
    pr = {}
    for f in ("ma5", "ma20", "ma50", "ma120", "ma250", "net"):
        vals = [hist[d][f] for d in ks if hist[d].get(f) is not None]
        cur = hist[last][f]
        if vals and cur is not None:
            arr = np.array(vals, dtype=float)
            pr[f] = round(float((arr <= cur).mean() * 100), 1)
    latest = {"date": last, "series_n": len(ks), "start": ks[0],
              "pct_rank": pr,
              "level": {f: hist[last].get(f) for f in ("ma5", "ma20", "ma50", "ma120", "ma250", "net")}}
    json.dump(latest, open(os.path.join(a.outdir, "breadth_long_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("[OK]", latest, flush=True)


if __name__ == "__main__":
    main()
