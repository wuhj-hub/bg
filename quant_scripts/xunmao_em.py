#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
季报加速成长（寻锚 MAO）— 东财 F10 扣非版

与 xunmao_scan.py 的区别：用东财 F10 的“单季扣非同比”，不再用归母替代。

字段：
  DJD_TOI_YOY          单季营收同比(%)
  DJD_DEDUCTDPNP_YOY   单季扣非同比(%)
  KCFJCXSYJLR          扣非净利润（累计，元）
  NOTICE_DATE          公告日

口径（原文）：
  TJYS:= 当季>15 AND 上季>10 AND 前季>5
  TJKF:= 当季>25 AND 上季>20 AND 前季>15
  TJJS:= 当季营收>上季 AND 当季扣非>上季
  TJXG:= COUNT(RS>HHV(REF(RS,1),150),100)>0, RS=C/399106
  MAO:= TJYS AND TJKF AND TJXG AND 三季累积扣非>50000000
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import beast_strength as bs

BASE = os.path.dirname(os.path.abspath(__file__))
URL = "https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis/ZYZBAjaxNew?type=0&code={}"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def fetch_one(code):
    sym = ("SH" if code[:2] in ("60", "68") else "SZ") + code
    for k in range(2):
        try:
            req = urllib.request.Request(URL.format(sym), headers={
                "User-Agent": UA, "Referer": "https://emweb.securities.eastmoney.com/"})
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.loads(r.read().decode("utf-8", "ignore"))
            rows = d.get("data") or []
            if len(rows) < 5:
                return code, None
            return code, rows[:6]
        except Exception:
            time.sleep(0.2 + k)
    return code, None


def judge(rows):
    def num(r, k):
        try:
            return float(r.get(k))
        except Exception:
            return None

    toi = [num(r, "DJD_TOI_YOY") for r in rows[:3]]
    ded = [num(r, "DJD_DEDUCTDPNP_YOY") for r in rows[:3]]
    if None in toi or None in ded:
        return None
    accum = num(rows[0], "KCFJCXSYJLR") or 0
    tjys = toi[0] > 15 and toi[1] > 10 and toi[2] > 5
    tjkf = ded[0] > 25 and ded[1] > 20 and ded[2] > 15
    tjjs = toi[0] > toi[1] and ded[0] > ded[1]
    return {"toi": toi, "ded": ded, "accum": accum, "tjys": tjys, "tjkf": tjkf,
            "tjjs": tjjs, "period": str(rows[0].get("REPORT_DATE", ""))[:10],
            "notice": str(rows[0].get("NOTICE_DATE", ""))[:10]}


def tjxg(df, idx_df):
    if df is None or idx_df is None or len(df) < 160:
        return False
    m = dict(zip(idx_df["date"].astype(str), idx_df["close"].astype(float)))
    idx_c = df["date"].astype(str).map(m).ffill()
    rs = df["close"].astype(float) / idx_c.replace(0, np.nan)
    hhv = rs.shift(1).rolling(150, min_periods=60).max()
    return bool((rs > hhv).tail(100).any())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=6000)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--min-accum", type=float, default=0.5)
    ap.add_argument("--out", default=os.path.join(BASE, "out_xm_em"))
    ap.add_argument("--codes", default="", help="逗号分隔代码（池内模式）")
    ap.add_argument("--pool-file", default="", help="强度快照 csv（取前 --limit 只，池内模式）")
    args = ap.parse_args()

    if args.codes:
        import re as _re
        cs = []
        for c in args.codes.split(","):
            c = _re.sub(r"^(sh|sz|bj)", "", c.strip().lower())
            if c.isdigit() and len(c) == 6:
                cs.append(c)
        pool = [(c, "") for c in cs]
        print("池内模式 %d 只" % len(pool), flush=True)
    elif args.pool_file and os.path.exists(args.pool_file):
        import csv as _csv
        pool = []
        with open(args.pool_file, encoding="utf-8-sig") as f:
            for row in _csv.DictReader(f):
                c = str(row.get("code", "")).strip()
                c = c[-6:] if c else ""
                if c.isdigit() and len(c) == 6:
                    pool.append((c, row.get("name", "")))
                if len(pool) >= args.limit:
                    break
        print("快照池 %d 只（%s）" % (len(pool), args.pool_file), flush=True)
    else:
        pool = bs.stock_list()[:args.limit]
    print("样本 %d" % len(pool), flush=True)
    fins = {}
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_one, c): c for c, _ in pool}
        for i, f in enumerate(as_completed(futs), 1):
            c, rows = f.result()
            if rows:
                fins[c] = rows
            if i % 500 == 0:
                print("  fin %d/%d ok %d %.0fs" % (i, len(pool), len(fins), time.time() - t0), flush=True)
    print("财务 %d 只" % len(fins), flush=True)

    idx = bs.fetch_index("399106")
    rows = []
    for c, name in pool:
        fr = fins.get(c)
        if not fr:
            continue
        j = judge(fr)
        if not j:
            continue
        _, _, df = bs.fetch_one(c, name)
        xg = tjxg(df, idx)
        mao = j["tjys"] and j["tjkf"] and j["tjjs"] and xg and j["accum"] > args.min_accum * 1e8
        rows.append({"code": c, "name": name, "period": j["period"], "notice": j["notice"],
                     "toi1": round(j["toi"][0], 1), "toi2": round(j["toi"][1], 1), "toi3": round(j["toi"][2], 1),
                     "ded1": round(j["ded"][0], 1), "ded2": round(j["ded"][1], 1), "ded3": round(j["ded"][2], 1),
                     "accum_yi": round(j["accum"] / 1e8, 2),
                     "tjys": j["tjys"], "tjkf": j["tjkf"], "tjjs": j["tjjs"], "tjxg": xg, "mao": bool(mao)})

    out = pd.DataFrame(rows)
    os.makedirs(args.out, exist_ok=True)
    if out.empty:
        cols = ["code", "name", "period", "notice", "toi1", "toi2", "toi3",
                "ded1", "ded2", "ded3", "accum_yi", "tjys", "tjkf", "tjjs", "tjxg", "mao"]
        pd.DataFrame(columns=cols).to_csv(os.path.join(args.out, "xunmao_em.csv"),
                                         index=False, encoding="utf-8-sig")
        print("无有效样本（已写空表）")
        return
    out.to_csv(os.path.join(args.out, "xunmao_em.csv"), index=False, encoding="utf-8-sig")
    hit = out[out["mao"]].sort_values("accum_yi", ascending=False)

    lines = ["# 寻锚 MAO（东财扣非版）\n",
             "- 样本：%d｜MAO 命中 %d 只" % (len(out), len(hit)),
             "- 口径：单季营收/扣非同比三季递增+加速；RS 对 399106 创 150 日新高；累计扣非>%.0f 亿" % args.min_accum,
             "- 数据：东财 F10 DJD_TOI_YOY / DJD_DEDUCTDPNP_YOY（真实扣非）\n",
             "## 命中\n",
             "| 代码 | 名称 | 报告期 | 营收(当/上/前) | 扣非(当/上/前) | 累计扣非(亿) |",
             "|---|---|---|---|---|---|"]
    for _, r in hit.iterrows():
        lines.append("| %s | %s | %s | %.1f/%.1f/%.1f | %.1f/%.1f/%.1f | %.2f |" %
                     (r["code"], r["name"], r["period"], r["toi1"], r["toi2"], r["toi3"],
                      r["ded1"], r["ded2"], r["ded3"], r["accum_yi"]))
    open(os.path.join(args.out, "xunmao_em.md"), "w", encoding="utf-8").write("\n".join(lines))
    print("MAO %d 只 → %s" % (len(hit), os.path.join(args.out, "xunmao_em.md")))
    print(hit.head(20).to_string(index=False))


if __name__ == "__main__":
    main()
