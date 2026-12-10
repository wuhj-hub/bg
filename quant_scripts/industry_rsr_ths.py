#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
行业 RSR（同花顺行业指数版）— 对应通达信 RSR行业 的“网页操作”实现

数据：
  行业列表 http://q.10jqka.com.cn/thshy/  （90 个 881xxx）
  指数日线 https://d.10jqka.com.cn/v6/line/bk_{code}/01/all.js

口径：
  RSV144 = (C-LLV(L,144))/(HHV(H,144)-LLV(L,144))*100
  SSV144 = (C-VWA)/VWA*100, VWA=SUM(C*AMO,144)/SUM(AMO,144)
  RSR行业 = 0.6*SSV分位 + 0.4*RSV分位（行业之间横截面）
"""
import json
import os
import re
import sys
import time
import urllib.request

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import beast_strength as bs

BASE = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
LIST_URL = "http://q.10jqka.com.cn/thshy/"
K_URL = "https://d.10jqka.com.cn/v6/line/bk_{code}/01/all.js"


def get(url, timeout=20, referer=None):
    h = {"User-Agent": UA}
    if referer:
        h["Referer"] = referer
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_list():
    html = get(LIST_URL, referer="http://q.10jqka.com.cn/").decode("gbk", "ignore")
    pairs = re.findall(r'code/(881\d{3})/"[^>]*>([^<]+)<', html)
    seen, out = set(), []
    for c, n in pairs:
        if c not in seen:
            seen.add(c)
            out.append((c, n.strip()))
    return out


def fetch_index(code):
    s = get(K_URL.format(code=code), referer="http://q.10jqka.com.cn/").decode("utf-8", "ignore")
    i, j = s.find("("), s.rfind(")")
    d = json.loads(s[i + 1:j])
    return bs.parse_ths(d)


def load_local_list():
    for p in ("quant_scripts/industry_list_ths.json", "industry_list_ths.json"):
        if os.path.exists(p):
            try:
                return json.load(open(p, encoding="utf-8"))
            except Exception:
                pass
    return None


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="outputs", help="输出目录（默认 outputs）")
    args = ap.parse_args()
    _loc = load_local_list()
    if _loc:
        inds = [(x["code"], x["ind"]) for x in _loc]
    else:
        inds = fetch_list()
    print("行业 %d 个" % len(inds), flush=True)
    _BASE_MAP = {}
    try:
        _od = args.out if os.path.isabs(args.out) else os.path.abspath(args.out)
        _pb = pd.read_csv(os.path.join(_od, "price_base.csv"), dtype={"date": str})
        _BASE_MAP = dict(zip(_pb["date"].astype(str), _pb["close"]))
        print("基准: 平均股价 price_base.csv %d 日（880003 口径）" % len(_BASE_MAP), flush=True)
    except Exception as _e:
        print("::warning::未找到 price_base.csv（%s），行业 RSVA 退化为自身 RSV 区间位置" % _e, flush=True)

    rows, nfail = [], 0
    for k, (code, name) in enumerate(inds, 1):
        df = None
        for attempt in range(3):                    # 2026-12-09：加 3 次重试（CI 侧同花顺偶发拦截/超时）
            try:
                d = fetch_index(code)
                if d is not None and len(d) >= 160:
                    df = d
                    break
            except Exception as e:
                if k <= 3:
                    print("  [retry] %s %s: %s" % (code, name, e), flush=True)
            time.sleep(0.4 * (attempt + 1))
        if df is None:
            nfail += 1
            continue
        c = df["close"].astype(float)
        a = df["amount"].astype(float)
        llv = df["low"].astype(float).rolling(144, min_periods=60).min()
        hhv = df["high"].astype(float).rolling(144, min_periods=60).max()
        rsv = (c - llv) / (hhv - llv).replace(0, np.nan) * 100
        vwa = (a * c).rolling(144, min_periods=60).sum() / a.rolling(144, min_periods=60).sum()
        dev = c - vwa
        std = np.sqrt((dev ** 2).rolling(144, min_periods=60).sum() / 143)
        ssv = dev / vwa * 100
        if not np.isfinite(rsv.iloc[-1]) or not np.isfinite(ssv.iloc[-1]):
            continue
        # RSVA行业 = (RSV1 + RSV2)/2；RS = 行业指数 / 全A平均股价（880003 口径）
        _rsv2 = float("nan")
        try:
            if _BASE_MAP:
                _bd = [_BASE_MAP.get(str(x)) for x in df["date"].astype(str)]
                _rs = pd.Series([float(x) / float(b) if (b and float(b) > 0) else np.nan
                                 for x, b in zip(c.values, _bd)]).ffill()
                _lo2, _hi2 = _rs.tail(144).min(), _rs.tail(144).max()
                if _hi2 > _lo2:
                    _rsv2 = (float(_rs.iloc[-1]) - float(_lo2)) / (float(_hi2) - float(_lo2)) * 100
        except Exception:
            pass
        _rsva_ind = (float(rsv.iloc[-1]) + _rsv2) / 2 if _rsv2 == _rsv2 else float(rsv.iloc[-1])
        rows.append({"code": code, "ind": name,
                     "close": round(float(c.iloc[-1]), 2),
                     "ret20": round((c.iloc[-1] / c.iloc[-21] - 1) * 100, 2) if len(c) > 21 else None,
                     "rsv": round(float(rsv.iloc[-1]), 1),
                     "ssv": round(float(ssv.iloc[-1]), 1),
                     "rsva_ind": round(float(_rsva_ind), 1)})
        if k % 20 == 0:
            print("  %d/%d" % (k, len(inds)), flush=True)
        time.sleep(0.15)

    df = pd.DataFrame(rows)
    print("行业取数：成功 %d / 失败 %d（共 %d）" % (len(rows), nfail, len(inds)), flush=True)
    if df.empty:
        print("::error::industry_rsr_ths 无任何行业数据（同花顺 bk 接口全部失败）", flush=True)
        return
    if len(rows) < len(inds) * 0.5:
        print("::warning::industry_rsr_ths 成功率仅 %.0f%%（%d/%d）"
              % (len(rows) * 100.0 / len(inds), len(rows), len(inds)), flush=True)
    df["rsv_pct"] = df["rsv"].rank(pct=True) * 100
    df["ssv_pct"] = df["ssv"].rank(pct=True) * 100
    # 2026-12-10 对齐原文 RSR 2.0：行业 = (SSV1分位 + RSVA行业)/2 等权
    if "rsva_ind" in df.columns:
        df["rsr"] = ((df["ssv_pct"] + df["rsva_ind"]) / 2).round(1)
    else:
        df["rsr"] = ((df["ssv_pct"] + df["rsv_pct"]) / 2).round(1)
    df["rsr_legacy"] = (0.6 * df["ssv_pct"] + 0.4 * df["rsv_pct"]).round(1)
    df = df.sort_values("rsr", ascending=False)
    outdir = args.out if os.path.isabs(args.out) else os.path.abspath(args.out)
    os.makedirs(outdir, exist_ok=True)
    df.to_csv(os.path.join(outdir, "industry_rsr_ths.csv"), index=False, encoding="utf-8-sig")

    lines = ["# 行业 RSR（同花顺行业指数版）\n",
             "- 行业数：%d｜数据：d.10jqka.com.cn bk_881xxx 日线" % len(df),
             "- RSR = 0.6×SSV分位 + 0.4×RSV分位（90 个行业之间横截面）\n",
             "| 排名 | 行业 | 点位 | 20日% | RSV | SSV | RSR |",
             "|---|---|---|---|---|---|---|"]
    for i, (_, r) in enumerate(df.iterrows(), 1):
        lines.append("| %d | %s | %.2f | %s | %.1f | %.1f | %.1f |" %
                     (i, r["ind"], r["close"],
                      "—" if pd.isna(r["ret20"]) else "%.2f" % r["ret20"],
                      r["rsv"], r["ssv"], r["rsr"]))
    open(os.path.join(outdir, "industry_rsr_ths.md"), "w", encoding="utf-8").write("\n".join(lines))
    print("完成 %d 行业 → %s" % (len(df), os.path.join(outdir, "industry_rsr_ths.md")))
    print(df.head(15)[["ind", "close", "ret20", "rsr"]].to_string(index=False))


if __name__ == "__main__":
    main()
