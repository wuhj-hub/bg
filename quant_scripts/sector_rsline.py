#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
板块 RS Line + 多周期 RPS/RSR（吸收猛兽派四篇）
  · 三级行业板块（自由2025）
  · 跟随市场发现产业、行业、以及细分板块（时间的沙丘）
  · 解密强势板块的发现过程（猛兽猛禽）
  · 用RS Line预判板块动向（三藐）

口径：
  RPSn  = 行业近 n 日涨幅 的横截面百分位（原文“RPS 20/50/120”口径）
  RSRn  = 0.6×SSVn分位 + 0.4×RSVn分位（我方猛兽口径，144 与原文一致）
  RSLine= 行业指数 / 上证指数 × 100；判据：
     A 底背离   : 行业创 LOOK 日新低，RSLine 未创新低且 20 日斜率>0
     B RSLine新高: RSLine 创 HI 日新高
     C 持续抬升  : RSLine 站上 MA20 且 20 日斜率>0
  刚翻红 : RPS20 近 FLIP 日内上穿 50，且 RPS50 环比抬升
"""
import json, os, sys, time, urllib.request
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import beast_strength as bs

BASE = os.path.dirname(os.path.abspath(__file__))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
K_URL = "https://d.10jqka.com.cn/v6/line/bk_{code}/01/all.js"
IDX_URL = "https://d.10jqka.com.cn/v6/line/hs_{code}/01/all.js"
LOOK, HI, FLIP = 60, 60, 5


def get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Referer": "http://q.10jqka.com.cn/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch(code, is_index=False):
    s = get((IDX_URL if is_index else K_URL).format(code=code)).decode("utf-8", "ignore")
    i, j = s.find("("), s.rfind(")")
    d = json.loads(s[i + 1:j])
    return bs.parse_ths(d)


def rsv_ssv(df, n):
    c = df["close"].astype(float); a = df["amount"].astype(float)
    mp = max(20, n // 2)
    llv = df["low"].astype(float).rolling(n, min_periods=mp).min()
    hhv = df["high"].astype(float).rolling(n, min_periods=mp).max()
    rsv = (c - llv) / (hhv - llv).replace(0, np.nan) * 100
    vwa = (a * c).rolling(n, min_periods=mp).sum() / a.rolling(n, min_periods=mp).sum()
    ssv = (c - vwa) / vwa * 100
    return rsv, ssv


def main():
    inds = [(x["code"], x["ind"]) for x in json.load(open(
        os.path.join(BASE, "industry_list_ths.json"), encoding="utf-8"))]
    print("行业 %d 个" % len(inds), flush=True)
    mkt = fetch("1A0001", is_index=True)
    mc = pd.Series(mkt["close"].astype(float).values, index=pd.to_datetime(mkt["date"]))
    print("大盘 上证 %d 根 最新 %s 收 %.2f" % (len(mc), mc.index[-1].date(), mc.iloc[-1]), flush=True)

    closes, rsvd, ssvd = {}, {}, {}
    for k, (code, name) in enumerate(inds, 1):
        try:
            df = fetch(code)
        except Exception:
            continue
        if len(df) < 160:
            continue
        idx = pd.to_datetime(df["date"])
        closes[name] = pd.Series(df["close"].astype(float).values, index=idx)
        for n in (20, 50, 120, 144):
            r, s = rsv_ssv(df, n)
            rsvd.setdefault(n, {})[name] = float(r.iloc[-1])
            ssvd.setdefault(n, {})[name] = float(s.iloc[-1])
        if k % 20 == 0:
            print("  %d/%d" % (k, len(inds)), flush=True)
        time.sleep(0.1)

    P = pd.DataFrame(closes).sort_index()           # 日期 × 行业 收盘
    names = list(P.columns)
    # RPS：n 日涨幅 → 按日横截面百分位
    rps = {}
    for n in (20, 50, 120):
        r = P.pct_change(n)
        rps[n] = r.rank(axis=1, pct=True) * 100

    rows = []
    for nm in names:
        c = P[nm].dropna()
        if len(c) < 160:
            continue
        rec = {"ind": nm, "close": round(float(c.iloc[-1]), 1),
               "ret20": round(float(P[nm].pct_change(20).iloc[-1]) * 100, 1)}
        for n in (20, 50, 120):
            rec["rps%d" % n] = round(float(rps[n][nm].iloc[-1]), 0) if nm in rps[n] else np.nan
        for n in (20, 50, 120, 144):
            rec["rsr%d" % n] = np.nan
        # RSR 逐期在此简化：用当期 rsv/ssv 横截面分位
        rows.append(rec)

    D = pd.DataFrame(rows).set_index("ind")
    for n in (20, 50, 120, 144):
        rv = pd.Series(rsvd[n]); sv = pd.Series(ssvd[n])
        D["rsr%d" % n] = (0.6 * sv.rank(pct=True) * 100 + 0.4 * rv.rank(pct=True) * 100).reindex(D.index)

    # RS Line
    for nm in D.index:
        c = P[nm].dropna()
        rs = (c / mc.reindex(c.index).ffill() * 100).dropna()
        if len(rs) < LOOK + 25:
            continue
        ma20 = rs.rolling(20).mean()
        slope = (rs.iloc[-1] / rs.iloc[-21] - 1) * 100
        D.loc[nm, "rsline"] = round(float(rs.iloc[-1]), 1)
        D.loc[nm, "rs_dist_hi"] = round(float(rs.iloc[-1] / rs.iloc[-HI:].max() - 1) * 100, 1)
        D.loc[nm, "rs_slope20"] = round(float(slope), 1)
        D.loc[nm, "rs_above_ma20"] = bool(rs.iloc[-1] > ma20.iloc[-1])
        D.loc[nm, "rs_new_high"] = bool(rs.iloc[-1] >= rs.iloc[-HI:].max() * 0.9999)
        D.loc[nm, "divergence"] = bool(
            c.iloc[-1] <= c.iloc[-LOOK:].min() * 1.001
            and rs.iloc[-1] > rs.iloc[-LOOK:].min() * 1.001 and slope > 0)
        # 刚翻红
        r20 = rps[20][nm].dropna()
        r50 = rps[50][nm].dropna()
        just = False
        if len(r20) > FLIP + 2:
            cross = (r20.iloc[-1] >= 50) and (r20.iloc[-FLIP - 1] < 50)
            just = bool(cross and len(r50) > 6 and r50.iloc[-1] > r50.iloc[-6])
        D.loc[nm, "just_flip"] = just

    D = D.sort_values("rsr144", ascending=False)
    outdir = os.environ.get("OUT_DIR") or os.path.join(BASE, "out_sector")
    os.makedirs(outdir, exist_ok=True)
    D.to_csv(os.path.join(outdir, "sector_rsline.csv"), encoding="utf-8-sig")

    def tags(r):
        t = []
        if r.get("rs_new_high"): t.append("🔺RSLine新高")
        if r.get("divergence"): t.append("🟢底背离")
        if r.get("just_flip"): t.append("🔴刚翻红")
        if r.get("rs_above_ma20") and r.get("rs_slope20", 0) > 0: t.append("📈抬升")
        elif r.get("rs_slope20", 0) < -1: t.append("📉转弱")
        return " ".join(t) or "—"

    L = ["# 板块 RS Line + 多周期 RPS/RSR（猛兽派四篇吸收）\n",
         "- 行业 %d 个｜基准=上证指数｜数据日 %s" % (len(D), P.index[-1].date()),
         "- RPSn=近 n 日涨幅横截面百分位（原文口径）；RSRn=0.6×SSVn分位+0.4×RSVn分位（我方口径）",
         "- RSLine=行业指数/上证×100；🔺=创60日新高　🟢=板块创新低而RSLine不创新低　🔴=RPS20 近5日上穿50\n",
         "| # | 行业 | 点位 | 20日% | RPS20 | RPS50 | RPS120 | RSR144 | RSLine | 距60日高 | 斜率20 | 状态 |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, (nm, r) in enumerate(D.iterrows(), 1):
        L.append("| %d | %s | %.0f | %+.1f | %.0f | %.0f | %.0f | %.0f | %.1f | %+.1f%% | %+.1f | %s |" % (
            i, nm, r["close"], r["ret20"], r["rps20"], r["rps50"], r["rps120"], r["rsr144"],
            r.get("rsline", 0), r.get("rs_dist_hi", 0), r.get("rs_slope20", 0), tags(r)))

    def block(title, sub, cols, widths):
        L.append("\n## " + title + "\n")
        if sub.empty:
            L.append("无")
            return
        L.append(sub.to_string(index=False))

    L.append("\n## 🔺 RSLine 创 60 日新高（先于大盘）\n")
    hi = D[D.get("rs_new_high") == True]
    L.append(hi[["close", "ret20", "rps20", "rps50", "rps120", "rsr144", "rs_dist_hi", "rs_slope20"]].round(1).to_string() if len(hi) else "无")

    L.append("\n## 🟢 底背离（板块创新低 · RSLine 不创新低 · 斜率转正）\n")
    dv = D[D.get("divergence") == True].sort_values("rs_slope20", ascending=False)
    L.append(dv[["close", "ret20", "rps20", "rps50", "rsr144", "rs_dist_hi", "rs_slope20"]].round(1).to_string() if len(dv) else "无")

    L.append("\n## 🔴 刚翻红（RPS20 近 5 日上穿 50 且 RPS50 抬升）\n")
    jf = D[D.get("just_flip") == True].sort_values("rps20", ascending=False)
    L.append(jf[["close", "ret20", "rps20", "rps50", "rps120", "rsr144", "rs_slope20"]].round(1).to_string() if len(jf) else "无")

    L.append("\n## 多周期共振（RPS20≥85 且 RPS50≥85 且 RPS120≥80）\n")
    res = D[(D.rps20 >= 85) & (D.rps50 >= 85) & (D.rps120 >= 80)].sort_values("rps20", ascending=False)
    L.append(res[["ret20", "rps20", "rps50", "rps120", "rsr144", "rs_dist_hi", "rs_slope20"]].round(1).to_string() if len(res) else "无")

    L.append("\n## 长周期强 · 短周期弱（RPS120≥85 但 RPS20<50，回调观察）\n")
    ob = D[(D.rps120 >= 85) & (D.rps20 < 50)].sort_values("rps120", ascending=False)
    L.append(ob[["ret20", "rps20", "rps50", "rps120", "rsr144", "rs_dist_hi", "rs_slope20"]].round(1).to_string() if len(ob) else "无")

    open(os.path.join(outdir, "sector_rsline.md"), "w", encoding="utf-8").write("\n".join(L))
    print("完成 → %s" % os.path.join(outdir, "sector_rsline.md"))
    print("新高 %d｜底背离 %d｜刚翻红 %d｜共振 %d｜长强弱短 %d" % (len(hi), len(dv), len(jf), len(res), len(ob)))


if __name__ == "__main__":
    main()
