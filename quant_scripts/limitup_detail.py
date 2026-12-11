#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
limitup_detail.py —— 涨停个股层明细（财联社涨停池 × 本体系涨停库）
=================================================================
补 plate_matrix.py（板块层）之后的**个股层**：封板时间、连板天数、涨停原因、所属主题、是否 ST。

数据源（财联社 x-quote，公开接口）
    /quote/index/up_down_analysis?type=up_pool          涨停池（含封板时间/涨停原因/主题）
                              ?type=continuous_up_pool   连板池
                              ?type=up_open_pool         炸板池
字段：secu_code/secu_name/change/last_px/time(封板时间)/up_reason(涨停逻辑)/
      num_stocks/plate[{secu_name,change}]/is_st/limit_up_days
输出
    outputs/涨停明细_{date}.md / .json

用途
1. 封板时间分布（一字/早盘/上午/下午/尾盘）——打板可行性刻度，我们原来没有
2. 主题标签聚合（plate 多标签）——补"国企改革 21 家"这类主题层盲区
3. 与本体系 limitup_history 对齐，输出差异（多为 ST/北交所口径差）

⚠️ 口径：财联社涨停池含 ST 与北交所，与 limitup_history（沪深主板非ST）不可直接比只数。
"""
import os
import sys
import json
import time
import hashlib
import argparse
import datetime
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
      "Referer": "https://www.cls.cn/finance"}
BASE = "https://x-quote.cls.cn/quote/index/up_down_analysis"


def _sign(p):
    q = "&".join(f"{k}={v}" for k, v in sorted(p.items()))
    return hashlib.md5(hashlib.sha1(q.encode()).hexdigest().encode()).hexdigest()


def fetch_pool(typ, way="last_px", retries=3):
    p = {"type": typ, "way": way, "rever": "1",
         "app": "CailianpressWeb", "os": "web", "sv": "8.4.6"}
    p["sign"] = _sign(p)
    url = BASE + "?" + "&".join(f"{k}={v}" for k, v in p.items())
    for i in range(retries):
        try:
            d = json.loads(urllib.request.urlopen(
                urllib.request.Request(url, headers=UA), timeout=15).read().decode("utf-8", "ignore"))
            if d.get("code") == 200:
                return d.get("data") or []
        except Exception:
            pass
        time.sleep(1.0)
    return []


FILTER_PLATE = ("昨日", "百日新高", "次新", "融资融券", "沪股通", "深股通", "MSCI", "标普",
                "富时", "预盈", "预增", "业绩", "高送转", "回购", "增持", "举牌", "摘帽",
                "ST板块", "转债", "B股", "创业板综", "深证", "上证")


def fetch_head_num(up_rows, max_plates=20):
    """补 head_num（板块内领涨次数）：按涨停股所属财联社板块取成分股。"""
    pcodes = {}
    for x in up_rows:
        for pc, nm in zip(x.get("pcodes") or [], x.get("plate_names") or []):
            if pc:
                pcodes[pc] = 1
    if not pcodes:
        return
    import hashlib, urllib.request
    def _sign(p):
        q = "&".join(f"{k}={v}" for k, v in sorted(p.items()))
        return hashlib.md5(hashlib.sha1(q.encode()).hexdigest().encode()).hexdigest()
    idx = {x["code"][-6:]: x for x in up_rows if x.get("code")}
    for pc in list(pcodes)[:max_plates]:
        p = {"secu_code": pc, "app": "CailianpressWeb", "os": "web", "sv": "8.4.6"}
        p["sign"] = _sign(p)
        url = "https://x-quote.cls.cn/web_quote/plate/stocks?" + "&".join(f"{k}={v}" for k, v in p.items())
        try:
            d = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=12).read().decode("utf-8", "ignore"))
        except Exception:
            continue
        for st in ((d.get("data") or {}).get("stocks") or []):
            c6 = (st.get("secu_code") or "")[-6:]
            if c6 in idx:
                v = st.get("head_num")
                if v is not None:
                    cur = idx[c6].get("head_num")
                    idx[c6]["head_num"] = v if cur is None else max(cur, v)
        time.sleep(0.2)


def phase_of(t):
    hm = (t or "")[11:16]
    if not hm:
        return "—"
    if hm <= "09:30":
        return "①一字/竞价"
    if hm <= "10:00":
        return "②早盘"
    if hm <= "11:30":
        return "③上午"
    if hm <= "14:30":
        return "④下午"
    return "⑤尾盘"


def norm(r):
    pl = r.get("plate") or []
    return {
        "code": r.get("secu_code"), "name": (r.get("secu_name") or "").strip(),
        "chg": round((r.get("change") or 0) * 100, 2),
        "px": r.get("last_px"), "time": r.get("time") or "",
        "phase": phase_of(r.get("time")),
        "days": r.get("limit_up_days") or 1,
        "st": bool(r.get("is_st")),
        "reason": (r.get("up_reason") or "").replace("\n", " ").strip(),
        "plates": [p.get("secu_name") for p in pl if isinstance(p, dict)],
        "plate_names": [p.get("secu_name") for p in pl if isinstance(p, dict)][:3],
        "pcodes": [p.get("secu_code") for p in pl if isinstance(p, dict)][:3],
    }


def load_ours(date_str):
    for p in ("outputs/limitup_history.json", "limitup_history.json"):
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
            rows = d.get(date_str) or d.get(date_str.replace("-", "")) or []
            if rows:
                return {r.get("c6"): r for r in rows}, os.path.basename(p)
        except Exception:
            pass
    return {}, ""


def render(date_str, up, cont, zb, ours, src):
    n_up, n_cont, n_zb = len(up), len(cont), len(zb)
    seal = round(n_up / (n_up + n_zb) * 100, 1) if (n_up + n_zb) else None
    L = [f"# 🎯 涨停个股层 · {date_str}", ""]
    L.append(f"> 财联社：涨停池 {n_up} 只（含 ST/北交所）、连板 {n_cont} 只、炸板 {n_zb} 只"
             f" → **封板率 {seal}%**；本体系涨停 {len(ours)} 只（口径 {src or '缺失'}，沪深主板非ST）")
    L.append("> ⚠️ 财联社池含 ST/北交所，只数与本体系不可直接比；本表按代码对齐后单列差异。")
    L.append("")

    # 1) 封板时段分布
    from collections import Counter
    ph = Counter(x["phase"] for x in up)
    L.append("## 一、封板时段分布（封板时间是打板质量的核心）")
    L.append("| 时段 | 只数 | 占比 |")
    L.append("|:---|--:|--:|")
    for k in ("①一字/竞价", "②早盘", "③上午", "④下午", "⑤尾盘"):
        if ph.get(k):
            L.append(f"| {k} | {ph[k]} | {ph[k]/n_up*100:.0f}% |")
    early = ph.get("①一字/竞价", 0) + ph.get("②早盘", 0)
    L.append("")
    L.append(f"- 早盘封板（含一字）**{early}/{n_up} = {early/n_up*100:.0f}%**；尾盘封板 "
             f"**{ph.get('⑤尾盘',0)}/{n_up}** → " +
             ("封板质量偏强" if early / n_up >= 0.5 else "封板质量偏弱，次日溢价需打折"))
    L.append("")

    # 3) 主题聚合（财联社多标签）
    tc = Counter()
    for x in up:
        for p in set(x["plates"]):
            if not any(f in p for f in FILTER_PLATE):
                tc[p] += 1
    L.append("## 二、主题标签聚合（财联社多标签口径，一票多标签会放大）")
    L.append("| # | 主题 | 涨停数 |")
    L.append("|--:|:---|--:|")
    for i, (k, v) in enumerate(tc.most_common(15), 1):
        L.append(f"| {i} | {k} | {v} |")
    L.append("")

    # 4) 早封板 Top10（只保留最有信息量的头部，避免与龙头定位重复）
    L.append("## 三、早封板 Top10（同一件事只在龙头定位展开，这里只给封板质量）")
    L.append("| 时间 | 名称 | 连板 | 领涨次数 | 涨停原因（截断） |")
    L.append("|:---|:--|--:|--:|:---|")
    for x in sorted(up, key=lambda r: r["time"] or "99")[:10]:
        tm = (x["time"] or "")[11:16]
        rs = x["reason"] or "—"
        rs = (rs[:40] + "…") if len(rs) > 40 else rs
        L.append(f"| {tm} | {x['name']} | {x['days']} | {x.get('head_num') if x.get('head_num') is not None else '—'} | {rs.replace('|','／')} |")
    L.append("")

    # 5) 与本体系对齐差异
    if ours:
        oc = set(ours)
        cc = {x["code"][-6:] for x in up if x["code"]}
        only_c = [x for x in up if x["code"] and x["code"][-6:] not in oc]
        only_o = [ours[c].get("name") for c in oc if c not in cc]
        L.append("## 四、与本体系涨停库对齐")
        L.append(f"- 财联社有、本体系无：**{len(only_c)} 只** → "
                 + ("、".join(f"{x['name']}{'(ST)' if x['st'] else ''}" for x in only_c[:12]) or "无"))
        L.append(f"- 本体系有、财联社无：**{len(only_o)} 只** → "
                 + ("、".join(only_o[:12]) or "无"))
        L.append("")
    L.append(f"> 生成 {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}｜源 x-quote up_down_analysis")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--outdir", default="outputs")
    a = ap.parse_args()

    up = [norm(x) for x in fetch_pool("up_pool", "last_px")]
    cont = [norm(x) for x in fetch_pool("continuous_up_pool", "limit_up_days")]
    zb = [norm(x) for x in fetch_pool("up_open_pool", "last_px")]
    fetch_head_num(up)
    ours, src = load_ours(a.date)
    md = render(a.date, up, cont, zb, ours, src)

    os.makedirs(a.outdir, exist_ok=True)
    fp = os.path.join(a.outdir, f"涨停明细_{a.date}.md")
    open(fp, "w", encoding="utf-8").write(md)
    json.dump({"date": a.date, "up": up, "cont": cont, "zb": zb,
               "ours_n": len(ours), "ours_src": src},
              open(os.path.join(a.outdir, "涨停明细_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(md)
    print(f"\n[DONE] {fp}（涨停 {len(up)} / 连板 {len(cont)} / 炸板 {len(zb)} / 我方 {len(ours)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
