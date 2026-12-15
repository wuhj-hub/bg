# -*- coding: utf-8 -*-
"""md_hl.py —— Markdown 报告「低价标红」统一后处理（2026-12-08）

用法（各报告脚本在写出 md 前调用一行即可）：
    from md_hl import hl_prices_in_md
    md = hl_prices_in_md("\\n".join(lines))          # str 版
    lines = hl_prices_in_md("\\n".join(lines)).split("\\n")   # list 版

规则：
  · 只处理 **表格**（表头 + |---| 分隔线 + 连续数据行），不动正文；
  · 只处理「价格类列」：列名命中 KEEP_WORDS，且不命中 DROP_WORDS；
  · 单元格为纯数字（可带 ** 加粗 或前后空格）且 0 < 值 < 阈值（默认 15 元）→ 标红；
  · 已含 <span> / 🔴 的单元格跳过（幂等，可重复调用）；2026-12-15 起标红样式 = 🔴**数值**（KB 不渲染 HTML span）
"""
import re

LOW_PRICE_TH = 15.0
RED = '🔴**{}**'   # 2026-12-15：KB 不渲染 <span>（会被原样显示成源码），改用 emoji+粗体

# 列名含以下关键词 → 视为价格列
KEEP_WORDS = ("现价", "最新价", "今开", "昨收", "收盘", "开盘", "买入", "卖出", "止损",
              "目标", "支撑", "压力", "价位", "价格", "实顶", "实底", "MA", "均线", "竞价")
# 列名含以下关键词 → 明确排除（即使含价格词）
DROP_WORDS = ("涨跌", "涨幅", "跌幅", "高开%", "低开%", "胜率", "均值", "中位", "评分",
              "得分", "成交额", "金额", "量", "天数", "根", "代码", "名称", "换手",
              "市值", "板", "占比", "%", "亿", "万", "时间", "日期", "回调深", "突破2倍")
# 指标类列名（含 MA 但不是价格）→ 明确排除
IND_WORDS = ("MACD", "DIF", "DEA", "KDJ", "RSI", "BOLL", "CCI", "OBV", "WR", "BIAS", "ATR")

_SEP = re.compile(r"^\|(\s*:?-{2,}:?\s*\|)+$")
_CELLNUM = re.compile(r"^(\s*)(\*{0,2})(\d+(?:\.\d+)?)(\*{0,2})(\s*)$")


def is_price_col(header):
    h = (header or "").strip()
    hu = h.upper()
    if any(w in hu for w in IND_WORDS):
        return False
    if any(w in h for w in DROP_WORDS):
        return False
    return any(w in h for w in KEEP_WORDS)


def _cells(line):
    return line.strip().strip("|").split("|")


def _hl_cell(cell, th):
    if "<span" in cell or "🔴" in cell:
        return cell
    m = _CELLNUM.match(cell)
    if not m:
        return cell
    pre, b1, num, b2, suf = m.groups()
    try:
        v = float(num)
    except ValueError:
        return cell
    if 0 < v < th:
        return pre + b1 + RED.format(num) + b2 + suf
    return cell


def _hl_row(line, cols, th):
    cells = _cells(line)
    if len(cells) < 2:
        return line
    for k in cols:
        if k < len(cells):
            cells[k] = _hl_cell(cells[k], th)
    return "|" + "|".join(cells) + "|"


# ── 2026-12-14 新增：正文/复合单元格里的「股票名称+价格」也要标红 ──────────────
# 形如「证通电子9.39(83)」「保利联合8.24(71)」「双杰电气9.80元」；
# 只匹配「2~8 个汉字 + 1~3 位整数.2位小数」且后面紧跟 ( 或 元，避免误伤评分/代码/百分比
_NAME_PRICE_BRACKET = re.compile(r"([\u4e00-\u9fa5]{2,8})(\d{1,3}\.\d{2})(?=[\(（])")
_NAME_PRICE_YUAN = re.compile(r"([\u4e00-\u9fa5]{2,8})(\d{1,3}\.\d{2})(元)")


def hl_name_price_in_text(text, th=LOW_PRICE_TH):
    """正文/复合文本里「名称+价格」的低价标红（幂等，跳过已含 <span> 的片段）"""
    if not text:
        return text
    parts = re.split(r"(<span[^>]*>.*?</span>)", str(text))

    def _sub(m):
        pre, num = m.group(1), m.group(2)
        try:
            v = float(num)
        except ValueError:
            return m.group(0)
        return pre + (RED.format(num) if 0 < v < th else num)

    def _sub_y(m):
        pre, num, tail = m.group(1), m.group(2), m.group(3)
        try:
            v = float(num)
        except ValueError:
            return m.group(0)
        return pre + (RED.format(num) if 0 < v < th else num) + tail

    for i in range(0, len(parts), 2):
        parts[i] = _NAME_PRICE_BRACKET.sub(_sub, parts[i])
        parts[i] = _NAME_PRICE_YUAN.sub(_sub_y, parts[i])
    return "".join(parts)


def hl_prices_in_md(text, th=LOW_PRICE_TH):
    """对整个 markdown 文本做「低价标红」，返回新文本。"""
    if not text or "|" not in text:
        return text
    lines = str(text).split("\n")
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        if (line.startswith("|") and i + 1 < len(lines) and _SEP.match(lines[i + 1].strip())):
            head = _cells(line)
            cols = [k for k, h in enumerate(head) if is_price_col(h)]
            out.append(line)
            out.append(lines[i + 1])
            j = i + 2
            while j < len(lines) and lines[j].startswith("|"):
                out.append(_hl_row(lines[j], cols, th) if cols else lines[j])
                j += 1
            i = j
            continue
        out.append(line)
        i += 1
    return hl_name_price_in_text("\n".join(out), th)


def hl_price(v, digits=None, th=LOW_PRICE_TH):
    """单个价格值标红（供脚本直接拼单元格时用）。"""
    raw = str(v).strip()
    try:
        p = float(raw)
    except (TypeError, ValueError):
        return str(v)
    if digits is None:
        digits = len(raw.split(".")[1]) if "." in raw else 2
    s = f"{p:.{digits}f}"
    return RED.format(s) if p < th else s


if __name__ == "__main__":
    import sys
    path = sys.argv[1]
    print(hl_prices_in_md(open(path, encoding="utf-8").read()))
