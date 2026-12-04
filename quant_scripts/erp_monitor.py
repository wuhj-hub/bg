#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""erp_monitor.py —— 股债性价比 ERP（1/PE − 10年国债收益率）
======================================================================
口径（吸收自「西湖区的孩纸·几个数据对照」2026-11-26 图中的「股债性价比 ERP / 距经验值6%」）：
    ERP = 100 / PE_TTM − r10（单位：百分点%，越大＝股票相对债券越便宜）

  PE 两套（同日同源，一次取全市场后本地算）：
    · pe300  = 当日总市值前 300 只（≈沪深300 近似，与原文口径最接近，主口径）
    · pe_all = 沪深 A 全样本（含北交所剔除，正 PE 市值加权）
    加权方式：PE = Σ市值 / Σ(市值/PE_TTM)，仅纳入 PE>0 的样本（亏损股不进分母，避免 PE 失真）
  r10 = 10 年期国债到期收益率（东财中美国债收益率报表，字段 EMM00166466，2002 年起日频）

数据源：
  国债 https://datacenter-web.eastmoney.com  reportName=RPTA_WEB_TREASURYYIELD
  估值 https://datacenter-web.eastmoney.com  reportName=RPT_VALUEANALYSIS_DET（支持按 TRADE_DATE 查历史）

产物：
  outputs/erp_history.json   {date: {pe300, pe_all, r10, erp300, erp_all}}
  outputs/erp_latest.json    {date, pe300, r10, erp300, pct_rank, level, ...}
检查点：data/.erp/{date}.json 逐日缓存，可断点续跑

用法：
  python3 quant_scripts/erp_monitor.py                      # 只算最新交易日
  python3 quant_scripts/erp_monitor.py --backfill-months 132 # 回补 11 年月频（120 个月末 + 当日）
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120",
      "Referer": "https://data.eastmoney.com/"}
DC = "https://datacenter-web.eastmoney.com/api/data/v1/get"
R10_FIELD = "EMM00166466"      # 10 年期国债到期收益率（已与 2018-06 3.55% / 2025-01 1.65% 实测对齐）
TOP_N = 300


def _get(url, retries=3, timeout=60):
    for i in range(retries):
        try:
            return json.loads(urllib.request.urlopen(
                urllib.request.Request(url, headers=UA), timeout=timeout).read().decode("utf-8", "ignore"))
        except Exception:
            time.sleep(1.0 + i)
    return {}


def _dc(report, page=1, size=5000, filt=None, sort=None):
    q = [f"reportName={report}", "columns=ALL", "source=WEB", "client=WEB",
         f"pageNumber={page}", f"pageSize={size}"]
    if filt:
        q.append("filter=" + urllib.parse.quote(filt))
    if sort:
        q.append("sortColumns=" + sort[0] + "&sortTypes=" + str(sort[1]))
    return _get(DC + "?" + "&".join(q))


def fetch_r10():
    """全量 10 年国债收益率 → {date: r10%}（升序）。"""
    out, page = {}, 1
    while True:
        j = _dc("RPTA_WEB_TREASURYYIELD", page=page, size=5000, sort=("SOLAR_DATE", -1))
        r = j.get("result") or {}
        d = r.get("data") or []
        for row in d:
            v = row.get(R10_FIELD)
            if v is None:
                continue
            out[str(row["SOLAR_DATE"])[:10]] = round(float(v), 4)
        if not d or page >= int(r.get("pages") or 1):
            break
        page += 1
    return out


def latest_trade_date(r10map):
    """估值报表不支持按日期排序 → 从国债最新日起向前试探（≤6 个交易日），返回第一个有估值的日期。"""
    ks = sorted(r10map)[-8:]
    for d in reversed(ks):
        cp = os.path.join("data/.erp", f"{d}.json")
        if os.path.exists(cp):
            return d
        if valuation_day(d):
            return d
    return None


def valuation_day(dstr):
    """取某交易日全市场估值 → 汇总 PE（全A / 前300）。"""
    rows, page = [], 1
    while True:
        j = _dc("RPT_VALUEANALYSIS_DET", page=page, size=5000, filt=f"(TRADE_DATE='{dstr}')")
        r = j.get("result") or {}
        d = r.get("data") or []
        rows += d
        if not d or page >= int(r.get("pages") or 1):
            break
        page += 1
    mkt = []
    for x in rows:
        su = str(x.get("SECUCODE") or "")
        if not (su.endswith(".SH") or su.endswith(".SZ")):
            continue                      # 剔除北交所，保持沪深A口径
        mc, pe = x.get("TOTAL_MARKET_CAP"), x.get("PE_TTM")
        if not mc or pe is None:
            continue
        mkt.append((float(mc), float(pe)))
    if not mkt:
        return None

    def wpe(lst):
        pos = [(mc, pe) for mc, pe in lst if pe > 0]
        if not pos:
            return None
        m = sum(mc for mc, _ in pos)
        np_ = sum(mc / pe for mc, pe in pos)
        return round(m / np_, 2) if np_ > 0 else None

    mkt.sort(key=lambda t: -t[0])
    return {"pe_all": wpe(mkt), "pe300": wpe(mkt[:TOP_N]), "n": len(mkt)}


def day_record(dstr, cache_dir, r10map):
    """单日记录（带缓存）。"""
    cp = os.path.join(cache_dir, f"{dstr}.json")
    rec = None
    if os.path.exists(cp):
        try:
            rec = json.load(open(cp, encoding="utf-8"))
        except Exception:
            rec = None
    if rec is None:
        v = valuation_day(dstr)
        if not v:
            return None
        r10 = None
        ds = [d for d in r10map if d <= dstr]
        if ds:
            r10 = r10map[max(ds)]
        rec = {"date": dstr, "pe_all": v["pe_all"], "pe300": v["pe300"], "r10": r10, "n": v["n"]}
        rec["erp_all"] = round(100 / rec["pe_all"] - r10, 2) if rec["pe_all"] and r10 is not None else None
        rec["erp300"] = round(100 / rec["pe300"] - r10, 2) if rec["pe300"] and r10 is not None else None
        open(cp, "w", encoding="utf-8").write(json.dumps(rec, ensure_ascii=False))
    return rec


def level_of(erp):
    if erp is None:
        return "—"
    if erp >= 6:
        return "🔥 极高（股优于债，≥6% 经验阈值）"
    if erp >= 5:
        return "🟠 偏高（5%~6%）"
    if erp >= 4:
        return "⚪ 中性偏高（4%~5%）"
    if erp >= 3:
        return "⚪ 中性（3%~4%）"
    return "❄️ 偏低（<3%，债优于股）"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="指定交易日 YYYY-MM-DD（默认取最新）")
    ap.add_argument("--backfill-months", type=int, default=0, help="回补最近 N 个月末（0=仅当日）")
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--cache-dir", default="data/.erp")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    os.makedirs(a.cache_dir, exist_ok=True)
    os.makedirs(a.outdir, exist_ok=True)

    r10map = fetch_r10()
    print(f"[INFO] 10Y国债 {len(r10map)} 个交易日（{min(r10map) if r10map else '-'}~{max(r10map) if r10map else '-'}）", flush=True)
    tgt = a.date or latest_trade_date(r10map)
    print(f"[INFO] 目标交易日 {tgt}", flush=True)

    dates = [tgt]
    if a.backfill_months > 0:
        # 用国债日历取每月最后一个交易日
        ks = sorted(r10map)
        bymon = {}
        for d in ks:
            bymon[d[:7]] = d
        months = sorted(bymon)[-a.backfill_months:]
        # 仅保留 ≤ 目标日的月末
        dates = sorted({bymon[m] for m in months if bymon[m] <= tgt} | {tgt})

    hp = os.path.join(a.outdir, "erp_history.json")
    hist = {}
    if os.path.exists(hp):
        try:
            hist = json.load(open(hp, encoding="utf-8"))
        except Exception:
            hist = {}
    _ks = sorted(r10map)
    _idx = {d: i for i, d in enumerate(_ks)}

    def _with_fallback(d):
        """当月末无估值数据（节假日/数据缺失）时，向前退最多 3 个交易日。"""
        i = _idx.get(d)
        cand = [d] + ([_ks[i - k] for k in (1, 2, 3) if i is not None and i - k >= 0] if i is not None else [])
        for c in cand:
            if c in hist:
                return None
            rec = day_record(c, a.cache_dir, r10map)
            if rec:
                return rec
        return None

    todo = [d for d in dates if d not in hist]
    print(f"[INFO] 需取 {len(todo)} 个交易日（已有 {len(hist)}）", flush=True)
    t0 = time.time()
    with ThreadPoolExecutor(a.workers) as ex:
        for i, rec in enumerate(ex.map(_with_fallback, todo), 1):
            if rec:
                hist[rec["date"]] = {k: rec[k] for k in ("pe_all", "pe300", "r10", "erp_all", "erp300")}
            if i % 20 == 0:
                print(f"[{i}/{len(todo)}] {round(time.time()-t0)}s", flush=True)
    hist = {k: hist[k] for k in sorted(hist)}
    open(hp, "w", encoding="utf-8").write(json.dumps(hist, ensure_ascii=False, indent=0))

    cur = hist.get(tgt) or (hist[max(hist)] if hist else None)
    if not cur:
        print("[ERR] 无法取得当日估值", file=sys.stderr)
        sys.exit(1)
    ks = sorted(hist)
    pr = {}
    for f in ("erp300", "erp_all", "pe300", "r10"):
        vals = [hist[d][f] for d in ks if hist[d].get(f) is not None]
        v = cur.get(f)
        if vals and v is not None:
            pr[f] = round(sum(1 for x in vals if x <= v) / len(vals) * 100, 1)
    latest = {"date": tgt, "pe300": cur["pe300"], "pe_all": cur["pe_all"], "r10": cur["r10"],
              "erp300": cur["erp300"], "erp_all": cur["erp_all"],
              "pct_rank": pr, "level": level_of(cur["erp300"]),
              "series_n": len(ks), "span": f"{ks[0]}~{ks[-1]}" if ks else "",
              "gap_to_6": round(6 - cur["erp300"], 2) if cur["erp300"] is not None else None}
    open(os.path.join(a.outdir, "erp_latest.json"), "w", encoding="utf-8").write(
        json.dumps(latest, ensure_ascii=False, indent=1))
    print(f"[OK] {tgt} PE300={cur['pe300']} 全A={cur['pe_all']} r10={cur['r10']}% "
          f"ERP={cur['erp300']}% 分位={pr.get('erp300')}% 距6%={latest['gap_to_6']}pp", flush=True)


if __name__ == "__main__":
    main()
