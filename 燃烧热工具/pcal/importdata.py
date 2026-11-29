# -*- coding: utf-8 -*-
"""把导出的数据表（.xlsx / .csv）重新读回燃烧热的界面与计算内核。

与 `exportdata.py` 严格成对：导出是「配置 + 读数 + 结果 → 表」，
这里是「表 → 每轮 CSV 文本 + 轮次配置 + 实验条件」。
用途：上个星期导出的数据表今天想接着改、换台电脑继续做报告——
不用再从课程软件重新导 csv。

三条设计口径（照表面吸附工具 2026-11-19 v1.3.8 已验收的口径）：

1. **列数/行数不写死**：轮数、每轮的温度-时间读数行数都从表里读出来；
2. **只认导出格式，不认识就报错**：表头/节名对不上就抛出带
   「认识哪些列名」的错误，绝不「差不多就填」；csv 用 utf-8-sig / gbk
   依次尝试解码，xlsx 走 openpyxl 读字节流（不落临时文件）；
3. **换算值不当实测**：「结果」表（雷诺校正 ΔT、W、Q_V 等派生量）
   整表忽略，回读后由内核按原始读数重新计算；「轮次」表里取点方式标
   「自动」的轮次把取点留给内核重算（数据与配置一致时结果一致）。

可移植性：不出现任何本机绝对路径——读回时每轮的原始序列被重建成
课程软件同格式的 **CSV 文本**（rounds[i].text），由 server 的
load_rounds 直接解析，不依赖任何磁盘上的 csv 文件。
"""
from __future__ import annotations

import csv
import io
import math
import re
import unicodedata

#: 导出时的工作表名 / csv 小节名（顺序即 exportdata.tables 的顺序）
SHEET_INFO = '说明'
SHEET_ROUNDS = '轮次'
SHEET_SERIES = '温度时间数据'
SHEET_RESULT = '结果'

#: 与 exportdata.PARAM_KEYS 对应：轮次表列名（主键）→ csv 头参数键
COL_TO_PARAM = (
    ('棉线质量', 'cotton_mass(g)'),
    ('可燃物质量', 'combustible_mass(g)'),
    ('镍丝燃前', 'Nickel_before_mass(g)'),
    ('镍丝燃后', 'Nickel_after_mass(g)'),
    ('文件室温', 'room_temperature(K)'),
    ('内筒水体积', 'water_volume(mL)'),
)

ROLE_TEXT = {'标准物质': 'standard', '待测样品': 'sample'}
MODE_TEXT = {'手动': 'manual', '自动': 'auto'}

#: 「轮次」表认识的列名（报错时列给用户看）
ROUNDS_KNOWN = ('轮次序号', '轮次名称', '角色', '主成分', '参与计算', '数据点数',
                '棉线质量 /g', '可燃物质量 /g', '镍丝燃前 /g', '镍丝燃后 /g',
                '文件室温 /K', '内筒水体积 /mL',
                'Start1', 'End1', 'Start2', 'End2', '取点方式',
                '样品质量覆盖 /g', '备注')

#: 课程软件 csv 头里、分析会用的参数键（重建文本时的规范顺序）
PARAM_ORDER = ('room_temperature(K)', 'water_volume(mL)', 'cotton_mass(g)',
               'combustible_mass(g)', 'Nickel_before_mass(g)',
               'Nickel_after_mass(g)')


class ImportDataError(ValueError):
    """数据表读不了（格式不对/缺表/缺列），消息要能直接给用户看。"""


# ---------------------------------------------------------------- 小工具
def _norm(text):
    """表头/键名的归一化形式：全角转半角、去空白、统一小写。"""
    s = unicodedata.normalize('NFKC', str(text if text is not None else ''))
    s = s.replace('（', '(').replace('）', ')').replace('％', '%')
    s = s.replace('\\n', ' ')
    s = re.sub(r'\s+', '', s)
    return s.lower()


def _head_key(text):
    """表头的主键：`棉线质量 /g` → `棉线质量`（单位写法变了也不影响识别）。"""
    return _norm(text).split('/')[0]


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


def _yes(raw):
    if isinstance(raw, bool):
        return raw
    return _text(raw) in ('是', '√', 'Y', 'y', 'true', 'True', 'TRUE', '1')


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
    """→ {sheet 名: [[单元格, …], …]}；只读模式，不写临时文件。"""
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


def _guess_sheets(grids):
    """工作表被改名时按表头内容辨认，返回 {角色: grid}。"""
    out = {}
    for grid in grids.values():
        if not grid or not grid[0]:
            continue
        heads = [_head_key(c) for c in grid[0]]
        joined = '|'.join(h for h in heads if h)
        if not joined:
            continue
        if heads and heads[0] == '项目' and '值' in heads:
            out.setdefault('info', grid)
        elif '轮次序号' in joined and '角色' in joined:
            out.setdefault('rounds', grid)
        elif '轮次序号' in joined and ('δt' in joined or '|t|' in joined):
            out.setdefault('series', grid)
    return out


# ---------------------------------------------------------------- 说明表
def _parse_info(grid, warnings):
    cfg = {}
    raw = {}
    for row in grid or []:
        if len(row) < 2:
            continue
        key = _head_key(row[0])
        if not key or key == '项目':
            continue
        raw[key] = row[1]

    def set_num(key, name):
        val = _num(raw.get(key))
        if val is not None:
            cfg[name] = val

    if _text(raw.get('姓名')):
        cfg['student_name'] = _text(raw['姓名'])
    if _text(raw.get('学号')):
        cfg['student_id'] = _text(raw['学号'])
    if _text(raw.get('实验日期')):
        cfg['date'] = _text(raw['实验日期'])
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
    set_num('大气压强', 'pressure_kPa')
    set_num('内筒水体积', 'water_volume_mL')
    set_num('界面室温', 'temperature_C')
    set_num('水密度', 'water_density')
    set_num('水比热', 'water_capacity')
    set_num('棉线燃烧热', 'cotton_heat')
    set_num('镍丝燃烧热', 'nickel_heat')
    set_num('苯甲酸恒压燃烧焓', 'benzoic_enthalpy')
    set_num('天平允差', 'e_balance')
    set_num('温差仪允差', 'e_temperature')
    set_num('自动寻点阈值σ', 'std_limit')
    uni = _text(raw.get('全部轮次统一室温'))
    if uni:
        cfg['force_temperature'] = _yes(uni)
    pref = _text(raw.get('自动寻点方式')).lower()
    if 'software' in pref or '课程软件' in pref:
        cfg['point_prefer'] = 'software'
    elif 'rise' in pref or '升温段' in pref:
        cfg['point_prefer'] = 'rise'
    elif 'anchor' in pref or '锚点' in pref:
        cfg['point_prefer'] = 'anchor'
    elif pref:
        warnings.append('「自动寻点方式」的取值「%s」不认识，已沿用当前设置'
                        % _text(raw.get('自动寻点方式')))
    return cfg


# ---------------------------------------------------------------- 轮次表
def _round_roles(headers):
    roles = {}
    for j, h in enumerate(headers or []):
        key = _head_key(h)
        if not key:
            continue
        if key.startswith('轮次序号') or key == '序号':
            roles['idx'] = j
        elif key.startswith('轮次名称') or key == '名称':
            roles['name'] = j
        elif key.startswith('角色'):
            roles['role'] = j
        elif key.startswith('主成分'):
            roles['substance'] = j
        elif key.startswith('参与'):
            roles['enabled'] = j
        elif key.startswith('数据点'):
            roles['n'] = j
        elif key.lower() == 'start1':
            roles['p1'] = j
        elif key.lower() == 'end1':
            roles['p2'] = j
        elif key.lower() == 'start2':
            roles['p3'] = j
        elif key.lower() == 'end2':
            roles['p4'] = j
        elif key.startswith('取点'):
            roles['mode'] = j
        elif key.startswith('样品质量'):
            roles['mass'] = j
        elif key.startswith('备注'):
            roles['note'] = j
        else:
            for col, _pkey in COL_TO_PARAM:
                if key.startswith(_norm(col)):
                    roles[_pkey] = j
                    break
    return roles


def _cell(row, roles, name, default=None):
    j = roles.get(name)
    if j is None or j >= len(row):
        return default
    return row[j]


def _parse_substance(text):
    """`蔗糖 C12H22O11 [sucrose]` → 'sucrose'；无括号时按标签/原样回退。"""
    s = _text(text)
    m = re.search(r'\[([^\[\]]+)\]\s*$', s)
    if m:
        return m.group(1).strip()
    try:
        from .analysis import SUBSTANCES
    except Exception:                                # pragma: no cover
        return s or 'sucrose'
    key = _norm(s)
    for k, v in SUBSTANCES.items():
        if _norm(v.get('label') or '') == key or _norm(k) == key:
            return k
    return s or 'sucrose'


def _parse_rounds(grid, warnings):
    if not grid or not grid[0]:
        return []
    headers = grid[0]
    roles = _round_roles(headers)
    if roles.get('idx') is None or roles.get('role') is None:
        raise ImportDataError(
            '「%s」表里找不到「轮次序号」或「角色」列；这张表的表头是：%s；'
            '认识的列名：%s' % (SHEET_ROUNDS,
                             '、'.join(_text(h) for h in headers if _text(h)),
                             '、'.join(ROUNDS_KNOWN)))
    rounds = []
    for raw in grid[1:]:
        if not raw or all(v in (None, '') for v in raw):
            continue
        idx = _num(_cell(raw, roles, 'idx'))
        if idx is None:
            continue
        role_txt = _text(_cell(raw, roles, 'role'))
        role = next((v for k, v in ROLE_TEXT.items() if k in role_txt), None)
        if role is None:
            if '标准' in role_txt:
                role = 'standard'
            elif '样品' in role_txt or not role_txt:
                role = 'sample'
            else:
                warnings.append('第 %g 轮的「角色」写法「%s」不认识，按待测样品处理'
                                % (idx, role_txt))
                role = 'sample'
        pts = [_num(_cell(raw, roles, k)) for k in ('p1', 'p2', 'p3', 'p4')]
        mode = _text(_cell(raw, roles, 'mode'))
        manual = '手动' in mode or MODE_TEXT.get(mode) == 'manual'
        points = [int(p) for p in pts] if manual and all(p is not None for p in pts) \
            else None
        params = {}
        for _col, pkey in COL_TO_PARAM:
            v = _num(_cell(raw, roles, pkey))
            if v is not None:
                params[pkey] = v
        en_raw = _cell(raw, roles, 'enabled')
        rounds.append({
            'index': int(idx),
            'name': _text(_cell(raw, roles, 'name')) or ('第%d轮' % int(idx)),
            'role': role,
            'substance': _parse_substance(_cell(raw, roles, 'substance')),
            # 空单元格按「参与」处理（旧表可能没这一列），明确写「否」才禁用
            'enabled': True if en_raw in (None, '') else _yes(en_raw),
            'sample_mass': _num(_cell(raw, roles, 'mass')),
            'points': points,
            'note': _text(_cell(raw, roles, 'note')),
            '_params': params,
        })
    return rounds


# ---------------------------------------------------------------- 温度时间数据表
def _series_roles(headers):
    roles = {}
    for j, h in enumerate(headers or []):
        key = _head_key(h)
        if not key:
            continue
        if key.startswith('轮次序号'):
            roles.setdefault('idx', j)
        elif key.startswith('轮次名称') or key == '名称':
            roles.setdefault('name', j)
        elif key == '序号':
            roles.setdefault('k', j)
        elif key == 't':
            roles.setdefault('t', j)
        elif key == 'δt' or key.startswith('δt'):
            roles.setdefault('y', j)
    return roles


def _parse_series(grid):
    """→ {轮次序号: {'name':…, 't':[…], 'y':[…]}}；行数不写死。"""
    if not grid or not grid[0]:
        return {}
    headers = grid[0]
    roles = _series_roles(headers)
    if roles.get('idx') is None or roles.get('t') is None or roles.get('y') is None:
        raise ImportDataError(
            '「%s」表里找不到「轮次序号」/「t」/「ΔT」列；表头是：%s；'
            '认识的列名：轮次序号、轮次名称、序号、t /s、ΔT /K'
            % (SHEET_SERIES, '、'.join(_text(h) for h in headers if _text(h))))
    out = {}
    for raw in grid[1:]:
        if not raw or all(v in (None, '') for v in raw):
            continue
        idx = _num(raw[roles['idx']]) if roles['idx'] < len(raw) else None
        t = _num(raw[roles['t']]) if roles['t'] < len(raw) else None
        y = _num(raw[roles['y']]) if roles['y'] < len(raw) else None
        if idx is None or t is None or y is None:
            continue
        g = out.setdefault(int(idx), {'name': '', 't': [], 'y': []})
        nm = _text(raw[roles['name']]) if roles.get('name') is not None \
            and roles['name'] < len(raw) else ''
        if nm and not g['name']:
            g['name'] = nm
        g['t'].append(t)
        g['y'].append(y)
    return out


def _round_text(params, t, y):
    """重建课程软件同格式的 CSV 文本（参数头 + time 表头 + 读数行）。

    数字用 repr（最短可回读表示），float(repr(x)) == x，逐位一致。
    """
    lines = []
    for key in PARAM_ORDER:
        v = params.get(key)
        if v is not None:
            lines.append('%s,%r' % (key, float(v)))
    lines.append('time(s),Delta_T(K)')
    for a, b in zip(t, y):
        lines.append('%r,%r' % (a, b))
    return '\n'.join(lines) + '\n'


# ---------------------------------------------------------------- csv 分段表
SECTION_RE = re.compile(r'^【(.+)】$')


def _read_csv_sections(raw):
    text = _decode(raw)
    rows = list(csv.reader(io.StringIO(text)))
    sections = {}
    cur = None
    for r in rows:
        if not r or all(not str(c).strip() for c in r):
            continue
        m = SECTION_RE.match(str(r[0]).strip())
        if m:
            cur = _norm(m.group(1))
            sections[cur] = []
            continue
        if cur is not None:
            sections[cur].append(r)
    if not sections:
        raise ImportDataError(
            '这张 csv 不像本工具导出的数据表（没有找到【%s】/【%s】小节标记）'
            % (SHEET_ROUNDS, SHEET_SERIES))
    return {k: v for k, v in sections.items() if v}


# ---------------------------------------------------------------- 对外接口
def read(name, raw, base_rounds=None):
    """把一份数据表读成 dict(data/config/info/warnings)。

    参数
    ----
    name : 文件名（用来判 xlsx / csv；没有后缀时看内容头）
    raw  : 文件字节
    base_rounds : 当前界面上的轮次列表（[{name, file, …}]）。
                  表里某轮没有温度-时间数据时，沿用同序号/同名轮的
                  现有文件，绝不静默丢数据。

    返回的 data = {'rounds': [round…]}；round 形如 default_round()，
    其中 text 是重建出的课程软件 CSV 文本（有原始读数时），
    file 一律置 None —— 表里没有、也不该有本机绝对路径。
    """
    if not raw:
        raise ImportDataError('文件是空的：%s' % (name or '(未命名)'))
    fmt = _fmt_of(name, raw)
    warnings = []
    base_rounds = [r for r in (base_rounds or []) if isinstance(r, dict)]

    if fmt == 'csv':
        sections = _read_csv_sections(raw)
        info_grid = sections.get(_norm(SHEET_INFO))
        rounds_grid = sections.get(_norm(SHEET_ROUNDS))
        series_grid = sections.get(_norm(SHEET_SERIES))
        if rounds_grid is None or series_grid is None:
            raise ImportDataError(
                'csv 里缺少【%s】或【%s】小节（现有小节：%s）。'
                '请用本工具「导出数据表 .csv / .xlsx」生成的文件回读。'
                % (SHEET_ROUNDS, SHEET_SERIES,
                   '、'.join(sections.keys())))
        grids = {}
    else:
        grids = _read_xlsx(raw)
        info_grid = _find_sheet(grids, SHEET_INFO)
        rounds_grid = _find_sheet(grids, SHEET_ROUNDS)
        series_grid = _find_sheet(grids, SHEET_SERIES)
        if rounds_grid is None or series_grid is None:
            guess = _guess_sheets(grids)
            guessed = []
            if rounds_grid is None and guess.get('rounds') is not None:
                rounds_grid = guess['rounds']
                guessed.append(SHEET_ROUNDS)
            if series_grid is None and guess.get('series') is not None:
                series_grid = guess['series']
                guessed.append(SHEET_SERIES)
            if info_grid is None and guess.get('info') is not None:
                info_grid = guess['info']
                guessed.append(SHEET_INFO)
            if guessed:
                warnings.append('有工作表被改名，已按表头内容辨认：%s'
                                % '、'.join(guessed))
            if rounds_grid is None and series_grid is None:
                raise ImportDataError(
                    '这个工作簿里找不到「%s」和「%s」表（现有工作表：%s）。'
                    '请用本工具导出的「数据表 .xlsx / .csv」回读，'
                    '或在「数据轮次」里照常选择课程软件导出的 csv。'
                    % (SHEET_ROUNDS, SHEET_SERIES, '、'.join(grids.keys())))

    cfg = _parse_info(info_grid, warnings) if info_grid else {}
    if not info_grid:
        warnings.append('数据表里没有「%s」表/小节，实验条件沿用当前界面的值'
                        % SHEET_INFO)

    parsed_rounds = _parse_rounds(rounds_grid, warnings) if rounds_grid else []
    series = _parse_series(series_grid) if series_grid else {}
    if not parsed_rounds:
        raise ImportDataError('「%s」表里没有任何轮次行' % SHEET_ROUNDS)

    # 每轮：有读数就重建 CSV 文本；没有读数（旧表漏行/被删）时沿用当前
    # 界面上同序号或同名轮次的文件，并在 warnings 里说明。
    rounds_out = []
    used_series = set()
    total_points = 0
    for r in parsed_rounds:
        out = {
            'index': r['index'],
            'enabled': r['enabled'],
            'role': r['role'],
            'name': r['name'],
            'substance': r['substance'],
            'file': None,
            'text': None,
            'params': {},
            'points': r['points'],
            'sample_mass': r['sample_mass'],
            'note': r['note'],
        }
        g = series.get(r['index'])
        if g and len(g['t']) >= 2:
            out['text'] = _round_text(r['_params'], g['t'], g['y'])
            used_series.add(r['index'])
            total_points += len(g['t'])
            if r['points'] is None:
                warnings.append('第 %d 轮「%s」的取点方式是自动，'
                                '拟合区间将由内核重新寻点'
                                % (r['index'], r['name']))
        else:
            twin = next((b for b in base_rounds
                         if b.get('index') == r['index'] or
                         (b.get('name') and b.get('name') == r['name'])), None)
            if twin and (twin.get('file') or twin.get('text')):
                out['file'] = twin.get('file')
                out['text'] = twin.get('text')
                out['params'] = dict(twin.get('params') or {})
                warnings.append('第 %d 轮「%s」在数据表里没有温度-时间读数，'
                                '已沿用当前界面该轮的数据来源'
                                % (r['index'], r['name']))
            else:
                warnings.append('第 %d 轮「%s」没有温度-时间读数，'
                                '请在界面上重新选择该轮的数据文件'
                                % (r['index'], r['name']))
        rounds_out.append(out)

    if not any(r['text'] or r['file'] for r in rounds_out):
        raise ImportDataError('数据表里没有任何一轮带原始读数，无法回读重算')
    if not any(r['enabled'] and (r['text'] or r['file']) for r in rounds_out):
        raise ImportDataError('数据表里没有任何「参与计算」且有读数的轮次，'
                              '无法标定量热计常数')

    info = dict(
        sheets=[n for n in (SHEET_INFO, SHEET_ROUNDS, SHEET_SERIES, SHEET_RESULT)
                if (fmt == 'csv' and sections.get(_norm(n)))
                or (fmt != 'csv' and _find_sheet(grids, n))],
        format=fmt,
        counts={'rounds': len(rounds_out),
                'series_rounds': len(used_series),
                'points': total_points},
        enabled=sum(1 for r in rounds_out if r['enabled']),
        standard=sum(1 for r in rounds_out if r['role'] == 'standard'),
        manual_points=sum(1 for r in rounds_out if r['points']),
    )
    return dict(data={'rounds': rounds_out}, config=cfg, info=info,
                warnings=warnings)


def read_path(path, base_rounds=None):
    """文件路径版本（服务端从数据目录读文件时用）。"""
    import os
    with open(path, 'rb') as fh:
        raw = fh.read()
    return read(os.path.basename(path), raw, base_rounds)
