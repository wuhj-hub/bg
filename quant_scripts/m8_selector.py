#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
选股器（蓝钻 / 枢轴点）— 向量化版

蓝钻：DRRR + DRSS + 缩量 PV + 底分型 + 动量
枢轴点：用户 2026-12-06 的选股器版（与 M8 主图分开）

依赖 beast_screener 的 calc_ssv / calc_rsl
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import beast_screener as bs


def _slope_conv(y, n):
    """n 日线性回归斜率（卷积，O(N)）"""
    x = np.arange(n, dtype=float)
    xm = x.mean()
    den = ((x - xm) ** 2).sum()
    if den == 0:
        return np.zeros(max(0, len(y) - n + 1))
    w = (x - xm) / den
    return np.convolve(y, w[::-1], mode="valid")


def _rs_d_series(df, index_df, n=5):
    m = dict(zip(index_df["date"].astype(str), index_df["close"].astype(float)))
    idx_c = df["date"].astype(str).map(m).ffill()
    c = df["close"].astype(float).values
    ic = idx_c.values
    rs = c / ic
    valid = np.isfinite(rs)
    if valid.sum() < n + 5:
        return None, None
    first = int(np.argmax(valid))
    c2, ic2, rs2 = c[first:], ic[first:], rs[first:]
    base = slice(n - 1, None)
    rr = _slope_conv(rs2, n) / rs2[base] * 1000
    dr = (_slope_conv(ic2, n) / ic2[base] - _slope_conv(c2, n) / c2[base]) * 1000
    return rr, dr


def _pv_series(df, n1=2, n2=4, m=13):
    c = df["close"].astype(float)
    a = df["amount"].astype(float)
    zf = c.pct_change()
    hi = np.maximum(df["high"].astype(float), c.shift(1))
    lw = np.minimum(df["low"].astype(float), c.shift(1))
    bsr = (c - c.shift(1)).abs() / (hi - lw).replace(0, np.nan)
    pv2 = (bsr * zf * a / a.rolling(n1).mean()).rolling(n1).sum() * 100
    pv3 = (zf * a / a.rolling(m).min().replace(0, np.nan)).rolling(n2).sum() * 100
    return pv2, pv3


def calc_blue_diamond(df, index_df=None):
    res = {"blue": False, "dr": 0, "rr": 0, "pv2": 0, "pv3": 0,
           "diamo_b": False, "diamo_g": False, "drrr": False, "drss": False,
           "xz_pv": False, "qz_pv": False, "turn": False, "ored": False, "tren": False}
    if df is None or len(df) < 60 or index_df is None:
        return res

    rr_s, dr_s = _rs_d_series(df, index_df, 5)
    if rr_s is None or len(dr_s) < 2:
        return res
    dr, rr = float(dr_s[-1]), float(rr_s[-1])
    dr_prev, rr_prev = float(dr_s[-2]), float(rr_s[-2])
    drrr = (dr > rr) or (rr <= dr_prev and rr > dr)
    drss = (dr < dr_prev) and abs(dr) < 20

    pv2_s, pv3_s = _pv_series(df)
    pv2, pv3 = float(pv2_s.iloc[-1]), float(pv3_s.iloc[-1])
    xz_pv = abs(pv2) < 6
    qz_pv = float(pv3_s.rolling(30, min_periods=10).max().iloc[-1]) > 18

    c = df["close"].astype(float); o = df["open"].astype(float)
    h = df["high"].astype(float); l = df["low"].astype(float)
    a = df["amount"].astype(float)
    lc, ll, lh = c.shift(1), l.shift(1), h.shift(1)
    lw = np.minimum(l, lc)
    tc = (h + l + c + o) / 4.0

    redk = (c >= lc) & (h > h.shift(1)) & (c > o.shift(1)) & (tc > tc.shift(1))
    greenk = (c < lc) & (l < l.shift(1)) & (tc < tc.shift(1))

    redk_v = redk.fillna(False).values
    idx = np.arange(len(df))
    last_red = np.maximum.accumulate(np.where(redk_v, idx, -1))
    n0 = np.where(last_red >= 0, idx - last_red, 0)
    redv = a.values[np.maximum(idx - n0, 0)]
    rgv = np.where(greenk.fillna(False).values, a.values > redv, False)

    turn = (h > lh) & ((c - lw) > (h - lw) * 0.33)
    ored = (c > o).rolling(2, min_periods=1).sum() > 0

    ssv = bs.calc_ssv(df)
    rsl = bs.calc_rsl(df, index_df)
    tren = (ssv.get("ssv1", 0) > 0) and (rsl.get("rsl1", 0) > 0)

    bttm1 = ((c < c.rolling(22, min_periods=10).max() * 0.97) &
             (l / l.rolling(9, min_periods=5).min() < 1.05) &
             ((l > l.shift(1)).rolling(7, min_periods=5).sum() <= 3))
    minv = ((a < a.where(redk, 0).rolling(22, min_periods=10).max() * 0.28) &
            (a < a.rolling(18, min_periods=10).min() * 1.7) &
            (a < a.rolling(12, min_periods=6).max() * 0.55))
    bttm2 = ((c > h.rolling(22, min_periods=10).max() * 0.87) &
             (tc < c.rolling(22, min_periods=10).max() * 0.97) &
             (l < l.rolling(5, min_periods=3).min() * 1.02) &
             ((l > l.shift(1)).rolling(7, min_periods=5).sum() <= 3))
    sdbv = ((a < a.rolling(22, min_periods=10).max() * 0.5) &
            (a < a.rolling(8, min_periods=4).min() * 1.7) &
            (a < a.ewm(span=22, adjust=False).mean() * 0.9))

    diamo_b = bool((bttm1 & minv).iloc[-1])
    diamo_g = bool((bttm2 & sdbv).iloc[-1])

    res.update({"dr": dr, "rr": rr, "pv2": round(pv2, 2), "pv3": round(pv3, 2),
                "diamo_b": diamo_b, "diamo_g": diamo_g,
                "drrr": bool(drrr), "drss": bool(drss), "xz_pv": bool(xz_pv),
                "qz_pv": bool(qz_pv), "turn": bool(turn.iloc[-1]),
                "ored": bool(ored.iloc[-1]), "tren": bool(tren)})
    res["blue"] = all([res[k] for k in ["drrr", "drss", "xz_pv", "qz_pv",
                                        "turn", "ored", "tren"]]) and (diamo_b or diamo_g)
    return res


def calc_pivot_selector(df, index_df=None, rsr_value=None):
    res = {"ss": False, "turn": False, "redk": False, "incv": False, "crev": False,
           "tren": False, "safe": False, "rsv1": 0, "bias3": 0}
    if df is None or len(df) < 80:
        return res
    c = df["close"].astype(float); o = df["open"].astype(float)
    h = df["high"].astype(float); l = df["low"].astype(float)
    a = df["amount"].astype(float)
    yc, yh, zh = c.shift(1), h.shift(1), h.shift(3)
    lw, lv = np.minimum(l, yc), a.shift(1)
    ema8 = c.ewm(span=8, adjust=False).mean()
    vwap = (a * c).rolling(144, min_periods=60).sum() / a.rolling(144, min_periods=60).sum()
    upap = vwap.diff(2)
    bias3 = (c - vwap) / vwap * 100
    rsv1 = ((c - l.rolling(144, min_periods=60).min()) /
            (c.rolling(144, min_periods=60).max() - l.rolling(144, min_periods=60).min()).replace(0, np.nan) * 100)
    safeline = rsv1 - 45
    turn = ((h > yh.rolling(2, min_periods=1).max()) &
            (yc.rolling(2, min_periods=1).max() < zh.rolling(30, min_periods=10).max()) &
            (c > ema8))
    redk = (c > yc * 1.01) & (c >= o) & ((c - lw) / (h - lw).replace(0, np.nan) > 0.4)
    bear = a.where((c < o) & (c < yc), 0.0)
    incv = ((a > a.ewm(span=3, adjust=False).mean()) |
            ((a > lv.rolling(2, min_periods=1).min()) & (a > bear.rolling(6, min_periods=3).max() * 0.6)))
    crev = lv.rolling(5, min_periods=3).min() < lv.rolling(22, min_periods=10).max() * 0.66
    r = rsr_value if rsr_value is not None else 0
    tren = (upap > 0) & (rsv1 > 60) & (r > 75)
    safe = (bias3 < safeline) & (c / c.rolling(5, min_periods=2).min() <= 1.16)
    res.update({"turn": bool(turn.iloc[-1]), "redk": bool(redk.iloc[-1]),
                "incv": bool(incv.iloc[-1]), "crev": bool(crev.iloc[-1]),
                "tren": bool(tren.iloc[-1]), "safe": bool(safe.iloc[-1]),
                "rsv1": round(float(rsv1.iloc[-1]), 1) if np.isfinite(rsv1.iloc[-1]) else 0,
                "bias3": round(float(bias3.iloc[-1]), 2) if np.isfinite(bias3.iloc[-1]) else 0})
    res["ss"] = all([res[k] for k in ["turn", "redk", "incv", "crev", "tren", "safe"]])
    return res


if __name__ == "__main__":
    import time
    sys.path.insert(0, "/sandbox/workspace/beast_strength")
    import beast_strength as bsx
    idx = bsx.fetch_index("1A0001")
    t0 = time.time()
    n = 0
    for code, name in bsx.stock_list()[:100]:
        _, _, df = bsx.fetch_one(code, name)
        if df is None:
            continue
        calc_blue_diamond(df, idx)
        n += 1
    print("100 只（%d 有效）耗时 %.1fs，单只 %.3fs" % (n, time.time() - t0, (time.time() - t0) / max(n, 1)))
