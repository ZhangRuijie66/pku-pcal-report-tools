# -*- coding: utf-8 -*-
"""把导出的数据表（.xlsx / .csv）重新读回界面与计算内核。

与 `exportdata.py` 严格成对：导出是「分析结果 → 表」，这里是「表 → 原始读数 + 配置」。
用途是「上个星期导出的数据表，今天想改一个读数」「换台电脑继续做报告」
「把别人的数据表直接读进来重算」——不用再手工把称量和电容读数敲一遍。

三条设计口径（与表面吸附 importdata 一致，按偶极矩数据模型适配）：

1. **列数不写死**：`C′样1…C′样n` 与 `ρ₁…ρm` 的次数都从**表头里的数字**读出来，
   浓度点也按行数读——平行次数、组数都不假定是 2 / 5。密度自 2026-12-09
   起与电容一样是平行读数数组：只读 1 次时导出/回读都是单列 `ρ`（旧版
   导出表原样兼容，读回来是长度 1 的列表）；读 2 次就是 `ρ₁`、`ρ₂` 两列。
   溶液称量列自 2026-12 起叫「正丁醇质量 / 溶液总质量（或环己烷质量）」：
   第二列标题**就是 mass_mode 口径**，回读时据此把 `mass_mode` 写回 config；
   旧版 `m₁/m₂` 表头继续认（按当年口径 = 溶液总质量），并在 warnings 说明。
   偶极矩的 config 里**没有**平行次数这一项（内核只用均值，见 dipole.analyze），
   所以次数只决定读几列、记进 info，不回填 config；
2. **只认导出格式，不认识就报错**：表头/工作表对不上就抛带「认识哪些列名」
   与「该走哪个入口」的错误，绝不「差不多就填」——静默填错的数据比缺数据
   难发现得多。课程发的「数据处理2.xlsx」请走 **/api/import**（导入原始
   处理表），本模块只认**本工具「导出数据表」按钮**导出的文件（/api/import_table）；
3. **换算值不当实测**：溶液数据里的 x、ε 两列和整张「结果」表都是派生量，
   回读时一律**不回填**，由内核从 m₁/m₂/C′/ρ 重算；否则改一个电容读数后
   报告里 ε、P̄₂^∞、μ 会与实测脱节。密度（ρ）与电容同属**实测**，
   每一次读数都必须原样带回（列表，不折叠成均值）。

归属口径（放错边会静默不生效，见 server._coerce 的白名单）：
  · config：封面字段 + 处理参数（analysis.default_config 里的键）；
  · data  ：实验温度 T、C′空、环己烷、正丁醇 ρ/n、比重瓶、各溶液读数。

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
SHEET_SOLUTIONS = '溶液数据'
SHEET_RESULT = '结果'

#: `C′样` 等标签里的 U+2032 PRIME：NFKC **不会**把它变成 ASCII 撇号
#: （实测 2026-11-30），归一化时手动映射，否则正则永远匹配不上。
_PRIME = '′'


class ImportDataError(ValueError):
    """数据表读不了（格式不对/缺表/缺列），消息要能直接给用户看。"""


# ---------------------------------------------------------------- 小工具
def _norm(text):
    """表头/键名的归一化形式：全角转半角、撇号统一、去空白、小写。"""
    s = unicodedata.normalize('NFKC', str(text if text is not None else ''))
    s = s.replace('（', '(').replace('）', ')').replace('％', '%')
    s = s.replace(_PRIME, "'").replace('´', "'")
    s = s.replace('\\n', ' ')
    s = re.sub(r'\s+', '', s)
    return s.lower()


def _head_key(text):
    """表头的主键：`C′样1 /pF` → `c'样1`（单位写法变了也不影响识别）。"""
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


def _as_list(v):
    """读数兜底：列表原样；单个标量（旧版导出）包成长度 1 的列表；None → []。"""
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def _split_readings(raw):
    """'6.700 / 6.700' → [6.7, 6.7]（导出端 exportdata.SEP，容错中英文分隔）。"""
    out = []
    for piece in re.split(r'[/、,;]', _text(raw)):
        v = _num(piece)
        if v is not None:
            out.append(v)
    return out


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


def _entry_hint():
    """报错时告诉用户「该走哪个入口」——两条通道绝不能混。"""
    return ('本入口只认「导出数据表」按钮导出的数据表（工作表「%s」「%s」，'
            '或 csv 长表头 记录类型/项目/列/值）；课程发的「数据处理2.xlsx」'
            '原始处理表请走「导入数据文件」入口（/api/import）。'
            % (SHEET_INFO, SHEET_SOLUTIONS))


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
        raise ImportDataError('这个文件不是有效的 xlsx（%s）。%s' % (exc, _entry_hint()))
    grids = {}
    try:
        for ws in wb.worksheets:
            grid = []
            for row in ws.iter_rows(values_only=True):
                grid.append(list(row))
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
    """工作表被改名时按表头内容辨认（只认本工具导出的表头形状）。"""
    out = {}
    for grid in grids.values():
        if not grid:
            continue
        head = [_head_key(c) for c in (grid[0] or [])]
        joined = '|'.join(h for h in head if h)
        if not joined:
            continue
        if head[0] == '项目':
            out.setdefault('info', grid)
        elif (re.search(r"c'?样\d", joined) or 'm1' in head
              or '正丁醇质量' in head):
            out.setdefault('solutions', grid)
    return out


# ---------------------------------------------------------------- 说明表
# (归一化后的表头主键) → (归属, 路径, 类型)。路径为 tuple 的写进 data 嵌套 dict；
# 单字符串的写进 config。类型 'num'/'text'/'list'/'group'。
_INFO_MAP = {
    '实验': ('cfg', 'report_title', 'text'),
    '姓名': ('cfg', 'student_name', 'text'),
    '学号': ('cfg', 'student_id', 'text'),
    '组别': ('cfg', '_group', 'group'),
    '实验日期': ('cfg', 'date', 'text'),
    '室温': ('cfg', 'room_temp', 'num'),
    '大气压强': ('cfg', 'pressure', 'num'),
    'm1(环己烷)': ('cfg', 'M_cyclohexane', 'num'),
    'm2(正丁醇)': ('cfg', 'M_butanol', 'num'),
    'μ文献值': ('cfg', 'lit_mu', 'num'),
    'σ_n(假设)': ('cfg', 'sigma_n', 'num'),
    'σ_ρ2(假设)': ('cfg', 'sigma_rho2', 'num'),
    "电容误差假设σ_c'": ('cfg', 'sigma_c_check', 'num'),
    '温度波动假设σ_t': ('cfg', 'sigma_T_check', 'num'),
    '原子极化度占比': ('cfg', 'P_atom_frac', 'num'),
    # 口径选项（v1.9.3 起导出；溶液表表头也带同样信息，以表头优先）
    '第二项称量口径(mass_mode)': ('cfg', 'mass_mode', 'mass_mode'),
    '报告版本(report_version)': ('cfg', 'report_version', 'report_version'),
    '实验温度t': ('data', ('T',), 'num'),
    # 新版导出：C′空 按测量行分别记，环己烷那一组在说明表、各组溶液在溶液表
    "环己烷c'空": ('data', ('cyclo', 'c_empty'), 'list'),
    # 旧版导出的全局 C′空 /pF（继续认，回读时分发到各行）
    "c'空": ('data', ('c_empty',), 'list'),
    '环己烷ρ': ('data', ('cyclo', 'rho'), 'list'),
    "环己烷c'样": ('data', ('cyclo', 'c_sample'), 'list'),
    '正丁醇ρ(de45)': ('data', ('butanol', 'rho_de45'), 'list'),
    '正丁醇n_d': ('data', ('butanol', 'n'), 'num'),
    '比重瓶m0': ('data', ('pycno', 'm0'), 'num'),
    # 「含瓶总质量」写法（v1.9.3 起的导出表）：旧标签一并认，导出表向后兼容
    '比重瓶m0(空瓶)': ('data', ('pycno', 'm0'), 'num'),
    '比重瓶m_w(水)': ('data', ('pycno', 'mw'), 'list'),
    '比重瓶m_w(瓶+水)': ('data', ('pycno', 'mw'), 'list'),
    '比重瓶m_b(正丁醇)': ('data', ('pycno', 'mB'), 'num'),
    '比重瓶m_b(瓶+正丁醇)': ('data', ('pycno', 'mB'), 'num'),
}

#: 各键的中文名（缺失告警用）
_INFO_LABELS = {
    'report_title': '实验名称', 'student_name': '姓名', 'student_id': '学号',
    '_group': '组别/组号', 'date': '实验日期', 'room_temp': '室温',
    'pressure': '大气压强', 'M_cyclohexane': 'M₁', 'M_butanol': 'M₂',
    'lit_mu': 'μ 文献值',
    'sigma_n': 'σ_n（假设）', 'sigma_rho2': 'σ_ρ₂（假设）',
    'sigma_c_check': '电容误差假设 σ_C′', 'sigma_T_check': '温度波动假设 σ_T',
    'P_atom_frac': '原子极化度占比',
    'mass_mode': '第二项称量口径', 'report_version': '报告版本',
    ('T',): '实验温度 T', ('c_empty',): 'C′空 读数（旧版全局）',
    ('cyclo', 'c_empty'): '环己烷 C′空 读数',
    ('cyclo', 'rho'): '环己烷 ρ', ('cyclo', 'c_sample'): '环己烷 C′样',
    ('butanol', 'rho_de45'): '正丁醇 ρ(DE45)', ('butanol', 'n'): '正丁醇 n_D',
    ('pycno', 'm0'): '比重瓶 m₀（空瓶）', ('pycno', 'mw'): '比重瓶 m_w（瓶+水）',
    ('pycno', 'mB'): '比重瓶 m_B（瓶+正丁醇）',
}


def _set_nested(d, path, value):
    """按路径写进嵌套 dict（中间的 dict 已存在则**合并**、不整个替换）。"""
    for p in path[:-1]:
        cur = d.get(p)
        if not isinstance(cur, dict):
            cur = {}
            d[p] = cur
        d = cur
    d[path[-1]] = value


def _get_nested(d, path):
    cur = d
    for p in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
    return cur


def _apply_info_item(key, val, cfg, data_patch, found):
    """说明表的一条「项目 / 值」→ config/data 片段。不认识的项目静默跳过
    （常数出处、导出时间等都是给人看的）。"""
    spec = _INFO_MAP.get(key)
    if not spec:
        return
    where, path, kind = spec
    found.add(key)
    if kind == 'text':
        text = _text(val)
        if text:
            cfg[path] = text
        return
    if kind == 'group':
        text = _text(val)
        if not text:
            return
        parts = [p.strip() for p in text.split('/')]
        if len(parts) >= 2:
            if parts[0]:
                cfg['group'] = parts[0]
            if parts[1]:
                cfg['group_no'] = parts[1]
        else:
            cfg['group'] = text
        return
    if kind == 'list':
        vals = _split_readings(val)
        if vals:
            _set_nested(data_patch, path, vals)
        return
    if kind == 'mass_mode':
        # 导出值形如「环己烷质量（cyclohexane）」：中英文任命中其一即该口径
        t = _text(val)
        if t:
            cfg[path] = ('cyclohexane' if ('cyclohexane' in t.lower()
                                           or '环己烷质量' in t) else 'total')
        return
    if kind == 'report_version':
        t = _text(val)
        if t:
            cfg[path] = 'lite' if ('lite' in t.lower() or '简写' in t) else 'full'
        return
    v = _num(val)
    if v is not None:
        if where == 'cfg':
            cfg[path] = v
        else:
            _set_nested(data_patch, path, v)


def _parse_info(grid, cfg, data_patch, found):
    for row in grid or []:
        if len(row) < 2:
            continue
        key = _head_key(row[0])
        if not key or key == '项目':
            continue
        _apply_info_item(key, row[1], cfg, data_patch, found)


# ---------------------------------------------------------------- 溶液数据表
#: 溶液表列头 → (新键, mass_mode)。第二列标题本身就是口径说明（导出端
#: exportdata.solvent_header 按 mass_mode 写）；旧版 m₁/m₂ 表头继续认，
#: 按当年口径 'total'（m₂ = 溶液总质量）读回并告警。
_SOL_MASS_HEADERS = {
    '正丁醇质量': ('m_butanol', None),
    '溶液总质量': ('m_solvent', 'total'),
    '环己烷质量': ('m_solvent', 'cyclohexane'),
    'm1': ('m_butanol', 'legacy'),
    'm2': ('m_solvent', 'legacy'),
}


def _column_roles(headers):
    """表头 → 列角色。平行列 `c'样k` / `ρk` 的 k **就是读数序号**，不写死 2。

    称量列认新旧两套表头（新：正丁醇质量 / 溶液总质量 / 环己烷质量；
    旧：m1 / m2），并从中推出 mass_mode（两套都有时新表头优先）。
    旧版导出表只有一列不带序号的 `ρ`：按「第 1 个密度读数」收，读回来
    是长度 1 的列表（向后兼容，口径 1+2）。
    x（算出）/ ε（算出）两列是换算值，故意不认（口径 3）。
    """
    roles = {'mb': None, 'ms': None, 'mode': None,
             'rho': [], 'cs': [], 'ce': []}
    for j, raw in enumerate(headers):
        key = _head_key(raw)
        if not key:
            continue
        m = re.match(r"^c'?空(\d+)$", key)
        if m:
            roles['ce'].append((int(m.group(1)), j))
            continue
        m = re.match(r"^c'?样(\d+)$", key)
        if m:
            roles['cs'].append((int(m.group(1)), j))
            continue
        m = re.match(r"^ρ(\d+)$", key)
        if m:
            roles['rho'].append((int(m.group(1)), j))
            continue
        if key == 'ρ':                       # 单列 ρ = 第 1 个密度读数
            if not any(k == 1 for k, _ in roles['rho']):
                roles['rho'].append((1, j))
            continue
        field, mode = _SOL_MASS_HEADERS.get(key, (None, None))
        if field == 'm_butanol' and roles['mb'] is None:
            roles['mb'] = j
            if mode and mode != 'legacy':
                roles['mode'] = mode
            elif mode == 'legacy' and roles['mode'] is None:
                roles['mode'] = 'legacy'
        elif field == 'm_solvent' and roles['ms'] is None:
            roles['ms'] = j
            if mode and mode != 'legacy':
                roles['mode'] = mode
            elif mode == 'legacy' and roles['mode'] is None:
                roles['mode'] = 'legacy'
    roles['cs'].sort()
    roles['ce'].sort()
    roles['rho'].sort()
    return roles


_SHEET_COLUMNS = ('#', '正丁醇质量 /g',
                  '溶液总质量 /g 或 环己烷质量 /g（第二列标题即 mass_mode 口径；'
                  '旧版 m₁ /g、m₂ /g 也认，按总质量读回）',
                  'C′样1…C′样n /pF（n 由表头数字决定）',
                  'ρ /(g·cm⁻³) 或 ρ₁…ρm（m 由表头数字决定，旧版单列 ρ 兼容）',
                  'x（算出）/ε（算出）为换算列，回读不取')


def _trim(values):
    """去掉尾部的空值（Excel 里末尾留白不该变成一个 None 读数）。"""
    vals = list(values)
    while vals and vals[-1] is None:
        vals.pop()
    return vals


def _finish_solution(no_row, s, warnings, label):
    """一行/一组溶液读数：正丁醇质量/第二项称量/ρ 读数列表/C′样 必须齐全，
    缺了**跳过并告警**。

    偶极矩内核要求四点齐全才算一个浓度点。normalize_data 现在不会拿示例值
    补残缺行（缺的就是 None），但残缺行仍会留在表里、只是不进拟合，
    并额外报一句「读数不全」——回读时直接把这种行跳掉更干脆。
    ρ 是平行读数**列表**（与 C′样 同口径）：至少要有一个数字才算填过密度。
    读回来的行一律用新键 m_butanol / m_solvent（旧导出表的 m1/m2 列
    映射到新键，mass_mode 由表头决定，见 _parse_solutions）。
    """
    cs = _trim(s.get('c_sample') or [])
    rho = _trim(_as_list(s.get('rho')))
    has_ce = 'c_empty' in s
    ce = [v for v in (s.get('c_empty') or []) if v is not None] if has_ce else []
    if (None in (s.get('m_butanol'), s.get('m_solvent')) or not cs
            or not any(v is not None for v in rho)
            or (has_ce and not ce)):
        warnings.append('%s：缺少正丁醇质量/第二项称量/ρ/C′空 或任何 C′样读数，'
                        '该行已跳过（偶极矩内核要求各读数齐全）' % label)
        return None
    out = {'m_butanol': s['m_butanol'], 'm_solvent': s['m_solvent'],
           'c_sample': cs, 'rho': rho}
    if has_ce:
        out['c_empty'] = ce
    return out


def _parse_solutions(grid, warnings):
    """→ (溶液行, mass_mode 或 None)。mode='legacy' 表示只认出旧 m₁/m₂ 表头。"""
    if not grid:
        return [], None
    headers = grid[0]
    roles = _column_roles(headers)
    if roles['mb'] is None or roles['ms'] is None \
            or not roles['cs'] or not roles['rho']:
        raise ImportDataError(
            '「%s」表里找不到 正丁醇质量/第二项称量（溶液总质量或环己烷质量，'
            '旧版 m₁/m₂ 也认）/C′样/ρ 列'
            '（认识的列名：%s）；实际表头：%s。%s'
            % (SHEET_SOLUTIONS, '、'.join(_SHEET_COLUMNS),
               '、'.join(_text(h) for h in headers if _text(h)), _entry_hint()))
    rows = []
    for k, raw in enumerate(grid[1:], 1):
        if not raw or all(v in (None, '') for v in raw):
            continue

        def get(j):
            return _num(raw[j]) if j is not None and j < len(raw) else None

        s = {'m_butanol': get(roles['mb']), 'm_solvent': get(roles['ms'])}
        if roles['ce']:
            s['c_empty'] = [v for v in (get(j) for _, j in roles['ce'])
                            if v is not None]
        cs = [get(j) for _, j in roles['cs']]
        # 中间缺读数的按 None 洞处理：_finish_solution 判为读数不全都跳过？
        # 不会——先裁中间洞以外只剩尾部才致命；这里保持与导出一致：读数逐个收，
        # 空的跳过（例如只做了 1 次平行而表头有 2 列）。
        s['c_sample'] = [v for v in cs if v is not None]
        # 密度与电容同为平行读数：按表头序号**逐位收**成列表（尾部空格由
        # _finish_solution 裁掉），单列 ρ 的旧表读回来就是长度 1 的列表。
        s['rho'] = [get(j) for _, j in roles['rho']]
        done = _finish_solution(k, s, warnings, '溶液数据第 %d 行' % k)
        if done:
            rows.append(done)
    return rows, roles['mode']


# ---------------------------------------------------------------- csv 长表
CSV_KEYS = ('记录类型', '项目', '列', '值')


def _read_csv(raw, cfg, data_patch, found, warnings):
    """本工具导出的长表：说明逐行 + 溶液数据逐单元格，**无损回读**。

    与表面吸附不同：那张 csv 是只含均值的宽表，回读要按「1 次读数」处理；
    这张长表把每个平行读数各存一行，回读后与 xlsx 完全一致。
    """
    text = _decode(raw)
    rows = list(csv.reader(io.StringIO(text)))
    rows = [r for r in rows if r and any(str(c).strip() for c in r)]
    if not rows:
        raise ImportDataError('csv 是空的')
    head = [_head_key(c) for c in rows[0]]
    if tuple(head[:4]) != tuple(CSV_KEYS):
        raise ImportDataError(
            '这张 csv 不是本工具导出的数据表（首行应为 %s；实际：%s）。%s'
            % ('、'.join(CSV_KEYS), '、'.join(_text(c) for c in rows[0][:6]),
               _entry_hint()))
    sols = {}
    sol_mode = None                    # 表头推出的 mass_mode（含 'legacy'）
    for r in rows[1:]:
        kind = _text(r[0])
        if kind == '说明':
            item = _head_key(r[1]) if len(r) > 1 else ''
            val = r[3] if len(r) > 3 else ''
            _apply_info_item(item, val, cfg, data_patch, found)
        elif kind == '溶液':
            try:
                no = int(float(_text(r[1])))
            except ValueError:
                continue
            colkey = _head_key(r[2]) if len(r) > 2 else ''
            val = _num(r[3]) if len(r) > 3 else None
            m = re.match(r"^c'?样(\d+)$", colkey)
            me = re.match(r"^c'?空(\d+)$", colkey)
            mr = re.match(r"^ρ(\d*)$", colkey)
            if me:
                if val is not None:
                    lst = sols.setdefault(no, {}).setdefault('c_empty', [])
                    while len(lst) < int(me.group(1)) - 1:
                        lst.append(None)
                    lst.append(val)
            elif m:
                if val is not None:
                    lst = sols.setdefault(no, {}).setdefault('c_sample', [])
                    while len(lst) < int(m.group(1)) - 1:
                        lst.append(None)            # 保持序号位
                    lst.append(val)
            elif mr:
                # 密度与 C′样 同口径：按表头序号逐位收（单列 ρ = 第 1 次读数）
                idx = int(mr.group(1)) if mr.group(1) else 1
                if val is not None:
                    lst = sols.setdefault(no, {}).setdefault('rho', [])
                    while len(lst) < idx - 1:
                        lst.append(None)            # 保持序号位
                    if len(lst) == idx - 1:
                        lst.append(val)
                    else:
                        lst[idx - 1] = val
            else:
                field, mode = _SOL_MASS_HEADERS.get(colkey, (None, None))
                if field:
                    if mode == 'legacy':
                        if sol_mode not in ('total', 'cyclohexane'):
                            sol_mode = 'legacy'
                    elif mode:
                        sol_mode = mode
                    if val is not None:
                        sols[no] = sols.get(no, {})
                        sols[no][field] = val
            # x(算出)/ε(算出) 等其余列：换算值，不取（口径 3）
    ordered = []
    for no in sorted(sols):
        s = dict(sols[no])
        s['c_sample'] = [v for v in (s.get('c_sample') or []) if v is not None]
        if 'c_empty' in s:
            s['c_empty'] = [v for v in (s.get('c_empty') or [])
                            if v is not None]
        done = _finish_solution(no, s, warnings, '序号 %s 那一组' % no)
        if done:
            ordered.append(done)
    if not ordered:
        raise ImportDataError('csv 里没有读到任何完整的溶液行。%s' % _entry_hint())
    return ordered, sol_mode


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
    cfg = {}
    data_patch = {}
    found = set()

    if fmt == 'csv':
        sols, sol_mode = _read_csv(raw, cfg, data_patch, found, warnings)
        sheets = ['说明', '溶液数据']
    else:
        grids = _read_xlsx(raw)
        info_grid = _find_sheet(grids, SHEET_INFO)
        sol_grid = _find_sheet(grids, SHEET_SOLUTIONS)
        result_grid = _find_sheet(grids, SHEET_RESULT)
        # 工作表被改名时按表头内容辨认（只改了一两个名字也能补上）。
        if info_grid is None or sol_grid is None:
            guess = _guess_sheets(grids)
            guessed = []
            if info_grid is None and guess.get('info') is not None:
                info_grid = guess['info']
                guessed.append(SHEET_INFO)
            if sol_grid is None and guess.get('solutions') is not None:
                sol_grid = guess['solutions']
                guessed.append(SHEET_SOLUTIONS)
            if guessed:
                warnings.append('有工作表被改名，已按表头内容辨认：%s'
                                % '、'.join(guessed))
            elif info_grid is None and sol_grid is None and result_grid is None:
                raise ImportDataError(
                    '这个工作簿里找不到「%s」「%s」表（现有工作表：%s）。%s'
                    % (SHEET_INFO, SHEET_SOLUTIONS, '、'.join(grids.keys()),
                       _entry_hint()))
        if info_grid is None:
            warnings.append('数据表里没有「%s」表：实验条件与处理参数沿用当前界面的值'
                            % SHEET_INFO)
        else:
            _parse_info(info_grid, cfg, data_patch, found)
        if sol_grid is None:
            raise ImportDataError('数据表里没有「%s」表（现有工作表：%s）。%s'
                                  % (SHEET_SOLUTIONS, '、'.join(grids.keys()),
                                     _entry_hint()))
        sols, sol_mode = _parse_solutions(sol_grid, warnings)
        sheets = [n for n in (SHEET_INFO, SHEET_SOLUTIONS, SHEET_RESULT)
                  if _find_sheet(grids, n)]

    # mass_mode：**以溶液表第二列表头为准**（导出端按口径写「溶液总质量 /g」
    # 或「环己烷质量 /g」）；说明表里的「第二项称量口径」行只是同一信息的
    # 备份（旧版没写表头口径时兜底）。只认出旧 m₁/m₂ 表头时，按当年口径
    # 'total' 读回并在 warnings 里说明。
    if sol_mode in ('total', 'cyclohexane'):
        cfg['mass_mode'] = sol_mode
    elif sol_mode == 'legacy':
        cfg.setdefault('mass_mode', 'total')
        warnings.append('溶液表是旧版 m₁/m₂ 表头：第二列按「溶液总质量」口径'
                        '（mass_mode=total）读回；若那份表第二列称的是'
                        '环己烷质量，请改口径后重新计算')
    elif 'mass_mode' not in cfg:
        warnings.append('没能从数据表认出第二项称量口径（mass_mode）：'
                        '沿用当前界面的值')

    # 同一个字段可以有多个标签别名（新旧导出表都认）：
    # 只要该路径被任一别名命中就算齐，否则会把别名当成「缺行」。
    hit_paths = {tuple(_INFO_MAP[k][1]) for k in found if k in _INFO_MAP}
    # C′空 的旧全局行与新「环己烷 C′空」行互为别名：任一出现即算齐
    if ('c_empty',) in hit_paths:
        hit_paths.add(('cyclo', 'c_empty'))
    if ('cyclo', 'c_empty') in hit_paths:
        hit_paths.add(('c_empty',))
    missing = []
    seen_paths = set()
    for key, spec in _INFO_MAP.items():
        path = tuple(spec[1])
        if path in seen_paths or path in hit_paths:
            seen_paths.add(path)
            continue
        seen_paths.add(path)
        missing.append(_INFO_LABELS[spec[1]])
    if missing:
        warnings.append('数据表里缺少：%s；这些项沿用当前界面的值' % '、'.join(missing))

    if not sols:
        raise ImportDataError('数据表里没有读到任何完整的溶液行（「%s」表是空的'
                              '或读数列不全）' % SHEET_SOLUTIONS)

    # 旧版说明表的全局 C′空 /pF：兼容读成「所有测量行共用这组 C′空」，
    # 写进环己烷与每组溶液行后清掉顶层键（新结构不再有顶层 C′空）。
    legacy_ce = data_patch.get('c_empty')
    legacy_list = None
    if legacy_ce is not None:
        legacy_list = (list(legacy_ce) if isinstance(legacy_ce, (list, tuple))
                       else [legacy_ce])
        _set_nested(data_patch, ('cyclo', 'c_empty'), list(legacy_list))
        data_patch.pop('c_empty', None)

    # 旧版溶液表没有 C′空 列：优先用表里全局 C′空；表里也没有（缺该行）时
    # 沿用当前界面里各行的 C′空（旧口径「缺失项沿用当前值」）。
    base_sols = (base_data or {}).get('solutions') if isinstance(base_data,
                                                                dict) else None
    for idx, row in enumerate(sols):
        if 'c_empty' in row:
            continue
        if legacy_list is not None:
            row['c_empty'] = list(legacy_list)
        elif base_sols and idx < len(base_sols):
            bce = (base_sols[idx] or {}).get('c_empty')
            if bce is None and isinstance(base_data, dict):
                bce = base_data.get('c_empty')
            if bce is not None:
                row['c_empty'] = (list(bce) if isinstance(bce, (list, tuple))
                                  else [bce])

    # 说明表里的 data 片段：表里没有的项沿用 base_data，绝不静默清空。
    for path, val in _walk(data_patch):
        _set_nested(data, path, val)
    # 溶液行**整体替换**（不是按 index 合并）：表里有几组就几组，
    # 少了的组不能拿旧数据的第 i 组残值来凑。
    data['solutions'] = sols

    ce_lists = [_as_list((data.get('cyclo') or {}).get('c_empty'))]
    ce_lists += [_as_list(s.get('c_empty')) for s in sols]
    if not any(ce_lists):
        ce_lists.append(_as_list(data.get('c_empty')))
    info = dict(sheets=sheets, format=fmt,
                mass_mode=cfg.get('mass_mode'),
                counts={'solutions': len(sols)},
                repeat={'solutions': max([len(s['c_sample']) for s in sols] + [0]),
                        'rho': max([len(_as_list(s['rho'])) for s in sols] + [0]),
                        'c_empty': max([len(v) for v in ce_lists] + [0]),
                        'cyclo': len((data.get('cyclo') or {}).get('c_sample') or []),
                        'cyclo_rho': len(_as_list((data.get('cyclo') or {})
                                                  .get('rho'))),
                        'butanol_rho': len(_as_list((data.get('butanol') or {})
                                                    .get('rho_de45'))),
                        'mw': len((data.get('pycno') or {}).get('mw') or [])})
    return dict(data=data, config=cfg, info=info, warnings=warnings)


def _walk(patch, prefix=()):
    """嵌套 dict → [(完整路径, 叶子值)]；list/数值都是叶子。"""
    out = []
    for key, val in patch.items():
        path = prefix + (key,)
        if isinstance(val, dict):
            out += _walk(val, path)
        else:
            out.append((path, val))
    return out


def read_path(path, base_data=None):
    """文件路径版本（服务端从数据目录读文件时用）。"""
    import os
    with open(path, 'rb') as fh:
        raw = fh.read()
    return read(os.path.basename(path), raw, base_data)
