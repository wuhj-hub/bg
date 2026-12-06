#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判断今天是否「本月最后一个交易日」（用于月末正式版）
用法：python3 quant_scripts/month_end_check.py [--github-output]
"""
import sys, os
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from trade_day_check import judge


def is_month_end(today=None):
    t = today or date.today()
    d = t + timedelta(days=1)
    while d.month == t.month:
        if judge(d):
            return False
        d += timedelta(days=1)
    return True


if __name__ == "__main__":
    r = is_month_end()
    print(f"today={date.today()} is_month_end={r}")
    if "--github-output" in sys.argv:
        p = os.environ.get("GITHUB_OUTPUT")
        if p:
            with open(p, "a") as f:
                f.write(f"is_month_end={1 if r else 0}\n")
