#!/usr/bin/env python3
"""市场宽度指标（黑石marketChangeDist启发）——全主板涨跌家数分布→市场温度
用法: python3 market_width.py [--pool all_mainboard.csv] [--batch 250]
输出: outputs/market_width_{date}.md + market_width_latest.json（供盘前/复盘引用）
"""
import csv, json, os, re, shutil, subprocess, sys, time, statistics
from collections import Counter
from datetime import datetime

POOL = "all_mainboard.csv"
BATCH = 250       # ⭐2026-10-01：40→250（npx 调用 78→13；大批量在 CI/沙箱实测整批成功、零丢失；
                  #    仍偶发丢股 → 下方"缺失补齐"（小批10 + 逐只兜底）会补回）
OUT_DIR = "outputs"

# ⭐2026-10-01 免 npx：runner 上装了全局包就走直调（~0.7s/次），未装自动回退 npx（零风险）
WESTOCK = ([shutil.which("westock-data-skillhub")] if shutil.which("westock-data-skillhub")
           else ["npx", "-y", "westock-data-skillhub@1.0.3"])


def run(args, timeout=150):
    for i in range(4):
        try:
            r = subprocess.run(WESTOCK + args,
                               capture_output=True, text=True, timeout=timeout)
            if r.returncode == 0 and r.stdout:
                return r.stdout
        except Exception:
            pass
        time.sleep(3 * (i + 1))
    return ""


def parse_batch(txt):
    """解析批量kline输出：{code: [(date, close, high), ...] 按日期升序}
    ⚠️ westock批量输出date降序（最新在前），调用方自行处理"""
    out = {}
    cur = None
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if len(parts) < 5 or parts[0] == "symbol" or "---" in parts[0]:
            continue
        if re.match(r"^(sh|sz|bj)\d{6}$", parts[0]):
            cur = parts[0]
            # 批量列序: symbol|date|open|last|high|low|volume|amount|exchange
            out.setdefault(cur, []).append((parts[1], float(parts[3]), float(parts[4])))
    return out


def fetch_kline(codes, limit=10):
    """2026-10-14：委托统一取数层 fetch.kline（批量/重试/免npx/缺口兜底统一收口）。
    → {code: [(date, close, high), ... **日期降序**（最新在前）]}，与 parse_batch 同结构。"""
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "quant_scripts"))
    try:
        from fetch import kline as _fk
        raw = _fk(list(codes), period="day", limit=limit)
        return {c: [(b["date"], b["close"], b["high"]) for b in bars[::-1]]
                for c, bars in raw.items()}
    except Exception:
        return {}

def width_score(up_pct, strong_cnt, limitup_cnt, total):
    """市场宽度分0-100：上涨占比(广度分) + 强势/涨停(赚钱效应加成)。
    返回 (总分, 广度分, 赚钱效应加成) —— 拆分展示，避免把加成误读为普涨。"""
    breadth = round(up_pct * 100, 1)
    bonus = round(min(strong_cnt * 3, 20) + min(limitup_cnt * 2, 10), 1)
    return round(min(100, breadth + bonus), 1), breadth, bonus


def _harvest(c, kl, chg, touched, zhaban, lianban, lianban3, lianban_cnt, tail10=None):
    """把一只股票的K线并入统计（供主循环与补齐复用）"""
    if len(kl) < 2:
        return
    _, c_last, h_last = kl[0]
    _, c_prev, _ = kl[1]
    if not (c_prev and c_prev > 0):
        return
    pct = (c_last - c_prev) / c_prev * 100
    chg.append((c["code"], c["name"], round(pct, 2)))
    # 2026-12-22：回头波>10% 家数（(最高-收盘)/最高，杨哥公开课口径·仅作抛压刻度）
    if tail10 is not None and h_last and h_last > 0 and (h_last - c_last) / h_last * 100 > 10:
        tail10.append(c["code"])
    limit_p = c_prev * 1.10
    if h_last and h_last >= limit_p * 0.99:
        touched.append(c["code"])
        if pct < 9.8:
            zhaban.append(c["code"])
    days_lb = 0
    for j in range(len(kl) - 1):
        _, c0, _ = kl[j]
        _, c1, _ = kl[j + 1]
        if c1 > 0 and (c0 - c1) / c1 * 100 >= 9.8:
            days_lb += 1
        else:
            break
    if days_lb >= 1:
        lianban_cnt[c["code"]] = days_lb
        if days_lb >= 2:
            lianban.append(c["code"])
        if days_lb >= 3:
            lianban3.append(c["code"])


def main():
    pool = POOL
    batch = BATCH
    argv = sys.argv[1:]
    for i, a in enumerate(argv):
        if a == "--pool" and i + 1 < len(argv):
            pool = argv[i + 1]
        if a == "--batch" and i + 1 < len(argv):
            batch = int(argv[i + 1])

    rows = list(csv.DictReader(open(pool, encoding="utf-8-sig")))
    # 过滤退市/僵尸股（2026-09-18 补 PT：PT金田A/PT中浩A 等无行情老股）
    rows = [r for r in rows if "退" not in r.get("name", "") and not r.get("name", "").strip().startswith("PT")]
    total = len(rows)
    print(f"[INFO] 股票池 {total}只（已过滤退市）| westock={'直调 ' + WESTOCK[0] if len(WESTOCK) == 1 else 'npx（未装全局包）'}", flush=True)

    chg = []  # (code, name, pct)
    bar_dates = []  # 最新K线日期（防倒灌基准：按「交易日」对比，而非运行日）
    lacks = []  # (chunk, missing_codes) 供缺失补齐
    touched, zhaban, lianban, lianban3 = [], [], [], []  # 涨停池代理：触板/炸板/连板(≥2)/高连板(≥3)
    tail10 = []  # 2026-12-22：回头波>10% 家数
    lianban_cnt = {}  # code -> 连续涨停天数
    for i in range(0, total, batch):
        chunk = rows[i:i + batch]
        codes = [("sh" if c["code"].startswith("60") else "sz") + c["code"] for c in chunk]
        data = fetch_kline(codes, 10)
        for c, r_ in zip(chunk, codes):
            kl = data.get(r_, [])
            if len(kl) >= 2:
                # ⚠️ westock批量输出date降序（最新在前）：kl[0]=最新, kl[1]=前一日
                d_last, c_last, h_last = kl[0]
                d_prev, c_prev, _ = kl[1]
                if c_prev and c_prev > 0:
                    pct = (c_last - c_prev) / c_prev * 100
                    chg.append((c["code"], c["name"], round(pct, 2)))
                    bar_dates.append(d_last)
                    if h_last and h_last > 0 and (h_last - c_last) / h_last * 100 > 10:
                        tail10.append(c["code"])
                    # 涨停池代理（2026-08-10）：触板/炸板
                    limit_p = c_prev * 1.10
                    if h_last and h_last >= limit_p * 0.99:
                        touched.append(c["code"])
                        if pct < 9.8:
                            zhaban.append(c["code"])
                    # S4 连板高度（2026-08-11）：limit 10 算连续涨停天数
                    days_lb = 0
                    for j in range(len(kl) - 1):      # ⚠️ 用 j 不用 i：曾因同名覆盖外层循环变量
                        _, c0, _ = kl[j]
                        _, c1, _ = kl[j + 1]
                        if c1 > 0 and (c0 - c1) / c1 * 100 >= 9.8:
                            days_lb += 1
                        else:
                            break
                    if days_lb >= 1:
                        lianban_cnt[c["code"]] = days_lb
                        if days_lb >= 2:
                            lianban.append(c["code"])
                        if days_lb >= 3:
                            lianban3.append(c["code"])
        got = sum(1 for c in codes if len(data.get(c, [])) >= 2)
        # ⚠️ 存 dict 不存 str：曾用 zip(chunk, missing) 导致"第N只缺"配成"第1只"
        missing = [c for c in chunk
                   if len(data.get(("sh" if c["code"].startswith("60") else "sz") + c["code"], [])) < 2]
        print(f"[{i + len(chunk)}/{total}] 已处理 本批返回 {len(data)} 只 / 有效 {got} 只"
              + (f" / ⚠️缺 {len(missing)} 只" if missing else ""), flush=True)
        lacks.append((chunk, missing))

    # ── 缺失补齐（2026-09-18）：runner 上 westock 批量偶发大面积丢股票。
    # 收集所有缺数据的代码，用小批（10只）二次拉取，仍失败的再逐只补。
    all_missing = [c for _, miss in lacks for c in miss]
    if all_missing:
        print(f"[补齐] 共 {len(all_missing)} 只缺数据，启动小批补偿…", flush=True)
        fixed = 0
        def _code(c):
            return ("sh" if c["code"].startswith("60") else "sz") + c["code"]
        for k in range(0, len(all_missing), 10):
            sub = all_missing[k:k + 10]
            d2 = fetch_kline([_code(c) for c in sub], 10)
            for c in sub:
                kl = d2.get(_code(c), [])
                if len(kl) >= 2:
                    fixed += 1
                    _harvest(c, kl, chg, touched, zhaban, lianban, lianban3, lianban_cnt, tail10)
            print(f"  补齐进度 {min(k + 10, len(all_missing))}/{len(all_missing)}（已补回 {fixed}）", flush=True)
        # 仍缺失的逐只兜底
        done = {x[0] for x in chg}
        still = [c for c in all_missing if c["code"] not in done]
        if still:
            print(f"[补齐] 剩余 {len(still)} 只逐只重试…", flush=True)
            for c in still:
                d3 = fetch_kline([_code(c)], 10)
                kl = d3.get(_code(c), [])
                if len(kl) >= 2:
                    fixed += 1
                    _harvest(c, kl, chg, touched, zhaban, lianban, lianban3, lianban_cnt, tail10)
        print(f"[补齐] 完成：补回 {fixed}/{len(all_missing)} 只，最终有效 {len(chg)} 只", flush=True)

    n = len(chg)
    median_chg = round(statistics.median([x[2] for x in chg]), 2) if chg else None
    n_tail10 = len(set(tail10))
    # 快照对应的「交易日」= 多数股票的最新K线日期（2026-10-01 新增：防倒灌按交易日比对，
    # 避免盘前/盘中运行拿到前一日K线却被打上今日日期，从而覆盖收盘后的较新快照）
    bar_date = Counter(bar_dates).most_common(1)[0][0] if bar_dates else datetime.now().strftime("%Y-%m-%d")
    print(f"[INFO] 快照交易日 bar_date={bar_date}（样本 {len(bar_dates)} 只）", flush=True)
    up = [x for x in chg if x[2] > 0]
    down = [x for x in chg if x[2] < 0]
    flat = [x for x in chg if x[2] == 0]
    strong = [x for x in chg if x[2] >= 5]
    weak = [x for x in chg if x[2] <= -5]
    lu = [x for x in chg if x[2] >= 9.8]
    ld = [x for x in chg if x[2] <= -9.8]
    up_pct = len(up) / n if n else 0
    score, breadth, bonus = width_score(up_pct, len(strong), len(lu), n)

    if score >= 70:
        # 赚钱效应强，但须按「上涨广度」区分：普涨 / 涨多跌少 / 涨少跌多分化
        if up_pct >= 0.65:
            level = "🔥 强势（普涨格局）"
        elif up_pct >= 0.45:
            level = "🔥 结构性偏强（涨多跌少·赚钱效应强）"
        else:
            level = "🔥 结构性强（涨停潮·涨少跌多分化）"
    elif score >= 55:
        # 同样按上涨广度区分，避免「涨少跌多」被误标为「涨多跌少」
        level = "偏强（涨多跌少）" if up_pct >= 0.45 else "结构性偏强（涨停潮·涨少跌多分化）"
    elif score >= 40:
        # 同样按上涨广度区分：避免「跌多涨少 + 赚钱效应」被误标为「多空均衡」
        if up_pct >= 0.45:
            level = "震荡（多空均衡）"
        elif up_pct >= 0.30:
            level = "震荡偏弱（跌多涨少·局部活跃）"
        else:
            level = "结构分化（涨少跌多·资金抱团）"
    elif score >= 25:
        level = "偏弱（跌多涨少）"
    else:
        level = "❄️ 弱势（普跌格局）"

    today = datetime.now().strftime("%Y-%m-%d")
    md = f"""# 📊 市场宽度指标 {today}

> 全主板{total}只（过滤退市），有效{n}只 | 数据源：westock批量日K（最新交易日收盘）

## 市场温度：{level}（宽度分 {score}/100 = 广度 {breadth} + 赚钱效应 {bonus}）

## 涨跌家数分布
| 分类 | 家数 | 占比 |
|---|---|---|
| 上涨 | {len(up)} | {up_pct*100:.1f}% |
| 下跌 | {len(down)} | {len(down)/n*100:.1f}% |
| 平盘 | {len(flat)} | {len(flat)/n*100:.1f}% |
| 强势(≥5%) | {len(strong)} | {len(strong)/n*100:.1f}% |
| 弱势(≤-5%) | {len(weak)} | {len(weak)/n*100:.1f}% |
| 涨停(≥9.8%) | {len(lu)} | {len(lu)/n*100:.1f}% |
| 跌停(≤-9.8%) | {len(ld)} | {len(ld)/n*100:.1f}% |

## 涨幅TOP10
| 代码 | 名称 | 涨幅% |
|---|---|---|
"""
    md += f"\n> 涨跌中位数 **{median_chg}%** ｜ 回头波>10% **{n_tail10} 家**（(最高-收盘)/最高>10%，追高受伤刻度）\n"
    for c, nm, p in sorted(chg, key=lambda x: -x[2])[:10]:
        md += f"| {c} | {nm} | {p} |\n"
    md += "\n## 跌幅TOP10\n| 代码 | 名称 | 跌幅% |\n|---|---|---|\n"
    for c, nm, p in sorted(chg, key=lambda x: x[2])[:10]:
        md += f"| {c} | {nm} | {p} |\n"

    # 涨停池代理（2026-08-10·无涨停池接口自算）：连板高度/炸板率
    n_touch = len(set(touched))
    n_zhaban = len(set(zhaban))
    n_lianban = len(set(lianban))
    n_lianban3 = len(set(lianban3))
    max_lb = max(lianban_cnt.values()) if lianban_cnt else 0
    zhaban_rate = round(n_zhaban / n_touch * 100, 1) if n_touch else 0.0
    md += "\n## 涨停池代理（连板/炸板·批量K线自算）\n"
    md += "| 指标 | 数值 | 解读 |\n|---|---|---|\n"
    md += f"| 触板数(盘中触及涨停) | {n_touch} | 含涨停+炸板 |\n"
    md += f"| 炸板数(触板未封) | {n_zhaban} | {n_zhaban}/{n_touch} |\n"
    md += f"| **炸板率** | **{zhaban_rate}%** | {'✅情绪健康(<20%)' if zhaban_rate < 20 else ('⚠️情绪降温(20-40%)' if zhaban_rate < 40 else '🔴退潮预警(≥40%)')} |\n"
    md += f"| 二连板数 | {n_lianban} | 连板高度代理 |\n"
    md += f"| **三连板+** | {n_lianban3} | 最高连板 **{max_lb}板** |\n"

    # R2 极端行情熔断（2026-08-11）：跌停≥100 或 宽度分<25 → 🔴熔断
    fuse = ""
    if len(ld) >= 100 or score < 25:
        fuse = "🔴 极端行情熔断（跌停{}家 或 宽度分{}）——全仓防守，暂停开仓".format(len(ld), score)
        md += f"\n## ⛔ 熔断预警\n{fuse}\n"

    # 200日成本线（猛兽派日报启发·2026-08-11）：上证近200日收盘均价 ≈ 市场成本
    cost = {}
    try:
        # 委托统一取数层 fetch.kline：返回 (date, close, high) 降序，b[1]=close
        _iraw = fetch_kline(["sh000001"], 250).get("sh000001", [])
        closes = [b[1] for b in _iraw]
        if len(closes) >= 120:  # westock单只K线约146条上限，用实际可用数据近似成本线
            closes = closes[:min(len(closes), 200)]
            cost200 = sum(closes) / len(closes)
            cur = closes[0]
            ratio = round((cur - cost200) / cost200 * 100, 1)
            ma20_cost = sum(closes[:min(20, len(closes))]) / min(20, len(closes))
            slope = "上行" if ma20_cost > cost200 * 1.01 else ("下行" if ma20_cost < cost200 * 0.99 else "走平")
            cost = {"cur": round(cur, 2), "cost200": round(cost200, 2), "ratio": ratio, "slope": slope,
                    "zone": "浮盈·牛" if ratio > 0 else "浮亏·熊(解套抛压区)",
                    "days": len(closes)}
            md += "\n## 200日成本线（长期资金浮亏视角）\n"
            md += f"| 现价 | 成本线({cost['days']}日均) | 偏离 | 斜率 | 状态 |\n|---|---|---|---|---|\n"
            md += f"| {cost['cur']} | {cost['cost200']} | {cost['ratio']:+.1f}% | {cost['slope']} | **{cost['zone']}** |\n"
            md += f"> 猛兽派启发：价格在成本线下方=长期资金浮亏，反弹至成本线附近撞解套抛压\n"
    except Exception:
        pass

    os.makedirs(OUT_DIR, exist_ok=True)
    md_path = os.path.join(OUT_DIR, f"market_width_{today}.md")
    open(md_path, "w", encoding="utf-8").write(md)

    js = {
        "date": today, "bar_date": bar_date, "total": total, "valid": n,
        "up": len(up), "down": len(down), "flat": len(flat),
        "strong": len(strong), "weak": len(weak),
        "limitup": len(lu), "limitdown": len(ld),
        "up_pct": round(up_pct * 100, 1), "score": score, "level": level,
        # 2026-12-22：反弹质量附带读数（杨哥公开课口径：涨跌中位数 / 回头波>10%家数）
        "median_chg": median_chg, "tail10_cnt": n_tail10,
        "breadth": breadth, "bonus": bonus,
        "top": sorted(chg, key=lambda x: -x[2])[:10],
        # 涨停/强势完整名单（供市场风格轴判中军结构）
        "limitup_list": [{"code": c, "name": nm, "pct": p} for c, nm, p in sorted(lu, key=lambda x: -x[2])],
        "strong_list": [{"code": c, "name": nm, "pct": p} for c, nm, p in sorted(strong, key=lambda x: -x[2])],
        # 涨停池代理（连板/炸板）
        "limitup_stats": {"touched": n_touch, "zhaban": n_zhaban, "zhaban_rate": zhaban_rate,
                          "lianban": n_lianban, "lianban3": n_lianban3, "max_lianban": max_lb,
                          "lianban_list": sorted(set(lianban)),
                          "lianban3_list": sorted(set(lianban3))},
        # R2 极端熔断
        "fuse": fuse,
        # 200日成本线（猛兽派启发）
        "cost_line": cost,
    }
    json_path = os.path.join(OUT_DIR, "market_width_latest.json")
    # 2026-10-15（11.1 消灭双副本）：不再同步写仓库根副本。
    # canonical = outputs/market_width_latest.json；同 job 后续步骤的读取候选本就以 outputs/ 优先。

    def _read_meta(_p):
        """读现有快照的 (运行日, 交易日, valid)，用于防倒灌判断"""
        try:
            with open(_p, encoding="utf-8") as _f:
                _d = json.load(_f)
            return _d.get("date"), _d.get("bar_date"), _d.get("valid")
        except Exception:
            return None, None, None

    # 防倒灌（2026-10-01）：按「交易日」优先比对——旧交易日的快照不得覆盖较新的；
    # 老快照无 bar_date 时回退用运行日 date 比对。
    _prev_date, _prev_bar, _prev_valid = _read_meta(json_path)
    _new_key = str(bar_date)
    _prev_key = str(_prev_bar or _prev_date or "")
    if _prev_key and _prev_key > _new_key:
        print(f"[WARN] 防倒灌：现有快照交易日 {_prev_key} 晚于本次 {_new_key} → 跳过写入（保留较新快照）")
    else:
        if _prev_key == _new_key:
            print(f"[WARN] 同一交易日重复写入：{_new_key} 的快照将被本次覆盖（有效样本 {_prev_valid}→{n}）")
        _js_txt = json.dumps(js, ensure_ascii=False, indent=1)
        open(json_path, "w", encoding="utf-8").write(_js_txt)
        print(f"[OK] {json_path}")
    print(f"[OK] {md_path}")
    print(f"宽度分={score}(广度{breadth}+赚钱效应{bonus}) 等级={level} 上涨{len(up)} 强势{len(strong)} 涨停{len(lu)} 弱势{len(weak)} 跌停{len(ld)} | 触板{n_touch} 炸板{n_zhaban}({zhaban_rate}%) 二连板{n_lianban}")


if __name__ == "__main__":
    main()
