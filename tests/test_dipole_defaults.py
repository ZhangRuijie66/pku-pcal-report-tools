# -*- coding: utf-8 -*-
"""偶极矩：默认**不**载入示例读数的回归测试。

背景：``server._current_data()`` 原来在没有已保存数据文件时回退
``dipole.sample_data()``（2025 年参考报告那批读数），网页一打开就把别人的
实验数据显示成「当前数据」；更隐蔽的是 ``dipole.normalize_data()`` 会拿
``sample_data()`` 逐字段补缺（连残缺的溶液行都按序号去借示例的 m₁/m₂/ρ/C′），
于是用户少填一格，报告里就悄悄多出一个没测过的读数。

2026-12 口径（与双液系同批改动）：
  · 默认当前数据是 ``dipole.empty_data()`` = ``skeleton()``：**与示例同行列
    规模**（溶液 5 行、C′空/环己烷 C′样/比重瓶 m_w 各 2 个读数格）的
    「空壳」——行数照 2025 年那批示例铺，**一个读数都不填**（全是 None）；
  · 示例只能通过界面上的「载入示例数据」（GET /api/sample）显式载入；
  · normalize 绝不回填示例数值：数组空位保留成 None、**空白行不再丢弃**
    （「+ 添加一行」能连续加行）；
  · 空壳不制造「不足 3 组 / 拟合退化」这类噪声警告（只数填过读数的行）；
  · 空数据下 /api/calc、/api/preview 不崩，/api/export、/api/export_data
    给 400 + 人话（指路载入示例 / 录入 / 回读）。

回归基准 ``偶极矩工具/run.py --test``（μ=1.663±0.031 D）与
tests/test_modules.py 钉的 mu=1.6627369 直接调 sample_data，不走服务器回退，
本改动一字未动它们（test_dipole_import / test_modules 守着）。

sys.modules 快照/还原照抄 tests/test_adsorption_defaults.py：server 的
``from pcal import …`` 会把本工具的 pcal 以**裸包名**留在 sys.modules 里，
收摊时必须摘掉，否则串味到后面加载别的工具（见 support.py §28.5）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support                                        # noqa: E402

TOOL = '偶极矩工具'
# 示例数据（sample_data，2025 参考报告基准）里最有辨识度的读数：
# 空数据的回包里一个都不许出现。
SAMPLE_MARKERS = ('20.7', '4.05', '6.51', '0.77845', '0.496', '11.488',
                  '6.70', '7.36', '0.78042', '0.80955', '1.3988',
                  '20.486', '25.555', '24.598')
# 空壳形状：**与示例同行列规模**（溶液 5 行、平行读数各 2 格），读数全 None。
# 2026-12-09 起**密度也是平行读数数组**（电容、密度都测两次）：
# empty_data() 把 ρ 格子铺到 REP_CELLS=2；而 normalize_data(空 dict) 走
# skeleton()；两者都一格数值都没有，ρ 也统一铺 2 个空格子供填。
SOL_N = 5      # sample_data()['solutions'] 的行数
REP = 2        # c_empty / 溶液 c_sample / 环己烷 c_sample / pycno.mw 的格子数
               # （empty_data 里 ρ 也是 REP 格；skeleton 里示例 ρ 只有 1 格）


def _blank_row(rho_cells=REP):
    # 2026-12 起溶液称量键名自解释：m_butanol（正丁醇质量）/ m_solvent
    # （第二项称量，是什么由 config 的 mass_mode 决定）
    # 2026-12-15 起 C′空 按测量行分别记（每行 2 格：每次测完 C′样 吹干后测）
    return {'m_butanol': None, 'm_solvent': None,
            'c_empty': [None] * REP, 'c_sample': [None] * REP,
            'rho': [None] * rho_cells}


EMPTY_SHAPE = {'T': None,
               'cyclo': {'c_empty': [None] * REP,
                         'c_sample': [None] * REP, 'rho': [None] * REP},
               'solutions': [_blank_row() for _ in range(SOL_N)],
               'butanol': {'rho_de45': [None] * REP, 'n': None},
               'pycno': {'m0': None, 'mw': [None] * REP, 'mB': None}}


# normalize_data({}) 与 empty_data() 同形：ρ 也铺 2 个空格子（密度测两次）
SHELL_SHAPE = EMPTY_SHAPE


def _all_blank_rows(rows):
    """溶液行全是空白（每个字段 None / 数组每个格子 None，ρ 现在是数组）。

    纪律不变：补的只能是 None 空位——不许拿示例数值回填（见各用例对
    SAMPLE_MARKERS / 具体读数的 assertNotIn / assertIsNone）。
    """
    return all(r['m_butanol'] is None and r['m_solvent'] is None
               and all(v is None for v in (r['rho'] if isinstance(
                   r['rho'], (list, tuple)) else [r['rho']]))
               and r['c_empty'] and all(v is None for v in r['c_empty'])
               and r['c_sample'] and all(v is None for v in r['c_sample'])
               for r in rows)


def _reset_state(srv):
    with srv.LOCK:
        srv.STATE.update(analysis=None, config=None, data=None, key=None)


class DipoleDefaultDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.srv = support.load_module(TOOL, 'server')
        cls.dip = cls.srv.dipole                    # server 实际用的那份
        cls.tmp = tempfile.TemporaryDirectory()
        # 数据文件 / 设置 / 输出目录全部指向临时目录：
        #   · DEFAULT_DATA_FILE 是 _data_path() 的兜底（cfg.data_dir 未改时用它）；
        #   · SETTINGS_FILE 不存在 → load_settings()={} → 用户机器上存过的
        #     data_dir 不会把「当前数据文件」指到仓库外，(a)/(c) 才可重复；
        #   · OUT_DIR 防止误写真实报告目录。
        cls._saved = {k: getattr(cls.srv, k)
                      for k in ('DEFAULT_DATA_FILE', 'SETTINGS_FILE', 'OUT_DIR')}
        cls.srv.DEFAULT_DATA_FILE = str(Path(cls.tmp.name) / '偶极矩数据.json')
        cls.srv.SETTINGS_FILE = str(Path(cls.tmp.name) / 'settings.json')
        cls.srv.OUT_DIR = str(Path(cls.tmp.name) / '实验报告输出')
        _reset_state(cls.srv)
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), cls.srv.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for key, value in cls._saved.items():
            setattr(cls.srv, key, value)
        _reset_state(cls.srv)
        cls.tmp.cleanup()
        for name in [m for m in sys.modules
                     if m not in cls._mods_before
                     and (m == 'pcal' or m.startswith('pcal.'))]:
            del sys.modules[name]

    def setUp(self):
        # 每条用例都从「无已保存数据文件、内存无 STATE」的干净默认出发
        # （(c) 自己再写盘）。
        p = Path(self.srv.DEFAULT_DATA_FILE)
        if p.exists():
            p.unlink()
        _reset_state(self.srv)

    # ------------------------------------------------------------ HTTP 小工具
    def url(self, path):
        return 'http://127.0.0.1:%d%s' % (self.port, path)

    def get(self, path):
        try:
            with urllib.request.urlopen(self.url(path), timeout=180) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def get_json(self, path):
        code, body = self.get(path)
        return code, json.loads(body.decode('utf-8'))

    def post_json(self, path, payload):
        req = urllib.request.Request(
            self.url(path), data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return r.status, json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode('utf-8'))

    # ------------------------------------------------------------ (a) 默认为空
    def test_state_without_saved_file_has_no_sample_values(self):
        """默认 /api/state：**行数与示例一致、所有读数为 None**，
        且整个响应里不许出现示例特征值（只借形状、不借数值）。"""
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertTrue(s['ok'])
        blob = json.dumps(s, ensure_ascii=False)
        for marker in SAMPLE_MARKERS:
            self.assertNotIn(marker, blob,
                             '默认 /api/state 里混进了示例特征值 %r：%s'
                             % (marker, blob))
        # 键齐全、行数/格子数与示例一致、读数全空——与 dipole.empty_data()
        # 逐键相等
        self.assertEqual(s['data'], EMPTY_SHAPE)
        self.assertEqual(len(s['data']['solutions']), SOL_N)
        self.assertTrue(_all_blank_rows(s['data']['solutions']),
                        s['data']['solutions'])
        self.assertEqual(len(s['data']['cyclo']['c_empty']), REP)
        self.assertTrue(all(len(r['c_empty']) == REP
                            for r in s['data']['solutions']))
        self.assertEqual(len(s['data']['pycno']['mw']), REP)
        self.assertEqual(len(s['data']['cyclo']['c_sample']), REP)
        # 密度格子也按 REP_CELLS 铺 2 格（电容、密度都测两次），读数全 None
        self.assertEqual(len(s['data']['cyclo']['rho']), REP)
        self.assertEqual(len(s['data']['butanol']['rho_de45']), REP)
        self.assertEqual([len(r['rho']) for r in s['data']['solutions']],
                         [REP] * SOL_N)
        # 算不出的量在 JSON 里是 null（内核给 NaN，core_json_dumps 转 null）
        r = s['result']
        for key in ('C0', 'C_dist', 'a', 'eps1', 'b', 'rho1', 'P_inf',
                    'R_molar', 'mu', 's_mu', 'eps_cyc', 'T_c', 'T_K'):
            self.assertIsNone(r[key], '%s 应为 null（还没有数据）' % key)
        # 结果里的溶液行同样按示例规模铺开（空白占位行保留、不毁行号）
        self.assertEqual(len(r['solutions']), SOL_N)
        self.assertTrue(all(row['m_butanol'] is None and row['filled'] is False
                            for row in r['solutions']), r['solutions'])
        # 警告卡第一句是「尚未录入」的人话；空壳不许再制造技术噪声
        self.assertTrue(any('尚未录入' in w for w in s['warnings']),
                        s['warnings'])
        self.assertIn('尚未录入', s['warnings'][0])
        for noise in ('不足 3 组', '读数不全', '拟合退化', '待填'):
            self.assertFalse(any(noise in w for w in s['warnings']),
                             '空壳制造了噪声警告 %r：%s' % (noise,
                                                          s['warnings']))

    def test_response_shape_unchanged(self):
        """/api/state 的键不许动（只允许在既有 warnings 里加内容）。"""
        _code, s = self.get_json('/api/state')
        self.assertEqual(
            sorted(s),
            ['config', 'data', 'data_dir', 'data_file', 'defaults',
             'has_saved', 'ok', 'out_dir', 'report_name', 'result',
             'settings_file', 'template', 'warnings'])

    def test_empty_data_keys_match_sample_data(self):
        empty = self.dip.empty_data()
        sample = self.dip.sample_data()
        self.assertEqual(sorted(empty), sorted(sample))
        # 行列规模与示例一致（只借形状不借数值，见 test_skeleton…）
        self.assertEqual(len(empty['solutions']), len(sample['solutions']))
        self.assertEqual(len(empty['cyclo']['c_empty']),
                         len(sample['cyclo']['c_empty']))
        self.assertEqual([len(r['c_empty']) for r in empty['solutions']],
                         [len(r['c_empty']) for r in sample['solutions']])
        self.assertEqual(len(empty['cyclo']['c_sample']),
                         len(sample['cyclo']['c_sample']))
        self.assertEqual(len(empty['pycno']['mw']), len(sample['pycno']['mw']))
        self.assertEqual([len(r['c_sample']) for r in empty['solutions']],
                         [len(r['c_sample']) for r in sample['solutions']])
        self.assertTrue(self.dip.is_empty_data(empty))
        self.assertFalse(self.dip.is_empty_data(sample))

    def test_skeleton_shape_like_sample_values_all_blank(self):
        """skeleton() 递归空壳：结构与 sample_data 同形、数值一格都没有。"""
        sk = self.dip.skeleton()
        sample = self.dip.sample_data()

        def has_value(v):
            if isinstance(v, dict):
                return any(has_value(x) for x in v.values())
            if isinstance(v, (list, tuple)):
                return any(has_value(x) for x in v)
            return v is not None and v != ''

        self.assertFalse(has_value(sk), '空壳里混进了数值：%s' % sk)
        # skeleton 可传入自定义模板（行数照模板）
        tpl = dict(sample, solutions=sample['solutions'][:2])
        self.assertEqual(len(self.dip.skeleton(tpl)['solutions']), 2)

    # ------------------------------------------------------------ (b) 空数据不崩
    def test_calc_on_empty_data_warns_without_crash(self):
        for label, payload in (('data=None', {'config': {}, 'data': None}),
                               ('empty_data', {'config': {},
                                               'data': self.dip.empty_data()}),
                               ('前端原样提交',
                                {'config': {'student_name': '测试甲',
                                            'student_id': 'T0000001'},
                                 'data': {'T': None,
                                          'cyclo': {'c_empty': [None, None],
                                                    'c_sample': [None],
                                                    'rho': None},
                                          'solutions': [_blank_row()
                                                        for _ in range(SOL_N)],
                                          'butanol': {'rho_de45': None,
                                                      'n': None},
                                          'pycno': {'m0': None,
                                                    'mw': [None],
                                                    'mB': None}}})):
            code, s = self.post_json('/api/calc', payload)
            self.assertEqual(code, 200, label)
            self.assertTrue(s['ok'], label)
            # 空行/空格一律保留：行数与示例一致、读数全 None（待填）
            self.assertTrue(self.dip.is_empty_data(s['data']), label)
            self.assertEqual(len(s['data']['solutions']), SOL_N, label)
            self.assertTrue(_all_blank_rows(s['data']['solutions']), label)
            if label != '前端原样提交':
                self.assertEqual(s['data'], EMPTY_SHAPE, label)
            self.assertIsNone(s['result']['mu'], label)
            self.assertTrue(any('尚未录入' in w for w in s['warnings']),
                            (label, s['warnings']))
            for noise in ('不足 3 组', '读数不全', '拟合退化'):
                self.assertFalse(any(noise in w for w in s['warnings']),
                                 (label, noise, s['warnings']))

    def test_blank_rows_survive_calc_add_row_regression(self):
        """「+ 添加一行」回归：在示例规模的空壳上再连点加行，
        空行必须原样保留（旧版 readData/normalize 会把空行吞掉）。"""
        rows = [_blank_row() for _ in range(SOL_N + 2)]
        data = dict(EMPTY_SHAPE, T=25.0, solutions=rows)
        code, s = self.post_json('/api/calc', {'config': {}, 'data': data})
        self.assertEqual(code, 200, s)
        self.assertEqual(len(s['data']['solutions']), SOL_N + 2,
                         '加的行被吞了：%s' % s['data']['solutions'])
        self.assertTrue(_all_blank_rows(s['data']['solutions']))
        self.assertIsNone(s['result']['mu'])
        # 有 T（不算整表皆空）但溶液一行没填：只给一句「待填」人话，
        # 不许出现按 7 行空表计数的「不足 3 组 / 拟合退化」噪声
        self.assertTrue(any('待填' in w for w in s['warnings']),
                        s['warnings'])
        self.assertEqual(len(s['warnings']), 1, s['warnings'])
        self.assertFalse(any('不足 3 组' in w or '拟合退化' in w
                             for w in s['warnings']), s['warnings'])

    def test_preview_on_empty_data_returns_png(self):
        for kind in ('eps_fit', 'rho_fit', 'unknown_kind'):
            code, body = self.get('/api/preview?kind=' + kind)
            self.assertEqual(code, 200, kind)
            self.assertTrue(body.startswith(b'\x89PNG'), kind)
            self.assertGreater(len(body), 500, kind)

    def test_export_on_empty_data_is_friendly_error(self):
        for path in ('/api/export', '/api/export_data?fmt=xlsx',
                     '/api/export_data?fmt=csv'):
            code, r = self.post_json(path, {'config': {}, 'data': None})
            self.assertEqual(code, 400, path)
            self.assertFalse(r['ok'], path)
            self.assertTrue(any(w in r['error']
                                for w in ('载入示例', '导入', '录入', '回读')),
                            (path, r['error']))
        # 空数据导出不许留下任何产物
        self.assertFalse(os.path.isdir(self.srv.OUT_DIR),
                         '空数据导出却建了输出目录：%s' % self.srv.OUT_DIR)

    def test_partial_data_does_not_inherit_sample(self):
        """只填了一部分（2 组齐全 + 1 组残缺 + 1 行空白）：
        缺的绝不借示例值凑数；空白行保留但**不计入**警告统计。"""
        data = {'T': 25.0, 'c_empty': [4.0],
                'cyclo': {'c_sample': [6.0], 'rho': 0.78},
                'solutions': [
                    {'m1': 0.5, 'm2': 11.5, 'c_sample': [6.6, 6.61],
                     'rho': 0.7788},
                    {'m1': 0.8, 'm2': 11.5, 'c_sample': [6.9], 'rho': 0.7792},
                    {'m1': 1.1, 'm2': None, 'c_sample': [], 'rho': None},
                    _blank_row(),
                ],
                'butanol': {'rho_de45': 0.81, 'n': 1.40},
                'pycno': {'m0': 20.0, 'mw': [25.0], 'mB': 24.0}}
        code, s = self.post_json('/api/calc', {'config': {}, 'data': data})
        self.assertEqual(code, 200, s)
        self.assertTrue(s['ok'], s.get('error'))
        blob = json.dumps(s['data'], ensure_ascii=False)
        for marker in ('6.51', '0.77845', '11.488', '25.555', '1.3988'):
            self.assertNotIn(marker, blob, blob)
        # 残缺行与空白行都保留在表里（缺的是 null，不是示例值）；
        # 警告按「填过读数的 3 行」统计：不全的是残缺那 1 行，空行不算。
        self.assertEqual(len(s['data']['solutions']), 4)
        # 旧键 m1/m2 的输入被 normalize 归到新键（dipole._pick 兼容层）
        self.assertIsNone(s['data']['solutions'][2]['m_solvent'])
        # ρ 现在是平行读数数组：残缺行没填的 ρ 只有 None 空格（不是示例值），
        # 填过的行按位保留单个读数
        self.assertTrue(all(v is None for v in
                            (s['data']['solutions'][2]['rho'] or [None])))
        self.assertEqual(list(s['data']['cyclo']['rho'] or []), [0.78])
        self.assertEqual(list(s['data']['solutions'][0]['rho'] or []), [0.7788])
        self.assertTrue(_all_blank_rows(s['data']['solutions'][3:]),
                        s['data']['solutions'][3:])
        self.assertEqual(s['result']['eps_fit']['n'], 2)
        self.assertTrue(any('不足 3 组' in w for w in s['warnings']),
                        s['warnings'])
        self.assertTrue(any('读数不全' in w for w in s['warnings']),
                        s['warnings'])
        self.assertTrue(any('1 组溶液读数不全' in w for w in s['warnings']),
                        s['warnings'])

    # ------------------------------------------------------------ (c) 已保存优先
    def test_saved_json_is_still_loaded(self):
        with open(self.srv.DEFAULT_DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(self.dip.sample_data(), fh)
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertAlmostEqual(s['data']['T'], 20.7, places=6)
        self.assertEqual(len(s['data']['solutions']), 5)
        self.assertAlmostEqual(s['result']['mu'], 1.6627369, places=6)
        self.assertFalse(any('尚未录入' in w for w in s['warnings']),
                         s['warnings'])

    def test_saved_partial_json_is_not_padded_with_sample(self):
        """存过一半的 JSON：读回来仍是那半份，缺的字段不被示例补齐。

        2026-12-09 起界面回显会**只补形状不补数值**（空行/空格子按示例规模铺，
        看得出「五组溶液、每个量测两次」），所以这里断言的是
        「补出来的格子必须是 None」，而不是「格子数量必须原样为 0」。
        计算内核与导出表仍按真实形状走（见 DipoleKernelTests 的 normalize 用例）。
        """
        saved = {'T': 23.5, 'c_empty': [], 'solutions': [],
                 'cyclo': {'c_sample': [], 'rho': None},
                 'butanol': {'rho_de45': None, 'n': None},
                 'pycno': {'m0': None, 'mw': [], 'mB': None}}
        with open(self.srv.DEFAULT_DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(saved, fh)
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertAlmostEqual(s['data']['T'], 23.5, places=6)
        cyc = s['data']['cyclo']['c_sample']
        self.assertTrue(len(cyc) >= 1 and all(v is None for v in cyc), cyc)
        sols = s['data']['solutions']
        self.assertTrue(all(r['m_butanol'] is None and r['m_solvent'] is None
                            and all(v is None for v in
                                    (r['rho'] if isinstance(
                                        r['rho'], (list, tuple))
                                     else [r['rho']]))
                            and all(v is None for v in (r['c_sample'] or []))
                            for r in sols), sols)
        # 内核口径没变：normalize_data 不会替空列表编出行数
        self.assertEqual(self.dip.normalize_data(saved)['solutions'], [])
        self.assertEqual(self.dip.normalize_data(saved)['cyclo']['c_sample'], [])
        # 只有温度 → 依然算不出 μ，但温度本身不许被 20.7 顶掉
        self.assertIsNone(s['result']['mu'])

    def test_api_data_roundtrip_keeps_empty(self):
        """清空界面再保存：写盘的还是空形状，不会被示例回填。"""
        code, r = self.post_json('/api/data', {'data': self.dip.empty_data()})
        self.assertEqual(code, 200, r)
        with open(self.srv.DEFAULT_DATA_FILE, encoding='utf-8') as fh:
            self.assertEqual(json.load(fh), EMPTY_SHAPE)
        _c, s = self.get_json('/api/state')
        self.assertEqual(s['data'], EMPTY_SHAPE)

    # ------------------------------------------------------------ (d) 无回填
    def test_normalize_never_falls_back_to_sample(self):
        n = self.dip.normalize_data
        self.assertEqual(n(None), EMPTY_SHAPE)
        for bad in ('', [], 42):
            self.assertEqual(n(bad), EMPTY_SHAPE, repr(bad))
        # 空 dict：ρ 与电容一样铺 2 个空格子（密度也是测两次，界面要有地方填），
        # 一个数值都不许有
        self.assertEqual(n({}), EMPTY_SHAPE)
        self.assertIsNone(n({'T': ''})['T'])
        self.assertIsNone(n({'T': 'abc'})['T'])
        self.assertIsNone(n({'T': None})['T'])
        # 数组空位保留成 None（保住格子位次），不是被 filter 掉——
        # 但数值一个都不许是示例值。
        ce_bad = n({'c_empty': ['x', '']})
        self.assertNotIn('c_empty', ce_bad)
        self.assertEqual(ce_bad['cyclo']['c_empty'], [None, None])
        self.assertEqual(ce_bad['solutions'][0]['c_empty'], [None, None])
        self.assertEqual(n({'cyclo': {}})['cyclo'],
                         {'c_empty': [None, None],
                          'c_sample': [None, None], 'rho': [None, None]})
        self.assertEqual(n({'butanol': {'n': ''}}),
                         dict(EMPTY_SHAPE, butanol={'rho_de45': [None, None],
                                                    'n': None}))
        # 旧草稿里的标量 ρ：normalize 包成长度 1 的列表（不丢值、不铺格子）
        self.assertEqual(n({'cyclo': {'rho': 0.77845}})['cyclo']['rho'],
                         [0.77845])
        self.assertEqual(n({'pycno': {'m0': '—'}})['pycno'],
                         {'m0': None, 'mw': [None, None], 'mB': None})
        # 残缺溶液行：保留可解析的部分、空位按位留 None（不是 6.70/0.77875
        # 那种示例补位），行本身也不许被丢弃；旧键 m1 输入归到新键
        row = n({'solutions': [{'m1': 6.70, 'c_sample': ['6.70', 'x', '']}]})
        self.assertEqual(row['solutions'],
                         [{'m_butanol': 6.7, 'm_solvent': None,
                           'c_empty': [None, None],
                           'c_sample': [6.7, None, None],
                           'rho': [None, None]}])
        # 整行皆空 = 界面上刚点「+ 添加一行」还没填 → **保留**（旧版丢掉它，
        # 于是「只剩一行空白时加不了第二行」）；只保留输入的行数，不补到示例
        self.assertEqual(n({'solutions': [{}, None]})['solutions'],
                         [_blank_row(REP), _blank_row(REP)])
        # 显式给了空列表 = 已保存数据就是 0 行：尊重原样，不铺示例规模的行
        self.assertEqual(n({'solutions': []})['solutions'], [])
        ce_empty = n({'c_empty': []})
        self.assertNotIn('c_empty', ce_empty)
        self.assertEqual(ce_empty['cyclo']['c_empty'], [None, None])
        self.assertTrue(self.dip.is_empty_data({'solutions': [{}]}))
        self.assertFalse(self.dip.is_empty_data({'T': '20.7'}))
        self.assertFalse(self.dip.is_empty_data({'solutions': [{'rho': 0}]}))
        self.assertTrue(self.dip.is_empty_data(None))

    def test_full_sample_path_bit_identical(self):
        """完整数据逐位不变：μ 基准（test_modules 钉 1.6627369）不许漂。"""
        an = self.dip.analyze(self.dip.sample_data(), None)
        self.assertAlmostEqual(an['mu'], 1.6627369, places=7)
        self.assertAlmostEqual(an['s_mu'], 0.031138, places=6)
        self.assertAlmostEqual(an['P_inf'], 79.472504, places=5)
        self.assertAlmostEqual(an['R_molar'], 22.1370674, places=5)
        self.assertEqual(an['warnings'], [])

    # ------------------------------------------------------------ (e) 示例端点
    def test_sample_endpoint_unchanged(self):
        code, r = self.get_json('/api/sample')
        self.assertEqual(code, 200)
        self.assertTrue(r['ok'])
        self.assertEqual(r['data'], self.dip.sample_data())
        self.assertEqual(len(r['data']['solutions']), 5)
        self.assertAlmostEqual(r['data']['pycno']['m0'], 20.486, places=6)
        # 只回数据，不落盘、不改当前数据
        self.assertIsNone(self.srv.STATE.get('data'))
        self.assertFalse(Path(self.srv.DEFAULT_DATA_FILE).exists())
        _c, s = self.get_json('/api/state')
        self.assertEqual(s['data'], EMPTY_SHAPE)

    def test_sample_then_calc_gives_baseline(self):
        """「载入示例数据」这条路仍然能把数字填回来（前端 loadSample）。"""
        _c, r = self.get_json('/api/sample')
        code, s = self.post_json('/api/calc', {'config': {}, 'data': r['data']})
        self.assertEqual(code, 200)
        self.assertAlmostEqual(s['result']['mu'], 1.6627369, places=6)
        self.assertFalse(any('尚未录入' in w for w in s['warnings']))

    # ------------------------------------------------------------ (f) 前端
    def test_frontend_boots_on_empty_state(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('没有 node，跳过前端冒烟')
        harness = support.REPO_ROOT / 'tests' / 'smoke_app.js'
        self.assertTrue(harness.is_file(), '缺少 tests/smoke_app.js')
        _code, body = self.get('/api/state')
        state_file = Path(self.tmp.name) / 'state_empty.json'
        state_file.write_bytes(body)
        app = support.REPO_ROOT / TOOL / 'web' / 'app.js'
        r = subprocess.run([node, str(harness), str(app), str(state_file)],
                           capture_output=True, timeout=180)
        out = ((r.stdout or b'') + (r.stderr or b'')).decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0, '空数据下前端 boot 报错：\n%s' % out)
        for leak in ('NaN', 'undefined', 'null）'):
            self.assertNotIn(leak, out, out[-800:])

    def test_frontend_has_empty_state_guards(self):
        """空壳（待填行）是首屏正常状态：渲染/加行必须按「行可以全空」写过守卫。

        运行时那条靠 smoke_app（状态栏出现 undefined 就判失败），这条守住
        「以后有人改渲染/读取函数时别把空行又滤掉」（addRow 连续加行的根因）。
        """
        src = (support.REPO_ROOT / TOOL / 'web' / 'app.js').read_text(
            encoding='utf-8')
        self.assertIn('function dataIsEmpty', src, '缺少空表判定')
        self.assertIn('还没有数据（待输入）', src, '空表时没有占位文案')
        self.assertIn('待输入：数据表为空', src, '状态栏没有「待输入」提示')
        self.assertIn('function statusFor', src, '状态栏文案没收敛到一个函数')
        # readData 不再过滤空行（旧版这句是「加不了第二行」的直接原因）
        self.assertNotIn('if (row.m1 != null || row.m2 != null',
                         src, 'readData 又偷偷把空行滤掉了')
        # addRow 加的是「带空位格子」的行：c_sample/rho 各两个 None 占位保列数
        self.assertIn("c_sample: [null, null], rho: [null, null]", src,
                      'addRow 的空行没有保留平行读数格子')
        # 空行的称量键也必须是新键名（m1/m2 只剩兼容层在读）
        self.assertIn('m_butanol: null, m_solvent: null', src,
                      'addRow 空行还在写旧键 m1/m2')


if __name__ == '__main__':
    unittest.main()
