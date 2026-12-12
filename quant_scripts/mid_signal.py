#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mid_signal.py —— 中期信号（陶博士中期指数信号 · 本体系唯一实现）
=====================================================================
v3（2026-12-12）：合并 market_timing.py（原 quant_scan「第二步.85」的 19 指数
                日线 EMA20 红绿灯实现，产物 outputs/market_timing.json 长期无人消费），
                形成「日线快层 + 周线慢层 + 主流热点」三合一的唯一实现。

定位：介于 market_regime（日线三力）与「入牛时点」（月线 5 力）之间的**周期层**。
      只做「仓位上限的第二道上限」，不选股。

判定（陶博士《中期指数信号》原文，知识库「股市杂集」有存档）：
  日线层（快）  收盘 ≥ EMA(C,20) 的指数个数 > 半数 → 日线信号成立
  周线层（慢）  周线收盘创四周新高 且 站上 10 周线（原文两个关键条件）
  主流热点      有主流热点板块（本体系取「板块四口径」多口径共振主题 ≥1）
  辅助          周线 MACD 快线/柱背离；周线创四周新低（转弱预警）

状态机（保守：三重确认才「开」）：
  🟢 开    : 周线双条件均 ≥50% 且 日线红数 ≥50% 且 有主流热点
  🟡 接近  : 周线双条件均 ≥50% 或 日线红数 ≥50%（部分满足，只观察不改仓位）
  ⚠️ 转弱  : 未开且周线创四周新低 ≥50%（中期风险预警）
  🔴 关    : 其它

产物：outputs/中期信号_{date}.md / outputs/中期信号_latest.json

用法：
    python3 quant_scripts/mid_signal.py
    python3 quant_scripts/mid_signal.py --date 2026-12-12 --push
    python3 quant_scripts/mid_signal.py --no-hot          # 忽略主流热点（调试）
    python3 quant_scripts/mid_signal.py --core            # 只用 8 个核心指数（旧 v2 口径）
"""
import os
import sys
import json
import time
import argparse
import datetime
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"}
HOSTS = [
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get",
    "https://ifzq.gtimg.cn/appstock/app/fqkline/get",
]

# 腾讯可取全历史周线/日线的 16 个指数（sh932000 中证2000、sh930050 中证A50 腾讯无数据；
# bj899050 北证50 仅返 1 根 → 三者已剔除，见 2026-12-12 实测）
INDEXES = [
    ("上证指数", "sh000001"), ("深证成指", "sz399001"), ("深证综指", "sz399106"),
    ("创业板指", "sz399006"), ("创业板综", "sz399102"), ("上证50", "sh000016"),
    ("沪深300", "sh000300"), ("中证500", "sz399905"), ("中证1000", "sh000852"),
    ("中小100", "sz399005"), ("中小综指", "sz399101"), ("深证100", "sz399330"),
    ("科创50", "sh000688"), ("科创100", "sh000698"), ("中证红利", "sh000922"),
    ("沪股通", "sh000159"),
]
CORE = ("上证指数", "深证成指", "创业板指", "沪深300", "中证500", "中证1000", "深证综指", "科创50")


def _get_json(url, retries=3, timeout=20):
    for i in range(retries):
        try:
            return json.loads(urllib.request.urlopen(
                urllib.request.Request(url, headers=UA), timeout=timeout).read().decode("utf-8", "ignore"))
        except Exception:
            time.sleep(0.8 * (i + 1))
    return None


def fetch_bars(sym, period="week", limit=300):
    """腾讯前复权 K 线 → [(date, open, close, high, low, volume)] 升序。"""
    for host in HOSTS:
        d = _get_json(f"{host}?param={sym},{period},,,{limit},qfq")
        o = ((d or {}).get("data") or {}).get(sym) or {}
        rows = o.get(f"qfq{period}") or o.get(period) or []
        out = []
        for r in rows:
            if len(r) >= 6:
                try:
                    out.append((r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])))
                except Exception:
                    pass
        if len(out) >= 20:
            return out
    return []


def ema(seq, n):
    k = 2.0 / (n + 1)
    out, e = [], seq[0]
    for x in seq:
        e = x * k + e * (1 - k)
        out.append(e)
    return out


def load_hot_topics(no_hot=False, hot_file=None):
    """主流热点：数「板块四口径」多口径共振主题（verdict 含 🟢）。"""
    if no_hot:
        return {"n": 0, "names": [], "date": None, "src": "disabled"}
    cands = [hot_file] if hot_file else [
        "outputs/板块四口径_latest.json", "板块四口径_latest.json",
        "outputs/板块三口径_latest.json", "板块三口径_latest.json",
    ]
    for p in cands:
        if not p or not os.path.exists(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
            m = d.get("matrix") or {}
            NOISE = ("其他", "其它", "未分类")   # 「其他」桶恒易共振，不能算主流热点
            hits = []
            for k, v in m.items():
                vd = str((v or {}).get("verdict") or "")
                if "🟢" in vd and k not in NOISE:
                    hits.append(k)
            # 兼容 matrix 为 list 的写法
            if not m and isinstance(d.get("rows"), list):
                for v in d["rows"]:
                    nm = str(v.get("bucket") or v.get("name") or "")
                    if "🟢" in str(v.get("verdict") or "") and nm not in ("其他", "其它", "未分类"):
                        hits.append(nm)
            return {"n": len(hits), "names": hits[:8], "date": d.get("date"), "src": os.path.basename(p)}
        except Exception:
            continue
    return {"n": 0, "names": [], "date": None, "src": "missing"}


def detect_divergence(cl, dif, macd, look=60, wing=5):
    """周线 MACD 背离：最近两个 swing low 比较（价格创新低、DIF/柱未创新低）→ 底背离。"""
    n = len(cl)
    lo = max(wing, n - look)
    lows = [i for i in range(lo, n - wing) if cl[i] == min(cl[i - wing:i + wing + 1])]
    if len(lows) < 2:
        return {"dif_div": False, "macd_div": False, "kind": "—"}
    i1, i2 = lows[-2], lows[-1]
    dif_div = bool(cl[i2] < cl[i1] and dif[i2] > dif[i1])
    macd_div = bool(cl[i2] < cl[i1] and macd[i2] > macd[i1])
    kind = "快线" if dif_div else ("柱" if macd_div else "—")
    return {"dif_div": dif_div, "macd_div": macd_div, "kind": kind,
            "low1": round(cl[i1], 2), "low2": round(cl[i2], 2)}


def analyze(name, sym):
    wk = fetch_bars(sym, "week", 300)
    if len(wk) < 30:
        return None
    cl = [x[2] for x in wk]
    ma10 = sum(cl[-10:]) / 10
    prev4_hi = max(cl[-5:-1])       # 前 4 周最高（陶博「四周新高」口径）
    prev4_lo = min(cl[-5:-1])
    e12, e26 = ema(cl, 12), ema(cl, 26)
    dif = [a - b for a, b in zip(e12, e26)]
    dea = ema(dif, 9)
    macd = [(a - b) * 2 for a, b in zip(dif, dea)]
    div = detect_divergence(cl, dif, macd)

    # 日线层：收盘 ≥ EMA20
    dl = fetch_bars(sym, "day", 250)
    red, dist_ema = False, None
    if len(dl) >= 30:
        dc = [x[2] for x in dl]
        e20 = ema(dc, 20)[-1]
        red = bool(dc[-1] >= e20)
        dist_ema = round((dc[-1] / e20 - 1) * 100, 2) if e20 else None

    return {
        "name": name, "sym": sym, "week": wk[-1][0], "close": round(cl[-1], 2),
        "new4": bool(cl[-1] > prev4_hi), "new4_hi": round(prev4_hi, 2),
        "newlow4": bool(cl[-1] < prev4_lo),
        "above10": bool(cl[-1] > ma10), "ma10": round(ma10, 2),
        "gap10": round((cl[-1] / ma10 - 1) * 100, 2),
        "dif": round(dif[-1], 2), "dif_up": bool(dif[-1] > dif[-2]),
        "dif_above0": bool(dif[-1] > 0), "macd": round(macd[-1], 2),
        "div": div["kind"], "dif_div": div["dif_div"], "macd_div": div["macd_div"],
        "red": red, "dist_ema20": dist_ema,
        "wk_chg": round((cl[-1] / cl[-2] - 1) * 100, 2),
    }


def judge(rows, hot):
    n = len(rows) or 1
    a = sum(1 for r in rows if r["new4"])
    b = sum(1 for r in rows if r["above10"])
    c = sum(1 for r in rows if r.get("red"))
    nl = sum(1 for r in rows if r.get("newlow4"))
    nd = sum(1 for r in rows if r.get("dif_div") or r.get("macd_div"))
    weekly_ok = (a * 2 >= n) and (b * 2 >= n)
    daily_ok = c * 2 >= n
    hot_ok = bool(hot and hot.get("n", 0) >= 1)

    if weekly_ok and daily_ok and hot_ok:
        st, icon = "开", "🟢"
    elif weekly_ok or daily_ok:
        st, icon = "接近", "🟡"
    elif nl * 2 >= n:
        st, icon = "转弱", "⚠️"
    else:
        st, icon = "关", "🔴"

    return {"state": st, "icon": icon, "n": n,
            "new4_n": a, "above10_n": b, "red_n": c, "newlow_n": nl, "div_n": nd,
            "weekly_ok": bool(weekly_ok), "daily_ok": bool(daily_ok),
            "hot_ok": hot_ok, "hot_n": (hot or {}).get("n", 0),
            "hot_names": (hot or {}).get("names", []),
            "hot_src": (hot or {}).get("src"),
            "thr": (n + 1) // 2}


def render(date_str, rows, j):
    n = j["n"]
    L = [f"# 🌡️ 中期信号（日线快层 + 周线慢层）· {date_str}", ""]
    L.append(f"> 判定：**{j['icon']} {j['state']}**｜"
             f"周线四周新高 {j['new4_n']}/{n}（阈值 {j['thr']}）｜"
             f"站上10周线 {j['above10_n']}/{n}｜日线站上EMA20 {j['red_n']}/{n}｜"
             f"周线新低 {j['newlow_n']}/{n}｜背离 {j['div_n']}｜"
             f"主流热点 {'✅' if j['hot_ok'] else '❌'}（{j['hot_n']} 个共振主题）")
    L.append("")
    L.append("> 口径：陶博士中期指数信号。日线层=收盘站上 EMA20 的指数过半（快）；"
             "周线层=周线创四周新高 + 站上 10 周线（慢确认）；主流热点=「板块四口径」多口径共振主题 ≥1。")
    L.append(f"> 定位：env 仓位总闸之上的**第二道上限**（关→≤30%、接近→≤50%、开→不压），不选股。"
             f"触发「开」需三重同时满足；任一层满足只记「接近」，不改仓位。")
    L.append("")
    L.append("| 指数 | 周收盘 | 四周新高 | 距10周线 | 周DIF | 零轴 | 周背离 | 日线EMA20 | 周涨跌 |")
    L.append("|:---|--:|:--:|--:|--:|:--:|:--:|:--:|--:|")
    for r in rows:
        _em = f"{r['dist_ema20']:+.2f}%" if r.get("dist_ema20") is not None else "—"
        L.append(f"| {r['name']}{'' if r['name'] not in CORE else ' ★'} | {r['close']} | "
                 f"{'✅' if r['new4'] else ('⚠️新低' if r['newlow4'] else '❌')} | {r['gap10']:+.2f}% | "
                 f"{r['dif']}{'↑' if r['dif_up'] else '↓'} | {'上' if r['dif_above0'] else '下'} | "
                 f"{r['div']} | {'🔴红' if r['red'] else '🟢绿'} {_em} | {r['wk_chg']:+.2f}% |")
    L.append("")
    core = [r for r in rows if r["name"] in CORE]
    if core:
        L.append("**核心指数距 10 周线**：" + "、".join(f"{r['name']} {r['gap10']:+.2f}%" for r in core))
        L.append("")
    if j.get("hot_names"):
        L.append("**当日多口径共振主题**：" + "、".join(j["hot_names"]))
        L.append("")
    if j["state"] == "开":
        L.append("> 信号含义：中期安全期开启，可放开仓位上限；主线仍需板块四口径确认。")
    elif j["state"] == "接近":
        L.append("> 信号含义：条件部分满足，属**观察期**——不改仓位上限，只记录；"
                 "等周线双条件与日线红数同时过半再放开。")
    elif j["state"] == "转弱":
        L.append("> 信号含义：过半指数周线创四周新低，中期有转弱风险，按「关」处理。")
    else:
        L.append("> 信号含义：中期不安全，维持「信号外低仓位」，熊市只在此信号内做多。")
    L.append("")
    L.append(f"> 生成 {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}｜源 腾讯前复权周线/日线（proxy 域名）"
             f"｜指数 {n} 个")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--no-hot", action="store_true", help="忽略主流热点条件（调试用）")
    ap.add_argument("--hot-file", default=None, help="指定板块四口径 json 路径")
    ap.add_argument("--core", action="store_true", help="只用 8 个核心指数（旧 v2 口径，回退用）")
    a = ap.parse_args()

    pool = [x for x in INDEXES if (not a.core) or (x[0] in CORE)]
    rows, fail = [], []
    with ThreadPoolExecutor(max_workers=5) as ex:
        for name, r in zip([x[0] for x in pool], ex.map(lambda t: analyze(t[0], t[1]), pool)):
            if r:
                rows.append(r)
            else:
                fail.append(name)
    if len(rows) < 6:
        print(f"[ERR] 有效指数仅 {len(rows)} 个（失败 {fail}），放弃", flush=True)
        return 1

    hot = load_hot_topics(a.no_hot, a.hot_file)
    j = judge(rows, hot)
    md = render(a.date, rows, j)
    os.makedirs(a.outdir, exist_ok=True)
    fp = os.path.join(a.outdir, f"中期信号_{a.date}.md")
    open(fp, "w", encoding="utf-8").write(md)
    payload = {"date": a.date, "judge": j, "indexes": rows, "week": rows[0]["week"],
               "hot": hot, "fail": fail, "ver": 3}
    json.dump(payload, open(os.path.join(a.outdir, "中期信号_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    print(f"中期信号：{j['icon']} {j['state']}｜周线新高 {j['new4_n']}/{j['n']}"
          f"｜站上10周线 {j['above10_n']}/{j['n']}｜日线EMA20 {j['red_n']}/{j['n']}"
          f"｜新低 {j['newlow_n']}/{j['n']}｜背离 {j['div_n']}"
          f"｜热点 {j['hot_n']}({j['hot_src']})", flush=True)
    print("→", fp, flush=True)

    if not a.no_push:
        try:
            tok = os.environ.get("PUSH_TOKEN")
            if tok:
                import urllib.parse
                title = f"{j['icon']} 中期信号 {j['state']} · {a.date}"
                body = "\n".join([
                    f"周线四周新高 {j['new4_n']}/{j['n']}（阈值 {j['thr']}）",
                    f"站上10周线 {j['above10_n']}/{j['n']}",
                    f"日线站上EMA20 {j['red_n']}/{j['n']}",
                    f"周线四周新低 {j['newlow_n']}/{j['n']}｜背离 {j['div_n']}",
                    f"主流热点 {'✅' if j['hot_ok'] else '❌'} {j['hot_n']} 个",
                    "、".join(j.get("hot_names") or [])[:80],
                ])
                urllib.request.urlopen(urllib.request.Request(
                    "https://www.pushplus.plus/send",
                    data=json.dumps({"token": tok, "title": title, "content": body,
                                     "template": "txt"}).encode(),
                    headers={"Content-Type": "application/json"}, method="POST"), timeout=15).read()
        except Exception as e:
            print("[WARN] push failed:", e, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
