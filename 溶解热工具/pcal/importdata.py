# -*- coding: utf-8 -*-
"""把导出的数据表（.xlsx / .csv）重新读回界面与计算内核 —— `exportdata.py` 的反向。

用途：上周导出的表今天想改一个取点、换台电脑接着做报告、把别人发的数据表直接
读进来重算 —— 不用再手工把上千行温度读数敲一遍，也不用守着原来的 csv 不放。

三条设计口径（与 ``importdata.py`` 的母本一致）：

1. **行数 / 列数不写死**：轮次数取自「轮次」表，每轮的采样点数取自「曲线」表；
   ``Start n`` / ``End n`` 的列名按表头里的数字配对，段数变了也认得出来。
2. **只认导出格式，不认识就报错**：表头对不上就抛「认识哪些列名 / 实际表头是什么」，
   绝不「差不多就填」—— 静默填错的数据比缺数据难发现得多。
3. **换算值不当实测**：「结果」表里的雷诺校正 ΔT、Q、n₀、Q_s、拟合 Q_s⁰ 全是派生量，
   **读回时整张表不读**，只把「曲线」里的原始 t–ΔT 交给内核重算。
   否则用户改了一个取点，报告里仍是导出时那份旧 ΔT。

还有一条本模块特有的：**原始曲线写回 ``round.text``**。溶解热的读数本来在课程软件
导出的 csv 里，换台机器那个路径就没了；``load_rounds`` 支持带内联文本，所以回读时
把曲线还原成课程软件的 csv 文本，表本身就是一份自足的数据。

可移植性：不出现任何本机绝对路径；xlsx 走 openpyxl 读字节流（不落临时文件），
csv 用 utf-8-sig / gbk 依次尝试解码。
"""
from __future__ import annotations

import csv
import io
import math
import os
import re
import unicodedata

from . import exportdata

#: 课程软件数据文件头里最少要有这么多点，否则 parse_dissolution_csv 会拒收
MIN_POINTS = 20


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
    """表头的主键：``加热前电阻 R1 /Ω`` → ``加热前电阻r1``（单位写法变了也不影响识别）。"""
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


def _int(v):
    val = _num(v)
    if val is None:
        return None
    return int(round(val))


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


def _pad(grid):
    """把每行补齐到表头宽度：Excel 尾列留白时 openpyxl 会给短行，省得到处判长度。"""
    grid = [list(r) for r in (grid or [])]
    if not grid:
        return []
    width = max(len(r) for r in grid)
    return [r + [None] * (width - len(r)) for r in grid]


def _cell(row, j):
    return row[j] if j is not None and j < len(row) else None


# ---------------------------------------------------------------- 读文件 → grids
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
            grids[str(ws.title).strip()] = _pad([list(r) for r in
                                                 ws.iter_rows(values_only=True)])
    finally:
        wb.close()
    if not grids:
        raise ImportDataError('工作簿里没有任何工作表')
    return grids


def _read_csv_grids(raw):
    """分节 csv → {表名: 网格}；没有分节标记就说明不是本工具导出的表。"""
    rows = [r for r in csv.reader(io.StringIO(_decode(raw)))
            if r and any(_text(c) for c in r)]
    if not rows:
        raise ImportDataError('csv 是空的')
    mark = _norm(exportdata.SECTION_MARK)
    grids, cur = {}, None
    for row in rows:
        first = _norm(row[0])
        if first == mark:
            cur = _text(row[1]) if len(row) > 1 else ''
            if not cur:
                raise ImportDataError('csv 里有一行「%s」但没写表名'
                                      % exportdata.SECTION_MARK)
            grids[cur] = []
            continue
        if first.startswith('#'):                # 横幅/注释行
            continue
        if cur is None:
            continue
        grids[cur].append(list(row))
    if not grids:
        raise ImportDataError(
            '这张 csv 里没有「%s,<表名>」的分节标记，不是本工具导出的数据表。'
            '请导出时选 .csv（会带上说明/轮次/曲线/结果四节），或改用 .xlsx 数据表回读。'
            % exportdata.SECTION_MARK)
    for name in grids:
        grids[name] = _pad(grids[name])
    return grids


def _find_sheet(grids, want):
    key = _norm(want)
    for name, grid in grids.items():
        if _norm(name) == key:
            return grid
    return None


def _looks_like(grid, need):
    """表头（去单位后）里是否含齐 ``need`` 这几列。"""
    if not grid:
        return False
    keys = {_head_key(c) for c in grid[0]}
    return all(_head_key(n) in keys for n in need)


def _guess_sheets(grids):
    """工作表被改名时按表头内容辨认，返回 {角色: 表名}。"""
    out = {}
    for name, grid in grids.items():
        if not grid:
            continue
        if _looks_like(grid, ['项目', '值']):
            out.setdefault('info', name)
        elif _looks_like(grid, ['Start1', 'End3', '数据文件']):
            out.setdefault('rounds', name)
        elif _looks_like(grid, ['轮次', 't', 'ΔT']):
            out.setdefault('curve', name)
        elif _looks_like(grid, ['轮次', 'Q']):
            out.setdefault('result', name)
    return out


# ---------------------------------------------------------------- 列角色
def _column_map(headers, columns):
    """表头 → {列号: (归属, 参数, 类型)}；顺带报出没认出来的列名。

    ``columns`` 是 ``exportdata.ROUND_COLUMNS`` 那种 (标签, 归属, 参数, 类型) 元组。
    """
    spec = {}
    for label, slot, arg, kind in columns:
        spec[_head_key(label)] = (slot, arg, kind)
    roles, unknown = {}, []
    for j, h in enumerate(headers):
        key = _head_key(h)
        if not key:
            continue
        if key in spec:
            roles[j] = spec[key]
        else:
            unknown.append(_text(h))
    return roles, unknown


def _require(roles, slot, sheet, columns):
    if not any(v[0] == slot for v in roles.values()):
        label = next((c[0] for c in columns if c[1] == slot), slot)
        raise ImportDataError(
            '「%s」表里找不到「%s」这一列。本工具认识的列名：%s'
            % (sheet, label, '、'.join(c[0] for c in columns)))


# ---------------------------------------------------------------- 说明表
def _solute_key_by_label(label):
    """把「硝酸钾 KNO3」这种显示名换回 config 里的键；认不出返回 None。"""
    want = _norm(label)
    if not want:
        return None
    try:
        from . import analysis as _A
    except Exception:                              # pragma: no cover
        return None
    for key, sub in (_A.SUBSTANCES or {}).items():
        if want in (_norm(key), _norm(sub.get('label')), _norm(sub.get('tex_label'))):
            return key
    return None


def _point_source_of(text):
    low = _norm(text)
    if not low:
        return None
    if 'auto' in low or '自动' in low:
        return 'auto'
    if 'file' in low or '课程软件' in low or '记录' in low:
        return 'file'
    return None


def _known_note_keys():
    """说明表里「只读展示」那些行的归一化标签（从导出端现取，不抄第二份名单）。"""
    try:
        ctx = {'rounds': [], 'total_points': 0}
        return {_head_key(label) for label, _v in exportdata._notes(ctx)}
    except Exception:                              # pragma: no cover
        return set()


def _parse_info(grid, warnings):
    """说明表（项目 / 值）→ config 片段。

    表里**有这一行**才回填（数值留空就是 None，比如「室温」留空 = 按文件里的室温），
    没有这一行才沿用当前值 —— 旧版导出的表本来就少几行，读回来不该把用户的
    设置清空。
    """
    raw, label_of = {}, {}
    for row in grid or []:
        if len(row) < 2:
            continue
        key = _head_key(row[0])
        if key and key != _head_key('项目'):
            raw.setdefault(key, row[1])
            label_of[key] = _text(row[0])
    cfg = {}
    known = {_head_key(label) for label, _k, _t in exportdata.INFO_FIELDS}
    for label, key, kind in exportdata.INFO_FIELDS:
        hk = _head_key(label)
        if hk not in raw:
            continue
        val = raw[hk]
        if kind == 'group':
            parts = [p.strip() for p in _text(val).split('/')]
            if parts and parts[0]:
                cfg['group'] = parts[0]
            if len(parts) > 1 and parts[1]:
                cfg['group_no'] = parts[1]
        elif kind == 'bool':
            cfg[key] = _yes(val)
        elif kind == 'num':
            cfg[key] = _num(val)
        elif kind == 'solute':
            got = _solute_key_by_label(val)
            if got:
                cfg['solute'] = got
            else:
                warnings.append('说明表里的溶质「%s」不在本工具的预设名单里，'
                                '沿用界面上当前选的溶质（式量按表里的值）'
                                % _text(val))
        elif kind == 'point':
            got = _point_source_of(val)
            if got:
                cfg['point_source'] = got
            else:
                warnings.append('说明表里的取点方式「%s」看不懂，沿用界面上当前选项'
                                % _text(val))
        else:
            txt = _text(val)
            if txt:
                cfg[key] = txt
    left = [label_of[k] for k in raw
            if k not in known and k not in _known_note_keys() and _text(raw[k])]
    if left and warnings is not None:
        warnings.append('说明表里有几行看不懂，已忽略（这几项沿用界面上的值）：%s'
                        % '、'.join(left[:6]))
    return cfg


# ---------------------------------------------------------------- 曲线表
def _parse_curve(grid, warnings):
    """曲线表 → {轮次序号: {'t': […], 'y': […]}}，行数不写死。"""
    if not grid:
        return {}
    headers = grid[0]
    roles = {}
    for j, h in enumerate(headers):
        key = _head_key(h)
        for label, slot in exportdata.CURVE_COLUMNS:
            if key == _head_key(label):
                roles[slot] = j
                break
    # 轮次列可以省（只导了一轮、或用户删了那列），但 t / ΔT 两列必须在
    if 't' not in roles or 'y' not in roles:
        raise ImportDataError(
            '「曲线」表里找不到 t 或 ΔT 列（现有表头：%s）；本工具认识的列名：%s'
            % ('、'.join(_text(h) for h in headers if _text(h)),
               '、'.join(c[0] for c in exportdata.CURVE_COLUMNS)))
    out, last = {}, None
    for row in grid[1:]:
        idx = _int(_cell(row, roles.get('index'))) if 'index' in roles else None
        if idx is None:
            idx = last                     # 轮次列留白：视为接着上一轮
        if idx is None:
            continue
        t, y = _num(_cell(row, roles.get('t'))), _num(_cell(row, roles.get('y')))
        if t is None or y is None:
            continue
        last = idx
        slot = out.setdefault(int(idx), {'t': [], 'y': []})
        slot['t'].append(t)
        slot['y'].append(y)
    if not out:
        warnings.append('「曲线」表里没读到任何有效读数')
    return out


# ---------------------------------------------------------------- 轮次表
def _resolve_file(basename, base_rounds, data_dir):
    """表里只写文件名（不写本机绝对路径），读回时按下面的顺序找回路径：

    1. 界面上已有的同一轮 / 同名轮次的路径；
    2. 当前数据目录（含子目录）里的同名文件；
    3. 找不到就原样返回文件名 —— 表自带曲线，不依赖这个路径也能算。
    """
    name = _text(basename)
    if not name:
        return None
    for b in base_rounds or []:
        p = (b or {}).get('file')
        if p and os.path.basename(str(p).replace('\\', '/')) == name:
            return p
    d = _text(data_dir)
    if d and os.path.isdir(d):
        direct = os.path.join(d, name)
        if os.path.isfile(direct):
            return os.path.abspath(direct)
        try:
            from . import dataloc
            for rel in dataloc.list_data_files(d):
                if os.path.basename(rel) == name:
                    return os.path.abspath(os.path.join(d, rel))
        except OSError:
            pass
    return name


def _round_text(params, curve):
    """把「轮次」表的参数 + 「曲线」表的读数还原成课程软件的 csv 文本。

    有了它，回读后的这一轮**不再依赖原来那个数据文件**：换台电脑、原文件被删、
    或者数据表是别人发过来的，都能照样算出同一份结果。
    """
    if not curve or len(curve.get('t') or []) < MIN_POINTS:
        return ''
    lines = []
    for key in exportdata.PARAM_KEYS:
        if key in params and params[key] is not None:
            lines.append('%s,%s' % (key, params[key]))
    for key, val in sorted(params.items()):
        if key not in exportdata.PARAM_KEYS and val is not None:
            lines.append('%s,%s' % (key, val))
    lines.append('time(s),Delta_T(K)')
    for t, y in zip(curve['t'], curve['y']):
        lines.append('%s,%s' % (t, y))
    return '\n'.join(lines) + '\n'


def _parse_rounds(grid, curves, base_rounds, data_dir, warnings):
    """轮次表 → rounds 列表（本模块的「数据」形状，与 /api/calc 的 payload 同构）。"""
    if not grid:
        raise ImportDataError('数据表里没有「轮次」表，无法恢复任何一轮数据')
    headers = grid[0]
    roles, unknown = _column_map(headers, exportdata.ROUND_COLUMNS)
    if unknown:
        warnings.append('「轮次」表里有几列看不懂，已忽略：%s' % '、'.join(unknown[:6]))
    _require(roles, 'index', '轮次', exportdata.ROUND_COLUMNS)
    slots = {}
    for j, (slot, arg, kind) in roles.items():
        slots[(slot, arg)] = j
    by_index = {}
    for b in base_rounds or []:
        try:
            by_index[int((b or {}).get('index') or 0)] = b
        except (TypeError, ValueError):
            continue
    rounds = []
    for row in grid[1:]:
        idx = _int(_cell(row, slots.get(('index', ''))))
        if idx is None:
            continue
        base = dict(by_index.get(idx) or {})
        get = lambda slot, arg='': _cell(row, slots.get((slot, arg)))
        # 表里的九项参数是**课程软件数据文件头**的内容 → 还原进内联文本；
        # r['params'] 只留界面上的覆盖值。两边混成一份的话，用户后来换了
        # 数据文件（会清掉内联文本）却仍被表里那份旧参数覆盖 —— 静默错数。
        file_params = {}
        for j, (slot, arg, _kind) in roles.items():
            if slot == 'param':
                num = _num(_cell(row, j))
                if num is not None:
                    file_params[arg] = num
            elif slot == 'extra':
                for piece in _text(_cell(row, j)).split('|'):
                    if '=' not in piece:
                        continue
                    k, v = piece.split('=', 1)
                    num = _num(v)
                    if k.strip() and num is not None:
                        file_params[k.strip()] = num
        params = dict(base.get('params') or {})
        pts = [None] * 6
        filled = 0
        for k in range(6):
            v = _int(get('point', k))
            if v is not None:
                pts[k] = v
                filled += 1
        if filled and filled != 6:
            warnings.append('第 %d 轮的取点只填了 %d 个（需要 Start1…End3 共 6 个），'
                            '这一轮改为自动寻点' % (idx, filled))
        # 六个下标齐全才算「指定了取点」，否则交回内核自动寻点
        # （pts 里留 None 会把 None 传给 analysis，直接 TypeError 崩掉）。
        points = pts if filled == 6 else None
        curve = curves.get(idx)
        if curve is None:
            warnings.append('第 %d 轮在「曲线」表里没有读数，回读后将按「数据文件」列'
                            '重新读取原始曲线（该文件须在本机存在）' % idx)
        elif len(curve['t']) < MIN_POINTS:
            warnings.append('第 %d 轮只有 %d 个读数，少于 %d 个，不还原成内联数据'
                            % (idx, len(curve['t']), MIN_POINTS))
            curve = None
        rnd = {
            'index': idx,
            'enabled': _yes(get('enabled')) if _text(get('enabled')) else True,
            'name': _text(get('name')) or ('第%d轮' % idx),
            'file': _resolve_file(get('file'), base_rounds, data_dir),
            'params': params,
            'points': points,
            'solute_mass': _num(get('solute_mass')),
            'note': _text(get('note')),
        }
        ref = _num(get('ref_Q_kJ'))
        if ref is not None:
            rnd['ref_Q_kJ'] = ref
        text = _round_text(file_params, curve)
        if text:
            rnd['text'] = text
        rounds.append(rnd)
    if not rounds:
        raise ImportDataError('「轮次」表里没有读到任何一轮数据')
    return rounds


# ---------------------------------------------------------------- 缺行 / 版本漂移
def _warn_missing_info(info_grid, cfg, base_cfg, warnings):
    """说明表里**整行缺失**的配置项：值沿用界面上的，必须说出口。

    表面吸附当年就漏了三行（吊片法温度 / σ / 纯水读数），回读后一路沿用旧值，
    报告数字与表里的对不上，界面却毫无提示。这里把同类问题挡在读回这一步。
    """
    if info_grid is None or not base_cfg:
        return
    keys = set()
    for row in info_grid:
        if len(row) >= 2:
            keys.add(_head_key(row[0]))
    missing = []
    for label, key, _kind in exportdata.INFO_FIELDS:
        if _head_key(label) in keys:
            continue
        cur = base_cfg.get(key)
        if key in cfg or cur in (None, ''):
            continue                 # 当前值本来就是空的，沿用等于没差
        missing.append(label)
    if missing:
        warnings.append('这份数据表的「说明」表里缺了 %d 行（%s），'
                        '这几项沿用界面上当前的值，导出前请确认一致'
                        % (len(missing), '、'.join(missing[:6])))


def _warn_export_drift(grids, warnings):
    """表头与本模块当前的列定义不一致（旧版表 / 新版表互读）→ 说清差在哪。

    回读端按**列名**取列，所以列顺序变了无所谓；真正会出错的是列被改名或删掉。
    「结果」表不参与计算，它变了不影响数值，但值得提示一句（版本对不上）。
    """
    result = _find_sheet(grids, '结果')
    if not result:
        return
    mine = {_head_key(h) for h in exportdata.RESULT_HEADERS}
    got = {_head_key(c) for c in (result[0] if result else []) if _text(c)}
    off = sorted(mine - got)
    if off and len(off) > len(mine) // 2:
        warnings.append('「结果」表的表头与本模块当前的导出版本不一致'
                        '（旧版数据表？），该表仅用于对照，不影响回读结果')


# ---------------------------------------------------------------- 对外接口
def read(name, raw, base_rounds=None, base_cfg=None, data_dir=None):
    """把一份数据表读成 (rounds, config, info, warnings)。

    参数
    ----
    name        : 文件名（判 xlsx / csv；没后缀时看内容头）
    raw         : 文件字节
    base_rounds : 界面上当前的轮次列表；表里没有的项沿用这里的值，不静默清空
    base_cfg    : 界面上当前的配置（用来判断表里缺了哪几行）
    data_dir    : 当前数据目录，用来把「数据文件」列还原成本机路径
    """
    if not raw:
        raise ImportDataError('文件是空的：%s' % (name or '(未命名)'))
    fmt = _fmt_of(name, raw)
    warnings = []
    grids = _read_csv_grids(raw) if fmt == 'csv' else _read_xlsx(raw)

    info_grid = _find_sheet(grids, '说明')
    rounds_grid = _find_sheet(grids, '轮次')
    curve_grid = _find_sheet(grids, '曲线')
    guessed = []
    if info_grid is None or rounds_grid is None or curve_grid is None:
        guess = _guess_sheets(grids)
        wanted = (('info', '说明'), ('rounds', '轮次'), ('curve', '曲线'))
        got = {'info': info_grid, 'rounds': rounds_grid, 'curve': curve_grid}
        for role, sheet in wanted:
            if got[role] is not None:
                continue
            hit = guess.get(role)
            if hit is None:
                continue
            got[role] = grids[hit]
            guessed.append(sheet)
        info_grid, rounds_grid, curve_grid = (got['info'], got['rounds'],
                                              got['curve'])
        if guessed:
            warnings.append('有工作表被改名，已按表头内容辨认：%s'
                            % '、'.join(guessed))
        if rounds_grid is None:
            raise ImportDataError(
                '这个工作簿里找不到「轮次」表（现有工作表：%s）。请用本工具导出的'
                '「数据表 .xlsx / .csv」回读。' % '、'.join(grids.keys()))

    cfg = _parse_info(info_grid, warnings) if info_grid is not None else {}
    if info_grid is None:
        warnings.append('数据表里没有「说明」表，实验条件沿用界面上当前填的值')
    _warn_missing_info(info_grid, cfg, base_cfg, warnings)
    _warn_export_drift(grids, warnings)

    curves = _parse_curve(curve_grid, warnings) if curve_grid is not None else {}
    if curve_grid is None:
        warnings.append('数据表里没有「曲线」表：原始读数不会被还原，'
                        '回读后每轮仍要从「数据文件」指向的 csv 重新读取')
    rounds = _parse_rounds(rounds_grid, curves, base_rounds, data_dir, warnings)

    unknown_idx = sorted(set(curves) - {c['index'] for c in rounds})
    if unknown_idx:
        warnings.append('「曲线」表里有 %s 轮没有对应的「轮次」行，已忽略'
                        % '、'.join(str(i) for i in unknown_idx))

    info = {
        'sheets': [n for n in ('说明', '轮次', '曲线', '结果')
                   if _find_sheet(grids, n) is not None],
        'format': fmt,
        'counts': {'rounds': len(rounds),
                   'curves': len(curves),
                   'points': sum(len(c['t']) for c in curves.values())},
        'per_round': {str(c['index']): (len((curves.get(c['index']) or {}).get('t') or []))
                      for c in rounds},
        'inline': sum(1 for c in rounds if c.get('text')),
        'point_source': cfg.get('point_source'),
    }
    return dict(data=rounds, config=cfg, info=info, warnings=warnings)


def read_path(path, base_rounds=None, base_cfg=None, data_dir=None):
    """文件路径版本（从数据目录里直接读表时用）。"""
    with open(path, 'rb') as fh:
        raw = fh.read()
    return read(os.path.basename(path), raw, base_rounds, base_cfg, data_dir)
