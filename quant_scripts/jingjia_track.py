#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jingjia_track.py —— 竞价统计·逐日跟踪模块
================================================================
每个交易日运行，让 紫霞牛 / 一进二 的样本「天天长出来」。
（超级竞价 2026-12-09 已从信号体系移除，历史记录保留在 data/jingjia_signals.csv 不再更新。）

流程：
  1) 采集当日集合竞价 → 追加「竞价库」data/jingjia_auction.csv（去重）
     数据源：默认 westock m1 的 09:30 竞价 bar（= 开盘金额，与 TDX OpenAmo 一致）；
             也可 --ingest <json> 摄入通达信 tdx_quotes 抓的竞价（{code:{open,auction_amt}}）。
  2) 用「竞价库 + 日线」逐日回算三策略信号 → 追加「信号库」data/jingjia_signals.csv
  3) 用日线更新历史信号的 T+1~T+5 收益（相对**信号当天 9:30 竞价开盘价**买入）
  4) 生成 outputs/竞价统计_{date}.md（累计统计 + 当日新增信号）

用法：
  # 首次建库：回填最近 20 个交易日的竞价
  python3 quant_scripts/jingjia_track.py --backfill 20 --report
  # 每日：抓当日竞价 + 出报告
  python3 quant_scripts/jingjia_track.py --fetch --report
  # 摄入通达信竞价 json
  python3 quant_scripts/jingjia_track.py --ingest tdx_2026-09-30.json --report

依赖：jingjia_stats.py（同目录，提供策略与取数函数）
"""
import os, sys, csv, json, time, argparse
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jingjia_stats as J

ROOT = os.getcwd()
DATA_DIR = os.path.join(ROOT, "data")
os.makedirs(DATA_DIR, exist_ok=True)
AUCTION_CSV = os.path.join(DATA_DIR, "jingjia_auction.csv")
SIGNAL_CSV = os.path.join(DATA_DIR, "jingjia_signals.csv")
OUT_DIR = os.path.join(ROOT, "outputs")
os.makedirs(OUT_DIR, exist_ok=True)


try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:  # 独立运行时降级（不影响报告）
    def _hlmd(s, *a, **k):
        return s


def wcode(code):
    return ("sh" if code[0] == "6" else "sz") + code


ORDER = ["紫霞牛", "一进二"]   # 超级竞价已于 2026-12-09 停用（见文件头说明）
SRC_RANK = {"tdx": 3, "m1": 2, "gtimg": 1, "": 0}   # 竞价库来源优先级：事后源覆盖盘前快照


def _bjhm():
    """当前北京时间 HH:MM（CI runner 默认 UTC）。"""
    return time.strftime("%H:%M", time.gmtime(time.time() + 8 * 3600))

# ---------------- 竞价库 ----------------
def load_auction():
    """→ {date: {code: {'o','v','amt','src'}}}（src=gtimg/m1/tdx；旧 5 列文件缺列视为 ''）"""
    out = defaultdict(dict)
    if os.path.exists(AUCTION_CSV):
        with open(AUCTION_CSV, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                try:
                    out[r["date"]][r["code"]] = {"o": float(r["open"]), "v": float(r["vol"]),
                                                 "amt": float(r["amt"]),
                                                 "src": (r.get("src") or "")}
                except Exception:
                    continue
    return out


def save_auction(store):
    with open(AUCTION_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "code", "open", "vol", "amt", "src"])
        for d in sorted(store):
            for c in sorted(store[d]):
                a = store[d][c]
                w.writerow([d, c, f"{a['o']:.3f}", f"{a['v']:.0f}", f"{a['amt']:.0f}",
                            a.get("src", "")])


def merge_auction(store, date, bought, src=""):
    """bought: {code: {'o','v','amt'}} → (新增, 覆盖)。

    src 优先级 m1 > gtimg：09:27 快报用腾讯快照先入，15:05 完整统计用 m1 事后
    覆盖同码（m1 更权威）；数值一致时只升级 src 标记。只增不减，历史缺口补齐不受影响。
    """
    added = updated = 0
    rank = SRC_RANK.get(src, 0)
    for c, a in bought.items():
        rec = {"o": a["o"], "v": a.get("v") or 0, "amt": a.get("amt") or 0, "src": src}
        old = store[date].get(c)
        if old is None:
            store[date][c] = rec
            added += 1
        elif rank > SRC_RANK.get(old.get("src") or "", 0):
            same = (abs((old.get("o") or 0) - rec["o"]) < 1e-9
                    and abs((old.get("amt") or 0) - rec["amt"]) <= 1)
            if same:
                old["src"] = src
            else:
                store[date][c] = rec
                updated += 1
    return added, updated


def fetch_auction_days(uni, dates):
    """westock m1 抓指定交易日的 09:30 竞价 bar → {code:{o,v,amt}} 按日期分组。"""
    wcodes = [w for _, _, w in uni]
    res = J.fetch_m1(wcodes, dates)          # {sym:{date:{o,v,amt}}}
    by_date = defaultdict(dict)
    for sym, dd in res.items():
        code = sym[2:] if sym[:2] in ("sh", "sz") else sym
        for d, a in dd.items():
            by_date[d][code] = a
    return by_date


# ---------------- 信号 + 收益 ----------------
def signal_of_day(d, a, cap, code):
    """返回 {date: [strategy,...]}"""
    hits = defaultdict(list)
    if not d or len(d) < 80:
        return hits
    idx = {r["date"]: i for i, r in enumerate(d)}
    if a:
        zx = J.zixia_niu(d, a, cap)
        ye = J.yijiner(d, a, cap)
        for dt in zx:
            if dt in idx:
                hits[dt].append("紫霞牛")
        for dt in ye:
            if dt in idx:
                hits[dt].append("一进二")
    # 超级竞价（GZB 日线公式）已于 2026-12-09 移除：
    #   次日竞价可执行口径 T+1 超额 -0.35%(t=-2.01)，T+2/T+3/T+5 分别为 -2.37%/-1.84%/-1.92%，全负；
    #   隔夜跳空均值 +2.08%，收益被吃掉。历史记录保留在 data/jingjia_signals.csv 不再更新。
    return hits


def fwd(d, k):
    o = d[k]["open"]
    if o <= 0:
        return {}
    out = {}
    for n, lbl in [(0, "R0"), (1, "R1"), (2, "R2"), (3, "R3"), (5, "R5")]:
        if k + n < len(d):
            out[lbl] = d[k + n]["close"] / o - 1
    return out


def load_signals():
    """→ {(date,code,strategy): row}"""
    out = {}
    if os.path.exists(SIGNAL_CSV):
        with open(SIGNAL_CSV, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                out[(r["date"], r["code"], r["strategy"])] = r
    return out


def save_signals(sig):
    cols = ["date", "code", "name", "strategy", "buy_open", "R0", "R1", "R2", "R3", "R5"]
    with open(SIGNAL_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for key in sorted(sig):
            r = sig[key]
            w.writerow([r.get(c, "") for c in cols])


# ---------------- 报告：紫霞牛 / 一进二 明细（2026-09-30 新增） ----------------
# ---------------- 当日竞价回顾（2026-11-26 新增） ----------------
def close_pct_of(daily, code, date):
    """当日收盘价 + 当日涨跌幅（相对前一交易日收盘）→ (close, pct)；缺数据返回 (None, None)。

    2026-12-22 新增：竞价统计「当日新增信号」补收盘价与涨跌幅（daily 为日线升序，键=带市场前缀代码）。
    """
    bars = daily.get(wcode(code)) or []
    for i, b in enumerate(bars):
        if b.get("date") == date:
            c = b.get("close")
            if i == 0:
                return c, None
            pc = bars[i - 1].get("close") or 0
            return c, ((c / pc - 1) if (c and pc) else None)
    return None, None


def review_section(sig, store, daily, date, names=None):
    """当日竞价回顾：今日信号当场表现 / 昨日信号今日承接 / 今日竞价情绪 / 最差案例。

    2026-12-08：第 2、3 节改为与「竞价快报」共用 strategy_table / snapshot_summary，
    两份报告同名、同列、同口径，便于当日竞价回溯。
    """
    def wc(c):
        return ("sh" if c[:1] in ("6", "9", "5") else "sz") + c

    rows = list(sig.values())
    md = ["", "## 三、当日竞价回顾", ""]

    # 1) 今日信号当场表现
    today = [r for r in rows if r.get("date") == date and r.get("strategy") in ORDER
             and r.get("R0") not in (None, "")]
    md += ["### 1. 今日信号 · 当场表现（R0 = 竞价开盘买 → 当日收盘）", ""]
    if not today:
        md += ["（今日无信号）", ""]
    else:
        md += ["| 策略 | 数量 | 胜率 | 均值 | 中位 | 最好 | 最差 |", "|---|---|---|---|---|---|---|"]
        for st in ORDER:
            rs = [r for r in today if r.get("strategy") == st]
            if not rs:
                continue
            a = np.array([float(r["R0"]) for r in rs])
            b = max(rs, key=lambda r: float(r["R0"]))
            w = min(rs, key=lambda r: float(r["R0"]))
            lbl = st
            md.append(f"| {lbl} | {len(a)} | {(a > 0).mean():.0%} | {a.mean():+.2%} | {np.median(a):+.2%} | "
                      f"{b['code']} {b.get('name', '')} {float(b['R0']):+.2%} | "
                      f"{w['code']} {w.get('name', '')} {float(w['R0']):+.2%} |")
        md += ["", "> 紫霞牛 / 一进二 用 9:25 竞价数据即可判定，R0 可执行。", ""]

    # 2) 昨日信号今日承接（与快报「五」同函数、同列）
    try:
        alld = sorted({r["date"] for d in daily.values() for r in d})
        prev = next((x for x in reversed(alld) if x < date), None)
    except Exception:
        prev = None
    md += [f"### 2. 昨日信号 · 今日承接（{prev or '-'} 信号 → R1）", ""]
    au_t = store.get(date) or {}
    cands = defaultdict(list)
    for r in rows:
        if r.get("date") != prev:
            continue
        c = r["code"]
        a = au_t.get(c) or {}
        o = a.get("o") or 0
        pc = 0
        bars = daily.get(wc(c))
        if bars:
            bi = {x["date"]: i for i, x in enumerate(bars)}
            i = bi.get(prev)
            if i is not None:
                pc = bars[i]["close"]
        cands[r.get("strategy", "")].append(
            {"code": c, "name": r.get("name") or ((names or {}).get(c, "")),
             "prev": pc, "open": o, "amt": a.get("amt") or 0,
             "gap": (o / pc - 1) if (o and pc) else None, "R1": r.get("R1")})
    if not prev or not cands:
        md += ["（昨日无信号或未满 T+1）", ""]
    else:
        md += strategy_table(cands, with_r1=True)
        md.append("")

    # 3) 今日竞价情绪（与快报「四」同函数、同列）
    md += ["### 3. 今日竞价情绪（全 universe）", ""]
    au = store.get(date) or {}
    srows = []
    for c, v in au.items():
        bars = daily.get(wc(c))
        if not bars:
            continue
        idx = {r["date"]: i for i, r in enumerate(bars)}
        i = idx.get(date)
        if i is None or i == 0:
            continue
        pc = bars[i - 1]["close"]
        o = v.get("o") or 0
        if pc > 0 and o > 0:
            srows.append({"code": c, "name": (names or {}).get(c, ""), "open": o, "prev": pc,
                          "gap": o / pc - 1, "amt": v.get("amt") or 0, "vol": v.get("v") or 0})
    if not srows:
        md += ["（今日竞价库无数据，需先 --fetch / --ingest）", ""]
    else:
        md += snapshot_summary(srows, note="> 与「竞价快报」四、同函数同列；数据源见竞价库 `src` 列（gtimg/m1）。")

    # 4) 今日最差案例
    md += ["### 4. 今日最差案例（R0 后 5）", ""]
    worst = sorted(today, key=lambda r: float(r["R0"]))[:5]
    if worst:
        md += ["| 代码 | 名称 | 策略 | 竞价开盘 | R0 |", "|---|---|---|---|---|"]
        for r in worst:
            md.append(f"| {r['code']} | {r.get('name', '')} | {r['strategy']} | {r.get('buy_open', '-')} | {float(r['R0']):+.2%} |")
    md.append("")
    md += ["> 口径提醒：紫霞牛 / 一进二 用 9:25 竞价数据即可判定，R0 可执行。", ""]
    return md


# ---------------- 涨停梯队 × 次日竞价（2026-11-28 新增） ----------------
def _wc(c6):
    return ("sh" if c6[:1] in ("6", "9", "5") else "sz") + c6


def _load_limitup_hist():
    for p in ("outputs/limitup_history.json", "limitup_history.json"):
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict) and d:
                    return d
            except Exception:
                continue
    return {}


def _load_industry():
    for p in ("quant_scripts/em_industry.json", "em_industry.json"):
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                st = d.get("stocks") if isinstance(d, dict) else None
                if isinstance(st, dict):
                    return {k: (v.get("ind") or "未分类") for k, v in st.items()}
            except Exception:
                continue
    return {}


def _render_limitup(recs, prev, has_chg=True):
    """「昨日涨停梯队 → 今日竞价」+「昨日板块热点 → 今日承接」渲染（快报与统计共用）。

    recs: [{'c6','name','lb','hybk','gap'(%),'amt'(亿),'chg'(%)}]；
    has_chg=False（09:27 盘前，无收盘价）时不输出「当日晋级率」列，其余完全一致。
    """
    md = [f"### 1. 昨日（{prev}）涨停梯队 → 今日竞价", ""]
    if not recs:
        return md + ["（昨日涨停股今日竞价数据缺失）", ""]
    if has_chg:
        md += ["| 梯队 | 数量 | 竞价高开率 | 平均高开 | 竞价金额(亿) | 当日晋级率 |",
               "|---|---|---|---|---|---|"]
    else:
        md += ["| 梯队 | 数量 | 竞价高开率 | 平均高开 | 竞价金额(亿) |",
               "|---|---|---|---|---|"]

    def tier(lb):
        return "4板+" if lb >= 4 else f"{lb}板"

    for t in ["1板", "2板", "3板", "4板+"]:
        sub = [x for x in recs if tier(x["lb"]) == t]
        if not sub:
            continue
        up = sum(1 for x in sub if x["gap"] > 0)
        line = (f"| {t} | {len(sub)} | {up / len(sub):.0%} | "
                f"{np.mean([x['gap'] for x in sub]):+.2f}% | {sum(x['amt'] for x in sub):.1f} |")
        if has_chg:
            adv = sum(1 for x in sub if (x.get("chg") or -99) >= 9.5)
            line += f" {adv / len(sub):.0%} |"
        else:
            pass   # 盘前版无晋级率列，不追加空单元格
        md.append(line)
    tot = len(recs)
    line = (f"| **合计** | {tot} | {sum(1 for x in recs if x['gap'] > 0) / tot:.0%} | "
            f"{np.mean([x['gap'] for x in recs]):+.2f}% | {sum(x['amt'] for x in recs):.1f} |")
    if has_chg:
        line += f" {sum(1 for x in recs if (x.get('chg') or -99) >= 9.5) / tot:.0%} |"
    else:
        pass   # 盘前版无晋级率列，不追加空单元格
    md += [line, ""]

    md += ["### 2. 昨日板块热点 → 今日承接（按昨日涨停家数排序）", ""]
    byb = defaultdict(list)
    for x in recs:
        byb[x["hybk"]].append(x)
    if has_chg:
        md += ["| 板块 | 昨日涨停 | 今日竞价高开率 | 平均高开 | 晋级率 |", "|---|---|---|---|---|"]
    else:
        md += ["| 板块 | 昨日涨停 | 今日竞价高开率 | 平均高开 |", "|---|---|---|---|"]
    for b, sub in sorted(byb.items(), key=lambda kv: -len(kv[1]))[:12]:
        up = sum(1 for x in sub if x["gap"] > 0)
        line = (f"| {b} | {len(sub)} | {up / len(sub):.0%} | "
                f"{np.mean([x['gap'] for x in sub]):+.2f}% |")
        if has_chg:
            adv = sum(1 for x in sub if (x.get("chg") or -99) >= 9.5)
            line += f" {adv / len(sub):.0%} |"
        else:
            pass   # 盘前版无晋级率列，不追加空单元格
        md.append(line)
    md.append("")
    if has_chg:
        md += ["> 判读：**高开率高 + 晋级率高** = 该板块资金还在；**高开率低但晋级率高** = 低吸承接强；"
               "**普遍低开低走** = 昨日情绪已退潮。", ""]
    return md


def _render_strong_sectors(qmap, n_all, act="竞价"):
    """「今日竞价强势股 → 板块分布（高开≥3%）」渲染。qmap={code6:{'gap'(%),'amt'(亿)}}"""
    ind = _load_industry()
    cnt = defaultdict(int)
    amt_sum = defaultdict(float)
    for c6, v in qmap.items():
        if (v.get("gap") or -99) >= 3:
            k = ind.get(c6) or "未分类"
            cnt[k] += 1
            amt_sum[k] += v.get("amt") or 0
    md = [f"### 3. 今日{act}强势股 → 板块分布（高开≥3%）", ""]
    if not cnt:
        return md + [f"（今日无高开≥3% 的{act}标的）", ""]
    md += [f"- 全市场{act}覆盖 {n_all} 只，高开≥3% 共 {sum(cnt.values())} 只", ""]
    md += ["| 板块 | 高开≥3% 只数 | 竞价金额(亿) |", "|---|---|---|"]
    for k, n in sorted(cnt.items(), key=lambda kv: -kv[1])[:12]:
        md.append(f"| {k} | {n} | {amt_sum[k]:.2f} |")
    md.append("")
    return md


def limitup_section(store, daily, date):
    """涨停梯队 / 板块热点 → 今日竞价承接（收盘后完整版，含当日晋级率）。"""
    md = ["", "## 四、涨停梯队 × 次日竞价", ""]
    hh = _load_limitup_hist()
    if not hh:
        md += ["（`limitup_history.json` 尚未积累，次一交易日起生效）", ""]
        return md
    days = sorted(hh)
    prev = next((k for k in reversed(days) if k < date), None)
    if not prev:
        md += ["（无上一交易日涨停名单）", ""]
        return md

    au = store.get(date) or {}
    rows = hh.get(prev) or []

    def q_metrics(code6):
        v = au.get(code6)
        bars = daily.get(_wc(code6))
        if not v or not bars:
            return None
        idx = {r["date"]: i for i, r in enumerate(bars)}
        i = idx.get(date)
        if i is None or i == 0:
            return None
        pc = bars[i - 1]["close"]
        o = v.get("o") or 0
        if pc <= 0 or o <= 0:
            return None
        return {"gap": (o / pc - 1) * 100,
                "chg": (bars[i]["close"] / pc - 1) * 100,
                "amt": (v.get("amt") or 0) / 1e8}

    recs = []
    for r in rows:
        c6 = (r.get("c6") or "").strip()
        if not c6:
            continue
        m = q_metrics(c6)
        if not m:
            continue
        recs.append(dict(c6=c6, name=r.get("name", ""), lb=int(r.get("lianban") or 1),
                         hybk=r.get("hybk") or "未分类", **m))

    md += _render_limitup(recs, prev, has_chg=True)

    # 3) 今日竞价强势板块
    qmap = {}
    n_all = 0
    for c6, v in au.items():
        bars = daily.get(_wc(c6))
        if not bars:
            continue
        idx = {r["date"]: i for i, r in enumerate(bars)}
        i = idx.get(date)
        if i is None or i == 0:
            continue
        pc = bars[i - 1]["close"]
        o = v.get("o") or 0
        if pc <= 0 or o <= 0:
            continue
        n_all += 1
        qmap[c6] = {"gap": (o / pc - 1) * 100, "amt": (v.get("amt") or 0) / 1e8}
    md += _render_strong_sectors(qmap, n_all)
    md += ["> 说明：第 1、2 节的板块口径来自涨停池 `hybk`（与复盘报告涨停梯队一致）；"
           "第 3 节用 `em_industry.json` 行业口径（全市场覆盖）。", ""]
    return md


# ---------------- 前日跌停 × 今日竞价额（2026-12-30 新增 · 羊哥第 6 节） ----------------
def limitdown_section(store, daily, date):
    """前日跌停 → 今日竞价额分档（跌停次日承接）。只作竞价强度刻度，不是买点。
    快测（n=1,502 / 76 交易日，yangge_bt/t6.py）：<2000万 当日超额 +0.88%(t=3.66) ｜
    1~2 亿 +2.96% ｜ ≥2 亿 +4.58%（仅 8 条）。羊哥：2000 万不够、别急着出手；2 亿=可直接建仓。"""
    md = ["", "## 四.2 前日跌停 × 今日竞价额（跌停次日承接）", ""]
    au = store.get(date) or {}
    dates = sorted({r["date"] for d in daily.values() for r in d})
    if date not in dates:
        return md + ["（今日日线缺失，跳过）", ""]
    k = dates.index(date)
    if k == 0:
        return md + ["（无上一交易日）", ""]
    prev = dates[k - 1]
    recs = []
    n_nodata = 0
    for code, bars in daily.items():
        idx = {r["date"]: i for i, r in enumerate(bars)}
        i = idx.get(prev)
        j = idx.get(date)
        if i is None or i == 0 or j is None or j == 0:
            continue
        pc0 = bars[i - 1]["close"]
        if pc0 <= 0 or (bars[i]["close"] / pc0 - 1) * 100 > -9.5:
            continue
        c6 = code[-6:]
        v = au.get(c6)
        if not v or not (v.get("o") or 0):
            n_nodata += 1
            continue
        pc = bars[j - 1]["close"]
        o = v["o"]
        cl = bars[j]["close"]
        recs.append(dict(code=c6, amt=(v.get("amt") or 0), gap=(o / pc - 1) * 100 if pc else None,
                         chg=(cl / o - 1) * 100 if o else None,
                         again=(pc > 0 and (cl / pc - 1) * 100 <= -9.5)))
    if not recs:
        return md + ["（前日无跌停 或 今日竞价数据缺失）", ""]
    bins = [(0, 2e7, "<2000万"), (2e7, 5e7, "2000万~5000万"), (5e7, 1e8, "5000万~1亿"),
            (1e8, 2e8, "1亿~2亿"), (2e8, 1e18, "≥2亿")]
    md.append("| 今日竞价额 | 家数 | 平均高开 | 当日(收/开−1) | 再封跌停 |")
    md.append("|---|---|---|---|---|")
    for lo, hi, lab in bins:
        g = [r for r in recs if lo <= r["amt"] < hi]
        if not g:
            md.append("| %s | 0 | — | — | — |" % lab)
            continue
        gap = [r["gap"] for r in g if r["gap"] is not None]
        chg = [r["chg"] for r in g if r["chg"] is not None]
        ag = sum(1 for r in g if r["again"])
        md.append("| %s | %d | %+.2f%% | %+.2f%% | %d |"
                  % (lab, len(g), (sum(gap) / len(gap) if gap else 0),
                     (sum(chg) / len(chg) if chg else 0), ag))
    md.append("")
    md.append("> 口径：前日 = 上一交易日收盘跌幅 ≤ −9.5% 的沪深主板股；竞价额取 `data/jingjia_auction.csv` 当日竞价金额；"
              "「当日」= 竞价开盘价买入口径（收盘/开盘−1）；「再封跌停」= 今日收盘跌幅 ≤ −9.5%。"
              + ("（今日无竞价数据 %d 只已剔除）" % n_nodata if n_nodata else ""))
    md.append("> 快测（n=1,502 / 76 交易日）：<2000万 当日超额 +0.88%(t=3.66) ｜ 1~2亿 +2.96% ｜ ≥2亿 +4.58%(仅8条) → "
              "**只作竞价强度刻度，不是买点**（羊哥第 6 节：2000 万不够、别急着出手，2 亿=可直接建仓）。")
    md.append("")
    return md


# ---------------- 竞价排序：通达信 GXS 公式（2026-12-31 接入） ----------------
# 公式（通达信排序/副图）：
#   GXS_1:=DYNAINFO(15)/DYNAINFO(4)/FINANCE(46)*(DYNAINFO(4)-REF(CLOSE,1))/REF(CLOSE,1)*10000;
#   GXS_2:=(DYNAINFO(4)/DYNAINFO(3)-1)*100;  GXS_3:=IF(CAPITAL<100000,100000,CAPITAL);
#   GXS_4:=DYNAINFO(15)/OPEN/100;  GXS_5:=GXS_4/REF(MA(VOL,5),1)*240;
#   GXS_6:=GXS_2*GXS_4/GXS_3*10000/100;
#   GXS_7:=CLOSE>=ZTPRICE(REF(CLOSE,1),0.1); GXS_8:=BARSLASTCOUNT(GXS_7);
#   昨日涨停板数:REF(GXS_8,1); 超级排序:GXS_1+GXS_6;
# 化简：GXS_1 = GXS_6 = 今开涨幅% × 竞价换手% → 超级排序 ≈ 2 × 今开涨幅% × 竞价换手%
GXS_PREV_FILE = os.path.join(DATA_DIR, "jingjia_gxs_prev.json")


def gxs_stats(daily, cutoff):
    """日线 → {code6: [前5日均量(手), 昨日连板数, 收盘]}（截至 cutoff 含）——供次日 9:25 竞价排序"""
    out = {}
    for w, bars in (daily or {}).items():
        rs = [b for b in (bars or []) if b["date"] <= cutoff]
        if len(rs) < 6:
            continue
        pc = rs[-1]["close"]
        ma5 = sum((b.get("volume") or 0) for b in rs[-5:]) / 5.0 / 100.0
        lb = 0
        for k in range(len(rs) - 1, 0, -1):
            if rs[k]["close"] / rs[k - 1]["close"] - 1 >= 0.095:
                lb += 1
            else:
                break
        out[w[-6:]] = [round(ma5, 1), lb, pc]
    return out


def save_gxs_prev(stats, date):
    try:
        with open(GXS_PREV_FILE, "w", encoding="utf-8") as f:
            json.dump({"date": date, "stats": stats}, f, ensure_ascii=False)
        print("[gxs] 写 %s（%d 只，asof %s）" % (GXS_PREV_FILE, len(stats), date), file=sys.stderr)
    except Exception as e:
        print("[gxs] 写 prev 失败：%s" % e, file=sys.stderr)


def load_gxs_prev(today):
    try:
        with open(GXS_PREV_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if (d.get("date") or "") < today:
            return d.get("stats") or {}
    except Exception:
        pass
    return {}


def gxs_rank(au_day, prev_stats, shares_map):
    """竞价排序 → [{code,kp,amt,hs,gxs5,score,lb}]；au_day={code6:{o,amt}}；shares_map={code6:流通股本(股)}"""
    recs = []
    for c6, a in (au_day or {}).items():
        p = (prev_stats or {}).get(c6)
        sh = (shares_map or {}).get(c6) or 0
        if not p or sh <= 0:
            continue
        ma5, lb, pc = p[0], p[1], p[2]
        o = a.get("o") or 0
        amt = a.get("amt") or 0
        if o <= 0 or pc <= 0 or amt <= 0:
            continue
        cap_shou = sh / 100.0
        gxs1 = amt / o / sh * (o - pc) / pc * 10000
        kp = (o / pc - 1) * 100
        gxs3 = cap_shou if cap_shou >= 100000 else 100000
        gxs4 = amt / o / 100.0
        gxs5 = gxs4 / ma5 * 240 if ma5 > 0 else 0.0
        gxs6 = kp * gxs4 / gxs3 * 10000 / 100
        recs.append({"code": c6, "kp": kp, "amt": amt / 1e8, "hs": (amt / o) / sh * 100,
                     "gxs5": gxs5, "score": gxs1 + gxs6, "lb": lb, "o": o, "pc": pc})
    recs.sort(key=lambda r: -r["score"])
    return recs


def gxs_close(daily, code6, date):
    """竞价排序补「当日收盘结果」→ (close, chg, hchg, flag)。
    chg = 收/昨收−1；hchg = 最高/昨收−1；flag = 涨停 / 炸板 / ''（20cm 用 19.5%，其余 9.5%）。
    2026-12-31 新增。
    """
    bars = (daily or {}).get(wcode(code6)) or []
    for i, b in enumerate(bars):
        if b.get("date") == date:
            c = b.get("close")
            h = b.get("high")
            if not c or i == 0:
                return None, None, None, ""
            pc = bars[i - 1].get("close") or 0
            if pc <= 0:
                return None, None, None, ""
            chg = c / pc - 1
            hchg = (h / pc - 1) if h else None
            lim = 0.195 if code6[:2] in ("30", "68") else 0.095
            if chg >= lim:
                flag = "涨停"
            elif hchg is not None and hchg >= lim:
                flag = "炸板"
            else:
                flag = ""
            return c, chg, hchg, flag
    return None, None, None, ""


def gxs_section(recs, names=None, top=20, heading="## 四.3 竞价排序（通达信 GXS · 超级排序 = GXS_1+GXS_6 ≈ 2×今开涨幅%×竞价换手%）",
                daily=None, date=None):
    """竞价排序表。传 daily+date 时（15:05 统计）自动补「当日收盘结果」4+1 列 + 一行命中统计；
    09:27 快报无收盘数据 → 不出这些列（并注明）。2026-12-31 加收盘结果。"""
    md = ["", heading, ""]
    if not recs:
        return md + ["（数据不足：需 昨日 MA5 / 连板 + 流通股本，缺一不出）", ""]
    has_close = bool(daily and date)
    cols = ["#", "代码", "名称", "今开%", "竞价额(亿)", "竞价换手%", "竞价量比GXS_5", "超级排序", "昨日涨停板数"]
    if has_close:
        cols += ["收盘", "收/开%", "当日%", "最高%", "状态"]
    md.append("| " + " | ".join(cols) + " |")
    md.append("|" + "---|" * len(cols))
    n_close = n_lim = n_zha = 0
    so_sum = chg_sum = 0.0
    for i, r in enumerate(recs[:top], 1):
        nm = (names or {}).get(r["code"]) or ""
        tag = "（涨停开）" if r["kp"] >= 9.7 else ""
        cells = [str(i), r["code"], nm + tag, "%+.2f%%" % r["kp"], "%.2f" % r["amt"], "%.2f" % r["hs"],
                 "%.1f" % r["gxs5"], "%.1f" % r["score"], "%d" % r["lb"]]
        if has_close:
            cl, chg, hchg, flag = gxs_close(daily, r["code"], date)
            if cl:
                n_close += 1
                n_lim += 1 if flag == "涨停" else 0
                n_zha += 1 if flag == "炸板" else 0
                so = (cl / r["o"] - 1) if r.get("o") else None
                if so is not None:
                    so_sum += so
                chg_sum += chg or 0.0
                cells += ["%.2f" % cl,
                          ("%+.2f%%" % (so * 100)) if so is not None else "-",
                          ("%+.2f%%" % (chg * 100)) if chg is not None else "-",
                          ("%+.2f%%" % (hchg * 100)) if hchg is not None else "-",
                          flag or "—"]
            else:
                cells += ["-", "-", "-", "-", "-"]
        md.append("| " + " | ".join(cells) + " |")
    md.append("")
    if has_close:
        if n_close:
            md.append("> 📊 **当日收盘结果**：Top%d 中有收盘数据 %d 只 → **收盘涨停 %d 只、炸板 %d 只**；"
                      "平均 收/开 %+.2f%%、平均 当日 %+.2f%%（收/开%% = 收盘÷今开−1，即 9:25 竞价买入的当日盈亏）。"
                      % (min(top, len(recs)), n_close, n_lim, n_zha, 100.0 * so_sum / n_close, 100.0 * chg_sum / n_close))
        else:
            md.append("> 📊 当日收盘结果：暂未取到当日日线（收盘后重跑即出）。")
    else:
        md.append("> 📊 当日收盘结果见 15:05《竞价统计》同名节（本表为 09:25 盘前刻度，无收盘数据）。")
    md.append("> 口径：GXS_1 = 竞价金额/今开/流通股本 × 今开涨幅 × 10000 = 今开涨幅% × 竞价换手%；GXS_6 同值（CAPITAL<10万手按 10 万手）；"
              "GXS_5 = 竞价量/前5日均量×240；「（涨停开）」= 今开 ≥ +9.7%（开盘即涨停，买不到）。"
              "**只作 9:25 刻度、不是买点**（快测：红盘开+竞价占比≥10% 当日超额 −0.93%，涨停率 42% 照样亏）。")
    md.append("")
    return md


def special_section(by_strat):
    """紫霞牛 / 一进二 明细（信号稀少，单列便于跟踪）。返回 markdown 行列表。"""
    md = ["", "## 六、紫霞牛 / 一进二 明细", "",
          "> 这两个策略信号稀少（累计样本小），单列便于跟踪；收益=信号日 9:30 竞价开盘价买入。", ""]
    for st in ["紫霞牛", "一进二"]:
        rows = sorted(by_strat.get(st, []), key=lambda r: r.get("date", ""), reverse=True)
        md.append(f"### {st}（累计 {len(rows)} 条）")
        if not rows:
            md += ["（暂无信号）", ""]
            continue
        md += ["| 日期 | 代码 | 名称 | 竞价开盘 | 当天 | 次日 | +2日 | +3日 | +5日 |",
               "|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            cells = [r.get("date", ""), r.get("code", ""), r.get("name", ""), str(r.get("buy_open", "-"))]
            for k in ["R0", "R1", "R2", "R3", "R5"]:
                v = r.get(k)
                cells.append(f"{float(v):+.2%}" if v not in (None, "") else "-")
            md.append("| " + " | ".join(cells) + " |")
        r0 = [float(r["R0"]) for r in rows if r.get("R0") not in (None, "")]
        if r0:
            a = np.array(r0)
            md += ["", f"*小结：当天(R0) 样本 {len(a)}，胜率 {(a > 0).mean():.0%}，均值 {a.mean():+.2%}*"]
        md.append("")
    return md


# ---------------- 公共渲染（快报 / 统计共用） ----------------
def snapshot_rows(uni, recs):
    """腾讯快照 → 统一行 [{code,name,w,open,prev,gap,amt,vol}]（与竞价库同构）。"""
    rows = []
    for code, nm, w in uni:
        r = recs.get(w) or {}
        op, pc = r.get("open") or 0, r.get("prev_close") or 0
        if op <= 0 or pc <= 0:
            continue
        rows.append({"code": code, "name": nm, "w": w, "open": op, "prev": pc,
                     "gap": op / pc - 1, "amt": (r.get("amount") or 0) * 1e4,
                     "vol": r.get("volume") or 0})
    return rows


def snapshot_summary(rows, note=""):
    """全市场竞价汇总（快报「四」与统计「三、3」共用，文字/列完全一致）。"""
    if not rows:
        return ["（无有效竞价数据）", ""]
    n = len(rows)
    hi = sum(1 for x in rows if x["gap"] > 0)
    up3 = sum(1 for x in rows if x["gap"] >= 0.03)
    dn3 = sum(1 for x in rows if x["gap"] <= -0.03)
    md = [f"- 覆盖 {n} 只；**高开 {hi} 只（{hi / n:.0%}）**，其中高开≥3% {up3} 只；低开≤−3% {dn3} 只",
          f"- 竞价金额合计 {sum(x['amt'] for x in rows) / 1e8:.1f} 亿；"
          f"平均高开 {np.mean([x['gap'] for x in rows]) * 100:+.2f}%"]
    # 竞价强度分档（羊哥公开课「竞价金额」阈值 · 2026-12-30 融合）：≥1.2亿 / 4000万-1.2亿 / 2000-4000万
    # 快测（205,902 股票-日）：竞价额≥1.2亿 当日涨停率 ~24%、1-1.2亿 ~20%、<2000万 ~1.5% → 只作热度刻度
    _b12 = sum(1 for x in rows if x["amt"] >= 1.2e8)
    _b40 = sum(1 for x in rows if 4e7 <= x["amt"] < 1.2e8)
    _b20 = sum(1 for x in rows if 2e7 <= x["amt"] < 4e7)
    md.append(f"- 🛒 竞价强度分档（羊哥阈值）：**≥1.2亿 {_b12} 只**｜4000万–1.2亿 {_b40} 只｜2000–4000万 {_b20} 只"
              f"（快测：≥1.2亿档当日涨停率≈24%、<2000万档≈1.5%；⚠️ 仅作热度刻度，买在开盘价期望为负）")
    md.append("")
    top = sorted(rows, key=lambda x: -x["amt"])[:10]
    md += ["| 代码 | 名称 | 竞价金额(亿) | 高开% | 竞价开盘 |", "|---|---|---|---|---|"]
    for x in top:
        md.append(f"| {x['code']} | {x['name']} | {x['amt'] / 1e8:.2f} | "
                  f"{x['gap'] * 100:+.2f}% | {x['open']:.2f} |")
    md.append("")
    if note:
        md += [note, ""]
    return md


def strategy_table(cands, with_r1=False, order=None):
    """三策略候选统一表（快报「五」与统计「三、2」共用）：
    策略｜候选数｜竞价高开｜竞价低开｜均值高开%｜[R1胜率｜R1均值｜最弱(R1)]
    """
    order = order or ORDER
    head = ["策略", "候选数", "竞价高开", "竞价低开", "均值高开%"]
    if with_r1:
        head += ["R1胜率", "R1均值", "最弱(R1)"]
    md = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for st in order:
        xs = cands.get(st) or []
        if not xs:
            continue
        gaps = [x["gap"] for x in xs if x.get("gap") is not None]
        cells = [st, str(len(xs))]
        if gaps:
            up = sum(1 for g in gaps if g > 0)
            cells += [str(up), str(len(gaps) - up), f"{np.mean(gaps) * 100:+.2f}%"]
        else:
            cells += ["-", "-", "-"]
        if with_r1:
            r1 = [x for x in xs if x.get("R1") not in (None, "")]
            if r1:
                a = np.array([float(x["R1"]) for x in r1])
                w = min(r1, key=lambda x: float(x["R1"]))
                cells += [f"{(a > 0).mean():.0%}", f"{a.mean():+.2%}",
                          f"{w['code']} {w.get('name', '')} {float(w['R1']):+.2%}"]
            else:
                cells += ["-", "-", "-"]
        md.append("| " + " | ".join(cells) + " |")
    return md


# ---------------- 竞价快报（盘前轻量模式） ----------------
def brief_report(uni, args):
    """09:27 盘前竞价快报：只读腾讯行情快照，不做日线/信号重算 → 目标 <2min。

    2026-12-08 起与「完整统计」部分一致：
      ① 快照直接写入竞价库（`src=gtimg`）→ 当日全市场竞价可回溯，15:05 由 m1 覆盖同码；
      ② 「四 今日竞价情绪」「五 昨日信号→今日竞价」「六 涨停梯队×次日竞价」与统计共用
         同一渲染函数（snapshot_summary / strategy_table / _render_limitup），同名同列同口径。
    三策略信号判定与 T+1~T+5 收益回填仍只由收盘后的完整模式产出。
    """
    _d = os.path.dirname(os.path.abspath(__file__))
    if _d not in sys.path:
        sys.path.insert(0, _d)
    from fetch import ext_gtimg

    today = args.date
    wcodes = [w for _, _, w in uni]
    recs, ready = {}, 0
    for attempt in range(3):
        try:
            recs = ext_gtimg(wcodes, batch=50) or {}
        except Exception as e:
            print(f"[brief] 行情抓取失败：{e}", file=sys.stderr)
            recs = {}
        ready = sum(1 for r in recs.values() if (r.get("amount") or 0) > 0 and (r.get("open") or 0) > 0)
        if ready >= 100:
            break
        if attempt < 2:
            print(f"[brief] 竞价数据未就绪（有效 {ready} 只），60s 后重试", file=sys.stderr)
            time.sleep(60)

    rows = snapshot_rows(uni, recs)
    if not rows:
        print(f"[brief] 无有效竞价数据（{today}），可能未开盘或休市，跳过", file=sys.stderr)
        return None

    # ① 快照入库（src=gtimg）：当日竞价全量可回溯；失败不影响出报
    #    ⚠️ 只在集合竞价快照窗口（09:25~09:32）入库：更晚抓到的 amount/volume
    #    已含连续竞价成交额，入库会把「竞价额」写错（15:05 的 m1 只能修正被覆盖的票）。
    hm = _bjhm()
    in_win = "09:25" <= hm <= "09:32"
    if in_win:
        try:
            store = load_auction()
            bought = {x["code"]: {"o": x["open"], "v": x["vol"], "amt": x["amt"]} for x in rows}
            added, updated = merge_auction(store, today, bought, src="gtimg")
            save_auction(store)
            print(f"[brief] 竞价库 {today}：新增 {added} 只 / 覆盖 {updated} 只（src=gtimg）", file=sys.stderr)
        except Exception as e:
            print(f"[brief] 竞价入库失败（不影响快报）：{e}", file=sys.stderr)
        src_txt = "已写入竞价库（`src=gtimg`）"
    else:
        print(f"[brief] 北京 {hm} 已过集合竞价快照窗口（09:25~09:32），本次快照不入库，"
              f"避免把连续竞价成交额写成竞价额", file=sys.stderr)
        src_txt = f"未入库（抓取时点 {hm} 已过 09:25~09:32 快照窗口）"

    tot_amt = sum(x["amt"] for x in rows)
    by_amt = sorted(rows, key=lambda x: -x["amt"])[:20]
    by_gap = sorted(rows, key=lambda x: -x["gap"])[:20]
    by_low = sorted(rows, key=lambda x: x["gap"])[:15]

    # 上一交易日三策略信号 → 今日竞价买点表现（与统计「三、2」同函数）
    sig_by = defaultdict(list)
    d0, sig_last = "", ""
    if os.path.exists(SIGNAL_CSV):
        px = {x["code"]: x for x in rows}
        ds = []
        with open(SIGNAL_CSV, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("date"):
                    sig_last = max(sig_last, r["date"])
                    if r["date"] < today:
                        ds.append(r["date"])
        if ds:
            d0 = max(ds)
            with open(SIGNAL_CSV, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    if r.get("date") != d0 or r.get("code") not in px:
                        continue
                    x = px[r["code"]]
                    sig_by[r.get("strategy", "")].append(
                        {"code": r["code"], "name": r.get("name") or x["name"], "prev": x["prev"],
                         "open": x["open"], "gap": x["gap"], "amt": x["amt"]})

    def _tbl(head, keys, data):
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        for x in data:
            out.append("| " + " | ".join(keys(x)) + " |")
        return out

    md = [f"# ⚡ 竞价快报 · {today}", "",
          f"- 数据：腾讯行情快照（09:25 集合竞价撮合结果），有效 **{len(rows)}** 只沪深主板；"
          f"抓取时点 {hm}（北京），{src_txt}",
          f"- 全市场竞价成交额合计 **{tot_amt / 1e8:.1f} 亿元**",
          "- 用途：盘前资金/情绪参考。**三策略信号判定与 T+1~T+5 收益回填由收盘后 15:05 的完整统计产出**",
          "", "## 一、竞价金额 Top 20（资金主攻方向）", ""]
    md += _tbl(["代码", "名称", "竞价金额(亿)", "今开", "高开%", "昨收"],
               lambda x: [x["code"], x["name"], f"{x['amt'] / 1e8:.2f}", f"{x['open']:.2f}",
                          f"{x['gap'] * 100:+.2f}%", f"{x['prev']:.2f}"], by_amt)
    md += ["", "## 二、竞价高开 Top 20（强势预期）", ""]
    md += _tbl(["代码", "名称", "高开%", "今开", "竞价金额(亿)"],
               lambda x: [x["code"], x["name"], f"{x['gap'] * 100:+.2f}%", f"{x['open']:.2f}",
                          f"{x['amt'] / 1e8:.2f}"], by_gap)
    md += ["", "## 三、竞价低开 Top 15（风险名单）", ""]
    md += _tbl(["代码", "名称", "低开%", "今开", "竞价金额(亿)"],
               lambda x: [x["code"], x["name"], f"{x['gap'] * 100:+.2f}%", f"{x['open']:.2f}",
                          f"{x['amt'] / 1e8:.2f}"], by_low)

    # 四、今日竞价情绪（与统计「三、3」同函数同列）
    md += ["", "## 四、今日竞价情绪（快照口径·全市场）", ""]
    md += snapshot_summary(rows, note="> 与收盘后统计「三、3. 今日竞价情绪」同一函数、同一列，可直接对照"
                                      "（仅数据源不同：快照 gtimg / 统计 m1）。")

    # 五、昨日信号 → 今日竞价（与统计「三、2」同函数）
    md += ["", f"## 五、昨日信号 → 今日竞价（信号日 {d0 or '-'} 收盘确认）", ""]
    if sig_by:
        md += ["> 说明：三策略均为「当日收盘确认信号 → 次日集合竞价买入」，故今日可执行的是"
               f"**上一交易日（{d0}）**的信号；今日新信号要等收盘后完整统计产出。", ""]
        md += strategy_table(sig_by)
        for st in ORDER:
            xs = sig_by.get(st) or []
            md += ["", f"### {st}（{len(xs)} 条）" if xs else f"### {st}（当日无信号）", ""]
            if xs:
                xs = sorted(xs, key=lambda x: -x["gap"])
                md += _tbl(["代码", "名称", "昨收", "今开", "高开%", "竞价额(亿)"],
                           lambda x: [x["code"], x["name"], f"{x['prev']:.2f}", f"{x['open']:.2f}",
                                      f"{x['gap'] * 100:+.2f}%", f"{x['amt'] / 1e8:.2f}"], xs)
    else:
        md += [f"- 信号库中无 {today} 之前的信号记录（依赖收盘后完整统计写入 signals）"]
    if sig_last and d0 and sig_last < d0:
        md += ["", f"> ⚠️ 信号库最新日期 {sig_last} 早于 {d0}，可能因完整统计延迟/失败导致本节缺条，"
                   "请对照统计「二、当日新增信号」。", ""]

    # 六、涨停梯队 × 次日竞价（盘前版，与统计「四」同函数）
    hh = _load_limitup_hist()
    prevd = next((k for k in reversed(sorted(hh)) if k < today), None) if hh else None
    if prevd:
        px = {x["code"]: x for x in rows}
        recs_lb = []
        for r in hh.get(prevd) or []:
            c6 = (r.get("c6") or "").strip()
            x = px.get(c6)
            if not c6 or not x:
                continue
            recs_lb.append({"c6": c6, "name": r.get("name", ""),
                            "lb": int(r.get("lianban") or 1), "hybk": r.get("hybk") or "未分类",
                            "gap": x["gap"] * 100, "amt": x["amt"] / 1e8, "chg": None})
        md += ["", "## 六、涨停梯队 × 次日竞价（盘前版）", ""]
        md += _render_limitup(recs_lb, prevd, has_chg=False)
        qmap = {x["code"]: {"gap": x["gap"] * 100, "amt": x["amt"] / 1e8} for x in rows}
        md += _render_strong_sectors(qmap, len(rows))
        md += ["> 说明：与收盘后统计「四、涨停梯队 × 次日竞价」同函数；盘前版无「当日晋级率」"
               "（需收盘价），其余列同口径。", ""]

    # 七、竞价排序（通达信 GXS 公式 · 2026-12-31 接）
    try:
        _prev = load_gxs_prev(today)
        _shares = {}
        for x in rows:
            _r = recs.get(x["w"]) or {}
            _mc, _pr = _r.get("mktcap_circ"), _r.get("price")
            if _mc and _pr:
                _shares[x["code"]] = _mc * 1e8 / _pr
        try:
            _au = (load_auction().get(today) or {})
        except Exception:
            _au = {}
        if len(_au) < 500:      # 竞价库没写入（快照窗口外）→ 用本次快照的 open/amt 兜底
            _au = {x["code"]: {"o": x["open"], "amt": x["amt"]} for x in rows}
        md += gxs_section(gxs_rank(_au, _prev, _shares), {x["code"]: x["name"] for x in rows},
                          heading="## 七、竞价排序（通达信 GXS · 超级排序 = GXS_1+GXS_6 ≈ 2×今开涨幅%×竞价换手%）")
    except Exception as e:
        print(f"[brief] 竞价排序失败（不影响快报）：{e}", file=sys.stderr)

    out = os.path.join(OUT_DIR, f"竞价快报_{today}.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(_hlmd("\n".join(md)) + "\n")
    print(f"[brief] {out}  有效 {len(rows)} 只 / 竞价额 {tot_amt / 1e8:.1f} 亿", file=sys.stderr)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="all_mainboard.csv")
    ap.add_argument("--dlimit", type=int, default=320)
    ap.add_argument("--fetch", action="store_true", help="抓当日竞价入库")
    ap.add_argument("--backfill", type=int, default=0, help="回填最近N个交易日的竞价")
    ap.add_argument("--ingest", default="", help="摄入通达信竞价 json 文件")
    ap.add_argument("--ingest-date", default="", help="--ingest 对应的日期")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--brief", action="store_true", help="盘前竞价快报模式（只读行情快照，不做日线/信号重算）")
    ap.add_argument("--date", default=time.strftime("%Y-%m-%d"))
    args = ap.parse_args()

    uni = J.load_universe(os.path.join(ROOT, args.universe))
    if args.brief:
        out = brief_report(uni, args)
        print(json.dumps({"brief": out, "stocks": len(uni)}, ensure_ascii=False))
        return
    wcodes = [w for _, _, w in uni]
    name_of = {c: n for c, n, _ in uni}
    print(f"[universe] {len(uni)} 只", file=sys.stderr)

    daily = J.fetch_daily(wcodes, args.dlimit, tag=os.path.basename(args.universe))
    caps = J.fetch_caps(wcodes)
    all_dates = sorted({r["date"] for d in daily.values() for r in d})
    # 保存「截至今日」的 MA5/连板 → 供次日 09:25 竞价快报的竞价排序（2026-12-31 接）
    try:
        if all_dates and max(all_dates) >= args.date:
            save_gxs_prev(gxs_stats(daily, args.date), args.date)
    except Exception as _e:
        print(f"[gxs] save prev 失败：{_e}", file=sys.stderr)

    store = load_auction()
    n_before = sum(len(v) for v in store.values())

    # ① 采集/摄入
    if args.backfill > 0:
        days = [d for d in all_dates if d not in store or len(store[d]) < 500][-args.backfill:]
        print(f"[backfill] {days[0]} ~ {days[-1]}（{len(days)}日）", file=sys.stderr)
        by_date = fetch_auction_days(uni, days)
        for d, bought in by_date.items():
            merge_auction(store, d, bought, src="m1")
    if args.fetch:
        today = args.date
        by_date = fetch_auction_days(uni, [today])
        for d, bought in by_date.items():
            a1, u1 = merge_auction(store, d, bought, src="m1")
            print(f"[fetch] {d} 新增 {a1} 只 / m1 覆盖 {u1} 只", file=sys.stderr)
    if args.ingest:
        with open(args.ingest, encoding="utf-8") as f:
            raw = json.load(f)
        day = args.ingest_date or args.date
        bought = {}
        for c, v in raw.items():
            o = float(v.get("open") or 0)
            amt = float(v.get("auction_amt") or v.get("amt") or 0)
            if o > 0 and amt > 0:
                bought[c] = {"o": o, "v": v.get("vol") or amt / o / 100.0, "amt": amt}
        a1, u1 = merge_auction(store, day, bought, src="tdx")
        print(f"[ingest] {day} 新增 {a1} 只 / 覆盖 {u1} 只", file=sys.stderr)

    save_auction(store)
    print(f"[auction] 库 {n_before}→{sum(len(v) for v in store.values())} 条，覆盖 {len(store)} 个交易日", file=sys.stderr)

    # ② 信号
    sig = load_signals()
    dates = sorted(store.keys())
    new_cnt = 0
    for code, nm, w in uni:
        d = daily.get(w)
        if not d:
            continue
        cap = caps.get(w, {})
        a = {}   # {date:{o,v,amt}} 仅该股
        for dt in dates:
            if code in store[dt]:
                a[dt] = store[dt][code]
        if not a and not d:
            continue
        hits = signal_of_day(d, a if cap else {}, cap, code)
        idx = {r["date"]: i for i, r in enumerate(d)}
        for dt, strat_list in hits.items():
            i = idx.get(dt)
            if i is None:
                continue
            fr = fwd(d, i)
            for st in strat_list:
                key = (dt, code, st)
                row = sig.get(key, {"date": dt, "code": code, "name": nm, "strategy": st})
                row["buy_open"] = f"{d[i]['open']:.3f}"
                for lbl, v in fr.items():
                    row[lbl] = f"{v:.4f}"
                if key not in sig:
                    new_cnt += 1
                sig[key] = row
    save_signals(sig)
    print(f"[signals] 库 {len(sig)} 条（新增 {new_cnt}）", file=sys.stderr)

    # ③ 报告
    if args.report:
        by_strat = defaultdict(list)
        for (dt, c, st), r in sig.items():
            by_strat[st].append(r)
        LBL = {"R0": "当天", "R1": "次日", "R2": "+2日", "R3": "+3日", "R5": "+5日"}
        md = [f"# 竞价统计·逐日跟踪 · {args.date}", "",
              "- 口径：**信号当天 9:30 集合竞价开盘价买入**，统计当天及 T+1/T+2/T+3/T+5 收盘收益",
              "- universe：沪深主板非ST（剔创业板/科创板/北交所/ST），价格不限",
              f"- 竞价库覆盖：{dates[0] if dates else '-'} ~ {dates[-1] if dates else '-'}（{len(dates)}个交易日）", "",
              "## 一、累计信号收益（当天竞价开盘买入）", "",
              "> 超级竞价已于 2026-12-09 停用（次日竞价可执行口径 T+1 超额 −0.35%、t=−2.01，T+2/3/5 分别为 −2.37%/−1.84%/−1.92%，全负），本节不再展示其历史统计。", "",
              "| 策略 | 期 | 样本 | 胜率 | 均值 | 中位 |", "|---|---|---|---|---|---|"]
        for st in ORDER:
            rows = by_strat.get(st, [])
            for k in ["R0", "R1", "R2", "R3", "R5"]:
                vals = [float(r[k]) for r in rows if r.get(k) not in (None, "")]
                if vals:
                    a = np.array(vals)
                    md.append(f"| {st} | {LBL[k]} | {len(a)} | {(a>0).mean():.0%} | {a.mean():+.2%} | {np.median(a):+.2%} |")
                else:
                    md.append(f"| {st} | {LBL[k]} | 0 | - | - | - |")
        md += ["", "## 二、当日新增信号", ""]
        for st in ORDER:
            today = [r for r in by_strat.get(st, []) if r["date"] == args.date]
            if today:
                md.append(f"### {st}（{len(today)}）")
                md.append("| 代码 | 名称 | 竞价开盘 | R0 | 收盘 | 涨跌幅 |")
                md.append("|---|---|---|---|---|---|")
                for r in today:
                    r0 = f"{float(r['R0']):+.2%}" if r.get("R0") else "-"
                    _cl, _pct = close_pct_of(daily, r["code"], args.date)
                    _cl_s = f"{_cl:.2f}" if _cl else "-"
                    _pct_s = f"{_pct:+.2%}" if _pct is not None else "-"
                    md.append(f"| {r['code']} | {r['name']} | {r['buy_open']} | {r0} | {_cl_s} | {_pct_s} |")
                md.append("")
        md += review_section(sig, store, daily, args.date, name_of)
        md += limitup_section(store, daily, args.date)
        md += limitdown_section(store, daily, args.date)
        # 四.3 竞价排序（GXS）—— 2026-12-31 接
        try:
            _prevday = next((d for d in reversed(all_dates) if d < args.date), None)
            if _prevday:
                _gprev = gxs_stats(daily, _prevday)
                _sh = {}
                for _c, _n, _w in uni:
                    _cp = caps.get(_w) or {}
                    _fmv = _cp.get("float_mv") or 0
                    _pr = _cp.get("price") or 0
                    if _fmv and _pr:
                        _sh[_c] = _fmv * 1e8 / _pr
                md += gxs_section(gxs_rank(store.get(args.date) or {}, _gprev, _sh), name_of,
                                     daily=daily, date=args.date)
        except Exception as _e:
            print(f"[gxs] 竞价排序失败（不影响报告）：{_e}", file=sys.stderr)
        # 全部信号清单
        md += ["", "## 五、信号全清单", "", "| 日期 | 代码 | 名称 | 策略 | 当天 | 次日 |", "|---|---|---|---|---|---|"]
        for key in sorted(sig.keys(), reverse=True)[:120]:
            r = sig[key]
            r0 = f"{float(r['R0']):+.2%}" if r.get("R0") else "-"
            r1 = f"{float(r['R1']):+.2%}" if r.get("R1") else "-"
            md.append(f"| {r['date']} | {r['code']} | {r['name']} | {r['strategy']} | {r0} | {r1} |")
        md += special_section(by_strat)
        outmd = os.path.join(OUT_DIR, f"竞价统计_{args.date}.md")
        with open(outmd, "w", encoding="utf-8") as f:
            f.write(_hlmd("\n".join(md)))
        print("[report]", outmd)
        # 2026-12-18：合并当日盘前《竞价快报》到统计末尾（知识库只留一份「竞价统计」）
        try:
            bf = os.path.join(OUT_DIR, f"竞价快报_{args.date}.md")
            if os.path.exists(bf):
                bt = open(bf, encoding="utf-8").read().strip().splitlines()
                if bt and bt[0].startswith("# "):
                    bt = bt[1:]
                bt = [("### " + x[3:]) if x.startswith("## ") else x for x in bt]
                with open(outmd, "a", encoding="utf-8") as f:
                    f.write("\n\n---\n\n## 七、附：盘前竞价快报（09:27 存档）\n\n")
                    f.write("\n".join(bt).strip() + "\n")
                print("[report] 已并入盘前快报", bf)
        except Exception as e:
            print("[report] 并入快报失败（不影响统计）:", e, file=sys.stderr)

    summary = {st: sum(1 for v in sig.values() if v["strategy"] == st) for st in ORDER}
    print(json.dumps({"signals": summary, "days": len(dates)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
