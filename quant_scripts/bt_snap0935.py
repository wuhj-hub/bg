#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bt_snap0935.py —— 回测「红盘开 + 竞价强度 + 9:35 开盘表态」（羊哥竞价抓涨停三条件的可执行版）
=====================================================================================
输入：
  data/snap0935/snap0935_*.csv   09:35 快照（snap0935.py 产出：prev/open/price/gap_pct/post_pct/amt_wan）
  data/jingjia_auction.csv       09:25 竞价库（date,code,open,vol,amt,src）→ 竞价额（元）
  新浪日线（复用 yitong_midline_scan.fetch_all_daily）→ 昨日成交额（近似=量×收盘）、当日收盘

口径（可执行）：
  ① 红盘开       gap_pct > 0
  ② 竞价强度     竞价额 / 昨日成交额 ≥ 5%（或 10%）
  ③ 开盘后表态   9:35 价 > 开盘价（post_pct > 0）
  买入价 = 9:35 快照价（看到表态之后才买，不含前视）
  收益   = 当日收盘 / 9:35 价 − 1；超额 = 相对当日全市场等权
⚠️ 回测时点：新浪日线 T+1 才含当日K线 → 当天 09:35 的快照**次日起**才能算「9:35→收盘」收益。
用法：
  python3 quant_scripts/bt_snap0935.py                 # 默认全部日
  python3 quant_scripts/bt_snap0935.py --min-days 10   # 样本不足则只提示
"""
import os, sys, csv, glob, argparse, statistics as st
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def wcode(c6):
    c6 = str(c6).zfill(6)
    if c6[0] == "6":
        return "sh" + c6
    if c6[0] in "489":
        return "bj" + c6
    return "sz" + c6


def limit_pct(c6):
    return 19.5 if c6.startswith(("300", "301", "688")) else 9.7


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snap-dir", default="data/snap0935")
    ap.add_argument("--auction", default="data/jingjia_auction.csv")
    ap.add_argument("--min-days", type=int, default=5)
    ap.add_argument("--workers", type=int, default=12)
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.snap_dir, "snap0935_*.csv")))
    if not files:
        print("[bt0935] 还没有快照文件（%s）→ 先跑 snap0935.py" % a.snap_dir)
        return 0
    snaps = []
    for f in files:
        with open(f, newline="", encoding="utf-8") as fh:
            snaps += [r for r in csv.DictReader(fh)
                      if r.get("code") and str(r.get("degraded", "0")) not in ("1", "True", "true")]
    days = len({r["date"] for r in snaps})
    print("[bt0935] 快照 %d 天 / %d 行" % (days, len(snaps)))
    if days < a.min_days:
        print("[bt0935] 天数 %d < 门槛 %d → 样本不足，先积累（每天 09:35 自动采）" % (days, a.min_days))
        return 0

    auc = {}
    if os.path.exists(a.auction):
        with open(a.auction, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                try:
                    auc[(r["date"], r["code"].zfill(6))] = float(r["amt"] or 0)
                except Exception:
                    continue
    codes = sorted({r["code"] for r in snaps})
    print("[bt0935] 取日线 %d 只（新浪，datalen=120）…" % len(codes))
    import yitong_midline_scan as ym
    items = [(wcode(c), "") for c in codes]
    bars = ym.fetch_all_daily(items, workers=a.workers, datalen=120)
    bmap = {}
    for w, bs in bars.items():
        bmap[w[-6:]] = {b[0]: b for b in bs}
    day_chg = defaultdict(list)
    recs = []
    for r in snaps:
        c6 = r["code"].zfill(6)
        b = bmap.get(c6)
        if not b:
            continue
        sb = b.get(r["date"])
        if not sb:
            continue
        ds = sorted(b.keys())
        i = ds.index(r["date"])
        if i == 0:
            continue
        pb = b[ds[i - 1]]
        close = sb[4]
        try:
            px = float(r["price"])
        except Exception:
            continue
        if px <= 0 or pb[4] <= 0:
            continue
        prev_amt = pb[5] * pb[4]
        amt = auc.get((r["date"], c6), 0.0)
        ratio = (amt / prev_amt * 100) if prev_amt > 0 else None
        prev_c = float(r["prev"])
        ret = (close / px - 1) * 100
        lim = round(prev_c * (1 + limit_pct(c6) / 100.0), 2)
        recs.append(dict(date=r["date"], code=c6, gap=float(r["gap_pct"]), post=float(r["post_pct"]),
                         ratio=ratio, ret=ret, zt=(close >= lim - 0.011)))
        day_chg[r["date"]].append((close / prev_c - 1) * 100)
    if not recs:
        print("[bt0935] 无可匹配样本。注意：新浪日线**不含当日K线**（T+1 才补上）→ "
              "当日 09:35 的快照要次日（或收盘后再过一天）才能回测；若快照日是非交易日也会空。")
        return 0
    mkt = {k: st.mean(v) for k, v in day_chg.items()}
    for x in recs:
        x["exc"] = x["ret"] - mkt.get(x["date"], 0)

    def rep(name, f):
        g = [x for x in recs if f(x)]
        if len(g) < 30:
            print("%-34s n=%5d（少）" % (name, len(g)))
            return
        r = [x["ret"] for x in g]
        byday = defaultdict(list)
        for x in g:
            byday[x["date"]].append(x["exc"])
        dm = [st.mean(v) for v in byday.values()]
        t = st.mean(dm) / (st.stdev(dm) / len(dm) ** 0.5) if len(dm) > 1 else 0.0
        print("%-34s n=%5d 均值%+6.2f%% 中位%+6.2f%% 胜率%4.1f%% 超额%+6.2f%% 聚类t=%+.2f 涨停率%.1f%%" % (
            name, len(g), st.mean(r), st.median(r), 100 * sum(1 for v in r if v > 0) / len(r),
            st.mean(dm), t, 100 * sum(1 for x in g if x["zt"]) / len(g)))

    print("== 基准：快照内全市场 9:35→收盘 ==")
    rep("全部", lambda x: True)
    rep("红盘开", lambda x: x["gap"] > 0)
    rep("红盘开+占比≥5%", lambda x: x["gap"] > 0 and (x["ratio"] or 0) >= 5)
    rep("红盘开+占比≥5%+9:35>开盘", lambda x: x["gap"] > 0 and (x["ratio"] or 0) >= 5 and x["post"] > 0)
    rep("红盘开+占比≥5%+9:35≤开盘", lambda x: x["gap"] > 0 and (x["ratio"] or 0) >= 5 and x["post"] <= 0)
    rep("红盘开+占比≥10%+9:35>开盘", lambda x: x["gap"] > 0 and (x["ratio"] or 0) >= 10 and x["post"] > 0)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
