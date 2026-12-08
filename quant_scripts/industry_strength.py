#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行业强度横截面（等权口径）

读 outputs/strength_snapshot.csv（含 ind / rsr / rsva / trend_pass），按行业聚合：
  n 只数 / RSR 中位 / RSR≥85 占比 / RSV均 中位 / 趋势模板通过占比 / 行业内 RSR 中位

输出：
  outputs/industry_strength.csv
  outputs/industry_strength.md

用法：python3 quant_scripts/industry_strength.py --out outputs
"""
import argparse
import os

import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snap", default="outputs/strength_snapshot.csv")
    ap.add_argument("--out", default="outputs")
    ap.add_argument("--min-n", type=int, default=8, help="行业最少成分数（样本太少的行业剔除）")
    args = ap.parse_args()

    df = pd.read_csv(args.snap, dtype={"code": str}, on_bad_lines="skip")
    if df.empty or "ind" not in df.columns:
        print("快照缺少 ind 列，跳过")
        return
    df = df[df["ind"].astype(str) != "未分类"].copy()
    if df.empty:
        print("无行业归属数据")
        return
    for c in ("rsr", "rsva"):
        df[c] = pd.to_numeric(df[c], errors="coerce")

    g = df.groupby("ind")
    out = pd.DataFrame({
        "n": g.size(),
        "rsr_med": g["rsr"].median().round(1),
        "rsr_p90": g["rsr"].quantile(0.9).round(1),
        "hi85_pct": (g["rsr"].apply(lambda s: (s >= 85).mean() * 100)).round(1),
        "rsva_med": g["rsva"].median().round(1),
        "trend_pct": (g["trend_pass"].apply(lambda s: (s == True).mean() * 100)).round(1)
                   if "trend_pass" in df.columns else 0,
    }).reset_index()
    out = out[out["n"] >= args.min_n].sort_values("rsr_med", ascending=False)
    if out.empty:
        print("无满足 min-n 的行业")
        return

    os.makedirs(args.out, exist_ok=True)
    csv_p = os.path.join(args.out, "industry_strength.csv")
    out.to_csv(csv_p, index=False, encoding="utf-8-sig")

    date = str(df["date"].iloc[0]) if "date" in df.columns else ""
    L = ["# 行业强度横截面（等权）· %s" % date, "",
         "> 口径：成分股等权。RSR 中位=行业内个股强度中位；hi85=行业内 RSR≥85 的占比（扩散度）。",
         "> 与「板块涨幅榜」的区别：涨幅榜看当日谁涨，本表看谁**普遍走强**（扩散）。", ""]
    L.append("| 排名 | 行业 | 成分 | RSR中位 | RSR_P90 | ≥85占比 | RSV均中位 | 趋势模板占比 |")
    L.append("|---|---|---|---|---|---|---|---|")
    for i, r in enumerate(out.head(20).itertuples(), 1):
        L.append("| %d | %s | %d | %.1f | %.1f | %.1f%% | %.1f | %.1f%% |"
                 % (i, r.ind, r.n, r.rsr_med, r.rsr_p90, r.hi85_pct, r.rsva_med, r.trend_pct))
    weak = out.tail(10).iloc[::-1]
    L.append("")
    L.append("**最弱行业（末 10）**：" + "、".join(
        "%s(%.0f)" % (r.ind, r.rsr_med) for r in weak.itertuples()))
    L.append("")
    open(os.path.join(args.out, "industry_strength.md"), "w", encoding="utf-8").write("\n".join(L))
    print("行业强度 %d 个 → %s" % (len(out), csv_p))
    print(out.head(8)[["ind", "n", "rsr_med", "hi85_pct"]].to_string(index=False))


if __name__ == "__main__":
    main()
