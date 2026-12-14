#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
武威 v2.1 质量过滤 + 六维评分自动脚本
=====================================
输入 : G1 全市场月线扫描结果  outputs/ww_period_{PERIOD}_full.csv (code,name,source=auto_双阴/auto_一阴)
输出 : outputs/ww_period_{PERIOD}_v21.csv  (逐只六维评分 + 否决原因 + 决策)
       outputs/ww_period_{PERIOD}_v21.md   (精选池汇总报告)
逻辑 :
  - 月线信号/支撑深度/缩量比例：复用 wuwei_scan_month.py 的 get_monthly / signal / month_end_of / norm_code
  - 基本面(盈利/亏损)：自行批量拉利润表(lrb) 取归属母公司净利润 NPParentCompanyOwners（复用 run_filter.py 逻辑）
  - 六维评分 + 一票否决 + 仓位决策：严格依据《武威评分标准_v2.1_回测校准版》
依赖 : npx westock-data-skillhub@1.0.3 (kline + finance)
用法 : python3 wuwei_v21_filter.py --period 202606
"""
import os, csv, sys, time, importlib.util, concurrent.futures

_HERE = os.path.dirname(os.path.abspath(__file__))
# 仓库内运行：默认产出到 <仓库根>/outputs；可用 WUWEI_OUT 覆盖
OUT = os.environ.get("WUWEI_OUT") or os.path.join(os.path.dirname(_HERE), "outputs")
HERE = os.path.dirname(os.path.abspath(__file__))
import shutil
WESTOCK = shutil.which("westock-data-skillhub") or "npx -y westock-data-skillhub@1.0.3"

# ---- 复用 G1 月线/信号逻辑 ----
_spec = importlib.util.spec_from_file_location("wsm", os.path.join(HERE, "wuwei_scan_month.py"))
wsm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wsm)


def cli(cmd, retry=3):
    import subprocess
    for _ in range(retry):
        try:
            p = subprocess.run(["timeout", "180"] + WESTOCK.split() + cmd.split(),
                               capture_output=True, text=True, timeout=190)
            return p.stdout + p.stderr
        except Exception:
            continue
    return ""


EASTMONEY_FIN = "https://datacenter-web.eastmoney.com/api/data/v1/get"
FIN_BATCH = 50


def _em_finance(batch6):
    """东财业绩报表（含季报）：一次 <=50 只，返回 {code6: (net_profit_str, report_date)}，取最新报告期"""
    import urllib.request, urllib.parse, json as _json
    flt = "(SECURITY_CODE in (" + ",".join(f'"{c}"' for c in batch6) + "))"
    params = {"reportName": "RPT_LICO_FN_CPD",
              "columns": "SECURITY_CODE,REPORTDATE,PARENT_NETPROFIT",
              "filter": flt, "pageNumber": "1", "pageSize": "500",
              "sortColumns": "REPORTDATE", "sortTypes": "-1",
              "source": "WEB", "client": "WEB"}
    u = EASTMONEY_FIN + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0",
                                             "Referer": "https://data.eastmoney.com/"})
    d = _json.loads(urllib.request.urlopen(req, timeout=30).read().decode())
    rows = ((d.get("result") or {}).get("data") or [])
    out = {}
    for r in rows:
        sc = (r.get("SECURITY_CODE") or "").strip()
        rd = (r.get("REPORTDATE") or "")[:10]
        npv = r.get("PARENT_NETPROFIT")
        if not sc or not rd:
            continue
        if sc not in out or rd > out[sc][1]:
            out[sc] = ("" if npv is None else str(npv), rd)
    return out


def fetch_finance(codes):
    """批量取最新报告期归母净利润 → {code:(net_profit_str, enddate)}。东财优先，westock 兜底。"""
    fin = {}
    if not codes:
        return fin
    code6 = [(c[2:] if c[:2] in ("sh", "sz") else c) for c in codes]
    for i in range(0, len(code6), FIN_BATCH):
        batch = code6[i:i + FIN_BATCH]
        got = {}
        for attempt in range(2):
            try:
                got = _em_finance(batch)
                if got:
                    break
            except Exception as e:
                print(f"[finance] 东财批次 {i} 失败({attempt+1}): {e}", file=sys.stderr)
                time.sleep(2)
        for c6, v in got.items():
            pre = "sh" if c6.startswith("6") else "sz"
            fin[pre + c6] = v
        print(f"[finance] batch {i} ({len(batch)}) 命中 {len(got)}", file=sys.stderr)

    # westock 兜底（东财取不到的）
    miss = [c for c in codes if c not in fin]
    if miss:
        print(f"[finance] 东财缺 {len(miss)} 只 → westock 兜底", file=sys.stderr)
        for i in range(0, len(miss), 10):
            batch = miss[i:i + 10]
            out = cli(f"finance {','.join(batch)} --type lrb --num 12")
            lines = [l for l in out.splitlines() if l.strip().startswith("|")]
            if len(lines) >= 2:
                hdr = [h.strip() for h in lines[0].strip().strip("|").split("|")]
                if all(x in hdr for x in ("SecuCode", "NPParentCompanyOwners", "EndDate")):
                    sci, npi, edi = hdr.index("SecuCode"), hdr.index("NPParentCompanyOwners"), hdr.index("EndDate")
                    for l in lines[2:]:
                        cols = [x.strip() for x in l.strip().strip("|").split("|")]
                        if len(cols) > max(sci, npi, edi):
                            code, npv, ed = cols[sci], cols[npi], cols[edi]
                            if code in batch and (code not in fin or ed > fin[code][1]):
                                fin[code] = (npv, ed)
    return fin


def status_of(npv):
    if npv in ("", "-", "--", "None", "null"):
        return "无数据"
    try:
        v = float(npv)
    except Exception:
        return "无数据"
    return "盈利" if v > 0 else "亏损"


def score(sig_type, support, shrink_max, fst):
    """六维评分（满分100），v2.1 权重：信号30/支撑30/缩量10/基本面20/大盘5/价格5"""
    s_signal = 30 if sig_type == "双阴" else 15
    if support >= 0.08:
        s_support = 30
    elif support >= 0.05:
        s_support = 25
    elif support >= 0.03:
        s_support = 12
    elif support >= 0.01:
        s_support = 6
    else:
        s_support = 0
    if shrink_max <= 0.4:
        s_shrink = 10
    elif shrink_max <= 0.5:
        s_shrink = 7
    elif shrink_max <= 0.6:
        s_shrink = 4
    else:
        s_shrink = 0
    if fst == "盈利":
        s_fin = 20
    elif fst == "无数据":
        s_fin = 12
    else:
        s_fin = 0
    s_market, s_price = 5, 5
    total = s_signal + s_support + s_shrink + s_fin + s_market + s_price
    return total, (s_signal, s_support, s_shrink, s_fin, s_market, s_price)


def decide(sig_type, support, fst, total, close=None, max_price=None):
    """一票否决 + 仓位决策（依据 v2.1 决策规则）。
    判定顺序：亏损 → 浅支撑 → 股价超上限 → 重仓/轻仓"""
    if fst == "亏损":
        return "否决", "亏损股(一票否决)"
    if support < 0.05:
        return "否决", "浅支撑<5%(一票否决)"
    if max_price and close is not None and close >= max_price:
        return "超价", f"股价{close:.2f}≥{max_price:g}元(超出范围)"
    if sig_type == "双阴" and support >= 0.05 and fst == "盈利" and total >= 75:
        return "重仓", "双阴+深支撑+盈利+评分≥75 ★"
    if sig_type == "一阴" and support >= 0.05:
        return "轻仓", "一阴仅轻仓(永不重仓)"
    return "轻仓/观望", "未达重仓条件"


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--period", required=True, help="月份 YYYYMM")
    ap.add_argument("--input", default=None, help="G1 结果 CSV（默认 ww_period_{PERIOD}_full.csv）")
    ap.add_argument("--max-price", type=float, default=10.0,
                    help="股价上限（目标月收盘，≥该值归「超价」不入池；0=不过滤）")
    a = ap.parse_args()
    period = a.period
    inp = a.input or os.path.join(OUT, f"ww_period_{period}_full.csv")
    if not os.path.exists(inp):
        print(f"[ERR] 缺 G1 结果 {inp}，请先跑 G1 全市场扫描", file=sys.stderr)
        sys.exit(1)
    month_end = wsm.month_end_of(period)

    # 读 G1 结果
    g1 = []
    with open(inp, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            code = wsm.norm_code((r.get("code") or "").strip())
            name = (r.get("name") or code).strip()
            if code:
                g1.append((code, name))
    print(f"[v21] G1 候选 {len(g1)} 只, period={period}", file=sys.stderr)

    # 月线批量取数（一次取全，避免逐只 200+ 次调用）
    ml, ml_fail = wsm.get_many([c for c, _ in g1], os.environ.get("WUWEI_SOURCE", "day"))
    if ml_fail:
        print(f"[v21] 月线取数失败 {len(ml_fail)} 只: {','.join(ml_fail[:20])}", file=sys.stderr)

    # 算支撑深度/缩量max + 重算信号（纯计算，不再取数）
    def worker(item):
        code, name = item
        recs = ml.get(code) or []
        if wsm.is_stale(recs, month_end):
            return None
        res = wsm.signal(recs, month_end)
        if res == "无":
            return None
        k4 = None
        for i, r in enumerate(recs):
            if r["date"] <= month_end:
                k4 = i
        if k4 is None or k4 < 3:
            return None
        k1, k2, k3, k4r = recs[k4 - 3], recs[k4 - 2], recs[k4 - 1], recs[k4]
        support = 0.0
        if k4r["close"] > 0 and k1["low"] > 0:
            support = (k4r["close"] - k1["low"]) / k4r["close"]  # 支撑深度≥5%硬过滤
        ratios = []
        if k2["vol"] > 0:
            ratios.append(k3["vol"] / k2["vol"])
            ratios.append(k4r["vol"] / k2["vol"])
        shrink_max = max(ratios) if ratios else 1.0
        return code, name, res, support, shrink_max, float(k4r["close"])

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for r in ex.map(worker, g1):
            if r:
                results.append(r)
    print(f"[v21] 月线有效 {len(results)} 只", file=sys.stderr)

    # 财务批量
    codes = [r[0] for r in results]
    fin = fetch_finance(codes)

    # 评分 + 决策
    out_rows = []
    for code, name, res, support, shrink_max, close in results:
        npv, ed = fin.get(code, ("", ""))
        fst = status_of(npv)
        total, _ = score(res, support, shrink_max, fst)
        decision, reason = decide(res, support, fst, total, close, a.max_price)
        out_rows.append({
            "code": code, "name": name, "signal": res, "close": round(close, 2),
            "support_pct": round(support * 100, 2),
            "shrink_max_pct": round(shrink_max * 100, 1),
            "finance": fst, "net_profit": npv, "report_end": ed,
            "score": total, "decision": decision, "reason": reason,
        })

    # 写 CSV
    csv_path = os.path.join(OUT, f"ww_period_{period}_v21.csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["code", "name", "signal", "close", "support_pct", "shrink_max_pct",
                    "finance", "net_profit", "report_end", "score", "decision", "reason"])
        for r in out_rows:
            w.writerow([r["code"], r["name"], r["signal"], r["close"], r["support_pct"], r["shrink_max_pct"],
                        r["finance"], r["net_profit"], r["report_end"], r["score"], r["decision"], r["reason"]])

    # 汇总
    n_heavy = sum(1 for r in out_rows if r["decision"] == "重仓")
    n_light = sum(1 for r in out_rows if r["decision"] == "轻仓")
    n_obs = sum(1 for r in out_rows if r["decision"] == "轻仓/观望")
    n_veto = sum(1 for r in out_rows if r["decision"] == "否决")
    n_over = sum(1 for r in out_rows if r["decision"] == "超价")
    n_profit = sum(1 for r in out_rows if r["finance"] == "盈利")
    n_loss = sum(1 for r in out_rows if r["finance"] == "亏损")
    n_nodata = sum(1 for r in out_rows if r["finance"] == "无数据")

    # 写 MD
    md_path = os.path.join(OUT, f"ww_period_{period}_v21.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(f"# 武威 v2.1 质量过滤 · 精选池（{period}）\n\n")
        f.write(f"- 输入：G1 全市场月线扫描 **{len(g1)}** 只 → 月线有效 **{len(results)}** 只\n")
        f.write(f"- 规则：六维评分 + 一票否决（浅支撑<5% / 亏损股放弃），详见《武威评分标准_v2.1_回测校准版》\n")
        f.write(f"- 股价上限：{'不限' if not a.max_price else f'< {a.max_price:g} 元'}（按 {period} 月末收盘价）\n")
        f.write("- 配套 SOP：《武威实战SOP_G1初筛_v2.1过滤_MA20止盈》\n\n")
        f.write("## 一、总体统计\n\n")
        f.write(f"- 重仓（★ 双阴+深支撑+盈利+评分≥75）：**{n_heavy}**\n")
        f.write(f"- 轻仓（一阴深支撑 / 未达重仓）：**{n_light}**\n")
        f.write(f"- 轻仓/观望：**{n_obs}**\n")
        f.write(f"- 否决（浅支撑 / 亏损）：**{n_veto}**\n")
        f.write(f"- 超价（股价≥{a.max_price:g}元，不入池）：**{n_over}**\n" if a.max_price else "")
        f.write(f"- 基本面：盈利 {n_profit} / 亏损 {n_loss} / 无数据 {n_nodata}\n\n")
        f.write("## 二、重仓精选池（★）\n\n")
        f.write("| 代码 | 名称 | 信号 | 收盘 | 支撑% | 缩量max% | 基本面 | 评分 | 报告期 |\n|---|---|---|---|---|---|---|---|---|\n")
        for r in sorted([x for x in out_rows if x["decision"] == "重仓"], key=lambda x: -x["score"]):
            f.write(f"| {r['code']} | {r['name']} | {r['signal']} | {r['close']} | {r['support_pct']} | {r['shrink_max_pct']} | {r['finance']} | {r['score']} | {r['report_end']} |\n")
        f.write("\n## 三、轻仓 / 观望池\n\n")
        f.write("| 代码 | 名称 | 信号 | 收盘 | 支撑% | 缩量max% | 基本面 | 评分 | 决策 | 原因 |\n|---|---|---|---|---|---|---|---|---|---|\n")
        for r in sorted([x for x in out_rows if x["decision"] in ("轻仓", "轻仓/观望")], key=lambda x: -x["score"]):
            f.write(f"| {r['code']} | {r['name']} | {r['signal']} | {r['close']} | {r['support_pct']} | {r['shrink_max_pct']} | {r['finance']} | {r['score']} | {r['decision']} | {r['reason']} |\n")
        f.write("\n## 四、否决池（浅支撑 / 亏损）\n\n")
        f.write("| 代码 | 名称 | 信号 | 收盘 | 支撑% | 基本面 | 原因 |\n|---|---|---|---|---|---|---|\n")
        for r in [x for x in out_rows if x["decision"] == "否决"]:
            f.write(f"| {r['code']} | {r['name']} | {r['signal']} | {r['close']} | {r['support_pct']} | {r['finance']} | {r['reason']} |\n")

        over = sorted([x for x in out_rows if x["decision"] == "超价"], key=lambda x: (x["signal"] != "双阴", -x["score"]))
        if over:
            f.write(f"\n## 五、股价超限（≥{a.max_price:g}元，不入池）\n\n")
            f.write("| 代码 | 名称 | 信号 | 收盘 | 支撑% | 缩量max% | 基本面 | 评分 |\n|---|---|---|---|---|---|---|---|\n")
            for r in over:
                f.write(f"| {r['code']} | {r['name']} | {r['signal']} | {r['close']} | {r['support_pct']} | {r['shrink_max_pct']} | {r['finance']} | {r['score']} |\n")
            f.write(f"\n> 这 {len(over)} 只形态/评分均达标，仅因股价超 {a.max_price:g} 元未入池，可作放宽价格上限时的备选。\n")
        f.write("\n> 本精选池为量化历史规律总结，非投资建议；实战需结合实时行情、大盘温度计动态调整，并严格按 SOP 执行 MA20 止盈与硬止损。\n")

    try:
        from md_hl import hl_prices_in_md as _hlmd
        _s = open(md_path, encoding="utf-8").read()
        open(md_path, "w", encoding="utf-8").write(_hlmd(_s))
    except Exception:
        pass

    print(f"[v21] done -> {csv_path} + {md_path}  (重仓{n_heavy}/轻仓{n_light}/观望{n_obs}/否决{n_veto}/超价{n_over})", file=sys.stderr)


if __name__ == "__main__":
    main()
