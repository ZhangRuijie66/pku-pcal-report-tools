# -*- coding: utf-8 -*-
"""溶液表面吸附实验报告生成 —— 本地网页服务。"""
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
TEMPLATE = os.path.join(ROOT, 'templates', '表面吸附报告模板2026.docx')
DATA_DIR = os.path.join(ROOT, 'data')
DATA_FILE = os.path.join(DATA_DIR, '表面吸附数据.json')
OUT_DIR = os.path.join(os.path.dirname(ROOT), '实验报告输出')

sys.path.insert(0, ROOT)

from pcal import adsorption, plotting                      # noqa: E402
from pcal.jsonutil import core_json_dumps
from pcal import report as rpt                             # noqa: E402
from pcal import exportdata
from pcal import importdata
from pcal import dataloc, filepick
from pcal import profile
from pcal import workspace
from pcal.atomicio import atomic_write_json
from pcal.analysis import (default_config, default_config_with_saved,  # noqa: E402
                           load_data, save_data, PERSIST_KEYS)

SETTINGS_FILE = os.path.join(ROOT, 'settings.json')
STATE = {'analysis': None, 'config': None, 'data': None, 'key': None}
LOCK = threading.Lock()
PREVIEW_LOCK = threading.Lock()   # matplotlib 不是线程安全的
EXPORT_LOCK = threading.Lock()    # 导出串行：并发 / 连点两下时不能算出同一个文件名
MAX_BODY_BYTES = 8 * 1024 * 1024  # 请求体上限，超过直接 413，绝不去 rfile.read


class BodyTooLarge(ValueError):
    """Content-Length 非法或超过 MAX_BODY_BYTES。"""


# ---------------------------------------------------------------- 数据目录
# 数据本体在 data/表面吸附数据.json；「数据目录」指从哪里翻要**导入**的
# CSV/TXT（课程软件导出的读数）。推导顺序见 dataloc：记住的 ＞ 课程原始
# 数据目录（相对套件根，跟着包走）＞ 本工具 data/。最后一档一定存在。
_COURSE_DIRS = ('物理化学实验/物理化学实验/表面吸附',)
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


def _file_text(query):
    """GET /api/filetext：把浏览目录里的数据文件读成文本。

    只读端点，且**只允许浏览目录内部 + 白名单后缀 + 体积上限**：
    路径先过 dataloc.resolve_rel（拒绝 ../ 穿越），不提供「按绕对路径读
    任意本地文件」的能力（那正是燃烧热工具下线 /api/file 的原因）。
    前端拿到文本后仍走既有的 /api/import，解析逻辑一行没动。
    """
    with LOCK:
        cfg = STATE.get('config')
    d = _browse_dir(query, cfg)
    rel = str((query.get('rel') or [''])[0] or '').strip()
    path = dataloc.resolve_rel(d, rel) if (d and rel) else ''
    if not path or not os.path.isfile(path):
        return {'ok': False, 'error': '找不到文件：%s' % rel}
    if not path.lower().endswith(('.csv', '.txt', '.tsv')):
        return {'ok': False, 'error': '不是 CSV/TXT 文件：%s' % rel}
    size = os.path.getsize(path)
    if size > MAX_BODY_BYTES:
        return {'ok': False,
                'error': '文件太大（%.1f MB）：%s' % (size / 1048576.0, rel)}
    with open(path, 'r', encoding='utf-8-sig', errors='replace') as fh:
        text = fh.read()
    return {'ok': True, 'name': os.path.basename(path), 'rel': rel,
            'dir': os.path.abspath(d), 'size': size, 'text': text}


def _file_b64(query):
    """GET /api/fileb64：把浏览目录里的数据文件读成 base64（给 xlsx 用）。

    与 /api/filetext 同一套限制：只允许浏览目录内部 + 白名单后缀 + 体积上限，
    路径先过 dataloc.resolve_rel（拒绝 ../ 穿越）。前端拿到字节后走
    /api/import_table 解析，**不再提供按绝对路径读任意文件的能力**。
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
    return {'ok': True, 'name': os.path.basename(path), 'rel': rel,
            'dir': os.path.abspath(d), 'size': size,
            'b64': base64.b64encode(raw).decode('ascii')}


def _import_table(payload, cfg):
    """POST /api/import_table：把导出的 xlsx/csv 数据表读回读数与配置。

    纯读：只返回 data/config，绝不写 data/表面吸附数据.json —— 落盘仍由
    /api/data 负责（与 exportdata 的只读口径一致，见 SKILL §21）。
    表里没有的项（如吊片法纯水读数）沿用 payload 里当前的 data，不清空。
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
            if isinstance(ref, int):
                cfg[key] = int(round(cfg[key]))
        else:
            cfg[key] = value
    return cfg


def _config_from(payload=None):
    cfg = default_config_with_saved(load_settings())
    if payload:
        cfg = _coerce(cfg, payload)
    return cfg


def _normalize_data(data):
    """把界面传来的字符串/空值整理成计算内核能直接用的结构。

    空占位行**不丢**（照旧保留 c=None、读数 None 的行）：默认表格按
    示例规模铺空行等着填，「添加一行」也靠这条不把它们压掉。
    """
    if not isinstance(data, dict):
        # 没有可整理的输入 → 空壳（键、行数、读数格数同示例，读数全空），
        # 不再回退示例数据：打开网页就把 2025 年的示例读数当成"当前数据"，
        # 导出报告会张冠李戴。
        return _normalize_data(adsorption.empty_data())

    def num(v, default=0.0):
        try:
            return float(v) if v not in (None, '') else default
        except (TypeError, ValueError):
            return default

    def nums(values):
        """读数数组：**空位保留成 None**（保住平行读数的列数与格子位置），
        非数字折成 None。丢空位会让「默认铺的空行/没读满的行」在下一次
        往返中被压扁，前端也就没法连续「添加一行」。
        """
        out = []
        for v in values or []:
            if v is None or v == '':
                out.append(None)
                continue
            try:
                out.append(float(v))
            except (TypeError, ValueError):
                out.append(None)
        return out

    out = dict(data)
    for key in ('temperature_bubble', 'temperature_plate', 'gamma_water',
                'sigma_read', 'sigma_plate'):
        if key in out:
            value = num(out[key], None)
            if value is None:
                out.pop(key)        # 空值交给内核的默认值，float(None) 会崩
            else:
                out[key] = value
    for key in ('zero', 'water_bubble'):
        if isinstance(out.get(key), dict):
            out[key] = {'left': nums(out[key].get('left')),
                        'right': nums(out[key].get('right'))}
    out['water_plate'] = nums(out.get('water_plate'))
    for key in ('bubble', 'plate'):
        rows = []
        for it in out.get(key) or []:
            # 空占位行原样保留（c=None、读数全 None）：内核 analyze() 负责
            # 跳过，报告/导出表不会出现空行；删掉就回到「加不了第二行」。
            if key == 'bubble':
                rows.append({'c': num(it.get('c'), None),
                             'left': nums(it.get('left')),
                             'right': nums(it.get('right')),
                             'fit': bool(it.get('fit'))})
            else:
                rows.append({'c': num(it.get('c'), None),
                             'gamma': nums(it.get('gamma')),
                             'fit': bool(it.get('fit'))})
        out[key] = rows
    return out


def _current_data():
    if STATE.get('data') is not None:
        return STATE['data']
    if os.path.exists(DATA_FILE):
        try:
            return _normalize_data(load_data(DATA_FILE))
        except (OSError, ValueError):
            pass
    # 没有已保存数据 → 空结构（默认不再载入示例；示例由界面「载入示例数据」
    # 走 /api/sample 显式获取）。
    return _normalize_data(adsorption.empty_data())


def _analysis(cfg, data=None, force=False):
    data = _normalize_data(data if data is not None else _current_data())
    key = json.dumps({'cfg': {k: cfg.get(k) for k in PERSIST_KEYS},
                      'data': data}, sort_keys=True, default=str)
    with LOCK:
        if not force and STATE['key'] == key and STATE['analysis'] is not None:
            return STATE['analysis']
        an = adsorption.analyze(data, cfg)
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

    def m_payload(m):
        return dict(
            method=m['method'], label=m['label'], axis=m['axis'],
            temperature=m['temperature'], gamma_water=m.get('gamma_water'),
            repeat_n=m.get('repeat_n'),
            zero_correction=m.get('zero_correction'),
            sigma_read=m.get('sigma_read'), sigma_inst=m.get('sigma_inst'),
            zero=dict(dh=m.get('zero', {}).get('dh'),
                      sigma_dh=m.get('zero', {}).get('sigma_dh'),
                      left=m.get('zero', {}).get('left', {}).get('mean'),
                      right=m.get('zero', {}).get('right', {}).get('mean'))
            if m.get('zero') else None,
            water=dict(dh=m['water'].get('dh'), sigma_dh=m['water'].get('sigma_dh'),
                       left=m['water'].get('left', {}).get('mean'),
                       right=m['water'].get('right', {}).get('mean'),
                       mean=m['water'].get('mean'), sigma=m['water'].get('sigma'))
            if m.get('water') else None,
            rows=[dict(c=r['c'],
                       left_mean=r.get('left', {}).get('mean'),
                       left_sigma=r.get('left', {}).get('sigma'),
                       right_mean=r.get('right', {}).get('mean'),
                       right_sigma=r.get('right', {}).get('sigma'),
                       dh=r.get('dh'), sigma_dh=r.get('sigma_dh'),
                       gamma=r.get('gamma'), sigma_gamma=r.get('sigma_gamma'),
                       derived=r.get('derived'),
                       fit=r.get('fit')) for r in m['rows']],
            height=m.get('height'),
            fit=m['fit'],
            gamma_inf=m['gamma_inf'], sigma_gamma_inf=m['sigma_gamma_inf'],
            q=m['q'], sigma_q=m['sigma_q'], qc_rows=m['qc_rows'])

    return {
        'ok': True,
        'config': cfg,
        'defaults': default_config(),
        'has_saved': bool(load_settings()),
        'settings_file': SETTINGS_FILE,
        'data_file': DATA_FILE,
        'data_dir': default_data_dir(str((cfg or {}).get('data_dir') or '')),
        'data': data,
        'bubble': m_payload(an['bubble']),
        'plate': m_payload(an['plate']),
        'height': an.get('height'),
        'comparison': an['comparison'],
        # 空数据时内核只会给「线性区选点少于 2 个」这类技术性提醒；
        # 这里补一条人话，界面警告卡直接说明现在是待输入状态。
        'warnings': (['尚未录入实验数据（当前为空）：可点「载入示例数据」，'
                      '或在数据表里手工填写/回读数据后再计算、导出报告。']
                     if adsorption.is_empty_data(data) else [])
        + list(an['warnings']),
        'q_literature': an['q_literature'],
        'axis': an['axis'],
        'out_dir': OUT_DIR,
        'template': TEMPLATE,
        'report_name': _report_filename(cfg),
    }


# ---------------------------------------------------------------- 预览
def _preview(kind, cfg, data, query):
    an = _analysis(cfg, data)
    import matplotlib.pyplot as plt

    def png(fig):
        buf = io.BytesIO()
        fig.savefig(buf, format='png', dpi=plotting.DPI_PREVIEW,
                    bbox_inches='tight')
        plt.close(fig)
        return buf.getvalue()

    m = an['bubble'] if kind.startswith('bubble') else an['plate']
    if kind.endswith('_curve'):
        return png(plotting.make_curve_figure(m))
    if kind.endswith('_fit'):
        return png(plotting.make_fit_figure(m))
    if kind == 'qc':
        return png(plotting.make_qc_figure(an))
    import matplotlib.pyplot as _plt
    fig, ax = _plt.subplots(figsize=(5, 3), dpi=100)
    ax.text(0.5, 0.5, 'no data', ha='center', va='center',
            fontsize=13 * plotting.CURVE_SCALE)
    ax.axis('off')
    return png(fig)


# ---------------------------------------------------------------- 导出
def _report_filename(cfg):
    name = str(cfg.get('student_name') or '').strip()
    sid = str(cfg.get('student_id') or '').strip()
    stem = '-'.join([p for p in (sid, name) if p]) or '未命名'
    return '%s-表面吸附.docx' % stem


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
    # 空数据导出：报告通篇是 nan/空表，对用户没有意义，且 deep 在 report
    # 里的异常消息（TypeError 之类）也不友好。挡在最前面给一句人话——
    # 由 do_POST 的 _error 统一回 400 + {ok:false,error}，前端 toast 显示。
    cur = _normalize_data(data if data is not None else _current_data())
    if adsorption.is_empty_data(cur):
        raise ValueError('还没有可导出报告的数据：气泡法/吊片法的数据表都是空的。'
                         '请先点「载入示例数据」，或在数据表里录入/回读数据。')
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
                       '表面吸附', TEMPLATE)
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
    """把计算结果导出成 xlsx / csv。只读，不回写 data/表面吸附数据.json。"""
    fmt = 'csv' if str(fmt).lower() == 'csv' else 'xlsx'
    an = _analysis(cfg, data)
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


# ---------------------------------------------------------------- 导入
def _import(kind, text):
    rows = adsorption.parse_numeric_rows(text)
    if kind == 'bubble':
        return dict(ok=True, kind=kind, rows=adsorption.rows_to_bubble(rows),
                    count=len(rows))
    if kind == 'plate':
        return dict(ok=True, kind=kind, rows=adsorption.rows_to_plate(rows),
                    count=len(rows))
    if kind in ('zero', 'water_bubble'):
        if not rows:
            return dict(ok=False, error='没有读到数字')
        r = rows[0]
        if len(r) >= 6:
            return dict(ok=True, kind=kind,
                        left=r[0:3], right=r[3:6])
        if len(r) >= 2:
            return dict(ok=True, kind=kind, left=[r[0]], right=[r[1]])
        return dict(ok=False, error='需要 6 列（左1~3、右1~3）或 2 列（左、右）')
    return dict(ok=False, error='未知导入类型：%s' % kind)


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    # 单次 socket 读写超时：半截请求最多占住线程这么久就断开。
    timeout = 30
    server_version = 'PChemAdsorption/1.0'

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
                return self._json({'ok': True,
                                   'data': adsorption.sample_data(),
                                   'config': {'zero_correction': False}})
            if path == '/api/preview':
                cfg = STATE.get('config') or _config_from()
                data = STATE.get('data') or _current_data()
                kind = (q.get('kind') or ['bubble_curve'])[0]
                with PREVIEW_LOCK:
                    png = _preview(kind, cfg, data, q)
                return self._send(200, png, 'image/png')
            if path == '/api/files':
                return self._json(_files_payload(q))
            if path == '/api/filetext':
                return self._json(_file_text(q))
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
                    initial, exts or ('.csv', '.txt', '.tsv'))})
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
                data = _normalize_data(body.get('data'))
                # 写盘与 STATE 更新放同一把锁：原来 STATE['data'] 在锁外写，
                # 会与 _analysis() 里的 STATE.update 交叉，读到混合态。
                with LOCK:
                    save_data(DATA_FILE, data)
                    STATE['data'] = data
                return self._json({'ok': True, 'data_file': DATA_FILE})
            if u.path == '/api/import':
                kind = (q.get('kind') or ['bubble'])[0]
                body = self._body()
                return self._json(_import(kind, body.get('text') or ''))
            if u.path == '/api/import_table':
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


def _free_port(preferred=8771):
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
    print('溶液表面吸附实验报告生成器')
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
