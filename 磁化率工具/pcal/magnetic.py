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


def process_all(data_dict):
    """处理全部样品数据。

    Parameters
    ----------
    data_dict : dict
        完整的实验数据，包含温度、空管、各样品数据

    Returns
    -------
    dict
        包含所有计算结果的字典
    """
    T_C = _num(data_dict.get('temperature_C'))
    T_K = T_C + 273.15 if T_C is not None else None

    # 莫尔盐标样的比磁化率
    chi_std = (mohr_salt_susceptibility(T_K) if T_K is not None else None)

    # 空管数据
    tube = data_dict.get('tube') or {}
    m_tube_zero = _num(tube.get('m_zero'))
    m_tube_field = _num(tube.get('m_field'))
    delta_m_tube = delta_mass(m_tube_zero, m_tube_field)

    # 莫尔盐标样
    mohr = data_dict.get('mohr_salt') or {}
    m_mohr_zero = _num(mohr.get('m_zero'))
    m_mohr_field = _num(mohr.get('m_field'))
    delta_m_mohr = delta_mass(m_mohr_zero, m_mohr_field)

    # 扣除空管后的标样质量变化（任一读数缺失 → None，交给「待输入」）
    delta_m_std = (delta_m_mohr - delta_m_tube
                   if delta_m_mohr is not None and delta_m_tube is not None
                   else None)
    m_std = (m_mohr_zero - m_tube_zero
             if m_mohr_zero is not None and m_tube_zero is not None
             else None)  # 标样的净质量

    results = {
        'temperature_C': T_C,
        'temperature_K': T_K,
        'chi_std': chi_std,
        'tube': {
            'm_zero': m_tube_zero,
            'm_field': m_tube_field,
            'delta_m': delta_m_tube,
        },
        'mohr_salt': {
            'm_zero': m_mohr_zero,
            'm_field': m_mohr_field,
            'delta_m': delta_m_mohr,
            'delta_m_corrected': delta_m_std,
            'm_net': m_std,
        },
        'samples': {},
    }

    # 处理各个样品
    for sample_name in ['硫酸铜', '亚铁氰化钾', '未知样']:
        if sample_name in data_dict:
            sample_data = data_dict[sample_name]
            result = process_sample(
                sample_data, T_K, sample_name, chi_std, m_std, delta_m_std,
                m_tube_zero, delta_m_tube
            )
            results['samples'][sample_name] = result

    return results


def sample_data():
    """返回示例数据：2025 年参照报告表1 的原始称量（5 cm 装样，取上行支）。

    数据取自 `…\\物理化学实验\\物理化学实验\\磁化率\\2300012602-李晨曦-磁化率.pdf`
    第 3~5 页表 1/表 2，只取「0 A → 3.00 A」的上行支（参照报告 3.1 节说明
    下行支受磁滞影响，不能与上行支平均）。

    用这套数据算出的结果应与参照报告逐位吻合：
        χ_莫 = 4.035e-7 m³·kg⁻¹、T_b 无关、T = 21.7 ℃
        CuSO₄·5H₂O:  χ_m = 1.80e-8 m³·mol⁻¹、μ = 1.84 μ_B、n = 1
        K₄Fe(CN)₆·3H₂O: χ_m = −0.18e-8 m³·mol⁻¹（反磁性）
    它也顺便满足物理判据：Cu²⁺ 是 d⁹，必有 1 个未成对电子（μ ≈ 1.73 μ_B）。
    """
    return {
        'temperature_C': 21.7,          # 参照报告 3.1 节：室温 21.7 ℃
        'tube': {                        # 空管：4.2 mT / 206.0 mT
            'm_zero': 8.3660,
            'm_field': 8.3654,
        },
        'mohr_salt': {                   # 莫尔盐 5 cm
            'm_zero': 10.4654,
            'm_field': 10.4905,
        },
        '硫酸铜': {
            'm_zero': 10.8382,
            'm_field': 10.8430,
        },
        '亚铁氰化钾': {
            'm_zero': 10.6726,
            'm_field': 10.6717,
        },
        '未知样': {
            'm_zero': 10.4895,
            'm_field': 10.4972,
        },
    }


def empty_data():
    """空数据形状（默认「待输入」状态）：键与 sample_data 一致、读数全空。

    服务器在 STATE 与已保存数据文件都为空时回退到它——打开网页不再自动
    把 2025 年参照读数当成当前数据；示例只经界面「载入示例数据」显式获取。
    """
    return {
        'temperature_C': None,
        'tube': {},
        'mohr_salt': {},
    }


def is_empty_data(data):
    """没有任何可用称量读数即判「待输入」。"""
    if not isinstance(data, dict):
        return True
    for key in ('tube', 'mohr_salt', '硫酸铜', '亚铁氰化钾', '未知样'):
        row = data.get(key) or {}
        if _num(row.get('m_zero')) is not None or _num(row.get('m_field')) is not None:
            return False
    return True


if __name__ == '__main__':
    # 自检
    data = sample_data()
    results = process_all(data)

    print(f"温度: {results['temperature_C']}°C = {results['temperature_K']:.2f} K")
    print(f"莫尔盐比磁化率: {results['chi_std']:.3e} m³·kg⁻¹")
    print()

    for name, sample in results['samples'].items():
        print(f"{name}:")
        print(f"  质量: {sample['m_sample']:.4f} g")
        print(f"  Δm: {sample['delta_m']:.4f} g")
        print(f"  χ_mass: {sample['chi_mass']:.3e} m³·kg⁻¹")
        if sample['chi_m'] is not None:
            print(f"  χ_m: {sample['chi_m']:.3e} m³·mol⁻¹")
            print(f"  μ: {sample['mu']:.3f} μ_B")
            print(f"  n: {sample['n']:.2f}")
        print()
