#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
板块美女度 v1.1（加入「周线信号 × 周线底分型 × 板块美女度」三层分层仓位）
=========================================================================
三层规则（来自第34/35节 + 九阳实证）：
  指导层：周线「波段买点>10」         → 没有 = 不做（准入）
  空间层：周线底分型是否成立           → 未成立 = 只给 1 批试仓（降级）
  触发层：30分钟底分型                 → 本脚本不判（需盘中/30分钟数据）
仓位层：板块美女度 0~100              → ≥75 三批 / 60~74 两批 / 45~59 一批 / <45 不做

最终建议：
  无周线信号            → 不做
  周线已转空(高出)       → 不做
  有信号 + 无底分型      → 1 批试仓（5万/3万/2万），底分型成立后再补
  有信号 + 底分型成立    → 按板块美女度给 3/2/1 批；板块<45 也不做

用法：
  python3 plate_beauty_kpl.py --codes 002242,000333
  python3 plate_beauty_kpl.py --codes 002242 --asof 2026-07-10     # 历史回放
  python3 plate_beauty_kpl.py --file pool.txt
"""
import argparse
import bisect
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from plate_beauty_yitong import compute as yt_compute   # noqa: E402

KPL_URL = "https://apphq.longhuvip.com/w1/api/index.php"
UA = {"User-Agent": "lhb/5.11.0"}
BJ = timezone(timedelta(hours=8))

ALIAS = {
    "家用电器": ["家电"], "家电零部件": ["家电"], "照明设备": ["家电"], "厨卫电器": ["家电"],
    "食品饮料": ["食品饮料", "白酒"], "软件开发": ["数字经济", "国产软件"],
    "计算机设备": ["算力", "数字经济"], "通信设备": ["光通信", "算力", "通信"],
    "半导体": ["芯片"], "汽车零部件": ["汽车类"], "电池": ["电源"], "锂电池": ["电源"],
    "电力设备": ["电源"], "电源设备": ["电源"], "电子": ["消费电子"],
    "消费电子零部件及组装": ["消费电子"], "旅游及景区": ["旅游"], "酒店餐饮": ["旅游", "零售"],
    "汽车": ["汽车类"], "乘用车": ["汽车类"], "电力": ["电力"], "银行": ["银行"], "证券": ["证券"],
}
ZT_ALIAS = {
    "半导体": "芯片", "通信设备": "通信", "软件开发": "数字经济", "计算机设备": "算力",
    "电子元件": "消费电子", "消费电子": "消费电子", "电力设备": "电源",
    "酒店餐饮": "旅游", "旅游及景": "旅游", "汽车零部件": "汽车类", "汽车整车": "汽车类",
}
SKIP_TAG = re.compile(r"(板块$|重仓|减仓|增仓|基因|风格|热股|题材股|高市盈率|低市盈率|昨日|融资|沪股通|"
                      r"深股通|MSCI|标准普尔|富时|转债|回购|户数|参股|举牌|股权|预盈|预增|破净|送转|次新|"
                      r"注册制|同花顺|专精特新|独角兽|壳资源|业绩|行业龙头|百元股|大盘股|权重股|茅指数|央视|HS300|AH股|机构)")


def bj_now():
    return datetime.now(BJ)


def http_json(url, headers=None, data=None, timeout=15):
    req = urllib.request.Request(url, data=data, headers=headers or {"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


# ---------------- 板块层 ----------------
def fetch_kpl():
    m = {}
    for t in (12, 13, 14):
        for i in range(3):
            p = {"c": "ZhiShuRanking", "a": "RealRankingInfo", "Type": str(t), "PhoneOSNew": "1",
                 "VerSion": "5.11.0.3", "apiv": "w32", "st": "80", "Index": str(i), "Order": "1"}
            try:
                rows = http_json(KPL_URL, headers=UA, data=urllib.parse.urlencode(p).encode()).get("list", [])
            except Exception:
                rows = []
            for r in rows:
                if len(r) < 17:
                    continue
                m.setdefault(r[1], {"name": r[1], "code": r[0], "strength": float(r[2]),
                                    "chg": float(r[3]), "amt": float(r[5]), "big300": float(r[12])})
            time.sleep(0.25)
    return list(m.values())


def fetch_zt_auto(base=None):
    base = base or bj_now().date()
    import datetime as _dt
    for k in range(0, 7):
        d = base - _dt.timedelta(days=k)
        zt = fetch_zt(d.strftime("%Y%m%d"))
        if zt:
            return zt, d.strftime("%Y%m%d")
    return {}, base.strftime("%Y%m%d")


def fetch_zt(date):
    out = {}
    u = ("https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
         "&dpt=wz.ztzt&Pageindex=0&pagesize=1000&sort=fbt%3Aasc&date=" + str(date))
    for _ in range(3):
        try:
            d = http_json(u, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})
            pool = (d.get("data") or {}).get("pool") or []
            if not pool:
                time.sleep(0.8)
                continue
            for x in pool:
                ind = (x.get("hybk") or "").strip()
                o = out.setdefault(ind, {"n": 0, "maxlb": 0})
                o["n"] += 1
                o["maxlb"] = max(o["maxlb"], int(x.get("lbc") or 0))
            return out
        except Exception:
            time.sleep(0.8)
    return out


def fetch_boards(code6):
    pre = "SH" if code6[0] == "6" else "SZ"
    u = "https://emweb.securities.eastmoney.com/PC_HSF10/CoreConception/PageAjax?code=%s%s" % (pre, code6)
    for _ in range(2):
        try:
            return [x.get("BOARD_NAME", "") for x in http_json(u).get("ssbk", [])]
        except Exception:
            time.sleep(0.3)
    return []


def norm(s):
    return re.sub(r"(Ⅱ|Ⅲ|Ⅰ|II|III|\(.*?\)|（.*?）|概念|板块)$", "", s.strip())


def match_board(tags, names):
    clean = [t for t in tags if t and not SKIP_TAG.search(t)]
    ordered = [t for t in clean if "概念" not in t] + [t for t in clean if "概念" in t]
    for t in ordered:
        if t in names:
            return t
        for a in ALIAS.get(t, []) + ALIAS.get(norm(t), []):
            if a in names:
                return a
        nt = norm(t)
        if nt in names:
            return nt
        for k in names:
            if norm(k) == nt:
                return k
        if len(nt) >= 3:
            c = [k for k in names if len(k) >= 3 and abs(len(k) - len(nt)) <= 2
                 and (nt.startswith(k) or k.startswith(nt))]
            if c:
                return sorted(c, key=len)[0]
    return None


def build_zt_map(zt, kpl_names):
    m = {}
    for ind, v in zt.items():
        tgt = ind if ind in kpl_names else ZT_ALIAS.get(ind)
        if tgt and tgt not in kpl_names:
            tgt = None
        if not tgt:
            for k in kpl_names:
                if ind and len(ind) >= 2 and ind[:2] == k[:2]:
                    tgt = k
                    break
        if tgt:
            o = m.setdefault(tgt, {"n": 0, "maxlb": 0})
            o["n"] += v["n"]
            o["maxlb"] = max(o["maxlb"], v["maxlb"])
    return m


def pct_rank(vals):
    s = sorted(vals)

    def f(v):
        return bisect.bisect_left(s, v) / max(len(s) - 1, 1) * 100
    return f


def score_board(b, ctx):
    trend = ctx["rc"](b["chg"])
    fund = ctx["rf"](b["big300"] / b["amt"] if b["amt"] else 0)
    strn = ctx["rs"](b["strength"])
    cap = ctx["ra"](b["amt"])
    zt = ctx["zt"].get(b["name"], {"n": 0, "maxlb": 0})
    z = zt["n"]
    emo = 0 if z == 0 else 50 if z == 1 else 70 if z == 2 else 90
    s = .30 * trend + .30 * fund + .20 * emo + .10 * strn + .10 * cap
    pen = (10 if (b["chg"] > 5 and z >= 5) else 0) + (15 if b["chg"] > 8 else 0) + (10 if z >= 8 else 0)
    return max(0, min(100, s - pen)), {"trend": trend, "fund": fund, "emo": emo, "pen": pen,
                                       "zt": z, "chg": b["chg"], "big300": b["big300"]}


# ---------------- 个股层：周线信号 + 底分型 ----------------
def fetch_week(code6, asof=None):
    sym = ("sh" if code6[0] == "6" else "sz") + code6
    u = ("https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get"
         "?param=%s,week,,,320,qfq" % sym)
    try:
        d = http_json(u, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})["data"][sym]
        k = d.get("qfqweek") or d.get("week") or []
    except Exception:
        return None
    rows = [{"date": r[0], "open": float(r[1]), "close": float(r[2]),
             "high": float(r[3]), "low": float(r[4])} for r in k]
    import pandas as pd
    df = pd.DataFrame(rows)
    df.index = pd.to_datetime(df.date)
    if asof:
        df = df[df.index <= _asof_week_end(asof)]
    return df


def _asof_week_end(asof):
    """asof 日期所在周的周五（周线以周五收盘为代表，遇节假日近似）"""
    import pandas as pd
    t = pd.Timestamp(asof)
    return t + pd.Timedelta(days=(4 - t.weekday()))


def week_status(code6, asof=None, valid_weeks=13):
    """返回 dict: signal_date / weeks_ago / fractal / state(none|signal|fractal|dead)"""
    df = fetch_week(code6, asof)
    if df is None or len(df) < 60:
        return {"state": "nodata"}
    r = yt_compute(df)
    sig_idx = [i for i in range(len(df)) if r.boduandi.iloc[i] > 10]
    if not sig_idx:
        return {"state": "none"}
    i0 = sig_idx[-1]
    weeks_ago = len(df) - 1 - i0
    # 信号之后是否出现周线「高出」→ 转空（优先判定）
    for i in range(i0 + 1, len(df)):
        if r.gaochu.iloc[i] > 0:
            return {"state": "dead", "signal_date": str(df.index[i0].date()),
                    "note": "信号后 %s 周线高出，已转空" % df.index[i].date()}
    if weeks_ago > valid_weeks:
        return {"state": "none", "note": "最近信号已 %d 周，超过 %d 周失效" % (weeks_ago, valid_weeks)}
    # 底分型（标准三K 或 突破型）
    lo0 = float(df.low.iloc[i0])
    for i in range(i0 + 2, len(df)):
        if i - 2 >= i0:
            a, b, c = df.iloc[i - 2], df.iloc[i - 1], df.iloc[i]
            if b.low <= a.low and b.low <= c.low and c.close > a.high:
                return {"state": "fractal", "signal_date": str(df.index[i0].date()),
                        "fractal_date": str(df.index[i].date()), "kind": "标准底分型",
                        "weeks_ago": weeks_ago}
        if i - i0 >= 3:                     # 至少 3 根整理，避免单根噪声
            seg_low = float(df.low.iloc[i0 + 1:i].min())
            pre_high = float(df.high.iloc[i0 + 1:i].max())
            if seg_low >= lo0 and float(df.close.iloc[i]) > pre_high * 1.02:
                return {"state": "fractal", "signal_date": str(df.index[i0].date()),
                        "fractal_date": str(df.index[i].date()), "kind": "突破型底部",
                        "weeks_ago": weeks_ago}
    return {"state": "signal", "signal_date": str(df.index[i0].date()), "weeks_ago": weeks_ago}


# ---------------- 最终决策 ----------------
def decide(wk, bscore):
    if wk["state"] == "nodata":
        return "不做（无周线数据）", 0
    if wk["state"] == "none":
        return "不做（无周线波段买点）", 0
    if wk["state"] == "dead":
        return "不做（周线已转空）", 0
    if wk["state"] == "signal":
        return "1批试仓（周线底分型未成立，5万/3万/2万）", 1
    # 底分型成立
    if bscore >= 75:
        return "3批（15万/9万/6万）", 3
    if bscore >= 60:
        return "2批（10万/6万/4万）", 2
    if bscore >= 45:
        return "1批试仓（板块偏冷）", 1
    return "不做（板块美女度<45，菜场）", 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default="002242,000333,600519,601127,002032,002475,300308,000066,300750")
    ap.add_argument("--file", default="")
    ap.add_argument("--date", default="", help="涨停池日期 YYYYMMDD")
    ap.add_argument("--asof", default="", help="历史回放日期 YYYY-MM-DD（数据截断到该周末）")
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args()

    codes = [c.strip() for c in (open(args.file).read().replace(",", " ").split() if args.file
                                 else args.codes.split(",")) if c]
    ztdate = args.date

    kpl = fetch_kpl()
    if not kpl:
        print("::error:: 开盘啦板块数据获取失败", file=sys.stderr)
        sys.exit(1)
    kpl_names = {b["name"] for b in kpl}
    if ztdate:
        zt = build_zt_map(fetch_zt(ztdate), kpl_names)
    else:
        _zt, ztdate = fetch_zt_auto()
        zt = build_zt_map(_zt, kpl_names)
    ctx = {"rc": pct_rank([b["chg"] for b in kpl]),
           "rf": pct_rank([b["big300"] / b["amt"] if b["amt"] else 0 for b in kpl]),
           "rs": pct_rank([b["strength"] for b in kpl]),
           "ra": pct_rank([b["amt"] for b in kpl]), "zt": zt}

    ranked = []
    for b in kpl:
        sc, det = score_board(b, ctx)
        ranked.append((round(sc, 1), b["name"], det))
    ranked.sort(reverse=True)

    rows = []
    for c in codes:
        tags = fetch_boards(c)
        bn = match_board(tags, kpl_names)
        bsc, bdet = 0.0, None
        if bn:
            b = next(x for x in kpl if x["name"] == bn)
            bsc, bdet = score_board(b, ctx)
        wk = week_status(c, args.asof or None)
        adv, n = decide(wk, bsc)
        rows.append({"code": c, "board": bn, "bscore": round(bsc, 1), "bdet": bdet,
                     "week": wk, "advice": adv, "batches": n})
        time.sleep(0.15)

    os.makedirs(args.outdir, exist_ok=True)
    date = args.asof or bj_now().strftime("%Y-%m-%d")
    out = os.path.join(args.outdir, "板块美女度_%s.md" % date)
    L = ["# 板块美女度 × 周线信号 %s" % date, "",
         "> 三层：周线波段买点(准入) → 周线底分型(定仓位档) → 板块美女度(定批数)。"
         "板块数据=%s 截面，涨停池=%s。" % (bj_now().strftime("%Y-%m-%d"), ztdate), "",
         "## 一、候选股决策表", "",
         "| 代码 | 周线信号 | 周线底分型 | 板块 | 美女度 | 最终建议 |",
         "|---|---|---|---|---|---|"]
    for r in rows:
        w = r["week"]
        sig = w.get("signal_date", "—")
        if w["state"] == "dead":
            sig += "（已转空）"
        elif w["state"] == "none":
            sig = "无"
        fr = {"fractal": "%s ✅%s" % (w.get("fractal_date", ""), w.get("kind", "")),
              "signal": "❌ 未成立", "dead": "—", "none": "—", "nodata": "—"}.get(w["state"], "—")
        L.append("| %s | %s | %s | %s | %.1f | **%s** |" % (
            r["code"], sig, fr, r["board"] or "未匹配", r["bscore"], r["advice"]))
    L += ["", "## 二、板块美女度 Top%d" % args.top, "",
          "| # | 板块 | 美女度 | 涨幅 | 涨停 | 扣分 |", "|---|---|---|---|---|---|"]
    for i, (sc, nm, det) in enumerate(ranked[:args.top], 1):
        L.append("| %d | %s | **%.1f** | %+.2f%% | %d | -%d |" % (i, nm, sc, det["chg"], det["zt"], det["pen"]))
    L += ["", "## 三、分层规则（本次新增）", "",
          "| 周线信号 | 周线底分型 | 板块美女度 | 建议 |", "|---|---|---|---|",
          "| 无 / 已转空 | — | — | 不做 |",
          "| 有 | ❌ 未成立 | — | **1批试仓**（底分型成立后再补） |",
          "| 有 | ✅ 成立 | ≥75 | 3批 |",
          "| 有 | ✅ 成立 | 60~74 | 2批 |",
          "| 有 | ✅ 成立 | 45~59 | 1批 |",
          "| 有 | ✅ 成立 | <45 | 不做 |"]
    open(out, "w").write("\n".join(L) + "\n")
    print("\n".join(L[:40]))
    print("saved:", out)


if __name__ == "__main__":
    main()
