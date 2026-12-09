# -*- coding: utf-8 -*-
"""电导率实验报告一键生成 —— 本地网页服务。

启动后自动打开浏览器；所有计算都在本机完成，不联网、不上传数据。
"""
from __future__ import annotations

import base64
import copy
import io
import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB_DIR = os.path.join(ROOT, 'web')
TEMPLATE = os.path.join(ROOT, 'templates', '电导率报告模板2026.docx')
OUT_DIR = os.path.join(os.path.dirname(ROOT), '实验报告输出')

sys.path.insert(0, ROOT)

from pcal import conduct                         # noqa: E402
from pcal.jsonutil import core_json_dumps
from pcal import dataloc                         # noqa: E402
from pcal import exportdata                      # noqa: E402
from pcal import filepick                        # noqa: E402
from pcal import importdata                      # noqa: E402
from pcal import plotting                        # noqa: E402
from pcal import report as rpt                   # noqa: E402
from pcal import profile
from pcal import workspace
from pcal import analysis
from pcal import shared as sharedtable
from pcal.atomicio import atomic_write_json
from pcal.analysis import (Analysis, DATA_DIR_CANDIDATES, DATA_FILENAME,  # noqa: E402
                           PERSIST_KEYS, default_config,
                           default_config_with_saved)

SETTINGS_FILE = os.path.join(ROOT, 'settings.json')
STATE = {'analysis': None, 'config': None, 'key': None,
         # 共享数据表的解析结果（``analysis.analyze_shared`` 的返回值）：
         # 一旦读过就留着，_analysis() 重建时把它挂到 an.shared 上，
         # 导出报告就自动带上 4.2 节。
         'shared': None}
LOCK = threading.Lock()
PREVIEW_LOCK = threading.Lock()   # matplotlib 不是线程安全的
EXPORT_LOCK = threading.Lock()    # 导出串行：并发 / 连点两下时不能算出同一个文件名
MAX_BODY_BYTES = 8 * 1024 * 1024  # 请求体上限，超过直接 413，绝不去 rfile.read


class BodyTooLarge(ValueError):
    """Content-Length 非法或超过 MAX_BODY_BYTES。"""



# ---------------------------------------------------------------- 选择文件夹
def pick_folder(initial=None):
    """弹「选择文件夹」，返回绝对路径；取消返回 ''。

    实现已收进共享层 ``pcal/filepick.py``（tkinter 子进程，不阻塞服务线程，
    自动化测试用 ``PCAL_PICK_AUTO`` 接管）。这里只保留同签名入口，
    免得到处改调用点。
    """
    return filepick.pick_folder(initial, title='选择数据文件夹（电导率数据.json 所在目录）')


def pick_file(initial=None, exts=None):
    """弹「选择文件」，返回绝对路径；取消返回 ''。同 :func:`pick_folder`。"""
    return filepick.pick_file(initial, exts or ('.json',),
                              title='选择电导率数据文件（json）')


# ---------------------------------------------------------------- 设置文件
def load_settings():
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as fh:
            return profile.merge_saved(json.load(fh))
    except (OSError, ValueError):
        return profile.merge_saved({})


def save_settings(cfg):
    data = {k: cfg.get(k) for k in PERSIST_KEYS if k in cfg}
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


# ---------------------------------------------------------------- 计算
#: /api/data 与数据表回读共用的标量字段白名单（与 电导率数据.json 的键一致）
DATA_SCALARS = ('temp_c', 'kcl_label_uS', 'kcl_theory_uS',
                'cell_constant_label', 'cell_constant', 'kcl_after_uS',
                'kappa_w_uS', 'compensation')


def _config_from(payload=None):
    cfg = default_config_with_saved(load_settings())
    if payload:
        for key, value in (payload.get('config') or {}).items():
            if key not in cfg:
                continue
            ref = cfg[key]
            if isinstance(ref, (int, float)) and not isinstance(ref, bool):
                try:
                    value = float(value) if value not in (None, '') else ref
                except (TypeError, ValueError):
                    value = ref
            cfg[key] = value
    return cfg


def _coerce(cfg, payload):
    """config 白名单过滤（同 /api/state 那套，供 /api/import_table 复用）：
    只收 default_config() 认识且能合理转型的键，表里带进来的野键一律丢掉。"""
    base = default_config()
    for key, value in (payload.get('config') or {}).items():
        if key not in base:
            continue
        ref = cfg.get(key, base[key])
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


def _data_from_payload(cfg, payload_data):
    """把请求体里的 data 片段并进**当前磁盘数据**（与 /api/data 同一套白名单
    与 solutions 合并语义），但**纯读**：绝不落盘（写盘仍由 /api/data 负责）。"""
    data, _path, _warnings = conduct.load_data_ex(cfg.get('data_dir'))
    if not isinstance(payload_data, dict):
        return data
    for key in DATA_SCALARS:
        if key in payload_data:
            data[key] = payload_data[key]
    if isinstance(payload_data.get('solutions'), dict):
        for sk, sv in payload_data['solutions'].items():
            if isinstance(sv, dict):
                data['solutions'].setdefault(sk, {}).update(sv)
    if isinstance(payload_data.get('combo'), dict):
        data['combo'] = dict(payload_data['combo'])
    return data


def _analysis_with_data(cfg, data):
    """用给定的 data 跑一遍 Analysis（不读盘、不写盘），供数据表导出用。

    计算失败时返回 None —— 「结果」表只是核对用的推算值，
    不该因为它算不出来就把整张数据表导不出来。
    """
    an = Analysis(cfg)
    an.data = copy.deepcopy(data)
    an.data_dir = cfg.get('data_dir')
    an.data_path = None
    for sol in an.data.get('solutions', {}).values():
        if isinstance(sol, dict):
            sol.setdefault('conc', [])
            sol.setdefault('kappa', [])
    try:
        an.compute()
    except Exception:                              # noqa: BLE001
        return None
    return an


def _analysis(cfg, force=False):
    key = json.dumps({k: cfg.get(k) for k in PERSIST_KEYS},
                     sort_keys=True, default=str)
    with LOCK:
        if not force and STATE['key'] == key and STATE['analysis'] is not None:
            return STATE['analysis']
        an = Analysis(cfg).run()
        # 共享数据的组内统计（若已算过）挂上来：报告据此写 4.2 节。
        # 挂的是**上一次 _load_shared 的结果**，不在这里重新解析 xlsx——
        # 解析 + 逐人计算要几百毫秒，而每次改封面字段都会重跑 _analysis，
        # 在解析路径上重复做这件事会让界面明显变卡。
        shared = STATE.get('shared')
        if shared:
            idx = (shared.get('match') or {}).get('index')
            members = shared.get('members') or []
            if idx is not None and 0 <= idx < len(members):
                an.shared = shared
        STATE.update(analysis=an, config=cfg, key=key)
        return an


def _summary(an):
    cfg = an.cfg
    fits = an.fits

    def fit_dict(f):
        return dict(lam_inf=f['lam_inf'], sigma_inf=f['sigma_inf'],
                    k=f['k'], sigma_k=f['sigma_k'], r=f['r'],
                    x=f['x'], y=f['y'])

    def table_dict(rows):
        return [dict(c=r['c'], kappa=r['kappa'], kappa_corr=r['kappa_corr'],
                     lam=r['lam'], sigma_kappa=r['sigma_kappa']) for r in rows]

    km, kf = an.kmean, an.kfit
    return {
        'ok': True,
        'config': cfg,
        'defaults': default_config(),
        'has_saved': bool(load_settings()),
        'settings_file': SETTINGS_FILE,
        'data': an.data,
        'data_path': an.data_path,
        'ctx': {k: an.ctx.get(k) for k in
                ('kappa_w_us', 'kcl_label', 'kcl_theory', 'kcl_after',
                 'cell_label', 'cell', 'temp', 'compensation')},
        'tables': {k: table_dict(v) for k, v in an.tables.items()},
        'fits': {k: fit_dict(v) for k, v in fits.items()},
        # 空壳（一个读数都没填）时 esa/kmean/kfit 都是 None：
        # 这里必须原样给 null，**不能取下标**——/api/state 直接 500
        # 会让整页"初始化失败"，比结果区空着严重得多。
        'lam_hac': (an.esa or {}).get('lam_inf'),
        'sigma_hac': (an.esa or {}).get('sigma'),
        'lit_table': an.lit_table,
        'kmean': dict(mean=km['mean'], sigma=km['sigma'],
                      bottles=[dict(k=b['k'], alpha=b['alpha'],
                                    sigma_k=b['sigma_k'],
                                    sigma_kappa=b['sigma_kappa'])
                               for b in km['bottles']]) if km else None,
        'kfit': dict(K=kf['K'], sigma_K=kf['sigma_K'], k=kf['k'],
                     sigma_k=kf['sigma_k'], b=kf['b'], sigma_b=kf['sigma_b'],
                     r=kf['r'], x=kf['x'], y=kf['y']) if kf else None,
        'warnings': an.warnings,
        'out_dir': OUT_DIR,
        'data_dir': cfg.get('data_dir'),
        'template': TEMPLATE,
        'report_name': _report_filename(cfg),
        # 共享数据是否已读、认领到谁——界面据此显示状态并决定是否提示手选
        'shared': _shared_state_brief(),
    }


def _shared_state_brief():
    """给 ``/api/state`` 用的共享数据摘要（不含整份组内统计，体积太大）。"""
    shared = STATE.get('shared')
    if not shared:
        return {'loaded': False, 'path': '', 'match': {}, 'n': 0}
    match = dict(shared.get('match') or {})
    return {
        'loaded': True,
        'path': shared.get('path') or '',
        'n': (shared.get('group') or {}).get('n', 0),
        'match': match,
        'fixes': shared.get('fixes') or [],
        'suspects': shared.get('suspects') or [],
        'needs_choice': match.get('index') is None,
    }


# ---------------------------------------------------------------- 共享数据
def _shared_payload(result):
    """把 :func:`analysis.analyze_shared` 的结果转成可 JSON 化的 dict。

    ``Analysis`` 对象本身不能序列化，也不该把整份分析塞给前端；
    前端要的是「组内统计表 + 成员名单 + 认领结果 + 纠错记录」。
    """
    group = result.get('group') or {}
    members = []
    for m in result.get('members') or []:
        an = m.get('analysis')
        members.append(dict(
            no=m.get('no'), name=m.get('name'), is_me=bool(m.get('is_me')),
            lam_inf={k: (v or {}).get('lam_inf') for k, v in (m.get('lam') or {}).items()},
            lam_hac=m.get('lam_hac'),
            k_mean=((m.get('kmean') or {}) or {}).get('mean'),
            k_fit=((m.get('kfit') or {}) or {}).get('K'),
            warnings=list(getattr(an, 'warnings', []) or []),
        ))
    return {
        'ok': True,
        'n': group.get('n', 0),
        'names': group.get('names') or [],
        'members': members,
        'group': group,
        'meta': result.get('meta') or {},
        'fixes': result.get('fixes') or [],
        'suspects': result.get('suspects') or [],
        'match': result.get('match') or {},
    }


def _load_shared(payload=None, query=None):
    """``/api/shared``：解析共享数据表并返回组内统计。

    两种入口：``GET ?path=…``（已保存到设置里的路径）与
    ``POST {file_b64 | path, me_index}``。文件路径优先取请求里的，
    其次取 settings 里记住的，都没有就报错让用户先选表。
    """
    payload = payload or {}
    path = payload.get('path')
    me_index = payload.get('me_index')
    if query:
        qpath = (query.get('path') or [''])[0]
        path = path or qpath
        qidx = (query.get('me_index') or [''])[0]
        if qidx not in ('', None):
            try:
                me_index = int(qidx)
            except (TypeError, ValueError):
                me_index = None
    cfg = STATE.get('config') or _config_from()
    path = path or cfg.get('shared_path') or ''
    if me_index is None:
        me_index = cfg.get('shared_index')
        if isinstance(me_index, str) and me_index.strip() == '':
            me_index = None
        elif me_index is not None:
            try:
                me_index = int(me_index)
            except (TypeError, ValueError):
                me_index = None

    b64 = payload.get('file_b64')
    source = None
    if b64:
        import base64
        try:
            source = base64.b64decode(b64)
        except (ValueError, TypeError) as exc:
            raise ValueError('共享数据表的内容无法解码：%s' % exc)
    elif path:
        if not os.path.isfile(path):
            raise ValueError('共享数据表不存在：%s' % path)
        source = path
    else:
        raise ValueError('还没有选择共享数据表。请点「选择共享数据表」挑一份 '
                         '《电导率测定实验数据记录表》的 .xlsx。')

    base_cfg = _config_from()
    result = analysis.analyze_shared(
        source, base_cfg=base_cfg,
        me_name=(base_cfg.get('student_name') or '').strip() or None,
        me_index=me_index)
    result['path'] = path if path else ''
    # 存进 STATE：后续 _analysis() 重建 Analysis 时会把它挂到 an.shared 上，
    # 于是导出报告自动带上 4.2 节，而不必每次导出都重新解析 xlsx。
    with LOCK:
        STATE['shared'] = result
    out = _shared_payload(result)
    # 把「我是谁/认领到哪一行」也带上，界面据此决定要不要弹选择框
    out['match'] = dict(out.get('match') or {},
                        student_name=base_cfg.get('student_name') or '')
    return out


# ---------------------------------------------------------------- 数据文件
def _files(query):
    """``GET /api/files``：数据目录里的数据文件清单（相对路径）+ 目录信息。

    电导率的数据是**手记读数**，目录里只有一份 ``电导率数据.json``；但用户常把
    整学期的实验资料放在同一个文件夹里，所以这里仍然列全（递归）让前端能搜。
    ``?dir=`` 覆盖当前数据目录（切换目录时前端先探一遍）。
    """
    cfg = STATE.get('config') or _config_from()
    data_dir = (query.get('dir') or [''])[0] or cfg.get('data_dir') or ''
    if not data_dir:
        data_dir = dataloc.find_data_dir(ROOT, extra=DATA_DIR_CANDIDATES,
                                         tool_subdirs=('样例数据',))
    payload = filepick.index_payload(data_dir)
    # 哪个是本实验真正在读的那份数据文件（前端标出来，免得点到别的 json）
    payload['data_filename'] = DATA_FILENAME
    payload['target'] = os.path.join(os.path.abspath(data_dir), DATA_FILENAME)
    payload['target_rel'] = DATA_FILENAME
    payload['target_exists'] = os.path.isfile(payload['target'])
    return payload


def _file_info(query):
    """``GET /api/file/info``：单个文件的只读摘要（大小 / 修改时间 / 是不是当前数据）。

    只返回元信息，**不读内容**——手记读数里的字符串要保留末位 0，
    展示/编辑一律走 ``/api/state`` 与 ``/api/data``。
    """
    rel = (query.get('path') or [''])[0]
    cfg = STATE.get('config') or _config_from()
    data_dir = cfg.get('data_dir') or ''
    # resolve_rel 在 data_dir 为空时会退化成「相对进程 cwd」解析，
    # 那样 /api/file/info?path=../x 就能探到工具目录外面去。先挡住。
    if not data_dir:
        return {'ok': False, 'error': '还没有设置数据目录'}
    path = rel if os.path.isabs(rel) else dataloc.resolve_rel(data_dir, rel)
    # 绝对路径也要落在数据目录里：本实验的数据文件位置是固定的
    # （<data_dir>/电导率数据.json），没有理由让端点读目录外的任意文件。
    if path and os.path.isabs(rel):
        root = os.path.normpath(os.path.abspath(data_dir)) + os.sep
        if not (os.path.normpath(path) + os.sep).startswith(root):
            path = ''
    if not path or not os.path.isfile(path):
        return {'ok': False, 'error': '文件不存在：%s' % (rel or '（空）')}
    st = os.stat(path)
    return {
        'ok': True,
        'rel': rel,
        'path': path,
        'name': os.path.basename(path),
        'size': st.st_size,
        'mtime': int(st.st_mtime),
        'is_target': os.path.basename(path) == DATA_FILENAME,
    }


def _browse_dir(query=None, cfg=None):
    """当前浏览目录：请求参数 ＞ config（数据目录）＞ 推导默认。"""
    asked = str(((query or {}).get('dir') or [''])[0] or '').strip()
    if asked:
        return asked
    cfg = cfg or STATE.get('config') or {}
    d = str(cfg.get('data_dir') or '').strip()
    if d:
        return d
    return dataloc.find_data_dir(ROOT, extra=DATA_DIR_CANDIDATES,
                                 tool_subdirs=('样例数据',))


def _file_b64(query):
    """GET /api/fileb64：把浏览目录里的数据文件读成 base64（给 xlsx 数据表用）。

    与 /api/file/info 同一套限制：只允许数据目录内部 + dataloc.DATA_EXTS
    白名单后缀 + 体积上限，路径先过 dataloc.resolve_rel（拒绝 ../ 穿越），
    **不提供按绝对路径读任意文件的能力**。前端拿到字节后走
    /api/import_table 解析（与表面吸附 v1.3.8 同形）。
    """
    with LOCK:
        cfg = STATE.get('config')
    d = _browse_dir(query, cfg)
    rel = str((query.get('rel') or [''])[0] or '').strip()
    if not d:
        return {'ok': False, 'error': '还没有设置数据目录'}
    path = dataloc.resolve_rel(d, rel)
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


# ---------------------------------------------------------------- 预览图
def _preview(kind, cfg, query):
    an = _analysis(cfg)
    import matplotlib.pyplot as plt

    def png(fig):
        buf = io.BytesIO()
        fig.savefig(buf, format='png', dpi=110)
        plt.close(fig)
        return buf.getvalue()

    if kind.startswith('fit:'):
        return png(plotting.make_kohlrausch_figure(an, kind.split(':', 1)[1]))
    if kind == 'kfit':
        if an.kfit:
            return png(plotting.make_kfit_figure(an))
    if kind == 'kappa_c':
        return png(plotting.make_kappa_c_figure(an))
    fig, ax = plt.subplots(figsize=(6, 3), dpi=100)
    ax.text(0.5, 0.5, 'no such preview', ha='center', va='center')
    ax.axis('off')
    return png(fig)


# ---------------------------------------------------------------- 导出
def _report_filename(cfg):
    name = str(cfg.get('student_name') or '').strip()
    sid = str(cfg.get('student_id') or '').strip()
    stem = '-'.join([p for p in (sid, name) if p]) or '未命名'
    return '%s-电导率.docx' % stem


def _safe_filename(name):
    for ch in '\\/:*?"<>|':
        name = name.replace(ch, '_')
    return name.strip() or 'report.docx'


def _unique_path(path, max_tries=50):
    if not os.path.exists(path) and not _locked(path):
        return path, ''
    base, ext = os.path.splitext(path)
    for i in range(2, max_tries + 2):
        cand = '%s(%d)%s' % (base, i, ext)
        if not os.path.exists(cand) and not _locked(cand):
            return cand, '目标文件被占用或已存在，已改名为 %s' % os.path.basename(cand)
    return path, ''


def _locked(path):
    d, f = os.path.dirname(path), os.path.basename(path)
    return os.path.exists(os.path.join(d, '~$' + f))


def _export(cfg):
    """导出报告。整段串行：并发 / 连点两下时不能算出同一个文件名。"""
    with EXPORT_LOCK:
        return _export_locked(cfg)


def _export_locked(cfg):
    an = _analysis(cfg)
    # 空壳（一个读数都没填）不硬出报告：3.2/3.3 的表会整排变空、表号失去
    # 意义。给一条指路的错误，前端会原样显示——比生成一份"看起来完成了"
    # 的空报告友好得多（表面吸附 /api/export 空数据同款口径）。
    if not an.tables:
        raise ValueError('还没有填写任何读数：请先在「测量数据」里填入各物种的'
                         '浓度与 κ（点「加一行」可扩展行数），点「保存测量数据'
                         '并重算」拿到结果后再生成报告。')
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
        workspace.save(out_dir, {'config': cfg}, cfg, '电导率', TEMPLATE,
                       extra={'data_file': getattr(an, 'data_path', None)})
    except Exception as exc:                         # noqa: BLE001
        logs.append('工作区快照写入失败：%s' % exc)
    return dict(ok=True, path=out, note=note, logs=logs, figures=plots)


# ---------------------------------------------------------------- 数据表导出/回读
def _data_target(path):
    """数据表允许覆盖同名文件（它是中间产物），只有被 Excel 占用时才换名。"""
    if not _locked(path):
        return path, ''
    base, ext = os.path.splitext(path)
    for i in range(2, 52):
        cand = '%s(%d)%s' % (base, i, ext)
        if not _locked(cand):
            return cand, '同名数据表正被 Excel 打开，已改名为 %s' \
                % os.path.basename(cand)
    return path, ''


def _export_data(cfg, payload_data, fmt='xlsx'):
    """POST /api/export_data：把当前读数 + 结果导出成 xlsx / csv 数据表。

    只读：不回写 电导率数据.json、不碰 settings.json，也不带共享数据的
    组内统计（外部数据不进表）。界面上还没保存的编辑也一起写进表。
    """
    fmt = 'csv' if str(fmt).lower() == 'csv' else 'xlsx'
    data = _data_from_payload(cfg, payload_data)
    an = _analysis_with_data(cfg, data)
    name = _safe_filename(_report_filename(cfg))
    stem = os.path.splitext(name)[0]
    out_dir = os.path.join(OUT_DIR, stem)
    path = exportdata.suggest_path(out_dir, stem, fmt)
    path, note = _data_target(path)
    try:
        exportdata.write(data, cfg, path, fmt, an=an)
    except PermissionError:
        path, note = _unique_path(path)
        exportdata.write(data, cfg, path, fmt, an=an)
    return dict(ok=True, path=path, fmt=fmt, note=note)


def _import_table(payload, cfg):
    """POST /api/import_table：把导出的 xlsx/csv 数据表读回读数与配置。

    纯读：只返回 data/config，绝不写 电导率数据.json 或 settings ——
    落盘仍由 /api/data 负责。表里没有的项沿用 payload/当前值；
    config 走白名单过滤（_coerce），共享数据的路径/组内统计不参与回读。
    """
    b64 = payload.get('b64') or ''
    try:
        raw = base64.b64decode(b64)
    except Exception as exc:                         # noqa: BLE001
        raise ValueError('数据表内容无法解码（base64）：%s' % exc)
    name = str(payload.get('name') or '')
    base = _data_from_payload(cfg, payload.get('data'))
    res = importdata.read(name, raw, base)
    # 只回填表里真有的配置项；其余沿用当前值（_coerce 保证键都在白名单里）
    merged = dict(cfg)
    merged.update(res['config'])
    merged = _coerce(merged, {'config': merged})
    return dict(ok=True, name=name, data=res['data'], config=merged,
                info=res['info'], warnings=res['warnings'])


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    # 单次 socket 读写超时：半截请求最多占住线程这么久就断开。
    timeout = 30
    server_version = 'PChemCond/1.0'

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
            if path == '/api/preview':
                cfg = STATE.get('config') or _config_from()
                kind = (q.get('kind') or ['kappa_c'])[0]
                with PREVIEW_LOCK:
                    png = _preview(kind, cfg, q)
                return self._send(200, png, 'image/png')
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
            if path == '/api/file/info':
                return self._json(_file_info(q))
            if path == '/api/fileb64':
                return self._json(_file_b64(q))
            if path == '/api/shared':
                return self._json(_load_shared(query=q))
            return self._json({'ok': False, 'error': 'not found: ' + path}, 404)
        except Exception as exc:  # noqa: BLE001
            return self._error(exc)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            if u.path == '/api/calc':
                cfg = _config_from(self._body())
                an = _analysis(cfg, force=True)
                return self._json(_summary(an))
            if u.path == '/api/export':
                cfg = _config_from(self._body())
                return self._json(_export(cfg))
            if u.path == '/api/export_data':
                body = self._body()
                cfg = _config_from(body)
                fmt = str(body.get('fmt') or (q.get('fmt') or ['xlsx'])[0])
                return self._json(_export_data(cfg, body.get('data'), fmt))
            if u.path == '/api/import_table':
                body = self._body()
                return self._json(_import_table(body, _config_from(body)))
            if u.path == '/api/settings':
                cfg = _config_from(self._body())
                data = save_settings(cfg)
                return self._json({'ok': True, 'saved': data,
                                   'config': default_config_with_saved(data),
                                   'has_saved': True})
            if u.path == '/api/shared':
                # 共享数据表：既接受磁盘路径，也接受 base64 上传的字节
                # （界面用后者，免得要求用户先把文件放到某个固定位置）。
                return self._json(_load_shared(payload=self._body()))
            if u.path == '/api/data':
                # 请求体只能读一次：Content-Length 的字节读走就没了，
                # 再调一次 _body() 会一直阻塞到客户端超时（请求线程永久挂死）。
                body = self._body()
                cfg = _config_from(body)
                payload = body.get('data') or {}
                # 用 load_data_ex 拿告警：坏文件已被改名留证时**不要再写回去**，
                # 否则默认参照数据会把用户（可能还能救回来的）读数顶掉。
                data, _path, data_warnings = conduct.load_data_ex(cfg.get('data_dir'))
                # 紧接着取留证路径：load_data_ex 每次调用都会重置这个状态，
                # 而下面 _analysis() 内部还会再读一次数据文件，晚取就丢了。
                corrupt_path = conduct.last_corrupt_path()
                for key in DATA_SCALARS:
                    if key in payload:
                        data[key] = payload[key]
                if isinstance(payload.get('solutions'), dict):
                    for sk, sv in payload['solutions'].items():
                        if sk in data['solutions'] and isinstance(sv, dict):
                            data['solutions'][sk].update(sv)
                path = conduct.save_data(cfg.get('data_dir'), data)
                an = _analysis(cfg, force=True)
                s = _summary(an)
                s['saved_path'] = path
                if data_warnings:
                    s['corrupt_warnings'] = data_warnings
                if corrupt_path:
                    # 保存成功了，但这份数据是从"原文件已坏、已备份"的状态长出来的。
                    # 明确告诉用户原读数在哪，别让他以为坏文件被悄无声息地覆盖了。
                    s['corrupt_backup'] = corrupt_path
                    s['corrupt_notice'] = (
                        '原数据文件无法读取，已被完整备份为 %s（未删除）。'
                        '本次已按当前界面内容保存新文件；如需找回原读数，'
                        '把该备份文件改回 %s 即可。'
                        % (os.path.basename(corrupt_path), conduct.DATA_FILENAME))
                return self._json(s)
            return self._json({'ok': False, 'error': 'not found: ' + u.path}, 404)
        except BodyTooLarge as exc:
            return self._json({'ok': False, 'error': str(exc)}, 413)
        except Exception as exc:  # noqa: BLE001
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
        except Exception as exc:  # noqa: BLE001
            return self._error(exc)

    # ---------- static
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


def _free_port(preferred=8751):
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
    except Exception as exc:  # noqa: BLE001
        print('⚠ 初次计算失败：%s' % exc)
        print('  请检查数据目录：%s' % cfg.get('data_dir'))

    srv = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    url = 'http://127.0.0.1:%d' % port
    print('电导率实验报告生成器')
    print('  数据目录：%s' % cfg.get('data_dir'))
    print('  输出目录：%s' % OUT_DIR)
    print('  地址：%s   （Ctrl+C 退出）' % url)
    if open_browser:
        threading.Thread(target=lambda: (time.sleep(0.6), webbrowser.open(url)),
                         daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\n已退出')
    finally:
        srv.server_close()


if __name__ == '__main__':
    main()
