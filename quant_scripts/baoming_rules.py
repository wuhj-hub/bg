#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
baoming_rules.py —— 保命四法 · 持仓纪律体检（羊哥公开课第 5 节「保命四法」落地，2026-12-30）
==============================================================================
来源：羊哥公开课第 5 节《保命四法》（2026-12-29 19:00，逐字稿见知识库「股市杂集/羊哥」）
      吸收要点 + 快测见 知识库「报告/指标存档」《羊哥公开课第5节_保命四法_吸收要点_2026-12-29.md》

落地口径（只落「有数据支持」的两条 + 两条观察）：
  R1 绝对止损   —— ①当日跌停 → 无条件清（快测：跌停后 5 日 日等权超额 −4.21%，t=−11.5）
                   ②若知成本，距成本 ≤ −10% → 清仓
  R2 移动止盈   —— 曾涨≥20% 后 回撤 10% / 曾涨≥50% 回撤 20% / 曾涨≥70% 回撤 30% → 止盈
                   （快测：涨 20% 后回撤 10% 卖出，其后 20 日均值 −1.47%、中位 −3.65%、胜率 38.4%，超额 −1.82% t=−3.7）
                   铁律：曾涨 ≥20% 后回落至成本线 → 无条件走人
  R3 技术观察   —— 破 MA20 / 日线 MACD 死叉（只打标，不下硬信号：死叉快测无区分度 t=0.06/0.92）
  R4 情绪提示   —— 当日冲板未封（炸板）/ 跌停板上曾打开 → 提示减仓（无 L2 数据，「买压卖压」不落地）

数据：
  quant_scripts/holdings.txt            持仓清单（唯一权威，格式 code # 名称）
  data/yitong_position_state.json       一统天下持仓（有 entry_price / entry_date → 精确成本）
  data/baoming_state.json               本模块自维护状态（first_seen / peak_close / cost_ref）——自动累计
  新浪日线（复用 yitong_midline_scan.fetch_sina，scale=240，不复权）

产物：
  outputs/保命四法_持仓体检_{date}.md     当日体检表（上传 报告/全盘量化）
  outputs/保命四法_latest.json           结构化（盘前报告 ④.2 读取）
"""
import os, sys, json, argparse, threading
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

BJ = timezone(timedelta(hours=8))
STATE = "data/baoming_state.json"
YITONG = "data/yitong_position_state.json"
HOLDINGS = ["quant_scripts/holdings.txt", "holdings.txt"]

# 规则阈值（与吸收要点文档一致）
STOP_LOSS = -10.0          # R1 ②距成本 −10%
DD_STEPS = [(70.0, 30.0), (50.0, 20.0), (20.0, 10.0)]   # (曾涨%下限, 允许回撤%)
COST_LINE_GATE = 20.0      # 曾涨 ≥20% 后回到成本线 → 走人


def _load(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def _dump(p, obj):
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def read_holdings():
    """读 holdings.txt → [{'code':'sz000725','name':'京东方A'}]"""
    out = []
    p = next((x for x in HOLDINGS if os.path.exists(x)), None)
    if not p:
        return out
    for ln in open(p, encoding="utf-8", errors="ignore"):
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        code = ln.split()[0].strip()
        name = ln.split("#", 1)[1].strip() if "#" in ln else ""
        if len(code) >= 8:
            out.append({"code": code[-8:], "name": name})
    return out


def fetch_daily(code, n=160):
    """新浪日线（不复权）→ [(date, open, high, low, close, volume)]"""
    try:
        import yitong_midline_scan as ym
        rows = ym.fetch_sina(code, 240, n, threading.local()) or []
        out = []
        for x in rows:
            try:
                out.append((x["day"], float(x["open"]), float(x["high"]), float(x["low"]),
                            float(x["close"]), float(x["volume"])))
            except Exception:
                continue
        return out
    except Exception:
        return []


def _ema(xs, n):
    a = 2.0 / (n + 1)
    out = [xs[0]]
    for x in xs[1:]:
        out.append(a * x + (1 - a) * out[-1])
    return out


def limit_pct(code):
    c = code[-6:]
    return 19.5 if c.startswith(("300", "301", "688")) else 9.7


def diagnose(code, name, bars, st, cost_known=None, cost_src="", since=None):
    """单只体检 → dict"""
    if not bars:
        return dict(code=code, name=name, verdict="⚪ 无数据", reasons=["取数失败"], chg=None)
    closes = [b[4] for b in bars]
    highs = [b[2] for b in bars]
    last = bars[-1]
    date, o, h, l, c = last[0], last[1], last[2], last[3], last[4]
    prev_c = closes[-2] if len(closes) > 1 else c
    chg = (c / prev_c - 1) * 100 if prev_c else 0.0
    lp = limit_pct(code)
    limit_up = round(prev_c * (1 + lp / 100.0), 2)
    limit_dn = round(prev_c * (1 - lp / 100.0), 2)

    # 成本参考：优先 yitong entry_price，其次 state 首见收盘
    cost = cost_known if cost_known else st.get("cost_ref")
    if cost is None:
        cost = c
    if not st.get("cost_ref"):
        st["cost_ref"] = round(cost, 3)
    if not st.get("first_seen"):
        st["first_seen"] = date

    # 持仓期最高收盘（自建仓/首见日起，跨日只前进不倒退）
    prev_peak = float(st.get("peak_close") or 0)
    since = since or st.get("first_seen") or date
    peak_live = max([b[4] for b in bars if b[0] >= since] or [c])
    peak = max(prev_peak, peak_live, c)
    st["peak_close"] = round(peak, 3)
    if peak > prev_peak:
        st["peak_date"] = date
    peak_gain = (peak / cost - 1) * 100 if cost else 0.0
    dd = (c / peak - 1) * 100 if peak else 0.0
    ret = (c / cost - 1) * 100 if cost else 0.0

    reasons, verdict, level = [], "✅ 持有", "ok"
    # ---- R1 绝对止损
    if chg <= -lp:
        reasons.append(f"R1 跌停（{chg:+.1f}%）→ 无条件清仓（实测跌停后5日超额 −4.21%, t=−11.5）")
        verdict, level = "🔴 清仓", "red"
    if chg <= -lp * 1.5:
        reasons.append(f"R1 一字/接近跌停（{chg:+.1f}%）→ 隔夜排单先跑")
    if cost_known and ret <= STOP_LOSS:
        reasons.append(f"R1 距成本 {ret:+.1f}% ≤ {STOP_LOSS:.0f}% → 绝对止损")
        verdict, level = "🔴 清仓", "red"
    # ---- R2 移动止盈
    if level == "ok" and peak_gain >= COST_LINE_GATE and ret <= 0:
        reasons.append(f"R2 曾涨 {peak_gain:.1f}% 后回落至成本线（{ret:+.1f}%）→ 无条件走人（铁律）")
        verdict, level = "🔴 清仓", "red"
    if level == "ok":
        gate = max([g for g, _ in DD_STEPS if peak_gain >= g], default=None)   # 只取已达成档位里最宽松的那一档
        allowed = dict(DD_STEPS).get(gate) if gate is not None else None
        if allowed is not None and dd <= -allowed:
            reasons.append(f"R2 曾涨 {peak_gain:.1f}%（≥{gate:.0f}% 档）后回撤 {dd:.1f}%（≤−{allowed:.0f}%）→ 止盈"
                           f"（实测该类卖出后20日中位 −3.65%、胜率 38.4%）")
            verdict, level = "🟠 止盈", "orange"
    # ---- 成本推算说明
    if cost_src == "first_seen":
        reasons.append(f"（成本=首见收盘 {st['first_seen']} 近似，无 entry_price）")
    # ---- R3 技术观察
    ma20 = sum(closes[-20:]) / min(20, len(closes))
    if c < ma20:
        reasons.append(f"R3 观察·收盘 {c:.2f} < MA20 {ma20:.2f}")
    if len(closes) >= 30:
        e12, e26 = _ema(closes, 12), _ema(closes, 26)
        dif = [a - b for a, b in zip(e12, e26)]
        dea = _ema(dif, 9)
        if dif[-1] < dea[-1] and dif[-2] >= dea[-2]:
            reasons.append("R3 观察·日线 MACD 死叉（快测无区分度：后20日超额 +0.28%, t=0.92 → 仅提示不硬止损）")
    # ---- R4 情绪提示
    if h >= limit_up - 0.011 and c < limit_up - 0.011:
        reasons.append(f"R4 情绪·冲板未封（最高 {h:.2f} vs 涨停 {limit_up:.2f}）→ 炸板，次日冲高减")
    if l <= limit_dn + 0.011 and c > limit_dn + 0.011:
        reasons.append("R4 情绪·跌停板被打开 → 仍按 R1 执行，反弹减")
    if not reasons:
        reasons.append("无纪律触发")
    return dict(code=code, name=name, verdict=verdict, level=level,
                date=date, close=round(c, 2), chg=round(chg, 2),
                cost=round(cost, 3), cost_src=cost_src or "yitong_entry",
                ret=round(ret, 2), peak=round(peak, 2), peak_date=st.get("peak_date", date),
                peak_gain=round(peak_gain, 2), dd=round(dd, 2),
                first_seen=st.get("first_seen", date), reasons=reasons)


def render_md(date, rows, warns):
    L = [f"# 🛡️ 保命四法 · 持仓纪律体检 {date}", ""]
    L.append("> 规则来源：羊哥公开课第 5 节《保命四法》（2026-12-29）。"
             "落地三条：**R1 跌停无条件清 / 距成本 −10% 止损**、**R2 移动止盈（+20%→回撤10%，+50%→20%，+70%→30%，回成本线必走）**、"
             "**R3 观察（破MA20 / MACD死叉，只提示不硬止损）**、**R4 情绪（炸板/跌停打开提示）**。")
    L.append("> 快测依据（3016 只主板×430 交易日，按日聚类）：跌停后5日超额 −4.21%（t=−11.5）；"
             "涨20%后回撤10%卖出次后的20日中位 −3.65%、胜率 38.4%。")
    _dd = sorted({r.get("date") for r in rows if r.get("date")})
    if _dd:
        L.append(f"> 数据日：**{_dd[-1]}**（日线收盘；持仓最高收盘按「建仓/首见日起」累计，只前进不倒退）")
    L.append("")
    if not rows:
        L.append("**当前无持仓（holdings.txt 为空）** → 无体检项。")
        return "\n".join(L)
    L.append("| 代码 | 名称 | 收盘 | 当日 | 成本 | 距成本 | 持仓最高 | 曾涨 | 回撤 | 判定 |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        if r.get("close") is None:
            L.append(f"| {r['code']} | {r.get('name','')} | — | — | — | — | — | — | — | {r['verdict']} |")
            continue
        L.append(f"| {r['code']} | {r.get('name','')} | {r['close']:.2f} | {r['chg']:+.1f}% | {r['cost']:.2f} | "
                 f"{r['ret']:+.1f}% | {r['peak']:.2f} | {r['peak_gain']:+.1f}% | {r['dd']:+.1f}% | **{r['verdict']}** |")
    L.append("")
    L.append("## 逐只依据")
    for r in rows:
        L.append(f"- **{r.get('name','')}({r['code']})** {r['verdict']}")
        for x in r.get("reasons", []):
            L.append(f"  - {x}")
    if warns:
        L.append("")
        L.append("## ⚠️ 提示")
        for w in warns:
            L.append(f"- {w}")
    L.append("")
    L.append("---")
    L.append("⚠️ 本表为纪律提示（基于公开日线数据自动生成），不构成投资建议。")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--state", default=STATE)
    ap.add_argument("--date", default="")
    ap.add_argument("--no-save", action="store_true", help="不写状态文件（试跑）")
    a = ap.parse_args()
    today = a.date or datetime.now(BJ).strftime("%Y-%m-%d")
    os.makedirs(a.outdir, exist_ok=True)

    holds = read_holdings()
    yt = _load(YITONG, {}) or {}
    yt_pos = yt.get("positions", {}) or {}
    st_all = _load(a.state, {}) or {}
    st_hold = st_all.get("stocks", {}) or {}
    warns = []

    rows = []
    for h in holds:
        code = h["code"]
        bars = fetch_daily(code, 160)
        st = st_hold.get(code, {}) or {}
        p = yt_pos.get(code)
        cost, src = None, ""
        if p and p.get("entry_price"):
            cost, src = float(p["entry_price"]), "yitong_entry"
        elif st.get("cost_ref"):
            cost, src = float(st["cost_ref"]), st.get("cost_src", "first_seen")
        else:
            src = "first_seen"
        since = (p or {}).get("entry_date") if (p or {}).get("entry_date") else None
        r = diagnose(code, h["name"] or (p or {}).get("name", ""), bars, st, cost, src, since=since)
        st["cost_src"] = src
        st_hold[code] = st
        rows.append(r)

    # 清理已不在持仓的代码
    alive = {h["code"] for h in holds}
    for k in list(st_hold):
        if k not in alive:
            st_hold.pop(k, None)

    if yt_pos and not [c for c in yt_pos if c in alive]:
        warns.append("一统天下仓位状态里没有 holdings.txt 的标的（仓位状态可能滞后于 holdings）")
    if not holds:
        warns.append("holdings.txt 为空 → 体检表只有标题")

    st_all = {"updated": today, "stocks": st_hold}
    if not a.no_save:
        _dump(a.state, st_all)

    md = render_md(today, rows, warns)
    md_path = os.path.join(a.outdir, f"保命四法_持仓体检_{today}.md")
    open(md_path, "w", encoding="utf-8").write(md)
    payload = {"date": today, "rows": rows, "warns": warns,
               "rule": "保命四法 v1（2026-12-30）"}
    _dump(os.path.join(a.outdir, "保命四法_latest.json"), payload)
    print(f"[保命四法] {today} 持仓 {len(rows)} 只 → {md_path}")
    for r in rows:
        print(f"  {r.get('name','')}({r['code']}) {r['verdict']} 收盘{r.get('close')} 距成本{r.get('ret')}% 回撤{r.get('dd')}%")


if __name__ == "__main__":
    main()
