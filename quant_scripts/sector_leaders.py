#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板块领涨集群 + 个股买点特征（按猛兽选股派原理）

原文依据：
  · 板块锁定：领涨股集群 = 板块内 ≥2 只 RPS>95 且同步突破（首破新高/口袋支点/枢轴点）
  · 个股买点：枢轴点突破（近高突破）/ 低吸 BLT（回撤<1/3、缩量、均线支撑）/ 蓄势（贴高波动收缩）

两种数据源：
  1) --bars <pkl|json>   本地全市场日线（可算"近3日新高、距60日高、站MA20"）
  2) --snapshot <csv>    CI 用 strength_snapshot.csv（beast_snapshot_ci 产出，已含 RPS20/60/120 + ind_l3）
                         无历史序列 → 只按 RPS 分层打标签（🚀突破/🌱蓄势/💧回踩 退化为 RPS 组合判据）
"""
import os, sys, json, argparse
import numpy as np
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CACHE = "/sandbox/workspace/beast_strength/cache_bars_250.pkl"


# ---------------- 数据源 ----------------
def build_from_bars(path, l3):
    d = pd.read_pickle(path) if path.endswith(".pkl") else json.load(open(path, encoding="utf-8"))
    cols = {}
    for c, v in d.items():
        df = v[1] if isinstance(v, tuple) else v
        cols[str(c).zfill(6)] = pd.Series(df["close"].values.astype(float), index=pd.to_datetime(df["date"]))
    P = pd.DataFrame(cols).sort_index()
    P = P[~P.index.duplicated()]
    print("日线面板 %d 日 × %d 只（%s ~ %s）" % (P.shape[0], P.shape[1], P.index[0].date(), P.index[-1].date()), flush=True)

    rps = {n: P.pct_change(n, fill_method=None).rank(axis=1, pct=True) * 100 for n in (20, 60, 120)}
    last = P.iloc[-1]
    ma20 = P.rolling(20).mean().iloc[-1]
    hi60 = P.iloc[-60:].max()
    dist_hi = (last / hi60 - 1) * 100
    nh3 = (P.iloc[-3:] >= hi60 * 0.9998).any()

    rows = []
    for c in P.columns:
        ind = l3.get(c)
        if not ind:
            continue
        rows.append({"code": c, "ind": ind,
                     "rps20": rps[20][c].iloc[-1], "rps60": rps[60][c].iloc[-1], "rps120": rps[120][c].iloc[-1],
                     "dist_hi": dist_hi[c],
                     "above20": bool(last[c] > ma20[c]) if np.isfinite(ma20[c]) else False,
                     "nh3": bool(nh3[c]), "close": last[c]})
    D = pd.DataFrame(rows).dropna(subset=["rps20"])
    date = P.index[-1].strftime("%Y-%m-%d")
    return D, date, "全市场 %d 只日线（%s）" % (P.shape[1], P.index[-1].date())


def _pick(df, names, aliases, default=np.nan):
    for a in aliases:
        if a in df.columns:
            return df[a]
    return pd.Series([default] * len(df), index=df.index)


def build_from_snapshot(path, l3):
    df = pd.read_csv(path)
    df["code"] = df["code"].astype(str).str.zfill(6)
    ind = _pick(df, None, ["ind_l3", "ind"], "未分类")
    D = pd.DataFrame({
        "code": df["code"], "ind": ind.fillna("未分类"),
        "rps20": pd.to_numeric(_pick(df, None, ["rps_20", "rps20"]), errors="coerce"),
        "rps60": pd.to_numeric(_pick(df, None, ["rps_60", "rps60"]), errors="coerce"),
        "rps120": pd.to_numeric(_pick(df, None, ["rps_120", "rps120"]), errors="coerce"),
        "dist_hi": np.nan, "above20": True, "nh3": False,
        "close": pd.to_numeric(_pick(df, None, ["close", "price"]), errors="coerce"),
    })
    D = D.dropna(subset=["rps20"])
    # snapshot 无历史序列：用 RPS 高位 + 距高近似判断突破（dist_hi 缺失时按 RPS 判定）
    if "dist_lb_pct" in df.columns:
        D["dist_hi"] = pd.to_numeric(df["dist_lb_pct"], errors="coerce")
    date = str(df["date"].iloc[0])[:10] if "date" in df.columns else pd.Timestamp.now().strftime("%Y-%m-%d")
    return D, date, "强度快照 %d 只（strength_snapshot.csv）" % len(D)


# ---------------- 标签 ----------------
def tag_bars(r):
    if r.nh3 and r.rps20 >= 85:
        return "🚀突破"
    if r.rps60 >= 85 and -12 <= r.dist_hi <= -3 and r.above20:
        return "💧回踩"
    if 50 <= r.rps20 < 85 and r.dist_hi >= -5:
        return "🌱蓄势"
    if r.rps20 >= 95:
        return "🔥极强"
    return ""


def tag_snapshot(r):
    """无历史序列时的退化判据：以三周期 RPS 组合近似四种买点。"""
    if r.rps20 >= 95 and r.rps60 >= 85:
        return "🚀突破"
    if r.rps60 >= 90 and 50 <= r.rps20 < 90:
        return "💧回踩"
    if 60 <= r.rps20 < 90 and r.rps120 >= 70:
        return "🌱蓄势"
    if r.rps20 >= 95:
        return "🔥极强"
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", default=DEFAULT_CACHE, help="本地全市场日线缓存")
    ap.add_argument("--snapshot", default="", help="CI：outputs/strength_snapshot.csv")
    ap.add_argument("--out", default="outputs")
    ap.add_argument("--min-n", type=int, default=5)
    ap.add_argument("--top", type=int, default=30)
    a = ap.parse_args()

    l3 = {}
    for p in (os.path.join(BASE, "industry_map_l3.json"), "quant_scripts/industry_map_l3.json"):
        try:
            l3 = {str(k).zfill(6): v for k, v in json.load(open(p, encoding="utf-8")).items()}
            break
        except Exception:
            continue

    use_snapshot = bool(a.snapshot) and os.path.exists(a.snapshot)
    if use_snapshot:
        D, date, src = build_from_snapshot(a.snapshot, l3)
        D["tag"] = D.apply(tag_snapshot, axis=1)
    else:
        D, date, src = build_from_bars(a.bars, l3)
        D["tag"] = D.apply(tag_bars, axis=1)
    print("数据源：%s｜行业 %d 个" % (src, D.ind.nunique()), flush=True)

    # 名称表
    names = {}
    for p in ("/sandbox/workspace/all_mainboard.csv", "all_mainboard.csv"):
        try:
            import csv as _csv
            with open(p, encoding="utf-8-sig") as f:
                for row in _csv.DictReader(f):
                    c = (row.get("code") or "").strip()
                    if c:
                        names[c.zfill(6)] = (row.get("name") or "").strip()
            if names:
                break
        except Exception:
            continue
    try:
        sys.path.insert(0, BASE)
        import beast_snapshot_ci as _bsc
        for _c, _nm in _bsc.sina_all():
            if _nm:
                names[str(_c).zfill(6)] = _nm.strip()
        print("名称表 %d 只（新浪全A）" % len(names), flush=True)
    except Exception as _e:
        print("[WARN] 名称补全失败：%s" % _e, flush=True)

    # ── 行业聚合
    aggs = []
    for ind, g in D.groupby("ind"):
        if len(g) < a.min_n:
            continue
        n95 = int((g.rps20 >= 95).sum())
        n85 = int((g.rps20 >= 85).sum())
        n120 = int((g.rps120 >= 90).sum())
        n80 = int((g.rps20 >= 80).sum())
        nnh = int(g.nh3.sum()) if not use_snapshot else int((g.rps20 >= 95).sum())
        # 集群口径（2026-12-09 校准）：用「占比」而非「绝对只数」。
        #   绝对只数有数学陷阱：RPS120≥90 是全市场 top10%，行业均值 ~2 只 → 一半行业都能"达标"。
        #   改占比后：长周期强(RPS120≥90 占比≥25%) 且 短期不弱(RPS20≥80 占比≥40%)。
        #   该口径能自动区分"真集群"与"短期脉冲"（脉冲=RPS20 占比高但 RPS120 占比低）。
        r120p = n120 / len(g)
        r80p = n80 / len(g)
        cluster = ("🚀集群" if (r120p >= 0.25 and r80p >= 0.40 and n120 >= 2)
                   else ("🟡单极" if (r120p >= 0.15 or n95 >= 2) else ""))
        lead = g.sort_values(["rps20", "rps60"], ascending=False).head(3)
        aggs.append({"ind": ind, "n": len(g), "med": g.rps20.median(), "med120": g.rps120.median(),
                     "n95": n95, "n85": n85, "n120": n120, "n80": n80, "nnh": nnh, "cluster": cluster,
                     "r120p": round(r120p * 100), "r80p": round(r80p * 100),
                     "lead_codes": [r.code for r in lead.itertuples()]})
    A = pd.DataFrame(aggs).sort_values(["n120", "n95", "med"], ascending=False)

    def lead_str(ind):
        g = D[D.ind == ind].sort_values(["rps20", "rps60"], ascending=False).head(3)
        out = []
        for r in g.itertuples():
            out.append("%s%s%.0f%s" % (names.get(r.code) or r.code,
                                       (" " + r.tag) if r.tag else "", r.rps20, "↑" if r.nh3 else ""))
        return " ／ ".join(out)
    A["leaders"] = [lead_str(i) for i in A.ind]

    os.makedirs(a.out, exist_ok=True)
    nh_note = "**≥2 只近 3 日创 60 日新高**（同步突破）" if not use_snapshot else "≥2 只 RPS20>95（快照无历史序列，以 RPS95 只数近似同步突破）"
    L = ["# 板块领涨集群 + 个股买点特征 · %s" % date, "",
         "- 数据：%s" % src,
         "- 口径（猛兽选股派 · 已校准）：领涨集群 = **RPS120≥90 占比≥25%**（长周期强）且 **RPS20≥80 占比≥40%**（短期不弱），且 ≥2 只。",
         "- 为何不用\"≥2 只 RPS20>95\"：RPS 是横截面分位，RPS20>95 是全市场 top5%，行业均值约 1 只 → 任何行业都容易凑到 2 只，"
         "实测 188 个行业有 45 个\"达标\"，且多为单日暴涨的脉冲板块。改用占比后只剩个位数，且能自动识别脉冲"
         "（脉冲特征：RPS20≥80 占比高、但 RPS120≥90 占比低）。",
         "- 分工：**RSR（含量）定板块强度**，**RPS（纯价）定领涨集群**——这与原文一致（板块用 RSR，集群用 RPS）",
         "- 个股标签：🚀突破（新高+RPS≥85）｜💧回踩（RPS60≥85、回撤可控、站MA20）｜🌱蓄势（贴高波动收缩）｜🔥极强（RPS20≥95）",
         "- RPS=近 n 日涨幅横截面百分位（不含成交额，与 RSR/SSV 口径不同，仅作板块内横向比较）", "",
         "## 一、领涨集群（按 RPS120≥90 只数排序，前 %d）" % a.top, "",
         "| # | 行业 | 成分 | RPS20中位 | RPS120中位 | RPS120≥90 | RPS20≥95 | %s | 集群 | 领涨股（Top3） |" % ("近3日新高" if not use_snapshot else "—"),
         "|---|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(A.head(a.top).itertuples(), 1):
        L.append("| %d | %s | %d | %.0f | %.0f | **%d 只(%.0f%%)** | %d 只(%.0f%%) | %d | %s | %s |" % (
            i, r.ind, r.n, r.med, r.med120, r.n120, r.r120p, r.n95, r.r80p, r.nnh, r.cluster, r.leaders))

    L += ["", "## 二、集群启动名单（🚀集群）", ""]
    cl = A[A.cluster == "🚀集群"]
    if len(cl):
        L += ["| 行业 | 成分 | RPS120≥90 | RPS20≥80 | 同步突破 | 领涨股 |", "|---|---|---|---|---|---|"]
        for r in cl.itertuples():
            L.append("| %s | %d | %d 只(%.0f%%) | %d 只(%.0f%%) | %d | %s |" % (
                r.ind, r.n, r.n120, r.r120p, r.n80, r.r80p, r.nnh, r.leaders))
    else:
        L.append("无（当日无板块满足 ≥2 只 RPS>95 且同步突破）")

    for t, ttl in (("🚀突破", "三、突破型个股（近3日新高 + RPS20≥85）"),
                   ("💧回踩", "四、回踩型个股（强势回调，距高可控且站上 MA20）"),
                   ("🌱蓄势", "五、蓄势型个股（贴高波动收缩）")):
        sub = D[D.tag == t].sort_values("rps20", ascending=False).head(25)
        L += ["", "## " + ttl, ""]
        if len(sub):
            L += ["| 代码 | 名称 | 行业 | RPS20 | RPS60 | RPS120 | 距60日高 | 站MA20 |",
                  "|---|---|---|---|---|---|---|---|"]
            for r in sub.itertuples():
                L.append("| %s | %s | %s | %.0f | %.0f | %.0f | %s | %s |" % (
                    r.code, names.get(r.code) or "", r.ind, r.rps20, r.rps60, r.rps120,
                    "—" if np.isnan(r.dist_hi) else "%+.1f%%" % r.dist_hi, "✓" if r.above20 else "×"))
        else:
            L.append("无")

    p = os.path.join(a.out, "sector_leaders_%s.md" % date)
    open(p, "w", encoding="utf-8").write("\n".join(L))
    A.drop(columns=["lead_codes"]).to_csv(os.path.join(a.out, "sector_leaders_%s.csv" % date),
                                          index=False, encoding="utf-8-sig")
    print("→ %s" % p)
    print("集群 %d｜突破 %d｜回踩 %d｜蓄势 %d" % (
        len(cl), (D.tag == "🚀突破").sum(), (D.tag == "💧回踩").sum(), (D.tag == "🌱蓄势").sum()))


if __name__ == "__main__":
    main()
