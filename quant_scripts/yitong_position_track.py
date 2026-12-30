#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
yitong_position_track.py —— 一统天下 · 分层仓位模型 v1.1 状态机（落库）
=====================================================================
模型（2026-12-21 定稿，见 知识库「报告/指标存档」《一统天下_分层仓位模型_v1》+ 笔记 7540611938797298）：
  可做 = W ∧ M ∧ X ∧ (B ≥ 80) ∧ ¬D      W=周线波段买点(13周内,未出高出)  M=30分买入信号  X=30分触发
  批数 = 3 if F else 1                   F=周线底分型(缠论3K)   —— 周线底分型=仓位调节器
  每批 5 万（100万本金：单只≤30万 × 级别 5 成 ÷ 3 批）
  退出：30分 收盘破 MA5 / 顶分型 / 高出 → 卖 1 批；到目标 T(箱顶) → 卖 1 批
        周线「高出」→ 卖 1 批（2026-12-21 决策：不再一次全清，先减 1 批看 30 分）
        周线收盘破周线 MA5 / 信号过期(>13周) → 全清作废
  S0 空手 → S1 待触发 → S2 试仓1批 / S3 满仓3批 → S4 减仓中 → S6 作废

数据（只读已有产物，不重复全市场扫描）：
  outputs/一统天下中线扫描_latest.json    → W/F/30分钟状态、30分MA5
  outputs/全市场一统扫描_周线_latest.json  → bscore（美女度）/ batches / board（缺失则 glob 最新一期）
  持仓股：按需直连新浪补周线（判 高出/破周线MA5）与 30 分钟（判 顶分型/高出）

产物：
  data/yitong_position_state.json     状态库（跨日持久）
  outputs/一统天下_仓位状态_{date}.md   当日动作 + 持仓表（上传 报告/全盘量化）
  outputs/一统天下_触发记录.csv         动作流水（口径 B 样本：30分钟触发买入 → 事后 5/10/20/60 日胜率）
"""
import os, sys, json, csv, glob, argparse, threading
from datetime import datetime, timezone, timedelta

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import yitong_midline_scan as ym   # 复用 fetch_sina / to_df / to_week / compute / box_top

BJ = timezone(timedelta(hours=8))
BATCH_AMT = 50000.0
MIN_BSCORE = 80.0     # 主池门槛（3 批池：batches==3 且 bscore>=80）
OBS_BSCORE = 75.0     # 75~80 只观察不买
MAX_WEEKS = 13


def c6(sym):
    return sym[-6:]


def to_sym(c):
    c = str(c)[-6:]
    return ("sh" if c[0] in "69" else "sz") + c


def scan_fp(scan):
    """扫描数据指纹（longline + m30 关键字段）→ 数据变了允许同日重跑，数据没变则幂等跳过"""
    import hashlib
    L = [(x.get("code"), x.get("fractal"), x.get("weeks_ago"), x.get("close")) for x in scan.get("longline", [])]
    m = {k: (v.get("status"), v.get("day"), v.get("ma5_now")) for k, v in (scan.get("m30") or {}).items()}
    s = json.dumps([L, m], sort_keys=True, ensure_ascii=False)
    return hashlib.md5(s.encode()).hexdigest()[:12]


def jload(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return default


def jdump(p, obj):
    d = os.path.dirname(p)
    if d:
        os.makedirs(d, exist_ok=True)
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def pick_week(outdir):
    p = os.path.join(outdir, "全市场一统扫描_周线_latest.json")
    if os.path.exists(p):
        return p
    cands = sorted(glob.glob(os.path.join(outdir, "全市场一统扫描_周线_[0-9]*-[0-9]*-[0-9]*.json")))
    return cands[-1] if cands else None


# ---------------------------------------------------------------- 外部补数（仅持仓股）

def fetch_weekly_state(code, signal_date):
    """持仓股周线兜底：返回 {weeks_ago, gaochu, gaochu_date, close, ma5, below_ma5}；失败 None"""
    try:
        rows = ym.fetch_sina(code, 240, 500, threading.local())
        if not rows:
            return None
        df = ym.to_df([(x["day"], float(x["open"]), float(x["high"]), float(x["low"]),
                        float(x["close"]), float(x["volume"])) for x in rows])
        w = ym.to_week(df)
        if len(w) < 20:
            return None
        r = ym.compute(w)
        dates = [str(d.date()) for d in w.index]
        i0 = None
        for i, d in enumerate(dates):
            if d == signal_date:
                i0 = i
        if i0 is None:
            cand = [i for i, d in enumerate(dates) if d <= (signal_date or "")]
            i0 = cand[-1] if cand else None
        if i0 is None:
            return None
        gc_idx = []
        if i0 + 1 < len(w):
            seg = r["gaochu"].iloc[i0 + 1:]
            gc_idx = [i0 + 1 + k for k, v in enumerate(list(seg)) if v and v > 0]
        ma5 = float(w["close"].rolling(5).mean().iloc[-1]) if len(w) >= 5 else None
        close = float(w["close"].iloc[-1])
        return {"weeks_ago": len(w) - 1 - i0, "gaochu": bool(gc_idx),
                "gaochu_date": dates[gc_idx[0]] if gc_idx else None,
                "close": close, "ma5": ma5, "below_ma5": bool(ma5 is not None and close < ma5)}
    except Exception:
        return None


def eval_30m_sell(code, since=None):
    """持仓股 30 分钟卖信号：破 MA5 / 顶分型 / 高出；失败返回 {}
    since：上次评估到的 30 分钟 bar 时间（"YYYY-MM-DD HH:MM:SS"）。
      给了 since → 只看 since 之后的 bar 里出现的顶分型/高出（避免「盘中形成的顶分型到盘后才评估」漏掉；
      2026-12-21 华电辽能 10:00 那根冲高 10.18、10:30 已确认顶分型，只看最后3根会漏）。
      不给 since → 只看最后 3 根（兼容旧行为）。
    返回还带 last_bar（最新 30 分钟 bar 时间）供调用方推进 since。"""
    try:
        rows = ym.fetch_sina(code, 30, 300, threading.local())
        if not rows or len(rows) < 70:
            return {}
        df = pd.DataFrame([(x["day"], float(x["open"]), float(x["high"]), float(x["low"]), float(x["close"]))
                           for x in rows],
                          columns=["day", "open", "high", "low", "close"])
        r = ym.compute(df.set_index(pd.to_datetime(df["day"])))
        C = df["close"].values
        H = df["high"].values
        Lo = df["low"].values
        days = list(df["day"])
        ma5 = pd.Series(C).rolling(5).mean().values
        ok = ma5[-1] == ma5[-1]
        # 顶分型：中间K 高、低点均为三根最高 → 确认日 = 右K 的 day
        tops = [days[i + 1] for i in range(1, len(days) - 1)
                if H[i] > H[i - 1] and H[i] > H[i + 1] and Lo[i] > Lo[i - 1] and Lo[i] > Lo[i + 1]]
        gc = [days[i] for i, v in enumerate(list(r["gaochu"])) if v and v > 0]
        if since:
            tops = [d for d in tops if d > since]
            gc = [d for d in gc if d > since]
        else:
            tops = [d for d in tops if d in days[-3:]]
            gc = [d for d in gc if d in days[-3:]]
        return {"close": float(C[-1]), "ma5": round(float(ma5[-1]), 3) if ok else None,
                "break_ma5": bool(ok and C[-1] < ma5[-1]), "top": bool(tops),
                "top_days": tops[-3:], "gaochu": bool(gc), "gaochu_days": gc[-3:],
                "last_bar": days[-1]}
    except Exception:
        return {}


# ---------------------------------------------------------------- 主流程

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--state", default="data/yitong_position_state.json")
    ap.add_argument("--no-30m", action="store_true", help="不补 30 分钟卖信号（只用 30分MA5 判断）")
    ap.add_argument("--dry", action="store_true", help="只打印，不写状态/报告")
    ap.add_argument("--force", action="store_true", help="同一数据日重复运行时强制再跑一遍")
    a = ap.parse_args()

    scan = jload(os.path.join(a.outdir, "一统天下中线扫描_latest.json"))
    if not scan:
        print("[SKIP] 未找到 一统天下中线扫描_latest.json")
        return 0
    date = scan.get("date") or datetime.now(BJ).strftime("%Y-%m-%d")
    fp = scan_fp(scan)
    _prev = jload(a.state) or {}
    if (not a.force) and _prev.get("updated") == date and _prev.get("scan_fp") == fp \
            and _prev.get("positions") is not None:
        print("[SKIP] 状态库已处理过数据日 %s（数据未变化；--force 可强制重跑）" % date)
        return 0
    Lmap = {x["code"]: x for x in scan.get("longline", []) if x.get("code")}
    m30 = scan.get("m30", {}) or {}
    wp = pick_week(a.outdir)
    wk = {}
    if wp:
        for x in jload(wp) or []:
            c = str(x.get("code", ""))
            if c:
                wk[to_sym(c)] = x
    st = jload(a.state) or {}
    st.setdefault("version", 1)
    st.setdefault("params", {"batch": BATCH_AMT, "min_bscore": MIN_BSCORE, "obs_bscore": OBS_BSCORE})
    pos = st.setdefault("positions", {})
    closed = st.setdefault("closed", [])
    recent = st.setdefault("recent_exit", {})
    actions = []

    def log(code, name, act, n, price, held, state_, note):
        actions.append({"date": date, "code": code, "name": name, "act": act, "n": n,
                        "price": price, "held": held, "state": state_, "note": note})

    # ── 1) 已有持仓：退出 / 补仓 ─────────────────────────────────────
    for code in list(pos.keys()):
        p = pos[code]
        name = p.get("name", "")
        held = int(p.get("held", 0))
        if held <= 0:
            pos.pop(code, None)
            continue
        inL = code in Lmap
        if inL:
            px = float(Lmap[code].get("close") or 0)
            fx = bool(Lmap[code].get("fractal"))
            m = m30.get(code, {})
            x = (m.get("status") == "30分钟已触发")
            ma5_30 = m.get("ma5_now")
        else:
            px = None
            fx = x = False
            ma5_30 = None

        if px:
            p["last_price"] = px
        if ma5_30 is not None:
            p["ma5_30"] = ma5_30

        # (a) 周线失效处理
        if not inL:
            ws = fetch_weekly_state(code, p.get("week_signal") or "")
            if ws is None:
                log(code, name, "HOLD", 0, p.get("last_price"), held, p.get("state"), "周线补数失败，保持不动")
                continue
            if ws["gaochu"] and not p.get("gaochu_handled"):
                held -= 1
                p["gaochu_handled"] = True
                p["gaochu_date"] = ws.get("gaochu_date")
                p["held"] = held
                p["last_price"] = ws["close"]
                p["state"] = "S4" if held > 0 else "S1"
                log(code, name, "SELL", 1, ws["close"], held, p["state"],
                    "周线高出(%s) → 减 1 批（2026-12-21 决策，不再一次全清）" % ws.get("gaochu_date"))
                if held <= 0:
                    recent[code] = {"date": date, "trigger": None}
                    closed.append(dict(code=code, name=name, entry_date=p.get("entry_date"),
                                       entry_price=p.get("entry_price"), exit_date=date, held=0,
                                       reason="周线高出减完", week_signal=p.get("week_signal"),
                                       bscore=p.get("bscore"), last_price=ws["close"]))
                    pos.pop(code, None)
                continue
            if ws["weeks_ago"] > MAX_WEEKS or ws["below_ma5"]:
                reason = "信号过期(>%d周)" % MAX_WEEKS if ws["weeks_ago"] > MAX_WEEKS else "周线收盘破周线MA5"
                log(code, name, "SELL_ALL", held, ws["close"], 0, "S6", reason + " → 全清作废")
                closed.append(dict(code=code, name=name, entry_date=p.get("entry_date"),
                                   entry_price=p.get("entry_price"), exit_date=date, held=held,
                                   reason=reason, week_signal=p.get("week_signal"),
                                   bscore=p.get("bscore"), last_price=ws["close"]))
                pos.pop(code, None)
                continue
            # 周线已失效但仍有持仓（高出已减过 1 批 / 正处减仓中）→ 继续用 30 分钟卖信号走
            px = ws["close"]
            p["last_price"] = px
            p["held"] = held
            p["state"] = p.get("state") or ("S4" if held < 3 else "S3")

        # (b0) 保命四法 R2 · 移动止盈（2026-12-30 融合 · 羊哥公开课第5节）
        #   曾涨≥20% 后回撤 10% / ≥50% 回撤 20% / ≥70% 回撤 30% → 全清
        #   铁律：曾涨≥20% 后回落至成本线 → 全清
        #   快测（3016只×430日）：该卖出后 20 日 中位 −3.65%、胜率 38.4%、超额 −1.82%(t=−3.7)
        try:
            _ep = float(p.get("entry_price") or 0)
            if px and _ep > 0:
                if p.get("peak_close") is None:
                    _bars = ym.fetch_sina(code, 240, 120, threading.local()) or []
                    _ed = p.get("entry_date") or ""
                    _cl = [float(x["close"]) for x in _bars if (not _ed or x["day"] >= _ed)]
                    p["peak_close"] = round(max(_cl + [px]), 3) if _cl else px
                    p["peak_date"] = date
                if px > float(p.get("peak_close") or 0):
                    p["peak_close"] = round(px, 3)
                    p["peak_date"] = date
                _pk = float(p.get("peak_close") or px)
                _pg = (_pk / _ep - 1) * 100
                _dd = (px / _pk - 1) * 100
                _gate = max([g for g in (20, 50, 70) if _pg >= g], default=None)
                _allow = {70: 30, 50: 20, 20: 10}.get(_gate)
                _r2 = None
                if _pg >= 20 and px <= _ep:
                    _r2 = "保命四法R2 铁律：曾涨 %.1f%% 后回落成本线(%.2f) → 全清" % (_pg, _ep)
                elif _allow is not None and _dd <= -_allow:
                    _r2 = ("保命四法R2 移动止盈：曾涨 %.1f%%(≥%d%%档) 后回撤 %.1f%%(≤−%d%%) → 全清"
                           % (_pg, _gate, _dd, _allow))
                if _r2:
                    log(code, name, "SELL_ALL", held, px, 0, "S6", _r2)
                    closed.append(dict(code=code, name=name, entry_date=p.get("entry_date"),
                                       entry_price=p.get("entry_price"), exit_date=date, held=held,
                                       reason=_r2, week_signal=p.get("week_signal"),
                                       bscore=p.get("bscore"), last_price=px))
                    recent[code] = {"date": date, "trigger": None}
                    pos.pop(code, None)
                    continue
        except Exception as _e:
            log(code, name, "HOLD", 0, px, held, p.get("state", "S4"),
                "保命四法R2 计算异常(%s)，保持不动" % _e)

        # (b) 30 分钟卖信号 → 减 1 批（周线仍在 / 周线已高出但未减完）
        s30 = {}
        if not a.no_30m:
            s30 = eval_30m_sell(code, since=p.get("last_30m_bar"))
            if s30.get("last_bar"):
                p["last_30m_bar"] = s30["last_bar"]
        sell_reason = None
        if s30.get("break_ma5") or (ma5_30 is not None and px < float(ma5_30)):
            sell_reason = "30分收盘破MA5(%.2f)" % (s30.get("ma5") or ma5_30)
        elif s30.get("top"):
            sell_reason = "30分顶分型(%s)" % (s30.get("top_days") or [""])[0]
        elif s30.get("gaochu"):
            sell_reason = "30分高出(%s)" % (s30.get("gaochu_days") or [""])[0]
        elif p.get("target") and px >= float(p["target"]):
            sell_reason = "到目标位T=%.2f" % float(p["target"])

        if sell_reason:
            held -= 1
            p["held"] = held
            p["state"] = "S4" if held > 0 else "S1"
            log(code, name, "SELL", 1, px, held, p["state"], sell_reason + " → 减 1 批")
            if held <= 0:
                recent[code] = {"date": date, "trigger": m30.get(code, {}).get("day")}
                closed.append(dict(code=code, name=name, entry_date=p.get("entry_date"),
                                   entry_price=p.get("entry_price"), exit_date=date, held=0,
                                   reason=sell_reason + "(减完)", week_signal=p.get("week_signal"),
                                   bscore=p.get("bscore"), last_price=px))
                pos.pop(code, None)
            continue

        # (c) 无卖信号：S2 试仓 + 周线底分型成立 → 下次触发补 2 批
        if held == 1 and fx and x and not p.get("gaochu_handled"):
            add = 2
            held += add
            p["held"] = held
            p["state"] = "S3"
            p["fractal"] = Lmap[code].get("fractal")
            log(code, name, "BUY", add, px, held, "S3", "周线底分型成立(%s) → 补 2 批" % p["fractal"])
            continue

        log(code, name, "HOLD", 0, px, held, p.get("state", "S3"), "无动作")

    # ── 2) 新开仓：2.1/2.2 表（30分钟已触发）∩ 美女度门槛 ∩ 总额度（100万） ──
    BUDGET = 1000000.0
    used = sum(int(p.get("held", 0)) for p in pos.values()) * BATCH_AMT
    skipped = []
    cands = []
    for code, x in Lmap.items():
        if code in pos:
            continue
        m = m30.get(code, {})
        if m.get("status") != "30分钟已触发":
            continue
        trig = m.get("day")
        rx = recent.get(code)
        if rx and (rx.get("date") == date or (trig and rx.get("trigger") == trig)):
            continue
        w = wk.get(code) or {}
        bs = w.get("bscore")
        nm = x.get("name", "")
        if bs is None:
            skipped.append((code, nm, "无美女度(周线扫描未含)"))
            continue
        if bs < OBS_BSCORE:
            skipped.append((code, nm, "美女度 %.1f < %.0f" % (bs, OBS_BSCORE)))
            continue
        if bs < MIN_BSCORE:
            skipped.append((code, nm, "美女度 %.1f（观察区 %.0f~%.0f，不买）" % (bs, OBS_BSCORE, MIN_BSCORE)))
            continue
        cands.append((code, x, m, w, bs))
    # 排序：美女度高的优先，其次信号新的（weeks_ago 小）
    cands.sort(key=lambda t: (-float(t[4]), int(t[1].get("weeks_ago") or 99)))
    for code, x, m, w, bs in cands:
        nm = x.get("name", "")
        trig = m.get("day")
        fx = bool(x.get("fractal"))
        batches = 3 if fx else 1
        need = batches * BATCH_AMT
        if used + need > BUDGET + 1:
            skipped.append((code, nm, "额度不足（已用 %.0f 万 / 100 万，需 %.0f 万）" % (used / 1e4, need / 1e4)))
            continue
        px = float(x.get("close") or 0)
        # 目标位 T = 箱顶（中枢高点）。须高于现价 ≥2% 才有意义，否则记 None
        target = None
        try:
            rows = ym.fetch_sina(code, 240, 500, threading.local()) or []
            if rows:
                df = ym.to_df([(r["day"], float(r["open"]), float(r["high"]), float(r["low"]),
                                float(r["close"]), float(r["volume"])) for r in rows])
                bt = ym.box_top(df)
                if bt and px and bt > px * 1.02:
                    target = bt
        except Exception:
            target = None
        used += need
        pos[code] = dict(name=nm, state="S3" if batches == 3 else "S2", held=batches, batches0=batches,
                         entry_date=date, entry_price=px, last_price=px,
                         week_signal=x.get("signal"), weeks_ago=x.get("weeks_ago"),
                         fractal=x.get("fractal"), kind=x.get("kind"),
                         bscore=bs, board=w.get("board"), target=target,
                         ma5_30=m.get("ma5_now"), trig_day=trig, sig_type=m.get("sig_type"),
                         gaochu_handled=False, last_30m_bar="%s 15:00:00" % date)
        log(code, nm, "BUY", batches, px, batches, pos[code]["state"],
            "触发(%s %s) + 美女度 %.1f + %s → %d 批" % (m.get("sig_type", ""), trig, bs,
                                                   "周线底分型成立" if fx else "无周线底分型·试仓", batches))

    # ── 3) 落库 ────────────────────────────────────────────────────
    st["updated"] = date
    st["scan_date"] = scan.get("date")
    st["scan_fp"] = fp
    st["week_file"] = os.path.basename(wp) if wp else None
    st["positions"] = pos
    st["closed"] = closed[-400:]
    st["recent_exit"] = recent
    if not a.dry:
        jdump(a.state, st)

    # 触发流水 CSV（追加）
    cp = os.path.join(a.outdir, "一统天下_触发记录.csv")
    if actions and not a.dry:
        os.makedirs(a.outdir, exist_ok=True)
        newf = not os.path.exists(cp)
        with open(cp, "a", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            if newf:
                w.writerow(["date", "code", "name", "act", "n", "price", "held", "state", "bscore", "note"])
            for r in actions:
                p = pos.get(r["code"]) or {}
                w.writerow([r["date"], r["code"], r["name"], r["act"], r["n"], r["price"], r["held"],
                            r["state"], p.get("bscore", ""), r["note"]])

    # ── 4) 报告 ────────────────────────────────────────────────────
    out = []
    out.append("# 一统天下 · 分层仓位状态 %s\n" % date)
    out.append("> 模型 v1.1（2026-12-21 定稿）：可做 = 周线波段买点 ∧ 30分买入信号 ∧ 30分触发 ∧ 美女度≥80；"
               "批数 = 3（周线底分型成立）/ 1（无底分型试仓）；每批 5 万；周线「高出」先减 1 批。"
               "扫描数据日 %s ｜ 周线文件 %s\n" % (scan.get("date"), st["week_file"]))

    moves = [r for r in actions if r["act"] != "HOLD"]
    holds = [r for r in actions if r["act"] == "HOLD"]
    out.append("## 一、今日动作（%d 条；另有 %d 只持仓无动作）\n" % (len(moves), len(holds)))
    if moves:
        out.append("| 代码 | 名称 | 动作 | 批数 | 价 | 持有 | 状态 | 说明 |")
        out.append("|---|---|---|---|---|---|---|---|")
        for r in moves:
            out.append("| %s | %s | %s | %d | %s | %d | %s | %s |"
                       % (r["code"][2:], r["name"], r["act"], r["n"],
                          ("%.2f" % r["price"]) if r["price"] else "—", r["held"], r["state"], r["note"]))
        out.append("")

    out.append("## 二、当前持仓（%d 只，共 %d 批 = %.0f 元）\n"
               % (len(pos), sum(int(p.get("held", 0)) for p in pos.values()),
                  sum(int(p.get("held", 0)) for p in pos.values()) * BATCH_AMT))
    if pos:
        out.append("| 代码 | 名称 | 状态 | 持有批数 | 入池日 | 成本价 | 现价 | 浮动 | 30分MA5(止损) | 目标T | 美女度 | 板块 |")
        out.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for code, p in sorted(pos.items(), key=lambda kv: -int(kv[1].get("held", 0))):
            ep = p.get("entry_price") or 0
            lp = p.get("last_price") or 0
            fl = ("%+.1f%%" % ((lp / ep - 1) * 100)) if ep else "—"
            out.append("| %s | %s | %s | %d | %s | %.2f | %s | %s | %s | %s | %s | %s |"
                       % (code[2:], p.get("name", ""), p.get("state", ""), int(p.get("held", 0)),
                          p.get("entry_date", ""), ep, ("%.2f" % lp) if lp else "—", fl,
                          p.get("ma5_30") if p.get("ma5_30") is not None else "—",
                          ("%.2f" % p["target"]) if p.get("target") else "—",
                          p.get("bscore", ""), p.get("board", "") or ""))
        out.append("")
    else:
        out.append("（空仓）\n")

    if skipped:
        out.append("## 三、30分钟已触发但被门槛挡掉（%d 只）\n" % len(skipped))
        out.append("| 代码 | 名称 | 原因 |")
        out.append("|---|---|---|")
        for c, n, why in skipped[:40]:
            out.append("| %s | %s | %s |" % (c[2:], n, why))
        out.append("")

    if closed:
        out.append("## 四、最近了结（最多 10 条）\n")
        out.append("| 代码 | 名称 | 入池日 | 成本 | 了结日 | 了结价 | 原因 |")
        out.append("|---|---|---|---|---|---|---|")
        for r in closed[-10:]:
            out.append("| %s | %s | %s | %s | %s | %s | %s |"
                       % (r.get("code", "")[2:], r.get("name", ""), r.get("entry_date", ""),
                          r.get("entry_price", ""), r.get("exit_date", ""), r.get("last_price", ""),
                          r.get("reason", "")))
        out.append("")
    else:
        out.append("## 四、最近了结\n")
        out.append("（无）\n")

    out.append("## 五、口径\n")
    out.append("- 状态机：S0 空手 → S1 待触发 → S2 试仓 1 批 / S3 满仓 3 批 → S4 减仓中 → S6 作废；"
               "每批 5 万（100 万本金，单只≤30 万 × 5 成 ÷ 3 批）")
    out.append("- 建仓：`2.1 三周期齐备`（周线底分型成立）→ 3 批；`2.2 周线无底分型·30分钟已触发` → 1 批试仓，"
               "周线底分型成立后下次触发补 2 批")
    out.append("- 退出：30 分 破 MA5 / 顶分型 / 高出（顶分型·高出按「上次评估之后的 bar」窗口扫描，不只看最后 3 根）"
               " → 减 1 批；到目标 T（箱顶=中枢高点）→ 减 1 批；周线「高出」→ 先减 1 批；"
               "周线收盘破周线 MA5 / 信号过期 → 全清作废")
    out.append("- 决策记录（2026-12-21）：① R1「底分型确认过程中先买」不采纳（保持破首根高+回抽MA5 右侧）；"
               "② 周线底分型口径 = 缠论 3K；③ 周线高出不再一次全清，先减 1 批；④ 本状态机落库；"
               "⑤ 大样本验证交 周线3批池（pool_entries 口径 A）+ 本表触发记录（口径 B）逐周累积")
    md = "\n".join(out) + "\n"
    if not a.dry:
        os.makedirs(a.outdir, exist_ok=True)
        open(os.path.join(a.outdir, "一统天下_仓位状态_%s.md" % date), "w", encoding="utf-8").write(md)

    print("[OK] %s | 动作 %d | 持仓 %d 只 %d 批 | 挡掉 %d"
          % (date, len(actions), len(pos), sum(int(p.get("held", 0)) for p in pos.values()), len(skipped)),
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
