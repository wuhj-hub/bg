#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全市场强度快照（CI 版）

取数：westock-data-skillhub 批量 kline（100/批，真实 amount）
计算：复用 beast_strength.py 的 build_snapshot（RSV/SSV/RSL/RSR/趋势模板/HOLD/枢轴）
产出：<out>/strength_snapshot.csv（精简列，供 beast_screener 预筛读取）

用法：
  python3 beast_snapshot_ci.py --universe all_mainboard.csv --out outputs
"""
import argparse
import csv
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import beast_strength as bs  # noqa: E402

SLIM = ["code", "name", "date", "close", "rsr", "rsva", "ssv_pct", "rsv_pct",
        "trend_pass", "hold", "pivot", "pivot_days", "pivot_price", "dist_lb_pct"]


def bin_cmd():
    p = shutil.which("westock-data-skillhub")
    return [p] if p else ["npx", "-y", "westock-data-skillhub@1.0.3"]


def norm(code):
    c = str(code).strip().lower()
    if c[:2] in ("sh", "sz", "bj"):
        return c
    if len(c) != 6 or not c.isdigit():
        return c
    if c[0] == "6":
        return "sh" + c
    if c[0] in ("4", "8") or c[:2] == "92":
        return "bj" + c
    return "sz" + c


def sina_total():
    """新浪 hs_a 股票总数（用于校验分页是否取全）"""
    u = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
         "Market_Center.getHQNodeStockCount?node=hs_a")
    try:
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0",
                                                 "Referer": "https://finance.sina.com.cn"})
        t = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore")
        m = re.search(r"(\d{3,6})", t)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def _sina_page(page):
    import json as _json
    u = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
         "Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1&node=hs_a" % page)
    for k in range(3):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0",
                                                     "Referer": "https://finance.sina.com.cn"})
            return _json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore"))
        except Exception:
            time.sleep(0.8 + k)
    return None


def sina_all():
    """新浪沪深全A（含北交所），带总数校验与失败页补拉"""
    total = sina_total()
    out, seen, bad = [], set(), []
    for page in range(1, 70):
        arr = _sina_page(page)
        if arr is None:
            bad.append(page)
            continue
        if not arr:
            break
        for it in arr:
            c = str(it.get("code", ""))
            if len(c) == 6 and c.isdigit() and c not in seen:
                seen.add(c)
                out.append((c, str(it.get("name", ""))))
        if len(arr) < 100:
            break
    for page in bad:                      # 失败页补拉
        arr = _sina_page(page)
        if not arr:
            continue
        for it in arr:
            c = str(it.get("code", ""))
            if len(c) == 6 and c.isdigit() and c not in seen:
                seen.add(c)
                out.append((c, str(it.get("name", ""))))
    miss = (total - len(out)) if total else 0
    print("新浪 hs_a 总数 %s ｜ 实取 %d ｜ 缺失 %d ｜ 失败页 %s"
          % (total or "?", len(out), miss, bad or "无"), flush=True)
    return out


def load_universe(path):
    """返回 [(6位代码, 名称)]；path="all" 用新浪沪深全A"""
    if path == "all":
        return sina_all()
    out, seen = [], set()
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.reader(f):
            if not row:
                continue
            code = name = ""
            for cell in row:
                m = re.search(r"(\d{6})", str(cell))
                if m:
                    code = m.group(1)
                    break
            if not code or code in seen:
                continue
            seen.add(code)
            for cell in row:
                s = str(cell).strip()
                if s and not re.fullmatch(r"[\d.]+", s) and len(s) <= 8 and s != code:
                    name = s
                    break
            out.append((code, name))
    return out


def run_ws(args, timeout=300):
    try:
        r = subprocess.run(bin_cmd() + args, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            return ""
        return r.stdout
    except Exception:
        return ""


def parse_md(text):
    """解析 westock markdown 表格 → {sym: DataFrame}"""
    rows = {}
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if len(parts) < 8 or parts[0] in ("symbol", "") or set(parts[0]) <= set("-"):
            continue
        try:
            rec = (parts[1], float(parts[2]), float(parts[3]), float(parts[4]),
                   float(parts[5]), float(parts[6]), float(parts[7]))
        except (ValueError, IndexError):
            continue
        rows.setdefault(parts[0], []).append(rec)
    out = {}
    for sym, rs in rows.items():
        df = pd.DataFrame(rs, columns=["date", "open", "close", "high", "low", "volume", "amount"])
        df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)
        out[sym] = df
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="all", help="all=新浪沪深全A；或 csv 路径")
    ap.add_argument("--limit", type=int, default=0, help="0=全部")
    ap.add_argument("--days", type=int, default=250)
    ap.add_argument("--batch", type=int, default=100)
    ap.add_argument("--n", type=int, default=144)
    ap.add_argument("--out", default="outputs")
    args = ap.parse_args()

    pairs = load_universe(args.universe)
    shsz = [(c, n) for c, n in pairs if c[:2] in ("60", "00", "30", "68")]
    bjp = [(c, n) for c, n in pairs if c[:2] not in ("60", "00", "30", "68")]
    if args.limit > 0:
        shsz = shsz[:args.limit]
    print("沪深 %d 只 + 北交所 %d 只" % (len(shsz), len(bjp)), flush=True)

    t0 = time.time()

    def grab(plist, tag):
        out = {}
        for i in range(0, len(plist), args.batch):
            chunk = plist[i:i + args.batch]
            txt = run_ws(["kline", ",".join(norm(c) for c, _ in chunk),
                          "--period", "day", "--limit", str(args.days)])
            got = parse_md(txt)
            for c, name in chunk:
                df = got.get(norm(c))
                if df is not None and len(df) >= 30:
                    out[c] = (name, df)
            print("  %s %d/%d 累计 %d  %.0fs" % (tag, min(i + args.batch, len(plist)),
                                                len(plist), len(out), time.time() - t0), flush=True)
            time.sleep(0.3)
        return out

    data = grab(shsz, "沪深")
    data_bj = grab(bjp, "北交所") if bjp else {}
    data_all = dict(data)
    data_all.update(data_bj)
    print("取数完成：沪深 %d + 北交所 %d，%.0fs" % (len(data), len(data_bj), time.time() - t0), flush=True)
    fail = len(shsz) - len(data) + len(bjp) - len(data_bj)

    if len(data) < 30:
        print("有效样本过少（%d），放弃" % len(data))
        return
    print("取数完成 %d 只，%.0fs" % (len(data), time.time() - t0), flush=True)

    # 基准：当日全市场收盘价算术平均（等同通达信 880003 平均股价）
    try:
        frames = [df[["date", "close"]] for _, df in data_all.values()]
        big = pd.concat(frames, ignore_index=True)
        big["close"] = pd.to_numeric(big["close"], errors="coerce")
        idx = big[big["close"] > 0].groupby("date")["close"].mean().reset_index()
        print("基准: 自建平均股价（等同 880003）%d 日，最新 %.2f" % (len(idx), idx["close"].iloc[-1]), flush=True)
    except Exception as e:
        print("自建基准失败，回退上证指数: %s" % e)
        try:
            idx = bs.fetch_index("1A0001")
        except Exception as e2:
            print("指数获取失败: %s" % e2)
            return

    latest = max(str(df["date"].iloc[-1]) for _, df in data.values())
    cut = (pd.Timestamp(latest) - pd.Timedelta(days=5)).strftime("%Y-%m-%d")
    snap = bs.build_snapshot(data, idx, N=args.n, min_date=cut, exclude_st=True)
    if snap.empty:
        print("快照为空")
        return

    os.makedirs(args.out, exist_ok=True)
    cols = [c for c in SLIM if c in snap.columns]
    path = os.path.join(args.out, "strength_snapshot.csv")
    snap[cols].to_csv(path, index=False, encoding="utf-8-sig")

    rsr = snap["rsr"].astype(float)
    hi = int((rsr >= 85).sum())
    print("完成：%d 只有效，数据日 %s，RSR 中位 %.1f，≥85 共 %d 只（%.1f%%）→ %s"
          % (len(snap), snap["date"].max(), rsr.median(), hi, hi * 100.0 / len(snap), path))


if __name__ == "__main__":
    main()
