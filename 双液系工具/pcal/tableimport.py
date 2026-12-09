# -*- coding: utf-8 -*-
"""双液系：从 Excel / CSV 表格导入工作曲线与沸点数据（列名模糊匹配）。

学生的原始数据通常是一张 Excel，表头写法五花八门：

    序号 | m环己烷 | m乙醇
    瓶号 | 环己烷质量/g | 乙醇质量/g | 折光率 nD20
    V(乙醇)/mL | V(环己烷)/mL | 气相折射率1 | 气相折射率2 | 液相折射率1 | 液相折射率2 | 沸点/℃

所以这里不要求固定表头，而是：

  1. 在前 20 行里找「表头行」（能认出 ≥2 个数据列、且下方有数字）；
  2. 每个表头按「化学物种（环己烷/乙醇）+ 量（质量/体积/折射率）+ 相（气相/液相）」
     规范化后模糊匹配，支持两行合并表头（上一行「质量/g」+ 本行「乙醇」）；
  3. 表头之后连续的数字行组成一个数据块；一张表里有多个块也能分别识别；
  4. 读不出任何可识别列时**报错并列出已认识的列名**，绝不猜列静默填数。

本模块只读表，不写盘、不碰 STATE。网页拿到结果填进表格，用户确认后
再走「保存数据」（/api/data）。
"""
from __future__ import annotations

import csv
import io
import math
import os
import re
import unicodedata
from difflib import SequenceMatcher

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 5000
SUPPORTED_EXTS = ('.xlsx', '.xlsm', '.csv', '.txt', '.tsv', '.dat')

#: 页面/错误信息里列出的「认识哪些列」，与实际匹配规则保持同步。
RECOGNIZED = ('环己烷/乙醇的质量（g）或体积（mL）、折射率 n、'
              '气相/液相折射率、沸点 T、压强 p、序号')

_ROLE_LABEL = {
    'm_cyclohexane': '环己烷质量', 'm_ethanol': '乙醇质量',
    'v_cyclohexane': '环己烷体积', 'v_ethanol': '乙醇体积',
    'n': '折射率', 'n_g': '气相折射率', 'n_l': '液相折射率',
    'T': '沸点', 'p': '压强', 'index': '序号', 'x': '组成',
    'label': '样品名称',
}

_CYCLO = ('环己烷', '环己', 'cyclohexane', 'cyclohexan', 'c6h12')
_ETHANOL = ('乙醇', '酒精', 'ethanol', 'ethylalcohol', 'etoh', 'c2h5oh', 'c2h6o')


class TableImportError(ValueError):
    """表格读不出来（格式不支持、找不到表头、没有可导入的行）。"""


# ---------------------------------------------------------------- 文本规范化
def _norm(text):
    s = unicodedata.normalize('NFKC', str(text if text is not None else ''))
    s = s.strip().lower()
    s = (s.replace('（', '(').replace('）', ')').replace('：', ':')
         .replace('／', '/').replace('－', '-').replace('—', '-')
         .replace('·', '').replace('_', '').replace('\u3000', ''))
    return re.sub(r'\s+', '', s)


_N_RE = re.compile(r'(?:^|[^a-z])n(?:d)?\d*(?:$|[^a-z])')


def _quantity(h):
    """从规范化表头里判「量」：n / T / p / volume / mass / None。"""
    if '折射率' in h or '折光率' in h or 'refractive' in h or 'refractivity' in h:
        return 'n'
    if _N_RE.search(h):
        return 'n'
    if any(k in h for k in ('沸点', '温度', 'boiling', 'temperature', 'temp')):
        return 'T'
    if h in ('t', 'tb') or h.startswith('t/') or h.startswith('t('):
        return 'T'
    if any(k in h for k in ('压强', '气压', '压力', 'pressure', 'kpa', 'mmhg')):
        return 'p'
    if h in ('p', 'p0') or h.startswith('p/') or h.startswith('p('):
        return 'p'
    if any(k in h for k in ('体积', 'volume')) or re.search(r'[(/]ml[)]?$', h) \
            or h.endswith('ml') or 'cm3' in h or 'cm³' in h:
        return 'volume'
    if h.startswith('v') or any(k in h for k in ('质量', 'mass')) \
            or h.endswith('/g') or h.endswith('(g)'):
        return 'mass'
    return None


def classify_header(text):
    """表头文本 → 角色（见 _ROLE_LABEL）；认不出返回 None。"""
    h = _norm(text)
    if not h:
        return None
    if h in ('序号', '编号', '瓶号', 'no', 'no.', 'index', '#', 'id') \
            or h.startswith('序号') or h.startswith('编号') or h.startswith('瓶号'):
        return 'index'
    if h in ('m1', 'm₁'):
        return 'm_ethanol'          # 与界面口径一致：m₁ = 乙醇
    if h in ('m2', 'm₂'):
        return 'm_cyclohexane'      # m₂ = 环己烷

    q = _quantity(h)
    cyc = any(k in h for k in _CYCLO)
    eth = any(k in h for k in _ETHANOL)

    if q == 'n':
        if any(k in h for k in ('气相', '气态', '气体', 'vapor', 'gas')) \
                or h.startswith('ng') or 'n气' in h:
            return 'n_g'
        if any(k in h for k in ('液相', '液态', '液体', 'liquid')) \
                or h.startswith('nl') or 'n液' in h:
            return 'n_l'
        return 'n'
    if cyc and eth:
        return None                  # 一列写了两组分，无法判定
    if cyc:
        return 'v_cyclohexane' if q == 'volume' else 'm_cyclohexane'
    if eth:
        return 'v_ethanol' if q == 'volume' else 'm_ethanol'
    if q == 'T':
        return 'T'
    if q == 'p':
        return 'p'
    if any(k in h for k in ('组成', '分数', '摩尔', '质量比', 'mol')) \
            or h == 'x' or h.startswith('x/') or h.startswith('x('):
        return 'x'
    if any(k in h for k in ('样品', '名称', '物质', '溶液', '试剂')) \
            or h in ('sample', 'name'):
        return 'label'

    # 拉丁文兜底：拼写接近的别名也算（如 cyclohexan、etanol）
    for alias, role in (('cyclohexane', 'm_cyclohexane'),
                        ('cyclohexane', 'v_cyclohexane'),
                        ('ethanol', 'm_ethanol')):
        if SequenceMatcher(None, h, alias).ratio() >= 0.84:
            if role.startswith('v') and q == 'volume':
                return role
            if role.startswith('m') and q != 'volume':
                return role
    return None


# ---------------------------------------------------------------- 单元格 → 数字
_NUM_RE = re.compile(r'[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?')
_THOUSANDS_RE = re.compile(r'^[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$')


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return v if math.isfinite(v) else None
    s = str(value).strip().replace('，', ',').replace(' ', '')
    if not s:
        return None
    if _THOUSANDS_RE.match(s):
        s = s.replace(',', '')
    m = _NUM_RE.search(s)
    if not m:
        return None
    v = float(m.group(0))
    return v if math.isfinite(v) else None


def _is_blank(row):
    return all(c is None or str(c).strip() == '' for c in (row or []))


def _mean(values):
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


# ---------------------------------------------------------------- 读原始表
def _read_xlsx(raw, warnings):
    try:
        import openpyxl
    except ImportError as exc:                         # pragma: no cover
        raise TableImportError('缺少 openpyxl，无法读取 .xlsx：%s' % exc)
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True,
                                    read_only=True)
    except Exception as exc:                           # noqa: BLE001
        raise TableImportError('无法解析 Excel 文件：%s' % exc)
    sheets = []
    for ws in wb.worksheets:
        rows = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= MAX_ROWS:
                warnings.append('工作表「%s」超过 %d 行，只读前 %d 行'
                                % (ws.title, MAX_ROWS, MAX_ROWS))
                break
            rows.append(list(row))
        sheets.append((ws.title, rows))
    wb.close()
    if not any(_number(c) is not None for _, rows in sheets for row in rows
               for c in row):
        raise TableImportError(
            'Excel 里读不到数值。若工作簿是公式计算但未保存过结果，'
            '请用 Excel 打开后「另存为」一次再导入。')
    return sheets


def _decode_text(raw):
    for enc in ('utf-8-sig', 'utf-8', 'gb18030', 'gbk'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise TableImportError('文本编码无法识别（试过 UTF-8 / GBK），请另存为 UTF-8 CSV')


def _read_text(raw, name):
    text = _decode_text(raw)
    sample = '\n'.join(text.splitlines()[:8])
    delimiter = None
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=',;\t').delimiter
    except csv.Error:
        counts = {d: sample.count(d) for d in (',', '\t', ';')}
        best = max(counts, key=counts.get)
        delimiter = best if counts[best] else ','
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    label = os.path.splitext(os.path.basename(name or '表格'))[0] or '表格'
    return [(label, rows[:MAX_ROWS])]


def read_sheets(raw, name='', warnings=None):
    """返回 [(sheet_name, rows), …]。支持 .xlsx/.xlsm 与分隔符文本。"""
    ext = os.path.splitext(name or '')[1].lower()
    if ext in ('.xlsx', '.xlsm'):
        return _read_xlsx(raw, warnings if warnings is not None else [])
    if ext == '.xls':
        raise TableImportError('旧版 .xls 不能直接读，请用 Excel 另存为 .xlsx 或 .csv')
    if ext and ext not in SUPPORTED_EXTS:
        raise TableImportError('不支持的文件类型：%s（可用 .xlsx/.xlsm/.csv/.txt/.tsv）' % ext)
    return _read_text(raw, name)


# ---------------------------------------------------------------- 表头与数据块
def _cell_text(value):
    return '' if value is None else str(value).strip()


def _row_roles(row, above=None):
    """一行的列角色。above 用于两行合并表头（上一行「质量/g」+ 本行「乙醇」）。"""
    roles = {}
    for j, cell in enumerate(row or []):
        role = classify_header(cell)
        if role is None and above is not None and j < len(above):
            role = classify_header(_cell_text(above[j]) + _cell_text(cell))
        if role:
            roles[j] = role
    return roles


def _meaningful(roles):
    return {r for r in roles.values() if r != 'index'}


def _has_numbers_below(rows, idx, roles, span=6):
    keys = [j for j, r in roles.items() if r != 'index']
    for row in rows[idx + 1: idx + 1 + span]:
        if any(j < len(row) and _number(row[j]) is not None for j in keys):
            return True
    return False


def _find_header(rows, start):
    best = None
    limit = min(len(rows), start + 20)
    for i in range(start, limit):
        row = rows[i] or []
        above = rows[i - 1] if i > 0 and not _is_blank(rows[i - 1]) else None
        roles = _row_roles(row, above)
        meaningful = _meaningful(roles)
        if len(meaningful) < 2:
            continue
        if not _has_numbers_below(rows, i, roles):
            continue
        score = len(meaningful) * 10 + len(roles)
        if best is None or score > best[0]:
            best = (score, i, roles)
    return (best[1], best[2]) if best else (None, None)


def _collect_rows(rows, header_idx, roles, warnings, sheet):
    """表头之后的连续数字行；遇到空行带、下一个表头即止。"""
    data = []
    blanks = 0
    for row in rows[header_idx + 1:]:
        if _is_blank(row):
            blanks += 1
            if blanks >= 2:
                break
            continue
        if len(_meaningful(_row_roles(row))) >= 2:
            break
        cells = {}
        numeric = False
        for j, role in roles.items():
            if role == 'label':
                raw = row[j] if j < len(row) else None
                cells.setdefault('label', []).append(
                    '' if raw is None else str(raw).strip())
                continue
            value = _number(row[j]) if j < len(row) else None
            cells.setdefault(role, []).append(value)
            numeric = numeric or value is not None
        if not numeric:
            blanks += 1
            if blanks >= 2:
                break
            continue
        blanks = 0
        data.append(cells)
    return data


def _first(cells, role):
    for v in cells.get(role) or []:
        if v is not None:
            return v
    return None


def _values(cells, role):
    return [v for v in (cells.get(role) or []) if v is not None]


def _row_pure(cells):
    """纯环己烷/纯乙醇行 → ('n_cyclohexane'|'n_ethanol', n)，否则 None。

    判据：优先看「样品/名称」列里的文字；没有名称列时，用质量为 0 判：
    m(乙醇)=0 是纯环己烷，m(环己烷)=0 是纯乙醇。
    """
    n = _mean(_values(cells, 'n'))
    if n is None:
        return None
    label = ' '.join(t for t in (cells.get('label') or []) if t)
    m1 = _first(cells, 'm_ethanol')
    m2 = _first(cells, 'm_cyclohexane')
    cyc_label = '环己烷' in label and '乙醇' not in label
    eth_label = ('乙醇' in label or '酒精' in label) and '环己烷' not in label
    if cyc_label or (not label and m1 == 0 and m2 not in (None, 0)):
        return 'n_cyclohexane', n
    if eth_label or (not label and m2 == 0 and m1 not in (None, 0)):
        return 'n_ethanol', n
    return None


def _parse_block(sheet, header_idx, roles, data, warnings):
    """一个数据块 → (curve_rows, boiling_rows, pure{})。"""
    present = set(roles.values())
    has_mass = 'm_ethanol' in present and 'm_cyclohexane' in present
    has_vol = 'v_ethanol' in present and 'v_cyclohexane' in present
    boilish = bool(present & {'n_g', 'n_l', 'T'})
    where = '「%s」第 %d 行' % (sheet, header_idx + 1)

    curve, boiling, pure = [], [], {}
    if boilish and has_mass and not has_vol:
        warnings.append('%s的表头是质量列，但沸点表按体积（mL）记录，这一块没有导入'
                        % where)
        return curve, boiling, pure

    if has_mass and not boilish:
        n_counts = [len(_values(cells, 'n')) for cells in data]
        n_cols = max(n_counts) if n_counts else 0
        if n_cols > 1:
            warnings.append('%s的工作曲线折射率有 %d 列平行读数，已按列数导入'
                            % (where, n_cols))
        if not any(_values(c, 'n') for c in data):
            warnings.append('%s的工作曲线没有折射率列，导入后请补填 n' % where)
        for cells in data:
            got = _row_pure(cells)
            if got:
                key, value = got
                if key in pure:
                    warnings.append('%s里纯组分 %s 出现多次，取最后一个读数'
                                    % (where, _ROLE_LABEL.get(
                                        'm_cyclohexane' if key == 'n_cyclohexane'
                                        else 'm_ethanol')))
                pure[key] = value
                continue
            m1, m2 = _first(cells, 'm_ethanol'), _first(cells, 'm_cyclohexane')
            if m1 is None or m2 is None:
                continue
            # 平行读数原样保留（不预先平均），前端按列数展开成多次读数
            curve.append({'m1': m1, 'm2': m2, 'n': _values(cells, 'n')})
        return curve, boiling, pure

    if has_vol or (boilish and (has_vol or present & {'n_g', 'n_l'})):
        for cells in data:
            vE, vC = _first(cells, 'v_ethanol'), _first(cells, 'v_cyclohexane')
            if vE is None and vC is None:
                continue
            boiling.append({
                'v_ethanol': vE, 'v_cyclohexane': vC,
                'n_g': _values(cells, 'n_g'),
                'n_l': _values(cells, 'n_l'),
                'T_c': _first(cells, 'T'), 'p_kpa': _first(cells, 'p'),
            })
        return curve, boiling, pure

    if present & {'x'}:
        warnings.append('%s只识别到组成与折射率列，缺少质量列，未导入；'
                        '请直接在下表填写质量' % where)
    else:
        warnings.append('%s的数据块没有可用的质量/体积列，未导入' % where)
    return curve, boiling, pure


def _parse_sheet(sheet, rows, warnings):
    curve, boiling, blocks = [], [], []
    pure = {}
    pos = 0
    while pos < len(rows):
        header_idx, roles = _find_header(rows, pos)
        if header_idx is None:
            break
        data = _collect_rows(rows, header_idx, roles, warnings, sheet)
        c, b, p = _parse_block(sheet, header_idx, roles, data, warnings)
        curve.extend(c)
        boiling.extend(b)
        pure.update(p)
        blocks.append({
            'sheet': sheet, 'header_row': header_idx + 1,
            'columns': {str(j + 1): _ROLE_LABEL.get(r, r)
                        for j, r in sorted(roles.items())},
            'curve_rows': len(c), 'boiling_rows': len(b),
        })
        pos = header_idx + 1 + max(len(data), 1)
    return curve, boiling, pure, blocks


# ---------------------------------------------------------------- 对外入口
def parse_bytes(raw, name=''):
    """解析表格字节流。返回 {'curve', 'boiling', 'blocks', 'warnings'}。"""
    if len(raw) > MAX_BYTES:
        raise TableImportError('文件太大（%.1f MB），上限 %d MB'
                               % (len(raw) / 1048576.0, MAX_BYTES // 1048576))
    warnings = []
    sheets = read_sheets(raw, name, warnings)
    curve, boiling, blocks = [], [], []
    pure = {}
    for sheet, rows in sheets:
        c, b, p, blocks_ = _parse_sheet(sheet, rows, warnings)
        curve.extend(c)
        boiling.extend(b)
        pure.update(p)
        blocks.extend(blocks_)
    if not curve and not boiling and not pure:
        detail = '；'.join(warnings)
        raise TableImportError(
            '没有识别到工作曲线或沸点数据。已认识的列名：%s。%s'
            % (RECOGNIZED, ('\n' + detail) if detail else ''))
    return {'curve': curve, 'boiling': boiling, 'pure': pure,
            'blocks': blocks, 'warnings': warnings}


def parse_file(path):
    """解析磁盘上的 .xlsx / .csv 等表格。"""
    path = os.path.abspath(str(path or ''))
    if not os.path.isfile(path):
        raise TableImportError('找不到文件：%s' % path)
    size = os.path.getsize(path)
    if size > MAX_BYTES:
        raise TableImportError('文件太大（%.1f MB），上限 %d MB'
                               % (size / 1048576.0, MAX_BYTES // 1048576))
    ext = os.path.splitext(path)[1].lower()
    if ext == '.xls':
        raise TableImportError('旧版 .xls 不能直接读，请用 Excel 另存为 .xlsx 或 .csv')
    if ext not in SUPPORTED_EXTS:
        raise TableImportError('不支持的文件类型：%s（可用 .xlsx/.xlsm/.csv/.txt/.tsv）' % ext)
    with open(path, 'rb') as fh:
        raw = fh.read()
    out = parse_bytes(raw, os.path.basename(path))
    out['name'] = os.path.basename(path)
    return out
