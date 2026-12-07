#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wangzhe_funnel.py —— 涨停王者 · 合格标的漏斗（逐条件过筛）

【标准】才哥·涨停王者（王侯倍量柱）严格口径：
  入池：涨停 + 首板 + 换手>5% + 量比 1.5~4（**不限价格**，2026-12-07 起）
  确认（涨停后 T+3，正版 A2~A5）：
    A2 后3日最低收盘 > 涨停日收盘
    A3 后3日量能依次递减
    A4a 后3日最高涨幅 < 9%
    A4b MA60 向上
    A5 后3日均量 < 涨停日量
  逐条件过筛，不满足即淘汰；全部满足 = 合格（在池）。

【出池】2026-12-07 新增：确认后任一交易日 **收盘价跌破涨停日开盘价** → 出池。
  报告分「一、在池」「二、已出池」，已出池不计入在池标的。

【标红】报告与 CSV 中，价格 < 15 元标红（为原 <10 元口径的替代提示）。

【窗口】默认 --since 2026-08-01（可由参数覆盖）

【用法】
  python3 wangzhe_funnel.py                      # 默认窗口 2026-08-01 起
  python3 wangzhe_funnel.py --since 2026-08-01 --date 2026-09-28
  python3 wangzhe_funnel.py --signals outputs/wangzhe_signals.csv

【输出】outputs/涨停王者_合格标的_{date}.md / .csv
"""
import os, re, sys, csv, json, argparse, subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

WESTOCK = ["npx", "-y", "westock-data-skillhub@1.0.3"]
BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(BASE), "outputs") if os.path.basename(BASE) == "quant_scripts" else os.path.join(BASE, "outputs")

RED_PRICE = 15.0   # 低于此价格标红


def log(m):
    print(m, flush=True)


def _f(x):
    try:
        return float(x)
    except Exception:
        return None


def parse_kline(txt):
    out = {}
    for ln in (txt or "").splitlines():
        if not ln.strip().startswith("|"):
            continue
        p = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(p) < 7 or not re.match(r"^(sh|sz)\d{6}$", p[0]):
            continue
        try:
            out.setdefault(p[0], []).append([p[1], float(p[2]), float(p[3]), float(p[4]), float(p[5]), float(p[6])])
        except ValueError:
            continue
    for s in out:
        out[s].sort()
    return out


def fetch_kline_list(codes, limit):
    """2026-10-14：委托统一取数层 fetch.kline（与旧口径一致不复权）。
    → {sym: [[date,open,close,high,low,volume], ...] 升序}（与 parse_kline 同结构）。"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        from fetch import kline as _fk
        raw = _fk(list(codes), period="day", limit=limit)
        if raw:
            return {c: [[b["date"], b["open"], b["close"], b["high"], b["low"], b.get("volume")]
                        for b in bars] for c, bars in raw.items()}
    except Exception:
        pass
    # 回退：统一层不可用时直接批量 westock（100/批，2026-12-07 新增兜底）
    cl = list(codes); out = {}
    for i in range(0, len(cl), 100):
        out.update(_fb(cl[i:i + 100], limit))
    return out


def _fp(args, timeout):
    """取数（阶段3·B类残留迁移）：优先统一层 fetch.raw，失败回退本地 npx。"""
    try:
        import sys as _s, os as _o
        _pd = _o.path.dirname(_o.path.abspath(__file__))
        _qp = _o.path.join(_pd, "quant_scripts")
        for _c in (_pd, _qp):
            if _c not in _s.path:
                _s.path.insert(0, _c)
        from fetch import raw as _fraw
        _r = _fraw(args, timeout=timeout)
        if _r and _r.strip() and "执行失败" not in _r:
            return _r
    except Exception:
        pass
    try:
        import subprocess as _sp
        return _sp.run(WESTOCK + list(args), capture_output=True, text=True, timeout=timeout).stdout or ""
    except Exception:
        return ""


def _fb(batch, limit):
    for _ in range(2):
        try:
            _txt = _fp(["kline", ",".join(batch), "--period", "day", "--limit", str(limit)], 600)
            d = parse_kline(_txt)
            if d:
                return d
        except Exception:
            pass
    return {}


def fetch_klines(codes, limit=250):
    """2026-10-14：取数委托统一取数层 fetch.kline。"""
    return fetch_kline_list(codes, limit)


def fetch_names(codes):
    out = {}
    for i in range(0, len(codes), 30):
        try:
            _txt = _fp(["profile", ",".join(codes[i:i + 30])], 200)
            for ln in _txt.splitlines():
                if ln.strip().startswith("|"):
                    p = [x.strip() for x in ln.strip("|").split("|")]
                    if len(p) >= 2 and re.match(r"^(sh|sz)\d{6}$", p[0]):
                        out[p[0]] = p[1]
        except Exception:
            pass
    return out


def judge(code, sd, price, vr, b):
    """返回 (stage, detail)。stage ∈ 合格/出池/淘汰/待确认/无数据

    2026-12-07 变更：
      1) 取消「价格 < 10」淘汰（不限价格）；
      2) 确认后收盘跌破涨停日开盘价 → 出池。
    """
    if not b:
        return "无数据", None
    dates = [x[0] for x in b]
    if sd not in dates:
        return "无数据", None
    t = dates.index(sd)

    def lu(i):
        return i > 0 and b[i - 1][2] > 0 and (b[i][2] / b[i - 1][2] - 1) >= 0.098
    if not lu(t):
        real = next((i for i in range(t, max(0, t - 6), -1) if lu(i)), None)
        if real is None:
            return "淘汰", {"fail": "非涨停"}
        t = real
    if t < 59:
        return "无数据", None
    # 不限价格（原：price < 10 才入池）
    if not (vr is None or 1.5 <= vr <= 4):
        return "淘汰", {"fail": "量比"}
    c_t, v_t = b[t][2], b[t][5]
    o_t = b[t][1]          # 涨停日开盘价（出池基准）
    if t + 3 >= len(b):
        return "待确认", {"c_t": round(c_t, 2)}
    c13 = [b[t + 1][2], b[t + 2][2], b[t + 3][2]]
    h13 = [b[t + 1][3], b[t + 2][3], b[t + 3][3]]
    v13 = [b[t + 1][5], b[t + 2][5], b[t + 3][5]]
    ma60_t = sum(b[i][2] for i in range(t - 59, t + 1)) / 60
    ma60_t3 = sum(b[i][2] for i in range(t - 56, t + 4)) / 60
    ck = {"A2": min(c13) > c_t, "A3": v13[2] < v13[1] < v13[0],
          "A4a": max(h13) / c_t - 1 < 0.09, "A4b": ma60_t3 >= ma60_t, "A5": sum(v13) / 3 < v_t}
    fail = [k for k, v in ck.items() if not v]
    d = {"conf": b[t + 3][0], "c_t": round(c_t, 2), "open_t": round(o_t, 2),
         "last": round(b[-1][2], 2),
         "r5": round((b[t + 8][2] / b[t + 3][2] - 1) * 100, 2) if t + 8 < len(b) else ""}
    if fail:
        return "淘汰", {**d, "fail": ",".join(fail)}
    # 确认后是否收盘跌破涨停日开盘价
    for i in range(t + 4, len(b)):
        if b[i][2] < o_t:
            d.update({"brk_date": b[i][0], "brk_close": round(b[i][2], 2),
                      "brk_gap": round((b[i][2] / o_t - 1) * 100, 2),
                      "since_brk": round((b[-1][2] / b[i][2] - 1) * 100, 2)})
            return "出池", d
    return "合格", d


def _px(v):
    """价格格式化：<15 元标红（HTML font，KB 渲染可见；同时保留原始数字）。"""
    try:
        x = float(v)
    except Exception:
        return str(v) if v not in (None, "") else "-"
    s = f"{x:.2f}"
    if x < RED_PRICE:
        return f"<font color=\"red\">**{s}**</font>"
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-08-01")
    ap.add_argument("--date", default=None, help="输出文件名日期，默认今天")
    ap.add_argument("--signals", default=os.path.join(OUT, "wangzhe_signals.csv"))
    ap.add_argument("--limit", type=int, default=250)
    a = ap.parse_args()
    from datetime import datetime, timezone, timedelta
    today = a.date or datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")

    if not os.path.exists(a.signals):
        log(f"[ERR] 信号库不存在: {a.signals}")
        sys.exit(1)
    rows = [r for r in csv.DictReader(open(a.signals, encoding="utf-8")) if r.get("signal_date", "") >= a.since]
    log(f"[INFO] 窗口 {a.since} 起：信号 {len(rows)} 条")

    codes = sorted({r["code"] for r in rows})
    log(f"[INFO] 拉取日线 {len(codes)} 只…")
    kl = fetch_klines(codes, a.limit)
    log(f"[INFO] 日线 {len(kl)} 只")

    stat = defaultdict(int)
    ok, out_pool, pend = [], [], []
    for r in rows:
        st, d = judge(r["code"], r["signal_date"], _f(r.get("price")), _f(r.get("vol_ratio")), kl.get(r["code"]))
        stat[st] += 1
        if st == "合格":
            ok.append((r, d))
        elif st == "出池":
            out_pool.append((r, d))
        elif st == "待确认":
            pend.append((r, d))

    log(f"[INFO] 漏斗：窗口 {len(rows)} → 在池 {len(ok)} | 出池 {len(out_pool)} | 淘汰 {stat['淘汰']} "
        f"| 待确认 {len(pend)} | 无数据 {stat['无数据']}")

    names = {}
    nm = {}
    for r in rows:
        if r.get("name"):
            nm[r["code"]] = r["name"]

    def _dedup(items):
        by = defaultdict(list)
        for r, d in items:
            by[r["code"]].append((r, d))
        return by

    by_ok = _dedup(ok)
    by_out = _dedup(out_pool)
    # 同一标的同时出现在在池与出池时，以在池为准（不同信号批次）
    for c in list(by_out):
        if c in by_ok:
            by_out.pop(c, None)

    all_codes = sorted(set(by_ok) | set(by_out))
    names = fetch_names(all_codes) if all_codes else {}
    nm.update(names)

    def _mk(c, lst):
        lst.sort(key=lambda x: x[1].get("conf", ""), reverse=True)
        r5 = [x[1]["r5"] for x in lst if x[1].get("r5") not in ("", None)]
        d = lst[0][1]
        return {"code": c, "name": nm.get(c, "") or "-", "confirm_date": d.get("conf", ""),
                "times": len(lst), "price": lst[0][0].get("price", ""), "open_t": d.get("open_t", ""),
                "last": d.get("last", ""), "r5": round(sum(r5) / len(r5), 2) if r5 else "",
                "brk_date": d.get("brk_date", ""), "brk_close": d.get("brk_close", ""),
                "brk_gap": d.get("brk_gap", ""), "since_brk": d.get("since_brk", "")}

    pool = [_mk(c, lst) for c, lst in by_ok.items()]
    outs = [_mk(c, lst) for c, lst in by_out.items()]
    pool.sort(key=lambda x: x["confirm_date"], reverse=True)
    outs.sort(key=lambda x: x["brk_date"], reverse=True)

    os.makedirs(OUT, exist_ok=True)
    md = os.path.join(OUT, f"涨停王者_合格标的_{today}.md")
    cs = os.path.join(OUT, f"涨停王者_合格标的_{today}.csv")
    with open(md, "w", encoding="utf-8") as fh:
        fh.write(f"# 涨停王者 · 合格标的（窗口 {a.since} 起）\n\n")
        fh.write(f"> 生成 {today} ｜ 窗口内信号 {len(rows)} 条 → **在池 {len(pool)} 只** / 已出池 {len(outs)} 只"
                 f"（淘汰 {stat['淘汰']} / 待确认 {len(pend)} / 无数据 {stat['无数据']}）\n>\n")
        fh.write("> 口径：涨停 + 首板 + 换手>5% + 量比1.5~4，**不限价格**；A2~A5 确认；"
                 "**确认后收盘跌破涨停日开盘价即出池**。🔴 价格 < 15 元标红。\n\n")
        fh.write("## 一、在池\n\n")
        if pool:
            fh.write("| 代码 | 名称 | 确认日 | 确认次数 | 涨停开盘价 | 信号日价 | 最新价 | 确认后5日均值% |\n")
            fh.write("|---|---|---|---|---|---|---|---|\n")
            for r in pool:
                fh.write(f"| {r['code']} | {r['name']} | {r['confirm_date']} | {r['times']} | "
                         f"{_px(r['open_t'])} | {_px(r['price'])} | {_px(r['last'])} | {r['r5']} |\n")
        else:
            fh.write("（本期无在池标的）\n")
        fh.write("\n## 二、已出池（收盘跌破涨停日开盘价）\n\n")
        if outs:
            fh.write("| 代码 | 名称 | 确认日 | 涨停开盘价 | 出池日 | 出池价 | 出池幅度% | 最新价 | 出池后至今% |\n")
            fh.write("|---|---|---|---|---|---|---|---|---|\n")
            for r in outs:
                fh.write(f"| {r['code']} | {r['name']} | {r['confirm_date']} | {_px(r['open_t'])} | "
                         f"{r['brk_date']} | {_px(r['brk_close'])} | {r['brk_gap']} | {_px(r['last'])} | {r['since_brk']} |\n")
        else:
            fh.write("（本期无出池标的）\n")
    with open(cs, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["code", "name", "status", "confirm_date", "times", "price", "open_t",
                                           "last", "r5", "brk_date", "brk_close", "brk_gap", "since_brk", "low15"])
        w.writeheader()
        for r in pool:
            w.writerow({**r, "status": "在池", "low15": 1 if _f(r["price"]) is not None and _f(r["price"]) < RED_PRICE else 0})
        for r in outs:
            w.writerow({**r, "status": "已出池", "low15": 1 if _f(r["price"]) is not None and _f(r["price"]) < RED_PRICE else 0})
    log(f"[OK] {md}")
    log(f"[OK] {cs}")
    log(f"[SUMMARY] 在池 {len(pool)} / 出池 {len(outs)} / 淘汰 {stat['淘汰']} / 待确认 {len(pend)} / 无数据 {stat['无数据']}")
    for r in pool[:20]:
        log(f"   [在池] {r['code']} {r['name']} 确认日{r['confirm_date']} 价{r['price']}")
    for r in outs[:20]:
        log(f"   [出池] {r['code']} {r['name']} 出池日{r['brk_date']} {r['brk_close']} ({r['brk_gap']}%)")


if __name__ == "__main__":
    main()
