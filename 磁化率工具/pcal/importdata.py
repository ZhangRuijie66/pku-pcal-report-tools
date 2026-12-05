# -*- coding: utf-8 -*-
"""把导出的 xlsx / csv 数据表读回成计算用的原始数据。

两种格式都认：
· 新版（2026-12）表 1 口径：一行一组，6 个电流的 m 与 B₀ 平铺；
· 旧版「称量读数」：项目 / 类别 / m0 / mH 四列，按 5 cm、3.00 A 映射。

只回读原始 m/B 与实验温度；Δm、χ、μ、n 等换算值一律由内核重算。
表里没有的项沿用 ``base_data``，不静默清空。
"""
from __future__ import annotations

import csv
import io
import math

from . import magnetic as mag

SHEET_INFO = '说明'


class ImportDataError(ValueError):
    pass


def _f(v):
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


def _fmt_of(name, raw):
    if str(name).lower().endswith('.csv'):
        return 'csv'
    if str(name).lower().endswith(('.xlsx', '.xlsm')):
        return 'xlsx'
    return 'xlsx' if raw[:2] == b'PK' else 'csv'


def _read_xlsx(raw):
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:                     # noqa: BLE001
        raise ImportDataError(
            '这个文件不是有效的 xlsx（%s）。认得的表头：表1 的 '
            '组别/高度/平行 + m(0 A)…B0(0 A)…，或旧版 项目/类别/m0/mH'
            % exc)
    grids = {}
    for ws in wb.worksheets:
        grids[ws.title] = [list(r) for r in ws.iter_rows(values_only=True)]
    wb.close()
    return grids


def _read_csv(raw):
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        text = raw.decode('gbk', errors='replace')
    return [list(r) for r in csv.reader(io.StringIO(text))]


def _norm(s):
    return str(s or '').replace(' ', '').replace('\u3000', '').lower()


# ---------------------------------------------------------------- 说明表
def _parse_info(rows):
    cfg, data = {}, {}
    combined_group = None
    for r in rows or []:
        if len(r) < 2:
            continue
        key, val = str(r[0] or '').strip(), r[1]
        if key == '姓名':
            cfg['student_name'] = val
        elif key == '学号':
            cfg['student_id'] = str(val or '')
        elif key == '组别':
            cfg['group'] = str(val or '')
        elif key == '组号':
            cfg['group_no'] = str(val or '')
        elif key == '组别 / 组号':          # 旧版合并格
            combined_group = str(val or '')
        elif key == '实验日期':
            cfg['date'] = str(val or '')
        elif key.startswith('室温'):
            cfg['room_temp'] = _f(val)
        elif key.startswith('大气压强'):
            cfg['pressure'] = _f(val)
        elif key.startswith('实验温度'):
            data['temperature_C'] = _f(val)
    if combined_group and 'group' not in cfg:
        parts = [p.strip() for p in combined_group.split('/')]
        cfg['group'] = parts[0] if parts else ''
        cfg['group_no'] = parts[1] if len(parts) > 1 else ''
    return cfg, data


# ---------------------------------------------------------------- 读数表
def _new_header(rows):
    """找到表 1 的表头行并给出列映射；不是新格式返回 None。"""
    for r in rows or []:
        cells = [_norm(c) for c in r]
        if not any(c.startswith('组别') for c in cells):
            continue
        if not any(c.startswith('m(') or c.startswith('m（') for c in cells):
            continue
        idx = {'name': None, 'height': None, 'run': None, 'm': {}, 'B': {}}
        for j, c in enumerate(cells):
            if c.startswith('组别'):
                idx['name'] = j
            elif c.startswith('高度'):
                idx['height'] = j
            elif c.startswith('平行'):
                idx['run'] = j
            elif c.startswith('m(') or c.startswith('m（'):
                idx['m'][j] = c
            elif c.startswith('b0(') or c.startswith('b0（'):
                idx['B'][j] = c
        return idx
    return None


def _parse_new(rows, header_idx):
    """新格式读数 → rows 列表。列顺序按表头里的电流标签定位。"""
    start = 0
    for i, r in enumerate(rows):
        if _norm(r[0] if r else '').startswith('组别'):
            start = i + 1
            break
    labels = [_norm(c) for c in rows[start - 1]]
    m_cols = [(j, c) for j, c in enumerate(labels)
              if c.startswith('m(') or c.startswith('m（')]
    b_cols = [(j, c) for j, c in enumerate(labels)
              if c.startswith('b0(') or c.startswith('b0（')]
    m_cols.sort(key=lambda t: t[0])
    b_cols.sort(key=lambda t: t[0])

    def pick(r, j):
        return r[j] if j < len(r) else None

    out = []
    for r in rows[start:]:
        if not r or not str(r[0] or '').strip():
            continue
        name = str(r[0]).strip()
        if name == '组别':
            continue
        h = (_f(pick(r, header_idx['height']))
             if header_idx['height'] is not None else None)
        run = (int(_f(pick(r, header_idx['run'])) or 1)
               if header_idx['run'] is not None else 1)
        m = [_f(pick(r, j)) for j, _ in m_cols][:6]
        B = [_f(pick(r, j)) for j, _ in b_cols][:6]
        out.append({'name': name, 'height_cm': h, 'run': run,
                    'm': m + [None] * (6 - len(m)),
                    'B': B + [None] * (6 - len(B))})
    return out


def _legacy_header(rows):
    for i, r in enumerate(rows or []):
        cells = [_norm(c) for c in r]
        if any(c.startswith('m0') for c in cells) and any(c.startswith('mh') for c in cells):
            return i
    return None


def _parse_legacy(rows, hi):
    hdr = [_norm(c) for c in rows[hi]]
    j0 = next(j for j, c in enumerate(hdr) if c.startswith('m0'))
    j1 = next(j for j, c in enumerate(hdr) if c.startswith('mh'))
    legacy = {'tube': {}, 'mohr_salt': {}}
    for r in rows[hi + 1:]:
        if not r or not str(r[0] or '').strip():
            continue
        label = str(r[0]).strip()
        kind = str(r[1] or '').strip() if len(r) > 1 else ''
        m0 = _f(r[j0]) if j0 < len(r) else None
        mh = _f(r[j1]) if j1 < len(r) else None
        if not label or (m0 is None and mh is None):
            continue
        pair = {'m_zero': m0, 'm_field': mh}
        if '空管' in label or '空管' in kind:
            legacy['tube'] = pair
        elif '莫尔盐' in label or '标样' in kind:
            legacy['mohr_salt'] = pair
        else:
            legacy[label] = pair
    return legacy


def _merge_rows(base, new):
    """表里没有的 (样品, 高度, 平行) 沿用 base，不静默清空。"""
    base_rows = (mag.normalize(base)['rows'] if base else [])
    keys = {(r['name'], r.get('height_cm'), r.get('run', 1)) for r in new}
    merged = list(new)
    for r in base_rows:
        if (r['name'], r.get('height_cm'), r.get('run', 1)) not in keys:
            merged.append(r)
    return merged


# ---------------------------------------------------------------- 对外接口
def read(name, raw, base_data=None):
    if not raw:
        raise ImportDataError('文件是空的：%s' % (name or '(未命名)'))
    fmt = _fmt_of(name, raw)
    warnings = []

    if fmt == 'csv':
        rows = _read_csv(raw)
        grids = {SHEET_INFO: [], '表1': rows}
        info_rows = []
    else:
        grids = _read_xlsx(raw)
        info_rows = next((g for k, g in grids.items()
                          if _norm(k).startswith('说明')), [])

    if fmt == 'xlsx' and not info_rows:
        warnings.append('工作簿里没有「说明」表：封面与实验温度沿用当前值')
    if fmt == 'csv':
        warnings.append('csv 只含读数与 T 列，封面字段沿用当前值')
    if fmt == 'xlsx' and any(_norm(k) == '结果' for k in grids):
        warnings.append('结果表的 M/χ/μ/n 是换算值，只供核对；回读时由内核重算')
    cfg, data_patch = _parse_info(info_rows)
    data = dict(base_data or {})
    temp = data_patch.get('temperature_C')
    if temp is None:
        # csv 的 T 列
        for r in grids.get('表1') or []:
            pass
        temp = data.get('temperature_C')
    if 'temperature_C' in data_patch:
        data['temperature_C'] = data_patch['temperature_C']

    # 找读数表：新版表 1 优先
    read_rows = None
    new_idx = None
    for g in grids.values():
        idx = _new_header(g)
        if idx is not None:
            new_idx, read_rows = idx, g
            break
    if read_rows is not None:
        sheet_name = next(k for k, g in grids.items() if g is read_rows)
        if _norm(sheet_name) != '表1':
            warnings.append('有工作表被改名，已按表头内容辨认：表1')
        rows = _parse_new(read_rows, new_idx)
        if not rows:
            raise ImportDataError('表 1 里没有读到任何数据行')
        data['rows'] = _merge_rows(base_data, rows)
        # csv 的 T 列（每行末尾）
        if temp is None:
            for r in read_rows[1:]:
                t = _f(r[-1]) if r else None
                if t is not None:
                    data['temperature_C'] = t
                    break
        counts = {'rows': len(rows),
                  'samples': len({r['name'] for r in rows
                                  if r['name'] not in ('空管', '莫尔盐')})}
    else:
        # 旧版四列
        legacy_rows = None
        for g in grids.values():
            hi = _legacy_header(g)
            if hi is not None:
                legacy_rows = _parse_legacy(g, hi)
                break
        if legacy_rows is None:
            raise ImportDataError(
                '找不到可回读的读数表。新版需要「表1」表头：'
                '组别 / 高度 / 平行 + m(0 A) … B0(0 A)…；'
                '旧版需要「称量读数」：项目 / 类别 / m0 / mH')
        warnings.append('读的是旧版四列数据表：按 5 cm、3.00 A 映射，'
                        '4 A 与 6 cm 为空')
        legacy_rows['temperature_C'] = data.get('temperature_C')
        data = mag.normalize(legacy_rows)
        counts = {'rows': len(data['rows']), 'samples': 0}

    data.update(mag.legacy_view(data['rows']))

    if data.get('temperature_C') is None:
        raise ImportDataError('数据表里没有实验温度，当前界面也没有——'
                              '请先填温度再回读')

    return dict(data=data, config=cfg,
                info=dict(format=fmt, sheets=list(grids.keys()),
                          counts=counts,
                          temperature_C=data.get('temperature_C')),
                warnings=warnings)


def read_path(path, base_data=None):
    import os
    with open(path, 'rb') as fh:
        raw = fh.read()
    return read(os.path.basename(path), raw, base_data)
