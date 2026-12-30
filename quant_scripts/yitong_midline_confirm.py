#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
yitong_midline_confirm.py —— 一统天下 · 中线（极品底）5 分钟确认 + 额度表 + 触发台账（2026-12-30）
=====================================================================================
背景（张穗鸿《一统天下》第 33 / 34 / 35 节）：
  中线机器 = 指导周期 **日线**（极品底 → 3K底分型 → 站上 5 日线）＋ 操作周期 **5 分钟**
            （5 分钟 买入信号 → 底分型 → 破分型首根高 → 回抽 5 均线站上 = 扣扳机）
  额度（第 35 节纠错口径）：先「三三三一」单只 ≤ 总资金 30% → 100 万 = 30 万；
            再乘级别仓位「日线指导 5 分钟 = 3 成」 → **9 万，拆 3 批，每批 3 万**
  铁律：指导周期是「授权」不是「下单权」——5 分钟不出信号，日线再亮也不动手

本脚本做三件事：
  1) 确认层：读 一统天下中线扫描_latest.json 的**新信号**（stage=信号, ago≤5,
     箱顶空间≥10%, 已站上 MA5），逐只用 5 分钟数据跑 confirm_tf（5分钟已触发 / 已突破待回抽 / 底分型未突破 / 无买入信号）
  2) 台账：把「5分钟已触发」写入 data/yitong_midline_triggers.csv（按 code+sig_day 去重，只增不改），
     每次运行回填 T+5 / T+10 / T+20 收益 + 20 日最大浮盈 / 最大浮亏（基准=触发价）
  3) 报告：outputs/一统天下_中线5分钟确认_{date}.md（含「历史触发台账」节与胜率小结）
           outputs/一统天下_中线5分钟确认_latest.json

confirm_tf() 是通用确认层，短线档 yitong_short_confirm.py 复用它（scale=1，tag="1分钟"）。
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
DEFAULT_LEDGER = "data/yitong_midline_triggers.csv"

LEDGER_COLS = ["trig_date", "code", "name", "sig_day", "trig_time", "trig_price", "stop", "ma5",
               "box_top", "room", "ret5", "ret10", "ret20", "mfe20", "mae20", "upd"]


def confirm_tf(code, scale, datalen=1023, since_day="", tag="5分钟",
               sig_win=120, fr_win=61, sig_before_fr=40, min_rows=60):
    """通用确认层（与 confirm30 同序）：返回 status / 触发时间 / 触发价 / 止损参考"""
    loc = threading.local()
    rows = ym.fetch_sina(code, scale, datalen, loc) or []
    if len(rows) < min_rows:
        return {"status": f"{tag}数据不足"}
    df = pd.DataFrame([(x["day"], float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"]))
                       for x in rows], columns=["day", "open", "high", "low", "close"])
    if since_day:
        df = df[df["day"] >= since_day].reset_index(drop=True)
        if len(df) < 20:
            return {"status": f"{tag}数据不足(信号日之后)"}
    n = len(df)
    H = df.high.values; L = df.low.values; C = df.close.values
    r = ym.compute(df.set_index(pd.to_datetime(df["day"])))
    bd = r["boduandi"].values; qd = r["qidong_sig"].values
    sigs = [(i, "波段买点" if bd[i] > 10 else "启动") for i in range(max(0, n - sig_win), n)
            if bd[i] > 10 or qd[i]]
    if not sigs:
        return {"status": f"{tag}无买入信号"}
    ma5 = pd.Series(C).rolling(5).mean().values
    fr = [k for k in range(max(1, n - fr_win), n - 1)
          if L[k] < L[k - 1] and L[k] < L[k + 1] and H[k] < H[k - 1] and H[k] < H[k + 1]]
    if not fr:
        return {"status": f"{tag}有信号·无底分型", "sig_type": sigs[-1][1], "sig_day": df.day[sigs[-1][0]]}
    k = None; sg = None
    for kk in reversed(fr):
        cand = [x for x in sigs if kk - sig_before_fr <= x[0] <= kk + 1]
        if cand:
            k = kk; sg = cand[-1]; break
    if k is None:
        return {"status": f"{tag}有信号·底分型在先(不计)", "sig_type": sigs[-1][1], "sig_day": df.day[sigs[-1][0]]}
    ref = H[k - 1]
    br = None
    for i in range(k + 1, n):
        if C[i] > ref:
            br = i; break
    base = {"sig_type": sg[1], "sig_day": df.day[sg[0]], "fr_day": df.day[k],
            "ref_high": round(float(ref), 2), "fr_low": round(float(L[k]), 2),
            "ma5_now": round(float(ma5[-1]), 2)}
    if br is None:
        return dict(status=f"{tag}底分型未突破", **base)
    for i in range(br, n):
        if L[i] <= ma5[i] * 1.005 and C[i] > ma5[i]:
            return dict(status=f"{tag}已触发", day=df.day[i], close=float(C[i]),
                        stop=round(float(L[i]), 2), **base)
    return dict(status="已突破待回抽", brk_day=df.day[br], **base)


def confirm5(code, since_day=""):
    return confirm_tf(code, 5, 1023, since_day=since_day, tag="5分钟")


# ------------------------------------------------------------------ 触发台账

def _f(x, d=0.0):
    try:
        return float(x)
    except Exception:
        return d


def load_ledger(path):
    if path and os.path.exists(path):
        try:
            return pd.read_csv(path, dtype=str).fillna("").to_dict("records")
        except Exception:
            return []
    return []


def update_ledger(triggers, date, path):
    """triggers: [{code,name,sig_day,trig_time,trig_price,stop,ma5,box_top,room}]
       只增不改（code+trig_time 去重）；随后对全表回填 T+5/T+10/T+20 与 20 日最大浮盈/浮亏。"""
    led = load_ledger(path)
    seen = {(r.get("code", ""), r.get("trig_time", "")) for r in led}
    added = 0
    for t in triggers or []:
        k = (t.get("code", ""), t.get("trig_time", ""))
        if k in seen:
            continue
        led.append({"trig_date": (t.get("trig_time") or date)[:10], "code": t.get("code", ""),
                    "name": t.get("name", ""), "sig_day": t.get("sig_day", ""),
                    "trig_time": t.get("trig_time", ""), "trig_price": t.get("trig_price", ""),
                    "stop": t.get("stop", ""), "ma5": t.get("ma5", ""), "box_top": t.get("box_top", ""),
                    "room": t.get("room", ""), "ret5": "", "ret10": "", "ret20": "",
                    "mfe20": "", "mae20": "", "upd": date})
        seen.add(k); added += 1
    cache = {}
    for rec in led:
        code = rec.get("code", "")
        if code not in cache:
            loc = threading.local()
            cache[code] = ym.fetch_sina(code, 240, 120, loc) or []
        bars = cache[code]
        if not bars:
            continue
        days = [b["day"][:10] for b in bars]
        td = rec.get("trig_date", "")
        i = next((k for k, d in enumerate(days) if d >= td), None)
        e = _f(rec.get("trig_price"))
        if i is None or e <= 0:
            continue
        C = [float(b["close"]) for b in bars]; H = [float(b["high"]) for b in bars]; L = [float(b["low"]) for b in bars]
        for h in (5, 10, 20):
            j = i + h
            rec[f"ret{h}"] = f"{(C[j] / e - 1) * 100:.2f}" if j < len(C) else ""
        j2 = min(len(C), i + 21)
        if j2 > i + 1:
            rec["mfe20"] = f"{(max(H[i + 1:j2]) / e - 1) * 100:.2f}"
            rec["mae20"] = f"{(min(L[i + 1:j2]) / e - 1) * 100:.2f}"
        rec["upd"] = date
    if path:
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        pd.DataFrame(led, columns=LEDGER_COLS).to_csv(path, index=False)
    return led, added


def _stat(led, key):
    v = [_f(r.get(key)) for r in led if str(r.get(key, "")).strip() not in ("", "nan")]
    if not v:
        return None
    w = sum(1 for x in v if x > 0)
    return {"n": len(v), "win": round(100.0 * w / len(v), 1), "mean": round(sum(v) / len(v), 2),
            "med": round(sorted(v)[len(v) // 2], 2)}


def ledger_section(led, title="中线 5 分钟已触发", sig_label="日线买点"):
    L = ["", "## 历史触发台账（%s · 累计 %d 条）" % (title, len(led)), ""]
    if not led:
        L.append("**暂无历史触发记录**（台账自 2026-12-30 起累积，后续每次运行自动回填 T+5/T+10/T+20）")
        return "\n".join(L)
    st = []
    for h in (5, 10, 20):
        s = _stat(led, f"ret{h}")
        if s:
            st.append(f"T+{h} **{s['win']}%** / 均 {s['mean']:+.2f}% / 中位 {s['med']:+.2f}%（n={s['n']}）")
    if st:
        L.append("- 胜率小结（基准=触发价）：" + " ｜ ".join(st))
    s2 = _stat(led, "mfe20"); s3 = _stat(led, "mae20")
    if s2 and s3:
        L.append(f"- 20 日最大浮盈均值 {s2['mean']:+.2f}%（中位 {s2['med']:+.2f}%）｜最大浮亏均值 {s3['mean']:+.2f}%（中位 {s3['med']:+.2f}%）")
    L.append("")
    L.append("| 触发日 | 代码 | 名称 | %s | 触发价 | 止损 | 箱顶 | T+5 | T+10 | T+20 | 20日最大浮盈 | 20日最大浮亏 |" % sig_label)
    L.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in led:
        def pc(k):
            s = str(r.get(k, "")).strip()
            return (f"{_f(s):+.2f}%" if s not in ("", "nan") else "—")
        L.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            r.get("trig_date", ""), r.get("code", ""), r.get("name", ""), r.get("sig_day", ""),
            r.get("trig_price", ""), r.get("stop", ""), r.get("box_top", ""),
            pc("ret5"), pc("ret10"), pc("ret20"), pc("mfe20"), pc("mae20")))
    L.append("")
    L.append("> 口径：触发价 = 5 分钟扣扳机那根的收盘价；T+N = 触发日之后第 N 个交易日收盘 / 触发价 − 1（新浪日线）；"
             "持仓中途若「5 分钟破 MA5 / 5 分钟顶分型 → 减 1 批」「日线顶分型 / 高出 → 逐批减」不在回填口径内（回填是「扣扳机后不动」的基准）。")
    return "\n".join(L)


# ------------------------------------------------------------------ 报告

def render(date_str, rows, total_capital=1000000.0, ledger=None):
    L = [f"# 一统天下 · 中线（极品底）5 分钟确认 {date_str}", ""]
    L.append(f"> 中线机器 = **日线指导（极品底→3K底分型→站上5日线）+ 5 分钟操作（信号→底分型→破首高→回抽5均线）**；"
             f"额度：单只 ≤ 总资金 {CAP_SINGLE:.0%}（{total_capital*CAP_SINGLE/10000:.0f}万）× 级别 {LEVEL_POS:.0%}"
             f" = **{total_capital*CAP_SINGLE*LEVEL_POS/10000:.0f} 万，拆 {BATCHES} 批，每批 {BATCH_AMT/10000:.0f} 万**。")
    L.append("> 铁律：日线只是「授权」，**5 分钟不出信号不动手**；卖点=日线顶分型/高出 → 5 分钟逐批减（不清仓）。")
    L.append("")
    if not rows:
        L.append("**今日无「日线新信号」（stage=信号 · 5日内 · 箱顶空间≥10% · 已站上MA5）→ 无需 5 分钟确认。**")
        led = ledger if ledger is not None else load_ledger(DEFAULT_LEDGER)
        return "\n".join(L + [ledger_section(led)])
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
    led = ledger if ledger is not None else load_ledger(DEFAULT_LEDGER)
    L.append(ledger_section(led))
    L.append("")
    L.append("---")
    L.append("⚠️ 本表为机械规则提示（公开数据自动生成），不构成投资建议。")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--date", default="")
    ap.add_argument("--ledger", default=DEFAULT_LEDGER)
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
    trig = []
    for r in rows:
        c5 = r.get("c5") or {}
        if c5.get("status") == "5分钟已触发":
            trig.append({"code": r["code"], "name": r.get("name", ""), "sig_day": r.get("sig", ""),
                         "trig_time": c5.get("day", ""), "trig_price": c5.get("close", ""),
                         "stop": c5.get("stop", ""), "ma5": c5.get("ma5_now", ""),
                         "box_top": r.get("box_top", ""), "room": r.get("room", "")})
    led, added = update_ledger(trig, date, a.ledger)
    print(f"[台账] {a.ledger} 新增 {added} 条，累计 {len(led)} 条")
    md = render(date, rows, ledger=led)
    mp = os.path.join(a.outdir, f"一统天下_中线5分钟确认_{date}.md")
    open(mp, "w", encoding="utf-8").write(md)
    json.dump({"date": date, "cap": {"single_max": 300000, "level_pos": 0.30, "per_batch": BATCH_AMT,
                                      "batches": BATCHES}, "rows": rows,
               "ledger_n": len(led), "ledger_added": added},
              open(os.path.join(a.outdir, "一统天下_中线5分钟确认_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("→", mp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
