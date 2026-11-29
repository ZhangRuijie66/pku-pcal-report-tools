# -*- coding: utf-8 -*-
"""把溶解热的数据与结果导出成 xlsx / csv 数据表。

xlsx：多工作表 —— 说明 / 轮次 / 曲线 / 结果；
csv ：同样四张表写进**一个文件**，用 ``#工作表,<表名>`` 分节。溶解热的原始读数
      是每轮上千行的时间序列，压成一张宽表必然丢行数（也就丢了雷诺校正的
      全部信息），所以 csv 也要能整表回来，见 ``importdata.py`` 的口径说明。

导出只读：不回写 settings.json、不改数据文件（写盘是 /api/export 报告的事）。

四张表的分工（与 ``importdata.py`` 严格成对）：

  · **说明** —— 实验条件与处理参数，``default_config()`` 里可回读的键逐项一行；
  · **轮次** —— 每轮一行：数据文件名、六个取点、课程软件记录的九项参数、
    溶质质量与软件对照值。**行数 = 轮次数**，做 2 轮还是 8 轮都照常读写；
  · **曲线** —— 原始读数本体：每轮每个采样点一行（t, ΔT）。
    **行数 = 采样点数**，读写两端都不写死；
  · **结果** —— 派生量（雷诺校正 ΔT、Q、n₀、Q_s、拟合 Q_s⁰）**仅供对照**，
    回读时不读这张表，一律由内核按「曲线」重算（口径 3：换算值不当实测）。

数值精度：会回读的「轮次 / 曲线」两表按浮点原样写入（不四舍五入），
只有「结果」表按显示位数取整 —— 否则回读后 Q_s 会在第 4 位小数上漂移，
报告里的数字与导出前对不上。
"""
from __future__ import annotations

import csv
import datetime
import math
import os

# ---------------------------------------------------------------- 表结构定义
#: 说明表的行：(表头标签, config 键, 类型)。类型 text / num / bool / solute / point
#: importdata.py 直接复用本表反查，改这里就等于同时改了读写两端。
INFO_FIELDS = (
    ('姓名', 'student_name', 'text'),
    ('学号', 'student_id', 'text'),
    ('组别 / 组号', 'group', 'group'),          # 一行两键：group / group_no
    ('实验日期', 'date', 'text'),
    ('大气压强 /kPa', 'pressure_kPa', 'num'),
    ('水量 /mL', 'water_volume_mL', 'num'),
    ('室温 /℃', 'temperature_C', 'num'),
    ('全部轮次统一室温', 'force_temperature', 'bool'),
    ('水密度 /(g/mL)', 'water_density', 'num'),
    ('水比热 /(J/(g·K))', 'water_capacity', 'num'),
    ('溶质', 'solute', 'solute'),
    ('溶质式量 /(g/mol)', 'solute_molarmass', 'num'),
    ('手册 Qs0 /(kJ/mol)', 'literature_Qs0', 'num'),
    ('σ_I（电流）/A', 'sigma_current', 'num'),
    ('σ_R（电阻）/Ω', 'sigma_resistance', 'num'),
    ('σ_t（时间）/s', 'sigma_time', 'num'),
    ('σ_ΔT（温差）/K', 'sigma_dt', 'num'),
    ('天平允差 /g', 'e_balance', 'num'),
    ('取点方式', 'point_source', 'point'),
    ('自动寻点窗口 /s', 'win_seconds', 'num'),
    ('自动寻点提前 /s', 'lead_seconds', 'num'),
    ('自动寻点延后 /s', 'lag_seconds', 'num'),
    ('雷诺校正步长 dx /s', 'dx', 'num'),
)

#: 课程软件数据文件头里的九项参数（溶解热每一轮各有一套）
PARAM_KEYS = ('room_temperature(K)', 'water_volume(mL)', 'solute_mass(g)',
              'solute_molarmass(g/mol)', 'R1(Omega)', 'R2(Omega)',
              't1(s)', 't2(s)', 'current(A)')

#: 轮次表列：(表头标签, 归属, 参数, 类型)
#:   归属 index / name / file / enabled / point / solute_mass / param /
#:        ref_Q_kJ / note / extra
ROUND_COLUMNS = (
    ('序号', 'index', '', 'int'),
    ('轮次名称', 'name', '', 'text'),
    ('数据文件', 'file', '', 'text'),
    ('启用', 'enabled', '', 'bool'),
    ('Start 1', 'point', 0, 'int'),
    ('End 1', 'point', 1, 'int'),
    ('Start 2', 'point', 2, 'int'),
    ('End 2', 'point', 3, 'int'),
    ('Start 3', 'point', 4, 'int'),
    ('End 3', 'point', 5, 'int'),
    ('溶质质量(界面) /g', 'solute_mass', '', 'num'),
    ('室温 /K', 'param', 'room_temperature(K)', 'num'),
    ('水量 /mL', 'param', 'water_volume(mL)', 'num'),
    ('文件溶质质量 /g', 'param', 'solute_mass(g)', 'num'),
    ('溶质式量 /(g/mol)', 'param', 'solute_molarmass(g/mol)', 'num'),
    ('加热前电阻 R1 /Ω', 'param', 'R1(Omega)', 'num'),
    ('加热后电阻 R2 /Ω', 'param', 'R2(Omega)', 'num'),
    ('通电开始 t1 /s', 'param', 't1(s)', 'num'),
    ('通电结束 t2 /s', 'param', 't2(s)', 'num'),
    ('电流 /A', 'param', 'current(A)', 'num'),
    ('软件 Q /kJ', 'ref_Q_kJ', '', 'num'),
    ('备注', 'note', '', 'text'),
    ('其它参数', 'extra', '', 'text'),
)

#: 曲线表列：(表头标签, 归属)
CURVE_COLUMNS = (('轮次', 'index'), ('点序', 'n'), ('t /s', 't'), ('ΔT /K', 'y'))

RESULT_HEADERS = ['轮次', '名称', 'm2 /g', 'Σm2 /g', 'ΔT_d /K', 'ΔT_h /K',
                  '雷诺线 t1 /s', '雷诺线 t2 /s', '电热 Q电 /J', 'Q /kJ',
                  'σ(Q) /kJ', 'n0', 'Q_s /(kJ/mol)', '软件 Q /kJ', '取点']

#: csv 里分隔各张表的标记（第一个单元格等于它，第二个单元格是表名）
SECTION_MARK = '#工作表'
CSV_BANNER = '# 溶解热数据表：本工具导出，可在界面上「回读数据表」整表读回'

POINT_TEXT = {'file': '课程软件 dissolution.csv 记录的取点',
              'auto': '按曲线自动寻点'}

#: 说明表里**只读展示**的行（口径与常数出处）。回读端也认这份名单：
#: 既不在这份名单、也不在 INFO_FIELDS 的行，回读时会明确提示「有几行看不懂」，
#: 而不是悄悄忽略（导入 _notes 传空 ctx 即可取到全部标签）。
def _notes(ctx):
    return (
        ('数据轮次数', len(ctx['rounds'])),
        ('原始读数总点数', ctx['total_points']),
        ('原始读数位置', '「曲线」表：每轮每个采样点一行 t / ΔT'),
        ('雷诺校正口径', '等面积法（两段平台直线外延 + B 样条平滑过渡段），'
                         '与课程软件 maths.Reynolds 一致'),
        ('溶解热公式', 'Q = I^2·R·(t2-t1)·ΔT_d/ΔT_h（电热补偿，式(12)）'),
        ('积分溶解热', 'Q_s = ΣQ/Σn2，再按 Qs0·a·n0/(1+a·n0) 拟合'),
        ('M(H2O) /(g/mol)', 18.015),
        ('水的密度与比热', '按每轮室温查 CRC Handbook 表；界面上留空即自动查表'),
        ('「结果」表性质', '派生量，仅供与旧报告对照；回读时不读这张表，'
                           '全部量由内核按「曲线」重算'),
        ('导出时间', datetime.datetime.now().strftime('%Y-%m-%d %H:%M')),
    )


# ---------------------------------------------------------------- 小工具
def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _num(v, nd=4):
    """展示用数值：保留 nd 位小数；NaN/None → 空串（留白，不造假数据）。"""
    if not _isnum(v):
        return ''
    return round(float(v), nd)


def _raw(v):
    """会回读的数值：浮点原样写入（str(float) 是可精确读回的最短表示）。"""
    if v is None or isinstance(v, bool):
        return ''
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else ''
    return ''


def _text(v):
    if v is None:
        return ''
    if isinstance(v, float) and not math.isfinite(v):
        return ''
    return str(v).strip()


def _yes(v):
    return '是' if v else '否'


def _basename(path):
    return os.path.basename(str(path or '').replace('\\', '/'))


def _extra_params(params):
    """文件头里不在这九项之内的参数：写成 ``k=v | k2=v2``，别悄悄丢掉。"""
    known = set(PARAM_KEYS)
    items = [(k, v) for k, v in sorted((params or {}).items())
             if k and k not in known and _isnum(v)]
    return ' | '.join('%s=%s' % (k, v) for k, v in items)


# ---------------------------------------------------------------- 各张表
def _sheet_info(cfg, rounds, an, datasets=None):
    rows = []
    for label, key, kind in INFO_FIELDS:
        val = cfg.get(key)
        if kind == 'group':
            rows.append([label, '%s / %s' % (_text(cfg.get('group')),
                                             _text(cfg.get('group_no')))])
        elif kind == 'bool':
            rows.append([label, _yes(bool(val))])
        elif kind == 'solute':
            rows.append([label, _solute_label(cfg)])
        elif kind == 'point':
            rows.append([label, POINT_TEXT.get(val, _text(val))])
        elif kind == 'num':
            rows.append([label, _raw(val)])
        else:
            rows.append([label, _text(val)])
    ctx = {'rounds': rounds or [],
           'total_points': _curve_count(rounds, an, datasets)}
    rows.extend([[label, val] for label, val in _notes(ctx)])
    return '说明', ['项目', '值'], rows


def _solute_label(cfg):
    from . import analysis as _A
    sub = _A.SUBSTANCES.get(cfg.get('solute') or 'kno3') or {}
    return sub.get('label') or _text(cfg.get('solute'))


def _round_curve(i, rnd, an_round, datasets=None):
    """该轮的 (t, ΔT) 序列：优先用分析结果里的，找不到再从 datasets 兜底。"""
    src = None
    if an_round is not None:
        src = an_round.get('data')
    if src is None and datasets:
        # datasets 的键就是 load_rounds 用的「文件路径」或 round<i>
        key = (rnd or {}).get('file')
        src = datasets.get(key) or datasets.get('round%d' % i)
        if src is None:
            base = _basename(key)
            src = next((v for k, v in datasets.items() if _basename(k) == base),
                       None)
    if src is None:
        return [], []
    try:
        return [float(v) for v in src.t], [float(v) for v in src.y]
    except (TypeError, ValueError):                  # pragma: no cover
        return [], []


def _curve_count(rounds, an, datasets=None):
    """要写进「曲线」表的总点数（含未参与计算的轮次）。"""
    n = 0
    by_index = _rounds_by_index(an)
    for i, rnd in enumerate(rounds or []):
        t, _y = _round_curve(i, rnd, by_index.get(int(rnd.get('index') or i + 1)),
                             datasets)
        n += len(t)
    return n


def _rounds_by_index(an):
    out = {}
    for it in (getattr(an, 'rounds', None) or []):
        try:
            out[int(it['index'])] = it
        except (KeyError, TypeError, ValueError):     # pragma: no cover
            continue
    return out


def _sheet_rounds(cfg, rounds, an):
    headers = [c[0] for c in ROUND_COLUMNS]
    by_index = _rounds_by_index(an)
    rows = []
    for i, rnd in enumerate(rounds or []):
        idx = int(rnd.get('index') or (i + 1))
        it = by_index.get(idx)
        params = dict((it or {}).get('params') or {})
        params.update(rnd.get('params') or {})
        # ⚠ 只写**界面上/课程软件指定**的取点；自动寻点算出来的那六个下标不写死进表里
        #   —— 写进去会让这一轮下次读回来变成「手动取点」，改了曲线也不会重新寻点。
        points = [int(p) for p in (rnd.get('points') or [])]
        cells = {'index': idx,
                 'name': _text(rnd.get('name') or (it or {}).get('name')),
                 'file': _basename(rnd.get('file')),
                 'enabled': _yes(rnd.get('enabled', True)),
                 'solute_mass': _raw(rnd.get('solute_mass')),
                 'param': params,
                 'ref_Q_kJ': _raw(rnd.get('ref_Q_kJ')
                                  if rnd.get('ref_Q_kJ') is not None
                                  else (it or {}).get('software_Q_kJ')),
                 'note': _text(rnd.get('note')),
                 'extra': _extra_params(params)}
        row = []
        for _label, slot, arg, kind in ROUND_COLUMNS:
            if slot == 'point':
                row.append(points[arg] if arg < len(points) else '')
            elif slot == 'param':
                row.append(_raw(params.get(arg)))
            else:
                row.append(cells.get(slot, ''))
        rows.append(row)
    return '轮次', headers, rows


def _sheet_curve(cfg, rounds, an, datasets=None):
    headers = [c[0] for c in CURVE_COLUMNS]
    by_index = _rounds_by_index(an)
    rows = []
    for i, rnd in enumerate(rounds or []):
        idx = int(rnd.get('index') or (i + 1))
        it = by_index.get(idx)
        t, y = _round_curve(i, rnd, it, datasets)
        for k, (tv, yv) in enumerate(zip(t, y)):
            rows.append([idx, k, tv, yv])
    return '曲线', headers, rows


def _sheet_result(an):
    """派生量：只写不读（口径 3）。"""
    headers = list(RESULT_HEADERS)
    rows = []
    for it in (getattr(an, 'rounds', None) or []):
        rows.append([it['index'], _text(it.get('name')),
                     _num(it.get('solute_mass'), 4), _num(it.get('cum_m2'), 4),
                     _num(it.get('dT_diss'), 4), _num(it.get('dT_heat'), 4),
                     _num((it.get('reynolds_diss') or {}).get('x0'), 3),
                     _num((it.get('reynolds_heat') or {}).get('x0'), 3),
                     _num(it.get('Q_elec'), 1), _num((it.get('Q') or 0) / 1000.0, 4),
                     _num((it.get('sigma_Q') or 0) / 1000.0, 4),
                     _num(it.get('n0'), 2), _num(it.get('Qs'), 3),
                     _raw(it.get('software_Q_kJ')),
                     '自动寻点' if it.get('is_auto') else '文件记录 / 手动'])
    fit = getattr(an, 'fit', None) or {}
    if fit:
        rows.append([])
        rows.append(['拟合', '无限稀释积分溶解热 Qs0 /(kJ/mol)',
                     _num(fit.get('Qs0'), 4), 'σ(Qs0)', _num(fit.get('sigma_Qs0'), 4),
                     'R^2', _num(fit.get('r_square'), 5)])
        rows.append(['拟合', '经验方程参数 a', _num(fit.get('a'), 6),
                     'σ(a)', _num(fit.get('sigma_a'), 6),
                     'n1(溶剂)', _num(fit.get('n1'), 2)])
    return '结果', headers, rows


def tables(an, datasets=None):
    """→ [(sheet 名, 表头, 行)]，顺序即工作表顺序。

    ``an`` 是 ``analysis.Analysis`` 已 run 过的对象（config 与逐轮结果都在里面）；
    ``datasets`` 是 ``server.load_rounds`` 的产物，用来补「未参与计算的轮次」的曲线。
    """
    cfg = getattr(an, 'cfg', None) or {}
    rounds = cfg.get('rounds') or []
    return [_sheet_info(cfg, rounds, an, datasets),
            _sheet_rounds(cfg, rounds, an),
            _sheet_curve(cfg, rounds, an, datasets),
            _sheet_result(an)]


# ---------------------------------------------------------------- 写文件
def _style_sheet(ws, headers, style_body=True):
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
    # 「曲线」表动辄几千行：逐格设样式要几秒，且Excel里看不出差别，只样式化表头
    if style_body:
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


def write_xlsx(path, an, datasets=None):
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for name, headers, rows in tables(an, datasets):
        ws = wb.create_sheet(title=name[:31])
        ws.append(headers)
        for r in rows:
            ws.append(r)
        _style_sheet(ws, headers, style_body=(name != '曲线'))
        if name == '说明':
            ws.column_dimensions['A'].width = 22
            ws.column_dimensions['B'].width = 46
    wb.save(path)
    return path


def write_csv(path, an, datasets=None):
    """四张表写进一个 csv，用 ``#工作表,<表名>`` 分节（回读端认这个标记）。"""
    with open(path, 'w', encoding='utf-8-sig', newline='') as fh:
        w = csv.writer(fh)
        w.writerow([CSV_BANNER])
        for name, headers, rows in tables(an, datasets):
            w.writerow([SECTION_MARK, name])
            w.writerow(headers)
            for r in rows:
                w.writerow(r)
    return path


def write(an, path, fmt='xlsx', datasets=None):
    fmt = (fmt or 'xlsx').lower()
    if fmt == 'csv':
        return write_csv(path, an, datasets)
    return write_xlsx(path, an, datasets)


def suggest_path(out_dir, stem, fmt='xlsx'):
    os.makedirs(out_dir, exist_ok=True)
    return os.path.join(out_dir, '%s-数据.%s'
                        % (stem, 'csv' if (fmt or '').lower() == 'csv' else 'xlsx'))
