#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
三轨看板（趋势 / 情绪 / 资金）—— 每日盘后一键生成

用法：
  python3 triple_track.py                    # 全量在线取数，生成看板
  python3 triple_track.py --cache ./cache    # 复用缓存（第二次起更快）
  python3 triple_track.py --offline          # 完全离线（用缓存，调试用）
  python3 triple_track.py --md-out xx.md --img-dir ./out

产出：
  <img-dir>/三轨看板_YYYY-MM-DD.png      一页总看板（情绪/阶段/三轨散点）
  <img-dir>/三轨明细_YYYY-MM-DD.md       文字明细（六主题 + 个股）
"""
import os, sys, json, time, argparse, datetime, statistics, urllib.request
from concurrent.futures import ThreadPoolExecutor
from collections import Counter

UA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'}
HDR_EM = {'User-Agent': 'Mozilla/5.0'}


def _get(url, hdr=None, timeout=25, retry=2):
    last = None
    for i in range(retry):
        try:
            req = urllib.request.Request(url, headers=hdr or HDR_EM)
            return urllib.request.urlopen(req, timeout=timeout).read()
        except Exception as e:
            last = e
            time.sleep(0.5 + i)
    raise last


def _getjson(url, hdr=None, timeout=25):
    return json.loads(_get(url, hdr, timeout).decode())


# ---------------- 1. 数据层 ----------------
def sym(code6):
    c = str(code6).zfill(6)
    if c[0] == '6':
        return 'sh' + c
    if c[0] in '03':
        return 'sz' + c
    if c[0] in '48':
        return 'bj' + c
    return None


def fetch_zt(days=8):
    """近 N 个交易日涨停池（东财 push2ex，接口约保留 15 日）"""
    out = {}
    d = datetime.date.today()
    probe = 0
    while len(out) < days and probe < days * 3 + 10:
        if d.weekday() < 5:
            key = d.strftime('%Y%m%d')
            u = ('https://push2ex.eastmoney.com/getTopicZTPool?ut=7eea3edcaed734bea9cbfc24409ed989'
                 '&dpt=wz.ztzt&Pageindex=0&pagesize=300&sort=fbt:asc&date=' + key)
            try:
                r = _getjson(u)
                p = (r.get('data') or {}).get('pool') or []
                if p:
                    seen = {}
                    for x in p:
                        seen[x['c']] = x
                    out[key] = list(seen.values())
            except Exception:
                pass
            time.sleep(0.25)
        d -= datetime.timedelta(days=1)
        probe += 1
    return dict(sorted(out.items()))


def fetch_dt(days=8):
    """近 N 个交易日跌停池（东财 push2ex getTopicDTPool）→ {YYYYMMDD: [{...}]}（大面情绪口径）"""
    out = {}
    d = datetime.date.today()
    probe = 0
    while len(out) < days and probe < days * 3 + 10:
        if d.weekday() < 5:
            key = d.strftime('%Y%m%d')
            u = ('https://push2ex.eastmoney.com/getTopicDTPool?ut=7eea3edcaed734bea9cbfc24409ed989'
                 '&dpt=wz.ztzt&Pageindex=0&pagesize=300&sort=fund:asc&date=' + key)
            try:
                r = _getjson(u)
                p = (r.get('data') or {}).get('pool') or []
                if p:
                    out[key] = list({x['c']: x for x in p}.values())
            except Exception:
                pass
            time.sleep(0.25)
        d -= datetime.timedelta(days=1)
        probe += 1
    return dict(sorted(out.items()))


def fetch_hot_plates():
    u = 'https://x-quote.cls.cn/web_quote/plate/hot_plate?app=CailianpressWeb&os=web&sv=8.4.6'
    return _getjson(u, {'User-Agent': 'Mozilla/5.0'}).get('data') or []


def fetch_plate_members(secu_code):
    u = ('https://x-quote.cls.cn/web_quote/plate/stocks?app=CailianpressWeb&os=web&sv=8.4.6'
         '&secu_code=' + secu_code)
    d = _getjson(u, {'User-Agent': 'Mozilla/5.0'}).get('data') or {}
    return d.get('stocks') or []


def _nvol(rows, div):
    """成交量单位统一到「手」：腾讯 fqkline 对创业板/科创板(30/68)返回「股」=手×100；新浪返回「股」"""
    if div == 1 or not rows:
        return rows
    try:
        return [[r[0], r[1], r[2], r[3], r[4], str(float(r[5]) / div)] + list(r[6:]) for r in rows]
    except Exception:
        return rows


_PROXY_ST = {'fail': 0, 'off': False}   # 腾讯 proxy 被 WAF 时连续失败 12 次 → 本次全部转新浪，省掉每只 2 次空转


def fetch_kline(codes, limit=260, workers=4):
    out = {}
    _PROXY_ST['fail'] = 0
    _PROXY_ST['off'] = False

    def work(c):
        for fq in ('qfq', ''):
            if _PROXY_ST['off']:
                break
            u = ('https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param=%s,day,,,%d,%s'
                 % (c, limit, fq))
            try:
                d = _getjson(u, UA, 20)
                data = d['data'][c]
                keys = [k for k in data if 'day' in k]
                if not keys:
                    _PROXY_ST['fail'] += 1
                    continue
                _PROXY_ST['fail'] = 0
                return c, _nvol(data[keys[0]], 100 if c[2:4] in ('30', '68') else 1)
            except Exception:
                _PROXY_ST['fail'] += 1
                if _PROXY_ST['fail'] >= 12:
                    _PROXY_ST['off'] = True
                    print('[warn] 腾讯 proxy 连续失败 12 次（疑 WAF），本次剩余全部走新浪', file=sys.stderr)
                continue
        try:
            hdr = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://finance.sina.com.cn'}
            u = ('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/'
                 'CN_MarketData.getKLineData?symbol=%s&scale=240&ma=no&datalen=%d' % (c, limit))
            arr = json.loads(_get(u, hdr, 20).decode())
            return c, _nvol([[x['day'], x['open'], x['close'], x['high'], x['low'], x['volume']] for x in arr], 100)
        except Exception:
            return c, None

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for c, rows in ex.map(work, codes):
            if rows:
                out[c] = rows
            time.sleep(0.03)
    return out


def fetch_index():
    """指数日线：新浪 CN_MarketData（腾讯 ifzq/proxy 会间歇性 WAF 501）"""
    out = {}
    hdr = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://finance.sina.com.cn'}
    for c in ('sh000001', 'sz399001', 'sh000852'):
        u = ('https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/'
             'CN_MarketData.getKLineData?symbol=%s&scale=240&ma=no&datalen=260' % c)
        try:
            arr = json.loads(_get(u, hdr, 20).decode())
            out[c] = [[x['day'], x['open'], x['close'], x['high'], x['low'], x['volume']] for x in arr]
        except Exception as e:
            print('[warn] index %s: %s' % (c, e), file=sys.stderr)
    return out


# ---------------- 2. 计算层 ----------------
def to_close(rows):
    return {r[0]: float(r[2]) for r in rows}


def to_vol(rows):
    return {r[0]: float(r[5]) for r in rows}


def calc_rsva20(rows, ic, n=20):
    """RSVA(20日) 相对强度 = (RSV1 + RSV2)/2（猛兽体系「免扩展数据版 RSVA」同公式，窗口取 20 日）
      RSV1 = (C - LLV(L,n)) / (HHV(H,n) - LLV(L,n)) * 100        # 自身 20 日区间位置
      RSV2 = (RS - LLV(RS,n)) / (HHV(RS,n) - LLV(RS,n)) * 100     # RS 线（个股/上证）20 日区间位置
      RS = 个股收盘 / 上证收盘（ic = {date: close}）
    返回 0~100，数据不足返回 None。
    """
    try:
        pts = []
        for r in rows:
            x = ic.get(r[0])
            if x:
                pts.append((float(r[2]), float(r[3]), float(r[4]), x))
        if len(pts) < n:
            return None
        pts = pts[-n:]
        C = [p[0] for p in pts]
        H = [p[1] for p in pts]
        L = [p[2] for p in pts]
        RS = [p[0] / p[3] for p in pts]
        lo, hi = min(L), max(H)
        rsv1 = (C[-1] - lo) / (hi - lo) * 100 if hi > lo else 50.0
        rlo, rhi = min(RS), max(RS)
        rsv2 = (RS[-1] - rlo) / (rhi - rlo) * 100 if rhi > rlo else 50.0
        return round((rsv1 + rsv2) / 2.0, 1)
    except Exception:
        return None


def series_on(dates, closes, n=None):
    """在给定日期轴上取价格序列（前值填充），返回以首日=100 的归一化"""
    out, last = [], None
    for d in dates:
        if d in closes:
            last = closes[d]
        out.append(last)
    b = next((v for v in out if v), None)
    if not b:
        return [None] * len(out)
    return [v / b * 100 if v else None for v in out]


def emotion_state(n_zt, max_lb, promote, blow):
    if n_zt >= 80 and promote is not None and promote >= 25 and max_lb >= 5:
        return '加速'
    if n_zt >= 80:
        return '广度扩张'
    if n_zt <= 40 or (promote is not None and promote <= 12):
        return '冰点'
    if promote is not None and promote < 18 and n_zt < 70:
        return '分歧'
    return '修复'


def stage_of(ex, mom3, mom5, diff_win, diff_all):
    if ex < 0:
        return '跑输大盘'
    if ex < 8:
        return '修复初期'
    if ex < 15:
        return '一阶段'
    
    if diff_win <= 1 and diff_all >= 5:
        return '一龙独走'
    if ex >= 30 and mom5 >= 25:
        return '主升三阶段（加速）'
    if mom3 >= 20:
        return '主升二阶段（刚加速）'
    return '主升二阶段'


def top_industries(zt, k=3):
    """近 6 日涨停行业家数 Top k"""
    cnt = {}
    for d, ps in list(zt.items())[-6:]:
        for r in ps:
            cnt[r['hybk']] = cnt.get(r['hybk'], 0) + 1
    return sorted(cnt.items(), key=lambda kv: -kv[1])[:k]


_IND_NAME = {}


def load_ind_map(paths=None, per_max=110):
    """东财行业全成分：{行业名: [sym]}；读不到返回 {}"""
    cands = list(paths or [])
    here = os.path.dirname(os.path.abspath(__file__))
    cands += [os.path.join(here, 'em_industry.json'),
              os.path.join(os.getcwd(), 'quant_scripts', 'em_industry.json'),
              os.path.join(os.getcwd(), 'em_industry.json'),
              os.path.expanduser('~/em_industry.json')]
    for p in cands:
        if not p or not os.path.exists(p):
            continue
        try:
            j = json.load(open(p))
            st = j.get('stocks') or {}
        except Exception:
            continue
        out = {}
        _IND_NAME.clear()
        for c6, v in st.items():
            ind = (v or {}).get('ind')
            nm = (v or {}).get('name') or ''
            if not ind or ind == '-' or 'ST' in nm or '退' in nm:
                continue
            c = sym(c6)
            if not c or c.startswith('bj'):
                continue
            out.setdefault(ind, []).append(c)
            _IND_NAME[c] = nm
        for k in out:
            out[k] = out[k][:per_max]
        return out
    return {}


def match_ind(ind_map, name):
    """行业名容错：精确 → 前缀互含（取最长）"""
    if not ind_map or not name:
        return []
    if name in ind_map:
        return ind_map[name]
    best = None
    for k in ind_map:
        if k.startswith(name) or name.startswith(k):
            if best is None or len(k) > len(best):
                best = k
    return ind_map.get(best) or [] if best else []


# ---------------- 2.4 猛兽体系横向强度（个股 RSR / 板块 RSR，2026-12-23） ----------------
def _norm_ind_name(s):
    """行业名归一：去空白与后缀 Ⅱ/Ⅲ/行业/板块"""
    s = (s or '').strip().replace(' ', '').replace('　', '')
    for suf in ('Ⅲ', 'Ⅱ', 'III', 'II', '行业', '板块'):
        if s.endswith(suf) and len(s) > len(suf):
            s = s[:-len(suf)]
    return s


def _find_output_file(names, extra=None):
    """在 cwd/outputs、脚本目录/outputs、仓库 outputs 等位置找文件"""
    here = os.path.dirname(os.path.abspath(__file__))
    dirs = []
    for d in [os.path.join(os.getcwd(), 'outputs'), os.path.join(here, 'outputs'),
              os.path.join(here, '..', '..', 'outputs'), os.getcwd(), here] + list(extra or []):
        if d and d not in dirs:
            dirs.append(d)
    for nm in names:
        for d in dirs:
            p = os.path.join(d, nm)
            if os.path.isfile(p):
                return p
    return None


def load_rsr_data(snapshot_path=None, ind_path=None):
    """读猛兽体系「横向比较」强度（不取数，只读已有产物）：
       个股 RSR = outputs/strength_snapshot.csv（beast_strength.py，全A 横截面 RSR = 0.6*SSV分位 + 0.4*RSVA）
       板块 RSR = outputs/industry_rsr_self.csv（东财行业 224 个横截面）→ 回退 industry_rsr_ths.csv（同花顺 78 个）
       返回 None 或 dict(stocks={code6:{rsr,rsva,in_ind,ind,l3,ind_rsr}}, date, n, inds=[(name,rsr)], ind_src)
    """
    import csv as _csv
    snap = snapshot_path or _find_output_file(['strength_snapshot.csv'])
    ipath = ind_path or _find_output_file(['industry_rsr_self.csv'])
    ipath2 = None if ind_path else _find_output_file(['industry_rsr_ths.csv'])
    out = {'stocks': {}, 'date': '', 'n': 0, 'inds': [], 'ind_src': '', 'inds_alt': [], 'ind_src_alt': '', 'ind_pos': {}}

    def _num(x):
        try:
            v = float(x)
            return v if v == v else None
        except Exception:
            return None

    if snap:
        try:
            with open(snap, encoding='utf-8-sig') as f:
                for r in _csv.DictReader(f):
                    c = (r.get('code') or '').strip()[:6]
                    v = _num(r.get('rsr'))
                    if not c or v is None:
                        continue
                    out['stocks'][c] = {
                        'rsr': round(v, 1), 'rsva': _num(r.get('rsva')),
                        'in_ind': _num(r.get('rsr_in_ind')),
                        'ind': (r.get('ind') or '').strip(),
                        'l3': (r.get('ind_l3') or '').strip(),
                        'ind_rsr': _num(r.get('ind_rsr'))}
                    if not out['date']:
                        out['date'] = (r.get('date') or '').strip()
        except Exception as e:
            print('[warn] 读强度快照失败 %s：%s' % (snap, e), file=sys.stderr)
    out['n'] = len(out['stocks'])
    # 2026-12-30：低 RSR 补全表（主快照只留 RSR≥40；<40 的在这张表里，避免一律显示 —）
    _lowf = _find_output_file(['strength_rsr_low.csv'])
    _nlow = 0
    if _lowf:
        try:
            with open(_lowf, encoding='utf-8-sig') as f:
                for r in _csv.DictReader(f):
                    c = (r.get('code') or '').strip()[:6]
                    v = _num(r.get('rsr'))
                    if not c or v is None or c in out['stocks']:
                        continue
                    out['stocks'][c] = {'rsr': round(v, 1), 'rsva': None, 'in_ind': None,
                                        'ind': (r.get('ind') or '').strip(),
                                        'l3': (r.get('ind_l3') or '').strip(),
                                        'ind_rsr': _num(r.get('ind_rsr')), 'low': True}
                    _nlow += 1
        except Exception as e:
            print('[warn] 读低 RSR 补全表失败 %s：%s' % (_lowf, e), file=sys.stderr)
    out['n_low'] = _nlow

    # 2026-12-30：快照元信息（n_total / n_kept / n_universe）→ 用于标示覆盖度（快照只保留 RSR≥40，且可能取数缺失）
    _mf = _find_output_file(['snapshot_meta.json'])
    if _mf:
        try:
            _m = json.load(open(_mf, encoding='utf-8'))
            out['meta'] = {k: _m.get(k) for k in ('date', 'n_total', 'n_kept', 'n_universe',
                                                     'n_universe_hs', 'n_universe_bj')}
        except Exception:
            out['meta'] = {}
    else:
        out['meta'] = {}
    for _p, _k, _ks in ((ipath, 'inds', 'ind_src'), (ipath2, 'inds_alt', 'ind_src_alt')):
        if not _p:
            continue
        try:
            with open(_p, encoding='utf-8-sig') as f:
                vals = []
                for r in _csv.DictReader(f):
                    v = _num(r.get('rsr'))
                    if r.get('ind') and v is not None:
                        vals.append((r['ind'].strip(), round(v, 1)))
            if vals:
                vals.sort(key=lambda kv: -kv[1])
                out[_k] = vals
                out[_ks] = os.path.basename(_p)
                if _k == 'inds':
                    out['ind_pos'] = {nm: {'rsr': val, 'rank': i, 'total': len(vals)}
                                      for i, (nm, val) in enumerate(vals, 1)}
        except Exception as e:
            print('[warn] 读行业 RSR 失败 %s：%s' % (_p, e), file=sys.stderr)
    if not out['stocks'] and not out['inds']:
        return None
    return out


def theme_ind_rsr(name, v, rsr_data, hint=None):
    """主题 → 板块 RSR：行业表按名匹配（归一后精确 → 前缀互含取最长）→ 兜底用主题股票 ind_rsr 中位"""
    if not rsr_data:
        return None
    key = _norm_ind_name(name)
    srcs = [(rsr_data.get('inds') or [], 'ind'), (rsr_data.get('inds_alt') or [], 'ths')]
    if key:
        for inds, tag in srcs:                       # 1) 归一后精确匹配
            for i, (nm, val) in enumerate(inds, 1):
                if _norm_ind_name(nm) == key:
                    return {'name': nm, 'rsr': val, 'rank': i, 'total': len(inds), 'src': tag}
        for inds, tag in srcs:                       # 2) 前缀互含，取长度最接近的
            best = None
            for i, (nm, val) in enumerate(inds, 1):
                nk = _norm_ind_name(nm)
                if len(nk) >= 3 and (nk.startswith(key) or key.startswith(nk)):
                    ov = -abs(len(nk) - len(key))
                    if best is None or ov > best[0]:
                        best = (ov, {'name': nm, 'rsr': val, 'rank': i, 'total': len(inds), 'src': tag})
            if best:
                return best[1]
    # 2.5) 概念型主题没有同名行业 → 用「该主题涨停成分的东财涨停行业(hint)」再匹配一次（2026-12-30）
    if hint:
        hk = _norm_ind_name(hint)
        for inds, tag in srcs:
            for i, (nm, val) in enumerate(inds, 1):
                nk = _norm_ind_name(nm)
                if nk == hk or (len(nk) >= 3 and len(hk) >= 2 and (nk.startswith(hk) or hk.startswith(nk))):
                    return {'name': nm, 'rsr': val, 'rank': i, 'total': len(inds), 'src': tag + '+hint'}
    st = rsr_data.get('stocks') or {}
    vals = []
    for c in (v.get('codes') or [])[:80]:
        q = st.get(c[2:] if len(c) > 6 else c)
        if q and q.get('ind_rsr') is not None:
            vals.append(q['ind_rsr'])
    if vals:
        vals.sort()
        return {'name': '', 'rsr': round(vals[len(vals) // 2], 1), 'rank': None, 'total': None, 'src': 'median'}
    return None


def build(zt, hot, members, klines, idxs, lookback=30, ind_map=None, rsr_data=None, dt=None):
    # 交易日轴（用上证）
    ic = to_close(idxs['sh000001'])
    mk = sorted(ic)
    ds = mk[-lookback:]
    last_day = ds[-1]
    sz = series_on(ds, to_close(idxs['sz399001']))

    # --- 主题池 ---
    themes = {}  # name -> {'kind':概念/板块, 'codes':[sym], 'note':str}
    hots = sorted(hot, key=lambda h: -(h.get('main_fund_diff') or 0))[:3]
    for h in hots:
        name = h['secu_name']
        st = members.get(name) or []
        codes = []
        for s in st:
            sc = s['secu_code']
            c = sym(sc[2:]) if sc[:2] in ('sh', 'sz', 'bj') else sym(sc)
            nm = (s.get('secu_name') or '').strip()
            if c and 'ST' not in nm and '退' not in nm:
                codes.append(c)
        if codes:
            themes[name] = {'kind': '概念', 'codes': codes,
                            'note': '财联社热点：主力净额 %.2f 亿' % ((h.get('main_fund_diff') or 0) / 1e8)}

    # 板块：近 6 日涨停行业家数 Top3
    ind_map = ind_map or {}
    for ind, n in top_industries(zt, 3):
        codes = []
        for d, ps in zt.items():
            for r in ps:
                if r['hybk'] == ind:
                    c = sym(r['c'])
                    if c and 'ST' not in r['n'] and '退' not in r['n']:
                        codes.append(c)
        codes = list(dict.fromkeys(codes))
        full = match_ind(ind_map, ind)
        pool = list(dict.fromkeys(full + codes)) if full else codes
        if len(pool) >= 3:
            themes[ind] = {'kind': '板块', 'codes': pool,
                           'note': '东财行业：近 6 日 %d 家涨停%s' % (n, '，全成分 %d 只' % len(full) if full else '')}

    names = {}
    for name, th in themes.items():
        for st_ in (members.get(name) or []):
            sc = st_['secu_code']
            c = sym(sc[2:]) if sc[:2] in ('sh', 'sz', 'bj') else sym(sc)
            if c:
                names[c] = (st_.get('secu_name') or '').strip()
    for d, ps in zt.items():
        for r in ps:
            c = sym(r['c'])
            if c:
                names[c] = r['n'].strip()
    for th_ in themes.values():
        for c in th_['codes']:
            if not names.get(c) and _IND_NAME.get(c):
                names[c] = _IND_NAME[c]

    # 涨停行业表（code6 → hybk，取最近一次出现）：概念型主题无同名行业时用于反查板块 RSR（2026-12-30）
    _hybk_of = {}
    for _d, _ps in zt.items():
        for _r in _ps:
            _hb = (_r.get('hybk') or '').strip()
            if _hb:
                _hybk_of[str(_r.get('c') or '').zfill(6)] = _hb

    # --- 个股指标 ---
    stat = {}
    for name, th in themes.items():
        for c in th['codes']:
            if c not in klines:
                continue
            rows = klines[c]
            cl = [float(r[2]) for r in rows]
            vo = [float(r[5]) for r in rows]
            if len(cl) < 70:
                continue
            ma20 = sum(cl[-20:]) / 20
            # 2026-12-16 修复索引错位：原判涨跌用 cl[-41+i]（近40根）却取 vo[i]（最早那40根的量）
            upv = sum(vo[-41 + i] for i in range(1, 41) if cl[-41 + i] > cl[-42 + i]) if len(cl) > 41 else 0
            totv = sum(vo[-40:]) or 1
            zt_rec = []
            for d, ps in zt.items():
                for r in ps:
                    if sym(r['c']) == c:
                        zt_rec.append((d, r['lbc']))
            stat[c] = dict(
                close=cl[-1], r30=(cl[-1] / cl[-31] - 1) * 100 if len(cl) > 31 else 0,
                r5=(cl[-1] / cl[-6] - 1) * 100, dev=(cl[-1] / ma20 - 1) * 100,
                ratio=upv / totv, vr=(statistics.mean(vo[-5:]) / statistics.mean(vo[-20:])) if statistics.mean(vo[-20:]) else 1,
                amt=statistics.mean([float(r[2]) * float(r[5]) * 100 for r in rows[-5:]]) / 1e8,
                lb=max([x[1] for x in zt_rec]) if zt_rec else 0, ztn=len(zt_rec),
                rsva20=calc_rsva20(rows, ic))

    # 猛兽横向强度：个股 RSR（全A 横截面 0~100）+ 所属行业 RSR
    if rsr_data:
        _rs = rsr_data.get('stocks') or {}
        _ipos = rsr_data.get('ind_pos') or {}
        for c, s_ in stat.items():
            q = _rs.get(c[2:] if len(c) > 6 else c)
            if q:
                s_['rsr'] = q.get('rsr')
                s_['rsr_low'] = bool(q.get('low'))
                s_['rsr_in_ind'] = q.get('in_ind')
                s_['ind_rsr'] = q.get('ind_rsr')
                s_['rsr_l3'] = q.get('l3')
                _pp = _ipos.get(q.get('l3') or '')
                if _pp:
                    s_['rsr_ind_rank'] = (_pp['rank'], _pp['total'])

    # --- 主题层 ---
    out_themes = {}
    for name, th in themes.items():
        codes = [c for c in th['codes'] if c in stat]
        if len(codes) < 3:
            continue
        cs = {c: to_close(klines[c]) for c in codes}
        cur = {}
        for c in codes:
            v = series_on(ds, cs[c])
            if v[-1] is not None:
                cur[c] = v
        if len(cur) < 3:
            continue
        # 2026-12-29：成分里若有"窗口期内才上市"的票，series_on 前段是 None → statistics.mean 会 TypeError
        #   → 改为跳过 None（与下方阶段序列 eq_l 同口径），并把 eq 前值填充后再算超额
        eq = []
        for i in range(len(ds)):
            _vals = [v[i] for v in cur.values() if v[i] is not None]
            eq.append(statistics.mean(_vals) if _vals else None)
        _lastv = None
        for i in range(len(eq)):
            if eq[i] is None:
                eq[i] = _lastv
            else:
                _lastv = eq[i]
        if eq[-1] is None:
            continue
        ex = [a - b + 100 if (a is not None and b is not None) else None for a, b in zip(eq, sz)]
        if ex[-1] is None or ex[-4] is None or ex[-6] is None:
            continue
        rank = sorted(cur, key=lambda c: -cur[c][-1])
        win = sum(1 for c in cur if cur[c][-1] > eq[-1])
        theme_stat = dict(
            ex=ex[-1] - 100, mom3=ex[-1] - ex[-4], mom5=ex[-1] - ex[-6],
            diff=[win, len(cur)], kind=th['kind'], note=th['note'],
            stage=stage_of(ex[-1] - 100, ex[-1] - ex[-4], ex[-1] - ex[-6], win, len(cur)),
            top=rank[:5], codes=rank, eq_series=ex, dates=ds)

        # 锚个股（主题第一名）当日状态 + 主题今日跌停家数（2026-12-30 · 羊哥第 6 节：锚跌停/一字=板块退潮硬条件）
        try:
            _ac = rank[0]
            _ar = klines.get(_ac) or []
            _anc = None
            if len(_ar) >= 2 and _ar[-1][0] == last_day:
                _o, _c, _h, _l = (float(_ar[-1][1]), float(_ar[-1][2]), float(_ar[-1][3]), float(_ar[-1][4]))
                _pc = float(_ar[-2][2])
                _ch = (_c / _pc - 1) * 100 if _pc else 0.0
                _lp = _limit_pct(_ac) * 100
                _flat = (_h - _l) < 0.005
                if _ch <= -(_lp - 0.6) and _flat:
                    _fl = '一字跌停'
                elif _ch <= -(_lp - 0.6):
                    _fl = '跌停'
                elif _ch >= _lp - 0.6 and _flat:
                    _fl = '一字涨停'
                elif _ch >= _lp - 0.6:
                    _fl = '涨停'
                else:
                    _fl = '—'
                _anc = dict(code=_ac, name=names.get(_ac, ''), chg=round(_ch, 2), flag=_fl)
            theme_stat['anchor'] = _anc
            _dts = {str(x.get('c') or '').zfill(6) for x in ((dt or {}).get(last_day.replace('-', '')) or [])}
            theme_stat['dt_n'] = sum(1 for c_ in codes if c_[2:] in _dts) if _dts else None
        except Exception:
            theme_stat['anchor'] = None
            theme_stat['dt_n'] = None

        # 阶段序列：用更长窗口回算每日阶段（供阶段带 / 时间线）
        ds_l = mk[-min(len(mk), max(lookback, 130)):]
        sz_l = series_on(ds_l, to_close(idxs['sz399001']))
        cur_l = {}
        for c in codes:
            v_l = series_on(ds_l, cs[c])
            if v_l and v_l[-1] is not None:
                cur_l[c] = v_l
        if len(cur_l) >= 3:
            eq_l = []
            for i in range(len(ds_l)):
                vals = [vv[i] for vv in cur_l.values() if vv[i] is not None]
                eq_l.append(statistics.mean(vals) if vals else None)
            ex_l = [(a_ - b_ + 100) if (a_ is not None and b_ is not None) else None
                    for a_, b_ in zip(eq_l, sz_l)]
            win_l = [sum(1 for vv in cur_l.values()
                         if vv[i] is not None and eq_l[i] is not None and vv[i] > eq_l[i])
                     for i in range(len(ds_l))]
            # 阶段判定用「滚动 30 日超额」（与主题表口径一致，避免窗口起点不同导致矛盾）
            W_ = max(lookback, 30)
            ex_r = []
            for i in range(len(ds_l)):
                a0, b0 = i - W_ + 1, i
                if a0 < 0 or eq_l[b0] is None or eq_l[a0] is None or sz_l[b0] is None or sz_l[a0] is None:
                    ex_r.append(None)
                else:
                    ex_r.append(((eq_l[b0] / eq_l[a0] - 1) - (sz_l[b0] / sz_l[a0] - 1)) * 100)
            raw = []
            for i in range(len(ds_l)):
                if i < 6 or ex_r[i] is None or ex_r[i - 3] is None or ex_r[i - 6] is None:
                    raw.append(None)
                    continue
                raw.append(stage_of(ex_r[i], ex_r[i] - ex_r[i - 3], ex_r[i] - ex_r[i - 6],
                                    win_l[i], len(cur_l)))
            # 平滑：阶段切换需连续 2 日确认，吸收单日抖动
            stg_l, cur_s, pend, pn = [], None, None, 0
            for x in raw:
                if cur_s is None:
                    if x:
                        cur_s = x
                elif x == cur_s:
                    pend, pn = None, 0
                else:
                    if pend == x:
                        pn += 1
                    else:
                        pend, pn = x, 1
                    if pn >= 2:
                        cur_s, pend, pn = x, None, 0
                stg_l.append(cur_s)
            theme_stat['stage_dates'] = ds_l
            theme_stat['stage_series'] = stg_l
            if stg_l and stg_l[-1]:
                theme_stat['stage'] = stg_l[-1]
        if rsr_data:
            _hint = None
            try:
                _cnt = {}
                for _c in codes:
                    _hb = _hybk_of.get(_c[2:])
                    if _hb:
                        _cnt[_hb] = _cnt.get(_hb, 0) + 1
                if _cnt:
                    _hint = max(_cnt, key=lambda k: _cnt[k])
                theme_stat['ind_hint'] = _hint
            except Exception:
                _hint = None
            theme_stat['ind_rsr'] = theme_ind_rsr(name, theme_stat, rsr_data, hint=_hint)
        out_themes[name] = theme_stat

    # --- 情绪层（含张穗鸿「每日大盘 8 项打分」，2026-12-23） ---
    zt_days = sorted(zt)
    # 个股每日涨跌表（供「池内上涨占比」「次日打板红盘率」）
    chg_map = {}
    day_up = {}
    for c_, rr_ in klines.items():
        cm = {}
        pv_c = None
        for r_ in rr_:
            cc_ = float(r_[2])
            if pv_c:
                x_ = cc_ / pv_c - 1
                cm[r_[0]] = x_
                a_ = day_up.setdefault(r_[0], [0, 0])
                a_[1] += 1
                if x_ > 0:
                    a_[0] += 1
            pv_c = cc_
        chg_map[c_] = cm
    # 两市量能（上证 + 深证 成交量）
    vol_map = {}
    for k_ in ('sh000001', 'sz399001'):
        for r_ in (idxs.get(k_) or []):
            try:
                vol_map[r_[0]] = vol_map.get(r_[0], 0.0) + float(r_[5])
            except Exception:
                pass

    # 2027-01-01：大幅回撤家数（回头波 = 最高价→收盘 的回撤 ≥10%，羊哥第2节口径；池内候选池口径）
    huitou = {}
    for c_, rr_ in (klines or {}).items():
        for r_ in rr_:
            try:
                _hi, _cl = float(r_[3]), float(r_[2])
            except Exception:
                continue
            if _hi > 0 and _cl > 0 and (_hi / _cl - 1) * 100 >= 10:
                huitou[r_[0]] = huitou.get(r_[0], 0) + 1

    emo = []
    prev = None
    for d in zt_days:
        ps = zt[d]
        n = len(ps)
        h = max(x['lbc'] for x in ps)
        blow = 100 * sum(1 for x in ps if x.get('zbc', 0) > 0) / max(1, n)
        promo = None
        if prev:
            A = {x['c'] for x in prev}
            B = {x['c'] for x in ps}
            promo = 100 * len(A & B) / max(1, len(A))
        lb_n = sum(1 for x in ps if (x.get('lbc') or 0) >= 2)          # 连板家数
        dt_n = len((dt or {}).get(d, [])) if dt else None             # 跌停家数（大面）
        u_ = day_up.get(d if '-' in d else '%s-%s-%s' % (d[:4], d[4:6], d[6:8]))
        up_pct = round(100.0 * u_[0] / u_[1], 1) if u_ and u_[1] else None   # 池内上涨占比
        v_ = vol_map.get(d if '-' in d else '%s-%s-%s' % (d[:4], d[4:6], d[6:8]))
        daban = None                                                   # 次日打板红盘率（昨涨停今收红占比）
        if prev:
            hit = tot = 0
            for x in prev:
                vv = (chg_map.get(sym(x['c'])) or {}).get(d if '-' in d else '%s-%s-%s' % (d[:4], d[4:6], d[6:8]))
                if vv is not None:
                    tot += 1
                    if vv > 0:
                        hit += 1
            daban = round(100.0 * hit / tot, 1) if tot else None
        _ddk = d if '-' in d else '%s-%s-%s' % (d[:4], d[4:6], d[6:8])
        emo.append(dict(date=d, n=n, h=h, blow=round(blow, 1),
                        promo=None if promo is None else round(promo, 1),
                        state=emotion_state(n, h, promo, blow),
                        lb=lb_n, dt=dt_n, up=up_pct, daban=daban,
                        ht=huitou.get(_ddk, 0),
                        vol=round(v_ / 1e8, 1) if v_ else None))
        prev = ps

    # 张穗鸿「每日大盘 8 项打分」：逐项与前交易日比，变好记 1 分（满分 8；8 分=超强，≤2 分=冰点）
    def _better(a, b_, up=True):
        if a is None or b_ is None:
            return None
        return (a > b_) if up else (a < b_)
    for i, e_ in enumerate(emo):
        if i == 0:
            e_['score'] = None
            e_['score_max'] = None
            e_['score_items'] = ''
            continue
        p_ = emo[i - 1]
        _ic = [('最高板', _better(e_['h'], p_['h'])),
               ('涨停数', _better(e_['n'], p_['n'])),
               ('连板数', _better(e_.get('lb'), p_.get('lb'))),
               ('量能', _better(e_.get('vol'), p_.get('vol'))),
               ('大面', _better(e_.get('dt'), p_.get('dt'), False)),
               ('上涨比', _better(e_.get('up'), p_.get('up'))),
               ('打板红盘', _better(e_.get('daban'), p_.get('daban'))),
               ('炸板率', _better(e_['blow'], p_['blow'], False))]
        _val = [x for x in _ic if x[1] is not None]
        e_['score'] = sum(1 for x in _val if x[1])
        e_['score_max'] = len(_val)
        e_['score_items'] = ' '.join(('%s%s' % (nm_, '✓' if ok_ else '✗')) for nm_, ok_ in _val)

    # 全池每日涨停家数（决策图「跟风相对强度」的分母，同口径可跨日比）
    pool_zt = {}
    for c_, rr_ in klines.items():
        pv_ = None
        lp_ = _limit_pct(c_)
        for r_ in rr_:
            cc_ = float(r_[2])
            if pv_ is not None and cc_ >= round(pv_ * (1 + lp_), 2) - 0.011:
                pool_zt[r_[0]] = pool_zt.get(r_[0], 0) + 1
            pv_ = cc_

    # 指数 vs 平均股价（中位数）背离（2026-12-30 · 羊哥第 6 节「上证三连阳 vs 平均股价放量阴线」；只作阅读提示，不作择时）
    _iv = None
    try:
        if len(mk) >= 2:
            _idx_chg = (ic[mk[-1]] / ic[mk[-2]] - 1) * 100
            _med = None
            _upp = None
            _src = ''
            for _p in ('outputs/market_width_latest.json', 'market_width_latest.json'):
                if os.path.exists(_p):
                    try:
                        _mw = json.load(open(_p, encoding='utf-8'))
                        if str(_mw.get('bar_date') or _mw.get('date') or '') == last_day:
                            _med = _mw.get('median_chg')
                            _upp = _mw.get('up_pct')
                            _src = 'market_width'
                    except Exception:
                        pass
                    break
            if _med is None:
                _vv = sorted(x for x in ((chg_map.get(c_) or {}).get(last_day) for c_ in chg_map) if x is not None)
                if _vv:
                    _med = round(_vv[len(_vv) // 2] * 100, 2)
                    _src = '池内中位'
            if _med is not None:
                _med = round(float(_med), 2)
                if _idx_chg > 0.2 and _med < -0.3:
                    _fl2 = '指数失真（涨指数不赚钱）'
                elif _idx_chg < -0.2 and _med > 0.3:
                    _fl2 = '指数弱个股强（跌指数不亏钱）'
                else:
                    _fl2 = '同步'
                _iv = dict(idx_chg=round(_idx_chg, 2), median=_med, up_pct=_upp, flag=_fl2, src=_src)
    except Exception:
        _iv = None

    return dict(last_day=last_day, dates=ds, themes=out_themes, stat=stat, emo=emo,
                names=names, pool_zt=pool_zt, idx_vs_avg=_iv,
                rsr_date=(rsr_data or {}).get('date') or '',
                rsr_n=(rsr_data or {}).get('n') or 0,
                rsr_meta=(rsr_data or {}).get('meta') or {},
                rsr_n_low=(rsr_data or {}).get('n_low') or 0,
                rsr_ind_src=(rsr_data or {}).get('ind_src') or '')


# ---------------- 3. 渲染层 ----------------
def render(b, outdir, dpi=150):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    from matplotlib import font_manager as fm
    from datetime import datetime

    import glob as _glob
    cands = ['/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
             '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc',
             os.path.expanduser('~/.fonts/NotoSansSC-Regular.otf')]
    cands += _glob.glob(os.path.expanduser('~/.fonts/*.otf')) + _glob.glob(os.path.expanduser('~/.fonts/*.ttc'))
    cands += _glob.glob('/usr/share/fonts/**/*Noto*SC*', recursive=True)
    cands += _glob.glob('/usr/share/fonts/**/*wqy*', recursive=True)
    cands += _glob.glob('/usr/share/fonts/**/NotoSansCJK*', recursive=True)
    for p in cands:
        if p and os.path.exists(p):
            try:
                fm.fontManager.addfont(p)
            except Exception:
                pass
    plt.rcParams['font.family'] = ['Noto Sans SC', 'Noto Sans CJK JP', 'WenQuanYi Zen Hei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False

    os.makedirs(outdir, exist_ok=True)
    day = b['last_day']
    ds = b['dates']
    xs = [datetime.strptime(d, '%Y-%m-%d') for d in ds]
    th = b['themes']
    emo = b['emo']

    fig = plt.figure(figsize=(16.5, 13), dpi=dpi)
    gs = fig.add_gridspec(3, 2, height_ratios=[1, 1.25, 1.25], hspace=.34, wspace=.22)

    # ① 情绪
    ax = fig.add_subplot(gs[0, 0])
    ed = [datetime.strptime(e['date'], '%Y%m%d') for e in emo]
    ax.bar(ed, [e['n'] for e in emo], width=.6, color='#c0392b', alpha=.8)
    ax2 = ax.twinx()
    ax2.plot(ed, [e['h'] for e in emo], 'o-', color='#2471a3', lw=1.8)
    ax2.plot(ed, [e['promo'] if e['promo'] is not None else None for e in emo], 's--',
             color='#8e44ad', lw=1.5)
    _est = ''
    if emo and emo[-1].get('score') is not None:
        _est = ' · 情绪分 %d/%d' % (emo[-1]['score'], emo[-1]['score_max'])
    _ivg = b.get('idx_vs_avg')
    _ivl = ('\n指数 vs 平均股价：上证 %+.2f%% ｜ 中位 %+.2f%% → %s' % (_ivg['idx_chg'], _ivg['median'], _ivg['flag'])) if _ivg else ''
    ax.set_title('① 情绪周期（涨停家数 / 最高板 / 晋级率）· 当前：%s%s%s'
                 % (emo[-1]['state'] if emo else '—', _est, _ivl), fontsize=(10.5 if _ivl else 12))
    ax.tick_params(axis='x', labelrotation=45, labelsize=8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d'))
    ax.grid(alpha=.2)

    # ② 主题超额 + 阶段
    ax = fig.add_subplot(gs[0, 1])
    cmap = plt.get_cmap('tab10')
    for i, (name, v) in enumerate(sorted(th.items(), key=lambda kv: -kv[1]['ex'])):
        ax.plot(xs, v['eq_series'], lw=2.2, color=cmap(i), label='%s %+.1f' % (name, v['ex']))
    ax.axhline(100, color='black', lw=.7, alpha=.4)
    ax.set_title('② 主题超额（相对深证成指，起点=100）', fontsize=12)
    ax.legend(fontsize=8, loc='upper left')
    ax.tick_params(axis='x', labelrotation=45, labelsize=8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d'))
    ax.grid(alpha=.2)

    # ③ 三轨散点
    ax = fig.add_subplot(gs[1, :])
    for i, name in enumerate(sorted(th, key=lambda k: -th[k]['ex'])):
        codes = th[name]['top']
        xx = [b['stat'][c]['r30'] for c in codes if c in b['stat']]
        yy = [b['stat'][c]['ratio'] for c in codes if c in b['stat']]
        ss = [(b['stat'][c]['lb'] + 1) * 90 for c in codes if c in b['stat']]
        ax.scatter(xx, yy, s=ss, color=cmap(i), alpha=.72, edgecolor='white', lw=.8, label=name)
        for c in codes:
            if c in b['stat']:
                ax.annotate(b['names'].get(c, c), (b['stat'][c]['r30'], b['stat'][c]['ratio']),
                            textcoords='offset points', xytext=(5, 4), fontsize=7.5)
    ax.axhline(.6, color='#888', ls='--', lw=.9)
    ax.axvline(15, color='#888', ls='--', lw=.9)
    ax.set_xlabel('趋势：近 30 日涨幅（%）')
    ax.set_ylabel('自身合力：上涨日量能占比')
    ax.set_title('③ 三轨合一（点大小 = 最高连板）', fontsize=12)
    ax.legend(fontsize=8, ncol=3)
    ax.grid(alpha=.2)

    # ④ 表格
    ax = fig.add_subplot(gs[2, :])
    ax.axis('off')
    rows = []
    for name, v in sorted(th.items(), key=lambda kv: -kv[1]['ex']):
        rows.append([name, v['kind'], v['stage'], '%+.1fpp' % v['ex'],
                     '%+.0f' % v['mom3'], '%d/%d' % (v['diff'][0], v['diff'][1]),
                     '、'.join(b['names'].get(x, x) for x in v['top'][:3])])
    header = ['主题', '类型', '阶段', '超额', '近3日动量', '扩散', '前三名']
    tb = ax.table(cellText=rows, colLabels=header, loc='center', cellLoc='center')
    tb.auto_set_font_size(False)
    tb.set_fontsize(9)
    tb.scale(1, 1.55)
    ax.set_title('④ 主题三轨明细（超额 = 主题等权 − 深证成指）', fontsize=12)

    fig.suptitle('三轨看板 · %s（趋势 / 情绪 / 资金）' % day, fontsize=15, y=.995)
    fn = os.path.join(outdir, '三轨看板_%s.png' % day)
    fig.savefig(fn, bbox_inches='tight')
    plt.close(fig)
    return fn


STAGE_COLOR = {'跑输大盘': '#95a5a6', '修复初期': '#7fb3d5', '一阶段': '#5499c7',
               '一龙独走': '#f5b041', '主升二阶段': '#e67e22',
               '主升二阶段（刚加速）': '#d35400', '主升三阶段（加速）': '#c0392b'}
STAGE_SHORT = {'跑输大盘': '跑输', '修复初期': '修复', '一阶段': '一阶段', '一龙独走': '一龙独走',
               '主升二阶段': '主升二', '主升二阶段（刚加速）': '主升二', '主升三阶段（加速）': '主升三'}


def stage_timeline(b, name):
    """返回 [(起始日, 结束日, 阶段)]，合并连续同阶段"""
    v = b['themes'].get(name) or {}
    ds = v.get('stage_dates') or []
    st = v.get('stage_series') or []
    segs = []
    for d, x in zip(ds, st):
        if x is None:
            continue
        if segs and segs[-1][2] == x:
            segs[-1][1] = d
        else:
            segs.append([d, d, x])
    return [(a_, b_, c_) for a_, b_, c_ in segs]


def render_md(b, path):
    th = b['themes']
    L = ['# 三轨看板 · %s\n' % b['last_day']]
    L.append('## 情绪周期')
    e = b['emo'][-1] if b['emo'] else None
    if e:
        _sc = ''
        if e.get('score') is not None:
            _sc = ' ｜ 张穗鸿情绪分 **%d/%d**' % (e['score'], e['score_max'])
        L.append('- %s：涨停 %d 家、最高 %d 板、晋级率 %s、炸板率 %.0f%% → **%s**%s'
                 % (e['date'], e['n'], e['h'], ('—' if e['promo'] is None else '%.0f%%' % e['promo']),
                    e['blow'], e['state'], _sc))
        # 逐日情绪表（日期 / 涨停 / 最高板 / 连板 / 晋级率 / 炸板率 / 跌停 / 量能环比 / 池内上涨 / 打板红盘 / 情绪分 / 阶段）
        L.append('')
        L.append('| 日期 | 涨停 | 最高板 | 连板 | 晋级率 | 炸板率 | 跌停 | 大幅回撤 | 量能环比 | 池内上涨 | 打板红盘 | 情绪分 | 阶段 |')
        L.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
        _em = b['emo']
        for _i, _e in enumerate(_em):
            _vc = '—'
            if _i > 0 and _e.get('vol') and _em[_i - 1].get('vol'):
                _vc = '%+.0f%%' % ((_e['vol'] / _em[_i - 1]['vol'] - 1) * 100)
            _sc2 = ('%d/%d' % (_e['score'], _e['score_max'])) if _e.get('score') is not None else '—'
            _dd = str(_e['date'])
            _dd = ('%s-%s' % (_dd[4:6], _dd[6:8])) if (len(_dd) == 8 and '-' not in _dd) else _dd[5:]
            L.append('| %s | %d | %d | %s | %s | %.0f%% | %s | %s | %s | %s | %s | %s | %s |'
                     % (_dd, _e['n'], _e['h'],
                        ('—' if _e.get('lb') is None else str(_e['lb'])),
                        ('—' if _e.get('promo') is None else '%.0f%%' % _e['promo']),
                        _e['blow'],
                        ('—' if _e.get('dt') is None else str(_e['dt'])),
                        ('—' if _e.get('ht') is None else str(_e['ht'])),
                        _vc,
                        ('—' if _e.get('up') is None else '%.0f%%' % _e['up']),
                        ('—' if _e.get('daban') is None else '%.0f%%' % _e['daban']),
                        _sc2, _e['state']))
        L.append('')
        L.append('> 情绪分＝张穗鸿「每日大盘 8 项打分」：最高板↑ / 涨停家数↑ / 连板家数↑ / 量能↑ / 跌停家数↓（大面）/ 池内上涨占比↑ / 昨日涨停今日红盘率↑（次日打板）/ 炸板率↓ —— 逐项与前交易日比较，变好记 1 分，满分 8（8=超强，≤2=冰点）。池内上涨为候选池（%d 只）口径，非全市场。 大幅回撤 = 池内「回头波」（最高价→收盘 回撤 ≥10%）家数，亦为池内口径（羊哥第2节：≥1%% 时次日 +0.317%/胜率66%%，仅 35 日样本、只作刻度）' % len(b.get('stat') or {}))
    _iv = b.get('idx_vs_avg')
    if _iv:
        L.append('- 指数 vs 平均股价：上证 %+.2f%% ｜ 中位 %+.2f%% ｜ 上涨占比 %s → **%s**（口径：%s；只作阅读提示，不作择时——近亲假设 #31 已否决）'
                 % (_iv['idx_chg'], _iv['median'],
                    ('%.1f%%' % _iv['up_pct']) if _iv.get('up_pct') is not None else '—',
                    _iv['flag'], _iv.get('src', '')))
    L.append('\n## 主题三轨')
    L.append('| 主题 | 类型 | 阶段 | 超额 | 近3日 | 扩散 | 板块RSR | 锚个股 | 锚今日 | 主题跌停 | 前三名 |')
    L.append('|---|---|---|---|---|---|---|---|---|---|---|')
    for name, v in sorted(th.items(), key=lambda kv: -kv[1]['ex']):
        _ir = v.get('ind_rsr') or {}
        _irstr = '—'
        if _ir.get('rsr') is not None:
            _irstr = '%.1f' % _ir['rsr']
            if _ir.get('rank'):
                _irstr += ' (%d/%d)' % (_ir['rank'], _ir['total'])
            elif _ir.get('src') == 'median':
                _irstr += ' (中位)'
            if str(_ir.get('src') or '').endswith('+hint'):
                _irstr += '·hint(%s)' % (_ir.get('name') or '')
        _anc = v.get('anchor') or {}
        _ancstr = ('%s(%s)' % (_anc.get('name') or _anc.get('code', ''), _anc.get('code', ''))) if _anc else '—'
        _ancchg = ('%+.1f%% %s' % (_anc.get('chg', 0), _anc.get('flag', ''))) if _anc else '—'
        _dtn = ('%d' % v['dt_n']) if v.get('dt_n') is not None else '—'
        L.append('| %s | %s | %s | %+.1fpp | %+.1f | %d/%d | %s | %s | %s | %s | %s |'
                 % (name, v['kind'], v['stage'], v['ex'], v['mom3'], v['diff'][0], v['diff'][1],
                    _irstr, _ancstr, _ancchg, _dtn,
                    '、'.join(b['names'].get(x, x) for x in v['top'][:3])))
    L.append('\n> 锚个股 = 该主题第一名（按窗口内等权归一化涨幅排序）；「锚今日」= 当日涨跌 + 状态（跌停 / 一字跌停 / 涨停 / 一字涨停）。'
             '羊哥第 6 节：**锚出现带动的跌停潮 = 退潮开始；锚没跌停 = 分歧不是退潮**（2026-12-30 网安→天融信/电科网安未跌停即判分歧）。'
             '「主题跌停」= 该主题成分今日在跌停池（东财 getTopicDTPool）的家数。仅展示，不作择时开关。'
             '板块RSR 匹配顺序：行业名精确 → 前缀互含 → 主题涨停成分的涨停行业(hint，标 +hint) → 主题成分 ind_rsr 中位（标「中位」）→ 无则「—」。')
    L.append('\n## 主题前三对比（RSVA20 = 20日相对强度 (RSV1+RSV2)/2，基准上证；RSR = 猛兽全A横截面 0~100；行业RSR/行排 = 该股三级行业 RSR 及其在行业表中的排名）')
    L.append('| 主题 | 前三名 | RSR | 行业RSR | 行排 | RSVA20 | 30日 | 距MA20 | 涨日量能 | 量比 | 日均额 | 连板 |')
    L.append('|---|---|---|---|---|---|---|---|---|---|---|---|')
    for name, v in sorted(th.items(), key=lambda kv: -kv[1]['ex']):
        for c in v['top'][:3]:
            s_ = b['stat'].get(c)
            if not s_:
                continue
            _rk = s_.get('rsr_ind_rank')
            L.append('| %s | %s | %s | %s | %s | %s | %+.1f%% | %+.1f%% | %.2f | %.2f | %.1f亿 | %d |'
                     % (name, b['names'].get(c, c),
                        (('%.1f' % s_['rsr']) + ('↓' if s_.get('rsr_low') else '')) if s_.get('rsr') is not None else '—',
                        ('%.1f' % s_['ind_rsr']) if s_.get('ind_rsr') is not None else '—',
                        ('%d/%d' % (_rk[0], _rk[1])) if _rk else '—',
                        ('%.1f' % s_['rsva20']) if s_.get('rsva20') is not None else '—',
                        s_['r30'], s_['dev'], s_['ratio'], s_['vr'], s_['amt'], s_['lb']))
    _rm = b.get('rsr_meta') or {}
    if _rm:
        _nt = _rm.get('n_total') or 0
        _nk = _rm.get('n_kept') or 0
        _uhs = _rm.get('n_universe_hs') or _rm.get('n_universe') or 0
        _uall = _rm.get('n_universe') or 0
        _warn = ('  ⚠️ **今日强度快照有效样本仅 %d 只（<4000，取数失败偏多）→ RSR 列空缺偏多，勿当「都弱」解读**' % _nt) if (_nt and _nt < 4000) else ''
        L.append('\n> RSR 口径：快照日 %s ｜ 入表 %d 只（主快照只保留 RSR≥40）＋低值补全 %d 只（**带 ↓ = RSR<40，取自 strength_rsr_low.csv**）｜ 有效样本 %d 只 / 沪深 %d 只（全 A 含北交所 %d 只）｜ 「—」三类：**RSR 整格空 = 快照未覆盖（取数缺失；ST/新股/北交所按设计不入快照）**；**RSR 有 · 行业RSR 空 = 行业未分类**；**行排空 = 该三级行业无自建行业指数**%s'
                 % (_rm.get('date') or b.get('rsr_date') or '—', _nk, b.get('rsr_n_low') or 0, _nt, _uhs, _uall, _warn))
    L.append('\n## 阶段时间线（主题阶段切换）')
    L.append('| 主题 | 当前阶段 | 切换记录（起始日 → 结束日：阶段） |')
    L.append('|---|---|---|')
    for name, v in sorted(th.items(), key=lambda kv: -kv[1]['ex']):
        segs = stage_timeline(b, name)
        txt = '；'.join('%s→%s %s' % (a_[5:], b_[5:], c_) for a_, b_, c_ in segs[-5:])
        L.append('| %s | %s | %s |' % (name, v['stage'], txt or '—'))

    L.append('\n## 个股三轨')
    L.append('| 名称 | RSR | 30日 | 涨日量能 | 量比 | 距MA20 | 日均额 | 连板 |')
    L.append('|---|---|---|---|---|---|---|---|')
    _rows = sorted(b['stat'].items(), key=lambda kv: -kv[1]['ratio'])[:40]
    for c, s in _rows:
        L.append('| %s | %s | %+.0f%% | %.2f | %.2f | %+.1f%% | %.1f亿 | %d |'
                 % (b['names'].get(c, c),
                    ('%.1f' % s['rsr']) if s.get('rsr') is not None else '—',
                    s['r30'], s['ratio'], s['vr'], s['dev'], s['amt'], s['lb']))
    if len(b['stat']) > len(_rows):
        L.append('\n> 涨日量能前 40 名（候选池共 %d 只），完整数据见缓存 kline.json' % len(b['stat']))
    open(path, 'w').write('\n'.join(L))
    return path




def _limit_pct(code):
    c6 = code[2:]
    return 0.20 if (c6.startswith('300') or c6.startswith('301') or c6.startswith('688')) else 0.10


def _kline_df(rows):
    return [dict(d=r[0], o=float(r[1]), c=float(r[2]), h=float(r[3]), l=float(r[4]), v=float(r[5]))
            for r in rows]


def render_decision(b, klines, outdir, window=90, dpi=155):
    """PPT 样式：主图龙头 K 线 + 均线 + 同题材 2 只「归一化 K 线」叠加 + 节点标注（2026-12-22 由虚线改 K 线）"""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    from matplotlib import font_manager as fm
    from datetime import datetime
    import glob as _glob
    cands = ['/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
             os.path.expanduser('~/.fonts/NotoSansSC-Regular.otf')]
    cands += _glob.glob('/usr/share/fonts/**/*wqy*', recursive=True)
    cands += _glob.glob('/usr/share/fonts/**/NotoSansCJK*', recursive=True)
    for p in cands:
        if p and os.path.exists(p):
            try:
                fm.fontManager.addfont(p)
            except Exception:
                pass
    plt.rcParams['font.family'] = ['Noto Sans SC', 'WenQuanYi Zen Hei', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False

    os.makedirs(outdir, exist_ok=True)
    made = []
    for name, v in b['themes'].items():
        codes = [c for c in v['top'][:3] if c in klines]
        if not codes:
            continue
        main = codes[0]
        rows = _kline_df(klines[main])
        if len(rows) < 80:
            continue
        seg = rows[-window:]
        dates = [datetime.strptime(x['d'], '%Y-%m-%d') for x in seg]
        closes_all = [x['c'] for x in rows]

        def ma(n):
            out = []
            for i in range(len(rows)):
                out.append(sum(closes_all[max(0, i - n + 1):i + 1]) / min(n, i + 1))
            return out[-window:]

        ma5, ma10, ma20, ma60 = ma(5), ma(10), ma(20), ma(60)

        fig, (ax, axv) = plt.subplots(2, 1, figsize=(14, 8.4), dpi=dpi,
                                      gridspec_kw={'height_ratios': [3.4, 1]}, sharex=True)
        w = 0.62
        for i, x in enumerate(seg):
            col = '#d62728' if x['c'] >= x['o'] else '#2ca02c'
            ax.vlines(dates[i], x['l'], x['h'], color=col, lw=.9)
            ax.add_patch(plt.Rectangle((mdates.date2num(dates[i]) - w / 2, min(x['o'], x['c'])),
                                       w, max(abs(x['c'] - x['o']), 1e-6), color=col,
                                       alpha=.9 if x['c'] >= x['o'] else .8))
        ax.plot(dates, ma5, lw=.9, color='#333', label='MA5')
        ax.plot(dates, ma10, lw=.9, color='#8e44ad', label='MA10')
        ax.plot(dates, ma20, lw=.9, color='#e67e22', label='MA20')
        ax.plot(dates, ma60, lw=.9, color='#16a085', label='MA60')
        ax.set_ylabel('%s 价格' % b['names'].get(main, main))
        # 底部留白：放「同题材其他个股涨停」标记
        lo_ = min(x['l'] for x in seg)
        hi_ = max(x['h'] for x in seg)

        # 2026-12-22：第 2/3 名也以 K 线叠加 —— 以「窗口首个共同交易日收盘」归一化到龙头价格轴，
        # 画成细空心蜡烛（hollow，不同颜色），形态/强弱可直接与龙头对比（原为 twinx 虚线）。
        colors = ['#2471a3', '#e67e22']
        for k, c2 in enumerate(codes[1:]):
            r2 = _kline_df(klines[c2])[-window:]
            m2 = {x['d']: x for x in r2}
            scale = None
            for x in seg:
                y0 = m2.get(x['d'])
                if y0 and y0.get('c'):
                    scale = x['c'] / y0['c']
                    break
            if not scale:
                continue
            col2 = colors[k % 2]
            w2 = 0.26
            dx = 0.24 if k == 0 else -0.24      # 左右错开，避免与龙头蜡烛重叠看不清
            for i, x in enumerate(seg):
                y = m2.get(x['d'])
                if not y:
                    continue
                o_, c_, h_, l_ = y['o'] * scale, y['c'] * scale, y['h'] * scale, y['l'] * scale
                lo_ = min(lo_, l_)
                hi_ = max(hi_, h_)
                xnum = mdates.date2num(dates[i]) + dx
                ax.vlines(xnum, l_, h_, color=col2, lw=.7, alpha=.85, zorder=3)
                ax.add_patch(plt.Rectangle((xnum - w2 / 2, min(o_, c_)),
                                           w2, max(abs(c_ - o_), 1e-6), facecolor='none',
                                           edgecolor=col2, lw=.75, alpha=.95, zorder=3))
            ax.plot([], [], color=col2, lw=1.2, label='%s（叠加K·首日归一）' % b['names'].get(c2, c2))

        span_ = max(hi_ - lo_, hi_ * 0.02)
        ax.set_ylim(lo_ - span_ * 0.46, hi_ + span_ * 0.06)

        # 同题材其他个股的涨停日（跟风梯队）
        seg_d = {x['d'] for x in seg}
        fan = {d: [] for d in seg_d}
        for c in v.get('codes') or []:
            if c == main or c not in klines:
                continue
            rr = _kline_df(klines[c])
            if len(rr) < 5:
                continue
            lp_ = _limit_pct(c)
            pv_ = None
            for x in rr:
                if pv_ is not None and x['c'] >= round(pv_ * (1 + lp_), 2) - 0.011:
                    if x['d'] in fan:
                        fan[x['d']].append(c)
                pv_ = x['c']
        fan_n = {d: len(cs) for d, cs in fan.items() if cs}
        _pz = b.get('pool_zt') or {}
        rel_n = {}
        for d_, c_ in fan_n.items():
            m_ = _pz.get(d_)
            rel_n[d_] = (100.0 * c_ / m_) if m_ else None
        fan_max = max(fan_n.items(), key=lambda kv: kv[1]) if fan_n else None

        prev = None
        run = 0
        for i, x in enumerate(seg):
            zt = False
            if prev:
                price = round(prev * (1 + _limit_pct(main)), 2)
                zt = x['c'] >= price - 0.011
            run = run + 1 if zt else 0
            if zt:
                ax.annotate('', xy=(mdates.date2num(dates[i]), x['l']),
                            xytext=(mdates.date2num(dates[i]), x['l'] - (x['h'] - x['l']) * .3 - x['c'] * .015),
                            arrowprops=dict(arrowstyle='-|>', color='#c0392b', lw=1.1))
                if run >= 2:
                    ax.text(dates[i], x['l'] - (x['h'] - x['l']) * .5 - x['c'] * .025, '%d板' % run,
                            fontsize=7.5, color='#c0392b', ha='center')
            prev = x['c']
        hi_i = max(range(len(seg)), key=lambda i: seg[i]['h'])
        ax.annotate('区间高 %.2f' % seg[hi_i]['h'], xy=(dates[hi_i], seg[hi_i]['h']),
                    xytext=(6, 8), textcoords='offset points', fontsize=8.5, color='#c0392b')
        for i in range(len(seg) - 1, 1, -1):
            if seg[i]['c'] < ma10[i] <= seg[i - 1]['c']:
                ax.axvline(dates[i], color='#7f8c8d', ls=':', lw=1)
                ax.annotate('跌破MA10', xy=(dates[i], ax.get_ylim()[1]), xytext=(-5, -3),
                            textcoords='offset points', fontsize=8, color='#7f8c8d',
                            va='top', ha='right', annotation_clip=False,
                            bbox=dict(fc='white', ec='none', alpha=.85))
                break

        # 跟风涨停：柱高=当日同题材其他个股涨停家数，柱顶▲
        base_ = lo_ - span_ * 0.07
        step_ = span_ * 0.042
        for i, x in enumerate(seg):
            n = fan_n.get(x['d'], 0)
            if not n:
                continue
            hh = min(n, 8) * step_
            r_ = rel_n.get(x['d'])
            cc_ = '#c0392b' if (r_ is not None and r_ >= 25) else ('#e67e22' if (r_ is not None and r_ >= 15) else '#f0b27a')
            ax.vlines(dates[i], base_, base_ + hh, color=cc_, lw=2.0,
                      alpha=.9 if (r_ or 0) >= 15 else .75, zorder=4)
            ax.plot([dates[i]], [base_ + hh], marker='^', ms=3.8, color=cc_,
                    mec='white', mew=.3, zorder=5)
            if n >= 2:
                ax.text(dates[i], base_ + hh + step_ * 0.25, str(n), fontsize=6.5,
                        color='#d35400', ha='center', va='bottom', zorder=6)
        ax.text(0.006, 0.012, '▲ 同题材跟风涨停家数（柱高=家数，上限8；深红=占池内涨停≥25%，橙15~25%，浅<15%）', transform=ax.transAxes,
                fontsize=8, color='#e67e22', va='bottom')

        # 顶部阶段带（按日期铺色，标阶段短名）
        _dmin, _dmax = dates[0], dates[-1]
        for _d0, _d1, _st in stage_timeline(b, name):
            try:
                _x0 = max(datetime.strptime(_d0, '%Y-%m-%d'), _dmin)
                _x1 = min(datetime.strptime(_d1, '%Y-%m-%d'), _dmax)
            except Exception:
                continue
            if _x1 < _x0:
                continue
            ax.axvspan(_x0, _x1, ymin=0.982, ymax=1.0, lw=0,
                       color=STAGE_COLOR.get(_st, '#bdc3c7'), alpha=.85, zorder=3)
            if (_x1 - _x0).days >= 7:
                ax.text(_x0 + (_x1 - _x0) / 2, 0.991, STAGE_SHORT.get(_st, _st),
                        transform=ax.get_xaxis_transform(), ha='center', va='center',
                        fontsize=7.6, color='white', zorder=6)

        axv.bar(dates, [x['v'] for x in seg], width=w,
                color=['#d62728' if x['c'] >= x['o'] else '#2ca02c' for x in seg], alpha=.75)
        axv.set_ylabel('成交量')
        axv.grid(alpha=.2)
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d'))
        ax.xaxis.set_major_locator(mdates.DayLocator(interval=8))
        ax.grid(alpha=.2)
        _leg = ax.legend(fontsize=8.5, loc='upper left', framealpha=.92)
        if fan_max and fan_max[1] >= 2:
            _d0, _n0 = fan_max
            _r0 = rel_n.get(_d0)
            fan_txt = '跟风最热 %d 只（%s%s）' % (_n0, _d0[5:],
                                                 '，占池内涨停 %.0f%%' % _r0 if _r0 else '')
        else:
            fan_txt = '跟风稀疏（≤1只/日）'
        _tl = stage_timeline(b, name)
        _since = _tl[-1][0][5:] if _tl else ''
        _ir = v.get('ind_rsr') or {}
        _irt = ''
        if _ir.get('rsr') is not None:
            _irt = '板块RSR %.1f' % _ir['rsr']
            if _ir.get('rank'):
                _irt += '（%d/%d%s）' % (_ir['rank'], _ir['total'],
                                        '·%s' % _ir['name'] if _ir.get('name') else '')
            elif _ir.get('src') == 'median':
                _irt += '（主题股票中位）'
        _rsd = ''
        if b.get('rsr_date') and b.get('rsr_date') != b['last_day']:
            _rsd = '（RSR %s）' % b['rsr_date'][5:]
        # 2026-12-29：右轴加「相对窗口首日 %」刻度 —— 第 2/3 名是"首日归一 K 线"，涨跌幅可直接读；
        #   与左轴龙头价位严格一一对应（同一 ylim 换算），并在 0% 处画一条横虚线（=龙头首日收盘价）。
        try:
            _base_px = seg[0]['c']
            _yl0, _yl1 = ax.get_ylim()
            axr = ax.twinx()
            axr.set_ylim((_yl0 / _base_px - 1) * 100, (_yl1 / _base_px - 1) * 100)
            # 右轴用"整百分比"刻度（左轴价位刻度换算成 % 常常不是整数%；且下方留白区会换算成
            #   −100% 以下的怪刻度 → 只保留 ≥ −60% 的整数档）
            _p0 = max((_yl0 / _base_px - 1) * 100, -60.0)
            _p1 = (_yl1 / _base_px - 1) * 100
            _st = next((x for x in (2, 5, 10, 20, 25, 50) if _p1 - _p0 <= x * 8), 100)
            import math as _m
            _t = _m.ceil(_p0 / _st) * _st
            _tk = []
            while _t <= _p1 + 1e-9:
                _tk.append(_t)
                _t += _st
            axr.set_yticks(_tk)
            axr.set_yticklabels(['%+.0f%%' % v if abs(v) >= 1 else '0%' for v in _tk], fontsize=8.5)
            axr.set_ylabel('相对首日 %s 收盘的涨幅' % seg[0]['d'][5:], fontsize=9, color='#7f8c8d')
            axr.tick_params(colors='#7f8c8d', labelsize=8.5)
            for _sp in ('top', 'left'):
                axr.spines[_sp].set_visible(False)
            axr.grid(False)
            axr.axhline(0, color='#95a5a6', ls='--', lw=.8, zorder=1)
        except Exception as _e:
            print('右轴百分比刻度跳过：%s' % _e)

        ax.set_title('%s · %s ｜ %s（超额 %+.1fpp，扩散 %d/%d）\n当前阶段 %s（%s 起）%s｜ 主图 %s + 叠加（%s）｜ %s' % (
            v['kind'], name, v['stage'], v['ex'], v['diff'][0], v['diff'][1],
            v['stage'], _since, ('｜ ' + _irt + _rsd) if _irt else '',
            b['names'].get(main, main),
            '、'.join(b['names'].get(c, c) for c in codes[1:]), fan_txt),
            fontsize=11.5, pad=12)
        # ── 三股对比卡（2026-12-16）：RSVA(20日) + 30日 | 距MA20 | 涨日量能 | 量比 | 日均额 | 连板 ──
        try:
            _st = b.get('stat') or {}
            _has_rsr = any((_st.get(_c) or {}).get('rsr') is not None for _c in codes[:3])
            _hdr = ('三股对比   RSR | 行业RSR | 行排 | RSVA20' if _has_rsr else '三股对比   RSVA20') + \
                   ' | 30日 | 距MA20 | 涨日量能 | 量比 | 日均额 | 连板'
            _rows = [(_hdr, '#1b2631', True)]
            for _c in codes[:3]:
                _s = _st.get(_c) or {}
                _v = _s.get('rsva20')
                _row = '%-5s ' % b['names'].get(_c, _c)
                _cl, _bd = '#1b2631', False
                if _has_rsr:
                    _rv = _s.get('rsr')
                    _irv = _s.get('ind_rsr')
                    _rk = _s.get('rsr_ind_rank')
                    _row += '%s | %s | %s | ' % (
                        ('%5.1f' % _rv) if _rv is not None else '  —  ',
                        ('%5.1f' % _irv) if _irv is not None else '  —  ',
                        ('%7s' % ('%d/%d' % (_rk[0], _rk[1]))) if _rk else '      —')
                    if _rv is not None:
                        if _rv >= 85:
                            _cl, _bd = '#c0392b', True      # ≥85 高亮（红+粗）
                        elif _rv < 50:
                            _cl = '#95a5a6'                 # <50 变灰
                _row += '%s | %+6.1f%% | %+6.1f%% | %.2f | %.2f | %5.1f亿 | %d板' % (
                    ('%5.1f' % _v) if _v is not None else '  —  ',
                    _s.get('r30', 0), _s.get('dev', 0), _s.get('ratio', 0),
                    _s.get('vr', 0), _s.get('amt', 0), int(_s.get('lb', 0) or 0))
                _rows.append((_row, _cl, _bd))
            _fs = 6.6 if _has_rsr else 7.3
            _rend = None
            try:
                _rend = fig.canvas.get_renderer()
            except Exception:
                _rend = None
            # 2026-12-24：卡片从右上角（遮挡K线）移到左侧，紧挨左上角图例框右边
            _xL, _yT = 0.012, 0.960
            if _rend is not None:
                try:
                    _lb = _leg.get_window_extent(_rend)
                    _q0 = ax.transAxes.inverted().transform((_lb.x1 + 16, _lb.y1))
                    _q1 = ax.transAxes.inverted().transform((_lb.x0, _lb.y1))
                    _xL = max(0.006, min(_q0[0], 0.58))
                    _yT = min(0.975, max(0.80, _q1[1] - 0.004))
                except Exception:
                    pass
            _arts = [ax.text(_xL, _yT, _rows[0][0], transform=ax.transAxes, ha='left', va='top',
                             fontsize=_fs, zorder=9, color=_rows[0][1], fontweight='bold')]
            _dy = 0.0215
            if _rend is not None:
                try:
                    _dy = _arts[0].get_window_extent(_rend).height / max(ax.bbox.height, 1) * 1.42
                except Exception:
                    pass
            for _i, (_ln, _cl, _bd) in enumerate(_rows[1:], 1):
                _arts.append(ax.text(_xL, _yT - _i * _dy, _ln, transform=ax.transAxes, ha='left', va='top',
                                     fontsize=_fs, zorder=9, color=_cl,
                                     fontweight='bold' if _bd else 'normal'))
            try:
                _bbs = [_a.get_window_extent(_rend) for _a in _arts] if _rend is not None else []
                if _bbs:
                    _x0 = min(bb.x0 for bb in _bbs) - 6
                    _x1 = max(bb.x1 for bb in _bbs) + 6
                    _y0 = min(bb.y0 for bb in _bbs) - 5
                    _y1 = max(bb.y1 for bb in _bbs) + 5
                    _q0 = ax.transAxes.inverted().transform((_x0, _y0))
                    _q1 = ax.transAxes.inverted().transform((_x1, _y1))
                    ax.add_patch(plt.Rectangle((_q0[0], _q0[1]), _q1[0] - _q0[0], _q1[1] - _q0[1],
                                               transform=ax.transAxes, facecolor='white',
                                               edgecolor='#95a5a6', lw=0.8, alpha=.93, zorder=8, clip_on=False))
            except Exception:
                pass
        except Exception as _e:
            print('[warn] 三股对比卡渲染失败：%s' % _e, file=sys.stderr)
        fig.autofmt_xdate()
        fig.tight_layout()
        fn = os.path.join(outdir, '决策_%s_%s.png' % (name, b['last_day']))
        fig.savefig(fn)
        plt.close(fig)
        made.append(fn)
    return made


# ---------------- 4. 主流程 ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cache', default='./tt_cache')
    ap.add_argument('--industry-file', default='', help='em_industry.json 路径')
    ap.add_argument('--offline', action='store_true')
    ap.add_argument('--img-dir', default='./tt_out')
    ap.add_argument('--md-out', default=None)
    ap.add_argument('--lookback', type=int, default=30)
    a = ap.parse_args()

    os.makedirs(a.cache, exist_ok=True)
    P = lambda n: os.path.join(a.cache, n)

    def load_or(n, fn):
        if a.offline and os.path.exists(P(n)):
            return json.load(open(P(n)))
        try:
            v = fn()
            json.dump(v, open(P(n), 'w'), ensure_ascii=False)
            return v
        except Exception as ex:
            print('[warn] %s 取数失败：%s' % (n, ex), file=sys.stderr)
            if os.path.exists(P(n)):
                return json.load(open(P(n)))
            raise

    zt = load_or('zt.json', lambda: fetch_zt(8))
    try:
        dt = load_or('dt.json', lambda: fetch_dt(8))
    except Exception as _e:
        dt = {}
        print('[warn] 跌停池取数失败：%s' % _e, file=sys.stderr)
    hot = load_or('hot.json', fetch_hot_plates)
    members = {}
    for h in sorted(hot, key=lambda x: -(x.get('main_fund_diff') or 0))[:3]:
        try:
            members[h['secu_name']] = load_or('members_%s.json' % h['secu_code'],
                                             lambda c=h['secu_code']: fetch_plate_members(c))
        except Exception:
            members[h['secu_name']] = []
    idxs = load_or('index.json', fetch_index)
    ind_map = load_ind_map([a.industry_file] if getattr(a, 'industry_file', None) else None)
    if ind_map:
        print('[info] 行业全成分 %d 个行业' % len(ind_map))
    else:
        print('[warn] 未找到 em_industry.json，板块成员回退为涨停池集合', file=sys.stderr)

    # 猛兽体系横向强度（只读已有产物：quant_scan 已提交 strength_snapshot.csv / industry_rsr_*.csv）
    try:
        rsr_data = load_rsr_data()
    except Exception as e:
        rsr_data = None
        print('[warn] 加载 RSR 失败：%s' % e, file=sys.stderr)
    if rsr_data:
        _s2 = ('+%d(%s)' % (len(rsr_data['inds_alt']), rsr_data['ind_src_alt'])) if rsr_data.get('inds_alt') else ''
        print('[info] 猛兽横向强度：个股 RSR %d 只（%s）｜ 板块 RSR %d 个(%s)%s'
              % (rsr_data.get('n') or 0, rsr_data.get('date') or '-',
                 len(rsr_data.get('inds') or []), rsr_data.get('ind_src') or '-', _s2))
    else:
        print('[warn] 未找到 strength_snapshot.csv / industry_rsr_self.csv，决策图不显示 RSR', file=sys.stderr)

    # 候选池
    codes = set()
    for v in members.values():
        for s in v:
            sc = s['secu_code']
            c = sym(sc[2:]) if sc[:2] in ('sh', 'sz', 'bj') else sym(sc)
            if c:
                codes.add(c)
    for d, ps in list(zt.items())[-6:]:
        for r in ps:
            c = sym(r['c'])
            if c:
                codes.add(c)
    for ind, _n in top_industries(zt, 3):
        for c in match_ind(ind_map, ind):
            codes.add(c)
    codes = sorted(codes)
    print('[info] 候选池 %d 只' % len(codes))

    if a.offline and os.path.exists(P('kline.json')):
        klines = json.load(open(P('kline.json')))
    else:
        klines = fetch_kline(codes)
        json.dump(klines, open(P('kline.json'), 'w'))

    b = build(zt, hot, members, klines, idxs, a.lookback, ind_map, rsr_data, dt)
    fn = render(b, a.img_dir)
    try:
        made = render_decision(b, klines, a.img_dir)
        print('[ok] 决策图 %d 张' % len(made))
    except Exception as e:
        print('[warn] 决策图渲染失败：%s' % e, file=sys.stderr)
    md = a.md_out or os.path.join(a.img_dir, '三轨明细_%s.md' % b['last_day'])
    render_md(b, md)
    print('[ok]', fn)
    print('[ok]', md)
    print('[summary]', b['emo'][-1] if b['emo'] else None)
    for n, v in sorted(b['themes'].items(), key=lambda kv: -kv[1]['ex']):
        print('  %-8s %s %+.1fpp %s' % (n, v['stage'], v['ex'],
              '/'.join(b['names'].get(x, x) for x in v['top'][:3])))


if __name__ == '__main__':
    main()
