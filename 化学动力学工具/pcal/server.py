# -*- coding: utf-8 -*-
"""化学反应动力学实验报告生成 —— 本地网页服务。"""
from __future__ import annotations

import base64
import io
import json
import math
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
TEMPLATE = os.path.join(ROOT, 'templates', '化学动力学报告模板2026.docx')
DATA_DIR = os.path.join(ROOT, 'data')
DATA_FILE = os.path.join(DATA_DIR, '化学动力学数据.json')
OUT_DIR = os.path.join(os.path.dirname(ROOT), '实验报告输出')

sys.path.insert(0, ROOT)

from pcal import kinetics, plotting                       # noqa: E402
from pcal.jsonutil import core_json_dumps
from pcal import report as rpt                            # noqa: E402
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
# 数据本体在 data/化学动力学数据.json；「数据目录」指从哪里翻要**导入**的
# xlsx/csv（Polariputer 导出）。推导顺序见 dataloc：记住的 ＞ 课程原始
# 数据目录（相对套件根，跟着包走）＞ 本工具 data/。最后一档一定存在。
_COURSE_DIRS = ('物理化学实验/物理化学实验/动力学',)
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
    路径先过 dataloc.resolve_rel（拒绝 ../ 穿越），不提供「按绕对路径读
    任意本地文件」的能力（那正是燃烧热工具下线 /api/file 的原因）。
    前端拿到字节后仍走既有的 /api/import，解析逻辑一行没动。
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
        v = float(o)
        # nan/inf 不能进 JSON（不是合法字面量），统一成 None
        return v if math.isfinite(v) else None
    if isinstance(o, np.bool_):
        return bool(o)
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


def _num(v, default=None):
    try:
        return float(v) if v not in (None, '') else default
    except (TypeError, ValueError):
        return default


def _normalize_data(data):
    """把磁盘/前端来的数据规整成内核需要的形状。

    非 dict（文件读不出来、body 里没带 data、半截 JSON）→ **空壳结构**
    （与示例同行列规模、读数全 None），不再是示例数据：内置示例是
    「2025 年别人的读数」，悄悄当成用户的数据来算，报告里的数字就全是假的。

    ⚠ 空行/空组**一律保留**：打开界面默认按示例规模铺空行等着填，
    「+ 添加一行/一组」也靠这条不丢行——一旦过滤掉空位，下一次读取就会
    把刚加的空行吞掉（用户长期要求，2026-11-29 定下的口径）。
    读数是否为空由内核按「填过数的行」判断（kinetics.cal_row_filled 等）。
    """
    if not isinstance(data, dict):
        data = {}

    def points(vals):
        out = []
        for p in vals or []:
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                # 空位（None）原样保留：前端才知道这一组铺了几行空格
                out.append([_num(p[0]), _num(p[1])])
        return out

    # 先铺一份空壳结构的键，再用传入值覆盖 —— 保证任何来源的数据键都齐全，
    # 「空」只有一种写法（kinetics.empty_data），不会出现有的键有、有的没有。
    out = dict(kinetics.empty_data())
    out.update(data)
    for key in ('temperature_c', 'sucrose_stock', 'alpha_inf_measured'):
        if key in out:
            v = _num(out[key])
            out[key] = v
    cal = []
    for p in out.get('calibration') or []:
        # 空行也保留：c / alpha 允许为 None（待填的占位行）
        item = {'c': _num(p.get('c')), 'alpha': _num(p.get('alpha'))}
        # n / sd 必须保留：报告表 1 要示出重复次数（用户 2026-11-10 要求），
        # 在前端与后端之间来回传时若被过滤掉，界面上的次数就静默回 1。
        n = _num(p.get('n'))
        item['n'] = int(n) if (n is not None and n >= 1) else 1
        sd = _num(p.get('sd'))
        item['sd'] = sd if (sd is not None and sd >= 0) else None
        cal.append(item)
    out['calibration'] = cal
    out['calibration_exclude'] = [int(i) for i in (out.get('calibration_exclude') or [])
                                  if str(i).strip() != '']
    groups = []
    for g in out.get('groups') or []:
        # 没编号的组同样保留（label 为空串）：那是界面上等着填的空壳行；
        # 内核按「填没填」决定它是否参与计算，这里丢了加行就会被吞。
        groups.append({
            'label': str(g.get('label') or '').strip(),
            'acid_nominal': _num(g.get('acid_nominal')),
            'acid_true': _num(g.get('acid_true')),
            'alpha_inf': _num(g.get('alpha_inf')),
            'exclude': [int(i) for i in (g.get('exclude') or [])
                        if str(i).strip() != ''],
            'data': points(g.get('data')),
        })
    out['groups'] = groups
    return out


def _current_data():
    """当前数据：内存 STATE ＞ 已保存的 data/*.json ＞ **示例同规模空壳**。

    ⚠ 最后一级以前是 ``kinetics.sample_data()``：没有存档时一打开网页就看到
    2025 年的 5 组示例读数，表格、图、报告里全是别人的数字，而界面上没有任何
    地方说明这一点。现在是 ``kinetics.empty_data()`` 的空壳——行数照示例铺
    （5 组 × 15~18 个空格、8 行标定）但读数一律留空，示例数据只能通过
    「载入示例数据」（GET /api/sample）或导入/手输进来。
    """
    if STATE.get('data') is not None:
        return STATE['data']
    if os.path.exists(DATA_FILE):
        try:
            return _normalize_data(load_data(DATA_FILE))
        except (OSError, ValueError):
            pass
    return _normalize_data(None)


def _is_blank(data):
    """一份数据里是否一条**填过数**的读数都没有。

    ⚠ 判据是「填没填」，不是「有没有行」：默认打开时表格按示例规模铺
    空壳行（标定 8 行、每组十几个 [None, None]），那些行全是 None。
    按行数判断会把空壳当成有数据，放行一份满屏「—」的假报告导出。

    非 dict（请求体里 data 写成列表/字符串等）也算「没有读数」——
    后面 `_normalize_data` 会把它规整成空壳，这里不能先 .get 抛 AttributeError。
    """
    d = data if isinstance(data, dict) else {}
    if any(kinetics.cal_row_filled(p) for p in (d.get('calibration') or [])):
        return False
    return not any(kinetics.group_filled(g) for g in (d.get('groups') or []))


def _analysis(cfg, data=None, force=False):
    data = _normalize_data(data if data is not None else _current_data())
    key = json.dumps({'cfg': {k: cfg.get(k) for k in PERSIST_KEYS},
                      'data': data}, sort_keys=True, default=str)
    with LOCK:
        if not force and STATE['key'] == key and STATE['analysis'] is not None:
            return STATE['analysis']
        an = kinetics.analyze(data, cfg)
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
    groups = []
    for g in an['groups']:
        groups.append(dict(
            label=g['label'], acid_nominal=g['acid_nominal'],
            acid_true=g['acid_true'],
            # acid_eff = 实际用于计算的 c(H⁺)（手填优先，否则按系数换算）
            acid_eff=g.get('acid_eff'), acid_source=g.get('acid_source'),
            alpha_inf=g['alpha_inf'],
            exclude=g['exclude'], n=g['n'], data=g['data'],
            all_data=g['all_data'], alpha0_fit=g['alpha0_fit'],
            k1=g['k1'], sigma_k1=g['sigma_k1'],
            t_half=g['t_half'], sigma_t_half=g['sigma_t_half'],
            r2={k: (v['r2'] if v else None) for k, v in g['fits'].items()},
            fits={k: (dict(slope=v['slope'], intercept=v['intercept'],
                           sigma_slope=v['sigma_slope'],
                           sigma_intercept=v['sigma_intercept'], r2=v['r2'],
                           n=v['n']) if v else None)
                  for k, v in g['fits'].items()},
        ))
    return {
        'ok': True, 'config': cfg, 'defaults': default_config(),
        'has_saved': bool(load_settings()), 'settings_file': SETTINGS_FILE,
        'data_file': DATA_FILE,
        'data_dir': default_data_dir(str((cfg or {}).get('data_dir') or '')),
        'data': data,
        'calibration': an['calibration'], 'alpha_inf': an['alpha_inf'],
        'alpha0': an['alpha0'], 'c0': an['c0'],
        'groups': groups, 'order': an['order'],
        'rate_law': an['rate_law'], 'loglog': an['loglog'],
        # c(H⁺) 的换算口径：系数，以及哪些组的 c(H⁺) 是由标称值换算来的
        'acid_ratio': (an.get('acid') or {}).get('ratio'),
        'acid_derived': (an.get('acid') or {}).get('derived') or [],
        'warnings': an['warnings'], 'temperature': an['temperature'],
        'out_dir': OUT_DIR, 'template': TEMPLATE,
        'report_name': _report_filename(cfg),
        'group_labels': [g['label'] for g in an['groups']],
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

    if kind == 'calibration':
        return png(plotting.make_calibration_figure(an['calibration']))
    if kind == 'alpha_t':
        return png(plotting.make_alpha_t_figure(an['groups']))
    if kind == 'order':
        label = (query.get('group') or [cfg.get('order_group') or ''])[0]
        g = next((x for x in an['groups'] if x['label'] == label), None)
        if g is None and an['groups']:
            g = an['groups'][0]
        if g:
            return png(plotting.make_order_figure(g))
    if kind == 'first_order':
        return png(plotting.make_first_order_figure(an['groups']))
    if kind == 'rate_law' and an['rate_law']:
        return png(plotting.make_rate_law_figure(an['rate_law']))
    if kind == 'loglog' and an['loglog']:
        return png(plotting.make_loglog_figure(an['loglog']))
    fig, ax = plt.subplots(figsize=plotting.FIGURE_LAYOUT['calibration'][0], dpi=120)
    ax.text(0.5, 0.5, 'no data', ha='center', va='center',
            fontsize=13 * plotting.STYLE_SCALES['calibration'])
    ax.axis('off')
    return png(fig)


# ---------------------------------------------------------------- 导出
def _report_filename(cfg):
    name = str(cfg.get('student_name') or '').strip()
    sid = str(cfg.get('student_id') or '').strip()
    stem = '-'.join([p for p in (sid, name) if p]) or '未命名'
    return '%s-化学动力学.docx' % stem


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


class ReportDataMissing(ValueError):
    """一条读数都没有却要导出报告。

    这种报告能正常生成（各处印满「—」和空表），看起来像一份做完了的报告，
    比报错危险得多——所以直接拒绝，让界面回一条 400 + 人能看懂的原因。
    """


def _export_locked(cfg, data):
    if _is_blank(data if data is not None else _current_data()):
        raise ReportDataMissing(
            '当前没有可导出的实验数据（标定读数和动力学数据点都是空的）。'
            '请先点「载入示例数据」看完整流程，或导入 xlsx/csv、手工输入读数。')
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
                       '化学动力学', TEMPLATE)
    except Exception as exc:                         # noqa: BLE001
        logs.append('工作区快照写入失败：%s' % exc)
    return dict(ok=True, path=out, note=note, logs=logs, figures=plots)


# ---------------------------------------------------------------- 导入
class ImportError_(ValueError):
    """导入时文件类型不对（例如把静态读数导入动态分组）。"""


def _stem_of(filename):
    return os.path.splitext(os.path.basename(str(filename or '')))[0]


def _import(kind, text, raw, filename):
    """把上传的文件解析成前端需要的数据。

    ``kind`` 有四种：

    ============== ======================================================
    ``group``      动态测量 xlsx → ``points``（α–t 时间序列）
    ``calibration``标定表 → ``rows``（c–α 对）；**也接受静态读数**，此时
                   用文件名里的浓度（唯一且明确时）配这一组重复读数的平均值
    ``alpha_inf``  静态读数 → α∞ 的平均值与重复次数
    ``static``     纯查看静态读数（不写进任何字段）
    ============== ======================================================

    ⚠ 2026-11-10 的原始 bug 就是这里没有按类型分流：静态文件的
    ``index/steps/angle`` 被 ``parse_points`` 的 ``r[1], r[-1]`` 兜底
    解析成 ``[steps, angle]``，整条动力学曲线的时间轴变成步数。
    现在**先认列名、再按类型分流**，类型不匹配就明确报错。
    """
    fn = (filename or '').lower()
    stem = _stem_of(filename)
    is_xlsx = fn.endswith(('.xlsx', '.xlsm')) or (raw and raw[:2] == b'PK')

    if kind == 'group':
        if is_xlsx:
            res = kinetics.parse_measurement_xlsx(raw, stem=stem)
            if res['kind'] == kinetics.KIND_STATIC:
                raise ImportError_(
                    '「%s」是静态测量（只有 steps/angle，没有 time 列），'
                    '不能导入动力学分组。静态读数请用「导入标定表」或'
                    '「导入 α∞」。' % (filename or '文件'))
            if res['kind'] != kinetics.KIND_DYNAMIC or not res['points']:
                raise ImportError_(
                    '「%s」不像是动态测量文件：%s'
                    % (filename or '文件',
                       '；'.join(res['warnings']) or '没有 time/angle 数据列'))
            return dict(ok=True, kind=kind, points=res['points'],
                        temperature=res['temperature'],
                        sucrose=res['sucrose'], acid=res['acid'],
                        count=len(res['points']))
        pts = kinetics.parse_points(text or '')
        if not pts:
            raise ImportError_(
                '「%s」里没有解析出 t–α 数据点；如果这是静态重复读数，'
                '请改用「导入标定表」或「导入 α∞」。' % (filename or '文本'))
        return dict(ok=True, kind=kind, points=pts, count=len(pts))

    if kind in ('alpha_inf', 'static'):
        if is_xlsx:
            res = kinetics.parse_measurement_xlsx(raw, stem=stem)
            alpha = res['alpha']
            warn = res['warnings']
        else:
            alpha, warn = kinetics.parse_static_text(text or ''), []
        if not alpha or not alpha['n']:
            raise ImportError_('「%s」里没有可用的旋光度读数：%s'
                               % (filename or '文件', '；'.join(warn) or '无数字'))
        return dict(ok=True, kind=kind, alpha=alpha, count=alpha['n'],
                    c_hint=(res.get('c_hint') if is_xlsx else None),
                    warnings=warn)

    if kind == 'calibration':
        if is_xlsx:
            res = kinetics.parse_measurement_xlsx(raw, stem=stem)
            if res['kind'] == kinetics.KIND_CALIB:
                return dict(ok=True, kind=kind,
                            rows=[{'c': p['c'], 'alpha': p['alpha'],
                                   'n': p.get('n') or 1,
                                   'sd': p.get('sd')}
                                  for p in res['rows']],
                            count=len(res['rows']), mode='table')
            if res['kind'] == kinetics.KIND_STATIC and res['alpha']:
                # 静态读数 → 一个标定点：浓度只能来自文件名
                alpha = res['alpha']
                return dict(ok=True, kind=kind, mode='point',
                            point={'c': res['c_hint'],
                                   'alpha': alpha['mean'],
                                   'sd': alpha['sd'], 'n': alpha['n']},
                            c_hint=res['c_hint'], count=1,
                            warnings=res['warnings'])
            if res['kind'] == kinetics.KIND_DYNAMIC:
                raise ImportError_(
                    '「%s」是动态测量（含 time 列），请导入到动力学分组。'
                    % (filename or '文件'))
            raise ImportError_('「%s」认不出标定所需的列：%s'
                               % (filename or '文件',
                                  '；'.join(res['warnings']) or '缺 c/angle 表头'))
        rows = kinetics.parse_calibration(text or '')
        if not rows:
            raise ImportError_('「%s」里没有解析出 c–α 数据对。' % (filename or '文本'))
        return dict(ok=True, kind=kind, mode='table', rows=rows,
                    count=len(rows))

    raise ImportError_('未知导入类型：%s' % kind)


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    # 单次 socket 读写超时：半截请求最多占住线程这么久就断开。
    timeout = 30
    server_version = 'PChemKinetics/1.0'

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
        """回 JSON，**保证输出是合法 JSON**。

        ⚠ ``json.dumps`` 默认把 ``float('nan')`` / ``inf`` 写成裸
        ``NaN`` / ``Infinity`` —— **那不是合法 JSON**，浏览器
        ``await res.json()`` 会抛
        ``Unexpected token 'N', ...is not valid JSON``，
        整个页面卡在「初始化失败」（2026-11-10 真栽过一次：内核里
        alpha_inf 的 sd 取到 nan，/api/state 整包坏掉，界面打不开）。

        两层保险：
        1. 递归把非有限的 float 换成 None（前端显示成「—」而不是 NaN）；
        2. ``allow_nan=False``：万一还有漏网的，宁可抛异常走 _error
           回一条可读错误，也不要吐出半截坏 JSON。
        """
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
                return self._json(_summary(_analysis(cfg)))
            if path == '/api/settings':
                return self._json({'ok': True,
                                   'config': default_config_with_saved(load_settings()),
                                   'defaults': default_config(),
                                   'settings_file': SETTINGS_FILE,
                                   'has_saved': bool(load_settings())})
            if path == '/api/sample':
                return self._json({'ok': True, 'data': kinetics.sample_data()})
            if path == '/api/preview':
                cfg = STATE.get('config') or _config_from()
                data = STATE.get('data') or _current_data()
                kind = (q.get('kind') or ['calibration'])[0]
                with PREVIEW_LOCK:
                    png = _preview(kind, cfg, data, q)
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
        except Exception as exc:                        # noqa: BLE001
            return self._error(exc)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            if u.path == '/api/calc':
                body = self._body()
                cfg = _config_from(body)
                return self._json(_summary(_analysis(cfg, body.get('data'), force=True)))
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
                kind = (q.get('kind') or ['group'])[0]
                filename = (q.get('filename') or [''])[0]
                ctype = (self.headers.get('Content-Type') or '')
                n = int(self.headers.get('Content-Length') or 0)
                if n < 0 or n > MAX_BODY_BYTES:
                    raise BodyTooLarge('请求体 %s 字节，超过上限 %d 字节'
                                       % (n, MAX_BODY_BYTES))
                raw = self.rfile.read(n) if n else b''
                if 'application/json' in ctype:
                    body = json.loads(raw.decode('utf-8')) if raw else {}
                    text = body.get('text') or ''
                    raw = b''
                else:
                    text = raw.decode('utf-8', 'replace')
                return self._json(_import(kind, text, raw, filename))
            return self._json({'ok': False, 'error': 'not found: ' + u.path}, 404)
        except BodyTooLarge as exc:
            return self._json({'ok': False, 'error': str(exc)}, 413)
        except Exception as exc:                        # noqa: BLE001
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
        except Exception as exc:                        # noqa: BLE001
            return self._error(exc)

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


def _free_port(preferred=8811):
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
    print('化学反应动力学实验报告生成器')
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
