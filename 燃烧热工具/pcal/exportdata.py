# -*- coding: utf-8 -*-
"""把燃烧热的数据与计算结果导出成 xlsx / csv 数据表。

xlsx：多工作表——说明 / 轮次 / 温度时间数据 / 结果；
csv ：同一个工作簿摊成**分段长表**（``【说明】``/``【轮次】``/
``【温度时间数据】``/``【结果】`` 四个小节，空行分隔）。燃烧热每轮的
温度-时间读数有几百上千行、轮数也不固定，没法像别的实验那样压成一行，
所以 csv 也保留完整读数（与 xlsx 等价，回读后结果逐位一致）。

导出只读，不回写任何数据文件 / settings；报告导出才会落盘（见 server）。

精度口径：轮次表的参数列与温度时间数据全部按**原始浮点**写
（xlsx 直接写 float，csv 用 repr），保证「导出 → 回读 → 重算」逐位一致；
只有「结果」表（纯给人看的派生量）做了舍入。
"""
from __future__ import annotations

import csv
import math
import os

#: 课程软件 csv 头里、分析会用的参数键（导出/回读共用同一套规范名）
PARAM_KEYS = ('room_temperature(K)', 'water_volume(mL)', 'cotton_mass(g)',
              'combustible_mass(g)', 'Nickel_before_mass(g)',
              'Nickel_after_mass(g)')

ROLE_TEXT = {'standard': '标准物质（苯甲酸）', 'sample': '待测样品'}

POINT_TEXT = {
    'software': 'software（与课程软件一致）',
    'rise': 'rise（升温段法）',
    'anchor': 'anchor（平台锚点法）',
}


def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _num(v, nd=4):
    """派生量：保留 nd 位小数；NaN/None → 空串（不造假数据）。"""
    if not _isnum(v):
        return ''
    return round(float(v), nd)


def _raw(v):
    """实测值/参数：保留全精度浮点原样写（回读要逐位一致）。"""
    if v is None or isinstance(v, bool) or not _isnum(v):
        return ''
    return float(v)


def _bool_txt(v):
    return '是' if v else '否'


def _substance_cell(key):
    from .analysis import SUBSTANCES
    sub = SUBSTANCES.get(key) or {}
    label = sub.get('label')
    return '%s [%s]' % (label, key) if label and label != key else (key or '')


def _round_key(rounds_cfg, i, r):
    """与 server.load_rounds 完全同款的 datasets 键推导。"""
    return r.get('file') or ('round%d' % i)


# ---------------------------------------------------------------- 各表
def _sheet_info(base):
    cfg = base or {}
    rows = [
        ['实验', '燃烧热的测定'],
        ['姓名', cfg.get('student_name') or ''],
        ['学号', cfg.get('student_id') or ''],
        ['组别 / 组号', '%s / %s' % (cfg.get('group') or '',
                                     cfg.get('group_no') or '')],
        ['实验日期', cfg.get('date') or ''],
        ['大气压强 /kPa', _raw(cfg.get('pressure_kPa'))],
        ['内筒水体积 /mL', _raw(cfg.get('water_volume_mL'))],
        ['界面室温 /°C', _raw(cfg.get('temperature_C'))],
        ['全部轮次统一室温', _bool_txt(cfg.get('force_temperature'))],
        ['水密度 /(g·mL⁻¹)', _raw(cfg.get('water_density'))],
        ['水比热 /(J·g⁻¹·K⁻¹)', _raw(cfg.get('water_capacity'))],
        ['棉线燃烧热 /(J·g⁻¹)', _raw(cfg.get('cotton_heat'))],
        ['镍丝燃烧热 /(J·g⁻¹)', _raw(cfg.get('nickel_heat'))],
        ['苯甲酸恒压燃烧焓 /(kJ·mol⁻¹)', _raw(cfg.get('benzoic_enthalpy'))],
        ['天平允差 /g', _raw(cfg.get('e_balance'))],
        ['温差仪允差 /K', _raw(cfg.get('e_temperature'))],
        ['自动寻点方式', POINT_TEXT.get(cfg.get('point_prefer'),
                                    cfg.get('point_prefer') or '')],
        ['自动寻点阈值 σ', _raw(cfg.get('std_limit'))],
        ['', '—— 以下供人工核对，回读时忽略 ——'],
        ['常数出处·镍丝', '讲义给定 −3243 J·g⁻¹（按点燃前后消耗质量计，本实验用镍丝）'],
        ['常数出处·棉线', '讲义给定 −16736 J·g⁻¹（按燃烧掉的棉线质量计）'],
        ['常数出处·铁丝', '讲义给定 −6694 J·g⁻¹（本实验未用铁丝，仅作对照，不参与计算）'],
        ['常数出处·苯甲酸', '恒压燃烧焓默认 −3228.2 kJ·mol⁻¹（课程软件口径）；'
                       '恒容 q_V = (ΔH·1000 + 0.5·R·T)/M，M = 122.123 g·mol⁻¹'],
        ['回读口径', '「结果」表全部是派生量（雷诺校正 ΔT、W、Q_V 等），'
                  '回读时只作对照、一律由内核按原始读数与配置重新计算'],
        ['导出时间', __import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')],
    ]
    return '说明', ['项目', '值'], rows


def _sheet_rounds(base, datasets, an):
    headers = ['轮次序号', '轮次名称', '角色', '主成分', '参与计算', '数据点数',
               '棉线质量 /g', '可燃物质量 /g', '镍丝燃前 /g', '镍丝燃后 /g',
               '文件室温 /K', '内筒水体积 /mL',
               'Start1', 'End1', 'Start2', 'End2', '取点方式',
               '样品质量覆盖 /g', '备注']
    items = {it['index']: it for it in (an.rounds if an else [])}
    rows = []
    for i, r in enumerate((base or {}).get('rounds') or []):
        idx = r.get('index') or (i + 1)
        d = (datasets or {}).get(_round_key(base.get('rounds') or [], i, r))
        merged = dict(d.params if d is not None else {})
        merged.update(r.get('params') or {})
        it = items.get(idx)
        pts = (it or r).get('points') or [None, None, None, None]
        if it is not None and not it.get('is_auto'):
            mode = '手动'
        elif it is not None:
            mode = '自动'
        else:
            mode = '手动' if r.get('points') else '自动'
        pts4 = ([int(p) for p in pts[:4]]
                if pts and len(pts) >= 4 and all(p is not None for p in pts[:4])
                else ['', '', '', ''])
        rows.append([
            idx, r.get('name') or ('第%d轮' % idx),
            ROLE_TEXT.get(r.get('role'), r.get('role') or '待测样品'),
            _substance_cell(r.get('substance') or 'sucrose'),
            _bool_txt(r.get('enabled', True)),
            int(len(d.t)) if d is not None else '',
            _raw(merged.get('cotton_mass(g)')),
            _raw(merged.get('combustible_mass(g)')),
            _raw(merged.get('Nickel_before_mass(g)')),
            _raw(merged.get('Nickel_after_mass(g)')),
            _raw(merged.get('room_temperature(K)')),
            _raw(merged.get('water_volume(mL)')),
            *pts4,
            mode,
            _raw(r.get('sample_mass')),
            r.get('note') or '',
        ])
    return '轮次', headers, rows


def _sheet_series(base, datasets):
    headers = ['轮次序号', '轮次名称', '序号', 't /s', 'ΔT /K']
    rows = []
    for i, r in enumerate((base or {}).get('rounds') or []):
        d = (datasets or {}).get(_round_key(base.get('rounds') or [], i, r))
        if d is None:
            continue
        idx = r.get('index') or (i + 1)
        name = r.get('name') or ('第%d轮' % idx)
        for j, (t, y) in enumerate(zip(d.t, d.y)):
            rows.append([idx, name, j, float(t), float(y)])
    return '温度时间数据', headers, rows


def _sheet_result(an):
    headers = ['轮次序号', '轮次名称', '角色', 'ΔT_校正 /K', 'Σq_V /J',
               'Q(棉线) /J', 'Q(镍丝) /J', 'D·Cw /(J·K⁻¹)', '样品质量 /g',
               'Q_V /(J·g⁻¹)', 'σ(Q_V) /(J·g⁻¹)',
               'W /(J·K⁻¹)', 'σ(W) /(J·K⁻¹)']
    rows = []
    for it in (an.rounds if an else []):
        rows.append([
            it['index'], it['name'],
            ROLE_TEXT.get(it['role'], it['role']),
            _num(it['dT'], 5), _num(it['sum_q'], 3),
            _num(it['Q_cotton'], 3), _num(it['Q_nickel'], 3),
            _num(it['D_Cw'], 1), _num(it['sample_mass'], 5),
            _num(it.get('Qv_per_gram'), 2), _num(it.get('sigma_Qv_per_gram'), 2),
            _num(it.get('W'), 2), _num(it.get('sigma_W'), 2),
        ])
    note = ['说明', '本表全部为派生量（雷诺校正后的 ΔT、标定的 W、燃烧热结果等），'
            '仅供人工核对；回读时不采用，由内核按「轮次」「温度时间数据」两表重新计算。',
            '', '', '', '', '', '', '', '', '', '', '']
    rows.append([])
    rows.append(note)
    return '结果', headers, rows


def tables(base, datasets, an):
    """→ [(sheet 名, 表头, 行)]，顺序即工作表顺序。"""
    return [_sheet_info(base), _sheet_rounds(base, datasets, an),
            _sheet_series(base, datasets), _sheet_result(an)]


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
        width = max(9, min(22, len(str(h)) * 1.9))
        ws.column_dimensions[ws.cell(row=1, column=j).column_letter].width = width
    ws.freeze_panes = 'A2'
    ws.row_dimensions[1].height = 30


def write_xlsx(path, base, datasets, an):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for name, headers, rows in tables(base, datasets, an):
        ws = wb.create_sheet(title=name[:31])
        ws.append(headers)
        for r in rows:
            ws.append(r)
        _style_sheet(ws, headers)
        if name == '说明':
            ws.column_dimensions['A'].width = 24
            ws.column_dimensions['B'].width = 52
        elif name == '温度时间数据':
            # 读数动辄上千行：只给表头上样式，正文去掉逐格边框（文件小、开得快）
            for row in ws.iter_rows(min_row=2, max_col=len(headers)):
                for cell in row:
                    cell.border = None
    wb.save(path)
    return path


SECTION_MARK = '【%s】'


def write_csv(path, base, datasets, an):
    """分段长表：每个工作节以 ``【节名】`` 标记行开头，空行分隔。

    与 xlsx 含同样的信息（完整原始读数），回读后结果逐位一致；
    这一点与表面吸附的 csv（只留均值）不同——燃烧热每轮是一条时间序列，
    平均值没有意义，也不能丢点。
    """
    with open(path, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        for name, headers, rows in tables(base, datasets, an):
            w.writerow([SECTION_MARK % name])
            w.writerow(headers)
            for r in rows:
                w.writerow(['' if v is None else v for v in r])
            w.writerow([])
    return path


def write(base, datasets, an, path, fmt):
    fmt = (fmt or 'xlsx').lower()
    if fmt == 'csv':
        return write_csv(path, base, datasets, an)
    return write_xlsx(path, base, datasets, an)


def suggest_path(out_dir, stem, fmt='xlsx'):
    os.makedirs(out_dir, exist_ok=True)
    return os.path.join(out_dir, '%s-数据.%s' % (stem, 'csv' if fmt == 'csv' else 'xlsx'))
