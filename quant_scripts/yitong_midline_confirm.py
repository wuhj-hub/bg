#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
yitong_midline_confirm.py —— 一统天下 · 中线（极品底）5 分钟确认 + 额度表（2026-12-30 补）
=====================================================================================
背景（张穗鸿《一统天下》第 33 / 34 / 35 节）：
  中线机器 = 指导周期 **日线**（极品底 → 3K底分型 → 站上 5 日线）＋ 操作周期 **5 分钟**
            （5 分钟 买入信号 → 底分型 → 破分型首根高 → 回抽 5 均线站上 = 扣扳机）
  额度（第 35 节纠错口径）：先「三三三一」单只 ≤ 总资金 30% → 100 万 = 30 万；
            再乘级别仓位「日线指导 5 分钟 = 3 成」 → **9 万，拆 3 批，每批 3 万**
  铁律：指导周期是「授权」不是「下单权」——5 分钟不出信号，日线再亮也不动手

本脚本只做「确认层」：读 一统天下中线扫描_latest.json 的**新信号**（stage=信号, ago≤5,
箱顶空间≥10%, 已站上 MA5），逐只用 5 分钟数据跑 confirm5：
      5分钟 买入信号（波段买点>10 或 启动红柱）→ 3K 底分型（在信号之后）→
      破分型首根高（收盘>分型前一根高）→ 回抽 5 均线不破且收盘站上 → 已触发

产物：outputs/一统天下_中线5分钟确认_{date}.md  +  outputs/一统天下_中线5分钟确认_latest.json
"""
import os, sys, json, argparse, threading
from datetime import datetime, timezone, timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import yitong_midline_scan as ym

BJ = timezone(timedelta(hours=8))
BATCH_AMT = 30000.0
BATCHES = 3
CAP_SINGLE = 0.30          # 三三三一：单只 ≤ 总资金 30%
LEVEL_POS = 0.30           # 日线指导 5 分钟 = 3 成


def confirm5(code, since_day=""):
    """5 分钟确认层（与 confirm30 同序）：返回 status / 触发时间 / 触发价 / 止损参考"""
    loc = threading.local()
    rows = ym.fetch_sina(code, 5, 1023, loc) or []
    if len(rows) < 60:
        return {"status": "5分钟数据不足"}
    df = pd.DataFrame([(x["day"], float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"]))
                       for x in rows], columns=["day", "open", "high", "low", "close"])
    if since_day:
        df = df[df["day"] >= since_day].reset_index(drop=True)
        if len(df) < 20:
            return {"status": "5分钟数据不足(信号日之后)"}
    n = len(df)
    H = df.high.values; L = df.low.values; C = df.close.values
    r = ym.compute(df.set_index(pd.to_datetime(df["day"])))
    bd = r["boduandi"].values; qd = r["qidong_sig"].values
    sigs = [(i, "波段买点" if bd[i] > 10 else "启动") for i in range(max(0, n - 120), n)
            if bd[i] > 10 or qd[i]]
    if not sigs:
        return {"status": "5分钟无买入信号"}
    ma5 = pd.Series(C).rolling(5).mean().values
    fr = [k for k in range(max(1, n - 61), n - 1)
          if L[k] < L[k - 1] and L[k] < L[k + 1] and H[k] < H[k - 1] and H[k] < H[k + 1]]
    if not fr:
        return {"status": "5分钟有信号·无底分型", "sig_type": sigs[-1][1], "sig_day": df.day[sigs[-1][0]]}
    k = None; sg = None
    for kk in reversed(fr):
        cand = [x for x in sigs if kk - 40 <= x[0] <= kk + 1]
        if cand:
            k = kk; sg = cand[-1]; break
    if k is None:
        return {"status": "5分钟有信号·底分型在先(不计)", "sig_type": sigs[-1][1], "sig_day": df.day[sigs[-1][0]]}
    ref = H[k - 1]
    br = None
    for i in range(k + 1, n):
        if C[i] > ref:
            br = i; break
    base = {"sig_type": sg[1], "sig_day": df.day[sg[0]], "fr_day": df.day[k],
            "ref_high": round(float(ref), 2), "fr_low": round(float(L[k]), 2),
            "ma5_now": round(float(ma5[-1]), 2)}
    if br is None:
        return dict(status="5分钟底分型未突破", **base)
    for i in range(br, n):
        if L[i] <= ma5[i] * 1.005 and C[i] > ma5[i]:
            return dict(status="5分钟已触发", day=df.day[i], close=float(C[i]),
                        stop=round(float(L[i]), 2), **base)
    return dict(status="已突破待回抽", brk_day=df.day[br], **base)


def render(date_str, rows, total_capital=1000000.0):
    L = [f"# 一统天下 · 中线（极品底）5 分钟确认 {date_str}", ""]
    L.append(f"> 中线机器 = **日线指导（极品底→3K底分型→站上5日线）+ 5 分钟操作（信号→底分型→破首高→回抽5均线）**；"
             f"额度：单只 ≤ 总资金 {CAP_SINGLE:.0%}（{total_capital*CAP_SINGLE/10000:.0f}万）× 级别 {LEVEL_POS:.0%}"
             f" = **{total_capital*CAP_SINGLE*LEVEL_POS/10000:.0f} 万，拆 {BATCHES} 批，每批 {BATCH_AMT/10000:.0f} 万**。")
    L.append("> 铁律：日线只是「授权」，**5 分钟不出信号不动手**；卖点=日线顶分型/高出 → 5 分钟逐批减（不清仓）。")
    L.append("")
    if not rows:
        L.append("**今日无「日线新信号」（stage=信号 · 5日内 · 箱顶空间≥10% · 已站上MA5）→ 无需 5 分钟确认。**")
        return "\n".join(L)
    L.append("| 代码 | 名称 | 日线买点日 | 距今 | 现价 | 箱顶 | 到箱顶 | 5分钟状态 | 触发时间 | 触发价 | 止损(5分低/MA5) |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        c = r.get("c5", {})
        L.append("| {code} | {name} | {sig} | {ago}日 | {close} | {box} | {room}% | **{st}** | {day} | {px} | {stop} |".format(
            code=r["code"], name=r.get("name", ""), sig=r.get("sig", ""), ago=r.get("ago", ""),
            close=r.get("close", ""), box=r.get("box_top", ""), room=r.get("room", ""),
            st=c.get("status", ""), day=c.get("day", "—"),
            px=(f"{c['close']:.2f}" if c.get("close") else "—"),
            stop=(f"{c.get('stop')} / {c.get('ma5_now')}" if c.get("stop") else f"— / {c.get('ma5_now', '—')}")))
    L.append("")
    tot = 0.0
    L.append("## 逐只依据")
    for r in rows:
        c = r.get("c5", {})
        L.append(f"- **{r.get('name','')}({r['code']})** 日线买点 {r.get('sig','')}（箱顶 {r.get('box_top','')}，空间 {r.get('room','')}%）")
        L.append(f"  - 5 分钟：{c.get('status','')}"
                 + (f"｜信号 {c.get('sig_type','')} {c.get('sig_day','')}" if c.get('sig_day') else "")
                 + (f"｜底分型 {c.get('fr_day','')}（分型低 {c.get('fr_low')}，首高 {c.get('ref_high')}）" if c.get('fr_day') else ""))
        if c.get("status") == "5分钟已触发":
            L.append(f"  - → **扣扳机：{c.get('day')} 收 {c.get('close')}**｜买 1 批 {BATCH_AMT/10000:.0f} 万（最多 {BATCHES} 批 = {BATCH_AMT*BATCHES/10000:.0f} 万）｜"
                     f"5 分钟破 MA5({c.get('ma5_now')}) 或 5 分钟顶分型 → 减 1 批")
            tot += BATCH_AMT
        elif c.get("status") == "已突破待回抽":
            L.append(f"  - → 已突破（{c.get('brk_day')}），**等回抽 5 均线站上再买**（回抽不破才扣扳机）")
    if tot:
        L.append("")
        L.append(f"**今日已触发额度合计：{tot/10000:.0f} 万**（每只最多 {BATCH_AMT*BATCHES/10000:.0f} 万；单只 ≤ {total_capital*CAP_SINGLE/10000:.0f} 万总上限）")
    L.append("")
    L.append("---")
    L.append("⚠️ 本表为机械规则提示（公开数据自动生成），不构成投资建议。")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--date", default="")
    a = ap.parse_args()
    sp = os.path.join(a.outdir, "一统天下中线扫描_latest.json")
    if not os.path.exists(sp):
        print("[SKIP] 未找到", sp)
        return 0
    scan = json.load(open(sp, encoding="utf-8"))
    date = a.date or scan.get("date") or datetime.now(BJ).strftime("%Y-%m-%d")
    mid = scan.get("midline") or []
    cand = [x for x in mid
            if x.get("stage") == "信号" and (x.get("ago") is not None and x["ago"] <= 5)
            and (x.get("room") or 0) >= 10 and x.get("above_ma5")]
    print(f"[中线5分] {date} midline {len(mid)} → 新信号候选 {len(cand)}")
    rows = []
    for x in cand:
        c5 = confirm5(x["code"], since_day=x.get("sig") or "")
        x2 = dict(x); x2["c5"] = c5
        rows.append(x2)
        print("  ", x["code"], x.get("name", ""), "|", c5.get("status"), "|", c5.get("day", ""),
              c5.get("close", ""), "|", c5.get("ma5_now", ""))
    md = render(date, rows)
    mp = os.path.join(a.outdir, f"一统天下_中线5分钟确认_{date}.md")
    open(mp, "w", encoding="utf-8").write(md)
    json.dump({"date": date, "cap": {"single_max": 300000, "level_pos": 0.30, "per_batch": BATCH_AMT,
                                      "batches": BATCHES}, "rows": rows},
              open(os.path.join(a.outdir, "一统天下_中线5分钟确认_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("→", mp)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
