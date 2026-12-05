# -*- coding: utf-8 -*-
"""把磁化率的原始读数导出成 xlsx / csv 数据表（讲义表 1 口径）。

xlsx：说明 / 表1 / 结果 三张工作表。
csv ：单张宽表，一行一组，6 个电流的 m 与 B₀ 平铺。

导出只读：不回写 磁化率数据.json，也不写 settings.json。
回读由 importdata 负责，只取原始 m/B 与实验温度，换算值一律重算。
"""
from __future__ import annotations

import csv
import datetime
import math

from . import magnetic as mag

CUR_LABELS = ('0 A', '3.00 A', '4.00 A', '4.00 A↓', '3.00 A↓', '0 A↓')


def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _num(v, nd=4):
    if not _isnum(v):
        return ''
    return round(float(v), nd)


def _sci(v, digits=6):
    if not _isnum(v):
        return ''
    return float('%.*e' % (digits - 1, v))


def _label(row):
    s = row['name']
    if row.get('height_cm') is not None:
        s += ' %g cm' % row['height_cm']
    if row['name'] == '未知样':
        s += '（%d）' % row.get('run', 1)
    return s


# ---------------------------------------------------------------- 表结构
def _sheet_info(data, cfg, an):
    rows = [['实验', '磁化率的测定'],
            ['姓名', cfg.get('student_name') or ''],
            ['学号', cfg.get('student_id') or ''],
            ['组别', cfg.get('group') or ''],
            ['组号', cfg.get('group_no') or ''],
            ['实验日期', cfg.get('date') or ''],
            ['室温 /℃', _num(cfg.get('room_temp'), 2)],
            ['大气压强 /kPa', _num(cfg.get('pressure'), 2)],
            ['实验温度 T /℃', _num((an or {}).get('temperature_C'), 2)],
            ['莫尔盐比磁化率 χ_标 /(m³·kg⁻¹)', _sci((an or {}).get('chi_std'))],
            ['磁化率公式', 'χ_标 = 9500×10⁻⁹×4π/(T+1)；'
                          'χ_样 = χ_标·m′_标·(Δm_样−Δm_空)/((Δm_标−Δm_空)·m′_样)'],
            ['口径说明', '计算只取上行支 3.00 A 与 4.00 A；下行支仅记录。'
                        '回读只取原始 m/B₀ 与实验温度，其余由计算内核重算'],
            ['导出时间', datetime.datetime.now().strftime('%Y-%m-%d %H:%M')]]
    return '说明', ['项目', '值'], rows


def _sheet_table1(data):
    headers = (['组别', '高度 /cm', '平行'] +
               ['m(%s) /g' % c for c in CUR_LABELS] +
               ['B0(%s) /mT' % c for c in CUR_LABELS])
    rows = []
    for r in mag.normalize(data)['rows']:
        rows.append([r['name'],
                     '' if r.get('height_cm') is None else r['height_cm'],
                     r.get('run', 1)] +
                    [_num(v) for v in r['m']] +
                    [_num(v, 1) for v in r['B']])
    return '表1', headers, rows


def _sheet_result(data, an):
    headers = ['组别', 'm′ /g', 'Δm(3.00 A) /g', 'Δm(4.00 A) /g',
               'χ(3.00 A)', 'χ(4.00 A)', 'χ_m(3.00 A)', 'χ_m(4.00 A)',
               'μ(3.00 A)', 'n(3.00 A)']
    rows = []
    for r in (an or {}).get('rows') or []:
        rows.append([
            _label(r), _num(r.get('m_net')),
            _num((r.get('delta') or {}).get(3.0)),
            _num((r.get('delta') or {}).get(4.0)),
            _sci((r.get('chi_mass') or {}).get(3.0)),
            _sci((r.get('chi_mass') or {}).get(4.0)),
            _sci((r.get('chi_m') or {}).get(3.0)),
            _sci((r.get('chi_m') or {}).get(4.0)),
            _num((r.get('mu') or {}).get(3.0), 3),
            _num((r.get('n') or {}).get(3.0), 2),
        ])
    return '结果', headers, rows


def tables(data, cfg=None, an=None):
    data = data or {}
    cfg = cfg or {}
    return [_sheet_info(data, cfg, an), _sheet_table1(data),
            _sheet_result(data, an)]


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
        if name == '说明':
            ws.column_dimensions['A'].width = 24
            ws.column_dimensions['B'].width = 62
    wb.save(path)
    return path


def write_csv(path, data, cfg=None):
    _, headers, rows = _sheet_table1(data)
    temp = _num(mag.normalize(data).get('temperature_C'), 2)
    with open(path, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(headers + ['T /℃'])
        for r in rows:
            w.writerow(r + [temp])
    return path


def write(path, data, cfg=None, fmt='xlsx', an=None):
    fmt = (fmt or 'xlsx').lower()
    if fmt == 'csv':
        return write_csv(path, data, cfg)
    return write_xlsx(path, data, cfg, an)


def suggest_path(out_dir, stem, fmt='xlsx'):
    import os
    os.makedirs(out_dir, exist_ok=True)
    return os.path.join(out_dir, '%s-数据.%s'
                        % (stem, 'csv' if fmt == 'csv' else 'xlsx'))
