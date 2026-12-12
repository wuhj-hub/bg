#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mid_signal.py —— 周线级「中期信号」（陶博士中期指数信号 · 本体系实现）
=====================================================================
定位：介于 market_regime（日线三力）与「入牛时点」（月线 5 力）之间的**周期层**。
      只做"仓位上限的第二道上限"，不选股。

判定（据陶博士《中期指数信号》，知识库「股市杂集」有原文）：
  必要条件  周线收盘价创四周新高（主要指数）
  关键刻度  周线收盘站上 10 周线（最初公开的两个条件之一：站上10周线 + 主流热点板块）
  辅助      周线 MACD 快线方向 / 零轴位置（背离需人工复核，本脚本只做提示）
  时间跨度  2 周 ~ 9 个月

状态机（避免单指数误报）：
  🟢 开    : 4周新高 ≥5/8 且 站上10周线 ≥5/8
  🟡 接近  : 4周新高 ≥4/8 且 站上10周线 ≥3/8
  🔴 关    : 其它

产物：outputs/中期信号_{date}.md / outputs/中期信号_latest.json

用法：
    python3 quant_scripts/mid_signal.py
    python3 quant_scripts/mid_signal.py --date 2026-12-11 --push
"""
import os
import sys
import json
import time
import argparse
import datetime
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}

INDEXES = [
    ("上证指数", "sh000001"), ("深证成指", "sz399001"), ("创业板指", "sz399006"),
    ("沪深300", "sh000300"), ("中证500", "sh000905"), ("中证1000", "sh000852"),
    ("深证综指", "sz399106"), ("科创50", "sh000688"),
]


def fetch_week(sym, limit=300, retries=3):
    """腾讯前复权周线 → [(date, close)] 升序。"""
    url = f"https://ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},week,,,{limit},qfq"
    for i in range(retries):
        try:
            d = json.loads(urllib.request.urlopen(
                urllib.request.Request(url, headers=UA), timeout=20).read().decode("utf-8", "ignore"))
            o = (d.get("data") or {}).get(sym) or {}
            rows = o.get("qfqweek") or o.get("week") or []
            out = [(r[0], float(r[2])) for r in rows if len(r) > 2]
            if out:
                return out
        except Exception:
            pass
        time.sleep(1.0 * (i + 1))
    return []


def ema(seq, n):
    k = 2.0 / (n + 1)
    out, e = [], seq[0]
    for x in seq:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def analyze(name, sym, wk):
    cl = [x[1] for x in wk]
    ma10 = sum(cl[-10:]) / 10
    new4 = cl[-1] > max(cl[-4:-1])
    above10 = cl[-1] > ma10
    e12, e26 = ema(cl, 12), ema(cl, 26)
    dif = [a - b for a, b in zip(e12, e26)]
    dea = ema(dif, 9)
    macd = [(a - b) * 2 for a, b in zip(dif, dea)]
    return {
        "name": name, "sym": sym, "date": wk[-1][0], "close": round(cl[-1], 2),
        "new4": bool(new4), "above10": bool(above10), "ma10": round(ma10, 2),
        "gap10": round((cl[-1] / ma10 - 1) * 100, 2),
        "dif": round(dif[-1], 2), "dif_up": bool(dif[-1] > dif[-2]),
        "dif_above0": bool(dif[-1] > 0), "macd": round(macd[-1], 2),
        "wk_chg": round((cl[-1] / cl[-2] - 1) * 100, 2),
    }


def judge(rows):
    n = len(rows) or 1
    a = sum(1 for r in rows if r["new4"])
    b = sum(1 for r in rows if r["above10"])
    if a >= 5 and b >= 5:
        st, icon = "开", "🟢"
    elif a >= 4 and b >= 3:
        st, icon = "接近", "🟡"
    else:
        st, icon = "关", "🔴"
    return {"state": st, "icon": icon, "n": n, "new4_n": a, "above10_n": b}


def render(date_str, rows, j):
    L = [f"# 🌡️ 中期信号（周线级）· {date_str}", ""]
    L.append(f"> 判定：**{j['icon']} {j['state']}**｜4周新高 {j['new4_n']}/{j['n']}｜站上10周线 {j['above10_n']}/{j['n']}"
             f"｜必要时 ≥5/{j['n']} 双条件才算「开」")
    L.append("> 口径：陶博士中期指数信号（周线收盘创4周新高 + 站上10周线 + 主线热点）；本表只做仓位上限的第二道上限，不选股。")
    L.append("")
    L.append("| 指数 | 周收盘 | 4周新高 | 距10周线 | 周线DIF | 零轴 | 周涨跌 |")
    L.append("|:---|--:|:--:|--:|--:|:--:|--:|")
    for r in rows:
        L.append(f"| {r['name']} | {r['close']} | {'✅' if r['new4'] else '❌'} | {r['gap10']:+.2f}% | "
                 f"{r['dif']}{'↑' if r['dif_up'] else '↓'} | {'上' if r['dif_above0'] else '下'} | {r['wk_chg']:+.2f}% |")
    L.append("")
    core = [r for r in rows if r["name"] in ("上证指数", "深证成指", "创业板指")]
    if core:
        L.append("**核心三指数距 10 周线**：" + "、".join(f"{r['name']} {r['gap10']:+.2f}%" for r in core))
        L.append("")
    if j["state"] == "开":
        L.append("> 信号含义：中期安全期开启，可放开仓位上限；仍需主线热点确认（见板块四口径）。")
    elif j["state"] == "接近":
        L.append("> 信号含义：条件部分满足，属**观察期**——不改仓位上限，只记录；等待站上 10 周线数量补到 ≥5。")
    else:
        L.append("> 信号含义：中期不安全，维持「信号外低仓位」，熊市只在此信号内做多。")
    L.append("")
    L.append(f"> 生成 {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}｜源 腾讯前复权周线（300根）")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()

    rows = []
    for name, sym in INDEXES:
        wk = fetch_week(sym)
        if len(wk) < 30:
            print(f"[WARN] {name} 周线不足", flush=True)
            continue
        rows.append(analyze(name, sym, wk))
    if not rows:
        print("[ERR] 无指数数据", flush=True)
        return 1
    j = judge(rows)
    md = render(a.date, rows, j)
    os.makedirs(a.outdir, exist_ok=True)
    fp = os.path.join(a.outdir, f"中期信号_{a.date}.md")
    open(fp, "w", encoding="utf-8").write(md)
    json.dump({"date": a.date, "judge": j, "indexes": rows, "week": rows[0]["date"]},
              open(os.path.join(a.outdir, "中期信号_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(md)
    print(f"\n[DONE] {fp}（{j['icon']}{j['state']}｜新高{j['new4_n']}/{j['n']}｜站上10周{j['above10_n']}/{j['n']}）")

    if not a.no_push and os.environ.get("PUSH_TOKEN") and j["state"] != "关":
        try:
            import urllib.parse
            data = urllib.parse.urlencode({"token": os.environ["PUSH_TOKEN"],
                                           "title": f"🌡️ 中期信号 {j['icon']}{j['state']} {a.date}",
                                           "content": md[:1200], "template": "markdown"}).encode()
            urllib.request.urlopen(urllib.request.Request(
                "https://pushplus.plus/send", data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded"}), timeout=15)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
