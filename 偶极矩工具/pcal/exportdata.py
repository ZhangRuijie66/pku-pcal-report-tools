# -*- coding: utf-8 -*-
"""把偶极矩的分析结果导出成 xlsx / csv 数据表。

xlsx：多工作表——说明 / 溶液数据 / 结果；
      说明 = 封面 + 处理参数 + 全部原始实测（温度、C′空、环己烷、正丁醇、比重瓶）
      + 常数出处；溶液数据 = 每组溶液的称量「正丁醇质量 / 第二项称量」
      （第二列标题跟着 mass_mode 走：'total' 写「溶液总质量」、
      'cyclohexane' 写「环己烷质量」，回读端据此还原 mass_mode）、
      平行电容读数 C′样1…C′样n、
      平行密度读数 ρ₁…ρm（单次读数只写一列 ρ；x、ε 两列是换算值，只作展示）；
      结果 = 拟合与最终量。
      电容与密度都是**平行读数数组**（2026-12-09 口径：都测两次），
      列数按数据里的实际读数个数排，回读端按表头数字还原成长度相同的列表。
csv ：单张长表（记录类型 / 项目 / 列 / 值）——说明表的每一行与溶液数据的
      每一个单元格各占一行。**与表面吸附的宽表 csv 不同**：偶极矩的可回读字段
      分散在「称量行 + 平行读数 + 若干标量读数」三类载体里，宽表放不下标量，
      摊成长表后 csv 也能**无遗漏地整表回读**（平行读数照样保留）。

导出只读，不回写 data/偶极矩数据.json（保存由 /api/data 负责，与表面吸附同口径）。
表的读回见 importdata.py——两边成对维护，列名改了那边要跟着改。

⚠ dipole.analyze() 的返回里**不带原始平行读数列表**（只有均值）也不带 config，
所以 tables(an) 前要先 exportdata.attach(an, data, cfg) 把两者挂上去；
没挂时 _inputs() 会退回用分析结果里的均值凑一份（每点只剩 1 个读数）。
"""
from __future__ import annotations

import csv
import datetime
import math
import os

from . import dipole

#: 说明表里「读数列表」用的分隔符（回读端 importdata 用同一个集合拆分）
SEP = ' / '


# ---------------------------------------------------------------- 数值格式
def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _num(v, nd=4):
    """普通数值：保留 nd 位小数；NaN/None → 空串（Excel 里留白，不造假数据）。

    nd 的选取原则：**不窄于示例/界面读数的小数位**，否则回读会丢尾数，
    「导出→回读→重算」就不能逐位一致（往返测试逐字段把关）。
    """
    if not _isnum(v):
        return ''
    return round(float(v), nd)


def _as_list(v):
    """读数列表的兜底：旧数据里的单个标量读数 → 长度 1 的列表；None → []。"""
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def _join(vals, nd=3):
    """平行读数列表 → '6.700 / 6.700'（说明表与 csv 共用；回读按分隔符拆回列表）。

    标量读数（旧数据/退化兜底）也吃：当成 1 个读数处理，绝不迭代裸数字。
    """
    if not isinstance(vals, (list, tuple)):
        vals = _as_list(vals)
    out = ['%.*f' % (nd, float(v)) for v in (vals or []) if _isnum(v)]
    return SEP.join(out)


# ---------------------------------------------------------------- 挂原始输入
def attach(an, data=None, config=None):
    """把界面数据与配置挂到分析结果上，交给 tables()。

    表面吸附的内核把原始读数和 config 都嵌在分析结果里；偶极矩不是，
    所以服务端导出前调本函数补上（见 server._export_data）。
    """
    out = dict(an or {})
    out['config'] = dict(config or {})
    out['inputs'] = data
    return out


def _inputs(an):
    """导出用的原始读数：优先 an['inputs']，缺了就从分析结果凑一份。"""
    inp = an.get('inputs')
    if isinstance(inp, dict) and inp:
        return inp
    sols = []
    for s in an.get('solutions') or []:
        ce = [s.get('c_empty')] if _isnum(s.get('c_empty')) else []
        sols.append({'m_butanol': _mass_pair(s, 'm_butanol', 'm1'),
                     'm_solvent': _mass_pair(s, 'm_solvent', 'm2'),
                     'c_empty': ce,
                     'c_sample': [s.get('c_mean')], 'rho': s.get('rho')})
    py = an.get('pycno') or {}
    cyc = [an.get('c_cyc')] if _isnum(an.get('c_cyc')) else []
    emp = [an.get('c_empty')] if _isnum(an.get('c_empty')) else []
    return {
        'T': an.get('T_c'),
        'cyclo': {'c_empty': emp, 'c_sample': cyc,
                  'rho': an.get('rho_cyc_measured')},
        'solutions': sols,
        'butanol': {'rho_de45': an.get('rhoB_de45'), 'n': an.get('n_d')},
        'pycno': {'m0': py.get('m0'), 'mw': py.get('mw'), 'mB': py.get('mB')},
    }


def _mass_pair(row, new_key, old_key):
    """溶液称量字段：新键（m_butanol/m_solvent）优先，旧键 m1/m2 兜底。

    与内核 dipole._pick 同口径：界面数据、旧草稿、旧分析结果都能导出。
    """
    row = row or {}
    v = row.get(new_key)
    return v if v is not None else row.get(old_key)


def _mass_of(raw, s, new_key, old_key):
    """导出单元格取值：原始输入 raw 优先，退回分析结果行 s（都吃新旧键）。"""
    v = _mass_pair(raw, new_key, old_key)
    return v if v is not None else _mass_pair(s, new_key, old_key)


def mass_mode_of(an):
    """第二项称量的口径：analyze 返回里已归一化，退回 config，再兜底 'total'。"""
    an = an or {}
    mode = an.get('mass_mode') or (an.get('config') or {}).get('mass_mode') \
        or 'total'
    return mode if mode in dipole.MASS_MODES else 'total'


# ---------------------------------------------------------------- 表结构
def _sheet_info(an):
    """说明：封面、处理参数（回读进 config）、原始实测（回读进 data）、常数出处。"""
    cfg = an.get('config') or {}
    inp = _inputs(an)
    mode = mass_mode_of(an)
    version = ('lite' if (an.get('report_version')
                          or cfg.get('report_version') or 'full') == 'lite'
               else 'full')
    cyc = inp.get('cyclo') or {}
    but = inp.get('butanol') or {}
    py = inp.get('pycno') or {}
    e = dipole.EPS_CYC_A - dipole.EPS_CYC_B * ((inp.get('T') or 0.0) + 273.15
                                               - dipole.EPS_CYC_T0)
    wc = ', '.join('%.4e' % c for c in dipole.WATER_RHO_COEF)
    rows = [
        ['实验', cfg.get('report_title') or '稀溶液法测定极性分子的偶极矩'],
        ['姓名', cfg.get('student_name') or ''],
        ['学号', cfg.get('student_id') or ''],
        ['组别 / 组号', '%s / %s' % (cfg.get('group') or '',
                                     cfg.get('group_no') or '')],
        ['实验日期', cfg.get('date') or ''],
        ['室温 /℃', _num(cfg.get('room_temp'), 2)],
        ['大气压强 /kPa', _num(cfg.get('pressure'), 2)],
        # ---- 处理参数（config）
        ['M₁（环己烷）/(g·mol⁻¹)',
         _num(cfg.get('M_cyclohexane', cfg.get('M1')), 5)],
        ['M₂（正丁醇）/(g·mol⁻¹)',
         _num(cfg.get('M_butanol', cfg.get('M2')), 5)],
        ['μ 文献值 /D', _num(cfg.get('lit_mu'), 4)],
        ['σ_n（假设）', _num(cfg.get('sigma_n'), 7)],
        ['σ_ρ₂（假设）/(g·cm⁻³)', _num(cfg.get('sigma_rho2'), 7)],
        ['电容误差假设 σ_C′ /pF', _num(cfg.get('sigma_c_check'), 6)],
        ['温度波动假设 σ_T /℃', _num(cfg.get('sigma_T_check'), 6)],
        ['原子极化度占比', _num(cfg.get('P_atom_frac'), 6)],
        # 口径类选项：溶液数据表头也带同样信息，两边必须一致（回读以表头优先）
        ['第二项称量口径（mass_mode）', '%s（%s）'
         % (dipole.MASS_MODE_LABEL[mode], mode)],
        ['报告版本（report_version）', '%s（%s）'
         % (dipole.REPORT_VERSION_LABEL[version], version)],
        # ---- 原始实测（data）：注意这些属于 data 不属于 config，
        #      放错边会被 server._coerce 的白名单丢掉、静默不生效。
        ['实验温度 T /℃', _num(inp.get('T'), 2)],
        ['环己烷 C′空 /pF',
         _join((cyc or {}).get('c_empty') or inp.get('c_empty'), 3)],
        ['环己烷 ρ /(g·cm⁻³)', _join((cyc or {}).get('rho'), 6)],
        ['环己烷 C′样 /pF', _join((cyc or {}).get('c_sample'), 3)],
        ['正丁醇 ρ(DE45) /(g·cm⁻³)', _join(but.get('rho_de45'), 6)],
        ['正丁醇 n_D', _num(but.get('n'), 5)],
        ['比重瓶 m₀（空瓶）/g', _num(py.get('m0'), 4)],
        ['比重瓶 m_w（瓶+水）/g', _join(py.get('mw'), 4)],
        ['比重瓶 m_B（瓶+正丁醇）/g', _num(py.get('mB'), 4)],
        # ---- 常数出处（只作说明，回读不认识也不报错）
        ['环己烷 ε_环 温度式', 'ε_环 = %.3f − %.4f·(T/K − %g)（手册线性式；'
         '本次 T 下 ε_环 = %.4f）' % (dipole.EPS_CYC_A, dipole.EPS_CYC_B,
                                      dipole.EPS_CYC_T0, e)],
        ['水的密度多项式（0~40 ℃, g·cm⁻³）',
         'ρ_w(t)/℃ 系数（常数项到 t⁵）：%s（内核 WATER_RHO_COEF，比重瓶用）' % wc],
        ['偶极矩换算常数', 'μ/D = %g·√[(P̄₂^∞ − R)·T/K]，P、R 以 m³·mol⁻¹ 计'
         '（内核 MU_CONST）' % dipole.MU_CONST],
        ['摩尔质量出处', 'M₁、M₂ 取手册值（处理参数里可改）'],
        ['μ 文献值出处', 'CRC Handbook，正丁醇 %.2f D（处理参数「μ 文献值」）'
         % (cfg.get('lit_mu') or dipole.LIT_MU)],
        ['导出时间', datetime.datetime.now().strftime('%Y-%m-%d %H:%M')]]
    return '说明', ['项目', '值'], rows


def _counts(an):
    """平行列数 (C′样, 密度, C′空)：**由数据的最大读数个数决定，一律不写死**。"""
    sols = _inputs(an).get('solutions') or []
    n_c = max([len(_as_list(s.get('c_sample'))) for s in sols] + [1])
    n_ce = max([len(_as_list(s.get('c_empty'))) for s in sols] + [1])
    n_rho = max([len(_as_list(s.get('rho'))) for s in sols] + [1])
    return n_c, n_rho, n_ce


def rho_headers(n):
    """ρ 列表头：1 个读数只有一列 `ρ /(g·cm⁻³)`（与旧版导出一致，向后兼容）；
    多个读数才带序号 `ρ₁…ρn`，回读端从表头下标数字还原列数（口径 1）。"""
    if n <= 1:
        return ['ρ /(g·cm⁻³)']
    return ['ρ%d /(g·cm⁻³)' % (k + 1) for k in range(n)]


def solvent_header(an):
    """溶液表第二列标题：**含义跟着 mass_mode 走**，回读端据此还原口径。
    （2026-12 用户口径：不要 m₁/m₂ 这种意义不清的符号。）"""
    return '%s /g' % dipole.MASS_MODE_LABEL[mass_mode_of(an)]


def solution_headers(an):
    """溶液数据表头（**平行列数由数据的最大读数个数决定，不写死**）。

    C′空 与 C′样 成对：每组溶液测量后吹干电容池各有一个 C′空 读数。
    """
    n_c, n_rho, n_ce = _counts(an)
    return (['#', '正丁醇质量 /g', solvent_header(an)]
            + ['C′空%d /pF' % (k + 1) for k in range(n_ce)]
            + ['C′样%d /pF' % (k + 1) for k in range(n_c)]
            + rho_headers(n_rho)
            + ['x（算出）', 'ε（算出）'])


def _sheet_solutions(an):
    """溶液数据：每组一行原始读数；x、ε 两列是换算值（回读端忽略，见口径 3）。

    只写**填过读数**的行：默认表格按示例规模铺的空白占位行（全 None，见
    dipole.skeleton）不进数据表——回读端本来就会把这种行跳掉并告警，
    写出去只会污染表格。行号沿用分析结果的原始编号，与界面一致。
    """
    inp = _inputs(an).get('solutions') or []
    n_c, n_rho, n_ce = _counts(an)
    rows = []
    for i, s in enumerate(an.get('solutions') or [], 1):
        if not s.get('filled', True):
            continue
        raw = inp[i - 1] if i - 1 < len(inp) else {}
        ce = _as_list(raw.get('c_empty'))
        if not ce and _isnum(s.get('c_empty')):
            ce = [s['c_empty']]
        ce = ce + [None] * (n_ce - len(ce))
        cs = _as_list(raw.get('c_sample'))
        if not cs and _isnum(s.get('c_mean')):
            cs = [s['c_mean']]
        cs = cs + [None] * (n_c - len(cs))
        # 密度与电容同口径：原始读数列表优先，没有才退回分析结果里的均值
        rr = _as_list(raw.get('rho')) or _as_list(s.get('rho'))
        rr = rr + [None] * (n_rho - len(rr))
        rows.append([s.get('no', i),
                     _num(_mass_of(raw, s, 'm_butanol', 'm1'), 4),
                     _num(_mass_of(raw, s, 'm_solvent', 'm2'), 4)]
                    + [_num(v, 3) for v in ce[:n_ce]]
                    + [_num(v, 3) for v in cs[:n_c]]
                    + [_num(v, 6) for v in rr[:n_rho]]
                    + [_num(s.get('x'), 6), _num(s.get('eps'), 5)])
    return '溶液数据', solution_headers(an), rows


def _fit_row(label, val, sig, note):
    return [label, _num(val, 5), _num(sig, 5), note]


def _sheet_result(an):
    """结果：全部是换算值——回读端一行都不取，只给人看。"""
    ef, rf = an.get('eps_fit') or {}, an.get('rho_fit') or {}
    rows = [
        ['ε_环（本次 T 下）', _num(an.get('eps_cyc'), 4), '',
         '手册线性式 2.023 − 0.0016·(T/K − 293)'],
        ['C₀ /pF', _num(an.get('C0'), 4), '', '(C′环 − C′空)/(ε_环 − 1)'],
        ['C_分 /pF', _num(an.get('C_dist'), 4), '', 'C′空 − C₀'],
        _fit_row('a（ε–x 斜率）', an.get('a'), an.get('s_a'),
                 'R² = %s，n = %s' % (_num(ef.get('r2'), 5), ef.get('n', ''))),
        _fit_row('ε₁（ε–x 截距）', an.get('eps1'), an.get('s_eps1'), ''),
        _fit_row('b（ρ–x 斜率）', an.get('b'), an.get('s_b'),
                 'R² = %s，n = %s' % (_num(rf.get('r2'), 5), rf.get('n', ''))),
        _fit_row('ρ₁（ρ–x 截距）', an.get('rho1'), an.get('s_rho1'), ''),
        _fit_row('A', an.get('A'), an.get('s_A'), '(ε₁−1)/((ε₁+2)ρ₁)'),
        _fit_row('B', an.get('B'), an.get('s_B'), 'M₁/ρ₁'),
        _fit_row('C', an.get('C'), an.get('s_C'), '3M₁/((ε₁+2)²ρ₁)'),
        _fit_row('P̄₂^∞ /(cm³·mol⁻¹)', an.get('P_inf'), an.get('s_P'),
                 'Hedestrand 外推 A(M₂ − bB) + aC'),
        _fit_row('R /(cm³·mol⁻¹)', an.get('R_molar'), an.get('s_R'),
                 '摩尔折射度 (n²−1)/(n²+2)·M₂/ρ₂'),
        _fit_row('μ /D', an.get('mu'), an.get('s_mu'),
                 '文献 %s D' % _num(an.get('lit_mu'), 2)),
        ['ρ_w(T) /(g·cm⁻³)', _num(an.get('rho_w'), 6), '', '水的密度多项式'],
        ['ρ_B（比重瓶）/(g·cm⁻³)', _num(an.get('rhoB_pyc'), 6), '',
         'E_r = %s %%（对比 ρ(DE45)）' % _num(an.get('E_r_pyc'), 4)],
    ]
    return '结果', ['项目', '值', 'σ / 不确定度', '备注'], rows


def tables(an):
    """→ [(sheet 名, 表头, 行)]，顺序即工作表顺序。"""
    return [_sheet_info(an), _sheet_solutions(an), _sheet_result(an)]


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


def write_xlsx(path, an):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for name, headers, rows in tables(an):
        ws = wb.create_sheet(title=name[:31])
        ws.append(headers)
        for r in rows:
            ws.append(r)
        _style_sheet(ws, headers)
        if name == '说明':
            ws.column_dimensions['A'].width = 30
            ws.column_dimensions['B'].width = 46
        elif name == '结果':
            ws.column_dimensions['D'].width = 34
        elif name == '溶液数据':
            ws.column_dimensions['A'].width = 6
    wb.save(path)
    return path


CSV_HEADERS = ['记录类型', '项目', '列', '值']


def write_csv(path, an):
    """长表：说明表逐行 + 溶液数据逐单元格。见模块头「与表面吸附不同处」的说明。"""
    tb = dict((name, (headers, rows)) for name, headers, rows in tables(an))
    info_headers, info_rows = tb['说明']
    sol_headers, sol_rows = tb['溶液数据']
    with open(path, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(CSV_HEADERS)
        for r in info_rows:
            w.writerow(['说明', r[0], '', r[1] if len(r) > 1 else ''])
        for r in sol_rows:
            no = r[0]
            for j, label in enumerate(sol_headers[1:], start=1):
                v = r[j] if j < len(r) else ''
                if v == '':
                    continue
                w.writerow(['溶液', no, label, v])
    return path


def write(an, path, fmt):
    fmt = (fmt or 'xlsx').lower()
    if fmt == 'csv':
        return write_csv(path, an)
    return write_xlsx(path, an)


def suggest_path(out_dir, stem, fmt='xlsx'):
    os.makedirs(out_dir, exist_ok=True)
    return os.path.join(out_dir, '%s-数据.%s' % (stem, 'csv' if fmt == 'csv' else 'xlsx'))
