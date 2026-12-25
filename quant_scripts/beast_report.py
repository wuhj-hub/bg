#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""猛兽体系 · 结构化报告生成器

输入（均由 quant_scan 前序步骤产出）：
  outputs/beast_results.txt       猛兽主引擎 stdout（安全评分/板块/预筛/评分/信号）
  outputs/strength_snapshot.csv   全市场强度快照（RSR/RSVA/趋势模板/HOLD/枢轴）
  outputs/htr_latest.json         TR 广度情绪
  outputs/xunmao_em.csv           池内寻锚（MAO）

输出：
  outputs/猛兽体系报告_YYYY-MM-DD.md

用法：
  python3 quant_scripts/beast_report.py --date 2026-12-08 --out outputs
"""
import argparse
import json
import os
import re

import pandas as pd

try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:
    def _hlmd(x):
        return x


def read_text(p):
    try:
        return open(p, encoding="utf-8", errors="ignore").read()
    except Exception:
        return ""


def parse_beast(txt):
    d = {"ok": bool(txt), "safety": None, "level": "", "htr": "", "prescreen": "",
         "mao_n": 0, "leaders": [], "pullbacks": [], "sectors": [], "summary": {}}
    if not txt:
        return d
    m = re.search(r"安全评分:\s*([\d.]+)/100", txt)
    if m:
        d["safety"] = float(m.group(1))
    m = re.search(r"市场状态:\s*(\S+)", txt)
    if m:
        d["level"] = m.group(1)
    m = re.search(r"环境\(HTR\):\s*(.+)", txt)
    if m:
        d["htr"] = m.group(1).strip()
    m = re.search(r"全市场预筛\s*(\d+)\s*只（([^）]*)）", txt)
    if m:
        d["prescreen"] = "%s 只（%s）" % (m.group(1), m.group(2))
    m = re.search(r"池内寻锚\(MAO\):\s*(\d+)\s*只", txt)
    if m:
        d["mao_n"] = int(m.group(1))

    # 板块 TOP5
    sec = []
    in_sec = False
    for line in txt.splitlines():
        if "领先板块 TOP5" in line:
            in_sec = True
            continue
        if in_sec:
            if re.match(r"\s*\d+\.\s", line):
                sec.append(line.strip())
            elif sec:
                break
    d["sectors"] = sec[:8]

    # 领先股 / 回调股 表
    def grab_block(start_kw, end_kw):
        rows, flag = [], False
        for line in txt.splitlines():
            if start_kw in line:
                flag = True
                continue
            if flag and end_kw in line:
                break
            if flag and re.match(r"\s*(sh|sz|bj)\d{6}", line):
                rows.append(line.strip())
        return rows

    d["leaders"] = grab_block("二、领先股", "三、回调股")
    d["pullbacks"] = grab_block("三、回调股", "四、候选股")

    for k in ["净利润断层", "G点信号", "伏击线低吸", "RS_D背离", "寻锚MAO", "蓝钻"]:
        m = re.search(k + r":\s*([\d]+)\s*只", txt)
        if m:
            d["summary"][k] = int(m.group(1))
    return d


def _lowprice_pool(snap, top_n=20):
    """主板 · 收盘<15 · 剔ST 的 RSR 观察池（用户口径；RSR 仍为全A横截面分位）"""
    if snap is None or len(snap) == 0 or "rsr" not in snap.columns:
        return []
    d = snap.copy()
    d["_c6"] = d["code"].astype(str).str.zfill(6).str[-6:]
    d["_px"] = pd.to_numeric(d.get("close"), errors="coerce")
    d["_rsr"] = pd.to_numeric(d["rsr"], errors="coerce")
    is_main = d["_c6"].str[:2].isin(["60", "00"])
    is_st = d["name"].astype(str).str.contains("ST|退", na=False)
    base = is_main & (~is_st) & (d["_px"] < 15) & d["_rsr"].notna()
    pool = d[base]
    if pool.empty:
        return ["- 主板低价池为空（strength_snapshot 缺失或当日无数据）"]
    hi = pool[pool["_rsr"] >= 85]
    if "trend_pass" in pool.columns:
        tp = pool[pool["trend_pass"].astype(str).str.lower() == "true"]
    else:
        tp = pool.iloc[0:0]
    out = ["| 层级 | 只数 |", "|---|---:|",
           "| 主板 + 收盘<15（含ST） | %d |" % int((is_main & (d["_px"] < 15)).sum()),
           "| 剔除 ST 后 | %d |" % len(pool),
           "| 其中 RSR>=85（约前7%%·精英线） | %d |" % len(hi),
           "| 其中 RSR>=74（约前15%%·池子线） | %d |" % int((pool["_rsr"] >= 74).sum()),
           "| 其中 趋势模板5条通过 | %d |" % len(tp),
           ""]
    head = tp if len(tp) else hi
    head = head.sort_values("_rsr", ascending=False).head(top_n)
    if head.empty:
        return out
    out += ["| # | 代码 | 名称 | 收盘 | RSR | 趋势模板 |", "|---:|---|---|---:|---:|:---:|"]
    for i, (_, r) in enumerate(head.iterrows(), 1):
        tpv = str(r.get("trend_pass")).lower() == "true"
        out.append("| %d | %s | %s | %.2f | %.1f | %s |" % (
            i, r["_c6"], r.get("name", ""), float(r["_px"]), float(r["_rsr"]), "✅" if tpv else "—"))
    out.append("")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--out", default="outputs")
    ap.add_argument("--beast", default="outputs/beast_results.txt")
    ap.add_argument("--snap", default="outputs/strength_snapshot.csv")
    ap.add_argument("--htr", default="outputs/htr_latest.json")
    ap.add_argument("--xunmao", default="outputs/xunmao_em.csv")
    args = ap.parse_args()

    txt = read_text(args.beast)
    b = parse_beast(txt)

    htr = {}
    try:
        htr = json.load(open(args.htr, encoding="utf-8"))
    except Exception:
        pass

    snap = pd.DataFrame()
    try:
        snap = pd.read_csv(args.snap, dtype={"code": str}, on_bad_lines="skip")
    except Exception:
        pass

    bj = {}
    try:
        bj = json.load(open(os.path.join(args.out, "beast_latest.json"), encoding="utf-8"))
    except Exception:
        pass

    snap_idx = pd.DataFrame()
    if not snap.empty and "code" in snap.columns:
        snap_idx = snap.assign(_c6=snap["code"].astype(str).str[-6:]).set_index("_c6")

    def snap_val(code, col, default=None):
        try:
            c6 = str(code)[-6:]
            if c6 in snap_idx.index and col in snap_idx.columns:
                return snap_idx.at[c6, col]
        except Exception:
            pass
        return default

    def _px(r):
        """2026-12-25：现价列（payload close；md_hl 后处理会把 <15 的自动转成 🔴**x**）"""
        try:
            v = float(r.get("close") or 0)
        except Exception:
            v = 0
        return ("%.2f" % v) if v > 0 else "—"

    def stars(r):
        t = "⭐⭐" if int(r.get("setup", 0)) >= 55 else "⭐"
        t += "🔶" if r.get("mao") else ""
        t += "💎" if r.get("diamond") else ""
        t += " [断层]" if int(r.get("gap", 0) or 0) >= 8 else ""
        t += " [G点]" if r.get("gpoint") else ""
        return t

    def month_txt(r):
        if r.get("reversal"):
            return "⚡反转"
        return {"PASS": "🟢多头", "WARN": "🟡纠缠", "BLOCK": "🔴空头"}.get(r.get("month", ""), "—")

    mao_hits = []
    try:
        xm = pd.read_csv(args.xunmao, dtype={"code": str})
        if "mao" in xm.columns:
            mao_hits = xm[xm["mao"].astype(str).str.lower() == "true"].to_dict("records")
    except Exception:
        pass

    date = args.date or (str(snap["date"].iloc[0]) if not snap.empty and "date" in snap.columns else "")
    L = []
    L.append("# 🐅 猛兽体系报告 · %s" % date)
    L.append("")
    L.append("> 结构性报告：环境 → 板块 → 入口 → 领先股 → 回调股 → 信号 → 判读。"
             "数据源为当日盘后量化（全A强度快照 + TR广度 + 池内寻锚）。")
    L.append("")

    # 一、环境
    L.append("## 一、环境（能不能做）")
    L.append("")
    L.append("| 维度 | 数值 | 判读 |")
    L.append("|---|---|---|")
    safety = b["safety"]
    if safety is None:
        L.append("| 大盘安全评分 | 未获取 | — |")
    else:
        zone = "防守区" if safety < 40 else ("中性区" if safety < 60 else "可攻区")
        L.append("| 大盘安全评分 | **%.1f/100** | %s |" % (safety, zone))
    if htr:
        h = float(htr.get("htr40", 50))
        hlabel = "🔥沸腾" if h >= 87 else ("正常" if h >= 50 else ("偏冷" if h >= 13 else "🧊冰点"))
        L.append("| HTR 情绪 | HTR10 %.1f / HTR20 %.1f / **HTR40 %.1f** | %s（样本 %s） |"
                 % (htr.get("htr10", 0), htr.get("htr20", 0), h, hlabel, htr.get("sample", "-")))
    else:
        L.append("| HTR 情绪 | 未获取 | — |")
    L.append("| 市场状态 | %s | 综合安全评分与情绪档位 |" % (b["level"] or "—"))
    try:
        mt = json.load(open(os.path.join(args.out, "market_timing.json"), encoding="utf-8"))
        L.append("| 指数中期信号 | 日线 %d/%d、周线新高 %d/%d | **%s** |"
                 % (mt.get("red_n", 0), mt.get("n_index", 0),
                    mt.get("newhigh_n", 0), mt.get("n_index", 0), mt.get("state", "—")))
    except Exception:
        L.append("| 指数中期信号 | 未获取 | — |")
    L.append("")

    # 二、板块
    L.append("## 二、板块（做哪条线）")
    L.append("")
    if b["sectors"]:
        L.append("| # | 板块 | 涨幅 / 领涨 |")
        L.append("|---|---|---|")
        for s in b["sectors"]:
            m = re.match(r"(\d+)\.\s*(\S+)\s*涨幅:\s*([+\-\d.]+)%\s*领涨:\s*(.+)", s)
            if m:
                L.append("| %s | %s | %s%% / %s |" % (m.group(1), m.group(2), m.group(3), m.group(4)))
            else:
                L.append("| — | %s | — |" % s.replace("|", "/"))
    else:
        L.append("_未获取板块排行_")
    L.append("")

    # 三、入口
    L.append("## 三、入口（候选怎么来的）")
    L.append("")
    L.append("| 项目 | 数值 |")
    L.append("|---|---|")
    L.append("| 预筛候选 | %s |" % (b["prescreen"] or "未获取"))
    if not snap.empty:
        meta = {}
        try:
            meta = json.load(open(os.path.join(args.out, "snapshot_meta.json"), encoding="utf-8"))
        except Exception:
            pass
        if meta.get("n_total"):
            L.append("| 快照样本 | %d 只（沪深剔ST，其中 RSR≥40 的 %d 只入表） |"
                     % (meta["n_total"], meta.get("n_kept", len(snap))))
            L.append("| 平均股价(880003) | %.2f（全A含ST含北交所） |" % meta.get("avg_price", 0))
        else:
            L.append("| 快照样本 | %d 只（沪深，剔除ST） |" % len(snap))
        for c, name in [("rsr", "RSR 中位"), ("rsva", "RSV均 中位")]:
            if c in snap.columns:
                s = pd.to_numeric(snap[c], errors="coerce").dropna()
                if len(s):
                    L.append("| %s | %.1f（≥85 共 %d 只，%.1f%%） |"
                             % (name, s.median(), int((s >= 85).sum()), (s >= 85).mean() * 100))
        if "trend_pass" in snap.columns:
            L.append("| 趋势模板通过 | %d 只 |" % int((snap["trend_pass"] == True).sum()))
    L.append("| 池内寻锚命中 | %d 只 |" % b["mao_n"])
    L.append("")
    if mao_hits:
        L.append("**寻锚命中明细**：")
        L.append("")
        L.append("| 代码 | 名称 | 单季营收同比 | 单季扣非同比 | 累计扣非(亿) |")
        L.append("|---|---|---|---|---|")
        for r in mao_hits[:10]:
            L.append("| %s | %s | %s/%s/%s | %s/%s/%s | %s |"
                     % (r.get("code", ""), r.get("name", ""),
                        r.get("toi1", "-"), r.get("toi2", "-"), r.get("toi3", "-"),
                        r.get("ded1", "-"), r.get("ded2", "-"), r.get("ded3", "-"),
                        r.get("accum_yi", "-")))
        L.append("")

    # 三.5 行业强度
    L.append("## 三.5 行业强度（等权扩散，不是涨幅榜）")
    L.append("")
    try:
        ind = pd.read_csv(os.path.join(args.out, "industry_strength.csv"))
        L.append("| # | 行业 | 成分 | RSR中位 | ≥85占比 | 趋势模板% |")
        L.append("|---|---|---|---|---|---|")
        for i, r in enumerate(ind.head(8).itertuples(), 1):
            L.append("| %d | %s | %d | %.1f | %.1f%% | %.1f%% |"
                     % (i, r.ind, r.n, r.rsr_med, r.hi85_pct, r.trend_pct))
        weak = ind.tail(5).iloc[::-1]
        L.append("")
        L.append("**最弱**：" + "、".join("%s(%.0f)" % (r.ind, r.rsr_med) for r in weak.itertuples()))
    except Exception:
        L.append("_行业强度数据缺失_")
    L.append("")

    # 三.6 行业 RSR（指数口径，对应通达信「RSR行业」扩展数据5）
    L.append("## 三.6 行业 RSR（指数口径 · 对应通达信「RSR行业」）")
    L.append("")
    L.append("> 口径（原文 RSR 2.0）：RSR行业 = (SSV1分位 + RSVA行业) / 2 等权；RSVA行业 = (RSV1 + RSline区间位置)/2，RS = 行业指数 / 全A平均股价（880003）")
    L.append("")
    try:
        ir = pd.read_csv(os.path.join(args.out, "industry_rsr_ths.csv"))
        L.append("| # | 行业 | 点位 | 20日% | RSR |")
        L.append("|---|---|---|---|---|")
        for i, r in enumerate(ir.head(10).itertuples(), 1):
            L.append("| %d | %s | %.0f | %+.1f%% | %.1f |"
                     % (i, r.ind, r.close, r.ret20, r.rsr))
        L.append("")
        L.append("> 口径：行业指数 SSV144(成交额加权偏离) 分位×0.6 + RSV144(区间位置) 分位×0.4，"
                 "79 个行业之间横截面排名。与「三.5 行业强度」的区别：三.5 看成分股是否普遍走强，"
                 "三.6 看板块指数自身强度（会受龙头权重影响）。")
    except Exception:
        L.append("_行业 RSR 数据缺失_")
    L.append("")

    # 三.7 主板 · 低价15 · RSR 观察池（用户口径）
    L.append("## 三.7 主板 · 低价15 · RSR 观察池")
    L.append("")
    L.append("> 筛选：仅主板（60/00）· 收盘 < 15 元 · 剔除 ST；RSR 为 **全A横截面分位**（不因筛池重算）。")
    L.append("> 口径（RSR 2.0 = 0.6×SSV分位 + 0.4×RSVA）：**85 ≈ 前 7%**（精英线）｜**前 15% 对应约 74**")
    L.append("")
    try:
        L.extend(_lowprice_pool(snap))
    except Exception as _lp:
        L.append("- 生成失败：%s" % _lp)
    L.append("")

    # 四、领先股
    L.append("## 四、领先股（强势突破型）")
    L.append("")
    if bj.get("leaders"):
        L.append("| 代码 | 名称 | 现价 | 总分 | 突破 | RSVA | 超额5日 | 距高 | 周RSV50 | 周RSV144 | 行业内分位 | **行业RSR** | 月线 | 标记 |")
        L.append("|---|---|---:|---|---|---|---|---|---|---|---|---|---|---|")
        for r in bj["leaders"][:20]:
            w = snap_val(r["code"], "w_rsv", "")
            w144 = snap_val(r["code"], "w_rsv144", "")
            rii = snap_val(r["code"], "rsr_in_ind", "")
            irs = snap_val(r["code"], "ind_rsr", "")
            L.append("| %s | %s | %s | %d | %d/15 | %.0f | %+.0f%% | %.1f%% | %s | %s | %s | %s | %s | %s |"
                     % (r["code"], r["name"], _px(r), int(r.get("setup", 0)), int(r.get("breakout", 0)),
                        float(r.get("rsva", 0)), float(r.get("lead5", 0)),
                        float(r.get("dist_high", 0)),
                        ("%.0f" % float(w)) if w not in ("", None) else "—",
                        ("%.0f" % float(w144)) if w144 not in ("", None) else "—",
                        ("%.0f" % float(rii)) if rii not in ("", None) else "—",
                        ("%.0f" % float(irs)) if irs not in ("", None) else "—",
                        month_txt(r), stars(r)))
        L.append("")
        L.append("> 周RSV=周收盘在近 50 周区间的位置（0-100，50 为中枢）；行业内分位=RSR 在本行业内的百分位。")
    elif b["leaders"]:
        L.append("```")
        for r in b["leaders"][:20]:
            L.append(r)
        L.append("```")
    else:
        L.append("_当日无符合条件的领先股_")
    L.append("")

    # 五、回调股
    L.append("## 五、回调股（基底回撤末期）")
    L.append("")
    if bj.get("pullbacks"):
        L.append("| 代码 | 名称 | 现价 | 总分 | VCP | 伏击 | RS_D | 距高 | 周RSV | 月线 | 标记 |")
        L.append("|---|---|---:|---|---|---|---|---|---|---|---|")
        for r in bj["pullbacks"][:20]:
            w = snap_val(r["code"], "w_rsv", "")
            L.append("| %s | %s | %s | %d | %d/20 | %d/5 | %d/5 | %.1f%% | %s | %s | %s |"
                     % (r["code"], r["name"], _px(r), int(r.get("setup", 0)), int(r.get("vcp", 0)),
                        int(r.get("ambush", 0)), int(r.get("rsd", 0)),
                        float(r.get("dist_high", 0)),
                        ("%.0f" % float(w)) if w not in ("", None) else "—",
                        month_txt(r), stars(r)))
    elif b["pullbacks"]:
        L.append("```")
        for r in b["pullbacks"][:20]:
            L.append(r)
        L.append("```")
    else:
        L.append("_当日无符合条件的回调股_")
    L.append("")

    # 六、信号计数
    L.append("## 六、信号计数")
    L.append("")
    if bj.get("signals"):
        _sg = bj["signals"]
        L.append("| 信号 | 数量 |")
        L.append("|---|---|")
        for _k, _lab in [("gap", "净利润断层"), ("gpoint", "G点信号"),
                         ("ambush", "伏击线低吸"), ("rsd", "RS_D背离")]:
            L.append("| %s | %d |" % (_lab, int(_sg.get(_k, 0))))
        L.append("| 池内寻锚(MAO) | %d |" % int(bj.get("mao_n", 0)))
    elif b["summary"]:
        L.append("| 信号 | 数量 |")
        L.append("|---|---|")
        for k, v in b["summary"].items():
            L.append("| %s | %d |" % (k, v))
    else:
        L.append("_未获取_")
    L.append("")

    # 七、判读
    L.append("## 七、判读（今天该不该打）")
    L.append("")
    verdict, reasons = [], []
    if safety is not None:
        if safety < 40:
            verdict.append("防守")
            reasons.append("安全评分 %.1f < 40，强势突破信号难以形成" % safety)
        elif safety < 60:
            verdict.append("中性")
            reasons.append("安全评分 %.1f 处中性区，只做低吸不追高" % safety)
        else:
            verdict.append("可攻")
            reasons.append("安全评分 %.1f ≥ 60，突破信号可参与" % safety)
    if htr:
        h = float(htr.get("htr40", 50))
        if h < 13:
            verdict.append("观望")
            reasons.append("HTR40 %.1f < 13 冰点，领先股降级为观察" % h)
        elif h < 50:
            reasons.append("HTR40 %.1f 偏冷，只做回调/低吸，不追突破" % h)
        else:
            reasons.append("HTR40 %.1f 正常，情绪支持持有" % h)
    n_leader = len(b["leaders"])
    if n_leader == 0:
        reasons.append("领先股 0 只，当日无强势突破标的")
    elif n_leader < 5:
        reasons.append("领先股 %d 只，结构性偏弱" % n_leader)
    else:
        reasons.append("领先股 %d 只，结构性尚可" % n_leader)
    if b["mao_n"]:
        reasons.append("寻锚命中 %d 只，具备基本面驱动" % b["mao_n"])
    try:
        mt = json.load(open(os.path.join(args.out, "market_timing.json"), encoding="utf-8"))
        if mt.get("light") == "RED":
            verdict.append("中期空仓区")
            reasons.append("指数中期信号 🔴（日线 %d/%d、周线新高 %d/%d），按陶博士体系应回避——"
                           "单日反弹不改中期方向"
                           % (mt.get("red_n", 0), mt.get("n_index", 0),
                              mt.get("newhigh_n", 0), mt.get("n_index", 0)))
        elif mt.get("light") == "GREEN":
            reasons.append("指数中期信号 🟢 双确认，中期方向向上")
    except Exception:
        pass
    L.append("**结论：%s**" % ("·".join(verdict) if verdict else "数据不足"))
    L.append("")
    for r in reasons:
        L.append("- %s" % r)
    L.append("")
    L.append("---")
    L.append("")
    L.append("_本报告由 beast_report.py 自动生成，口径见《猛兽体系_融合落地与CI接入》。_")

    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, "猛兽体系报告_%s.md" % date)
    open(path, "w", encoding="utf-8").write(_hlmd("\n".join(L)))
    print("猛兽体系报告 → %s（%d 字）" % (path, len("\n".join(L))))


if __name__ == "__main__":
    main()
