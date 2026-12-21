#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全市场扫描：一统天下周线波段买点 → 周线底分型 → 板块美女度 → 建议批数
=====================================================================
用法：
  python3 plate_beauty_scan.py --limit 300                 # 先跑300只验证
  python3 plate_beauty_scan.py                             # 全市场（约5400只，4~6分钟）
  python3 plate_beauty_scan.py --offset 3000 --limit 1500   # 分段续跑
  python3 plate_beauty_scan.py --asof 2026-07-10            # 历史回放
  python3 plate_beauty_scan.py --mainboard                  # 只做主板的（60/00 开头）

流程：
  1) 新浪 hs_a 拉全市场列表（剔除北交所、ST）
  2) 腾讯 proxy 并发取周线 320 根 → 一统天下指标 → 最近13周内是否有波段买点
  3) 信号之后是否出现周线「高出」→ 转空则丢弃
  4) 有信号未转空 → 判断周线底分型（标准三K / 突破型）
  5) 查东财 F10 板块 → 板块美女度（复用 kpl_beauty）→ 给批数
  6) 输出 outputs/全市场一统扫描_{date}.md
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plate_beauty_kpl as K   # 复用板块打分与 F10/别名逻辑

SINA_UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"}
TX_UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}


def get_universe(mainboard_only=False):
    out, seen = [], set()
    for node in ("sh_a", "sz_a", "cyb", "kcb"):
        for page in range(1, 45):
            u = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                 "Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1&node=%s&symbol=&_s_r_a=page"
                 % (page, node))
            rows = None
            for _try in range(3):
                try:
                    rows = K.http_json(u, headers=SINA_UA, timeout=20)
                    break
                except Exception:
                    time.sleep(0.5 * (_try + 1))
            if rows is None:
                print("universe 分页失败(重试3次) node=%s page=%d" % (node, page), flush=True)
                break
            if not rows:
                break
            for r in rows:
                sym, nm = r.get("symbol", ""), r.get("name", "")
                if not sym or "ST" in nm or "退" in nm:
                    continue
                if sym in seen:
                    continue
                seen.add(sym)
                code = sym[2:]
                if mainboard_only and not (code.startswith("60") or code.startswith("00")):
                    continue
                out.append({"sym": sym, "code": code, "name": nm,
                            "nmc": float(r.get("nmc") or 0) / 10000})
            time.sleep(0.05)
    return out


HOSTS = ["proxy.finance.qq.com/ifzqgtimg", "web.ifzq.gtimg.cn", "ifzq.gtimg.cn"]
_HOST = {"cur": 0}
_BAR_DATES = []   # 各股最后一根K线日期，用来把报告日期绑到「数据日」而不是运行日（跨零点跑不错日期）


SINA_DAY = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
            "?symbol=%s&scale=240&ma=no&datalen=560")


def fetch_week_sina(sym):
    """腾讯被限流时的降级源：新浪日线(不复权)聚合周线"""
    import pandas as pd
    try:
        rows = K.http_json(SINA_DAY % sym, headers=SINA_UA, timeout=25)
    except Exception:
        return []
    if not rows:
        return []
    df = pd.DataFrame(rows)
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].astype(float)
    df.index = pd.to_datetime(df["day"])
    w = df.resample("W-FRI").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    return [[str(i.date()), r.open, r.close, r.high, r.low] for i, r in w.iterrows()]


def fetch_week(sym):
    """多域名轮换：某个域名被限流(HTTPError)就切下一个"""
    for _ in range(3):
        host = HOSTS[_HOST["cur"] % len(HOSTS)]
        u = ("https://%s/appstock/app/fqkline/get?param=%s,week,,,320,qfq" % (host, sym))
        try:
            d = K.http_json(u, headers=TX_UA)["data"][sym]
            k = d.get("qfqweek") or d.get("week") or []
            if k:
                return k
        except Exception:
            _HOST["cur"] += 1          # 换域名
            time.sleep(0.15)
    return fetch_week_sina(sym)        # 腾讯全挂 → 新浪降级


def fetch_day_sina(sym):
    import pandas as pd
    try:
        rows = K.http_json(SINA_DAY % sym, headers=SINA_UA, timeout=25)
    except Exception:
        return []
    if not rows:
        return []
    df = pd.DataFrame(rows)
    for c in ["open", "high", "low", "close"]:
        df[c] = df[c].astype(float)
    df.index = pd.to_datetime(df["day"])
    return [[str(i.date()), r.open, r.close, r.high, r.low] for i, r in df.iterrows()]


def fetch_day_tx(sym):
    """日线 600 根前复权：多域名轮换（2026-12-15 实测 ifzq/web 会 WAF 501，proxy 可用）"""
    for _ in range(3):
        host = HOSTS[_HOST["cur"] % len(HOSTS)]
        u = ("https://%s/appstock/app/fqkline/get?param=%s,day,,,600,qfq" % (host, sym))
        try:
            d = K.http_json(u, headers=TX_UA)["data"][sym]
            k = d.get("qfqday") or d.get("day") or []
            if k:
                return k
        except Exception:
            _HOST["cur"] += 1
            time.sleep(0.15)
    return []


def analyze_day(item, asof_date=None, valid_bars=10):
    """日线指导周期扫描（对应 B 机器：日线→5分钟，3批=9万）"""
    import pandas as pd
    k = fetch_day_tx(item["sym"])
    if len(k) < 90:
        k = fetch_day_sina(item["sym"])
    if len(k) < 90:
        return None
    df = pd.DataFrame([{"date": r[0], "open": float(r[1]), "close": float(r[2]),
                        "high": float(r[3]), "low": float(r[4])} for r in k])
    df.index = pd.to_datetime(df.date)
    if asof_date is not None:
        df = df[df.index <= pd.Timestamp(asof_date)]
        if len(df) < 90:
            return None
    try:
        _BAR_DATES.append(str(df.index[-1].date()))
    except Exception:
        pass
    r = K.yt_compute(df)
    sig_idx = [i for i in range(len(df)) if r.boduandi.iloc[i] > 10]
    if not sig_idx:
        return None
    i0 = sig_idx[-1]
    bars_ago = len(df) - 1 - i0
    if bars_ago > valid_bars:
        return None
    for i in range(i0 + 1, len(df)):
        if r.gaochu.iloc[i] > 0:
            return None
    lo0 = float(df.low.iloc[i0])
    fractal, kind = None, ""
    for i in range(i0 + 2, len(df)):
        if i - 2 >= i0:
            a, b, c = df.iloc[i - 2], df.iloc[i - 1], df.iloc[i]
            if b.low <= a.low and b.low <= c.low and b.high <= a.high and b.high <= c.high:  # 缠论3K（2026-12-21 统一口径，与 yitong_midline_scan 一致）
                fractal, kind = str(df.index[i].date()), "标准"
                break
        if i - i0 >= 3:
            seg_low = float(df.low.iloc[i0 + 1:i].min())
            pre_high = float(df.high.iloc[i0 + 1:i].max())
            if seg_low >= lo0 and float(df.close.iloc[i]) > pre_high * 1.02:
                fractal, kind = str(df.index[i].date()), "突破型"
                break
    return {"code": item["code"], "name": item["name"], "nmc": item["nmc"],
            "signal": str(df.index[i0].date()), "weeks_ago": bars_ago,
            "fractal": fractal, "kind": kind, "close": float(df.close.iloc[-1])}


def analyze_one(item, asof_week_end=None):
    import pandas as pd
    k = fetch_week(item["sym"])
    if len(k) < 70:
        return None
    df = pd.DataFrame([{"date": r[0], "open": float(r[1]), "close": float(r[2]),
                        "high": float(r[3]), "low": float(r[4])} for r in k])
    df.index = pd.to_datetime(df.date)
    if asof_week_end is not None:
        df = df[df.index <= asof_week_end]
        if len(df) < 70:
            return None
    try:
        _BAR_DATES.append(str(df.index[-1].date()))
    except Exception:
        pass
    r = K.yt_compute(df)
    sig_idx = [i for i in range(len(df)) if r.boduandi.iloc[i] > 10]
    if not sig_idx:
        return None
    i0 = sig_idx[-1]
    weeks_ago = len(df) - 1 - i0
    if weeks_ago > 13:
        return None
    for i in range(i0 + 1, len(df)):
        if r.gaochu.iloc[i] > 0:
            return None                     # 已转空
    # 底分型
    lo0 = float(df.low.iloc[i0])
    fractal, kind = None, ""
    for i in range(i0 + 2, len(df)):
        if i - 2 >= i0:
            a, b, c = df.iloc[i - 2], df.iloc[i - 1], df.iloc[i]
            if b.low <= a.low and b.low <= c.low and b.high <= a.high and b.high <= c.high:  # 缠论3K（2026-12-21 统一口径，与 yitong_midline_scan 一致）
                fractal, kind = str(df.index[i].date()), "标准"
                break
        if i - i0 >= 3:
            seg_low = float(df.low.iloc[i0 + 1:i].min())
            pre_high = float(df.high.iloc[i0 + 1:i].max())
            if seg_low >= lo0 and float(df.close.iloc[i]) > pre_high * 1.02:
                fractal, kind = str(df.index[i].date()), "突破型"
                break
    return {"code": item["code"], "name": item["name"], "nmc": item["nmc"],
            "signal": str(df.index[i0].date()), "weeks_ago": weeks_ago,
            "fractal": fractal, "kind": kind,
            "close": float(df.close.iloc[-1])}


def _save_db(dbp, hits):
    try:
        os.makedirs(os.path.dirname(dbp) or "outputs", exist_ok=True)
        m = {}
        if os.path.exists(dbp):
            for x in json.load(open(dbp)):
                m[x["code"]] = x
        for h in hits:
            m[h["code"]] = h
        json.dump(list(m.values()), open(dbp, "w"), ensure_ascii=False)
    except Exception:
        pass


def _write_summary(hits, ranked, date, tag, n_uni, outdir):
    """推送摘要（PushPlus 有 2 万字上限，完整名单 1000+ 行放不下 → 单独出一份精简版）"""
    nb = {}
    for h in hits:
        nb[h.get("batches", 0)] = nb.get(h.get("batches", 0), 0) + 1
    utag = "日" if tag == "日线" else "周"
    S = ["# 板块美女度·%s扫描 %s（摘要）" % (tag, date), "",
         "> 覆盖 %d 只 ｜ 命中未转空 %d 只 ｜ 3批 %d ｜ 2批 %d ｜ 1批 %d ｜ 不做 %d" % (
             n_uni or 5032, len(hits), nb.get(3, 0), nb.get(2, 0), nb.get(1, 0), nb.get(0, 0)),
         "", "## 3批 / 2批名单（底分型成立 + 板块美女度≥60，最多列 40 只）", "",
         "| 代码 | 名称 | 信号%s | 距今 | %s底分型 | 板块 | 美女度 | 现价 | 建议 |" % (utag, tag),
         "|---|---|---|---|---|---|---|---|---|"]
    top = [h for h in hits if h.get("batches", 0) >= 2][:40]
    for h in top:
        fr = ("%s %s" % (h.get("fractal"), h.get("kind", ""))) if h.get("fractal") else "未成立"
        S.append("| %s | %s | %s | %d%s | %s | %s | %.1f | %.2f | **%s** |" % (
            h["code"], h["name"], h.get("signal", ""), h.get("weeks_ago", 0), utag, fr,
            h.get("board") or "—", h.get("bscore", 0.0), h.get("close", 0.0), h.get("advice", "")))
    S += ["", "## 板块美女度 Top10", "", "| # | 板块 | 美女度 |", "|---|---|---|"]
    for i, (sc, nm) in enumerate(ranked[:10], 1):
        S.append("| %d | %s | %.1f |" % (i, nm, sc))
    S += ["", "完整名单（%d 只）见知识库「报告/全盘量化」《全市场一统扫描_%s_%s.md》。" % (len(hits), tag, date)]
    txt = "\n".join(S) + "\n"
    try:
        from md_hl import hl_prices_in_md as _hlmd
        txt = _hlmd(txt)
    except Exception:
        pass
    smd = os.path.join(outdir, "全市场一统扫描_%s_%s_摘要.md" % (tag, date))
    open(smd, "w", encoding="utf-8").write(txt)
    print("saved:", smd, len(txt))


def _report(hits, args, n_uni):
    import os
    # 板块美女度
    kpl = K.fetch_kpl()
    kpl_names = {b["name"] for b in kpl}
    zt, ztdate = K.fetch_zt_auto()
    zt = K.build_zt_map(zt, kpl_names)
    ctx = {"rc": K.pct_rank([b["chg"] for b in kpl]),
           "rf": K.pct_rank([b["big300"] / b["amt"] if b["amt"] else 0 for b in kpl]),
           "rs": K.pct_rank([b["strength"] for b in kpl]),
           "ra": K.pct_rank([b["amt"] for b in kpl]), "zt": zt}
    bmap = {b["name"]: b for b in kpl}
    ranked = []
    for b in kpl:
        sc, _ = K.score_board(b, ctx)
        ranked.append((round(sc, 1), b["name"]))
    ranked.sort(reverse=True)

    unit = 3 if args.period == "day" else 5      # 日线=B机器每批3万(上限9万)，周线=A机器每批5万(上限15万)
    for h in hits:
        if not h.get("fractal"):
            h["board"], h["bscore"] = None, 0.0
            h["advice"], h["batches"] = ("1批试仓（日线底分型未成立）" if args.period == "day"
                                         else "1批试仓（周线底分型未成立）"), 1
            continue
        tags = K.fetch_boards(h["code"])
        bn = K.match_board(tags, kpl_names)
        h["board"] = bn
        h["bscore"] = round(K.score_board(bmap[bn], ctx)[0], 1) if bn else 0.0
        h["advice"], h["batches"] = K.decide({"state": "fractal"}, h["bscore"])
        wa = h.get("weeks_ago", 0)
        if args.period == "day" and wa > 6 and h["batches"] > 1:
            h["batches"] = 1
            h["advice"] = "1批试仓（信号已 %d 日，位置偏高）" % wa
        if wa > 8 and h["batches"] > 1:      # 信号偏旧，降为1批，避免追高
            h["batches"] = 1
            h["advice"] = "1批试仓（信号已 %d 周，位置偏高）" % wa
        time.sleep(0.08)

    for h in hits:      # 按周期换算金额文案
        n = h["batches"]
        if n > 0:
            h["advice"] = "%d批（%d万）" % (n, n * unit) if n > 1 else "1批（%d万）" % unit
    hits.sort(key=lambda x: (-x["batches"], -x["bscore"]))
    os.makedirs(args.outdir, exist_ok=True)
    date = args.asof or getattr(args, "data_date", "") or K.bj_now().strftime("%Y-%m-%d")
    tag = "日线" if args.period == "day" else "周线"
    utag = "日" if args.period == "day" else "周"
    maxago = "10日" if args.period == "day" else "13周"
    md = os.path.join(args.outdir, "全市场一统扫描_%s_%s.md" % (tag, date))
    L = ["# 全市场一统天下扫描（%s指导）%s" % (tag, date), "",
         "> 覆盖 %d 只（%s），命中「%s波段买点未转空」%d 只（信号距今≤%s）。板块数据=%s，涨停池=%s。" % (
             n_uni or 5032, "主板" if args.mainboard else "全A剔北交所/ST", tag, len(hits), maxago,
             K.bj_now().strftime("%Y-%m-%d"), ztdate), "",
         "## 一、可执行名单（按建议批数排序）", "",
         "| 代码 | 名称 | 信号%s | 距今 | %s底分型 | 板块 | 美女度 | 现价 | 建议 |" % (utag, tag),
         "|---|---|---|---|---|---|---|---|---|"]
    for h in hits:
        fr = ("%s✅%s" % (h["fractal"], h["kind"])) if h["fractal"] else "❌未成立"
        L.append("| %s | %s | %s | %d%s | %s | %s | %.1f | %.2f | **%s** |" % (
            h["code"], h["name"], h["signal"], h.get("weeks_ago", 0), utag, fr, h["board"] or "—",
            h["bscore"], h["close"], h["advice"]))
    L += ["", "## 二、板块美女度 Top15", "", "| # | 板块 | 美女度 |", "|---|---|---|"]
    for i, (sc, nm) in enumerate(ranked[:15], 1):
        L.append("| %d | %s | %.1f |" % (i, nm, sc))
    _md_txt = "\n".join(L) + "\n"
    try:
        from md_hl import hl_prices_in_md as _hlmd
        _md_txt = _hlmd(_md_txt)
    except Exception:
        pass
    open(md, "w").write(_md_txt)
    json.dump(hits, open(os.path.join(args.outdir, "全市场一统扫描_%s_%s.json" % (tag, date)), "w"),
              ensure_ascii=False, indent=1)
    print(open(md).read()[:1500])
    print("saved:", md)
    try:
        _write_summary(hits, ranked, date, tag, n_uni, args.outdir)
    except Exception as e:
        print("摘要生成失败(非致命):", e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--asof", default="")
    ap.add_argument("--mainboard", action="store_true")
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--period", default="week", choices=["week", "day"], help="指导周期")
    ap.add_argument("--min-nmc", type=float, default=0, help="流通市值下限(亿)")
    ap.add_argument("--db", default="outputs/scan_hits_db.json", help="分段扫描时累积命中的文件")
    ap.add_argument("--report-only", action="store_true", help="只用已累积的 db 出报告")
    args = ap.parse_args()

    import pandas as pd
    awe = None
    if args.asof:
        t = pd.Timestamp(args.asof)
        awe = t + pd.Timedelta(days=(4 - t.weekday()))

    dbp = args.db
    if os.path.exists(dbp):
        old = json.load(open(dbp))
    else:
        old = []

    if args.report_only:
        hits = old
        print("从 db 读取命中", len(hits))
        return _report(hits, args, 0)
    uni = get_universe(args.mainboard)
    print("universe", len(uni))
    if args.min_nmc > 0:
        uni = [x for x in uni if x["nmc"] >= args.min_nmc]
        print("min_nmc>=%g -> %d 只" % (args.min_nmc, len(uni)))
    if args.offset:
        uni = uni[args.offset:]
    if args.limit:
        uni = uni[:args.limit]

    hits, done = [], 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        fn = (lambda it: analyze_one(it, awe)) if args.period == "week" else (lambda it: analyze_day(it, args.asof or None))
        futs = {ex.submit(fn, it): it for it in uni}
        for f in as_completed(futs):
            done += 1
            try:
                r = f.result()
            except Exception:
                r = None
            if r:
                hits.append(r)
            if done % 200 == 0:
                print("  %d/%d 命中%d  %.0fs" % (done, len(uni), len(hits), time.time() - t0))
                _save_db(dbp, hits)      # 增量落盘，防超时丢结果

    print("扫描完成 %d 只，有信号未转空 %d 只，用时 %.0fs" % (len(uni), len(hits), time.time() - t0))
    try:
        from collections import Counter as _C
        if _BAR_DATES:
            args.data_date = _C(_BAR_DATES).most_common(1)[0][0]
            print("数据日(bar_date)", args.data_date)
    except Exception:
        pass
    # 累积进 db（按 code 去重，保留最新）
    if args.asof:
        dbp = args.db.replace(".json", "_%s.json" % args.asof)
        old = json.load(open(dbp)) if os.path.exists(dbp) else []
    m = {x["code"]: x for x in old}
    for h in hits:
        m[h["code"]] = h
    os.makedirs(os.path.dirname(dbp) or "outputs", exist_ok=True)
    json.dump(list(m.values()), open(dbp, "w"), ensure_ascii=False, indent=1)
    print("db 累积", len(m), "->", dbp)

    return _report(hits, args, len(uni))



if __name__ == "__main__":
    main()
