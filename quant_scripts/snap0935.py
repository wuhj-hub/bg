#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
snap0935.py —— 09:35 全市场快照采集（验证羊哥「开盘后资金表态向上」，2026-12-30 建）
=============================================================================
背景：羊哥公开课第 3 节「集合竞价抓涨停」三条件 = ①竞价图无卖压 ②红盘开 ③竞价金额够
      ④**开盘后资金表态向上**。④ 用日线数据无法验证（用收盘近似=前视偏差），只能前瞻采集。
      本脚本每交易日 09:35 抓一次全市场快照 → 后续可回测「红盘开 + 竞价强度 + 9:35 表态」
      的组合期望（买入价 = 9:35 价，最贴近真实可执行）。

数据源：腾讯行情快照（qt.gtimg.cn，GBK，批量 80 只 / 12 线程，全市场 ~30 秒）
        复用 jingjia_path 的 load_pool / snap / _parse_full（同一实现，避免第二套解析）

产物：data/snap0935/snap0935_{YYYY-MM-DD}.csv
      columns: date,code,name,prev,open,price,chg_pct,gap_pct,post_pct,amt_wan,ts,degraded
        gap_pct  = 今开 / 昨收 - 1        （红盘开判据）
        post_pct = 现价 / 今开 - 1        （「开盘后表态」判据）
        amt_wan  = 09:35 累计成交额（万元）

用法：
  python3 quant_scripts/snap0935.py --universe all_mainboard.csv          # 09:35 定时跑
  python3 quant_scripts/snap0935.py --universe all_mainboard.csv --force  # 忽略时间窗（补采/测试）
"""
import os, sys, csv, argparse, time
from datetime import datetime, timezone, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

BJ = timezone(timedelta(hours=8))
WIN_START = (9, 28)      # 早于此不采（还没开盘）
WIN_SOFT = (9, 50)       # 晚于此 → 标 degraded=1（不是 9:35 了，但数据仍有参考价值）
WIN_END = (10, 30)       # 晚于此 → 直接放弃（离 9:35 太远）


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="all_mainboard.csv")
    ap.add_argument("--out-dir", default="data/snap0935")
    ap.add_argument("--force", action="store_true", help="忽略时间窗（补采/测试）")
    ap.add_argument("--no-commit-ts", action="store_true")
    a = ap.parse_args()

    now = datetime.now(BJ)
    hhmm = (now.hour, now.minute)
    if not a.force:
        if hhmm < WIN_START:
            print("[snap0935] 未到采集时段（%s，窗口 09:28~09:50）→ 跳过" % now.strftime("%H:%M"))
            return 0
        if hhmm > WIN_END:
            print("[snap0935] 已过采集窗口（%s，窗口 09:28~09:50）→ 跳过" % now.strftime("%H:%M"))
            return 0
    degraded = 1 if (hhmm > WIN_SOFT) else 0    # 非 09:35 时点（含 --force 补采）一律标 degraded

    import jingjia_path as jp
    pool = jp.load_pool(a.universe)
    if not pool:
        print("[snap0935] 股票池为空:", a.universe)
        return 1
    t0 = time.time()
    snap = jp.snap([w for _, _, w in pool])
    print("[snap0935] 池 %d 只，抓到 %d 只，用时 %.1fs，时点 %s%s" % (
        len(pool), len(snap), time.time() - t0, now.strftime("%H:%M:%S"),
        "（degraded：非 09:35）" if degraded else ""))

    date = now.strftime("%Y-%m-%d")
    ts = now.strftime("%H:%M:%S")
    os.makedirs(a.out_dir, exist_ok=True)
    path = os.path.join(a.out_dir, "snap0935_%s.csv" % date)
    rows = []
    for c6, nm, w in pool:
        d = snap.get(c6)
        if not d:
            continue
        prev, op, px = d.get("prev") or 0, d.get("open") or 0, d.get("price") or 0
        if prev <= 0 or op <= 0 or px <= 0:
            continue
        rows.append({
            "date": date, "code": c6, "name": d.get("name") or nm,
            "prev": round(prev, 3), "open": round(op, 3), "price": round(px, 3),
            "chg_pct": round((px / prev - 1) * 100, 3),
            "gap_pct": round((op / prev - 1) * 100, 3),
            "post_pct": round((px / op - 1) * 100, 3),
            "amt_wan": round(d.get("amt") or 0, 1),
            "ts": ts, "degraded": degraded,
        })
    cols = ["date", "code", "name", "prev", "open", "price", "chg_pct", "gap_pct",
            "post_pct", "amt_wan", "ts", "degraded"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=cols)
        wr.writeheader()
        wr.writerows(rows)
    print("[snap0935] 写入 %s（%d 行）" % (path, len(rows)))
    if rows:
        up = sum(1 for r in rows if r["post_pct"] > 0)
        red = sum(1 for r in rows if r["gap_pct"] > 0)
        both = sum(1 for r in rows if r["gap_pct"] > 0 and r["post_pct"] > 0)
        print("[snap0935] 红盘开 %d（%.0f%%）｜9:35 高于开盘 %d（%.0f%%）｜红盘开且高于开盘 %d（%.0f%%）" % (
            red, 100.0 * red / len(rows), up, 100.0 * up / len(rows), both, 100.0 * both / len(rows)))
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
