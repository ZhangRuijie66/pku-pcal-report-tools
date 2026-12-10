# -*- coding: utf-8 -*-
"""紫外可见吸收光谱实验 —— 参数模型与一次完整计算。

界面、自检、报告生成都只跟这里的 :class:`Analysis` 打交道：
换参数就重建一个 Analysis 并 ``run()`` 一次，得到全部结果。
"""
from __future__ import annotations

import copy
import os

import numpy as np

from . import dataloc
from . import uv

# 默认数据目录：**运行时推导**，不写死任何一台机器上的绝对路径。
# 可移植包解压到别人电脑上以后照样能跑：先找套件根下的 数据/，再找课程原始
# 数据目录（相对套件根，跟着包走），再找工具目录里的 样例数据/；都没有就退回
# 工具目录本身（目录一定存在，绝不会因为路径不存在抛 FileNotFoundError）。
# 优先级：settings.json 里记住的 data_dir（由调用方先填进 cfg，见 server）＞
#        本函数的推导结果。定位逻辑统一走共享层 dataloc.find_data_dir。
_TOOL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _default_data_dir():
    return dataloc.find_data_dir(_TOOL_DIR, '',
                                 extra=(os.path.join('3 紫外光谱搭建', '数据'),),
                                 tool_subdirs=('样例数据',))


DEFAULT_DATA_DIR = _default_data_dir()


def default_config():
    return {
        # ---- 封面
        'student_name': '',
        'student_id': '',
        'group': '',
        'group_no': '',
        # 本实验是两人合作完成，报告封面要写合作者姓名
        'partner_name': '',
        'date': '2026/10/14 & 10/21',
        'room_temp_1': 22.0,
        'room_temp_2': 19.1,
        'pressure_1': 101.5,
        'pressure_2': 101.8,
        # 封面守门（report_check.cover_guard）看的是这两个单键；
        # 本实验两周各记一次，导出前由 sync_cover() 用第一次的实测值满足守门。
        'room_temp': None,
        'pressure': None,
        # ---- 数据与处理
        'data_dir': DEFAULT_DATA_DIR,
        # 数据文件映射：{槽位 key: 相对 data_dir 的 txt 路径（或绝对路径）}。
        # 空 = 全部用 uv.py 里登记的默认文件名；只在文件名变了时逐项覆盖。
        'file_map': {},
        'smooth_window': uv.DEFAULT_SMOOTH,
        # 杂散光校正：'auto' = 只对 A3 浓度系列启用（这批数据的测量条件决定的），
        # 'off' = 全部不扣，'manual' = 全部按 stray 比例扣
        'stray_mode': 'off',
        'stray': uv.DEFAULT_STRAY,
        'stray_a3': 0.33,
        'path_cm': uv.PATH_LENGTH_CM,
        'anchor_pad': 80,
        'voigt_peaks': 'auto',   # Voigt 分峰个数：'auto' / 1 / 2
        # ---- 选用哪一次测量：分子 / 浓度系列 / Beer 拟合浓度
        'molecule_default': dict(uv.MOLECULE_DEFAULT),
        'conc_pick': dict(uv.CONC_PICK_DEFAULT),
        'beer_concs': list(uv.BEER_CONC_DEFAULT),
        # ---- 一维势箱
        'box_a': 6,          # B 组外推时采用的 a
        'box_n_B1': 22,      # B1 的 π 电子数
        'box_n_B2': 6,       # B2 的 π 电子数
        # 标定：默认三条在 uv.CALIBRATIONS（出厂值，不改）；这里只放
        # 用户新增/覆盖的条目，每条 {key,label,short,file,prior}。
        'calibrations': [],
        # 每条曲线用哪条标定 {sample_key: cal_key}；空 = 用 uv.CURVE_CAL_DEFAULT。
        'curve_cal': {},
        'gcalc': {},         # 高斯计算（TD-DFT）读取结果，运行时填充
        'gcalc_dir': '',     # 高斯计算工具目录（留空 = ..\高斯计算工具）
        'gcalc_logs_dir': '',  # TD-DFT 日志目录（留空 = 数据目录\..\calculation\gjf\logs）
    }


# 只有这些字段会被保存到 settings.json（与具体数据文件无关的偏好）
PERSIST_KEYS = (
    'student_name', 'student_id', 'group', 'group_no', 'partner_name', 'date',
    'room_temp_1', 'room_temp_2', 'pressure_1', 'pressure_2',
    'room_temp', 'pressure',
    'data_dir', 'file_map', 'smooth_window', 'stray', 'stray_mode', 'stray_a3',
    'path_cm', 'anchor_pad', 'voigt_peaks',
    'molecule_default', 'conc_pick', 'beer_concs', 'box_a', 'box_n_B1', 'box_n_B2',
    'calibrations', 'curve_cal',
    'gcalc_dir', 'gcalc_logs_dir',
)


def merge_saved(cfg, saved):
    if not saved:
        return cfg
    for k, v in saved.items():
        if k in PERSIST_KEYS and v is not None:
            if k == 'molecule_default' and isinstance(v, dict):
                cfg[k].update(v)
            elif k == 'file_map' and isinstance(v, dict):
                cfg[k].update(uv.clean_file_map(v, cfg.get('calibrations')))
            elif k == 'curve_cal' and isinstance(v, dict):
                cfg[k].update(v)
            elif k == 'calibrations' and isinstance(v, list):
                cfg[k] = uv.clean_calibrations(v)
            else:
                cfg[k] = v
    return cfg


def sync_cover(cfg):
    """封面守门用的 room_temp/pressure 由两周实测值派生（缺则保持空）。"""
    for derived, first in (('room_temp', 'room_temp_1'),
                          ('pressure', 'pressure_1')):
        if cfg.get(first) not in (None, ''):
            cfg[derived] = cfg[first]
    return cfg


def default_config_with_saved(saved):
    return sync_cover(merge_saved(default_config(), saved))


def _num(v, default=0.0):
    try:
        if v in (None, ''):
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _valid_picks(picks, candidates, defaults):
    """只接受候选清单里的 key，其余退回默认。"""
    out = dict(defaults)
    for slot, key in (picks or {}).items():
        cand = candidates.get(slot)
        if cand and key in cand:
            out[slot] = key
    return out


class Analysis:
    """一次完整的实验数据处理。"""

    def __init__(self, config):
        self.cfg = copy.deepcopy(config) if config else default_config()
        self.samples = {}
        self.cals = {}
        self.beer = None
        self.box = None
        self.molecule_table = []
        self.warnings = []
        self.spectra = {}
        self.paths = {}          # 槽位 key → 实际使用的绝对路径
        self.missing = []        # 找不到的数据文件（带候选）
        self.slots = {}          # 槽位 → 解析详情（界面/报告用）
        self.file_map_used = {}  # 实际生效的映射（绝对路径，写进 workspace.json）

    # ------------------------------------------------------------ 主流程
    def run(self, spectra=None):
        """spectra: {绝对路径: load_spectrum 结果}，不给则按数据目录现读。"""
        cfg = self.cfg
        data_dir = cfg.get('data_dir') or DEFAULT_DATA_DIR
        self.spectra = spectra or {}
        self.warnings = []

        # 测量选择必须在读文件之前定下来：报告只读选中的那一条，
        # 所以「数据文件映射」里每个浓度也只有一行。
        picks_mol = _valid_picks(cfg.get('molecule_default'),
                                 uv.MOLECULE_CANDIDATES, uv.MOLECULE_DEFAULT)
        picks_conc = _valid_picks(cfg.get('conc_pick'),
                                  uv.CONC_CANDIDATES, uv.CONC_PICK_DEFAULT)
        self.picks_mol = picks_mol
        self.picks_conc = picks_conc

        # 本次生效的标定清单：出厂三条 + 用户在界面上添加的。
        # 报告 3.1 的条目数、子节编号、图号都跟着它走。
        cal_list = uv.effective_calibrations(cfg.get('calibrations'))
        self.cal_list = cal_list
        # 每条曲线用哪条标定（可在界面上逐条改；越界/被删的一律退回默认）
        self.curve_cal = uv.curve_cal_map(cfg.get('curve_cal'), cal_list)

        # 0) 槽位 → 路径。文件不在时先做模糊匹配（改名/换机器的场景），
        #    仍然找不到就直接抛 DataFilesMissing，绝不静默退回默认文件名
        #    （那样报告里的数字会与界面上的选择不一致）。
        paths, self.missing, self.slots = uv.resolve_slots(
            cfg.get('file_map'), data_dir,
            picks_mol=picks_mol, picks_conc=picks_conc, cals=cal_list)
        if self.missing:
            raise uv.DataFilesMissing(self.missing)
        self.paths = paths
        self.file_map_used = dict(paths)
        for key, entry in self.slots.items():
            if entry.get('status') == 'fuzzy':
                self.warnings.append(
                    '%s 的文件不在，已按文件名自动匹配到 %s（%.0f%% 相似）'
                    % (entry['label'], entry['rel'], 100 * entry['score']))

        # 1) 逐个标定（条数由 cal_list 决定，默认仍是三条）
        for c in cal_list:
            path = paths[uv.SLOT_CAL + c['key']]
            spec = self._spec(path)
            cal = uv.calibrate(spec, prior=c['prior'])
            cal = dict(cal)
            cal.update(key=c['key'], label=c['label'], short=c['short'],
                       day=c['day'], file=c['file'], path=path, spec=spec,
                       file_name=os.path.basename(path))
            cal['lam_lo'] = cal['a'] * 1 + cal['b']
            cal['lam_hi'] = cal['a'] * len(spec['index']) + cal['b']
            self.cals[c['key']] = cal
            if cal.get('fallback'):
                self.warnings.append('标定 %s 自动寻峰失败，退回先验系数' % c['short'])

        # 2) 逐条样品谱 —— 只处理报告用得到的那几条，
        #    但「测量选择」可以切到别的测量，所以候选里的都要能算；
        #    真正缺文件的候选在读之前就已由 resolve_slots 报错了。
        needed = set(uv.used_sample_keys(picks_mol, picks_conc))
        skipped = []
        cal_by_key = self.cals
        for s in uv.SAMPLES:
            mol = uv.MOLECULES[s['mol']]
            blank_slot = uv.blank_of_sample(s)
            sp_path = paths.get(uv.SLOT_SAMPLE + s['key'])
            bp_path = paths.get(uv.SLOT_BLANK + (blank_slot or {}).get('key'))
            if sp_path is None or bp_path is None or s['key'] not in needed:
                skipped.append(s['key'])
                continue
            sp = self._spec(sp_path)
            bp = self._spec(bp_path)
            # 这条曲线用哪条标定：界面可选，默认见 uv.CURVE_CAL_DEFAULT。
            cal_key = self.curve_cal.get(s['key']) or s.get('cal')
            cal = cal_by_key.get(cal_key)
            if cal is None:            # 标定被删了：退回该曲线登记的默认
                cal_key = s['cal']
                cal = cal_by_key[cal_key]
            stray = self._stray_for(s)
            # 吸收光谱不做平滑：直接用原始点，基线也在原始点上取中位数。
            cur = uv.absorbance_curve(sp, bp, cal,
                                      smooth_window=int(_num(cfg.get('smooth_window'), 1)),
                                      stray=stray)
            band = tuple(mol['band'])
            anchors = uv.default_anchors(band, pad=_num(cfg.get('anchor_pad'), 80))
            k, b, A_corr = uv.baseline_line(cur['lam'], cur['A_raw'], anchors)
            k0, b0, A_corr_plain = uv.baseline_line(cur['lam'], cur['A_raw_plain'],
                                                    anchors)
            # 峰位与峰高只认 Voigt 分峰拟合的总曲线极大值。
            # 抛物线寻峰只作兜底，并且要留下告警——平滑/寻峰两条路径给出的
            # λmax、A 会有可见差异，不能悄悄换口径。
            n_peaks = cfg.get('voigt_peaks', 'auto')
            if n_peaks not in (None, '', 'auto'):
                try:
                    n_peaks = int(n_peaks)
                except (TypeError, ValueError):
                    n_peaks = 'auto'
            vf = uv.voigt_fit(cur['lam'], A_corr, band, n_peaks=n_peaks)
            if vf:
                peak = dict(lam=vf['lam_max'], A=vf['A_max'], index=-1, voigt=True)
            else:
                peak = uv.find_peak(cur['lam'], A_corr, band)
                peak['voigt'] = False
                self.warnings.append(
                    '%s 的 Voigt 拟合失败，改用抛物线寻峰（λmax、A 可靠性下降）'
                    % s['key'])
            if stray == 0:
                vf_obs = vf
            else:
                vf_obs = uv.voigt_fit(cur['lam'], A_corr_plain, band, n_peaks=n_peaks)
            if vf_obs:
                peak_obs = dict(lam=vf_obs['lam_max'], A=vf_obs['A_max'],
                                index=-1, voigt=True)
            else:
                peak_obs = uv.find_peak(cur['lam'], A_corr_plain, band)
                peak_obs['voigt'] = False
            eps = uv.molar_extinction(peak['A'], s['conc'], _num(cfg.get('path_cm'), 1.0))
            self.samples[s['key']] = dict(
                s, mol_key=s['mol'], mol_name=mol['name'], short=mol['short'],
                band=band, anchors=anchors, baseline=(k, b), stray=stray,
                lam=cur['lam'], A_raw=cur['A_raw'], A_smooth=cur['A_smooth'],
                A_raw_plain=cur['A_raw_plain'], A_smooth_plain=cur['A_smooth_plain'],
                A_corr=A_corr, A_corr_plain=A_corr_plain,
                voigt=vf, voigt_obs=vf_obs,
                peak=peak, peak_obs=peak_obs, eps=eps,
                cal_label=cal['short'], cal_key=cal_key,
                sample_path=sp_path, blank_path=bp_path,
                sample_file=os.path.basename(sp_path),
                blank_file=os.path.basename(bp_path))

        # 3) 浓度系列与分子表（测量选择在第 0 步已定，这里直接用）
        self.conc_items = [self.samples[picks_conc[uv.conc_label(c)]]
                           for c in uv.CONC_VALUES
                           if picks_conc.get(uv.conc_label(c)) in self.samples]

        self.molecule_table = []
        for code in ('A1', 'A2', 'A3', 'A4', 'B1', 'B2'):
            key = picks_mol.get(code) or uv.MOLECULE_DEFAULT.get(code)
            it = self.samples.get(key)
            if it is None:
                self.warnings.append('分子 %s 选用的测量（%s）不存在' % (code, key))
                continue
            self.molecule_table.append(dict(
                code=code, name=uv.MOLECULES[code]['name'], key=key,
                conc=it['conc'], lam=it['peak']['lam'], A=it['peak']['A'],
                eps=it['eps'], source=it['source'], group=uv.MOLECULES[code]['group']))

        # 4) Beer-Lambert 拟合（A3 浓度系列）：只用线性区的点拟合，
        #    但图里要画出全部浓度点（含饱和区的 20 / 50 μmol·L⁻¹）
        beer_concs = cfg.get('beer_concs')
        if not beer_concs:
            beer_concs = list(uv.BEER_CONC_DEFAULT)
        beer_concs = [float(c) for c in beer_concs]
        self.beer_concs = beer_concs
        fit_keys = [picks_conc.get(uv.conc_label(c)) for c in uv.CONC_VALUES
                    if c in beer_concs]
        pts = [self.samples[k] for k in fit_keys if k in self.samples]
        pts = [p for p in pts if np.isfinite(p['peak']['A'])]
        pts.sort(key=lambda p: p['conc'])
        self.beer = dict(points=[dict(key=p['key'], conc=p['conc'],
                                      lam=p['peak']['lam'], A=p['peak']['A']) for p in pts])
        all_pts = []
        for it in self.conc_items:
            A_corr = it['peak']['A'] if it['peak'].get('voigt') else None
            all_pts.append(dict(key=it['key'], conc=it['conc'],
                                lam_obs=it['peak_obs']['lam'],
                                A_obs=it['peak_obs']['A'],
                                lam_corr=it['peak']['lam'], A_corr=A_corr,
                                is_fit=(it['key'] in fit_keys)))
        self.beer['all'] = all_pts
        if len(pts) >= 2:
            fit = uv.line_fit([p['conc'] for p in pts], [p['peak']['A'] for p in pts])
            fit['eps'] = fit['k'] / (1e-6 * _num(cfg.get('path_cm'), 1.0)) if np.isfinite(fit['k']) else float('nan')
            self.beer['fit'] = fit
            self.beer['x_linear'] = [0.0, max(p['conc'] for p in pts)]
        else:
            self.beer['fit'] = None
            self.beer['x_linear'] = [0.0, 0.0]

        # 5) 一维势箱
        lam = {row['code']: row['lam'] for row in self.molecule_table}
        a_rows = uv.particle_in_box(lam)
        self.box = dict(a_rows=a_rows, lambdas=lam)
        a_use = int(_num(cfg.get('box_a'), 6))
        row = next((r for r in a_rows if r['a'] == a_use), None)
        self.box['a_used'] = a_use
        self.box['x_used'] = row['x'] if row else float('nan')
        if row is None:
            # 以前这里静默给 x=nan、表 6/表 7 整块空白，报告照出。
            valid = [r['a'] for r in a_rows]
            self.warnings.append(
                '一维势箱的 a 取 %d，不在候选值 %s 之内，表 6 的 x、y 与表 7 '
                '都无法计算；请在界面「一维势箱参数」里改回候选值。'
                % (a_use, '、'.join('%d' % v for v in valid)))
        elif not (np.isfinite(lam.get('A1', np.nan))
                  and np.isfinite(lam.get('A4', np.nan))):
            self.warnings.append(
                '一维势箱用 A1 与 A4 作锚点求解 x、y，本次缺少其中一个的 λmax，'
                '表 6 与表 7 无法给出。')

        # a 的辨识力：候选 a 之间预测值的跨度 vs 模型自身的系统残差。
        # 跨度远小于残差 ⇒ 残差随 a 的起伏主要来自 x、y 的重新调整，
        # 不能拿"哪个 a 偏差小"去反推芳香基团贡献几个 π 电子。
        f2 = [r['lam2'] for r in a_rows if np.isfinite(r['lam2'])]
        f3 = [r['lam3'] for r in a_rows if np.isfinite(r['lam3'])]
        lam2_exp = lam.get('A2', float('nan'))
        lam3_exp = lam.get('A3', float('nan'))
        pen = []
        for r in a_rows:
            if np.isfinite(r['lam2']) and np.isfinite(r['lam3']):
                pen.append((abs(r['lam2'] - lam2_exp) + abs(r['lam3'] - lam3_exp),
                            r['a']))
        self.box.update(
            lam2_exp=lam2_exp, lam3_exp=lam3_exp,
            span_lam2=(max(f2) - min(f2)) if len(f2) > 1 else float('nan'),
            span_lam3=(max(f3) - min(f3)) if len(f3) > 1 else float('nan'),
            best_a=(min(pen)[1] if pen else None),
            best_pen=(min(pen)[0] if pen else float('nan')),
            worst_a=(max(pen)[1] if pen else None),
            worst_pen=(max(pen)[0] if pen else float('nan')),
        )

        b_rows = []
        if row and np.isfinite(row['x']):
            x = row['x']
            for code, key, n_default in (('B1', 'box_n_B1', 22),
                                         ('B2', 'box_n_B2', 6)):
                units = uv.MOLECULES[code]['i']
                u_lo, u_hi = ((tuple(units) if isinstance(units, (tuple, list))
                               else (units, units)))
                # π 电子数由单元数决定：每个 C–C=C 贡献 2 个 π 电子。
                # 箱长取"少一个单元"的下限时，电子数也必须同时减 2，
                # 否则区间两端 (L, N) 不自洽（曾把 10 单元配 N=22）。
                n_lo, n_hi = 2 * u_lo, 2 * u_hi
                n_cfg = int(_num(cfg.get(key), n_default))
                if n_cfg != n_hi:
                    self.warnings.append(
                        '%s 的 π 电子数按每个 C–C=C 两个电子算应为 %d，'
                        '配置里给的是 %d；表中一律按 2×单元数取值。'
                        % (code, n_hi, n_cfg))
                l_lo, l_hi = uv.box_length(x, units)
                b_rows.append(dict(
                    code=code, units=units, units_lo=u_lo, units_hi=u_hi,
                    L_lo=l_lo, L_hi=l_hi, n=n_hi,
                    n_lo=n_lo, n_hi=n_hi, n_cfg=n_cfg,
                    lam_lo=uv.box_lambda(l_lo, n_lo),
                    lam_hi=uv.box_lambda(l_hi, n_hi),
                    exp=lam.get(code)))
        self.box['b_rows'] = b_rows
        return self

    # ------------------------------------------------------------ 读取缓存
    def _stray_for(self, s):
        """该条谱采用的杂散光比例（占入射光强的比例）。"""
        mode = self.cfg.get('stray_mode') or 'auto'
        if mode == 'off':
            return 0.0
        if mode == 'manual':
            return _num(self.cfg.get('stray'), 0.0)
        # auto：A3 浓度系列这一批测量杂散光最大，其余按 0
        if s['mol'] == 'A3' and s.get('kind', '').startswith('conc'):
            return _num(self.cfg.get('stray_a3'), 0.0)
        return 0.0

    def _spec(self, path):
        if path not in self.spectra:
            self.spectra[path] = uv.load_spectrum(path)
        return self.spectra[path]

    # ------------------------------------------------------------ 便捷访问
    def sample(self, key):
        return self.samples.get(key)

    def molecules(self, group=None):
        rows = self.molecule_table
        if group:
            rows = [r for r in rows if r['group'] == group]
        return rows
