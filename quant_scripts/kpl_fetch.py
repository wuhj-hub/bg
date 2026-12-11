#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""kpl_fetch.py —— 开盘啦板块强度（仓库内唯一实现，供 plate_matrix / 其它脚本复用）

与沙箱 skill「板块资金榜」scripts/kpl_board.py 同源；
改参数（Type/st/Index/字段位）时两处必须同步，否则会出现两套强度口径。
"""
import json
import time
import urllib.parse
import urllib.request

KPL_URL = "https://apphq.longhuvip.com/w1/api/index.php"
UA = {"User-Agent": "lhb/5.11.0"}
F_CODE, F_NAME, F_STR, F_CHG = 0, 1, 2, 3
F_BIG300 = 12


def _kpl_get(t, index, order=1, st=80, retries=2):
    payload = {"c": "ZhiShuRanking", "a": "RealRankingInfo", "Type": str(t),
               "PhoneOSNew": "1", "VerSion": "5.11.0.3", "apiv": "w32",
               "st": str(st), "Index": str(index), "Order": str(order)}
    data = urllib.parse.urlencode(payload).encode()
    for i in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(KPL_URL, data=data, headers=UA), timeout=12) as r:
                return json.loads(r.read()).get("list", [])
        except Exception:
            if i < retries - 1:
                time.sleep(1.0)
    return []


def fetch_kpl(sleep=0.3, types=(12, 13, 14), pages=3):
    """开盘啦板块强度全量（约 135 个板块）→ [{name,strength,chg,big300}]"""
    m = {}
    for t in types:
        for i in range(0, pages):
            for row in _kpl_get(t, i):
                if isinstance(row, list) and len(row) >= 17:
                    m.setdefault(row[F_NAME], row)
            time.sleep(sleep)
    out = []
    for name, r in m.items():
        out.append({"name": name, "strength": r[F_STR], "chg": r[F_CHG],
                    "big300": round((r[F_BIG300] or 0) / 1e8, 2)})
    return out
