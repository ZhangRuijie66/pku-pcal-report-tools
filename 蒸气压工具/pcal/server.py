# -*- coding: utf-8 -*-
"""液体饱和蒸气压实验报告生成 —— 本地网页服务。"""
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
TEMPLATE = os.path.join(ROOT, 'templates', '蒸气压报告模板2026.docx')
DATA_DIR = os.path.join(ROOT, 'data')
DATA_FILE = os.path.join(DATA_DIR, '蒸气压数据.json')
OUT_DIR = os.path.join(os.path.dirname(ROOT), '实验报告输出')

sys.path.insert(0, ROOT)

from pcal import plotting, vapor                        # noqa: E402
from pcal.jsonutil import core_json_dumps
from pcal import report as rpt                          # noqa: E402
from pcal import dataloc, filepick
from pcal import profile
from pcal import workspace
from pcal.atomicio import atomic_write_json
from pcal.analysis import (default_config, default_config_with_saved,  # noqa: E402
                           load_data, save_data, PERSIST_KEYS)

SETTINGS_FILE = os.path.join(ROOT, 'settings.json')
STATE = {'analysis': None, 'config': None, 'data': None, 'key': None,
         'diag': None, 'diag_key': None}
LOCK = threading.Lock()
PREVIEW_LOCK = threading.Lock()   # matplotlib 不是线程安全的
EXPORT_LOCK = threading.Lock()    # 导出串行：并发 / 连点两下时不能算出同一个文件名
MAX_BODY_BYTES = 8 * 1024 * 1024  # 请求体上限，超过直接 413，绝不去 rfile.read


class BodyTooLarge(ValueError):
    """Content-Length 非法或超过 MAX_BODY_BYTES。"""


# ---------------------------------------------------------------- 数据目录
# 这四个「手工录入 + 导入文件」型模块的数据本体在 data/蒸气压数据.json；
# 「数据目录」指的是**从哪里翻文件来导入**。推导顺序（见 dataloc）：
#   记住的 data_dir ＞ 课程原始数据目录（相对套件根，跟着包走）
#   ＞ 本工具的 data/。最后一档一定存在，换机器解压后不会开天窗。
_COURSE_DIRS = ('物理化学实验/物理化学实验/蒸气压',)
_LOCAL_DATA = os.path.join(ROOT, 'data')


def default_data_dir(saved=''):
    """推一个**一定存在**的数据目录，绝不写死任何一台机器的绝对路径。"""
    return dataloc.find_data_dir(ROOT, saved,
                                 extra=_COURSE_DIRS + (_LOCAL_DATA,))


def _browse_dir(query=None, cfg=None):
    """当前浏览目录：请求参数 ＞ config ＞ settings.json ＞ 推导默认。"""
    asked = str(((query or {}).get('dir') or [''])[0] or '').strip()
    if asked:
        return asked
    saved = str((cfg or {}).get('data_dir') or '').strip()
    if not saved:
        saved = str(load_settings().get('data_dir') or '')
    return default_data_dir(saved)


def _files_payload(query):
    """GET /api/files：列出可导入的数据文件（相对路径，前端自己过滤）。"""
    with LOCK:
        cfg = STATE.get('config')
    d = _browse_dir(query, cfg)
    if not os.path.isdir(d):
        return {'ok': False, 'dir': d, 'files': [], 'total': 0,
                'error': '目录不存在：%s' % d}
    return filepick.index_payload(d, dataloc.list_data_files(d))


def _file_b64(query):
    """GET /api/fileb64：把浏览目录里的数据文件读成 base64。

    只读端点，且**只允许浏览目录内部 + 白名单后缀 + 体积上限**：
    路径先过 dataloc.resolve_rel（拒绝 ../ 穿越），不提供「按绝对路径读
    任意本地文件」的能力（那正是燃烧热工具下线 /api/file 的原因）。
    """
    with LOCK:
        cfg = STATE.get('config')
    d = _browse_dir(query, cfg)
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
    return {'ok': True, 'name': os.path.basename(path),
            'dir': os.path.abspath(d), 'rel': rel, 'size': size,
            'b64': base64.b64encode(raw).decode('ascii')}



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
        if isinstance(ref, bool):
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
    """整理成内核格式，**空行原样保留**（[None, None] 占位，不丢行）。

    默认表格按示例数据的行列规模铺空行（vapor.empty_data/skeleton），
    丢了占位行就回到「打开只有 0 行、加行被吞」的老问题。拟合侧不受影响：
    vapor.analyze 内部走 keep_blank=False 的口径，只看填过数的行。

    **非 dict（None / 字符串 / 列表）一律当空壳**，不再回退内置示例：
    半截 JSON 或界面上的空表不该变成 2025 年的读数。"""
    if not isinstance(data, dict):
        return vapor.empty_data()
    return vapor.normalize_data(data, keep_blank=True)


def _current_data():
    """当前数据：内存 STATE ＞ data/蒸气压数据.json ＞ **与示例同行列规模的空壳**。

    最后一级以前是 `vapor.sample_data()`：网页一打开就把 2025 年那批示例读数
    显示成"我的数据"，用户没注意就一路点到导出报告。现在默认是空壳
    （行数照示例铺、读数全空，见 vapor.empty_data），示例只能通过界面上的
    「载入示例数据」（GET /api/sample）或导入 / 手工录入进来。
    """
    if STATE.get('data') is not None:
        return STATE['data']
    if os.path.exists(DATA_FILE):
        try:
            return _normalize_data(load_data(DATA_FILE))
        except (OSError, ValueError):
            pass
    return vapor.empty_data()


def _data_key(data):
    """数据的指纹。诊断信息（哪些行被排除）只跟**数据**有关，与配置无关——

    早先把它挂在「cfg + data」的 key 上，于是用户在界面上改了日期/室温再点
    重算，key 一变诊断就丢了，「被排除的读数」卡片突然空掉，看起来像数据好了。

    空壳（只有占位空行）有自己唯一的指纹（读数为 null），与示例/真实数据的
    指纹不同，所以示例那批诊断不会挂到空壳上；`_analysis` 里再加一道
    「没有读数就不认领历史诊断」的硬保险。
    """
    return json.dumps(_normalize_data(data), sort_keys=True, default=str)


def _is_sample_data(data):
    """这份数据是不是内置的示例（2025 那批）。

    对示例数据的比对按「两支的读数完全一致」判断，不比 float 的位模式，
    免得 JSON 往返之后精度抖动导致判不出来。示例只是占位，不能与用户的
    真实读数混在一份报告里。

    默认当前数据已经改成空表（见 _current_data），但 **旧的
    data/蒸气压数据.json 里可能还存着上一次「载入示例」留下的读数**，
    这条判据继续负责把那种情况整份替换掉。空表不是示例（长度对不上）。
    """
    try:
        sample = vapor.normalize_data(vapor.sample_data())
        cur = vapor.normalize_data(data)
    except (ValueError, TypeError):
        return False
    for key in ('water', 'cyclo'):
        for part in ('atm', 'series'):
            a = [list(map(float, r)) for r in sample[key][part]]
            b = [list(map(float, r)) for r in cur[key][part]]
            if len(a) != len(b):
                return False
            for ra, rb in zip(a, b):
                if abs(ra[0] - rb[0]) > 1e-9 or abs(ra[1] - rb[1]) > 1e-9:
                    return False
    return True


def _analysis(cfg, data=None, force=False, diag=None):
    data = _normalize_data(data if data is not None else _current_data())
    key = json.dumps({'cfg': {k: cfg.get(k) for k in PERSIST_KEYS},
                      'data': data}, sort_keys=True, default=str)
    dkey = _data_key(data)
    empty = vapor.is_empty_data(data)
    with LOCK:
        if not force and STATE['key'] == key and STATE['analysis'] is not None:
            return STATE['analysis']
        # 诊断只跟着「这份数据」活着：同一份数据重算要能取回来，换数据就作废。
        # 空表额外不认领任何历史诊断 —— 否则「载入示例 → 导入 → 清空」之后
        # 再算，界面上的「被排除的读数」会把上一次的记录当成空表自己的。
        if diag is None and not empty and STATE.get('diag_key') == dkey:
            diag = STATE.get('diag')
        an = vapor.analyze(data, cfg, diag=diag)
        STATE.update(analysis=an, config=cfg, data=data, key=key,
                     diag=diag, diag_key=dkey if diag is not None else None)
        return an


def _liquid_payload(m):
    f = m.get('fit') or {}
    shift = m.get('shift')
    return dict(
        key=m['key'], name=m['name'], method=m['method'], section=m['section'],
        atm=[[float(r[0]), float(r[1])] for r in m['atm']],
        atm_avg=m.get('atm_avg'),
        series=[[float(r[0]), float(r[1])] for r in m['series']],
        fit=dict(
            A=f.get('A'), sigma_A=f.get('sigma_A'),
            B=f.get('B'), sigma_B=f.get('sigma_B'),
            r2=f.get('r2'), n=f.get('n'),
            tb=f.get('tb'), sigma_tb=f.get('sigma_tb'),
            dh_kJ=f.get('dh_kJ'), sigma_dh_kJ=f.get('sigma_dh_kJ'),
            ds=f.get('ds'), sigma_ds=f.get('sigma_ds')) if f else None,
        points=(f.get('points') if f else None),
        shift=dict(shift=shift['shift'], dh_kJ=shift['fit']['dh_kJ'],
                   sigma_dh_kJ=shift['fit']['sigma_dh_kJ'],
                   A=shift['fit']['A'], sigma_A=shift['fit']['sigma_A'],
                   B=shift['fit']['B'], sigma_B=shift['fit']['sigma_B'])
        if shift else None,
        lit=m.get('lit') or {},
        rel_tb=m.get('rel_tb'), rel_dh=m.get('rel_dh'),
        ds_minus_trouton=m.get('ds_minus_trouton'),
    )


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
    empty = vapor.is_empty_data(data)
    return {
        'ok': True,
        'config': cfg,
        'defaults': default_config(),
        'has_saved': bool(load_settings()),
        'settings_file': SETTINGS_FILE,
        'data_file': DATA_FILE,
        'data_dir': default_data_dir(str((cfg or {}).get('data_dir') or '')),
        'data': data,
        # 当前表里到底有没有读数：前端据此把状态栏写成「待输入」，
        # 而不是让人以为页面默认就带着数据（默认已是空表，不再载入示例）。
        'has_data': not empty,
        'water': _liquid_payload(an['water']),
        'cyclo': _liquid_payload(an['cyclo']),
        'trouton': an['trouton'],
        'p1': an['p1'],
        # 空壳时内核给的是「水还没有数据…」这类分支提示，这里再补一句总账，
        # 让警告卡第一行就说清现在是待输入状态（表格按示例铺了空行，但一格读数
        # 都没有，所以判「空」看的是有没有读数，不是有没有行）。
        'warnings': (['尚未录入实验数据（表格已按示例行数铺好空行，尚未填入读数）：'
                      '可点「载入示例数据」，'
                      '或从数据目录导入 xlsx/csv、粘贴读数、手工填写后再计算。']
                     if empty else []) + list(an['warnings']),
        # 导入诊断：哪些原始读数没进拟合、为什么（界面「被排除的读数」用）
        'rejected': an.get('rejected') or [],
        'import_notes': an.get('import_notes') or [],
        'lines': an.get('lines') or [],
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

    m = an['water'] if kind.startswith('water') else an['cyclo']
    if not m.get('fit'):
        # 默认不再载入示例，所以「没有可画的图」是正常状态，占位说明用人话。
        fig, ax = plt.subplots(figsize=(5, 3), dpi=100)
        ax.text(0.5, 0.5, '暂无数据\n导入 / 载入示例 / 手工录入后出图',
                ha='center', va='center', fontsize=13 * plotting.FIT_SCALE)
        ax.axis('off')
        return png(fig)
    if kind.endswith('_curve'):
        return png(plotting.make_curve_figure(m))
    if kind.endswith('_fit'):
        return png(plotting.make_fit_figure(m))
    fig, ax = plt.subplots(figsize=(5, 3), dpi=100)
    ax.text(0.5, 0.5, '暂无数据\n导入 / 载入示例 / 手工录入后出图',
            ha='center', va='center', fontsize=13 * plotting.FIT_SCALE)
    ax.axis('off')
    return png(fig)


# ---------------------------------------------------------------- 导出
def _report_filename(cfg):
    name = str(cfg.get('student_name') or '').strip()
    sid = str(cfg.get('student_id') or '').strip()
    stem = '-'.join([p for p in (sid, name) if p]) or '未命名'
    return '%s-蒸气压.docx' % stem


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
    # 空表就别导了：报告通篇是「—」和空表，对用户没有意义，而 report 里
    # 深层的 KeyError/TypeError 消息也更不友好。挡在最前面给一句人话——
    # 由 do_POST 的 _error 统一回 400 + {ok:false,error}，前端 toast 显示，
    # 不会是 500，也不会留下一份半截报告。
    cur = _normalize_data(data if data is not None else _current_data())
    if vapor.is_empty_data(cur):
        raise ValueError('还没有可导出报告的数据：水、环己烷两支读数表都是空的。'
                         '请先点「载入示例数据」，或从数据目录导入 xlsx/csv、'
                         '粘贴读数、手工填写后再导出。')
    an = _analysis(cfg, data)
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
        rpt.build_report(an, cfg, out, plots, TEMPLATE,
                         progress=lambda m: logs.append(m))
    try:
        workspace.save(out_dir, {'config': cfg, 'data': data}, cfg,
                       '蒸气压', TEMPLATE)
    except Exception as exc:                         # noqa: BLE001
        logs.append('工作区快照写入失败：%s' % exc)
    return dict(ok=True, path=out, note=note, logs=logs, figures=plots)


# ---------------------------------------------------------------- 导入
def _absorb_import(out, payload):
    """把一次导入并进当前数据与诊断，返回**合并后**的两支（供前端直接渲染）。

    这个实验要导两次文件（水 / 环己烷），旧实现每次整体替换，第二次导入会把
    第一支抹掉。这里改成按液体合并：

      · ``payload['replace']`` 指定只换哪一支（``water`` / ``cyclo``），
        缺省 ``auto`` = 新数据里非空的那一支；
      · 另一支沿用 STATE 里现有的数据；
      · 当前数据若是**空表**（默认状态）或内置示例（占位），第一次导入直接
        整份替换，不与示例混合。否则「导入 水.csv」会把 2025 示例的环己烷
        留在界面上，报告里就出现「别人的环己烷 + 我的水」这种最不该发生的情况；
      · 诊断（rejected / notes / lines）按液体累积，并按 data 指纹挂到 STATE，
        后续 /api/calc 能取回来（诊断与配置无关，见 _data_key）。
    """
    with LOCK:
        base = STATE.get('data')
        prev_diag = (STATE.get('diag') or {}) if STATE.get('diag_key') == \
            _data_key(base) else {}
    if base is None:
        base = _normalize_data(_current_data())
    if vapor.is_empty_data(base):
        # 空表没有可沿用的诊断：这一次导入的 rejected/notes 就是全部，
        # 别让上一次（示例或别的批次）的记录挂到清空后的表格上。
        prev_diag = {}
    if _is_sample_data(base):
        # 占位示例不是用户的实验数据：整份替换，也不要沿用它的分支
        base = vapor.empty_data()
        prev_diag = {}
    merged, replaced = vapor.merge_classified(
        base, {'water': out.get('water'), 'cyclo': out.get('cyclo')},
        target=str(payload.get('replace') or 'auto'))

    # ---- 诊断按液体累积
    rejected = list(prev_diag.get('rejected') or [])
    notes = list(prev_diag.get('notes') or [])
    lines = list(prev_diag.get('lines') or [])
    if replaced:
        rejected = [r for r in rejected
                    if r.get('key') not in replaced] + \
                   list(out.get('rejected') or [])
        lines = [l for l in lines if l.get('key') not in replaced] + \
                list(out.get('lines') or [])
        notes = notes + list(out.get('notes') or [])
    diag = {'rejected': rejected, 'notes': notes, 'lines': lines}

    with LOCK:
        STATE['diag'] = diag
        STATE['diag_key'] = _data_key(merged)
        # 也让下一次 _analysis 立刻用上合并后的数据
        STATE['data'] = merged
        STATE['key'] = None            # 强制重算

    out = dict(out)
    out['water'] = merged['water']
    out['cyclo'] = merged['cyclo']
    out['replaced'] = replaced
    out['rejected'] = diag['rejected']
    out['notes'] = diag['notes']
    out['lines'] = diag['lines']
    return out


def _import(kind, payload):
    """kind=file：整个 xlsx/csv 自动分两支；kind=water/cyclo：粘贴的 p,t 文本。

    返回体里除两支数据外，还带 ``classify_rows`` 的诊断：
      · ``rejected``  哪些读数没进任何一支，偏离多少、为什么；
      · ``notes``     分类过程中的判断说明（合并两支、伪直线被排除等）；
      · ``lines``     每支曲线自己的点数、外推常压沸点、R²。
    界面把这些逐行显示出来，用户才能核对「csv 有 15 行，报告里怎么只有 11 点」。
    """
    if kind == 'file':
        raw = base64.b64decode(payload.get('b64') or '')
        fname = str(payload.get('name') or '')
        rows = None
        if fname.lower().endswith(('.xlsx', '.xlsm', '.xls')):
            rows = vapor.parse_workbook(io.BytesIO(raw))
        if rows is None:
            # 采集软件导出的 csv 是 GBK（`temperature(°C)` 里的 ° 在 cp936 里
            # 是单字节 A1 E6），按 utf-8 解会直接失败；反过来也先试 utf-8-sig。
            try:
                text = raw.decode('utf-8-sig')
            except UnicodeDecodeError:
                text = raw.decode('gbk', 'replace')
            rows = vapor.parse_numeric_rows(text)
        if not rows:
            return dict(ok=False, error='没有从文件里读到 (p, t) 数据行'
                                        '（已尝试按表头认 pressure/temperature 列、'
                                        '并跳过第一列的时间）')
        try:
            c = vapor.classify_rows(rows)
        except ValueError as exc:
            return dict(ok=False, error=str(exc), rows=len(rows))
        return dict(ok=True, kind='file', count=len(rows),
                    water=c['water'], cyclo=c['cyclo'],
                    rejected=c['rejected'], notes=c['notes'], lines=c['lines'])
    if kind in ('water', 'cyclo'):
        rows = vapor.parse_numeric_rows(payload.get('text') or '')
        return dict(ok=True, kind=kind, rows=rows, count=len(rows))
    return dict(ok=False, error='未知导入类型：%s' % kind)


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    # 单次 socket 读写超时：半截请求最多占住线程这么久就断开。
    timeout = 30
    server_version = 'PChemVapor/1.0'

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
                # 内置示例**只**从这里给出（界面上的「载入示例数据」按钮）。
                # 默认当前数据是空表，不再自动载入示例，见 _current_data。
                return self._json({'ok': True, 'data': vapor.sample_data()})
            if path == '/api/preview':
                cfg = STATE.get('config') or _config_from()
                data = STATE.get('data') or _current_data()
                kind = (q.get('kind') or ['water_curve'])[0]
                with PREVIEW_LOCK:
                    png = _preview(kind, cfg, data)
                return self._send(200, png, 'image/png')
            if path == '/api/files':
                return self._json(_files_payload(q))
            if path == '/api/fileb64':
                return self._json(_file_b64(q))
            if path == '/api/pickdir':
                initial = (q.get('initial') or [''])[0] or _browse_dir(q)
                return self._json({'ok': True,
                                   'path': filepick.pick_folder(initial)})
            if path == '/api/pickfile':
                initial = (q.get('initial') or [''])[0] or _browse_dir(q)
                exts = [e for e in (q.get('exts') or [''])[0].split(';') if e]
                return self._json({'ok': True, 'path': filepick.pick_file(
                    initial, exts or dataloc.DATA_EXTS)})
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
            if u.path == '/api/settings':
                cfg = _config_from(self._body())
                data = save_settings(cfg)
                return self._json({'ok': True, 'saved': data,
                                   'config': default_config_with_saved(data),
                                   'has_saved': True})
            if u.path == '/api/data':
                body = self._body()
                data = _normalize_data(body.get('data'))
                # 写盘与 STATE 更新放同一把锁：原来 STATE['data'] 在锁外写，
                # 会与 _analysis() 里的 STATE.update 交叉，读到混合态。
                with LOCK:
                    save_data(DATA_FILE, data)
                    STATE['data'] = data
                return self._json({'ok': True, 'data_file': DATA_FILE})
            if u.path == '/api/import':
                kind = (q.get('kind') or ['file'])[0]
                body = self._body()
                out = _import(kind, body)
                if out.get('ok') and kind == 'file':
                    out = _absorb_import(out, body)
                return self._json(out)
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


def _free_port(preferred=8761):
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
    print('液体饱和蒸气压实验报告生成器')
    print('  数据文件：%s' % DATA_FILE)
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
