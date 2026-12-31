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
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import beast_strength as bs  # noqa: E402

SLIM = ["code", "name", "date", "close", "rsr", "rsva", "rsv", "ssv1", "ssv2",
        "rsl1", "rsl2", "rsv_rsline", "ssv_pct", "rsv_pct", "vwap", "vwa200",
        "vwa200_slope", "vwa10", "lb10", "ub10", "dblv", "minv", "maxv",
        "gm_trend", "ss", "ants", "spng", "hold", "pivot", "pivot_days",
        "pivot_price", "dist_lb_pct", "dist_vwa_pct", "ambush_zone",
        "trend_pass", "ind", "rsr_in_ind", "w_rsv", "w_rsv144", "rps_20", "rps_60", "rps_120", "ind_l3", "ind_rsr"]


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



def tencent_kline(code, n=260):
    """腾讯 fqkline 兜底（westock 批量缺失时用）→ df(date,open,close,high,low,volume,amount)。
    2026-12-31 新增：12-31 快照缺 199 只沪深（批取空 + 补抓 2 轮仍缺），腾讯逐只全取得到。"""
    sym = norm(code)
    _hosts = ("https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get",
              "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
              "https://ifzq.gtimg.cn/appstock/app/fqkline/get")
    _hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://gu.qq.com/"}
    for k in range(2):
        for host in _hosts:
            try:
                u = "%s?param=%s,day,,,%d,qfq" % (host, sym, n)
                req = urllib.request.Request(u, headers=_hdr)
                t = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "ignore"))
                d = (t.get("data") or {}).get(sym) or {}
                rows = d.get("qfqday") or d.get("day") or []
                if len(rows) < 30:
                    continue
                rec = []
                for r in rows:
                    try:
                        rec.append((str(r[0]), float(r[1]), float(r[2]), float(r[3]),
                                    float(r[4]), float(r[5])))
                    except (ValueError, IndexError, TypeError):
                        continue
                if len(rec) < 30:
                    continue
                df = pd.DataFrame(rec, columns=["date", "open", "close", "high", "low", "volume"])
                df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)
                df["amount"] = df["close"] * df["volume"]   # 与同花顺口径一致（close*volume 近似）
                return df
            except Exception:
                continue
        time.sleep(1.5 + 1.5 * k)
    return None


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


def load_l3_map():
    """三级行业映射（东财细分板块，201 个，覆盖约 3900 只）"""
    for p in ("quant_scripts/industry_map_l3.json", "industry_map_l3.json"):
        if os.path.exists(p):
            try:
                return json.load(open(p, encoding="utf-8"))
            except Exception:
                pass
    return {}


def load_ind_map():
    """个股→行业映射（东财细分行业，单值）"""
    for p in ("quant_scripts/em_industry.json", "em_industry.json",
              "outputs/em_industry.json"):
        if os.path.exists(p):
            try:
                j = json.load(open(p, encoding="utf-8"))
                st = j.get("stocks") or j
                return {str(k).zfill(6): (v.get("ind", "") if isinstance(v, dict) else "")
                        for k, v in st.items()}
            except Exception:
                pass
    return {}


def weekly_rsv(data, weeks=50):
    """周线 RSV（周收盘在最近 N 周的区间位置）；日线聚合，日线 250 根≈50 周"""
    out = {}
    for code, (_, df) in data.items():
        try:
            d = df[["date", "close"]].copy()
            d["date"] = pd.to_datetime(d["date"])
            w = d.set_index("date")["close"].resample("W-FRI").last().dropna()
            if len(w) < 20:
                continue
            seg = w.tail(weeks)
            lo, hi = float(seg.min()), float(seg.max())
            if hi > lo:
                out[code] = round((float(w.iloc[-1]) - lo) / (hi - lo) * 100, 1)
        except Exception:
            pass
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

        def _fetch(chunk, bs):
            """分小块取数（返回 {norm(code): df}）"""
            got = {}
            for j in range(0, len(chunk), bs):
                sub = chunk[j:j + bs]
                txt = run_ws(["kline", ",".join(norm(c) for c, _ in sub),
                              "--period", "day", "--limit", str(args.days)])
                got.update(parse_md(txt))
                time.sleep(0.3)
            return got

        for i in range(0, len(plist), args.batch):
            chunk = plist[i:i + args.batch]
            got = _fetch(chunk, args.batch)
            for c, name in chunk:
                df = got.get(norm(c))
                if df is not None and len(df) >= 30:
                    out[c] = (name, df)
            print("  %s %d/%d 累计 %d  %.0fs" % (tag, min(i + args.batch, len(plist)),
                                                len(plist), len(out), time.time() - t0), flush=True)
        # 2026-12-30：补抓 —— 当日曾出现取数失败率 52.4%（2925/5584 只），快照只剩 2387 只。
        # 缺的代码用小批（25）+ 退避再抓两轮；仍缺才算真失败。
        for rnd in range(2):
            miss = [(c, n) for c, n in plist if c not in out]
            if not miss:
                break
            time.sleep(4 + 3 * rnd)
            got = _fetch(miss, 25)
            for c, name in miss:
                df = got.get(norm(c))
                if df is not None and len(df) >= 30:
                    out[c] = (name, df)
            print("  %s 补抓第 %d 轮：缺 %d → 仍缺 %d  %.0fs"
                  % (tag, rnd + 1, len(miss), len(plist) - len(out), time.time() - t0))
        # 2026-12-31：仍缺的走腾讯 fqkline 兜底（逐只、8 线程）→ 沪深覆盖 ~100%
        miss = [(c, n) for c, n in plist if c not in out]
        if miss:
            try:
                from concurrent.futures import ThreadPoolExecutor
                _got = {}

                def _tq(item):
                    c_, name_ = item
                    return c_, name_, tencent_kline(c_, max(260, args.days))

                with ThreadPoolExecutor(6) as _ex:
                    for c_, name_, df_ in _ex.map(_tq, miss):
                        if df_ is not None and len(df_) >= 30:
                            _got[c_] = (name_, df_)
                out.update(_got)
                print("  %s 腾讯兜底：缺 %d → 补回 %d → 仍缺 %d"
                      % (tag, len(miss), len(_got), len(plist) - len(out)), flush=True)
            except Exception as _te:
                print("  %s 腾讯兜底失败：%s" % (tag, _te), flush=True)
        return out

    data = grab(shsz, "沪深")
    data_bj = grab(bjp, "北交所") if bjp else {}
    data_all = dict(data)
    data_all.update(data_bj)
    print("取数完成：沪深 %d + 北交所 %d，%.0fs" % (len(data), len(data_bj), time.time() - t0), flush=True)
    fail = len(shsz) - len(data) + len(bjp) - len(data_bj)
    _tot = max(1, len(shsz) + len(bjp))
    _fr = fail * 100.0 / _tot
    print("取数成功率 %.1f%%（失败 %d/%d）" % (100 - _fr, fail, _tot), flush=True)
    if _fr > 6:
        print("::warning::取数失败率 %.1f%%（%d/%d），基准可能失真" % (_fr, fail, _tot), flush=True)

    if len(data) < 30:
        print("有效样本过少（%d），放弃" % len(data))
        return
    print("取数完成 %d 只，%.0fs" % (len(data), time.time() - t0), flush=True)

    # 基准：当日全市场收盘价算术平均（等同通达信 880003 平均股价）
    try:
        frames = [df[["date", "close"]] for _, df in data_all.values()]
        big = pd.concat(frames, ignore_index=True)
        big["close"] = pd.to_numeric(big["close"], errors="coerce")
        _big = big[big["close"] > 0]
        _g = _big.groupby("date")["close"]
        idx = _g.mean().reset_index()
        _nn = _g.count().reset_index().rename(columns={"close": "n"})
        idx = idx.merge(_nn, on="date").sort_values("date").reset_index(drop=True)
        # 2026-12-10：样本数监控——A股数量（新股/退市/停牌/取数失败）差异过大时告警并外推
        idx["n_med20"] = idx["n"].rolling(20, min_periods=5).median()
        _bad = idx[(idx["n_med20"].notna()) & (idx["n"] < idx["n_med20"] * 0.95)]
        if len(_bad):
            _t = _bad.iloc[-1]
            print(f"::warning::平均股价基准样本数异常 {len(_bad)} 日（最近 {_t['date']}: {int(_t['n'])} 只 vs 20日中位 {int(_t['n_med20'])}），当日基准可能失真", flush=True)
        _chg = idx["n"].pct_change()
        _jump = idx[_chg.abs() >= 0.03]
        if len(_jump):
            _t = _jump.iloc[-1]
            print(f"::warning::A股样本数日环比变化>=3% 共 {len(_jump)} 日（最近 {_t['date']}），建议重新获取全量列表核对", flush=True)
        try:
            idx[["date", "close", "n"]].to_csv(os.path.join(args.out, "price_base.csv"), index=False, encoding="utf-8-sig")
        except Exception:
            pass
        print("基准: 自建平均股价（等同 880003）%d 日，最新 %.2f，样本 %d 只" % (len(idx), idx["close"].iloc[-1], idx["n"].iloc[-1]), flush=True)
        # 2026-12-10：统一到平均股价基准 —— 并入 history 并导出 bench_880003.json（供 rsv_strength --bench 880003）
        try:
            import price_base as _pb
            _pb.merge(idx[["date", "close", "n"]])
            _ok = _pb.export_bench()
            print("平均股价基准已并入 history，bench_880003.json=%s" % ("OK" if _ok else "跳过(样本不足)"), flush=True)
        except Exception as _pe:
            print("::warning::price_base 落盘失败: %s" % _pe, flush=True)
        _base_map = dict(zip(idx["date"].astype(str), idx["close"]))
    except Exception as e:
        _base_map = {}
        print("自建基准失败，回退上证指数: %s" % e)
        try:
            idx = bs.fetch_index("1A0001")
        except Exception as e2:
            print("指数获取失败: %s" % e2)
            return

    latest = max(str(df["date"].iloc[-1]) for _, df in data.values())
    cut = (pd.Timestamp(latest) - pd.Timedelta(days=5)).strftime("%Y-%m-%d")
    # 上市满一年过滤（新股会污染横截面分位）
    data_snap = {c: v for c, v in data.items() if len(v[1]) >= 250}
    print("上市满一年过滤：%d → %d 只" % (len(data), len(data_snap)), flush=True)

    snap = bs.build_snapshot(data_snap, idx, N=args.n, min_date=cut, exclude_st=True)
    if snap.empty:
        print("快照为空")
        return

    # 多周期 RPS（涨幅横截面分位，等价通达信扩展数据 RPS1-5 思路）
    for _N in (20, 60, 120):
        _rets = {}
        for _c, (_, _df) in data_snap.items():
            try:
                _cl = _df["close"].astype(float)
                if len(_cl) > _N:
                    _rets[_c] = (_cl.iloc[-1] / _cl.iloc[-1 - _N] - 1) * 100
            except Exception:
                pass
        _col = "rps_%d" % _N
        snap[_col] = snap["code"].astype(str).map(_rets).astype(float)
        snap[_col] = (snap[_col].rank(pct=True) * 100).round(1)
    print("多周期RPS 计算完成（20/60/120）", flush=True)

    # 行业归属 + 行业内分位
    ind_map = load_ind_map()
    l3_map = load_l3_map()
    if ind_map:
        snap["ind"] = snap["code"].astype(str).str.zfill(6).map(
            lambda c: ind_map.get(c) or "未分类")
        snap["rsr_in_ind"] = snap.groupby("ind")["rsr"].transform(
            lambda x: x.rank(pct=True) * 100).round(1)
        print("行业映射覆盖 %d/%d 只，行业数 %d"
              % (int((snap["ind"] != "未分类").sum()), len(snap), snap["ind"].nunique()), flush=True)
    else:
        snap["ind"] = "未分类"
        snap["rsr_in_ind"] = 50.0

    # 周线 RSV（50 周，日线聚合）
    try:
        wmap = weekly_rsv(data)
        snap["w_rsv"] = snap["code"].map(wmap)
        print("周线RSV(50周) 覆盖 %d 只" % int(snap["w_rsv"].notna().sum()), flush=True)
    except Exception as e:
        snap["w_rsv"] = None
        print("周线RSV失败: %s" % e, flush=True)

    # 三级行业归属（优先 L3，回退 em_ind）——行业 RSR 用它
    if l3_map or ind_map:
        snap["ind_l3"] = snap["code"].astype(str).str.zfill(6).map(
            lambda c: l3_map.get(c) or ind_map.get(c) or "未分类")
        print("三级行业覆盖 %d/%d 只，行业数 %d"
              % (int(snap["ind_l3"].notna().sum()), len(snap), snap["ind_l3"].nunique()), flush=True)
    else:
        snap["ind_l3"] = "未分类"

    # 周线 RSV 144（周更产物，存在则合并）
    for _p in ("outputs/weekly_rsv_144.csv", "weekly_rsv_144.csv"):
        if os.path.exists(_p):
            try:
                _w = pd.read_csv(_p, dtype={"code": str})
                _m = dict(zip(_w["code"].astype(str).str.zfill(6), _w["w_rsv144"]))
                snap["w_rsv144"] = snap["code"].astype(str).str.zfill(6).map(_m)
                print("周线RSV144 合并 %d 只（%s）" % (int(snap["w_rsv144"].notna().sum()), _p), flush=True)
            except Exception as _e:
                print("周线RSV144 合并失败: %s" % _e, flush=True)
            break
    else:
        snap["w_rsv144"] = None

    # 自建细分行业指数（与个股同一套行业分类）→ 行业 RSR → 个股关联
    try:
        import os as _osr
        _by = {}
        for _c, (_nm, _df) in data_snap.items():
            _i = None
            _c6 = str(_c).zfill(6)
            if l3_map:
                _i = l3_map.get(_c6) or (ind_map.get(_c6) if ind_map else None)
            elif ind_map:
                _i = ind_map.get(_c6)
            if not _i:
                continue
            _by.setdefault(_i, []).append(_df[["date", "close", "amount"]])
        _rows = []
        for _i, _dfs in _by.items():
            if len(_dfs) < 5:
                continue
            _all = pd.concat([d.assign(date=d["date"].astype(str)) for d in _dfs], ignore_index=True)
            _ag = _all.groupby("date").agg(close=("close", "mean"), amount=("amount", "sum")).reset_index()
            _ag = _ag.sort_values("date").reset_index(drop=True)
            if len(_ag) < 160:
                continue
            _c = _ag["close"].astype(float)
            _a = _ag["amount"].astype(float)
            _vwa = (_c * _a).rolling(144).sum() / _a.rolling(144).sum()
            _ssv = float(((_c - _vwa) / _vwa * 100).iloc[-1])
            _seg = _c.tail(144)
            _lo, _hi = float(_seg.min()), float(_seg.max())
            if not (_hi > _lo) or not np.isfinite(_ssv):
                continue
            _rsv = (_c.iloc[-1] - _lo) / (_hi - _lo) * 100
            # RSVA行业 = (RSV1 + RSV2)/2；RS = 行业净值 / 全A平均股价（880003 口径）
            _rsv2 = float("nan")
            try:
                if _base_map:
                    _bd = [_base_map.get(str(x)) for x in _ag["date"]]
                    _rs = pd.Series([float(a) / float(b) if (b and float(b) > 0) else np.nan
                                     for a, b in zip(_c.values, _bd)]).ffill()
                    _lo2, _hi2 = _rs.tail(144).min(), _rs.tail(144).max()
                    if _hi2 > _lo2:
                        _rsv2 = (float(_rs.iloc[-1]) - float(_lo2)) / (float(_hi2) - float(_lo2)) * 100
            except Exception:
                pass
            _rsva_ind = (float(_rsv) + _rsv2) / 2 if _rsv2 == _rsv2 else float(_rsv)
            _rows.append({"ind": _i, "n": len(_dfs), "close": round(float(_c.iloc[-1]), 2),
                          "ssv": round(_ssv, 1), "rsv": round(float(_rsv), 1),
                          "rsva_ind": round(float(_rsva_ind), 1)})
        if len(_rows) >= 20:
            _ird = pd.DataFrame(_rows)
            _ird["ssv_pct"] = _ird["ssv"].rank(pct=True) * 100
            _ird["rsv_pct"] = _ird["rsv"].rank(pct=True) * 100
            # 【2026-12-10 对齐原文 2.0】行业 RSR = (SSV1分位 + RSVA行业)/2，等权
            _ird["rsr"] = ((_ird["ssv_pct"] + _ird["rsva_ind"]) / 2).round(1)
            _ird["rsr_legacy"] = (0.6 * _ird["ssv_pct"] + 0.4 * _ird["rsv_pct"]).round(1)
            _ird = _ird.sort_values("rsr", ascending=False)
            _osr.makedirs(args.out, exist_ok=True)
            _ird.to_csv(_osr.path.join(args.out, "industry_rsr_self.csv"),
                        index=False, encoding="utf-8-sig")
            _m2 = dict(zip(_ird["ind"], _ird["rsr"]))
            snap["ind_rsr"] = snap["ind_l3"].map(_m2)
            print("自建细分行业RSR %d 个（与个股同源），个股覆盖 %d 只"
                  % (len(_ird), int(snap["ind_rsr"].notna().sum())), flush=True)
        else:
            print("自建行业指数样本不足（%d 个行业），跳过" % len(_rows), flush=True)
            snap["ind_rsr"] = None
    except Exception as _e:
        print("自建行业RSR失败: %s" % _e, flush=True)
        snap["ind_rsr"] = None

    # 行业强度聚合（用过滤前全量，保证行业口径代表全体成分股）
    try:
        _g = snap.groupby("ind_l3")
        _ind = pd.DataFrame({
            "n": _g.size(),
            "rsr_med": _g["rsr"].median().round(1),
            "hi85_pct": _g["rsr"].apply(lambda x: (x >= 85).mean() * 100).round(1),
            "rsva_med": _g["rsva"].median().round(1),
            "trend_pct": _g["trend_pass"].apply(lambda x: (x == True).mean() * 100).round(1),
        }).reset_index().rename(columns={"ind_l3": "ind"})
        _ind = _ind[(_ind["ind"] != "未分类") & (_ind["n"] >= 5)].sort_values("rsr_med", ascending=False)
        os.makedirs(args.out, exist_ok=True)
        _ind.to_csv(os.path.join(args.out, "industry_strength.csv"), index=False, encoding="utf-8-sig")
        print("行业强度 %d 个（全量口径）→ %s" % (len(_ind), os.path.join(args.out, "industry_strength.csv")), flush=True)
    except Exception as e:
        print("行业强度聚合失败: %s" % e, flush=True)

    # 体积控制：只保留 RSR>=40（约 2500 行）
    before = len(snap)
    _meta = {"date": str(snap["date"].iloc[0]) if "date" in snap.columns else "",
             "n_total": int(before), "avg_price": round(float(idx["close"].iloc[-1]), 2),
             "n_universe": int(len(shsz) + len(bjp)),
             "n_universe_hs": int(len(shsz)),
             "n_universe_bj": int(len(bjp)),
             "ind_covered": int((snap["ind"] != "未分类").sum())}
    try:
        os.makedirs(args.out, exist_ok=True)
        json.dump(_meta, open(os.path.join(args.out, "snapshot_meta.json"), "w",
                              encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass
    # 2026-12-30：主快照只留 RSR≥40（体积控制）→ 另写一份「低 RSR 补全表」(code,name,rsr[,ind,ind_l3,ind_rsr])；
    # 供 三轨看板 等消费方区分「RSR<40」与「无数据」（避免一律显示 —）
    try:
        _lcols = [c for c in ("code", "name", "rsr", "ind", "ind_l3", "ind_rsr")
                  if c in snap.columns]
        _low = snap[snap["rsr"].astype(float) < 40][_lcols].copy()
        _low.to_csv(os.path.join(args.out, "strength_rsr_low.csv"), index=False, encoding="utf-8-sig")
        print("低 RSR 补全表：%d 只 → %s" % (len(_low), os.path.join(args.out, "strength_rsr_low.csv")), flush=True)
    except Exception as _e:
        print("[warn] 写 strength_rsr_low.csv 失败：%s" % _e, flush=True)
    snap = snap[snap["rsr"].astype(float) >= 40].copy()
    print("快照体积控制：%d → %d 只（保留 RSR≥40）" % (before, len(snap)), flush=True)

    os.makedirs(args.out, exist_ok=True)
    _meta["n_kept"] = int(len(snap))
    try:
        json.dump(_meta, open(os.path.join(args.out, "snapshot_meta.json"), "w",
                              encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass

    cols = [c for c in SLIM if c in snap.columns]
    path = os.path.join(args.out, "strength_snapshot.csv")
    snap[cols].to_csv(path, index=False, encoding="utf-8-sig")

    rsr = snap["rsr"].astype(float)
    hi = int((rsr >= 85).sum())
    print("完成：%d 只有效，数据日 %s，RSR 中位 %.1f，≥85 共 %d 只（%.1f%%）→ %s"
          % (len(snap), snap["date"].max(), rsr.median(), hi, hi * 100.0 / len(snap), path))


if __name__ == "__main__":
    main()
