#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fetch.py —— 统一取数层（第 2 层 · 取数标准化）v0.2

v0.1：`kline`（日/周/月/分钟）+ `quote`（腾讯行情）。
v0.2（2026-10-15，阶段 3）新增：
- `asfund(codes, date=None)`  资金（westock asfund）
- `board()` / `hotboard(limit)`  板块（westock board / hot board）
- `minute(code, days=None)`  分时（westock **minute** 子命令；单只）
- **磁盘缓存**（opt-in）：`FETCH_CACHE=1`（或显式 cache_dir）开启；
  防倒灌规则：只信任「最后一根 bar 日期 < 今天(北京)」的缓存（=历史已完结），
  同交易日数据一律重取；另可用 `FETCH_CACHE_TTL`（秒）显式允许同日短期复用。

统一收口历史上被反复重写的 6 件事：**批量 / 重试退避 / 免 npx / 缺口兜底 / 解析 / 缓存**。

设计约束（沿用体系既有教训）：
- kline 批量 250/批、**串行**（并发会限流丢数）；缺口小批复取 + 逐只有限兜底（≤10 只）。
- 空返回视为瞬时抖动 → 重试 2~3 次含退避（westock 批量 kline 存在随机空返回）。
- 免 npx：`shutil.which("westock-data-skillhub")` 命中则直调，否则回退 npx。
- 解析表头驱动（兼容 batch 含 symbol / 单只无 symbol，列序变化不炸）。

用法：
    from fetch import kline, quote, asfund, board, hotboard, minute
    kl = kline(["sh600519", "sz000001"], period="day", limit=250)
    kl = kline(codes, period="day", limit=250, use_cache=True)
    f  = asfund(["600519"], date="2026-10-14")
    raw = board(); raw2 = hotboard(8)
v0.3（2026-10-23）新增外部源适配器（服务「抱团瓦解监控」）：
- `ext_em_margin(codes, date)`  融资融券个股明细（东财 RPTA_WEB_RZRQ_GGMX）：融资余额、
  占流通市值比、5/10 日融资净买入 → 拥挤度
- `ext_em_report(codes, begin, end)`  个股研报列表（东财 reportapi）：评级调高/调低/首次/维持
  + 当年·次年 EPS 预测 → 盈利上修广度
详见知识库《第2层·取数层对账与设计草案_2026-10-14》。
"""
import os
import re
import json
import time
import shutil
import hashlib
import tempfile
import datetime
import subprocess
import urllib.request
import urllib.parse

_PERIOD_OK = {"day", "week", "month", "season", "year"}   # 2026-10-15 实测：本版仅支持这 5 个周期（m1 等已移除）
KLINE_BATCH = 250        # 批量大小（250/批零丢失）
GAP_BATCH = 40           # 缺口小批复取
GAP_PERSTOCK_CAP = 10    # 缺口逐只兜底上限（防退市票空耗）
TIMEOUT = 120

# ── 缓存配置 ──
# 默认放在系统临时目录（不落仓库 → 不进提交清单/不触发产物审计）；同一次 CI job 内跨 step 共享。
CACHE_DIR = (os.environ.get("FETCH_CACHE_DIR")
             or os.path.join(tempfile.gettempdir(), "bg_fetch_cache"))
_CACHE_ON = os.environ.get("FETCH_CACHE", "0").strip().lower() not in ("0", "", "false", "no")
CACHE_TTL = int(os.environ.get("FETCH_CACHE_TTL", "0") or "0")   # >0 才允许「同交易日」短期复用

WESTOCK = ([shutil.which("westock-data-skillhub")]
           if shutil.which("westock-data-skillhub")
           else ["npx", "-y", "westock-data-skillhub@1.0.3"])


def _run(args, timeout=TIMEOUT, retries=3, backoff=2.0):
    """执行 westock 命令；空返回/异常 → 退避重试。"""
    for i in range(retries):
        try:
            r = subprocess.run(WESTOCK + args, capture_output=True, text=True, timeout=timeout)
            if r.returncode == 0 and r.stdout and r.stdout.strip():
                return r.stdout
        except Exception:
            pass
        time.sleep(backoff * (i + 1))
    return ""


def chunks(seq, n):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def norm(code):
    """纯数字/带前缀 code → sh/sz/bj 前缀（asfund/minute 等子命令要求带前缀）。"""
    code = str(code).strip()
    if code.startswith(("sh", "sz", "bj", "pt")):
        return code
    if code.startswith(("6", "9", "5")):
        return "sh" + code
    if code.startswith(("4", "8")):
        return "bj" + code
    return "sz" + code


# ══════════════════════════════════════════════════════════
#  缓存层（opt-in）
# ══════════════════════════════════════════════════════════
def _today_bj():
    return (datetime.datetime.utcnow() + datetime.timedelta(hours=8)).strftime("%Y-%m-%d")


def _cache_enabled(use_cache):
    return _CACHE_ON if use_cache is None else bool(use_cache)


def _kline_cache_path(code, period, fq):
    tag = hashlib.md5(("%s|%s|%s" % (code, period, fq or "nfq")).encode("utf-8")).hexdigest()[:16]
    return os.path.join(CACHE_DIR, "kline_%s_%s_%s.json" % (period, fq or "nfq", tag))


def _read_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_cache(path, rec):
    """写缓存；防倒灌：若已有缓存最后一根 bar 日期更晚，则不覆盖。"""
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        old = _read_cache(path)
        if old:
            old_last = (old.get("bars") or [{}])[-1].get("date", "")
            new_last = (rec.get("bars") or [{}])[-1].get("date", "")
            if old_last and new_last and old_last > new_last:
                return
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
    except Exception:
        pass


def _cache_usable(rec, period, limit, fq):
    """可用性判定：只信任历史已完结的缓存（最后 bar < 今天）；TTL>0 时允许同日短期复用。"""
    if not rec or rec.get("period") != period or rec.get("fq") != fq:
        return False
    bars = rec.get("bars") or []
    if not bars:
        return False
    if rec.get("limit", 0) < limit:
        return False
    last = bars[-1].get("date", "")
    today = _today_bj()
    if last < today:
        return True
    if CACHE_TTL > 0:
        try:
            age = time.time() - float(rec.get("fetched_at") or 0)
            return 0 <= age <= CACHE_TTL
        except Exception:
            return False
    return False


# ══════════════════════════════════════════════════════════
#  K线
# ══════════════════════════════════════════════════════════
def parse_kline_txt(txt, limit=None):
    """westock kline 表格 → {code: [{date,open,high,low,close,volume,amount}, ... 升序]}。
    表头驱动（兼容 batch 含 symbol 列 / 单只无 symbol）。"""
    by, header = {}, None
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if "date" in parts:
            header = parts
            continue
        if not header or "---" in parts[0] or len(parts) < 6:
            continue
        try:
            di = header.index("date")
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", parts[di]):
                continue
            row = {"date": parts[di]}
            for key, hk in (("open", "open"), ("high", "high"), ("low", "low"),
                            ("close", "last"), ("volume", "volume"), ("amount", "amount")):
                if hk in header and header.index(hk) < len(parts):
                    try:
                        row[key] = float(parts[header.index(hk)])
                    except ValueError:
                        pass
            if "symbol" in header and header.index("symbol") < len(parts):
                sym = parts[header.index("symbol")]
            elif re.match(r"^(sh|sz|bj)\d{6}$", parts[0]):
                sym = parts[0]
            else:
                sym = ""
            by.setdefault(sym, []).append(row)
        except (ValueError, IndexError):
            pass
    for sym in by:
        by[sym].sort(key=lambda r: r["date"])
        if limit:
            by[sym] = by[sym][-limit:]
    return by


def parse_kv_table(txt):
    """westock 长表（含 symbol/code 列）→ {symbol: {列名: 值(str)}}（表头驱动）。"""
    out, header = {}, None
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if header is None:
            if ("symbol" in parts) or ("code" in parts):
                header = parts
            continue
        if "---" in parts[0]:
            continue
        if len(parts) < 2:
            continue
        try:
            sym = parts[header.index("symbol")] if "symbol" in header else parts[0]
            if not re.match(r"^[A-Za-z0-9]+$", sym or ""):
                continue
            out[sym] = {header[i]: parts[i] for i in range(min(len(header), len(parts)))}
        except (ValueError, IndexError):
            continue
    return out


def _fetch_kline_raw(codes, period, limit, fq):
    """底层：批量 + 缺口兜底，返回 {code: [bar,...]}（表头驱动解析）。"""
    def _args(batch):
        a = ["kline", ",".join(batch), "--period", period, "--limit", str(limit)]
        if fq:
            a += ["--fq", fq]
        return a

    def _fetch(batch):
        got = parse_kline_txt(_run(_args(batch)), limit=limit)
        if len(batch) == 1 and batch[0] not in got and "" in got:
            got[batch[0]] = got.pop("")
        return got

    result = {}
    for batch in chunks(codes, KLINE_BATCH):
        result.update(_fetch(batch))
        missing = [c for c in batch if c not in result]
        if missing:
            for sub in chunks(missing, GAP_BATCH):
                result.update(_fetch(sub))
            # ⭐2026-10-28 提速（消除放大器）：逐只兜底改为「缺口 ≤5 时才做，最多 GAP_PERSTOCK_CAP 只」。
            # 原逻辑每批固定逐只 10 次；全市场约 7.6% 退市票本就无数据 → 13 批 = 130+ 次纯空转 CLI，
            # 且一旦 westock 抖动，每次空转还要 3×timeout 重试 → 单批可膨胀到 300s+。
            # 这正是 2026-10-27「一统天下多周期」步骤把 quant_scan job 拖死（产物停更到 10-26）的放大器。
            rest = [c for c in missing if c not in result]
            if 0 < len(rest) <= 5:
                for c in rest[:GAP_PERSTOCK_CAP]:
                    result.update(_fetch([c]))
    return result


def kline(codes, period="day", limit=250, fq=None, use_cache=None):
    """批量 K线 → {code: [bar, ...]}；缺口逐只有限兜底；可选磁盘缓存。

    use_cache: None=跟随 env FETCH_CACHE；True/False 强制。
    缓存命中条件见 `_cache_usable`（默认只复用历史已完结数据，防倒灌）。
    """
    assert period in _PERIOD_OK, "unsupported period: %s" % period
    codes = list(codes)
    cache_on = _cache_enabled(use_cache)
    out, need = {}, list(codes)
    if cache_on:
        need = []
        for c in codes:
            rec = _read_cache(_kline_cache_path(c, period, fq))
            if rec and _cache_usable(rec, period, limit, fq):
                out[c] = rec["bars"][-limit:] if limit else rec["bars"]
            else:
                need.append(c)
    fetched = _fetch_kline_raw(need, period, limit, fq) if need else {}
    if cache_on and fetched:
        for c, bars in fetched.items():
            _write_cache(_kline_cache_path(c, period, fq),
                         {"period": period, "fq": fq, "limit": limit,
                          "bars": bars, "fetched_at": time.time(), "fetched_day": _today_bj()})
    out.update(fetched)
    return out


# ══════════════════════════════════════════════════════════
#  行情快照 / 资金 / 板块 / 分时
# ══════════════════════════════════════════════════════════
# ══════════════════════════════════════════════════════════
#  外部独立源适配器（阶段 4）
#  —— 把散落各脚本的「直连 URL + 手写解析 + 各自重试」收进本层。
# ══════════════════════════════════════════════════════════
GTIMG_URL = "https://qt.gtimg.cn/q="
GTIMG_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com"}


def parse_gtimg(raw):
    """腾讯行情响应 → {wcode: {...}}（wcode 带 sh/sz 前缀，表头=字段位）。

    字段位（实测）：1名称 3现价 4昨收 5今开 6成交量(手) 32涨跌幅% 33最高 34最低
    37成交额(万) 44流通市值(亿) 45总市值(亿) 47涨停价 48跌停价。
    """
    out = {}
    for seg in (raw or "").split(";"):
        seg = seg.strip()
        if not seg.startswith("v_") or "=" not in seg:
            continue
        try:
            wcode = seg.split("=")[0][2:].strip()
            val = seg.split('="', 1)[1].rstrip('"')
        except Exception:
            continue
        f = val.split("~")
        if len(f) < 6:
            continue

        def _f(i, d=None):
            try:
                return float(f[i])
            except Exception:
                return d
        rec = {"name": f[1], "code": f[2], "price": _f(3), "prev_close": _f(4), "open": _f(5)}
        for key, i in (("volume", 6), ("change_pct", 32), ("high", 33), ("low", 34),
                       ("amount", 37), ("mktcap_circ", 44), ("mktcap_total", 45),
                       ("limit_up", 47), ("limit_down", 48)):
            if i < len(f):
                v = _f(i)
                if v is not None:
                    rec[key] = v
        out[wcode] = rec
    return out


def ext_gtimg(codes, batch=50, timeout=20, retries=3, pause=0.0):
    """腾讯行情快照（qt.gtimg.cn，GBK，带重试）→ {wcode: {...}}。

    源：腾讯 gtimg（云 IP，不受东财反爬影响，沙箱/CI 均可用）。
    不存在的代码不返回 → 响应缺键即视为无效代码（gen_mainboard 依赖此特性）。
    """
    codes = [str(c).strip() for c in codes if str(c).strip()]
    codes = [c if c.startswith(("sh", "sz", "bj")) else norm(c) for c in codes]
    out = {}
    for batch_codes in chunks(codes, batch):
        raw = ""
        for attempt in range(retries):
            try:
                req = urllib.request.Request(GTIMG_URL + ",".join(batch_codes), headers=GTIMG_HEADERS)
                raw = urllib.request.urlopen(req, timeout=timeout).read().decode("gbk", "replace")
                if raw.strip():
                    break
            except Exception:
                pass
            time.sleep(1.5 * (attempt + 1))
        out.update(parse_gtimg(raw))
        if pause:
            time.sleep(pause)
    return out


def quote(codes):
    """腾讯行情批量快照 → {code: {name, price, prev_close, open}}（兼容旧接口）。
    新代码请优先用 `ext_gtimg`（字段更全）。"""
    full = ext_gtimg(codes)
    return {c: {"name": r["name"], "price": r.get("price"),
                "prev_close": r.get("prev_close"), "open": r.get("open")}
            for c, r in full.items()}


# ── 腾讯 fqkline：长历史（单次 ≤ ~800 根；多股 `;` 批量端点已失效）──
# 顺序即优先级：proxy 域名最稳（2026-12-12 实测 ifzq/web.ifzq 对沙箱/CI 返 501 WAF）
FQKLINE_HOSTS = [
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get",
    "https://ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
]
FQKLINE_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com"}
# 分钟线（mkline）主机，同样 proxy 优先
MKLINE_HOSTS = [
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/kline/mkline",
    "https://ifzq.gtimg.cn/appstock/app/kline/mkline",
]
_FQK_KEYS = ("qfqday", "hfqday", "day", "qfqweek", "week", "qfqmonth", "hfqmonth", "month")


def parse_fqkline(d, sym, limit=None):
    """腾讯 fqkline JSON → [bar,...] 升序；bar={date,open,close,high,low[,volume,amount(元)]}。"""
    data = d.get("data") if isinstance(d, dict) else None
    node = data.get(sym) if isinstance(data, dict) else None
    node = node if isinstance(node, dict) else {}
    kl = None
    for k in _FQK_KEYS:
        if node.get(k):
            kl = node[k]
            break
    bars = []
    for k in (kl or []):
        try:
            b = {"date": k[0], "open": float(k[1]), "close": float(k[2]),
                 "high": float(k[3]), "low": float(k[4])}
        except (ValueError, IndexError, TypeError):
            continue
        if len(k) > 5:
            try:
                b["volume"] = float(k[5])
            except (ValueError, TypeError):
                pass
        if len(k) > 8:
            try:
                b["amount"] = float(k[8]) * 10000      # 万 → 元
            except (ValueError, TypeError):
                pass
        bars.append(b)
    bars.sort(key=lambda r: r["date"])
    return bars[-limit:] if limit else bars


def _fqkline_one(sym, period, start, end, count, fq, retries=4, timeout=25):
    """单只拉取（host 轮转；收到权威响应即返回，避免对退市/空数据空耗重试）。"""
    param = "%s,%s,%s,%s,%s,%s" % (sym, period, start, end, count, fq)
    for host in FQKLINE_HOSTS:
        for attempt in range(retries):
            try:
                req = urllib.request.Request(host + "?param=" + param, headers=FQKLINE_HEADERS)
                d = json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8"))
            except Exception:
                time.sleep(1.2 * (attempt + 1))
                continue
            if isinstance(d, dict) and d.get("msg") == "param error":
                break                                   # 该 host 不认此格式 → 换 host
            return parse_fqkline(d, sym)                # 权威响应（空=退市/无数据）
    return []


def ext_fqkline(codes, period="day", start="", end="", count=800, fq="qfq", workers=1, limit=None):
    """腾讯 fqkline 长历史（前/后复权）→ {sym: [bar,...] 升序}。

    - 单次 ≤ ~800 根；更长历史用 start/end 分段多次调用。
    - ⚠️ 多股 `;` 批量端点已失效（param error）→ 本层改为「逐只 + 受控并发(≤6) + host 轮转 + 重试」，
      消费方无需再自建并发/重试。
    """
    if isinstance(codes, str):
        codes = [codes]
    codes = [c if str(c).startswith(("sh", "sz", "bj", "us", "hk", "pt")) else norm(c) for c in codes]
    out = {}

    def _one(s):
        b = _fqkline_one(s, period, start, end, count, fq)
        if b:
            out[s] = b[-limit:] if limit else b

    if workers and workers > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(int(workers), 6)) as ex:
            list(ex.map(_one, codes))
    else:
        for s in codes:
            _one(s)
    return out


# ── 新浪：hq.sinajs 行情 + 财经 7x24 快讯 ──
SINA_HQ_URL = "https://hq.sinajs.cn/list="
SINA_HQ_HEADERS = {"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"}
SINA_NEWS_URL = "https://zhibo.sina.com.cn/api/zhibo/feed?page=1&page_size={n}&zhibo_id=152"


def parse_sina_hq(raw):
    """新浪 hq.sinajs 响应 → {code: {name,open,prev_close,price,high,low,volume,amount,pct}}。

    字段位：[0]名称 [1]今开 [2]昨收 [3]现价 [4]最高 [5]最低 [8]成交量(股) [9]成交额(元)。
    """
    out = {}
    for ln in (raw or "").splitlines():
        m = re.match(r'var hq_str_(\w+)="([^"]*)"', ln.strip())
        if not m:
            continue
        code, f = m.group(1), m.group(2).split(",")
        if len(f) < 4 or not f[0]:
            continue

        def _f(i):
            try:
                return float(f[i])
            except Exception:
                return None
        prev, close = _f(2), _f(3)
        rec = {"name": f[0], "open": _f(1), "prev_close": prev, "price": close,
               "high": _f(4), "low": _f(5), "volume": _f(8), "amount": _f(9)}
        rec["pct"] = round((close - prev) / prev * 100, 2) if (close is not None and prev) else None
        out[code] = rec
    return out


def ext_sina_quote(codes, batch=60, timeout=20, retries=3):
    """新浪行情（hq.sinajs.cn，GBK，带重试）→ {code: {...}}（独立于腾讯的行情体系）。

    ⚠️ 必须带 `Referer: https://finance.sina.com.cn`。
    """
    codes = [c if str(c).startswith(("sh", "sz", "bj")) else norm(c) for c in codes]
    out = {}
    for b in chunks(codes, batch):
        raw = ""
        for i in range(retries):
            try:
                req = urllib.request.Request(SINA_HQ_URL + ",".join(b), headers=SINA_HQ_HEADERS)
                raw = urllib.request.urlopen(req, timeout=timeout).read().decode("gbk", "ignore")
                if raw.strip():
                    break
            except Exception:
                pass
            time.sleep(1.2 * (i + 1))
        out.update(parse_sina_hq(raw))
    return out


def ext_sina_news(n=8, with_time=False, timeout=18):
    """新浪财经 7x24 快讯（zhibo_id=152）→ [text] 或 [{time, text}]（with_time=True）。失败返回 []。"""
    try:
        req = urllib.request.Request(SINA_NEWS_URL.format(n=n), headers={"User-Agent": "Mozilla/5.0"})
        d = json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore"))
        lst = d.get("result", {}).get("data", {}).get("feed", {}).get("list", []) or []
    except Exception:
        return []
    out = []
    for it in lst:
        t = re.sub(r"<[^>]+>", "", it.get("rich_text", "")).strip()
        if not t:
            continue
        if with_time:
            out.append({"time": (it.get("create_time") or "")[11:16], "text": t[:80]})
        else:
            out.append(t[:80])
    return out[:n]


# ── 东方财富：涨停池（push2ex）+ 个股快照（push2delay）──
EM_ZT_URL = ("https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989"
             "&dpt=wz.ztzt&Pageindex=0&pagesize={ps}&sort=fbt%3Aasc&date={d}")
EM_STOCK_URL = ("https://push2delay.eastmoney.com/api/qt/stock/get?secid={sid}"
                "&fields=f43,f57,f58,f59,f60,f170")
EM_HEADERS = {"User-Agent": "Mozilla/5.0"}


def ext_em_ztpool(date=None, pagesize=500, timeout=25, retries=3):
    """东财涨停池（push2ex getTopicZTPool）→ data dict `{pool:[...], qdate, tc}`；失败 {}。

    date: 'YYYYMMDD' 或 'YYYY-MM-DD'；None=今天(北京)。非交易日返回 {}；未来日期会返回最近可用日(qdate)。
    pool 元素字段：c代码 n名称 p价格(×1000) zdp涨跌幅 amount额 ltsz流通市值 hs换手
    lbc连板数 fbt首封时间 lbt最后封板 fund封单 zbc炸板 hybk行业 zttj涨停统计。
    """
    d = (date or _today_bj()).replace("-", "")[:8]
    url = EM_ZT_URL.format(ps=pagesize, d=d)
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=EM_HEADERS)
            j = json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore"))
            data = j.get("data")
            return data if isinstance(data, dict) else {}
        except Exception:
            time.sleep(1.5 * (i + 1))
    return {}


def em_secid(code):
    """代码 → 东财 secid（sh→1.xxxxxx，sz→0.xxxxxx）。"""
    code = str(code).strip()
    if code.startswith("sh"):
        return "1." + code[2:]
    if code.startswith("sz"):
        return "0." + code[2:]
    return None


def ext_em_stock(code_or_secid, timeout=8):
    """东财个股快照（push2delay /api/qt/stock/get）→ {name, close, pct}；失败/无数据 None。

    ⚠️ 东财 push2/push2delay 自 2026-09-29 起对 CI 抖动 → 使用方应作为**机会源**（离线静默跳过）。
    """
    sid = code_or_secid if "." in str(code_or_secid) else em_secid(code_or_secid)
    if not sid:
        return None
    try:
        j = json.loads(urllib.request.urlopen(
            urllib.request.Request(EM_STOCK_URL.format(sid=sid), headers=EM_HEADERS),
            timeout=timeout).read().decode("utf-8", "ignore"))
        d = (j or {}).get("data") or {}
        if not d or d.get("f43") in (None, "-", 0):
            return None
        dec = int(d.get("f59") or 2)
        close = float(d["f43"]) / (10 ** dec)
        pct = float(d["f170"]) / 100 if d.get("f170") not in (None, "-") else None
        return {"name": d.get("f58"), "close": round(close, 3),
                "pct": round(pct, 2) if pct is not None else None}
    except Exception:
        return None


# ── 同花顺：v6 line（差分编码；日/周/月全历史）──
THS_URL = "http://d.10jqka.com.cn/v6/line/hs_{code}/{seg}/all.js"
THS_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/120 Safari/537.36")


def parse_ths(txt):
    """同花顺 v6 line JSONP → [bar{date,open,high,low,close}]（升序）。

    差分编码：每根 bar 4 个值 = [low, open−low, high−low, close−low]，整体除以 priceFactor；
    `dates` 为 MMDD，年份由 `sortYear`=[[year,count],...] 推得。
    """
    m = re.search(r"\((\{.*\})\)\s*;?\s*$", txt or "", re.S)
    if not m:
        return []
    try:
        j = json.loads(m.group(1))
    except Exception:
        return []
    pf = float(j.get("priceFactor", 100) or 100)
    p = [float(x) / pf for x in j["price"].split(",") if x != ""]
    dates = [x for x in j["dates"].split(",") if x]
    sy = j.get("sortYear", []) or []
    n = min(len(p) // 4, len(dates))
    full, yi, cnt = [], 0, 0
    for k in range(n):
        while yi < len(sy) and cnt >= int(sy[yi][1]):
            yi += 1
            cnt = 0
        if yi >= len(sy):
            break
        full.append("%d%s" % (int(sy[yi][0]), dates[k]))
        cnt += 1
    bars = []
    for k in range(min(n, len(full))):
        lo = p[4 * k]
        d = full[k]
        bars.append({"date": "%s-%s-%s" % (d[:4], d[4:6], d[6:8]),
                     "open": lo + p[4 * k + 1], "high": lo + p[4 * k + 2],
                     "low": lo, "close": lo + p[4 * k + 3]})
    return bars


def ext_ths_kline(code, period="day", fq="hfq", timeout=40, retries=4):
    """同花顺 v6 全历史 K 线（差分解码）→ [bar{date,open,high,low,close}] 升序。

    period: day/week/month；fq 仅对 day 生效：'hfq'→seg 02（后复权，约 2001 起全历史），
    'qfq'→seg 01（前复权）。week=11 / month=21（不复权，约 2001 起）。
    多只调用请自行用 ThreadPoolExecutor（源对并发较宽容，实测 12 workers 稳定）。
    """
    code6 = re.sub(r"^(sh|sz|bj)", "", str(code).strip())
    if period == "week":
        seg = "11"
    elif period == "month":
        seg = "21"
    else:
        seg = "01" if str(fq).lower().startswith("q") else "02"
    url = THS_URL.format(code=code6, seg=seg)
    for i in range(retries):
        try:
            t = urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent": THS_UA}),
                timeout=timeout).read().decode("utf-8", "ignore")
            if t and "quotebridge" in t:
                return parse_ths(t)
        except Exception:
            pass
        time.sleep(0.6 + 0.9 * i)
    return []


# ══════════════════════════════════════════════════════════════════
# 东财：融资融券拥挤度（datacenter）+ 研报评级/盈利预测（reportapi）
#   2026-10-23 新增（阶段 4 · 外部多源适配器，服务「抱团瓦解监控」）
#   ext_em_margin：个股融资余额 / 占流通市值比 / 5·10 日融资净买入 → 拥挤度
#   ext_em_report：个股研报列表（调高/调低/首次/维持 + 当年·次年 EPS 预测）→ 盈利上修广度
# ══════════════════════════════════════════════════════════════════
EM_DC_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
EM_RPT_URL = "https://reportapi.eastmoney.com/report/list"
EM_MARGIN_REPORT = "RPTA_WEB_RZRQ_GGMX"     # 东财两融个股明细报表（注意 RPTA_WEB_ 前缀，不是 RPT_）
EM_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120 Safari/537.36"),
    "Referer": "https://data.eastmoney.com/",
}
# ratingChange 语义 = 东财页面 data-bdcode 同值：0=调高 1=调低 2=首次 3=维持
RATING_CHANGE_TEXT = {0: "调高", 1: "调低", 2: "首次", 3: "维持"}


def _em_get(url, timeout=25, retries=3):
    """东财接口通用 GET → dict；失败退避重试后返回 {}。"""
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=EM_HEADERS)
            return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore"))
        except Exception:
            time.sleep(1.5 * (i + 1))
    return {}


def _bare(code):
    """'sh600519' / '600519.SH' / 'sz300308' → '600519' / '300308'（东财 SCODE 口径）。"""
    return str(code).strip().upper().replace("SH", "").replace("SZ", "").replace("BJ", "").replace(".", "").strip()


def _margin_row(r):
    return {
        "date": (r.get("DATE") or "")[:10],
        "code": r.get("SCODE"),
        "name": r.get("SECNAME"),
        "market": r.get("TRADE_MARKET"),
        "margin_bal": r.get("RZYE"),        # 融资余额（元）
        "short_bal": r.get("RQYE"),         # 融券余额（元）
        "total_bal": r.get("RZRQYE"),       # 融资融券余额（元）
        "bal_ratio": r.get("RZYEZB"),       # 融资余额 / 流通市值（%）
        "buy": r.get("RZMRE"),              # 融资买入额
        "net": r.get("RZJME"),              # 融资净买入
        "net5": r.get("RZJME5D"),
        "net10": r.get("RZJME10D"),
        "short_net": r.get("RQJMG"),
        "close": r.get("SPJ"),
        "pct": r.get("ZDF"),
        "mktcap": r.get("SZ"),              # 流通市值（元）
    }


def ext_em_margin(codes=None, date=None, page_size=200, timeout=25, retries=3):
    """东财融资融券个股明细 → 拥挤度数据。

    codes=None → 最新披露交易日的全市场 list[row]（单页，page_size≤500，全市场约 4900 只需翻页）
    codes=[...] → {code: row}，每只取最新一条（按 date 倒序）
    date        → 'YYYY-MM-DD'，限定某披露日

    row：date/code/name/market/margin_bal(融资余额元)/short_bal/total_bal/
         bal_ratio(融资余额占流通市值%)/buy/net(融资净买入)/net5/net10/short_net/close/pct/mktcap

    ⚠️ 两融数据 T+1 披露：最新 row 的 date 通常比今天早 1 个交易日（盘中/早间更明显）。
    实测 2026-10-23：中际旭创 300308 → date=2026-10-21 融资余额 256.58 亿、占流通市值 3.57%、
    5 日融资净买入 −28.46 亿、10 日 −65.95 亿。
    """
    flt = []
    if codes:
        lst = ",".join('"%s"' % _bare(c) for c in codes)
        flt.append("(SCODE in (%s))" % lst)
    if date:
        flt.append("(DATE='%s')" % date)
    url = ("%s?reportName=%s&columns=ALL&source=WEB&client=WEB"
           "&sortColumns=date&sortTypes=-1&pageNumber=1&pageSize=%d"
           % (EM_DC_URL, EM_MARGIN_REPORT, int(page_size)))
    if flt:
        url += "&filter=" + urllib.parse.quote("".join(flt), safe="")
    j = _em_get(url, timeout=timeout, retries=retries)
    rows = [_margin_row(r) for r in ((j.get("result") or {}).get("data") or [])]
    if not codes:
        return rows
    out = {}
    for r in rows:                                   # 已按 date 倒序 → 首条即最新
        c = r.get("code")
        if c and c not in out:
            out[c] = r
    return out


def _report_row(r):
    def _f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    rc = r.get("ratingChange")
    return {
        "date": (r.get("publishDate") or "")[:10],
        "code": r.get("stockCode"),
        "name": r.get("stockName"),
        "org": r.get("orgSName"),
        "rating": r.get("sRatingName"),
        "last_rating": r.get("lastEmRatingName"),
        "rating_change": rc,
        "rating_change_text": RATING_CHANGE_TEXT.get(rc, "?" if rc is not None else ""),
        "eps_this": _f(r.get("predictThisYearEps")),
        "eps_next": _f(r.get("predictNextYearEps")),
        "eps_next2": _f(r.get("predictNextTwoYearEps")),
        "pe_this": _f(r.get("predictThisYearPe")),
        "target_price": _f(r.get("indvAimPriceT") or r.get("indvAimPriceL")),
        "title": r.get("title"),
    }


def ext_em_report(codes=None, begin=None, end=None, page=1, page_size=100,
                  qtype=0, timeout=25, retries=3, pause=0.15):
    """东财个股研报列表 → {"hits", "total_page", "page", "data":[row]}。

    codes=None → 全市场（单页）；codes=[...] → 逐只请求后合并（每只 1 次调用，内部 0.15s 节流）
    begin/end   → 'YYYY-MM-DD'，默认最近 30 天
    qtype       → 0=个股研报（默认）｜1=行业｜2=策略｜3=宏观｜4=晨会

    row：date/code/name/org/rating/last_rating/rating_change(0调高 1调低 2首次 3维持)/
         rating_change_text/eps_this/eps_next/eps_next2/pe_this/target_price/title

    ⚠️ page_size 上限实测 100（传 200 也只回 100）；hits 为区间内总条数，可据此翻页。
    用法（盈利上修广度）：拉同一批股票近 60~90 日研报 → 按 (code, org) 取相邻两条比较
    eps_next（或 eps_this）→ 上修/下修家数；再叠加 rating_change 的调高/调低计数。
    """
    if not end:
        end = _today_bj()
    if not begin:
        begin = (datetime.datetime.strptime(end, "%Y-%m-%d") - datetime.timedelta(days=30)).strftime("%Y-%m-%d")
    base = {
        "industryCode": "*", "pageSize": int(min(page_size, 100)), "industry": "*",
        "rating": "", "ratingChange": "", "beginTime": begin, "endTime": end,
        "pageNo": int(page), "qType": int(qtype), "code": "*", "rcode": "",
        "p": int(page), "pageNum": int(page),
    }

    def _one(code=None):
        q = dict(base)
        if code:
            q["code"] = _bare(code)
        return _em_get(EM_RPT_URL + "?" + urllib.parse.urlencode(q), timeout=timeout, retries=retries)

    if not codes:
        j = _one()
        return {"hits": j.get("hits", 0), "total_page": j.get("TotalPage", 0),
                "page": int(page), "data": [_report_row(r) for r in (j.get("data") or [])]}
    rows, hits = [], 0
    for c in codes:
        j = _one(c)
        hits += (j.get("hits") or 0)
        rows.extend(_report_row(r) for r in (j.get("data") or []))
        time.sleep(pause)
    return {"hits": hits, "total_page": 0, "page": 1, "data": rows}


def margin(codes=None, **kw):
    """别名：融资融券明细（见 ext_em_margin）。"""
    return ext_em_margin(codes, **kw)


def report_list(codes=None, **kw):
    """别名：研报列表（见 ext_em_report）。"""
    return ext_em_report(codes, **kw)


def aggregate_monthly(bars):
    """日线 bars → 月线 bars（date='YYYY-MM'，OHLC 聚合，close=当月最后收盘）。"""
    mm = {}
    for b in bars or []:
        ym = b["date"][:7]
        if ym not in mm:
            mm[ym] = {"date": ym, "open": b["open"], "high": b["high"],
                      "low": b["low"], "close": b["close"]}
        else:
            m = mm[ym]
            m["high"] = max(m["high"], b["high"])
            m["low"] = min(m["low"], b["low"])
            m["close"] = b["close"]
    return [mm[k] for k in sorted(mm)]


def raw(args, timeout=TIMEOUT):
    """通用透传：直接执行 westock 子命令并返回 **原始 stdout**（不解析）。

    用途：尚未标准化为结构化函数的子命令（如板块级 `asfund --market all`、
    `board --market all` 等），先统一走本层以复用「免 npx / 重试退避 / 超时」，
    解析逻辑仍由调用方保留（包裹式适配：优先本层，失败回退本地 run）。

    args: 字符串或列表，例如 "asfund --market all" / ["asfund","--market","all"]。
    """
    if isinstance(args, str):
        args = args.split()
    return _run(list(args), timeout=timeout)


def asfund(codes, date=None):
    """westock asfund 资金流向 → {code: {列名: 值(str)}}（表头驱动）。
    ⚠️ 必须带前缀代码（内部自动 norm）；date: 'YYYY-MM-DD'（YYYYMMDD 会返空）；缺省取最新。"""
    out = {}
    codes = [norm(c) for c in codes]
    for batch in chunks(codes, 60):
        args = ["asfund", ",".join(batch)]
        if date:
            args += ["--date", date]
        out.update(parse_kv_table(_run(args, timeout=240)))
    return out


def board():
    """westock 板块（行业+概念+资金，原始 markdown 文本）。"""
    return _run(["board"])


def hotboard(limit=8):
    """westock 热门板块（原始 markdown 文本）。"""
    return _run(["hot", "board", "--limit", str(limit)])


def minute(code, days=None):
    """westock **minute** 子命令分时 → list[dict]（单只，升序）。
    列：time, price, volume, amount（days>1 时另含 date）。
    ⚠️ 仅支持单只（批量会报 code param error）。"""
    args = ["minute", norm(code)]
    if days:
        args += ["--days", str(days)]
    txt = _run(args, timeout=180)
    rows, header = [], None
    for ln in txt.splitlines():
        s = ln.strip()
        if not s.startswith("|"):
            continue
        parts = [p.strip() for p in s.strip("|").split("|")]
        if "time" in parts:
            header = parts
            continue
        if not header or "---" in parts[0]:
            continue
        try:
            row = {"time": parts[header.index("time")]}
            if "date" in header:
                row["date"] = parts[header.index("date")]
            if "price" in header:
                row["price"] = float(parts[header.index("price")])
            if "volume" in header:
                row["volume"] = float(parts[header.index("volume")])
            if "amount" in header:
                row["amount"] = float(parts[header.index("amount")])
            rows.append(row)
        except (ValueError, IndexError):
            continue
    return rows


if __name__ == "__main__":
    import sys
    codes = sys.argv[1:] or ["sh600519"]
    kl = kline(codes)
    print("kline codes:", {k: len(v) for k, v in kl.items()})
    for k, v in list(kl.items())[:1]:
        if v:
            print("  latest:", k, v[-1])
    print("quote:", quote(codes))
    print("asfund:", list(asfund(codes))[:3])
    print("minute:", minute(codes[0])[:3])
    print("board head:", (board() or "")[:80].replace("\n", " / "))
    print("hotboard head:", (hotboard(3) or "")[:80].replace("\n", " / "))
