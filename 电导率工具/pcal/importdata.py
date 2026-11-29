# -*- coding: utf-8 -*-
"""把电导率导出的数据表（.xlsx / .csv）重新读回界面与计算内核。

与 `exportdata.py` 严格成对：导出是「读数 + 配置 → 表」，这里是「表 → 读数 +
配置」。用途是「上个星期导出的数据表，今天想改一个读数」「换台电脑继续做报告」
——不用再手工把 40 多个读数敲一遍。

三条设计口径（照表面吸附工具 v1.3.8 验收过的清单）：

1. **列数/行数不写死**：每种溶液有几个浓度瓶、组合式有几个加减项，全部由
   **表里的行**决定，1 瓶或 8 瓶、新物种（NaCl/HCl）或旧物种（NaNO₃/HNO₃）
   都照常读回；csv 长表按「区块」列分流，与 xlsx 同口径；
2. **只认导出格式，不认识就报错**：表头对不上就抛出带「认识哪些列名」的错误，
   绝不「差不多就填」——静默填错的数据比缺数据难发现得多。表里没有的项
   （如旧版导出漏掉的基础数据行）**沿用当前值**，不静默清空；
3. **换算值不当实测**：「结果」表（Λm∞ / K° / 拟合参数）由原始量换算而来，
   回读端**一概不读**，让内核用 κ、c 重新换算；否则报告的不确定度会被
   导出时的舍入污染（平白变小）。

可移植性：不出现任何本机绝对路径；``data_dir`` / ``shared_path`` /
``shared_index`` 与共享数据的组内统计**不进表也不回填**——回读不能让
别人的数据悄悄流进组内统计口径。xlsx 走 openpyxl 读字节流（不落临时文件），
csv 用 utf-8-sig / gbk 依次尝试解码。
"""
from __future__ import annotations

import csv
import io
import math
import re
import unicodedata

from . import conduct
from .exportdata import (CSV_HEAD, GROUP_ROW_LABEL, INFO_NUM_ROWS,
                         INFO_TEXT_ROWS, SCALAR_ROWS, SEC_BASE, SEC_COMBO,
                         SEC_INFO, SEC_SOL)

#: 导出时的工作表名（顺序即 exportdata.tables 的顺序）
SHEET_INFO = '说明'
SHEET_BASE = '基础数据'
SHEET_SOLUTIONS = '测量数据'
SHEET_COMBO = '组合式'

class ImportDataError(ValueError):
    """数据表读不了（格式不对/缺表/缺列），消息要能直接给用户看。"""


# ---------------------------------------------------------------- 小工具
def _norm(text):
    """表头/键名的归一化形式：全角转半角、去空白、小写（下标 ₃→3）。"""
    s = unicodedata.normalize('NFKC', str(text if text is not None else ''))
    s = s.replace('（', '(').replace('）', ')').replace('％', '%')
    s = s.replace('\\n', ' ')
    s = re.sub(r'\s+', '', s)
    return s.lower()


def _head_key(text):
    """表头/项目名的主键：`κ / (S·m⁻¹)` → `κ`（单位写法变了也不影响识别）。"""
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


def _cellstr(v):
    """读数单元格 → 数据模型里的原始值：**字符串原样保留**（末位 0 的
    有效位纪律靠它），数字转成不带浮点噪声的字符串。空 → ''。"""
    if v is None or isinstance(v, bool):
        return ''
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (int, float)):
        f = float(v)
        if not math.isfinite(f):
            return ''
        if f == int(f) and abs(f) < 1e15:
            return str(int(f))
        return repr(f)
    return str(v)


def _scalar(v, coerce=False):
    """标量字段（温度/常数…）→ 数据模型值。
    xlsx：数字保持 float、字符串保持字符串（与磁盘 JSON 逐位一致）；
    csv：一切都是字符串，能按数字解析就转 float（导出时本来就是数字）。"""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else None
    s = str(v).strip()
    if not s:
        return None
    if coerce:
        try:
            f = float(s)
        except ValueError:
            return s
        return f if math.isfinite(f) else s
    return s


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


# 物种名反查：'NaNO₃'（下标）/ 'NaNO3' / 'nano3' 都认。
_SPECIES_LOOKUP = {}
for _k in tuple(conduct.SPECIES_ORDER) + ('NaNO3', 'HNO3'):
    _SPECIES_LOOKUP[_norm(_k)] = _k
    _SPECIES_LOOKUP[_norm(conduct.SPECIES_LABEL.get(_k, _k))] = _k


def _species_key(raw):
    text = _text(raw)
    if not text:
        return ''
    return _SPECIES_LOOKUP.get(_norm(text), text)


# 封面/基础数据的键映射（与 exportdata 同源生成）
_INFO_TEXT_KEYS = {_head_key(lbl): key for lbl, key in INFO_TEXT_ROWS}
_INFO_NUM_KEYS = {_head_key(lbl): key for lbl, key in INFO_NUM_ROWS}
_BASE_KEYS = {_head_key(lbl): key for lbl, key, _u in SCALAR_ROWS}
_GROUP_KEY = _head_key(GROUP_ROW_LABEL)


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


def _guess_sheets(grids):
    """工作表被改名时按表头内容辨认，返回 {角色: grid}。"""
    out = {}
    for grid in grids.values():
        if not grid or not grid[0]:
            continue
        keys = [_head_key(c) for c in grid[0]]
        keys = [k for k in keys if k]
        if not keys:
            continue
        if any(k.startswith('物种') for k in keys) and \
                any(k.startswith('浓度') or k == 'c' for k in keys):
            out.setdefault('solutions', grid)
        elif any(k.startswith('角色') for k in keys):
            out.setdefault('combo', grid)
        elif any(k.startswith('项目') for k in keys):
            if any(k.startswith('姓名') or k.startswith('实验日期')
                   or k.startswith('读数口径') for k in keys):
                out.setdefault('info', grid)
            elif any(k.startswith('实验温度') or '去离子水' in k
                     or '温度补偿' in k for k in keys):
                out.setdefault('base', grid)
    return out


# ---------------------------------------------------------------- 各表解析
def _grid_pairs(grid):
    """项目/值 型工作表 → {主键: 值单元格}（第一列是键，第二列是值）。"""
    raw = {}
    for row in grid or []:
        if len(row) < 2:
            continue
        key = _head_key(row[0])
        if not key or key == _head_key('项目'):
            continue
        raw[key] = row[1]
    return raw


def _parse_info(grid):
    """说明表 → config 片段。只收封面字段；「实验/读数口径/共享数据/导出时间」
    等说明行**有意忽略**，data_dir/shared_* 根本不在表里（导出端就没写）。"""
    cfg = {}
    raw = _grid_pairs(grid)
    for key, name in _INFO_TEXT_KEYS.items():
        text = _text(raw.get(key))
        if text:
            cfg[name] = text
    for key, name in _INFO_NUM_KEYS.items():
        val = _num(raw.get(key))
        if val is not None:
            cfg[name] = val
    group_txt = _text(raw.get(_GROUP_KEY))
    if group_txt:
        parts = [p.strip() for p in group_txt.split('/')]
        if len(parts) >= 2:
            if parts[0]:
                cfg['group'] = parts[0]
            if parts[1]:
                cfg['group_no'] = parts[1]
        else:
            cfg['group'] = group_txt
    return cfg


def _parse_base(grid, warnings, coerce=False):
    """基础数据表 → data 标量片段。空单元格跳过（沿用当前值），绝不填 0。

    coerce=True（csv）：csv 里一切都是字符串，能按数字解析就转 float，
    与导出前的数字类型保持一致。
    """
    patch = {}
    raw = _grid_pairs(grid)
    for key, name in _BASE_KEYS.items():
        if key not in raw:
            warnings.append('基础数据表里缺「%s」这一行，沿用当前值'
                            % _flip_key(name))
            continue
        val = _scalar(raw[key], coerce=coerce)
        if val is not None:
            patch[name] = val
    return patch


_BASE_LABEL = {key: lbl for lbl, key, _u in SCALAR_ROWS}


def _flip_key(name):
    return _BASE_LABEL.get(name, name)


def _parse_solutions(grid, warnings):
    """测量数据表 → {物种: {'conc': […], 'kappa': […]}}。

    瓶数由**行数**决定（不写死 5 瓶）；同一物种中间遇到 conc/kappa 全空的行
    即视为该物种结束（Excel 里的尾行留白不该变成空读数）。
    """
    headers = grid[0] if grid else []
    keys = [_head_key(h) for h in headers]
    lab = c = kap = None
    for j, k in enumerate(keys):
        if lab is None and k.startswith('物种'):
            lab = j
        elif (c is None and (k == 'c' or k.startswith('浓度'))):
            c = j
        elif kap is None and (k.startswith('κ') or k.startswith('kappa')):
            kap = j
    if lab is None or c is None or kap is None:
        raise ImportDataError(
            '「%s」表里找不到 物种/浓度/κ 列；认识这些列名：物种、瓶号、'
            '浓度 c、κ（带不带单位都行）；实际表头是：%s'
            % (SHEET_SOLUTIONS, '、'.join(_text(h) for h in headers if _text(h))))
    out = {}
    unknown = []
    for raw in grid[1:]:
        if not raw or all(v in (None, '') for v in raw):
            continue
        sp = _species_key(raw[lab] if lab < len(raw) else '')
        if not sp:
            break
        ct = _cellstr(raw[c] if c < len(raw) else '')
        kt = _cellstr(raw[kap] if kap < len(raw) else '')
        if not ct and not kt:
            continue
        if sp not in conduct.SPECIES_ORDER and sp not in unknown:
            unknown.append(sp)
        slot = out.setdefault(sp, {'conc': [], 'kappa': []})
        slot['conc'].append(ct)
        slot['kappa'].append(kt)
    for sp in unknown:
        warnings.append('物种「%s」不在本版默认物种里（可能是旧口径数据），'
                        '按原名读入；组合式若指向它，内核会自行校验并退回默认组合'
                        % sp)
    return {sp: v for sp, v in out.items() if v['conc'] or v['kappa']}


def _parse_combo(grid):
    """组合式表 → data['combo']；角色列认「加项/减项」（add/sub 也行）。"""
    headers = grid[0] if grid else []
    keys = [_head_key(h) for h in headers]
    role = sp = None
    for j, k in enumerate(keys):
        if role is None and k.startswith('角色'):
            role = j
        elif sp is None and k.startswith('物种'):
            sp = j
    if role is None or sp is None:
        raise ImportDataError(
            '「%s」表里找不到 角色/物种 列；实际表头是：%s'
            % (SHEET_COMBO, '、'.join(_text(h) for h in headers if _text(h))))
    combo = {'add': [], 'sub': []}
    for raw in grid[1:]:
        if not raw or all(v in (None, '') for v in raw):
            continue
        r = _text(raw[role] if role < len(raw) else '')
        key = _species_key(raw[sp] if sp < len(raw) else '')
        if not key:
            continue
        if r.startswith('加') or _norm(r) == 'add':
            combo['add'].append(key)
        elif r.startswith('减') or _norm(r) == 'sub':
            combo['sub'].append(key)
    if not combo['add'] and not combo['sub']:
        return None
    return combo


# ---------------------------------------------------------------- csv 长表
def _read_csv(raw, warnings):
    """导出得到的 csv：按「区块」列分流回四个表，可完整回读。"""
    text = _decode(raw)
    rows = [r for r in csv.reader(io.StringIO(text))
            if r and any(str(c).strip() for c in r)]
    if not rows:
        raise ImportDataError('csv 是空的')
    head = [_head_key(c) for c in rows[0]]
    if not any(h.startswith('区块') for h in head):
        raise ImportDataError(
            '这张 csv 不像本工具导出的数据表（首行没有「区块」列）；'
            '认识的列名：%s；实际首行：%s'
            % ('、'.join(_text(c) for c in CSV_HEAD[:3]),
               '、'.join(_text(c) for c in rows[0][:5])))
    col = {}
    for j, h in enumerate(head):
        if h.startswith('区块'):
            col['sec'] = j
        elif h.startswith('项目'):
            col['item'] = j
        elif h.startswith('序号') or h == '瓶号':
            col['idx'] = j
        elif h == 'c' or h.startswith('浓度'):
            col['c'] = j
        elif h.startswith('κ') or h.startswith('kappa'):
            col['k'] = j
        elif h.startswith('值'):
            col['val'] = j
    if 'sec' not in col or 'item' not in col:
        raise ImportDataError('csv 首行里找不到「区块」或「项目」列')
    info, base, sols, combo = [], [], [], []
    cur = {}
    for r in rows[1:]:
        sec = _text(r[col['sec']]) if col['sec'] < len(r) else ''
        item = _text(r[col['item']]) if col['item'] < len(r) else ''
        get = lambda k: (r[col[k]] if k in col and col[k] < len(r) else '')

        def row2():
            return [item, get('val')]

        if sec == SEC_INFO:
            info.append(row2())
        elif sec == SEC_BASE:
            base.append([item, get('val')])
        elif sec == SEC_SOL:
            sols.append([item, get('idx'), get('c'), get('k')])
        elif sec == SEC_COMBO:
            combo.append([item, get('val'), get('idx')])
        elif not cur:
            warnings.append('csv 里有未知区块「%s」，已跳过' % (sec or '（空）'))
    grids = {
        SHEET_INFO: [[None, None]] + info,
        SHEET_BASE: [[None, None]] + base,
        SHEET_SOLUTIONS: [['物种', '瓶号', '浓度 c / (mol·m⁻³)',
                           'κ / (S·m⁻¹)']] + sols,
        SHEET_COMBO: [['角色', '物种', '序号']] +
                     [[c[0], c[1], c[2]] for c in combo],
    }
    return grids


# ---------------------------------------------------------------- 对外接口
def read(name, raw, base_data=None):
    """把一份数据表读成 (data, config, info)。

    参数
    ----
    name : 文件名（用来判 xlsx / csv；没有后缀时看内容头）
    raw  : 文件字节
    base_data : 当前界面/磁盘里的数据；表里没有的项沿用这里的值，
                **绝不静默清空**（旧版导出的表本来就可能缺行）。

    → dict(data=…, config=…, info=…, warnings=[…])
    """
    if not raw:
        raise ImportDataError('文件是空的：%s' % (name or '(未命名)'))
    fmt = _fmt_of(name, raw)
    warnings = []
    data = dict(base_data or {})

    if fmt == 'csv':
        grids = _read_csv(raw, warnings)
        coerce_scalar = True
    else:
        grids = _read_xlsx(raw)
        coerce_scalar = False

    info_grid = _find_sheet(grids, SHEET_INFO)
    base_grid = _find_sheet(grids, SHEET_BASE)
    sol_grid = _find_sheet(grids, SHEET_SOLUTIONS)
    combo_grid = _find_sheet(grids, SHEET_COMBO)

    # 工作表名对不上时**逐表**按表头内容辨认（只改了一两个名字也要补得上）。
    if info_grid is None or base_grid is None or \
            sol_grid is None or combo_grid is None:
        guess = _guess_sheets(grids)
        guessed = []
        for role, grid, sheet in (('info', info_grid, SHEET_INFO),
                                  ('base', base_grid, SHEET_BASE),
                                  ('solutions', sol_grid, SHEET_SOLUTIONS),
                                  ('combo', combo_grid, SHEET_COMBO)):
            if grid is None and guess.get(role) is not None:
                if role == 'info':
                    info_grid = guess[role]
                elif role == 'base':
                    base_grid = guess[role]
                elif role == 'solutions':
                    sol_grid = guess[role]
                else:
                    combo_grid = guess[role]
                guessed.append(sheet)
        if guessed:
            warnings.append('有工作表被改名，已按表头内容辨认：%s'
                            % '、'.join(guessed))

    if sol_grid is None:
        raise ImportDataError(
            '这个工作簿里找不到「%s」表（现有工作表：%s）。'
            '请用本工具导出的「数据表 .xlsx / .csv」回读。'
            % (SHEET_SOLUTIONS, '、'.join(grids.keys())))

    cfg = _parse_info(info_grid) if info_grid is not None else {}
    if info_grid is None:
        warnings.append('数据表里没有「%s」表，封面字段（姓名/学号/日期/室温/'
                        '气压）沿用当前值' % SHEET_INFO)

    # 基础数据：表里有什么就覆盖什么，缺的沿用 base_data
    sols = _parse_solutions(sol_grid, warnings)
    if not sols:
        raise ImportDataError('「%s」表里没有读到任何浓度点' % SHEET_SOLUTIONS)

    merged_sols = dict(data.get('solutions') or {})
    merged_sols.update(sols)
    kept = [conduct.SPECIES_LABEL.get(k, k)
            for k in merged_sols if k in (data.get('solutions') or {})
            and k not in sols]
    if kept:
        warnings.append('数据表里没有这些物种的读数（沿用当前值）：%s'
                        % '、'.join(kept))
    data['solutions'] = merged_sols

    if base_grid is not None:
        for name_, val in _parse_base(base_grid, warnings,
                                      coerce=coerce_scalar).items():
            data[name_] = val
    else:
        warnings.append('数据表里没有「%s」表，温度/κw/电导池常数等条件'
                        '沿用当前值' % SHEET_BASE)

    if combo_grid is not None:
        combo = _parse_combo(combo_grid)
        if combo:
            data['combo'] = combo
    if 'combo' not in data and data.get('solutions'):
        warnings.append('数据表里没有组合式，Λm∞(HAc) 将按默认组合计算')

    # 「结果」表（换算值）刻意不读：κ/c 交给内核重新换算（见模块头口径 3）。
    info = dict(
        sheets=[n for n in (SHEET_INFO, SHEET_BASE, SHEET_SOLUTIONS,
                            SHEET_COMBO, '结果') if _find_sheet(grids, n)],
        format=fmt,
        counts={conduct.SPECIES_LABEL.get(k, k): len(v['conc'])
                for k, v in sols.items()},
        combo=data.get('combo'),
    )
    return dict(data=data, config=cfg, info=info, warnings=warnings)


def read_path(path, base_data=None):
    """文件路径版本（服务端从数据目录读文件时用）。"""
    import os
    with open(path, 'rb') as fh:
        raw = fh.read()
    return read(os.path.basename(path), raw, base_data)
