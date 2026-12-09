# -*- coding: utf-8 -*-
"""磁化率测定 —— 分析流程。

将计算内核的结果组织成报告与界面所需的结构：
· ``rows``      讲义表 1 的 11 组逐行结果（含 3 A / 4 A 的 Δm 与 χ）；
· ``by_sample`` 同一 (样品, 高度) 的平行平均（未知样的两次在这里合并）；
· ``samples``   兼容旧接口的代表值（5 cm、3.00 A 上行、平行平均）。
"""
from . import magnetic


def run_analysis(data_dict, cfg=None):
    """计算入口。

    ``cfg`` 只用于把 ``report_version``（完整版 / 简写版报告）带进结果，
    不参与任何数值计算；不传时按 'full'。旧调用 ``run_analysis(data)``
    与钉值回归基准完全不受影响。
    """
    results = magnetic.process_all(data_dict)
    norm = magnetic.normalize(data_dict)

    # ---- 逐行（讲义表 1）
    rows = results['rows']

    # ---- 兼容旧接口的代表值表（导出/旧报告用；5 cm、3 A、平均）
    table_data = []
    tube = results['tube']
    table_data.append({
        'name': '空管',
        'm_zero': tube['m_zero'],
        'm_field': tube['m_field'],
        'delta_m': tube['delta_m'],
        'delta_m_gross': tube['delta_m'],
    })
    std = results['standards'].get(5.0) or {}
    table_data.append({
        'name': '莫尔盐',
        'm_zero': (std.get('m_net', 0) + (tube['m_zero'] or 0)
                   if std.get('m_net') is not None and tube['m_zero'] is not None
                   else None),
        'm_field': None,
        'delta_m': std.get('delta', {}).get(3.0),
        'delta_m_gross': std.get('delta', {}).get(3.0),
        'delta_m_corrected': None,
        'm_net': std.get('m_net'),
    })
    # 代表行：5 cm 第 1 次（未知样取平行平均）
    for name, hs in results['by_sample'].items():
        h = 5.0 if 5.0 in hs else (6.0 if 6.0 in hs else None)
        if h is None:
            continue
        a = hs[h]
        row0 = next((r for r in rows
                     if r['name'] == name and r['height_cm'] == h
                     and r['run'] == 1), None)
        table_data.append({
            'name': name,
            'm_zero': row0['m'][0] if row0 else None,
            'm_field': row0['m'][1] if row0 else None,
            'delta_m_gross': (row0['delta'].get(3.0) if row0 else None),
            'delta_m': a['chi_mass'].get(3.0),
            'm_sample': row0['m_net'] if row0 else None,
            'chi_mass': a['chi_mass'].get(3.0),
            'chi_m': a['chi_m'].get(3.0),
            'mu': a['mu'].get(3.0),
            'n': a['n'].get(3.0),
        })

    # ---- 图表：各样品的代表值（5 cm、3 A）
    chart_data = []
    for name in magnetic.SAMPLE_ORDER:
        hs = results['by_sample'].get(name) or {}
        h = 5.0 if 5.0 in hs else (6.0 if 6.0 in hs else None)
        if h is None:
            continue
        a = hs[h]
        chi_m = a['chi_m'].get(3.0)
        if chi_m is None:
            # 未知样没有摩尔质量：图里用比磁化率占位时不能混量纲，跳过
            continue
        chart_data.append({
            'name': name,
            'chi_m': chi_m,
            'mu': a['mu'].get(3.0),
            'n': a['n'].get(3.0),
        })

    return {
        'temperature_C': results['temperature_C'],
        'temperature_K': results['temperature_K'],
        'chi_std': results['chi_std'],
        'report_version': magnetic.report_version_of(cfg),
        'raw': norm,
        'rows': rows,
        'by_sample': results['by_sample'],
        'standards': results['standards'],
        'table': table_data,
        'chart': chart_data,
        'samples': results['samples'],
    }


def format_results(results):
    """格式化结果为字符串（用于界面显示）。

    Parameters
    ----------
    results : dict
        分析结果

    Returns
    -------
    str
        格式化的字符串
    """
    def f(v, spec='{:.3e}'):
        return spec.format(v) if v is not None else '—'

    lines = []
    lines.append(f"温度: {f(results['temperature_C'], '{:.1f}')}°C = "
                 f"{f(results['temperature_K'], '{:.2f}')} K")
    lines.append(f"莫尔盐比磁化率: {f(results['chi_std'])} m³·kg⁻¹")
    lines.append("")

    for name, hs in results.get('by_sample', {}).items():
        lines.append(f"{name}:")
        for h in magnetic.HEIGHTS:
            a = hs.get(h)
            if not a:
                continue
            lines.append(f"  {h:g} cm（{a['n']} 次）：")
            for I in magnetic.UP_IDX:
                chi = a['chi_mass'].get(I)
                if chi is None:
                    continue
                line = f"    {I:.2f} A  χ = {chi:.3e} m³·kg⁻¹"
                if a['chi_m'].get(I) is not None:
                    line += f"；χ_m = {a['chi_m'][I]:.3e} m³·mol⁻¹"
                if a['mu'].get(I) is not None:
                    line += f"；μ = {a['mu'][I]:.3f} μ_B"
                if a['n'].get(I) is not None:
                    line += f"；n = {a['n'][I]:.2f}"
                lines.append(line)
        lines.append("")

    return "\n".join(lines)
