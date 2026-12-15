#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""week_end_check.py —— 判断今天是否「本周最后一个交易日」（周线级扫描用）

用法：python3 quant_scripts/week_end_check.py [--github-output] [--date YYYY-MM-DD]

判据：从明天算到本周日（含），若之后都不是交易日 → 今天就是本周最后一个交易日。
（与 month_end_check.py 同款思路；注意 trade_day_check.judge() 返回 (bool, reason) 元组，须解包）
"""
import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from trade_day_check import judge  # noqa: E402

BJ = timezone(timedelta(hours=8))


def is_week_end(today=None):
    t = today or datetime.now(BJ).date()
    d = t + timedelta(days=1)
    end = t + timedelta(days=(6 - t.weekday()))   # 本周日
    while d <= end:
        ok, _ = judge(d)
        if ok:
            return False
        d += timedelta(days=1)
    return True


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--github-output", action="store_true")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD（测试用）")
    a = ap.parse_args()
    t = datetime.strptime(a.date, "%Y-%m-%d").date() if a.date else datetime.now(BJ).date()
    r = is_week_end(t)
    print("today=%s is_week_end=%s" % (t, r))
    if a.github_output:
        p = os.environ.get("GITHUB_OUTPUT")
        if p:
            with open(p, "a", encoding="utf-8") as f:
                f.write("is_week_end=%d\n" % (1 if r else 0))
