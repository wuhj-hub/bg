#!/usr/bin/env python3
"""
gen_premarket_report.py —— 盘前市场报告生成器
由 GitHub Actions 在交易日 08:00 自动触发

依赖：westock-data-skillhub (npx), upload_ima.py
输出：盘前市场报告_YYYY-MM-DD.md → 上传至盘前报告文件夹
"""

import subprocess, json, time, os, sys, re, urllib.request
from datetime import datetime, timedelta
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
TIMEOUT = 60

try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:  # 独立运行时降级（不影响报告）
    def _hlmd(s, *a, **k):
        return s


def run(args, timeout=TIMEOUT):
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
    except Exception as e:
        return f"ERR:{e}"

def run_curl(url):
    try:
        r = subprocess.run(["curl", "-s", url], capture_output=True, text=True, timeout=20)
        return r.stdout
    except:
        return ""

def load_quant_latest():
    """读取昨日盘后量化汇总（三系统信号），返回dict或None（多副本按日期取最新）"""
    return _ri_load(("quant_results_latest.json", "outputs/quant_results_latest.json"))


def check_quant_fresh(quant, yesterday):
    """检查盘后量化数据就绪度：date==昨日→ok；quant缺失→missing；date不符→stale；无date→unknown"""
    if quant is None:
        return "missing"
    data_date = str(quant.get("date", "") or "").strip()
    if not data_date:
        return "unknown"
    if data_date == yesterday:
        return "ok"
    return "stale"


def parse_quant_temps(quant):
    """从 quant_results 解析三系统温度（兼容结构化字段 + stdout 文本，2026-09-02修复）
    返回 (fish_temp, beast_score, sx_temp, sx_air)
      fish: fishbody.market_temp.score|temp
      beast: beast.safety_score 或 stdout '安全评分: X/100'
      sx: shuangxian.temperature 或 stdout '温度: X/100'；air_count
    """
    if not quant:
        return None, None, None, None
    fish = quant.get("fishbody") or quant.get("fish_body") or {}
    beast = quant.get("beast") or {}
    sx = quant.get("shuangxian") or {}
    # 鱼身
    ft_v = None
    ft = fish.get("market_temp") or {}
    if isinstance(ft, dict):
        ft_v = ft.get("score") if ft.get("score") is not None else ft.get("temp")
    # 猛兽
    bs = beast.get("safety_score") if isinstance(beast, dict) else None
    if bs is None:
        m = re.search(r"安全评分[:：]\s*([\d.]+)/100", str(beast.get("stdout", "")))
        if m:
            bs = float(m.group(1))
    # 双弦
    tl = sx.get("temperature") if isinstance(sx, dict) else None
    # 注：双弦脚本不产出 air_count（结构里只有 stdout/stderr/pool_*），故此处恒 None；
    # 报告展示改用 calc_zengxingzhi 的 8 大指数月线口径（2026-10-27）。
    sx_air = sx.get("air_count") if isinstance(sx, dict) else None
    if tl is None:
        m = re.search(r"温度[:：]\s*(\d+)/100", str(sx.get("stdout", "")))
        if m:
            tl = float(m.group(1))
    return ft_v, bs, tl, sx_air

def build_judgment(idx_rows, sectors, quant):
    """基于三系统+指数+板块生成结构化预判（供复盘报告真实验证）
    A3风格轴硬接线（2026-08-10）：仓位=基准(三系统) + 风格分修正(±10%) + 温度修正(沸点-10%)，clamp 10%~70%"""
    ft_v, bs, tl, sx_air = parse_quant_temps(quant)
    ft_v2 = ft_v
    # 2026-10-27：双弦空头数接入真实口径（8 大指数月线，与报告展示同源；calc_zengxingzhi 有模块缓存）。
    # 数据不足（有效指数 < 6）时保持 None，不拿 0 假装中性。
    if sx_air is None:
        try:
            _zt, _zq, _zb, _zu, _zn = calc_zengxingzhi()
            if _zn >= 6:
                sx_air = _zb
        except Exception:
            sx_air = None
    # 基准仓位（三系统综合）
    bearish = 0
    if sx_air is not None and sx_air >= 5:
        bearish += 1
    if bs is not None and bs < 40:
        bearish += 1
    if ft_v is not None and ft_v < 45:
        bearish += 1
    if bearish >= 2:
        tone, base_pos, note = "防守", 30, "以防守为主，不开新仓"
    elif bearish == 1:
        tone, base_pos, note = "中性偏防守", 40, "轻仓参与，严格止损"
    else:
        tone, base_pos, note = "中性偏多·结构性机会", 50, "可参与但控制仓位"

    # A3 风格分修正（读 market_style_latest.json）：情绪市+10% / 指数市-10%
    ms = read_market_style()
    style_fix = 0
    style_txt = ""
    mode_txt = ""
    if ms:
        try:
            sc = float(ms.get("score", 0))
            style = ms.get("style", "")
            if sc >= 25:      # 🔥情绪市：游资场子，仓位可上修，堆量/G1优先
                style_fix = 10
                style_txt = f"🔥情绪市({sc:+.0f})仓位+10%"
                mode_txt = "·主扫堆量模式/武威G1低吸"
            elif sc <= -25:   # 🏦指数市：机构场子，仓位下修，欧马/乾坤优先
                style_fix = -10
                style_txt = f"🏦指数市({sc:+.0f})仓位-10%"
                mode_txt = "·主扫欧马模式/乾坤金股"
            else:
                style_txt = f"⚖️均衡市({sc:+.0f})仓位不变"
        except (TypeError, ValueError):
            pass
    # 温度修正：鱼身>80 沸点减仓-10%
    temp_fix = 0
    try:
        if ft_v is not None and float(ft_v) > 80:
            temp_fix = -10
            style_txt += "·🔥沸点(温度>80)仓位-10%"
    except (TypeError, ValueError):
        pass
    pos = max(10, min(70, base_pos + style_fix + temp_fix))
    if bearish >= 2:
        pos = min(pos, 30)
    pos_uncapped = pos
    # 🌡️ env 总闸（第1层环境唯一化，2026-10-03）：env.position_cap 作为最终上限
    env = read_env()
    env_cap = None
    if env and env.get("position_cap") is not None:
        try:
            env_cap = int(round(float(env["position_cap"])))
            pos = min(pos, env_cap)
        except (TypeError, ValueError):
            env_cap = None
    operation = f"仓位≤{pos}%，{note}"
    if style_txt:
        operation += f"（{style_txt}）"
    if mode_txt:
        operation += mode_txt
    if env_cap is not None and env_cap < pos_uncapped:
        operation += f"（🌡️env总闸≤{env_cap}%）"
    # 板块方向：领涨板块前3 + 提示
    sec_names = [r.get("name", "") for r in sectors[:3]]
    sector_hint = "、".join(sec_names) if sec_names else "关注领涨板块持续性"
    # 关键位：用上证近20日高低点粗算
    key_levels = "—"
    try:
        rows = fetch_kline_table(["sh000001"], "day", 25)
        if len(rows) >= 20:
            highs = [float(r["high"]) for r in rows[-20:] if r.get("high")]
            lows = [float(r["low"]) for r in rows[-20:] if r.get("low")]
            if highs and lows:
                key_levels = f"支撑{min(lows):.0f}、压力{max(highs):.0f}"
    except Exception:
        pass
    return {
        "tone": tone,
        "operation": operation,
        "sectors": sector_hint,
        "key_levels": key_levels,
        "fish_temp": f"{ft_v}/100" if ft_v is not None else "—",
        "beast_score": f"{bs}/100" if bs is not None else "—",
        "shuangxian": (f"空头{sx_air}/8" if sx_air is not None else "—"),
        "style_score": (ms or {}).get("score"),
        "style_name": (ms or {}).get("style"),
        "base_pos": base_pos, "style_fix": style_fix, "temp_fix": temp_fix, "final_pos": pos,
        "pos_uncapped": pos_uncapped,
        "env_temp": (env or {}).get("temp"), "env_level": (env or {}).get("level"),
        "env_cap": env_cap, "env_degraded": (env or {}).get("degraded"),
    }


def parse_kline_table(txt):
    """解析westock kline表格，返回列表"""
    rows = []
    header = None
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if "date" in parts:
            header = parts
            continue
        if header and "---" not in parts[0]:
            row = {}
            for i, h in enumerate(header):
                if i < len(parts):
                    row[h] = parts[i]
            # 兼容批量(symbol|date|...)与单股(date|...)两种列序：date 校验按 header 对齐后的值
            if re.match(r"\d{4}-\d{2}-\d{2}", str(row.get("date", ""))):
                rows.append(row)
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


def get_index_data():
    """获取四大指数最新K线"""
    lines = []
    codes = {"sh000001": "上证指数", "sz399001": "深证成指", "sz399006": "创业板指", "sh000688": "科创50"}
    
    for code, name in codes.items():
        rows = fetch_kline_table([code], "day", 3)
        if len(rows) >= 2:
            d1, d2 = rows[-1], rows[-2]  # 倒数第一和第二（升序）
            change = (float(d1["last"]) - float(d2["last"])) / float(d2["last"]) * 100
            lines.append(f"| {name} | {d1['last']} | {d2['last']} | {change:+.2f}% |")
    return "\n".join(lines)

def get_board_data():
    """获取板块排行"""
    txt = _hot_board_text(10)
    lines = []
    for ln in txt.splitlines():
        s = ln.strip()
        if s.startswith("|") and not s.startswith("|---"):
            parts = [p.strip() for p in s.strip("|").split("|")]
            if len(parts) >= 8 and parts[0].isdigit():
                idx, name, zdf = parts[0], parts[6], parts[7]
                lines.append(f"| {idx} | {name} | {zdf} |")
    return "\n".join(lines[:10])

def get_hot_stocks():
    """获取热门股票"""
    txt = run(["hot", "stock"])
    lines = []
    for ln in txt.splitlines():
        s = ln.strip()
        if s.startswith("|") and "us" not in s and "688" not in s and "300" not in s:
            parts = [p.strip() for p in s.strip("|").split("|")]
            if len(parts) >= 5 and parts[0].startswith(("sh", "sz")):
                name, zdf = parts[1], parts[2]
                if "ST" in name.upper() or "退" in name:
                    continue  # 剔除ST/退市（热搜常混入ST股）
                lines.append(f"| {parts[0]} | {name} | {zdf} |")
    return "\n".join(lines[:10])

def get_news():
    """获取隔夜新闻"""
    # 使用新闻API，这里用web search的简化版
    try:
        r = subprocess.run(
            ["curl", "-s", "https://stock.xueqiu.com/v5/stock/batch/quote.json?symbol=SH000001&extend=detail"],
            capture_output=True, text=True, timeout=10,
            headers={"User-Agent": "Mozilla/5.0"}
        )
        return r.stdout[:200]
    except:
        return ""

def get_news_7x24(maxn=10):
    """新浪财经7x24快讯（沙箱/runner均可达）。返回 [{time, text}]，失败返回[]
    2026-10-15：优先统一取数层 fetch.ext_sina_news(..., with_time=True)，失败回退本地 curl。"""
    try:
        _d = os.path.dirname(os.path.abspath(__file__))       # quant_scripts
        if _d not in sys.path:
            sys.path.insert(0, _d)
        from fetch import ext_sina_news as _sn
        r = _sn(maxn, with_time=True)
        if r:
            return r
    except Exception:
        pass
    try:
        r = subprocess.run(["curl", "-s", "--max-time", "12",
                            "https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size=%d&zhibo_id=152" % maxn,
                            "-H", "User-Agent: Mozilla/5.0"],
                           capture_output=True, text=True, timeout=18)
        d = json.loads(r.stdout)
        items = d.get("result", {}).get("data", {}).get("feed", {}).get("list", [])
        out = []
        for it in items:
            t = re.sub(r"<[^>]+>", "", it.get("rich_text", "")).strip()
            if t:
                out.append({"time": (it.get("create_time") or "")[11:16], "text": t[:80]})
        return out[:maxn]
    except Exception:
        return []


NEWS_SECTOR_MAP = [
    (["英伟达", "NVIDIA", "AI", "算力", "大模型", "服务器", "液冷"], "AI算力/液冷"),
    (["黄金", "金价"], "贵金属/黄金"),
    (["原油", "石油", "OPEC", "油气"], "油气/油服"),
    (["美联储", "加息", "降息", "利率"], "流动性(影响全局)"),
    (["半导体", "芯片", "晶圆"], "半导体/芯片"),
    (["军工", "国防", "导弹", "冲突"], "军工"),
    (["汽车", "新能源车", "特斯拉"], "汽车链"),
    (["机器人", "人形机器人", "具身"], "机器人"),
    (["光伏", "储能", "电池"], "新能源"),
    (["房地产", "地产", "楼市"], "地产链"),
    (["华为", "鸿蒙", "昇腾"], "华为链"),
]


def get_commodity():
    """商品（纽约原油/布伦特原油/纽约黄金）：腾讯期货接口。
    注意：该接口字段用逗号分隔、最后一项为名称（09-23 修复原硬编码占位符）"""
    out = []
    try:
        req = urllib.request.Request("https://qt.gtimg.cn/q=hf_CL,hf_OIL,hf_GC",
                                     headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore")
        for ln in raw.split(";"):
            if "=" not in ln:
                continue
            p = ln.split('"')[1].split(",")
            if len(p) < 3:
                continue
            arrow = "🔴" if p[1].startswith("-") else "🟢"
            out.append(f"- {p[-1]}：{p[0]}（{arrow}{p[1]}%）")
    except Exception:
        out = ["- ⏳ 商品数据获取失败"]
    return out


def get_index_monthly():
    """获取八大指数月线用于双弦定性"""
    codes = ["sh000001", "sz399106", "sh000016", "sh000300", 
             "sz399101", "sh000688", "sz399006", "sh000905"]
    names = ["上证指数", "深证综指", "上证50", "沪深300",
             "中小综指", "科创50", "创业板指", "中证500"]
    results = {}
    for code, name in zip(codes, names):
        rows = fetch_kline_table([code], "month", 6)
        if rows:
            results[name] = rows
    return results

_ZX_CACHE = None

def calc_zengxingzhi():
    """曾星智+双弦双体系市场定性：8大指数月线 → MA60/MA120/半年涨跌/振幅 → 定性表

    2026-10-27：模块级缓存。该函数要抓 8 个指数月线，现被“三系统信号快照”“双体系定性”
    与“build_judgment 仓位判定”三处调用，缓存后只取数一次。
    返回 (table, qual, bear, bull, n_valid)；n_valid=有效指数数（<6 时调用方应按“数据缺失”处理）。
    """
    global _ZX_CACHE
    if _ZX_CACHE is not None:
        return _ZX_CACHE
    codes = {"sh000001":"上证指数","sz399106":"深证综指","sh000016":"上证50","sh000300":"沪深300",
             "sz399101":"中小综指","sh000688":"科创50","sz399006":"创业板指","sh000905":"中证500"}
    data = {}
    for code in codes:
        # 2026-10-15 修复：原内联解析按批量列序读取，单股输出无 symbol 列 → 恒空；改为表头驱动。
        for r in fetch_kline_table([code], "month", 10):
            try:
                data.setdefault(code, []).append((r["date"], float(r["last"]),
                                                  float(r["high"]), float(r["low"])))
            except (ValueError, TypeError):
                pass
    lines = []
    bear = bull = 0
    n_valid = 0
    for code, name in codes.items():
        rows = sorted(data.get(code, []))
        if len(rows) < 6:
            continue
        n_valid += 1
        closes = [r[1] for r in rows]
        ma60 = sum(closes[-3:]) / 3
        ma120 = sum(closes[-6:]) / 6
        cur = closes[-1]
        half_chg = (cur / closes[-7] - 1) * 100 if len(closes) >= 7 else 0
        zx = "看多" if (cur > ma120 and half_chg > 0) else "看空" if (cur < ma120 and half_chg < 0) else "震荡"
        sx = "多头" if (closes[-1] > ma60 and cur > ma60) else "空头" if (closes[-1] < ma60 and cur < ma60) else "纠缠"
        if sx == "空头": bear += 1
        if sx == "多头": bull += 1
        h5 = max(r[2] for r in rows[-5:]); l5 = min(r[3] for r in rows[-5:])
        amp = (h5 - l5) / l5 * 100
        amp_txt = "高波动" if amp > 30 else "中波动" if amp > 15 else "低波动"
        zx_emoji = "🔴看空" if zx == "看空" else "🟡震荡" if zx == "震荡" else "🟢看多"
        lines.append(f"| {name} | {ma60:.0f} | {ma120:.0f} | {cur:.2f} | {half_chg:+.1f}% | {zx_emoji} | {sx} | {amp:.0f}%{amp_txt} |")
    qual = "🐻 熊市结构" if bear >= 6 else "🐂 牛市结构" if bull >= 6 else "🟡 震荡结构"
    _ZX_CACHE = ("\n".join(lines), qual, bear, bull, n_valid)
    return _ZX_CACHE

def read_limitup_panel():
    """读热板作战面板（涨停概念排行_latest.json），失败返回None"""
    return _ri_load(("涨停概念排行_latest.json", "outputs/涨停概念排行_latest.json",
              "../outputs/涨停概念排行_latest.json",
              "/sandbox/workspace/bg/outputs/涨停概念排行_latest.json",
              "/sandbox/workspace/github_bg/outputs/涨停概念排行_latest.json"))


def render_limitup_panel():
    """③.7 热板作战面板：板块分级 + 龙头榜 + 中军榜（涨停概念排行.py 产出，缺数据返回None）"""
    d = read_limitup_panel()
    if not d or not d.get("concept_rank"):
        return None
    mkt = d.get("market") or {}
    cr = d.get("concept_rank") or []
    lead = {x.get("concept"): x for x in (d.get("leaders") or [])}
    zj = {}
    for x in (d.get("zhongjun") or []):
        zj.setdefault(x.get("concept"), x)
    fj = mkt.get("first_jinji_rate")
    L = ["\n### ③.7 🔥 热板作战面板（板块分级 · 龙头 · 中军）", ""]
    head = f"- 情绪刻度：首板晋级率 {fj}%（{mkt.get('mood', '—')}）" if fj is not None else "- 情绪刻度：—"
    L.append(head + f" · 涨停{d.get('limitup_total', '—')} · 连板{d.get('lianban_total', '—')}")

    # ── 2026-11-28：梯队结构 + 赚钱效应 + 方向（来自 涨停复盘 的 ladder / money_effect）──
    lad = d.get("ladder") or []
    me = d.get("money_effect") or {}
    td = me.get("tier_dist") or {}
    if td:
        _line = "- 梯队：" + " / ".join(f"{k} {v}" for k, v in td.items() if v)
        if me.get("explode_rate") is not None:
            _line += f"｜盘中开板率 {me.get('explode_rate')}%"
        L.append(_line)
    if me.get("promote_rate") is not None:
        L.append(f"- 昨日涨停 {me.get('prev_zt')} 只 → 今日晋级 {me.get('promote')} 只（{me.get('promote_rate')}%）")
    hi_sec = {}
    for x in lad:
        if x.get("tier") in ("3板", "4板+"):
            for sec in (x.get("top_sectors") or []):
                hi_sec[sec["name"]] = hi_sec.get(sec["name"], 0) + sec["n"]
    if hi_sec:
        _top = sorted(hi_sec.items(), key=lambda kv: -kv[1])[:3]
        L.append("- 高位（3板+）集中：" + "，".join(f"{n} {c}" for n, c in _top))
    _main = next((c for c in cr if c.get("grade") == "主线"), None)
    if _main:
        L.append(f"- **方向提示**：主线 {_main.get('concept')}（{_main.get('n')} 只涨停，"
                 f"最高 {_main.get('maxlb', '—')} 板）→ 今日竞价重点看该板块首板承接与高位股溢价")

    rows = [c for c in cr if c.get("grade") in ("主线", "支线")][:8] or cr[:6]
    _pm = fetch_prices([(lead.get(c.get("concept")) or {}).get("code") for c in rows]
                       + [(zj.get(c.get("concept")) or {}).get("code") for c in rows])
    if rows:
        icon = {"主线": "🔴", "支线": "🟡", "一日游": "⚪"}
        L += ["", "| 级别 | 板块 | 涨停 | 晋级率 | 龙头(分) | 中军 |", "|---|---|---|---|---|---|"]
        for c in rows:
            jj = c.get("jinji_rate")
            jjs = f"{jj:.0f}%" if isinstance(jj, (int, float)) else "—"
            l = lead.get(c.get("concept"))
            ls = f"{l['leader']}({l['score']})" if l else "—"
            if l and l.get("code"):
                ls += f" {price_txt(l.get('code'), _pm)}"
            z = zj.get(c.get("concept"))
            zs = "—"
            if z:
                zs = z["name"]
                if z.get("code"):
                    zs += f" {price_txt(z.get('code'), _pm)}"
            L.append(f"| {icon.get(c.get('grade'), '')}{c.get('grade')} | {c.get('concept')} | "
                     f"{c.get('n')} | {jjs} | {ls} | {zs} |")
    L.append(f"\n> 数据 {d.get('date', '?')}｜概念口径（一票可属多概念，家数会放大）；龙头=五步法打分；中军以成交额近似市值；价格=最新行情价（**<15 元标红**）")
    return "\n".join(L)


# ══════════ 🎯 交易层（2026-11-25 报告分层改造）══════════
# 目的：解决「每天平铺 20 个信号 = 每天 20 个判断」的决策过载（期顺赢《如何构建交易系统》四层框架）。
# 只把【回测证实正超额】的模块放进交易层；其余一律降为观察层（看结构可以，不给买点）。
#
# 入层依据（均为我方实测超额，非文献口径）：
#   乖离低买     原口径(1991-2026全历史·长期熊市子集) 中位超额 +2.56% / 胜率 59%（均值+9.98%，右偏）
#                ⚠️ 2026-12-15 复算（近2.8年 2023-10~2026-11，3179只，5.3万信号，主板口径）：
#                   中位超额 -1.78% / 超额胜率 43.5% / 绝对胜率 57.9% / 按日聚类 t=-7.4 → **近年未复现**
#   极品底超跌   T+20 超额 +6.57pp / 胜率 62.6%（原回测）
#                ⚠️ 2026-12-15 复算（近2.8年）：均值超额 +1.72pp / 绝对胜率 57.3% / 按日 t=-1.73 → 显著为负/不显著
#   RSV50双共振  20日超额 +5.87pct（建仓区×相对强度）
# 不入层依据（回测为负或无效，故只做观察）：
#   王者倍量柱月线突破 -4.71pp（t=-2.34）｜薛斯通道周线 -1.84pp（t=-5.69）
#   峰峦叠翠 -5.4pp ｜ 百日前高放量板 -1.79pp ｜ 简而素周进素 -16.52%
#   开盘八法 / 主升浪四信号 / 曾星智短线公式 → 有效但为负或无效
# 改动原则：不删任何原有小节，只加「交易层」置顶 + 给 ③ 打上观察层标记。

def render_trade_layer():
    """🎯 交易层置顶区块：门禁（能不能做）+ 可做清单（最多 6 只，带止损与依据）。"""
    env = read_env() or {}
    reg = read_market_regime() or {}
    temp = env.get("temp")
    cap = env.get("position_cap")
    rlabel = reg.get("regime_label") or reg.get("regime") or ""
    L = ["\n## 🎯 交易层（今天只做这些 ｜ 其余一律观察层）\n"]
    gate = []
    if cap is not None:
        gate.append(f"总仓上限 **{cap}%**（env温度 {temp if temp is not None else '—'}）")
    if rlabel:
        gate.append(f"行情类型 **{rlabel}**")
    bearish = (isinstance(temp, (int, float)) and temp < 40) or ("熊" in str(rlabel))
    gate.append("🔒 **只做超跌低吸，不做任何突破/追高**" if bearish
                else "可做低吸；突破类模块仍视为观察")
    if env.get("degraded"):
        gate.append("⚠️env降级")
    L.append("> 门禁：" + " ｜ ".join(gate) + "\n")

    cands = []
    gl = read_guaili() or {}
    for h in (gl.get("hits") or [])[:5]:
        cands.append({"code": h.get("code"), "name": h.get("name"), "px": h.get("close"),
                      "why": f"乖离 {h.get('bias')}% 急跌低吸",
                      "stat": "原口径20日超额+2.56%/胜59%；近2.8年复算中位-1.78%/超额胜率43.5%(未复现)"})
    yt = read_yitong_pool() or {}
    for r in (yt.get("results") or []):
        if r.get("reversal") and r.get("strength"):
            cands.append({"code": r.get("code"), "name": r.get("name"), "px": r.get("close"),
                          "why": "月线反转 + RSV50双共振",
                          "stat": "20日超额+5.87pct"})
    seen, uniq = set(), []
    for c in cands:
        k = c.get("code")
        if not k or k in seen:
            continue
        seen.add(k)
        uniq.append(c)
    uniq = uniq[:6]

    if uniq:
        _per = max(5, min(10, (int(cap) if cap else 30) // 3))
        pm = fetch_prices([c["code"] for c in uniq])
        L.append(f"**✅ 今日可做 {len(uniq)} 只**（单票≤{_per}%，其余留现金；止损固定 −7%，以收盘价为基准）\n")
        L.append("| 标的 | 收盘 | 现价 | 为什么做 | 止损(−7%) |")
        L.append("|---|---|---|---|---|")
        for c in uniq:
            px = c.get("px")
            try:
                pxv = float(px) if px not in (None, "") else None
            except (TypeError, ValueError):
                pxv = None
            sl = f"{pxv * 0.93:.2f}" if pxv else "—"
            nm = f"{c['name']}({str(c['code'])[2:]})" if c.get("name") else str(c.get("code"))
            # 现价与信号价偏离过大 → 提示"别追"，避免盘前高开直接买
            _t = price_txt(c.get("code"), pm, px)
            try:
                _live = pm.get(_c6(c.get("code")))   # fetch_prices 返回 {6位代码: 价格}
                if pxv and _live and abs(float(_live) / pxv - 1) >= 0.05:
                    _t += f" ⚠️Δ{(float(_live) / pxv - 1) * 100:+.0f}%"
            except (TypeError, ValueError):
                pass
            L.append(f"| {nm} | {hl_price(px)} | {_t} | {c['why']} | {hl_price(sl)} |")
        L.append("")
        L.append("> 依据：乖离低买——原口径(1991-2026全历史·长期熊市子集) 中位超额+2.56%/胜59%、均值+9.98%（右偏）；"
                 "**2026-12-15 近2.8年复算：中位超额-1.78%、超额胜率43.5%、按日t=-7.4（未复现）**，仅作候选观察、仓位从严。"
                 "RSV50双共振 20日超额+5.87pct。现价偏离信号价 ≥5% 标 ⚠️＝开盘已走掉，不追。")
    else:
        L.append("**✅ 今日无交易层信号 → 空仓等待**（不为凑单降标准）\n")
    L.append("\n**⛔ 明确不做**：本表以外的一切信号（含 ③ 观察层全部内容）。"
             "它们未经正超额验证——看结构可以，不能据此下单。\n")
    return "\n".join(L)


def gen_report(today_str):
    """生成完整盘前报告"""
    today = today_str
    _y = datetime.strptime(today, "%Y-%m-%d") - timedelta(days=1)
    while _y.weekday() >= 5:  # 跳过周末（周六=5/周日=6），回退到最近交易日(周五)
        _y -= timedelta(days=1)
    yesterday = _y.strftime("%Y-%m-%d")
    quant = load_quant_latest()
    quant_fresh = check_quant_fresh(quant, yesterday)
    
    lines = []
    lines.append(f"# 📊 盘前市场报告 · {today}\n")
    lines.append("布局：本报告采用「外围(输入) → 大盘(势) → 板块(线) → 个股(点)」信号传导链。")
    if quant_fresh == "ok":
        lines.append(f"数据截止：A股 {yesterday} 收盘；美股 {yesterday} 收盘。")
    else:
        _warn = {"missing": "盘后量化数据缺失",
                 "stale": f"盘后量化数据过期(实际{quant.get('date', '?') if quant else '无'})",
                 "unknown": "盘后量化数据日期未知"}[quant_fresh]
        lines.append(f"⚠️ 数据截止：A股 {yesterday} 收盘；美股 {yesterday} 收盘。【{_warn}，三系统/资金/板块等盘后数据可能不完整，仅供参考】")
    lines.append("⚠️ 基于公开数据整理，不构成投资建议。\n")
    # 🎯 交易层置顶（2026-11-25）：先给"今天做不做、做哪几只"，再讲理由
    try:
        lines.append(render_trade_layer())
    except Exception as _e:
        lines.append(f"\n## 🎯 交易层\n\n> 生成失败({_e})\n")
    
    # ① 外围环境
    lines.append("## ① 外围环境\n")
    lines.append("### 美股三大指数\n")
    rows = fetch_kline_table(["usDJI", "usIXIC", "usINX"], "day", 3)
    if rows:
        # 每股取最新2日 → 最新收盘 + 前收(前一交易日last) → 涨跌幅
        by_sym = {}
        for r in rows:
            by_sym.setdefault(r["symbol"], []).append(r)
        name_map = {"usDJI": "道指", "usIXIC": "纳指", "usINX": "标普"}
        lines.append("| 指数 | 收盘 | 前收 | 涨跌幅 |")
        lines.append("|---|---|---|---|")
        for sym in sorted(by_sym.keys()):
            bars = sorted(by_sym[sym], key=lambda x: x.get("date", ""))
            if len(bars) >= 2:
                last, prev = bars[-1]["last"], bars[-2]["last"]
                try:
                    chg = f"{(float(last)/float(prev)-1)*100:+.2f}%"
                except (ValueError, ZeroDivisionError):
                    chg = "—"
            else:
                last, prev, chg = bars[-1]["last"], "—", "—"
            lines.append(f"| {name_map.get(sym, sym)} | {last} | {prev} | {chg} |")

    lines.append("\n### 隔夜要闻（新浪7x24）\n")
    news = get_news_7x24(8)
    if news:
        for n in news:
            lines.append(f"- [{n['time']}] {n['text']}")
        lines.append("")
    else:
        lines.append("- ⏳ 快讯获取失败\n")

    lines.append("\n### 商品\n")
    for _c in get_commodity():
        lines.append(_c)
    lines.append("")
    
    # ② 大盘
    lines.append("## ② 大盘定势\n")
    idx_data = get_index_data()
    if idx_data:
        lines.append("| 指数 | 最新 | 前收 | 涨跌幅 |")
        lines.append("|---|---|---|---|")
        lines.append(idx_data)
    
    # ②.5 三系统信号快照（引用昨日盘后量化）
    lines.append("\n### 三系统信号快照（{0}盘后）\n".format(yesterday))
    ft_v, bs, tl, sx_air = parse_quant_temps(quant)
    # 2026-10-27 修复：双弦脚本 run_shuangxian.py 从不产出 air_count（sx_air 恒 None），
    # 报告中“空头 x/8”的唯一真实来源＝calc_zengxingzhi 的 8 大指数月线口径，故提前计算并复用缓存。
    zx_table, zx_qual, zx_bear, zx_bull, zx_nvalid = calc_zengxingzhi()
    _bz = read_bull_zone(today_str)
    lines.append("| 系统 | 信号 |")
    lines.append("|:----|:----|")
    if _bz:
        if _bz.get("none"):
            lines.append(f"| 📅 周期位置 | 非牛市区间（上一轮牛市结束 {_bz.get('last_end', '—')}） |")
        else:
            _tail = " ⚠️ **牛市末段·分批减仓**" if _bz.get("tail") else ""
            lines.append(f"| 📅 周期位置 | 第{_bz['seq']}次牛市（{_bz['start']}~{_bz['end']}）第 {_bz['months_in']} 个月{_tail} |")
    lines.append(f"| 🌡️ 鱼身温度 | {ft_v}/100" if ft_v is not None else "| 🌡️ 鱼身温度 | ⏳ 待量化运行 |")
    lines.append(f"| 🛡️ 猛兽安全评分 | {bs}/100" if bs is not None else "| 🛡️ 猛兽安全评分 | ⏳ 待量化运行 |")
    # 有效指数不足 6 个时不展示空头数（避免“空头0/8”式误导），退回 sx_air 或“待量化”
    _air = zx_bear if (zx_bear is not None and zx_nvalid >= 6) else sx_air
    if tl is not None and _air is not None:
        lines.append(f"| 🧭 双弦 | 温度{tl}/100·空头{_air}/8 |")
    elif tl is not None:
        lines.append(f"| 🧭 双弦 | 温度{tl}/100 |")
    elif _air is not None:
        lines.append(f"| 🧭 双弦 | 空头{_air}/8 |")
    else:
        lines.append("| 🧭 双弦 | ⏳ 待量化运行 |")
    # 🌡️ env 环境温度（第1层环境唯一化：5子分→1温度→仓位总闸，2026-10-03）
    env = read_env()
    if env and env.get("temp") is not None:
        _deg = " ⚠️降级" if env.get("degraded") else ""
        lines.append(f"| 🌡️ env 环境温度 | **{env.get('temp')}**/100（{env.get('level','')}）→ 仓位总闸 **{env.get('position_cap','—')}%**{_deg} |")
    elif env:
        lines.append("| 🌡️ env 环境温度 | ⚠️数据缺失（temp=null） |")
    # 资金行为四态（读昨日全盘量化 panhou_lianghua.md 一.5章节）
    ph = read_fund_phase()
    if ph:
        lines.append(f"| 💰 资金行为 | 抢筹{ph.get('抢筹','—')} / 进场{ph.get('进场','—')} / 控盘{ph.get('控盘','—')}（昨日全市场） |")
    # 市场宽度指标（黑石marketChangeDist启发：全主板涨跌家数分布）
    mw = read_market_width()
    if mw:
        lines.append(f"| 📊 市场宽度 | 上涨{mw.get('up','—')}/{mw.get('valid','—')}只 · 强势{mw.get('strong','—')} · 涨停{mw.get('limitup','—')} · 跌停{mw.get('limitdown','—')} → 宽度分{mw.get('score','—')} {mw.get('level','')} |")
        cl = mw.get("cost_line") or {}
        if cl:
            lines.append(f"| 💰 200日成本线 | 现价{cl.get('cur','—')} vs 成本{cl.get('cost200','—')}（{cl.get('ratio','—')}%·斜率{cl.get('slope','—')}）→ **{cl.get('zone','')}** |")
    # 年线广度指标（V纪元方法论：站上年线个股占比=中期牛熊结构）
    yl = read_yearline_breadth()
    if yl:
        yl_level = yl.get("level", "")
        yl_icon = {"bull": "🟢", "mixed": "🟡", "bear": "🟠", "deep_bear": "🔴"}.get(yl_level, "")
        yl_label = {"bull": "牛市结构", "mixed": "结构分化", "bear": "熊市结构", "deep_bear": "深度熊市"}.get(yl_level, yl_level)
        lines.append(f"| 📈 年线广度 | 站上年线 **{yl.get('above','—')}/{yl.get('total','—')}**（{yl.get('ratio_pct','—')}%）{yl_icon} {yl_label} |")
    # 西湖广度温度计（西湖区的孩纸：下雨图+大盘量化，强势股/第二阶段占比/新高新低）
    xb = read_xihu_breadth()
    if xb:
        lines.append(f"| 🌧️ 西湖广度 | 强势股 **{xb.get('qsg_pct','—')}%** · 第二阶段 **{xb.get('ejd_pct','—')}%** · 新高{xb.get('new_high','—')}/新低{xb.get('new_low','—')}（净值{xb.get('net_high',0):+d}）→ {xb.get('qsg_level','')} {xb.get('rain','')} |")
    # RSV均相对强度（腰缠万贯144日：启动/持有/离场）
    rsv = read_rsv_strength()
    if rsv:
        n_launch = len(rsv.get("launch", []))
        n_hold = len(rsv.get("hold", []))
        n_exit = len(rsv.get("exit", []))
        rsv_icon = "🟢" if n_launch > 0 else "🟡" if n_hold > 0 else "🔴" if n_exit > 0 else "⚪"
        lines.append(f"| 📊 RSV强度 | 启动{n_launch} / 持有{n_hold} / 离场{n_exit} {rsv_icon} |")
    # 上证月线MACD（Seaborg方法论：死叉临界/已死叉=中期风险信号）
    mm = read_monthly_macd()
    if mm:
        lines.append(f"| 📉 月线MACD | 柱{mm.get('hist','—')}（DIF {mm.get('dif','—')} / DEA {mm.get('dea','—')}）{mm.get('status','')} |")
    # 🔥 热点情绪（hot_emotion：情绪温度+涨停/连板梯队，quant_scan自动产出）
    he = read_hot_emotion()
    if he:
        sc = he.get("score") or {}
        he_date = he.get("date", "")
        he_icon = "🔴" if sc.get("score", 0) >= 70 else "🟠" if sc.get("score", 0) >= 55 else "🟡" if sc.get("score", 0) >= 40 else "🔵"
        lines.append(f"| 🔥 热点情绪 | **{sc.get('score','—')}/100 {sc.get('level','')}** {he_icon} 涨停{he.get('total','—')} · 连板{he.get('lianban_cnt','—')} · 最高{he.get('max_lb','—')}板（{he_date}） |")
    
    # ②.5.1 曾星智+双弦双体系市场定性（8大指数月线）
    if zx_table:
        lines.append("\n### 双弦+曾星智双体系市场定性\n")
        lines.append(f"**双弦体系**（快弦MA20≈1月均/慢弦MA60≈3月均）：空头 {zx_bear}/8、多头 {zx_bull}/8 → {zx_qual}\n")
        lines.append("**曾星智体系**（半年线MA120≈6月均+6个月涨跌）：按「价在MA120上+半年涨>0=看多；价在MA120下+半年跌<0=看空」逐指数判定\n")
        lines.append("| 指数 | MA60(3月) | MA120(6月) | 最新 | 半年涨跌 | 曾星智 | 双弦 | 5月振幅 |")
        lines.append("|:----|:----|:----|:----|:----|:----:|:----:|:----|")
        lines.append(zx_table)
        lines.append("")
    
    # ②.5.2 市场风格轴（指数市/均衡/情绪市：机构主导 vs 游资主导）
    ms = read_market_style()
    if ms:
        sd = ms.get("score_detail", {})
        det = ms.get("size_style", {})
        lu = ms.get("limitup_structure", {})
        vc = ms.get("volume_structure", {})
        sf = ms.get("sector_fund", {})
        mc = ms.get("mode_cross", {})
        lines.append("\n### 🎛️ 市场风格轴（机构主导 vs 游资主导）\n")
        lines.append(f"- 风格：**{ms.get('icon','')} {ms.get('style','—')}**（风格分 {ms.get('score',0):+d}，数据截止 {ms.get('data_date','—')}）")
        lines.append(f"- 大小盘：沪深300 5日 {det.get('hs300_5d','—')}% vs 中证1000 5日 {det.get('zz1000_5d','—')}%（相对 {det.get('rel_5d','—')}%；正=小盘领涨·情绪 / 负=大盘领涨·机构）")
        lines.append(f"- 涨停结构：涨停 {lu.get('limitup','—')} 家 · 中军涨停(沪深300成分) {lu.get('zhongjun_cnt','—')} 家 · 强势 {lu.get('strong','—')} 家")
        lines.append(f"- 成交结构：{vc.get('vol_shift','—')}（中证1000/沪深300成交比 {vc.get('small_big_ratio_now','—')} vs 5日均 {vc.get('small_big_ratio_5d','—')}）")
        if sf.get("sectors"):
            tags = "、".join(f"{s['name']}{s['tag']}" for s in sf["sectors"][:3])
            lines.append(f"- 板块资金：热点板块定性 {tags}")
        else:
            lines.append(f"- 板块资金：{sf.get('err','无数据')}")
        if mc:
            lines.append(f"- 猛兽双模式：{mc.get('verdict','—')}（主导 **{mc.get('dominant','—')}** · 领先股 {json.dumps(mc.get('leaders',{}), ensure_ascii=False)}）")
        lines.append(f"- 操作映射：{ms.get('advice','')}")
        lines.append("")

    # ②.6 综合决策
    idx_rows_all = []
    for code in ["sh000001", "sz399001", "sz399006", "sh000688"]:
        idx_rows_all.extend(fetch_kline_table([code], "day", 3))
    board_txt = _hot_board_text(5)
    board_rows = []
    for ln in board_txt.splitlines():
        s = ln.strip()
        if s.startswith("|") and not s.startswith("|---"):
            parts = [p.strip() for p in s.strip("|").split("|")]
            # 列序: index|level|symbol|rank|rankdelta|date|stock_type|name|zdf|zxj
            if len(parts) >= 9 and parts[0].isdigit():
                board_rows.append({"name": parts[7], "zdf": parts[8]})
    j = build_judgment(idx_rows_all, board_rows, quant)
    j["data_fresh"] = quant_fresh
    lines.append("\n### 🎯 综合决策\n")
    lines.append(f"- 大盘方向：**{j['tone']}**")
    lines.append(f"- 操作基调：**{j['operation']}**")
    lines.append(f"- 板块方向：{j['sectors']}")
    lines.append(f"- 关键位：{j['key_levels']}")
    # 四因子背离/共振（黑石启发）
    try:
        fa = calc_factor_analysis()
        if fa.get("ma"):
            lines.append(f"- 四因子：{fa.get('ma','')} | {fa.get('mom','')} | {fa.get('emotion','')} | {fa.get('fund','')}")
        for s in fa.get("signals", []):
            lines.append(f"  {s}")
        lines.append("")
    except Exception as e:
        lines.append(f"- 四因子：计算失败({e})\n")
    
    # 量价时空四维检查清单（2026-08-12落地，源自OPPO笔记·熊市先看抗跌/量价时空）
    try:
        lines.append("**量价时空四维检查**")
        lines.append(render_ljsk())
        lines.append("")
    except Exception as e:
        lines.append(f"- 量价时空：计算失败({e})")

    # ②.7 环境切换决策表（用哪套·关哪套）
    try:
        _es = render_env_switch()
        if _es:
            lines.append(_es)
    except Exception as e:
        lines.append(f"- 环境切换：计算失败({e})")

    # ②.8 牛熊双系统·打法风格开关（曾星智·2026-09-30）
    try:
        _nb = render_niuxiong_playbook()
        if _nb:
            lines.append(_nb)
    except Exception as e:
        lines.append(f"- 牛熊双系统：计算失败({e})")

    # ②.8b 熊市热点概念龙头表（曾星智·盘后涨停概念排行产出）
    try:
        _hc = render_hot_concepts()
        if _hc:
            lines.append(_hc)
    except Exception as e:
        lines.append(f"- 热点概念龙头表：计算失败({e})")

    # ②.9 ②.7 × ②.8 一致性校验
    try:
        _cc = render_env_cross_check()
        if _cc:
            lines.append(_cc)
    except Exception as e:
        lines.append(f"- 一致性校验：计算失败({e})")

    # ②.10 反弹质量三检查（2026-10-23 新增：防止「只看指数涨跌」误判反弹性质）
    try:
        lines.append(render_reversal_quality())
    except Exception as _e:
        lines.append("\n### ②.10 反弹质量检查\n\n> 生成失败(%s)\n" % _e)

    lines.append("\n## ③ 板块与信号（📎 观察层 · 不给买点）\n")
    lines.append("> 本节多为**观察/记分**用途：其中除 ③.5 RSV50 与 ③.6 乖离低买（已在交易层聚合）外，"
                 "其余模块未通过正超额回测，只用于理解资金与题材结构。\n")
    board = get_board_data()
    if board:
        lines.append("| 排名 | 板块 | 涨跌幅 |")
        lines.append("|---|---|---|")
        lines.append(board)
    # ③.3 资金维度板块主线（本地复算板块共振：资金/涨幅/量能三维因子）
    hr = read_heshi_resonance()
    if hr:
        grab = hr.get("grab_top", [])[:5]
        entry = hr.get("entry_top", [])[:5]
        res = hr.get("resonance_boards", [])[:8]
        lines.append("")
        lines.append("### ③.3 资金维度板块主线（板块资金三维因子·本地复算）")
        lines.append("")
        if grab:
            lines.append(f"- 🚀 **抢筹TOP**（资金加速流入）：{' / '.join(f'{b["name"]}({b["value"]})' for b in grab)}")
        if entry:
            lines.append(f"- 📥 **进场TOP**（资金开始流入）：{' / '.join(f'{b["name"]}({b["value"]})' for b in entry)}")
        if res:
            lines.append(f"- 🧭 **板块共振**（资金因子≥2+上涨）：{'、'.join(b['name'] for b in res)}")
        # 🎯 主线中军捕获器（黑石启发：共振板块领涨龙头·资金验证）
        zj = hr.get("zhongjun_candidates", [])[:6]
        if zj:
            lines.append(f"- 🎯 **主线中军**（共振板块领涨龙头·5日主力验证）：{' / '.join(z['stock'] + '(' + z['board'] + '·5日' + str(z['main5']) + '亿)' for z in zj)}")
        lines.append("")
        lines.append(f"> 说明：{hr.get('source', '本地复算')}；因子=主力5日净流入/散户流出/量能/沉淀率，缺失时自动降级为仅涨跌幅排行")
    
    # ③.4 宁静卡位链观察（Serenity题材质地裁决：多卡位链池，缺数据静默跳过）
    try:
        _ai = render_ai_chokepoint()
        if _ai:
            lines.append(_ai)
    except Exception as e:
        lines.append(f"- 宁静卡位观察：读取失败({e})")

    # ③.5 一统天下·RSV50三线强度（建仓区×相对强度，回测最强组合）
    try:
        _yt = render_yitong_rsv50()
        if _yt:
            lines.append(_yt)
    except Exception as e:
        lines.append(f"- 一统天下RSV50：读取失败({e})")

    # ③.5b 西湖-RSV 多周期相对强度（猛兽框架×西湖方法，全市场）
    try:
        _xr = render_xihu_rsv()
        if _xr:
            lines.append(_xr)
    except Exception as e:
        lines.append(f"- 西湖-RSV：读取失败({e})")

    # ③.6 一统天下·乖离低买（20年验证唯一6/6环境全显著正）
    try:
        _gl = render_guaili()
        if _gl:
            lines.append(_gl)
    except Exception as e:
        lines.append(f"- 乖离低买：读取失败({e})")

    # ③.7 热板作战面板（板块分级·龙头·中军，limitup_concept_rank.py 产出）
    try:
        _lp = render_limitup_panel()
        if _lp:
            lines.append(_lp)
    except Exception as e:
        lines.append(f"- 热板作战面板：读取失败({e})")

    lines.append("\n## ④ 个股定点\n")
    lines.append("⏳ 每日量化数据由15:30全盘量化扫描生成，盘前时段引用昨日数据。\n")
    
    # ④.1 个股执行卡（张穗鸿卷钱机器·周期级联，读盘后 execution_card 输出）
    try:
        _ec = render_execution_cards()
        if _ec:
            lines.append(_ec)
    except Exception as e:
        lines.append(f"- 🃏 执行卡：读取失败({e})")
    
    # ④.2 🛡️ 保命四法 · 持仓纪律体检（羊哥公开课第 5 节 · 2026-12-30 落地）
    try:
        _bm = render_baoming()
        if _bm:
            lines.append(_bm)
    except Exception as e:
        lines.append(f"- 🛡️ 保命四法体检：读取失败({e})")

    lines.append("\n## ⑤ 策略要点\n")
    lines.append(f"- 操作基调：{j['operation']}")
    lines.append(f"- 关注板块：{j['sectors']}")
    lines.append(f"- 关键位：{j['key_levels']}")
    # 四因子背离/共振（黑石启发）
    try:
        fa = calc_factor_analysis()
        if fa.get("ma"):
            lines.append(f"- 四因子：{fa.get('ma','')} | {fa.get('mom','')} | {fa.get('emotion','')} | {fa.get('fund','')}")
        for s in fa.get("signals", []):
            lines.append(f"  {s}")
        lines.append("")
    except Exception as e:
        lines.append(f"- 四因子：计算失败({e})\n")
    
    lines.append("---\n")
    lines.append("⚠️ 本报告基于公开市场数据整理，不构成投资建议。\n")
    
    return "\n".join(lines), j


def calc_factor_analysis():
    """四因子背离/共振分析（黑石启发：因子背离即机会，共振即趋势）
    均线=上证vs MA5/MA20 | 动量=5日涨幅 | 情绪=情绪退潮占比 | 资金=抢筹+吸筹占比
    """
    import statistics
    out = {"lines": [], "signals": []}
    # 1. 均线+动量（上证25日K线）
    rows = []
    try:
        rows = fetch_kline_table(["sh000001"], "day", 25)
    except Exception:
        pass
    if len(rows) >= 21:
        closes = [float(r["last"]) for r in rows]
        ma5 = sum(closes[-5:]) / 5
        ma20 = sum(closes[-20:]) / 20
        cur = closes[-1]
        mom5 = (closes[-1] / closes[-6] - 1) * 100
        out["ma"] = f"上证{cur:.0f} vs MA5({ma5:.0f})/MA20({ma20:.0f})" + ("站上双均线" if cur > ma5 and cur > ma20 else "双均线下方" if cur < ma5 and cur < ma20 else "均线纠缠")
        out["mom"] = f"5日动量{mom5:+.1f}%"
        out["mom_high"] = mom5 > 2
        out["mom_low"] = mom5 < -1
    # 2. 情绪因子（情绪退潮占比）
    retreat = total = 0
    for name in ["panhou_lianghua.md", "outputs/panhou_lianghua.md"]:
        if os.path.exists(name):
            txt = open(name, encoding="utf-8").read()
            for ln in txt.splitlines():
                m = re.match(r"^\|\s*情绪退潮\s*\|\s*(\d+)\s*\|", ln)
                if m:
                    retreat = int(m.group(1))
                m2 = re.match(r"^\|\s*主力主导放量.*?\|\s*(\d+)\s*\|", ln) or re.match(r"^\|\s*游资情绪\s*\|\s*(\d+)\s*\|", ln)
            # 总数近似：退潮+游资+惜售+控盘+偏强+主导（从分布表汇总）
            sigs = re.findall(r"^\|\s*(?:主力主导放量.*?|主力偏强放量|主力控盘|主力惜售|游资情绪|情绪退潮)\s*\|\s*(\d+)\s*\|", txt, re.M)
            total = sum(int(x) for x in sigs) if sigs else 0
            break
    if total > 0:
        retreat_pct = retreat / total * 100
        out["emotion"] = f"情绪退潮占比{retreat_pct:.0f}%（{retreat}/{total}）"
        out["emotion_high"] = retreat_pct < 40  # 退潮少=情绪活跃
        out["emotion_low"] = retreat_pct > 60   # 退潮多=情绪冰点
    # 3. 资金因子（抢筹+吸筹占比）
    ph = read_fund_phase() or {}
    grab = int(ph.get("抢筹", 0)) + int(ph.get("吸筹", 0))
    total_ph = sum(int(ph.get(k, 0)) for k in ["抢筹", "吸筹", "进场", "控盘", "观望"])
    if total_ph > 0:
        grab_pct = grab / total_ph * 100
        out["fund"] = f"资金行为抢筹+吸筹{grab_pct:.0f}%（{grab}/{total_ph}）"
        out["fund_high"] = grab_pct > 20
        out["fund_low"] = grab_pct < 8
    # 4. 背离/共振判定（黑石四组合）
    if out.get("fund_high") and out.get("emotion_low"):
        out["signals"].append("🔵 资金高+情绪低 = **聪明钱逆势布局**（机构在散户恐惧时吸筹）")
    if out.get("fund_low") and out.get("emotion_high"):
        out["signals"].append("🔴 资金低+情绪高 = **散户追高、主力出货**（诱多风险）")
    if out.get("mom_high") and out.get("emotion_low"):
        out["signals"].append("🟡 动量高+情绪低 = **无量空涨**（动能不可持续）")
    if out.get("mom_low") and out.get("fund_high"):
        out["signals"].append("🟢 动量低+资金高 = **底部蓄力**（方向选择在即）")
    if out.get("mom_high") and out.get("emotion_high") and out.get("fund_high"):
        out["signals"].append("✅ 动量+情绪+资金三高 = **多头共振**（趋势加速）")
    return out


def read_heshi_resonance():
    """读板块共振JSON（本地复算优先，黑石外部版降级），失败返回None。
    多副本时取数据日期最新的一份——防止 outputs/ 陈旧副本劫持（2026-10-14 修复）。"""
    return _ri_load(("outputs/板块共振_latest.json", "板块共振_latest.json",
                              "../outputs/板块共振_latest.json",
                              "outputs/黑石板块共振_latest.json", "../outputs/黑石板块共振_latest.json",
                              "/sandbox/workspace/github_bg/outputs/板块共振_latest.json"))


def read_market_width():
    """读市场宽度指标（market_width_latest.json），失败返回None"""
    return _ri_load(("market_width_latest.json", "outputs/market_width_latest.json", "../outputs/market_width_latest.json",
              "/sandbox/workspace/github_bg/outputs/market_width_latest.json"))


def read_ai_chokepoint_watch():
    """读宁静AI卡位观察清单（ai_chokepoint_watch_latest.json，盘后流水线产出），失败返回None"""
    return _ri_load(("ai_chokepoint_watch_latest.json", "outputs/ai_chokepoint_watch_latest.json",
              "../outputs/ai_chokepoint_watch_latest.json",
              "/sandbox/workspace/github_bg/ai_chokepoint_watch_latest.json",
              "/sandbox/workspace/github_bg/outputs/ai_chokepoint_watch_latest.json"))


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


def read_rsv_strength():
    """读RSV均相对强度（rsv_strength_latest.json，腰缠万贯144日），失败返回None"""
    return _ri_load(("rsv_strength_latest.json", "outputs/rsv_strength_latest.json", "../outputs/rsv_strength_latest.json",
              "/sandbox/workspace/github_bg/outputs/rsv_strength_latest.json"))


def read_monthly_macd():
    """读上证月线MACD监控（monthly_macd_latest.json，Seaborg方法论），失败返回None"""
    return _ri_load(("monthly_macd_latest.json", "outputs/monthly_macd_latest.json", "../outputs/monthly_macd_latest.json",
              "/sandbox/workspace/github_bg/outputs/monthly_macd_latest.json"))


def read_hot_emotion():
    """读热点情绪温度（hot_emotion_latest.json，连板梯队+情绪温度+退潮预警），失败返回None"""
    return _ri_load(("hot_emotion_latest.json", "outputs/hot_emotion_latest.json", "../outputs/hot_emotion_latest.json",
              "/sandbox/workspace/github_bg/outputs/hot_emotion_latest.json",
              "/sandbox/workspace/skills/盘前市场报告/scripts/outputs/hot_emotion_latest.json"))


def render_reversal_quality():
    """②.10 🔎 反弹质量三检查（2026-10-23 新增）

    动因：2026-10-23 盘前判「防守/不开新仓」，当日上证 +0.89%、创业板 +4.16% 普涨，
    事后核对发现是「指数涨、广度没改善」的窄幅超跌反抽（中军涨停 0 家、创新低 505 家）。
    本节点把「反弹质量」拆成 3 项可验证指标，避免以后只看指数涨跌下结论。

    回测依据（上证指数 1990-2026，8748 个交易日）：
      · 单日跌幅 ≤-1.2% / -1.5% / -2% 之后，T+1 胜率 55.4~55.8%（基线 52.6%），
        但 T+3 / T+5 均值超额为负（-0.06 ~ -0.37pct）→ 抢反弹「赢面略高、赚得少」；
      · 只有单日 ≤-3%（n=337）或「连 3 日累计 ≤-6%」（n=250）时，
        T+5 / T+10 才有正超额（+0.34 ~ +1.45pct）。
      → 结论：恐慌后抢反弹只适合小仓位试错，不是重仓信号；尾部越极端越有效。
    """
    L = ["\n### ②.10 🔎 反弹质量三检查（真反弹 vs 超跌反抽）\n"]
    try:
        xb = read_xihu_breadth() or {}
        xh = _ri_load(("xihu_breadth_history.json", "outputs/xihu_breadth_history.json",
                       "../outputs/xihu_breadth_history.json")) or {}
        hh = _ri_load(("hot_emotion_history.json", "outputs/hot_emotion_history.json",
                       "../outputs/hot_emotion_history.json")) or {}
        if not isinstance(xh, dict):
            xh = {}
        if not isinstance(hh, dict):
            hh = {}

        def _avg(hist, key, n=5, exclude=1):
            ks = sorted(k for k in hist if isinstance(hist.get(k), dict) and hist[k].get(key) is not None)
            if exclude:
                ks = ks[:-exclude]          # 排除最新一天（=昨日），用之前的做基准
            vals = [float(hist[k][key]) for k in ks[-n:]]
            return (sum(vals) / len(vals)) if vals else None

        date = xb.get("date") or ""
        zt = (hh.get(date) or {}).get("total")
        zt_avg = _avg(hh, "total")
        low = xb.get("new_low")
        low_avg = _avg(xh, "new_low")
        qsg = xb.get("qsg_pct")
        qsg_avg = _avg(xh, "qsg_pct")

        L.append("> 口径：昨日 vs 前 5 日均值。指数上涨但三项不改善 = 超跌反抽，不是趋势反转。")
        L.append("> 注：涨停家数取 hot_emotion 口径（与市场宽度口径不同，看趋势不看绝对值）。")
        L.append("")
        L.append("| 检查项 | 昨日 | 前5日均值 | 变化 | 判定 |")
        L.append("|---|---|---|---|---|")
        improve = 0
        for name, cur, avg, better in (("涨停家数", zt, zt_avg, "up"),
                                       ("创新低家数（越少越好）", low, low_avg, "down"),
                                       ("强势股占比 %", qsg, qsg_avg, "up")):
            if cur is None or avg in (None, 0):
                L.append("| %s | %s | %s | — | ⚪ 数据缺失 |" % (name, "—" if cur is None else cur, "—" if avg is None else round(avg, 1)))
                continue
            chg = (float(cur) - float(avg)) / abs(float(avg)) * 100
            good = (chg >= 5) if better == "up" else (chg <= -5)
            bad = (chg <= -5) if better == "up" else (chg >= 5)
            if good:
                improve += 1
                tag = "🟢 改善"
            elif bad:
                tag = "🔴 恶化"
            else:
                tag = "🟡 持平"
            L.append("| %s | %s | %s | %+.1f%% | %s |" % (name, cur, round(avg, 1), chg, tag))
        L.append("")
        if improve >= 2:
            L.append("- **结论：🟢 结构在改善**（%d/3 项改善）→ 反弹具备延续基础，可按体系仓位参与。" % improve)
        elif improve == 1:
            L.append("- **结论：🟡 仅部分改善**（1/3）→ 反弹偏弱，等第二项确认再加大仓位。")
        else:
            L.append("- **结论：🔴 指数反弹但广度未改善**（0/3）→ 典型超跌反抽，不宜追高；"
                     "若要做，只做低位放量、不追连板。")
        # ── ④ 情绪附带读数（2026-12-22 新增）：参数取自 2026-12-21 杨哥公开课可量化口径 ──
        # 炸板率 / 连板高度·梯队 / 晋级率 / 上涨占比 / 涨跌中位数 / 回头波>10%家数 —— 全部只做「旁证读数」，不参与上面 3 项判定。
        # 回测（全市场日线 2024-11~2026-12，498 交易日）：炸板率>50% 次日 −0.57% vs 其余 +0.06%（方向相反，n=18）；
        # 回头波>30 家 87 天 次日 +0.03% vs 其余 +0.03%（无差异）→ 二者无择时预测力，只能当「当日抛压刻度」。
        _rr = []
        try:
            _zb = _ri_load(("outputs/涨停明细_latest.json", "涨停明细_latest.json"))
            _lp = _ri_load(("涨停概念排行_latest.json", "outputs/涨停概念排行_latest.json"))
            _mw = _ri_load(("outputs/market_width_latest.json", "market_width_latest.json"))
            _emo = _ri_load(("情绪指标跟踪.json", "outputs/情绪指标跟踪.json"))
            _me = (_lp or {}).get("money_effect") or {} if isinstance(_lp, dict) else {}
            _mk = (_lp or {}).get("market") or {} if isinstance(_lp, dict) else {}
            if isinstance(_zb, dict):
                _nu = len(_zb.get("up") or []); _nz = len(_zb.get("zb") or [])
                if _nu + _nz:
                    _zr = round(_nz / (_nu + _nz) * 100, 1)
                    _t = "炸板率 **%s%%**（封板率 %s%%，涨停明细：涨停%d/炸板%d）" % (_zr, round(100 - _zr, 1), _nu, _nz)
                    if _me.get("explode_rate") is not None:
                        _t += "｜东财池 explode_rate %s%%" % _me.get("explode_rate")
                    _rr.append(_t)
            _td = _me.get("tier_dist") or {}
            _lb_last = ""
            if isinstance(_emo, dict) and _emo:
                _kq = sorted(k for k in _emo if isinstance(_emo.get(k), dict))[-1]
                _lb_last = (_emo.get(_kq) or {}).get("maxlb") or ""
            if _td or _lb_last:
                _tier = "·".join("%s%d" % (k, v) for k, v in _td.items() if v) if _td else "—"
                _rr.append("连板高度 **%s 板**｜梯队 %s｜首板晋级率 %s%% / 连板晋级率 %s%%"
                           % (_lb_last or "—", _tier, _mk.get("first_jinji_rate", "—"), _mk.get("lianban_jinji_rate", "—")))
            if isinstance(_mw, dict) and _mw:
                _m = "上涨 %s / 下跌 %s（占比 %s%%）" % (_mw.get("up"), _mw.get("down"), _mw.get("up_pct"))
                if _mw.get("median_chg") is not None:
                    _m += "｜涨跌中位数 %s%%" % _mw.get("median_chg")
                if _mw.get("tail10_cnt") is not None:
                    _m += "｜回头波>10%% %s 家" % _mw.get("tail10_cnt")
                _rr.append("全市场：" + _m)
        except Exception:
            pass
        if _rr:
            L.append("")
            L.append("**④ 情绪附带读数（不参与 3 项判定，仅旁证｜口径取自 2026-12-21 杨哥公开课可量化参数）**")
            for _x in _rr:
                L.append("- " + _x)
            L.append("- 读法：炸板率 >40% 或 连板高度 ≤3 板 → 情绪偏冷（与反弹质量互证）；")
            L.append("- ⚠️ 描述性读数，不作择时：实测炸板率>50% 次日 −0.57% vs +0.06%（反向，n=18）、回头波>30 家次日无差异（+0.03% vs +0.03%）。")
        L.append("- 📐 回测口径（上证 1990-2026）：单日跌 -1.2%~-2% 后次日胜率 55%~56%（基线 52.6%），"
                 "但 T+5 超额为负；只有单日 ≤-3% 或连 3 日累计 ≤-6%，T+5/T+10 才有 +0.34~+1.45pct 正超额。"
                 "→ 恐慌后抢反弹属小仓位试错，非重仓信号。")
    except Exception as e:
        L.append("> 生成失败(%s)" % e)
    return "\n".join(L) + "\n"


def read_bull_zone(today):
    """读 data/bull_markets.csv（曾星智六段牛市真值标签，2026-11-24 接入）
    返回 {'seq','start','end','months_in','tail','note'} / {'none':True,'last_end'} / None
    用途：报告「周期位置」一行；tail=True 表示处在牛市区间最后 3 个月，提示分批减仓。
    """
    for p in ("data/bull_markets.csv", "../data/bull_markets.csv"):
        try:
            txt = open(p, encoding="utf-8-sig").read().strip().splitlines()
        except Exception:
            continue
        if len(txt) < 2:
            continue
        rows = [l.split(",") for l in txt[1:] if l.count(",") >= 3]
        d = str(today)[:7]
        try:
            y, m = int(str(today)[:4]), int(str(today)[5:7])
        except Exception:
            return None
        for r in rows:
            if r[1] <= d <= r[2]:
                sy, sm = int(r[1][:4]), int(r[1][5:7])
                ey, em = int(r[2][:4]), int(r[2][5:7])
                return {"seq": r[0], "start": r[1], "end": r[2],
                        "months_in": (y - sy) * 12 + (m - sm) + 1,
                        "tail": (y * 12 + m) >= (ey * 12 + em - 2),
                        "note": r[6] if len(r) > 6 else ""}
        return {"none": True, "last_end": rows[-1][2] if rows else "—"}
    return None


_MG_CACHE = {}


def month_gain_of(code):
    """当月涨幅%（最新月线收盘 / 上月收盘 - 1）。用于「牛市后期大涨即减」提示。
    失败返回 None，不阻断报告。2026-11-24 接入。
    """
    c = str(code or "").strip()
    if not c:
        return None
    if c in _MG_CACHE:
        return _MG_CACHE[c]
    val = None
    try:
        rows = fetch_kline_table([c], "month", 3)
        if len(rows) >= 2:
            cur = float(rows[-1].get("last") or 0)
            prev = float(rows[-2].get("last") or 0)
            if prev > 0 and cur > 0:
                val = (cur / prev - 1) * 100
    except Exception:
        val = None
    _MG_CACHE[c] = val
    return val


def read_env():
    """读环境唯一化引擎（env_latest.json，第1层：5子分→温度→仓位总闸），失败返回None"""
    return _ri_load(("env_latest.json", "outputs/env_latest.json", "../outputs/env_latest.json",
              "/sandbox/workspace/github_bg/env_latest.json",
              "/sandbox/workspace/github_bg/outputs/env_latest.json"))


def render_ai_chokepoint():
    """
    ③.4 宁静卡位链观察（Serenity题材质地裁决·多池，缺数据返回None）
    展示: ①卡位分≥80的题材确认候选 ②有信号且有卡位背书的交集 ③relabel警告(bearish前期)
    """
    w = read_ai_chokepoint_watch()
    if not w or not w.get("rows"):
        return None
    rows = w["rows"]
    _pm = fetch_prices([r.get("code") for r in rows])
    L = []
    L.append("\n### ③.4 🔗 宁静卡位链观察（题材质地 · 盘后产出）")
    L.append("")
    # ① 卡位≥80
    top = [r for r in rows if (r.get("chokepoint") or 0) >= 80]
    if top:
        L.append("- ⭐ **题材确认候选**（卡位≥80）：" + " / ".join(r["name"] + "(" + str(r["chokepoint"]) + ") " + price_txt(r.get("code"), _pm) for r in top))
    # ② 有信号×卡位≥70 交集（资金共振+题材质地背书）
    hit = [r for r in rows if (r.get("four_dim_total") or 0) >= 4 and (r.get("chokepoint") or 0) >= 70]
    if hit:
        L.append("- 🎯 **卡位×信号交集**（四维≥4+卡位≥70）：" + " / ".join(r["name"] + "(卡位" + str(r["chokepoint"]) + "·四维" + str(r["four_dim_total"]) + ") " + price_txt(r.get("code"), _pm) for r in hit))
    # ③ relabel 警告（bearish前期：120日涨幅大=定价过半；阈值≥80%）
    rel = []
    for r in rows:
        c = r.get("chg120")
        if isinstance(c, str) and c.startswith("+"):
            try:
                v = float(c.rstrip("%").lstrip("+"))
            except Exception:
                v = 0
            if v >= 80 and (r.get("chokepoint") or 0) < 78:
                rel.append(r)
    if rel:
        L.append("- ⚠️ **relabel过半·追高警惕**（120日涨幅≥80%+卡位被摊薄）：" + " / ".join(r["name"] + "(" + str(r["chg120"]) + "·卡位" + str(r["chokepoint"]) + ") " + price_txt(r.get("code"), _pm) for r in rel[:6]))
    # ④ 证据弱标的（证据铁律提示）
    wk = [r for r in rows if r.get("evidence") in ("weak", "none")]
    if wk:
        L.append("- 🔻 **证据待核验**（无强/中证据·若进信号将降级）：" + " / ".join(r["name"] + "(" + str(r["evidence"]) + ") " + price_txt(r.get("code"), _pm) for r in wk))
    L.append(f"\n> 数据源：ai_chokepoint_watch_{w.get('date', '?')}（池内{len(rows)}只主板卡位链标的(多池)·卡位分=基础分+relabel自动衰减）；价格=最新行情价（**<15 元标红**）")
    return "\n".join(L)


def read_yitong_pool():
    """读一统天下建仓区股池JSON（盘后产出），失败返回None"""
    import glob
    cands = sorted(glob.glob("outputs/一统天下建仓区股池_*.json")
                   + glob.glob("一统天下建仓区股池_*.json")
                   + glob.glob("/sandbox/workspace/outputs/一统天下建仓区股池_*.json"))
    if not cands:
        return None
    return _ri_load(tuple(cands))


def render_yitong_rsv50():
    """③.5 一统天下·RSV50三线强度（建仓区×相对强度，缺数据返回None）"""
    d = read_yitong_pool()
    if not d or not d.get("results"):
        return None
    rs = d["results"]
    rev = [r for r in rs if r.get("reversal")]
    stg = [r for r in rs if r.get("strength")]
    dual = [r for r in rs if r.get("reversal") and r.get("strength")]
    if not stg and not rev:
        return None
    L = ["\n### ③.5 🏆 一统天下·RSV50三线强度（建仓区×相对强度·回测20日超额+5.87pct）"]
    L.append("")
    _pm = fetch_prices([r.get("code") for r in (dual + stg)])
    if dual:
        L.append("- 🔥 **月线反转 + RSV50 双共振**：" + " / ".join(
            f"{r['name']}({r['code'][2:]}) {price_txt(r.get('code'), _pm, r.get('close'))}" for r in dual))
    if stg:
        top = sorted(stg, key=lambda r: -r.get("stars", 0))[:8]
        L.append("- 📊 **建仓区 + RSV50三线强度**（个股50日>行业50日>大盘50日）：" + " / ".join(
            f"{r['name']}({r['code'][2:]}) {price_txt(r.get('code'), _pm, r.get('close'))}" for r in top))
    L.append(f"- 统计：建仓区{len(rs)}只 | RSV50强度{len(stg)}只 | 双共振{len(dual)}只")
    L.append("\n> 数据源：一统天下建仓区股池（yitong_screener·盘后产出）；价格=最新行情价（**<15 元标红**）")
    return "\n".join(L)


def read_xihu_rsv():
    """读西湖-RSV多周期相对强度（xihu_rsv_latest.json，全市场扫描），失败返回None"""
    return _ri_load(("xihu_rsv_latest.json", "outputs/xihu_rsv_latest.json",
              "../outputs/xihu_rsv_latest.json",
              "/sandbox/workspace/outputs/xihu_rsv_latest.json"))


def render_xihu_rsv():
    """③.5b 西湖-RSV 多周期相对强度（猛兽框架×西湖方法，全市场50/144/250，缺数据返回None）"""
    d = read_xihu_rsv()
    if not d or not d.get("top"):
        return None
    top = d["top"]
    res = [r for r in top if "三周期共振" in (r.get("resonance") or "")]
    strong = [r for r in top if (r.get("score") or 0) >= 85]
    L = ["\n### ③.5b 🏔️ 西湖-RSV 多周期相对强度（猛兽框架×西湖方法·全市场50/144/250）"]
    L.append("")
    if res:
        L.append("- 🔥 **三周期共振**（RSV50/144/250 均≥85）：" + " / ".join(
            f"{r['name']}({r['code'][2:]}) {price_txt(r.get('code'), None, r.get('close'))}" for r in res[:12]))
    show = strong[:15] if strong else top[:10]
    if show:
        L.append("- 📊 **较强标的**：" + " / ".join(
            f"{r['name']}(Score{r['score']}·{r.get('resonance', '')}) {price_txt(r.get('code'), None, r.get('close'))}" for r in show))
    L.append(f"- 统计：评分{d.get('total', 0)}只 | TOP榜{len(top)}只 | 三周期共振{len(res)}只")
    L.append(f"\n> 数据源：xihu_rsv_latest.json（{d.get('date', '?')} 盘后 xihu_rsv 全市场扫描）；价格=数据日收盘价（**<15 元标红**）")
    return "\n".join(L)


def render_ljsk(now=""):
    """量价时空四维检查清单（2026-08-12落地，源自OPPO笔记"量价时空"）
    量=市场宽度/涨停结构；价=现价vs200日成本线；时=上证月线级别；空=板块共振广度"""
    L = []
    ok_n = 0
    # 📊 量：宽度分 + 涨停家数
    mw = read_market_width()
    if mw and mw.get("score") is not None:
        sc, lv, zt = mw["score"], mw.get("level", ""), mw.get("limitup", 0)
        l_ok = sc >= 40 and (zt or 0) >= 20
        ok_n += l_ok
        L.append(f"- 📊 量：宽度{sc}{lv}·涨停{zt}家{'✅' if l_ok else '⚠️'}")
    else:
        L.append("- 📊 量：⚠️数据缺失")
    # 📈 价：现价 vs 200日成本线（cost_line）
    if mw and mw.get("cost_line"):
        cl = mw["cost_line"]
        p_ok = cl.get("ratio", -100) >= 0
        ok_n += p_ok
        L.append(f"- 📈 价：现价{cl.get('cur','?')} vs 成本线{cl.get('cost200','?')}（{cl.get('ratio','?')}% {cl.get('zone','')}）{'✅' if p_ok else '⚠️'}")
    else:
        L.append("- 📈 价：⚠️成本线缺失")
    # 🕐 时：上证月线 MA6/MA12 级别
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
    # 🗺️ 空：板块共振广度
    try:
        sr = read_heshi_resonance()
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


def read_market_style():
    """读市场风格轴（market_style_latest.json），失败返回None"""
    return _ri_load(("market_style_latest.json", "outputs/market_style_latest.json", "../outputs/market_style_latest.json",
              "/sandbox/workspace/github_bg/outputs/market_style_latest.json"))


def read_fund_phase():
    """读取昨日全盘量化报告的资金行为四态（panhou_lianghua.md 一.5章节）"""
    import glob
    for name in ["panhou_lianghua.md", "outputs/panhou_lianghua.md"]:
        if os.path.exists(name):
            txt = open(name, encoding="utf-8").read()
            ph = {}
            for ln in txt.splitlines():
                m = re.match(r"^\|\s*(抢筹|吸筹|进场|控盘|观望)\s*\|\s*(\d+)\s*\|", ln)
                if m and "资金行为" not in ln:
                    ph[m.group(1)] = m.group(2)
            return ph if ph else None
    return None


def main():
    # 支持 --date 参数（沙箱时钟比平台慢8小时，必须显式传平台日期，2026-08-12修复）
    today = datetime.now().strftime("%Y-%m-%d")
    if len(sys.argv) > 1:
        m = re.match(r"^(\d{4}-\d{2}-\d{2})$", sys.argv[1])
        if m:
            today = m.group(1)
    md, judgment = gen_report(today)
    fname = f"盘前市场报告_{today}.md"
    # 🤖 GLM 外围传导研判（若 outputs/glm_brief_{today}.md 存在则插入①外围末尾）
    try:
        _gf = f"outputs/glm_brief_{today}.md"
        if os.path.exists(_gf):
            _g = open(_gf, encoding="utf-8").read().strip()
            if "## ② 大盘定势" in md and "GLM 外围传导研判" not in md:
                md = md.replace("## ② 大盘定势", _g + "\n\n## ② 大盘定势", 1)
                print("[OK] GLM 研判已插入报告")
    except Exception as _e:
        print("[WARN] GLM 插入失败:", _e)
    with open(fname, "w", encoding="utf-8") as f:
        f.write(_hlmd(md))
    print(f"[OK] {fname} generated ({len(md)} chars)")
    
    # 导出结构化预判JSON（供复盘报告真实验证读取）
    judgment["date"] = today
    jname = f"premarket_judgment_{today}.json"
    with open(jname, "w", encoding="utf-8") as f:
        json.dump(judgment, f, ensure_ascii=False, indent=2)
    with open("premarket_judgment_latest.json", "w", encoding="utf-8") as f:
        json.dump(judgment, f, ensure_ascii=False, indent=2)
    print(f"[OK] {jname} + latest 导出（预判字段：{judgment['tone']} / {judgment['operation']}）")
    
    # 上传
    upload_ok = False
    for i in 1, 2, 3:
        r = subprocess.run(
            ["python3", "upload_ima.py", "--file", fname, "--name", fname],
            capture_output=True, text=True, timeout=60
        )
        if r.returncode == 0:
            upload_ok = True
            print("[OK] uploaded to IMA knowledge base")
            if r.stdout:
                print(r.stdout[-300:])
            break
        print(f"upload attempt {i} failed: rc={r.returncode}")
        if r.stderr:
            print("stderr:", r.stderr[-300:])
        time.sleep(10)
    
    if upload_ok:
        print("[OK] uploaded to IMA knowledge base")
    else:
        print("[WARN] upload failed, report saved locally")


def read_execution_cards():
    """读个股执行卡（execution_cards_latest.json，盘后 execution_card.py 产出），失败返回None"""
    return _ri_load(("execution_cards_latest.json", "outputs/execution_cards_latest.json",
              "../outputs/execution_cards_latest.json",
              "/sandbox/workspace/github_bg/outputs/execution_cards_latest.json",
              "/sandbox/workspace/outputs/execution_cards_latest.json"))


# ══════════ ②.7 环境切换决策表（用哪套·关哪套）══════════
# 数据来源：3,051 只主板股 × 1,700 日、241 万个信号观测，按 market_regime.py 精确口径
# （长期力量=月线 MA5/10/20/30+DIF；短期力量=日线同口径）分层的【20日超额收益】
# 每项 = {"熊/震荡/牛": (长期力量口径超额, 短期力量口径超额)}，单位 %
ENV_SWITCH = {
    # 值 = (长期口径日均超额%, 短期口径日均超额%, 长期显著性, 短期显著性)
    # 显著性: 1=5%显著正 / .5=10%显著正 / 0=不显著 / -.5=10%显著负 / -1=5%显著负
    # 数据: 3,120只全历史(1991~2026) 按日聚合 + Newey-West t(lag=20)；已剔除|20日收益|>300%及单日|涨跌|>60% 的数据异常
    "一统天下·乖离低买(跌破MA5>7%)": {"熊市": (9.98, 4.43, 1, 1), "震荡市": (5.71, 8.13, 1, 1), "牛市": (7.64, 11.53, 1, 1)},
    "S1 超跌(RSI<25)": {"熊市": (2.46, 0.66, 1, 0), "震荡市": (0.64, 1.08, 0, 0), "牛市": (-0.18, 2.23, 0, 1)},
    "RSV启动(RSV均<20拐头↑)": {"熊市": (2.13, 0.22, 1, 0), "震荡市": (1.3, 1.75, 1, 1), "牛市": (1.44, 2.38, 0, 1)},
    "一统天下·日周双共振": {"熊市": (1.92, -0.3, 1, 0), "震荡市": (0.16, 1.64, 0, 1), "牛市": (-0.23, 1.55, 0, 0)},
    "猛兽·RS_D低吸": {"熊市": (1.3, 0.57, 1, 0.5), "震荡市": (0.15, 0.13, 0, 0), "牛市": (0.14, 0.84, 0, 0.5)},
    "猛兽·Setup≥60(领先股档)": {"熊市": (-1.54, 1.48, -1, 0), "震荡市": (0.06, 1.2, 0, 0), "牛市": (4.2, 1.6, 1, 0)},
    "武威G1·双阴(※月信号少)": {"熊市": (-0.42, 0.71, 0, 0), "震荡市": (2.19, 2.94, 0, 0), "牛市": (0.9, -1.06, 0, 0)},
    "双弦·低价共振(≤10元)": {"熊市": (-0.44, 0.0, 0, 0), "震荡市": (0.35, -0.12, 0, 0), "牛市": (0.09, 0.23, 0, 0)},
    "2B买入(20日新低收回2%)": {"熊市": (0.35, -0.48, 0, -1), "震荡市": (-0.08, -0.19, 0, 0), "牛市": (-0.8, 0.18, -1, 0)},
    "猛兽·Setup≥55": {"熊市": (-2.35, -0.67, -1, 0), "震荡市": (-0.58, -0.71, 0, -0.5), "牛市": (0.19, -0.53, 0, 0)},
    "一统天下·日线建仓区": {"熊市": (-0.09, -0.64, 0, -1), "震荡市": (-0.73, -0.37, -1, 0), "牛市": (-0.75, -0.59, -1, 0)},
    "猛兽·Setup≥50(初选档)": {"熊市": (-2.37, -1.64, -1, -1), "震荡市": (-1.54, -1.9, -1, -1), "牛市": (-1.74, -1.92, -1, -1)},
    "猛兽·伏击线低吸": {"熊市": (-2.42, -1.78, -1, -1), "震荡市": (-1.28, -1.7, -1, -1), "牛市": (-1.49, -1.61, -1, -1)},
    "鱼身·均线回踩支撑": {"熊市": (-2.79, -1.49, -1, -1), "震荡市": (-1.06, -1.82, -1, -1), "牛市": (-1.4, -1.75, -1, -1)},
    "鱼身·箱体突破": {"熊市": (-3.28, -2.31, -1, -1), "震荡市": (-2.14, -2.66, -1, -1), "牛市": (-2.17, -2.45, -1, -1)},
    "123买入(突破次高+回踩)": {"熊市": (-2.23, -1.88, -1, -1), "震荡市": (-1.81, -2.2, -1, -1), "牛市": (-1.85, -1.72, -1, -1)},
}
ENV_BUCKET = {"强势向上": "牛市", "向上": "牛市", "纠缠": "震荡市", "向下": "熊市", "弱势向下": "熊市"}


def read_market_regime():
    """读 market_regime.py 产出（三级别力量判定），失败返回 None"""
    return _ri_load(("market_regime_latest.json", "outputs/market_regime_latest.json",
              "/sandbox/workspace/github_bg/market_regime_latest.json",
              "/sandbox/workspace/github_bg/outputs/market_regime_latest.json"))


def render_env_switch():
    """②.7 环境切换决策表：按当日长期/短期力量，给出每个信号"主用/可用/中性/关闭" """
    g = read_market_regime()
    if not g:
        return None
    lb = ENV_BUCKET.get((g.get("long") or {}).get("state", ""), "震荡市")
    sb = ENV_BUCKET.get((g.get("short") or {}).get("state", ""), "震荡市")
    L = ["\n### ②.7 🧭 环境切换决策表（今天用哪套 · 关掉哪套）\n",
         f"> 口径=`market_regime` 三级别力量（月线/周线/日线各5根线方向）："
         f"**长期力量(月线)** = {lb}（{(g.get('long') or {}).get('state', '—')}） · "
         f"**短期力量(日线)** = {sb}（{(g.get('short') or {}).get('state', '—')}） · "
         f"综合 **{g.get('verdict', '—')}**（{g.get('date', '')}）。"
         "超额=日均（信号组合20日收益 − 同日全样本20日收益）。"
         "**数据：3,120只沪深主板全历史(1991~2026) + 按日聚合 + Newey-West t(lag=20)**；"
         "✅主用 = 两口径均值≥2% 且 双双5%显著。⚠️数值为「日均超额」，受右尾影响偏大，中位约为其 1/3。\n"]
    rows = []
    for nm, m in ENV_SWITCH.items():
        v = m.get(lb, m["震荡市"])
        lv, sv, lsign, ssign = v[0], v[1], v[2], v[3]
        avg = (lv + sv) / 2
        sig_pos = sum(1 for x in (lsign, ssign) if x >= .5)
        sig_neg = sum(1 for x in (lsign, ssign) if x <= -.5)
        if lv > 0 and sv > 0:
            tag = ("✅ 主用" if (avg >= 2.0 and sig_pos >= 2)
                   else ("🟡 可用" if sig_pos >= 1 else "➖ 中性（正·不显著）"))
        elif lv < 0 and sv < 0:
            tag = "⛔ 关闭" if sig_neg >= 1 else "➖ 中性（弱负）"
        else:
            tag = "➖ 中性"
        rows.append((tag, nm, lv, sv, avg))
    _o = lambda t: 3 if t.startswith("✅") else (2 if t.startswith("🟡") else (0 if t.startswith("⛔") else 1))
    rows.sort(key=lambda r: (-_o(r[0]), -r[4]))
    act = [r for r in rows if r[0].startswith("✅") or r[0].startswith("🟡")]
    neu = [r for r in rows if r[0].startswith("➖")]
    off = [r for r in rows if r[0].startswith("⛔")]
    short = lambda nm: nm.split("(")[0]
    L.append("| 判定 | 工具 | 长期口径超额 | 短期口径超额 |")
    L.append("|---|---|---|---|")
    if act:
        for tag, nm, lv, sv, _ in act:
            L.append(f"| {tag} | {nm} | {lv:+.2f}% | {sv:+.2f}% |")
    else:
        L.append("| — | *今日无 ✅主用/🟡可用 项* | — | — |")
    if neu:
        L.append("")
        L.append(f"- ➖ **中性**（长期/短期两口径一正一负 · {len(neu)}项）："
                 + " ｜ ".join(f"{short(r[1])}（{r[2]:+.2f}/{r[3]:+.2f}）" for r in neu))
    if off:
        L.append(f"- ⛔ **关闭**（两口径均为负 · {len(off)}项）：" + "、".join(short(r[1]) for r in off))
    main = [short(r[1]) for r in act if r[0].startswith("✅")]
    ok = [short(r[1]) for r in act if r[0].startswith("🟡")]
    L.append("")
    L.append(f"- **今日执行**：主用 → {'、'.join(main) if main else '无'}；"
             f"{'可用 → ' + '、'.join(ok) + '；' if ok else ''}"
             f"{'关闭 → ' + '、'.join(short(r[1]) for r in off[:3]) + (f' 等{len(off)}项' if len(off) > 3 else '') if off else '无必须关闭项'}")
    L.append("- 说明：口径来自 `rsv_strength.py`/`scan_123_2b.py`/`wuwei_scan_month.py`/"
             "`fish_body_enhanced.py`/`beast_screener.py` 原始逻辑）。"
             "⚠️ 20年检验：**一统·乖离低买 6/6 环境全部5%显著正**（最强；注：2026-12-15 近2.8年复算未复现，按日t=-7.4）｜RSV启动 4/6｜S1超跌 2/6｜"
             "一统·日周双共振 2/6｜猛兽RS_D 1/6；**鱼身·均线回踩/箱体突破、猛兽·伏击线、猛兽Setup≥50、123买入 "
             "在全部6环境显著为负**（t≈-4~-10）。数值为日均超额，受右尾影响偏大（中位约为其1/3）。"
             "详见技能《板块个股入牛时点》第九节。\n")
    return "\n".join(L)


NB_PLAYBOOK = {
    "牛市": ("🔥 牛市系统：**龙头突破**",
             "热点板块的**龙头股**做突破；今买明卖、只做刚突破且涨势最强的那一段；不追已涨高的。",
             "龙头/涨停概念排行(limitup_concept_rank)、猛兽体系(趋势)、强势体系(突破)"),
    "熊市": ("❄️ 熊市系统：**题材炒作**",
             "长期底部启动 + **日线涨停突破** + 热点题材；放弃高位龙头，做投机（吃连板）。",
             "首板/题材、武威量价、双弦(低吸/共振)、一统·乖离低买"),
    "震荡市": ("⚖️ 震荡市：**降仓·择优**",
             "两套均无绝对优势：控制仓位、只做最强分支；偏防守（低吸/抗跌）。",
             "一统·乖离低买(6/6环境显著)、RSV相对强度、双弦共振"),
}


def render_niuxiong_playbook():
    """②.8 曾星智『牛熊双系统』打法风格开关（2026-09-30 落地，源自公众号《2年短线总结》）"""
    g = read_market_regime()
    if not g:
        return None
    lb = ENV_BUCKET.get((g.get("long") or {}).get("state", ""), "震荡市")
    sb = ENV_BUCKET.get((g.get("short") or {}).get("state", ""), "震荡市")
    style = g.get("verdict", "震荡市") if g.get("verdict") in NB_PLAYBOOK else "震荡市"
    head, core, use = NB_PLAYBOOK.get(style, NB_PLAYBOOK["震荡市"])
    L = ["\n### ②.8 🀄 牛熊双系统·打法风格开关（曾星智）\n",
         f"> 源自曾星智《2年短线总结：牛市做龙头突破，熊市做题材炒作》(2026-09-29)。"
         f"口径=`market_regime`：长期力量(月线)=**{lb}** · 短期力量(日线)=**{sb}** · 综合 **{g.get('verdict', '—')}**（{g.get('date', '')}）。\n",
         f"- **今日打法**：{head}",
         f"  - 核心：{core}",
         f"  - 优先工具：{use}",
         "- **每日自问**：现在是牛市还是熊市？上涨还是调整？→ 再决定用哪套系统。",
         "- ⚠️ 定性经验（个人实盘叙事，非统计结论）；具体执行仍以 ②.7 环境切换表与个股信号为准。\n"]
    return "\n".join(L)


STRONG_KW = ("Setup≥60", "RSV启动", "123买入", "箱体突破", "日周双共振")
WEAK_KW = ("乖离低买", "超跌", "RS_D低吸", "低价共振", "2B买入", "均线回踩", "双阴", "伏击线", "建仓区")


def _env_tag(m, lb):
    """与 ②.7 同口径：按长期力量桶给出 主用/可用/中性/关闭"""
    v = m.get(lb, m["震荡市"])
    lv, sv, lsign, ssign = v[0], v[1], v[2], v[3]
    avg = (lv + sv) / 2
    sig_pos = sum(1 for x in (lsign, ssign) if x >= .5)
    sig_neg = sum(1 for x in (lsign, ssign) if x <= -.5)
    if lv > 0 and sv > 0:
        return ("主用" if (avg >= 2.0 and sig_pos >= 2) else ("可用" if sig_pos >= 1 else "中性")), lv, sv
    if lv < 0 and sv < 0:
        return ("关闭" if sig_neg >= 1 else "中性"), lv, sv
    return "中性", lv, sv


def render_env_cross_check():
    """②.9 ②.7(环境切换=用哪些工具) × ②.8(打法风格) 一致性校验"""
    g = read_market_regime()
    if not g:
        return None
    lb = ENV_BUCKET.get((g.get("long") or {}).get("state", ""), "震荡市")
    style = g.get("verdict", "震荡市") if g.get("verdict") in NB_PLAYBOOK else "震荡市"
    active, closed = [], []
    for nm, m in ENV_SWITCH.items():
        tag, _lv, _sv = _env_tag(m, lb)
        if tag in ("主用", "可用"):
            active.append((nm, tag))
        elif tag == "关闭":
            closed.append(nm)
    strong_act = [nm for nm, _ in active if any(k in nm for k in STRONG_KW)]
    weak_act = [nm for nm, _ in active if any(k in nm for k in WEAK_KW)]
    expected = "龙头/突破类" if style == "牛市" else ("低吸/题材类" if style == "熊市" else "任一（震荡市不强制）")
    if style == "牛市":
        ok = bool(strong_act)
    elif style == "熊市":
        ok = bool(weak_act)
    else:
        ok = True
    conc = ("✅ **一致** —— ②.7 的活跃工具与 ②.8 打法方向吻合。"
            if ok else
            "⚠️ **分歧** —— ②.8 指向「" + expected + "」，但 ②.7 未见对应方向的活跃工具（或反而活跃了对立方向），**以 ②.7（20年统计口径）为准**。")
    L = ["\n### ②.9 🔗 ②.7 × ②.8 一致性校验\n",
         f"> 校验「②.7 环境切换（用哪些工具）」与「②.8 打法风格（{style}系统）」是否自洽。"
         f"口径：按长期力量桶(月线/**{lb}**)重算 ②.7 标签。\n",
         f"- ②.8 打法：**{style}系统** → 理论上应主用 **{expected}** 工具。",
         f"- ②.7 主用/可用（{len(active)}项）：{('、'.join(nm for nm, _ in active)) if active else '无'}",
         f"- ②.7 关闭（{len(closed)}项）：{('、'.join(closed)) if closed else '无'}",
         f"- **结论**：{conc}",
         "- 说明：②.8 为个人实盘定性经验，②.7 为 3,120 只全历史统计口径；两者冲突时**以 ②.7 为准**。\n"]
    return "\n".join(L)


def read_hot_concepts():
    """读盘后《涨停概念排行》产出（涨停归类→热点概念→龙头）"""
    return _ri_load(("涨停概念排行_latest.json", "outputs/涨停概念排行_latest.json",
                "/sandbox/workspace/github_bg/涨停概念排行_latest.json",
                "/sandbox/workspace/github_bg/outputs/涨停概念排行_latest.json"))


def render_hot_concepts():
    """②.8b 熊市热点概念龙头表（曾星智：涨停归类→热点→龙头；源自盘后《涨停概念排行》，仅熊市附）"""
    g = read_market_regime()
    if not g:
        return None
    style = g.get("verdict", "震荡市") if g.get("verdict") in NB_PLAYBOOK else "震荡市"
    if style != "熊市":
        return None
    j = read_hot_concepts()
    if not j or not j.get("concept_rank"):
        return None
    lmap = {l.get("concept"): l for l in j.get("leaders", [])}
    mk = j.get("market", {}) or {}
    L = ["\n### ②.8b 🔥 今日热点概念龙头表（曾星智：涨停归类 → 热点 → 龙头）\n",
         f"> 数据日 {j.get('date', '')} ｜ 涨停 {j.get('limitup_total', '?')}(非ST) ｜ 连板 {j.get('lianban_total', '?')} ｜ "
         f"首板 {j.get('first_total', '?')} ｜ 情绪：{mk.get('mood', '—')}"
         f"（连板晋级 {mk.get('lianban_jinji_rate', '?')}% / 首板晋级 {mk.get('first_jinji_rate', '?')}%）"
         " ｜ 源自盘后《涨停概念排行》。\n",
         "| 级别 | 热点概念 | 涨停 | 连板 | 晋级率 | 龙头 | 龙头现价 | 板数 | 龙头分 | 主力净流入(万) |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    _rows = j["concept_rank"][:8]
    _pm = fetch_prices([(lmap.get(c.get("concept")) or {}).get("code") for c in _rows])
    for c in _rows:
        l = lmap.get(c.get("concept"), {})
        fund = l.get("fund_net")
        fund_s = f"{fund / 10000:+.0f}" if isinstance(fund, (int, float)) else "—"
        jj = c.get("jinji_rate")
        jj_s = f"{jj:.0f}%" if isinstance(jj, (int, float)) else "—"
        _lt = price_txt(l.get("code"), _pm) if l.get("code") else "—"
        L.append(f"| {c.get('grade', '')} | {c.get('concept', '')} | {c.get('n', '')} | {c.get('lb', '')} | {jj_s} | "
                 f"{l.get('leader', '—')} | {_lt} | {l.get('lianban', '')} | {l.get('score', '')} | {fund_s} |")
    L.append("")
    L.append("- 说明：龙头现价=最新行情价，**<15 元标红加粗**。熊市用「题材炒作」打法，本表给出当日**热点概念及其龙头**（六维打分：启动/弹性/封单/带动/辨识/资金）；"
             "执行需结合**退潮判断与止损**。完整名单见盘后《涨停概念排行》。\n")
    return "\n".join(L)


def read_guaili():
    """读一统天下·乖离低买扫描产物（盘后产出）"""
    return _ri_load(("乖离低买_latest.json", "outputs/乖离低买_latest.json",
                "/sandbox/workspace/github_bg/乖离低买_latest.json",
                "/sandbox/workspace/github_bg/outputs/乖离低买_latest.json"))


def render_guaili():
    """③.6 一统天下·乖离低买（20年验证唯一 6/6 环境全显著正的信号）"""
    d = read_guaili()
    if not d or not d.get("hits"):
        return None
    hs = d["hits"]
    L = ["\n### ③.6 🎯 一统天下·乖离低买（跌破MA5>7% · 全历史6/6环境显著正，⚠️近2.8年未复现）\n",
         f"> {d.get('date', '')} 盘后扫描 ｜ 命中 **{len(hs)}** 只 ｜ 原口径(全历史) 中位超额 +2.56%/20日 · 胜率 59%"
         f" ｜ ⚠️ 近2.8年复算：中位超额 -1.78% / 超额胜率 43.5% / 按日t=-7.4（未复现，仅观察）\n"]
    top = hs[:10]
    L.append("- **乖离最深 10 只**：" + " ｜ ".join(
        f"{h['name']}({h['code'][2:]}) {price_txt(h.get('code'), None, h.get('close'))} {h['bias']}%" for h in top))
    L.append(f"- 说明：急跌乖离低吸信号，须配合 **2×ATR 止损**；价格=数据日收盘价（**<15 元标红**）；完整名单见盘后《乖离低买》报告。")
    return "\n".join(L)


LOW_PRICE_TH = 15.0   # 低价标红阈值（2026-11-20 由 10 元提到 15 元，覆盖报告内全部价位）


def hl_price(v, digits=None):
    """低价高亮：价格 <15 元 → 红色加粗（Markdown 内联 HTML）
    2026-11-20：阈值 10 → 15；digits=None 时保留原文本小数位（避免 9.5 被写成 9.50）
    """
    raw = str(v).strip()
    try:
        p = float(raw)
    except (TypeError, ValueError):
        return str(v)
    if digits is None:
        digits = len(raw.split(".")[1]) if "." in raw else 2
    s = f"{p:.{digits}f}"
    if p < LOW_PRICE_TH:
        return f'🔴**{s}**'   # 2026-12-15：KB 不渲染 HTML span，改 emoji+粗体
    return s


_PRICE_BRACKET = re.compile(r"\((\d+(?:\.\d+)?)\)")


def hl_price_in_text(s):
    """把文本中括号内的价格按 <15 元高亮（如 回踩MA10(4.38)不破 / 放量突破前高(9.50)）"""
    if s is None:
        return ""
    return _PRICE_BRACKET.sub(lambda m: "(" + hl_price(m.group(1)) + ")", str(s))


def _to_qt(code):
    """任意代码写法 → 腾讯行情代码（sh600519 / sz000725 / bj430047）"""
    s = str(code or "").strip().lower()
    if s[:2] in ("sh", "sz", "bj"):
        return s
    d = re.sub(r"\D", "", s)
    if not d:
        return ""
    d = d[-6:]
    if d[0] in "569":
        return "sh" + d
    if d[0] in "48":
        return "bj" + d
    return "sz" + d


def _c6(code):
    return re.sub(r"\D", "", str(code or ""))[-6:]


_PRICE_CACHE = {}


def fetch_prices(codes, chunk=60):
    """腾讯 qt.gtimg.cn 批量现价 → {6位代码: 价格}；失败静默返回 {}（不阻断报告）"""
    want = []
    for c in codes or []:
        q = _to_qt(c)
        if q and q not in want:
            want.append(q)
    out = {}
    for i in range(0, len(want), chunk):
        part = want[i:i + chunk]
        need = [q for q in part if _c6(q) not in _PRICE_CACHE]
        if not need:
            continue
        try:
            req = urllib.request.Request(
                "https://qt.gtimg.cn/q=" + ",".join(need),
                headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"})
            raw = urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore")
        except Exception:
            continue
        for ln in raw.split(";"):
            if "=" not in ln or '"' not in ln:
                continue
            key = ln.split("=", 1)[0].strip()
            if key.startswith("v_"):
                key = key[2:]
            f = ln.split('"')[1].split("~")
            if len(f) > 3:
                try:
                    p = float(f[3])
                except ValueError:
                    continue
                if p > 0:
                    _PRICE_CACHE[_c6(key)] = p
    for q in want:
        p = _PRICE_CACHE.get(_c6(q))
        if p is not None:
            out[_c6(q)] = p
    return out


def price_txt(code, pmap=None, fallback=None):
    """价格文本：实时快照优先，其次数据源自带 close；<15 元标红，缺失显示 —"""
    p = (pmap or {}).get(_c6(code))
    if p is None:
        p = _PRICE_CACHE.get(_c6(code))
    if p is None and fallback not in (None, "", 0):
        p = fallback
    if p in (None, "", 0):
        return "—"
    return hl_price(p)


def render_execution_cards():
    """④.1 个股执行卡紧凑渲染 v1.1
    改动：① 🆕 新上卡标记 ② summary 内联进卡片行（修复"孤立半截行"） ③ 持仓/新增候选/延续候选 分组
    """
    d = read_execution_cards()
    if not d or not d.get("cards"):
        return ""
    cards = d["cards"]
    total = d.get("total_capital", 1000000)
    L = ["\n### ④.1 个股执行卡（卷钱机器·周期级联）\n",
         f"> {d.get('date', '')} 盘后 execution_card 输出 · 基准{total/10000:.0f}万："
         "①月/周上级门禁 ②2×ATR止损·盈亏比≥2·单票≤30% ③5:3:2分批。"
         "🆕 = 首次上卡（含当日信号仲裁 ★ 及以上候选）。"
         "💰 全报告所有个股价格 **<15 元标红加粗**（本卡含现价/止损/目标/触发价）。\n"]

    def line(c):
        tag = "🆕 " if c.get("is_new") else ""
        nm = f"{c['name']}({c['code']})"
        if c.get("signal"):
            nm += f"·{c['signal']}"
        v = c.get("verdict", "?")
        if c.get("action"):
            return [f"- {tag}{v} **{nm}**：{hl_price_in_text(c['action'])}"]
        up = c.get("upper", {})
        b = c.get("budget", {})
        parts = []
        for x in c.get("batches", []):
            tr = x.get("trigger", "")
            if tr.startswith("信号确认位附近(≈"):
                tr = "≈" + tr.split("(≈")[1].rstrip(")")
            if tr.startswith("≈"):          # 现价（B1 参考价）<15 元 → 红色加粗
                tr = "≈" + hl_price(tr[1:])
            else:                            # B2/B3 触发价（括号内价格）<15 元 → 红色加粗
                tr = hl_price_in_text(tr)
            parts.append(f"{x['batch']} {x.get('pct')}%@{tr}")
        _stop = hl_price(b.get("stop")) if b.get("stop") not in (None, "") else "—"
        _tgt = hl_price(b.get("target")) if b.get("target") not in (None, "") else "—"
        out = [f"- {tag}{v} **{nm}**：月{up.get('month_trend')}({up.get('month_gate')})/"
               f"周{up.get('week_trend')}({up.get('week_gate')}) | 止损{_stop} "
               f"目标{_tgt} 盈亏比{b.get('rr')} | " + " → ".join(parts)]
        if c.get("summary"):
            out.append(f"  ↳ {c['summary']}")
        if (c.get("signal") or "").startswith("持仓"):
            _mg = month_gain_of(c.get("code"))
            if _mg is not None and _mg >= 25:
                _bz = read_bull_zone(d.get("date") or "")
                _tail = bool(_bz and not _bz.get("none") and _bz.get("tail"))
                _tip = "牛市末段·优先减仓" if _tail else "快速上涨·注意兑现"
                out.append(f"  ↳ ⚠️ 本月已涨 {_mg:+.0f}%（{_tip}：可减 1/3）")
        return out

    holds = [c for c in cards if (c.get("signal") or "").startswith("持仓")]
    cands = [c for c in cards if c not in holds]
    if holds:
        L.append("**持仓卡**")
        for c in holds:
            L.extend(line(c))
    newc = [c for c in cands if c.get("is_new")]
    if newc:
        L.append("")
        L.append(f"**🆕 今日新上卡候选（{len(newc)}只）**")
        for c in newc:
            L.extend(line(c))
    oldc = [c for c in cands if not c.get("is_new")]
    if oldc:
        L.append("")
        L.append(f"**延续候选（{len(oldc)}只）**")
        for c in oldc:
            L.extend(line(c))
    L.append("")
    return "\n".join(L)


def read_baoming():
    """读保命四法体检结果（quant_scripts/baoming_rules.py 产出，outputs/保命四法_latest.json）"""
    try:
        return _ri_load(("outputs/保命四法_latest.json", "保命四法_latest.json"))
    except Exception:
        return None


def render_baoming():
    """④.2 🛡️ 保命四法 · 持仓纪律（R1 跌停清/距成本−10% · R2 移动止盈 · R3 观察 · R4 情绪）"""
    d = read_baoming()
    if not d or not d.get("rows"):
        return ""
    rows = d["rows"]
    L = ["\n### ④.2 🛡️ 保命四法 · 持仓纪律（跌停清 / 移动止盈 / 成本线铁律）\n",
         f"> 数据日 {d.get('date', '')} · **R1** 跌停无条件清（实测跌停后5日超额 −4.21%, t=−11.5）· "
         "**R2** 曾涨 20/50/70% 后回撤 10/20/30% 即止盈（实测卖出后20日中位 −3.65%）· "
         "**R3** 观察（破MA20/MACD死叉，只提示不硬止损）\n"]
    for r in rows:
        px = r.get("close")
        body = f"- {r.get('verdict', '')} **{r.get('name', '')}({r['code']})**：收盘 " \
               f"{hl_price(px) if px is not None else '—'}"
        if r.get("ret") is not None:
            body += f"｜距成本 {r['ret']:+.1f}%｜回撤 {r['dd']:+.1f}%"
        L.append(body)
        for x in (r.get("reasons") or [])[:3]:
            L.append(f"  ↳ {x}")
    for w in (d.get("warns") or [])[:2]:
        L.append(f"- ⚠️ {w}")
    L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    main()
