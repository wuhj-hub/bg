#!/usr/bin/env python3
"""
longtou.py —— 龙头战法模块 v1.0（五维定位 + 梯队跟踪 + 见顶预警）
================================================================
基于龙头战法体系（五维模板）：
  ① 题材逻辑(板块热度) ② 资金筹码(资金四层+龙虎榜机构) ③ 盘面地位(连板梯队)
  ④ 技术形态(量价/突破) ⑤ 风控确认(断板/止损)

梯队定位:
  总龙头    = 全市场最高连板（封单/辨识度最高）
  板块龙头  = 板块内最高连板
  中军      = 板块内成交额最大且非涨停（趋势核心）
  跟风龙    = 板块内低连板跟涨
  杂毛      = 识别后排蹭热度（标注回避）

见顶五维预警:
  ①量价背离(指数新高量缩) ②龙头崩塌(高位巨量开板/天地板) ③轮动散乱(热点<3天) ⑤散户亢奋(人工)

用法: python3 longtou.py [--limit N]
输出: outputs/龙头定位_{date}.md + longtou_pool.txt + 见顶预警(PushPlus)
================================================================
"""
import subprocess, sys, os, re, json, time, argparse
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

BJ = timezone(timedelta(hours=8))
WESTOCK = ["npx", "-y", "westock-data-skillhub@1.0.3"]
BATCH = 20
KLIMIT = 6
WORKERS = 4

try:
    from md_hl import hl_prices_in_md as _hlmd, hl_price as _hlprice
except Exception:  # 独立运行时降级（不影响报告）
    def _hlmd(s, *a, **k):
        return s

    def _hlprice(v, *a, **k):
        return str(v)


def _px(s):
    """现价单元格（2026-12-25）：<15 元直接标红 🔴**x**（md_hl 同口径）"""
    try:
        v = float(s.get("close") or 0)
    except Exception:
        v = 0.0
    return _hlprice("%.2f" % v) if v > 0 else "—"


# ============================================================
# 财联社：封板时间 + 板块内领涨次数（head_num）—— 2026-12-12 新增
#   用途：给「板块龙头」补两个客观维度，组成"真龙头"双条件：
#        连板最高 且 head_num>=3 且 封板时间<=10:00
#   口径：head_num = 该股在其所属财联社板块内的领涨次数（0~5+）；
#         封板时间 = 当日首次封板时间（集合竞价一字记为 09:25）
#   失败静默返回 {}，不影响主流程
# ============================================================
def fetch_cls_leader_meta(max_plates=20):
    import hashlib, urllib.request
    UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
          "Referer": "https://www.cls.cn/finance"}

    def _sign(p):
        q = "&".join(f"{k}={v}" for k, v in sorted(p.items()))
        return hashlib.md5(hashlib.sha1(q.encode()).hexdigest().encode()).hexdigest()

    def _get(path, params):
        p = dict(params)
        p.update({"app": "CailianpressWeb", "os": "web", "sv": "8.4.6"})
        p["sign"] = _sign(p)
        url = "https://x-quote.cls.cn" + path + "?" + "&".join(f"{k}={v}" for k, v in p.items())
        for _ in range(2):
            try:
                d = json.loads(urllib.request.urlopen(
                    urllib.request.Request(url, headers=UA), timeout=12).read().decode("utf-8", "ignore"))
                if d.get("code") == 200:
                    return d.get("data") or []
            except Exception:
                pass
            time.sleep(0.8)
        return []

    # 优先读 limitup_detail 产出的涨停明细（同一天只请求一次财联社 up_pool）
    for fp in ("outputs/涨停明细_latest.json", "涨停明细_latest.json"):
        if os.path.exists(fp):
            try:
                d = json.load(open(fp, encoding="utf-8"))
                m = {}
                for x in (d.get("up") or []):
                    c = (x.get("code") or "")[-6:]
                    if c:
                        m[c] = {"seal": x.get("seal"), "days": x.get("days") or 1,
                                "head_num": x.get("head_num"), "plates": x.get("plates") or []}
                if m:
                    print(f"[INFO] 龙头元数据读自 涨停明细_latest.json（{len(m)} 只，免重复请求）", flush=True)
                    return m
            except Exception:
                pass

    meta = {}
    try:
        pool = _get("/quote/index/up_down_analysis",
                    {"type": "up_pool", "way": "last_px", "rever": "1"})
        pcodes = {}
        for r in pool:
            c = (r.get("secu_code") or "")[-6:]
            if not c:
                continue
            pl = [x for x in (r.get("plate") or []) if isinstance(x, dict)]
            meta[c] = {"seal": (r.get("time") or "")[11:16],
                       "days": r.get("limit_up_days") or 1,
                       "head_num": None,
                       "plates": [x.get("secu_name") for x in pl][:3]}
            for x in pl[:3]:
                if x.get("secu_code"):
                    pcodes[x["secu_code"]] = 1
        for pc in list(pcodes)[:max_plates]:
            st = _get("/web_quote/plate/stocks", {"secu_code": pc})
            for s in (st.get("stocks") or []):
                c6 = (s.get("secu_code") or "")[-6:]
                if c6 in meta:
                    _v = s.get("head_num")
                    if _v is not None:
                        _cur = meta[c6]["head_num"]
                        meta[c6]["head_num"] = _v if _cur is None else max(_cur, _v)
            time.sleep(0.2)
        print(f"[INFO] 财联社龙头元数据: 封板时间 {len(meta)} 只 / 覆盖板块 {min(len(pcodes), max_plates)} 个", flush=True)
    except Exception as e:
        print(f"[WARN] 财联社龙头元数据失败: {e}", flush=True)
    return meta


def cli(cmd, timeout=180):
    # 2026-10-16 阶段3·批次4：插入式迁移——优先统一取数层 fetch.raw，失败回退本地 npx
    try:
        import sys as _s, os as _o
        _pd = _o.path.dirname(_o.path.abspath(__file__))
        _qp = _o.path.join(_pd, 'quant_scripts')
        for _c in (_pd, _qp):
            if _c not in _s.path:
                _s.path.insert(0, _c)
        from fetch import raw as _fraw
        _r = _fraw(cmd, timeout=timeout)
        if _r and _r.strip() and '执行失败' not in _r:
            return _r
    except Exception:
        pass
    full = WESTOCK + cmd.split()
    for attempt in range(5):
        try:
            r = subprocess.run(full, capture_output=True, text=True, timeout=timeout)
            if r.stdout.strip() and "执行失败" not in r.stdout and "SKILL_0" not in r.stdout:
                return r.stdout
        except Exception:
            pass
        time.sleep(2)
    return ""

def fetch_batch(symbols):
    md = cli(f"kline {','.join(symbols)} --period day --limit {KLIMIT} --fq qfq")
    groups = {}
    has_symbol = "| symbol |" in md
    for ln in md.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if len(parts) < 9:
            continue
        try:
            if has_symbol:
                if parts[0] in ("symbol", "---"):
                    continue
                # 批量: | symbol | date | open | last | high | low | volume | amount | exchange |
                sym, d, o, c, h, l, amt = parts[0], parts[1], parts[2], parts[3], parts[4], parts[5], parts[7]
            else:
                # 单股: | date | open | last | high | low | volume | amount | exchange |
                if not re.match(r"\d{4}-\d{2}-\d{2}", parts[0]):
                    continue
                sym, d, o, c, h, l, amt = symbols[0], parts[0], parts[1], parts[2], parts[3], parts[4], parts[6]
            groups.setdefault(sym, []).append(
                {"date": d, "open": float(o), "close": float(c), "high": float(h),
                 "low": float(l), "amount": float(amt)})
        except (ValueError, IndexError):
            continue
    for sym in groups:
        groups[sym].sort(key=lambda x: x["date"])
    return groups

def fetch_asfund_lhb(symbol):
    """龙虎榜机构净买（亿）"""
    out = cli(f"asfund {symbol}")
    for ln in out.splitlines():
        s = ln.strip()
        if not s.startswith("|") or "LhbTradingDetails" in s:
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if len(parts) < 10:
            continue
        try:
            detail = parts[9]
            inst_net = None
            if detail and detail != "-":
                inst_buy = inst_sell = 0.0
                try:
                    parsed = json.loads(detail)
                    if isinstance(parsed, list):
                        for item in parsed:
                            if "机构专用" in str(item.get("Name", "")):
                                inst_buy += float(item.get("Buy") or 0)
                                inst_sell += float(item.get("Sell") or 0)
                except Exception:
                    parsed = None
                if inst_buy or inst_sell:
                    inst_net = round((inst_buy - inst_sell) / 1e8, 2)
            flow = float(parts[14]) / 1e8 if len(parts) > 14 else 0
            return {"inst_net": inst_net, "flow": round(flow, 2)}
        except (ValueError, IndexError, json.JSONDecodeError):
            continue
    return None

# ============================================================
def analyze_stock(sym, bars, name=""):
    """计算连板/涨幅/成交额/量价"""
    if len(bars) < 3:
        return None
    cur = bars[-1]
    prev = bars[-2]
    if prev["close"] <= 0:
        return None
    chg = (cur["close"] - prev["close"]) / prev["close"] * 100
    # 连板（从最新往回数涨停）
    boards = 0
    for i in range(len(bars) - 1, 0, -1):
        if bars[i]["close"] / bars[i - 1]["close"] >= 1.097:
            boards += 1
        else:
            break
    # 是否涨停（今日）
    is_zt = bars[-1]["close"] / bars[-2]["close"] >= 1.097
    # 量比（今日量 vs 前5日均量近似用amount）
    amt = cur["amount"] / 1e8
    amt_prev = sum(b["amount"] for b in bars[-6:-1]) / 5 / 1e8 if len(bars) >= 6 else amt
    vol_ratio = amt / amt_prev if amt_prev > 0 else 1
    # 天地板检测（今高接近涨停但收绿）
    tian_di = False
    if len(bars) >= 2:
        hi = cur["high"]
        lo = cur["low"]
        prev_c = prev["close"]
        if hi >= prev_c * 1.097 and cur["close"] < prev_c:  # 触及涨停但收阴
            tian_di = True
    return {"code": sym, "name": name, "close": cur["close"], "chg": round(chg, 2),
            "boards": boards, "is_zt": is_zt, "amount": round(amt, 2),
            "vol_ratio": round(vol_ratio, 1), "tian_di": tian_di,
            "open_board": is_zt and cur["high"] > cur["close"] * 1.001}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    date_str = datetime.now(BJ).strftime("%Y-%m-%d")

    pool = []
    with open("/sandbox/workspace/all_mainboard.csv", encoding="utf-8-sig") as f:
        next(f)
        for ln in f:
            parts = ln.strip().split(",")
            if len(parts) >= 2:
                code = parts[0].strip()
                if code.startswith(("688", "300", "301")) or "ST" in parts[1].upper() or "退" in parts[1]:
                    continue
                pool.append(("sh" + code if code.startswith("6") else "sz" + code, parts[1].strip()))
    if args.limit:
        pool = pool[:args.limit]
    print(f"[INFO] {date_str} 龙头定位扫描: {len(pool)} 只", flush=True)

    # Step1: 全市场数据
    bars_map = {}
    syms = [c for c, _ in pool]
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {}
        for i in range(0, len(syms), BATCH):
            futs[ex.submit(fetch_batch, syms[i:i + BATCH])] = 1
        done = 0
        for f in as_completed(futs):
            for k, v in f.result().items():
                if len(v) >= 4:
                    bars_map[k] = v
            done += 1
            if done % 15 == 0:
                print(f"  [进度] {done}/{len(futs)} 批", flush=True)
    stats = {}
    for code, name in pool:
        r = analyze_stock(code, bars_map.get(code, []), name)
        if r:
            stats[code] = r
    print(f"[INFO] 有效 {len(stats)} 只", flush=True)

    # Step2: 梯队定位
    zt_stocks = {c: s for c, s in stats.items() if s["is_zt"]}
    max_boards = max((s["boards"] for s in zt_stocks.values()), default=0)
    # 总龙头：最高连板且成交额最大者（并列取辨识度）
    zong = [s for s in zt_stocks.values() if s["boards"] == max_boards and max_boards >= 2]
    zong.sort(key=lambda s: -s["amount"])
    # 中军候选：未涨停但成交额前30 + 涨幅温和
    jun_cand = sorted([s for s in stats.values() if not s["is_zt"]], key=lambda s: -s["amount"])[:30]
    # 跟风：涨停但连板=1 且成交额较小
    gen = [s for s in zt_stocks.values() if s["boards"] == 1]

    # Step3: 板块归属（优先 sector_component.json code直查，board leadStock 名称匹配兜底）
    # 3a. 新浪行业+概念成分映射直查（quant_scripts/sector_component.json，覆盖3300只/212板块）
    sector_map = {}
    for cand in ("quant_scripts/sector_component.json", "outputs/sector_component.json", "/sandbox/workspace/outputs/sector_component.json"):
        try:
            with open(cand, encoding="utf-8") as f:
                scd = json.load(f)
            sector_map = scd.get("code_sector", {})
            if sector_map:
                print(f"[INFO] 板块成分映射: {len(sector_map)} 只 (源 {cand})", flush=True)
                break
        except Exception:
            continue
    for code, st in stats.items():
        c6 = code[2:] if code.startswith(("sh", "sz")) else code
        st["sector"] = (sector_map.get(c6) or [""])[0]
        st["sector_rank"] = 99
    # 3b. board 领涨股名匹配兜底（对板块成分未命中者）
    try:
        hot = cli("board")
        sector_lead = {}  # 板块名 -> 领涨股名
        sector_rank = {}  # 板块名 -> 排名（顺序）
        _rk = 0
        for ln in hot.splitlines():
            s = ln.strip()
            if not s.startswith("|") or "leadStock" in s or "---" in s:
                continue
            parts = [p.strip() for p in s.strip("|").split("|")]
            if len(parts) >= 6:
                _rk += 1
                name = parts[0]
                lead = parts[5]
                m = re.search(r"([\u4e00-\u9fffA-Za-z]+)\((\d+\.?\d*)\)", lead)
                if m:
                    sector_lead[name] = m.group(1)
                    sector_rank[name] = _rk
        name2code = {n.replace(" ", ""): c for c, n in pool}
        for code, st in zt_stocks.items():
            if st["sector"]:
                continue  # 成分映射已命中
            nm = st["name"].replace(" ", "")
            for sec, lead in sector_lead.items():
                if lead.replace(" ", "") == nm:
                    st["sector"] = sec
                    st["sector_rank"] = sector_rank.get(sec, 99)
                    break
    except Exception:
        pass
    # 板块龙头：板块内涨停股中连板最高者
    sector_boss = {}
    for code, st in zt_stocks.items():
        if st.get("sector"):
            sec = st["sector"]
            if sec not in sector_boss or st["boards"] > sector_boss[sec]["boards"]:
                sector_boss[sec] = st
    # 中军补充板块标注
    for st in jun_cand:
        nm = st["name"].replace(" ", "")
        st["sector"] = next((sec for sec, lead in sector_lead.items() if lead.replace(" ", "") == nm), "")

    # Step3.5: 机构锁仓识别（高连板梯队拉龙虎榜）
    print("[INFO] 高连板机构龙虎榜检查...", flush=True)
    gaolb_tmp = [s for s in zt_stocks.values() if s["boards"] >= 2]
    for s in gaolb_tmp:
        f = fetch_asfund_lhb(s["code"])
        s["inst_net"] = f["inst_net"] if f else None
        s["main_flow"] = f["flow"] if f else None
        s["inst_tag"] = "🏛️机构" if f and f["inst_net"] and f["inst_net"] > 0 else ""
        time.sleep(0.5)
    print(f"  机构龙虎榜完成 {len(gaolb_tmp)} 只")

    # Step4: 五维评分（简版：连板+量比+成交额+炸板）
    def score5(s):
        sc = 0
        sc += min(s["boards"], 7) * 10          # 盘面地位
        sc += min(s["vol_ratio"], 5) * 4         # 资金量能
        sc += min(s["amount"] / 5, 4) * 3        # 成交额(亿)
        if s["tian_di"]:
            sc -= 30
        if s["open_board"]:
            sc -= 10
        return sc
    for s in stats.values():
        s["score5"] = score5(s)

    # 财联社元数据（封板时间 / 板块内领涨次数）——失败降级为空
    cls_meta = fetch_cls_leader_meta()

    # 输出
    os.makedirs("/sandbox/workspace/outputs", exist_ok=True)
    L = [f"# 🐲 龙头定位 {date_str}\n",
         f"**扫描**: {len(pool)} 只 | **涨停**: {len(zt_stocks)} | **最高连板**: {max_boards} 板\n"]
    # 总龙头
    L.append(f"\n## 👑 总龙头（{len(zong)}只）\n")
    if zong:
        L.append("| 代码 | 名称 | 现价 | 连板 | 涨幅% | 成交亿 | 量比 | 封板 | 领涨次数 | 类型 | 五维分 |")
        L.append("|------|------|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---|:---:|")
        for s in zong[:5]:
            _m = cls_meta.get((s['code'] or '')[-6:], {})
            _seal = _m.get('seal') or '—'
            _hn = _m.get('head_num')
            if _hn is None:
                _typ = '·'
            elif _hn >= 3:
                _typ = '⭐带动型'
            elif _hn <= 1 and s['boards'] >= 3:
                _typ = '🐺独狼型'
            else:
                _typ = '·'
            L.append(f"| {s['code']} | {s['name']} | {_px(s)} | **{s['boards']}板** | {s['chg']:+.1f} | {s['amount']} | {s['vol_ratio']} | {_seal} | {_hn if _hn is not None else '—'} | {_typ} | {s['score5']} |")
    # 高连板梯队（2板+）
    gaolb = sorted([s for s in zt_stocks.values() if s["boards"] >= 2], key=lambda s: (-s["boards"], -s["amount"]))
    L.append(f"\n## 🏆 高连板梯队（2板以上 {len(gaolb)}只）\n")
    if gaolb:
        L.append("| 代码 | 名称 | 现价 | 连板 | 涨幅% | 成交亿 | 量比 | 封板 | 领涨次数 | 板块 | 机构 | 五维分 |")
        L.append("|------|------|:---:|:---:|:---:|:---:|:---:|:---:|:---:|------|:---:|:---:|")
        for s in gaolb[:20]:
            _m = cls_meta.get((s['code'] or '')[-6:], {})
            _seal = _m.get('seal') or '—'
            _hn = _m.get('head_num')
            L.append(f"| {s['code']} | {s['name']} | {_px(s)} | {s['boards']}板 | {s['chg']:+.1f} | {s['amount']} | {s['vol_ratio']} | {_seal} | {_hn if _hn is not None else '—'} | {s.get('sector','')} | {s.get('inst_tag','')} | {s['score5']} |")
    # 板块龙头表
    L.append(f"\n## 🗂️ 板块龙头（{len(sector_boss)}个板块）\n")
    if sector_boss:
        L.append("| 板块 | 龙头 | 代码 | 现价 | 连板 | 封板 | 领涨次数 | 板块热度排名 | 判定 |")
        L.append("|------|------|------|:---:|:---:|:---:|:---:|:---:|:---|")
        for sec, st in sorted(sector_boss.items(), key=lambda x: x[1].get("sector_rank", 99))[:12]:
            _m = cls_meta.get((st['code'] or '')[-6:], {})
            _seal = _m.get('seal') or '—'
            _hn = _m.get('head_num')
            _tag = ''
            if _hn is not None and _seal != '—':
                if _hn >= 3 and _seal <= '10:00':
                    _tag = '⭐真龙头'
                elif _seal <= '10:00' or _hn >= 3:
                    _tag = '·待确认'
                else:
                    _tag = '—'
            L.append(f"| {sec} | {st['name']} | {st['code']} | {_px(st)} | {st['boards']}板 | {_seal} | {_hn if _hn is not None else '—'} | {st.get('sector_rank','-')} | {_tag} |")
    # 中军
    L.append(f"\n## 🏛️ 中军候选（成交额TOP30非涨停·趋势核心）\n")
    L.append("| 代码 | 名称 | 现价 | 涨幅% | 成交亿 | 量比 | 五维分 |")
    L.append("|------|------|:---:|:---:|:---:|:---:|:---:|")
    for s in jun_cand[:15]:
        L.append(f"| {s['code']} | {s['name']} | {_px(s)} | {s['chg']:+.1f} | {s['amount']} | {s['vol_ratio']} | {s['score5']} |")
    # 跟风
    L.append(f"\n## 🌬️ 跟风首板（{len(gen)}只，仅列成交额前15）\n")
    gen.sort(key=lambda s: -s["amount"])
    for s in gen[:15]:
        L.append(f"- {s['code']} {s['name']} 现价{_px(s)} 首板 {s['chg']:+.1f}% 成交{s['amount']}亿")
    # 见顶预警（含量价背离）
    L.append(f"\n## ⚠️ 见顶五维预警\n")
    warns = []
    # ① 量价背离：指数创新高但缩量
    try:
        idx = cli("kline sh000001 --period day --limit 6 --fq qfq")
        idx_rows = []
        for ln in idx.splitlines():
            s = ln.strip()
            if not s.startswith("|") or "date" in s or "---" in s:
                continue
            parts = [p.strip() for p in s.strip("|").split("|")]
            if re.match(r"\d{4}-\d{2}-\d{2}", parts[0]):
                try:
                    idx_rows.append({"d": parts[0], "c": float(parts[2]), "v": float(parts[5])})
                except ValueError:
                    continue
        if len(idx_rows) >= 3:
            last, prev = idx_rows[-1], idx_rows[-2]
            if last["c"] >= max(r["c"] for r in idx_rows[:-1]) and last["v"] < prev["v"] * 0.9:
                warns.append(f"①量价背离：指数创{len(idx_rows)-1}日新高但缩量({last['v']/1e8:.0f}亿 vs 前日{prev['v']/1e8:.0f}亿)")
    except Exception:
        pass
    if zong and any(s["tian_di"] or s["open_board"] for s in zong):
        warns.append("②龙头崩塌：总龙头开板/天地板")
    lb_2plus = sum(1 for s in zt_stocks.values() if s["boards"] >= 2)
    if lb_2plus <= 3:
        warns.append("连板梯队高度压缩（2板以上≤3只）→ 情绪冰点征兆")
    for s in zt_stocks.values():
        if s["tian_di"]:
            warns.append(f"天地板：{s['code']} {s['name']}")
    L.append("\n".join(f"- {w}" for w in warns) if warns else "- 暂无明显见顶信号")
    # 实时ST/退市兜底（清单快照可能漏掉后续戴帽股）
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from st_guard import check_st_batch
        _codes = [c for c in zt_stocks.keys()]
        _st, _ = check_st_batch(_codes)
        for _c in _st:
            zt_stocks.pop(_c, None)
        if _st:
            print(f"[ST过滤] 剔除 {len(_st)} 只ST/退市: {sorted(_st)}", flush=True)
    except Exception as e:
        print(f"[WARN] st_guard 校验失败: {e}", flush=True)

    report = "\n".join(L)
    md_path = f"/sandbox/workspace/outputs/龙头定位_{date_str}.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(_hlmd(report))
    # 跟踪池
    # ⚠️ 2026-09-15 修复：原写 "/sandbox/workspace/longtou_pool.txt"（=仓库根），而 workflow 提交的是
    #    "quant_scripts/longtou_pool.txt" → 路径错位，导致股池实际自 2026-08-17 起断更近一个月（一直"假绿"）。
    _pool_paths = (os.path.join(os.path.dirname(os.path.abspath(__file__)), "longtou_pool.txt"),
                   "/sandbox/workspace/quant_scripts/longtou_pool.txt",
                   "quant_scripts/longtou_pool.txt",
                   "/sandbox/workspace/longtou_pool.txt")
    _pp = next((x for x in _pool_paths if os.path.isdir(os.path.dirname(x))), _pool_paths[-1])
    print(f"[INFO] 股池写出: {_pp}")
    with open(_pp, "w", encoding="utf-8") as f:
        f.write(f"# 龙头池 {date_str}\n")
        for s in (zong + gaolb[:10] + jun_cand[:10]):
            f.write(f"{s['code']} # {s['name']}（{s['boards']}板/{round(s['score5'], 1)}分）\n")
    print(report[:2500])
    print(f"\n[OK] 报告: {md_path}")
    with open(f"/sandbox/workspace/outputs/龙头定位_{date_str}.json", "w", encoding="utf-8") as f:
        json.dump({"date": date_str, "zong": zong, "gaolb": gaolb[:20], "jun": jun_cand[:15],
                   "gen": gen[:15], "warns": warns}, f, ensure_ascii=False, indent=1)

if __name__ == "__main__":
    main()
