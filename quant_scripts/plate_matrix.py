#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
plate_matrix.py —— 板块三口径并列表（财联社 × 开盘啦 × 本体系涨停）
=================================================================
回答的问题：同一个"板块/主题"，三个口径是否指向同一处？
    ① 财联社   概念涨幅 + 主力净额 + 领涨股（x-quote.cls.cn/web_quote/plate/hot_plate）
    ② 开盘啦   板块强度(0~10000 综合分) + 300W大单净额（apphq.longhuvip.com）
    ③ 本体系   当日涨停家数（按东财 hybk 行业聚合，limitup_history）

⚠️ 口径声明
1. 财联社 App「板块强度」分（如 旅游酒店 4819）为 App 端专有，网页端无公开接口；
   本脚本财联社侧取的是**概念涨幅榜 + 主力净额**（价格维度），不是强度分。
   如需记录 App 强度分，用 --cls-strength <json> 手工录入文件，本脚本会并列展示。
2. 开盘啦「强度」为 0~10000 综合分（板块内权重股+涨停家数+封单+成交额等，权重不公开），
   与财联社强度分**不可直接比数值**，只能比"谁排在前面"。
3. 三平台板块分类体系不同（财联社概念 / 开盘啦自建 / 东财行业），本脚本按"主题桶"聚合后并列，
   逐行名称不保证一一对应。

用法
----
    python3 quant_scripts/plate_matrix.py                    # 今日
    python3 quant_scripts/plate_matrix.py --date 2026-12-11
    python3 quant_scripts/plate_matrix.py --cls-strength cls_strength.json
"""
import os
import re
import sys
import json
import time
import hashlib
import argparse
import datetime
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA_WEB = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
          "Referer": "https://www.cls.cn/finance"}
UA_KPL = {"User-Agent": "lhb/5.11.0"}
KPL_URL = "https://apphq.longhuvip.com/w1/api/index.php"

# 开盘啦强度取数统一走 kpl_fetch（仓库内唯一实现，与 skill「板块资金榜」同源）
try:
    import sys as _sys, os as _os
    _d = _os.path.dirname(_os.path.abspath(__file__))
    if _d not in _sys.path:
        _sys.path.insert(0, _d)
    from kpl_fetch import fetch_kpl as _fetch_kpl_shared
except Exception:
    _fetch_kpl_shared = None

# ── 主题桶：关键词 → 桶名 ──
BUCKETS = [
    ("食品饮料", ["食品饮料", "白酒", "酿酒", "啤酒", "乳", "饮料", "调味", "预制菜", "人造肉",
                  "农业种植", "农产品", "饲料", "渔业", "水产", "烟草", "休闲食品", "种植业",
                  "复苏消费", "服务消费", "犒赏经济", "国潮消费", "首发经济", "户外运动", "消费"]),
    ("旅游酒店", ["旅游", "酒店", "景区", "冰雪", "免税", "餐饮", "演艺", "景点"]),
    ("家电", ["家电", "白色家电", "小家电", "厨电", "冰洗", "照明设备"]),
    ("零售商贸", ["零售", "商贸", "百货", "超市", "电商", "抖音小店", "商业", "贸易"]),
    ("医药医美", ["医药", "生物", "化学制药", "医疗", "疫苗", "病毒防治", "医美", "中药", "CXO"]),
    ("AI算力", ["人工智能", "算力", "AI应用", "AI智能体", "DeepSeek", "昇腾", "数据中心", "CPO",
                "大模型", "光模块", "光通信", "信创", "数字经济", "DS概念", "物理AI", "AI眼镜"]),
    ("机器人", ["机器人", "人形机器人", "减速器", "电机", "丝杠", "灵巧手"]),
    ("半导体", ["半导体", "芯片", "存储", "先进封装", "元件", "光刻", "消费电子", "PCB"]),
    ("军工航天", ["军工", "航空", "航天", "卫星", "低空经济", "商业航天", "船舶", "兵装"]),
    ("电力新能源", ["电力", "电网", "储能", "光伏", "风电", "核电", "锂电", "电池", "特高压"]),
    ("化工", ["化工", "化学原料", "制冷剂", "氟化工", "纯碱", "磷矿", "钛白粉", "塑料", "橡胶"]),
    ("汽车", ["汽车", "整车", "智驾", "汽车零部"]),
    ("传媒教育", ["传媒", "影视", "游戏", "短剧", "教育", "职业教", "出版", "广告", "就业"]),
    ("金融", ["证券", "券商", "银行", "保险", "多元金融", "金融", "AMC"]),
    ("地产基建", ["房地产", "地产", "建筑", "装修", "环境治理", "环保", "基建", "钢铁", "水泥"]),
    ("国企改革", ["国企改革", "地方国资", "国资", "央企", "中特估"]),
    ("地域", ["浙江", "广东", "江苏", "上海", "北京", "深圳", "福建", "山东", "四川",
              "安徽", "湖北", "湖南", "河南", "重庆", "天津"]),
]


# ── 题材淘金（淘股吧）──
TICAI_URL = "https://www.tgb.cn/ticai/getTiCaiList"


def fetch_ticai(timeout=20):
    """淘股吧题材淘金榜单：291 个题材，含热度/排名变化/涨停数/量比/三龙。"""
    try:
        req = urllib.request.Request(TICAI_URL, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120",
            "Referer": "https://www.tgb.cn/ticai/ranking",
            "X-Requested-With": "XMLHttpRequest"})
        d = json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore"))
        lst = (d.get("dto") or {}).get("list") or []
    except Exception:
        return []
    out = []
    for x in lst:
        lm = (x.get("listMsg") or [{}])[0] if x.get("listMsg") else {}
        out.append({
            "name": x.get("materialName"),
            "zt": x.get("limitUpStocks") or 0,
            "up": x.get("upNum") or 0, "down": x.get("downNum") or 0,
            "vr": x.get("materialAmountRatio"),
            "rank": x.get("sort"), "hist": x.get("sortHistory"),
            "hot": x.get("hotFlag") == "Y",
            "pop": lm.get("popularValue"),
            "rate": lm.get("materialRate"),
            "human": (lm.get("humanDragon") or {}).get("stockName"),
            "day": (lm.get("dayDragon") or {}).get("stockName"),
            "mid": (lm.get("middleTroops") or {}).get("stockName"),
        })
    return out


def bucket_of(name):
    if not name:
        return "其他"
    for b, kws in BUCKETS:
        if any(k in name for k in kws):
            return b
    return "其他"


# ── 财联社 ──
def _cls_sign(p):
    q = "&".join(f"{k}={v}" for k, v in sorted(p.items()))
    return hashlib.md5(hashlib.sha1(q.encode()).hexdigest().encode()).hexdigest()


def _get(url, headers, timeout=15, data=None, retries=2):
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            return json.loads(urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore"))
        except Exception:
            if i < retries - 1:
                time.sleep(1.0)
    return {}


def fetch_cls(limit=40):
    """财联社概念涨幅榜（含主力净额、领涨股）。"""
    p = {"app": "CailianpressWeb", "os": "web", "sv": "8.4.6"}
    p["sign"] = _cls_sign(p)
    url = "https://x-quote.cls.cn/web_quote/plate/hot_plate?" + "&".join(f"{k}={v}" for k, v in p.items())
    d = _get(url, UA_WEB)
    rows = []
    for it in (d.get("data") or [])[:limit]:
        leaders = it.get("up_stock") or []
        rows.append({
            "name": it.get("secu_name"), "code": it.get("secu_code"),
            "chg": round((it.get("change") or 0) * 100, 2),
            "fund": round((it.get("main_fund_diff") or 0) / 1e8, 2),
            "leader": (leaders[0].get("secu_name") if leaders else ""),
            "leader_chg": round((leaders[0].get("change") or 0) * 100, 2) if leaders else None,
        })
    return rows


def fetch_cls_plate_stocks(code):
    """财联社板块成分股（含 is_core/weight/领涨次数/流通市值）。"""
    p = {"secu_code": code, "app": "CailianpressWeb", "os": "web", "sv": "8.4.6"}
    p["sign"] = _cls_sign(p)
    url = "https://x-quote.cls.cn/web_quote/plate/stocks?" + "&".join(f"{k}={v}" for k, v in p.items())
    return _get(url, UA_WEB).get("data") or {}


# ── 开盘啦 ──
def _kpl_get(t, index, order=1, st=80):
    payload = {"c": "ZhiShuRanking", "a": "RealRankingInfo", "Type": str(t),
               "PhoneOSNew": "1", "VerSion": "5.11.0.3", "apiv": "w32",
               "st": str(st), "Index": str(index), "Order": str(order)}
    d = _get(KPL_URL, UA_KPL, data=urllib.parse.urlencode(payload).encode(), retries=2)
    return d.get("list", []) if isinstance(d, dict) else []


def fetch_kpl(sleep=0.3):
    """开盘啦板块强度（优先走共享模块 kpl_fetch）。"""
    if _fetch_kpl_shared is not None:
        try:
            r = _fetch_kpl_shared(sleep=sleep)
            if r:
                return r
        except Exception:
            pass
    m = {}
    for t in (12, 13, 14):
        for i in range(0, 3):
            for row in _kpl_get(t, i):
                if isinstance(row, list) and len(row) >= 17:
                    m.setdefault(row[1], row)
            time.sleep(sleep)
    out = []
    for name, r in m.items():
        out.append({"name": name, "strength": r[2], "chg": r[3],
                    "big300": round((r[12] or 0) / 1e8, 2)})
    return out


# ── 本体系：当日涨停 ──
def load_zt(date_str):
    for p in (f"outputs/limitup_history.json", "limitup_history.json"):
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
            rows = d.get(date_str) or d.get(date_str.replace("-", "")) or []
            if rows:
                return rows, os.path.basename(p)
        except Exception:
            pass
    return [], ""


def aggregate(date_str, cls_rows, kpl_rows, zt_rows, tc_rows=None):
    """四源 → 主题桶矩阵。"""
    tc_rows = tc_rows or []
    M = {}

    def box(b):
        return M.setdefault(b, {"cls_chg": None, "cls_fund": 0.0, "cls_plates": [],
                                "kpl_str": None, "kpl_big": 0.0, "kpl_plates": [],
                                "zt": 0, "zt_names": []})

    for r in cls_rows:
        b = bucket_of(r["name"])
        x = box(b)
        if x["cls_chg"] is None or r["chg"] > x["cls_chg"]:
            x["cls_chg"] = r["chg"]
        x["cls_fund"] += r["fund"] or 0
        x["cls_plates"].append(r["name"])
    for r in kpl_rows:
        b = bucket_of(r["name"])
        x = box(b)
        if x["kpl_str"] is None or r["strength"] > x["kpl_str"]:
            x["kpl_str"] = r["strength"]
        x["kpl_big"] += r["big300"] or 0
        x["kpl_plates"].append(r["name"])
    for r in tc_rows:
        b = bucket_of(r["name"])
        x = box(b)
        x.setdefault("tc_pop", None); x.setdefault("tc_list", [])
        if r.get("pop") is not None and (x["tc_pop"] is None or r["pop"] > x["tc_pop"]):
            x["tc_pop"] = r["pop"]
            x["tc_rank"] = r.get("rank"); x["tc_hist"] = r.get("hist")
            x["tc_hot_name"] = r["name"]; x["tc_day"] = r.get("day")
            x["tc_human"] = r.get("human"); x["tc_mid"] = r.get("mid")
        x["tc_list"].append(r["name"])
    for r in zt_rows:
        b = bucket_of(r.get("hybk") or "")
        x = box(b)
        x["zt"] += 1
        x["zt_names"].append(r.get("name"))
    # 判定：按"强口径"计数，不按"有数据"计数（避免弱数据凑成共振）
    for b, x in M.items():
        strong = 0
        if (x["cls_chg"] or -99) >= 1.0:
            strong += 1
        if (x["kpl_str"] or -9999) >= 1500:
            strong += 1
        if x.get("tc_rank") and x["tc_rank"] <= 50:
            strong += 1
        if x["zt"] >= 3:
            strong += 1
        if strong >= 3:
            x["verdict"] = "🟢 多口径共振"
        elif strong == 2:
            x["verdict"] = "⚪ 双源确认"
        elif strong == 1:
            x["verdict"] = "🟡 单源偏弱"
        else:
            x["verdict"] = "· 无强信号"
    return M


def render(date_str, M, cls_rows, kpl_rows, zt_rows, zt_src, cls_strength=None, tc_rows=None):
    tc_rows = tc_rows or []
    L = [f"# 板块四口径并列 · {date_str}", ""]
    L.append(f"> ① 财联社概念涨幅榜（{len(cls_rows)} 个概念，含主力净额/领涨股）　"
             f"② 开盘啦板块强度榜（{len(kpl_rows)} 个板块，0~10000 综合分）　"
             f"③ 本体系当日涨停（{len(zt_rows)} 只，口径 {zt_src or '缺失'}）　"
             f"④ 题材淘金（{len(tc_rows)} 个题材，含社区热度+三龙）")
    L.append("> ⚠️ 三平台分类体系不同，本表按**主题桶**聚合后并列，逐行名称不保证一一对应；"
             "强度分与涨幅不可比数值，只比排序。")
    L.append("")
    order = sorted(M.items(), key=lambda kv: (
        -sum([kv[1]["cls_chg"] is not None, kv[1]["kpl_str"] is not None, kv[1]["zt"] > 0, kv[1].get("tc_pop") is not None]),
        -(kv[1]["kpl_str"] or -99999)))
    L.append("| 主题 | 财联社涨幅% (主力净) | 开盘啦强度 (300W净) | 题材淘金热度 (排名变化) | 我方涨停 | 判定 |")
    L.append("|:---|---:|---:|---:|---:|:---|")
    for b, x in order:
        if b == "其他":
            continue
        c = f"{x['cls_chg']:+.2f} ({x['cls_fund']:+.2f})" if x["cls_chg"] is not None else "—"
        k = f"{x['kpl_str']} ({x['kpl_big']:+.2f})" if x["kpl_str"] is not None else "—"
        if x.get("tc_pop") is not None:
            _d = (x.get("tc_hist") or 0) - (x.get("tc_rank") or 0)
            _mk = f"↑{_d}" if _d > 0 else (f"↓{abs(_d)}" if _d < 0 else "—")
            t = f"{x['tc_pop']:.0f} (#{x.get('tc_rank')}{_mk})"
        else:
            t = "—"
        _zt = "n/a*" if b in ("国企改革", "地域") else str(x["zt"])
        L.append(f"| {b} | {c} | {k} | {t} | {_zt} | {x['verdict']} |")

    # 分歧提示
    L.append("")
    L.append("## 分歧提示")
    d1 = [(b, x) for b, x in M.items() if (x["kpl_str"] or -9999) >= 2000 and (x["cls_chg"] or -99) < 0.5 and x["zt"] <= 1]
    d2 = [(b, x) for b, x in M.items() if x["zt"] >= 3 and (x["kpl_str"] or -9999) < 1000]
    d3 = [(b, x) for b, x in M.items() if (x["cls_chg"] or -99) >= 2 and (x["kpl_str"] or -9999) < 500]
    L.append("- **强度先行（开盘啦强度高，但价格/涨停未跟）**：" +
             ("、".join(f"{b}(强度{x['kpl_str']},涨停{x['zt']})" for b, x in d1[:6]) or "无"))
    L.append("- **我方涨停多但开盘啦强度低（碎片化炒作，非板块性进攻）**：" +
             ("、".join(f"{b}(涨停{x['zt']},强度{x['kpl_str']})" for b, x in d2[:6]) or "无"))
    L.append("- **脉冲（财联社涨幅高但开盘啦强度低）**：" +
             ("、".join(f"{b}(涨幅{x['cls_chg']}%,强度{x['kpl_str']})" for b, x in d3[:6]) or "无"))

    if tc_rows:
        L.append("")
        L.append("## 题材淘金 · 热度榜 Top12（含三龙）")
        L.append("| # | 题材 | 热度 | 排名(变化) | 涨停 | 涨/跌 | 量比 | 人气龙头 | 日内龙 | 中军 |")
        L.append("|--:|:---|--:|:--|--:|:--|--:|:---|:---|:---|")
        for i, r in enumerate(sorted(tc_rows, key=lambda r: (r.get("rank") or 999))[:12], 1):
            _d = (r.get("hist") or 0) - (r.get("rank") or 0)
            _mk = f"↑{_d}" if _d > 0 else (f"↓{abs(_d)}" if _d < 0 else "—")
            L.append(f"| {i} | {r['name']} | {r.get('pop') or 0:.0f} | #{r.get('rank')}({_mk}) | {r.get('zt')} | "
                     f"{r.get('up')}/{r.get('down')} | {r.get('vr')} | {r.get('human') or '—'} | "
                     f"{r.get('day') or '—'} | {r.get('mid') or '—'} |")
    if cls_strength:
        L.append("")
        L.append("## 财联社 App 板块强度（人工录入，无公开接口）")
        L.append("| # | 板块 | 强度 |")
        L.append("|--:|:---|---:|")
        for i, (n, s) in enumerate(cls_strength, 1):
            L.append(f"| {i} | {n} | {s} |")
        L.append("")
        L.append("> 该分与开盘啦强度同为 0~10000 量级但**权重不同源，不可直接比数值**，只可看两边各自排序。")

    L.append("")
    L.append("> \\* n/a：主题类桶（国企改革/地域）无法用东财行业口径统计涨停数——这正是纯行业口径的盲区。")
    L.append(f"> 生成 {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}｜"
             "财联社=x-quote hot_plate；开盘啦=c=ZhiShuRanking&a=RealRankingInfo；本体系=limitup_history")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--cls-strength", default="", help="财联社 App 强度分 JSON：{\"旅游酒店\":4819,...}")
    ap.add_argument("--no-kpl", action="store_true")
    ap.add_argument("--no-ticai", action="store_true")
    a = ap.parse_args()

    cls_rows = fetch_cls()
    kpl_rows = [] if a.no_kpl else fetch_kpl()
    tc_rows = [] if a.no_ticai else fetch_ticai()
    zt_rows, zt_src = load_zt(a.date)
    cs = None
    if a.cls_strength and os.path.exists(a.cls_strength):
        try:
            d = json.load(open(a.cls_strength, encoding="utf-8"))
            cs = sorted(d.items(), key=lambda kv: -kv[1])
        except Exception:
            cs = None

    M = aggregate(a.date, cls_rows, kpl_rows, zt_rows, tc_rows)
    md = render(a.date, M, cls_rows, kpl_rows, zt_rows, zt_src, cs, tc_rows)

    os.makedirs(a.outdir, exist_ok=True)
    fp = os.path.join(a.outdir, f"板块四口径_{a.date}.md")
    with open(fp, "w", encoding="utf-8") as f:
        f.write(md)
    with open(os.path.join(a.outdir, "板块四口径_latest.json"), "w", encoding="utf-8") as f:
        json.dump({"date": a.date, "cls": cls_rows, "kpl": kpl_rows,
                   "zt_n": len(zt_rows), "ticai_n": len(tc_rows), "matrix": M}, f, ensure_ascii=False, indent=1)
    print(md)
    print(f"\n[DONE] {fp}（财联社 {len(cls_rows)} / 开盘啦 {len(kpl_rows)} / 题材淘金 {len(tc_rows)} / 涨停 {len(zt_rows)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
