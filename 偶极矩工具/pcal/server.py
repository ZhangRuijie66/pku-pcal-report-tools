# -*- coding: utf-8 -*-
"""稀溶液法偶极矩实验报告生成 —— 本地网页服务。"""
from __future__ import annotations

import base64
import io
import json
import os
import socket
import sys
import threading
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB_DIR = os.path.join(ROOT, 'web')
TEMPLATE = os.path.join(ROOT, 'templates', '偶极矩报告模板2026.docx')
DATA_DIR = os.path.join(ROOT, 'data')
OUT_DIR = os.path.join(os.path.dirname(ROOT), '实验报告输出')

sys.path.insert(0, ROOT)

from pcal import dipole, plotting                      # noqa: E402
from pcal.jsonutil import core_json_dumps
from pcal import dataloc                              # noqa: E402
from pcal import exportdata                            # noqa: E402
from pcal import filepick                             # noqa: E402
from pcal import importdata                            # noqa: E402
from pcal import report as rpt                         # noqa: E402
from pcal import profile
from pcal import workspace
from pcal.atomicio import atomic_write_json
from pcal.analysis import (DATA_FILENAME, DEFAULT_DATA_DIR,  # noqa: E402
                           DEFAULT_DATA_FILE,
                           IMPORT_DIR_CANDIDATES, PERSIST_KEYS, data_file_for,
                           default_config, default_config_with_saved,
                           load_data, save_data)

SETTINGS_FILE = os.path.join(ROOT, 'settings.json')
# 数据文件位置：默认 <工具>/data/偶极矩数据.json，但**跟随界面上设置的 data_dir**
# （见 analysis.data_file_for）。原来写死的 DATA_FILE 会让「换了目录却仍存回工具目录」
# 静默发生，换机器后可移植包里也摸不到用户自己的数据。
DATA_FILE = DEFAULT_DATA_FILE
STATE = {'analysis': None, 'config': None, 'data': None, 'key': None}
LOCK = threading.Lock()
PREVIEW_LOCK = threading.Lock()   # matplotlib 不是线程安全的
EXPORT_LOCK = threading.Lock()    # 导出串行：并发 / 连点两下时不能算出同一个文件名
MAX_BODY_BYTES = 8 * 1024 * 1024  # 请求体上限，超过直接 413，绝不去 rfile.read


class BodyTooLarge(ValueError):
    """Content-Length 非法或超过 MAX_BODY_BYTES。"""



# ---------------------------------------------------------------- 选择文件夹
def pick_folder(initial=None):
    """弹「选择文件夹」，返回绝对路径（取消返回 ''）。

    实现走共享层 ``pcal/filepick.py``：tkinter 跑在独立子进程里，不阻塞服务
    线程；自动化测试用 ``PCAL_PICK_AUTO`` 接管，不会弹真窗口。
    """
    return filepick.pick_folder(initial, title='选择数据文件夹（数据处理表所在目录）')


def pick_file(initial=None, exts=None):
    """弹「选择文件」，返回绝对路径（取消返回 ''）。"""
    return filepick.pick_file(initial, exts or ('.xlsx', '.xlsm', '.xls', '.csv',
                                                '.txt', '.tsv'),
                              title='选择数据处理表（xlsx / csv）')


# ---------------------------------------------------------------- 设置
def load_settings():
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as fh:
            return profile.merge_saved(json.load(fh))
    except (OSError, ValueError):
        return profile.merge_saved({})


def save_settings(cfg):
    data = {k: cfg.get(k) for k in PERSIST_KEYS if k in cfg}
    # 原子写盘：设置里含姓名/学号，写到一半崩掉会留下半截 JSON。
    atomic_write_json(SETTINGS_FILE, data)
    return data


def _json_default(o):
    import numpy as np
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def _coerce(cfg, payload):
    base = default_config()
    for key, value in (payload.get('config') or {}).items():
        if key not in base:
            continue
        ref = base[key]
        if key in ('rho_temp_C', 'pykno_temp_C'):
            if value in (None, ''):
                cfg[key] = None
            else:
                try:
                    cfg[key] = float(value)
                except (TypeError, ValueError):
                    cfg[key] = None
        elif isinstance(ref, bool):
            cfg[key] = bool(value)
        elif isinstance(ref, (int, float)) and not isinstance(ref, bool):
            try:
                cfg[key] = float(value) if value not in (None, '') else ref
            except (TypeError, ValueError):
                cfg[key] = ref
        else:
            cfg[key] = value
    return cfg


def _config_from(payload=None):
    cfg = default_config_with_saved(load_settings())
    if payload:
        cfg = _coerce(cfg, payload)
    return cfg


def _normalize_data(data):
    # 走 dipole.normalize_data：**空行、空读数格一律保留**（占位行不丢、
    # 数组空位留 None），绝不拿示例数值回填；非 dict 退化成空壳
    # （与示例同行列规模、读数全空）。见 dipole.skeleton/normalize_data。
    return dipole.normalize_data(data)


def _data_path(cfg=None):
    """当前配置对应的数据文件路径（含 data_dir 覆盖）。"""
    return data_file_for(cfg if cfg is not None else (STATE.get('config') or {}),
                         DEFAULT_DATA_FILE)


def _current_data():
    if STATE.get('data') is not None:
        return STATE['data']
    path = _data_path()
    if os.path.exists(path):
        try:
            # 回显给界面时补成示例的行列规模（只补空位，不补数值）：
            # 旧数据文件里 solutions 可能是空列表、C′样/m_w 只有 1 格，
            # 不补就看不出「五组溶液、每个量测两次」该有几行几格。
            return dipole.display_shape(_normalize_data(load_data(path)))
        except (OSError, ValueError):
            pass
    # 没有已保存数据文件 → **空数据**（键与示例齐全、同行列规模，读数全空：
    # 5 组溶液、C′空/环己烷 C′样/比重瓶 m_w 各 2 格待填），不再是示例数据。
    # 以前这里回退 dipole.sample_data()，网页一打开就把 2025 年那批参考报告
    # 读数显示成自己的数据，没留神就导出报告。要示例请走「载入示例数据」
    # （GET /api/sample，只回数据、不落盘）。
    return dipole.empty_data()


def _analysis(cfg, data=None, force=False):
    data = _normalize_data(data if data is not None else _current_data())
    key = json.dumps({'cfg': {k: cfg.get(k) for k in PERSIST_KEYS},
                      'data': data}, sort_keys=True, default=str)
    with LOCK:
        if not force and STATE['key'] == key and STATE['analysis'] is not None:
            return STATE['analysis']
        an = dipole.analyze(data, cfg)
        STATE.update(analysis=an, config=cfg, data=data, key=key)
        return an


def _summary(an):
    # 快照必须在锁里取：否则并发 /api/data 与 /api/calc 时可能读到
    # 「新 config + 旧 data」的混合态，并把它渲染出去、再拿去导出。
    with LOCK:
        cfg = STATE.get('config')
        data = STATE.get('data')
    if cfg is None:
        cfg = default_config()
    if data is None:
        data = _current_data()
    empty = dipole.is_empty_data(data)
    return {
        'ok': True,
        'config': cfg,
        'defaults': default_config(),
        'has_saved': bool(load_settings()),
        'settings_file': SETTINGS_FILE,
        'data_dir': cfg.get('data_dir') or '',
        'data_file': _data_path(cfg),
        'data': data,
        'result': an,
        # 空表是首屏的正常状态（不再自动载入示例）：内核只会给「不足 3 组」
        # 这类技术性提醒，这里在最前面补一句人话，界面警告卡第一行就说明
        # 现在是待输入状态（与表面吸附/蒸气压/磁化率同一口径）。
        'warnings': (['尚未录入实验数据（当前为空）：可点「载入示例数据」，'
                      '或导入课程原始表、手工填写、回读数据表后再计算、导出报告。']
                     if empty else []) + list(an['warnings']),
        'out_dir': OUT_DIR,
        'template': TEMPLATE,
        'report_name': _report_filename(cfg),
    }


# ---------------------------------------------------------------- 预览
def _preview(kind, cfg, data):
    an = _analysis(cfg, data)
    import matplotlib.pyplot as plt

    def png(fig):
        buf = io.BytesIO()
        fig.savefig(buf, format='png', dpi=plotting.DPI_PREVIEW,
                    bbox_inches='tight')
        plt.close(fig)
        return buf.getvalue()

    def placeholder(text):
        """未知图型时的兜底图（正常路径走不到这里，见前端 chartKind 的两个选项）。"""
        fig, ax = plt.subplots(figsize=(5, 3), dpi=100)
        ax.text(0.5, 0.5, text, ha='center', va='center',
                fontsize=13 * plotting.REPORT_SCALE, color='#98a2b3')
        ax.axis('off')
        return png(fig)

    # 空表/一格有效读数都没有时，plotting 自己会返回占位图
    # （见 plotting._empty_figure），预览区因此不会因为「还没录数据」就报错。
    if kind == 'eps_fit':
        return png(plotting.make_eps_figure(an))
    if kind == 'rho_fit':
        return png(plotting.make_rho_figure(an))
    return placeholder('未知图型：%s' % kind)


def _guard_empty_export(data, what):
    """空数据不许导出：挡在最前面给一句人话。

    由 do_POST 的异常兜底 :meth:`Handler._error` 统一回 400 + {ok:false,error}，
    前端 toast 显示——不是 500，也不会留下一份通篇「—」的半截产物。
    ``what`` 说清导出的对象（'报告' / '数据表'）。
    """
    cur = _normalize_data(data if data is not None else _current_data())
    if dipole.is_empty_data(cur):
        raise ValueError('还没有可导出%s的数据：当前一格实验读数都没有。'
                         '请先点「载入示例数据」，或导入课程原始表、手工填写、'
                         '回读数据表后再导出%s。' % (what, what))
    return cur


# ---------------------------------------------------------------- 导出
def _report_filename(cfg):
    name = str(cfg.get('student_name') or '').strip()
    sid = str(cfg.get('student_id') or '').strip()
    stem = '-'.join([p for p in (sid, name) if p]) or '未命名'
    return '%s-偶极矩.docx' % stem


def _safe_filename(name):
    for ch in '\\/:*?"<>|':
        name = name.replace(ch, '_')
    return name.strip() or 'report.docx'


def _locked(path):
    d, f = os.path.dirname(path), os.path.basename(path)
    return os.path.exists(os.path.join(d, '~$' + f))


def _unique_path(path, max_tries=50):
    if not os.path.exists(path) and not _locked(path):
        return path, ''
    base, ext = os.path.splitext(path)
    for i in range(2, max_tries + 2):
        cand = '%s(%d)%s' % (base, i, ext)
        if not os.path.exists(cand) and not _locked(cand):
            return cand, '目标文件被占用或已存在，已改名为 %s' % os.path.basename(cand)
    return path, ''


def _export(cfg, data):
    """导出报告。整段串行：并发 / 连点两下时不能算出同一个文件名。"""
    with EXPORT_LOCK:
        return _export_locked(cfg, data)


def _export_locked(cfg, data):
    # 空数据先挡下来：报告通篇是「—」和空表，对用户没有意义，而 report 里
    # 深层的 KeyError/TypeError 消息也更不友好（见 _guard_empty_export）。
    _guard_empty_export(data, '报告')
    an = _analysis(cfg, data)
    # 报告 3.3 密度表要按「平行读数 + 平均」列出各次实测：analyze 的返回里
    # 没有原始读数（只有均值），照 _export_data 同一口径把归一化后的界面数据
    # 挂到**副本**上再交给 report（STATE 缓存的 an 本身不动）。
    an_doc = exportdata.attach(an, _normalize_data(
        data if data is not None else _current_data()), cfg)
    # 导出报告**不写数据文件**：保存由 /api/data 负责。原来这里会
    # save_data(DATA_FILE, STATE['data'])，于是「载入示例 → 计算 → 一键生成报告」
    # 会把用户真实的实验读数整个替换成示例数据，前端却只提示"报告已生成"。
    name = _safe_filename(_report_filename(cfg))
    stem = os.path.splitext(name)[0]
    out_dir = os.path.join(OUT_DIR, stem)
    os.makedirs(out_dir, exist_ok=True)
    out, note = _unique_path(os.path.join(out_dir, name))
    plots = os.path.join(out_dir, 'figures')
    logs = []
    # matplotlib 的 mathtext 解析器是进程级全局状态：预览与导出同时建图会互相踩
    # （实测 4 导出 + 12 预览 → 全报 ParseException）。这里也拿 PREVIEW_LOCK，
    # 让「建图 + savefig」全局串行。锁序 EXPORT_LOCK -> PREVIEW_LOCK，
    # 与只拿 PREVIEW_LOCK 的预览路径不冲突，不成环。
    with PREVIEW_LOCK:
        rpt.build_report(an_doc, cfg, out, plots, TEMPLATE,
                         progress=lambda m: logs.append(m))
    try:
        workspace.save(out_dir, {'config': cfg, 'data': data}, cfg,
                       '偶极矩', TEMPLATE)
    except Exception as exc:                         # noqa: BLE001
        logs.append('工作区快照写入失败：%s' % exc)
    return dict(ok=True, path=out, note=note, logs=logs, figures=plots)


def _data_target(path):
    """数据表允许覆盖同名文件（它是中间产物），只有被 Excel 占用时才换名。"""
    if not _locked(path):
        return path, ''
    base, ext = os.path.splitext(path)
    for i in range(2, 52):
        cand = '%s(%d)%s' % (base, i, ext)
        if not _locked(cand):
            return cand, '同名数据表正被 Excel 打开，已改名为 %s' % os.path.basename(cand)
    return path, ''


def _export_data(cfg, data, fmt='xlsx'):
    """把计算结果导出成 xlsx / csv 数据表。只读，不回写数据 JSON。

    偶极矩的内核输出不带原始平行读数与 config（与表面吸附不同），
    交给 exportdata 前先用 attach 把它们挂到分析结果上。
    """
    fmt = 'csv' if str(fmt).lower() == 'csv' else 'xlsx'
    # 空数据导出来的表整张是空格，回读时又会被 importdata 判成「没有完整行」
    # 而报错——同样挡在最前面给一句人话（400，不是 500）。
    _guard_empty_export(data, '数据表')
    data_n = _normalize_data(data if data is not None else _current_data())
    an = exportdata.attach(_analysis(cfg, data_n), data_n, cfg)
    name = _safe_filename(_report_filename(cfg))
    stem = os.path.splitext(name)[0]
    out_dir = os.path.join(OUT_DIR, stem)
    path = exportdata.suggest_path(out_dir, stem, fmt)
    path, note = _data_target(path)
    try:
        exportdata.write(an, path, fmt)
    except PermissionError:
        path, note = _unique_path(path)
        exportdata.write(an, path, fmt)
    return dict(ok=True, path=path, fmt=fmt, note=note)


# ---------------------------------------------------------------- 数据文件
def _data_dir(query=None):
    """当前数据目录：``?dir=`` 覆盖 > 已算过的 cfg > 工具自己的 data/。

    返回的目录**可能还不存在**（新解压的可移植包里没有 data/）——
    ``/api/files`` 会如实报 exists=False，界面显示「还没有数据文件」。
    """
    query = query or {}
    cfg = STATE.get('config') or _config_from()
    data_dir = (query.get('dir') or [''])[0] or cfg.get('data_dir') or ''
    if not data_dir:
        data_dir = DEFAULT_DATA_DIR
    return data_dir


def _import_dirs():
    """课程原始数据目录（导入来源）：按优先级列出**实际存在**的那几个。

    与「数据目录」是两回事：数据目录是数据文件存哪儿（``<工具>/data``），
    这里只是「学校的处理表通常放在哪些位置」，用来给界面一个便捷入口。
    """
    suite = os.path.dirname(os.path.abspath(ROOT))
    out = []
    for rel in IMPORT_DIR_CANDIDATES:
        path = rel if os.path.isabs(rel) else os.path.join(suite, rel)
        if os.path.isdir(path):
            out.append(os.path.abspath(path))
    return out


def _files(query):
    """``GET /api/files``：数据目录里的数据文件清单（相对路径）+ 目录信息。

    偶极矩导入的是课程的「数据处理2.xlsx」（偶极矩实验表格布局）；
    一个学期下来目录里会攒几百个文件，所以前端要能按关键字过滤。

    另外把**课程原始数据目录**（如果存在）一并告诉前端：那是导入来源，
    用户不必先手动把目录粘贴进来。
    """
    data_dir = _data_dir(query)
    payload = filepick.index_payload(data_dir)
    payload['data_filename'] = DATA_FILENAME
    payload['target'] = _data_path()
    payload['target_rel'] = os.path.basename(payload['target'])
    payload['target_exists'] = os.path.isfile(payload['target'])
    payload['import_dirs'] = _import_dirs()
    return payload


def _allowed_roots():
    """``/api/import/read`` 允许读的根目录：当前数据目录 + 课程原始数据目录。

    这是一份**白名单**：先按这些根把用户给的路径解析成绝对路径，落不进
    任何一个根就拒绝。绝不用「字符串以 .. 开头」这种判据——
    ``a/../..`` 就绕过去了。
    """
    roots = []
    for path in [_data_dir()] + _import_dirs():
        if path and os.path.isdir(path):
            roots.append(os.path.normpath(os.path.abspath(path)))
    return roots


def _resolve_import_path(raw):
    """把前端传来的路径解析成一个**在白名单根目录内**的绝对路径（否则空串）。

    支持两种输入：相对路径（相对当前数据目录，来自 ``/api/files``）与
    绝对路径（来自系统文件选择窗口）。
    """
    raw = str(raw or '').strip().strip('"')
    if not raw:
        return ''
    roots = _allowed_roots()
    if not roots:
        return ''
    if os.path.isabs(raw):
        target = os.path.normpath(os.path.abspath(raw))
        for root in roots:
            if (target + os.sep).startswith(root + os.sep):
                return target
        return ''
    # 相对路径依次在每个根下试（先数据目录，再课程原始目录）
    for root in roots:
        cand = dataloc.resolve_rel(root, raw)
        if cand and os.path.isfile(cand):
            return cand
    return ''


def _read_import(path):
    """读一个本地数据文件供 /api/import 使用（不经过浏览器上传）。

    走与 ``_import('file', …)`` **完全相同**的解析函数，不另写一套：
    从文件夹里选文件和从浏览器上传一份 xlsx，得到的结果必须一致。

    安全：只允许读白名单目录（当前数据目录 + 课程原始数据目录）里的文件，
    见 :func:`_resolve_import_path`。
    """
    full = _resolve_import_path(path)
    if not full or not os.path.isfile(full):
        return {'ok': False,
                'error': '文件不在允许的目录内：%s' % (path or '（空）')}
    with open(full, 'rb') as fh:
        raw = fh.read()
    fname = os.path.basename(full)
    rows = _parse_bytes(raw, fname)
    if not rows.get('solutions'):
        return {'ok': False,
                'error': '没有从 %s 里读到溶液数据行' % fname}
    return {'ok': True, 'kind': 'file', 'rows': rows, 'name': fname,
            'path': full}


def _file_b64(query):
    """GET /api/fileb64：把数据目录里的文件读成 base64（给 xlsx 整表回读用）。

    与 /api/import/read 同一套限制：只允许数据目录内部（``?dir=`` 可覆盖）
    + dataloc.DATA_EXTS 白名单后缀 + 体积上限，路径先过 dataloc.resolve_rel
    （拒绝 ../ 穿越），不提供「按绝对路径读任意本地文件」的能力。
    前端拿到字节后走 /api/import_table 解析（本工具导出的数据表）；
    课程处理表仍走 /api/import/read，两条通道互不影响。
    """
    d = _data_dir(query)
    rel = str((query.get('rel') or [''])[0] or '').strip()
    path = dataloc.resolve_rel(d, rel) if (d and rel) else ''
    if not path or not os.path.isfile(path):
        return {'ok': False, 'error': '找不到文件：%s' % rel}
    if not path.lower().endswith(tuple(e.lower() for e in dataloc.DATA_EXTS)):
        return {'ok': False, 'error': '不是数据文件：%s' % rel}
    size = os.path.getsize(path)
    if size > MAX_BODY_BYTES:
        return {'ok': False,
                'error': '文件太大（%.1f MB）：%s' % (size / 1048576.0, rel)}
    with open(path, 'rb') as fh:
        raw = fh.read()
    return {'ok': True, 'name': os.path.basename(path), 'rel': rel,
            'dir': os.path.abspath(d), 'size': size,
            'b64': base64.b64encode(raw).decode('ascii')}


# ---------------------------------------------------------------- 导入
def _parse_bytes(raw, fname):
    """把一份 xlsx/csv 的字节解析成 ``{solutions, cyclo, butanol}``。

    上传（浏览器 ``<input type=file>``）与「从文件夹选」（:func:`_read_import`）
    共用这一份，两条路得到的行必须逐字段一致。
    """
    rows = None
    if fname.lower().endswith(('.xlsx', '.xlsm', '.xls')):
        rows = _parse_workbook(io.BytesIO(raw))
    if rows is None:
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = raw.decode('gbk', 'replace')
        rows = _parse_text(text)
    return rows


def _import(kind, payload):
    """kind=file：读 xlsx/csv 的数据处理表（数据处理.xlsx 布局）；
    kind=weigh：粘贴 m1, m2 两列；kind=cap：粘贴 C'样 一列。"""
    if kind == 'file':
        raw = base64.b64decode(payload.get('b64') or '')
        fname = str(payload.get('name') or '')
        rows = _parse_bytes(raw, fname)
        if not rows.get('solutions'):
            return dict(ok=False, error='没有从文件里读到溶液数据行')
        return dict(ok=True, kind='file', rows=rows)
    if kind in ('weigh', 'cap'):
        rows = dipole.parse_numeric_rows(payload.get('text') or '')
        return dict(ok=True, kind=kind, rows=rows, count=len(rows))
    return dict(ok=False, error='未知导入类型：%s' % kind)


def _parse_workbook(fobj):
    import openpyxl
    wb = openpyxl.load_workbook(fobj, data_only=True)
    out = {'solutions': [], 'cyclo': None, 'butanol': None}
    for ws in wb.worksheets:
        for row in ws.iter_rows(values_only=True):
            label = str(row[0]).strip() if row and row[0] is not None else ''
            nums = [v for v in row[1:] if isinstance(v, (int, float))
                    and not isinstance(v, bool)]
            if label in ('环己烷', '正丁醇'):
                # ρ 与 C′样 一样是「平行读数列表」：课程处理表里只记了一个
                # 读数就是长度 1 的列表，界面照样铺两个格子等着补读。
                rec = {'rho': [nums[0]] if nums else []}
                if len(nums) > 1:
                    rec['c_sample' if label == '环己烷' else 'n'] = (
                        [nums[1]] if label == '环己烷' else nums[1])
                out['cyclo' if label == '环己烷' else 'butanol'] = rec
                continue
            try:
                no = int(float(label))
            except ValueError:
                continue
            if 1 <= no <= 20 and len(nums) >= 4:
                # 数据处理表布局：m1, m2, x(算好), ρ, C'样 —— nums 里第 3 个是 x
                if len(nums) >= 5 and 0.005 < nums[2] < 0.5:
                    out['solutions'].append({'m_butanol': nums[0],
                                             'm_solvent': nums[1],
                                             'rho': [nums[3]],
                                             'c_sample': [nums[4]]})
                else:
                    out['solutions'].append({'m_butanol': nums[0],
                                             'm_solvent': nums[1],
                                             'rho': [nums[2]],
                                             'c_sample': [nums[3]]})
    return out


def _parse_text(text):
    """两列/多列文本：m1, m2（称量）或 C'样（电容）。"""
    rows = dipole.parse_numeric_rows(text)
    return {'solutions': [{'m_butanol': r[0], 'm_solvent': r[1]} for r in rows],
            'cyclo': None, 'butanol': None}


def _import_table(payload, cfg):
    """POST /api/import_table：把本工具导出的 xlsx/csv 数据表读回读数与配置。

    与 /api/import（kind=file，读课程「数据处理2.xlsx」原始处理表）是**两条
    通道**：这里只认「导出数据表」按钮导出的表，表头对不上就报错（错误里
    会说明该走哪个入口）。

    纯读：只返回 data/config，绝不写数据 JSON / settings.json —— 落盘仍由
    /api/data、/api/settings 负责（与 exportdata 的只读口径一致）。
    表里没有的项沿用 payload 里当前的 data，不清空。
    """
    raw = base64.b64decode(payload.get('b64') or '')
    name = str(payload.get('name') or '')
    base = _normalize_data(payload.get('data')) if payload.get('data') else \
        _normalize_data(_current_data())
    res = importdata.read(name, raw, base)
    data = res['data']
    # 只回填表里真有的配置项；其余沿用当前值（_coerce 保证键都在白名单里）
    merged = dict(cfg)
    merged.update(res['config'])
    merged = _coerce(default_config(), {'config': merged})
    return dict(ok=True, name=name, data=data, config=merged,
                info=res['info'], warnings=res['warnings'])


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    # 单次 socket 读写超时：半截请求最多占住线程这么久就断开。
    timeout = 30
    server_version = 'PChemDipole/1.0'

    def log_message(self, fmt, *args):
        if os.environ.get('PCAL_DEBUG'):
            sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError):
            pass

    def _json(self, obj, code=200):
        # 用 core_json_dumps：json.dumps 默认把 nan/inf 写成裸 NaN/Infinity，
        # 那不是合法 JSON，浏览器 res.json() 直接抛语法错 → 整页「初始化失败」。
        # 这里统一把非有限值转成 null（前端显示「—」），并禁用 allow_nan。
        self._send(code, core_json_dumps(obj))

    def _error(self, exc):
        """把异常回给前端。traceback 只在本机调试（PCAL_DEBUG=1）时附带——
        原来无条件回 trace，等于把内部路径结构和异常栈都吐给调用方。"""
        payload = {'ok': False, 'error': str(exc)}
        if os.environ.get('PCAL_DEBUG'):
            payload['trace'] = traceback.format_exc()
        self._json(payload, 400)

    def _body(self):
        n = int(self.headers.get('Content-Length') or 0)
        # Content-Length 为负时 rfile.read(-1) 会一直读到连接关闭；超过上限同理——
        # 一个声明 1 GB 的慢速请求能长期占住一个线程（实测 30 个悬挂 = 30 个线程）。
        if n < 0 or n > MAX_BODY_BYTES:
            raise BodyTooLarge('请求体 %s 字节，超过上限 %d 字节'
                               % (n, MAX_BODY_BYTES))
        if not n:
            return {}
        return json.loads(self.rfile.read(n).decode('utf-8'))

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        q = urllib.parse.parse_qs(u.query)
        try:
            if path in ('/', '/index.html'):
                return self._file(os.path.join(WEB_DIR, 'index.html'),
                                  'text/html; charset=utf-8')
            if path.startswith('/static/'):
                return self._static(path[len('/static/'):])
            if path == '/api/state':
                cfg = _config_from()
                an = _analysis(cfg)
                return self._json(_summary(an))
            if path == '/api/settings':
                return self._json({'ok': True,
                                   'config': default_config_with_saved(load_settings()),
                                   'defaults': default_config(),
                                   'settings_file': SETTINGS_FILE,
                                   'has_saved': bool(load_settings())})
            if path == '/api/sample':
                return self._json({'ok': True, 'data': dipole.sample_data()})
            if path == '/api/pickdir':
                initial = (q.get('initial') or [''])[0]
                return self._json({'ok': True, 'path': pick_folder(initial)})
            if path == '/api/pickfile':
                initial = (q.get('initial') or [''])[0]
                exts = [e for e in (q.get('exts') or [''])[0].split(';') if e]
                return self._json({'ok': True,
                                   'path': pick_file(initial, exts or None)})
            if path == '/api/files':
                return self._json(_files(q))
            if path == '/api/import/read':
                # 从数据文件夹里读一份 xlsx/csv（不必再经浏览器上传）
                return self._json(_read_import((q.get('path') or [''])[0]))
            if path == '/api/fileb64':
                # 数据目录内的文件按字节取（xlsx 数据表整表回读用）
                return self._json(_file_b64(q))
            if path == '/api/preview':
                cfg = STATE.get('config') or _config_from()
                data = STATE.get('data') or _current_data()
                kind = (q.get('kind') or ['eps_fit'])[0]
                with PREVIEW_LOCK:
                    png = _preview(kind, cfg, data)
                return self._send(200, png, 'image/png')
            return self._json({'ok': False, 'error': 'not found: ' + path}, 404)
        except Exception as exc:                       # noqa: BLE001
            return self._error(exc)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            if u.path == '/api/calc':
                body = self._body()
                cfg = _config_from(body)
                an = _analysis(cfg, body.get('data'), force=True)
                return self._json(_summary(an))
            if u.path == '/api/export':
                body = self._body()
                cfg = _config_from(body)
                return self._json(_export(cfg, body.get('data')))
            if u.path == '/api/export_data':
                body = self._body()
                cfg = _config_from(body)
                fmt = (q.get('fmt') or ['xlsx'])[0]
                return self._json(_export_data(cfg, body.get('data'), fmt))
            if u.path == '/api/settings':
                cfg = _config_from(self._body())
                data = save_settings(cfg)
                return self._json({'ok': True, 'saved': data,
                                   'config': default_config_with_saved(data),
                                   'has_saved': True})
            if u.path == '/api/data':
                body = self._body()
                raw = body.get('data')
                data = _normalize_data(raw)
                cfg = _config_from(body)
                path = _data_path(cfg)
                # 旧版前端（或旧草稿）提交的是「顶层 c_empty + 行内没有 c_empty」，
                # 且顶层 C′空 可能是空的（旧页面里的输入框读不到）：别让它把
                # 已保存的逐行 C′空 清空。新界面每行带 c_empty 键，不走这里。
                if isinstance(raw, dict) and 'c_empty' in raw \
                        and 'c_empty' not in (raw.get('cyclo') or {}) \
                        and all('c_empty' not in (s or {})
                                for s in (raw.get('solutions') or [])) \
                        and not dipole._any_num(raw.get('c_empty')) \
                        and os.path.exists(path):
                    old = _normalize_data(load_data(path))
                    data['cyclo']['c_empty'] = old['cyclo']['c_empty']
                    for i, row in enumerate(data['solutions']):
                        if i < len(old['solutions']):
                            row['c_empty'] = old['solutions'][i]['c_empty']
                # 写盘与 STATE 更新放同一把锁：原来 STATE['data'] 在锁外写，
                # 会与 _analysis() 里的 STATE.update 交叉，读到混合态。
                with LOCK:
                    save_data(path, data)
                    STATE['data'] = data
                    STATE['config'] = cfg
                return self._json({'ok': True, 'data_file': path,
                                   'data_dir': cfg.get('data_dir') or ''})
            if u.path == '/api/import':
                kind = (q.get('kind') or ['file'])[0]
                body = self._body()
                return self._json(_import(kind, body))
            if u.path == '/api/import_table':
                # 只认本工具导出的数据表（与 /api/import 的课程处理表严格分开）
                body = self._body()
                return self._json(_import_table(body, _config_from(body)))
            return self._json({'ok': False, 'error': 'not found: ' + u.path}, 404)
        except BodyTooLarge as exc:
            return self._json({'ok': False, 'error': str(exc)}, 413)
        except Exception as exc:                       # noqa: BLE001
            return self._error(exc)

    def do_DELETE(self):
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path == '/api/settings':
                try:
                    os.remove(SETTINGS_FILE)
                except FileNotFoundError:
                    pass
                return self._json({'ok': True, 'config': default_config(),
                                   'defaults': default_config(), 'has_saved': False})
            return self._json({'ok': False, 'error': 'not found: ' + u.path}, 404)
        except Exception as exc:                       # noqa: BLE001
            return self._error(exc)

    # ---------- 静态文件
    def _static(self, rel):
        rel = rel.replace('\\', '/').lstrip('/')
        target = os.path.normpath(os.path.join(WEB_DIR, rel))
        # 补 os.sep：原来只比前缀，同级的 web2/ 兄弟目录也能通过
        # （/static/../web2/secret.txt 会 200）。
        root = os.path.normpath(WEB_DIR) + os.sep
        if not (target + os.sep).startswith(root):
            return self._json({'ok': False, 'error': 'forbidden'}, 403)
        ext = os.path.splitext(target)[1].lower()
        ctype = {'.css': 'text/css; charset=utf-8',
                 '.js': 'application/javascript; charset=utf-8',
                 '.svg': 'image/svg+xml', '.png': 'image/png',
                 '.json': 'application/json'}.get(ext, 'application/octet-stream')
        return self._file(target, ctype)

    def _file(self, path, ctype):
        if not os.path.exists(path):
            return self._json({'ok': False, 'error': 'missing ' + path}, 404)
        with open(path, 'rb') as fh:
            data = fh.read()
        self._send(200, data, ctype)


# ---------------------------------------------------------------- 启动
def _port_busy(port):
    """端口上是否已有服务在监听。

    不能只用 bind 探测：ThreadingHTTPServer 默认 allow_reuse_address=True，
    两边都带 SO_REUSEADDR 时 Windows 允许同端口重复 bind，探测会误判成空闲，
    于是新实例起在同一端口、请求却被旧实例吞掉（"时好时坏"的由来）。
    这里先 connect_ex 复核，再不带 SO_REUSEADDR 地 bind。
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        if s.connect_ex(('127.0.0.1', port)) == 0:
            return True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(('127.0.0.1', port))
        except OSError:
            return True
    return False


def _free_port(preferred=8831):
    for port in range(preferred, preferred + 60):
        if not _port_busy(port):
            return port
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    port = 0
    open_browser = True
    for i, a in enumerate(argv):
        if a == '--port' and i + 1 < len(argv):
            port = int(argv[i + 1])
        elif a == '--no-browser':
            open_browser = False
    if not port:
        port = _free_port()
    if not port:
        raise SystemExit('没有可用端口')

    cfg = _config_from()
    try:
        _analysis(cfg, force=True)
    except Exception as exc:                           # noqa: BLE001
        print('⚠ 初次计算失败：%s' % exc)

    srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    url = 'http://127.0.0.1:%d' % port
    print('稀溶液法偶极矩实验报告生成器')
    print('  数据文件：%s' % _data_path(cfg))
    print('  数据目录：%s' % (cfg.get('data_dir') or ''))
    print('  输出目录：%s' % OUT_DIR)
    print('  地址：%s   （Ctrl+C 退出）' % url)
    if open_browser:
        threading.Thread(target=lambda: (__import__('time').sleep(0.6),
                                         webbrowser.open(url)), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\n已退出')
    finally:
        srv.server_close()


if __name__ == '__main__':
    main()
