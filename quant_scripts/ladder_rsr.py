#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
层级时间差：三级行业 RPS vs 二级行业 RPS（吸收《三级行业板块》）
  · 三级 = industry_map_l3.json（东财细分，201 个，覆盖约 3900 只）
  · 二级 = em_industry.json（东财细分行业，约 125 个）
  · 行业指数 = 成分股等权日收益累乘（停牌按可对齐日等权）
  · RPSn = 行业近 n 日涨幅 横截面百分位（原文口径 20/50/120）
输出：
  1) 三级已强、二级未强（左侧候选）
  2) 双级共振（二级 RPS20≥80 且 三级 RPS20≥90）
  3) 时间差榜（三级 RPS20 上穿 85 早于二级的天数）
"""
import os, sys, time, pickle
import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
import beast_snapshot_ci as bsc

CACHE = os.path.join(BASE, "cache_bars_250.pkl")
OUT = os.path.join(BASE, "out_ladder")
MIN_N = 5          # 行业最少成分股
CROSS = 85         # 穿越阈值
WIN = 120          # 近 120 交易日找穿越


def load_bars():
    if os.path.exists(CACHE):
        d = pickle.load(open(CACHE, "rb"))
        print("缓存 %d 只" % len(d))
        return d
    out, t0 = {}, time.time()
    if os.path.exists(CACHE + ".part"):
        out = pickle.load(open(CACHE + ".part", "rb"))
        print("续跑：已有 %d 只" % len(out))
    pairs = [p for p in bsc.sina_all() if p[0] not in out]
    print("待取 %d 只" % len(pairs))
    B = 100
    for i in range(0, len(pairs), B):
        chunk = pairs[i:i + B]
        txt = bsc.run_ws(["kline", ",".join(bsc.norm(c) for c, _ in chunk),
                          "--period", "day", "--limit", "250"], timeout=300)
        got = bsc.parse_md(txt)
        for c, name in chunk:
            df = got.get(bsc.norm(c))
            if df is not None and len(df) >= 60:
                out[c] = (name, df[["date", "close"]])
        print("  %d/%d 累计 %d  %.0fs" % (min(i + B, len(pairs)), len(pairs), len(out), time.time() - t0), flush=True)
        if (i // B) % 10 == 0 and out:
            pickle.dump(out, open(CACHE + ".part", "wb"))
        time.sleep(0.2)
    pickle.dump(out, open(CACHE, "wb"))
    print("取数完成 %d 只，已缓存" % len(out))
    return out


def build_index(panel, groups):
    """panel: DataFrame 日期×代码 收盘；groups: {code: 行业} → DataFrame 日期×行业 指数"""
    cols = {}
    for g in sorted(set(groups.values())):
        codes = [c for c, gg in groups.items() if gg == g and c in panel.columns]
        if len(codes) < MIN_N:
            continue
        sub = panel[codes]
        ret = sub.pct_change(fill_method=None)
        r = ret.mean(axis=1, skipna=True)
        r.iloc[0] = 0.0
        idx = (1 + r.fillna(0)).cumprod() * 100
        cols[g] = idx
    return pd.DataFrame(cols)


def main():
    bars = load_bars()
    closes = {c: pd.Series(v[1]["close"].values.astype(float), index=pd.to_datetime(v[1]["date"])) for c, v in bars.items()}
    panel = pd.DataFrame(closes).sort_index()
    panel = panel[~panel.index.duplicated()]
    print("面板 %d 日 × %d 只  (%s ~ %s)" % (panel.shape[0], panel.shape[1], panel.index[0].date(), panel.index[-1].date()))

    l3 = {str(k).zfill(6): v for k, v in __import__("json").load(open(os.path.join(BASE, "industry_map_l3.json"), encoding="utf-8")).items()}
    em = __import__("json").load(open(os.path.join(BASE, "em_industry.json"), encoding="utf-8"))["stocks"]
    l2 = {str(k).zfill(6): (v.get("ind") or None) for k, v in em.items()}
    l2 = {k: v for k, v in l2.items() if v}

    g3 = {c: l3[c] for c in panel.columns if c in l3}
    g2 = {c: l2[c] for c in panel.columns if c in l2}
    print("配对：三级 %d 只 / 二级 %d 只" % (len(g3), len(g2)))

    I3 = build_index(panel, g3)
    I2 = build_index(panel, g2)
    print("行业指数：三级 %d 个 / 二级 %d 个" % (I3.shape[1], I2.shape[1]))

    def rps(P):
        out = {}
        for n in (20, 50, 120):
            out[n] = P.pct_change(n, fill_method=None).rank(axis=1, pct=True) * 100
        return out
    R3, R2 = rps(I3), rps(I2)

    # 三级 → 归属二级（成分股 l2 众数）
    owner = {}
    for c in g3:
        if c in g2:
            owner.setdefault(g3[c], []).append(g2[c])
    owner = {k: pd.Series(v).value_counts().index[0] for k, v in owner.items() if v}

    def cross_date(rp, name, th=CROSS):
        if name not in rp.columns:
            return None
        s = rp[name].dropna().iloc[-WIN:]
        above = s >= th
        if not above.any():
            return None
        # 最后一次「由 <th 到 >=th」
        flip = above & (~above.shift(1).fillna(False))
        d = flip[flip].index
        return d[-1] if len(d) else None

    rows = []
    for name3 in I3.columns:
        ow = owner.get(name3)
        if not ow or ow not in I2.columns:
            continue
        r = {"l3": name3, "l2": ow,
             "r3_20": R3[20][name3].iloc[-1], "r3_50": R3[50][name3].iloc[-1], "r3_120": R3[120][name3].iloc[-1],
             "r2_20": R2[20][ow].iloc[-1], "r2_50": R2[50][ow].iloc[-1], "r2_120": R2[120][ow].iloc[-1],
             "ret3_20": (I3[name3].iloc[-1] / I3[name3].iloc[-21] - 1) * 100,
             "n3": int((panel.columns.isin([c for c in g3 if g3[c] == name3])).sum())}
        d3, d2 = cross_date(R3[20], name3), cross_date(R2[20], ow)
        r["d3"] = d3
        r["d2"] = d2
        if d3 is not None and d2 is not None:
            r["lead_days"] = int(I3.index.get_loc(d3) - I3.index.get_loc(d2)) if d3 in I3.index and d2 in I3.index else None
        elif d3 is not None and d2 is None:
            r["lead_days"] = None
        else:
            r["lead_days"] = None
        rows.append(r)

    D = pd.DataFrame(rows).set_index("l3")
    D = D.round(1)
    os.makedirs(OUT, exist_ok=True)
    D.to_csv(os.path.join(OUT, "ladder_diff.csv"), encoding="utf-8-sig")

    left = D[(D.r3_20 >= 85) & (D.r3_120 >= 70) & (D.r2_20 < 70)].sort_values("r3_20", ascending=False)
    dual = D[(D.r2_20 >= 80) & (D.r3_20 >= 90)].sort_values("r3_20", ascending=False)
    lead = D[(D.r3_20 >= 85) & (D.r2_20 < 85)].copy()
    lead["gap"] = lead.r3_20 - lead.r2_20
    lead = lead.sort_values("gap", ascending=False)

    def tb(df, cols):
        if df.empty:
            return "无"
        return df[cols].to_string()

    tri = D[(D.r3_20 >= 85) & (D.r3_50 >= 80) & (D.r3_120 >= 80) & (D.r2_20 >= 80)].sort_values("r3_20", ascending=False)
    left_real = left[left.ret3_20 > 0]
    pulse = D[(D.r3_20 >= 90) & (D.r3_50 < 60)].sort_values("r3_20", ascending=False)

    L = ["# 层级时间差：三级 vs 二级行业 RPS\n",
         "- 数据日 %s｜三级行业 %d 个｜二级行业 %d 个｜成分股 ≥%d 只" % (panel.index[-1].date(), I3.shape[1], I2.shape[1], MIN_N),
         "- RPSn = 行业近 n 日涨幅横截面百分位；穿越阈值 %d，回看 %d 交易日" % (CROSS, WIN), "",
         "## 一、三级已强 · 二级未强（左侧候选）\n", tb(left, ["l2", "r3_20", "r3_50", "r3_120", "r2_20", "ret3_20", "n3"]),
         "\n## 二、双级共振（二级 RPS20≥80 且 三级 RPS20≥90）\n", tb(dual, ["l2", "r3_20", "r3_50", "r3_120", "r2_20", "r2_50", "ret3_20", "n3"]),
         "\n## 三、三级领先二级（RPS20 差值排序）\n", tb(lead.head(25), ["l2", "r3_20", "r2_20", "gap", "r3_120", "n3"]),
         "\n## 四、三级显著强（RPS20≥90 全部）\n", tb(D[D.r3_20 >= 90].sort_values("r3_20", ascending=False), ["l2", "r3_20", "r3_50", "r3_120", "r2_20", "ret3_20", "n3"]),
         "\n## 五、真·三周期共振（三级 20/50/120 全≥80 且 二级 RPS20≥80）\n", tb(tri, ["l2", "r3_20", "r3_50", "r3_120", "r2_20", "ret3_20", "n3"]),
         "\n## 六、左侧真启动（三级强且二级未动，且 20 日绝对收益>0）\n", tb(left_real, ["l2", "r3_20", "r2_20", "r3_120", "ret3_20", "n3"]),
         "\n## 七、单周期脉冲（RPS20≥90 但 RPS50<60，超跌反抽）\n", tb(pulse, ["l2", "r3_20", "r3_50", "r3_120", "r2_20", "ret3_20", "n3"])]
    open(os.path.join(OUT, "ladder_diff.md"), "w", encoding="utf-8").write("\n".join(L))
    print("\n三级行业 %d｜左侧 %d（真启动 %d）｜共振 %d｜三周期共振 %d｜脉冲 %d" % (len(D), len(left), len(left_real), len(dual), len(tri), len(pulse)))
    print("→ %s" % os.path.join(OUT, "ladder_diff.md"))


if __name__ == "__main__":
    main()
