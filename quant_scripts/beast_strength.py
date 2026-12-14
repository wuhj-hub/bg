#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
猛兽体系 · 标准化强度引擎（AI 版“扩展数据”）

把通达信的「基础公式 → 扩展数据横向排名 → RSR 合成」搬成可复现的 Python：
  1) 基础强度（时间序列）: RSV / SCI / SSV1 / SSV2 / RSL1
  2) 扩展数据（横截面）  : 每个交易日全样本排名 → 0~100 分位（等价 0-1000 归一化 /10）
  3) 合成强度            : RSR = 0.6 * SSV分位 + 0.4 * RSV分位
  4) 趋势模板            : 5 条 AND（VWA200 版）

数据源：
  - 日线：同花顺 d.10jqka.com.cn（后复权全历史）
  - 成交额：AMO 缺失，暂用 close*volume 近似（--amount approx），
            可切换 westock（真实 amount，但只有 250 根）

用法：
  python3 beast_strength.py --list --limit 300 --out out/
  python3 beast_strength.py --codes 600519,000001 --out out/
"""
import argparse
import json
import os
import pickle
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:
    def _hlmd(x):
        return x

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
THS = "https://d.10jqka.com.cn/v6/line/hs_{code}/02/all.js"
SINA_LIST = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             "Market_Center.getHQNodeData?page={page}&num=100&sort=symbol&asc=1&node=hs_a")
BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, "cache")
os.makedirs(CACHE, exist_ok=True)


def http_get(url, timeout=25, referer=None):
    h = {"User-Agent": UA}
    if referer:
        h["Referer"] = referer
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def parse_ths(d):
    """同花顺 all.js -> DataFrame(date, open, close, high, low, volume, amount)"""
    pf = float(d.get("priceFactor") or 100)
    raw = [int(x) for x in d["price"].split(",") if x.strip() != ""]
    dates_raw = [x for x in d["dates"].split(",") if x.strip()]
    vols_raw = d.get("volumn", "").split(",")
    years = []
    for y, n in d["sortYear"]:
        years.extend([int(y)] * int(n))
    n = min(len(raw) // 4, len(dates_raw), len(years), len(vols_raw))
    rows = []
    for i in range(n):
        b = 4 * i
        low = raw[b] / pf
        op = low + raw[b + 1] / pf
        hi = low + raw[b + 2] / pf
        cl = low + raw[b + 3] / pf
        mmdd = dates_raw[i]
        dt = "%04d-%02d-%02d" % (years[i], int(mmdd[:2]), int(mmdd[2:]))
        v = float(vols_raw[i]) if vols_raw[i] else 0.0
        rows.append((dt, op, cl, hi, low, v))
    df = pd.DataFrame(rows, columns=["date", "open", "close", "high", "low", "volume"])
    df = df[df["close"] > 0].reset_index(drop=True)
    df["amount"] = df["close"] * df["volume"]  # 近似成交额（元）
    return df


def fetch_one(code, name="", retries=2):
    """抓单只，返回 (code, name, df) 或 (code, name, None)"""
    cache_f = os.path.join(CACHE, "%s.pkl" % code)
    if os.path.exists(cache_f):
        try:
            with open(cache_f, "rb") as f:
                obj = pickle.load(f)
            return code, obj.get("name", name), obj["df"]
        except Exception:
            pass
    for k in range(retries + 1):
        try:
            s = http_get(THS.format(code=code), timeout=25)
            i, j = s.find("("), s.rfind(")")
            d = json.loads(s[i + 1:j])
            df = parse_ths(d)
            if len(df) < 30:
                return code, d.get("name", name), None
            with open(cache_f, "wb") as f:
                pickle.dump({"name": d.get("name", name), "df": df}, f)
            return code, d.get("name", name), df
        except Exception:
            if k < retries:
                time.sleep(0.6 + k)
    return code, name, None


def fetch_index(code="1A0001"):
    f = os.path.join(CACHE, "idx_%s.pkl" % code)
    if os.path.exists(f):
        with open(f, "rb") as fh:
            return pickle.load(fh)
    s = http_get(THS.format(code=code), timeout=25)
    i, j = s.find("("), s.rfind(")")
    d = json.loads(s[i + 1:j])
    # 指数 volume 字段可能为空，用 price 解析
    df = parse_ths(d)
    with open(f, "wb") as fh:
        pickle.dump(df, fh)
    return df


def stock_list(max_pages=60):
    cache = os.path.join(CACHE, "stock_list.pkl")
    if os.path.exists(cache):
        try:
            with open(cache, "rb") as f:
                old = pickle.load(f)
            if len(old) > 3000:
                return old
        except Exception:
            pass
    out = []
    for page in range(1, max_pages + 1):
        arr = None
        for k in range(3):
            try:
                txt = http_get(SINA_LIST.format(page=page), timeout=20,
                               referer="https://finance.sina.com.cn")
                arr = json.loads(txt)
                break
            except Exception:
                time.sleep(0.5 + k)
        if arr is None:
            continue          # 单页失败不放弃整份列表
        if len(arr) == 0:
            break
        for it in arr:
            code = str(it.get("code", ""))
            if code[:2] in ("60", "00", "30", "68"):
                out.append((code, it.get("name", "")))
        time.sleep(0.05)
    seen, res = set(), []
    for c, n in out:
        if c not in seen:
            seen.add(c)
            res.append((c, n))
    if len(res) > 3000:
        with open(cache, "wb") as f:
            pickle.dump(res, f)
    return res


# ---------------- 指标 ----------------

def rsum(s, n):
    return s.rolling(n, min_periods=n).sum()


def compute_features(df, idx_df, N=144):
    """时间序列特征。返回带特征列的 df（含 idx 对齐）"""
    d = df.copy()
    idx = idx_df[["date", "close"]].rename(columns={"close": "idx_close"})
    d = d.merge(idx, on="date", how="left")
    d["idx_close"] = d["idx_close"].ffill()

    c, h, l, a = d["close"], d["high"], d["low"], d["amount"]

    # RSV(N): 区间位置
    llv = l.rolling(N, min_periods=N).min()
    hhv = h.rolling(N, min_periods=N).max()
    rng = (hhv - llv).replace(0, np.nan)
    d["rsv"] = (c - llv) / rng * 100.0

    # SCI(N): (C-MA)/STD，无界，作者推荐的 RSV 替代
    ma = c.rolling(N, min_periods=N).mean()
    sd = c.rolling(N, min_periods=N).std(ddof=1).replace(0, np.nan)
    d["sci"] = (c - ma) / sd

    # SSV: VWAP 与标准化偏离（注意 STDD 用的是逐日 VWAP 序列）
    vwap = rsum(a * c, N) / rsum(a, N).replace(0, np.nan)
    dev = c - vwap
    stdd = np.sqrt(rsum(dev * dev, N) / (N - 1)).replace(0, np.nan)
    d["vwap"] = vwap
    d["ssv1"] = dev / vwap * 100.0
    d["ssv2"] = dev / stdd * 100.0

    # RSL: 个股/指数 的成交额加权标准化强度
    rs = c / d["idx_close"].replace(0, np.nan)
    vwrs = rsum(rs * a, N) / rsum(a, N).replace(0, np.nan)
    srs = np.sqrt(rsum((rs - vwrs) ** 2, N) / (N - 1)).replace(0, np.nan)
    d["rsl1"] = (rs - vwrs) / vwrs * 100.0
    d["rsl2"] = (rs - vwrs) / srs * 100.0

    # 免扩展数据版：《不做扩展数据，如何实现相对强度指标》
    # RSV1 = 自身区间位置；RSV2 = RSline(个股/指数) 的区间位置；RSVA = 两者平均
    llv_rs = rs.rolling(N, min_periods=N).min()
    hhv_rs = rs.rolling(N, min_periods=N).max()
    rng_rs = (hhv_rs - llv_rs).replace(0, np.nan)
    d["rsv_rsline"] = (rs - llv_rs) / rng_rs * 100.0
    d["rsva"] = (d["rsv"] + d["rsv_rsline"]) / 2.0

    # VWAP 的成交量口径（《成交量加权移动平均线VWAP》：SUM(V*C,N)/SUM(V,N)）
    d["vwma_vol"] = rsum(d["volume"] * c, N) / rsum(d["volume"], N).replace(0, np.nan)

    # VOL_金（量能三标记）：DBLV 倍量 / MINV 地量 / MAXV 天量
    # ISRED:=C>REF(C,1) AND C>O AND C>MA(C,200) AND C>MA(C,50)
    red = ((c > c.shift(1)) & (c > d["open"])
           & (c > c.rolling(200, min_periods=60).mean())
           & (c > c.rolling(50, min_periods=20).mean()))
    red_av = a.where(red, 0.0)
    d["is_red"] = red
    d["dblv"] = (a > a.rolling(3, min_periods=1).min() * 2) & red
    d["minv"] = ((a < red_av.rolling(22, min_periods=5).max() / 3)
                 & (a < red_av.rolling(13, min_periods=5).max() / 2) & red)
    d["maxv"] = (a >= a.rolling(200, min_periods=60).max() * 0.9998) & red

    # 伏击线（M=10）：VWA10 ± 3×SD(3日)
    vwa10 = rsum(a * c, 10) / rsum(a, 10).replace(0, np.nan)
    sd3 = (((c - vwa10) ** 2).rolling(3, min_periods=3).sum() / 3.0) ** 0.5
    d["vwa10"] = vwa10
    d["sd3"] = sd3
    d["lb10"] = vwa10 - 3 * sd3
    d["ub10"] = vwa10 + 3 * sd3

    # 趋势模板件
    d["vwa200"] = rsum(a * c, 200) / rsum(a, 200).replace(0, np.nan)
    d["vwa200_slope"] = d["vwa200"].diff(2)   # 近似 SLOPE(VWA200,2)>0
    d["hh233"] = h.rolling(233, min_periods=200).max()
    d["ll233"] = l.rolling(233, min_periods=200).min()
    return d


def xs_pct(s):
    """横截面百分位 0~100，等价扩展数据 0-1000 归一化 /10"""
    return s.rank(method="average", pct=True) * 100.0


def m8_series(d, n1=8, n2=21, n3=55, n4=144, n5=200):
    """M8 主图核心序列（按原文源码逐条实现）"""
    c = d["close"].astype(float)
    o = d["open"].astype(float)
    h = d["high"].astype(float)
    l = d["low"].astype(float)
    a = d["amount"].astype(float)
    v = d["volume"].astype(float)

    yc = c.shift(1)
    yh = h.shift(1)
    zh = h.shift(4)
    lw = np.minimum(l, yc)
    hc = (h + c) / 2.0
    lv = a.shift(1)

    ema8 = c.ewm(span=n1, adjust=False).mean()

    def vwa(n):
        return (a * c).rolling(n, min_periods=n).sum() / a.rolling(n, min_periods=n).sum()

    vwa20, vwa50 = vwa(n2), vwa(n3)
    vwa150, vwa200 = vwa(n4), vwa(n5)

    tr = np.maximum(h - l, np.maximum((h - yc).abs(), (l - yc).abs()))
    atr5 = tr.rolling(5).mean()

    # 避雷针（头部长阴线）
    bear_amt = a.where(c < yc, 0.0)
    bear_vol = v.where(c < yc, 0.0)
    ss1 = (c / h < 0.87) & (o > c) & (h > h.shift(1).rolling(55, min_periods=20).max())
    ss2 = v >= bear_vol.shift(1).rolling(13, min_periods=5).max()
    ss = ss1 & ss2

    # 持股线 HOLD
    htr = hc.rolling(10, min_periods=5).max() - tr.shift(1).rolling(12, min_periods=5).max()
    hold = htr.rolling(15, min_periods=5).max()

    # 警戒线
    bias3 = (c - vwa150) / vwa150 * 100
    llv_l = l.rolling(n4, min_periods=60).min()
    hhv_hc = hc.rolling(n4, min_periods=60).max()
    rsv1 = (c - llv_l) / (hhv_hc - llv_l).replace(0, np.nan) * 100
    safeline = rsv1 - 45

    # 蚂蚁上树
    ants = (((c > yc).rolling(15, min_periods=10).sum() >= 12)
            & (((c / yc - 1) >= 0.07).rolling(15, min_periods=10).sum() <= 1)
            & (c > o.rolling(15, min_periods=10).min() * 1.2)
            & (v > v.rolling(15, min_periods=10).mean() * 1.25))

    # RSL / RSLINE
    if "idx_close" in d.columns:
        rs = c / d["idx_close"].replace(0, np.nan)
    else:
        rs = pd.Series(1.0, index=d.index)
    vwrs = (rs * a).rolling(n4, min_periods=60).sum() / a.rolling(n4, min_periods=60).sum()
    rsl = (rs - vwrs) / vwrs * 100

    # 股魔趋势模板
    top = c > h.rolling(200, min_periods=100).max() * 0.65
    btt = c > l.rolling(200, min_periods=100).min() * 1.2
    onap = c > vwa200
    upap = vwa200.diff(2) > 0
    uprs = (rsv1 > 74) & (rsl > 0)
    gm = top & btt & onap & upap & uprs

    # 枢轴点
    turn = (hc > yh.rolling(2, min_periods=1).max()) & \
           (yc.rolling(4, min_periods=2).max() < zh.rolling(30, min_periods=10).max()) & \
           (c > ema8)
    redk = (c > yc * 1.01) & (c >= o) & ((c - lw) / (h - lw).replace(0, np.nan) > 0.4)
    incv = ((a > a.ewm(span=3, adjust=False).mean()) |
            ((a > a.rolling(3, min_periods=1).min()) &
             (a > bear_amt.rolling(6, min_periods=3).max() * 0.6)))
    crev = lv.rolling(5, min_periods=3).min() < lv.rolling(22, min_periods=10).max() * 0.66
    safe = (bias3 < safeline) & (c / c.rolling(8, min_periods=4).min() < 1.16)
    checkin = turn & redk & incv & crev & safe & gm
    checkout = (ema8 > c) & (ema8.shift(1) <= c.shift(1))

    # 超量首破年高
    hyear1 = h.shift(33).rolling(168, min_periods=60).max()
    hyear2 = h.shift(1).rolling(200, min_periods=100).max()
    tpk = (c > yc * 1.05) & ((c - lw) / (h - lw).replace(0, np.nan) > 0.5)
    hit = (hc > hyear1) & (hc > hyear2) & (hc < hyear1 * 1.2)
    vols = a >= a.rolling(200, min_periods=100).max() * 0.998
    hits = (hit & vols).rolling(50, min_periods=10).sum() < 2
    spng = tpk & hit & hits & vols & gm

    return {
        "ema8": ema8, "vwa20": vwa20, "vwa50": vwa50, "vwa150": vwa150, "vwa200": vwa200,
        "atr5": atr5, "hold": hold, "bias3": bias3, "rsv1": rsv1, "safeline": safeline,
        "ss": ss, "ants": ants, "rsl": rsl, "gm": gm,
        "checkin": checkin.fillna(False), "checkout": checkout.fillna(False),
        "spng": spng, "tr": tr,
    }


def pivot_state(d, m8=None):
    """M8 枢轴点（蓝钻）：TFILTER(CHECKIN, CHECKOUT, 1)"""
    if len(d) < 60:
        return False, -1, 0.0
    m = m8 if m8 is not None else m8_series(d)
    checkin = m["checkin"].values
    checkout = m["checkout"].values
    active, last = False, None
    for i in range(len(d)):
        if checkin[i] and not active:
            last = i
            active = True
        elif checkout[i] and active:
            active = False
    if last is None:
        return False, -1, 0.0
    days = len(d) - 1 - last
    price = float(d["high"].iloc[max(0, last - 1):last + 1].max())
    return (days <= 3), days, round(price, 2)


def build_snapshot(data, idx_df, N=144, min_date=None, asof=None, lag_days=10,
                   exclude_st=True):
    rows = []
    for code, (name, df) in data.items():
        if df is None or len(df) < 30:
            continue
        if exclude_st and ("ST" in str(name) or "退" in str(name)):
            continue
        f = compute_features(df, idx_df, N=N)
        if asof:
            f = f[f["date"] <= asof]
        if f.empty:
            continue
        last = f.iloc[-1]
        if pd.isna(last.get("rsv")) or pd.isna(last.get("ssv1")):
            continue
        if min_date and str(last["date"]) < min_date:
            continue
        if asof and str(last["date"]) < (pd.Timestamp(asof) - pd.Timedelta(days=lag_days)).strftime("%Y-%m-%d"):
            continue  # 长期停牌
        m8 = m8_series(f)
        pv, pdays, pprice = pivot_state(f, m8)
        rows.append({
            "code": code, "name": name, "date": last["date"], "close": last["close"],
            "rsv": last["rsv"], "sci": last["sci"], "ssv1": last["ssv1"], "ssv2": last["ssv2"],
            "rsl1": last["rsl1"], "rsl2": last["rsl2"], "vwap": last["vwap"],
            "vwma_vol": last["vwma_vol"], "rsv_rsline": last["rsv_rsline"], "rsva": last["rsva"],
            "vwa200": last["vwa200"], "vwa200_slope": last["vwa200_slope"],
            "hh233": last["hh233"], "ll233": last["ll233"],
            "dblv": bool(last["dblv"]), "minv": bool(last["minv"]), "maxv": bool(last["maxv"]),
            "dblv_20": int(f["dblv"].tail(20).sum()),
            "minv_20": int(f["minv"].tail(20).sum()),
            "maxv_20": int(f["maxv"].tail(20).sum()),
            "vwa10": last["vwa10"], "lb10": last["lb10"], "ub10": last["ub10"],
            "pivot": bool(pv), "pivot_days": int(pdays), "pivot_price": float(pprice),
            "hold": float(m8["hold"].iloc[-1]) if pd.notna(m8["hold"].iloc[-1]) else 0.0,
            "gm_trend": bool(m8["gm"].iloc[-1]),
            "ss": bool(m8["ss"].iloc[-1]), "ants": bool(m8["ants"].iloc[-1]),
            "spng": bool(m8["spng"].iloc[-1]),
        })
    snap = pd.DataFrame(rows)
    if snap.empty:
        return snap

    # 扩展数据：横截面排名
    snap["rsv_pct"] = xs_pct(snap["rsv"])
    snap["ssv_pct"] = xs_pct(snap["ssv1"])
    snap["sci_pct"] = xs_pct(snap["sci"])
    snap["rsl_pct"] = xs_pct(snap["rsl1"])
    # 【2026-12-10 对齐原文 RSR 2.0】0.6*SSV分位 + 0.4*RSVA（仅 SSV 做扩展数据，RSV 走免扩展的 RSVA）
    snap["rsr"] = 0.6 * snap["ssv_pct"] + 0.4 * snap["rsva"]
    snap["rsr_legacy"] = 0.6 * snap["ssv_pct"] + 0.4 * snap["rsv_pct"]  # 旧口径留档，便于对照
    snap["rsr_alt"] = 0.6 * snap["ssv_pct"] + 0.4 * snap["sci_pct"]  # SCI 版

    # 伏击线位置
    snap["dist_lb_pct"] = (snap["close"] / snap["lb10"] - 1) * 100
    snap["dist_vwa_pct"] = (snap["close"] / snap["vwa10"] - 1) * 100
    snap["dist_hold_pct"] = (snap["close"] / snap["hold"].replace(0, np.nan) - 1) * 100
    snap["ambush_zone"] = np.select(
        [snap["close"] > snap["ub10"], snap["dist_lb_pct"] <= 0,
         snap["dist_lb_pct"] <= 2, snap["dist_lb_pct"] <= 5],
        ["警戒区", "跌破伏击线", "贴伏击线", "伏击线上方"], default="远离")

    # 趋势模板 5 条
    c = snap["close"]
    snap["t_top"] = c > snap["hh233"] * 0.65
    snap["t_bttm"] = c > snap["ll233"] * 1.2
    snap["t_upap"] = c > snap["vwa200"]
    snap["t_slp"] = snap["vwa200_slope"] > 0
    snap["t_rs"] = (snap["rsl1"] > 0) & (snap["rsr"] > 80)
    snap["trend_pass"] = (snap[["t_top", "t_bttm", "t_upap", "t_slp", "t_rs"]]
                          .fillna(False).all(axis=1))
    for x in ["rsv", "ssv1", "ssv2", "sci", "rsl1", "rsr", "rsr_alt", "rsva",
              "rsv_rsline", "vwap", "vwma_vol", "vwa200",
              "vwa10", "lb10", "ub10", "dist_lb_pct", "dist_vwa_pct",
              "hold", "dist_hold_pct"]:
        snap[x] = snap[x].astype(float).round(2)
    return snap.sort_values("rsr", ascending=False).reset_index(drop=True)


def forward_returns(data, asof, fwd=20):
    """asof 次日开盘买入，第 fwd 个交易日收盘卖出（后复权收益，等同前复权）"""
    out = {}
    for code, (name, df) in data.items():
        sub = df[df["date"] > asof]
        if len(sub) < fwd:
            continue
        entry = float(sub.iloc[0]["open"])
        exitp = float(sub.iloc[fwd - 1]["close"])
        if entry > 0 and exitp > 0:
            out[code] = (exitp / entry - 1) * 100.0
    return out


def write_report(snap, outdir, N, n_total, n_fail, asof=None, fwd=None):
    os.makedirs(outdir, exist_ok=True)
    csv_f = os.path.join(outdir, "strength_snapshot.csv")
    snap.to_csv(csv_f, index=False, encoding="utf-8-sig")

    lines = []
    lines.append("# 猛兽体系 · 标准化强度截面（AI 版扩展数据）\n")
    lines.append("- 数据日：%s" % (snap["date"].max() if not snap.empty else "-"))
    if asof:
        lines.append("- 评估截面：%s（只用该日及以前数据，避免未来函数）" % asof)
    lines.append("- 样本：%d 只（取数失败 %d）｜周期 N=%d" % (len(snap), n_fail, N))
    lines.append("- RSR = 0.6×SSV1 分位 + 0.4×RSV 分位；分位=全样本横截面百分位（等价扩展数据 0-1000/10）")
    lines.append("- 成交额：close×volume 近似（同花顺无 AMO 字段）；价格为后复权\n")

    if snap.empty:
        lines.append("无有效样本。")
        open(os.path.join(outdir, "strength_report.md"), "w", encoding="utf-8").write(_hlmd("\n".join(lines)))
        return csv_f

    lines.append("## 一、分布")
    for col, label in [("rsr", "RSR(扩展数据)"), ("rsva", "RSVA(RSline)"),
                       ("ssv_pct", "SSV 分位"), ("rsv_pct", "RSV 分位")]:
        s = snap[col]
        lines.append("- %s：中位 %.1f｜P25 %.1f｜P75 %.1f｜≥85 占 %.1f%%" %
                     (label, s.median(), s.quantile(.25), s.quantile(.75), (s >= 85).mean() * 100))
    lines.append("- 两口径相关性：%.3f" % snap[["rsr", "rsva"]].corr().iloc[0, 1])
    lines.append("- 趋势模板通过：%d 只（%.1f%%）\n" %
                 (snap["trend_pass"].sum(), snap["trend_pass"].mean() * 100))

    if fwd and "fwd" in snap.columns:
        sub = snap.dropna(subset=["fwd"])
        lines.append("## 二、分层验证（未来 %d 交易日）" % fwd)
        if len(sub) < 20:
            lines.append("样本不足（%d）。" % len(sub))
        else:
            bins = [0, 50, 75, 85, 101]
            labels = ["<50", "50~75", "75~85", "≥85"]
            sub = sub.copy()
            sub["bucket"] = pd.cut(sub["rsr"], bins=bins, labels=labels, right=False)
            g = sub.groupby("bucket", observed=False)["fwd"]
            lines.append("| 分组 | 样本 | 均值% | 中位% | 胜率% |")
            lines.append("|---|---|---|---|---|")
            for b in labels:
                x = g.get_group(b) if b in g.groups else pd.Series(dtype=float)
                if len(x) == 0:
                    continue
                lines.append("| RSR %s | %d | %.2f | %.2f | %.1f |" %
                             (b, len(x), x.mean(), x.median(), (x > 0).mean() * 100))
            ic = sub[["rsr", "fwd"]].corr(method="spearman").iloc[0, 1]
            lines.append("\n- Spearman IC(RSR, 未来收益)：%.3f" % ic)
            lines.append("- 全样本均值 %.2f%%，胜率 %.1f%%\n" %
                         (sub["fwd"].mean(), (sub["fwd"] > 0).mean() * 100))

            lines.append("### 双口径对比")
            for col, label in [("rsr", "扩展数据版（全市场横截面分位）"),
                               ("rsva", "RSline 版（免扩展数据，个股/指数）")]:
                s2 = sub.dropna(subset=[col, "fwd"])
                if len(s2) < 20:
                    continue
                ic2 = s2[[col, "fwd"]].corr(method="spearman").iloc[0, 1]
                hi = s2[s2[col] >= 85]["fwd"]
                lines.append("- %s：IC %.3f｜≥85 组 n=%d，均值 %.2f%%，胜率 %.1f%%" %
                             (label, ic2, len(hi), hi.mean() if len(hi) else float("nan"),
                              (hi > 0).mean() * 100 if len(hi) else float("nan")))
            lines.append("")

    lines.append("## 二·补、VOL_金 量能标记")
    lines.append("- 今日：倍量 DBLV %d 只｜地量 MINV %d 只｜天量 MAXV %d 只" %
                 (int(snap["dblv"].sum()), int(snap["minv"].sum()), int(snap["maxv"].sum())))
    lines.append("- 近 20 日曾出现：倍量 %d 只｜地量 %d 只｜天量 %d 只\n" %
                 (int((snap["dblv_20"] > 0).sum()), int((snap["minv_20"] > 0).sum()),
                  int((snap["maxv_20"] > 0).sum())))
    flag = snap[snap["dblv"] | snap["minv"] | snap["maxv"]]
    if not flag.empty:
        lines.append("| 代码 | 名称 | 标记 | RSR | RSVA | 近20日倍量/地量 |")
        lines.append("|---|---|---|---|---|---|")
        for _, r in flag.head(25).iterrows():
            tags = "/".join([t for t, v in [("倍量", r["dblv"]), ("地量", r["minv"]), ("天量", r["maxv"])] if v])
            lines.append("| %s | %s | %s | %.1f | %.1f | %d/%d |" %
                         (r["code"], r["name"], tags, r["rsr"], r["rsva"],
                          r["dblv_20"], r["minv_20"]))
    lines.append("")

    lines.append("## 二·补2、伏击线（VWA10 ± 3σ）")
    lines.append("- LB=VWA10−3×SD3，LB 的宽度随 3 日偏离波动放大：趋势越强 LB 越远，贴线者多为低波动横盘股。")
    zc = snap["ambush_zone"].value_counts()
    lines.append("- 分布：" + "｜".join("%s %d 只" % (k, int(v)) for k, v in zc.items()) + "\n")
    near = snap[snap["ambush_zone"].isin(["贴伏击线", "伏击线上方"])].sort_values("dist_lb_pct")
    if near.empty:
        lines.append("无贴近伏击线的标的。")
    else:
        lines.append("| 代码 | 名称 | 收盘 | 伏击线LB | 距LB% | 距VWA% | RSR |")
        lines.append("|---|---|---|---|---|---|---|")
        for _, r in near.head(25).iterrows():
            lines.append("| %s | %s | %.2f | %.2f | %.2f | %.2f | %.1f |" %
                         (r["code"], r["name"], r["close"], r["lb10"], r["dist_lb_pct"],
                          r["dist_vwa_pct"], r["rsr"]))
    lines.append("")

    lines.append("## 二·补3、枢轴点（M8 蓝钻）")
    pv = snap[snap["pivot"]].sort_values("pivot_days")
    lines.append("- 近 3 日出现枢轴点：%d 只（变量假设见文档，GM_TREND 默认 True）\n" % len(pv))
    if not pv.empty:
        lines.append("| 代码 | 名称 | 收盘 | 支点价 | 距今(日) | RSR | RSVA |")
        lines.append("|---|---|---|---|---|---|---|")
        for _, r in pv.head(25).iterrows():
            lines.append("| %s | %s | %.2f | %.2f | %d | %.1f | %.1f |" %
                         (r["code"], r["name"], r["close"], r["pivot_price"],
                          r["pivot_days"], r["rsr"], r["rsva"]))
    lines.append("")

    lines.append("## 二·补4、M8 主图信号（持股线/避雷针/蚂蚁/超量首破年高）")
    lines.append("- GM_TREND 通过：%d 只｜今日避雷针 SS：%d 只｜蚂蚁上树 ANTS：%d 只｜超量首破年高 SPNG：%d 只" %
                 (int(snap["gm_trend"].sum()), int(snap["ss"].sum()),
                  int(snap["ants"].sum()), int(snap["spng"].sum())))
    below = snap[snap["dist_hold_pct"] < 0].sort_values("dist_hold_pct")
    lines.append("- 跌破持股线 HOLD：%d 只（HOLD 为止盈/止损线）\n" % len(below))
    if not below.empty:
        lines.append("| 代码 | 名称 | 收盘 | 持股线 | 距HOLD% | RSR |")
        lines.append("|---|---|---|---|---|---|")
        for _, r in below.head(15).iterrows():
            lines.append("| %s | %s | %.2f | %.2f | %.2f | %.1f |" %
                         (r["code"], r["name"], r["close"], r["hold"], r["dist_hold_pct"], r["rsr"]))
    sig = snap[snap["ss"] | snap["ants"] | snap["spng"]]
    if not sig.empty:
        lines.append("\n| 代码 | 名称 | 信号 | RSR |")
        lines.append("|---|---|---|---|")
        for _, r in sig.head(15).iterrows():
            tags = "/".join([t for t, v in [("避雷针", r["ss"]), ("蚂蚁上树", r["ants"]), ("超量首破年高", r["spng"])] if v])
            lines.append("| %s | %s | %s | %.1f |" % (r["code"], r["name"], tags, r["rsr"]))
    lines.append("")

    lines.append("## 三、RSR 前 30")
    lines.append("| # | 代码 | 名称 | 收盘 | RSR | RSVA | SSV分位 | RSV分位 | RSL1 | 趋势模板 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for i, r in snap.head(30).iterrows():
        lines.append("| %d | %s | %s | %.2f | %.1f | %.1f | %.1f | %.1f | %.1f | %s |" %
                     (i + 1, r["code"], r["name"], r["close"], r["rsr"], r["rsva"],
                      r["ssv_pct"], r["rsv_pct"], r["rsl1"], "✅" if r["trend_pass"] else "—"))

    lines.append("\n## 四、趋势模板通过（全部）")
    tp = snap[snap["trend_pass"]].head(50)
    if tp.empty:
        lines.append("无。")
    else:
        lines.append("| 代码 | 名称 | 收盘 | RSR | RSL1 | SSV分位 |")
        lines.append("|---|---|---|---|---|---|")
        for _, r in tp.iterrows():
            lines.append("| %s | %s | %.2f | %.1f | %.1f | %.1f |" %
                         (r["code"], r["name"], r["close"], r["rsr"], r["rsl1"], r["ssv_pct"]))

    lines.append("\n## 五、口径提醒")
    lines.append("- 分位依赖样本池：样本越小，分位越失真。生产环境应跑全市场（≥3000 只）。")
    lines.append("- STDD 采用逐日 VWAP 序列的平方和，与通达信 `SUM(POW((C-VWAP),2),N)` 一致。")
    lines.append("- 趋势模板的 `SLOPE(VWA200,2)>0` 用 2 日差分近似。")
    lines.append("- 价格后复权，绝对价位不可直接与行情软件对照。")
    open(os.path.join(outdir, "strength_report.md"), "w", encoding="utf-8").write(_hlmd("\n".join(lines)))
    return csv_f


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default="", help="逗号分隔代码；空则用 --list")
    ap.add_argument("--list", action="store_true", help="从新浪拉全 A 列表")
    ap.add_argument("--universe", default="", help="股票池 csv（如 all_mainboard.csv），优于 --list")
    ap.add_argument("--slim", action="store_true", help="只输出预筛必需列（体积小，适合入库）")
    ap.add_argument("--cache-dir", default="", help="缓存目录（默认 <BASE>/cache）")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--n", type=int, default=144, help="强度周期")
    ap.add_argument("--out", default=os.path.join(BASE, "out"))
    ap.add_argument("--min-date-lag", type=int, default=5, help="容忍停牌天数（自然日）")
    ap.add_argument("--asof", default="", help="评估截面日期 YYYY-MM-DD（回测用）")
    ap.add_argument("--fwd", type=int, default=0, help="未来 N 个交易日收益（配合 --asof）")
    ap.add_argument("--include-st", action="store_true", help="保留 ST（默认剔除）")
    args = ap.parse_args()

    global CACHE
    if args.cache_dir:
        CACHE = args.cache_dir
        os.makedirs(CACHE, exist_ok=True)

    if args.codes:
        pool = [(c.strip(), "") for c in args.codes.split(",") if c.strip()]
    elif args.universe and os.path.exists(args.universe):
        import csv as _csv
        codes, seen = [], set()
        with open(args.universe, encoding="utf-8-sig") as f:
            for row in _csv.reader(f):
                for cell in row:
                    m = re.search(r"(\d{6})", str(cell))
                    if m:
                        c = m.group(1)
                        if c not in seen:
                            seen.add(c)
                            codes.append(c)
                        break
        pool = [(c, "") for c in codes]
        if args.limit > 0:
            pool = pool[args.offset: args.offset + args.limit]
        print("池文件 %s → %d 只" % (args.universe, len(pool)), flush=True)
    else:
        print("拉取股票列表 ...", flush=True)
        pool = stock_list()
        print("全 A 列表 %d 只" % len(pool), flush=True)
        if args.limit > 0:
            pool = pool[args.offset: args.offset + args.limit]
    print("待抓取 %d 只" % len(pool), flush=True)

    data = {}
    fail = 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_one, c, n): (c, n) for c, n in pool}
        for k, fut in enumerate(as_completed(futs), 1):
            code, name, df = fut.result()
            if df is None:
                fail += 1
            else:
                data[code] = (name, df)
            if k % 50 == 0:
                print("  %d/%d 用时 %.0fs 失败 %d" % (k, len(pool), time.time() - t0, fail), flush=True)

    print("取数完成：%d 成功 / %d 失败，%.0fs" % (len(data), fail, time.time() - t0), flush=True)
    print("加载指数 ...", flush=True)
    idx = fetch_index("1A0001")

    # 数据日：取最新日期，允许停牌 lag
    asof = args.asof.strip() or None
    if asof:
        snap = build_snapshot(data, idx, N=args.n, asof=asof,
                              exclude_st=not args.include_st)
        if args.fwd > 0 and not snap.empty:
            fr = forward_returns(data, asof, args.fwd)
            snap["fwd"] = snap["code"].map(fr)
    else:
        latest = max(str(df["date"].iloc[-1]) for _, df in data.values())
        cut = (pd.Timestamp(latest) - pd.Timedelta(days=args.min_date_lag)).strftime("%Y-%m-%d")
        snap = build_snapshot(data, idx, N=args.n, min_date=cut,
                              exclude_st=not args.include_st)
    csv_f = write_report(snap, args.out, args.n, len(pool), fail, asof=asof,
                         fwd=(args.fwd if asof else None))
    if args.slim and not snap.empty and csv_f:
        _cols = [c for c in ["code", "name", "date", "close", "rsr", "rsva",
                             "ssv_pct", "rsv_pct", "trend_pass", "hold",
                             "pivot", "dist_lb_pct"] if c in snap.columns]
        snap[_cols].to_csv(csv_f, index=False, encoding="utf-8-sig")
    print("完成：%d 只有效 → %s" % (len(snap), csv_f))
    if not snap.empty:
        print(snap.head(10)[["code", "name", "close", "rsr", "ssv_pct", "rsv_pct", "trend_pass"]].to_string(index=False))


if __name__ == "__main__":
    main()
