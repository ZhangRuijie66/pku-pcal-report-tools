# -*- coding: utf-8 -*-
"""溶液表面吸附的测定 —— 数据模型与计算内核。

两套方法共用同一套热力学处理：

    最大气泡压力法：  γ = γ_w · Δh / Δh_w
    吊片法：          γ 由表面张力仪直接读出

    γ–lg c（或 γ–ln c）线性区拟合 →
    Γ∞ = −(1/(2.303RT))·(dγ/dlg c)  或  −(1/(RT))·(dγ/dln c)
    q  = 1/(Γ∞ N_A)
    q_c = 10^18 / [Γ∞ N_A + 100 (c N_A)^(2/3)]      （c 以 mol·dm⁻³ 计）

单位约定
--------
· c：mol·dm⁻³
· Δh：cm
· γ：mN·m⁻¹（数值上等于 10⁻³ J·m⁻²）
· Γ：mol·m⁻²
· q、q_c：nm²
"""
from __future__ import annotations

import math
import re

import numpy as np
from scipy.stats import linregress

R = 8.314462618          # J·mol⁻¹·K⁻¹
N_A = 6.02214076e23      # mol⁻¹
LN10 = math.log(10.0)

# 纯水表面张力 / mN·m⁻¹。来源：CRC Handbook of Chemistry and Physics, 97th ed.
# (W. M. Haynes, Ed., 2016–2017), Table 6-5 “Vapor Pressure, Enthalpy of Vaporization,
# and Surface Tension of Water” (E. W. Lemmon 编，IAPWS 认可值)，0.01 ℃ 起每 2 ℃ 一档。
# 注意：不要用同书 Table 6-194“Surface Tension of Common Liquids”的 Water 行
# （25 ℃ 给 72.06），那是旧文献值，系统性偏高 0.01~0.09 mN·m⁻¹。
GAMMA_WATER = {
    0.01: 75.65, 2: 75.37, 4: 75.08, 6: 74.80, 8: 74.51, 10: 74.22, 12: 73.93,
    14: 73.63, 16: 73.34, 18: 73.04, 20: 72.74, 22: 72.43, 24: 72.13, 25: 71.97,
    26: 71.82, 28: 71.51, 30: 71.19, 32: 70.88, 34: 70.56, 36: 70.24, 38: 69.92,
    40: 69.60, 42: 69.27, 44: 68.94, 46: 68.61, 48: 68.28, 50: 67.94, 52: 67.61,
    54: 67.27, 56: 66.93, 58: 66.58, 60: 66.24, 62: 65.89, 64: 65.54, 66: 65.19,
    68: 64.84, 70: 64.48, 72: 64.12, 74: 63.76, 76: 63.40, 78: 63.04, 80: 62.67,
    82: 62.31, 84: 61.94, 86: 61.56, 88: 61.19, 90: 60.82, 92: 60.44, 94: 60.06,
    96: 59.68, 98: 59.30, 100: 58.91,
}

# 正丁醇饱和吸附时的分子截面积文献值（用于讨论，nm²）
Q_LITERATURE = 0.30

#: 报告版本：'lite' 简写版（4 结果与结论：实验结果末尾一段简短讨论 +
#: 实验结论，不单列讨论小节；绪论课第 39 页 pairing，本实验默认交简写版、
#: 化学动力学交完整版，简写版讨论部分不要求写、该部分成绩按满分计）；
#: 'full' 完整版（4 结果与讨论：实验结果 / 实验讨论 / 实验结论）。
REPORT_VERSIONS = ('lite', 'full')
REPORT_VERSION_LABEL = {'lite': '简写版', 'full': '完整版'}


def report_version_of(cfg):
    """把配置里的 report_version 归一化成 REPORT_VERSIONS 内的值。

    只认 'full'，其它（缺键、空串、乱填）一律 'lite'——本实验默认简写版，
    与磁化率工具「只认 lite、其余 full」的写法互为镜像（口径同源）。
    """
    return ('full' if str((cfg or {}).get('report_version') or 'lite') == 'full'
            else 'lite')


def gamma_water_default(temp_c):
    """按温度线性插值纯水表面张力（CRC 表 6-5，0~100 ℃ 每 2 ℃ 一档）。

    相邻档只差 2 ℃，线性插值的曲率误差 < 0.005 mN·m⁻¹；超出表范围时取最近端点。
    """
    t = float(temp_c)
    keys = sorted(GAMMA_WATER)
    if t <= keys[0]:
        return GAMMA_WATER[keys[0]]
    if t >= keys[-1]:
        return GAMMA_WATER[keys[-1]]
    for a, b in zip(keys, keys[1:]):
        if a <= t <= b:
            f = (t - a) / (b - a)
            return GAMMA_WATER[a] + f * (GAMMA_WATER[b] - GAMMA_WATER[a])
    return GAMMA_WATER[30.0]


# ---------------------------------------------------------------- 示例数据
def sample_data():
    """2025 年同一课程实验的完整数据（正丁醇 / 最大气泡压力法 + 吊片法）。

    仅作为「载入示例」和自检用；报告封面会写使用者的姓名学号，
    真实实验时请在界面里替换成自己的数据。
    """
    return {
        'temperature_bubble': 30.0,
        'temperature_plate': 25.0,
        'gamma_water': 71.19,
        'sigma_read': 0.02,
        'sigma_plate': 0.01,
        'zero': {
            'left': [21.80, 21.80, 21.80],
            'right': [22.00, 22.00, 22.00],
        },
        'water_bubble': {
            'left': [17.66, 17.68, 17.67],
            'right': [26.36, 26.36, 26.36],
        },
        'bubble': [
            {'c': 0.0218, 'left': [17.88] * 3, 'right': [26.12] * 3, 'fit': False},
            {'c': 0.0547, 'left': [18.20] * 3, 'right': [25.81] * 3, 'fit': False},
            {'c': 0.1110, 'left': [18.68] * 3, 'right': [25.28] * 3, 'fit': False},
            {'c': 0.2200, 'left': [19.17] * 3, 'right': [24.79] * 3, 'fit': True},
            {'c': 0.3290, 'left': [19.53] * 3, 'right': [24.40] * 3, 'fit': True},
            {'c': 0.4390, 'left': [19.78] * 3, 'right': [24.17] * 3, 'fit': True},
            {'c': 0.5500, 'left': [19.99] * 3, 'right': [24.01] * 3, 'fit': True},
            {'c': 0.7400, 'left': [20.13] * 3, 'right': [23.61] * 3, 'fit': True},
        ],
        'water_plate': [72.50, 72.50, 72.50],
        # 旧报告表格单位是 10⁻² J·m⁻²（即 6.73 表示 67.3 mN·m⁻¹），这里换成 mN·m⁻¹
        'plate': [
            {'c': 0.0218, 'gamma': [66.93, 67.20, 67.62], 'fit': False},
            {'c': 0.0547, 'gamma': [60.38, 61.18, 61.72], 'fit': False},
            {'c': 0.1110, 'gamma': [54.95, 54.25, 54.40], 'fit': True},
            {'c': 0.2200, 'gamma': [47.01, 47.20, 47.35], 'fit': True},
            {'c': 0.3290, 'gamma': [42.37, 40.74, 41.80], 'fit': True},
            {'c': 0.4390, 'gamma': [37.40, 36.71, 36.01], 'fit': False},
            {'c': 0.5500, 'gamma': [35.77, 36.04, 36.35], 'fit': True},
            {'c': 0.7400, 'gamma': [32.69, 33.50, 35.05], 'fit': True},
        ],
    }


# ---------------------------------------------------------------- 空数据
def skeleton(template=None):
    """把一份数据换成同形状的「空壳」：行数、平行读数格数保持不变，
    所有数值与文字置空（布尔如 fit 原样保留）。

    没有已保存数据时，表格按示例数据（2025 年那批）的行列规模铺**空行**，
    打开就能照着填；但**一个读数都不预填**——2026-11-29 口径：
    不许把 2025 年的示例读数悄悄当成用户自己的数据。
    要演示/自检请走「载入示例数据」（/api/sample → sample_data()）。
    """
    src = template if template is not None else sample_data()

    def blank(v, key=None):
        if isinstance(v, bool):
            # 「拟合」勾选属于示例的**选点数值**（借形状不借数值），清空；
            # 其余布尔按形状保留。
            return False if key == 'fit' else v
        if isinstance(v, (int, float)):
            return None
        if isinstance(v, str):
            return ''
        if isinstance(v, dict):
            return {k: blank(x, k) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [blank(x) for x in v]
        return v

    return blank(src)


def empty_data():
    """空数据形状：键与行列规模同 sample_data()，但一格读数都不填。

    各浓度行数（两法各 8 行）与平行读数格数（3 次）照 2025 年示例铺，
    服务器在**没有已保存数据文件**时用它作当前数据；标量留 None
    （经 server._normalize_data 清洗后弹出，交给内核默认值）。
    与前端 app.js 里 clearAll()/clearBlock() 清出来的形状一致。
    """
    return skeleton()


def _row_has_c(row):
    return row.get('c') not in (None, '')


def _row_has_reading(row, sides):
    for key in sides:
        for v in row.get(key) or []:
            if v not in (None, ''):
                return True
    return False


def _row_is_blank(row, sides):
    """既没填浓度也没填任何读数的占位空行（不进结果、不进报告）。"""
    if not isinstance(row, dict):
        return True
    return not _row_has_c(row) and not _row_has_reading(row, sides)


def is_empty_data(data):
    """两种方法都**没有一行填过数** → 视为「尚未录入」。

    表格现在默认按示例规模铺空占位行（2026-12 口径），
    所以不能只看数组非空，必须看有没有真正填过的行。
    """
    d = data or {}
    for key, sides in (('bubble', ('left', 'right')), ('plate', ('gamma',))):
        for row in d.get(key) or []:
            if not _row_is_blank(row, sides):
                return False
    return True


# ---------------------------------------------------------------- 文本/CSV
def parse_numeric_rows(text):
    """把 CSV / TSV / 空格分隔的表格解析成 float 行；自动跳过表头和空行。"""
    rows = []
    for line in str(text or '').replace('\r', '').split('\n'):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = [p for p in re.split(r'[,;\t ]+', line) if p]
        vals = []
        ok = True
        for p in parts:
            try:
                vals.append(float(p))
            except ValueError:
                ok = False
                break
        if ok and vals:
            rows.append(vals)
    return rows


def rows_to_bubble(rows):
    """CSV → 最大气泡压力法数据行：c, 左×n, 右×n（n 由列数推出来）。

    n=3 时是 7 列（c, l1~l3, r1~r3）；n=5 时 11 列；也允许 4 列（c, l, r, 拟合标记）
    和 3 列（c, l, r）。
    """
    out = []
    for r in rows:
        n_cols = len(r)
        if n_cols >= 5 and (n_cols - 1) % 2 == 0:
            n = (n_cols - 1) // 2
            out.append({'c': r[0], 'left': list(r[1:1 + n]),
                        'right': list(r[1 + n:1 + 2 * n]), 'fit': False})
        elif n_cols == 4:
            out.append({'c': r[0], 'left': [r[1]], 'right': [r[2]], 'fit': True})
        elif n_cols == 3:
            out.append({'c': r[0], 'left': [r[1]], 'right': [r[2]], 'fit': False})
    return out


def rows_to_plate(rows):
    """CSV → 吊片法数据行：c, γ×n（列数不定时按实际列收，最少 2 列）。"""
    out = []
    for r in rows:
        if len(r) >= 3:
            out.append({'c': r[0], 'gamma': list(r[1:]), 'fit': False})
        elif len(r) == 2:
            out.append({'c': r[0], 'gamma': [r[1]], 'fit': False})
    return out


# ---------------------------------------------------------------- 液柱高度补齐
# 最大气泡压力法用 U 型压差计：两臂等截面、管内液体总量固定，
# 所以 h_left + h_right = S 为常数。实验时若只读一侧，另一侧可由 S 换算。
HEIGHT_MODES = ('both', 'left', 'right')


def estimate_height_sum(data):
    """从已有读数估计两侧液柱高度之和 S / cm（两侧都填了的读数取中位数）。

    只要有一组两侧同时读数（零点、纯水或任一浓度）就能定出 S，
    因此不要求用户额外标定。
    """
    sums = []
    pairs = []
    for key in ('zero', 'water_bubble'):
        obj = data.get(key) or {}
        if isinstance(obj, dict):
            pairs.append((obj.get('left') or [], obj.get('right') or []))
    for it in data.get('bubble') or []:
        if isinstance(it, dict):
            pairs.append((it.get('left') or [], it.get('right') or []))
    for left, right in pairs:
        for a, b in zip(left, right):
            try:
                sums.append(float(a) + float(b))
            except (TypeError, ValueError):
                continue
    if not sums:
        return None
    return float(np.median(np.asarray(sums, dtype=float)))


def _fill_side(obj, src, total):
    """按 S 把 obj 缺少的一侧补成 total − 已测侧；返回 (obj', 补了几个)。

    已经填了对侧读数的位置不覆盖（用户实测优先）。
    """
    dst = 'right' if src == 'left' else 'left'
    src_vals = list(obj.get(src) or [])
    dst_vals = list(obj.get(dst) or [])
    if not src_vals:
        return obj, []

    def val(v):
        return None if v in (None, '') else float(v)

    n = max(len(src_vals), len(dst_vals))
    out_vals = []
    filled = []
    for i in range(n):
        have = val(dst_vals[i]) if i < len(dst_vals) else None
        if have is not None:
            out_vals.append(have)
            continue
        base = val(src_vals[i]) if i < len(src_vals) else None
        if base is None:
            out_vals.append(None)
            continue
        out_vals.append(total - base)
        filled.append(i)
    new = dict(obj)
    new[dst] = out_vals
    return new, filled


def _need_side(obj, mode):
    """这一组该以哪一侧为准；None 表示两侧都实测、无需换算。"""
    if not isinstance(obj, dict):
        return None
    left = [v for v in (obj.get('left') or []) if v not in (None, '')]
    right = [v for v in (obj.get('right') or []) if v not in (None, '')]
    if mode == 'left':
        return 'left' if left else None
    if mode == 'right':
        return 'right' if right else None
    # 两侧都读：只有一侧有数据时兜底换算，免得整表算不出来
    if left and not right:
        return 'left'
    if right and not left:
        return 'right'
    return None


def complete_heights(data, cfg):
    """按「读数方式」把只有一侧的液柱读数补全。

    返回 (data', info)：info 记录用了多大的 S、S 从哪来、补了哪些位置，
    供报告说明与网页提示使用。两侧都实测时原样返回，行为与旧版一致。

    info['keys'] 记录每组以哪一侧为准（'left' / 'right'），
    计算 Δh 的不确定度时据此把灵敏度加倍。
    """
    cfg = cfg or {}
    mode = str(cfg.get('height_mode') or 'both')
    if mode not in HEIGHT_MODES:
        mode = 'both'
    info = dict(mode=mode, sum=None, source='none', filled=0,
                keys={}, side=None, fallback=False)

    plan = {}
    for key in ('zero', 'water_bubble'):
        s = _need_side(data.get(key), mode)
        if s:
            plan[key] = s
    row_plan = [_need_side(it, mode) for it in (data.get('bubble') or [])]
    if not plan and not any(row_plan):
        return data, info

    manual = cfg.get('height_sum')
    try:
        manual = float(manual) if manual not in (None, '') else 0.0
    except (TypeError, ValueError):
        manual = 0.0
    if manual > 0:
        total, source = manual, 'manual'
    else:
        total = estimate_height_sum(data)
        source = 'estimated' if total else 'none'
    info.update(sum=total, source=source, fallback=(mode == 'both'))
    info['side'] = ('right' if mode == 'left' else 'left') if mode != 'both' else None
    if not total:
        info['need'] = sum(1 for s in plan.values() if s) + sum(1 for s in row_plan if s)
        return data, info

    out = dict(data)
    for key in ('zero', 'water_bubble'):
        src = plan.get(key)
        if not src:
            continue
        new, filled = _fill_side(out[key], src, total)
        out[key] = new
        info['filled'] += len(filled)
        if filled:
            info['keys'][key] = src

    rows, keys_rows = [], []
    for i, it in enumerate(out.get('bubble') or []):
        src = row_plan[i] if i < len(row_plan) else None
        if src and isinstance(it, dict):
            new, filled = _fill_side(it, src, total)
            info['filled'] += len(filled)
            keys_rows.append(src if filled else None)
            it = new
        else:
            keys_rows.append(None)
        rows.append(it)
    if rows:
        out['bubble'] = rows
    info['keys']['bubble'] = keys_rows
    return out, info


def _dh_sigma(sl, sr, mode, sigma_read):
    """Δh 的不确定度。

    两侧都实测时左右读数独立，方差相加；只读一侧时另一侧由 S 换算，
    Δh = S − 2h，对已测侧的不确定度灵敏度是 2 倍，另外再加上 S 自身的
    定值误差（取单次读数误差 σ_h 计）。
    """
    sigma_read = max(0.0, float(sigma_read or 0.0))
    if mode == 'left':
        return math.sqrt((2.0 * sl['sigma']) ** 2 + sigma_read ** 2)
    if mode == 'right':
        return math.sqrt((2.0 * sr['sigma']) ** 2 + sigma_read ** 2)
    return math.sqrt(sl['sigma'] ** 2 + sr['sigma'] ** 2)


# ---------------------------------------------------------------- 统计
def _stats(values, sigma_read):
    vals = np.asarray([float(v) for v in values if v not in (None, '')], dtype=float)
    if vals.size == 0:
        return dict(n=0, mean=float('nan'), sigma=float('nan'),
                    sem=float('nan'), std=float('nan'), values=vals)
    mean = float(vals.mean())
    std = float(vals.std(ddof=1)) if vals.size > 1 else 0.0
    sem = std / math.sqrt(vals.size) if vals.size > 1 else 0.0
    sigma = math.sqrt(sem ** 2 + max(0.0, float(sigma_read)) ** 2)
    return dict(n=int(vals.size), mean=mean, sigma=sigma, sem=sem, std=std,
                values=vals)


def _line_fit(x, y):
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if x.size < 2:
        return None
    res = linregress(x, y)
    return dict(slope=float(res.slope), intercept=float(res.intercept),
                sigma_slope=float(res.stderr or 0.0),
                sigma_intercept=float(res.intercept_stderr or 0.0),
                r2=float(res.rvalue ** 2), n=int(x.size),
                x=list(map(float, x)), y=list(map(float, y)))


def _axis_x(c, axis):
    c = np.asarray(c, dtype=float)
    return np.log10(c) if axis == 'lg' else np.log(c)


def _gamma_from_fit(slope, temperature, axis):
    if slope is None or not np.isfinite(slope):
        return float('nan'), float('nan')
    temp = float(temperature) + 273.15
    denom = (LN10 if axis == 'lg' else 1.0) * R * temp
    gamma_inf = -slope / denom
    return gamma_inf, denom


def _qc_row(c, gamma_inf, sigma_gamma):
    """浓度修正后的分子面积 q_c（nm²）及其不确定度。"""
    if not np.isfinite(gamma_inf) or gamma_inf <= 0:
        return dict(c=c, qc=float('nan'), sigma=float('nan'), rel=float('nan'))
    denom = gamma_inf * N_A + 100.0 * (float(c) * N_A) ** (2.0 / 3.0)
    qc = 1e18 / denom
    sigma = 1e18 * N_A * sigma_gamma / (denom ** 2)
    return dict(c=c, qc=qc, sigma=sigma)


def _cfg_int(cfg, key, default):
    try:
        v = int(cfg.get(key))
    except (TypeError, ValueError):
        return default
    return v if v >= 1 else default        # 1 = 只测一次


def _repeat_n(cfg, data, groups, sides, key):
    """平行测定次数：优先用配置（两法各一个），否则按数据里最长的一组推断。"""
    n = _cfg_int(cfg, key, 0)
    if n:
        return n

    def scan(obj):
        nonlocal n
        if isinstance(obj, dict):
            for sk in sides:
                n = max(n, len(obj.get(sk) or []))

    for g in groups:
        value = data.get(g)
        if isinstance(value, list):
            for it in value:
                scan(it)
        else:
            scan(value)
    return n or 3


# ---------------------------------------------------------------- 单方法分析
def _analyze_bubble(data, cfg):
    axis = 'lg' if cfg.get('conc_axis') == 'lg' else 'ln'
    data, hinfo = complete_heights(data, cfg)
    mode = hinfo.get('mode', 'both')
    keys = hinfo.get('keys') or {}
    T = float(data.get('temperature_bubble', 30.0))
    gw = float(data.get('gamma_water') or gamma_water_default(T))
    sigma_read = float(data.get('sigma_read', 0.02))
    zero_corr = bool(cfg.get('zero_correction', True))

    zero = data.get('zero') or {}
    zl = _stats(zero.get('left') or [], sigma_read)
    zr = _stats(zero.get('right') or [], sigma_read)
    dh0 = zr['mean'] - zl['mean']
    z_mode = keys.get('zero') or 'both'
    sigma_dh0 = _dh_sigma(zl, zr, z_mode, sigma_read)

    water = data.get('water_bubble') or {}
    wl = _stats(water.get('left') or [], sigma_read)
    wr = _stats(water.get('right') or [], sigma_read)
    dhw = (wr['mean'] - wl['mean']) - (dh0 if zero_corr else 0.0)
    w_mode = keys.get('water_bubble') or 'both'
    # 纯水高度差自身的读数不确定度（不含零点差）
    s_dhw_read = _dh_sigma(wl, wr, w_mode, sigma_read)
    sigma_dhw = math.sqrt(s_dhw_read ** 2 +
                          (sigma_dh0 ** 2 if zero_corr else 0.0))

    rows = []
    row_modes = keys.get('bubble') or []
    for i, it in enumerate(data.get('bubble') or []):
        # 空占位行（默认铺的 / 「添加一行」加的没读数行）不进结果与报告，
        # 否则报告表3/表4 会多出整行「0 / —」，导出表也凭空多行。
        if _row_is_blank(it, ('left', 'right')):
            continue
        c = float(it.get('c') or 0.0)
        sl = _stats(it.get('left') or [], sigma_read)
        sr = _stats(it.get('right') or [], sigma_read)
        r_mode = (row_modes[i] if i < len(row_modes) else None) or 'both'
        dh = (sr['mean'] - sl['mean']) - (dh0 if zero_corr else 0.0)
        # 溶液高度差自身的读数不确定度（不含零点差）
        s_dh_read = _dh_sigma(sl, sr, r_mode, sigma_read)
        sigma_dh = math.sqrt(s_dh_read ** 2 +
                             (sigma_dh0 ** 2 if zero_corr else 0.0))
        gamma = gw * dh / dhw if dhw else float('nan')
        # γ = γ_w·Δh/Δh_w 的不确定度。
        #
        # ⚠ Δh 与 Δh_w 都含**同一个**零点差 Δh0（Δh = Δh_read − Δh0，
        # Δh_w = Δh_w,read − Δh0），两者强正相关：
        #     ∂γ/∂Δh0 = γ·(−1/Δh − (−1/Δh_w)) = γ·(1/Δh_w − 1/Δh)
        # 所以 σ_Δh0 这一项**不能**在 Δh 和 Δh_w 里各算一次再平方相加
        #（那样等于把它算了两遍且当成独立量）。正确做法是按自变量求全微分：
        #     γ = γ_w·(a − z)/(b − z)，  a = Δh_read, b = Δh_w,read, z = Δh0
        #     ∂γ/∂a = γ_w/(b−z) = γ/(a−z) = γ/Δh
        #     ∂γ/∂b = −γ_w(a−z)/(b−z)² = −γ/Δh_w
        #     ∂γ/∂z = γ_w·[−1/(b−z) + (a−z)/(b−z)²] = γ·(1/Δh_w − 1/Δh)
        #     σ_γ² = (γ/Δh·s_a)² + (γ/Δh_w·s_b)² + (∂γ/∂z·σ_dh0)²
        #（a 与 b 来自不同的读数集合，互相独立，可以平方相加。）
        # 旧式按 sqrt((σ_Δh/Δh)² + (σ_Δhw/Δhw)²) 把 z 算了两遍：
        # 实测 σ_γ = 0.4642 而 MC 真值 0.3303（高估 41%）。
        if dh and dhw:
            inv_a = 1.0 / dh
            inv_b = 1.0 / dhw
            sz = sigma_dh0 if zero_corr else 0.0
            var = ((gamma * inv_a * s_dh_read) ** 2 +
                   (gamma * inv_b * s_dhw_read) ** 2 +
                   (gamma * (inv_b - inv_a) * sz) ** 2)
            sigma_gamma = math.sqrt(max(0.0, var))
        else:
            sigma_gamma = float('nan')
        rows.append(dict(c=c, left=sl, right=sr, dh=dh, sigma_dh=sigma_dh,
                         gamma=gamma, sigma_gamma=sigma_gamma,
                         sigma_dh_read=s_dh_read,
                         derived=(r_mode != 'both'),
                         fit=bool(it.get('fit', False))))

    fit_rows = [r for r in rows if r['fit'] and r['c'] > 0 and np.isfinite(r['gamma'])]
    fit = None
    gamma_inf = sigma_gamma_inf = q = sigma_q = float('nan')
    qc_rows = []
    if len(fit_rows) >= 2:
        x = _axis_x([r['c'] for r in fit_rows], axis)
        y = [r['gamma'] * 1e-3 for r in fit_rows]
        fit = _line_fit(x, y)
        gamma_inf, denom = _gamma_from_fit(fit['slope'], T, axis)
        sigma_gamma_inf = fit['sigma_slope'] / denom
        if np.isfinite(gamma_inf) and gamma_inf > 0:
            q = 1e18 / (gamma_inf * N_A)
            sigma_q = q * sigma_gamma_inf / gamma_inf
            qc_rows = [_qc_row(r['c'], gamma_inf, sigma_gamma_inf)
                       for r in fit_rows]
            for row in qc_rows:
                row['rel'] = ((row['qc'] - q) / q * 100.0
                              if q else float('nan'))

    return dict(method='bubble', label='最大气泡压力法', axis=axis,
                temperature=T, gamma_water=gw, zero_correction=zero_corr,
                sigma_read=sigma_read, height=hinfo,
                repeat_n=_repeat_n(cfg, data, ('zero', 'water_bubble', 'bubble'),
                                   ('left', 'right'), 'repeat_n_bubble'),
                zero=dict(left=zl, right=zr, dh=dh0, sigma_dh=sigma_dh0),
                water=dict(left=wl, right=wr, dh=dhw, sigma_dh=sigma_dhw),
                rows=rows, fit_rows=fit_rows, fit=fit,
                gamma_inf=gamma_inf, sigma_gamma_inf=sigma_gamma_inf,
                q=q, sigma_q=sigma_q, qc_rows=qc_rows)


def _analyze_plate(data, cfg):
    axis = 'lg' if cfg.get('conc_axis') == 'lg' else 'ln'
    T = float(data.get('temperature_plate', 25.0))
    sigma_inst = float(data.get('sigma_plate', 0.01))

    water = _stats(data.get('water_plate') or [], sigma_inst)
    rows = []
    for it in data.get('plate') or []:
        if _row_is_blank(it, ('gamma',)):      # 空占位行不进结果，同上
            continue
        c = float(it.get('c') or 0.0)
        st = _stats(it.get('gamma') or [], sigma_inst)
        rows.append(dict(c=c, gamma=st['mean'], sigma_gamma=st['sigma'],
                         stats=st, fit=bool(it.get('fit', False))))

    fit_rows = [r for r in rows if r['fit'] and r['c'] > 0 and np.isfinite(r['gamma'])]
    fit = None
    gamma_inf = sigma_gamma_inf = q = sigma_q = float('nan')
    qc_rows = []
    if len(fit_rows) >= 2:
        x = _axis_x([r['c'] for r in fit_rows], axis)
        y = [r['gamma'] * 1e-3 for r in fit_rows]
        fit = _line_fit(x, y)
        gamma_inf, denom = _gamma_from_fit(fit['slope'], T, axis)
        sigma_gamma_inf = fit['sigma_slope'] / denom
        if np.isfinite(gamma_inf) and gamma_inf > 0:
            q = 1e18 / (gamma_inf * N_A)
            sigma_q = q * sigma_gamma_inf / gamma_inf
            qc_rows = [_qc_row(r['c'], gamma_inf, sigma_gamma_inf)
                       for r in fit_rows]
            for row in qc_rows:
                row['rel'] = ((row['qc'] - q) / q * 100.0
                              if q else float('nan'))

    return dict(method='plate', label='吊片法', axis=axis,
                temperature=T, sigma_inst=sigma_inst, water=water,
                repeat_n=_repeat_n(cfg, data, ('plate',), ('gamma',), 'repeat_n_plate'),
                rows=rows, fit_rows=fit_rows, fit=fit,
                gamma_inf=gamma_inf, sigma_gamma_inf=sigma_gamma_inf,
                q=q, sigma_q=sigma_q, qc_rows=qc_rows)


def analyze(data, cfg=None):
    """完整分析；返回可直接给绘图、报告、网页用的字典。"""
    cfg = dict(cfg or {})
    data = dict(data or {})
    warnings = []

    bubble = _analyze_bubble(data, cfg)
    plate = _analyze_plate(data, cfg)

    for m, key in ((bubble, 'bubble'), (plate, 'plate')):
        # m['rows'] 只剩填过数的行（空占位行已在各法分析里剔除），
        # 下面的提醒只针对真正录入过的行，空壳不会让警告爆炸。
        for r in m['rows']:
            if not np.isfinite(r.get('gamma', np.nan)):
                warnings.append('%s：c = %g mol·dm⁻³ 的表面张力算不出来（检查高度差/读数）'
                                % (m['label'], r['c']))
        # 默认铺的空壳（有行、一格没填）保持安静；但这一法**真的一行都没有**
        # （删光了/只做一种方法）时，「无法拟合」的提醒照给（test_quantity_robustness）。
        raw_n = sum(1 for it in (data.get(key) or []) if isinstance(it, dict))
        shell_only = bool(raw_n) and not m['rows']
        if not shell_only and len(m['fit_rows']) < 2:
            warnings.append('%s：线性区选点少于 2 个，无法拟合' % m['label'])
        elif m['fit'] and m['fit']['r2'] < 0.98:
            warnings.append('%s：线性区拟合 R² = %.4f，偏低；建议检查离群点或调整选点'
                            % (m['label'], m['fit']['r2']))
        if np.isfinite(m['gamma_inf']) and m['gamma_inf'] <= 0:
            warnings.append('%s：拟合斜率为正，Γ∞ 为负；检查数据或选点' % m['label'])

    # 有读数但没填浓度的行：内核按 c=0 处理，报告/图里的 lg c 会出错，提前点名
    no_c = sum(
        1 for key, sides in (('bubble', ('left', 'right')), ('plate', ('gamma',)))
        for it in (data.get(key) or [])
        if isinstance(it, dict) and not _row_has_c(it)
        and _row_has_reading(it, sides))
    if no_c:
        warnings.append('有 %d 行填了读数但没填浓度 c（按 0 处理），'
                        '报告表格与拟合会出错，请补上浓度' % no_c)
    if bubble['water']['dh'] <= 0:
        warnings.append('最大气泡压力法：纯水高度差 ≤ 0，检查零点与液柱读数')
    if abs(bubble['zero']['dh']) > 0.5:
        warnings.append('压力计零点差 %.2f cm 偏大，确认零点读数是否正确'
                        % bubble['zero']['dh'])

    big_heights = 0
    groups = [data.get('zero'), data.get('water_bubble')]
    groups += list(data.get('bubble') or [])
    for obj in groups:
        if not isinstance(obj, dict):
            continue
        for side in ('left', 'right'):
            for v in obj.get(side) or []:
                try:
                    if float(v) > 100.0:
                        big_heights += 1
                except (TypeError, ValueError):
                    continue
    if big_heights:
        warnings.append('最大气泡压力法：%d 个液柱高度读数大于 100 cm，数据可能有误'
                        '（检查单位是否记成了 mm，或小数点错位）' % big_heights)

    hi = bubble.get('height') or {}
    if hi.get('need') and not hi.get('sum'):
        warnings.append('有 %d 组液柱只填了一侧，但没能确定两臂高度之和 S：'
                        '请填写「两臂高度总和」，或先录入一组两侧读数（零点即可）'
                        % hi['need'])
    elif hi.get('mode') in ('left', 'right') and hi.get('sum'):
        if hi.get('filled'):
            warnings.append('液柱只读%s侧：%s侧 %d 个读数由 S = %.2f cm 换算（%s）。'
                            '报告中已注明换算关系。'
                            % ('左' if hi['mode'] == 'left' else '右',
                               '右' if hi['mode'] == 'left' else '左',
                               hi['filled'], hi['sum'],
                               '手填' if hi.get('source') == 'manual' else '由数据估计'))
        else:
            warnings.append('已选「只读%s侧」，但现有数据两侧都有读数，本次按实测值计算；'
                            '在界面里灰显的一侧不会被提交'
                            % ('左' if hi['mode'] == 'left' else '右'))
    elif hi.get('fallback') and hi.get('filled'):
        warnings.append('%d 个液柱读数只有一侧，已按 S = %.2f cm 自动换算补齐；'
                        '如需只读一侧可在「液柱读数方式」里明确选择'
                        % (hi['filled'], hi['sum']))

    comparison = {}
    if (np.isfinite(bubble['gamma_inf']) and np.isfinite(plate['gamma_inf'])
            and bubble['gamma_inf'] != 0):
        comparison = dict(
            d_gamma=plate['gamma_inf'] - bubble['gamma_inf'],
            rel_gamma=(plate['gamma_inf'] - bubble['gamma_inf'])
            / bubble['gamma_inf'] * 100.0,
            d_q=plate['q'] - bubble['q'],
            rel_q=(plate['q'] - bubble['q']) / bubble['q'] * 100.0
            if bubble['q'] else float('nan'))

    return dict(bubble=bubble, plate=plate, comparison=comparison,
                warnings=warnings, q_literature=Q_LITERATURE,
                axis=bubble['axis'],
                report_version=report_version_of(cfg),
                height=dict(bubble.get('height') or {},
                            estimate=estimate_height_sum(data)),
                config=dict(cfg))
