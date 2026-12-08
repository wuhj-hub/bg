#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""反转数值 · 日线/周线/月线信号跟踪轮动器（reversal_daily_screener.py · v8.10）
=====================================================================
口径（《反转数值MACD指标_优化版_代码》改①）：
  反转数值 = 0.618 × |MACD|
  S1 突破2倍反转数值 : MACD > 2×0.618×BL_DEEP（BL_DEEP=死叉以来最深绿柱）且 MACD 上升
  S2 回踩不破线（分角度，2026-10-29 v7.7 起，日/周/月统一；用户选「信号严、跟踪稳」）:
     改1（突破后未下水）= 原指标 AA + ★：
         AA   := MACD>0 AND MACD > 2×0.618×ABS(LLV(MACD,SCB))（BL_DEEP=死叉以来最深绿柱）
         ★    := AA AND MACD>REF(MACD,1)          ——【入池条件】当下在突破2倍值之上且红柱放大
         存续  := AA                              ——入池后只要仍在突破位上方即继续跟踪，
                                                     当日红柱缩量不踢出；跌破突破2倍值才移出
     改2（突破后死叉下水）：回调深 = |LLV(MACD, 突破以来)| ≤ 0.618 × HHV(MACD, 金叉以来)
  信号 = S1 已发生 且 S2 成立 且 死叉之后（SCB>0 且 JCB>SCB）；现价 < 上限（默认10元）
  【2026-10-17 新增】突破段中大阳线：突破日所属「金叉」→「突破日」整段内，须出现至少一根
     涨幅 ≥ --big-yang-pct（默认5%）的阳线（涨停板自然满足）；
     2026-10-18 起三周期（日/周/月）均要求该条件

  【v8.10·2026-11-29｜反弹·反转分类（用户口径，独立观察区，不影响入池/移除）】
     以「最近一次金叉」为起点，以「金叉前最后一个死叉段的最深绿柱」为 1 倍反转数值 BL_REF：
       一倍反转数值 = 0.618×BL_REF ｜ 二倍反转数值 = 2×0.618×BL_REF（= 原「突破2倍」门槛）
       反弹① = 金叉后 MACD 最高 ≥ 一倍，但 < 二倍            （力道不够）
       反弹② = MACD 突破二倍后，以「首次突破二倍那根 K 线」的价柱顶画水平线，
               死叉之前（未死叉则至最新一根）没有「阳线且收盘站上该线」→ 价格没跟上
       反  转 = MACD 突破二倍，且死叉之前有阳线收盘站上该水平线 → 量价双确认
     未达一倍（type=0）不列。仅做观察区展示：不进池、不计胜率。
     开关：--fc-top N（默认0=关闭）｜--fc-mode high|close（价柱顶口径，默认 high=最高价）｜--fc-jc-max

跟踪轮动（v2 新增）：
  · 每次运行把命中标的并入**跟踪池**（data/reversal_pool_{tf}.json），跨日/跨周保留
  · 后续若**跌破**（回调深 ≥ 1倍反转数值）→ 从池中**删除**
  · 另两类移出：现价 ≥ 上限、距突破超过最大跟踪期（日线45根 / 周线30根 / 月线18根）
  · 报告区分：本次新增 / 在池跟踪 / 本次移除
  · 【v7·2026-10-18】①分角度窗口：改1 走 --window（day5/week3/month2）；改2 走 --window-gai2
     （day5/week8/month4）——改2 需「突破→回调→死叉」的演化时间，用改1 的窄窗口会把改2 全部挡掉
     （实测全市场周/月线新增 0 只改2）。②存量观察区按 --watch-max-gap 截断（day15/week8/month6），
     避免月线观察区膨胀到数百只。③周/月线「突破段大阳线」区间改为「突破日前 N 根」
     （--bigyang-lookback，默认 week6/month6；日线仍为「突破日所属金叉→突破日」）——
     月线金叉可跨 1-2 年，原口径下该条件几乎形同虚设
  · 【v6·2026-10-18】报告各节（新增/在池/移除/观察）一律按角度归类为「改1 / 改2」两组子表，
     并给出角度分布统计
  · 【v5·2026-10-18】另设「📎 存量结构观察」：结构仍有效（valid + 有突破段大阳线）但不满足入池条件
     （超新信号窗口）的标的单列展示，**不入池、不计胜率**，仅作形态跟踪
  · 【v7.2·2026-10-18】观察区同样要求「现价 < --max-price」——全表（新增/在池/移除/观察）
     价格门槛统一，不再把超价标的混进观察区
  · 【v8.9·2026-10-31】改2「不破线」严格按原公式的**短周期 M**：
     不破线 = 0.618034 × HHV(MACD, M)，M = BARSLAST(CROSS(DIF,DEA)) = 最近一次金叉以来根数；
     M=0（金叉当天）用公式作者定义的 M_SAFE=50 防窗口塌缩（仅此一处例外，不引入其它自造窗口）。
     v8.5 曾改用「突破段最高红柱」修 line 塌缩，副作用是放行了深度破势票（实例 sz002702 海欣食品：
     M=15 → 线 0.557，回调深 2.25 → 按公式「不破=FALSE」，且 MACD -1.847 < -2×0.618×CCCC(-1.114)
     属「破势」；旧算法用突破段红线 2.78 把它当成有效信号）。本版改回公式口径。
  · 【v8.8·2026-10-30】系数取精确黄金分割 0.618034（原 0.618 为截断值，少 5.5e-5，贴线会错杀）：
     影响 tp_val（2×0.618034×BL_DEEP）、line（0.618034×HHV）与突破判定，全部为 +0.0055% 量级的微调；
     可用 --k 0.618 回退旧口径。与 v8.7 的相对容差（--line-tol）叠加使用，双保险。
  · 【v8.7·2026-10-30】「不破」判定加相对容差（--line-tol，默认 0.0005=0.05%）：
     原式 0.618 是黄金分割的截断值（真值 0.618034），贴线时会产生「差 0.000047」的假跌破。
     实例 sz002343 慈文传媒 2026-10-08：回调深 1.3837884 vs 不破线 1.3837410（差 +0.0000474），
     按 0.618 判「跌破」、加容差后判「不破」成立（0.618034 亦成立）。该日 DIF 1.57/DEA 2.26
     全在水上，属典型「水上回调贴线」，后续 10-12~10-27 上涨约 +97%。
  · 【v8.5·2026-10-30】修「line（水下1倍线）塌缩」：改2 的「0.618×金叉以来最高红柱」原用 JCB（最近一次
     金叉）——若突破之后又金叉（回调结束当天），JCB 归零 → line 塌缩成当日柱值，把「水上深调后刚
     转正」的票误判成跌破线（实例 华能蒙电 600863 2026-10-30：line 实为 1.34，旧算成 0.20 →
     valid=False 出池）。改取**突破日所处上涨段**（突破日前最近一次金叉→突破日）的最高红柱。
     另新增「🔥🔥 重点信号」区块：改2·水上 + MACD 转正（gc_up）**置顶单独展示**（用户 2026-10-30 要求：
     「像华能蒙电这样由改2水上 MACD 转正的需显著表示」），表格「金叉」列同步显示 🔥水上转正，推送置顶。
  · 【v8.4·2026-10-30】修「BL_DEEP 阈值塌缩」：突破门槛 = 2×0.618×死叉以来最深绿柱，若本轮死叉
     只有 1~2 根（金叉死叉一日游），最深绿柱趋近 0 → 门槛塌成 0.04 级别，导致「今天 MACD 刚转正
     就算已突破」，把深跌后的水下反抽误判成「改1 保持强势」（实例 000410 沈阳机床）。
     修法：死叉段 < --bl-min-scb（默认3）根时，改用最近 --bl-lookback 根（默认 day60/week20/month12）
     内最深绿柱作为 BL_DEEP。实测池内 56 只仅 2 只改判（000410、000701），均属误判纠正。
  · 【v8.3·2026-10-30】移出项补齐「当时的形态」：removed 记录合并当前 eval 状态（sub/angle/DIF/DEA/
     金叉/回调深等），修掉旧池条目在移除表里显示「改2·待定」+ 空 DIF/DEA + 回调深为旧值的问题。
  · 【v8.2·2026-10-30】改2 信号「消失」分两类，第二类标注：
     ① **跌破 1 倍反转数值** → 本次移除（失败，原逻辑）
     ② **形成金叉且 MACD 转正**（gc_up = DIF>DEA 且 MACD>0）→ 「🚀 改2 转强标注」，
        不再是笼统删除。再分两种去向：
        · 已二次突破 → 角度自动转改1，仍在池按改1 跟踪（池条目标 upgrade_from=改2）
        · 转正但未二次突破 → 已出池，进转强名单观察（perf 结算原因记「金叉转正」）
     「金叉」列同步：🚀今日金叉转正 / 🚀MM-DD转正(+N) / ✅金叉未转正 / ⚠️金叉后回死叉。
  · 【v8.1·2026-10-29】池内缺失单只补取：全市场批量偶发丢股（实测 ~6%、池内约 5%），
     导致在池标的当天缺席报告且「在池 N」与「池内合计」不一致；现对池内缺失代码逐只补取（上限60）。
     另修：在池条目 update 键补上 macd_now（此前漏更新，「回调深(MACD)」对改1 会显示入池当天旧值）。
  · 【v8.0·2026-10-29】金叉标记升级为「状态 + 事件」双轨：
     状态 = jc_gap/dif_above（当前是否金叉中）；事件 = gc_mark（入池后首次金叉日期，一旦写入
     永久保留，金叉后再死叉也不清除）。「金叉」列显示 🔔今日金叉 / ✅MM-DD(+N) /
     ⚠️MM-DD金叉→回死叉 / —；⭐ = 入池后金叉过。小节额外统计「入池后曾金叉但已回死叉」。
  · 【v7.9·2026-10-29】池内改2 增加「金叉标记」（日/周/月统一，仅标记不改判定）：
     jc_gap = 距最近一次金叉（DIF 上穿 DEA）的根数，0=今日金叉；dif_above = 当前 DIF>DEA。
     表格新增「金叉」列（🔔今日金叉 / ✅金叉MM-DD(+N) / —死叉中），并新增小节
     「🔔 改2 金叉标记」把当前处于金叉状态的改2 单列（入池后金叉额外标 ⭐），
     推送摘要同步提示。金叉后若再死叉则回到「—」，历史金叉日期保留在 jc_date。
  · 【v7.8·2026-10-29】改2 按「DIF/DEA 是否在水上」拆两块（日/周/月统一，仅分类展示，不改判定）：
     **改2·水上回调** = 已死叉（MACD<0）但最新 K 线 DIF>0 且 DEA>0（水上死叉，强势回调）；
     **改2·水下回调** = 最新 K 线 DIF≤0 或 DEA≤0（真水下回调）。
     报告各节子表由 2 组变 3 组（改1 / 改2·水上 / 改2·水下），并新增「DIF/DEA」列。
  · 【v7.7·2026-10-29】用户选「信号严、跟踪稳」：改1 **入池**用 ★（AA AND MACD 上升）、
     **存续**只用 AA（MACD>0 AND MACD>2×0.618×BL_DEEP）——避免红柱缩量一天就被踢出、
     次日又重入池导致 first_date 重置、胜率统计失真。移除原因：跌破突破2倍值 / MACD 已下水。
  · 【v7.6·2026-10-29】改1 判定对齐原指标 AA + ★：**MACD>0 AND MACD>2×0.618×ABS(LLV(MACD,SCB))
     AND MACD>REF(MACD,1)**——用「当前 MACD」而非「突破以来最低值」，并要求红柱仍在放大；
     报告「回调深」列对改1 改显示「MACD 现值」，便于与「不破线(=突破2倍值)」直接对照。
  · 【v7.5·2026-10-29】用户口径：**改1（保持强势）判定改为「自突破以来 MACD 最低值 ≥ 突破2倍值」**
     （m_low ≥ 2×0.618×死叉以来最深绿柱，即「突破后不下来」、不跌回突破位）；日/周/月三周期统一。
     原口径「回踩幅度 < 0.618×金叉以来最高红柱」废止。报告「不破线」列对改1 显示突破2倍值、
     对改2 仍显示 −0.618×H；移除原因相应区分为「跌破突破2倍值」/「跌破1倍反转数值」。
  · 【v7.4·2026-10-23】取消「新信号窗口」的改动由日线**扩展到周线/月线**（三周期统一）；
     同时撤销「创业板入池」尝试（股票池回到 all_mainboard.csv）。--use-window 可整体回退。
  · 【v7.3·2026-10-23】日线**取消「新信号窗口」**（--use-window 可回退）：结构有效即入池，
     仅受最大跟踪期约束（gap ≤ MAXGAP[tf]），存量观察区随之关闭；改2 判定明确为
     「回调至水下、且 MACD 不低于 −0.618×金叉以来最高红柱」（改1 保持「回踩幅度<0.618H」）；
     死叉当日（SCB==0）不再判「无结构」，消除在池票逢死叉日被移出、次日又入池的抖动；
     --pool-file 支持逗号分隔多文件（主板 + 创业板）

口径（v4 · 2026-10-18 周/月线对齐日线）：
  · 三周期统一：改1 + 改2 双角度都收
  · 三周期统一：新信号须在窗口内（--window，默认 day=5 / week=3 / month=2）
  · 三周期统一：须有「突破段中大阳线」（≥ --big-yang-pct，默认5%）
  · 仅存的差异：最大跟踪期（日线45根 / 周线30根 / 月线18根）、数据周期与长度
用法:
  python3 reversal_daily_screener.py --tf day   --window 5 --max-price 10 --pool-file all_mainboard.csv
  python3 reversal_daily_screener.py --tf week  --max-price 10 --pool-file all_mainboard.csv
  python3 reversal_daily_screener.py --tf month --max-price 10 --pool-file all_mainboard.csv
输出: outputs/反转数值日线信号_{date}.md（day）/ outputs/反转数值周线跟踪_{date}.md（week）
      / outputs/反转数值月线跟踪_{date}.md（month）
"""
import os, sys, re, json, subprocess, argparse, shutil, time
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE)
_W = shutil.which("westock-data-skillhub")
WESTOCK = _W if _W else "npx -y westock-data-skillhub@1.0.3"
BATCH = 100    # 2026-10-23：250/批在实测中覆盖不足（返回 success 但丢股），改 100/批 + 批间退避
K = 0.618034      # v8.8：黄金分割精确值（0.618 为截断值，贴线会错杀，见 002343 2026-10-08）
BIG_YANG_PCT = 0.05    # 突破段「中大阳线」涨幅阈值（>=5%；涨停板自然满足）
POOL_DIR = os.path.join(ROOT, "data")
MAXGAP = {"day": 45, "week": 30, "month": 18}   # 最大跟踪期（根）


try:
    from md_hl import hl_prices_in_md as _hlmd
except Exception:  # 独立运行时降级（不影响报告）
    def _hlmd(s, *a, **k):
        return s


def _fetch_layer(args, timeout):
    """统一取数层（fetch.raw；免npx + 重试退避 + 超时）。不可用/空返回 -> ""（回退原实现）。
    2026-10-16 阶段3 迁移（见 docs/取数层迁移进度.md）。"""
    try:
        for _p in (BASE, ROOT):
            if _p and _p not in sys.path:
                sys.path.insert(0, _p)
        from fetch import raw as _fraw
        out = _fraw(list(args), timeout=timeout) or ""
        if out.strip() and "执行失败" not in out and "SKILL_0" not in out:
            return out
    except Exception:
        pass
    return ""


def _westock_run(args, timeout=300):
    """本地 westock CLI 兜底（fetch.raw 不可用/空返回时）。"""
    cmd = (WESTOCK.split() if isinstance(WESTOCK, str) else [WESTOCK]) + list(args)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout or ""
    except Exception:
        return ""


def ema(series, n):
    out = [series[0]]
    k = 2 / (n + 1)
    for x in series[1:]:
        out.append(x * k + out[-1] * (1 - k))
    return out


def calc_dif_dea(closes):
    e12, e26 = ema(closes, 12), ema(closes, 26)
    dif = [a / c * 100 - b / c * 100 for a, b, c in zip(e12, e26, closes)]
    dea = ema(dif, 9)
    macd = [(d - e) * 2 for d, e in zip(dif, dea)]
    return dif, dea, macd


def _line_signed(s):
    """改1->突破2倍值（2×0.618×死叉以来最深绿柱，「突破后不下来」的线）；改2->−0.618×H（水下1倍线）"""
    if s.get("angle") == "改1":
        return float(s.get("tp_val", 0))
    return -float(s.get("line", 0))


def fetch_batch(codes, period="day", limit=250):
    out = {}
    for i in range(0, len(codes), BATCH):
        batch = codes[i:i + BATCH]
        try:
            _args = ["kline", ",".join(batch), "--period", str(period), "--limit", str(limit)]
            _out = _fetch_layer(_args, 300)
            if not _out:
                _out = _westock_run(_args, 300)
            if not _out or _out.strip() == "数据为空":
                time.sleep(3)
                _out = _fetch_layer(_args, 300) or _westock_run(_args, 300)
            rm = {}
            for ln in _out.splitlines():
                m = re.match(r"\|\s*([a-z]{2}\d{6})\s*\|\s*([\d-]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)", ln)
                if m:
                    rm.setdefault(m.group(1), []).append(
                        (m.group(2), float(m.group(3)), float(m.group(4)), float(m.group(5)), float(m.group(6))))
                elif len(batch) == 1:
                    # 单只调用时 westock 输出不含 symbol 列（2026-10-23 补）
                    m2 = re.match(r"\|\s*([\d-]{10})\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)", ln)
                    if m2:
                        rm.setdefault(batch[0], []).append(
                            (m2.group(1), float(m2.group(2)), float(m2.group(3)), float(m2.group(4)), float(m2.group(5))))
            for sym, rows in rm.items():
                rows.sort(key=lambda x: x[0])
                out[sym] = rows
        except Exception as e:
            print(f"  [warn] 批{i//BATCH+1}拉取失败: {e}")
        time.sleep(0.4)
    return out


def eval_state(rows, lookback_tp=120, big_yang_pct=BIG_YANG_PCT, min_bars=80, bigyang_lookback=0,
               bl_min_scb=3, bl_lookback=0, line_tol=0.0005, entry_mode="rev"):
    """对一只股票评估当前状态: 是否'突破2倍后回调不破1倍'，且突破段含中大阳线
    返回 dict(tp_date,tp_val,red_high,pullback,line,valid,big_yang,by_date,by_gain,gap,last_date,last_close) 或 None"""
    if len(rows) < min_bars:
        return None
    closes = [r[2] for r in rows]
    dif, dea, macd = calc_dif_dea(closes)
    n = len(macd)
    JC = [False] * n; SC = [False] * n
    for i in range(1, n):
        JC[i] = dif[i] > dea[i] and dif[i - 1] <= dea[i - 1]
        SC[i] = dif[i] < dea[i] and dif[i - 1] >= dea[i - 1]
    JCB = [None] * n; SCB = [None] * n
    lj = ls = None
    for i in range(n):
        if JC[i]: lj = i
        if SC[i]: ls = i
        JCB[i] = None if lj is None else i - lj
        SCB[i] = None if ls is None else i - ls
    def _bl(idx):
        """v8.4：死叉以来最深绿柱；死叉段过短（<bl_min_scb 根）时阈值会塌缩（金叉死叉一日游），
        改用最近 bl_lookback 根内最深绿柱"""
        scb = int(SCB[idx])
        st = idx - scb if scb >= max(1, int(bl_min_scb)) else max(0, idx - max(1, int(bl_lookback or 60)))
        return abs(min(macd[st:idx + 1]))
    i = n - 1
    if SCB[i] is None or JCB[i] is None:
        return None
    bl = _bl(i)          # v8.4：阈值塌缩保护
    tp_bar = None
    for kk in range(max(1, n - lookback_tp), n):
        if SCB[kk] is None:
            continue
        b2 = _bl(kk)     # v8.4：阈值塌缩保护
        if macd[kk] > 2 * K * b2 and macd[kk] > macd[kk - 1]:
            tp_bar = kk
    if tp_bar is None:
        return None
    seg = macd[tp_bar:i + 1]
    red_high = max(seg)
    m_low = min(seg)                      # 自突破以来 MACD 最低值（可为负）
    deep = abs(m_low)
    # v8.9：改2「不破线」= 0.618034 × HHV(MACD, M)，M = 最近一次金叉以来根数（原公式短周期）
    #   M=0（金叉当天）用作者定义的 M_SAFE=50 防塌缩；不再使用「突破段」这一自造窗口
    _m = int(JCB[i]) if JCB[i] is not None else 0
    _m_eff = 50 if _m == 0 else _m
    line = K * max(macd[max(0, i - _m_eff + 1):i + 1])
    # ── 需求(2026-10-17)：突破段须出现「中大阳线」（涨幅>=big_yang_pct，涨停板自然满足）──
    #    范围 = 突破日所属「金叉」→「突破日」整段（对应底部反转的启动过程）；by_* 记录涨幅最大的那根阳线
    if bigyang_lookback and int(bigyang_lookback) > 0:
        lj_tp = max(1, tp_bar - int(bigyang_lookback) + 1)        # 突破日前 N 根（含突破日）
    else:
        lj_tp = tp_bar - (int(JCB[tp_bar]) if JCB[tp_bar] is not None else 0)
    by_idx, by_gain = None, 0.0
    for j in range(max(1, lj_tp), tp_bar + 1):
        if rows[j][2] > rows[j][1]:                       # 阳线（收 > 开）
            g = rows[j][2] / rows[j - 1][2] - 1
            if g >= big_yang_pct and g > by_gain:
                by_idx, by_gain = j, g
    big_yang = by_idx is not None
    # ── 2026-11-30 用户口径：反转 = 突破二倍 + 死叉前有阳线收盘站上「首次突破二倍那根」的价柱顶 ──
    #    改1 入池改以此为准（--entry rev，默认）；--entry old 回退「突破+MACD上升」
    _lv2 = 2 * K * bl
    _t2 = None
    for k in range((lj if lj is not None else 0) + 1, i + 1):
        if macd[k] >= _lv2:
            _t2 = k
            break
    _seg_end = i
    if ls is not None and lj is not None and ls > lj:
        _seg_end = min(i, ls)          # 已死叉 → 只统计到死叉前
    _rev_lvl, _rev_stand = None, False
    if _t2 is not None and _t2 < i:
        _rev_lvl = rows[_t2][3]        # 价柱顶（最高价）
        for k in range(_t2 + 1, _seg_end + 1):
            if rows[k][2] > rows[k][1] and rows[k][2] > _rev_lvl:
                _rev_stand = True
                break
    is_rev = (_t2 is not None) and _rev_stand
    # 入池时仍须站在突破二倍值之上（否则与「存续」条件矛盾，入池次日即被移出）
    _star_rev = is_rev and macd[i] > 0 and macd[i] > _lv2
    _star_old = macd[i] > 0 and macd[i] > 2 * K * bl and macd[i] > macd[i - 1]

    return {"tp_date": rows[tp_bar][0], "tp_val": round(2 * K * bl, 2),
            "red_high": round(red_high, 2), "pullback": round(deep, 2),
            "line": round(line, 2), "m_low": round(m_low, 2),
            "angle": ("改1" if m_low > 0 else "改2"),
            # 2026-10-29 用户口径 v7.6（日/周/月统一，对齐原指标 AA + ★ 条件）：
            #   改1（保持强势）= AA 且 MACD 上升
            #       AA := MACD>0 AND MACD > 2×0.618×ABS(LLV(MACD,SCB))（当前值仍在突破2倍值之上）
            #       即「突破后不下来、当下仍在突破位上方且红柱未缩」
            #   改2（死叉回调）= 回调至水下、且 MACD 不低于 −0.618×金叉以来最高红柱（不变）
            #   改1 存续（valid）只需 AA：MACD>0 且 MACD>2×0.618×BL_DEEP（当日红柱缩量不踢出）
            #   改1 入池（star）需 ★：AA 且 MACD>REF(MACD,1)
            "valid": ((macd[i] > 0 and macd[i] > 2 * K * bl) if m_low > 0
                      else (deep <= line * (1 + max(0.0, line_tol)))),
            "star": ((_star_rev if entry_mode == "rev" else _star_old) if m_low > 0 else None),
            "rev": bool(is_rev), "rev_stand": bool(_rev_stand),
            "rev_date": (rows[_t2][0] if _t2 is not None else ""),
            "rev_lvl": (round(_rev_lvl, 2) if _rev_lvl is not None else None),
            "rev_l2": round(_lv2, 2),
            "macd_now": round(macd[i], 2),
            # 2026-10-29 v7.8：改2 再按「DIF/DEA 是否在水上」细分（最新 K 线口径，仅分类不改判定）
            "dif_now": round(dif[i], 2), "dea_now": round(dea[i], 2),
            # 2026-10-29 v7.9：金叉标记（lj = 最近一次金叉索引；JCB[i] = 距最近金叉根数）
            "jc_gap": (None if JCB[i] is None else int(JCB[i])),
            "jc_date": (rows[lj][0] if lj is not None else ""),
            "dif_above": bool(dif[i] > dea[i]),
            # v8.2：金叉且 MACD 转正（改2 结束的第二种方式——转强）
            "gc_up": bool(dif[i] > dea[i] and macd[i] > 0),
            "sub": ("改1" if m_low > 0 else
                    ("改2·水上" if (dif[i] > 0 and dea[i] > 0) else "改2·水下")),
            "big_yang": big_yang, "by_date": (rows[by_idx][0] if by_idx is not None else ""),
            "by_gain": round(by_gain * 100, 1),
            "gap": i - tp_bar, "last_date": rows[-1][0], "last_close": round(closes[-1], 2)}


def classify_fanchou(rows, level_mode="high", tol=0.002, min_bars=80):
    """反抽细分（2026-11-29 用户口径，独立于 eval_state 的池判定，不影响原信号）

    以「最近一次金叉」为起点，以「金叉前最后一个死叉段的最深绿柱」为 1 倍反转数值 BL_REF：
      ① 金叉后 MACD 最高值 < BL_REF（量能始终没到 1 倍）→ 反抽①
      ② 突破 BL_REF 后，以首次突破那根 K 线的「价柱顶」画水平线；
         若到段末（已死叉 → 死叉前一日；未死叉 → 最新一根）都没有
         「阳线且收盘站上该线」→ 反抽②
      否则 = 价柱站稳的有效突破（type 为空，不算反抽）

    rows 元组顺序 = (date, open, close, high, low, volume)
    返回 dict(type, bl_ref, seg_hi, ratio, level, level_date, stand, stand_date,
              jc_date, jc_gap, died, last_close, last_date) 或 None
    """
    if len(rows) < min_bars:
        return None
    closes = [r[2] for r in rows]
    dif, dea, macd = calc_dif_dea(closes)
    n = len(macd)
    i = n - 1
    jc = None
    for k in range(i, 0, -1):
        if dif[k] > dea[k] and dif[k - 1] <= dea[k - 1]:
            jc = k
            break
    if jc is None or i - jc < 2:
        return None
    prev_sc = None
    for k in range(jc, 0, -1):
        if dif[k] < dea[k] and dif[k - 1] >= dea[k - 1]:
            prev_sc = k
            break
    # 死叉段过短（金叉死叉一日游）→ BL_REF 会塌缩成 0.0x，达成率虚高几千%，
    # 沿用 v8.4 的「阈值塌缩保护」：改用最近 60 根内最深绿柱
    _seglen = (jc - prev_sc) if prev_sc is not None else 0
    st = prev_sc if _seglen >= 3 else max(0, jc - 60)
    bl_ref = abs(min(macd[st:jc + 1]))
    if bl_ref <= 1e-9:
        return None
    died, seg_end = False, i
    for k in range(jc + 1, n):
        if dif[k] < dea[k] and dif[k - 1] >= dea[k - 1]:
            died, seg_end = True, k - 1
            break
    if seg_end <= jc:
        return None
    seg_hi = max(macd[jc:seg_end + 1])
    lv1, lv2 = K * bl_ref, 2 * K * bl_ref          # 一倍 / 二倍 反转数值
    ratio = seg_hi / lv2 if lv2 > 0 else 0.0       # 达成率（相对二倍）
    out = dict(type="0", bl_ref=round(bl_ref, 2), lv1=round(lv1, 2), lv2=round(lv2, 2),
               seg_hi=round(seg_hi, 2), ratio=round(ratio, 3),
               level=None, level_date="", stand=False, stand_date="",
               jc_date=rows[jc][0], jc_gap=i - jc, died=died,
               last_close=round(closes[-1], 2), last_date=rows[-1][0], pending=False)
    if seg_hi >= lv1:
        out["type"] = "①"                          # 反弹①：过一倍、未过二倍
    if seg_hi >= lv2:
        t2 = None
        for k in range(jc + 1, seg_end + 1):
            if macd[k] >= lv2:
                t2 = k
                break
        if t2 is not None:
            lvl = rows[t2][3] if level_mode == "high" else rows[t2][2]
            out["level"] = round(lvl, 2)
            out["level_date"] = rows[t2][0]
            for k in range(t2 + 1, seg_end + 1):
                if rows[k][2] > rows[k][1] and rows[k][2] > lvl * (1 + tol):
                    out["stand"] = True
                    out["stand_date"] = rows[k][0]
                    break
            out["pending"] = (t2 >= seg_end)     # 突破即段末 → 还没机会站稳，不判反弹②
            # "" = 反转（价柱站稳）｜"②" = 反弹②（到二倍但价柱未站稳）
            out["type"] = "" if (out["stand"] or out["pending"]) else "②"
    return out


def load_pool(pool_arg="", pool_file=""):
    """读股票池；--pool-file 支持逗号分隔多文件（2026-10-23 起：all_mainboard.csv,all_chinext.csv）"""
    if pool_arg:
        return [(c.strip(), "") for c in pool_arg.split(",") if c.strip()]
    names = [x.strip() for x in (pool_file or "hs300.csv").split(",") if x.strip()]
    rows, used = [], []
    for name in names:
        cands = [name] if os.path.isabs(name) else [
            os.path.join(BASE, name), os.path.join(ROOT, name), os.path.join(os.getcwd(), name)]
        fp = next((p for p in cands if os.path.exists(p)), None)
        if not fp:
            print(f"  [warn] 未找到股票池文件: {name}")
            continue
        used.append(os.path.basename(fp))
        for ln in open(fp, encoding="utf-8-sig"):
            p = ln.strip().split(",")
            if len(p) < 2:
                continue
            nm = p[1]
            if "ST" in nm.upper().replace(" ", "") or "退" in nm:
                continue
            if p[0].startswith(("sh", "sz")):
                rows.append((p[0], nm))
            elif re.match(r"^\d{6}$", p[0]):
                rows.append((("sh" if p[0].startswith("6") else "sz") + p[0], nm))
    if not rows:
        print(f"  [warn] 股票池为空: {names}")
    # 去重（多池合并时可能重叠）
    seen, uniq = set(), []
    for c, nm in rows:
        if c in seen:
            continue
        seen.add(c); uniq.append((c, nm))
    return uniq


def main():
    global K
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default="day", choices=["day", "week", "month"])
    ap.add_argument("--pool", default="")
    ap.add_argument("--pool-file", default="")
    ap.add_argument("--window", type=int, default=0,
                    help="改1（保持强势）新信号窗口(根)；默认 day=5 / week=3 / month=2")
    ap.add_argument("--window-gai2", type=int, default=0,
                    help="改2（死叉回调）新信号窗口(根)；默认 day=5 / week=8 / month=6")
    ap.add_argument("--watch-max-gap", type=int, default=0,
                    help="存量观察区最大「距突破」根数；默认 day=15 / week=8 / month=6")
    ap.add_argument("--bigyang-lookback", type=int, default=0,
                    help="大阳线区间取「突破日前N根」；默认 day=0(金叉→突破) / week=6 / month=6")
    ap.add_argument("--max-price", type=float, default=10.0)
    ap.add_argument("--k", type=float, default=0.0,
                    help="系数（默认0.618034=黄金分割精确值；传 0.618 回退旧口径）")
    ap.add_argument("--line-tol", type=float, default=0.0005,
                    help="「不破线」相对容差（默认0.0005=0.05%）：0.618 为截断值，贴线时不加容差会误判跌破")
    ap.add_argument("--bl-min-scb", type=int, default=3,
                    help="死叉段最短根数；不足则 BL_DEEP 改用 --bl-lookback 窗口内最深绿柱（v8.4 防阈值塌缩）")
    ap.add_argument("--bl-lookback", type=int, default=0,
                    help="死叉段过短时的回退窗口根数；默认 day=60 / week=20 / month=12")
    ap.add_argument("--big-yang-pct", type=float, default=5.0,
                    help="突破段「中大阳线」涨幅阈值(%)，三周期均生效（默认5.0）")
    ap.add_argument("--use-window", action="store_true",
                    help="恢复「新信号窗口」过滤（2026-10-23 起日/周/月线默认全部取消窗口）")
    ap.add_argument("--no-window", action="store_true",
                    help="（保留兼容，已默认生效）取消「新信号窗口」过滤")
    ap.add_argument("--fc-top", type=int, default=0,
                    help="反转/反弹分类区最多列出只数（反转 / 反弹② / 反弹①）；0=关闭（默认）")
    ap.add_argument("--fc-mode", default="high", choices=["high", "close"],
                    help="「价柱顶」口径：high=最高价(默认) / close=收盘价")
    ap.add_argument("--fc-jc-max", type=int, default=25,
                    help="只统计金叉后 N 根以内的反抽（默认25根）")
    ap.add_argument("--entry", default="rev", choices=["rev", "old"],
                    help="改1 入池条件：rev=反转（突破二倍+阳线站稳价柱顶，默认）/ old=原口径（突破+MACD上升）")
    ap.add_argument("--push", action="store_true")
    a = ap.parse_args()
    tf = a.tf
    WIN1 = {"day": 5, "week": 3, "month": 2}    # 改1（保持强势）新信号窗口
    WIN2 = {"day": 5, "week": 8, "month": 4}    # 改2（死叉回调）新信号窗口（需演化时间，故更宽）
    WMAX = {"day": 15, "week": 8, "month": 6}   # 存量观察区最大「距突破」根数
    BYLB = {"day": 0, "week": 6, "month": 6}    # 大阳线区间 0=金叉→突破
    win = a.window or WIN1[tf]
    win2 = a.window_gai2 or WIN2[tf]
    wmax = a.watch_max_gap or WMAX[tf]
    bylb = a.bigyang_lookback or BYLB[tf]
    _by_desc = ("突破日所属金叉→突破日" if bylb <= 0 else f"突破日前 {bylb} 根内")
    # ── 2026-10-18：周线/月线口径对齐日线，三周期一致。三个开关保留于此，便于按需回退 ──
    only2 = False       # 曾(v3)：周/月线只保留「改2」→ 现：改1 + 改2 双角度都收
    # ── 2026-10-23 用户口径：三周期（日/周/月）统一取消「新信号窗口」——结构有效即入池
    #    （改1/改2 判定照旧），仅受「最大跟踪期 MAXGAP」约束；--use-window 可回退到原窗口口径
    nowin = not a.use_window
    req_bigyang = True  # 曾(2026-10-17)：大阳线条件仅日线 → 现：三周期均要求
    period, limit = {"day": ("day", 250), "week": ("week", 130), "month": ("month", 124)}[tf]
    # 最少K线根数：月线 westock 硬上限仅 61 根（--limit 更大也无用），故门槛必须低于 61，
    # 否则月线永远返回 None（v3 时期月线实际从未产出过信号）。40 个月≈3.3 年，EMA26 已预热。
    MIN_BARS = {"day": 80, "week": 60, "month": 40}
    if a.k and a.k > 0:
        K = a.k
    BLMIN = max(1, a.bl_min_scb)
    BLLOOK = a.bl_lookback or {"day": 60, "week": 20, "month": 12}[tf]

    pool = load_pool(a.pool, a.pool_file)
    if not pool:
        print("❌ 无股票池"); return
    _mode = ("只留改2·无窗口" if only2 else
             f"不限新信号窗口(跟踪期{MAXGAP[tf]}根)" if nowin else f"窗口 改1 {win}/改2 {win2} 根")
    print(f"🔍 反转数值[{tf}] 跟踪扫描 | 标的{len(pool)}只 | {_mode}·大阳线≥{a.big_yang_pct:g}%（{_by_desc}） | 现价<{a.max_price:g}元")

    rows_map = fetch_batch([c for c, n in pool], period, limit)
    print(f"  数据就绪: {len(rows_map)}/{len(pool)}只")
    # ── v8.1（2026-10-29）：全市场批量偶发丢股（实测 ~6%，池内约 5%）→ 对「池内缺失」单只补取，
    #    避免在池标的因取数抖动当天缺席报告（口径仍为全市场，只是池内逐只兜底，上限 60 只）──
    try:
        _tk = json.load(open(os.path.join(POOL_DIR, f"reversal_pool_{tf}.json"), encoding="utf-8")).get("items", {})
    except Exception:
        _tk = {}
    _miss = [c for c in _tk if c not in rows_map][:60]
    if _miss:
        print(f"  池内缺失 {len(_miss)} 只，单只补取…")
        for _c in _miss:
            _one = fetch_batch([_c], period, limit)
            if _one.get(_c):
                rows_map[_c] = _one[_c]
        print(f"  补取后数据就绪: {len(rows_map)}/{len(pool)}只（池内覆盖 {len([c for c in _tk if c in rows_map])}/{len(_tk)}）")
    name_of = dict(pool)
    today = datetime.now().strftime("%Y-%m-%d")

    # ── 加载跟踪池 ──
    os.makedirs(POOL_DIR, exist_ok=True)
    pool_fp = os.path.join(POOL_DIR, f"reversal_pool_{tf}.json")
    try:
        tracked = json.load(open(pool_fp, encoding="utf-8")).get("items", {})
    except Exception:
        tracked = {}

    _UPD_KEYS = ("tp_date", "tp_val", "red_high", "pullback", "line", "m_low", "macd_now",
                 "angle", "sub", "dif_now", "dea_now", "jc_gap", "jc_date", "dif_above", "gc_up",
                 "big_yang", "by_date", "by_gain", "gap", "last_close", "last_date")
    added, removed, kept, watch = [], [], [], []
    fc_rows = []          # 2026-11-29：反转/反弹分类（反转 / 反弹② 到二倍未站稳 / 反弹① 仅一倍）
    upgraded = []          # v8.2：改2 结束的第二种方式——金叉+MACD 转正（转强标注）

    def _mv(cur, st, code, name, reason):
        """v8.3：移出/转强记录 = 池内旧记录 + **当前形态**（sub/angle/DIF/DEA/金叉等），
        避免旧池条目缺字段时在报告里显示「改2·待定」、空 DIF/DEA 与陈旧回调深"""
        base = {**cur}
        if st:
            base.update({k: st[k] for k in _UPD_KEYS})
        base.update({"code": code, "name": name, "reason": reason})
        return base
    for code, name in pool:
        rows = rows_map.get(code)
        if not rows:
            continue
        st = eval_state(rows, big_yang_pct=(a.big_yang_pct / 100.0 if req_bigyang else 0.0),
                        min_bars=MIN_BARS[tf], bigyang_lookback=bylb,
                        bl_min_scb=BLMIN, bl_lookback=BLLOOK, line_tol=a.line_tol,
                        entry_mode=a.entry)
        # 2026-11-29：反抽细分（独立判定，不影响入池/移除）
        if a.fc_top > 0 and rows:
            _fc = classify_fanchou(rows, level_mode=a.fc_mode, min_bars=MIN_BARS[tf])
            _fresh = True
            try:
                _fresh = (datetime.now() - datetime.strptime(_fc["last_date"], "%Y-%m-%d")).days <= 15
            except Exception:
                pass
            if (_fc and _fc["type"] in ("", "①", "②") and _fresh and _fc["jc_gap"] <= max(1, a.fc_jc_max)
                    and _fc["last_close"] < a.max_price):
                fc_rows.append({**_fc, "code": code, "name": name})
        cur = tracked.get(code)
        # 数据时效（>15天视为停牌/退市）
        if st:
            try:
                if (datetime.now() - datetime.strptime(st["last_date"], "%Y-%m-%d")).days > 15:
                    if cur:
                        removed.append(_mv(cur, st, code, name, "数据停更"))
                        tracked.pop(code, None)
                    continue
            except Exception:
                pass
        if cur:
            # 已有跟踪 → 判定去留
            if not st:
                removed.append(_mv(cur, st, code, name, "结构失效（无突破）"))
                tracked.pop(code, None)
            elif not st["valid"]:
                if st.get("angle") == "改1":
                    _mn, _tp = float(st.get("macd_now") or 0), float(st.get("tp_val") or 0)
                    _rs = ("MACD 已下水" if _mn <= 0 else "跌破突破2倍值")
                else:
                    _rs = "跌破1倍反转数值"
                removed.append(_mv(cur, st, code, name, _rs))
                tracked.pop(code, None)
            elif only2 and st["angle"] != "改2":
                removed.append(_mv(cur, st, code, name, "已非改2"))
                tracked.pop(code, None)
            elif cur.get("angle") == "改2" and st.get("angle") == "改2" and st.get("gc_up"):
                # v8.2 改2 结束·第二种：形成金叉且 MACD 转正（尚未二次突破）→ 出池、转强标注
                _it = {**cur, **{k: st[k] for k in _UPD_KEYS}, "code": code, "name": name}
                _it["upgrade_date"] = st.get("last_date") or today
                _it["up_kind"] = "转正未二次突破"
                upgraded.append(_it)
                tracked.pop(code, None)
            elif st["last_close"] >= a.max_price:
                removed.append(_mv(cur, st, code, name, "现价≥上限"))
                tracked.pop(code, None)
            elif st["gap"] > MAXGAP[tf]:
                removed.append(_mv(cur, st, code, name, "超过跟踪期"))
                tracked.pop(code, None)
            else:
                _prev_ang = cur.get("angle")
                cur.update({k: st[k] for k in _UPD_KEYS})
                cur["name"] = name
                # v8.2：改2 → 改1（金叉后二次突破）→ 转强标注，仍留在池内按改1 跟踪
                if cur.get("upgrade_from") != "改2" and _prev_ang == "改2" and st.get("angle") == "改1":
                    cur["upgrade_from"] = "改2"
                    cur["upgrade_date"] = st.get("last_date") or ""
                    upgraded.append({**cur, "code": code, "name": name, "up_kind": "二次突破转改1"})
                # v8.0：入池后发生过金叉 → 永久标记（事件型，金叉后再死叉也不清除）
                _jd, _fd = (st.get("jc_date") or ""), (cur.get("first_date") or "")
                if _jd and _fd and _jd >= _fd:
                    cur["gc_mark"] = min([x for x in ((cur.get("gc_mark") or ""), _jd) if x])
                kept.append(cur)
        else:
            # 新信号：突破2倍后回调不破1倍
            #   三周期统一（v4）：须在「新信号窗口」内（gap ≤ win）、须有突破段中大阳线、改1/改2 都收
            _entry_ok = (st.get("star") if st.get("angle") == "改1" else st["valid"]) if st else False
            ok_new = (bool(st) and _entry_ok and st["last_close"] < a.max_price
                      and (not req_bigyang or st.get("big_yang"))
                      and (not only2 or st["angle"] == "改2")
                      and (st["gap"] <= MAXGAP[tf] if nowin else st["gap"] <= (win2 if st["angle"] == "改2" else win)))
            if ok_new:
                item = {"code": code, "name": name, "first_date": today, **st}
                # v8.0：入池当日即金叉（jc_date == 入池日）→ 直接计入事件标记
                _jd0 = st.get("jc_date") or ""
                item["gc_mark"] = _jd0 if (_jd0 and _jd0 >= today) else ""
                tracked[code] = item
                added.append(item)
            elif (not nowin and bool(st) and (st.get("star") if st.get("angle") == "改1" else st["valid"])
                  and st.get("big_yang") and st["gap"] <= wmax
                  and st["last_close"] < a.max_price):   # 价格门槛与入池一致
                # 📎 存量结构观察：形态仍成立，仅因「超新信号窗口 / 现价超上限」未入池；不入池、不计胜率
                _why = []
                _w = win2 if st["angle"] == "改2" else win
                if st["gap"] > _w:
                    _why.append(f"超窗口 {st['gap']}>{_w}根")
                if st["last_close"] >= a.max_price:
                    _why.append(f"现价{st['last_close']:g}≥{a.max_price:g}")
                if _why:
                    watch.append({**st, "code": code, "name": name, "reason": "·".join(_why)})

    json.dump({"tf": tf, "updated": today, "total": len(tracked), "items": tracked},
              open(pool_fp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # ── 胜率记录：入池后 5/10/20 日表现 + 出池结算收益（data/reversal_perf_{tf}.csv）──
    perf_fp = os.path.join(POOL_DIR, f"reversal_perf_{tf}.csv")
    perf = {}
    if os.path.exists(perf_fp):
        for ln in open(perf_fp, encoding="utf-8"):
            p = ln.rstrip("\n").split(",")
            if len(p) >= 4 and p[0] != "code":
                perf[(p[0], p[3])] = p

    def _upd(code, name, first_date, rows, exit_reason=""):
        if not rows or not first_date:
            return
        idx = next((i for i, r in enumerate(rows) if r[0] == first_date), None)
        if idx is None:
            return
        if idx + 1 >= len(rows):      # 入池当日尚无次日K线 → 先占位，后续运行自动回填
            perf.setdefault((code, first_date),
                            [code, (name or "").replace(",", " "), tf, first_date, "", "", "", "", "", "", ""])
            return
        entry = rows[idx + 1][1]
        if entry <= 0:
            return
        get = lambda h: (f"{rows[idx+1+h][2]/entry-1:.4f}" if idx + 1 + h < len(rows) else "")
        exit_dt = rows[-1][0] if exit_reason else ""
        ret_exit = f"{rows[-1][2]/entry-1:.4f}" if exit_reason else ""
        old = perf.get((code, first_date), [])
        # 已记录的出池信息不被后续覆盖丢失
        perf[(code, first_date)] = [code, (name or (old[1] if len(old) > 1 else "")).replace(",", " "), tf, first_date,
                                    f"{entry:.3f}", get(5), get(10), get(20),
                                    exit_dt or (old[8] if len(old) > 8 else ""),
                                    exit_reason or (old[9] if len(old) > 9 else ""),
                                    ret_exit or (old[10] if len(old) > 10 else "")]
    for it in added + kept:
        _upd(it["code"], it["name"], it["first_date"], rows_map.get(it["code"]))
    for it in removed:
        _upd(it["code"], it["name"], it.get("first_date", ""), rows_map.get(it["code"]), it.get("reason", ""))
    # v8.2：转强出池（转正未二次突破）按「金叉转正」结算
    for it in [u for u in upgraded if u.get("up_kind") == "转正未二次突破"]:
        _upd(it["code"], it["name"], it.get("first_date", ""), rows_map.get(it["code"]), "金叉转正")
    with open(perf_fp, "w", encoding="utf-8") as f:
        f.write("code,name,tf,first_date,entry,r5,r10,r20,exit_date,exit_reason,ret_exit\n")
        for k in sorted(perf, key=lambda x: x[1]):
            f.write(",".join(str(v) for v in perf[k]) + "\n")

    def _agg(col, only_exit=False):
        vs = [float(p[col]) for p in perf.values() if len(p) > col and p[col] not in ("", None)
              and (not only_exit or p[9])]
        if not vs:
            return "—", "—", 0
        return f"{sum(1 for x in vs if x>0)/len(vs)*100:.1f}%", f"{sum(vs)/len(vs)*100:+.2f}%", len(vs)
    perf_line = "｜".join(f"{lab} 胜率{_agg(c)[0]}（均值 {_agg(c)[1]}，n={_agg(c)[2]}）"
                          for lab, c in (("5日", 5), ("10日", 6), ("20日", 7)))

    # ── 报告 ──
    lbl = {"day": "日线", "week": "周线", "month": "月线"}[tf]
    L = [f"# 🔄 反转数值·{lbl}信号跟踪（{today}）", "",
         (f"> 股票池：{a.pool_file or ('自定义' if a.pool else '沪深300')} {len(pool)}只 ｜ 现价 < {a.max_price:g}元" if only2
          else f"> 股票池：{a.pool_file or ('自定义' if a.pool else '沪深300')} {len(pool)}只 ｜ "
               + ("**不限新信号窗口**（结构有效即入池，仅受跟踪期 "
                  f"{MAXGAP[tf]} 根约束） ｜ 现价 < {a.max_price:g}元" if nowin else
                  f"新信号窗口：改1 {win} 根 / 改2 {win2} 根（{lbl}） ｜ 现价 < {a.max_price:g}元")),
         (f"> 口径：突破2倍反转数值 → 回调不破1倍反转数值；**仅保留「改2」**——突破后死叉下水、但不破水下反转数值线（−0.618×金叉以来最高红柱）；纳入不看突破窗口（当前结构构成改2即纳入）" if only2
          else f"> 口径：突破2倍反转数值后分两角度——**改1（保持强势）**：突破后 MACD 未下水；**入池**需 {'🔄反转（突破2倍 + 死叉前有阳线收盘站上「首次突破二倍那根价柱顶」，且当日仍站在突破2倍值上方）' if a.entry == 'rev' else '★ = AA（MACD>0 且 MACD>2×0.618×死叉以来最深绿柱）且 MACD 上升'}，**入池后只要 AA 仍成立即继续跟踪**（当日红柱缩量不踢出，跌破突破2倍值才移出）；**改2（死叉回调）**：突破后死叉下水、但不破水下反转数值线（−0.618×金叉以来最高红柱），再按最新 K 线 DIF/DEA 位置分 **改2·水上回调**（DIF>0 且 DEA>0）与 **改2·水下回调**（DIF≤0 或 DEA≤0）；**突破段须出现涨幅≥{a.big_yang_pct:g}% 的中大阳线（涨停板自然满足），区间={_by_desc}**；**突破2倍值**内的「死叉以来最深绿柱」若本轮死叉不足 {BLMIN} 根，改用最近 {BLLOOK} 根内最深绿柱（防阈值塌缩）；系数取黄金分割精确值 {K:g}；**不破线 = {K:g}×HHV(MACD, M)，M=最近一次金叉以来（M=0 时取 50 根）**；**不破判定含 {a.line_tol*100:g}% 相对容差**（0.618 为黄金分割截断值，贴线时不加容差会误判跌破）"),
         (f"> 跟踪规则：并入池后持续跟踪，**改1 跌破突破2倍值 / 改2 跌破1倍反转数值 即删除**（改1 存续不要求当日 MACD 上升）；另设「现价≥上限」「超跟踪期({MAXGAP[tf]}根)」移出；**不限新信号窗口**（结构有效即入池）" if nowin else
          f"> 跟踪规则：并入池后持续跟踪，**改1 跌破突破2倍值 / 改2 跌破1倍反转数值 即删除**；另设「现价≥上限」「超跟踪期({MAXGAP[tf]}根)」移出；存量观察区限「距突破≤{wmax}根」"), "",
         ((f"**本期：新增 {len(added)} ｜ 在池 {len(kept)} ｜ 移除 {len(removed)} ｜ "
           f"观察 {len(watch)} ｜ 池内合计 {len(tracked)}**" if watch else
           f"**本期：新增 {len(added)} ｜ 在池 {len(kept)} ｜ 移除 {len(removed)} ｜ 池内合计 {len(tracked)}**")
          + (f" ｜ 🚀改2转强 {len(upgraded)}" if upgraded else "")),
         f"> 📊 入池后历史胜率：{perf_line} ｜ 出池结算（跌破等）：{_agg(10, True)[0]} / 均值 {_agg(10, True)[1]}（n={_agg(10, True)[2]}）", ""]

    def tbl(rows, with_reason=False, with_first=False, reason_label="移除原因", with_angle=True):
        if not rows:
            L.append("> 无")
            L.append("")
            return
        cols = ["代码", "名称"] + (["入池日"] if with_first else []) + \
               ["最新日期", "最新价"] + (["角度"] if with_angle else []) + \
               ["突破日", "突破段阳线", "突破2倍值", "回调深(MACD)", "DIF/DEA", "金叉", "不破线(改1=2倍/改2=1倍)", "距突破"] + \
               ([reason_label] if with_reason else [])
        L.append("| " + " | ".join(cols) + " |")
        L.append("|" + "|".join(":--" if c in ("代码", "名称", "入池日", "最新日期", "角度", "突破日", "突破段阳线", "DIF/DEA", "金叉", reason_label) else "--:" for c in cols) + "|")
        for s in rows:
            cells = [s["code"], s["name"]]
            if with_first:
                cells.append(s.get("first_date", ""))
            _by = f"{s.get('by_date','')} +{s.get('by_gain',0):.1f}%" if s.get("by_date") else "—"
            cells += [s.get("last_date", ""), s.get("last_close", "")] + \
                     ([s.get("angle", "")] if with_angle else []) + \
                     [s.get("tp_date", ""), _by,
                      f"{float(s.get('tp_val', 0)):+.2f}",
                      (f"{float(s.get('macd_now', 0)):+.2f}" if s.get("angle") == "改1" else f"{float(s.get('pullback', 0)):.2f}"),
                      (f"{float(s.get('dif_now')):+.2f}/{float(s.get('dea_now')):+.2f}"
                       if s.get("dif_now") is not None and s.get("dea_now") is not None else "—"),
                      _gc(s),
                      f"{_line_signed(s):+.2f}", s.get("gap", "")]
            if with_reason:
                cells.append(s.get("reason", ""))
            L.append("| " + " | ".join(str(c) for c in cells) + " |")
        L.append("")

    ANG_LABEL = (("改1", "🅰️ 改1 · 保持强势（突破后 MACD 未下水）"),
                 ("改2·水上", "🅱️ 改2·水上回调（已死叉，但 DIF/DEA 均在 0 轴上方）"),
                 ("改2·水下", "🅲 改2·水下回调（DIF 或 DEA 已到 0 轴下方）"),
                 ("改2·待定", "🅱️ 改2 · 待定（旧池数据，下次运行自动补标注）"))

    def _sub(s):
        """子角度：改1 / 改2·水上 / 改2·水下；旧池无 sub 字段时回退为「改2·待定」"""
        v = s.get("sub")
        if v in ("改1", "改2·水上", "改2·水下"):
            return v
        return {"改1": "改1", "改2": "改2·待定"}.get(s.get("angle") or "", "其他")

    def _gc(s):
        """金叉标记（状态+事件双轨，🔥=改2·水上+MACD转正）：
        🔔今日金叉 / ✅MM-DD(+N根)  = 当前 DIF>DEA（金叉中）
        ⚠️MM-DD金叉→回死叉        = 入池后曾金叉、当前已再死叉
        —                          = 入池以来未金叉
        ⭐ = 入池日之后发生过金叉"""
        jd = s.get("jc_date") or ""
        up = bool(s.get("gc_up"))
        hot = bool(up and s.get("sub") == "改2·水上")     # v8.6 重点：水上回调 + 柱转正
        if s.get("dif_above"):
            star = "⭐" if s.get("gc_mark") else ""
            g = s.get("jc_gap")
            if g == 0:
                return ("🔥水上转正" if hot else ("🚀今日金叉转正" if up else "🔔今日金叉")) + star
            if g is not None:
                if hot:
                    return f"🔥水上转正(+{g})" + star
                return (f"🚀{jd[5:]}转正(+{g})" if up else f"✅{jd[5:]}(+{g})") + star
            return ("🔥水上转正" if hot else ("🚀金叉转正" if up else "✅金叉中")) + star
        if s.get("gc_mark"):
            return f"⚠️{(s.get('gc_mark') or '')[5:]}金叉→回死叉"
        return "—"

    def tbl_group(rows, with_reason=False, with_first=False, reason_label="移除原因"):
        """按角度归类渲染：改1 / 改2 各一张子表；组内保持传入顺序。空组不显示"""
        if not rows:
            L.append("> 无")
            L.append("")
            return
        for ang, lab in ANG_LABEL:
            sub = [s for s in rows if _sub(s) == ang]
            if not sub:
                continue
            L.append(f"### {lab} · {len(sub)} 只")
            L.append("")
            tbl(sub, with_reason=with_reason, with_first=with_first,
                reason_label=reason_label, with_angle=False)
        other = [s for s in rows if _sub(s) not in ("改1", "改2·水上", "改2·水下", "改2·待定")]
        if other:
            L.append(f"### 其他角度 · {len(other)} 只")
            L.append("")
            tbl(other, with_reason=with_reason, with_first=with_first, reason_label=reason_label)

    if fc_rows:
        _pri = {"": 0, "②": 1, "①": 2}
        fc_rows.sort(key=lambda x: (_pri.get(x["type"], 9), x["pending"], -x["ratio"], x["jc_gap"]))
        fc_rows = fc_rows[:max(1, a.fc_top)]

    _all = added + kept + watch        # 全表口径（新增 + 在池 + 存量观察；移除的不计）
    _a1 = sum(1 for s in _all if _sub(s) == "改1")
    _u2 = sum(1 for s in _all if _sub(s) == "改2·水上")
    _d2 = sum(1 for s in _all if _sub(s) == "改2·水下")
    _t2 = _u2 + _d2
    # ── 🔥🔥 v8.6 重点信号：改2·水上 + MACD 转正（置顶） ──
    _hot = [s for s in (added + kept) if s.get("sub") == "改2·水上" and s.get("gc_up")]
    if _hot:
        _hot_s = sorted(_hot, key=lambda x: (x.get("jc_gap") is None, x.get("jc_gap") or 999))
        _hot_today = sum(1 for s in _hot_s if s.get("jc_gap") == 0)
        L.append("")
        L.append(f"## 🔥🔥 重点信号 · 改2·水上 转正（{len(_hot_s)}）")
        L.append("")
        L.append(f"> **水上死叉回调 → MACD 柱重新翻红**：DIF/DEA 全程在 0 轴上方（强势区回调），"
                 f"未破水下 1 倍线，回调结束当天转正——改2 里最强的一类，优先级最高。"
                 f"本期 🔥今日转正 **{_hot_today}** 只。")
        L.append("")
        tbl(_hot_s, with_first=True, with_angle=False)
    L.append(f"> 🧭 角度分布（新增+在池+观察）：**改1 保持强势 {_a1} 只** ｜ "
             f"**改2 死叉回调 {_t2} 只**（水上 **{_u2}** / 水下 **{_d2}**）")
    L.append("")

    L.append(f"## 🆕 本次新增（{len(added)}）")
    L.append("")
    tbl_group(sorted(added, key=lambda x: x["gap"]), with_first=True)
    L.append(f"## 📌 在池跟踪（{len(kept)}）")
    L.append("")
    tbl_group(sorted(kept, key=lambda x: x["gap"]))
    # ── 🚀 v8.2：改2 信号消失的第二种方式——金叉 + MACD 转正（转强标注）──
    if upgraded:
        _k1 = [u for u in upgraded if u.get("up_kind") == "二次突破转改1"]
        _k2 = [u for u in upgraded if u.get("up_kind") == "转正未二次突破"]
        L.append(f"## 🚀 改2 转强标注（{len(upgraded)}）")
        L.append("")
        L.append(f"> 改2 信号**消失**有两种：①**跌破 1 倍反转数值** → 见「本次移除」（失败）；"
                 f"②**形成金叉且 MACD 转正** → 本节（成功转强）。本期："
                 f"已二次突破·转改1 **{len(_k1)}** 只（仍在池，按改1 跟踪）"
                 f" ｜ 转正但未二次突破 **{len(_k2)}** 只（出池，留名单观察）。")
        L.append("")
        tbl_group(sorted(upgraded, key=lambda x: x.get("upgrade_date") or "", reverse=True), with_first=True)
    # ── 🔔 改2 金叉标记：池内（含本次新增）当前处于金叉状态的改2 ──
    _gc_rows = [s for s in (added + kept) if s.get("angle") == "改2" and s.get("dif_above")]
    if _gc_rows:
        _today_n = sum(1 for s in _gc_rows if s.get("jc_gap") == 0)
        _lost = [s for s in (added + kept) if s.get("angle") == "改2"
                 and not s.get("dif_above") and s.get("gc_mark")]
        L.append(f"## 🔔 改2 金叉标记（{len(_gc_rows)}）")
        L.append("")
        L.append(f"> 池内改2 中**当前已金叉**（DIF 上穿 DEA）的标的——改2 回调结束、转强的确认信号；"
                 f"其中 🔔**今日金叉 {_today_n} 只**，⭐ = 金叉发生在入池日之后（跟踪期内新触发）。"
                 + (f"另有 **{len(_lost)} 只入池后曾金叉、现已再死叉**（⚠️ 金叉失败）："
                    + "、".join(f"{s['name']}({(s.get('gc_mark') or '')[5:]})" for s in _lost) if _lost else ""))
        L.append("")
        tbl_group(sorted(_gc_rows, key=lambda x: (x.get("jc_gap") is None, x.get("jc_gap") or 999)),
                  with_first=True)
    L.append(f"## 🗑️ 本次移除（{len(removed)}）")
    L.append("")
    tbl_group(sorted(removed, key=lambda x: x.get("pullback", 0), reverse=True), with_reason=True, with_first=True)
    if watch:
        L.append(f"## 📎 存量结构观察（{len(watch)}）")
        L.append("")
        L.append(f"> 结构仍有效（改1 未跌破突破2倍值 / 改2 未跌破1倍反转数值 + 突破段有大阳线 + **现价 < {a.max_price:g}元**），"
                 f"仅因**超出新信号窗口**未入池——不作为新信号、不计胜率，仅作形态跟踪（限「距突破≤{wmax}根」）。")
        L.append("")
        tbl_group(sorted(watch, key=lambda x: x["gap"]), with_reason=True, reason_label="未入池原因")
    if fc_rows:
        _rev = [x for x in fc_rows if x["type"] == "" and not x["pending"]]
        _b2 = [x for x in fc_rows if x["type"] == "②"]
        _b1 = [x for x in fc_rows if x["type"] == "①"]
        _pd = [x for x in fc_rows if x["pending"]]
        L.append(f"## 🔄 反转 / 反弹 分类（{len(fc_rows)}）")
        L.append("")
        L.append("> **一倍反转数值** = 0.618×BL_REF　**二倍反转数值** = 2×0.618×BL_REF（即原「突破2倍」门槛）")
        L.append("> ")
        L.append("> 🔄 **反转** = 突破二倍 + 死叉前有**阳线收盘站上**「首次突破二倍那根 K 线的价柱顶」（量价双确认）")
        L.append("> ↪️ **反弹②** = 突破二倍，但死叉前**没有**阳线站稳该水平线（价柱没跟上，假突破）")
        L.append("> ↪️ **反弹①** = 只突破一倍、没到二倍（力度不够）")
        L.append("> ")
        L.append(f"> 仅观察，不入池、不计胜率。（金叉后≤{a.fc_jc_max}根 · 价柱顶={('最高价' if a.fc_mode=='high' else '收盘价')} · 现价<{a.max_price:g}元）")
        L.append("")
        for _grp, _lab in ((_rev, "🔄 反转 · 突破二倍且阳线站稳价柱线"),
                           (_b2, "↪️ 反弹② · 突破二倍但价柱未站稳"),
                           (_b1, "↪️ 反弹① · 仅突破一倍、未到二倍"),
                           (_pd, "⏳ 待确认 · 刚突破二倍，尚无站稳机会")):
            if not _grp:
                continue
            L.append(f"### {_lab} · {len(_grp)} 只")
            L.append("")
            L.append("| 代码 | 名称 | 金叉日 | 距金叉 | 二倍反转数值 | 金叉后MACD最高 | 达成率 | 突破二倍日 / 价柱线 | 阳线站稳 | 最新价 | 段状态 |")
            L.append("|---|---|---|--:|--:|--:|--:|---|:--:|--:|---|")
            for x in _grp:
                _lv = (f"{x['level_date'][5:]} / {x['level']:.2f}" if x.get("level") else "—")
                L.append(f"| {x['code']} | {x['name']} | {x['jc_date']} | {x['jc_gap']} | {x['lv2']:.2f} | "
                         f"{x['seg_hi']:.2f} | {x['ratio']*100:.0f}% | {_lv} | "
                         f"{('✅ ' + x['stand_date'][5:]) if x.get('stand') else '❌'} | {x['last_close']} | "
                         f"{'已死叉' if x['died'] else '金叉中'} |")
            L.append("")
    L.append("---")
    L.append("> ⚠️ 量化规律统计，不构成投资建议。改1 跌破突破2倍值、改2 跌破1倍反转数值即出池。")

    os.makedirs("outputs", exist_ok=True)
    fn = {"day": f"反转数值日线信号_{today}.md", "week": f"反转数值周线跟踪_{today}.md", "month": f"反转数值月线跟踪_{today}.md"}[tf]
    fp = os.path.join("outputs", fn)
    open(fp, "w", encoding="utf-8").write(_hlmd("\n".join(L)))
    print(f"✅ [{tf}] 新增{len(added)} 在池{len(kept)} 移除{len(removed)} 观察{len(watch)} 池内{len(tracked)} | 报告: {fp} | 池: {pool_fp}")
    for s in added[:12]:
        print(f"   + [{_sub(s)}] {s['code']} {s['name']} 价{s['last_close']} 突破{s['tp_date']} MACD{s.get('macd_now',0):+.2f} vs 线{_line_signed(s):+.2f}")
    for s in removed[:8]:
        print(f"   - {s['code']} {s['name']} [{s['reason']}]")

    if a.push:
        import urllib.request, urllib.parse
        token = os.environ.get("PUSH_TOKEN", "")
        if token:
            # —— 摘要推送（只推新增/移除，明细过长则截断）——
            P = [f"## 🔄 反转数值·{lbl}跟踪 · {today}", "",
                 f"- 本次：🆕新增 **{len(added)}** ｜ 📌在池 **{len(kept)}** ｜ 🗑️移除 **{len(removed)}**",
                 f"- 池内合计：**{len(tracked)}** 只（现价<{a.max_price:g}元）",
                 f"- 📊 入池后胜率：{perf_line}"]
            P.append(f"- 🧭 角度：改1 **{_a1}** ｜ 改2·水上 **{_u2}** ｜ 改2·水下 **{_d2}**（新增+在池+观察）")
            if watch:
                P.append(f"- 📎 存量结构观察：**{len(watch)}** 只（超窗口/超价，未入池）")
            if fc_rows:
                _f1 = sum(1 for x in fc_rows if x["type"] == "①")
                _f2 = sum(1 for x in fc_rows if x["type"] == "②")
                P.append(f"- 🔄 反转/反弹：**{len(fc_rows)}** 只（反转 {sum(1 for x in fc_rows if x['type']=='' and not x['pending'])} ｜ 反弹② {_f2} ｜ 反弹① {_f1}）")
            if _gc_rows:
                if _hot:
                    P += ["", f"### 🔥🔥 重点：改2·水上 转正（{len(_hot)}）"]
                    for s in sorted(_hot, key=lambda x: (x.get("jc_gap") is None, x.get("jc_gap") or 999))[:8]:
                        P.append(f"- {s['code'][2:]} {s['name']} {s.get('last_close','')}｜突破{s.get('tp_date','')}"
                                 f"｜回调{s.get('pullback','')}/线{s.get('line','')}"
                                 f"｜DIF{s.get('dif_now','')}/DEA{s.get('dea_now','')}")
                if upgraded:
                    P.append(f"- 🚀 改2 转强：**{len(upgraded)}** 只（转改1 "
                             f"{sum(1 for u in upgraded if u.get('up_kind') == '二次突破转改1')} / "
                             f"转正未突破 {sum(1 for u in upgraded if u.get('up_kind') == '转正未二次突破')}）")
                _tn = sum(1 for s in _gc_rows if s.get("jc_gap") == 0)
                _ln = sum(1 for s in (added + kept) if s.get("angle") == "改2"
                         and not s.get("dif_above") and s.get("gc_mark"))
                P.append(f"- 🔔 改2 金叉：**{len(_gc_rows)}** 只（今日金叉 {_tn}）"
                         + (f" ｜ ⚠️金叉后回死叉 {_ln} 只" if _ln else ""))
            if added:
                P += ["", f"### 🆕 新增（{len(added)}）"]
                for s in sorted(added, key=lambda x: x["gap"])[:12]:
                    _by = f"｜阳线{s.get('by_date','')} +{s.get('by_gain',0):.1f}%" if s.get('by_date') else ""
                    P.append(f"- {s['code'][2:]} {s['name']} {s['last_close']}｜{_sub(s)}｜突破{s['tp_date']}{_by}｜MACD{s.get('macd_now',0):+.2f}/线{_line_signed(s):+.2f}")
                if len(added) > 12:
                    P.append(f"- …等共 {len(added)} 只（完整见知识库报告）")
            if upgraded:
                P += ["", f"### 🚀 改2 转强（{len(upgraded)}）"]
                for u in upgraded[:10]:
                    P.append(f"- {u['code'][2:]} {u['name']} {u.get('last_close','')}｜{u.get('up_kind','')}"
                             f"｜入池{u.get('first_date','')}｜转强{u.get('upgrade_date','')}")
            if _gc_rows:
                P += ["", f"### 🔔 改2 金叉（{len(_gc_rows)}）"]
                for s in sorted(_gc_rows, key=lambda x: (x.get("jc_gap") is None, x.get("jc_gap") or 999))[:10]:
                    P.append(f"- {s['code'][2:]} {s['name']} {s['last_close']}｜{_sub(s)}｜{_gc(s)}"
                             f"｜MACD{s.get('macd_now',0):+.2f}/线{_line_signed(s):+.2f}")
            if removed:
                P += ["", f"### 🗑️ 移除（{len(removed)}）"]
                for s in removed[:8]:
                    P.append(f"- {s['code'][2:]} {s['name']}｜{s.get('reason','')}")
                if len(removed) > 8:
                    P.append(f"- …等共 {len(removed)} 只")
            P += ["", "> 规则：改1 跌破突破2倍值 / 改2 跌破1倍反转数值 即出池；完整报告见知识库"]
            body = urllib.parse.urlencode({"token": token, "title": f"🔄 反转数值{lbl}跟踪 {today}",
                                           "content": "\n".join(P), "template": "markdown"}).encode()
            try:
                r = urllib.request.urlopen(urllib.request.Request("https://pushplus.plus/send", data=body), timeout=30)
                print(f"[pushplus] {r.read().decode()[:80]}")
            except Exception as e:
                print(f"[pushplus] 失败: {e}")


if __name__ == "__main__":
    main()
