#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一统天下（张穗鸿/才学堂）副图核心指标复现 —— 以 pandas Series 为输入"""
import numpy as np
import pandas as pd


def REF(s, n):
    return s.shift(n)


def EMA(s, n):
    return s.ewm(span=n, adjust=False).mean()


def SMA_CN(s, n, m):
    """通达信 SMA(X,N,M): Y=(M*X+(N-M)*Y_prev)/N"""
    x = s.astype(float).values
    out = np.full(len(x), np.nan)
    prev = np.nan
    for i in range(len(x)):
        v = x[i]
        if np.isnan(v):
            out[i] = prev
            continue
        if np.isnan(prev):
            prev = v
        else:
            prev = (m * v + (n - m) * prev) / n
        out[i] = prev
    return pd.Series(out, index=s.index)


def HHV(s, n):
    return s.rolling(n, min_periods=1).max()


def LLV(s, n):
    return s.rolling(n, min_periods=1).min()


def CROSS(a, b):
    return (a > b) & (REF(a, 1) <= REF(b, 1))


def EXIST(cond, n):
    return cond.astype(float).rolling(n, min_periods=1).max().fillna(0) > 0


def FILTER(cond, n):
    c = cond.astype(bool).values
    out = np.zeros(len(c), dtype=bool)
    cool = 0
    for i in range(len(c)):
        if cool > 0:
            cool -= 1
            continue
        if c[i]:
            out[i] = True
            cool = n
    return pd.Series(out, index=cond.index)


def compute(df):
    """df: columns open, high, low, close  (index 任意, 升序)"""
    C, H, L = df['close'].astype(float), df['high'].astype(float), df['low'].astype(float)
    r = pd.DataFrame(index=df.index)

    VAR2 = REF(L, 1)
    VAR3 = SMA_CN((L - VAR2).abs(), 13, 1) / SMA_CN((L - VAR2).clip(lower=0), 13, 1) * 100
    VAR4 = EMA(VAR3 * 13, 13)          # IF(CLOSE*1.2, VAR3*13, VAR3/13) 恒真
    VAR5 = LLV(L, 34)
    VAR6 = HHV(VAR4, 34)
    VAR8 = EMA(pd.Series(np.where(L <= VAR5, (VAR4 + VAR6 * 2) / 2, 0.0), index=df.index), 3) / 6.18

    # 启动（底部异动）
    XL1 = L.rolling(2, min_periods=1).mean() * 0.96
    XL2 = L.rolling(26, min_periods=1).mean() * 0.85
    XL3 = (REF(XL1, 1) < XL2) & (REF(XL1, 1) < XL1) & (REF(XL1, 1) < REF(XL1, 2))
    r['qidong'] = np.where(XL3, 0.0, VAR8 * 3)

    # 波段买点（选股主条件）
    QVAR1A = (HHV(H, 21) - C) / (HHV(H, 21) - LLV(L, 21)) * 100 - 10
    QVAR1B = (C - LLV(L, 21)) / (HHV(H, 21) - LLV(L, 21)) * 100
    QVAR1C = SMA_CN(QVAR1B, 13, 8)
    QVAR1D = SMA_CN(QVAR1A, 21, 8)
    jihui = SMA_CN(QVAR1C, 13, 8)
    AAS = FILTER((jihui - QVAR1D < -65).astype(float).rolling(3, min_periods=1).sum() == 3, 34)
    r['boduandi'] = np.where(AAS, 15.0, 0.0)

    # 哨 / 龙
    ma4, ma8, ma20 = C.rolling(4, min_periods=1).mean(), C.rolling(8, min_periods=1).mean(), C.rolling(20, min_periods=1).mean()
    has = EXIST(pd.Series(r['boduandi'] > 10, index=df.index), 15)
    r['shao'] = np.where(CROSS(ma4, ma8) & has, 10.0, 0.0)
    r['long'] = np.where((ma4 > ma8) & CROSS(C, ma20) & has, 20.0, 0.0)

    # 散户/庄家（高出信号）
    v = (2 * C + H + L) / 4
    retail = EMA((v - LLV(L, 5)) / (HHV(H, 4) - LLV(L, 5)) * 100, 4)
    bank = EMA(0.667 * REF(retail, 1) + 0.333 * retail, 2)
    r['gaochu'] = (CROSS(bank, retail) & (retail > 70)).astype(int)

    # 极品底
    r['jipindí'] = ((ma4 - C) / C > 0.04) & ((C.rolling(10, min_periods=1).mean() - ma4) / ma4 > 0.04)
    # 顶背离 / 底背离（MN / VAR26）
    B1 = (C - C.rolling(6).mean()) / C.rolling(6).mean() * 100
    B2 = (C - C.rolling(12).mean()) / C.rolling(12).mean() * 100
    B3 = (C - C.rolling(24).mean()) / C.rolling(24).mean() * 100
    MM = (B1 + 2 * B2 + 3 * B3) / 6
    MN = MM.rolling(3).mean()
    r['dibeili'] = MN < -4
    VAR24, VAR25 = LLV(L, 36), HHV(H, 30)
    VAR26 = EMA((C - VAR24) / (VAR25 - VAR24) * 4, 4) * 25
    r['dingbeili'] = VAR26 > 90
    r['ma4'], r['ma8'], r['ma20'] = ma4, ma8, ma20
    r['ma5'] = C.rolling(5, min_periods=1).mean()
    r['close'] = C
    return r


def top_fractal(df):
    """简化顶分型：中间K最高，且随后一根收盘跌破中间K低点"""
    H, L = df['high'].values, df['low'].values
    n = len(df)
    out = np.zeros(n, dtype=bool)
    for i in range(1, n - 1):
        if H[i] > H[i - 1] and H[i] > H[i + 1] and df['close'].values[i + 1] < L[i]:
            out[i + 1] = True     # 确认日
    return pd.Series(out, index=df.index)
