#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""集合竞价路径采样 + 形态识别（2026-12-25 新建）

背景：用户看到通达信 L2「竞价最后匹配价」「开盘抢筹」= (开盘价-竞价最后匹配价)/最后匹配价×100，
  想知道「无量/成交额不大的缓慢抬升」「一字竞价」这类竞价形态能不能每天跟踪。
  L2 的历史逐笔不落盘、免费源又没有 9:15~9:25 的分钟线（腾讯/新浪分钟线都从 0930 起），
  所以只能「自己采」：09:15~09:25 期间用腾讯行情快照反复采样，快照里的「现价」就是竞价虚拟匹配价。

用法：
  # 交易日 09:14 启动，采到 09:25:00 自动结束并出形态报告
  python3 quant_scripts/jingjia_path.py --universe all_mainboard.csv --run
  # 自测（不管时钟，跑 N 轮就出结果；用当前快照当数据）
  python3 quant_scripts/jingjia_path.py --universe all_mainboard.csv --run --dry-run --rounds 2 --gap 2
  # 收盘后回填收益（最近 3 天）+ 出跟踪报告（workflow 15:10 那次 schedule 跑）
  python3 quant_scripts/jingjia_path.py --backfill 3 --track-report

产物：
  data/jingjia_path/jingjia_path_{date}.json.gz   当日全部采样（ticks: [{ts, px{code:price}}] + final{code:{open,amt,limit_up,prev}}）
  data/jingjia_shape.csv                          逐日形态表（追加；不含「其他」；含 r0/r1o/r1c 收益列，收盘后回填）
  outputs/竞价形态跟踪_{date}.md                  按形态分组的收益跟踪（r0/r1c 均值·胜率·按日聚类 t）
  outputs/竞价形态_{date}.md                      形态报告（一字竞价 / 无量缓抬 / 有量缓抬 / 尾盘抢筹 / 冲高回落）

形态口径（相对昨收 pc，采样序列 P=匹配价，n=样本数，O=9:25 今开价，AMT=竞价金额）：
  rel_range = (max(P)-min(P))/pc*100        竞价期间价格波动幅度(%)
  up_ratio  = 上台阶次数 / (上台阶+下台阶)
  first_chg = P[0]/pc-1, open_chg = O/pc-1, tail = O/P[-1]-1（= 开盘抢筹%）
  ① 一字竞价   rel_range <= 0.15 且 n>=4  →  一字涨停(O>=涨停价) / 一字高开 / 一字平开 / 一字低开
  ② 缓慢抬升   rel_range >= 0.40 且 上台阶>=2 且 up_ratio >= 0.60 且 open_chg >= 0.30
               且 (open_chg-first_chg) >= 0.30 且 单步最大 <= 1.0%（排除「只最后一跳」的尾盘抢筹）
               → 无量缓抬(AMT < 1000 万) / 有量缓抬
  ③ 尾盘抢筹   tail2 >= 0.50% 或 tail >= 0.50%（尾盘 2 分钟 / 最后 1 分钟被拉起来；tail2=今开/09:23 前最后样本-1）
  ④ 阶梯跳升   非缓抬（上台阶<2 或单步过大）但 首样→开盘 ≥ 0.50%
  ⑤ 冲高回落   (max(P)-O)/O*100 >= 0.50%（竞价冲到高位再被砸下来）
  ⑥ 其他
  （互斥，优先级 ①>②>③>④>⑤；csv 保留全部原始特征列可自行复算）
"""
import argparse
import csv
import gzip
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

BJ = timezone(timedelta(hours=8))
GTIMG_URL = "https://qt.gtimg.cn/q="
GTIMG_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com"}

BATCH = 80
THREADS = 12
SAMPLE_GAP = 20          # 每轮间隔（秒）
AMT_NOWEIGHT_MAX = 1000  # 「无量」阈值：竞价金额 < 1000 万


def now_bj():
    return datetime.now(BJ)


def wcode(c6):
    c6 = str(c6).strip()
    if c6[:2] in ("sh", "sz", "bj"):
        return c6
    if c6[0] == "6":
        return "sh" + c6
    if c6[0] in ("4", "8", "9"):
        return "bj" + c6
    return "sz" + c6


def load_pool(path):
    """all_mainboard.csv → [(code6, name, wcode)]"""
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        rd = csv.reader(f)
        head = next(rd, None)
        for r in rd:
            if not r or not r[0].strip():
                continue
            c = r[0].strip()
            if not c.isdigit():
                c = c[-6:]
            nm = (r[1].strip() if len(r) > 1 else "")
            out.append((c, nm, wcode(c)))
    return out


def _fetch_raw(batch, timeout=12):
    url = GTIMG_URL + ",".join(batch)
    for k in range(2):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=GTIMG_HEADERS),
                                          timeout=timeout).read().decode("gbk", "replace")
        except Exception:
            time.sleep(0.3 + 0.3 * k)
    return ""


def _parse_full(raw):
    """腾讯快照 → {code6: dict(price, prev, open, vol, amt, b1v, a1v, limit_up)}
    字段位：1名称 3现价 4昨收 5今开 6成交量(手) 10买一量 20卖一量 37成交额(万) 47涨停价"""
    out = {}
    for seg in (raw or "").split(";"):
        seg = seg.strip()
        if not seg.startswith("v_") or '="' not in seg:
            continue
        try:
            val = seg.split('="', 1)[1].rstrip('"')
            f = val.split("~")
            if len(f) < 6 or not f[2]:
                continue

            def _f(i, d=0.0):
                try:
                    return float(f[i])
                except Exception:
                    return d
            out[f[2]] = {"name": f[1], "price": _f(3), "prev": _f(4), "open": _f(5),
                         "vol": _f(6), "b1v": _f(10), "a1v": _f(20),
                         "amt": _f(37), "limit_up": _f(47)}
        except Exception:
            continue
    return out


def snap(pool_w):
    """并发抓一轮全市场快照 → {code6: {...}}"""
    batches = [pool_w[i:i + BATCH] for i in range(0, len(pool_w), BATCH)]
    out = {}
    with ThreadPoolExecutor(max_workers=THREADS) as ex:
        for recs in ex.map(lambda b: _parse_full(_fetch_raw(b)), batches):
            out.update(recs)
    return out


# ---------------- 形态识别 ----------------
def analyse(ticks, final, names):
    """ticks=[{'ts','px':{code:price}}]  final={code:{open,amt,limit_up,prev}}
    → [dict(code,name,...)]"""
    codes = set()
    for t in ticks:
        codes |= set(t["px"].keys())
    rows = []
    for c in sorted(codes):
        prs = [(t["ts"], t["px"][c]) for t in ticks if c in t["px"] and t["px"][c] > 0]
        P = [p for _, p in prs]
        if len(P) < 2:
            continue
        f = final.get(c) or {}
        pc = f.get("prev") or 0
        op = f.get("open") or 0
        if pc <= 0 or op <= 0:
            continue
        lu = f.get("limit_up") or 0
        amt_wan = f.get("amt") or 0
        pmax, pmin = max(P), min(P)
        up = sum(1 for i in range(1, len(P)) if P[i] > P[i - 1] + 1e-9)
        dn = sum(1 for i in range(1, len(P)) if P[i] < P[i - 1] - 1e-9)
        steps = [abs(P[i] - P[i - 1]) / pc * 100 for i in range(1, len(P))]
        rel_range = (pmax - pmin) / pc * 100
        first_chg = P[0] / pc * 100 - 100
        last_chg = P[-1] / pc * 100 - 100
        open_chg = op / pc * 100 - 100
        tail = (op / P[-1] - 1) * 100
        # 尾盘 2 分钟（≤09:23:00 的最后一个样本 → 今开）的抬升幅度；采样收尾点越靠 9:25，tail 越接近 0
        ref = P[0]
        for _ts, _p in prs:
            if _ts <= "09:23:00":
                ref = _p
        tail2 = (op / ref - 1) * 100 if ref > 0 else 0
        up_ratio = up / (up + dn) if (up + dn) else 0
        step_max = max(steps) if steps else 0
        # ── 分类（互斥，优先级 ①>②>③>④）──
        kind, sub = "其他", ""
        if len(P) >= 4 and rel_range <= 0.15:
            kind = "一字竞价"
            if lu and op >= lu - 0.011:
                sub = "一字涨停"
            elif open_chg >= 1:
                sub = "一字高开"
            elif open_chg <= -1:
                sub = "一字低开"
            else:
                sub = "一字平开"
        elif (rel_range >= 0.40 and up >= 2 and up_ratio >= 0.60 and open_chg >= 0.30
              and (open_chg - first_chg) >= 0.30 and step_max <= 1.0):
            kind = "缓慢抬升"
            sub = "无量缓抬" if amt_wan < AMT_NOWEIGHT_MAX else "有量缓抬"
        elif max(tail, tail2) >= 0.50:
            kind, sub = "尾盘抢筹", "末2分钟%+.2f%%" % tail2
        elif (open_chg - first_chg) >= 0.50 and up >= 1:
            kind, sub = "阶梯跳升", "跳升%+.2f%%" % (open_chg - first_chg)
        elif (pmax - op) / op * 100 >= 0.50:
            kind, sub = "冲高回落", "最高%.2f%%→开盘%.2f%%" % ((pmax / pc * 100 - 100), open_chg)
        rows.append(dict(code=c, name=names.get(c, f.get("name", c)), kind=kind, sub=sub,
                         n=len(P), first_chg=first_chg, last_chg=last_chg, open_chg=open_chg,
                         rel_range=rel_range, up_ratio=up_ratio, step_max=step_max,
                         tail=tail, tail2=tail2, amt_wan=amt_wan,
                         pmax=pmax, pmin=pmin, open=op, pc=pc))
    return rows


def render(rows, date, ticks, pool_n):
    L = ["# 竞价形态 · %s" % date, ""]
    ts = [t["ts"] for t in ticks]
    cov = [t.get("n", 0) for t in ticks]
    L.append("- 采样：%s ~ %s，共 **%d 轮**；每轮覆盖 %d~%d 只（池 %d 只）" % (
        ts[0] if ts else "-", ts[-1] if ts else "-", len(ts), min(cov) if cov else 0,
        max(cov) if cov else 0, pool_n))
    if ticks:
        L.append("- 口径：腾讯快照「现价」= 集合竞价虚拟匹配价；`开盘%`=今开/昨收−1；"
                 "`抢筹%`=今开/最后匹配价−1；`波动`=竞价期间最高−最低（相对昨收）")
    L.append("")
    # 分布
    cnt = {}
    for r in rows:
        cnt.setdefault(r["kind"], []).append(r)
    L.append("## 一、形态分布")
    L.append("")
    L.append("| 形态 | 只数 | 占比 |")
    L.append("|---|---|---|")
    tot = max(len(rows), 1)
    for k in ("一字竞价", "缓慢抬升", "尾盘抢筹", "阶梯跳升", "冲高回落", "其他"):
        xs = cnt.get(k) or []
        L.append("| %s | %d | %.1f%% |" % (k, len(xs), 100.0 * len(xs) / tot))
    L.append("")

    def _tbl(xs, cols, maxn=40):
        out = ["| " + " | ".join(c[0] for c in cols) + " |", "|" + "---|" * len(cols)]
        for r in xs[:maxn]:
            out.append("| " + " | ".join(c[1](r) for c in cols) + " |")
        if len(xs) > maxn:
            out.append("| … 共 %d 只（表内只列前 %d） |" % (len(xs), maxn))
        return out

    A = sorted(cnt.get("一字竞价") or [], key=lambda r: -r["amt_wan"])
    L.append("## 二、一字竞价（%d 只）" % len(A))
    L.append("")
    if A:
        L += _tbl(A, [("代码", lambda r: r["code"]), ("名称", lambda r: r["name"]),
                      ("类型", lambda r: r["sub"]), ("开盘%", lambda r: "%+.2f%%" % r["open_chg"]),
                      ("匹配价", lambda r: "%.2f" % r["open"]),
                      ("竞价额(万)", lambda r: "%.0f" % r["amt_wan"])], 60)
    else:
        L.append("（无）")
    L.append("")

    B = sorted(cnt.get("缓慢抬升") or [], key=lambda r: (-(r["open_chg"] - r["first_chg"]), -r["amt_wan"]))
    for key, title in (("无量缓抬", "三、缓慢抬升 · **无量**（竞价额<%.0f 万）" % AMT_NOWEIGHT_MAX),
                       ("有量缓抬", "四、缓慢抬升 · 有量")):
        xs = [r for r in B if r["sub"] == key]
        L.append("## %s（%d 只）" % (title, len(xs)))
        L.append("")
        if xs:
            L += _tbl(xs, [("代码", lambda r: r["code"]), ("名称", lambda r: r["name"]),
                           ("首样%", lambda r: "%+.2f%%" % r["first_chg"]),
                           ("开盘%", lambda r: "%+.2f%%" % r["open_chg"]),
                           ("抬升pp", lambda r: "%+.2f" % (r["open_chg"] - r["first_chg"])),
                           ("单步max", lambda r: "%.2f%%" % r["step_max"]),
                           ("竞价额(万)", lambda r: "%.0f" % r["amt_wan"]),
                           ("样本", lambda r: str(r["n"]))], 30)
        else:
            L.append("（无）")
        L.append("")

    C = sorted(cnt.get("尾盘抢筹") or [], key=lambda r: -max(r["tail"], r["tail2"]))
    L.append("## 五、尾盘抢筹（末 2 分钟或最后 1 分钟拉升≥0.5%%，%d 只）" % len(C))
    L.append("")
    if C:
        L += _tbl(C, [("代码", lambda r: r["code"]), ("名称", lambda r: r["name"]),
                      ("末2分钟%", lambda r: "%+.2f%%" % r["tail2"]),
                      ("最后1分钟%", lambda r: "%+.2f%%" % r["tail"]),
                      ("开盘%", lambda r: "%+.2f%%" % r["open_chg"]),
                      ("竞价额(万)", lambda r: "%.0f" % r["amt_wan"])], 30)
    else:
        L.append("（无）")
    L.append("")

    E = sorted(cnt.get("阶梯跳升") or [], key=lambda r: -(r["open_chg"] - r["first_chg"]))
    L.append("## 六、阶梯跳升（非缓抬的单/少步跳升≥0.5%%，%d 只）" % len(E))
    L.append("")
    if E:
        L += _tbl(E, [("代码", lambda r: r["code"]), ("名称", lambda r: r["name"]),
                      ("首样%", lambda r: "%+.2f%%" % r["first_chg"]),
                      ("开盘%", lambda r: "%+.2f%%" % r["open_chg"]),
                      ("单步max", lambda r: "%.2f%%" % r["step_max"]),
                      ("竞价额(万)", lambda r: "%.0f" % r["amt_wan"])], 30)
    else:
        L.append("（无）")
    L.append("")

    D = sorted(cnt.get("冲高回落") or [], key=lambda r: -((r["pmax"] - r["open"]) / r["open"]))
    L.append("## 七、冲高回落（%d 只）" % len(D))
    L.append("")
    if D:
        L += _tbl(D, [("代码", lambda r: r["code"]), ("名称", lambda r: r["name"]),
                      ("明细", lambda r: r["sub"]), ("竞价额(万)", lambda r: "%.0f" % r["amt_wan"])], 30)
    else:
        L.append("（无）")
    L.append("")
    L.append("*说明：形态按 ①一字 > ②缓抬 > ③尾盘抢筹 > ④冲高回落 优先级互斥归类；"
             "原始采样在 data/jingjia_path/jingjia_path_%s.json.gz，可自行复算其它口径。*" % date)
    return "\n".join(L) + "\n"


SHAPE_CSV = os.path.join("data", "jingjia_shape.csv")
SHAPE_COLS = ["date", "code", "name", "kind", "sub", "n", "first_chg", "last_chg", "open_chg",
              "rel_range", "up_ratio", "step_max", "tail", "tail2", "amt_wan", "open", "pc",
              "r0", "r1o", "r1c"]


def _load_shape():
    if not os.path.exists(SHAPE_CSV):
        return [], list(SHAPE_COLS)
    with open(SHAPE_CSV, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        rows = [dict(r) for r in rd]
        return rows, list(rd.fieldnames or SHAPE_COLS)


def _save_shape(rows, cols):
    for c in SHAPE_COLS:
        if c not in cols:
            cols.append(c)
    with open(SHAPE_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in cols})


def backfill(n_days=3):
    """给最近 n_days 天的形态表回填收益（腾讯 fqkline 日线·前复权）：
        r0  = 当日收盘 / 今开 − 1   （09:30 以开盘价买 → 当日收盘，%）
        r1o = 次日开盘 / 今开 − 1   （隔夜跳空）
        r1c = 次日收盘 / 今开 − 1   （拿到次日收盘）
    只回填「缺 r0 / r1o / r1c」的行；次日还没出来的，下一次跑再补。"""
    rows, cols = _load_shape()
    if not rows:
        print("[jjpath] 形态表为空，跳过回填", file=sys.stderr)
        return
    dates = sorted({r["date"] for r in rows})[-max(1, int(n_days)):]
    need = [r for r in rows if r["date"] in dates
            and not (r.get("r0") and r.get("r1o") and r.get("r1c"))]
    if not need:
        print("[jjpath] 最近 %d 天无需回填" % len(dates), file=sys.stderr)
        return
    try:
        from fetch import ext_fqkline
    except Exception as e:
        print("[jjpath] import fetch 失败：%s" % e, file=sys.stderr)
        return
    syms = sorted({wcode(r["code"]) for r in need})
    bars = ext_fqkline(syms, period="day", count=40, fq="qfq", workers=6)
    pos = {s: bs for s, bs in bars.items()}
    dmap = {s: {b["date"]: i for i, b in enumerate(bs)} for s, bs in bars.items()}
    fill = 0
    for r in need:
        s = wcode(r["code"])
        bs = pos.get(s) or []
        i = (dmap.get(s) or {}).get(r["date"])
        if i is None:
            continue
        o = bs[i]["open"]
        if not o:
            continue
        r["r0"] = "%.3f" % ((bs[i]["close"] / o - 1) * 100)
        if i + 1 < len(bs):
            r["r1o"] = "%.3f" % ((bs[i + 1]["open"] / o - 1) * 100)
            r["r1c"] = "%.3f" % ((bs[i + 1]["close"] / o - 1) * 100)
        fill += 1
    _save_shape(rows, cols)
    print("[jjpath] 回填 %d / %d 行（%d 只；日期 %s）" %
          (fill, len(need), len(syms), ",".join(dates)), file=sys.stderr)


def track_report():
    """按形态分组统计已回填的 r0 / r1c（含按日聚类的 t 值，避免同一天共振虚高）。"""
    import statistics
    rows, _ = _load_shape()
    rows = [r for r in rows if r.get("r0")]
    os.makedirs("outputs", exist_ok=True)
    today = now_bj().strftime("%Y-%m-%d")
    fn = os.path.join("outputs", "竞价形态跟踪_%s.md" % today)
    L = ["# 竞价形态 · 收益跟踪 · %s" % today, ""]
    if not rows:
        L.append("（尚无已回填样本）")
        open(fn, "w", encoding="utf-8").write("\n".join(L) + "\n")
        print("[jjpath] 尚无可统计样本", file=sys.stderr)
        return
    dates = sorted({r["date"] for r in rows})
    L.append("- 样本区间：%s ~ %s（%d 个交易日）；口径：今开买 → 当日收盘(r0)、次日收盘(r1c)" % (
        dates[0], dates[-1], len(dates)))
    L.append("")
    L.append("| 形态 | 样本 | 交易日 | 当日均值 | 当日胜率 | 次日收盘均值 | 次日胜率 | r0 聚类t |")
    L.append("|---|---|---|---|---|---|---|---|")

    def gkey(r):
        if r["kind"] == "缓慢抬升":
            return r["sub"] or "缓慢抬升"
        return r["kind"]

    groups = {}
    for r in rows:
        groups.setdefault(gkey(r), []).append(r)
    for k, xs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        r0 = [float(x["r0"]) for x in xs if x.get("r0")]
        r1c = [float(x["r1c"]) for x in xs if x.get("r1c")]
        byd = {}
        for x in xs:
            if x.get("r0"):
                byd.setdefault(x["date"], []).append(float(x["r0"]))
        dm = [sum(v) / len(v) for v in byd.values() if v]
        t = "-"
        if len(dm) >= 3 and statistics.pstdev(dm) > 0:
            t = "%.2f" % (statistics.mean(dm) / (statistics.stdev(dm) / (len(dm) ** 0.5)))
        L.append("| %s | %d | %d | %.2f%% | %.0f%% | %s | %s | %s |" % (
            k, len(xs), len(byd),
            sum(r0) / len(r0) if r0 else 0, 100.0 * sum(1 for v in r0 if v > 0) / len(r0) if r0 else 0,
            ("%.2f%%" % (sum(r1c) / len(r1c))) if r1c else "-",
            ("%.0f%%" % (100.0 * sum(1 for v in r1c if v > 0) / len(r1c))) if r1c else "-", t))
    L.append("")
    L.append("*样本量小（<30）时只看方向不下结论；聚类 t 用「每日等权平均」再算，"
             "避免同一天全市场共振把 t 值虚高。*")
    open(fn, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("[jjpath] 跟踪报告 %s（%d 行）" % (fn, len(rows)), file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="all_mainboard.csv")
    ap.add_argument("--out-dir", default="data/jingjia_path")
    ap.add_argument("--run", action="store_true", help="采样模式（09:15~09:25 循环采样）")
    ap.add_argument("--dry-run", action="store_true", help="自测：不看时钟，跑 --rounds 轮")
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--gap", type=int, default=SAMPLE_GAP)
    ap.add_argument("--start", default="09:15:00")
    ap.add_argument("--end", default="09:25:00")
    ap.add_argument("--backfill", type=int, default=0, help="回填最近 N 天形态表的收益（r0/r1o/r1c）")
    ap.add_argument("--track-report", action="store_true", help="按形态输出收益跟踪报告")
    a = ap.parse_args()

    # 仅回填/报告模式（不采样）
    if not a.run and not a.dry_run:
        if a.backfill:
            backfill(a.backfill)
        if a.track_report:
            track_report()
        return 0

    pool = load_pool(a.universe)
    names = {c: nm for c, nm, _ in pool}
    pw = [w for _, _, w in pool]
    print("[jjpath] 池 %d 只，batch=%d threads=%d gap=%ds" % (len(pool), BATCH, THREADS, a.gap),
          file=sys.stderr)

    date = now_bj().strftime("%Y-%m-%d")
    ticks = []
    final = {}

    if not a.dry_run:
        t0 = datetime.strptime(a.start, "%H:%M:%S").time()
        t1 = datetime.strptime(a.end, "%H:%M:%S").time()
        n = now_bj()
        if n.time() >= t1:
            print("[jjpath] 已过 %s（现在 %s），本次不采样" % (a.end, n.strftime("%H:%M:%S")),
                  file=sys.stderr)
            return 0
        if n.time() < t0:
            wait = (datetime.combine(n.date(), t0) - n.replace(tzinfo=None)).total_seconds()
            print("[jjpath] 等到 %s（%.0fs）" % (a.start, wait), file=sys.stderr)
            time.sleep(max(wait, 0))

    os.makedirs(a.out_dir, exist_ok=True)
    fn_gz = os.path.join(a.out_dir, "jingjia_path_%s.json.gz" % date)

    def _save():
        try:
            with gzip.open(fn_gz, "wt", encoding="utf-8") as f:
                json.dump({"date": date, "pool_n": len(pool), "ticks": ticks, "final": final},
                          f, ensure_ascii=False)
        except Exception as e:
            print("[jjpath] 写盘失败：%s" % e, file=sys.stderr)

    k = 0
    while True:
        ts = now_bj().strftime("%H:%M:%S")
        if not a.dry_run and ts >= a.end:
            break
        if a.dry_run and k >= a.rounds:
            break
        t_round = time.time()
        recs = snap(pw)
        px = {c: r["price"] for c, r in recs.items() if r.get("price") and r["price"] > 0}
        ticks.append({"ts": ts, "n": len(px), "px": px})
        k += 1
        print("[jjpath] #%02d %s 覆盖 %d 只，耗时 %.1fs" % (k, ts, len(px), time.time() - t_round),
              file=sys.stderr)
        _save()
        if a.dry_run:
            time.sleep(a.gap)
            continue
        # 下一轮对齐到 gap 的整数倍（以 09:15:00 为起点）
        base = datetime.combine(now_bj().date(), datetime.strptime(a.start, "%H:%M:%S").time()).replace(tzinfo=BJ)
        el = (now_bj() - base).total_seconds()
        nxt = base + timedelta(seconds=(int(el // a.gap) + 1) * a.gap)
        slp = (nxt - now_bj()).total_seconds()
        if slp > 0:
            time.sleep(slp)

    # 9:25 之后补一轮：拿今开 / 竞价金额 / 涨停价
    if not a.dry_run:
        n = now_bj()
        t1 = datetime.strptime(a.end, "%H:%M:%S").time()
        dd = datetime.combine(n.date(), t1).replace(tzinfo=BJ) + timedelta(seconds=3)
        if dd > n:
            time.sleep((dd - n).total_seconds())
    recs = snap(pw)
    for c, r in recs.items():
        final[c] = {"open": r.get("open"), "amt": r.get("amt"), "limit_up": r.get("limit_up"),
                    "prev": r.get("prev"), "price": r.get("price")}
    _save()
    print("[jjpath] 收尾快照 %d 只有效；ticks=%d" % (len(final), len(ticks)), file=sys.stderr)

    rows = analyse(ticks, final, names)
    md = render(rows, date, ticks, len(pool))
    os.makedirs("outputs", exist_ok=True)
    fn_md = os.path.join("outputs", "竞价形态_%s.md" % date)
    open(fn_md, "w", encoding="utf-8").write(md)
    # 追加形态表（「其他」不入表：占绝大多数、且对跟踪没意义；报告里仍计数）
    fn_csv = SHAPE_CSV
    os.makedirs("data", exist_ok=True)
    new_file = not os.path.exists(fn_csv)
    with open(fn_csv, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(SHAPE_COLS)
        for r in rows:
            if r["kind"] == "其他":
                continue
            vals = dict(r, date=date)
            w.writerow([("%.3f" % vals[c]) if isinstance(vals.get(c), float) else vals.get(c, "")
                        for c in SHAPE_COLS])
    if a.backfill:
        backfill(a.backfill)
    if a.track_report:
        track_report()
    print(json.dumps({"date": date, "ticks": len(ticks), "rows": len(rows), "md": fn_md,
                      "kinds": {k: sum(1 for r in rows if r["kind"] == k)
                                for k in ("一字竞价", "缓慢抬升", "尾盘抢筹", "阶梯跳升", "冲高回落", "其他")}},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
