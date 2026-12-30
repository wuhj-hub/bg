#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
yitong_short_confirm.py —— 一统天下 · 短线档（30 分钟指导 → 1 分钟操作）· 2026-12-30 补
=====================================================================================
张穗鸿《一统天下》周期配对表第三档：
    指导周期 30 分钟（波段买点>10 白柱 或 启动红柱）→ 操作周期 1 分钟（信号→底分型→破首高→回抽5均线）
    额度：先「三三三一」单只 ≤ 总资金 30%（100 万 → 30 万）× 级别仓位「30 分钟指导 1 分钟 = 2 成」
          → **6 万，拆 2 批，每批 3 万**
    对照：周线→30 分钟 5 成/3 批 15 万（yitong_position_track）；日线→5 分钟 3 成/3 批 9 万（yitong_midline_confirm）

指导池：一统天下中线扫描_latest.json 的 midline（近期有极品底的大箱体震荡池，剔 ST/退市），
        对每只取新浪 30 分钟（scale=30, datalen=300 ≈ 37 交易日）找「近 16 根内 30 分钟买入信号，
        且其后未出 30 分钟高出」→ 授权成立 → 用 1 分钟（scale=1, datalen=1023 ≈ 4 交易日）跑 confirm_tf
        （复用 yitong_midline_confirm.confirm_tf，tag="1分钟"）。
        1 分钟窗口只有 ≈4 交易日，故「时效」由 30 分钟侧窗口（近 16 根 ≈ 2 交易日）保证。

产物：outputs/一统天下_短线确认_{date}.md + outputs/一统天下_短线确认_latest.json
      + data/yitong_short_triggers.csv（触发台账，复用中线台账口径与回填）
"""
import os, sys, json, argparse, threading
from datetime import datetime, timezone, timedelta
import concurrent.futures as cf

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import yitong_midline_scan as ym
from yitong_midline_confirm import confirm_tf, update_ledger, load_ledger, ledger_section, _f

BJ = timezone(timedelta(hours=8))
CAP_SINGLE = 0.30          # 三三三一：单只 ≤ 总资金 30%
LEVEL_POS = 0.20           # 30 分钟指导 1 分钟 = 2 成
BATCH_AMT = 30000.0
BATCHES = 2
SIG_WIN_30 = 16            # 30 分钟信号时效：近 16 根（≈2 交易日）
DEFAULT_LEDGER = "data/yitong_short_triggers.csv"


def guide30(code):
    """30 分钟指导层：近 SIG_WIN_30 根内有买入信号（波段买点/启动）且其后无「高出」→ 授权"""
    loc = threading.local()
    rows = ym.fetch_sina(code, 30, 300, loc) or []
    if len(rows) < 60:
        return {"ok": False, "why": "30分钟数据不足"}
    df = pd.DataFrame([(x["day"], float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"]))
                       for x in rows], columns=["day", "open", "high", "low", "close"])
    n = len(df)
    r = ym.compute(df.set_index(pd.to_datetime(df["day"])))
    bd = r["boduandi"].values; qd = r["qidong_sig"].values; gc = r["gaochu"].values
    sigs = [(i, "波段买点" if bd[i] > 10 else "启动") for i in range(max(0, n - SIG_WIN_30), n)
            if bd[i] > 10 or qd[i]]
    if not sigs:
        return {"ok": False, "why": "30分钟无买入信号"}
    i, typ = sigs[-1]
    if any(gc[k] for k in range(i + 1, n)):
        return {"ok": False, "why": "30分钟信号后已出高出"}
    ma5 = pd.Series(df.close.values).rolling(5).mean().values
    return {"ok": True, "sig_type": typ, "sig_day": df.day[i], "bars_ago": int(n - 1 - i),
            "close30": float(df.close.values[-1]), "ma5_30": round(float(ma5[-1]), 2)}


def render(date_str, rows, ledger, total_capital=1000000.0):
    L = [f"# 一统天下 · 短线档（30 分钟指导 → 1 分钟操作）{date_str}", ""]
    L.append(f"> 周期配对表第三档：**指导 30 分钟（波段买点>10 / 启动红柱）→ 操作 1 分钟（信号→底分型→破首高→回抽5均线）**；"
             f"额度：单只 ≤ 总资金 {CAP_SINGLE:.0%}（{total_capital*CAP_SINGLE/10000:.0f} 万）× 级别 {LEVEL_POS:.0%}"
             f" = **{total_capital*CAP_SINGLE*LEVEL_POS/10000:.0f} 万，拆 {BATCHES} 批，每批 {BATCH_AMT/10000:.0f} 万**。")
    L.append("> 铁律：30 分钟只是「授权」，**1 分钟不出信号不动手**；1 分钟窗口≈4 交易日，时效由 30 分钟侧近 16 根（≈2 交易日）信号保证。")
    L.append("> 指导池 = 一统天下中线扫描 midline（近期有极品底的大箱体震荡池，已剔 ST/退市）。")
    L.append("")
    if not rows:
        L.append("**今日 30 分钟无「授权」信号（近 16 根内买入信号且未出高出）→ 无需 1 分钟确认。**")
        return "\n".join(L + [ledger_section(ledger, "短线 1 分钟已触发", "30分钟信号")])
    L.append("| 代码 | 名称 | 现价 | 30分钟信号 | 信号时间 | 距今(30m根) | 1分钟状态 | 触发时间 | 触发价 | 止损(1分低/MA5) |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        g = r.get("g30", {}); c = r.get("c1", {})
        L.append("| {code} | {name} | {close} | {st} | {sd} | {ago} | **{s1}** | {day} | {px} | {stop} |".format(
            code=r["code"], name=r.get("name", ""), close=r.get("close", ""),
            st=g.get("sig_type", ""), sd=g.get("sig_day", ""), ago=g.get("bars_ago", ""),
            s1=c.get("status", ""), day=c.get("day", "—"),
            px=(f"{c['close']:.2f}" if c.get("close") else "—"),
            stop=(f"{c.get('stop')} / {c.get('ma5_now')}" if c.get("stop") else f"— / {c.get('ma5_now', '—')}")))
    L.append("")
    tot = 0.0
    L.append("## 逐只依据")
    for r in rows:
        g = r.get("g30", {}); c = r.get("c1", {})
        L.append(f"- **{r.get('name','')}({r['code']})** 30 分钟：{g.get('sig_type','')} {g.get('sig_day','')}（距今 {g.get('bars_ago','')} 根，30分MA5 {g.get('ma5_30','')}）")
        L.append(f"  - 1 分钟：{c.get('status','')}"
                 + (f"｜信号 {c.get('sig_type','')} {c.get('sig_day','')}" if c.get('sig_day') else "")
                 + (f"｜底分型 {c.get('fr_day','')}（分型低 {c.get('fr_low')}，首高 {c.get('ref_high')}）" if c.get('fr_day') else ""))
        if c.get("status") == "1分钟已触发":
            L.append(f"  - → **扣扳机：{c.get('day')} 收 {c.get('close')}**｜买 1 批 {BATCH_AMT/10000:.0f} 万（最多 {BATCHES} 批 = {BATCH_AMT*BATCHES/10000:.0f} 万）｜"
                     f"1 分钟破 MA5({c.get('ma5_now')}) 或 1 分钟顶分型 → 减 1 批（2 批减完）")
            tot += BATCH_AMT
        elif c.get("status") == "已突破待回抽":
            L.append(f"  - → 已突破（{c.get('brk_day')}），**等回抽 1 分钟 5 均线站上再买**")
    if tot:
        L.append("")
        L.append(f"**今日已触发额度合计：{tot/10000:.0f} 万**（每只最多 {BATCH_AMT*BATCHES/10000:.0f} 万）")
    L.append(ledger_section(ledger, "短线 1 分钟已触发", "30分钟信号"))
    L.append("")
    L.append("---")
    L.append("⚠️ 本表为机械规则提示（公开数据自动生成），不构成投资建议。")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--date", default="")
    ap.add_argument("--ledger", default=DEFAULT_LEDGER)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    sp = os.path.join(a.outdir, "一统天下中线扫描_latest.json")
    if not os.path.exists(sp):
        print("[SKIP] 未找到", sp)
        return 0
    scan = json.load(open(sp, encoding="utf-8"))
    date = a.date or scan.get("date") or datetime.now(BJ).strftime("%Y-%m-%d")
    mid = scan.get("midline") or []
    pool = []
    seen = set()
    for x in mid:
        c = x.get("code", ""); nm = x.get("name", "") or ""
        if not c or c in seen:
            continue
        if "ST" in nm.upper() or "退" in nm:
            continue
        seen.add(c); pool.append(x)
    if a.limit:
        pool = pool[:a.limit]
    print(f"[短线档] {date} 指导池 {len(pool)} 只（midline 去重剔ST）")

    def _g(x):
        try:
            return x, guide30(x["code"])
        except Exception as e:
            return x, {"ok": False, "why": f"err {e}"}

    hits = []
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for x, g in ex.map(_g, pool):
            if g.get("ok"):
                hits.append((x, g))
    print(f"[短线档] 30 分钟授权成立 {len(hits)} 只")
    rows = []
    for x, g in hits:
        c1 = confirm_tf(x["code"], 1, 1023, since_day="", tag="1分钟", sig_win=120, fr_win=61, min_rows=60)
        rows.append({"code": x["code"], "name": x.get("name", ""), "close": x.get("close", ""),
                     "box_top": x.get("box_top", ""), "room": x.get("room", ""), "g30": g, "c1": c1})
        print("  ", x["code"], x.get("name", ""), "|", g.get("sig_type"), g.get("sig_day"), "|",
              c1.get("status"), "|", c1.get("day", ""), c1.get("close", ""))
    trig = []
    for r in rows:
        c1 = r.get("c1") or {}
        if c1.get("status") == "1分钟已触发":
            trig.append({"code": r["code"], "name": r.get("name", ""), "sig_day": (r.get("g30") or {}).get("sig_day", ""),
                         "trig_time": c1.get("day", ""), "trig_price": c1.get("close", ""),
                         "stop": c1.get("stop", ""), "ma5": c1.get("ma5_now", ""),
                         "box_top": r.get("box_top", ""), "room": r.get("room", "")})
    led, added = update_ledger(trig, date, a.ledger)
    print(f"[台账] {a.ledger} 新增 {added} 条，累计 {len(led)} 条")
    md = render(date, rows, led)
    mp = os.path.join(a.outdir, f"一统天下_短线确认_{date}.md")
    open(mp, "w", encoding="utf-8").write(md)
    json.dump({"date": date, "cap": {"single_max": 300000, "level_pos": LEVEL_POS, "per_batch": BATCH_AMT,
                                      "batches": BATCHES}, "pool_n": len(pool), "guide_n": len(hits),
               "rows": rows, "ledger_n": len(led), "ledger_added": added},
              open(os.path.join(a.outdir, "一统天下_短线确认_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("→", mp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
