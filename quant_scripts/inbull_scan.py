#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""inbull_scan.py —— 板块-个股「入牛时点」扫描（曾星智·月线力量）

个股/行业/大盘「5根月线全部向上」判定：
    MA5↑ 且 MA10↑ 且 MA20↑ 且 MA30↑ 且 月线DIF↑
行业指数 = 成分股月收益等权合成；大盘 = 全市场等权。
行业口径：① em_industry.json（约125细分）② sw_l1_industry.json（32大类·申万一级）
广度阈值（2026-10 复核）：≥20%牛市确认 / ≥15%广度扩散 / <12%退潮。
（2016 年后阈值下移；滚动分位/z-score 经回测否决，仍用固定阈值。详见《入牛广度阈值与行业口径说明》。）

数据源：westock 批量月线（前复权）。
输出：
    outputs/入牛时点扫描_{date}.md
    outputs/入牛时点_latest.json

用法：
    python3 quant_scripts/inbull_scan.py                 # 全市场
    python3 quant_scripts/inbull_scan.py --sample 250    # 仅前N只（冒烟测试）
    python3 quant_scripts/inbull_scan.py --date 2026-10-09
"""
import subprocess, re, json, os, sys, shutil, time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "outputs")
os.makedirs(OUT, exist_ok=True)

BATCH = 250
MONTHS = 48          # 请求月数（够算 MA30）
WESTOCK = None       # 运行时确定


try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:  # 独立运行时降级（不影响报告）
    def _hlmd(s, *a, **k):
        return s


def westock_bin():
    w = shutil.which("westock-data-skillhub")
    return [w] if w else ["npx", "-y", "westock-data-skillhub@1.0.3"]


def run(args, timeout=180):
    # 2026-10-16 阶段3·B类残留：插入式迁移——优先统一取数层 fetch.raw，失败回退本地 npx
    try:
        import sys as _s, os as _o
        _pd = _o.path.dirname(_o.path.abspath(__file__))
        _qp = _o.path.join(_pd, 'quant_scripts')
        for _c in (_pd, _qp):
            if _c not in _s.path:
                _s.path.insert(0, _c)
        from fetch import raw as _fraw
        _r = _fraw(args, timeout=timeout)
        if _r and _r.strip() and '执行失败' not in _r:
            return _r
    except Exception:
        pass
    try:
        r = subprocess.run(WESTOCK + args, capture_output=True, text=True, timeout=timeout)
        return r.stdout or ""
    except Exception:
        return ""


def pushplus(tok, title, md):
    """PushPlus 推送（markdown）"""
    if not tok:
        print("[SKIP] 无 PUSH_TOKEN，跳过推送")
        return
    import urllib.request
    body = json.dumps({"token": tok, "title": title, "content": md,
                       "template": "markdown"}).encode("utf-8")
    req = urllib.request.Request("https://www.pushplus.plus/send", data=body,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        print("推送:", urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace"))
    except Exception as e:
        print("[WARN] 推送失败", e)


def parse_batch_month(txt):
    """解析批量月线表(symbol|date|open|last|high|low|...) -> {code:[(ym,close)]}"""
    hdr, data = None, {}
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if "date" in parts and "symbol" in parts:
            hdr = parts
            continue
        if not hdr or not parts or set(parts[0]) <= set("-"):
            continue
        try:
            sym, dt = parts[0], parts[1]
            ci = hdr.index("last")
            if re.match(r"^(sh|sz)\d{6}$", sym) and re.match(r"^\d{4}-\d{2}-\d{2}$", dt):
                c = float(parts[ci])
                if c > 0:
                    data.setdefault(sym, []).append((dt[:7], c))
        except (ValueError, IndexError):
            pass
    return data


def load_universe():
    """all_mainboard.csv (code,name) -> ([sh/sz+code], {code6: name})"""
    codes, names = [], {}
    fp = os.path.join(ROOT, "all_mainboard.csv")
    with open(fp, encoding="utf-8-sig") as f:
        for ln in f:
            p = ln.strip().split(",")
            if len(p) >= 1 and re.match(r"^\d{6}$", p[0].strip()):
                c = p[0].strip()
                codes.append(("sh" if c.startswith("6") else "sz") + c)
                if len(p) >= 2 and p[1].strip():
                    names[c] = p[1].strip()
    return codes, names


def load_industry():
    """em_industry.json -> {6位code: 行业}"""
    fp = os.path.join(ROOT, "quant_scripts", "em_industry.json")
    d = json.load(open(fp, encoding="utf-8"))
    st = d.get("stocks", d)
    ind = {}
    for c, v in st.items():
        if isinstance(v, dict):
            ind[str(c)] = v.get("ind", "")
    return ind


def load_sw_l1():
    """sw_l1_industry.json -> {6位code: 申万一级行业}（32 大类口径）"""
    fp = os.path.join(ROOT, "quant_scripts", "sw_l1_industry.json")
    if not os.path.exists(fp):
        print("[WARN] 缺少 sw_l1_industry.json，跳过 32 大类口径")
        return {}
    return json.load(open(fp, encoding="utf-8"))


def fetch_all(codes):
    """2026-10-15：取数委托统一取数层 fetch.kline（月线，不复权；批量/重试/缺口兜底统一收口）。
    → [(sym, ym, close), ...]"""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    rows = []
    try:
        from fetch import kline as _fk
        raw = _fk(list(codes), period="month", limit=MONTHS)
        for c, bars in raw.items():
            for b in bars:
                if b.get("close", 0) > 0:
                    rows.append((c, b["date"][:7], b["close"]))
    except Exception:
        return rows
    return rows


def gg_of(C):
    import pandas as pd
    if len(C) < 6:
        return pd.Series(False, index=C.index)
    ma = {k: C.rolling(k).mean() for k in (5, 10, 20, 30)}
    dif = C.ewm(span=10, adjust=False).mean() - C.ewm(span=22, adjust=False).mean()
    return ((ma[5] > ma[5].shift(1)) & (ma[10] > ma[10].shift(1)) &
            (ma[20] > ma[20].shift(1)) & (ma[30] > ma[30].shift(1)) &
            (dif > dif.shift(1))).fillna(False)


def ind_stats(ret, mapping, minmem=3):
    """行业等权指数 5 线判定 -> ({行业:bool 当月入牛}, {行业:[入牛月]})"""
    groups = {}
    for c in ret.columns:
        i = mapping.get(c[2:], "")
        if i:
            groups.setdefault(i, []).append(c)
    bull, enter = {}, {}
    for i, cs in groups.items():
        if len(cs) < minmem:
            continue
        idx = (1 + ret[cs].mean(axis=1).fillna(0)).cumprod() * 1000
        gg = gg_of(idx)
        bull[i] = bool(gg.iloc[-1])
        enter[i] = [gg.index[k] for k in range(1, len(gg)) if gg.iloc[k] and not gg.iloc[k - 1]]
    return bull, enter


def breadth_level(p):
    """入牛个股占比 → 档位（2026-10 复核阈值，2016 年后下移）"""
    if p >= 20:
        return "🔴 牛市确认", "≥20%"
    if p >= 15:
        return "🟠 广度扩散", "15~20%"
    if p < 12:
        return "🟢 退潮/非牛", "<12%"
    return "⚪ 中性偏弱", "12~15%"


def main():
    global WESTOCK
    WESTOCK = westock_bin()
    date_str = datetime.now().strftime("%Y-%m-%d")
    sample = None
    a = sys.argv[1:]
    for i, x in enumerate(a):
        if x == "--date" and i + 1 < len(a):
            date_str = a[i + 1]
        if x == "--sample" and i + 1 < len(a):
            sample = int(a[i + 1])

    import pandas as pd
    codes, names = load_universe()
    if sample:
        codes = codes[:sample]
    ind6 = load_industry()
    l1map = load_sw_l1()
    print(f"[入牛时点] 标的 {len(codes)} 只, date={date_str}", flush=True)

    # 上次大盘牛市状态（用于「大盘入牛」预警）
    prev_bull = None
    for _p in [os.path.join(ROOT, "入牛时点_latest.json"),
               os.path.join(OUT, "入牛时点_latest.json")]:
        if os.path.exists(_p):
            try:
                prev_bull = json.load(open(_p, encoding="utf-8")).get("market_bull")
                break
            except Exception:
                pass

    rows = fetch_all(codes)
    df = pd.DataFrame(rows, columns=["code", "ym", "close"]).dropna()
    df = df[df["close"] > 0]
    months = sorted(df["ym"].unique())
    if not months:
        print("[ERR] 无月线数据"); return
    cur = months[-1]
    # 2026-12-25：剔除退市 / 长期停牌（如 601989 中国重工 已被中国船舶吸收合并）
    #   判据：个股最后一个月线 < 数据月 cur（缺当月 ⇒ 无新鲜价格，不进样本、不进名单、不进占比分母）
    _last = df.groupby("code")["ym"].max()
    _stale = sorted(_last[_last < cur].index)
    if _stale:
        df = df[df["code"].isin(set(_last[_last >= cur].index))]
        _nm = [f"{c[2:]}{names.get(c[2:], '')}" for c in _stale[:15]]
        print(f"[入牛时点] 剔除退市/停牌 {len(_stale)} 只（末月 < {cur}）: "
              f"{'、'.join(_nm)}{' 等' if len(_stale) > 15 else ''}", flush=True)
    print(f"[入牛时点] 数据月={cur}, 有效标的={df['code'].nunique()}", flush=True)

    # 个股
    st_bull, st_enter, st_close = {}, {}, {}
    for code, g in df.groupby("code"):
        s = g.set_index("ym")["close"].sort_index()
        st_close[code] = s
        gg = gg_of(s)
        st_bull[code] = bool(gg.iloc[-1])
        st_enter[code] = [gg.index[k] for k in range(1, len(gg)) if gg.iloc[k] and not gg.iloc[k - 1]]

    # 行业等权（两种口径）
    piv = df.pivot_table(index="ym", columns="code", values="close")
    ret = piv.pct_change(fill_method=None)
    ind_bull, ind_enter = ind_stats(ret, ind6, 3)
    l1_bull, l1_enter = (ind_stats(ret, l1map, 3) if l1map else ({}, {}))

    # 大盘等权
    mk = (1 + ret.mean(axis=1).fillna(0)).cumprod() * 1000
    mkg = gg_of(mk)
    mkt_bull = bool(mkg.iloc[-1]) if len(mkg) else False

    sectors_bull = sorted([k for k, v in ind_bull.items() if v])
    sectors_bull_l1 = sorted([k for k, v in l1_bull.items() if v])
    stocks_bull = []
    for c in st_bull:
        if not st_bull[c]:
            continue
        entry = st_enter[c][-1] if st_enter[c] else ""
        ec = lc = ret = None
        try:
            ss = st_close.get(c)
            if ss is not None and len(ss):
                lc = float(ss.iloc[-1])
                if entry and entry in ss.index:
                    ec = float(ss.loc[entry])
                    if ec > 0:
                        ret = (lc / ec - 1) * 100
        except Exception:
            pass
        stocks_bull.append({
            "code": c, "name": names.get(c[2:], ""),
            "ind": ind6.get(c[2:], "") or (l1map or {}).get(c[2:], "") or "—",
            "entry": entry,
            "entry_close": round(ec, 2) if ec is not None else None,
            "close": round(lc, 2) if lc is not None else None,
            "ret_pct": round(ret, 1) if ret is not None else None})
    total = int(df["code"].nunique())
    breadth = round(len(stocks_bull) / total * 100, 2) if total else 0.0
    blevel, brange = breadth_level(breadth)
    res = {"date": date_str, "data_month": cur, "market_bull": mkt_bull,
           "stale_excluded_n": len(_stale),
           "sectors_bull": sectors_bull, "sectors_bull_n": len(sectors_bull),
           "sectors_total": len(ind_bull),
           "sectors_bull_l1": sectors_bull_l1, "sectors_bull_l1_n": len(sectors_bull_l1),
           "sectors_total_l1": len(l1_bull),
           "stocks_bull_n": len(stocks_bull), "stocks_total": total,
           "breadth_pct": breadth, "breadth_level": blevel, "breadth_range": brange,
           "sector_entry": {k: (ind_enter[k][-1] if ind_enter.get(k) else "") for k in sectors_bull},
           "sector_entry_l1": {k: (l1_enter[k][-1] if l1_enter.get(k) else "") for k in sectors_bull_l1},
           "stocks_bull": stocks_bull}
    json.dump(res, open(os.path.join(OUT, "入牛时点_latest.json"), "w"), ensure_ascii=False, indent=1)

    _stale_note = [f"- 样本剔除: 退市/停牌 {len(_stale)} 只（最后月线 < {cur}）"] if _stale else []
    L = [f"# 板块-个股「入牛时点」扫描 · {date_str}", "",
         f"- 数据月: **{cur}**",
         f"- 大盘（全市场等权）5根月线全向上: **{'是' if mkt_bull else '否'}**",
         f"- 入牛个股占比: **{breadth}%**（{blevel}，档位 {brange}）",
         f"- 入牛个股: **{len(stocks_bull)}/{total}**",
         f"- 入牛行业(细分): **{len(sectors_bull)}/{len(ind_bull)}**",
         f"- 入牛行业(32大类): **{len(sectors_bull_l1)}/{len(l1_bull)}** → {'、'.join(sectors_bull_l1) or '无'}",
         f"- 口径: 月线 MA5/10/20/30 均向上 + 月线DIF向上（前复权）",
         f"- 广度阈值: ≥20% 牛市确认 / ≥15% 广度扩散 / <12% 退潮（2026-10 复核）",
         *_stale_note, ""]
    if sectors_bull_l1:
        L.append("## 入牛行业（32 大类·申万一级）")
        L.append("")
        L.append("| 行业 | 入牛月 |")
        L.append("|---|---|")
        for s in sectors_bull_l1:
            L.append(f"| {s} | {res['sector_entry_l1'].get(s,'')} |")
        L.append("")
    if sectors_bull:
        L.append("## 入牛行业（细分）")
        L.append("")
        L.append("| 行业 | 入牛月 | 成分(入牛) |")
        L.append("|---|---|---|")
        for s in sectors_bull:
            mem = [c for c in stocks_bull if c["ind"] == s]
            L.append(f"| {s} | {res['sector_entry'].get(s,'')} | " +
                     "、".join(f"{x['code'][2:]} {x.get('name','')}({x['entry']})" for x in mem[:12]) + " |")
        L.append("")
    from collections import Counter
    L.append("## 入牛个股行业分布")
    L.append("")
    L.append("| 行业 | 只数 |")
    L.append("|---|---|")
    for k, v in Counter(x["ind"] for x in stocks_bull).most_common():
        L.append(f"| {k} | {v} |")
    L.append("")
    L.append("## 入牛个股清单")
    L.append("")
    _rets = [x["ret_pct"] for x in stocks_bull if x.get("ret_pct") is not None]
    if _rets:
        _srt = sorted(_rets)
        L.append("> **入牛后收益累积**（入牛月收盘 → %s 收盘，%d 只有数据）：平均 **%+.1f%%**｜中位 %+.1f%%｜正收益 %.0f%%｜最强 %+.1f%% / 最弱 %+.1f%%" % (
            cur, len(_rets), sum(_rets) / len(_rets), _srt[len(_srt) // 2],
            100 * sum(1 for r in _rets if r > 0) / len(_rets), _srt[-1], _srt[0]))
        L.append("> 价格 <15 元标红")
        L.append("")
    L.append("| 代码 | 名称 | 行业 | 入牛月 | 入牛收盘 | 现价 | 入牛后收益 |")
    L.append("|---|---|---|---|---|---|---|")
    for x in sorted(stocks_bull, key=lambda z: (z["ind"], z["entry"])):
        ec = x.get("entry_close"); lc = x.get("close"); rp = x.get("ret_pct")
        L.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            (x["code"][2:] if len(x["code"]) > 2 else x["code"]), x.get("name") or "—", x["ind"], x["entry"],
            ("%.2f" % ec) if ec is not None else "—",
            ("%.2f" % lc) if lc is not None else "—",
            ("%+.1f%%" % rp) if rp is not None else "—"))
    L.append("")
    L.append("> 回测口径：Q4(板块入牛>6月后个股才入牛)+大盘牛 最优；Q1(板块当月同步)最差；「个股领先板块」无超额。止盈=周线顶背离后破周线黄金线。")
    open(os.path.join(OUT, f"入牛时点扫描_{date_str}.md"), "w", encoding="utf-8").write(_hlmd("\n".join(L)))

    # ── 推送（PushPlus）：每日直接推送 + 大盘入牛预警 + 广度档位 ──
    alert = bool(mkt_bull) and (prev_bull is not True)
    if alert:
        title = f"🚨 大盘入牛预警 | 入牛时点 {date_str}"
    elif blevel.startswith("🔴"):
        title = f"🔴 牛市确认 | 入牛时点 {date_str}"
    elif blevel.startswith("🟠"):
        title = f"🟠 广度扩散 | 入牛时点 {date_str}"
    elif blevel.startswith("🟢"):
        title = f"🟢 退潮 | 入牛时点 {date_str}"
    else:
        title = f"入牛时点 {date_str}"
    P = [f"## 📊 入牛时点 · {date_str}", "",
         f"- 大盘（全市场等权）5线: {'✅ 牛市' if mkt_bull else '❌ 非牛'}",
         f"- 入牛个股占比: **{breadth}%** → {blevel}（{brange}）",
         f"- 入牛个股: **{len(stocks_bull)}/{total}**",
         f"- 入牛行业(32大类): **{len(sectors_bull_l1)}/{len(l1_bull)}** → {'、'.join(sectors_bull_l1) or '无'}",
         f"- 入牛行业(细分): **{len(sectors_bull)}/{len(ind_bull)}**",
         f"- 数据月: {cur}"]
    if _rets:
        P.append(f"- 入牛后收益累积: 平均 **{sum(_rets)/len(_rets):+.1f}%** · 中位 {sorted(_rets)[len(_rets)//2]:+.1f}% · 正收益 {100*sum(1 for r in _rets if r>0)/len(_rets):.0f}%")
    if alert:
        P.append("")
        P.append("> 🚨 **大盘入牛预警**：全市场等权月线 5 线转牛！")
    if sectors_bull_l1:
        P.append("")
        P.append("### 入牛行业（32 大类）")
        for s in sectors_bull_l1:
            P.append(f"- {s}（入牛 {res['sector_entry_l1'].get(s, '')}）")
    pushplus(os.environ.get("PUSH_TOKEN", ""), title, "\n".join(P))

    print(f"[OK] 大盘牛={mkt_bull} 个股占比={breadth}%({blevel}) 入牛行业32类={len(sectors_bull_l1)}/{len(l1_bull)} 细分={len(sectors_bull)} 个股={len(stocks_bull)}", flush=True)


if __name__ == "__main__":
    main()
