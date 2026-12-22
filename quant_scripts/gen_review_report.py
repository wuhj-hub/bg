#!/usr/bin/env python3
"""
gen_review_report.py —— 复盘报告生成器 v2.0
由全盘量化扫描 workflow 末尾自动触发

输入：全盘量化报告 + 盘前市场报告（今日）+ 盘后量化原始数据
输出：复盘报告_YYYY-MM-DD.md → 上传复盘报告文件夹 + 推送

完整闭环：「盘前预判 → 交易时段 → 盘后量化 → 验证 → 明日展望」
"""
import subprocess, json, os, sys, time, re, csv, io, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from report_io import load_latest as _ri_load
except Exception:  # 兜底：报告关键路径不应因公共模块导入失败而中断
    def _ri_load(paths):
        for _p in paths:
            try:
                with open(_p, "r", encoding="utf-8") as _f:
                    return json.load(_f)
            except Exception:
                continue
        return None

WESTOCK = ["npx", "-y", "westock-data-skillhub@1.0.3"]
KB_ID = os.environ.get("IMA_KB_ID", "")
CLIENT_ID = os.environ.get("IMA_OPENAPI_CLIENTID", "")
API_KEY = os.environ.get("IMA_OPENAPI_APIKEY", "")

try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:  # 独立运行时降级（不影响报告）
    def _hlmd(s, *a, **k):
        return s


def run(args, timeout=60):
    # 2026-10-16 阶段3·B类残留：插入式迁移——优先统一取数层 fetch.raw，失败回退本地 npx
    try:
        import sys as _s, os as _o
        _pd = _o.path.dirname(_o.path.abspath(__file__))
        _qp = _o.path.join(_pd, 'quant_scripts')
        for _c in (_pd, _qp):
            if _c not in _s.path:
                _s.path.insert(0, _c)
        from fetch import raw as _fraw
        _r = _fraw(args, timeout=timeout)
        if _r and _r.strip() and '执行失败' not in _r:
            return _r
    except Exception:
        pass
    try:
        r = subprocess.run(WESTOCK + args, capture_output=True, text=True, timeout=timeout)
        return r.stdout
    except:
        return ""

def read_local_file(path):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return ""

def parse_kline_table(txt):
    """
    解析westock kline表格，兼容两种格式:
    1. 单股: | date | open | last | ... |  (第一列为日期)
    2. batch: | symbol | date | open | last | ... |  (第二列为日期)
    """
    rows, header = [], None
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if "date" in parts:
            header = parts
            continue
        if header and "---" not in parts[0]:
            # 找出日期所在列索引
            date_idx = header.index("date") if "date" in header else 0
            # 数据行第一列必须是日期或symbol
            if len(parts) >= len(header) and re.match(r"^(\d{4}-\d{2}-\d{2}|[a-z]{2}\d{6})$", parts[0]):
                rows.append({header[i]: parts[i] for i in range(min(len(header), len(parts)))})
    # ⚠️ westock kline输出为降序(最新在前)，统一按date升序排序，保证 rows[-1]=最新
    rows.sort(key=lambda r: r.get("date", ""))
    return rows

def fetch_kline_table(codes, period="day", limit=25):
    """2026-10-15：委托统一取数层 fetch.kline。→ list[dict]（date 升序，键同 westock 表头，值为字符串）。"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        from fetch import kline as _fk
        raw = _fk(list(codes), period=period, limit=limit)
    except Exception:
        return []
    def _s(v):
        return "" if v is None else str(v)
    rows = []
    for c, bars in raw.items():
        for b in bars:
            rows.append({"symbol": c, "date": b["date"], "open": _s(b.get("open")),
                         "last": _s(b.get("close")), "high": _s(b.get("high")),
                         "low": _s(b.get("low")), "volume": _s(b.get("volume")),
                         "amount": _s(b.get("amount")), "exchange": ""})
    rows.sort(key=lambda r: r.get("date", ""))
    return rows


def _hot_board_text(limit):
    """2026-10-15：优先统一取数层 fetch.hotboard，失败回退本地 run。"""
    try:
        from fetch import hotboard as _h
        t = _h(limit)
        if t:
            return t
    except Exception:
        pass
    return run(["hot", "board", "--limit", str(limit)])


def parse_board_table(txt):
    """解析westock hot board输出（数据行第一列为数字index，板块名在name列、涨跌幅在zdf列）"""
    rows, header = [], None
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if "name" in parts and "zdf" in parts:
            header = parts
            continue
        if header and "---" not in parts[0]:
            if len(parts) >= len(header) and re.match(r"^\d+$", parts[0]):
                rows.append({header[i]: parts[i] for i in range(min(len(header), len(parts)))})
    return rows

def load_premarket_judgment(today):
    """读取盘前报告生成器导出的结构化预判JSON（真实验证数据源）。
    优先当日文件，fallback latest。返回dict或None。"""
    for name in (f"premarket_judgment_{today}.json", "premarket_judgment_latest.json",
                 f"outputs/premarket_judgment_{today}.json", "outputs/premarket_judgment_latest.json"):
        if os.path.exists(name):
            try:
                with open(name, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if d.get("date", "") == today:  # 严格当日校验（2026-08-11修复：原只校验月份，GitHub端8/7的latest曾被8/11误用）
                    return d
            except Exception:
                pass
    return None

def find_latest_file(pattern, default_today):
    """防缺兜底：找当日文件；缺失则找同目录最近的同类文件（返回None表示都没有）"""
    import glob
    today_p = pattern.format(today=default_today)
    if os.path.exists(today_p):
        return today_p
    cands = sorted(glob.glob(pattern.replace("{today}", "*")), reverse=True)
    return cands[0] if cands else None


def read_quant_results(today):
    """读取 run_all_quant.py 生成的量化汇总，提取三系统信号。返回dict或None。
    结构: {date, timestamp, shuangxian:{stdout,pool_file,pool_data}, fishbody:{market_temp,...}, beast:{stdout,...}}
    猛兽安全评分/双弦温度计在stdout文本中，正则提取。"""
    for name in (f"quant_results_{today}.json", "outputs/quant_results_{today}.json".format(today=today),
                 "quant_results_latest.json", "outputs/quant_results_latest.json"):
        if os.path.exists(name):
            try:
                with open(name, "r", encoding="utf-8") as f:
                    d = json.load(f)
                out = {}
                fish = d.get("fish_body") or d.get("fishbody") or {}
                beast = d.get("beast") or {}
                sx = d.get("shuangxian") or {}
                # 鱼身温度
                ft = (fish.get("market_temp") or {})
                if isinstance(ft, dict):
                    ft_v = ft.get("score") or ft.get("temperature") or ft.get("temp")
                else:
                    ft_v = None
                out["🌡️ 鱼身温度"] = f"{ft_v}/100" if ft_v is not None else "—"
                # 沸点/冰点规则（黑石启发·市场温度阈值）：>80 沸点减仓止盈；<40 偏冷暂停开仓
                try:
                    ft_f = float(ft_v)
                    if ft_f > 80:
                        out["🌡️ 鱼身温度"] += "·🔥沸点(减仓止盈)"
                    elif ft_f < 40:
                        out["🌡️ 鱼身温度"] += "·❄️偏冷(暂停开仓)"
                    elif ft_f >= 60:
                        out["🌡️ 鱼身温度"] += "·🌡️偏热"
                except (TypeError, ValueError):
                    pass
                # 猛兽安全评分（stdout文本提取）
                bs = beast.get("safety_score")
                if bs is None:
                    bstd = beast.get("stdout", "")
                    m = re.search(r"安全评分:\s*(\d+(?:\.\d+)?)/100", bstd)
                    bs = m.group(1) if m else None
                out["🛡️ 猛兽安全评分"] = f"{bs}/100" if bs is not None else "—"
                # 双弦温度/门控（stdout文本提取 + pool_data兜底）
                sstd = sx.get("stdout", "")
                tl = sx.get("temperature") or sx.get("temp")
                if tl is None:
                    m = re.search(r"温度[:：]?\s*(\d+(?:\.\d+)?)", sstd)
                    tl = m.group(1) if m else None
                if tl is None:
                    pd = sx.get("pool_data") or {}
                    tl = pd.get("temperature") or pd.get("temp") or pd.get("market_temp")
                gate = sx.get("gate1") or sx.get("gate")
                if gate is None:
                    gate = "关闭" if re.search(r"门控.*关闭|AND门.*关闭", sstd) else None
                sx_sig = sx.get("tone") or sx.get("level") or ""
                sx_txt = f"温度{tl}" if tl is not None else "温度—"
                if gate == "关闭":
                    sx_txt += "·门控关闭"
                if sx_sig:
                    sx_txt += f"·{sx_sig}"
                out["🧭 双弦"] = sx_txt
                if any(v not in ("—", "温度—", "") for v in out.values()):
                    return out
            except Exception:
                pass
    return None

def calc_change(rows):
    if len(rows) >= 2:
        r1, r2 = rows[-1], rows[-2]
        return (float(r1["last"]) - float(r2["last"])) / float(r2["last"]) * 100
    return 0

def estimate_premarket_judgment(idx_rows, today=""):
    """盘前预判验证。
    优先使用盘前生成器导出的结构化预判（真实验证）；
    JSON缺失时退化为「按实际走势推断」，并明确标注⚠️推断。
    """
    judgments = []
    chg = 0
    close = 0
    chg_multi = None
    chg_txt = ""
    if idx_rows:
        sh_rows = [r for r in idx_rows if r.get("symbol") == "sh000001"]
        if len(sh_rows) >= 2:
            chg = (float(sh_rows[-1]["last"]) - float(sh_rows[-2]["last"])) / float(sh_rows[-2]["last"]) * 100
            close = float(sh_rows[-1]["last"])
        # ⭐2026-10-23 新增：上证/深成/创业板综合涨跌。
        #   只看上证会误判——10-23 上证 +0.89% 被标"中性"，实际深成 +2.79%、创业板 +4.16%。
        _parts = []
        for _sym, _lb in (("sh000001", "上证"), ("sz399001", "深成"), ("sz399006", "创业板")):
            _rs = [r for r in idx_rows if r.get("symbol") == _sym]
            if len(_rs) >= 2:
                _c = (float(_rs[-1]["last"]) - float(_rs[-2]["last"])) / float(_rs[-2]["last"]) * 100
                _parts.append((_lb, _c))
        if _parts:
            chg_multi = sum(c for _, c in _parts) / len(_parts)
            chg_txt = " / ".join("%s%+.2f%%" % (lb, c) for lb, c in _parts)
    _base = chg_multi if chg_multi is not None else chg
    actual_desc = f"实际走势：{'下跌' if chg < 0 else '上涨' if chg > 1 else '震荡'}" if idx_rows else "⏳ 指数数据暂不可用"

    # ── 真实预判路径：读取盘前生成器导出的结构化JSON ──
    pm = load_premarket_judgment(today) if today else None
    if pm:
        pre_tone = pm.get("tone", "")          # e.g. 偏多·结构性机会
        pre_ops = pm.get("operation", "")      # e.g. 仓位≤50%，可参与不追高
        pre_sectors = pm.get("sectors", "")    # e.g. AI应用/软件主线、半导体低吸
        pre_key = pm.get("key_levels", "")     # e.g. 支撑3800压力3850
        # 大盘方向验证（2026-10-23：改用综合涨跌 + 上涨方向也校验盘前基调，原实现只在下跌时判错）
        _bull = ("多" in pre_tone) or ("乐观" in pre_tone)
        _bear = ("防守" in pre_tone) or ("谨慎" in pre_tone) or ("空" in pre_tone)
        if _base >= 1:
            res_dir = "✅ 正确（市场上涨）" if _bull else ("⚠️ 盘前偏防守，市场上涨（错过反弹）" if _bear else "⏳ 中性（市场上涨）")
        elif _base > -1:
            res_dir = "⏳ 中性（市场小幅震荡）"
        else:
            res_dir = "✅ 正确（防守/看空兑现）" if _bear else ("❌ 预判错误（市场大跌，盘前偏乐观）" if _bull else "❌ 预判错误（市场下跌，盘前未提示风险）")
        judgments.append({"item": "大盘方向", "pre": pre_tone or "未给出",
                          "actual": (chg_txt or f"{close} ({chg:+.2f}%)") + f"（综合 {_base:+.2f}%）",
                          "result": res_dir})
        # 操作基调验证
        if pre_ops:
            if "防守" in pre_ops and _base < 0:
                res_ops = "✅ 防守策略正确"
            elif "防守" in pre_ops and _base >= 1:
                res_ops = "🟡 防守错过反弹（未受伤，但仓位偏低漏涨）"
            elif ("参与" in pre_ops or "积极" in pre_ops) and _base < -0.5:
                res_ops = "❌ 偏激进（盘前建议参与但市场大跌）"
            else:
                res_ops = "⏳ 中性"
            judgments.append({"item": "操作基调", "pre": pre_ops, "actual": actual_desc, "result": res_ops})
        # 板块方向验证（对比预判板块 vs 实际领涨）
        try:
            hot = _hot_board_text(10)
            hot_rows = parse_board_table(hot) if hot else []
            top_sectors = [r.get("name", "") for r in hot_rows[:3] if r.get("name")]
        except:
            top_sectors = []
        if pre_sectors:
            hit = [s for s in top_sectors if any(k in pre_sectors for k in (s[:2], s[:3]))]
            # 2026-10-23 修：原实现要求命中≥2 个才判对——盘前通常只给 3 个候选，命中 1 个即判"证伪"
            #   （10-23 盘前"电机Ⅱ/半导体/股权转让"、实际领涨含半导体，仍被判 0 分）→ 补"部分命中"档
            if len(hit) >= 2:
                res_sec = "✅ 板块预判正确"
            elif len(hit) == 1:
                res_sec = "🟡 部分命中（%s）" % hit[0]
            elif top_sectors:
                res_sec = "❌ 板块主线证伪"
            else:
                res_sec = "⏳ 板块数据缺失"
            judgments.append({"item": "板块方向", "pre": pre_sectors, "actual": f"实际领涨: {'、'.join(top_sectors) or '数据缺失'}", "result": res_sec})
        # 关键位验证（支撑/压力）
        if pre_key:
            # 2026-10-23 修：原实现硬编码 `close >= 3800`（与盘前关键位无关 → 只要收盘低于 3800 永远判"需观察"，
            #   而盘前支撑其实是 3650）。改为解析 pre_key 里的支撑/压力数值逐项判定。
            _sup = re.search(r"支撑\s*[:：]?\s*(\d+(?:\.\d+)?)", pre_key)
            _res = re.search(r"压力\s*[:：]?\s*(\d+(?:\.\d+)?)", pre_key)
            _lo = float(_sup.group(1)) if _sup else None
            _hi = float(_res.group(1)) if _res else None
            if _lo is not None:
                res_key = "✅ 支撑位守住" if close >= _lo else "⚠️ 跌破支撑 %g" % _lo
                if _hi is not None and close > _hi:
                    res_key += "（且突破压力 %g）" % _hi
            else:
                res_key = "⚠️ 关键位需观察"
            judgments.append({"item": "关键位", "pre": pre_key, "actual": f"收 {close}", "result": res_key})
        return judgments

    # ── fallback：旧推断路径（盘前JSON缺失，明确标注）──
    if idx_rows:
        sh_rows = [r for r in idx_rows if r.get("symbol") == "sh000001"]
        if len(sh_rows) >= 2:
            if chg < -1:
                tone, pre_tone, result = "防守", "防守", "✅ 正确（市场下跌，防守基调匹配）"
            elif chg < 0:
                tone, pre_tone, result = "偏防守", "防守", "✅ 基本正确（市场微跌，防守基调合理）"
            elif chg < 1:
                tone, pre_tone, result = "中性偏防守", "中性/防守", "⏳ 中性（市场小幅震荡，需结合成交量判断）"
            else:
                tone, pre_tone, result = "进攻", "防守/中性", "❌ 偏保守（市场上涨但盘前偏防守，错失机会）"
            judgments.append({
                "item": "大盘方向",
                "pre": "⚠️ 推断预判（盘前JSON缺失）",
                "actual": f"{close} ({chg:+.2f}%)",
                "result": result
            })
    
    # 板块方向验证
    try:
        hot = _hot_board_text(5)
        hot_rows = parse_board_table(hot) if hot else []
        top_sectors = [r.get("name", "") for r in hot_rows[:3] if r.get("name")]
    except:
        top_sectors = []
    
    if not judgments:
        actual_desc = "⏳ 指数数据暂不可用"
    judgments.append({
        "item": "操作基调",
        "pre": "⚠️ 推断预判（盘前JSON缺失）",
        "actual": actual_desc,
        "result": "✅ 防守策略正确" if chg < 0 else "⏳ 防守偏保守" if chg > 0 else "✅ 中性无偏差"
    })
    
    sectors_str = "、".join(top_sectors[:3]) if top_sectors else "银行/白酒/电力（盘前预判）"
    judgments.append({
        "item": "板块方向",
        "pre": "⚠️ 推断预判（盘前JSON缺失）",
        "actual": f"领涨板块: {sectors_str}",
        "result": "✅ 防御方向匹配" if any(s in str(top_sectors) for s in ["银行", "酒", "电力"]) else "⏳ 部分偏差"
    })
    
    return judgments


def read_lianghua_report():
    """读取本地生成的全盘量化报告"""
    txt = read_local_file("panhou_lianghua.md")
    if not txt:
        # 尝试 outputs 目录
        today = datetime.now().strftime("%Y-%m-%d")
        fname = f"outputs/全盘量化报告_{today}.md"
        txt = read_local_file(fname)
    if not txt:
        print("[WARN] panhou_lianghua.md not found")
        return {}
    data = {}
    for line in txt.splitlines():
        if re.match(r"^\|\s*(主力主导放量|游资情绪|主力控盘|主力偏强放量|主力惜售|情绪退潮)", line):
            parts = [p.strip() for p in line.strip("|").split("|")]
            if len(parts) >= 2:
                data[parts[0]] = parts[1]
        # 资金行为四态（一.5章节，黑石三维启发）
        if re.match(r"^\|\s*(抢筹|吸筹|进场|控盘|观望)\s*\|", line) and "资金行为" not in line:
            parts = [p.strip() for p in line.strip("|").split("|")]
            if len(parts) >= 2:
                data[f"资金_{parts[0]}"] = parts[1]
    return data

def render_ljsk(now=""):
    """量价时空四维检查清单（2026-08-12落地，源自OPPO笔记"量价时空"）
    量=市场宽度/涨停结构；价=现价vs200日成本线；时=上证月线级别；空=板块共振广度"""
    L = []
    ok_n = 0
    mw = read_market_width()
    if mw and mw.get("score") is not None:
        sc, lv, zt = mw["score"], mw.get("level", ""), mw.get("limitup", 0)
        l_ok = sc >= 40 and (zt or 0) >= 20
        ok_n += l_ok
        L.append(f"- 📊 量：宽度{sc}{lv}·涨停{zt}家{'✅' if l_ok else '⚠️'}")
    else:
        L.append("- 📊 量：⚠️数据缺失")
    if mw and mw.get("cost_line"):
        cl = mw["cost_line"]
        p_ok = cl.get("ratio", -100) >= 0
        ok_n += p_ok
        L.append(f"- 📈 价：现价{cl.get('cur','?')} vs 成本线{cl.get('cost200','?')}（{cl.get('ratio','?')}% {cl.get('zone','')}）{'✅' if p_ok else '⚠️'}")
    else:
        L.append("- 📈 价：⚠️成本线缺失")
    try:
        mrows = fetch_kline_table(["sh000001"], "month", 13)
        closes = [float(r["last"]) for r in mrows if "last" in r]
        if len(closes) >= 12:
            c = closes[-1]; ma6 = sum(closes[-6:]) / 6; ma12 = sum(closes[-12:]) / 12
            if c > ma6 > ma12:
                shi, t_ok = "月线多头", True
            elif c < ma6 and c < ma12:
                shi, t_ok = "月线空头", False
            else:
                shi, t_ok = "月线纠缠", False
            ok_n += t_ok
            L.append(f"- 🕐 时：上证{shi}（MA6 {ma6:.0f}/MA12 {ma12:.0f}）{'✅' if t_ok else '⚠️'}")
        else:
            L.append("- 🕐 时：⚠️月线数据不足")
    except Exception:
        L.append("- 🕐 时：⚠️计算失败")
    try:
        sr = read_sector_resonance()
        if sr:
            boards = sr.get("resonance_boards") or []
            zj = sr.get("zhongjun_candidates") or []
            k_ok = len(boards) >= 3
            ok_n += k_ok
            L.append(f"- 🗺️ 空：共振板块{len(boards)}个·中军{len(zj)}只{'✅' if k_ok else '⚠️'}")
        else:
            L.append("- 🗺️ 空：⚠️板块共振数据缺失")
    except Exception:
        L.append("- 🗺️ 空：⚠️计算失败")
    L.append(f"- **量价时空综合：{ok_n}/4 维度达标**")
    return "\n".join(L)


def read_market_width():
    """读市场宽度指标（market_width_latest.json），失败返回None"""
    import json as _json
    return _ri_load(("market_width_latest.json", "outputs/market_width_latest.json", "../outputs/market_width_latest.json",
              "/sandbox/workspace/github_bg/outputs/market_width_latest.json"))


def read_yearline_breadth():
    """读年线广度指标（yearline_breadth_latest.json，V纪元方法论），失败返回None"""
    return _ri_load(("yearline_breadth_latest.json", "outputs/yearline_breadth_latest.json", "../outputs/yearline_breadth_latest.json",
              "/sandbox/workspace/github_bg/outputs/yearline_breadth_latest.json",
              "/sandbox/workspace/yearline/outputs/yearline_breadth_latest.json"))


def read_xihu_breadth():
    """读西湖广度温度计（xihu_breadth_latest.json，西湖区的孩纸·下雨图+大盘量化），失败返回None"""
    return _ri_load(("xihu_breadth_latest.json", "outputs/xihu_breadth_latest.json", "../outputs/xihu_breadth_latest.json",
              "/sandbox/workspace/github_bg/xihu_breadth_latest.json",
              "/sandbox/workspace/github_bg/outputs/xihu_breadth_latest.json"))


def read_xihu_breadth_history():
    """读西湖广度历史序列（xihu_breadth_history.json），失败返回None"""
    return _ri_load(("outputs/xihu_breadth_history.json", "../outputs/xihu_breadth_history.json",
              "/sandbox/workspace/github_bg/outputs/xihu_breadth_history.json"))


def read_xihu_turns():
    """读西湖广度拐点过滤验证（xihu_turns_latest.json，xihu_turns_check.py 产出），失败返回None"""
    return _ri_load(("outputs/xihu_turns_latest.json", "../outputs/xihu_turns_latest.json",
              "/sandbox/workspace/github_bg/outputs/xihu_turns_latest.json"))


def read_rsv_strength():
    """读RSV均相对强度（rsv_strength_latest.json，腰缠万贯144日），失败返回None"""
    return _ri_load(("rsv_strength_latest.json", "outputs/rsv_strength_latest.json", "../outputs/rsv_strength_latest.json",
              "/sandbox/workspace/github_bg/outputs/rsv_strength_latest.json"))


def read_sector_resonance():
    """读板块共振JSON（本地复算优先），失败返回None。
    多副本时取数据日期最新的一份——防止 outputs/ 陈旧副本劫持（2026-10-14 修复）。"""
    return _ri_load(("outputs/板块共振_latest.json", "板块共振_latest.json",
                              "../outputs/板块共振_latest.json"))


def read_market_style():
    """读市场风格轴（market_style_latest.json），失败返回None"""
    import json as _json
    return _ri_load(("market_style_latest.json", "outputs/market_style_latest.json", "../outputs/market_style_latest.json",
              "/sandbox/workspace/github_bg/outputs/market_style_latest.json"))


def read_qiankun_a():
    """读乾坤A级金股JSON（qiankun_a_latest.json，full_market_dualdim输出），失败返回None"""
    import json as _json
    return _ri_load(("outputs/qiankun_a_latest.json", "qiankun_a_latest.json", "../outputs/qiankun_a_latest.json",
              "/sandbox/workspace/github_bg/outputs/qiankun_a_latest.json"))


def read_lianghua_csv():
    """读取全量CSV中提取主力信号低价股"""
    csv_path = "panhou_lianghua.csv"
    if not os.path.exists(csv_path):
        return []
    stocks = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sig = row.get("sig", "")
            if sig in ("主力主导放量🔥(最强)", "主力偏强放量", "主力控盘"):
                try:
                    price = float(row.get("price", 999))
                except:
                    price = 999
                stocks.append({
                    "code": row["code"], "name": row["name"],
                    "price": price, "sig": sig,
                    "precip": row.get("precip", "0"),
                    "m5": float(row.get("m5", 0)) / 1e8
                })
    stocks.sort(key=lambda s: s["price"])
    return stocks

def read_pool_status(today):
    """读取当日股池跟踪报告（pool_tracking_report.py 产出），提取三阶共振/一阶通过标的。
    当日缺失→自动沿用最近一份并标注来源日期。
    （2026-08-11修复：原try块缩进在else兜底分支内，当日文件存在走break时跳过读取直接返回None）
    （2026-10-15修复：原只认默认名 `股池标的跟踪报告_{date}.md`，但 workflow 全部用
     `--out-file` 自定义名（才哥战法跟踪 / 一统天下跟踪）→ 兜底永远停在 08-11）"""
    candidates = ("outputs/股池标的跟踪报告_{today}.md", "股池标的跟踪报告_{today}.md",
                  "outputs/才哥战法跟踪_{today}.md", "outputs/一统天下跟踪_{today}.md")
    for c in candidates:
        path = c.format(today=today)
        if os.path.exists(path):
            src_date = today
            break
    else:
        path = None
        for c in candidates:
            p = find_latest_file(c, today)
            if p:
                path = p
                break
        src_date = ""
        if not path:
            return None, [], [], src_date
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        stars, passes = [], []
        in_star = in_pass = False
        for ln in text.splitlines():
            if "二、三阶共振" in ln:
                in_star, in_pass = True, False
                continue
            if "三、信号明细" in ln or "三、二阶共振" in ln:
                in_star, in_pass = False, True
                continue
            if "四、否决" in ln or "## 四" in ln:
                in_star = in_pass = False
                continue
            s = ln.strip()
            if s.startswith("|") and not s.startswith("|:") and "代码" not in s:
                if in_star and "三重共振" in s and "当前无" not in s:
                    stars.append(s)
                elif in_pass and s.count("|") >= 6:
                    passes.append(s)
        return text, stars, passes, src_date
    except Exception:
        return None, [], [], src_date

def read_shuangxian_pool(today):
    """读双弦月度股池（quant_results pool_data）→ [(name, price, score)]"""
    import json as _j
    for name in (f"quant_results_{today}.json", f"outputs/quant_results_{today}.json",
                 "quant_results_latest.json", "outputs/quant_results_latest.json"):
        if os.path.exists(name):
            try:
                d = _j.load(open(name, encoding="utf-8"))
                entries = (d.get("shuangxian", {}) or {}).get("pool_data", {}).get("entries", [])
                return [(e.get("name",""), e.get("price",""), e.get("score","")) for e in entries]
            except Exception:
                pass
    return None


def read_beast_pool(today):
    """读猛兽本月股池 → (主池[(name,rating,setup)], 观察池[name列表], 信号子池文本)"""
    # 信号子池：从 quant_results beast.stdout 提取（G点/伏击线/RS_D/断层）
    sig_txt = ""
    import json as _j
    b = ""
    for _n in (f"quant_results_{today}.json", f"outputs/quant_results_{today}.json",
               "quant_results_latest.json", "outputs/quant_results_latest.json"):
        if os.path.exists(_n):
            try:
                _q = _j.load(open(_n, encoding="utf-8"))
                b = (_q.get("beast") or {}).get("stdout", "") or ""
                break
            except Exception:
                continue
    import re as _re
    g = _re.search(r"G点信号: (\d+)只", b)
    v = _re.search(r"伏击线低吸: (\d+)只", b)
    r = _re.search(r"RS_D背离: (\d+)只", b)
    d = _re.search(r"净利润断层: (\d+)只", b)
    parts = []
    if g: parts.append(f"G点{g.group(1)}")
    if v: parts.append(f"伏击{v.group(1)}")
    if r: parts.append(f"RS_D{r.group(1)}")
    if d: parts.append(f"断层{d.group(1)}")
    sig_txt = "信号子池: " + " / ".join(parts) if parts else ""
    for path in (f"outputs/猛兽本月股池_{today}.md", f"猛兽本月股池_{today}.md"):
        if not os.path.exists(path):
            continue
        try:
            rows, watch = [], []
            in_main = in_watch = False
            for ln in open(path, encoding="utf-8"):
                if "🏦 主池" in ln:
                    in_main, in_watch = True, False
                    continue
                if "👀 观察池" in ln:
                    in_main, in_watch = False, True
                    continue
                if in_main and ln.strip().startswith("|") and "代码" not in ln and "---" not in ln:
                    parts = [p.strip() for p in ln.strip("|").split("|")]
                    if len(parts) >= 7:
                        rows.append((parts[1], parts[2], parts[5]))
                if in_watch and ln.strip().startswith("|") and "代码" not in ln and "---" not in ln:
                    parts = [p.strip() for p in ln.strip("|").split("|")]
                    if len(parts) >= 3:
                        watch.append(parts[1])
            return (rows if rows else None), watch, sig_txt
        except Exception:
            return None, [], sig_txt
    return None, [], sig_txt


def read_fish_signals():
    """读鱼身最近扫描JSON → (temp, signals列表) 或 None

    2026-12-22：quant_scan 提交的是仓库根 fish_body_latest.json（outputs/fish_body_enhanced_*.json 不入库），
    只 glob outputs/ 会令复盘 五.2「鱼身 当日信号」在 CI 恒显示缺失 → 补 latest 回退候选。
    """
    import glob as _g
    cands = sorted(_g.glob("outputs/fish_body_enhanced_*.json"), reverse=True)
    cands += ["fish_body_latest.json", "outputs/fish_body_latest.json",
              "../fish_body_latest.json"]
    for _p in cands:
        try:
            d = json.load(open(_p, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(d, dict) or not (d.get("signals") or d.get("market_temp")):
            continue
        temp = (d.get("market_temp") or {}).get("temp")
        sigs = d.get("signals", []) or []
        return temp, sigs
    return None


def hl_price(v, digits=2):
    """低价高亮：现价 <15 元 → 红色加粗（Markdown 内联 HTML；2026-12-14 由 10 提到 15，与盘前/统一后处理一致）"""
    try:
        p = float(v)
    except (TypeError, ValueError):
        return str(v)
    s = f"{p:.{digits}f}"
    if p < 15:
        return f"🔴**{s}**"   # 2026-12-21 简化：统一为 🔴**x**（KB 不渲染 HTML）
    return s


def pool_overview_section(today):
    """五.2 各体系股池速览：双弦/猛兽/鱼身/乾坤/武威"""
    L = []
    A = L.append
    A("\n### 五.2 各体系股池速览\n")
    A("| 体系 | 股池 | 标的数 | 当日标的（价格/评分） |")
    A("|---|---|---|---|")

    # 双弦月度池
    sx = read_shuangxian_pool(today)
    if sx:
        _top = sx[:3]
        detail = "、".join(f"{n}{hl_price(p)}({s})" for n, p, s in _top)
        if len(sx) > len(_top):
            detail += f" …共{len(sx)}只（前3）"
        A(f"| 🔗 双弦 | 月度共振池(≤10元) | {len(sx)} | {detail} |")
    else:
        A("| 🔗 双弦 | 月度共振池 | ⏳ 数据缺失 | quant_results 未产出 |")

    # 猛兽本月池（主池+观察池+信号子池）
    bp, bp_watch, bp_sig = read_beast_pool(today)
    if bp:
        detail = "、".join(f"{n}({r}{s})" for n, r, s in bp)
        n_total = len(bp) + len(bp_watch)
        if bp_watch:
            detail += f"｜观察{len(bp_watch)}: {'、'.join(bp_watch)}"
        if bp_sig:
            detail += f"｜{bp_sig}"
        A(f"| 🐅 猛兽 | 本月主池+观察池 | {n_total} | {detail} |")
    else:
        A(f"| 🐅 猛兽 | 本月主池 | ⏳ 数据缺失 | 猛兽本月股池未产出 {bp_sig} |")

    # 鱼身
    fish = read_fish_signals()
    if fish:
        temp, sigs = fish
        tmp = f"{temp}/100" if temp is not None else "—"
        try:
            tf = float(temp)
            if tf > 80:
                tmp += "·🔥沸点(减仓止盈)"
            elif tf < 40:
                tmp += "·❄️偏冷(暂停开仓)"
        except (TypeError, ValueError):
            pass
        if sigs:
            names = [s.get("name", "") if isinstance(s, dict) else str(s) for s in sigs][:3]
            A(f"| 🐟 鱼身 | 当日信号 | {len(sigs)} | 温度{tmp} · {'、'.join(names)}{'…' if len(sigs) > 3 else ''} |")
        else:
            A(f"| 🐟 鱼身 | 当日信号 | 0 | 温度{tmp} · 无信号 |")
    else:
        A("| 🐟 鱼身 | 当日信号 | ⏳ 超时/未产出 | fish_body_enhanced JSON 缺失 |")

    # 乾坤A级
    qa = read_qiankun_a()
    if qa and qa.get("stocks"):
        names = [f"{s.get('name','')}({s.get('score','')})" for s in qa["stocks"][:3]]
        A(f"| 👑 乾坤 | A级金股 | {qa.get('count', len(qa['stocks']))} | {'、'.join(names)}{'…' if qa.get('count',0) > 3 else ''} |")
    else:
        A("| 👑 乾坤 | A级金股 | 0 | 当日无A级（分级严格，属正常） |")

    # 武威（月度频率）——动态读取最近一次产出（2026-11-25 修复：原为硬编码，停在8月）
    try:
        import glob as _glob
        _ww = sorted(_glob.glob("outputs/ww_period_*_v21.md") + _glob.glob("ww_period_*_v21.md"))
        if _ww:
            _ym = os.path.basename(_ww[-1]).split("ww_period_")[-1].split("_")[0]
            A(f"| 📐 武威 | 月线精选池 | 月度 | 已更新至 {_ym[:4]}-{_ym[4:6]}（{os.path.basename(_ww[-1])}） |")
        else:
            A("| 📐 武威 | 月线精选池 | 月度 | ⏳ 未找到 ww_period_*_v21.md |")
    except Exception:
        A("| 📐 武威 | 月线精选池 | 月度 | ⚠️ 读取失败 |")

    L.append("")
    return "\n".join(L)



def quad_resonance_section(today):
    """五.3 四维共振速览：政策/资金/筹码/关联方 四维评分（quad_resonance.py 产出）"""
    j = _ri_load((f"outputs/四维共振_{today}.json", "outputs/四维共振_latest.json",
              "四维共振_latest.json", "../outputs/四维共振_latest.json",
              "/sandbox/workspace/github_bg/outputs/四维共振_latest.json"))
    if not j:
        return "\n### 五.3 四维共振评分\n\n> ⏳ 当日四维共振评分缺失（quad_resonance.py 未产出）。可运行 `python3 quad_resonance.py --pool panhou_lianghua.csv` 补生成后重新生成复盘。\n"
    L = []
    A = L.append
    lv = j.get("levels", {})
    A("\n### 五.3 四维共振评分（政策/资金/筹码/关联方）\n")
    A(f"> 池子 {j.get('pool_size', '—')} 只 | 政策维度={j.get('policy', 0)}({'人工研判' if j.get('policy') == 0 else '已赋值'}) | 判定：≥10★★★ / 7-9★★ / 4-6★ / ≤3无")
    A("")
    A(f"**共振级分布**：★★★必然级 {lv.get('必然级', 0)} | ★★高置信 {lv.get('高置信', 0)} | ★弱共振 {lv.get('弱共振', 0)} | 无共振 {lv.get('无共振', 0)} | 否决 {lv.get('否决', 0)}")
    A("")
    top = [r for r in j.get("stocks", []) if r.get("total", 0) >= 7]
    if not top:
        top = j.get("stocks", [])[:5]
    if top:
        # 2026-12-21 简化：总分≥7 多为同分并列（政策维度恒 0）→ 不列表，只给计数与名单，明细见独立报告
        _names = "、".join(r["name"] for r in top[:6])
        A(f"> 总分≥7 共 {len(top)} 只（{_names}{'…' if len(top) > 6 else ''}）→ 明细表见独立报告《四维共振_%s.md》" % (j.get("date", today)))
        A("")
    veto = [r for r in j.get("stocks", []) if r.get("veto")]
    if veto:
        A(f"**反向否决**：{len(veto)} 只（资金流出+关联方减持）→ " + "、".join(f"{r['name']}({r['code']})" for r in veto))
        A("")
    A("> 四维独立信源同向=证据链闭合（必然级）；政策维度需人工研判（--policy 0-3）。完整清单见独立报告《四维共振_%s.md》" % (j.get("date", today)))
    L.append("")
    return "\n".join(L)


def signal_arbiter_section(today):
    """五.4 六套信号仲裁速览：四维/猛兽/鱼身/双弦/乾坤统一打分排序（signal_arbiter.py 产出）"""
    j = _ri_load((f"outputs/信号仲裁_{today}.json", "outputs/信号仲裁_latest.json",
              "信号仲裁_latest.json", "../outputs/信号仲裁_latest.json"))
    if not j:
        return "\n### 五.4 六套信号仲裁\n\n> ⏳ 当日信号仲裁缺失（signal_arbiter.py 未产出）。可运行 `python3 signal_arbiter.py` 补生成后重新生成复盘。\n"
    L = []
    A = L.append
    src = j.get("sources", {})
    cnt = j.get("counts", {})
    A("\n### 五.4 六套信号仲裁（统一优先级排序）\n")
    A(f"> 信号源：四维{src.get('四维', 0)} / 鱼身{src.get('鱼身', 0)} / 猛兽{src.get('猛兽', 0)} / 双弦{src.get('双弦', 0)} / 乾坤{src.get('乾坤', 0)}")
    A(f"**分级分布**：★★★全信号共振 {cnt.get('★★★', 0)} | ★★多信号 {cnt.get('★★', 0)} | ★双信号 {cnt.get('★', 0)} | 观察 {cnt.get('观察', 0)}")
    A("")
    ranked = j.get("ranked", [])[:3]
    if ranked:
        A("**仲裁 TOP3**（总分=多信号加权，月线BLOCK强制降级；完整见独立报告）：")
        A("| 排名 | 代码 | 总分 | 分级 | 月线 | 信号来源 |")
        A("|:----|:----|:----:|:----|:----:|:----|")
        for i, r in enumerate(ranked, 1):
            A(f"| {i} | {r['code']} | **{r['pts']}** | {r['level']} | {r.get('month', '?')} | {'；'.join(r['src'][:4])}{'…' if len(r['src']) > 4 else ''} |")
        A("")
    A("> 仲裁优先级：四维证据链 > 猛兽强度 > 乾坤/鱼身买点 > 双弦/反转；月线闸门前置过滤。完整清单见独立报告《信号仲裁_%s.md》" % (j.get("date", today)))
    L.append("")
    return "\n".join(L)


def read_ai_chokepoint_watch():
    """读宁静AI卡位观察清单（ai_chokepoint_watch_latest.json），失败返回None"""
    return _ri_load(("ai_chokepoint_watch_latest.json", "outputs/ai_chokepoint_watch_latest.json",
              "../outputs/ai_chokepoint_watch_latest.json",
              "/sandbox/workspace/github_bg/ai_chokepoint_watch_latest.json",
              "/sandbox/workspace/github_bg/outputs/ai_chokepoint_watch_latest.json"))


def read_signal_arbiter_cp():
    """读当日信号仲裁JSON的cp_logs（宁静守护层裁决日志），失败返回[]"""
    _j = _ri_load(("outputs/信号仲裁_latest.json", "信号仲裁_latest.json",
              "../outputs/信号仲裁_latest.json", "/sandbox/workspace/github_bg/信号仲裁_latest.json"))
    return _j.get("cp_logs", []) if _j else []


def ai_chokepoint_section(today):
    """
    五.5 宁静卡位·主线尾声监测（Serenity bearish 4信号数据化判定·多池）
    信号1 relabel完成: 池内120日涨幅≥80%的标的多=主线定价过半
    信号2 卡位分整体走低: 池内平均卡位<65 或 顶部标的卡位被摊薄
    信号3 有信号标的全部中性自决: cp_logs无±1=资金已不在卡位链做多
    输出: 🟢健康 / 🟡警惕 / 🔴尾声 三态
    """
    watch = read_ai_chokepoint_watch()
    cp_logs = read_signal_arbiter_cp()
    L = []
    A = L.append
    if not watch:
        return "\n### 五.5 🔗 宁静AI卡位·主线尾声监测\n\n> ⏳ AI卡位观察清单缺失（盘后流水线未产出）。运行 `python3 ai_chokepoint_guard.py --daily` 补生成。\n"
    rows = watch.get("rows", [])
    date_src = watch.get("date", "?")
    A("\n### 五.5 🔗 宁静卡位·主线尾声监测（bearish信号）")
    A(f"> 数据源：ai_chokepoint_watch_{date_src}（池内{len(rows)}只主板卡位链标的·多池）")
    # 信号1: relabel 完成度
    relabel = []
    for r in rows:
        c = r.get("chg120")
        if isinstance(c, str) and c.startswith("+"):
            try:
                if float(c.rstrip("%").lstrip("+")) >= 80:
                    relabel.append(r)
            except Exception:
                pass
    # 信号2: 平均卡位 + 顶部结构
    scores = [r.get("chokepoint") for r in rows if isinstance(r.get("chokepoint"), int)]
    avg = sum(scores) / len(scores) if scores else 0
    top_cnt = sum(1 for s in scores if s >= 80) if scores else 0
    # 信号3: cp_logs 裁决方向
    plus = sum(1 for l in cp_logs if "+1" in l or "题材确认" in l)
    minus = sum(1 for l in cp_logs if "-1" in l or "题材劣质" in l)
    # 综合判定
    warn = []
    if relabel:
        warn.append(f"relabel过半标的{len(relabel)}只（" + "、".join(r["name"] for r in relabel[:4]) + "…）")
    if avg < 68:
        warn.append(f"池内平均卡位{avg:.0f}偏低")
    if len(cp_logs) > 0 and plus == 0:
        warn.append("当日有信号标的全为中性自决，无题材确认加成")
    if minus > 0:
        warn.append(f"当日{minus}只被题材劣质降权")
    if not warn:
        state = "🟢 主线健康（无bearish信号触发）"
    elif len(warn) >= 2:
        state = "🔴 主线尾声预警（" + "；".join(warn[:3]) + "）"
    else:
        state = "🟡 主线警惕（" + "；".join(warn) + "）"
    A(f"**判定：{state}**")
    A("")
    if cp_logs:
        A("**今日宁静守护裁决**：")
        _order, _agg = [], {}
        for lg in cp_logs[:8]:
            _m = re.search(r"\((\d{6})\)", lg)
            _k = _m.group(1) if _m else lg
            if _k not in _agg:
                _order.append(_k)
                _agg[_k] = lg
            else:
                _agg[_k] += "；" + re.sub(r"^.*?\(\d{6}\)\s*", "", lg)
        _ls = [_agg[_k] for _k in _order]
        if _ls and all("中性" in x for x in _ls):
            A(f"- 在持 {len(_ls)} 只，全部「中性·信号自决」（无 ±1 裁决）→ 略")
        else:
            for _x in _ls:
                A(f"- {_x}")
        A("")
    A("- **解读**：relabel完成=市场已按AI卡位股定价（alpha被吃）；平均卡位走低=上游供给瓶颈叙事弱化；无题材确认=资金未在卡位链做多。三者齐备即 bearish 主线尾声，对应操作=AI链持仓降级、不追高、等待替代设计/扩产扎堆信号确认离场。")
    L.append("")
    return "\n".join(L)



def pool_status_section(today):
    """五.1 股池三阶漏斗状态（2026-12-21 简化：长表 → 一行摘要，明细留股池跟踪报告）"""
    text, stars, passes, src_date = read_pool_status(today)
    if not text:
        return "\n### 五.1 股池三阶漏斗状态（当日）\n\n> ⏳ 当日股池跟踪报告缺失（pool_tracking_report 未产出）。可运行 `pool_tracking_report.py --date {today}` 补生成后重新生成复盘。\n".format(today=today)
    names, seen = [], set()
    for row in (passes or []):
        parts = [x.strip() for x in row.strip("|").split("|")]
        if len(parts) >= 4 and re.match(r"^(sh|sz)\d{6}$", parts[0]) and parts[0] not in seen:
            seen.add(parts[0])
            nm = parts[1]
            if not nm or re.match(r"^\d+\.?\d*\s*亿?$", nm) or len(nm) > 12:
                nm = parts[0]
            names.append(nm)
    tag = ("（当日·沿用%s数据）" % src_date) if (src_date and src_date != today) else "（当日）"
    L = ["\n### 五.1 股池三阶漏斗状态" + tag + "\n"]
    L.append("- ★三阶共振 %d 只 ｜ 一阶通过/信号 %d 只%s → 明细见《股池标的跟踪报告》"
             % (len(stars or []), len(passes or []),
                ("：" + "、".join(names[:6]) + ("…" if len(names) > 6 else "")) if names else ""))
    m_dd = re.search(r"[^\n]*组合回撤[^\n]*", text)
    if m_dd:
        L.append("- **📉 组合回撤（R1）**：%s" % m_dd.group(0).strip())
    L.append("\n> 📌 三阶漏斗=月线反转(趋势)→武威G1(低吸)→v2.1质量否决(支撑≥5%+盈利)\n")
    return "\n".join(L)


OVERSEAS = [("usDJI", "道琼斯", "🇺🇸"), ("usIXIC", "纳斯达克", "🇺🇸"), ("usINX", "标普500", "🇺🇸"),
            ("hkHSI", "恒生指数", "🇭🇰"), ("hkHSCEI", "国企指数", "🇭🇰")]


def render_overseas():
    """隔夜外围涨跌表（2026-12-11 替代 GLM 研判：只报数，不做板块归因）
    美股=最近收盘（隔夜），港股=当日收盘。失败返回空串，报告不受影响。"""
    try:
        import urllib.request as _ur
        q = ",".join(k for k, _, _ in OVERSEAS)
        req = _ur.Request("https://qt.gtimg.cn/q=" + q,
                          headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
        raw = _ur.urlopen(req, timeout=15).read().decode("gbk", "ignore")
        m = {}
        for seg in raw.split(";"):
            if '="' not in seg:
                continue
            code = seg.split("=")[0].strip().split("_")[-1]
            f = seg.split('="')[1].rstrip('"').split("~")
            if len(f) > 32:
                m[code] = (f[3], f[32])
        if not m:
            return ""
        L = ["### 🌍 外盘参考（只报数，不做归因）", "",
             "| 市场 | 最新 | 涨跌% |", "|---|---:|---:|"]
        for k, name, flag in OVERSEAS:
            if k in m:
                price, pct = m[k]
                try:
                    pv = float(pct)
                    mark = "🔴" if pv < 0 else ("🟢" if pv > 0 else "⚪")
                except Exception:
                    mark = ""
                L.append("| %s %s | %s | %s %s%% |" % (flag, name, price, mark, pct))
        L.append("")
        L.append("> 美股为最近收盘（隔夜）、港股为当日收盘")
        L.append("")
        return "\n".join(L)
    except Exception:
        return ""


def gen_report(today_str):
    today = today_str
    yesterday = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    
    lines = []
    lines.append(f"# 📊 复盘报告（{today}）\n")
    try:
        _bj = datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')
    except Exception:
        _bj = datetime.now().strftime('%Y-%m-%d %H:%M')
    lines.append(f"生成时间：{_bj}（北京时间）")
    lines.append("数据源：全盘量化扫描 + 盘前市场报告\n")
    
    # ════════════════════════════════════════
    # 一、大盘全景
    # ════════════════════════════════════════
    _ov = render_overseas()
    if _ov:
        lines.append(_ov)
    lines.append("## 一、大盘全景\n")
    idx_rows = fetch_kline_table(["sh000001", "sz399001", "sz399006", "sh000688"], "day", 3)
    if idx_rows:
        lines.append("| 指数 | 昨收 | 今收 | 涨跌幅 |")
        lines.append("|---|---|---|---|")
        symbols = {"sh000001": "上证指数", "sz399001": "深证成指", "sz399006": "创业板指", "sh000688": "科创50"}
        rendered = 0
        for code, name in symbols.items():
            rows = [r for r in idx_rows if r.get("symbol") == code]
            if len(rows) >= 2:
                r_today, r_yest = rows[-1], rows[-2]
                chg = (float(r_today["last"]) - float(r_yest["last"])) / float(r_yest["last"]) * 100
                emoji = "🟢" if chg > 0 else "🔴" if chg < 0 else "⚪"
                lines.append(f"| {name} | {r_yest['last']} | {r_today['last']} | {emoji} **{chg:+.2f}%** |")
                rendered += 1
        if rendered == 0:
            # batch查询失败，尝试逐只查询
            for code, name in symbols.items():
                one_rows = fetch_kline_table([code], "day", 3)
                if len(one_rows) >= 2:
                    r_today, r_yest = one_rows[-1], one_rows[-2]
                    chg = (float(r_today["last"]) - float(r_yest["last"])) / float(r_yest["last"]) * 100
                    emoji = "🟢" if chg > 0 else "🔴" if chg < 0 else "⚪"
                    lines.append(f"| {name} | {r_yest['last']} | {r_today['last']} | {emoji} **{chg:+.2f}%** |")
                    rendered += 1
        if rendered == 0:
            lines.append("> ⏳ 指数数据暂不可用（收盘后westock更新延迟），以下为盘后量化分析")
    else:
        lines.append("> ⏳ 指数数据暂不可用（收盘后westock更新延迟），以下为盘后量化分析")
    
    # ════════════════════════════════════════
    # 二、盘前预判验证（新增！闭环核心）
    # ════════════════════════════════════════
    lines.append("\n## 二、盘前预判验证\n")
    if load_premarket_judgment(today):
        lines.append(f"> 验证对象：盘前市场报告_{today} 的预判（judgment源：当日JSON） vs 今日实际走势\n")
    else:
        lines.append(f"> ⚠️ 未找到当日盘前判断JSON（premarket_judgment_latest.json 可能过期），预判验证缺失或降级\n")
    
    judgments = estimate_premarket_judgment(idx_rows, today)
    if judgments:
        lines.append("| 验证项 | 盘前判断 | 收盘实际 | 结果 |")
        lines.append("|:----|:---------|:--------|:----:|")
        for j in judgments:
            lines.append(f"| {j['item']} | {j['pre']} | {j['actual']} | {j['result']} |")
    else:
        lines.append("⏳ 盘前报告数据不可用，跳过验证\n")
    
    # 简单统计验证准确率
    correct = sum(1 for j in judgments if "✅" in j['result'])
    total = len(judgments)
    if total > 0:
        lines.append(f"\n**盘前预判准确率：{correct}/{total} ({correct/total*100:.0f}%)**\n")
    
    # ════════════════════════════════════════
    # 三、盘后量化分析
    # ════════════════════════════════════════
    lines.append("\n## 三、盘后量化分析\n")
    lines.append("> 口径分层：**当日**指标（宽度/涨跌家数/涨停）看情绪，**中期**指标（年线广度 / 200日成本线）看趋势位置——两者常相反，不要混读\n")
    dist = read_lianghua_report()
    if dist:
        lines.append("| 信号类型 | 数量 | 含义 |")
        lines.append("|:---------|:----:|:-----|")
        sig_meanings = {
            "主力主导放量🔥(最强)": "主力资金主导放量，买入信号最强",
            "主力偏强放量": "主力资金偏强，可关注",
            "主力控盘": "主力控盘度高，趋势延续概率大",
            "主力惜售": "主力锁仓不卖，筹码集中",
            "游资情绪": "游资主导，波动大快进快出",
            "情绪退潮": "市场情绪降温，需谨慎"
        }
        for sig in ["主力主导放量🔥(最强)", "主力偏强放量", "主力控盘", "主力惜售", "游资情绪", "情绪退潮"]:
            if sig in dist:
                meaning = sig_meanings.get(sig, "")
                lines.append(f"| {sig} | {dist[sig]} | {meaning} |")
        # 资金行为四态（黑石三维启发）
        ph_meanings = {"资金_抢筹": "超大单+放量，加速建仓/拉升（最强）", "资金_吸筹": "机构买+散户卖（Jumbo>0&Small<0）",
                       "资金_进场": "今日净流转正+5D正，温和建仓", "资金_控盘": "缩量高沉淀，筹码锁定", "资金_观望": "无明确资金行为"}
        ph_vals = [f"{dist.get(k, 0)}" for k in ["资金_抢筹", "资金_进场", "资金_控盘", "资金_观望"]]
        if any(v != "0" for v in ph_vals):
            lines.append("")
            lines.append("**资金行为四态**（抢筹/进场/控盘/观望）：")
            for k, desc in ph_meanings.items():
                lines.append(f"- {k.replace('资金_','')}: {dist.get(k, 0)}（{desc}）")
        # 市场宽度指标（黑石marketChangeDist启发：全主板涨跌家数分布）
        mw = read_market_width()
        if mw:
            lines.append("")
            lines.append(f"**市场宽度**（全主板涨跌家数，黑石启发）：上涨{mw.get('up','—')}/{mw.get('valid','—')}只 · 强势≥5% {mw.get('strong','—')} · 涨停{mw.get('limitup','—')} · 弱势≤-5% {mw.get('weak','—')} · 跌停{mw.get('limitdown','—')} · 快照日 {mw.get('bar_date') or mw.get('date','—')}")
            lines.append(f"→ 宽度分 {mw.get('score','—')}/100 = 广度 {mw.get('breadth','—')} + 赚钱效应 {mw.get('bonus','—')} **{mw.get('level','')}**")
            cl = mw.get("cost_line") or {}
            if cl:
                lines.append(f"→ **200日成本线**（猛兽派启发）：现价{cl.get('cur','—')} vs 成本{cl.get('cost200','—')}（{cl.get('ratio','—')}%·斜率{cl.get('slope','—')}）→ {cl.get('zone','')}")
        # 年线广度（V纪元方法论：站上年线个股占比=中期牛熊结构）
        yl = read_yearline_breadth()
        if yl:
            yl_level = yl.get("level", "")
            yl_icon = {"bull": "🟢", "mixed": "🟡", "bear": "🟠", "deep_bear": "🔴"}.get(yl_level, "")
            yl_label = {"bull": "牛市结构", "mixed": "结构分化", "bear": "熊市结构", "deep_bear": "深度熊市"}.get(yl_level, yl_level)
            lines.append("")
            lines.append(f"**年线广度**（V纪元方法论·沪深主板收盘≥MA250）：站上年线 **{yl.get('above','—')}/{yl.get('total','—')}** = {yl.get('ratio_pct','—')}% {yl_icon} {yl_label}")
            stocks = yl.get("above_stocks") or []
            if stocks:
                near = stocks[:3]
                nlist = "、".join(f"{s['name']}({s['code']}+{s['dist_pct']}%)" for s in near)
                lines.append(f"→ 临界站上年线（距年线最近）：{nlist}")
        # 西湖广度温度计（西湖区的孩纸：下雨图 + 大盘量化）
        xb = read_xihu_breadth()
        if xb:
            lines.append("")
            lines.append(f"**西湖广度 · 下雨图**（西湖区的孩纸·大盘量化）：强势股占比 **{xb.get('qsg_pct','—')}%** · 第二阶段占比 **{xb.get('ejd_pct','—')}%** · 创250日新高 **{xb.get('new_high','—')}** 家 / 创新低 **{xb.get('new_low','—')}** 家 → 下雨图净值 **{xb.get('net_high',0):+d}** {xb.get('rain','')}")
            nh = xb.get("new_high_list") or []
            if nh:
                nlist = "、".join(f"{s['name']}({s['code']})" for s in nh[:3])
                lines.append(f"→ ☀️ 创250日新高：{nlist}")
            hist = read_xihu_breadth_history()
            if hist and len(hist) >= 5:
                ks = sorted(hist.keys())[-5:]
                seq = " → ".join(f"{hist[k].get('net_high',0):+d}" for k in ks)
                trend = "抬升" if hist[ks[-1]].get('net_high',0) > hist[ks[-2]].get('net_high',0) else "回落"
                lines.append(f"→ 📈 净值近5日：{seq}（环比**{trend}**）")
            # 2026-12-11：拐点过滤验证（历史回测结论）移至指标存档，报告不再每日重复
            tp = None
            if False and tp and tp.get("variants"):
                v = tp["variants"]
                r, fa = v.get("raw") or {}, v.get("filtA") or {}
                base = tp.get("baseline") or {}
                if r and fa:
                    lines.append(f"→ 🔬 拐点过滤验证（前瞻上证5日）：原始 {r.get('n')}次(均{r.get('avg5')}%/胜{r.get('win5')}%)"
                                 f" → 连续≥{(tp.get('params') or {}).get('run','?')}日 {fa.get('n')}次(均{fa.get('avg5')}%/胜{fa.get('win5')}%)"
                                 f" ｜ 基线 均{base.get('avg5','—')}%/胜{base.get('win5','—')}%")
        # RSV均相对强度（腰缠万贯144日：启动/持有/离场）
        rsv = read_rsv_strength()
        if rsv:
            launch = rsv.get("launch", [])
            hold = rsv.get("hold", [])
            exit_sig = rsv.get("exit", [])
            lines.append("")
            lines.append(f"**RSV相对强度**（腰缠万贯144日·基准深综指）：启动 **{len(launch)}** / 持有 **{len(hold)}** / 离场 **{len(exit_sig)}**")
            if launch:
                lnames = "、".join(f"{r['name'] or r['code']}({r['rsv_week']})" for r in launch[:3])
                lines.append(f"→ 🟢 启动候选（周RSV突破50/日线<20拐头）：{lnames}")
            if exit_sig:
                enames = "、".join(f"{r['name'] or r['code']}({r['rsv_week']})" for r in exit_sig[:3])
                lines.append(f"→ 🔴 离场信号（周RSV破70/日线>80拐头）：{enames}")
            # 量价时空四维检查（2026-08-12落地，源自OPPO笔记）
            try:
                # 2026-12-21 简化：上面已给宽度/成本线/年线，这里只留一行结论
                _lj = render_ljsk().strip().split("\n")
                lines.append(_lj[-1].replace("- ", "").replace("**", "") if _lj else "")
            except Exception as e:
                lines.append(f"- 量价时空：计算失败({e})")
        # 市场风格轴（指数市/均衡/情绪市：机构主导 vs 游资主导）
        ms = read_market_style()
        if ms:
            det = ms.get("size_style", {})
            lu = ms.get("limitup_structure", {})
            vc = ms.get("volume_structure", {})
            sf = ms.get("sector_fund", {})
            mc = ms.get("mode_cross", {})
            lines.append("")
            lines.append(f"**市场风格轴**：{ms.get('icon','')} {ms.get('style','—')}（风格分 {ms.get('score',0):+d}，数据截止 {ms.get('data_date','—')}）")
            lines.append(f"- 大小盘：沪深300 5日 {det.get('hs300_5d','—')}% vs 中证1000 5日 {det.get('zz1000_5d','—')}%（相对 {det.get('rel_5d','—')}%；正=小盘领涨·情绪 / 负=大盘领涨·机构）")
            lines.append(f"- 涨停结构：涨停 {lu.get('limitup','—')} 家 · 中军涨停(沪深300成分) {lu.get('zhongjun_cnt','—')} 家 · 强势 {lu.get('strong','—')} 家")
            lines.append(f"- 成交结构：{vc.get('vol_shift','—')}（中证1000/沪深300成交比 {vc.get('small_big_ratio_now','—')} vs 5日均 {vc.get('small_big_ratio_5d','—')}）")
            if sf.get("sectors"):
                tags = "、".join(f"{s['name']}{s['tag']}" for s in sf["sectors"][:3])
                lines.append(f"- 板块资金：热点板块定性 {tags}")
            if mc:
                lines.append(f"- 猛兽双模式：{mc.get('verdict','—')}（主导 {mc.get('dominant','—')}）")
            lines.append(f"- 操作映射：{ms.get('advice','')}")
    
    # ════════════════════════════════════════
    # 四、💰 主力信号专表
    # ════════════════════════════════════════
    lines.append("\n## 四、💰 主力信号专表（乾坤A级金股）\n")
    # 2026-12-21 简化：主力信号分布与「三、盘后量化分析」重复（两处口径数字还不一致）→ 删掉本节分布表，只留乾坤A级
    stocks = read_lianghua_csv()
    lines.append("> 全量 %d 只主力信号的分布见「三、盘后量化分析」信号表；明细见《全量量化报告》\n" % (len(stocks) if stocks else 0))
    ALL_STOCKS = []
    cheap = []
    if False and ALL_STOCKS:
        lines.append("\n### 全部信号 TOP30\n")
        lines.append("| # | 代码 | 名称 | 价格 | 信号 | 沉淀率 | 5D主力(亿) |")
        lines.append("|---|------|------|:---:|:-----|:----:|:---------:|")
        sig_emoji = {
            "主力主导放量🔥(最强)": "🔥",
            "主力偏强放量": "🟢",
            "主力控盘": "🔵",
            "主力惜售": "⚪",
            "游资情绪": "🎯",
            "情绪退潮": "🔻"
        }
        for i, s in enumerate(ALL_STOCKS, 1):
            emoji = sig_emoji.get(s["sig"], " ")
            sig_short = s["sig"][:15] + ".." if len(s["sig"]) > 15 else s["sig"]
            lines.append(f"| {i} | {s['code']} | {s['name']} | {hl_price(s['price'])} | {emoji} {sig_short} | {s['precip']}% | {s['m5']:.2f} |")
    
    if cheap:
        lines.append("\n### 💰 低价精选（≤10元）\n")
        lines.append("| # | 代码 | 名称 | 价格 | 信号 | 沉淀率 | 5D主力(亿) | 关注 |")
        lines.append("|---|------|------|:---:|:-----|:----:|:---------:|:----:|")
        for i, s in enumerate(cheap[:15], 1):
            emoji = sig_emoji.get(s["sig"], " ")
            focus = "⭐" if s["price"] < 5 else "👀"
            lines.append(f"| {i} | {s['code']} | {s['name']} | {hl_price(s['price'])} | {emoji} {s['sig'][:12]} | {s['precip']}% | {s['m5']:.2f} | {focus} |")
    
    # ════════════════════════════════════════
    # ── 乾坤A级金股（第四信号源：资金强攻+业绩共振，full_market_dualdim黑石启发）──
    qa = read_qiankun_a()
    if qa and qa.get("stocks"):
        lines.append("\n### 👑 乾坤A级金股（资金强攻+业绩共振）\n")
        lines.append(f"> 来源：乾坤分级矩阵 A级（{qa.get('count', 0)} 只，按综合评分排序）· 指数市环境下权重提升\n")
        lines.append("| # | 代码 | 名称 | 价格 | 资金阶段 | 资金模式 | 沉淀率 | 评分 | 理由 |")
        lines.append("|---|------|------|:---:|:-----|:-----|:----:|:----:|:-----|")
        for i, s in enumerate(qa.get("stocks", [])[:15], 1):
            lines.append(f"| {i} | {s.get('code','')} | {s.get('name','')} | {hl_price(s.get('price',0))} | {s.get('phase','')} | {s.get('mode','')} | {s.get('precip','')}% | {s.get('score',0)} | {s.get('greason','')} |")
        lines.append("")

    # 五、尾盘异动扫描（新增！）
    # ════════════════════════════════════════
    lines.append("\n## 五、尾盘异动\n")
    # 获取今日板块排行（hot board 输出首列为数字index，用 parse_board_table）
    try:
        hot = _hot_board_text(8)
        hot_rows = parse_board_table(hot) if hot else []
        if hot_rows:
            lines.append("今日热门板块排行：\n")
            lines.append("| 排名 | 板块 | 涨跌幅 |")
            lines.append("|:---:|:----|:----:|")
            for i, r in enumerate(hot_rows[:8]):
                name = r.get("name", "")
                zdf = r.get("zdf", "")
                try:
                    zf = float(zdf)
                    emoji = "🟢" if zf > 0 else "🔴" if zf < 0 else "⚪"
                except:
                    emoji = ""
                lines.append(f"| {i+1} | {name} | {emoji} {zdf}% |")
        else:
            lines.append("⏳ 板块排行数据暂不可用\n")
    except:
        lines.append("⏳ 板块排行数据暂不可用\n")
    
    # 三系统盘后信号（优先 quant_results_{today}.json 盘后实际运行，fallback 盘前JSON快照）
    sys3 = read_quant_results(today)
    if sys3:
        lines.append("\n### 三系统盘后信号\n")
        lines.append("| 系统 | 信号 |")
        lines.append("|:----|:----|")
        for k, v in sys3.items():
            lines.append(f"| {k} | {v} |")
    else:
        pm3 = load_premarket_judgment(today)
        if pm3 and (pm3.get("fish_temp") or pm3.get("beast_score") or pm3.get("shuangxian")):
            lines.append("\n### 三系统信号快照（盘前）\n")
            lines.append("| 系统 | 信号 |")
            lines.append("|:----|:----|")
            lines.append(f"| 🌡️ 鱼身温度 | {pm3.get('fish_temp') or '—'} |")
            lines.append(f"| 🛡️ 猛兽安全评分 | {pm3.get('beast_score') or '—'} |")
            lines.append(f"| 🧭 双弦 | {pm3.get('shuangxian') or '—'} |")
            lines.append("")
            lines.append("> 温度刻度统一为 env_engine（第 1 层唯一环境）；双弦/鱼身脚本已改为读 env 输出，"
                         "不再是三套独立温度。")
    
    # 五.3a 环境矩阵（月/周/日 × 仓位）
    try:
        _em = env_matrix_section(today)
        if _em:
            lines.append(_em)
    except Exception as e:
        lines.append(f"\n### 🧭 环境矩阵\n\n> 生成失败({e})\n")

    # 五.3b 中期信号（周线级，陶博士中期指数信号）
    try:
        _ms = mid_signal_section(today)
        if _ms:
            lines.append(_ms)
    except Exception as e:
        lines.append(f"\n### 🌡️ 中期信号\n\n> 生成失败({e})\n")

    # 五.4 消息面 · 板块 · 个股（三级下钻：三个来源合成一节，报告不再并列三章）
    try:
        _dd = drilldown_section(today)
        if _dd:
            lines.append(_dd)
    except Exception as e:
        lines.append(f"\n### 🧭 消息面 · 板块 · 个股\n\n> 生成失败({e})\n")

    # 五.5 股池三阶漏斗状态（当日，pool_tracking_report.py 产出）
    lines.append(pool_status_section(today))
    # 五.5b 各体系股池速览（双弦/猛兽/鱼身/乾坤/武威）
    lines.append(pool_overview_section(today))
    # 五.5c 四维共振评分速览（quad_resonance.py 产出）
    lines.append(quad_resonance_section(today))
    # 五.5d 六套信号仲裁速览（signal_arbiter.py 产出，B1）
    lines.append(signal_arbiter_section(today))
    # 五.5e 宁静AI卡位·主线尾声监测（五.5，Serenity bearish信号；依赖watch+cp_logs，缺数据自降级为提示行）
    try:
        lines.append(ai_chokepoint_section(today))
    except Exception as e:
        lines.append(f"\n### 五.5 🔗 宁静AI卡位\n\n> 监测生成失败({e})\n")

    # 五.5f 热板作战面板（五.6 板块分级·龙头·中军，limitup_concept_rank.py 产出）
    try:
        lines.append(limitup_panel_section(today))
    except Exception as e:
        lines.append(f"\n### 五.6 🔥 热板作战面板\n\n> 生成失败({e})\n")

    # ════════════════════════════════════════
    # 六、明日展望（新增！闭环收口）
    # ════════════════════════════════════════
    lines.append("\n## 六、明日展望\n")
    
    # 基于今日走势给出明日预判
    if idx_rows:
        sh_rows = [r for r in idx_rows if r.get("symbol") == "sh000001"]
        if len(sh_rows) >= 2:
            chg = (float(sh_rows[-1]["last"]) - float(sh_rows[-2]["last"])) / float(sh_rows[-2]["last"]) * 100
            close = float(sh_rows[-1]["last"])
            
            # ⭐2026-10-23：改用「上证/深成/创业板综合涨跌」判明日基调。
            #   原来只看上证 —— 10-23 上证 +0.89% 得出"反弹力度不足+防守"，
            #   而深成 +2.79%、创业板 +4.16% 实际是成长股强势反弹，基调明显偏保守。
            _mp = []
            for _sym in ("sh000001", "sz399001", "sz399006"):
                _rr = [r for r in idx_rows if r.get("symbol") == _sym]
                if len(_rr) >= 2:
                    _mp.append((float(_rr[-1]["last"]) - float(_rr[-2]["last"])) / float(_rr[-2]["last"]) * 100)
            _mkt_chg = sum(_mp) / len(_mp) if _mp else chg
            _lvl = int(close // 50 * 50) if close else 0   # 支撑位改为动态整数关口（原来硬编码 3800）
            if _mkt_chg < -2:
                outlook = "大跌后次日有技术性反弹需求，但在系统性风险未解除前不宜抄底"
                tone = "⚪ 谨慎观望"
            elif _mkt_chg < -1:
                outlook = (f"连续下跌但跌幅收窄，关注{_lvl}点支撑是否有效" if _lvl
                           else "连续下跌但跌幅收窄，关注前低支撑是否有效")
                tone = "⚪ 谨慎观望"
            elif _mkt_chg < 0:
                outlook = "弱势震荡格局延续，量能萎缩说明抛压减轻但买盘不足"
                tone = "🟡 防守"
            elif _mkt_chg < 1:
                outlook = "小幅企稳但反弹力度不足，需要放量确认"
                tone = "🟡 防守"
            elif _mkt_chg < 2:
                outlook = "反弹良好，关注次日能否放量延续"
                tone = "🟢 偏乐观"
            else:
                outlook = "强势反弹，注意短期获利盘回吐压力"
                tone = "🟢 乐观"
        else:
            outlook = "数据不足，基于现有盘后量化信号给出建议"
            tone = "⚪ 中性"
    else:
        outlook = "数据不足，建议明日参考盘前报告判断"
        tone = "⚪ 中性"
    
    lines.append(f"| 维度 | 判断 |")
    lines.append(f"|:----|:----|")
    lines.append(f"| 操作基调 | {tone} |")
    lines.append(f"| 明日预判 | {outlook} |")
    lines.append(f"| 关注信号 | 鱼身温度、猛兽安全评分、双弦定性 |")

    # 反转数值周线信号池联动（F/D层，≤10元）
    fx_lines = []
    fx_fp = os.path.join("outputs", f"反转数值周线信号_{today_str}.md")
    if os.path.exists(fx_fp):
        try:
            content = open(fx_fp, encoding="utf-8").read()
            # 解析F层/D层表格行: | code | name | date | price | fz | depth | green | div |
            f_sigs, d_sigs = [], []
            cur_level = None
            for ln in content.splitlines():
                if "F层精选" in ln:
                    cur_level = "F"
                elif "D层标准" in ln:
                    cur_level = "D"
                elif cur_level and ln.startswith("| ") and "|:--" not in ln and ln.count("|") >= 7:
                    parts = [p.strip() for p in ln.split("|")[1:-1]]
                    if len(parts) >= 4 and parts[0].startswith(("sh", "sz")):
                        sig_str = f"{parts[1]}({parts[0]})"
                        if cur_level == "F":
                            f_sigs.append(sig_str)
                        elif cur_level == "D":
                            d_sigs.append(sig_str)
            if f_sigs or d_sigs:
                fx_lines.append("| 反转数值周线信号 | "
                                + ("🔴F: " + "、".join(f_sigs[:6]) if f_sigs else "🔴F: 无")
                                + ("；🟡D: " + "、".join(d_sigs[:6]) if d_sigs else "；🟡D: 无") + " |")
                fx_lines.append("| 信号说明 | 周线翻红+回调+超跌+底背离（F重仓/ D标准），持有4周，止损=信号周低点 |")
        except Exception as e:
            print(f"[warn] 反转数值信号解析失败: {e}")
    if fx_lines:
        lines.extend(fx_lines)
    
    lines.append("\n---\n")
    lines.append("⚠️ 本报告基于公开市场数据整理，不构成投资建议。\n")
    
    # 结论前置（2026-12-14 精简）：操作基调 / 明日预判 / 三系统 提到标题下
    try:
        _txt = "\n".join(lines)
        _kv = re.search(r"^\|\s*操作基调\s*\|\s*(.+?)\s*\|\s*$", _txt, re.M)
        _np = re.search(r"^\|\s*明日预判\s*\|\s*(.+?)\s*\|\s*$", _txt, re.M)
        _y1 = re.search(r"^\|\s*🌡️ 鱼身温度\s*\|\s*(.+?)\s*\|\s*$", _txt, re.M)
        _y2 = re.search(r"^\|\s*🛡️ 猛兽安全评分\s*\|\s*(.+?)\s*\|\s*$", _txt, re.M)
        _y3 = re.search(r"^\|\s*🧭 双弦\s*\|\s*(.+?)\s*\|\s*$", _txt, re.M)
        _parts = []
        if _kv:
            _parts.append("**操作基调**：" + _kv.group(1).strip())
        if _np:
            _parts.append("**明日预判**：" + _np.group(1).strip())
        if _parts:
            _blk = "\n> **⚡ 结论速览**　" + " ｜ ".join(_parts)
            _sys = " · ".join(x for x in [
                ("鱼身 " + _y1.group(1).strip()) if _y1 else "",
                ("猛兽 " + _y2.group(1).strip()) if _y2 else "",
                ("双弦 " + _y3.group(1).strip()) if _y3 else ""] if x)
            if _sys:
                _blk += "\n> **三系统**　" + _sys
            lines.insert(3, _blk + "\n")
    except Exception:
        pass

    return "\n".join(lines)

def read_limitup_panel():
    """读热板作战面板（涨停概念排行_latest.json），失败返回None"""
    return _ri_load(("涨停概念排行_latest.json", "outputs/涨停概念排行_latest.json",
              "../outputs/涨停概念排行_latest.json",
              "/sandbox/workspace/bg/outputs/涨停概念排行_latest.json",
              "/sandbox/workspace/github_bg/outputs/涨停概念排行_latest.json"))


def limitup_panel_section(today=""):
    """五.6 热板作战面板：板块分级 + 龙头榜 + 中军榜（limitup_concept_rank.py 产出）"""
    d = read_limitup_panel()
    if not d or not d.get("concept_rank"):
        return ("\n### 五.6 🔥 热板作战面板\n\n> ⏳ 当日热板面板缺失（limitup_concept_rank.py 未产出）。"
                "可运行 `python3 quant_scripts/limitup_concept_rank.py` 补生成。\n")
    mkt = d.get("market") or {}
    cr = d.get("concept_rank") or []
    lead = {x.get("concept"): x for x in (d.get("leaders") or [])}
    zj = {}
    for x in (d.get("zhongjun") or []):
        zj.setdefault(x.get("concept"), x)
    fj = mkt.get("first_jinji_rate")
    L = ["\n### 五.6 🔥 热板作战面板（板块分级 · 龙头 · 中军）", ""]
    head = f"- 情绪刻度：首板晋级率 {fj}%（{mkt.get('mood', '—')}）" if fj is not None else "- 情绪刻度：—"
    L.append(head + f" · 涨停{d.get('limitup_total', '—')} · 连板{d.get('lianban_total', '—')}")
    # 2026-12-21 简化：只留主线（无主线时退到支线前 4）
    rows = [c for c in cr if c.get("grade") == "主线"][:4] or [c for c in cr if c.get("grade") == "支线"][:4] or cr[:4]
    if rows:
        icon = {"主线": "🔴", "支线": "🟡", "一日游": "⚪"}
        L += ["", "| 级别 | 板块 | 涨停 | 晋级率 | 龙头(分) | 中军 |", "|---|---|---|---|---|---|"]
        for c in rows:
            jj = c.get("jinji_rate")
            jjs = f"{jj:.0f}%" if isinstance(jj, (int, float)) else "—"
            l = lead.get(c.get("concept"))
            ls = f"{l['leader']}({l['score']})" if l else "—"
            z = zj.get(c.get("concept"))
            L.append(f"| {icon.get(c.get('grade'), '')}{c.get('grade')} | {c.get('concept')} | "
                     f"{c.get('n')} | {jjs} | {ls} | {z['name'] if z else '—'} |")
    L.append(f"\n> 数据 {d.get('date', '?')}｜概念口径（一票可属多概念，家数会放大）；龙头=五步法打分；中军以成交额近似市值")
    return "\n".join(L)


def news_section(today=""):
    """📰 消息面 → 题材映射（news_board.py 产出；md 优先，其次 json）"""
    if not today:
        today = datetime.now().strftime("%Y-%m-%d")
    for fp in (f"outputs/消息面_{today}.md", f"消息面_{today}.md"):
        if os.path.exists(fp):
            try:
                t = open(fp, encoding="utf-8").read().strip()
                if t:
                    return "\n" + t + "\n"
            except Exception:
                pass
    fp = "outputs/消息面_latest.json"
    if not os.path.exists(fp):
        return ""
    try:
        d = json.load(open(fp, encoding="utf-8"))
    except Exception:
        return ""
    if (d.get("date") or "")[:10] != today:
        return ""
    L = [f"\n### 📰 消息面 → 题材映射（{today}）", ""]
    L.append(f"> 来源 {'/'.join(d.get('sources') or [])}｜当日快讯 {d.get('n_news', 0)} 条，筛选 {d.get('n_selected', 0)} 条")
    L += ["", "| 优先级 | 时段 | 消息 | 题材标签 | 盘面验证 |", "|:---:|:---:|:---|:---|:---|"]
    for it in (d.get("items") or []):
        v = it.get("verify") or {}
        vtxt = f"{v.get('level', '')} {v.get('concept', '')}({v.get('zt', 0)}家)" if v.get("concept") else v.get("level", "—")
        txt = (it.get("text") or "").replace("|", "／")
        txt = txt[:70] + "…" if len(txt) > 70 else txt
        L.append(f"| {it.get('score', 0)} | {it.get('phase', '')} | {txt} | {'、'.join(it.get('concepts') or [])[:24]} | {vtxt} |")
    L.append("")
    L.append("> ⚠️ 公开快讯重建，非「复盘盒子」App 原文；排序为自有重要度，非其火苗标。")
    return "\n".join(L) + "\n"


def plate_section(today=""):
    """📊 板块三口径并列（plate_matrix.py 产出：财联社涨幅 × 开盘啦强度 × 本体系涨停）"""
    if not today:
        today = datetime.now().strftime("%Y-%m-%d")
    _cands = [f"outputs/板块四口径_{today}.md", f"板块四口径_{today}.md",
              f"outputs/板块三口径_{today}.md", f"板块三口径_{today}.md"]
    for fp in _cands:
        if os.path.exists(fp):
            try:
                t = open(fp, encoding="utf-8").read().strip()
                if t:
                    return "\n" + t.replace("# 板块四口径并列", "### 📊 板块四口径并列", 1).replace("# 板块三口径并列", "### 📊 板块三口径并列", 1) + "\n"
            except Exception:
                pass
    return ""


def detail_section(today=""):
    """🎯 涨停个股层（limitup_detail.py 产出：封板时间/连板/主题/涨停原因）"""
    if not today:
        today = datetime.now().strftime("%Y-%m-%d")
    for fp in (f"outputs/涨停明细_{today}.md", f"涨停明细_{today}.md"):
        if os.path.exists(fp):
            try:
                t = open(fp, encoding="utf-8").read().strip()
                if t:
                    return "\n" + t.replace("# 🎯 涨停个股层", "### 🎯 涨停个股层", 1) + "\n"
            except Exception:
                pass
    return ""


def _md_demote(md):
    """子报告自带的 ## / ### 标题一律降级为 ##### / ######（2026-12-21：避免与全文「一、二、三、四」撞号）"""
    out = []
    for l in md.split("\n"):
        if l.startswith("### "):
            out.append("###### " + l[4:])
        elif l.startswith("## "):
            out.append("##### " + l[3:])
        else:
            out.append(l)
    return "\n".join(out)


def _md_drop_empty_cols(md):
    """表格里「整列都是 —」的列删掉（2026-12-21 简化：② 板块四口径的「财联社涨幅%」整天为 —）"""
    lines = md.split("\n")
    out, i = [], 0
    while i < len(lines):
        l = lines[i]
        if (l.strip().startswith("|") and i + 1 < len(lines)
                and re.match(r"^\s*\|[\s:\-|]+\|\s*$", lines[i + 1])):
            j = i + 2
            while j < len(lines) and lines[j].strip().startswith("|"):
                j += 1
            head = [c.strip() for c in l.strip().strip("|").split("|")]
            rows = [[c.strip() for c in x.strip().strip("|").split("|")] for x in lines[i + 2:j]]
            keep = []
            for k in range(len(head)):
                col = [r[k] if k < len(r) else "" for r in rows]
                if col and all(c in ("—", "-", "", "— ") for c in col):
                    continue
                keep.append(k)
            if rows and len(keep) < len(head):
                out.append("| " + " | ".join(head[k] for k in keep) + " |")
                out.append("|" + "|".join(["---"] * len(keep)) + "|")
                for r in rows:
                    out.append("| " + " | ".join((r[k] if k < len(r) else "") for k in keep) + " |")
                i = j
                continue
        out.append(l)
        i += 1
    return "\n".join(out)


def _md_filter_news(md):
    """① 消息面：只保留「有题材标签或有盘面验证」的行，其余计数一行（2026-12-21 简化：12 条里 9 条是 ○ + — + —）"""
    out, drop = [], 0
    for l in md.split("\n"):
        s0 = l.strip()
        if (s0.startswith("|") and s0.count("|") >= 5
                and not re.match(r"^\|[\s:\-|]+\|$", s0) and "优先级" not in s0):
            cells = [c.strip() for c in s0.strip("|").split("|")]
            if len(cells) >= 5 and cells[-2] in ("—", "", "-") and cells[-1] in ("—", "", "-"):
                drop += 1
                continue
        out.append(l)
    if drop:
        out.append("")
        out.append("> 其余 %d 条快讯无题材标签 / 盘面验证，从略（原文见 outputs/消息面_*.md）" % drop)
    return "\n".join(out)


def _md_slim_detail(md):
    """③ 涨停个股层：删「主题标签聚合」节（与 ② 主题桶重复）+ 子报告自带的 ## 一、… 标题降级为 #####"""
    lines, out, skip = md.split("\n"), [], False
    for l in lines:
        if skip:
            if l.startswith("## "):
                skip = False
            else:
                continue
        if l.startswith("## ") and "主题标签聚合" in l:
            skip = True
            continue
        out.append(l)
    return "\n".join(out)


def _md_trim_tgb(md, topn=5):
    """② 里的「题材淘金 热度榜 Top12」→ TopN（与 ② 板块四口径表重复，只留前 5 行）"""
    out, in_tgb, k = [], False, 0
    for l in md.split("\n"):
        if l.startswith("#") and "题材淘金" in l:
            in_tgb = True
            out.append(l.replace("Top12", "Top%d" % topn))
            continue
        if in_tgb and l.startswith("#"):
            in_tgb = False
        if in_tgb and l.strip().startswith("|"):
            cells = [c.strip() for c in l.strip().strip("|").split("|")]
            if cells and cells[0].isdigit():
                k += 1
                if k > topn:
                    continue
        out.append(l)
    return "\n".join(out)


def drilldown_section(today=""):
    """🧭 消息面 · 板块 · 个股 三级下钻（合成一节，避免报告出现三个并列长章节）
    2026-12-21 简化：① 消息面只留有题材/盘面验证的行；② 删「全空列」+ 题材淘金 Top12→Top5；
                  ③ 删「主题标签聚合」+ 子报告 H2 降级为 #####（修掉全文两套「一、二、三、四」）"""
    L = ["\n### 🧭 消息面 · 板块 · 个股（三级下钻）\n"]
    for _fn, _idx in ((news_section, "①"), (plate_section, "②"), (detail_section, "③")):
        try:
            t = (_fn(today) or "").strip()
        except Exception:
            t = ""
        if not t:
            continue
        try:
            if _idx == "①":
                t = _md_filter_news(t)
            elif _idx == "②":
                t = _md_trim_tgb(_md_drop_empty_cols(t))
            elif _idx == "③":
                t = _md_slim_detail(t)
            t = _md_demote(t)
        except Exception:
            pass
        ls = t.split("\n")
        head = ls[0].lstrip("# ").strip()
        body = "\n".join(ls[1:]).strip("\n")
        L.append(f"#### {_idx} {head}\n{body}\n")
    return "" if len(L) == 1 else "\n".join(L)


def env_matrix_section(today=""):
    """🧭 环境矩阵（月 / 周 / 日 × 仓位）——三层周期同框，替代原来分散在三处的口径。
    2026-12-12 新增：env_engine 完成「唯一环境」后，把月线(入牛)、周线(中期信号)、
    日线(市场状态)与 env 的仓位上限并列，避免各报告各说一套。
    """
    def _ld(names):
        for p in names:
            try:
                if os.path.exists(p):
                    return json.load(open(p, encoding="utf-8"))
            except Exception:
                continue
        return None

    env = _ld(["outputs/env_latest.json", "env_latest.json"])
    reg = _ld(["outputs/market_regime_latest.json", "market_regime_latest.json"])
    inb = _ld(["outputs/入牛时点_latest.json", "入牛时点_latest.json"])
    mid = _ld(["outputs/中期信号_latest.json", "中期信号_latest.json"])
    if not any([env, reg, inb, mid]):
        return ""

    L = ["\n### 🧭 环境矩阵（月 / 周 / 日 × 仓位）\n"]
    L.append("| 层级 | 系统 | 状态 | 对仓位的含义 |")
    L.append("|:---|:---|:---|:---|")

    # 月线：入牛时点（5 根月线全向上）
    if inb:
        bp = inb.get("breadth_pct")
        lv = str(inb.get("breadth_level") or "")
        sec = inb.get("sectors_bull_l1") or []
        L.append(f"| 月线 | 入牛时点（月线5力） | {lv} {bp}%｜行业 {inb.get('sectors_bull_l1_n', 0)}/32"
                 f"｜个股 {inb.get('stocks_bull_n', 0)}/{inb.get('stocks_total', 0)} | "
                 f"{'牛市结构，可做趋势' if bp and bp >= 20 else '非牛结构，只做低吸/信号内'} |")

    # 周线：中期信号
    if mid:
        j = mid.get("judge") or {}
        cap = {"开": "不压", "接近": "≤50%", "关": "≤30%", "转弱": "≤30%"}.get(j.get("state"), "—")
        L.append(f"| 周线 | 中期信号（陶博士） | {j.get('icon', '')}{j.get('state', '—')}"
                 f"｜四周新高 {j.get('new4_n')}/{j.get('n')}｜10周线 {j.get('above10_n')}/{j.get('n')}"
                 f"｜日线EMA20 {j.get('red_n', '—')}/{j.get('n')} | 仓位上限 {cap} |")

    # 日线：市场状态
    if reg:
        w = reg.get("width") or {}
        a250 = w.get("above250")
        L.append(f"| 日线 | 市场状态（三级别力量） | {reg.get('verdict', '—')}"
                 f"｜综合 {reg.get('score', '—')}｜站上年线 "
                 f"{(round(a250 * 100, 1) if isinstance(a250, (int, float)) else '—')}% | "
                 f"{'破年线，轻仓' if isinstance(a250, (int, float)) and a250 < 0.3 else '年线上方，正常'} |")

    # 综合：env 仓位总闸
    if env and env.get("temp") is not None:
        cut = ""
        m = env.get("mid_signal") or {}
        if env.get("mid_cut"):
            cut = f"（周线{m.get('state', '')}砍 {env.get('mid_cut')}pp）"
        L.append(f"| 综合 | env 环境温度 | {env.get('temp')} · {env.get('level', '')} | "
                 f"**仓位上限 {env.get('position_cap')}%**{cut} |")
    elif env is None:
        L.append("| 综合 | env 环境温度 | ⏳ 未产出 | 按各系统默认仓位 |")

    L.append("")
    # 一句话结论
    states = []
    if inb:
        states.append("月🟢" if (inb.get("breadth_pct") or 0) < 12 else ("月🟠" if (inb.get("breadth_pct") or 0) < 20 else "月🔴"))
    if mid:
        states.append("周" + str((mid.get("judge") or {}).get("icon", "")))
    if reg:
        _v = reg.get("verdict") or ""
        states.append("日" + ("🐻" if "熊" in _v else ("🐂" if "牛" in _v else "↔️")))
    concl = " / ".join(states)
    if env and env.get("position_cap") is not None:
        concl += f" → 仓位上限 {env.get('position_cap')}%"
    L.append(f"> 三层同框：{concl}。三层均不在多头时只做纪律性低吸，不追突破。")
    L.append("")
    return "\n".join(L)


def mid_signal_section(today=""):
    """🌡️ 中期信号（周线级，mid_signal.py 产出）"""
    fp = "outputs/中期信号_latest.json"
    if not os.path.exists(fp):
        return ""
    try:
        d = json.load(open(fp, encoding="utf-8"))
    except Exception:
        return ""
    if today and (d.get("date") or "")[:10] != today:
        return ""
    j = d.get("judge") or {}
    rows = d.get("indexes") or []
    core = [r for r in rows if r.get("name") in ("上证指数", "深证成指", "创业板指")]
    L = ["\n### 🌡️ 中期信号（日线快层 + 周线慢层）\n"]
    line = (f"- **{j.get('icon', '')} {j.get('state', '')}**｜周线四周新高 {j.get('new4_n')}/{j.get('n')}"
            f"（阈值 {j.get('thr', '-')}）｜站上10周线 {j.get('above10_n')}/{j.get('n')}")
    if j.get("red_n") is not None:
        line += f"｜日线站上EMA20 {j.get('red_n')}/{j.get('n')}"
    line += f"｜周线四周新低 {j.get('newlow_n', 0)}/{j.get('n')}｜背离 {j.get('div_n', 0)} 个"
    line += ("｜主流热点 " + ("✅" if j.get("hot_ok") else "❌")
             + f"({j.get('hot_n', 0)} 个共振主题)")
    if core:
        line += "｜" + "、".join(f"{r['name']} 距10周线 {r.get('gap10'):+.2f}%" for r in core)
    L.append(line)
    if j.get("hot_names"):
        L.append("- 共振主题：" + "、".join(j.get("hot_names")[:6]))
    _cap = {"开": "不压", "接近": "≤50%", "关": "≤30%", "转弱": "≤30%"}.get(j.get("state"), "—")
    L.append(f"- 判定：三重确认（周线双条件≥半数 + 日线红数≥半数 + 有主流热点）才是「开」；"
             f"当前为仓位上限第二道上限 {_cap}，不选股")
    L.append(f"- 周线口径（截至 {d.get('week', '?')}）\n")
    return "\n".join(L)


def main():
    today = datetime.now().strftime("%Y-%m-%d")
    if "--date" in sys.argv:
        today = sys.argv[sys.argv.index("--date") + 1]
    md = gen_report(today)
    # 🤖 GLM 复盘研判（若 outputs/glm_brief_review_{today}.md 存在则插入开头）
    try:
        _gf = f"outputs/glm_brief_review_{today}.md"
        if os.path.exists(_gf):
            _g = open(_gf, encoding="utf-8").read().strip()
            if "## 一、大盘全景" in md and "GLM" not in md[:600]:
                # 2026-12-11 起停用：GLM 段主体错配/自我矛盾，噪音大于信息
                # md = md.replace("## 一、大盘全景", _g + "\n\n## 一、大盘全景", 1)
                print("[SKIP] GLM 复盘研判已停用（2026-12-11）")
    except Exception as _e:
        print("[WARN] GLM 插入失败:", _e)
    fname = f"复盘报告_{today}.md"
    os.makedirs("outputs", exist_ok=True)
    with open(f"outputs/{fname}", "w", encoding="utf-8") as f:
        f.write(_hlmd(md))
    print(f"[OK] {fname} generated")
    
    # 上传（IMA失效兜底：显式告警 + git落盘仓库，防报告丢失）
    upload_ok = False
    for i in 1, 2, 3:
        r = subprocess.run(
            ["python3", "upload_ima.py", "--file", f"outputs/{fname}", "--name", fname],
            capture_output=True, text=True, timeout=60
        )
        if r.returncode == 0:
            print("[OK] uploaded to IMA")
            print(r.stdout[-300:] if r.stdout else "")
            upload_ok = True
            break
        print(f"attempt {i} failed: rc={r.returncode}")
        if r.stdout:
            print("stdout:", r.stdout[-300:])
        if r.stderr:
            print("stderr:", r.stderr[-300:])
        time.sleep(10)
    if not upload_ok:
        # IMA失效/网络问题：显式标红（不再静默success）+ git落盘仓库兜底
        print("::error::复盘报告上传IMA失败（凭证失效或网络），已尝试git落盘兜底，凭证恢复后需补传知识库")
        try:
            subprocess.run(["git", "add", f"outputs/{fname}"], capture_output=True, timeout=30)
            subprocess.run(["git", "commit", "-m", f"chore: 复盘报告落盘兜底 {fname} (IMA上传失败)"],
                           capture_output=True, timeout=30)
            subprocess.run(["git", "pull", "--rebase", "origin", "main"],
                           capture_output=True, timeout=60)
            p = subprocess.run(["git", "push", "origin", "main"], capture_output=True, text=True, timeout=90)
            if p.returncode == 0:
                print(f"[OK] 报告已git落盘仓库: outputs/{fname}（IMA凭证恢复后可补传知识库）")
            else:
                print(f"[WARN] git push失败(可能是并发提交): {p.stderr[-200:]}")
        except Exception as e:
            print(f"[WARN] git落盘兜底失败: {e}")
    
    # 输出推送摘要
    print(f"\n=== PUSH SUMMARY ===")
    summary_lines = [l for l in md.split('\n') if l.startswith('|')][:15]
    for l in summary_lines:
        print(l)

if __name__ == "__main__":
    main()
