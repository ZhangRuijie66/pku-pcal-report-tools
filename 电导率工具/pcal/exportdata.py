# -*- coding: utf-8 -*-
"""把电导率的读数与结果导出成 xlsx / csv 数据表（与 importdata.py 成对）。

xlsx：多工作表 —— 说明 / 基础数据 / 测量数据 / 组合式 / 结果；
csv ：单张长表（区块 / 项目 / 序号 / 浓度 / κ / 值 / 单位），
      「区块」列区分原来的工作表，回读时按区块分流。

导出只读，**不回写** ``<数据目录>/电导率数据.json``，也不碰 settings.json
（落盘仍由 /api/data 负责，与表面吸附工具 v1.3.8 的口径一致）。

导出表覆盖 电导率数据.json 里**全部可回读字段**（表面吸附当年就是导出
说明表漏了三行，回读后这些项静默沿用旧值——用逐字段断言的往返测试钉死）：

  · config：姓名 / 学号 / 组别 / 组号 / 实验日期 / 室温 / 大气压强（说明表）；
  · data  ：temp_c、kcl_label_uS、kcl_theory_uS、cell_constant_label、
            cell_constant、kcl_after_uS、kappa_w_uS、compensation（基础数据表），
            solutions（测量数据表，全部物种 × 全部瓶号），
            combo（组合式表）。

刻意**不进表**的东西：
  · ``data_dir`` / ``shared_path`` / ``shared_index`` —— 本机路径与指针，
    换台电脑就是错的；共享数据（/api/shared）是**外部数据**，
    组内统计不随表流出、也不能被表悄悄带回来。
  · 「结果」表里的 Λm∞ / K° / 拟合参数 —— 全部是**换算值**，仅供核对；
    回读端一概不读，κ 与 c 交给内核重新换算，防止不确定度被舍入误差污染
    （「换算值不当实测」口径）。

读数纪律：solutions 的 conc / kappa **按原始值原样写**（字符串保留末位 0，
数字保持数字），不做 float→字符串的信息丢失，也不做字符串→float 的降级。
"""
from __future__ import annotations

import csv
import datetime
import math
import os

from . import conduct

#: 基础数据表：(项目显示名, 数据键, 单位)。项目名在「 /单位」之前的部分
#: 就是回读端的匹配键（importdata 从这里生成 BASE_KEYS，单一事实来源，
#: 杜绝「导出改了行名、回读认不出」的漂移）。
SCALAR_ROWS = (
    ('实验温度 /℃', 'temp_c', '℃'),
    ('KCl 标注读数 /μS·cm⁻¹', 'kcl_label_uS', 'μS·cm⁻¹'),
    ('KCl 标准值 /μS·cm⁻¹', 'kcl_theory_uS', 'μS·cm⁻¹'),
    ('标注电导池常数 /cm⁻¹', 'cell_constant_label', 'cm⁻¹'),
    ('标定后电导池常数 /cm⁻¹', 'cell_constant', 'cm⁻¹'),
    ('标定后 KCl 读数 /μS·cm⁻¹', 'kcl_after_uS', 'μS·cm⁻¹'),
    ('去离子水 κw /μS·cm⁻¹', 'kappa_w_uS', 'μS·cm⁻¹'),
    ('温度补偿系数 /(%·℃⁻¹)', 'compensation', '%·℃⁻¹'),
)

#: 说明表的封面行：(项目显示名, config 键)；组别/组号合成一行单独处理。
INFO_TEXT_ROWS = (
    ('姓名', 'student_name'),
    ('学号', 'student_id'),
    ('实验日期', 'date'),
)
INFO_NUM_ROWS = (
    ('室温 /℃', 'room_temp'),
    ('大气压强 /kPa', 'pressure'),
)

GROUP_ROW_LABEL = '组别 / 组号'

#: csv 长表的区块名（回读端 importdata 用同样的常量分流）
SEC_INFO = '说明'
SEC_BASE = '基础数据'
SEC_SOL = '测量数据'
SEC_COMBO = '组合式'


def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)


def _num(v, nd=6):
    """普通数值：保留 nd 位小数；NaN/None → 空串（不造假数据）。"""
    if not _isnum(v):
        return ''
    return round(float(v), nd)


def _sci(v, digits=6):
    """小量（K° 量级 1e-5）：保留 6 位有效数字，以浮点写进单元格。"""
    if not _isnum(v):
        return ''
    return float('%.*e' % (digits - 1, v))


def _cell(v):
    """原始读数（字符串或数字）→ 单元格：字符串原样传递（保留末位有效位），
    数字保持数字，None → 空串。"""
    if v is None:
        return ''
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, bool):
        return int(v)
    if _isnum(v):
        f = float(v)
        return int(f) if f == int(f) and abs(f) < 1e15 else f
    return str(v)


def species_order(data):
    """数据里出现过的物种：默认顺序在前，旧物种（NaNO₃/HNO₃ 等）在后。"""
    sols = (data or {}).get('solutions') or {}
    head = [k for k in conduct.SPECIES_ORDER if k in sols]
    rest = sorted(k for k in sols if k not in conduct.SPECIES_ORDER)
    return head + rest


def _label(key):
    return conduct.SPECIES_LABEL.get(key, key)


# ---------------------------------------------------------------- 各表
def info_rows(cfg):
    """说明表的数据行（不含表头），xlsx 与 csv 共用。"""
    cfg = cfg or {}
    rows = [['实验', '电解质溶液电导率的测定']]
    for label, key in INFO_TEXT_ROWS:
        rows.append([label, str(cfg.get(key) or '')])
    rows.append([GROUP_ROW_LABEL, '%s / %s' % (cfg.get('group') or '',
                                               cfg.get('group_no') or '')])
    for label, key in INFO_NUM_ROWS:
        rows.append([label, _num(cfg.get(key), 3)])
    rows.append(['读数口径', 'κ 与 c 按原始读数原样保存（字符串保留末位），'
                 '回读后由内核重新换算 κ校 / Λm / 拟合；「结果」表为推算值，'
                 '仅供核对，不参与回读'])
    rows.append(['共享数据', '全组共享表与组内统计不进本表（外部数据）；'
                 '回读不会改动本机数据目录与共享表路径'])
    rows.append(['导出时间', datetime.datetime.now().strftime('%Y-%m-%d %H:%M')])
    return rows


def base_rows(data):
    """基础数据表的数据行：(项目, 值, 单位)，覆盖全部标量字段。"""
    data = data or {}
    return [[label, _cell(data.get(key)), unit]
            for label, key, unit in SCALAR_ROWS]


def solution_rows(data):
    """测量数据表的数据行：(物种, 瓶号, conc, kappa)，按原始值原样写。"""
    rows = []
    for key in species_order(data):
        sol = (data.get('solutions') or {}).get(key) or {}
        conc = list(sol.get('conc') or [])
        kappa = list(sol.get('kappa') or [])
        for i in range(max(len(conc), len(kappa))):
            rows.append([_label(key), i + 1,
                         _cell(conc[i] if i < len(conc) else ''),
                         _cell(kappa[i] if i < len(kappa) else '')])
    return rows


def combo_rows(data):
    """组合式表的数据行：(角色, 物种, 序号)。"""
    combo = (data or {}).get('combo')
    if not isinstance(combo, dict):
        combo = conduct.DEFAULT_COMBO
    rows = []
    for role, label in (('add', '加项'), ('sub', '减项')):
        for i, sp in enumerate(combo.get(role) or []):
            rows.append([label, _label(sp), i + 1])
    return rows


def _sheet_info(cfg):
    return '说明', ['项目', '值'], info_rows(cfg)


def _sheet_base(data):
    return '基础数据', ['项目', '值', '单位'], base_rows(data)


def _sheet_solutions(data):
    headers = ['物种', '瓶号', '浓度 c / (mol·m⁻³)', 'κ / (S·m⁻¹)']
    return '测量数据', headers, solution_rows(data)


def _sheet_combo(data):
    return '组合式', ['角色', '物种', '序号'], combo_rows(data)


def _sheet_result(data, an):
    headers = ['项目', '值', 'σ', 'r', '点数', '说明']
    rows = []
    if an is None or not getattr(an, 'fits', None):
        rows.append(['（本次导出时计算未完成，结果表仅留占位；'
                     '回读不使用本表）', '', '', '', '', ''])
    for key in conduct.STRONG_SPECIES:
        f = (getattr(an, 'fits', None) or {}).get(key)
        if not f:
            continue
        rows.append(['%s Λm∞ / (S·m²·mol⁻¹)' % _label(key),
                     _num(f.get('lam_inf')), _num(f.get('sigma_inf')),
                     _num(f.get('r'), 5), f.get('n', ''),
                     'Kohlrausch 拟合 Λm = Λm∞ − B√c 的截距'])
    esa = getattr(an, 'esa', None) or {}
    if _isnum(esa.get('lam_inf')):
        combo = esa.get('combo') or (data or {}).get('combo') or {}
        rows.append(['Λm∞(HAc) / (S·m²·mol⁻¹)',
                     _num(esa.get('lam_inf')), _num(esa.get('sigma')),
                     '', '', '离子独立运动定律：%s − %s'
                     % (' + '.join(_label(k) for k in combo.get('add') or []),
                        ' + '.join(_label(k) for k in combo.get('sub') or []))])
    km = getattr(an, 'kmean', None)
    if km:
        rows.append(['K°（求平均法）', _sci(km.get('mean')),
                     _sci(km.get('sigma')), '', km.get('n', ''),
                     '各瓶 K° 的平均（σ 取 within/between 较大者）'])
    kf = getattr(an, 'kfit', None)
    if kf:
        rows.append(['K°（拟合直线法）', _sci(kf.get('K')),
                     _sci(kf.get('sigma_K')), _num(kf.get('r'), 5),
                     kf.get('n', ''), '斜率式 K° = k / Λm∞²'])
    return '结果', headers, rows


def tables(data, cfg, an=None):
    """→ [(sheet 名, 表头, 行)]，顺序即工作表顺序。"""
    return [_sheet_info(cfg), _sheet_base(data), _sheet_solutions(data),
            _sheet_combo(data), _sheet_result(data, an)]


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
        width = max(9, min(24, len(str(h)) * 1.9))
        ws.column_dimensions[ws.cell(row=1, column=j).column_letter].width = width
    ws.freeze_panes = 'A2'
    ws.row_dimensions[1].height = 30


def write_xlsx(path, data, cfg, an=None):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for name, headers, rows in tables(data, cfg, an):
        ws = wb.create_sheet(title=name[:31])
        ws.append(headers)
        for r in rows:
            ws.append(r)
        _style_sheet(ws, headers)
        if name == '结果':                       # K°/Λm∞ 小量用科学计数显示
            for row in ws.iter_rows(min_row=2, max_row=ws.max_row,
                                    max_col=len(headers)):
                for col in (2, 3):
                    cell = row[col - 1]
                    if isinstance(cell.value, float) and \
                            0 < abs(cell.value) < 1e-3:
                        cell.number_format = '0.000E+00'
        elif name in ('说明', '基础数据', '组合式'):
            ws.column_dimensions['A'].width = 24
            ws.column_dimensions['B'].width = 30
        elif name == '测量数据':
            ws.column_dimensions['A'].width = 12
    wb.save(path)
    return path


CSV_HEAD = ['区块', '项目', '序号', '浓度 c / (mol·m⁻³)', 'κ / (S·m⁻¹)',
            '值', '单位']


def write_csv(path, data, cfg):
    """单张长表：说明/基础数据/测量数据/组合式 四个区块拼在一起，
    「区块」列就是原工作表名，回读端按它分流（csv 与 xlsx 同样可完整回读）。
    结果表（换算值）不进 csv。"""
    with open(path, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(CSV_HEAD)
        for r in info_rows(cfg):
            w.writerow([SEC_INFO, r[0], '', '', '', r[1], ''])
        for r in base_rows(data):
            w.writerow([SEC_BASE, r[0], '', '', '', r[1], r[2]])
        for r in solution_rows(data):
            w.writerow([SEC_SOL, r[0], r[1], r[2], r[3], '', ''])
        for r in combo_rows(data):
            w.writerow([SEC_COMBO, r[0], r[2], '', '', r[1], ''])
    return path


def write(data, cfg, path, fmt='xlsx', an=None):
    fmt = (fmt or 'xlsx').lower()
    if fmt == 'csv':
        return write_csv(path, data, cfg)
    return write_xlsx(path, data, cfg, an)


def suggest_path(out_dir, stem, fmt='xlsx'):
    os.makedirs(out_dir, exist_ok=True)
    return os.path.join(out_dir, '%s-数据.%s'
                        % (stem, 'csv' if fmt == 'csv' else 'xlsx'))
