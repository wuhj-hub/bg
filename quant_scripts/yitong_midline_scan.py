#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
yitong_midline_scan.py —— 一统天下官方公式 · 中线 + 长线扫描（日线，新浪源）
=====================================================================
配方（张穗鸿 第32/33节，指标以 2026-12-19 用户贴出的官方副图源码为准）：
  中线：极品底 (MA5-C)/C>0.04 且 (MA10-MA5)/MA5>0.04 → 3K 底分型 → 收盘站上 MA5
        + 禁用过滤：① 250 日最大涨幅≥100% 且高点距今≤20 根（翻倍后回落不足1月）
                   ② 未创 60 日新低（盘整背驰嫌疑）  （中枢无法自动判定，不剔除）
  长线：周线 波段买点>10（最近 13 周内，且之后无周线「高出」）→ 周线底分型
        → 30 分钟确认（底分型 → 破分型首根高点 → 回抽 MA5 站上）

数据：新浪 getKLineData scale=240 datalen=500（OHLCV，约2年）；周线由日线聚合；
      30 分钟用 scale=30 datalen=300（约 37 个交易日）
用法：python3 quant_scripts/yitong_midline_scan.py [--pool all_mainboard.csv] [--outdir outputs] [--no-30m]
产物：outputs/一统天下中线扫描_{date}.md + outputs/一统天下中线扫描_latest.json
"""
import os, sys, json, time, argparse, math, threading
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
import numpy as np
import pandas as pd

BJ = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120 Safari/537.36"}
SINA = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
        "?symbol={sym}&scale={scale}&ma=no&datalen={n}")

# ---------------------------------------------------------------- 指标（官方源码忠实实现）

def REF(s, n):
    return s.shift(n)


def EMA(s, n):
    return pd.Series(s, dtype=float).ewm(span=n, adjust=False).mean()


def SMA_CN(s, n, m):
    x = pd.Series(s, dtype=float).values
    out = np.full(len(x), np.nan)
    prev = np.nan
    for i in range(len(x)):
        v = x[i]
        if np.isnan(v):
            out[i] = prev
            continue
        prev = v if np.isnan(prev) else (m * v + (n - m) * prev) / n
        out[i] = prev
    return pd.Series(out, index=pd.Series(s).index)


def HHV(s, n):
    return pd.Series(s, dtype=float).rolling(n, min_periods=1).max()


def LLV(s, n):
    return pd.Series(s, dtype=float).rolling(n, min_periods=1).min()


def CROSS(a, b):
    return (a > b) & (REF(a, 1) <= REF(b, 1))


def COUNT(cond, n):
    return cond.astype(float).rolling(n, min_periods=1).sum()


def FILTER(cond, n):
    c = cond.astype(bool).values
    out = np.zeros(len(c), dtype=bool)
    cool = 0
    for i in range(len(c)):
        if cool > 0:
            cool -= 1
            continue
        if c[i]:
            out[i] = True
            cool = n
    return pd.Series(out, index=cond.index)


def compute(df):
    C = df['close'].astype(float); H = df['high'].astype(float); L = df['low'].astype(float)
    r = pd.DataFrame(index=df.index)
    # 底部买点族
    VAR2 = REF(L, 1)
    VAR3 = SMA_CN((L - VAR2).abs(), 13, 1) / SMA_CN((L - VAR2).clip(lower=0), 13, 1) * 100
    VAR4 = EMA(VAR3 * 13, 13)
    VAR5 = LLV(L, 34); VAR6 = HHV(VAR4, 34)
    raw = pd.Series(np.where(L <= VAR5, (VAR4 + VAR6 * 2) / 2, 0.0), index=df.index)
    VAR8 = EMA(raw, 3) / 618.0          # 官方：/618（旧实现 /6.18 放大100倍）
    r['var8'] = VAR8
    r['beiqian'] = np.where(VAR8 > REF(VAR8, 1), 0.0, VAR8)
    XL1 = L.rolling(2, min_periods=1).mean() * 0.96
    XL2 = L.rolling(26, min_periods=1).mean() * 0.85
    XL3 = (REF(XL1, 1) < XL2) & (REF(XL1, 1) < XL1) & (REF(XL1, 1) < REF(XL1, 2))
    r['qidong'] = np.where(XL3, 0.0, VAR8 * 3)
    r['qidong_sig'] = XL3.astype(int)   # 官方 STICKLINE(XL3,0,VAR8*3) 的红柱=启动信号
    # 散户/庄家
    V4 = (2 * C + H + L) / 4
    retail = EMA((V4 - LLV(L, 5)) / (HHV(H, 4) - LLV(L, 5)) * 100, 4)
    bank = EMA(0.667 * REF(retail, 1) + 0.333 * retail, 2)
    r['dijin'] = (CROSS(retail, bank) & (retail < 30)).astype(int)
    r['gaochu'] = (CROSS(bank, retail) & (retail > 70)).astype(int)
    # 极品底
    ma5 = C.rolling(5, min_periods=1).mean(); ma10 = C.rolling(10, min_periods=1).mean()
    r['jipin'] = (((ma5 - C) / C > 0.04) & ((ma10 - ma5) / ma5 > 0.04)).astype(int)
    r['ma5'] = ma5
    # 波段买点 / 哨 / 龙
    Q1A = (HHV(H, 21) - C) / (HHV(H, 21) - LLV(L, 21)) * 100 - 10
    Q1B = (C - LLV(L, 21)) / (HHV(H, 21) - LLV(L, 21)) * 100
    Q1C = SMA_CN(Q1B, 13, 8); Q1D = SMA_CN(Q1A, 21, 8)
    jihui = SMA_CN(Q1C, 13, 8)
    AAS = FILTER(COUNT(jihui - Q1D < -65, 3) == 3, 34)
    r['boduandi'] = np.where(AAS, 25.0, 0.0)
    # 底/顶背离
    B1 = (C - C.rolling(6, min_periods=1).mean()) / C.rolling(6, min_periods=1).mean() * 100
    B2 = (C - C.rolling(12, min_periods=1).mean()) / C.rolling(12, min_periods=1).mean() * 100
    B3 = (C - C.rolling(24, min_periods=1).mean()) / C.rolling(24, min_periods=1).mean() * 100
    MN = ((B1 + 2 * B2 + 3 * B3) / 6).rolling(3, min_periods=1).mean()
    VAR24 = LLV(L, 36); VAR25 = HHV(H, 30)
    VAR26 = EMA((C - VAR24) / (VAR25 - VAR24) * 4, 4) * 25
    r['dibeili'] = (MN < -4).astype(int)
    r['dingbeili'] = (VAR26 > 90).astype(int)
    # 建仓区 / 下单 / 乖离
    V5 = LLV(L, 27); V6 = HHV(H, 34)
    raw7 = ((C - V5) / (V6 - V5) * 4 * 25).where(V6 != V5, 40.0).fillna(40.0)
    r['varo7'] = EMA(raw7, 4)
    RSV21 = (C - LLV(L, 21)) / (HHV(H, 21) - LLV(L, 21)) * 100
    X1 = SMA_CN(RSV21, 5, 1); J21 = 3 * X1 - 2 * SMA_CN(X1, 3, 1)
    r['xiadan'] = np.where(CROSS(J21, pd.Series(10.0, index=df.index)), 35.0, 0.0)
    BIAS = (B1 + 2 * B2 + 3 * B3) / 6; GL1 = BIAS.rolling(3, min_periods=1).mean()
    r['guaili'] = np.where(CROSS(BIAS, GL1) & (GL1 < -9), 18.0, 0.0)
    r['close'] = C
    return r

# ---------------------------------------------------------------- 数据


def load_pool(path, limit=None):
    rows = [l.strip().split(",") for l in open(path, encoding="utf-8-sig") if l.strip()]
    out = []
    for r in rows:
        c = r[0][:6]
        if c.isdigit():
            out.append((("sh" if c.startswith("6") else "sz") + c, r[1].strip() if len(r) > 1 else ""))
    return out[:limit] if limit else out


def fetch_sina(sym, scale, n, ses_local):
    for k in range(3):
        try:
            if not hasattr(ses_local, "s"):
                ses_local.s = requests.Session(); ses_local.s.headers.update(UA)
            r = ses_local.s.get(SINA.format(sym=sym, scale=scale, n=n), timeout=12)
            if r.status_code != 200:
                time.sleep(0.5 * (k + 1)); continue
            return r.json() or []
        except Exception:
            time.sleep(0.5 * (k + 1))
    return None


def fetch_all_daily(items, workers=12, datalen=500):
    loc = threading.local(); res = {}
    def work(it):
        return it[0], fetch_sina(it[0], 240, datalen, loc)
    with ThreadPoolExecutor(workers) as ex:
        for code, rows in ex.map(work, items):
            if not rows:
                continue
            try:
                res[code] = [(x["day"], float(x["open"]), float(x["high"]), float(x["low"]),
                              float(x["close"]), float(x["volume"])) for x in rows]
            except Exception:
                continue
    return res


def to_df(bars):
    df = pd.DataFrame(bars, columns=["date", "open", "high", "low", "close", "volume"])
    df["date"] = pd.to_datetime(df["date"])
    return df.drop_duplicates("date").set_index("date").sort_index()


def to_week(df):
    return df.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min",
                                     "close": "last", "volume": "sum"}).dropna()

# ---------------------------------------------------------------- 扫描


def box_top(df, lookback=120, k=5):
    H = df["high"].values; n = len(df); sh = []
    for i in range(max(k, n - lookback), n - k):
        if H[i] == H[i - k:i + k + 1].max() and H[i] > H[i - 1]:
            if not sh or i - sh[-1] > 3:
                sh.append(i)
    if not sh:
        return None
    return float(min(H[i] for i in sh[-3:]))


def midline_scan(code, name, df):
    n = len(df)
    if n < 120:
        return None
    r = compute(df)
    C = df["close"].values; H = df["high"].values; L = df["low"].values
    ma5 = r["ma5"].values; jp = r["jipin"].values
    jidx = [i for i in range(max(0, n - 20), n) if jp[i] == 1]
    if not jidx:
        return None
    ji = jidx[-1]
    fr = [k for k in range(max(1, ji - 3), n - 1)
          if L[k] < L[k - 1] and L[k] < L[k + 1] and H[k] < H[k - 1] and H[k] < H[k + 1]]
    if not fr:
        return {"code": code, "name": name, "stage": "仅极品底·无底分型",
                "jipin": str(df.index[ji].date()), "close": float(C[-1])}
    k = fr[-1]; conf = k + 1
    sig = None
    for i in range(conf, n):
        if C[i] > ma5[i] and C[i - 1] <= ma5[i - 1]:
            sig = i; break
    if sig is None:
        return {"code": code, "name": name, "stage": "底分型成立·未站上MA5",
                "jipin": str(df.index[ji].date()), "fractal": str(df.index[conf].date()),
                "close": float(C[-1])}
    ago = n - 1 - sig
    flags = []
    # ① 翻倍后回落不足 1 月
    lo = math.inf; hi_i = None; best = 0.0
    for i in range(max(0, n - 250), n):
        if L[i] < lo:
            lo = L[i]
        g = H[i] / lo - 1 if lo > 0 else 0
        if g > best:
            best = g; hi_i = i
    if best >= 1.0 and hi_i is not None and (n - 1 - hi_i) <= 20:
        flags.append("翻倍后回落不足1月(最大涨%.0f%%,高点%s)" % (best * 100, df.index[hi_i].date()))
    # ② 未创 60 日新低
    lo60 = df["low"].rolling(60, min_periods=20).min().values
    made_low = any(L[i] <= lo60[i] + 1e-9 for i in range(max(0, ji - 5), min(n, conf + 1)))
    if not made_low:
        flags.append("未创60日新低(盘整背驰嫌疑)")
    bt = box_top(df)
    lo120 = float(df["low"].iloc[-120:].min())
    amp = round((bt / lo120 - 1) * 100, 1) if bt and lo120 > 0 else None
    return {"code": code, "name": name, "stage": "信号" if not flags else "信号·触禁用",
            "jipin": str(df.index[ji].date()), "fractal": str(df.index[conf].date()),
            "sig": str(df.index[sig].date()), "ago": ago,
            "close": float(C[-1]), "ma5": round(float(ma5[-1]), 2), "above_ma5": bool(C[-1] > ma5[-1]),
            "box_top": bt, "box_amp": amp, "flags": flags,
            "room": round((bt / C[-1] - 1) * 100, 1) if bt else None,
            "dijin5": bool(r["dijin"].iloc[max(0, n - 5):].any()),
            "xiadan5": bool(r["xiadan"].iloc[max(0, n - 5):].any())}


def longline_scan(code, name, df):
    w = to_week(df)
    if len(w) < 40:
        return None
    r = compute(w)
    sig = [i for i in range(len(w)) if r["boduandi"].iloc[i] > 10]
    if not sig:
        return None
    i0 = sig[-1]; ago_w = len(w) - 1 - i0
    if ago_w > 13:
        return None
    if (r["gaochu"].iloc[i0 + 1:] > 0).any():
        return None
    lo0 = float(w["low"].iloc[i0]); fractal, kind, brk = None, "", None
    for i in range(i0 + 2, len(w)):
        if i - 2 >= i0:
            # 标准 3K 底分型（缠论）：中间K 的低点、高点 均为三根中最低（不要求确认周突破）
            a, b, c = w.iloc[i - 2], w.iloc[i - 1], w.iloc[i]
            if b.low <= a.low and b.low <= c.low and b.high <= a.high and b.high <= c.high:
                fractal, kind = str(w.index[i].date()), "标准"
                brk = bool(c.close > a.high); break
        if i - i0 >= 3:
            seg_low = float(w["low"].iloc[i0 + 1:i].min())
            pre_high = float(w["high"].iloc[i0 + 1:i].max())
            if seg_low >= lo0 and float(w["close"].iloc[i]) > pre_high * 1.02:
                fractal, kind = str(w.index[i].date()), "突破型"; break
    return {"code": code, "name": name, "signal": str(w.index[i0].date()), "weeks_ago": ago_w,
            "fractal": fractal, "kind": kind, "brk": brk, "close": float(df["close"].iloc[-1])}


def confirm30(code, workers=8):
    """30 分钟确认层（官方顺序）：
       30分钟买入信号（波段买点>10 白柱 或 启动红柱 XL3）→ 3K 底分型（需在信号之后）
       → 破分型首根高点 → 回抽 MA5 不破且收盘站上（扣扳机）"""
    loc = threading.local()
    rows = fetch_sina(code, 30, 300, loc) or []
    if len(rows) < 60:
        return {"status": "30m数据不足"}
    df = pd.DataFrame([(x["day"], float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"])) for x in rows],
                      columns=["day", "open", "high", "low", "close"])
    n = len(df); H = df.high.values; L = df.low.values; C = df.close.values
    r = compute(df.set_index(pd.to_datetime(df["day"])))
    bd = r["boduandi"].values; qd = r["qidong_sig"].values
    sigs = [(i, "波段买点" if bd[i] > 10 else "启动") for i in range(max(0, n - 40), n) if bd[i] > 10 or qd[i]]
    if not sigs:
        return {"status": "30分钟无买入信号"}
    ma5 = pd.Series(C).rolling(5).mean().values
    fr = [k for k in range(max(1, n - 21), n - 1)
          if L[k] < L[k - 1] and L[k] < L[k + 1] and H[k] < H[k - 1] and H[k] < H[k + 1]]
    if not fr:
        return {"status": "30分钟有信号·无底分型", "sig_type": sigs[-1][1], "sig_day": df.day[sigs[-1][0]]}
    k = None; sg = None
    for kk in reversed(fr):
        cand = [x for x in sigs if kk - 20 <= x[0] <= kk + 1]
        if cand:
            k = kk; sg = cand[-1]; break
    if k is None:
        return {"status": "30分钟有信号·底分型在先(不计)", "sig_type": sigs[-1][1], "sig_day": df.day[sigs[-1][0]]}
    ref = H[k - 1]; br = None
    for i in range(k + 1, n):
        if C[i] > ref:
            br = i; break
    base = {"sig_type": sg[1], "sig_day": df.day[sg[0]], "fr_day": df.day[k], "ref_high": round(ref, 2),
            "fr_low": round(float(L[k]), 2), "ma5_now": round(float(ma5[-1]), 2)}
    if br is None:
        return dict(status="30分钟底分型未突破", **base)
    for i in range(br, n):
        if L[i] <= ma5[i] * 1.005 and C[i] > ma5[i]:
            return dict(status="30分钟已触发", day=df.day[i], close=float(C[i]), **base)
    return dict(status="已突破待回抽", brk_day=df.day[br], **base)

# ---------------------------------------------------------------- 报告


def render(date_str, universe, M, L, meta30):
    from collections import Counter
    st = Counter(x["stage"] for x in M)
    fresh = [x for x in M if x["stage"] == "信号" and x["ago"] <= 5 and x["above_ma5"] and x.get("room") is not None]
    top = sorted([x for x in fresh if x["room"] >= 10], key=lambda z: -z["room"])
    Lf = [x for x in L if x["fractal"]]
    L6a = [x for x in L if x["weeks_ago"] <= 6]
    c30 = Counter(meta30.get(x["code"], {}).get("status", "未查") for x in L6a)
    out = []
    out.append("# 一统天下 · 中线/长线扫描 %s\n" % date_str)
    out.append("> 公式=2026-12-19 官方副图源码；日线 新浪 OHLCV 500 根；周线=日线 ISO 聚合；30 分钟=新浪 scale=30。\n")
    out.append("## 一、中线（极品底 → 底分型 → 站稳 MA5）\n")
    out.append("漏斗：有效标的 **%d** → 近20日极品底 %d → 有底分型 %d → 站上MA5 %d → 未触禁用 %d → 新信号(≤5日)+站稳MA5 %d → 箱顶空间≥10%% **%d**\n"
               % (universe, sum(st.values()), st["信号"] + st["信号·触禁用"] + st["底分型成立·未站上MA5"],
                  st["信号"] + st["信号·触禁用"], st["信号"], len(fresh), len(top)))
    out.append("| 代码 | 名称 | 极品底 | 底分型 | 站上MA5 | 距今 | 现价 | MA5 | 箱顶 | 到箱顶 | 箱体振幅 |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for x in top:
        amp = ("%.0f%%" % x["box_amp"]) if x.get("box_amp") else "—"
        out.append("| %s | %s | %s | %s | %s | %d日 | %s | %s | %s | %.1f%% | %s |"
                   % (x["code"][2:], x["name"], x["jipin"], x["fractal"], x["sig"], x["ago"],
                      x["close"], x["ma5"], x["box_top"], x["room"], amp))
    out.append("")
    out.append("- 箱体振幅 = 箱顶/近120日最低−1；原文要求「大箱体 20~30%」，极品底本身要求急跌，实际多在 24~40%。")
    out.append("- 触禁用被剔除 %d 只（未创60日新低 / 翻倍后回落不足1月）；未站上MA5 %d 只、无底分型 %d 只。\n"
               % (st["信号·触禁用"], st["底分型成立·未站上MA5"], st["仅极品底·无底分型"]))
    out.append("## 二、长线（周线波段买点>10 → 周线底分型 → 30 分钟）\n")
    out.append("漏斗：波段买点(13周内,未出高出) **%d** → 周线底分型 %d → 近 6 周内 %d（含底分型 %d / 无底分型 %d）→ 30分钟：%s\n"
               % (len(L), len(Lf), len(L6a), sum(1 for x in L6a if x["fractal"]),
                  sum(1 for x in L6a if not x["fractal"]),
                  " / ".join("%s %d" % (k, v) for k, v in c30.most_common())))
    out.append("- 30分钟门槛（第34/35节）：30 分钟「波段买点>10（白柱）」或「启动红柱(XL3)」→ 其后 3K 底分型 → 破分型首根高 → 回抽 5 周期均线站上（扣扳机）。低进/极品底不计买入信号。周线底分型「标准」= 缠论 3K（中间K 低点、高点均为三根最低，不要求确认周突破）；「突破型」= 收盘破整理区高 2%。")
    out.append("- 额度（A 机：周线→30分钟，100万本金，单只≤30万）：**周线底分型成立 = 3 批（15万，每批5万）；周线无底分型 = 1 批试仓（5万）**。退出在 30 分钟做：收盘跌破 30 分钟 MA5 / 30 分钟顶分型 / 高出 → 卖一批（1 批即清零），周线出「高出」才作废，卖后可等新买点重来。\n")
    trig3 = [x for x in L6a if x["fractal"] and meta30.get(x["code"], {}).get("status") == "30分钟已触发"]
    if trig3:
        out.append("### 2.1 三周期齐备（周线底分型成立 → 3 批 / 15 万）\n")
        out.append("| 代码 | 名称 | 周线信号 | 距今 | 周线底分型 | 收盘 | 30分钟信号 | 30分钟触发 | 突破位 | 30分MA5(跌破止损) | 分型低点 |")
        out.append("|---|---|---|---|---|---|---|---|---|---|---|")
        for x in sorted(trig3, key=lambda z: z["weeks_ago"]):
            m = meta30[x["code"]]
            out.append("| %s | %s | %s | %d周 | %s(%s) | %s | %s %s | %s | %s | %s | %s |"
                       % (x["code"][2:], x["name"], x["signal"], x["weeks_ago"], x["fractal"],
                          x["kind"], x["close"], m.get("sig_type", ""), str(m.get("sig_day", ""))[:16],
                          str(m.get("day"))[:16], m.get("ref_high"), m.get("ma5_now"), m.get("fr_low")))
        out.append("")
    trig1 = [x for x in L6a if (not x["fractal"]) and meta30.get(x["code"], {}).get("status") == "30分钟已触发"]
    if trig1:
        out.append("### 2.2 周线无底分型 · 30分钟已触发 → **1 批试仓 / 5 万**（跌破 30 分 MA5 就卖，不加仓）\n")
        out.append("| 代码 | 名称 | 周线信号 | 距今 | 收盘 | 30分钟信号 | 30分钟触发 | 突破位 | 30分MA5(跌破止损) | 分型低点 |")
        out.append("|---|---|---|---|---|---|---|---|---|---|")
        for x in sorted(trig1, key=lambda z: z["weeks_ago"]):
            m = meta30[x["code"]]
            out.append("| %s | %s | %s | %d周 | %s | %s %s | %s | %s | %s | %s |"
                       % (x["code"][2:], x["name"], x["signal"], x["weeks_ago"], x["close"],
                          m.get("sig_type", ""), str(m.get("sig_day", ""))[:16],
                          str(m.get("day"))[:16], m.get("ref_high"), m.get("ma5_now"), m.get("fr_low")))
        out.append("")
    plain = [x for x in L6a if meta30.get(x["code"], {}).get("status") == "已突破待回抽"]
    if plain:
        out.append("已突破 30 分钟分型、等回抽 MA5：" + "、".join("%s(%s)" % (x["name"], x["code"][2:]) for x in plain) + "\n")
    out.append("> 中线段为 B 机（日线指导→5分钟操作，3 成 = 9 万，3 批 × 3 万），30/5 分钟扣扳机需盘中人工确认，本表不自动给触发。")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", default="all_mainboard.csv")
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--min-bars", type=int, default=120)
    ap.add_argument("--date", default="")
    ap.add_argument("--no-30m", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    items = load_pool(a.pool, a.limit or None)
    print("[INFO] 股票池 %d 只，取数中…" % len(items), flush=True)
    t0 = time.time()
    daily = fetch_all_daily(items, a.workers)
    print("[INFO] 取到 %d 只，耗时 %.0fs" % (len(daily), time.time() - t0), flush=True)
    M, L, meta30 = [], [], {}
    lo_dates = {}
    for code, bars in daily.items():
        nm = dict(items).get(code, "")
        try:
            df = to_df(bars)
            if len(df) < a.min_bars:
                continue
            lo_dates[code] = str(df.index[-1].date())
            m = midline_scan(code, nm, df)
            if m:
                M.append(m)
            l = longline_scan(code, nm, df)
            if l:
                L.append(l)
        except Exception as e:
            print("[WARN] %s %s" % (code, e), file=sys.stderr)
    from collections import Counter
    date_str = a.date or Counter(lo_dates.values()).most_common(1)[0][0]
    universe = sum(1 for v in lo_dates.values() if v == date_str)
    if not a.no_30m:
        L6 = [x for x in L if x["weeks_ago"] <= 6]
        with ThreadPoolExecutor(8) as ex:
            futs = {ex.submit(confirm30, x["code"]): x for x in L6}
            for f in as_completed(futs):
                x = futs[f]
                try:
                    meta30[x["code"]] = f.result()
                except Exception as e:
                    meta30[x["code"]] = {"status": "30m异常"}
    md = render(date_str, universe, M, L, meta30)
    mp = os.path.join(a.outdir, "一统天下中线扫描_%s.md" % date_str)
    open(mp, "w", encoding="utf-8").write(md)
    js = {"date": date_str, "universe": universe, "midline": M, "longline": L, "m30": meta30}
    for p in (os.path.join(a.outdir, "一统天下中线扫描_latest.json"),):
        json.dump(js, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    print("[OK] %s | 中线 %d | 长线 %d | 耗时 %.0fs" % (mp, len(M), len(L), time.time() - t0), flush=True)


if __name__ == "__main__":
    main()
