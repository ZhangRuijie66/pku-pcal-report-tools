# -*- coding: utf-8 -*-
"""稀溶液法测定极性分子的偶极矩 —— 数据读取 + 计算内核。

体系：正丁醇（极性，溶质）+ 环己烷（非极性，溶剂），5 个浓度点。

处理链与课程数据处理表（数据处理2.xlsx）及 2025 年参考报告一致：
  1) x   = (m₁/M₂) / [(m₁/M₂) + (m₂−m₁)/M₁]
  2) ε_环 = 2.023 − 0.0016·(T/K − 293)（环己烷 25 ℃ 附近的手册线性式）
     C₀   = (C′_环 − C′_空)/(ε_环 − 1)，C_分 = C′_空 − C₀
     ε    = (C′_样 − C_分)/C₀
  3) ε = a·x + ε₁，ρ = b·x + ρ₁ 两条线性拟合（OLS 参数标准误）
  4) 比重瓶：ρ_B = (m_B − m₀)/(m_w − m₀)·ρ_w(T)
  5) A = (ε₁−1)/(ε₁+2)/ρ₁，B = M₁/ρ₁，C = 3M₁/((ε₁+2)²ρ₁)
     P̄₂^∞ = A·(M₂ − bB) + aC（Hedestrand 外推，cm³·mol⁻¹）
  6) R = (n²−1)/(n²+2)·M₂/ρ₂（摩尔折射度，作电子极化度）
  7) μ/D = 12.81·sqrt[(P̄₂^∞ − R)·T]（P、R 以 m³·mol⁻¹ 计）
所有不确定度按 §3.10 口径给 2 位有效数字、末位对齐（格式化在 report.py）。
"""
from __future__ import annotations

import json
import math

import numpy as np

# μ(D) = 12.81·sqrt(P·T)：由 μ = sqrt(9ε₀kT·P/N_A) 换算到 Debye 的常数
MU_CONST = 12.81

# 环己烷介电常数的温度线性式（讲义/手册口径）：ε = A − B·(T/K − 293)
EPS_CYC_A = 2.023
EPS_CYC_B = 0.0016
EPS_CYC_T0 = 293.0

# 摩尔原子极化度约占总摩尔极化度的比例（参考报告 4.1.3 引教材）
P_ATOM_FRAC = 0.01

# 正丁醇偶极矩文献值 / D（CRC，参考报告[2]口径）
LIT_MU = 1.66

# 水的密度多项式（0~40 ℃，g·cm⁻³），比重瓶计算用
WATER_RHO_COEF = (0.999841, 6.7940e-5, -9.0953e-6, 1.0017e-7,
                  -1.1201e-9, 6.5363e-12)


def water_density(t_c):
    t = float(t_c)
    p = WATER_RHO_COEF
    return (p[0] + p[1] * t + p[2] * t ** 2 + p[3] * t ** 3
            + p[4] * t ** 4 + p[5] * t ** 5)


def _pick(row, new_key, old_key):
    """读质量字段：优先新键名，兼容旧数据/旧导出表里的 m1/m2。"""
    row = row or {}
    v = row.get(new_key)
    return v if v not in (None, '') else row.get(old_key)


def _any_num(vals):
    """这组读数里是否有任何一个能解析成数字（数组/标量都吃）。"""
    if not isinstance(vals, (list, tuple)):
        return _num(vals) is not None
    return any(_num(v) is not None for v in vals)


def _mean(vals):
    vals = [float(v) for v in (vals or []) if v not in (None, '')]
    return float(np.mean(vals)) if vals else None


def _ols(x, y):
    """y = m·x + b 的最小二乘，参数标准误按 (n−2) 估计。

    ⚠ 退化输入必须返回 NaN 而不是抛异常（原来 `m = sxy / sxx` 在 sxx = 0
    时抛 ZeroDivisionError）：
      · n < 3         —— 两点能连一条线但无法估残差，点更少则无意义；
      · sxx == 0      —— 所有 x 相同（例如 5 组溶液的电容读数被填成同一个值），
                         直线方向完全由数据决定不了。
    这两种情况都会让 Høst 外推的 ε₁、ρ₁ 失去意义，上层应当给出**可读的
    告警**而不是让用户看到 500 / 弹栈。
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    n = x.size
    nan = float('nan')
    if n < 3:
        return {'slope': nan, 'intercept': nan, 'sigma_slope': nan,
                'sigma_intercept': nan, 'r2': nan, 'n': int(n), 'sxx': 0.0,
                'degenerate': True}
    xm, ym = x.mean(), y.mean()
    sxx = float(((x - xm) ** 2).sum())
    if not (sxx > 0):
        return {'slope': nan, 'intercept': nan, 'sigma_slope': nan,
                'sigma_intercept': nan, 'r2': nan, 'n': int(n), 'sxx': 0.0,
                'degenerate': True}
    sxy = float(((x - xm) * (y - ym)).sum())
    m = sxy / sxx
    b = ym - m * xm
    resid = y - (m * x + b)
    ss_res = float((resid ** 2).sum())
    ss_tot = float(((y - ym) ** 2).sum())
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else nan
    s2 = ss_res / (n - 2)
    return {'slope': m, 'intercept': b,
            'sigma_slope': math.sqrt(s2 / sxx),
            'sigma_intercept': math.sqrt(s2 * (1.0 / n + xm * xm / sxx)),
            'r2': r2, 'n': int(n), 'sxx': sxx, 'degenerate': False}


# ---------------------------------------------------------------- 示例数据
def sample_data():
    """示例数据：与 数据处理2.xlsx（参考报告同批）逐位一致。"""
    return {
        'T': 20.7,
        'cyclo': {'c_empty': [4.05, 4.05], 'c_sample': [6.51, 6.51],
                  'rho': [0.77845]},
        'solutions': [
            {'m_butanol': 0.496, 'm_solvent': 11.488,
             'c_empty': [4.05, 4.05], 'c_sample': [6.70, 6.70],
             'rho': [0.77875]},
            {'m_butanol': 0.804, 'm_solvent': 11.501,
             'c_empty': [4.05, 4.05], 'c_sample': [6.87, 6.87],
             'rho': [0.77920]},
            {'m_butanol': 1.018, 'm_solvent': 11.508,
             'c_empty': [4.05, 4.05], 'c_sample': [7.00, 7.00],
             'rho': [0.77953]},
            {'m_butanol': 1.225, 'm_solvent': 11.507,
             'c_empty': [4.05, 4.05], 'c_sample': [7.14, 7.14],
             'rho': [0.77987]},
            {'m_butanol': 1.534, 'm_solvent': 11.526,
             'c_empty': [4.05, 4.05], 'c_sample': [7.36, 7.36],
             'rho': [0.78042]},
        ],
        'butanol': {'rho_de45': [0.80955], 'n': 1.3988},
        'pycno': {'m0': 20.486, 'mw': [25.555, 25.555], 'mB': 24.598},
    }


# ---------------------------------------------------------------- 数据清洗
def _num(v):
    """一个读数 → float；缺 / 非数字 / 非有限 → **None**。

    刻意返回 None 而不是 0：0 是一个真实读数（称量恰好读成 0 也要看得见），
    「没填」和「填了 0」在报告里是两回事，绝不能混。
    """
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _f(v):
    """内核算术用的取值：缺读数（None）→ NaN。

    用 NaN 而不是 None 当「这项还没算出来」的占位，是为了让整条计算链照常
    跑完（任何含 NaN 的式子结果仍是 NaN），不必在每一处算术前判 None。
    到 JSON 边界 ``pcal/jsonutil.core_json_dumps`` 会把 NaN 写成 null，
    前端 ``num()``/``pm()``、报告 ``pcal/sigfig`` 统一显示「—」，
    所以界面和报告里都不会出现 nan。
    """
    x = _num(v)
    return float('nan') if x is None else x


def _div(num_, den):
    """安全除法：分母为 0 → NaN（纯 Python 浮点除 0 会抛 ZeroDivisionError）。

    空数据时 `mw − m0`、`C₀`、`ρ₁` 这些分母可能是 0（用户填了相同读数）而不是
    NaN，让整项变成「算不出来」比把整个接口打成 500 合适。
    """
    if den is None or den == 0:
        return float('nan')
    return num_ / den


# ---------------------------------------------------------------- 空数据
#: 平行读数默认格子数：电容与密度都是测两次（2026-12-09 用户口径）。
REP_CELLS = {'c_sample': 2, 'rho': 2, 'c_empty': 2, 'mw': 2}

#: 溶液称量的第二项是什么：'total' = 溶液总质量（默认，m(环己烷)=总重−丁醇）；
#: 'cyclohexane' = 直接称的环己烷质量（总重=两者相加）。
MASS_MODES = ('total', 'cyclohexane')
MASS_MODE_LABEL = {'total': '溶液总质量', 'cyclohexane': '环己烷质量'}

#: 报告版本：'full' 完整版（含 4 讨论与结论全部小节）；
#: 'lite' 简写版（4 讨论与结论：4.1 讨论 + 4.2 结论，讨论不省略），
#: 绪论课第 39 页说明简写版的讨论部分不要求写、该部分成绩按满分计）。
REPORT_VERSIONS = ('full', 'lite')
REPORT_VERSION_LABEL = {'full': '完整版', 'lite': '简写版'}


def _pad_to(vals, n):
    """把一组读数补到 n 格：已有的原样保留，缺的补 None（只补形状不补数值）。"""
    got = list(vals) if isinstance(vals, (list, tuple)) else ([] if vals is None
                                                             else [vals])
    return got + [None] * (n - len(got)) if len(got) < n else got


def skeleton(template=None):
    """把一份数据换成同形状的「空壳」：行数、平行读数个数保持不变，
    所有数值置 None（字符串置 ''）。

    没有已保存数据时，表格按示例数据（2025 年那批）的行列规模铺**空行**
    （5 组溶液、C′空/环己烷 C′样/比重瓶 m_w 各 2 个平行读数格），
    打开就能照着填；**一个读数都不填**——2025 年别人的数值绝不借壳还魂
    （2026-11-29 口径：默认不许载入示例读数，演示请走「载入示例数据」）。
    """
    src = template if template is not None else sample_data()

    def blank(v):
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return None
        if isinstance(v, str):
            return ''
        if isinstance(v, dict):
            return {key: blank(x) for key, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [blank(x) for x in v]
        return v

    return blank(src)


def empty_data():
    """空数据形状（**默认状态**）：键与 :func:`sample_data` 齐全，且与示例
    **同行列规模**（溶液 5 行、平行读数各 2 格），读数全空。

    服务器在没有已保存数据文件时拿它当「当前数据」。以前回退的是
    ``sample_data()``，于是网页一打开就把 2025 年那批示例读数显示成自己的
    数据，没留神就导出 → 报告里全是别人的数（见 server._current_data）。
    示例现在只能由界面上的「载入示例数据」（``GET /api/sample``）显式载入。

    平行读数格子一律铺到 :data:`REP_CELLS`（电容、密度都是测两次）。
    """
    data = skeleton()
    for row in data['solutions']:
        row['rho'] = _pad_to(row['rho'], REP_CELLS['rho'])
    data['cyclo']['rho'] = _pad_to(data['cyclo']['rho'], REP_CELLS['rho'])
    data['butanol']['rho_de45'] = _pad_to(data['butanol']['rho_de45'],
                                          REP_CELLS['rho'])
    data['cyclo']['c_empty'] = _pad_to(data['cyclo']['c_empty'],
                                       REP_CELLS['c_empty'])
    data['cyclo']['c_sample'] = _pad_to(data['cyclo']['c_sample'],
                                        REP_CELLS['c_sample'])
    data['pycno']['mw'] = _pad_to(data['pycno']['mw'], REP_CELLS['mw'])
    for row in data['solutions']:
        row['c_empty'] = _pad_to(row['c_empty'], REP_CELLS['c_empty'])
        row['c_sample'] = _pad_to(row['c_sample'], REP_CELLS['c_sample'])
    return data


def _row_has_reading(row):
    """这一行溶液是否填过**任何**读数——全 None 的占位行不算填过。

    警告统计只数「填过数的行」：默认铺的 5 行空表不许制造
    「读数不全 / 拟合退化」这类噪声（与双液系同口径，2026-12）。
    """
    row = row or {}
    if any(_num(row.get(k)) is not None
           for k in ('m_butanol', 'm_solvent', 'm1', 'm2')):
        return True
    if _any_num(row.get('rho')):      # ρ 现在是平行读数数组
        return True
    return any(_num(v) is not None for v in
               (row.get('c_sample') or []) + (row.get('c_empty') or []))


def is_empty_data(data):
    """一格可用读数都没有 → 「尚未录入」。

    判据是**原始输入**里有没有任何能解析成数字的读数（温度、C′空、环己烷、
    各溶液、正丁醇、比重瓶），不看算出来的量——残缺数据仍算「有数据」，
    只是内核会另外给出「不足 3 组 / 读数不全」的告警。
    非 dict（None、字符串、列表）按空处理：这种输入本来就没什么可算的，
    不该把内置示例掺进来。
    """
    if not isinstance(data, dict):
        return True

    def any_num(vals):
        return any(_num(v) is not None for v in (vals or []))

    if _num(data.get('T')) is not None:
        return False
    if any_num(data.get('c_empty')):            # 旧版全局 C′空
        return False
    cyc = data.get('cyclo') or {}
    if (any_num(cyc.get('c_empty')) or any_num(cyc.get('c_sample'))
            or _any_num(cyc.get('rho'))):
        return False
    for s in (data.get('solutions') or []):
        s = s or {}
        if (any(_num(s.get(k)) is not None
                for k in ('m_butanol', 'm_solvent', 'm1', 'm2'))
                or _any_num(s.get('rho'))):
            return False
        if any_num(s.get('c_sample')) or any_num(s.get('c_empty')):
            return False
    but = data.get('butanol') or {}
    if (_any_num(but.get('rho_de45'))
            or _num(but.get('n')) is not None):
        return False
    py = data.get('pycno') or {}
    if (_num(py.get('m0')) is not None or _num(py.get('mB')) is not None
            or any_num(py.get('mw'))):
        return False
    return True


def normalize_data(data):
    """界面/JSON 数据整理成内核格式。

    ⚠ **缺的字段一律留 None / 空位，绝不拿示例数据回填数值**。以前这里是
    ``base = sample_data()`` 逐项补（连残缺的溶液行都按序号去借示例的
    m₁/m₂/ρ/C′），于是用户少填一格，报告里就悄悄多出 2025 年别人的读数，
    而且界面看不出来——静默造假比丢一行更糟。现在：

      · 数字解析失败 / 键缺失 → None；**平行读数数组里的空位保留成 None**
        （保住格子位次，前端才知道该格是「待填」而不是「这一列不存在」）；
      · 整行皆空的溶液行**也保留**（界面上刚点「+ 添加一行」还没填的那行），
        :func:`analyze` 只把「填过读数」的行计入警告统计，空行不制造噪声；
      · **键整个缺失**时按 :func:`skeleton` 的示例规模补空壳（只补形状、
        不补数值）；显式给了空列表（``[]``）就尊重原样——已保存数据什么样
        读回来就什么样；
      · 数据齐全时输出与改动前**逐位一致**（回归基准 μ=1.6627369 由
        tests/test_modules.py 钉住）。
    """
    if not isinstance(data, dict):
        return empty_data()
    shell = skeleton()
    out = {}

    def arr(vals, default, min_cells=None):
        """平行读数数组：逐位解析，空位保留 None；键缺失才按空壳补格子。

        ``min_cells``：一个读数都没有时至少铺这么多个**空格子**
        （密度与电容一样都是测两次，界面得有地方填）。
        已经填了读数的列表**长度不变**，不往里面塞假格子。
        """
        if vals is None:
            base = list(default)
        elif isinstance(vals, (list, tuple)):
            base = [_num(v) for v in vals]
        else:
            one = _num(vals)      # 旧数据里的标量读数：包成一格
            base = [one] if one is not None else []
        if min_cells and not any(v is not None for v in base):
            base = base + [None] * (min_cells - len(base))
        return base

    out['T'] = _num(data.get('T'))
    # C′空 自 2026-12-15 起按测量行分别记（环己烷一组、每组溶液各一组——
    # 每次测完 C′样 吹干电容池后都要测 C′空）。旧数据/旧导出表把 C′空 存在
    # 顶层 c_empty：行里没有 c_empty 时按旧全局值补进每一行（只兼容读取，
    # 新结构不再写顶层 c_empty）。
    legacy_ce = data.get('c_empty')

    def ce_of(blk, default):
        raw = blk.get('c_empty')
        if raw is None and legacy_ce is not None:
            raw = legacy_ce
        return arr(raw, default, REP_CELLS['c_empty'])

    cyc = data.get('cyclo') or {}
    out['cyclo'] = {'c_empty': ce_of(cyc, shell['cyclo']['c_empty']),
                    'c_sample': arr(cyc.get('c_sample'),
                                    shell['cyclo']['c_sample']),
                    'rho': arr(cyc.get('rho'), shell['cyclo']['rho'],
                               REP_CELLS['rho'])}
    src_sols = (data.get('solutions') if data.get('solutions') is not None
                else shell['solutions'])
    sols = []
    for s in src_sols:
        s = s or {}
        sols.append({'m_butanol': _num(_pick(s, 'm_butanol', 'm1')),
                     'm_solvent': _num(_pick(s, 'm_solvent', 'm2')),
                     'c_empty': ce_of(s, shell['solutions'][0]['c_empty']),
                     'c_sample': arr(s.get('c_sample'),
                                     shell['solutions'][0]['c_sample']),
                     'rho': arr(s.get('rho'),
                                shell['solutions'][0]['rho'],
                                REP_CELLS['rho'])})
    out['solutions'] = sols
    but = data.get('butanol') or {}
    out['butanol'] = {'rho_de45': arr(but.get('rho_de45'),
                                      shell['butanol']['rho_de45'],
                                      REP_CELLS['rho']),
                      'n': _num(but.get('n'))}
    py = data.get('pycno') or {}
    out['pycno'] = {'m0': _num(py.get('m0')),
                    'mw': arr(py.get('mw'), shell['pycno']['mw']),
                    'mB': _num(py.get('mB'))}
    return out


def display_shape(data):
    """把「当前数据」补成示例的行列规模，**只补形状、不补任何数值**。

    格子数按 :data:`REP_CELLS`（电容/密度各 2 格）铺，但**只在整个键缺失时补**；
    已经给了读数的列表保持原样（示例数据只有 1 个密度读数就还是 1 个），
    这样 `display_shape(sample_data()) == sample_data()` 恒成立，
    界面那边照样按 REP_CELLS 渲染空格子，填完才变成 2 个读数。

    用途：旧版落过盘的数据文件里 solutions 是空列表、C′样/m_w 只有 1 格，
    直接显示就看不出「五组溶液、每个量测两次」该有的行数与格子。
    只在服务器给界面回显当前数据时调用；
    计算内核 :func:`normalize_data` 与导出/回读表**仍按真实形状**，
    不然平行次数由表头读回的口径会被假格子带偏。
    """
    shell = skeleton()
    out = dict(data or {})
    def pad_list(vals, key):
        """按 REP_CELLS[key] 铺空格子，但**不动任何已填的读数**：
        键缺失、或只是 normalize 留下的「单个空格子」时补齐；
        真的填过东西（有数字，或给了 2 个及以上格子）就原样保留，
        这样 display_shape(sample_data()) == sample_data() 恒成立。"""
        got = ([] if vals is None else
               list(vals) if isinstance(vals, (list, tuple)) else [vals])
        if any(v is not None for v in got) or len(got) >= REP_CELLS[key]:
            return got
        return [None] * REP_CELLS[key]

    legacy_ce = out.get('c_empty')
    sols = []
    for r in (out.get('solutions') or []):
        r = dict(r or {})
        ce = r.get('c_empty')
        if ce is None and legacy_ce is not None:
            ce = legacy_ce
        r['c_empty'] = pad_list(ce, 'c_empty')
        r['c_sample'] = pad_list(r.get('c_sample'), 'c_sample')
        r['rho'] = pad_list(r.get('rho'), 'rho')
        sols.append(r)
    while len(sols) < len(shell['solutions']):
        sols.append(dict(shell['solutions'][len(sols)]))
    out['solutions'] = sols
    out.pop('c_empty', None)                 # 旧版顶层 C′空 已分发到各行
    for key, subs in (('cyclo', ('c_empty', 'c_sample', 'rho')),
                      ('butanol', ('rho_de45',)),
                      ('pycno', ('mw',))):
        blk = dict(out.get(key) or {})
        for sub in subs:
            vals = blk.get(sub)
            if sub == 'c_empty' and vals is None and legacy_ce is not None:
                vals = legacy_ce
            blk[sub] = pad_list(vals, 'rho' if sub.startswith('rho') else
                                ('c_sample' if sub == 'c_sample' else sub))
        out[key] = blk
    return out


# ---------------------------------------------------------------- 数据解析
def parse_numeric_rows(text):
    """从粘贴的文本里读数值行：逗号/制表符/空白分隔都认。"""
    import re
    rows = []
    for line in (text or '').splitlines():
        line = line.strip()
        if not line:
            continue
        parts = re.split(r'[,;\t]| {2,}| ', line)
        vals = []
        for p in parts:
            p = p.strip()
            if not p:
                continue
            try:
                vals.append(float(p))
            except ValueError:
                break
        if vals and all(math.isfinite(v) for v in vals):
            rows.append(vals)
    return rows


# ---------------------------------------------------------------- 内核
def _sigma_A(eps1, rho1, s_eps1, s_rho1):
    t1 = _div(_div(3.0 * s_eps1, (eps1 + 2.0) ** 2), rho1)
    t2 = _div(_div(eps1 - 1.0, eps1 + 2.0) * s_rho1, rho1 ** 2)
    return math.sqrt(t1 ** 2 + t2 ** 2)


def _sigma_C(eps1, rho1, M1, s_eps1, s_rho1):
    t1 = _div(_div(2.0 * s_eps1, (eps1 + 2.0) ** 3), rho1)
    t2 = _div(s_rho1, (eps1 + 2.0) ** 2 * rho1 ** 2)
    return 3.0 * M1 * math.sqrt(t1 ** 2 + t2 ** 2)


def _sigma_R(n_d, M2, rho2, s_n, s_rho2):
    """σ_R：R = (n²−1)/(n²+2)·M₂/ρ 对 n、ρ 的全微分（数据没录入时给 NaN）。"""
    den = n_d ** 2 + 2.0
    t1 = _div(_div(6.0 * n_d * s_n, den ** 2), rho2)
    t2 = _div(_div(n_d ** 2 - 1.0, den) * s_rho2, rho2 ** 2)
    return M2 * math.sqrt(t1 ** 2 + t2 ** 2)


def _A_of(eps1, rho1):
    """Hedestrand 外推的截距 A = (ε₁−1)/((ε₁+2)ρ₁)。"""
    return _div(_div(eps1 - 1.0, eps1 + 2.0), rho1)


def _B_of(M1, rho1):
    """截距 B = M₁/ρ₁。"""
    return _div(M1, rho1)


def _C_of(eps1, rho1, M1):
    """截距 C = 3M₁/((ε₁+2)²ρ₁)。"""
    return _div(3.0 * M1, (eps1 + 2.0) ** 2 * rho1)


def _sigma_P(eps1, rho1, M1, M2, s_eps1, s_rho1, s_a, s_b, a, b):
    """P̄₂^∞ = A(M₂ − bB) + aC 的不确定度（cm³·mol⁻¹）。

    ⚠ 必须对**独立量**（ε₁、ρ₁、a、b）作全微分，不能把 A、C 当独立量各自
    平方相加：A 与 C 都是 (ε₁, ρ₁) 的函数，且
        ∂A/∂ε₁ = +3/(ε₁+2)²/ρ₁        （正）
        ∂C/∂ε₁ = −6M₁/(ε₁+2)³/ρ₁      （负）
    符号相反，必须合并后再平方。分开平方会把 ε₁ 这一项的贡献放大一倍多
    （实测：全微分 0.1188 vs 分开平方 0.3662，放大 208%），
    合起来让 σ_P 偏大约 1.3%。

    返回 (σ_P, terms) —— terms 是四个独立量各自贡献的**方差**，和为 σ_P²。
    """
    A = _A_of(eps1, rho1)
    B = _B_of(M1, rho1)
    C = _C_of(eps1, rho1, M1)

    # 各量对 (ε₁, ρ₁) 的偏导（分母一律走 _div：数据没录齐时 rho1/eps1 可能是
    # 0 或 NaN，纯 Python 浮点除 0 会抛 ZeroDivisionError 把整条链打断）
    dA_de = _div(3.0, (eps1 + 2.0) ** 2 * rho1)
    dA_dr = _div(-(eps1 - 1.0), (eps1 + 2.0) * rho1 ** 2)
    dB_dr = _div(-M1, rho1 ** 2)
    dC_de = _div(-6.0 * M1, (eps1 + 2.0) ** 3 * rho1)
    dC_dr = _div(-3.0 * M1, (eps1 + 2.0) ** 2 * rho1 ** 2)

    # P = A(M₂ − bB) + aC，对四个独立量的偏导（同源项必须合并）
    dP_de = (M2 - b * B) * dA_de + a * dC_de
    dP_dr = (M2 - b * B) * dA_dr - A * b * dB_dr + a * dC_dr
    dP_da = C
    dP_db = -A * B

    terms = [(dP_de * s_eps1) ** 2,
             (dP_dr * s_rho1) ** 2,
             (dP_da * s_a) ** 2,
             (dP_db * s_b) ** 2]
    return math.sqrt(sum(terms)), terms


def analyze(data, cfg=None):
    """把（可能还没填完的）读数算成一整套处理结果。

    空数据 / 残缺数据都不许抛异常：缺的读数按 NaN 参与运算，算不出的量
    （C₀、C_分、拟合参数、P̄₂^∞、R、μ）自然成了 NaN，到 JSON 边界变 null、
    界面与报告里显示「—」，同时 warnings 里给出人话说明差什么。
    """
    cfg = cfg or {}
    data = normalize_data(data)
    M1 = _f(cfg.get('M_cyclohexane') or cfg.get('M1') or 84.159)
    M2 = _f(cfg.get('M_butanol') or cfg.get('M2') or 74.121)
    # 第二项称量是什么：'total' 溶液总质量 / 'cyclohexane' 环己烷质量
    mass_mode = (cfg.get('mass_mode') or 'total')
    if mass_mode not in MASS_MODES:
        mass_mode = 'total'
    s_n = _f(cfg.get('sigma_n') or 0.0002)
    s_rho2 = _f(cfg.get('sigma_rho2') or 0.00002)
    s_c_hyp = _f(cfg.get('sigma_c_check') or 0.01)
    s_T_hyp = _f(cfg.get('sigma_T_check') or 1.0)
    lit_mu = _f(cfg.get('lit_mu') or LIT_MU)
    p_atom_frac = _f(cfg.get('P_atom_frac') or P_ATOM_FRAC)
    warnings = []

    T_c = _f(data['T'])
    T_K = T_c + 273.15
    eps_cyc = EPS_CYC_A - EPS_CYC_B * (T_K - EPS_CYC_T0)

    # 环己烷组自己的 C′空 用来标定 C₀ / C_分（参考报告口径）；每组溶液
    # 测量后各测各的 C′空，该组 ε 用它自己的 C′空 修正分布电容（见循环）。
    c_empty = _f(_mean(data['cyclo']['c_empty']))
    c_cyc = _f(_mean(data['cyclo']['c_sample']))
    C0 = _div(c_cyc - c_empty, eps_cyc - 1.0)
    C_dist = c_empty - C0

    # sols 是「界面有什么就摆什么」（**空白占位行也原样保留**、缺的量为 NaN，
    # 供报告表格按行对齐显示「—」）；xs/epss/rhos 只收「正丁醇质量/环己烷质量/
    # 密度/C′样」齐全的行——
    # 拿半截数据去拟合出来的 ε₁、ρ₁ 会污染 A/B/C 一直到 μ。
    # filled 标记该行是否填过任何读数：警告统计只数填过数的行，
    # 默认铺的 5 行空表不许制造「读数不全 / 拟合退化」噪声（2026-12 口径）。
    sols = []
    xs, epss, rhos = [], [], []
    n_filled = 0
    c_first = None
    for i, s in enumerate(data['solutions'], 1):
        c_mean = _mean(s['c_sample'])
        c_empty_i = _mean(s['c_empty'])
        m_butanol, m_solvent = s['m_butanol'], s['m_solvent']
        # 环己烷质量：总质量口径下相减得到，环己烷口径下就是称量值本身
        m_cyclohexane = (None if m_butanol is None or m_solvent is None
                         else (m_solvent - m_butanol if mass_mode == 'total'
                               else m_solvent))
        rho = _mean(s['rho'])      # 密度也是平行读数，取平均后进 ρ–x 拟合
        filled = _row_has_reading(s)
        n_filled += 1 if filled else 0
        complete = None not in (m_butanol, m_cyclohexane, rho, c_mean,
                                c_empty_i) and (
            (m_butanol / M2) + (m_cyclohexane / M1) != 0)
        if complete:
            x = _div(m_butanol / M2,
                     (m_butanol / M2) + (m_cyclohexane / M1))
            # 每组自己的 C′空 修正分布电容：C_分_i = C′空_i − C₀
            c_dist_i = c_empty_i - C0
            eps = _div(c_mean - c_dist_i, C0)
            if c_first is None:
                c_first = c_mean
        else:
            x = eps = float('nan')
            c_dist_i = float('nan')
        sols.append({'no': i, 'm_butanol': m_butanol,
                     'm_solvent': m_solvent, 'm_cyclohexane': m_cyclohexane,
                     'x': x,
                     'c_empty': _f(c_empty_i), 'c_dist': c_dist_i,
                     'c_mean': _f(c_mean), 'rho': _f(rho), 'eps': eps,
                     'filled': filled})
        if complete:
            xs.append(x)
            epss.append(eps)
            rhos.append(rho)
    n_fit = len(xs)
    n_blank = len(sols) - n_filled

    eps_fit = _ols(xs, epss)
    rho_fit = _ols(xs, rhos)
    a, s_a = eps_fit['slope'], eps_fit['sigma_slope']
    eps1, s_eps1 = eps_fit['intercept'], eps_fit['sigma_intercept']
    b, s_b = rho_fit['slope'], rho_fit['sigma_slope']
    rho1, s_rho1 = rho_fit['intercept'], rho_fit['sigma_intercept']

    # ---- 比重瓶（温度未单独记录时水密度按实验温度 T_c 取，保持默认数值不变）
    py = data['pycno']

    rho_temp = _num(cfg.get('rho_temp_C'))
    pykno_temp = _num(cfg.get('pykno_temp_C'))
    T_py = pykno_temp if pykno_temp is not None else T_c
    rho_w = water_density(T_py)
    mB, m0 = _f(py['mB']), _f(py['m0'])
    mw = _f(_mean(py['mw']))
    rhoB_pyc = _div(mB - m0, mw - m0) * rho_w
    rhoB_de45 = _f(_mean(data['butanol']['rho_de45']))
    E_r_pyc = _div(rhoB_pyc - rhoB_de45, rhoB_de45) * 100.0

    # ---- A、B、C 与 P̄₂^∞
    A = _div(_div(eps1 - 1.0, eps1 + 2.0), rho1)
    s_A = _sigma_A(eps1, rho1, s_eps1, s_rho1)
    B = _div(M1, rho1)
    s_B = M1 * s_rho1 / rho1 ** 2 if rho1 != 0 else float('nan')
    C = _div(3.0 * M1, (eps1 + 2.0) ** 2 * rho1)
    s_C = _sigma_C(eps1, rho1, M1, s_eps1, s_rho1)
    P_inf = A * (M2 - b * B) + a * C
    s_P, terms_P = _sigma_P(eps1, rho1, M1, M2, s_eps1, s_rho1, s_a, s_b, a, b)

    # ---- 表 6：把每个参数的不确定度置零后的 σ_P（找主要贡献者）
    zeroed = {}
    for name in ('a', 'eps1', 'b', 'rho1'):
        se = 0.0 if name == 'eps1' else s_eps1
        sr = 0.0 if name == 'rho1' else s_rho1
        sa = 0.0 if name == 'a' else s_a
        sb = 0.0 if name == 'b' else s_b
        zeroed[name] = _sigma_P(eps1, rho1, M1, M2, se, sr, sa, sb, a, b)[0]

    # ---- 摩尔折射度 R
    n_d = _f(data['butanol']['n'])
    n_den = n_d ** 2 + 2.0
    R_molar = _div(_div(n_d ** 2 - 1.0, n_den) * M2, rhoB_de45)
    s_R = _sigma_R(n_d, M2, rhoB_de45, s_n, s_rho2)

    # ---- 偶极矩
    #
    # μ = MU·√[(P̄₂^∞ − R)·T]，其中 P̄₂^∞ 是总摩尔极化度、R 是摩尔折射度
    # （电子极化度）。**物理上必须 P > R**（转向极化度 = P − R ≥ 0）；若
    # 输入数据让 P ≤ R，说明电容/折射率读数有误，此时 μ 无解，应当给出
    # 一条可读的告警，而不是让 math.sqrt 抛 ValueError 把整页 500。
    # 另外 μ 的全部不确定度表达式的分母都是 2√(P−R)，dP → 0 时一起废掉。
    P_m3 = P_inf * 1.0e-6           # cm³ → m³
    s_P_m3 = s_P * 1.0e-6
    R_m3 = R_molar * 1.0e-6
    s_R_m3 = s_R * 1.0e-6
    dP = P_m3 - R_m3
    dP_ok = math.isfinite(dP) and dP > 0.0
    if dP_ok:
        mu = MU_CONST * math.sqrt(dP * T_K)
        s_mu = MU_CONST * math.sqrt(T_K) \
            * math.sqrt(s_P_m3 ** 2 + s_R_m3 ** 2) / (2.0 * math.sqrt(dP))
    else:
        mu = s_mu = float('nan')
        if not n_fit:
            # 一组「读数齐全」的溶液都没有：P̄₂^∞ 与 R 本来就无从算起。
            # 这时别再补一句「拟合退化」的技术话——下面的组数告警（以及
            # 服务端 _summary 的「尚未录入实验数据」）已经把现状说清楚了。
            pass
        elif math.isfinite(P_inf) and math.isfinite(R_molar):
            warnings.append(
                'P̄₂^{∞} = %.2f cm³·mol⁻¹ 不大于摩尔折射度 R = %.2f cm³·mol⁻¹，'
                '转向极化度为负，无法由 Debye 方程求偶极矩；'
                '请检查电容读数（C′空/C′环/各浓度溶液的电容）与折射率、密度'
                % (P_inf, R_molar))
        else:
            warnings.append(
                'P̄₂^{∞} 或 R 算不出来（解质常数/密度拟合退化），'
                '无法求偶极矩；请检查溶液数据是否至少 3 组且浓度有差异')

    # ---- 4.1.1 末尾：假设每个电容读数有 σ_C′ 的误差
    inv = _div(1.0, eps_cyc - 1.0)
    s_Cdist_h = s_c_hyp * math.sqrt((1.0 + inv) ** 2 + inv ** 2)
    s_C0_h = s_c_hyp * math.sqrt(2.0 * inv ** 2)
    c1 = c_first if c_first is not None else c_cyc   # 第一组齐全溶液的 C′均值
    s_eps_h = math.sqrt(_div(s_c_hyp, C0) ** 2 + _div(s_Cdist_h, C0) ** 2
                        + (_div((c1 - C_dist) * s_C0_h, C0 ** 2)) ** 2)
    s_a_h = _div(s_eps_h, math.sqrt(eps_fit['sxx'])) if eps_fit['sxx'] > 0 \
        else float('nan')
    s_P_h = _sigma_P(eps1, rho1, M1, M2, s_eps1, s_rho1, s_a_h, s_b,
                     a, b)[0]

    # ---- 4.1.2 假设温度有 σ_T 的波动
    s_T_K = s_T_hyp

    # ---- 4.1.3 摩尔原子极化度的影响
    s_P_atom = p_atom_frac * P_inf
    s_P_corr = math.sqrt(s_P ** 2 + s_P_atom ** 2)

    # 三条「假设某项有误差时 μ 会变多少」的复算，分母同样是 2√(P−R)：
    # dP ≤ 0 时全部无意义，一并给 NaN，别让报告印出 inf/nan 拼成的怪式子。
    def _s_mu_of(s_p_m3):
        if not dP_ok:
            return float('nan')
        return MU_CONST * math.sqrt(T_K) \
            * math.sqrt(s_p_m3 ** 2 + s_R_m3 ** 2) / (2.0 * math.sqrt(dP))

    s_mu_h = _s_mu_of(s_P_h * 1e-6)
    if dP_ok:
        s_mu_T = MU_CONST * 0.5 * math.sqrt(
            T_K / dP * (s_P_m3 ** 2 + s_R_m3 ** 2) + dP / T_K * s_T_K ** 2)
    else:
        s_mu_T = float('nan')
    s_mu_atom = _s_mu_of(s_P_corr * 1e-6)

    # ---- 数据质量告警（必须放在所有计算之后，否则退化输入会在跑到这里
    # 之前就崩掉，告警永远执行不到——这正是原来「溶液只剩 1 组时只看到
    # 弹栈、看不到任何提示」的原因）。
    # 只统计**填过读数的行**：默认铺的 5 行空白占位行（一格读数都没有）
    # 不参与「不足 3 组 / 读数不全 / 拟合退化」的计数，否则网页一打开
    # 就是一屏假警报（2026-12 口径）。全表皆空由服务端的「尚未录入」人话
    # 兜底；有读数但都不齐全时给一条「待填」提示而不是技术噪声。
    if not n_filled:
        # 整表一格读数都没有（默认空壳）时不吭声：服务端 _summary 的
        # 「尚未录入实验数据」已经把现状说清楚了，别刷重复的。
        if n_blank and not is_empty_data(data):
            warnings.append('溶液表里还没有任何读数（共 %d 行待填）：请填写 '
                            'm₁/m₂/C′样/ρ，或点「载入示例数据」'
                            % n_blank)
    else:
        if n_fit < 3:
            warnings.append('溶液数据不足 3 组（读数齐全的 %d 组，填过读数的共 '
                            '%d 组，空白行不计），ε–x 与 ρ–x 拟合无意义'
                            % (n_fit, n_filled))
        if 0 < n_fit < n_filled:
            warnings.append('有 %d 组溶液读数不全（m₁/m₂/ρ/C′空/C′样 必须齐全，'
                            '空白行不计），这些组没有参与拟合'
                            % (n_filled - n_fit))
    if n_filled:
        if eps_fit.get('degenerate'):
            warnings.append('所有溶液点的组成 x 相同或有效点不足，ε–x 拟合退化')
        elif np.isfinite(eps_fit['r2']) and eps_fit['r2'] < 0.99:
            warnings.append('ε–x 拟合 R² = %.4f 偏低，请检查数据' % eps_fit['r2'])
        if rho_fit.get('degenerate'):
            warnings.append('所有溶液点的组成 x 相同或有效点不足，ρ–x 拟合退化')
        elif np.isfinite(rho_fit['r2']) and rho_fit['r2'] < 0.99:
            warnings.append('ρ–x 拟合 R² = %.4f 偏低，请检查数据' % rho_fit['r2'])

    return {
        'T_c': T_c, 'T_K': T_K, 'M1': M1, 'M2': M2,
        'mass_mode': mass_mode, 'mass_mode_label': MASS_MODE_LABEL[mass_mode],
        'report_version': ('lite' if str(cfg.get('report_version') or 'full') == 'lite'
                           else 'full'),
        'mass_mode': mass_mode, 'mass_mode_label': MASS_MODE_LABEL[mass_mode],
        'eps_cyc': eps_cyc,
        'c_empty': c_empty, 'c_cyc': c_cyc,
        'rho_cyc_measured': _mean(data['cyclo']['rho']),
        'C0': C0, 'C_dist': C_dist,
        'solutions': sols,
        'eps_fit': eps_fit, 'rho_fit': rho_fit,
        'a': a, 's_a': s_a, 'eps1': eps1, 's_eps1': s_eps1,
        'b': b, 's_b': s_b, 'rho1': rho1, 's_rho1': s_rho1,
        'rho_w': rho_w, 'rhoB_pyc': rhoB_pyc, 'rhoB_de45': rhoB_de45,
        'rho_temp': rho_temp, 'pykno_temp': pykno_temp, 'T_py': T_py,
        'E_r_pyc': E_r_pyc, 'pycno': py,
        'A': A, 's_A': s_A, 'B': B, 's_B': s_B, 'C': C, 's_C': s_C,
        'P_inf': P_inf, 's_P': s_P, 'terms_P': terms_P,
        'contrib': zeroed,
        'n_d': n_d, 's_n': s_n, 's_rho2': s_rho2,
        'R_molar': R_molar, 's_R': s_R,
        'mu': mu, 's_mu': s_mu, 'lit_mu': lit_mu,
        'c_check': {'sigma_c': s_c_hyp, 's_Cdist': s_Cdist_h, 's_C0': s_C0_h,
                    's_eps': s_eps_h, 's_a': s_a_h, 's_P': s_P_h,
                    's_mu': s_mu_h},
        'T_check': {'sigma_T': s_T_hyp, 's_mu': s_mu_T},
        'P_atom': {'frac': p_atom_frac, 's_add': s_P_atom,
                   's_P_corr': s_P_corr, 's_mu': s_mu_atom},
        'warnings': warnings,
    }


# ---------------------------------------------------------------- JSON 桥
def data_to_json(data):
    return json.dumps(normalize_data(data), ensure_ascii=False)


def data_from_json(text):
    return normalize_data(json.loads(text))
