# -*- coding: utf-8 -*-
"""把磁化率的原始称量读数导出成 xlsx / csv 数据表。

xlsx：多工作表——说明 / 称量读数 / 结果；
csv ：单张长表（读数行 + 一行实验温度条件），方便直接透视、排序。

结构与「表面吸附工具/pcal/exportdata.py」同形，数据模型换成本模块的：
每份数据 = 温度 + 空管 / 莫尔盐标样 / 各样品（名称任意、个数不写死），
每项一对原始读数（无磁场 m₀、有磁场 m_H）。

导出只读，不回写 磁化率数据.json，也不写 settings.json
（保存仍由界面上的「保存数据」/「存为默认」负责，见 SKILL §21）。
"""
from __future__ import annotations

import csv
import math

from . import magnetic as mag


def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _num(v, nd=4):
    """普通数值：保留 nd 位小数；NaN/None → 空串（Excel 里留白，不造假数据）。"""
    if not _isnum(v):
        return ''
    return round(float(v), nd)


def _sci(v, digits=6):
    """小量（χ 量级 1e-7）：保留 6 位有效数字，以浮点写进单元格。"""
    if not _isnum(v):
        return ''
    return float('%.*e' % (digits - 1, v))


#: data 里的保留键（不是样品）；其余「值是 dict 且带 m_zero/m_field」的都是样品
RESERVED_KEYS = ('temperature_C', 'tube', 'mohr_salt')


def sample_rows(data):
    """→ [(项目, 类别, m_zero, m_field)]，空管/标样在前、样品按数据原序。

    行数**不写死**：样品管里装了什么都按 data 的实际键走，
    三个标准样品之外还有别的样品也照样进表、照样能回读。
    """
    out = []
    tube = data.get('tube') or {}
    out.append(('空管', '空管', tube.get('m_zero'), tube.get('m_field')))
    mohr = data.get('mohr_salt') or {}
    out.append(('莫尔盐', '标样', mohr.get('m_zero'), mohr.get('m_field')))
    for key, val in data.items():
        if key in RESERVED_KEYS or not isinstance(val, dict):
            continue
        if 'm_zero' not in val and 'm_field' not in val:
            continue
        out.append((key, '样品', val.get('m_zero'), val.get('m_field')))
    return out


def _molar_text():
    """内核常数表（摩尔质量档位），写进说明表供人核对出处。"""
    known = ['%s %g' % (name, mag.MOLAR_MASS[name])
             for name in ('莫尔盐', '硫酸铜', '亚铁氰化钾')
             if mag.MOLAR_MASS.get(name)]
    return (' / '.join(known) +
            '（g·mol⁻¹，出处 pcal/magnetic.py MOLAR_MASS）；'
            '未知样需人工给定，内核默认 0 → 不算 χ_m')


# ---------------------------------------------------------------- 表结构
def _sheet_info(data, cfg, an):
    import datetime
    rows = [['实验', '磁化率的测定'],
            ['姓名', cfg.get('student_name') or ''],
            ['学号', cfg.get('student_id') or ''],
            ['组别 / 组号', '%s / %s' % (cfg.get('group') or '',
                                        cfg.get('group_no') or '')],
            ['实验日期', cfg.get('date') or ''],
            ['室温 /℃', _num(cfg.get('room_temp'), 2)],
            ['大气压强 /kPa', _num(cfg.get('pressure'), 2)],
            ['实验温度 T /℃', _num(data.get('temperature_C'), 2)],
            ['莫尔盐比磁化率 χ_标 /(m³·kg⁻¹)', _sci((an or {}).get('chi_std'))],
            ['磁化率公式', 'χ_标 = 9500×10⁻⁹×4π/(T+1)；'
                          'χ_样 = χ_标·m_标·(Δm_样−Δm_空)/((Δm_标−Δm_空)·m_样)'],
            ['摩尔质量 /(g·mol⁻¹)', _molar_text()],
            ['口径说明', '表内 Δm、χ、χ_m、μ、n 均为换算值（结果表仅供参考），'
                        '回读只取原始称量 m₀/m_H 与实验温度，其余由计算内核重算'],
            ['导出时间', datetime.datetime.now().strftime('%Y-%m-%d %H:%M')]]
    return '说明', ['项目', '值'], rows


def _sheet_readings(data):
    headers = ['项目', '类别', 'm0 无磁场 /g', 'mH 有磁场 /g']
    rows = [[label, kind, _num(m0, 4), _num(mh, 4)]
            for label, kind, m0, mh in sample_rows(data)]
    return '称量读数', headers, rows


def _sheet_result(data, cfg, an):
    """结果表：全部是换算值，**回读时不采用**（口径 3），供人工核对。"""
    headers = ['项目', 'M /(g·mol⁻¹)', '净质量 /g', 'Δm 扣空管 /g',
               'χ /(m³·kg⁻¹)', 'χ_m /(m³·mol⁻¹)', 'μ /μ_B', 'n']
    rows = []
    for row in (an or {}).get('table') or []:
        name = row.get('name')
        is_tube = name == '空管'
        M = mag.MOLAR_MASS.get(name, '') if not is_tube else ''
        if M == 0:                       # 未知样：内核没有档位，留白而不是印 0
            M = ''
        rows.append([
            name,
            _num(M, 2),
            '' if is_tube else _num(row.get('m_sample', row.get('m_net')), 4),
            _num(row.get('delta_m_corrected', row.get('delta_m')), 4),
            '' if is_tube or name == '莫尔盐' else _sci(row.get('chi_mass')),
            '' if is_tube or name == '莫尔盐' else _sci(row.get('chi_m')),
            '' if is_tube or name == '莫尔盐' else _num(row.get('mu'), 3),
            '' if is_tube or name == '莫尔盐' else _num(row.get('n'), 2),
        ])
    return '结果', headers, rows


def tables(data, cfg=None, an=None):
    """→ [(sheet 名, 表头, 行)]，顺序即工作表顺序。"""
    data = data or {}
    cfg = cfg or {}
    return [_sheet_info(data, cfg, an), _sheet_readings(data),
            _sheet_result(data, cfg, an)]


# ---------------------------------------------------------------- 写文件
def _style_sheet(ws, headers):
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    thin = Side(style='thin', color='D0D5DD')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill('solid', fgColor='F2F4F7')
    for j, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=j)
        cell.font = Font(bold=True, size=10.5)
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal='center', vertical='center',
                                   wrap_text=True)
        cell.border = border
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row,
                            max_col=len(headers)):
        for cell in row:
            cell.alignment = Alignment(horizontal='center', vertical='center')
            cell.border = border
    for j, h in enumerate(headers, start=1):
        width = max(9, min(26, len(str(h)) * 2.2))
        ws.column_dimensions[ws.cell(row=1, column=j).column_letter].width = width
    ws.freeze_panes = 'A2'
    ws.row_dimensions[1].height = 30


def write_xlsx(path, data, cfg=None, an=None):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for name, headers, rows in tables(data, cfg, an):
        ws = wb.create_sheet(title=name[:31])
        ws.append(headers)
        for r in rows:
            ws.append(r)
        _style_sheet(ws, headers)
        if name == '结果':                     # χ 用科学计数显示
            for row in ws.iter_rows(min_row=2, max_col=len(headers)):
                for col in (5, 6):
                    cell = row[col - 1]
                    if isinstance(cell.value, float) and abs(cell.value) < 1e-4:
                        cell.number_format = '0.000E+00'
        elif name == '说明':
            ws.column_dimensions['A'].width = 24
            ws.column_dimensions['B'].width = 58
    wb.save(path)
    return path


CSV_BASE = ['项目', '类别', 'm0 无磁场 /g', 'mH 有磁场 /g', 'T /℃']


def write_csv(path, data, cfg=None):
    """单张长表：第一行是「实验温度」条件行，其余是原始称量读数。

    封面字段（姓名/学号/室温/压强）不进 csv——回读时沿用当前值，
    importdata 会按口径给出 warning。
    """
    data = data or {}
    with open(path, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(CSV_BASE)
        w.writerow(['实验温度', '条件', '', '', _num(data.get('temperature_C'), 2)])
        for label, kind, m0, mh in sample_rows(data):
            w.writerow([label, kind, _num(m0, 4), _num(mh, 4), ''])
    return path


def write(path, data, cfg=None, fmt='xlsx', an=None):
    fmt = (fmt or 'xlsx').lower()
    if fmt == 'csv':
        return write_csv(path, data, cfg)
    return write_xlsx(path, data, cfg, an)


def suggest_path(out_dir, stem, fmt='xlsx'):
    import os
    os.makedirs(out_dir, exist_ok=True)
    return os.path.join(out_dir, '%s-数据.%s' % (stem, 'csv' if fmt == 'csv' else 'xlsx'))
