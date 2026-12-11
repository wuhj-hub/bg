#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
news_board.py —— 当日「消息面 → 题材映射 → 盘面验证」板块
=========================================================
盘后把当日财经快讯（新浪 7x24 + 东方财富快讯）按「国内政策 / 产业 / 公司 / 海外」分类与重要度排序，
映射到 A 股题材（概念）标签，再用当日涨停数据验证「消息有没有被盘面兑现」，产出：

    outputs/消息面_{YYYY-MM-DD}.md     人读版（复盘报告直接引用）
    outputs/消息面_latest.json         机读版（供 gen_review_report 等消费）

分工（避免与 limitup_concept_rank 的 GLM 催化链重复）
-----------------------------------------------------
- 本模块（news_board）：管「**消息是否被盘面兑现**」——规则化取数 + 题材映射 + 涨停家数验证，可回测。
- limitup_concept_rank 的 GLM 章节：管「**概念能否持续**」——生成式梳理催化剂/持续性/验证点，重点≤3 个。
两者不互相覆盖：一个给刻度，一个给叙事；同一概念两边都出现时，以本模块的家数为准，以 GLM 的持续性判断为辅。

⚠️ 口径声明（不得删改）
1. 本模块**不抓取「复盘盒子」App 的任何私有数据**。复盘盒子首屏条目与其火苗标不在公开数据源内。
   本模块是用公开快讯重建的「消息面」，排序为自有重要度打分，与复盘盒子火苗标不是一回事。
2. 「盘面验证」只用当日涨停数据（涨停概念排行 / 涨停梯队历史），验证的是资金是否兑现该消息，
   不是题材优劣判断，也不构成投资建议。

用法
----
    python3 quant_scripts/news_board.py                       # 今日
    python3 quant_scripts/news_board.py --date 2026-12-11
    python3 quant_scripts/news_board.py --domestic 8 --overseas 4 --max-pages 16
    python3 quant_scripts/news_board.py --zt-json /path/涨停概念排行_latest.json   # 指定验证数据
"""
import os
import re
import sys
import json
import time
import argparse
import datetime
import urllib.parse
import urllib.request
import hashlib
from concurrent.futures import ThreadPoolExecutor

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
SINA_FEED = "https://zhibo.sina.com.cn/api/zhibo/feed?page={page}&page_size=100&zhibo_id=152"
EM_KUAIXUN = "https://newsapi.eastmoney.com/kuaixun/v1/getlist_102_ajaxResult_50_{page}_.html"

# ── 题材词典：概念 → 关键词 ──
CONCEPT_KW = {
    "算力/DeepSeek": ["DeepSeek", "算力租赁", "东数西算", "智算", "数据中心", "AIDC", "推理", "大模型", "昇腾"],
    "半导体/芯片": ["芯片", "半导体", "存储", "DRAM", "晶圆", "光刻", "先进封装", "HBM", "制程", "涨价函"],
    "CPO/光模块": ["CPO", "光模块", "光通信", "硅光", "800G", "1.6T"],
    "机器人": ["机器人", "人形机器人", "减速器", "丝杠", "灵巧手", "具身智能", "宇树"],
    "商业航天": ["商业航天", "卫星互联网", "火箭", "SpaceX", "低轨", "太空算力", "星网", "星座"],
    "量子科技": ["量子科技", "后量子", "量子计算", "量子通信", "量子处理器"],
    "固态电池": ["固态电池", "固态锂", "半固态", "硫化物电解质"],
    "AI应用/传媒": ["AI应用", "AIGC", "短剧", "多模态", "智能体", "AI手机", "影视"],
    "家电": ["家电", "白电", "小家电", "厨电", "冰洗", "空调", "以旧换新"],
    "旅游酒店": ["旅游", "景区", "酒店", "免税", "免签", "出行", "文旅", "冰雪"],
    "食品饮料": ["乳业", "乳制品", "白酒", "食品", "餐饮", "饮料", "调味"],
    "零售/商贸": ["零售", "商贸", "百货", "超市", "老字号", "消费券"],
    "贵金属": ["黄金", "白银", "贵金属", "金价"],
    "电力/电网": ["用电量", "电力", "电网", "火电", "核电", "特高压", "新型储能"],
    "低空经济": ["低空经济", "eVTOL", "无人机", "通航"],
    "脑机接口": ["脑机接口", "Neuralink", "脑机"],
    "创新药": ["创新药", "生物医药", "CXO", "医保", "集采", "临床"],
    "军工": ["军工", "国防", "航空发动机", "导弹", "军贸"],
    "房地产": ["房地产", "楼市", "地产", "保交楼", "物业"],
    "汽车/智驾": ["汽车", "智驾", "自动驾驶", "新能源车", "整车"],
    "光伏/新能源": ["光伏", "硅料", "组件", "反内卷", "多晶硅"],
    "数据要素": ["数据要素", "数据安全", "数据集团", "信创", "国产替代"],
    "化工/周期": ["化工", "纯碱", "磷矿", "钛白粉", "有色", "铜价", "铝价"],
    "消费电子": ["消费电子", "苹果", "折叠屏", "果链", "AI眼镜"],
    "金融/券商": ["券商", "证券", "并购重组", "险资", "社保基金", "公募"],
}

# ── 打分词表 ──
POLICY_KW = ["中央经济工作会议", "政治局会议", "国务院", "国常会", "中办", "国办", "发改委", "工信部",
             "财政部", "证监会", "商务部", "能源局", "文旅部", "海关总署", "住建部", "人民银行",
             "五部门", "四部门", "三部门", "两部门", "印发", "指导意见", "规划", "通知", "试点",
             "降准", "降息", "专项债", "座谈会", "新规"]
MACRO_KW = ["CPI", "PPI", "PMI", "GDP", "社融", "信贷", "出口额", "进口额", "社零", "用电量",
            "工业增加值", "非农", "失业金", "关税", "汇率", "两融余额"]
CAPEX_KW = ["扩产", "投产", "中标", "大单", "订单", "合同", "并购", "重组", "定增", "回购", "增持",
            "分红", "停牌", "立案", "涨价"]
OVERSEAS_KW = ["美联储", "美国", "美股", "白宫", "特朗普", "欧洲央行", "日本央行", "英国央行", "韩国",
               "日本", "德国", "法国", "俄罗斯", "巴西", "土耳其", "印度", "越南", "道指", "纳指",
               "标普", "纳斯达克", "COMEX", "美元指数", "欧佩克"]
FOREIGN_ENTITY = ["沃尔沃", "博通", "英伟达", "台积电", "三星", "特斯拉", "微软", "谷歌", "Meta",
                  "亚马逊", "伯恩斯坦", "高盛", "摩根士丹利", "摩根大通", "瑞银", "花旗", "野村",
                  "英特尔", "AMD", "美光", "阿斯麦", "SK海力士", "苹果公司", "OpenAI", "Anthropic"]
RESEARCH_KW = ["目标价", "评级", "研报", "上调", "下调", "维持买入", "首次覆盖", "分析师"]
# 汇总/表态类（非原创消息，降权）
ROUNDUP_KW = ["新闻联播", "主要内容有", "早间新闻精选", "财经早餐", "陆家嘴财经", "一周要闻",
              "传达学习", "党委召开", "学习贯彻", "扩大会议", "贯彻落实"]
NOISE_KW = ["涨停", "跌停", "异动", "龙虎榜", "指数涨", "指数跌", "收盘", "开盘", "个股涨", "概念股涨",
            "盘中", "快照", "涨超", "跌超"]

# ── 概念 → 涨停行业别名（用于盘面验证，精确匹配）──
CONCEPT_SECTOR = {
    "家电": ["白色家电", "黑色家电", "小家电", "厨卫电器", "家电"],
    "旅游酒店": ["旅游及景区", "旅游及景", "酒店餐饮"],
    "食品饮料": ["食品加工", "饮料乳品", "调味发酵品", "休闲食品", "白酒", "农产品加工", "农产品加"],
    "零售/商贸": ["一般零售", "商业百货", "专业连锁", "贸易"],
    "电力/电网": ["电力", "电网设备", "公用事业", "燃气"],
    "半导体/芯片": ["半导体", "电子化学品", "元件", "光学光电子"],
    "算力/DeepSeek": ["IT服务", "通信设备", "计算机设备", "软件开发"],
    "机器人": ["自动化设备", "通用设备", "电机", "汽车零部件", "汽车零部"],
    "贵金属": ["贵金属", "小金属", "有色金属"],
    "汽车/智驾": ["汽车整车", "汽车零部件", "汽车零部"],
    "化工/周期": ["化学制品", "化学原料", "农化制品", "塑料", "橡胶"],
    "军工": ["航空装备", "军工电子", "船舶制造", "航天装备"],
    "房地产": ["房地产开发", "房地产服务", "装修建材"],
    "创新药": ["化学制药", "生物制品", "医疗服务", "医疗器械"],
    "固态电池": ["电池", "能源金属"],
    "光伏/新能源": ["光伏设备", "风电设备"],
    "数据要素": ["软件开发", "IT服务"],
    "量子科技": ["通信设备", "计算机设备"],
    "商业航天": ["航天装备", "航空装备"],
    "低空经济": ["航空装备", "通用设备"],
    "脑机接口": ["医疗器械", "医疗服务"],
    "消费电子": ["消费电子"],
    "金融/券商": ["证券", "多元金融", "银行", "保险"],
    "AI应用/传媒": ["影视院线", "游戏", "广告营销", "文化传媒", "出版"],
    "CPO/光模块": ["通信设备", "光学光电子"],
}


def _get(url, timeout=15, retries=2):
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "ignore")
        except Exception:
            if i < retries - 1:
                time.sleep(0.8)
    return ""


def _clean(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    s = s.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", s).strip()


def _sina_page(page):
    raw = _get(SINA_FEED.format(page=page))
    if not raw:
        return page, []
    try:
        lst = json.loads(raw).get("result", {}).get("data", {}).get("feed", {}).get("list", []) or []
    except Exception:
        return page, []
    out = []
    for it in lst:
        txt = _clean(it.get("rich_text", ""))
        if not txt:
            continue
        out.append({"time": it.get("create_time", "") or "", "text": txt,
                    "tags": [x.get("name", "") for x in (it.get("tag") or []) if isinstance(x, dict)],
                    "src": "sina"})
    return page, out


def fetch_sina(date_str, max_pages=28, budget_sec=200, workers=8):
    """并发拉取新浪 7x24 快讯，再按页序拼接；遇到越过目标日即截断。"""
    t0 = time.time()
    pages, res = list(range(1, max_pages + 1)), {}
    with ThreadPoolExecutor(workers) as ex:
        for pg, rows in ex.map(_sina_page, pages):
            res[pg] = rows
            if time.time() - t0 > budget_sec:
                break
    out, last_ok = [], 0
    for pg in pages:
        rows = res.get(pg) or []
        if not rows:
            continue
        out.extend(rows)
        last_ok = pg
        if (rows[-1]["time"] or "")[:10] < date_str:
            break
    return out, last_ok


def _em_page(page):
    raw = _get(EM_KUAIXUN.format(page=page))
    if not raw or "ajaxResult" not in raw:
        return page, []
    try:
        lst = json.loads(raw.split("=", 1)[1].rstrip(";")).get("LivesList", []) or []
    except Exception:
        return page, []
    out = []
    for it in lst:
        txt = _clean(it.get("title") or it.get("digest") or "")
        if txt:
            out.append({"time": it.get("showtime", "") or "", "text": txt,
                        "tags": [it.get("simtype_zh")] if it.get("simtype_zh") else [], "src": "em"})
    return page, out


def fetch_em(date_str, max_pages=10, budget_sec=70):
    t0, res = time.time(), {}
    with ThreadPoolExecutor(3) as ex:
        for pg, rows in ex.map(_em_page, list(range(1, max_pages + 1))):
            res[pg] = rows
            if time.time() - t0 > budget_sec:
                break
    out = []
    for pg in range(1, max_pages + 1):
        rows = res.get(pg) or []
        if not rows:
            continue
        out.extend(rows)
        if (rows[-1]["time"] or "")[:10] < date_str:
            break
    return out


def _load_history_like(d, date_str, ctx):
    """兼容限涨停梯队历史结构 {date: [rows]}。"""
    if not isinstance(d, dict):
        return False
    rows = d.get(date_str) or d.get(date_str.replace("-", ""))
    if not isinstance(rows, list):
        return False
    for r in rows:
        if isinstance(r, dict) and r.get("hybk"):
            ctx["sectors"][r["hybk"]] = ctx["sectors"].get(r["hybk"], 0) + 1
    ctx["total"], ctx["source"] = len(rows), "涨停梯队历史"
    return True


# ── 财联社电报（主源）──
CLS_ROLL = "https://www.cls.cn/v1/roll/get_roll_list"


def _cls_sign(params):
    q = "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    return hashlib.md5(hashlib.sha1(q.encode()).hexdigest().encode()).hexdigest()


def _cls_page(last_time="", rn=50):
    p = {"app": "CailianpressWeb", "category": "", "last_time": str(last_time), "os": "web",
         "refresh_type": "1", "rn": str(rn), "sv": "8.4.6"}
    p["sign"] = _cls_sign(p)
    url = CLS_ROLL + "?" + "&".join(f"{k}={v}" for k, v in p.items())
    raw = _get(url, timeout=20, retries=3)
    if not raw:
        return []
    try:
        return (json.loads(raw).get("data") or {}).get("roll_data") or []
    except Exception:
        return []


def _ts_bj(ts, fmt="%Y-%m-%d %H:%M"):
    """财联社 ctime 为 UTC 秒 → 北京时间字符串。"""
    try:
        return datetime.datetime.fromtimestamp(int(ts) + 8 * 3600, datetime.timezone.utc).strftime(fmt)
    except Exception:
        return ""


def fetch_cls(date_str, max_pages=30, budget_sec=180):
    """财联社电报（level A/B/C 分级 + subjects 题材）。串行翻页到越过目标日 00:00。"""
    out, lt, t0, miss = [], "", time.time(), 0
    for _ in range(max_pages):
        if time.time() - t0 > budget_sec:
            break
        rows = _cls_page(lt)
        if not rows:
            miss += 1
            if miss >= 3:          # 连续 3 页拿不到才判失败（防临时限频截断）
                break
            time.sleep(2.0 * miss)
            continue
        miss = 0
        if out and rows[0].get("id") == out[-1].get("id"):
            rows = rows[1:]
        for it in rows:
            txt = _clean(it.get("title") or "") or _clean(it.get("brief") or "")
            brief = _clean(it.get("brief") or "")
            if brief and brief != txt and len(brief) > len(txt):
                txt = txt + "｜" + brief if txt else brief
            if not txt:
                continue
            out.append({"time": _ts_bj(it.get("ctime")), "text": txt, "src": "cls",
                        "level": it.get("level") or "C",
                        "subjects": [x.get("subject_name", "") for x in (it.get("subjects") or []) if isinstance(x, dict)],
                        "tags": []})
        lt = rows[-1].get("ctime") if rows else lt
        try:
            _d = datetime.datetime.strptime(date_str, "%Y-%m-%d")
            prev_cut = (_d - datetime.timedelta(days=1)).strftime("%Y-%m-%d") + " 15:00"
        except Exception:
            prev_cut = date_str + " 00:00"
        if out and (out[-1]["time"] or "9999")[:16] < prev_cut:
            break
        time.sleep(0.4)
    return out


def load_zt_context(date_str, zt_json=""):
    """当日涨停上下文：概念/行业 → 涨停家数。"""
    ctx = {"concepts": {}, "sectors": {}, "total": 0, "source": ""}
    cands = [zt_json] if zt_json else []
    cands += ["outputs/涨停概念排行_latest.json", "涨停概念排行_latest.json"]
    for p in cands:
        if not (p and os.path.exists(p)):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if not (isinstance(d, dict) and (d.get("concept_rank") or d.get("reasons") or d.get("ladder"))):
            if _load_history_like(d, date_str, ctx):
                return ctx
            continue
        for c in (d.get("concept_rank") or []):
            if c.get("concept"):
                ctx["concepts"][c["concept"]] = c.get("n") or 0
        for r in (d.get("reasons") or []):
            if r.get("sector"):
                ctx["sectors"][r["sector"]] = ctx["sectors"].get(r["sector"], 0) + 1
        for it in (d.get("ladder") or []):
            for s in (it.get("top_sectors") or []) if isinstance(it, dict) else []:
                nm = s.get("name") if isinstance(s, dict) else None
                if nm:
                    ctx["sectors"][nm] = max(ctx["sectors"].get(nm, 0), s.get("n") or 0)
        ctx["total"] = d.get("limitup_total") or d.get("zt_total") or 0
        ctx["source"] = os.path.basename(p)
        break
    if not ctx["concepts"] and not ctx["sectors"]:
        for p in ("outputs/limitup_history.json", "limitup_history.json"):
            if not os.path.exists(p):
                continue
            try:
                d = json.load(open(p, encoding="utf-8"))
            except Exception:
                continue
            rows = d.get(date_str) or d.get(date_str.replace("-", "")) or []
            for r in rows:
                if r.get("hybk"):
                    ctx["sectors"][r["hybk"]] = ctx["sectors"].get(r["hybk"], 0) + 1
            ctx["total"], ctx["source"] = len(rows), "涨停梯队历史"
            break
    return ctx


def tag_concepts(text):
    low = text.lower()
    return [n for n, kws in CONCEPT_KW.items() if any(k.lower() in low for k in kws)]


def classify(text):
    has_foreign = any(k in text for k in FOREIGN_ENTITY) or any(k in text for k in OVERSEAS_KW)
    has_dm = any(k in text for k in POLICY_KW)
    if has_foreign and not has_dm:
        return "overseas"
    if has_foreign and has_dm:
        return "mixed"
    return "domestic"


def is_roundup(text):
    return any(k in text for k in ROUNDUP_KW) or len(text) > 260


ISSUER = ["中央经济工作会议", "政治局", "国常会", "国务院", "中办", "国办", "发改委", "工信部",
          "财政部", "证监会", "商务部", "能源局", "文旅部", "海关总署", "卫健委", "市场监管总局",
          "住建部", "人民银行", "国资委", "沪深北交易所", "上交所", "深交所", "北交所", "五部门",
          "四部门", "三部门", "两部门"]
ACTION = ["印发", "发布", "通知", "意见", "规划", "办法", "决定", "批复", "征求意见", "调整",
          "立案", "处罚", "试点", "降准", "降息"]
DATA_KW = ["CPI", "PPI", "PMI", "社融", "出口", "进口", "用电量", "社零", "工业增加值", "两融"]
DEAL_KW = ["中标", "订单", "定增", "并购", "重组", "投产", "扩产"]
EXCLUDE_KW = ["研报", "点评", "解读", "目标价", "评级", "维持买入", "首次覆盖", "分析师"]
STATEMENT_KW = ["传达学习", "党委", "学习贯彻", "扩大会议", "贯彻落实"]


def gate(text):
    """消息质量闸门：0=丢弃，3=头部政策，2=部委/数据/监管，1=产业订单。"""
    if is_roundup(text) or any(k in text for k in EXCLUDE_KW) or any(k in text for k in STATEMENT_KW):
        return 0
    # 盘面描述类（异动/涨超/收评/拉升）不是消息面，直接丢
    if any(k in text for k in NOISE_KW) and not any(k in text for k in ("要闻一览", "新闻精选", "早间")):
        return 0
    if any(k in text for k in ("中央经济工作会议", "政治局会议", "国常会")):
        if any(k in text for k in ("召开", "举行", "闭幕", "公报", "决定", "部署", "指出", "强调")) or any(k in text for k in ACTION):
            return 3
    if any(k in text for k in ISSUER) and any(k in text for k in ACTION):
        return 2
    if any(k in text for k in DATA_KW) and re.search(r"\d", text):
        return 2
    if any(k in text for k in DEAL_KW) and re.search(r"\d+(\.\d+)?\s*亿", text):
        return 1
    return 0


def phase_of(t, today=""):
    hm = (t or "")[11:16]
    if not hm:
        return ""
    if today and (t or "")[:10] and (t or "")[:10] != today:
        return "昨夜"
    if hm < "09:30":
        return "盘前"
    if hm <= "15:00":
        return "盘中"
    return "盘后"


def score_item(it):
    text, kind = it["text"], it["kind"]
    sc = 0
    if any(k in text for k in ("中央经济工作会议", "政治局会议", "国常会")):
        sc += 9
    elif any(k in text for k in POLICY_KW):
        sc += 6
    if any(k in text for k in MACRO_KW):
        sc += 3
    if any(k in text for k in CAPEX_KW):
        sc += 1
    if "焦点" in (it.get("tags") or []):
        sc += 2
    lv = it.get("level")
    if lv == "A":
        sc += 6
    elif lv == "B":
        sc += 3
    sc += min(len(it["concepts"]), 3)
    if not it["concepts"]:
        sc -= 4
    if is_roundup(text):
        sc -= 3
    if any(k in text for k in RESEARCH_KW):
        sc -= 2
    if any(k in text for k in NOISE_KW):
        sc -= 2
    if "公告称" in text or "公告，" in text:
        sc -= 2
    if kind == "overseas":
        sc -= 3
        if it["concepts"]:
            sc += min(len(it["concepts"]), 2)
    if len(text) < 10:
        sc -= 2
    return sc


def _entity(text):
    if any(k in text[:40] for k in ("中央经济工作会议", "政治局会议", "国常会")):
        t = re.sub(r"^(【|财联社[^，。]{0,10}电，)", "", text)
        return t[:18]
    m = re.match(r"^【([^】]{2,30})】", text)
    if m:
        head = re.split(r"[：:]", m.group(1))[0]
        return head[:8]
    m = re.match(r"^([\u4e00-\u9fa5A-Za-z]{2,10})[：:]", text)
    if m:
        return m.group(1)[:8]
    return ""


def dedup(items):
    out, keys = [], []
    for it in sorted(items, key=lambda x: -x["score"]):
        ent = _entity(it["text"])
        k = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", re.sub(r"^【[^】]*】", "", it["text"]))[:16]
        dup = False
        if ent and len(ent) >= 2:
            for e in keys:
                if e == "E:" + ent:
                    dup = True
                    break
        if not dup:
            for k2 in keys:
                if k2.startswith("T:"):
                    t2 = k2[2:]
                    inter = len(set(k) & set(t2))
                    if inter / max(1, min(len(k), len(t2))) > 0.78:
                        dup = True
                        break
        if dup:
            continue
        keys.append("E:" + ent if (ent and len(ent) >= 2) else "T:" + k)
        out.append(it)
    return out


def verify(concepts, ctx):
    """消息题材 → 当日涨停行业家数（精确别名匹配）。"""
    best, zt = "", 0
    # 1) 行业口径（涨停梯队 hybk / 板块原因）
    for c in concepts:
        for alias in CONCEPT_SECTOR.get(c, [c.split("/")[0]]):
            n = ctx["sectors"].get(alias, 0)
            if n > zt:
                best, zt = alias, n
    # 2) 概念口径（涨停概念排行，若有）
    for c in concepts:
        head = c.split("/")[0][:3]
        for nm, n in ctx["concepts"].items():
            if head and head in nm and n > zt:
                best, zt = nm, n
    if not concepts:
        return {"concept": "", "zt": 0, "level": "—"}
    lvl = "✅已兑现" if zt >= 5 else ("⚠️部分" if zt >= 2 else ("○零星" if zt == 1 else "✗未兑现"))
    return {"concept": best, "zt": zt, "level": lvl}


def build(date_str, nd=8, no=4, max_pages=30, use_em=True, zt_json="", source="cls"):
    srcs = [x.strip() for x in (source or "cls").split(",") if x.strip()]
    pool, pages = [], 0
    if "cls" in srcs or "all" in srcs:
        c = fetch_cls(date_str, max_pages=max_pages)
        pool += c
        pages = len(c) // 50 + 1
    if ("sina" in srcs) or ("all" in srcs):
        sina, p2 = fetch_sina(date_str, max_pages=max_pages)
        pool += sina
        pages = max(pages, p2)
    if ("em" in srcs) or ("all" in srcs):
        pool += fetch_em(date_str)
    try:
        _d = datetime.datetime.strptime(date_str, "%Y-%m-%d")
        _prev = (_d - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    except Exception:
        _prev = date_str
    pool = [x for x in pool
            if (x["time"] or "")[:10] == date_str
            or ((x["time"] or "")[:10] == _prev and (x["time"] or "")[11:16] >= "15:00")] or pool
    ctx = load_zt_context(date_str, zt_json)
    for it in pool:
        it["concepts"] = tag_concepts(it["text"])
        it["kind"] = classify(it["text"])
        it["phase"] = phase_of(it["time"], date_str)
        it["score"] = score_item(it)
    for it in pool:
        it["tier"] = gate(it["text"])
    cand = [x for x in pool if x["tier"] >= 1 and x["kind"] in ("domestic", "mixed")]
    cand.sort(key=lambda x: (-x["tier"], -x["score"]))
    dom = dedup(cand)[:nd]
    # 海外：只要宏观级别（美联储议息 / 美股指数 / 大宗）
    OVS_HARD = ("美股", "道指", "纳指", "标普", "费城半导体", "COMEX", "美元指数", "美联储")
    ovs_pool = [x for x in pool if x["kind"] == "overseas"
                and any(k in x["text"] for k in OVS_HARD)
                and re.search(r"\d", x["text"])
                and not any(k in x["text"] for k in EXCLUDE_KW)]
    ovs_pool.sort(key=lambda x: -x["score"])
    ovs = dedup(ovs_pool)[:no]
    items = dom + ovs
    for it in items:
        it["verify"] = verify(it["concepts"], ctx)
    return {
        "date": date_str,
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "sources": srcs,
        "n_news": len(pool), "n_selected": len(items), "sina_pages": pages,
        "zt_context": {"total_limitup": ctx["total"], "source": ctx["source"],
                       "concept_top": dict(sorted(ctx["concepts"].items(), key=lambda x: -x[1])[:10])},
        "items": items,
        "disclaimer": "消息面为公开快讯重建，非「复盘盒子」App 原文；重要度为自有打分，非其火苗标。",
    }


def _row(it):
    pri = "🔥" if it["score"] >= 8 else ("●" if it["score"] >= 5 else "○")
    txt = it["text"]
    txt = (txt[:92] + "…") if len(txt) > 92 else txt
    txt = txt.replace("|", "／")
    cs = "、".join(it["concepts"][:3]) or "—"
    v = it.get("verify") or {}
    vtxt = f"{v.get('level', '')} {v.get('concept', '')}({v.get('zt', 0)}家)" if v.get("concept") else v.get("level", "—")
    return f"| {pri} | {it.get('phase', '')} | {txt} | {cs} | {vtxt} |"


def render_md(d):
    L = [f"### 📰 消息面 → 题材映射（{d['date']}）", ""]
    _SN = {"cls": "财联社电报", "sina": "新浪7x24", "em": "东财快讯", "all": "全源"}
    L.append(f"> 来源：{'/'.join(_SN.get(x, x) for x in d['sources']) or '取数失败'}｜当日快讯 {d['n_news']} 条，筛选 {d['n_selected']} 条｜"
             f"盘面验证=当日该题材涨停家数（涨停总数 {d['zt_context']['total_limitup']}，口径 {d['zt_context']['source'] or '缺失'}）")
    L.append("> ⚠️ 本条是**公开快讯重建**，不是「复盘盒子」App 首屏原文，排序也不等同其火苗标。")
    L.append("")
    if not d["items"]:
        L.append("⏳ 今日消息面不可用（快讯源取数失败或非交易日）")
        return "\n".join(L)
    dom = [x for x in d["items"] if x.get("kind") in ("domestic", "mixed")]
    ovs = [x for x in d["items"] if x.get("kind") == "overseas"]
    head = ["| 优先级 | 时段 | 消息 | 题材标签 | 盘面验证 |", "|:---:|:---:|:---|:---|:---|"]
    dom_hi = [x for x in dom if (x.get("tier") or 0) >= 2]
    dom_lo = [x for x in dom if (x.get("tier") or 0) < 2]
    if dom_hi:
        L.append("**A. 国内政策 / 监管 / 数据**")
        L.append("")
        L += head + [_row(x) for x in dom_hi] + [""]
    if dom_lo:
        L.append("**A2. 公司事项（IPO/定增/立案/中标）**")
        L.append("")
        L += head + [_row(x) for x in dom_lo] + [""]
    if ovs:
        L.append("**B. 海外外围（隔夜→今日情绪）**")
        L.append("")
        L += head + [_row(x) for x in ovs] + [""]
    hot = d["zt_context"]["concept_top"]
    if hot:
        L.append("**当日涨停最集中题材**：" + "、".join(f"{k}({v})" for k, v in list(hot.items())[:8]))
        L.append("")
    L.append(f"> {d['disclaimer']}")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--outdir", default="outputs")
    ap.add_argument("--domestic", type=int, default=8)
    ap.add_argument("--overseas", type=int, default=4)
    ap.add_argument("--max-pages", type=int, default=30)
    ap.add_argument("--zt-json", default="")
    ap.add_argument("--no-em", action="store_true")
    ap.add_argument("--source", default="cls", help="数据源：cls(财联社，默认) | sina | em | all，逗号分隔")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    d = build(a.date, nd=a.domestic, no=a.overseas, max_pages=a.max_pages,
              use_em=not a.no_em, zt_json=a.zt_json, source=a.source)
    os.makedirs(a.outdir, exist_ok=True)
    md = render_md(d)
    md_path = os.path.join(a.outdir, f"消息面_{a.date}.md")
    js_path = os.path.join(a.outdir, "消息面_latest.json")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    with open(js_path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    if not a.quiet:
        print(md)
    print(f"\n[DONE] {md_path} / {js_path}（快讯 {d['n_news']} 条，入选 {d['n_selected']} 条，涨停口径 {d['zt_context']['source'] or '缺失'}）")

    if not a.no_push and os.environ.get("PUSH_TOKEN"):
        try:
            data = urllib.parse.urlencode({"token": os.environ["PUSH_TOKEN"],
                                           "title": f"📰 消息面 {a.date}",
                                           "content": md[:1500], "template": "markdown"}).encode()
            urllib.request.urlopen(urllib.request.Request(
                "https://pushplus.plus/send", data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded"}), timeout=15)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
