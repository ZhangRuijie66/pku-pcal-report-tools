# -*- coding: utf-8 -*-
"""磁化率测定 —— 计算内核。

古埃磁天平法测定固体物质的磁化率，计算摩尔磁化率，并估算未成对电子数。

实验原理
--------
1. 莫尔盐标定：χ_莫 = 9500×10⁻⁹/(T+1) × 4π (m³·kg⁻¹)
2. 样品摩尔磁化率：χ_m = χ_标 × m_标 × (Δm_样-Δm_空)/(Δm_标-Δm_空) × M_样/m_样
3. 分子磁矩：μ = 797.7 × √(χ_m × T) (μ_B)
4. 未成对电子数：n = √(797.7² × χ_m × T + 1) - 1

数据格式
--------
JSON 格式，包含空管、莫尔盐标样、CuSO₄·5H₂O、K₄Fe(CN)₆·3H₂O 及未知样的
称量数据（不同励磁电流下的质量）。
"""
import json
import math
import os

# 物理常数
MU_0 = 4 * math.pi * 1e-7  # 真空磁导率 N·A⁻²
N_A = 6.02214076e23        # 阿伏伽德罗常数 mol⁻¹
K_B = 1.380649e-23         # 玻尔兹曼常数 J·K⁻¹
MU_B = 9.274078e-24        # 玻尔磁子 J·T⁻¹

# 标准样品（莫尔盐）的磁化率公式系数
MOHR_SALT_COEFF = 9500e-9 * 4 * math.pi  # m³·kg⁻¹·K

# 物质的摩尔质量 (g·mol⁻¹)
MOLAR_MASS = {
    '莫尔盐': 392.14,      # (NH₄)₂Fe(SO₄)₂·6H₂O
    '硫酸铜': 249.68,      # CuSO₄·5H₂O
    '亚铁氰化钾': 422.39,  # K₄Fe(CN)₆·3H₂O
    '未知样': 0,            # 由用户输入
}

#: 报告版本：'full' 完整版（4 结果与讨论：实验结果 / 实验讨论 / 实验结论）；
#: 'lite' 简写版（4 结果与结论：实验结果末尾一段简短讨论 + 实验结论，
#: 不单列讨论小节。绪论课第 39 页：偶极矩、磁化率两个实验一个交完整版
#: 一个交简写版；简写版讨论部分不要求写，该部分成绩按满分计）。
REPORT_VERSIONS = ('full', 'lite')
REPORT_VERSION_LABEL = {'full': '完整版', 'lite': '简写版'}


def report_version_of(cfg):
    """把配置里的 report_version 归一化成 REPORT_VERSIONS 内的值。

    只认 'lite'，其它（缺键、空串、乱填）一律 'full'——与偶极矩同口径。
    """
    return ('lite' if str((cfg or {}).get('report_version') or 'full') == 'lite'
            else 'full')


def mohr_salt_susceptibility(T_K):
    """计算莫尔盐的比磁化率 (m³·kg⁻¹)。

    公式：χ = 9500×10⁻⁹/(T+1) × 4π

    Parameters
    ----------
    T_K : float
        热力学温度 (K)

    Returns
    -------
    float
        比磁化率 (m³·kg⁻¹)
    """
    return MOHR_SALT_COEFF / (T_K + 1)


def mass_magnetic_susceptibility(chi_std, m_std, delta_m_sample, delta_m_std, m_sample):
    """计算样品的比磁化率 (m³·kg⁻¹)。

    公式：χ_样 = χ_标 × m_标 × (Δm_样-Δm_空)/(Δm_标-Δm_空) / m_样

    Parameters
    ----------
    chi_std : float
        标准样品的比磁化率 (m³·kg⁻¹)
    m_std : float
        标准样品的质量 (g)
    delta_m_sample : float
        样品在磁场中的质量变化 (g)
    delta_m_std : float
        标准样品在磁场中的质量变化 (g)
    m_sample : float
        样品的质量 (g)

    Returns
    -------
    float
        比磁化率 (m³·kg⁻¹)
    """
    if None in (chi_std, m_std, delta_m_sample, delta_m_std, m_sample):
        return None      # 待输入：标定链上任何一环缺读数，结果留空而不是崩
    if delta_m_std == 0 or m_sample == 0:
        return None
    return chi_std * m_std * delta_m_sample / (delta_m_std * m_sample)


def molar_magnetic_susceptibility(chi_mass, M):
    """计算摩尔磁化率 (m³·mol⁻¹)。

    公式：χ_m = χ × M

    Parameters
    ----------
    chi_mass : float
        比磁化率 (m³·kg⁻¹)
    M : float
        摩尔质量 (g·mol⁻¹)

    Returns
    -------
    float
        摩尔磁化率 (m³·mol⁻¹)
    """
    if chi_mass is None:
        return None
    return chi_mass * M * 1e-3  # g→kg


def _num(v):
    """把界面上的空串/缺键统一成 None，数字原样通过。"""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def magnetic_moment(chi_m, T_K):
    """计算分子磁矩 (μ_B)。

    公式：μ = 797.7 × √(χ_m × T) (μ_B)

    Parameters
    ----------
    chi_m : float
        摩尔磁化率 (m³·mol⁻¹)
    T_K : float
        热力学温度 (K)

    Returns
    -------
    float or None
        分子磁矩 (μ_B)，若 χ_m < 0 则返回 None（反磁性物质）
    """
    if chi_m is None or T_K is None:
        return None
    if chi_m < 0:
        return None  # 反磁性物质无永久磁矩
    return 797.7 * math.sqrt(chi_m * T_K)


def unpaired_electrons(chi_m, T_K):
    """估算未成对电子数。

    公式：n = √(797.7² × χ_m × T + 1) - 1

    Parameters
    ----------
    chi_m : float
        摩尔磁化率 (m³·mol⁻¹)
    T_K : float
        热力学温度 (K)

    Returns
    -------
    float or None
        未成对电子数，若 χ_m < 0 则返回 None（反磁性物质）
    """
    if chi_m is None or T_K is None:
        return None
    if chi_m < 0:
        return None  # 反磁性物质无未成对电子
    val = 797.7**2 * chi_m * T_K + 1
    if val < 0:
        return None
    return math.sqrt(val) - 1


def delta_mass(m_zero, m_field):
    """计算磁场中的质量变化。

    Parameters
    ----------
    m_zero : float
        无磁场时的质量 (g)
    m_field : float
        有磁场时的质量 (g)

    Returns
    -------
    float
        质量变化 (g)
    """
    if m_zero is None or m_field is None:
        return None
    return m_field - m_zero


def process_sample(data, T_K, sample_name, chi_std, m_std, delta_m_std,
                   m_tube_zero, delta_m_tube):
    """处理单个样品的数据。

    ⚠ 口径必须与标样一致：标样用的是「扣掉空管后的净质量」与「扣掉空管的
    质量变化」，样品也必须同样扣，否则 χ_样 = χ_标·m_标·Δm_样/(Δm_标·m_样)
    里分子是净重、分母是毛重，结果会系统性偏小（毛重/净重之比）。

    Parameters
    ----------
    data : dict
        样品数据，包含 'm_zero' 和 'm_field' 键
    T_K : float
        温度 (K)
    sample_name : str
        样品名称
    chi_std : float
        标准样品的比磁化率 (m³·kg⁻¹)
    m_std : float
        标准样品的净质量 (g)，已扣空管
    delta_m_std : float
        标准样品在磁场中的净质量变化 (g)，已扣空管
    m_tube_zero : float
        空管无磁场时的质量 (g)
    delta_m_tube : float
        空管在磁场中的质量变化 (g)

    Returns
    -------
    dict
        包含 χ_mass, χ_m, μ, n 的结果字典
    """
    m_zero = _num(data.get('m_zero'))
    m_field = _num(data.get('m_field'))
    m_sample = (m_zero - m_tube_zero
                if m_zero is not None and m_tube_zero is not None else None)

    d_raw = delta_mass(m_zero, m_field)
    delta_m_sample = (d_raw - delta_m_tube
                      if d_raw is not None and delta_m_tube is not None else None)

    chi_mass = mass_magnetic_susceptibility(
        chi_std, m_std, delta_m_sample, delta_m_std, m_sample
    )

    M = MOLAR_MASS.get(sample_name, 0)
    if M > 0:
        chi_m = molar_magnetic_susceptibility(chi_mass, M)
        mu = magnetic_moment(chi_m, T_K)
        n = unpaired_electrons(chi_m, T_K)
    else:
        chi_m = None
        mu = None
        n = None

    return {
        'name': sample_name,
        'm_sample': m_sample,
        'delta_m': delta_m_sample,
        'chi_mass': chi_mass,
        'chi_m': chi_m,
        'mu': mu,
        'n': n,
    }


# ---------------------------------------------------------------- 数据模型
#
# 讲义表1：每组样品在 0/3/4 A 上行，再经 4.5 A 停留后 4/3/0 A 下行，
# 每个电流同时记 B₀ 与 m。只用上行支的 3 A、4 A 计算（下行支受磁滞影响）。
CURRENTS = (0.0, 3.0, 4.0, 4.0, 3.0, 0.0)
BRANCHES = ('up', 'up', 'up', 'down', 'down', 'down')
UP_IDX = {3.0: 1, 4.0: 2}

ROW_SPECS = (
    ('空管', None, 1),
    ('莫尔盐', 5.0, 1), ('莫尔盐', 6.0, 1),
    ('硫酸铜', 5.0, 1), ('硫酸铜', 6.0, 1),
    ('亚铁氰化钾', 5.0, 1), ('亚铁氰化钾', 6.0, 1),
    ('未知样', 5.0, 1), ('未知样', 5.0, 2),
    ('未知样', 6.0, 1), ('未知样', 6.0, 2),
)
SAMPLE_ORDER = ('硫酸铜', '亚铁氰化钾', '未知样')
HEIGHTS = (5.0, 6.0)


def _f(v):
    """字符串/数字 → float；空串、None、非数 → None。"""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v) if math.isfinite(v) else None
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            x = float(s)
        except ValueError:
            return None
        return x if math.isfinite(x) else None
    return None


def _pad(seq, n=6):
    seq = list(seq or [])[:n]
    return [_f(x) for x in seq] + [None] * (n - len(seq))


def default_rows():
    """11 组空白记录（与讲义的测量组别、``sample_data()`` 的行列一致）。

    高度一律过一遍 ``_f``：与 ``normalize`` 之后的类型保持同一口径
    （数值 5.0 / 6.0，空管为 None），每行 6 个 m 与 6 个 B 的空位留 None。
    """
    return [{'name': n, 'height_cm': _f(h), 'run': r,
             'm': [None] * 6, 'B': [None] * 6} for n, h, r in ROW_SPECS]


def skeleton(template=None):
    """把一份数据换成同形状的「空壳」：行数、每行格子数保持不变，
    所有数值与文字置空（数值→None、字符串→''，列表等长保留）。

    与双液系工具同一口径：默认表格照 2025 年示例的**行列规模**铺空行，
    **不预填任何读数**——要演示/自检请走「载入示例数据」（/api/sample）。
    数值→None、字符串→''（本模块 m/B 以字符串存读数保留有效位，
    空壳里就是空串；``normalize`` 会把空位统一成 None，等长补齐 6 格）。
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


def normalize(data):
    """新旧数据都整理成 ``{'temperature_C', 'rows'}``。

    旧格式（tube / mohr_salt / 各样品，各含 m_zero、m_field）按
    「5 cm、3.00 A 上行」映射成一行；4 A 与 6 cm 留空，界面会显示「—」。
    """
    data = data or {}
    temp = _f(data.get('temperature_C'))
    rows = data.get('rows')
    if isinstance(rows, list) and rows:
        out = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            out.append({
                'name': str(r.get('name') or '').strip(),
                'height_cm': _f(r.get('height_cm')),
                'run': int(_f(r.get('run')) or 1),
                'm': _pad(r.get('m')),
                'B': _pad(r.get('B')),
            })
        res = {'temperature_C': temp, 'rows': out}
        res.update(legacy_view(out))
        return res

    out = []
    tube = data.get('tube') or {}
    mohr = data.get('mohr_salt') or {}
    out.append({'name': '空管', 'height_cm': None, 'run': 1,
                'm': _pad([tube.get('m_zero'), tube.get('m_field')]),
                'B': [None] * 6})
    out.append({'name': '莫尔盐', 'height_cm': 5.0, 'run': 1,
                'm': _pad([mohr.get('m_zero'), mohr.get('m_field')]),
                'B': [None] * 6})
    for name, val in data.items():
        if name in ('temperature_C', 'tube', 'mohr_salt', 'rows'):
            continue
        if not isinstance(val, dict):
            continue
        if 'm_zero' not in val and 'm_field' not in val:
            continue
        out.append({'name': str(name), 'height_cm': 5.0, 'run': 1,
                    'm': _pad([val.get('m_zero'), val.get('m_field')]),
                    'B': [None] * 6})
    res = {'temperature_C': temp, 'rows': out}
    res.update(legacy_view(out))
    return res


def _row_delta(row):
    """→ ({3.0: Δm, 4.0: Δm}, m₀)，Δm 用上行支减 0 A。"""
    if not row:
        return {}, None
    m0 = row['m'][0]
    return ({I: (row['m'][idx] - m0
                 if row['m'][idx] is not None and m0 is not None else None)
             for I, idx in UP_IDX.items()}, m0)


def process_all(data_dict, temp_C=None):
    """处理全部记录：逐行算 Δm，再算 3 A / 4 A 的比磁化率与摩尔磁化率。

    样品必须有同高度的莫尔盐行才能标定；缺任一读数就留 None（界面印「—」）。
    """
    norm = normalize(data_dict)
    T_C = _f(temp_C) if temp_C is not None else norm['temperature_C']
    T_K = T_C + 273.15 if T_C is not None else None
    chi_std = (mohr_salt_susceptibility(T_K) if T_K is not None else None)
    rows = norm['rows']

    tube_row = next((r for r in rows if r['name'] == '空管'), None)
    tube_delta, tube_m0 = _row_delta(tube_row)

    # 标样按装样高度分开
    standards = {}
    for r in rows:
        if r['name'] != '莫尔盐' or r['height_cm'] is None:
            continue
        d, m0 = _row_delta(r)
        standards[r['height_cm']] = {
            'm_net': (m0 - tube_m0 if m0 is not None and tube_m0 is not None
                      else None),
            'delta': d,
        }

    out_rows = []
    for r in rows:
        d, m0 = _row_delta(r)
        h = r['height_cm']
        m_net = (m0 - tube_m0 if m0 is not None and tube_m0 is not None
                 else None)
        item = {'name': r['name'], 'height_cm': h, 'run': r['run'],
                'm': r['m'], 'B': r['B'], 'm0': m0, 'm_net': m_net,
                'delta': d, 'chi_mass': {}, 'chi_m': {}, 'mu': {}, 'n': {}}
        for I in UP_IDX:
            ds, dt = d.get(I), tube_delta.get(I)
            st = standards.get(h)
            chi = None
            if (chi_std is not None and st and ds is not None and dt is not None
                    and st['delta'].get(I) is not None and m_net
                    and st['m_net'] is not None):
                chi = mass_magnetic_susceptibility(
                    chi_std, st['m_net'], ds - dt,
                    st['delta'][I] - dt, m_net)
            item['chi_mass'][I] = chi
            M = MOLAR_MASS.get(r['name'], 0)
            if chi is not None and M > 0:
                item['chi_m'][I] = molar_magnetic_susceptibility(chi, M)
                item['mu'][I] = magnetic_moment(item['chi_m'][I], T_K)
                item['n'][I] = unpaired_electrons(item['chi_m'][I], T_K)
            else:
                item['chi_m'][I] = None
                item['mu'][I] = None
                item['n'][I] = None
        out_rows.append(item)

    # 同一 (样品, 高度) 的平行测量取平均；未知样的两次平行在这里合并
    by_sample = {}
    for name in SAMPLE_ORDER:
        heights = {}
        for h in HEIGHTS:
            group = [r for r in out_rows
                     if r['name'] == name and r['height_cm'] == h]
            if not group:
                continue
            if not any(v is not None for r in group for v in r['m']):
                continue
            avg = {'n': len(group), 'runs': [r['run'] for r in group],
                   'chi_mass': {}, 'chi_m': {}, 'mu': {}, 'n': {},
                   'rsd': {}}
            for I in UP_IDX:
                vals = [r['chi_mass'][I] for r in group
                        if r['chi_mass'][I] is not None]
                mean = sum(vals) / len(vals) if vals else None
                avg['chi_mass'][I] = mean
                if mean is not None and len(vals) > 1 and mean != 0:
                    s = math.sqrt(sum((v - mean) ** 2 for v in vals)
                                  / (len(vals) - 1))
                    avg['rsd'][I] = s / abs(mean)
                else:
                    avg['rsd'][I] = None
                for key in ('chi_m', 'mu', 'n'):
                    vv = [r[key][I] for r in group if r[key][I] is not None]
                    avg[key][I] = sum(vv) / len(vv) if vv else None
            heights[h] = avg
        if heights:
            by_sample[name] = heights

    # 代表值（samples）与合并结果（merged）：把该样品在全部装样高度、
    # 3.00/4.00 A 两个上行电流及所有平行测量下的 χ 值合并取算术平均；
    # χ_m 由平均 χ 乘 M 得到，μ、n 再由平均 χ_m 算出（χ_m<0 时为 None）。
    samples = {}
    merged = {}
    for name in SAMPLE_ORDER:
        group = [r for r in out_rows if r['name'] == name]
        if not group or not any(v is not None for r in group for v in r['m']):
            continue
        vals = [r['chi_mass'][I] for r in group for I in UP_IDX
                if r['chi_mass'][I] is not None]
        chi = sum(vals) / len(vals) if vals else None
        rsd = None
        if chi is not None and len(vals) > 1 and chi != 0:
            sd = math.sqrt(sum((v - chi) ** 2 for v in vals) / (len(vals) - 1))
            rsd = sd / abs(chi)
        M = MOLAR_MASS.get(name, 0)
        if chi is not None and M > 0:
            chi_m = molar_magnetic_susceptibility(chi, M)
            mu = magnetic_moment(chi_m, T_K)
            n = unpaired_electrons(chi_m, T_K)
        else:
            chi_m = mu = n = None
        m = {
            'name': name, 'count': len(vals), 'chi_mass': chi,
            'chi_m': chi_m, 'mu': mu, 'n': n, 'rsd': rsd,
        }
        merged[name] = m
        samples[name] = {
            'name': name,
            'm_sample': None,
            'delta_m': None,
            'chi_mass': chi,
            'chi_m': chi_m,
            'mu': mu,
            'n': n,
            'rsd': rsd,
            'count': len(vals),
        }

    return {
        'temperature_C': T_C,
        'temperature_K': T_K,
        'chi_std': chi_std,
        'rows': out_rows,
        'tube': {
            'm_zero': tube_m0,
            'm_field': (tube_row['m'][1] if tube_row else None),
            'delta_m': tube_delta.get(3.0),
        },
        'mohr_salt': {
            'm_zero': (standards.get(5.0, {}).get('m_net', 0) + tube_m0
                       if standards.get(5.0, {}).get('m_net') is not None
                       and tube_m0 is not None else None),
            'm_field': None,
            'delta_m': standards.get(5.0, {}).get('delta', {}).get(3.0),
            'delta_m_corrected': None,
            'm_net': standards.get(5.0, {}).get('m_net'),
        },
        'standards': standards,
        'by_sample': by_sample,
        'merged': merged,
        'samples': samples,
    }


def legacy_view(rows):
    """从表 1 行派生旧接口字段（5 cm、3.00 A 上行第 1 次）。

    只用于兼容旧测试/旧导出：计算一律走 ``rows``，这些字段不参与分析。
    """
    out = {}
    tube = next((r for r in rows if r['name'] == '空管'), None)
    out['tube'] = {'m_zero': _f(tube['m'][0]) if tube else None,
                   'm_field': _f(tube['m'][1]) if tube else None}
    mohr = next((r for r in rows
                 if r['name'] == '莫尔盐' and r['height_cm'] == 5.0), None)
    out['mohr_salt'] = {'m_zero': _f(mohr['m'][0]) if mohr else None,
                        'm_field': _f(mohr['m'][1]) if mohr else None}
    for r in rows:
        if r['name'] in ('空管', '莫尔盐'):
            continue
        if r['name'] in out:
            continue
        if r['height_cm'] not in (None, 5.0):
            continue
        out[r['name']] = {'m_zero': _f(r['m'][0]), 'm_field': _f(r['m'][1])}
    return out


def sample_data():
    """2025 年参照报告的完整表1（11 组 × 0/3/4 A 往返 × B₀/m）。

    数据取自 `…\\磁化率\\2300012602-李晨曦-磁化率.pdf` 表1。
    计算只用上行支的 3.00 A / 4.00 A；下行支留作对照（磁滞）。
    """
    raw = [
        ('空管', None, 1,
         ['8.3660', '8.3654', '8.3650', '8.3651', '8.3657', '8.3664'],
         ['4.2', '206.0', '273.2', '274.3', '206.9', '4.3']),
        ('莫尔盐', 5.0, 1,
         ['10.4654', '10.4905', '10.5096', '10.5100', '10.4911', '10.4659'],
         ['4.2', '206.2', '273.4', '274.3', '207.5', '4.3']),
        ('莫尔盐', 6.0, 1,
         ['10.9462', '10.9718', '10.9915', '10.9921', '10.9725', '10.9465'],
         ['4.2', '205.9', '273.2', '274.2', '207.2', '4.3']),
        ('硫酸铜', 5.0, 1,
         ['10.8382', '10.8430', '10.8466', '10.8467', '10.8431', '10.8384'],
         ['4.2', '206.2', '273.3', '274.2', '207.1', '4.3']),
        ('硫酸铜', 6.0, 1,
         ['11.4340', '11.4388', '11.4425', '11.4426', '11.4390', '11.4341'],
         ['4.2', '206.1', '273.3', '274.4', '207.4', '4.3']),
        ('亚铁氰化钾', 5.0, 1,
         ['10.6726', '10.6717', '10.6710', '10.6711', '10.6718', '10.6728'],
         ['4.2', '206.3', '273.3', '274.2', '207.1', '4.3']),
        ('亚铁氰化钾', 6.0, 1,
         ['11.1300', '11.1291', '11.1285', '11.1285', '11.1291', '11.1302'],
         ['4.2', '205.9', '273.1', '274.3', '206.9', '4.3']),
        ('未知样', 5.0, 1,
         ['10.4895', '10.4972', '10.5029', '10.5032', '10.4973', '10.4898'],
         ['4.2', '206.3', '273.2', '274.2', '207.2', '4.3']),
        ('未知样', 5.0, 2,
         ['10.4865', '10.4942', '10.5000', '10.5003', '10.4945', '10.4864'],
         ['4.2', '206.4', '273.2', '274.2', '207.3', '4.3']),
        ('未知样', 6.0, 1,
         ['10.9541', '10.9622', '10.9681', '10.9684', '10.9624', '10.9543'],
         ['4.2', '206.2', '273.3', '274.2', '206.9', '4.3']),
        ('未知样', 6.0, 2,
         ['10.9522', '10.9607', '10.9670', '10.9670', '10.9607', '10.9524'],
         ['4.2', '206.3', '273.0', '274.2', '206.9', '4.3']),
    ]
    data = {
        'temperature_C': 21.7,
        'rows': [{'name': n, 'height_cm': h, 'run': r,
                  'm': list(m), 'B': list(B)} for n, h, r, m, B in raw],
    }
    data.update(legacy_view(data['rows']))
    return data


def empty_data():
    """空数据形状：11 组全空，打开网页就是可填的表格。

    行数与每组格子数与 ``sample_data()`` 完全一致（ROW_SPECS 就是示例的
    组别清单，二者由同一条回归测试互相核对）；读数一律留空——
    **默认不载入 2025 年示例读数**，示例只走「载入示例数据」（/api/sample）。
    自定义空行可经界面「+ 添加一行」追加，``normalize`` 不丢这类空行。
    """
    return {'temperature_C': None, 'rows': default_rows(),
            'tube': {}, 'mohr_salt': {}}


def is_empty_data(data):
    """没有任何称量读数即判「待输入」。"""
    if not isinstance(data, dict):
        return True
    norm = normalize(data)
    for row in norm['rows']:
        if any(v is not None for v in row['m']):
            return False
    return True


if __name__ == '__main__':
    # 自检
    data = sample_data()
    results = process_all(data)

    print(f"温度: {results['temperature_C']}°C = {results['temperature_K']:.2f} K")
    print(f"莫尔盐比磁化率: {results['chi_std']:.3e} m³·kg⁻¹")
    print()

    for name, hs in results['by_sample'].items():
        print(f"{name}:")
        for h, a in hs.items():
            for I in sorted(a['chi_mass']):
                chi = a['chi_mass'][I]
                if chi is None:
                    continue
                line = f"  {h:g} cm, {I:.2f} A: χ = {chi:.3e} m³·kg⁻¹"
                if a['chi_m'].get(I) is not None:
                    line += f"；χ_m = {a['chi_m'][I]:.3e} m³·mol⁻¹"
                print(line)
        m = results['merged'][name]
        line = f"  合并平均（{m['count']} 个）：χ = {m['chi_mass']:.3e} m³·kg⁻¹"
        if m['chi_m'] is not None:
            line += f"；χ_m = {m['chi_m']:.3e} m³·mol⁻¹"
        if m['mu'] is not None:
            line += f"；μ = {m['mu']:.3f} μ_B；n = {m['n']:.2f}"
        print(line)
        print()
