#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""limitup_concept_rank.py —— 热板作战面板 v4.3（2026-10-11）

灵感来源：
  ① 曾星智《中秋快乐及短线核心方法》(2026-09-25)：汇总涨停 → 按概念归类 → 涨停家数最多者=热点。
  ② 《热板选龙头、先锋、中军战法》(指标乐园, 2026-09-27)：
       模块一 板块热度筛选（分级）→ 模块二 龙头先锋识别（五步法）→ 模块三 中军配置。
       主线：涨停≥8家 + 梯队完整 + 晋级率≥35% / 支线：3-7家 + 20-35% / 一日游：≤2家 或 <20%
       龙头五步法：启动最早 / 涨幅最大 / 封单最强(封单/流通≥5%) / 带动性强 / 辨识度最高
       中军：板块内市值前3、沿5/10日线慢涨、少连板、调整抗跌（趋势压舱石）。
  ③ 曾星智「短线备选池·晋级率」二期：晋级率=次日继续涨停比例，作情绪温度计。
  ④ 曾星智《中秋快乐及短线核心方法》第③步「看新闻/收盘点评修正概念」→ 由 GLM 新闻面校验落地。
  ⑤ 曾星智《连板妖股的第一特征》(2026-10-07)：第一特征=「属不属于最近的热点概念」
       → GLM「概念催化链（催化事件→逻辑→持续性→验证点）+ 蹭概念真实性校验」落地。
  ⑥ 曾星智《养成每天判断"热点概念"和"龙头"的习惯》(2026-10-11)：短线能力=判断热点概念+龙头，
       7 步日常流程 → 新增「🎯 今日备选热点概念（2-4 个）」小节（第④步：收敛备选概念）
       + 龙头评分并入「长期力量」维（第⑤步：龙头判据之一「底部长期力量」= 月线5力，与入牛体系同源）
       + 备选龙头「分时走势」校验（第⑤步：分时走势）+「📅 事件前瞻」（第⑥步：结合时间节点）。
  ⑦ 曾星智《悟道01：短线行情的本质是什么》(2026-10-19)：短线行情分三类
       （第1类大盘普涨/第2类行业级/第3类概念炒作），环境决定推动力、推动力决定形态、形态决定有效手法
       → 新增「🧭 行情类型」判定小节 + 策略侧重建议（本脚本的定位：第2/3类环境中做概念龙头）。

版本演进：
  v1 (2026-09-25) 涨停家数 / 连板家数排行
  v2 (2026-09-27) ★概念晋级率 ★板块三级分档 ★梯队指标 ★市场情绪刻度 ★数据日期自适应
  v3 (2026-09-27) ★龙头榜·五步法（接东财涨停池，量化封单/首封时间/带动性/弹性/辨识）
                  ★中军榜（板块内成交额前列 + 非涨停 + 沿MA5/MA10 + 近10日回撤）
  v4 (2026-09-29) ★龙头评分纳入「首板/二板资金流向」（westock asfund 主力净流入，权重20）
                  ★新增「🧠 新闻面校验（GLM）」章节（曾星智第③步：概念新闻面修正）
  v4.1 (2026-10-08) ★GLM 章节升级为「概念催化链 + 蹭概念校验」（曾星智《连板妖股的第一特征》）
                    ★入参新增当日涨停明细 + 近期要闻（新浪7x24）作为事实锚，降低幻觉
  v4.2 (2026-10-11) ★新增「🎯 今日备选热点概念（2-4 个）」小节（曾星智《养成每天判断热点概念和龙头的习惯》第④步）
  v4.3 (2026-10-11) ★龙头评分六维→七维：新增「长期力量」维（月线5力·曾星智「底部长期力量」，15 分）
                    ★新增 --no-long；权重重分配 启动15/弹性12/封单17/带动12/辨识9/资金20/长期15
  v4.4 (2026-10-11) ★备选热点概念新增「分时走势」列（westock minute，曾星智第⑤步）
                    ★新增「📅 事件前瞻（未来1-2周）」小节（westock calendar）+ 注入 GLM 提示（第⑥步）
                    ★新增 --no-minute / --no-calendar
  v4.5 (2026-10-11) ★分时走势扩展至「龙头榜」全部龙头（minute_cache 共享，免重复取数）
                    ★新增「📑 龙头财报披露日（事件风险预警）」小节（westock reserve，随 --no-calendar 关闭）
  v4.6 (2026-10-20) ★新增「🧭 行情类型」小节（曾星智《悟道01》三类短线行情）
                    ★判据=指数三力(MA250/MA60/MA20 方向)+全市场上涨广度+涨停结构+行业集中度
                    ★判定结果入报告/JSON/情绪跟踪.json；★新增 --no-regime

数据源：all_mainboard.csv + westock 日线 + westock asfund 资金 + outputs/sector_component_em.json + 东财涨停池(push2ex)。
口径提示：概念来自东财板块成分（一票多概念会放大家数）；市值接口在沙箱不可用，
  故"中军"以**成交额**近似市值/流动性（与仓库 longtou.py 现行中军口径一致）。

用法：
  python3 quant_scripts/limitup_concept_rank.py [--days 20] [--top 20] [--date YYYY-MM-DD]
         [--main-zt 8] [--main-jj 35] [--sub-jj 20] [--max-stocks N] [--outdir DIR]
         [--no-fund] [--no-glm] [--no-long] [--no-minute] [--no-calendar] [--no-regime]
"""
import os, re, sys, csv, json, time, shutil, argparse, subprocess, urllib.request
from datetime import datetime, timezone, timedelta
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

BJ = timezone(timedelta(hours=8))
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 仓库根
_BIN = shutil.which("westock-data-skillhub")
WESTOCK = [_BIN] if _BIN else ["npx", "-y", "westock-data-skillhub@1.0.3"]  # 免 npx：命中全局 bin 则直调
LIMIT_UP = 9.8          # 主板涨停阈值（含四舍五入误差）
CHUNK = 40
WORKERS = 4
# 情绪刻度阈值（参考 xzz_shortlist 二期：首板晋级率 13%~18% 为常态带）
JJ_HOT = 22.0
JJ_COLD = 13.0
# 东财涨停池（含 fbt首封时间 / fund封单 / ltsz流通市值 / zbc炸板 / zttj涨停统计）
ZT_URL = ("https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
          "&dpt=wz.ztzt&Pageindex=0&pagesize=500&sort=fbt%3Aasc&date={d}")
UA = {"User-Agent": "Mozilla/5.0"}


try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:  # 独立运行时降级（不影响报告）
    def _hlmd(s, *a, **k):
        return s


def cli(args, timeout=180):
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
    for _ in range(3):
        try:
            r = subprocess.run(WESTOCK + args, capture_output=True, text=True, timeout=timeout)
            out = r.stdout or ""
            if out.strip() and "执行失败" not in out:
                return out
        except Exception:
            pass
        time.sleep(2)
    return ""


def parse_batch(txt):
    """批量 kline 长表 → {symbol: [(date,open,close,high,low,vol,amount), ...]}（升序）"""
    out = defaultdict(list)
    header = None
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        p = [q.strip() for q in s.strip("|").split("|")]
        if "date" in p:
            header = p
            continue
        if not header or "---" in p[0] or "symbol" not in header:
            continue
        try:
            sym = p[0]
            if not re.match(r"^(sh|sz)\d{6}$", sym):
                continue
            g = lambda c: float(p[header.index(c)])
            out[sym].append((p[header.index("date")], g("open"), g("last"),
                             g("high"), g("low"), g("volume"), g("amount")))
        except Exception:
            pass
    for k in out:
        out[k].sort()
    return out


def fetch_kline_tuples(codes, period, limit, fq="qfq"):
    """2026-10-14：委托统一取数层 fetch.kline（批量/重试/免npx/缺口兜底统一收口）。
    → {sym: [(date,open,close,high,low,volume,amount), ...] 升序}（与 parse_batch 同结构）。"""
    sys.path.insert(0, BASE)
    try:
        from fetch import kline as _fk
        raw = _fk(list(codes), period=period, limit=limit, fq=fq)
        return {c: [(b["date"], b["open"], b["close"], b["high"], b["low"],
                     b.get("volume"), b.get("amount")) for b in bars]
                for c, bars in raw.items()}
    except Exception:
        return {}

def fetch_all(codes, days):
    """2026-10-14：取数委托统一取数层 fetch.kline（qfq）。"""
    return fetch_kline_tuples(codes, "day", days, fq="qfq")


def load_sector():
    for p in (os.path.join(BASE, "outputs/sector_component_em.json"),
              os.path.join(BASE, "sector_component_em.json")):
        if os.path.exists(p):
            try:
                d = json.load(open(p, encoding="utf-8"))
                return (d.get("code_sector", {}), d.get("code_name", {}),
                        d.get("sectors", {}), d.get("date", ""))
            except Exception:
                continue
    return {}, {}, {}, ""


def fetch_ztpool(d8):
    """东财涨停池 → (实际数据日 qdate, {6位代码: {...}})；失败返回 (None, {})（优雅降级）
    2026-10-15：优先统一取数层 fetch.ext_em_ztpool，失败回退本地。"""
    data = None
    try:
        _d = os.path.dirname(os.path.abspath(__file__))       # quant_scripts
        if _d not in sys.path:
            sys.path.insert(0, _d)
        from fetch import ext_em_ztpool as _ez
        data = _ez(d8, pagesize=500)
    except Exception:
        data = None
    if data is None:
        try:
            raw = urllib.request.urlopen(
                urllib.request.Request(ZT_URL.format(d=d8), headers=UA), timeout=25).read().decode()
            data = json.loads(raw).get("data") or {}
        except Exception as e:
            print(f"[WARN] 涨停池获取失败（{e}），龙头榜将降级", flush=True)
            return None, {}
    pool, qdate = data.get("pool") or [], data.get("qdate")
    d = {}
    for p in pool:
        c = p.get("c") or ""
        if not re.match(r"^\d{6}$", c):
            continue
        d[c] = {"fbt": p.get("fbt") or 0, "fund": p.get("fund") or 0,
                "ltsz": p.get("ltsz") or 0, "zbc": p.get("zbc") or 0,
                "amount": p.get("amount") or 0, "hybk": p.get("hybk") or "",
                "name": p.get("n") or "", "lbc": p.get("lbc") or 1, "zdp": p.get("zdp") or 0,
                "zttj": p.get("zttj") or {}}   # 2027-01-01：涨停统计 {days, ct} → N天M板 / 反包
    return (str(qdate) if qdate else None), d


def fetch_fund(codes, date):
    """westock asfund → {6位代码: {net: 当日主力净流入, rate: 主力净流入/流通(%), net5: 5日主力净流入}}
    date: YYYY-MM-DD（asfund 需带横线；带日期无数据时回退取最新）。失败/无数据 → 该股无资金分（不阻断）。"""
    codes = [c for c in codes if re.match(r"^\d{6}$", c or "")]
    if not codes:
        return {}
    syms = [("sh" if c[0] == "6" else "sz") + c for c in codes]
    sys.path.insert(0, BASE)
    try:
        from fetch import asfund as _af
        raw = _af(syms, date) or {}
        if not raw:                       # 回退：不带日期（取最新）
            raw = _af(syms)
    except Exception:
        return {}
    out = {}
    for key, row in raw.items():
        m = re.search(r"\d{6}", key or "")
        if not m:
            continue
        def g(k):
            try:
                return float(row.get(k))
            except (TypeError, ValueError):
                return None
        out[m.group(0)] = {"net": g("MainNetFlow"), "rate": g("MainInflowCircRate"),
                           "net5": g("MainNetFlow5D")}
    return out


def fetch_month_strength(codes):
    """批量取月线 → {6位代码: 长期力量分(0-15)}（月线5力·曾星智「底部长期力量」）。
    仅用月线收盘序列判断均线方向，与是否复权无关。失败/数据不足 → 该股无此项（记0）。"""
    codes = [c for c in codes if re.match(r"^\d{6}$", c or "")]
    if not codes:
        return {}
    syms = {("sh" if c[0] == "6" else "sz") + c: c for c in codes}
    keys = list(syms)
    # 2026-10-14：取数委托统一取数层 fetch.kline（月线，与旧口径一致不复权 → fq=None）
    km = fetch_kline_tuples(keys, "month", 60, fq=None)
    out = {}
    for sym, bars in km.items():
        c6 = syms.get(sym)
        if not c6:
            continue
        _, sc = month_strength([b[2] for b in bars])
        if sc:
            out[c6] = sc
    return out


def classify(zt, prev_zt, jj, a):
    if zt <= 2:
        return "一日游"
    if jj is not None and jj < a.sub_jj:
        return "一日游"
    if prev_zt == 0:
        return "主线" if zt >= a.main_zt else "支线"
    if zt >= a.main_zt and jj is not None and jj >= a.main_jj:
        return "主线"
    return "支线"


GRADE_ORDER = {"主线": 0, "支线": 1, "一日游": 2}


def fmt_jj(jj, prev_zt):
    if jj is None:
        return "—  "
    return f"{jj:.0f}%{'!' if prev_zt < 3 else ''}"


def fmt_t(fbt):
    if not fbt:
        return "—"
    return f"{fbt // 10000:02d}:{fbt // 100 % 100:02d}:{fbt % 100:02d}"


def rank_frac(values, asc):
    """数值列表 → 每项 0..1 排名分（1=最优）；缺值=0。asc=True 表示越小越好"""
    n = len(values)
    out = {i: 0.0 for i in range(n)}
    valid = [(i, v) for i, v in enumerate(values) if v is not None]
    if not valid:
        return out
    sv = sorted(valid, key=lambda x: x[1], reverse=not asc)
    m = len(sv)
    for j, (i, v) in enumerate(sv):
        out[i] = (1 - j / (m - 1)) if m > 1 else 1.0
    return out


def _ema(vals, n):
    """指数移动平均（首值作种子），返回与 vals 等长序列"""
    if not vals:
        return []
    k = 2.0 / (n + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(out[-1] + k * (v - out[-1]))
    return out


def month_strength(closes):
    """月线「长期力量」评分（曾星智月线力量 5 力）：MA5/MA10/MA20/MA30 月均线全部向上（4 项）
    + 月线 MACD 的 DIF 向上（1 项）→ 每项 3 分，满分 15。
    closes=月度收盘（升序，最新在末尾），不足 33 根返回 (None, 0)（数据不足不参与、不惩罚）。
    返回 (命中项数 k, 分值 0-15)。与「入牛时点」同源口径。"""
    if not closes or len(closes) < 33:
        return None, 0
    def _up(n):
        return sum(closes[-n:]) / n > sum(closes[-n - 1:-1]) / n
    e12, e26 = _ema(closes, 12), _ema(closes, 26)
    hits = sum(1 for n in (5, 10, 20, 30) if _up(n)) + (1 if (e12[-1] - e26[-1]) > (e12[-2] - e26[-2]) else 0)
    return hits, round(15 * hits / 5)


def leader_pick(members, mstr=None):
    """龙头评分（七维，0-100）：启动(首封最早15) / 弹性(5日涨幅12) / 封单(封单/流通17)
    / 带动(首封后跟涨12) / 辨识(最高板+未炸板9) / 资金(主力净流入强度20) / 长期力量(月线5力15)。
    资金维度=曾星智「首板/二板当日资金流向」；长期力量=曾星智「底部长期力量」（与入牛体系同源 5 力）。
    mstr={6位代码: 长期力量分(0-15)}；某维缺数据则该维为0（不惩罚其余维度）。"""
    k = len(members)
    fbt = rank_frac([m.get("fbt") or None for m in members], asc=True)       # 启动最早
    ret = rank_frac([m.get("ret5") for m in members], asc=False)            # 涨幅最大
    fd = rank_frac([m.get("fdratio") for m in members], asc=False)          # 封单最强
    # 资金流向：优先用「主力净流入/流通(%)」，缺失则退回绝对净流入
    fund_vals = [(m.get("fund_rate") if m.get("fund_rate") is not None else m.get("fund_net"))
                 for m in members]
    fund = rank_frac(fund_vals, asc=False)
    maxlb = max([m.get("lianban") or 0 for m in members] + [1])
    for i, m in enumerate(members):
        f = m.get("fbt")
        later = sum(1 for y in members if f and y.get("fbt") and y["fbt"] > f)
        m["s_qidong"] = round(15 * fbt[i])
        m["s_danda"] = round(12 * (later / (k - 1))) if k > 1 else 12
        m["s_fengdan"] = round(17 * fd[i])
        m["s_elastic"] = round(12 * ret[i])
        m["s_bianshi"] = round(9 * ((m.get("lianban") or 0) / maxlb) - (5 if m.get("zbc") else 0))
        m["s_fund"] = round(20 * fund[i])
        m["s_long"] = round(mstr.get(m.get("c6"), 0)) if mstr else 0
        s = m["s_qidong"] + m["s_danda"] + m["s_fengdan"] + m["s_elastic"] \
            + max(0, m["s_bianshi"]) + m["s_fund"] + m["s_long"]
        m["leader_score"] = int(max(0, round(s)))
    leaders = sorted(members, key=lambda x: -x["leader_score"])
    return leaders[0], leaders


def find_zhongjun(codes, km, ups_codes, code_name):
    """中军：概念内非涨停、沿 MA5>MA10、成交额前列。返回 前2 列表"""
    cands = []
    for c6 in codes:
        if c6 in ups_codes:
            continue
        w = ("sh" if c6[0] == "6" else "sz") + c6
        b = km.get(w)
        if not b or len(b) < 11:
            continue
        cl = [x[2] for x in b]
        ma5 = sum(cl[-5:]) / 5
        ma10 = sum(cl[-10:]) / 10
        if not (cl[-1] > ma5 > ma10):        # 均线多头、沿5/10日线
            continue
        run = cl[-10]
        mdd = 0.0
        for c in cl[-10:]:
            run = max(run, c)
            mdd = min(mdd, c / run - 1)
        cands.append({"code": w, "name": code_name.get(c6, ""), "amt": b[-1][6] or 0,
                      "ma5": ma5, "ma10": ma10, "price": cl[-1],
                      "ret5": (cl[-1] / cl[-6] - 1) if len(cl) >= 6 else 0.0,
                      "mdd": mdd})
    cands.sort(key=lambda x: -x["amt"])
    return cands[:2]


def main_filter(c):
    return bool(re.match(r"^(600|601|603|605|000|001|002|003)\d{3}$", c or ""))


def fetch_pool_meta(d8):
    """东财涨停池原始 list + 实际数据日 qdate（非交易日/未来日期会返回最近交易日数据）"""
    try:
        raw = urllib.request.urlopen(
            urllib.request.Request(ZT_URL.format(d=d8), headers=UA), timeout=25).read().decode()
        data = json.loads(raw).get("data") or {}
        return data.get("qdate"), (data.get("pool") or [])
    except Exception as e:
        print(f"[WARN] 涨停池 {d8} 获取失败: {e}", flush=True)
        return None, []


def fast_prepare(a):
    """轻量模式：仅用东财涨停池（今日+前一交易日），秒级，无K线/中军"""
    if a.date:
        cand = [a.date.replace("-", "")]
    else:
        base0 = datetime.now(BJ)
        cand = [(base0 - timedelta(days=i)).strftime("%Y%m%d") for i in range(0, 6)]
    qd, pool_today = None, []
    for d8 in cand:
        qd, pool_today = fetch_pool_meta(d8)
        if pool_today:
            break
    if not pool_today or not qd:
        return None
    qd = str(qd)
    # 前一交易日：从 qdate 往前取第一个非空涨停池（非交易日返回空）
    base = datetime.strptime(qd, "%Y%m%d")
    prev_pool = []
    for i in range(1, 8):
        _, prev_pool = fetch_pool_meta((base - timedelta(days=i)).strftime("%Y%m%d"))
        if prev_pool:
            break
    today = f"{qd[:4]}-{qd[4:6]}-{qd[6:]}"
    ups = []
    for p in pool_today:
        c = p.get("c") or ""
        if not main_filter(c):
            continue
        ltsz = p.get("ltsz") or 0
        fund = p.get("fund") or 0
        ups.append({"code": ("sh" if c[0] == "6" else "sz") + c, "c6": c, "name": p.get("n", ""),
                    "chg": round(p.get("zdp") or 0, 2), "lianban": p.get("lbc") or 1,
                    "price": None, "ret5": None,
                    "hybk": p.get("hybk") or "",
                    "fbt": p.get("fbt"), "fund": fund, "ltsz": ltsz, "zbc": p.get("zbc"),
                    "fdratio": (fund / ltsz) if ltsz else None,
                    # 2026-12-22：封成比 = 封单额/成交额（杨哥公开课口径：按封成比排序找当日最强焦点）
                    "amount": p.get("amount") or 0,
                    "ztjj": (p.get("zttj") or {}),
                    "fcb": round(fund / p.get("amount"), 2) if (p.get("amount") or 0) > 0 else None})
    prev_zt_codes = {p.get("c") for p in prev_pool if main_filter(p.get("c"))}
    prev_first_codes = {p.get("c") for p in prev_pool if main_filter(p.get("c")) and (p.get("lbc") or 1) == 1}
    today_codes = {u["c6"] for u in ups}
    prev_first_jinji = len(prev_first_codes & today_codes)
    ztpool = {u["c6"]: {"fbt": u["fbt"], "fund": u["fund"], "ltsz": u["ltsz"], "zbc": u["zbc"]}
              for u in ups}
    return today, ups, prev_zt_codes, prev_first_codes, prev_first_jinji, ztpool


def recent_news(n=8):
    """近期要闻（新浪 7x24），失败静默返回 []。给 GLM 提供「催化事件」事实锚点。
    2026-10-15：优先统一取数层 fetch.ext_sina_news，失败回退本地。"""
    try:
        _d = os.path.dirname(os.path.abspath(__file__))       # quant_scripts
        if _d not in sys.path:
            sys.path.insert(0, _d)
        from fetch import ext_sina_news as _sn
        r = _sn(n)
        if r:
            return r
    except Exception:
        pass
    try:
        u = f"https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size={n}&zhibo_id=152"
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=18).read().decode())
        lst = d.get("result", {}).get("data", {}).get("feed", {}).get("list", [])
        out = []
        for it in lst:
            t = re.sub(r"<[^>]+>", "", it.get("rich_text", "")).strip()
            if t:
                out.append(t[:80])
        return out[:n]
    except Exception:
        return []


def fetch_minute_bars(sym):
    """取最新交易日分时（单只，westock minute 不支持批量）→ [(time, price, cumvol, cumamt)] 升序。失败返回 []。"""
    txt = cli(["minute", sym], timeout=90)
    rows = []
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        p = [q.strip() for q in s.strip("|").split("|")]
        if len(p) < 5 or not re.match(r"^\d{4}$", p[1]):
            continue
        try:
            rows.append((p[1], float(p[2]), float(p[3]), float(p[4])))
        except Exception:
            pass
    rows.sort()
    return rows


def minute_strength(rows):
    """分时走势强弱（曾星智第⑤步「分时走势」判龙头）。
    判据（针对已涨停个股）：运行最大回撤（低开高走不计为弱）+ 全天在均价线上方占比 + 尾盘30分钟方向。
    返回 (label, detail, dip_pct)；数据不足返回 (None, "", None)。"""
    if not rows or len(rows) < 30:
        return None, "", None
    prices = [r[1] for r in rows]
    run_max, dd = prices[0], 0.0
    for p in prices:
        run_max = max(run_max, p)
        dd = max(dd, run_max - p)
    dip_pct = dd / run_max * 100 if run_max else 0.0
    above = tot = 0
    for _, p, v, a in rows:
        if v > 0:
            vwap = a / v
            if vwap > p * 10:      # volume 以「手」计时，amount/volume ≈ price×100
                vwap /= 100.0
            tot += 1
            if p >= vwap - 1e-9:
                above += 1
    above_ratio = 100.0 * above / tot if tot else 0
    tail = prices[-30:]
    tdir = "↑" if tail[-1] > tail[0] else ("↓" if tail[-1] < tail[0] else "→")
    if dip_pct <= 0.6:
        lab = "💪 一字/秒封"
    elif dip_pct <= 1.5:
        lab = "👍 强"
    elif dip_pct <= 3.0:
        lab = "⚖️ 中"
    else:
        lab = "⚠️ 弱"
    return lab, f"回撤{dip_pct:.1f}%·均价上{above_ratio:.0f}%·尾盘{tdir}", dip_pct


def fetch_calendar(today, days_ahead=12, min_weight=3):
    """未来 days_ahead 个自然日（跳过周末）的财经日历 → [(date,time,weight,country,content,event)]（权重降序）。
    数据源 westock `calendar <date>`；只保留权重≥min_weight。失败静默返回 []。
    给「事件前瞻」小节与 GLM 提供未来催化锚点（曾星智第⑥步「结合时间节点」）。"""
    try:
        d0 = datetime.strptime(today, "%Y-%m-%d")
    except Exception:
        return []
    out = []
    for i in range(1, days_ahead + 1):
        d = d0 + timedelta(days=i)
        if d.weekday() >= 5:
            continue
        ds = d.strftime("%Y-%m-%d")
        txt = cli(["calendar", ds], timeout=60)
        header = None
        for ln in txt.splitlines():
            s = ln.strip()
            if not s.startswith("|"):
                continue
            p = [q.strip() for q in s.strip("|").split("|")]
            if "Content" in p and "Weightiness" in p:
                header = p
                continue
            if not header or "---" in p[0]:
                continue
            def g(k):
                return p[header.index(k)] if k in header and header.index(k) < len(p) else ""
            try:
                w = int(float(g("Weightiness") or 0))
            except Exception:
                w = 0
            ev = (g("FinancialEvent") or g("Content")).strip()
            if not ev or w < min_weight:
                continue
            out.append((ds, g("time"), w, g("CountryName"), g("Content"), ev.replace("|", "/")))
    out.sort(key=lambda x: (-x[2], x[0], x[1]))
    return out


def render_calendar(events, limit=8):
    """事件前瞻小节（未来 1-2 周高权重事件）"""
    L = ["", "## 📅 事件前瞻（未来 1-2 周 · 曾星智第⑥步「结合时间节点」）", ""]
    if not events:
        L.append("> （事件日历不可用或近期无高权重事件）")
        return L
    L += ["| 日期 | 时间 | 权重 | 地区 | 事件 |", "|---|---|---|---|---|"]
    for ds, tm, w, ctry, content, ev in events[:limit]:
        L.append(f"| {ds} | {tm} | {'⭐' * min(w, 3)} | {ctry or '—'} | {ev} |")
    L += ["", "> 权重≥3 为高影响事件；题材催化常发生在数据/会议节点前后，短线可据此判断「时间窗口」。"]
    return L


def fetch_reserve(sym):
    """取个股最近一期财报披露日（westock reserve，仅单只返回明细）→ (disclosureDate, desc)。失败返回 (None, "")。"""
    txt = cli(["reserve", sym], timeout=60)
    header = None
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        p = [q.strip() for q in s.strip("|").split("|")]
        if "disclosureDate" in p:
            header = p
            continue
        if not header or "---" in p[0]:
            continue
        def g(k):
            return p[header.index(k)] if k in header and header.index(k) < len(p) else ""
        return g("disclosureDate"), g("disclosureDesc")
    return None, ""


def render_reserve(items, limit=10):
    """龙头财报披露日小节（事件风险预警）"""
    L = ["", "### 📑 龙头财报披露日（未来 · 事件风险预警）", ""]
    if not items:
        L.append("> （近期无可预知的财报披露日）")
        return L
    L += ["| 龙头 | 披露日 | 说明 |", "|---|---|---|"]
    for code, name, ds, desc in items[:limit]:
        L.append(f"| {name}({code}) | {ds} | {desc or '—'} |")
    return L


def glm_news_check(rank, ups, mood, today, code_sector=None, events=None):
    """曾星智《连板妖股的第一特征》落地：概念催化链 + 蹭概念校验。

    ① 热门概念的「催化事件 → 炒作逻辑 → 持续性 → 关键验证点」链条；
    ② 结合当日涨停名单做「蹭概念」真实度校验（对应文章"属不属于最近的热点概念"第一特征）；
    ③ 重点概念（≤3）。
    输入事实锚 = 当日涨停明细 + 近期要闻（避免模型凭记忆编造）。
    调用方须 try/except 兜底，失败不影响主报告。
    """
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from llm_glm import chat
    code_sector = code_sector or {}
    ups_total = len(ups)
    items = []
    for s, v in rank[:8]:
        jj = "—" if v["jj"] is None else f"{v['jj']:.0f}%"
        names = "、".join(x["name"] for x in sorted(v["stocks"], key=lambda z: -z["lianban"])[:3])
        items.append(f"- {s}：涨停{v['n']}家 / 最高{v['maxlb']}板 / 晋级率{jj} / 代表股 {names}")
    # 当日涨停明细（连板优先，最多 30 只）——供「蹭概念」校验
    up_lines = []
    for u in sorted(ups, key=lambda x: (-(x.get("lianban") or 1), -(x.get("chg") or 0)))[:30]:
        secs = code_sector.get(u["c6"]) or code_sector.get(u["code"]) or []
        up_lines.append(f"- {u['name']}({u['code']}) {u.get('lianban') or 1}板"
                        + (f" | {'/'.join(secs[:4])}" if secs else ""))
    news = recent_news(8)
    news_block = ("\n\n【近24小时财经要闻（仅当某条与某概念直接相关时才引用，否则忽略）】\n"
                  + "\n".join("- " + x for x in news)) if news else ""
    events = events or []
    ev_block = ""
    if events:
        ev_lines = [f"- {ds} {ev}" + (f"（{ctry}）" if ctry else "")
                    for ds, tm, w, ctry, content, ev in events[:12]]
        ev_block = ("\n\n【未来1-2周事件日历（判断题材催化窗口用；仅当相关时引用，否则忽略）】\n"
                    + "\n".join(ev_lines))
    prompt = (
        f"日期 {today}，A股当日涨停 {ups_total} 只，情绪档位「{mood}」。\n"
        "【热门概念（按涨停家数排序）】\n" + "\n".join(items)
        + "\n\n【当日涨停个股（连板优先，最多30只）】\n" + "\n".join(up_lines)
        + news_block + ev_block + "\n\n"
        "请完成三部分（总长≤700字，语言精炼、结论明确）：\n"
        "①【概念催化链】对上面每个热门概念逐行输出：概念 → 「催化事件/政策/产业驱动」"
        " → 「炒作逻辑（为什么是现在）」 → 持续性判定（可持续/分歧/一日游）"
        " → 「关键验证点（后续看什么来确认）」；若催化与「未来事件日历」直接相关，点明时间节点；"
        "催化事件必须与该概念直接相关——"
        "若你确实不了解、或近期无直接相关事件，写“无明确催化/信息不足”，切勿用无关新闻强行归因，不要编造。\n"
        "②【蹭概念校验】结合「当日涨停个股」名单，指出哪些个股的题材归属很可能是“蹭概念”"
        "（挂着板块标签、但当日涨停的真实驱动可能不在此概念，或市场未实质炒作）；"
        "逐条给「个股/概念 + 判断理由」。若无明显蹭概念，写“未见明显蹭概念”。\n"
        "③【重点概念】按优先级给出建议重点关注的概念（≤3个），各一句理由。")
    reply, _ = chat(prompt, max_tokens=1100,
                    system="你是A股短线热点与题材分析师，语言精炼、结论明确，只基于给定事实与公开信息，不编造。")
    return reply


# ══════════════════════════════════════════════════════════════════════════
#  行情类型 · 曾星智《悟道01：短线行情的本质是什么》(2026-10-19)
#  三类短线行情：
#    第1类 大盘级全面上涨（牛市）  → 推动力=整体市场氛围 → 各种手法都有效
#    第2类 行业级普遍上涨（震荡市）→ 推动力=行业普遍利好 → 涨势持续(非连板)，龙头新高+底部股跟随反弹
#    第3类 概念级炒作（熊市/弱震荡）→ 推动力=资金投机概念 → 少数股连续涨停，多数股下跌
#  核心：环境错了，买点再好也是负期望 → 先判"今天属于哪一类"，再决定"用哪套手法"。
#  判据（可测量）：指数三力方向（长期MA250/中期MA60/短期MA20）+ 全市场上涨广度 + 涨停结构 + 行业集中度
# ══════════════════════════════════════════════════════════════════════════
REGIME_UP_HOT = 0.55      # 上涨家数占比 ≥ 此值 = 广度强
REGIME_UP_COLD = 0.45     # 上涨家数占比 ≤ 此值 = 广度弱
REGIME_ZT_HOT = 50        # 涨停家数 ≥ 此值（广度缺失时的辅证：普涨日）
REGIME_IND_CONC = 0.45    # 行业集中度阈值（前3行业占涨停比 ≥ 此值 → 行业级特征明确）

REGIME_TXT = {
    1: ("🟢 第1类 · 大盘普涨型（牛市环境）", [
        "✅ 首选：趋势突破（箱体/高阳）、均线回踩、强势体系、资金流向选股",
        "⚪ 次选：龙头打板（赚钱效应外溢，不必抢占）",
        "❌ 避免：逆势低吸、超跌反弹（普涨里抄底跑输趋势）",
        "仓位：可按环境温度给足（本类环境对仓位最宽容）"]),
    2: ("🟡 第2类 · 行业级上涨型（震荡市环境）", [
        "✅ 首选：行业龙头（板块共振 + 行业内相对强度 RSV）、行业内低位补涨/二线跟风",
        "⚪ 次选：概念龙头（仅当概念与强行业重合时）",
        "❌ 避免：跨行业追涨、弱势行业的「价值补涨」",
        "仓位：中等（行业行情持续 5~15 个交易日，须跟随行业指数走弱即退）"]),
    3: ("🔴 第3类 · 概念炒作型（熊市/弱震荡环境）", [
        "✅ 首选：概念龙头，只做连板（≥2板），次日竞价确认后介入；按「3 概念 × 1 龙头」收敛",
        "⚪ 次选：超跌低吸（弱市实测：低吸 20 日胜率≈73% vs 共振≈26%）",
        "❌ 避免：首板打板（实测连板 cohort +2.39% vs 首板 +1.04%）、趋势突破追高、重仓",
        "仓位：轻（单票试错，止损优先）"]),
}


def fetch_index_bars(sym="sh000001", count=800):
    """指数日线（优先腾讯长历史 fetch.ext_fqkline，回退 fetch.kline）→ [bar,...] 升序。失败返回 []。"""
    bars = []
    try:
        _d = os.path.dirname(os.path.abspath(__file__))        # quant_scripts
        for _c in (_d, BASE):
            if _c not in sys.path:
                sys.path.insert(0, _c)
        from fetch import ext_fqkline as _ef
        d = _ef([sym], period="day", count=count) or {}
        bars = d.get(sym) or []
        if len(bars) >= 260:
            return bars
    except Exception:
        bars = []
    try:
        from fetch import kline as _fk
        d = _fk([sym], period="day", limit=250, fq=None) or {}
        b2 = d.get(sym) or []
        if len(b2) > len(bars):
            bars = b2
    except Exception:
        pass
    return bars


def index_trend(bars):
    """指数三力（长期/中期/短期）+ 年线位置。数据不足 70 根返回 None。"""
    if not bars or len(bars) < 70:
        return None
    closes = [b["close"] if isinstance(b, dict) else b[2] for b in bars]
    n = len(closes)

    def ma(m, off=0):
        end = n - off
        if m <= 0 or end - m < 0:
            return None
        return sum(closes[end - m:end]) / m

    long_n = 250 if n >= 260 else (120 if n >= 130 else 60)
    out = {"close": closes[-1], "bars": n, "long_n": long_n,
           "ma_long": ma(long_n), "ma60": ma(60), "ma20": ma(20)}
    for key, m, look in (("long_up", long_n, 20), ("mid_up", 60, 10), ("short_up", 20, 5)):
        a, b0 = ma(m, 0), ma(m, look)
        out[key] = None if (a is None or b0 is None) else (a > b0)
    out["above_long"] = (out["ma_long"] is not None and closes[-1] > out["ma_long"])
    out["above_mid"] = (out["ma60"] is not None and closes[-1] > out["ma60"])
    return out


# ── 伪概念过滤（2026-12-09）：资金/财务/交易事件标签不是"热点概念" ──
NOISE_CONCEPTS = (
    "基金增仓", "基金减仓", "增发预案", "定增预案", "预盈预增", "预亏预减", "业绩预增", "业绩预减",
    "融资融券", "沪股通", "深股通", "转债标的", "高送转", "破净", "次新股", "股权转让", "举牌",
    "回购", "增持", "减持", "解禁", "破发", "低价股", "连续亏损", "证金持股", "汇金持股",
    "QFII重仓", "社保重仓", "机构重仓", "MSCI中国", "标准普尔", "富时罗素", "昨日涨停",
    "昨日连板", "昨日触板", "百元股", "微盘股", "ST股", "注册制次新股", "参股新三板",
    "融资余额", "北向资金", "国家队", "养老金", "私募重仓", "险资重仓",
)


def is_noise_concept(s):
    """是否为伪概念（财务/资金/交易事件标签）。"""
    t = (s or "").strip()
    return bool(t) and any(k in t for k in NOISE_CONCEPTS)


def industry_conc(ups, code_sector):
    """涨停股行业集中度：前3行业占涨停比。
    优先东财行业（涨停池 hybk），缺失时回退概念口径（一票多概念会放大，已截顶 1.0）。"""
    from collections import Counter
    hy = [u.get("hybk") for u in ups if u.get("hybk")]
    if len(hy) >= 5:
        c = Counter(hy)
        total = sum(c.values())
        top3 = c.most_common(3)
        return {"ind_share": min(1.0, sum(v for _, v in top3) / total), "ind_top": top3, "src": "行业"}
    cc = Counter()
    for u in ups:
        for s in (code_sector.get(u.get("c6")) or code_sector.get(u.get("code")) or []):
            cc[s] += 1
    if cc and ups:
        top3 = cc.most_common(3)
        return {"ind_share": min(1.0, sum(v for _, v in top3) / len(ups)),
                "ind_top": top3, "src": "概念"}
    return {"ind_share": None, "ind_top": [], "src": "行业"}


def judge_regime(itrend, up_pct, cnt, conc):
    """三类短线行情判定 → {type,label,sub,conf,evidence[],strategy[]}"""
    zt = cnt.get("zt") or 0
    maxlb = cnt.get("maxlb") or 0
    jj = cnt.get("jj_first")
    ev = []
    ups_cnt = None
    if itrend:
        ups_cnt = sum(1 for k in ("long_up", "mid_up", "short_up") if itrend.get(k))
        ev.append("指数三力：" + "／".join([
            "长期%s MA%d" % ("↑" if itrend.get("long_up") else "↓", itrend["long_n"]),
            "中期%s MA60" % ("↑" if itrend.get("mid_up") else "↓"),
            "短期%s MA20" % ("↑" if itrend.get("short_up") else "↓")]))
        if itrend.get("ma_long"):
            ev.append("年线位置：收盘 %.2f，%s年线，距年线 %+.1f%%" % (
                itrend["close"], "站上" if itrend["above_long"] else "跌破",
                (itrend["close"] / itrend["ma_long"] - 1) * 100))
    else:
        ev.append("指数数据缺失：判定降级（广度+涨停结构）")
    ev.append("市场广度：上涨家数占比 %.1f%%" % (up_pct * 100) if up_pct is not None
              else "市场广度：缺失（轻量模式无全市场K线）")
    ev.append("涨停结构：%d 家（连板 %d / 首板 %d / 最高 %d 板）%s" % (
        zt, cnt.get("lb") or 0, cnt.get("first") or 0, maxlb,
        "，首板晋级率 %.0f%%" % jj if jj is not None else ""))
    if conc.get("ind_share") is not None:
        ev.append("%s集中度：前3占 %.0f%%（%s）" % (
            conc.get("src", "行业"), conc["ind_share"] * 100,
            "、".join("%s%d家" % (k, v) for k, v in conc.get("ind_top") or [])))

    conf, sub = "高", ""
    if itrend and up_pct is None:
        conf = "中（广度缺失）"
    if ups_cnt is None:
        conf = "低（指数缺失）"
        if up_pct is not None and zt >= REGIME_ZT_HOT and up_pct >= REGIME_UP_HOT:
            t = 1
        elif up_pct is not None and up_pct <= REGIME_UP_COLD:
            t = 3
        else:
            t = 2
    else:
        breadth_hot = (up_pct >= REGIME_UP_HOT) if up_pct is not None else (zt >= REGIME_ZT_HOT)
        breadth_cold = (up_pct <= REGIME_UP_COLD) if up_pct is not None else (zt <= 40)
        if ups_cnt >= 2 and itrend.get("long_up") and itrend.get("above_long") and breadth_hot:
            t = 1
        elif ups_cnt <= 1 and not itrend.get("above_mid") and breadth_cold:
            t = 3
        else:
            t = 2
            if ups_cnt == 3 and not breadth_hot:
                conf = "中（指数强但广度不足=结构性）"

    label, strategy = REGIME_TXT[t]
    if t == 2:
        share = conc.get("ind_share")
        if share is not None and share >= REGIME_IND_CONC:
            sub = "（行业集中，前3行业占 %.0f%% → 按「行业级」做）" % (share * 100)
        else:
            sub = "（行业/概念分散 → 结构性、过渡性行情，手法从简）"
    if t == 3 and maxlb >= 3:
        sub += "（最高 %d 板，概念炒作特征明确）" % maxlb
    return {"type": t, "label": label, "sub": sub, "conf": conf,
            "evidence": [e for e in ev if e], "strategy": strategy}


def render_regime(reg):
    """行情类型 → markdown 行（插在「市场情绪刻度」之前）"""
    if not reg:
        return []
    L = ["## 🧭 行情类型（曾星智《悟道01》三类短线行情）", "",
         "**今日判定：%s**%s　｜　置信：%s" % (reg["label"], reg.get("sub", ""), reg["conf"]), "",
         "> 三类无优劣，只是**手法不同**——环境错了，买点再好也是负期望。", "",
         "| 判据 | 数值 |", "|---|---|"]
    for e in reg["evidence"]:
        k, _, v = e.partition("：")
        L.append("| %s | %s |" % (k, v) if v else "| 判据 | %s |" % e)
    L += ["", "**策略侧重**："]
    L += ["- %s" % s for s in reg["strategy"]]
    L.append("")
    return L


# ══════════════════════ 涨停复盘（2026-11-28 · A+C） ══════════════════════
def _load_limitup_hist():
    for p in (os.path.join(BASE, "outputs/limitup_history.json"),
              os.path.join(BASE, "limitup_history.json")):
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                if isinstance(d, dict) and d:
                    return d
            except Exception:
                continue
    return {}


ZB_HIST_NAME = "limitup_zhaban_history.json"


def _load_zb_hist():
    """炸板（破板）名单历史 {YYYY-MM-DD: [c6,...]}；多路径合并读（同 limitup_history 教训）"""
    out = {}
    for p_ in (os.path.join(BASE, "outputs", ZB_HIST_NAME), os.path.join(BASE, ZB_HIST_NAME)):
        if not os.path.exists(p_):
            continue
        try:
            d_ = json.load(open(p_, encoding="utf-8"))
        except Exception:
            continue
        if isinstance(d_, dict):
            for k_, v_ in d_.items():
                out.setdefault(k_, v_)
    return out


def _save_zb_hist(today, codes):
    """把当日炸板名单并入历史（双写 outputs/ 与仓库根；保留 120 交易日）"""
    h = _load_zb_hist()
    if codes:
        h[today] = sorted(set(codes))
    if len(h) > 120:
        for k in sorted(h)[:-120]:
            h.pop(k, None)
    for p_ in (os.path.join(BASE, "outputs", ZB_HIST_NAME), os.path.join(BASE, ZB_HIST_NAME)):
        try:
            os.makedirs(os.path.dirname(p_) or ".", exist_ok=True)
            json.dump(h, open(p_, "w", encoding="utf-8"), ensure_ascii=False, sort_keys=True)
        except Exception as e:
            print(f"[WARN] 炸板历史写入失败 {p_}: {e}", file=sys.stderr)
    return h


def _cls_zb_today():
    """当日炸板池（财联社 up_open_pool，复用 limitup_detail.fetch_pool）→ [c6,...]；失败 []"""
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import limitup_detail as _LD
        rows = _LD.fetch_pool("up_open_pool") or []
        return sorted({str(r.get("secu_code") or "")[-6:] for r in rows
                       if re.match(r"^\d{6}$", str(r.get("secu_code") or "")[-6:])})
    except Exception as e:
        print(f"[WARN] 炸板池取数失败: {e}", file=sys.stderr)
        return []


def _today_perf(codes6, today):
    """给定 c6 列表 → (今日涨跌幅均值%, 有效只数)；用日线最后两根 close，要求最后一根日期==today。
    2027-01-01 新增：用于「昨日涨停/连板/破板 今表现」。"""
    codes6 = [c for c in (codes6 or []) if re.match(r"^\d{6}$", str(c))]
    if not codes6:
        return None
    syms = [(("sh" if c[0] == "6" else "sz") + c) for c in codes6]
    try:
        kl = fetch_kline_tuples(syms, "day", 3, fq="qfq")
    except Exception:
        return None
    t8 = str(today).replace("-", "")[:8]
    vals = []
    for w, rows in (kl or {}).items():
        if not rows or len(rows) < 2:
            continue
        d1 = str(rows[-1][0]).replace("-", "")[:8]
        if d1 != t8:
            continue
        c1, c0 = rows[-1][2], rows[-2][2]
        if c0 and c0 > 0:
            vals.append((c1 / c0 - 1) * 100)
    if not vals:
        return None
    return (sum(vals) / len(vals), len(vals))


def _ztjj_txt(u):
    """N天M板 文本（来自东财 zttj={days,ct}）；无则 ''"""
    j = u.get("ztjj") or {}
    try:
        d, c = int(j.get("days") or 0), int(j.get("ct") or 0)
    except Exception:
        return ""
    if d > 0 and c > 0:
        return "%d天%d板" % (d, c)
    return ""


def _is_fanbao(u):
    """反包 = 今日首板（lianban==1）但近 N 日内有断板（zttj.days > zttj.ct）"""
    j = u.get("ztjj") or {}
    try:
        d, c = int(j.get("days") or 0), int(j.get("ct") or 0)
    except Exception:
        return False
    return int(u.get("lianban") or 1) == 1 and d > c >= 1


def _tier(lb):
    try:
        lb = int(lb or 1)
    except (TypeError, ValueError):
        lb = 1
    return "4板+" if lb >= 4 else f"{lb}板"


def _reason(u, cmap, code_sector):
    """涨停原因 = 板块 + 概念（只写事实标签，不做猜测性归因）。

    概念优先用 fetch_concepts（东财 F10 精准概念 IS_PRECISE=1，已过滤泛概念）；
    取不到时退回涨停池的板块成分。
    """
    hy = (u.get("hybk") or "").strip()
    c6 = str(u.get("c6") or "").zfill(6)
    rec = cmap.get(c6) or {}
    cons = [c for c in (rec.get("concept") or []) if c and c != hy]
    if not cons:
        cons = [c for c in (code_sector.get(u.get("c6")) or []) if c and c != hy]
    parts = [hy] if hy else []
    if cons:
        parts.append("/".join(cons[:2]))
    txt = "｜".join(parts) if parts else "—"
    return f"{txt}｜{_tier(u.get('lianban'))}"


def build_review(ups, code_sector, today, mkt_lb_jj=None, mkt_first_jj=None, mood=None):
    """生成《涨停复盘》md 行 + 结构化片段（A：报告 / C：JSON）。"""
    # 精准概念（行业为主、概念为辅）：只对涨停股取，失败则降级为板块成分
    cmap = {}
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import fetch_concepts as _FC
        c6s = [str(u.get("c6")).zfill(6) for u in ups[:400] if u.get("c6")]
        cmap = _FC.ensure(c6s, sleep=0.12)
    except Exception as _e:  # noqa: BLE001
        print(f"[WARN] 概念标签不可用，降级为板块成分: {_e}", file=sys.stderr)

    tiers = {"1板": [], "2板": [], "3板": [], "4板+": []}
    for u in ups:
        tiers[_tier(u.get("lianban"))].append(u)

    # 板块统计（按涨停家数）
    byb = defaultdict(list)
    for u in ups:
        byb[(u.get("hybk") or "未分类")].append(u)
    sec_rank = sorted(byb.items(), key=lambda kv: -len(kv[1]))

    # 昨日涨停 → 今日表现（晋级率/炸板）
    hist = _load_limitup_hist()
    prev = next((k for k in sorted(hist) if k < today), None) if hist else None
    prev_list = hist.get(prev) or []
    prev_c6 = {(x.get("c6") or "").strip() for x in prev_list if x.get("c6")}
    today_c6 = {(u.get("c6") or "").strip() for u in ups}
    promote = len(prev_c6 & today_c6)
    promote_rate = round(promote / len(prev_c6) * 100, 1) if prev_c6 else None
    explode = sum(1 for u in ups if (u.get("zbc") or 0) > 0)
    explode_rate = round(explode / len(ups) * 100, 1) if ups else None
    # 2027-01-01：昨日涨停/连板/破板 今日平均涨跌幅 + 反包家数（对标开盘啦「昨日X今表现」）
    _prev_lb = {(x.get("c6") or "").strip() for x in prev_list if int(x.get("lianban") or 1) >= 2}
    _prev_zb = set(_load_zb_hist().get(prev or "") or [])
    perf_zt = _today_perf(sorted(prev_c6), today)
    perf_lb = _today_perf(sorted(_prev_lb), today)
    perf_zb = _today_perf(sorted(_prev_zb), today)
    fanbao = [u for u in ups if _is_fanbao(u)]

    L = [f"# 涨停复盘 · {today}", "",
         "> 口径：涨停池来自东财（含 20% 涨跌幅板块）；「原因」只写**板块+概念**标签，不做猜测性归因；"
         "晋级率=昨日涨停今日仍在涨停池比例。", ""]

    L += ["## 一、情绪刻度", ""]
    L.append(f"- 涨停 **{len(ups)}**（连板 {len(ups) - len(tiers['1板'])} / 首板 {len(tiers['1板'])}）"
             + (f"｜情绪 {mood}" if mood else ""))
    if mkt_lb_jj is not None or mkt_first_jj is not None:
        L.append(f"- 连板晋级率 {mkt_lb_jj if mkt_lb_jj is not None else '—'}%"
                 f"｜首板晋级率 {mkt_first_jj if mkt_first_jj is not None else '—'}%")
    if prev_c6:
        L.append(f"- 昨日涨停 {len(prev_c6)} 只 → 今日晋级 **{promote}** 只（{promote_rate}%）")
    L.append(f"- 盘中开板 {explode} 只（开板率 {explode_rate}%，zbc>0 即盘中炸过板）")
    _pz = lambda x: ("**%+.2f%%**（%d 只）" % (x[0], x[1])) if x else "—"
    L.append(f"- 昨日涨停今表现 {_pz(perf_zt)}｜昨日连板今表现 {_pz(perf_lb)}｜昨日破板今表现 {_pz(perf_zb)}"
             f"（= 当日涨跌幅均值，收盘/昨收−1；破板名单来自 limitup_zhaban_history）")
    if fanbao:
        L.append("- 反包（断板后重新涨停）**%d 只**：%s"
                 % (len(fanbao), "、".join("%s(%s)" % (u.get("name"), _ztjj_txt(u) or "首板") for u in fanbao[:10])))
    L.append("- 梯队分布：" + "｜".join(f"{k} {len(v)}" for k, v in tiers.items()))
    L.append("")

    L += ["## 二、连板梯队 × 板块", "", "| 梯队 | 数量 | 主要板块（家数） |", "|---|---|---|"]
    ladder_json = []
    for k, v in tiers.items():
        if not v:
            continue
        b = defaultdict(int)
        for u in v:
            b[(u.get("hybk") or "未分类")] += 1
        top = sorted(b.items(), key=lambda kv: -kv[1])[:5]
        L.append(f"| {k} | {len(v)} | " + "，".join(f"{n} {c}" for n, c in top) + " |")
        ladder_json.append({"tier": k, "n": len(v),
                            "top_sectors": [{"name": n, "n": c} for n, c in top]})
    L.append("")

    L += ["## 三、板块排行", "", "| 板块 | 涨停 | 最高板 | 占涨停比 | 日内龙头（首封最早） |", "|---|---|---|---|---|"]
    for name, v in sec_rank[:12]:
        mx = max((int(u.get("lianban") or 1) for u in v), default=1)
        _lf = [u for u in v if u.get("fbt")]
        _lead = min(_lf, key=lambda x: x.get("fbt") or 999999) if _lf else None
        _ld = ("%s(%s)" % (_lead.get("name"), fmt_t(_lead.get("fbt")))) if _lead else "—"
        L.append(f"| {name} | {len(v)} | {mx} | {len(v) / len(ups) * 100:.1f}% | {_ld} |")
    L.append("")

    L += ["## 四、逐票清单（含原因）", "",
          "| 代码 | 名称 | 板 | 涨停统计 | 板块 | 原因 | 封单(万) | 首封 |",
          "|---|---|---|---|---|---|---|---|"]
    reasons_json = []
    for u in sorted(ups, key=lambda x: (-int(x.get("lianban") or 1), -float(x.get("fund") or 0))):
        rs = _reason(u, cmap, code_sector)
        fd = f"{u['fund'] / 1e4:.0f}" if u.get("fund") else "—"
        _zj = _ztjj_txt(u) + ("·反包" if _is_fanbao(u) else "")
        L.append(f"| {u.get('code')} | {u.get('name')} | {_tier(u.get('lianban'))} | {_zj or '—'} | "
                 f"{u.get('hybk') or '未分类'} | {rs} | {fd} | {fmt_t(u.get('fbt'))} |")
        reasons_json.append({"code": u.get("code"), "name": u.get("name"),
                             "lianban": int(u.get("lianban") or 1),
                             "sector": u.get("hybk") or "未分类", "reason": rs})
    L.append("")

    L += ["## 五、判读", ""]
    hi = [u for u in ups if int(u.get("lianban") or 1) >= 3]
    if hi:
        hb = defaultdict(int)
        for u in hi:
            hb[u.get("hybk") or "未分类"] += 1
        top_hb = sorted(hb.items(), key=lambda kv: -kv[1])[:3]
        L.append(f"- 高位（3板+）{len(hi)} 只，集中：" + "，".join(f"{n} {c}" for n, c in top_hb))
    if sec_rank:
        L.append(f"- 主线：**{sec_rank[0][0]}**（{len(sec_rank[0][1])} 只，占 {len(sec_rank[0][1]) / len(ups) * 100:.0f}%）")
    if explode_rate is not None:
        L.append(f"- 盘中开板率 {explode_rate}%：" + ("分歧较大，次日溢价需打折" if explode_rate >= 25 else "封板质量尚可"))
    if promote_rate is not None:
        L.append(f"- 昨日涨停今日晋级 {promote_rate}%：" + ("接力有效" if promote_rate >= 40 else "接力转弱"))
    L.append("")

    rv = {"ladder": ladder_json,
          "money_effect": {"prev_zt": len(prev_c6), "promote": promote,
                           "promote_rate": promote_rate, "explode": explode,
                           "explode_rate": explode_rate,
                           "prev_zt_perf": round(perf_zt[0], 2) if perf_zt else None,
                           "prev_lb_perf": round(perf_lb[0], 2) if perf_lb else None,
                           "prev_zb_perf": round(perf_zb[0], 2) if perf_zb else None,
                           "fanbao_n": len(fanbao),
                           "tier_dist": {k: len(v) for k, v in tiers.items()}},
          "reasons": reasons_json}
    return L, rv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=20)
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--date", default=None)
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--main-zt", type=int, default=8, dest="main_zt")
    ap.add_argument("--main-jj", type=float, default=35.0, dest="main_jj")
    ap.add_argument("--sub-jj", type=float, default=20.0, dest="sub_jj")
    ap.add_argument("--max-stocks", type=int, default=0, dest="max_stocks")
    ap.add_argument("--fast", action="store_true", help="轻量模式：仅用东财涨停池（秒级，不含中军/5日弹性）")
    ap.add_argument("--no-fund", action="store_true", dest="no_fund", help="跳过资金流向维度")
    ap.add_argument("--no-glm", action="store_true", dest="no_glm", help="跳过 GLM 新闻面校验")
    ap.add_argument("--no-long", action="store_true", dest="no_long", help="跳过长期力量维度（月线5力）")
    ap.add_argument("--no-minute", action="store_true", dest="no_minute", help="跳过分时走势校验（备选热点龙头）")
    ap.add_argument("--no-calendar", action="store_true", dest="no_calendar", help="跳过事件前瞻（财经日历）")
    ap.add_argument("--no-regime", action="store_true", dest="no_regime",
                    help="跳过行情类型判定（曾星智三类短线行情）")
    a = ap.parse_args()
    outdir = a.outdir or os.path.join(BASE, "outputs")
    os.makedirs(outdir, exist_ok=True)
    today = a.date or datetime.now(BJ).strftime("%Y-%m-%d")

    # ── 数据准备：默认全市场K线；--fast 改用东财涨停池（秒级，不含中军）──
    km = {}
    ztpool = {}
    ups = []
    prev_zt_codes = set()
    prev_first_codes = set()
    prev_first_jinji = 0
    pool = []

    if a.fast:
        r = fast_prepare(a)
        if not r:
            print("[ERR] 轻量模式：未取到涨停池数据")
            return 1
        today, ups, prev_zt_codes, prev_first_codes, prev_first_jinji, ztpool = r
        srcdesc = "东财涨停池（轻量·无K线）"
        print(f"[INFO][FAST] 涨停池日 {today}｜涨停 {len(ups)} 只", flush=True)
    else:
        mb = None
        for p in (os.path.join(BASE, "all_mainboard.csv"), "all_mainboard.csv"):
            if os.path.exists(p):
                mb = p
                break
        if not mb:
            print("[ERR] 缺 all_mainboard.csv")
            return 1
        with open(mb, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                c = (row.get("code") or "").strip()
                nm0 = (row.get("name") or "").strip()
                if not re.match(r"^\d{6}$", c):
                    continue
                if c.startswith(("688", "300", "301")) or "ST" in nm0.upper() or "退" in nm0:
                    continue
                pool.append((("sh" if c[0] == "6" else "sz") + c, c, nm0))
        if a.max_stocks:
            pool = pool[:a.max_stocks]
        print(f"[INFO] 主板池 {len(pool)} 只，取最近 {a.days} 日K线...", flush=True)
        km = fetch_all([x[0] for x in pool], a.days)
        print(f"[INFO] 取到 {len(km)} 只", flush=True)
        _ds = [bars[-1][0] for bars in km.values() if bars]
        kd = max(set(_ds), key=_ds.count) if _ds else None
        srcdesc = f"全主板 {len(pool)} 只（westock 日线 {a.days}日）"

        # 涨停识别以【涨停池】为准（K线仅供 5日弹性 / 中军）；池不可用时回退 K线
        target = a.date.replace("-", "") if a.date else datetime.now(BJ).strftime("%Y%m%d")
        qd, ztpool = fetch_ztpool(target)
        if qd:
            today = f"{qd[:4]}-{qd[4:6]}-{qd[6:]}"
        elif kd:
            today = kd

        if ztpool and qd:
            base = datetime.strptime(qd, "%Y%m%d")
            prev_pool = {}
            for i in range(1, 8):
                _, pp = fetch_ztpool((base - timedelta(days=i)).strftime("%Y%m%d"))
                if pp:
                    prev_pool = pp
                    break
            for c6, z in ztpool.items():
                if not main_filter(c6):
                    continue
                w = ("sh" if c6[0] == "6" else "sz") + c6
                bars = km.get(w)
                ret5 = None
                if bars and bars[-1][0] == today and len(bars) >= 6:
                    ret5 = (bars[-1][2] / bars[-6][2] - 1) * 100
                ltsz = z.get("ltsz") or 0
                fund = z.get("fund") or 0
                ups.append({"code": w, "c6": c6, "name": z.get("name") or "", "chg": round(z.get("zdp") or 0, 2),
                            "lianban": z.get("lbc") or 1, "price": None, "ret5": ret5,
                            "hybk": z.get("hybk") or "",
                            "fbt": z.get("fbt"), "fund": fund, "ltsz": ltsz, "zbc": z.get("zbc"),
                            "fdratio": (fund / ltsz) if ltsz else None,
                            "amount": z.get("amount") or 0,
                            "ztjj": (z.get("zttj") or {}),
                            "fcb": round(fund / z.get("amount"), 2) if (z.get("amount") or 0) > 0 else None})
            prev_zt_codes = {c6 for c6 in prev_pool if main_filter(c6)}
            prev_first_codes = {c6 for c6, z in prev_pool.items() if main_filter(c6) and (z.get("lbc") or 1) == 1}
            prev_first_jinji = len(prev_first_codes & {u["c6"] for u in ups})
            print(f"[INFO] 涨停池 {len(ztpool)} 只（{today}，主板涨停 {len(ups)}）", flush=True)
        else:
            print(f"[WARN] 涨停池不可用，回退 K线识别（涨跌幅≥{LIMIT_UP}%）", flush=True)
            for wcode, c6, nm in pool:
                bars = km.get(wcode)
                if not bars or len(bars) < 4:
                    continue
                if bars[-1][0] != today:
                    continue
                closes = [b[2] for b in bars]
                n = len(bars)
                lim = [False] * n
                for i in range(1, n):
                    if closes[i - 1] > 0 and (closes[i] / closes[i - 1] - 1) * 100 >= LIMIT_UP:
                        lim[i] = True
                lb = [0] * n
                for i in range(1, n):
                    lb[i] = (lb[i - 1] + 1) if (lim[i] and lim[i - 1]) else (1 if lim[i] else 0)
                if lim[-2]:
                    prev_zt_codes.add(c6)
                    if lb[-2] == 1:
                        prev_first_codes.add(c6)
                        if lim[-1]:
                            prev_first_jinji += 1
                if not lim[-1]:
                    continue
                chg = (closes[-1] / closes[-2] - 1) * 100 if closes[-2] else 0
                ret5 = (closes[-1] / closes[-6] - 1) * 100 if len(closes) >= 6 else None
                ups.append({"code": wcode, "c6": c6, "name": nm, "chg": round(chg, 2),
                            "lianban": lb[-1], "price": closes[-1], "ret5": ret5,
                            "hybk": "", "fbt": None, "fund": 0, "ltsz": 0, "zbc": None,
                            "fdratio": None})

    # ── 资金流向（首板/二板重点；曾星智第④步）──
    if ups and not a.no_fund:
        fmap = fetch_fund([u["c6"] for u in ups], today)
        hit = 0
        for u in ups:
            f = fmap.get(u["c6"]) or {}
            u["fund_net"] = f.get("net")
            u["fund_rate"] = f.get("rate")
            u["fund_net5"] = f.get("net5")
            if f.get("net") is not None:
                hit += 1
        print(f"[INFO] 资金流向取到 {hit}/{len(ups)} 只（asfund）", flush=True)
    else:
        for u in ups:
            u.setdefault("fund_net", None)
            u.setdefault("fund_rate", None)
            u.setdefault("fund_net5", None)

    # ── 长期力量（月线5力：MA5/10/20/30 全向上 + 月线 DIF 向上；曾星智「底部长期力量」）──
    mstr = {}
    if ups and not a.no_long:
        mstr = fetch_month_strength([u["c6"] for u in ups])
        print(f"[INFO] 长期力量取到 {len(mstr)}/{len(ups)} 只（月线5力）", flush=True)

    # ── 事件前瞻（未来 1-2 周财经日历；曾星智第⑥步「结合时间节点」）──
    cal = []
    if not a.no_calendar:
        cal = fetch_calendar(today, days_ahead=12, min_weight=3)
        print(f"[INFO] 事件前瞻 {len(cal)} 条（未来2周权重≥3）", flush=True)

    code_sector, code_name, sectors, sec_date = load_sector()
    print(f"[INFO] 题材映射 {len(code_sector)} 只（更新于 {sec_date}）", flush=True)

    n_lb = sum(1 for u in ups if u["lianban"] >= 2)
    n_first = sum(1 for u in ups if u["lianban"] == 1)
    print(f"[INFO] 涨停 {len(ups)} 只（连板 {n_lb} / 首板 {n_first}）｜昨日涨停 {len(prev_zt_codes)} 只", flush=True)

    # 市场情绪刻度
    prev_zt_n = len(prev_zt_codes)
    mkt_lb_jj = (100.0 * n_lb / prev_zt_n) if prev_zt_n else None
    mkt_first_jj = (100.0 * prev_first_jinji / len(prev_first_codes)) if prev_first_codes else None
    mood = ("—" if mkt_first_jj is None else
            "🔥 活跃（题材接力强）" if mkt_first_jj >= JJ_HOT else
            "🧊 退潮（谨慎打板）" if mkt_first_jj < JJ_COLD else "⚖️ 中性")

    # ── 行情类型（曾星智《悟道01》三类短线行情）──
    reg = None
    if not a.no_regime:
        try:
            up_pct = None
            if km:
                _tot = _up = 0
                for _sym, _bars in km.items():
                    if not _bars or len(_bars) < 2 or _bars[-1][0] != today:
                        continue
                    _pc = _bars[-2][2]
                    if _pc <= 0:
                        continue
                    _tot += 1
                    if _bars[-1][2] > _pc:
                        _up += 1
                if _tot >= 200:
                    up_pct = _up / _tot
            _itrend = index_trend(fetch_index_bars())
            _conc = industry_conc(ups, code_sector)
            reg = judge_regime(_itrend, up_pct,
                               {"zt": len(ups), "lb": n_lb, "first": n_first,
                                "maxlb": max((u["lianban"] for u in ups), default=0),
                                "jj_first": mkt_first_jj}, _conc)
            print(f"[INFO] 行情类型：{reg['label']}（置信 {reg['conf']}）", flush=True)
            if _itrend is None:
                print("[WARN] 指数数据缺失，行情类型判定降级", flush=True)
        except Exception as e:
            print(f"[WARN] 行情类型判定失败: {e}", flush=True)
            reg = None

    # 概念聚合
    agg = defaultdict(lambda: {"n": 0, "lb": 0, "first": 0, "maxlb": 0, "prev": 0, "stocks": []})
    n_noise = 0
    for u in ups:
        for s in (code_sector.get(u["c6"]) or code_sector.get(u["code"]) or []):
            if is_noise_concept(s):
                n_noise += 1
                continue
            g = agg[s]
            g["n"] += 1
            g["lb"] += 1 if u["lianban"] >= 2 else 0
            g["first"] += 1 if u["lianban"] == 1 else 0
            g["maxlb"] = max(g["maxlb"], u["lianban"])
            g["stocks"].append(u)
    for c6 in prev_zt_codes:
        for s in (code_sector.get(c6) or []):
            if is_noise_concept(s):
                continue
            agg[s]["prev"] += 1

    if n_noise:
        print(f"[INFO] 伪概念过滤：剔除 {n_noise} 条板块标签（基金增减仓/定增预案/融资融券等）", flush=True)
    rank = []
    for s, v in agg.items():
        if v["n"] < 2:
            continue
        jj = (100.0 * v["lb"] / v["prev"]) if v["prev"] else None
        v["jj"] = jj
        v["grade"] = classify(v["n"], v["prev"], jj, a)
        rank.append((s, v))
    rank.sort(key=lambda kv: (GRADE_ORDER.get(kv[1]["grade"], 9),
                              -kv[1]["n"], -(kv[1]["jj"] or -1), -kv[1]["lb"]))
    rank = rank[:a.top]
    n_main = sum(1 for _, v in rank if v["grade"] == "主线")
    n_sub = sum(1 for _, v in rank if v["grade"] == "支线")
    n_day = sum(1 for _, v in rank if v["grade"] == "一日游")

    ups_codes = {u["c6"] for u in ups}
    icon = {"主线": "🔴", "支线": "🟡", "一日游": "⚪"}

    L = [f"# 🔥 热板作战面板 {today}", "",
         f"> 数据源：{srcdesc}｜题材映射 {len(code_sector)} 只（{sec_date}）｜涨停池 {len(ztpool)} 只",
         f"> 当日涨停 **{len(ups)}** 只｜连板 **{n_lb}** 只｜首板 **{n_first}** 只", "",
         *render_regime(reg),
         "## 📊 市场情绪刻度",
         f"- 昨日涨停 **{prev_zt_n}** 只 → 今日连板 **{n_lb}** 只，**连板晋级率 {mkt_lb_jj:.0f}%**" if prev_zt_n else "- 连板晋级率 —",
         f"- 昨日首板 {len(prev_first_codes)} 只 → 今日晋级 {prev_first_jinji} 只，**首板晋级率 {mkt_first_jj:.0f}%**" if prev_first_codes else "- 首板晋级率 —",
         f"- 情绪档位：**{mood}**（首板晋级率阈值 活跃≥{JJ_HOT:.0f}% / 退潮<{JJ_COLD:.0f}%）", "",
         "## 🧭 板块分级",
         "| 级别 | 概念数 | 判定标准 |", "|---|---|---|",
         f"| 🔴 主线 | {n_main} | 涨停≥{a.main_zt}家 且 晋级率≥{a.main_jj:.0f}% |",
         f"| 🟡 支线 | {n_sub} | 涨停3-7家 或 晋级率{a.sub_jj:.0f}-{a.main_jj:.0f}% |",
         f"| ⚪ 一日游 | {n_day} | 涨停≤2家 或 晋级率<{a.sub_jj:.0f}% |", "",
         "## 概念排行（按级别 + 涨停家数）", "",
         "| 级别 | 概念 | 涨停 | 连板 | 昨日涨停 | 晋级率 | 最高板 | 首板 | 代表龙头（连板数） |",
         "|---|---|---|---|---|---|---|---|---|"]
    for s, v in rank:
        tops = sorted(v["stocks"], key=lambda x: -x["lianban"])[:4]
        names = "、".join(f"{t['name']}({t['lianban']}板)" if t["lianban"] >= 2 else t["name"] for t in tops)
        L.append(f"| {icon.get(v['grade'],'')} {v['grade']} | **{s}** | {v['n']} | {v['lb']} | "
                 f"{v['prev']} | {fmt_jj(v['jj'], v['prev'])} | {v['maxlb']} | {v['first']} | {names} |")

    # ── 模块二：龙头榜 · 七维（含首板/二板资金流向 + 长期力量）──
    L += ["", "## 👑 龙头榜 · 七维 + 分时（各热门板块龙头）", "",
          "| 板块 | 龙头 | 板数 | 首封 | 封单/流通 | 5日涨幅 | 主力净流入(万) | 带动(后涨) | 辨识 | 长期力量 | 分时 | 龙头分 | 构成(启动/弹性/封单/带动/辨识/资金/长期) |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    leaders_json = []
    minute_cache = {}
    for s, v in rank:
        if v["n"] < 3:
            continue
        lead, allm = leader_pick(v["stocks"], mstr)
        ratio = f"{(lead['fdratio']*100):.1f}%" if lead.get("fdratio") is not None else "—"
        r5 = f"{lead['ret5']:.1f}%" if lead.get("ret5") is not None else "—"
        fn = f"{lead['fund_net']/1e4:,.0f}" if lead.get("fund_net") is not None else "—"
        later = lead["s_danda"] // 12 * (len(allm) - 1) if len(allm) > 1 else 0
        con = (f"{lead['s_qidong']}/{lead['s_elastic']}/{lead['s_fengdan']}/"
               f"{lead['s_danda']}/{max(0,lead['s_bianshi'])}/{lead['s_fund']}/{lead['s_long']}")
        # 分时走势（第⑤步判据之三）：龙头当日分时（minute_cache 与备选热点小节共享）
        if not a.no_minute:
            if lead["code"] not in minute_cache:
                lab, det, _ = minute_strength(fetch_minute_bars(lead["code"]))
                minute_cache[lead["code"]] = f"{lab}（{det}）" if lab else "—"
            min_txt = minute_cache[lead["code"]]
        else:
            min_txt = "—"
        L.append(f"| {s} | **{lead['name']}**({lead['code']}) | {lead['lianban']} | {fmt_t(lead.get('fbt'))} | "
                 f"{ratio} | {r5} | {fn} | {later} | {max(0,lead['s_bianshi'])} | {lead['s_long']} | {min_txt} | **{lead['leader_score']}** | {con} |")
        leaders_json.append({"concept": s, "leader": lead["name"], "code": lead["code"],
                             "lianban": lead["lianban"], "score": lead["leader_score"],
                             "fbt": fmt_t(lead.get("fbt")),
                             "fd_ratio": round(lead["fdratio"] * 100, 2) if lead.get("fdratio") is not None else None,
                             "fund_net": round(lead["fund_net"], 0) if lead.get("fund_net") is not None else None,
                             "fund_rate": round(lead["fund_rate"], 3) if lead.get("fund_rate") is not None else None,
                             "s_fund": lead["s_fund"],
                             "s_long": lead["s_long"],
                             "ret5": round(lead["ret5"], 2) if lead.get("ret5") is not None else None})
    if not leaders_json:
        L.append("| — | 无（当日无≥3家涨停的板块） | | | | | | | | | | | |")

    # ── 模块一.5：今日备选热点概念（2-4 个 · 曾星智七步法第④步）──
    vmap = {s: v for s, v in rank}
    pick = [s for s, v in rank if v["n"] >= 3][:4]
    if pick:
        lj = {x["concept"]: x for x in leaders_json}
        # 分时走势（第⑤步判据之一）：复用龙头榜 minute_cache
        minm = {}
        if not a.no_minute:
            for s in pick:
                lc = (lj.get(s) or {}).get("code")
                if not lc:
                    continue
                if lc not in minute_cache:
                    lab, det, _ = minute_strength(fetch_minute_bars(lc))
                    minute_cache[lc] = f"{lab}（{det}）" if lab else "—"
                if minute_cache.get(lc, "—") != "—":
                    minm[s] = minute_cache[lc]
            print(f"[INFO] 分时走势取到 {len(minm)}/{len(pick)} 只", flush=True)
        L += ["", "## 🎯 今日备选热点概念（2-4 个）", "",
              "> 对应曾星智七步法第④步：结合热点行业/板块与涨停股，收敛出 2-4 个备选热点概念；次日再定买不买。", "",
              "| 概念 | 级别 | 涨停 | 最高板 | 代表龙头 | 龙头分 | 分时走势 |", "|---|---|---|---|---|---|---|"]
        for s in pick:
            v = vmap[s]
            lead = lj.get(s)
            lname = f"{lead['leader']}({lead['code']})" if lead else "—"
            lsc = lead["score"] if lead else "—"
            L.append(f"| **{s}** | {icon.get(v['grade'], '')}{v['grade']} | {v['n']} | {v['maxlb']} | {lname} | {lsc} | {minm.get(s, '—')} |")

    # ── 模块一.6：事件前瞻（未来 1-2 周 · 曾星智第⑥步）──
    L += render_calendar(cal)
    # 龙头财报披露日（事件风险预警）
    if not a.no_calendar and leaders_json:
        resv, seen = [], set()
        for x in leaders_json:
            c = x["code"]
            if c in seen or len(seen) >= 12:
                continue
            seen.add(c)
            ds, desc = fetch_reserve(c)
            if ds and ds >= today:
                resv.append((c, x["leader"], ds, desc))
        resv.sort(key=lambda t: t[2])
        if resv:
            print(f"[INFO] 龙头财报披露 {len(resv)} 条", flush=True)
            L += render_reserve(resv)

    # ── 模块二.5：GLM 概念催化链 + 蹭概念校验（曾星智《连板妖股的第一特征》）──
    if not a.no_glm:
        L += ["", "## 🧠 概念催化链 · 蹭概念校验（GLM · 曾星智第一特征）", ""]
        try:
            reply = glm_news_check(rank, ups, mood, today, code_sector, events=cal)
            L.append(reply.strip())
        except Exception as e:
            L.append(f"> 跳过（GLM 不可用：{e}）")

    # ── 模块三：中军榜 ──
    L += ["", "## 🛡️ 中军榜（趋势压舱石 · 概念内成交额前列 · 沿MA5/MA10）", "",
          "> 中军口径：概念内**非涨停**、多头排列(收盘>MA5>MA10)、成交额前列（以成交额近似市值/流动性，市值接口沙箱不可用）", "",
          "| 板块 | 中军 | 成交额(亿) | 收盘 | MA5 | MA10 | 5日涨幅 | 近10日回撤 |", "|---|---|---|---|---|---|---|---|"]
    zj_json = []
    for s, v in rank[:10]:
        zjs = find_zhongjun(sectors.get(s) or [], km, ups_codes, code_name)
        if not zjs:
            L.append(f"| {s} | —（无符合均线多头的中军） | | | | | | |")
            continue
        for i, z in enumerate(zjs):
            L.append(f"| {s if i == 0 else ''} | {z['name']}({z['code']}) | {z['amt']/1e8:.1f} | {z['price']:.2f} | "
                     f"{z['ma5']:.2f} | {z['ma10']:.2f} | {z['ret5']*100:+.1f}% | {z['mdd']*100:.1f}% |")
            zj_json.append({"concept": s, "name": z["name"], "code": z["code"],
                            "amount_yi": round(z["amt"] / 1e8, 2),
                            "ret5": round(z["ret5"] * 100, 2), "mdd": round(z["mdd"] * 100, 2)})

    L += ["", "## 涨停明细（按连板数）", "",
          "| 代码 | 名称 | 连板 | 涨幅% | 首封 | 封单(万) | 主力净流入(万) | 流通(亿) | 所属题材 |",
          "|---|---|---|---|---|---|---|---|---|"]
    for u in sorted(ups, key=lambda x: (-x["lianban"], -x["chg"])):
        secs = code_sector.get(u["c6"]) or []
        fd = f"{u['fund']/1e4:.0f}" if u.get("fund") else "—"
        fn = f"{u['fund_net']/1e4:,.0f}" if u.get("fund_net") is not None else "—"
        lz = f"{u['ltsz']/1e8:.0f}" if u.get("ltsz") else "—"
        L.append(f"| {u['code']} | {u['name']} | {u['lianban']} | {u['chg']} | {fmt_t(u.get('fbt'))} | "
                 f"{fd} | {fn} | {lz} | {'/'.join(secs[:4])} |")
    L += ["", "---",
          "⚠️ 概念分类来自东财板块成分（一票可属多个概念，家数会放大）；晋级率=今日连板家数/昨日涨停家数（昨日涨停<3标 `!`）；",
          "龙头为板块内相对排名打分（七维：启动=首封最早 / 弹性=5日涨幅 / 封单=封单/流通 / 带动=首封后跟涨 / 辨识=最高板+未炸板 / **资金=当日主力净流入强度** / **长期力量=月线5力(MA5/10/20/30全向上+月线DIF向上)**）；",
          "资金流向来自 westock asfund（首板/二板当日主力净流入是关键，缺失则该维为0）；中军以成交额近似市值；",
          "分时走势=当日分时（westock minute，龙头榜全龙头 + 备选概念龙头共享缓存；判据=运行最大回撤+均价线上方占比+尾盘方向）；事件前瞻=未来1-2周财经日历（westock calendar，权重≥3）+ 龙头财报披露日（westock reserve）；",
          "概念催化链与蹭概念校验来自 GLM（glm-4-flash，输入=当日涨停明细+近期要闻+未来事件日历），仅作参考、可能有误，请结合实盘判断；",
          "行情类型判据（曾星智《悟道01》三类短线行情）= 指数三力方向（上证 MA250/MA60/MA20 近5~20根斜率）+ 全市场上涨家数占比（强≥55%/弱≤45%）+ 涨停结构 + 行业集中度（前3行业占涨停比≥45%）；",
          "三类行情无优劣，只是手法不同：第1类做趋势、第2类做行业龙头与补涨、第3类只做概念龙头（连板优先）。"]
    md = "\n".join(L)
    mp = os.path.join(outdir, f"涨停概念排行_{today}.md")
    open(mp, "w", encoding="utf-8").write(_hlmd(md))

    # ── 涨停复盘（2026-11-28 · 独立报告 + JSON 片段）──
    rv_json = {}
    try:
        rv_md, rv_json = build_review(ups, code_sector, today, mkt_lb_jj, mkt_first_jj, mood)
        rp = os.path.join(outdir, f"涨停复盘_{today}.md")
        open(rp, "w", encoding="utf-8").write(_hlmd("\n".join(rv_md)))
        print(f"[OK] {rp}")
    except Exception as _e:  # noqa: BLE001
        print(f"[WARN] 涨停复盘生成失败: {_e}", file=sys.stderr)

    json.dump({"date": today,
               "limitup_total": len(ups), "lianban_total": n_lb, "first_total": n_first,
               "prev_limitup_total": prev_zt_n,
               "market": {"lianban_jinji_rate": round(mkt_lb_jj, 1) if mkt_lb_jj is not None else None,
                          "first_jinji_rate": round(mkt_first_jj, 1) if mkt_first_jj is not None else None,
                          "mood": mood},
               "regime": reg,
               "grade_summary": {"main": n_main, "sub": n_sub, "oneday": n_day},
               "concept_rank": [{"concept": k, "n": v["n"], "lb": v["lb"], "prev_zt": v["prev"],
                                 "jinji_rate": round(v["jj"], 1) if v["jj"] is not None else None,
                                 "maxlb": v["maxlb"], "first": v["first"], "grade": v["grade"],
                                 "stocks": [x["name"] for x in v["stocks"]]} for k, v in rank],
               "leaders": leaders_json,
               "zhongjun": zj_json,
               "stocks": ups,
               **rv_json},
              open(os.path.join(outdir, "涨停概念排行_latest.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    # ── 每日 append 涨停名单历史（2026-11-28）：供「涨停梯队 → 次日竞价」跟踪 ──
    # 多路径合并读 + 双写，避免每次全新 checkout 从空重建（同 情绪指标跟踪.json 的教训）
    try:
        hp = os.path.join(outdir, "limitup_history.json")
        hp_root = os.path.join(BASE, "limitup_history.json")
        hh = {}
        for _p in (hp, hp_root):
            if not os.path.exists(_p):
                continue
            try:
                _d = json.load(open(_p, encoding="utf-8"))
            except Exception:
                continue
            if isinstance(_d, dict):
                for _k, _v in _d.items():
                    hh.setdefault(_k, _v)
        if ups:      # 空名单（--fast 或取数失败）不覆盖已有历史
            hh[today] = [{"code": x.get("code"), "c6": x.get("c6"), "name": x.get("name"),
                          "lianban": x.get("lianban"), "hybk": x.get("hybk"),
                          "chg": x.get("chg"), "fund": x.get("fund")} for x in ups]
        if len(hh) > 120:
            for _k in sorted(hh)[:-120]:
                hh.pop(_k, None)
        for _p in (hp, hp_root):
            with open(_p, "w", encoding="utf-8") as _f:
                json.dump(hh, _f, ensure_ascii=False, sort_keys=True)
        print(f"[OK] 涨停名单历史 {len(hh)} 个交易日 → limitup_history.json")
    except Exception as _e:  # noqa: BLE001
        print(f"[WARN] 涨停名单历史 append 失败: {_e}")

    # ── 每日 append 炸板（破板）名单（2027-01-01）：供次日「昨日破板今表现」 ──
    try:
        _zb = _cls_zb_today()
        _zh = _save_zb_hist(today, _zb)
        print(f"[OK] 炸板名单历史 {len(_zh)} 个交易日（今日 {len(_zb)} 只）→ outputs/{ZB_HIST_NAME}")
    except Exception as _e:  # noqa: BLE001
        print(f"[WARN] 炸板名单历史保存失败: {_e}")

    # 跨月跟踪：把当日情绪指标并入 情绪指标跟踪.json（按日期累积去重）
    # 跨月跟踪：把当日情绪指标并入 情绪指标跟踪.json（按日期累积去重）
    # 2026-10-20 修复：原只读写 outdir 一份，而 CI 提交的是**仓库根**那份（workflow 用 cp 覆盖）
    #   → 每次全新 checkout 都从空开始、根目录历史被覆盖，跨月累积实际从未生效（10-19 实测只剩 1 天）。
    #   现改为「多路径合并读取 + 双写（outdir 与仓库根）」，任一路径有历史都不会丢。
    tk = os.path.join(outdir, "情绪指标跟踪.json")
    tk_root = os.path.join(BASE, "情绪指标跟踪.json")
    try:
        hist = {}
        for _p in (tk, tk_root):
            if not os.path.exists(_p):
                continue
            try:
                _d = json.load(open(_p, encoding="utf-8"))
            except Exception:
                continue
            if isinstance(_d, dict):
                for _k, _v in _d.items():          # 先读者优先（outdir 在前=本次/最新）
                    hist.setdefault(_k, _v)
        hist[today] = {"zt": len(ups), "lb": n_lb, "first": n_first,
                       "maxlb": max((u["lianban"] for u in ups), default=0),
                       "jj_first": round(mkt_first_jj, 1) if mkt_first_jj is not None else None,
                       "jj_lb": round(mkt_lb_jj, 1) if mkt_lb_jj is not None else None,
                       "mood": mood,
                       "regime": (reg or {}).get("type"),
                       "regime_label": (reg or {}).get("label")}
        _sorted = dict(sorted(hist.items()))
        for _p in {tk, tk_root}:
            os.makedirs(os.path.dirname(_p) or ".", exist_ok=True)
            json.dump(_sorted, open(_p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"[OK] 情绪指标跟踪 {len(_sorted)} 天（累积·双写）→ {tk_root}")
    except Exception as e:
        print(f"[WARN] 情绪指标跟踪写入失败: {e}")

    print(md)
    print(f"\n[OK] {mp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
