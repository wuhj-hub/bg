#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""入牛时点 × 领先结构 融合扫描（CI 版，自包含取数）

表一：32 大类行业 —— 行业状态/入牛月、成分/已入牛/占比、分型、领先个股（入牛月·市值·现价<15标红）
表二：细分行业领先候选（128 类）
表三：入牛个股事件清单（含相对行业标签）

用法：
  python3 quant_scripts/lead_merged.py --fetch --cache .cache/lead     # 抓取+计算（约25分钟）
  python3 quant_scripts/lead_merged.py --cache .cache/lead              # 用缓存计算（约2分钟）
"""
import json, os, re, sys, time, pickle, argparse, subprocess
import numpy as np
import pandas as pd

try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:
    def _hlmd(x):
        return x

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
# 2026-12-28：同花顺 all.js 已要求 Referer（否则 403）；且对 GitHub runner IP 封禁 → 需腾讯/新浪兜底
THS_HEADERS = ["Referer: https://stockpage.10jqka.com.cn/"]
STAT = {"t0": time.time(), "budget": 2400}


def over_budget():
    return STAT["budget"] > 0 and (time.time() - STAT["t0"]) > STAT["budget"]


def curl(url, timeout=45, headers=None):
    for i in range(4):
        try:
            cmd = ["curl", "-s", "--max-time", str(timeout), "-A", UA]
            for h in (headers or []):
                cmd += ["-H", h]
            r = subprocess.run(cmd + [url], capture_output=True, text=True)
            if r.stdout and "quotebridge" in r.stdout:
                return r.stdout.strip()
        except Exception:
            pass
        time.sleep(0.6 + 1.0 * i)
    return ""


def parse_ths(txt):
    m = re.search(r"\((\{.*\})\)\s*;?\s*$", txt, re.S)
    if not m:
        return []
    j = json.loads(m.group(1))
    pf = float(j.get("priceFactor", 100) or 100)
    p = [float(x) / pf for x in j["price"].split(",") if x != ""]
    dates = [x for x in j["dates"].split(",") if x]
    sy = j.get("sortYear", [])
    n = min(len(p) // 4, len(dates))
    full, yi, cnt = [], 0, 0
    for k in range(n):
        while yi < len(sy) and cnt >= int(sy[yi][1]):
            yi += 1
            cnt = 0
        if yi >= len(sy):
            break
        full.append(f"{int(sy[yi][0])}-{dates[k][:2]}-{dates[k][2:]}")
        cnt += 1
    out = []
    for k in range(min(n, len(full))):
        lo = p[4 * k]
        out.append((full[k], lo + p[4 * k + 3]))
    return out


def fetch_one_sina(code, datalen=1500):
    """兜底：新浪日线（1500 根 ≈ 6 年 / 74 个月 ≥ 本脚本 60 个月下限），不复权。"""
    sym = ("sh" if code[0] in "69" else "sz") + code
    url = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
           "?symbol=%s&scale=240&ma=no&datalen=%d" % (sym, datalen))
    for i in range(2):
        try:
            r = subprocess.run(["curl", "-s", "--max-time", "30", "-A", UA,
                                "-H", "Referer: https://finance.sina.com.cn", url],
                               capture_output=True, text=True)
            t = (r.stdout or "").strip()
            if t.startswith("["):
                arr = json.loads(t)
                if arr:
                    STAT["sina"] = STAT.get("sina", 0) + 1
                    return [(x["day"], float(x["close"])) for x in arr if x.get("close")]
        except Exception:
            pass
        time.sleep(0.5 + i)
    return None


def fetch_one(code):
    if over_budget():
        return code, None
    txt = curl(f"https://d.10jqka.com.cn/v6/line/hs_{code}/02/all.js", headers=THS_HEADERS)
    if txt:
        try:
            v = parse_ths(txt)
            if v:
                return code, v
        except Exception:
            pass
    v = fetch_one_sina(code, 1500) or fetch_one_sina(code, 1023)
    return code, v


def do_fetch(codes, cache):
    from concurrent.futures import ThreadPoolExecutor, as_completed
    print(f"抓取 {len(codes)} 只 ...", flush=True)
    res, fail = {}, []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=14) as ex:
        futs = {ex.submit(fetch_one, c): c for c in codes}
        done = 0
        for fu in as_completed(futs):
            c, v = fu.result()
            done += 1
            if v:
                res[c] = v
            else:
                fail.append(c)
            if done % 400 == 0:
                print(f"  {done}/{len(codes)} ok={len(res)} {time.time()-t0:.0f}s", flush=True)
                pickle.dump(res, open(os.path.join(cache, "pkl_tmp.pkl"), "wb"))
    if fail and not over_budget():
        with ThreadPoolExecutor(max_workers=4) as ex:
            for fu in as_completed([ex.submit(fetch_one, c) for c in fail]):
                c, v = fu.result()
                if v:
                    res[c] = v
    if len(codes) >= 100 and len(res) < len(codes) * 0.4:
        print(f"::error:: 领先结构取数有效样本过少 {len(res)}/{len(codes)}（源被封/限流），放弃写入", flush=True)
        raise SystemExit(1)
    tmp = os.path.join(cache, "daily_close.tmp")
    pickle.dump(res, open(tmp, "wb"))
    os.replace(tmp, os.path.join(cache, "daily_close.pkl"))
    print(f"完成 {len(res)}/{len(codes)} {time.time()-t0:.0f}s", flush=True)
    return res


def load_cache(cache):
    fp = os.path.join(cache, "daily_close.pkl")
    if os.path.exists(fp):
        try:
            return pickle.load(open(fp, "rb"))
        except Exception:
            pass
    d = {}
    for f in sorted(os.listdir(cache)):
        if f.startswith("part_") and f.endswith(".pkl"):
            d.update(pickle.load(open(os.path.join(cache, f), "rb")))
    return d


def ema(s, n):
    a = 2.0 / (n + 1)
    o = np.empty(len(s))
    p = s[0]
    o[0] = p
    for i in range(1, len(s)):
        p = p + a * (s[i] - p)
        o[i] = p
    return o


def bull_series(C):
    C = np.asarray(C, float)
    n = len(C)
    out = np.zeros(n, bool)
    if n < 8:
        return out
    mas = {k: pd.Series(C).rolling(k).mean().values for k in (5, 10, 20, 30)}
    dif = ema(C, 10) - ema(C, 22)
    for i in range(1, n):
        u = []
        for k in (5, 10, 20, 30):
            a, b = mas[k][i], mas[k][i - 1]
            u.append(True if (np.isnan(a) or np.isnan(b)) else bool(a > b))
        u.append(bool(dif[i] > dif[i - 1]))
        out[i] = all(u)
    return out


def hl(v):
    if v is None:
        return "—"
    t = f"{v:.2f}" if v >= 1 else f"{v:.3f}"
    if v < 15:
        return f"🔴**{t}**"          # 2026-12-28：统一 md_hl 样式（KB 不渲染 <span>）
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--cache", default=os.path.join(ROOT, ".cache/lead"))
    ap.add_argument("--ind32", default=os.path.join(ROOT, "quant_scripts/sw_l1_industry.json"))
    ap.add_argument("--ind128", default=os.path.join(ROOT, "quant_scripts/em_industry.json"))
    ap.add_argument("--months", type=int, default=6)
    ap.add_argument("--outdir", default=os.path.join(ROOT, "outputs"))
    ap.add_argument("--mode", default="daily", choices=["daily", "monthend"], help="monthend=只用已收完的月（月末正式版）")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--budget", type=int, default=2400, help="取数软预算(秒)，超时跳过剩余，用已取到的出报告")
    a = ap.parse_args()
    STAT["budget"] = a.budget
    STAT["t0"] = time.time()
    os.makedirs(a.cache, exist_ok=True)
    os.makedirs(a.outdir, exist_ok=True)

    I32 = json.load(open(a.ind32))
    E128 = json.load(open(a.ind128))["stocks"]
    NM = {c: v["name"] for c, v in E128.items()}
    print(f"32大类 {len(I32)} 只 / 细分 {len(E128)} 只")

    if a.fetch:
        codes = [c for c, v in E128.items() if v.get("ind") and v["ind"] != "-"]
        stocks = do_fetch(codes, a.cache)
    else:
        stocks = load_cache(a.cache)
    print("个股", len(stocks))
    if not stocks:
        raise SystemExit("无数据")

    # 行情（市值/现价）
    prices = {}
    codes = list(stocks)
    for i in range(0, len(codes), 60):
        q = ",".join(("sh" if c[0] in "69" else "sz") + c for c in codes[i:i + 60])
        try:
            o = subprocess.run(["curl", "-s", "--max-time", "20", "-A", UA, "https://qt.gtimg.cn/q=" + q],
                               capture_output=True).stdout.decode("gbk", "ignore")
        except Exception:
            continue
        for line in o.split("\n"):
            if '="' not in line:
                continue
            try:
                k = line.split("=")[0].strip().split("_")[-1][2:]
                f = line.split('="')[1].split("~")
                prices[k] = dict(price=float(f[3]), mcap=float(f[45]) if f[45] else 0)
            except Exception:
                pass
        time.sleep(0.06)

    mr = []
    for c, days in stocks.items():
        if not days:
            continue
        m = {}
        for d, v in days:
            m[d[:7]] = v
        for y, v in m.items():
            mr.append((c, y, v))
    piv = pd.DataFrame(mr, columns=["code", "ym", "close"]).pivot_table(index="ym", columns="code", values="close")
    cur = list(piv.index)[-1]
    _suffix = ""
    if a.mode == "monthend":
        # 判断最后一个月是否已收完（最后数据日 == 该月最后一个交易日）
        _last_date = None
        for _c, _days in stocks.items():
            if _days and _days[-1][0][:7] == cur and (_last_date is None or _days[-1][0] > _last_date):
                _last_date = _days[-1][0]
        _complete = False
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from trade_day_check import judge as _judge
            from datetime import date as _date
            import calendar
            _y, _m = int(cur[:4]), int(cur[5:7])
            _last_td = max(d for d in (f"{_y}-{_m:02d}-{dd:02d}" for dd in range(1, calendar.monthrange(_y, _m)[1] + 1)) if _judge(_date.fromisoformat(d)))
            _complete = (_last_date is not None and _last_date >= _last_td)
        except Exception as e:
            print("交易日历判断失败，按月内是否含最后一日保守判断", e)
            _complete = bool(_last_date and _last_date[8:10] >= "25")
        if not _complete:
            piv = piv.iloc[:-1]
            cur = list(piv.index)[-1]
        _suffix = "_正式"
        print(f"[monthend] 数据月 {cur}（已收完={_complete}）")
    ret = piv.pct_change(fill_method=None)

    S = {}
    for c in piv.columns:
        s = piv[c].dropna()
        if len(s) < 40:
            continue
        S[c] = pd.Series(bull_series(s.values), index=s.index)

    def ind_block(cs, name):
        cs = [c for c in cs if c in S]
        if len(cs) < 5:
            return None
        idx = (1 + ret[cs].mean(axis=1).fillna(0.0)).cumprod() * 1000
        idx = idx.dropna()
        if len(idx) < 60:
            return None
        b = bull_series(idx.values)
        ev = [m for i, m in enumerate(idx.index) if b[i] and (i == 0 or not b[i - 1])]
        bulls = []
        for c in cs:
            if cur in S[c].index and bool(S[c].loc[cur]):
                h = S[c].loc[:cur]
                ch = h[h & (~h.shift(1, fill_value=False))]
                bulls.append(dict(code=c, name=(NM.get(c) or ""), mcap=prices.get(c, {}).get("mcap") or 0,
                                  price=prices.get(c, {}).get("price"),
                                  since=(ch.index[-1] if len(ch) else h.index[0])))
        bulls.sort(key=lambda x: -x["mcap"])
        tot = sum((prices.get(c, {}).get("mcap") or 0) for c in cs) or 1
        share = 100.0 * sum(x["mcap"] for x in bulls[:3]) / tot
        typ = "扩散型" if (len(bulls) >= 3 and share < 50) else ("单极型" if share >= 60 else "混合型")
        return dict(ind=name, n=len(cs), nb=len(bulls), pct=round(100.0 * len(bulls) / len(cs), 1),
                    bull=bool(b[-1]), last=(ev[-1] if ev else None), typ=typ, share=round(share, 1),
                    bulls=bulls, m1=round((idx.iloc[-1] / idx.iloc[-2] - 1) * 100, 2),
                    m3=round((idx.iloc[-1] / idx.iloc[-4] - 1) * 100, 2) if len(idx) > 3 else None)

    ic32 = {}
    for c, i in I32.items():
        if isinstance(i, str) and i and i != "-":
            ic32.setdefault(i, []).append(c)
    R32 = [x for x in (ind_block(cs, k) for k, cs in ic32.items()) if x]
    R32.sort(key=lambda x: (x["bull"], -x["pct"]))

    ic128 = {}
    for c, v in E128.items():
        if v.get("ind") and v["ind"] != "-":
            ic128.setdefault(v["ind"], []).append(c)
    ALL128 = [x for x in (ind_block(cs, k) for k, cs in ic128.items()) if x]
    ST128 = {x["ind"]: (x["bull"], x["last"]) for x in ALL128}
    R128 = [x for x in ALL128 if not x["bull"] and x["nb"] >= 2 and x["pct"] >= 10]
    R128.sort(key=lambda x: (-{"扩散型": 2, "混合型": 1, "单极型": 0}[x["typ"]], -x["pct"]))

    L = [f"# 入牛时点 × 领先结构 融合扫描 · {cur}{'（月末正式版）' if a.mode=='monthend' else ''}\n",
         "- 行业口径：表一 = 32 大类（申万一级），表二 = 128 细分（东财）；成分等权合成指数",
         "- 入牛 = 月线 MA5/10/20/30 向上 + DIF(EMA10−EMA22) 向上；「领先个股」= 当前已入牛的成分股",
         "- 分型：扩散型（≥3 只且入牛前3市值占行业<50%）/ 混合型 / 单极型（前3≥60%，多为大票独立行情）",
         "- 括号内为「本轮入牛月 · 总市值 · 现价」，**现价 <15 元标红加粗**\n"]
    if STAT.get("sina", 0) > 0.3 * max(1, len(stocks)):
        L.insert(5, "- ⚠️ 数据源降级：%d/%d 只走新浪兜底（**不复权**，约 75 个月历史），入牛月可能比全历史口径偏晚\n"
                 % (STAT["sina"], len(stocks)))
    L += [
         "## 表一 · 32 大类行业 × 领先个股\n",
         "| 行业 | 行业状态 | 行业入牛月 | 成分 | 已入牛 | 占比 | 分型 | 领先个股（入牛月·市值·现价） | 近1月% | 近3月% |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in R32:
        bulls = "、".join(f"{x['name']}({x['since']}·{int(x['mcap'])}亿·{hl(x['price'])})" for x in r["bulls"][:5]) or "—"
        L.append(f"| {r['ind']} | {'✅牛' if r['bull'] else '非牛'} | {r['last'] or '—'} | {r['n']} | {r['nb']} | "
                 f"{r['pct']}% | {r['typ']} | {bulls} | {r['m1']} | {r['m3']} |")
    L.append("\n## 表二 · 细分行业领先候选（行业未入牛 + 已有个股入牛）\n")
    L.append("| 优先 | 行业 | 成分 | 已入牛 | 占比 | 分型 | 领先个股（入牛月·市值·现价） | 近1月% | 近3月% |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for i, r in enumerate(R128[:20], 1):
        bulls = "、".join(f"{x['name']}({x['since']}·{int(x['mcap'])}亿·{hl(x['price'])})" for x in r["bulls"][:4])
        L.append(f"| {i} | {r['ind']} | {r['n']} | {r['nb']} | {r['pct']}% | {r['typ']} | {bulls} | {r['m1']} | {r['m3']} |")

    L.append(f"\n## 表三 · 入牛个股事件清单（最近 {a.months} 个月，按月份·市值排序）\n")
    L.append("| 入牛月 | 代码 | 名称 | 细分行业 | 市值亿 | 现价 | 行业状态 | 相对行业 | 领先月数 |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    lim = (pd.Period(cur, "M") - a.months).strftime("%Y-%m")
    rows = []
    for c, s_ in S.items():
        h = s_.loc[s_.index >= lim]
        for i, m in enumerate(h.index):
            if h.iloc[i] and (i == 0 or not h.iloc[i - 1]):
                ind = E128.get(c, {}).get("ind")
                bull, ilast = ST128.get(ind, (None, None))
                lead = (pd.Period(ilast, "M") - pd.Period(m, "M")).n if ilast else None
                if bull is None:
                    rel = "—"
                elif bull:
                    rel = "同步" if lead == 0 else ("领先" if (lead or 0) > 0 else "跟随")
                else:
                    rel = "领先(行业未牛)"
                rows.append((m, c, NM.get(c) or "", ind or "—", int(prices.get(c, {}).get("mcap") or 0),
                             prices.get(c, {}).get("price"), ("牛" if bull else ("非牛" if bull is not None else "—")), rel, lead, bull))
    rows.sort(key=lambda x: -x[4])
    rows.sort(key=lambda x: x[0], reverse=True)
    for m, c, n, ind, mc, px, stt, rel, lead, bull in rows[:80]:
        L.append(f"| {m} | {c} | {n} | {ind} | {mc} | {hl(px)} | {stt} | {rel} | {lead if (lead is not None and bull) else '—'} |")
    L.append(f"\n> 共 {len(rows)} 条入牛个股事件，列最近 {min(80, len(rows))} 条。\n")

    L.append("## 判读\n")
    L.append("1. **表一看结构**：行业已牛看「领先个股」是谁在扛；行业未牛但已有个股入牛 → 候选（配分型）。")
    L.append("2. **表二看候选**：优先扩散型 + 占比 20~30%（历史：未来 1-3 月行业入牛概率 19~22%，基准 10~15%）；单极型/占比>40% 降级。")
    L.append("3. **表三看个股**：「领先月数」为正 = 比行业先入牛；「跟随」= 行业牛了才入牛（历史 Q2/Q3 优于 L 层）。")
    L.append("4. 现价 <15 元标红；领先个股只是跟踪池，不是买入信号。")
    md = "\n".join(L)
    fp = os.path.join(a.outdir, f"入牛时点_融合领先_{cur}{_suffix}.md")
    open(fp, "w", encoding="utf-8").write(_hlmd(md))
    json.dump(dict(date=cur, r32=R32, r128=R128, n32=len(R32)),
              open(os.path.join(a.outdir, f"入牛时点_融合领先{_suffix}_latest.json"), "w"),
              ensure_ascii=False, default=str)
    print(md[:1200])
    print("\n已保存", fp)


if __name__ == "__main__":
    main()
