# -*- coding: utf-8 -*-
"""把导出的数据表（.xlsx / .csv）重新读回磁化率的界面与计算内核。

与 `exportdata.py` 严格成对：导出是「读数 + 条件 → 表」，这里是「表 → 读数 + 配置」。
用途是「上周导出的数据表今天想改一个称量」「换台电脑继续做报告」——
不用再手工把 8~10 个读数敲一遍。

三条设计口径（照表面吸附工具 2026-11-19 v1.3.8 验收过的版本）：

1. **列数/行数不写死**：样品个数、样品名称都按「称量读数」表的实际行走，
   标准三样之外自造的样品名照样读回；温度、室温、压强、封面字段从
   「说明」表的项目/值两列读；
2. **只认导出格式，不认识就报错**：表头对不上就抛出带「认识哪些列名」
   的错误，绝不「差不多就填」——静默填错的数据比缺数据难发现得多；
3. **换算值不当实测**：结果表里的 Δm、χ、χ_m、μ、n 全部**忽略**，
   回读只取原始称量 m₀/m_H 与温度，让内核重算；结果表里的摩尔质量 M
   只做「与内核常数是否一致」的提醒，不写回数据（本模块 M 档位是内核
   常量 MOLAR_MASS，没有可回填的 config 白名单键）。

可移植性：不出现任何本机绝对路径；xlsx 走 openpyxl（读字节流，不落临时文件），
csv 用 utf-8-sig / gbk 依次尝试解码。
"""
from __future__ import annotations

import csv
import io
import math
import re
import unicodedata

#: 导出时的工作表名（顺序即 exportdata.tables 的顺序）
SHEET_INFO = '说明'
SHEET_READ = '称量读数'
SHEET_RESULT = '结果'

#: 导入时认识的列名（报错时原样列给用户，见口径 2）
KNOWN_COLUMNS = ('项目', '类别', 'm0 无磁场 /g', 'mH 有磁场 /g', 'T /℃')


class ImportDataError(ValueError):
    """数据表读不了（格式不对/缺表/缺列），消息要能直接给用户看。"""


# ---------------------------------------------------------------- 小工具
def _norm(text):
    """表头/键名的归一化形式：全角转半角、去空白，作为比较基准。"""
    s = unicodedata.normalize('NFKC', str(text if text is not None else ''))
    s = s.replace('（', '(').replace('）', ')').replace('％', '%')
    s = s.replace('\\n', ' ')
    s = re.sub(r'\s+', '', s)
    return s.lower()


def _head_key(text):
    """表头的主键：`m0 无磁场 /g` → `m0无磁场`（下标 ₀ 经 NFKC 归一成 0）。"""
    s = _norm(text)
    return s.split('/')[0]


def _text(v):
    if v is None:
        return ''
    if isinstance(v, float) and not math.isfinite(v):
        return ''
    return str(v).strip()


def _num(v):
    """表里的一个数 → float；空/破折号/文字 → None（不是 0，避免造数）。"""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else None
    s = _text(v).replace('−', '-').replace('—', '').replace('–', '').strip()
    if not s:
        return None
    try:
        val = float(s)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _decode(raw):
    for enc in ('utf-8-sig', 'gbk'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', 'replace')


def _fmt_of(name, raw):
    low = str(name or '').lower()
    if low.endswith(('.xlsx', '.xlsm', '.xls')):
        return 'xlsx'
    if low.endswith('.csv'):
        return 'csv'
    if raw[:2] == b'PK':                     # 没后缀但内容是 zip → xlsx
        return 'xlsx'
    return 'csv' if low.endswith(('.txt', '.tsv')) else 'xlsx'


# ---------------------------------------------------------------- 读 xlsx
def _read_xlsx(raw):
    """→ {sheet 名: [[单元格, …], …]}；只用只读模式，不写临时文件。"""
    try:
        import openpyxl
    except ImportError as exc:                       # pragma: no cover
        raise ImportDataError('读取 .xlsx 需要 openpyxl：%s' % exc)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True,
                                    data_only=True)
    except Exception as exc:                         # noqa: BLE001
        raise ImportDataError('这个文件不是有效的 xlsx（%s）' % exc)
    grids = {}
    try:
        for ws in wb.worksheets:
            grid = [list(row) for row in ws.iter_rows(values_only=True)]
            grids[str(ws.title).strip()] = grid
    finally:
        wb.close()
    if not grids:
        raise ImportDataError('工作簿里没有任何工作表')
    return grids


def _find_sheet(grids, want):
    key = _norm(want)
    for name, grid in grids.items():
        if _norm(name) == key:
            return grid
    return None


# ---------------------------------------------------------------- 表头解析
def _column_roles(headers):
    """表头 → 列角色：label(项目) / kind(类别) / m0 / mh / temp。"""
    roles = {'label': None, 'kind': None, 'm0': None, 'mh': None, 'temp': None}
    for j, raw in enumerate(headers or []):
        key = _head_key(raw)
        if not key:
            continue
        if key.startswith('项目'):
            roles['label'] = j
        elif key.startswith('类别'):
            roles['kind'] = j
        elif re.match(r'^m0', key):
            roles['m0'] = j
        elif re.match(r'^m_?h', key):
            roles['mh'] = j
        elif re.match(r'^t($|/|温度)', key):
            roles['temp'] = j
    return roles


def _cell(row, idx):
    if idx is None or row is None or idx >= len(row):
        return None
    return row[idx]


def _readings_roles_or_raise(headers, where):
    roles = _column_roles(headers)
    if roles['label'] is None or (roles['m0'] is None and roles['mh'] is None):
        raise ImportDataError(
            '%s的表头对不上本工具导出的数据表：需要「项目」列和 '
            '「m0 无磁场 /g」「mH 有磁场 /g」至少一列；'
            '实际表头是：%s（认识这些列名：%s）'
            % (where, '、'.join(_text(h) for h in (headers or []) if _text(h)),
               '、'.join(KNOWN_COLUMNS)))
    return roles


def _parse_readings(grid, warnings):
    """称量读数表 → (tube, mohr, samples)，值都是 {'m_zero','m_field'}。"""
    headers = grid[0] if grid else []
    roles = _readings_roles_or_raise(headers, '「%s」表' % SHEET_READ)
    tube = mohr = None
    samples = {}
    for raw in grid[1:]:
        if not raw or all(v in (None, '') for v in raw):
            continue
        label = _text(_cell(raw, roles['label']))
        kind = _text(_cell(raw, roles['kind']))
        if not label:
            continue
        m0 = _num(_cell(raw, roles['m0']))
        mh = _num(_cell(raw, roles['mh']))
        if label in ('实验温度',) or kind == '条件':
            continue                     # csv 长表里的条件行，读温度时已处理
        if m0 is None or mh is None:
            warnings.append('「%s」表里 %s 一行缺 m₀ 或 m_H，已跳过'
                            % (SHEET_READ, label))
            continue
        pair = {'m_zero': m0, 'm_field': mh}
        if kind == '空管' or label == '空管':
            tube = pair
        elif kind == '标样' or '莫尔' in label:
            mohr = pair
        else:
            samples[label] = pair
    return tube, mohr, samples


def _parse_info(grid):
    """说明表（项目 / 值）→ (config 片段, data 片段)。

    归属必须分清：封面与处理条件（姓名/学号/组别/日期/室温/压强）是 config；
    实验温度 T 是 **data**（计算内核从 data['temperature_C'] 取）。
    放错边不会报错，只是静默不生效，所以这里按 default_config 的键走白名单。
    """
    cfg, data_patch, raw = {}, {}, {}
    for row in grid or []:
        if len(row) < 2:
            continue
        key = _head_key(row[0])
        if not key or key == '项目':
            continue
        raw[key] = row[1]
    for key, name in (('姓名', 'student_name'), ('学号', 'student_id'),
                      ('实验日期', 'date')):
        if _text(raw.get(key)):
            cfg[name] = _text(raw[key])
    group_txt = _text(raw.get('组别/组号', raw.get('组别')))
    if group_txt:
        parts = [p.strip() for p in group_txt.split('/')]
        if len(parts) >= 2:
            if parts[0]:
                cfg['group'] = parts[0]
            if parts[1]:
                cfg['group_no'] = parts[1]
        else:
            cfg['group'] = group_txt
    for key, name in (('室温', 'room_temp'), ('大气压强', 'pressure')):
        val = _num(raw.get(key))
        if val is not None:
            cfg[name] = val
    # ⚠ 实验温度属于 data，不属于 config（config 里的 room_temp 只是封面展示值）
    t_val = _num(raw.get('实验温度t'))
    if t_val is not None:
        data_patch['temperature_C'] = t_val
    return cfg, data_patch


def _check_molar_mass(grid, warnings):
    """结果表只做摩尔质量档位的一致性提醒；其余换算值一律不采用（口径 3）。"""
    if not grid or len(grid) < 2:
        return
    headers = grid[0]
    roles = _column_roles(headers)
    m_col = None
    for j, raw in enumerate(headers):
        if _head_key(raw) == 'm':
            m_col = j
            break
    if roles['label'] is None or m_col is None:
        return
    from . import magnetic as mag
    for row in grid[1:]:
        label = _text(_cell(row, roles['label']))
        m_val = _num(_cell(row, m_col))
        if not label or m_val is None:
            continue
        ref = mag.MOLAR_MASS.get(label)
        if ref and abs(m_val - ref) > 1e-6:
            warnings.append('结果表里 %s 的摩尔质量 M=%g 与内核常数 %g 不一致：'
                            'χ_m/μ/n 按内核常数重算（M 只是参考值）'
                            % (label, m_val, ref))
        elif label == '未知样' and m_val > 0:
            warnings.append('结果表里未知样 M=%g：内核把未知样档位记为 0，'
                            '重算后不输出 χ_m/μ/n' % m_val)


# ---------------------------------------------------------------- csv 长表
def _read_csv(raw, base_data, warnings):
    """导出得到的 csv：条件行 + 读数行摊在一张长表里（无说明表）。"""
    text = _decode(raw)
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if r and any(str(c).strip() for c in r)]
    if not rows:
        raise ImportDataError('csv 是空的')
    roles = _readings_roles_or_raise(rows[0], '这张 csv')
    if not any(_head_key(c).startswith('项目') for c in rows[0]):
        raise ImportDataError(
            '这张 csv 不像本工具导出的数据表（首行没有「项目」列）：%s'
            % '、'.join(_text(c) for c in rows[0][:6]))
    data = dict(base_data or {})
    temperature = None
    tube = mohr = None
    samples = {}
    for r in rows[1:]:
        label = _text(_cell(r, roles['label']))
        kind = _text(_cell(r, roles['kind']))
        if not label:
            continue
        if kind == '条件' or '温度' in label:
            t = _num(_cell(r, roles['temp']))
            if t is not None:
                temperature = t
            continue
        m0 = _num(_cell(r, roles['m0']))
        mh = _num(_cell(r, roles['mh']))
        if m0 is None or mh is None:
            warnings.append('csv 里 %s 一行缺 m₀ 或 m_H，已跳过' % label)
            continue
        pair = {'m_zero': m0, 'm_field': mh}
        if kind == '空管' or label == '空管':
            tube = pair
        elif kind == '标样' or '莫尔' in label:
            mohr = pair
        else:
            samples[label] = pair
    if tube is None and mohr is None and not samples:
        raise ImportDataError('csv 里没有读到任何称量读数行')
    warnings.append('csv 数据表不含「说明」表：封面（姓名/学号/组别/日期）与'
                    '室温/压强沿用当前值；原始读数与实验温度已全部回读')
    if temperature is not None:
        data['temperature_C'] = temperature
    else:
        warnings.append('csv 里没有实验温度行，沿用当前值')
    _apply_readings(data, tube, mohr, samples, warnings, SHEET_READ + '（csv）')
    info = dict(sheets=[], format='csv',
                counts={'samples': len(samples),
                        'readings': len(samples) + (tube is not None)
                        + (mohr is not None)},
                temperature_C=temperature)
    return data, {}, info


def _apply_readings(data, tube, mohr, samples, warnings, where):
    """读数并入数据：表里没有的项沿用当前值（纯读，绝不静默清空）。"""
    if tube is not None:
        data['tube'] = tube
    else:
        warnings.append('%s里没有空管行，沿用当前值' % where)
    if mohr is not None:
        data['mohr_salt'] = mohr
    else:
        warnings.append('%s里没有莫尔盐（标样）行，沿用当前值' % where)
    for name, pair in samples.items():
        data[name] = pair


# ---------------------------------------------------------------- 对外接口
def read(name, raw, base_data=None):
    """把一份数据表读成 (data, config, info)。

    参数
    ----
    name : 文件名（用来判 xlsx / csv；没有后缀时看内容头）
    raw  : 文件字节
    base_data : 当前界面里的数据；表里没有的项沿用这里的值，不静默清空。

    → dict(data=…, config=…, info=…, warnings=[…])
    """
    if not raw:
        raise ImportDataError('文件是空的：%s' % (name or '(未命名)'))
    fmt = _fmt_of(name, raw)
    warnings = []
    data = dict(base_data or {})

    if fmt == 'csv':
        data, cfg, info = _read_csv(raw, data, warnings)
        return dict(data=data, config=cfg, info=info, warnings=warnings)

    grids = _read_xlsx(raw)
    info_grid = _find_sheet(grids, SHEET_INFO)
    read_grid = _find_sheet(grids, SHEET_READ)
    result_grid = _find_sheet(grids, SHEET_RESULT)

    # 工作表名对不上（被改名）时按表头内容辨认读数表。
    if read_grid is None:
        guessed = None
        for grid in grids.values():
            if not grid or not grid[0]:
                continue
            roles = _column_roles(grid[0])
            if roles['label'] is not None and (roles['m0'] is not None
                                               or roles['mh'] is not None):
                guessed = grid
                break
        if guessed is not None:
            read_grid = guessed
            warnings.append('有工作表被改名，已按表头内容辨认：%s' % SHEET_READ)
        else:
            raise ImportDataError(
                '这个工作簿里找不到「%s」表（现有工作表：%s）。'
                '请用本工具导出的「数据表 .xlsx」回读；认识的列名：%s。'
                % (SHEET_READ, '、'.join(grids.keys()) or '（无）',
                   '、'.join(KNOWN_COLUMNS)))

    cfg = {}
    if info_grid is not None:
        info_cfg, data_patch = _parse_info(info_grid)
        cfg.update(info_cfg)
        data.update(data_patch)
        if 'temperature_C' not in data_patch:
            warnings.append('说明表里没读到「实验温度 T /℃」，沿用当前值')
    else:
        warnings.append('工作簿里没有「%s」表：封面与实验温度沿用当前值；'
                        '原始读数已从「%s」表回读' % (SHEET_INFO, SHEET_READ))

    tube, mohr, samples = _parse_readings(read_grid, warnings)
    _apply_readings(data, tube, mohr, samples, warnings, '「%s」表' % SHEET_READ)
    if result_grid is not None:
        _check_molar_mass(result_grid, warnings)

    if 'temperature_C' not in data:
        raise ImportDataError(
            '数据表里没有实验温度，当前界面也没有——请先在界面填温度再回读')

    info = dict(
        sheets=[n for n in (SHEET_INFO, SHEET_READ, SHEET_RESULT)
                if _find_sheet(grids, n)],
        format='xlsx',
        counts={'samples': len(samples),
                'readings': len(samples) + (tube is not None)
                + (mohr is not None)},
        temperature_C=data.get('temperature_C'),
    )
    return dict(data=data, config=cfg, info=info, warnings=warnings)


def read_path(path, base_data=None):
    """文件路径版本（服务端从数据目录读文件时用）。"""
    import os
    with open(path, 'rb') as fh:
        raw = fh.read()
    return read(os.path.basename(path), raw, base_data)
