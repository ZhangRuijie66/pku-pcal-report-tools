# -*- coding: utf-8 -*-
"""燃烧热实验报告一键生成 —— 本地网页服务。

启动后自动打开浏览器；所有计算在本机完成，不联网、不上传数据。
"""
from __future__ import annotations

import base64
import io
import json
import os
import socket
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB_DIR = os.path.join(ROOT, 'web')
TEMPLATE = os.path.join(ROOT, 'templates', '燃烧热报告模板2026.docx')
if not os.path.exists(TEMPLATE):                       # 兼容旧模板
    TEMPLATE = os.path.join(ROOT, 'templates', '燃烧热报告模板.docx')
ASSETS = os.path.join(ROOT, 'assets')
# 报告统一写到一个**工具目录外面**的共享文件夹里：
#   <工具目录的上一级>\实验报告输出\<学号>-<姓名>-<实验名>\
# 这样一个课程下所有实验的报告都在一处，方便集中管理和整体拷走。
# 想改位置就改这一行（或直接给 OUT_DIR 赋绝对路径）。
OUT_DIR = os.path.join(os.path.dirname(ROOT), '实验报告输出')

sys.path.insert(0, ROOT)

from pcal import combustion as cb          # noqa: E402
from pcal.jsonutil import core_json_dumps
from pcal import plotting                  # noqa: E402
from pcal.analysis import (Analysis, SUBSTANCES, PERSIST_KEYS, default_config,
                           default_config_with_saved, default_round)  # noqa: E402
from pcal import report as rpt             # noqa: E402
from pcal import profile
from pcal import workspace
from pcal import dataloc                   # noqa: E402  数据目录可移植定位
from pcal import filepick                  # noqa: E402  系统文件选择窗口
from pcal import exportdata                # noqa: E402  导出数据表 xlsx/csv
from pcal import importdata                # noqa: E402  整表回读
from pcal.atomicio import atomic_write_json  # noqa: E402

SETTINGS_FILE = os.path.join(ROOT, 'settings.json')

STATE = {
    'config': None,
    'datasets': {},     # 文件名 -> CombustionData
    'analysis': None,
    'points': {},       # index -> [s1,e1,s2,e2]
}
LOCK = threading.Lock()   # STATE 的读写都在它里面
EXPORT_LOCK = threading.Lock()    # 导出串行：并发 / 连点两下时不能算出同一个文件名
MAX_BODY_BYTES = 8 * 1024 * 1024  # 请求体上限，超过直接 413，绝不去 rfile.read
PREVIEW_LOCK = threading.Lock()  # 建图串行：mathtext 是进程级全局状态，
                                 # 导出与预览同时建图会互相踩


class BodyTooLarge(ValueError):
    """Content-Length 非法或超过 MAX_BODY_BYTES。"""



def load_settings():
    """读取上次记住的封面 / 实验条件。"""
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
        return profile.merge_saved(data if isinstance(data, dict) else {})
    except (OSError, ValueError):
        return profile.merge_saved({})


def save_settings(cfg):
    """把要记住的字段写进设置文件（只覆盖这些字段，不动其它）。"""
    saved = load_settings()
    for k in PERSIST_KEYS:
        if k in cfg:
            saved[k] = cfg[k]
    try:
        # 原子写盘：设置里含姓名/学号，写到一半崩掉会留下半截 JSON。
        atomic_write_json(SETTINGS_FILE, saved, sort_keys=True)
        return True
    except OSError:
        return False


def _json_default(o):
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(repr(o))


# ---------------------------------------------------------------- 数据装载
def _read_csv_text(path):
    with open(path, 'r', encoding='utf-8-sig', errors='replace') as fh:
        return fh.read()


def load_rounds(rounds_cfg):
    """rounds_cfg: [{file|text, name, role, substance, params, sample_mass, points}]"""
    datasets = {}
    for i, r in enumerate(rounds_cfg):
        text = r.get('text')
        if not text:
            path = r.get('file')
            if not path or not os.path.exists(path):
                raise ValueError('第 %d 轮的数据文件不存在：%s' % (i + 1, path))
            text = _read_csv_text(path)
        key = r.get('file') or ('round%d' % i)
        datasets[key] = cb.parse_combustion_csv(text, r.get('name') or os.path.basename(key))
    return datasets


def build_state(payload):
    cfg = payload.get('config') or {}
    base = default_config_with_saved(load_settings())     # 先铺上记住的默认值
    base.update({k: v for k, v in cfg.items() if k != 'rounds'})
    rounds = []
    for i, r in enumerate(payload.get('rounds') or []):
        d = default_round(i + 1)
        d.update(r)
        rounds.append(d)
    base['rounds'] = rounds
    datasets = load_rounds(rounds)
    an = Analysis(base)
    an.run(datasets)
    return base, datasets, an


def _round_view(it, an, points):
    d = it['data']
    t = d.t
    y = d.y
    x0 = it['reynolds']['x0']
    return {
        'index': it['index'],
        'name': it['name'],
        'role': it['role'],
        'n': int(len(t)),
        'points': [int(p) for p in points],
        'points_t': [round(float(t[p]), 2) for p in points],
        'is_auto': it['is_auto'],
        'auto_points': [int(p) for p in it['auto_points']],
        'auto_method': it.get('auto_method', ''),
        'auto_warning': it.get('auto_warning', ''),
        'time_end': float(t[-1]),
        'x0': float(x0),
        'T_left': float(it['reynolds']['T_left']),
        'T_right': float(it['reynolds']['T_right']),
        'dT': float(it['dT']),
        'S_left': float(it['reynolds']['S_left']),
        'S_right': float(it['reynolds']['S_right']),
        'k1': it['fit1']['k1'], 'b1': it['fit1']['b1'], 'R2_1': it['fit1']['r_square'],
        'sk1': it['fit1']['stddev_k1'], 'sb1': it['fit1']['stddev_b1'],
        'k2': it['fit2']['k2'], 'b2': it['fit2']['b2'], 'R2_2': it['fit2']['r_square'],
        'sk2': it['fit2']['stddev_k2'], 'sb2': it['fit2']['stddev_b2'],
        'sample_mass': it['sample_mass'],
        'D_Cw': it['D_Cw'],
        'temperature_used_K': it['temperature'],
        'temperature_source': it.get('temperature_source', ''),
        'params': it['params'],
        'chart': _chart(it),
        'results': _results(it, an),
    }


def _chart(it):
    """把绘图所需的折线/散点降采样后送给前端（SVG 交互作图）。"""
    d = it['data']
    t, y = d.t, d.y
    n = len(t)
    stride = max(1, n // 3000)
    reyn = it['reynolds']
    xs = reyn['x_smooth']
    sy = reyn['smooth'](xs)
    x0 = reyn['x0']
    area = {'x': [], 'lin': [], 'curve': []}
    for lo, hi, kk, bb in ((t[it['fit1']['end']], x0, reyn['k1'], reyn['b1']),
                           (x0, t[it['fit2']['start']], reyn['k2'], reyn['b2'])):
        m = max(2, int((hi - lo) / 0.5))
        xx = np.linspace(lo, hi, m)
        area['x'].append(xx.tolist())
        area['lin'].append((kk * xx + bb).tolist())
        area['curve'].append(reyn['smooth'](xx).tolist())
    return {
        't': t[::stride].tolist(),
        'y': y[::stride].tolist(),
        'curve_t': xs.tolist(),
        'curve_y': sy.tolist(),
        'fit1': [float(reyn['k1']), float(reyn['b1'])],
        'fit2': [float(reyn['k2']), float(reyn['b2'])],
        'fit_lines_t': [float(xs.min()), float(xs.max())],
        'area': area,
        'endpoints': [
            {'t': float(t[it['fit1']['start']]), 'y': float(y[it['fit1']['start']]), 'c': 1},
            {'t': float(t[it['fit1']['end']]), 'y': float(y[it['fit1']['end']]), 'c': 1},
            {'t': float(t[it['fit2']['start']]), 'y': float(y[it['fit2']['start']]), 'c': 2},
            {'t': float(t[it['fit2']['end']]), 'y': float(y[it['fit2']['end']]), 'c': 2},
        ],
        'T_left': float(reyn['T_left']),
        'T_right': float(reyn['T_right']),
        'x0': float(x0),
    }


def _results(it, an):
    r = {
        'dT': it['dT'],
        'sum_q': it['sum_q'],
        'Q_cotton': it['Q_cotton'],
        'Q_nickel': it['Q_nickel'],
        'D_Cw': it['D_Cw'],
        'Qv_per_gram': it.get('Qv_per_gram'),
        'sigma_Qv_per_gram': it.get('sigma_Qv_per_gram'),
        'sample_mass': it['sample_mass'],
    }
    if it['role'] == 'standard':
        r['Qv_benzoic'] = it.get('Qv_benzoic')
        r['W'] = it.get('W')
        r['sigma_W'] = it.get('sigma_W')
    mol = an.molar(it)
    if mol:
        r['molar'] = mol
    return r


# ---------------------------------------------------------------- 数据表导出/回读
def _rounds_from(payload):
    """端点入参统一：rounds 既可能在顶层（与 /api/calc 同形），
    也可能在 data 里（与其它模块 {config, data} 的契约同形）。"""
    payload = payload or {}
    rounds = payload.get('rounds')
    if not rounds:
        data = payload.get('data') or {}
        if isinstance(data, dict):
            rounds = data.get('rounds')
    return rounds or []


def _coerce_config(base, payload):
    """config 白名单过滤 + 按基准值类型校正（口径同表面吸附 _coerce）。

    燃烧热界面没有独立的 _coerce：/api/calc 直接 base.update(config)，
    那是自己人（前端表单）的口径。回读数据表属于「外来数据」，必须过
    白名单：表里/前端塞进来的野键一律丢弃，绝不允许污染计算参数。
    base 传「出厂默认 + 已保存」，payload 里认得的键才生效。
    """
    cfg = dict(base)
    for key, value in (payload or {}).items():
        if key not in base or key == 'rounds':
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
        elif ref is None:
            # 默认 None 的数值项（temperature_C / water_density …）：
            # 空值保持 None（=自动），给值尽量转 float，转不动原样留
            if value in (None, ''):
                cfg[key] = None
            else:
                try:
                    cfg[key] = float(value)
                except (TypeError, ValueError):
                    cfg[key] = value
        else:
            cfg[key] = value
    return cfg


def _export_data(payload, fmt='xlsx'):
    """POST /api/export_data：把本轮配置 + 原始读数 + 结果写成 xlsx/csv。

    只读：不回写 settings / 数据文件。写到「报告同款」输出目录
    （OUT_DIR/<报告名>/<报告名>-数据.xlsx）。PermissionError（表格开着
    被 Excel 占用）时换带序号文件名重试，与报告导出同一套口径。
    """
    fmt = 'csv' if str(fmt).lower() == 'csv' else 'xlsx'
    with EXPORT_LOCK:
        base, datasets, an = build_state(
            {'config': payload.get('config') or {},
             'rounds': _rounds_from(payload)})
        name = _safe_filename(_report_filename(base))
        stem = os.path.splitext(name)[0]
        out_dir = os.path.join(OUT_DIR, stem)
        os.makedirs(out_dir, exist_ok=True)
        path = exportdata.suggest_path(out_dir, stem, fmt)
        note = ''
        try:
            exportdata.write(base, datasets, an, path, fmt)
        except PermissionError:
            path, note = _unique_path(path)
            exportdata.write(base, datasets, an, path, fmt)
        return dict(ok=True, path=path, fmt=fmt, note=note)


def _import_table(payload):
    """POST /api/import_table：把导出的 xlsx/csv 数据表整表读回来。

    纯读：只返回 data/config，绝不回写数据文件 / settings；落盘仍由
    「存为默认」等既有端点负责。表里没有的项沿用 payload 里当前的
    值（config 走白名单，rounds 里缺读数的轮沿用当前数据来源）。
    """
    raw = base64.b64decode(payload.get('b64') or '')
    name = str(payload.get('name') or '')
    base_rounds = _rounds_from(payload)
    try:
        res = importdata.read(name, raw, base_rounds)
    except importdata.ImportDataError:
        raise
    except (ValueError, KeyError) as exc:            # noqa: BLE001
        raise importdata.ImportDataError('数据表读不回：%s' % exc)
    # config：出厂默认+已保存 打底，payload 当前值覆盖，表里真有的再覆盖，
    # 最后过白名单（键与类型都按 default_config 校正）
    base_cfg = default_config_with_saved(load_settings())
    merged = dict(base_cfg)
    for src in (payload.get('config') or {}, res['config']):
        for k, v in src.items():
            if k != 'rounds' and k in base_cfg:
                merged[k] = v
    merged = _coerce_config(base_cfg, merged)
    return dict(ok=True, name=name, data=res['data'], config=merged,
                info=res['info'], warnings=res['warnings'])


def _file_b64(query):
    """GET /api/fileb64：把浏览目录里的数据文件读成 base64（给 xlsx 回读用）。

    与 /api/files 同一套限制：**只允许浏览目录内部 + 白名单后缀 +
    体积上限**，路径先过 dataloc.resolve_rel（拒绝 ../ 穿越）。
    已下线的 /api/file（按绝对路径读任意文件）语义不在这里恢复——
    入参只有 dir + rel，不提供任意绝对路径。
    """
    d = str((query.get('dir') or [''])[0] or '').strip() or _default_data_dir()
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


# ---------------------------------------------------------------- 图表预览
def _preview(kind, query):
    """GET /api/preview 的后端：复用 plotting 现成绘图函数输出 PNG。

    与表面吸附/蒸气压同一口径：吃 **上一次 /api/calc 的结果**
    （STATE['analysis']），dpi 用 plotting.DPI_PREVIEW（150，与那两个
    模块一致），建图整体走 PREVIEW_LOCK（mathtext 是进程级全局状态）。
    kind：
      reynolds  —— 第 i 轮的雷诺校正图（报告插图同款，燃烧曲线）
      overview  —— 全部轮次的 ΔT–t 温度-时间曲线叠画（比对基线漂移）
    """
    import matplotlib.pyplot as plt

    def png(fig):
        buf = io.BytesIO()
        fig.savefig(buf, format='png', dpi=plotting.DPI_PREVIEW,
                    bbox_inches='tight')
        plt.close(fig)
        return buf.getvalue()

    with LOCK:
        an = STATE.get('analysis')
    if an is None or not getattr(an, 'rounds', None):
        fig, ax = plt.subplots(figsize=plotting.FIGSIZE, dpi=120)
        ax.text(0.5, 0.5, 'no data（先点「重新计算」）', ha='center', va='center',
                fontsize=plotting.LEGEND_SIZE)
        ax.axis('off')
        return png(fig)

    try:
        i = int((query.get('i') or ['0'])[0])
    except (TypeError, ValueError):
        i = 0
    i = max(0, min(i, len(an.rounds) - 1))

    if kind == 'overview':
        fig, ax = plt.subplots(figsize=plotting.FIGSIZE, dpi=120)
        for j, it in enumerate(an.rounds):
            ax.plot(it['data'].t, it['data'].y, linewidth=plotting.CURVE_WIDTH,
                    color=plotting.PALETTE[j % len(plotting.PALETTE)],
                    label=it['name'])
        ax.set_xlabel(r'$t$ (s)')
        ax.set_ylabel(r'$\Delta T$ (K)')
        ax.legend(frameon=False, fontsize=plotting.LEGEND_SIZE, loc='best',
                  handlelength=1.8, labelspacing=0.45)
        plotting.style_axes(ax)
        fig.tight_layout()
        return png(fig)

    # 默认 reynolds：当前/指定轮的雷诺校正图（与报告插图同源同函数）
    it = an.rounds[i]
    return png(plotting.make_figure(it['data'], it['fit1'], it['fit2'],
                                    it['reynolds']))


# ---------------------------------------------------------------- HTTP
def pick_folder(initial=None, title=None):
    """弹出系统「选择文件夹」窗口，返回绝对路径；取消时返回 ''。

    实现统一走共享层 ``pcal/filepick.py``：窗口由独立子进程（tkinter）打开，
    不阻塞服务进程；``PCAL_PICK_AUTO`` 环境变量可直接返回指定目录
    （自动化测试用），口径与其它 10 个模块完全一致。
    """
    return filepick.pick_folder(initial, title or '选择数据文件夹')


def pick_file(initial=None, exts=None, title=None):
    """弹出系统「选择文件」窗口，返回绝对路径；取消或后缀不符返回 ''。"""
    return filepick.pick_file(initial, exts, title or '选择数据文件')


class Handler(BaseHTTPRequestHandler):
    # 单次 socket 读写超时：半截请求最多占住线程这么久就断开。
    timeout = 30
    server_version = 'PChemReport/1.0'

    def log_message(self, fmt, *args):
        if os.environ.get('PCAL_DEBUG'):
            sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))

    # ---------- helpers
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

    # ---------- routes
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        path = u.path
        try:
            if path in ('/', '/index.html'):
                return self._file(os.path.join(WEB_DIR, 'index.html'), 'text/html; charset=utf-8')
            if path.startswith('/static/'):
                rel = path[len('/static/'):]
                return self._static(rel)
            if path == '/api/state':
                return self._json(self._state_payload())
            if path == '/api/settings':
                return self._json({'ok': True, 'config': default_config_with_saved(load_settings()),
                                   'defaults': default_config(),
                                   'settings_file': SETTINGS_FILE,
                                   'has_saved': bool(load_settings())})
            if path == '/api/file':
                # ⚠ 这个端点前端从来没用过，而且能把任意本地文件内容读出来
                # （实测 /api/file?path=C:\WINDOWS\win.ini 返回 200 + 文件文本）。
                # 留着没有收益、只有风险，直接下线。
                return self._json({'ok': False, 'error': 'not found: ' + path}, 404)
            if path == '/api/scan':
                q = urllib.parse.parse_qs(u.query)
                d = (q.get('dir') or [''])[0]
                return self._json({'ok': True, 'files': _scan_dir(d)})
            if path == '/api/pickdir':
                q = urllib.parse.parse_qs(u.query)
                initial = (q.get('initial') or [''])[0]
                return self._json({'ok': True, 'path': pick_folder(initial)})
            if path == '/api/pickfile':
                q = urllib.parse.parse_qs(u.query)
                initial = (q.get('initial') or [''])[0]
                exts = (q.get('exts') or [''])[0]
                return self._json({'ok': True,
                                   'path': pick_file(initial, exts or None)})
            if path == '/api/files':
                # 数据目录的文件清单（相对路径 + 总数），前端 PcalFiles 自己过滤。
                # 只读：不给绝对路径、不写盘，越界（绝对路径/上跳）一律当目录不存在。
                q = urllib.parse.parse_qs(u.query)
                d = (q.get('dir') or [''])[0]
                return self._json(_files_index(d))
            if path == '/api/fileb64':
                # 浏览目录内数据文件的字节回传（xlsx 数据表回读用）。
                # 限制口径见 _file_b64：只认 dir+rel，绝不按绝对路径读文件。
                q = urllib.parse.parse_qs(u.query)
                return self._json(_file_b64(q))
            if path == '/api/preview':
                q = urllib.parse.parse_qs(u.query)
                kind = (q.get('kind') or ['reynolds'])[0]
                with PREVIEW_LOCK:
                    png = _preview(kind, q)
                return self._send(200, png, 'image/png')

            return self._json({'ok': False, 'error': 'not found: ' + path}, 404)
        except Exception as exc:  # noqa: BLE001
            return self._error(exc)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path == '/api/calc':
                return self._calc(self._body())
            if u.path == '/api/export':
                return self._export(self._body())
            if u.path == '/api/export_data':
                body = self._body()
                q = urllib.parse.parse_qs(u.query)
                fmt = (q.get('fmt') or [body.get('fmt') or 'xlsx'])[0]
                return self._json(_export_data(body, fmt))
            if u.path == '/api/import_table':
                return self._json(_import_table(self._body()))
            if u.path == '/api/settings':
                return self._save_settings(self._body())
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
                                   'defaults': default_config(),
                                   'has_saved': False})
            return self._json({'ok': False, 'error': 'not found: ' + u.path}, 404)
        except Exception as exc:  # noqa: BLE001
            return self._error(exc)

    # ---------- static
    def _static(self, rel):
        rel = rel.replace('\\', '/').lstrip('/')
        target = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not target.startswith(os.path.normpath(WEB_DIR)):
            return self._json({'ok': False, 'error': 'forbidden'}, 403)
        ext = os.path.splitext(target)[1].lower()
        ctype = {'.css': 'text/css; charset=utf-8', '.js': 'application/javascript; charset=utf-8',
                 '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json'}.get(
            ext, 'application/octet-stream')
        return self._file(target, ctype)

    def _file(self, path, ctype):
        if not os.path.exists(path):
            return self._json({'ok': False, 'error': 'missing ' + path}, 404)
        with open(path, 'rb') as fh:
            data = fh.read()
        self._send(200, data, ctype)

    # ---------- api
    def _state_payload(self):
        # 注意：这里返回“出厂默认值 + 已保存的默认值”，不是上一次提交的参数。
        # 否则每新开一个页面都会继承上次会话的选择，看起来像默认值自己变了。
        return {
            'ok': True,
            'config': default_config_with_saved(load_settings()),
            'defaults': default_config(),
            'settings_file': SETTINGS_FILE,
            'has_saved': bool(load_settings()),
            'substances': SUBSTANCES,
            'default_dir': _default_data_dir(),
            'output_dir': OUT_DIR,
            'template': TEMPLATE,
            'template_exists': os.path.exists(TEMPLATE),
            'python': sys.version,
        }

    def _save_settings(self, payload):
        """把当前封面 / 实验条件存为默认值。"""
        cfg = payload.get('config') or payload or {}
        ok = save_settings(cfg)
        return self._json({'ok': bool(ok),
                           'error': None if ok else '无法写入设置文件：' + SETTINGS_FILE,
                           'settings_file': SETTINGS_FILE,
                           'saved': {k: cfg.get(k) for k in PERSIST_KEYS if k in cfg}})

    def _calc(self, payload):
        base, datasets, an = build_state(payload)
        # 三项必须一起更新：并发请求（页面同时触发 calc 与 export）时
        # 否则可能读到「新 config + 旧 analysis」的混合态。
        with LOCK:
            STATE['config'] = base
            STATE['datasets'] = datasets
            STATE['analysis'] = an
        rounds = [_round_view(it, an, it['points']) for it in an.rounds]
        std = next((r for r in rounds if r['role'] == 'standard'), None)
        return self._json({
            'ok': True,
            'rounds': rounds,
            'standard': std,
            'W': an.W,
            'sigma_W': an.sigma_W,
            'sigma_dT': an.sigma_dT,
            'sigma_sumq': an.sigma_sumq,
            'sigma_msam': an.sigma_m_diff,
            'Qv_benzoic': an.Qv_benzoic,
        })

    def _export(self, payload):
        """导出报告。整段串行：并发 / 连点两下时不能算出同一个文件名。"""
        with EXPORT_LOCK:
            return self._export_locked(payload)

    def _export_locked(self, payload):
        base, datasets, an = build_state(payload)
        # 三项必须一起更新：并发请求（页面同时触发 calc 与 export）时
        # 否则可能读到「新 config + 旧 analysis」的混合态。
        with LOCK:
            STATE['config'] = base
            STATE['datasets'] = datasets
            STATE['analysis'] = an
        stamp = time.strftime('%Y%m%d-%H%M%S')
        name = payload.get('filename') or _report_filename(base, stamp)
        name = _safe_filename(name)
        if not name.lower().endswith('.docx'):
            name += '.docx'
        # 每份报告单独占一个输出文件夹：报告与它用到的插图放在一起，方便整体拷走
        stem = os.path.splitext(name)[0]
        out_dir = os.path.join(OUT_DIR, stem)
        out = os.path.join(out_dir, name)
        out, note = _unique_path(out)
        plots = os.path.join(out_dir, 'figures')
        messages = []
        if note:
            messages.append(note)

        def progress(msg):
            messages.append(msg)

        try:
            # matplotlib 的 mathtext 解析器是进程级全局状态：预览与导出同时建图会互相踩
            # （实测 4 导出 + 12 预览 → 全报 ParseException）。这里也拿 PREVIEW_LOCK，
            # 让「建图 + savefig」全局串行。锁序 EXPORT_LOCK -> PREVIEW_LOCK，
            # 与只拿 PREVIEW_LOCK 的预览路径不冲突，不成环。
            with PREVIEW_LOCK:
                rpt.build_report(an, base, out, plots, TEMPLATE, progress=progress)
        except PermissionError:
            return self._json({'ok': False,
                               'error': '无法写入 %s（文件被占用），请关闭正在打开该文档的 '
                                        'Word 后重试。' % out}, 400)
        try:
            workspace.save(out_dir, payload, base, '燃烧热', TEMPLATE,
                           extra={'datasets': sorted(datasets)})
        except Exception as exc:                     # noqa: BLE001
            messages.append('工作区快照写入失败：%s' % exc)
        return self._json({'ok': True, 'path': out, 'filename': os.path.basename(out),
                           'dir': os.path.dirname(out), 'messages': messages})


# ---------------------------------------------------------------- 工具
def _report_filename(cfg, stamp=None):
    """报告文件名：“学号-姓名-燃烧热”，缺项自动跳过。"""
    parts = []
    sid = str(cfg.get('student_id') or '').strip()
    name = str(cfg.get('student_name') or '').strip()
    if sid:
        parts.append(sid)
    if name:
        parts.append(name)
    parts.append('燃烧热')
    base = '-'.join(parts)
    if not sid and not name and stamp:
        base += '-' + stamp
    return base + '.docx'


def _safe_filename(name):
    """去掉 Windows 文件名不允许的字符。"""
    bad = '<>:"/\\|?*'
    out = ''.join('_' if c in bad else c for c in str(name)).strip().strip('.')
    return out or '燃烧热.docx'


def _unique_path(path, max_tries=50):
    """
    若 path 已被占用（最常见：报告正开在 Word 里），返回一个带序号的新路径，
    并说明原因；否则原样返回。

    Word 打开文档时会创建隐藏的属主文件 `~$名字.docx`，Windows 上也允许别人
    再用追加方式打开原文件，所以两种迹象都要查。
    """
    d = os.path.dirname(path) or '.'
    base = os.path.basename(path)

    def locked(p):
        if os.path.exists(os.path.join(d, '~$' + os.path.basename(p))):
            return True                      # Word 属主文件存在 → 正被打开
        if not os.path.exists(p):
            return False
        try:
            with open(p, 'a+b'):
                return False
        except OSError:
            return True

    if not os.path.exists(path) and not locked(path):
        return path, ''
    root, ext = os.path.splitext(path)
    for i in range(2, max_tries + 1):
        cand = '%s (%d)%s' % (root, i, ext)
        # 已存在也要换名：否则「连点两下生成报告」会静默覆盖上一份
        # （原来只查 Word 占用，文件存在但没打开时直接返回原路径）。
        if not os.path.exists(cand) and not locked(cand):
            if locked(path):
                why = ('原文件「%s」正被其它程序占用（可能开在 Word 里），'
                       '本次改为写入「%s」。' % (base, os.path.basename(cand)))
            else:
                why = ('目标文件「%s」已存在，本次改为写入「%s」。'
                       % (base, os.path.basename(cand)))
            return cand, why
    stamp = time.strftime('%H%M%S')
    cand = '%s-%s%s' % (root, stamp, ext)
    return cand, ('原文件「%s」正被其它程序占用，本次改为写入「%s」。'
                  % (base, os.path.basename(cand)))


def _default_data_dir():
    """
    数据文件夹的默认值：优先用上次记住的那个（换目录/换机器后也能接着用），
    再按共享层 ``pcal/dataloc.find_data_dir`` 的优先级推一个**一定存在**的目录：
    套件根下的「数据」→ 课程原始数据目录「1 燃烧热」（相对套件根，跟着包走）
    → 本工具目录里的「样例数据」→ 本工具目录本身。

    **不写死任何一台机器上的绝对路径**：可移植包解压到别人电脑上以后，
    这里推出的目录一定存在（最后一档是本工具目录），不会抛 FileNotFoundError。
    """
    saved = (load_settings().get('data_dir') or '').strip()
    return dataloc.find_data_dir(ROOT, saved,
                                 extra=('1 燃烧热',),
                                 tool_subdirs=('样例数据',))


def _files_index(d):
    """``/api/files``：数据目录里的数据文件清单（相对路径，给前端搜索用）。

    只读端点。目录为空时退回默认数据目录，换机器打开也不会一片空白。
    """
    data_dir = (d or '').strip() or _default_data_dir()
    return filepick.index_payload(data_dir)


def _scan_dir(d):
    if not d or not os.path.isdir(d):
        return []
    out = []
    for fn in sorted(os.listdir(d)):
        p = os.path.join(d, fn)
        if os.path.isfile(p) and fn.lower().endswith('.csv'):
            try:
                with open(p, 'r', encoding='utf-8-sig', errors='replace') as fh:
                    head = fh.read(400)
                if 'time(s)' in head.replace(' ', '') or 'Delta_T' in head:
                    out.append({'name': fn, 'path': p, 'size': os.path.getsize(p)})
            except OSError:
                pass
    return out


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


def _free_port(preferred=8731):
    for port in range(preferred, preferred + 40):
        if not _port_busy(port):
            return port
    return 0


def main():
    # 支持 --port N / --no-browser：统一入口（物化实验报告工具）用它拉起本模块
    argv = list(sys.argv[1:])
    port = 0
    open_browser = True
    for i, a in enumerate(argv):
        if a == '--port' and i + 1 < len(argv):
            port = int(argv[i + 1])
        elif a == '--no-browser':
            open_browser = False
    if not port:
        port = _free_port()
    os.makedirs(OUT_DIR, exist_ok=True)
    url = 'http://127.0.0.1:%d' % port
    httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    print('=' * 56)
    print('  燃烧热实验报告一键生成')
    print('  请在浏览器打开：%s' % url)
    print('  关闭本窗口即可停止服务。')
    print('=' * 56)
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止。')
    finally:
        httpd.server_close()


if __name__ == '__main__':
    main()
