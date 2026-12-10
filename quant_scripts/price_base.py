#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平均股价基准（通达信 880003 口径）统一提供者
=============================================================================
背景：体系内 RSline 的基准此前有三种（上证 000001 / 深证综指 399106 / 880003），
导致同一个 RSVA 在不同脚本里数字不同。本模块统一为「全A当日收盘价算术平均」。

产出：
  data/price_base_history.csv     每日 (date, close, n)，保留最近 600 个交易日
  quant_scripts/bench_880003.json 供 rsv_strength.py --bench 880003 直接读

用法（由 beast_snapshot_ci 每日调用）：
  import price_base as _pb
  _pb.merge(idx[["date", "close", "n"]])   # idx 来自当日全市场真实价
  _pb.export_bench()
"""
import json
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HIST = os.path.join(ROOT, "data", "price_base_history.csv")
BENCH_JSON = os.path.join(ROOT, "quant_scripts", "bench_880003.json")
KEEP = 600


def load():
    if not os.path.exists(HIST):
        return pd.DataFrame(columns=["date", "close", "n"])
    try:
        df = pd.read_csv(HIST, dtype={"date": str})
        return df.sort_values("date").tail(KEEP).reset_index(drop=True)
    except Exception:
        return pd.DataFrame(columns=["date", "close", "n"])


def merge(new, keep=KEEP):
    """把当日/多日 (date, close[, n]) 并入历史，去重后按日期排序"""
    if new is None or len(new) == 0:
        return load()
    add = new.copy()
    add["date"] = add["date"].astype(str)
    add["close"] = pd.to_numeric(add["close"], errors="coerce")
    if "n" not in add.columns:
        add["n"] = 0
    add = add[add["close"] > 0][["date", "close", "n"]]
    old = load()
    df = pd.concat([old, add], ignore_index=True)
    df = df.drop_duplicates("date", keep="last").sort_values("date").tail(keep).reset_index(drop=True)
    os.makedirs(os.path.dirname(HIST), exist_ok=True)
    df.to_csv(HIST, index=False, encoding="utf-8-sig")
    return df


def series():
    df = load()
    if df.empty:
        return None
    return df.set_index("date")["close"]


def export_bench(min_rows=60):
    """生成 bench_880003.json（rsv_strength --bench 880003 读取，>3天过期自动降级）"""
    df = load()
    if df.empty or len(df) < min_rows:
        return False
    day = [{"date": str(r.date), "close": round(float(r.close), 4)} for r in df.itertuples()]
    d = pd.DataFrame(day)
    d["dt"] = pd.to_datetime(d["date"])
    d["wk"] = d["dt"].dt.strftime("%G-%V")
    w = d.groupby("wk").last().reset_index()
    week = [{"date": str(r.date), "close": float(r.close)} for r in w.itertuples()]
    obj = {"updated": day[-1]["date"], "name": "880003-AVG", "day": day, "week": week,
           "rows": len(day), "source": "price_base"}
    os.makedirs(os.path.dirname(BENCH_JSON), exist_ok=True)
    with open(BENCH_JSON, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    return True
