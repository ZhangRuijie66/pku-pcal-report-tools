# -*- coding: utf-8 -*-
"""偶极矩：默认**不**载入示例数据的回归测试。

背景：``server._current_data()`` 原来在没有已保存数据文件时回退
``dipole.sample_data()``（2025 年参考报告那批读数），网页一打开就把别人的
实验数据显示成「当前数据」；更隐蔽的是 ``dipole.normalize_data()`` 会拿
``sample_data()`` 逐字段补缺（连残缺的溶液行都按序号去借示例的 m₁/m₂/ρ/C′），
于是用户少填一格，报告里就悄悄多出一个没测过的读数。

现在：
  · 默认当前数据是 ``dipole.empty_data()``（键与 sample_data 齐全、读数为空）；
  · 示例只能通过界面上的「载入示例数据」（GET /api/sample）显式载入；
  · normalize 绝不回填示例值，缺的就是 None / 空列表；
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
# 空数据形状（键与 sample_data 一致，读数全空）
EMPTY_SHAPE = {'T': None,
               'c_empty': [],
               'cyclo': {'c_sample': [], 'rho': None},
               'solutions': [],
               'butanol': {'rho_de45': None, 'n': None},
               'pycno': {'m0': None, 'mw': [], 'mB': None}}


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
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertTrue(s['ok'])
        blob = json.dumps(s, ensure_ascii=False)
        for marker in SAMPLE_MARKERS:
            self.assertNotIn(marker, blob,
                             '默认 /api/state 里混进了示例特征值 %r：%s'
                             % (marker, blob))
        # 键齐全、读数为空——与 dipole.empty_data() 逐键相等
        self.assertEqual(s['data'], EMPTY_SHAPE)
        self.assertEqual(s['data']['solutions'], [])
        # 算不出的量在 JSON 里是 null（内核给 NaN，core_json_dumps 转 null）
        r = s['result']
        for key in ('C0', 'C_dist', 'a', 'eps1', 'b', 'rho1', 'P_inf',
                    'R_molar', 'mu', 's_mu', 'eps_cyc', 'T_c', 'T_K'):
            self.assertIsNone(r[key], '%s 应为 null（还没有数据）' % key)
        self.assertEqual(r['solutions'], [])
        # 警告卡第一句是「尚未录入」的人话，后面才是内核的技术提醒
        self.assertTrue(any('尚未录入' in w for w in s['warnings']),
                        s['warnings'])
        self.assertIn('尚未录入', s['warnings'][0])
        self.assertTrue(any('不足 3 组' in w for w in s['warnings']),
                        s['warnings'])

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
        self.assertEqual(sorted(empty), sorted(self.dip.sample_data()))
        self.assertTrue(self.dip.is_empty_data(empty))
        self.assertFalse(self.dip.is_empty_data(self.dip.sample_data()))

    # ------------------------------------------------------------ (b) 空数据不崩
    def test_calc_on_empty_data_warns_without_crash(self):
        for label, payload in (('data=None', {'config': {}, 'data': None}),
                               ('empty_data', {'config': {},
                                               'data': self.dip.empty_data()}),
                               ('前端原样提交',
                                {'config': {'student_name': '测试甲',
                                            'student_id': 'T0000001'},
                                 'data': {'T': None, 'c_empty': [],
                                          'cyclo': {'c_sample': [],
                                                    'rho': None},
                                          'solutions': [],
                                          'butanol': {'rho_de45': None,
                                                      'n': None},
                                          'pycno': {'m0': None, 'mw': [],
                                                    'mB': None}}})):
            code, s = self.post_json('/api/calc', payload)
            self.assertEqual(code, 200, label)
            self.assertTrue(s['ok'], label)
            self.assertEqual(s['data'], EMPTY_SHAPE, label)
            self.assertIsNone(s['result']['mu'], label)
            self.assertTrue(any('尚未录入' in w for w in s['warnings']),
                            (label, s['warnings']))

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
        """只填了一部分（2 组齐全 + 1 组残缺）：缺的绝不借示例值凑数。"""
        data = {'T': 25.0, 'c_empty': [4.0],
                'cyclo': {'c_sample': [6.0], 'rho': 0.78},
                'solutions': [
                    {'m1': 0.5, 'm2': 11.5, 'c_sample': [6.6, 6.61],
                     'rho': 0.7788},
                    {'m1': 0.8, 'm2': 11.5, 'c_sample': [6.9], 'rho': 0.7792},
                    {'m1': 1.1, 'm2': None, 'c_sample': [], 'rho': None},
                ],
                'butanol': {'rho_de45': 0.81, 'n': 1.40},
                'pycno': {'m0': 20.0, 'mw': [25.0], 'mB': 24.0}}
        code, s = self.post_json('/api/calc', {'config': {}, 'data': data})
        self.assertEqual(code, 200, s)
        self.assertTrue(s['ok'], s.get('error'))
        blob = json.dumps(s['data'], ensure_ascii=False)
        for marker in ('6.51', '0.77845', '11.488', '25.555', '1.3988'):
            self.assertNotIn(marker, blob, blob)
        # 残缺行保留在表里（m2/ρ 是 null），但不参与拟合 → 只有 2 组可拟合
        self.assertEqual(len(s['data']['solutions']), 3)
        self.assertIsNone(s['data']['solutions'][2]['m2'])
        self.assertIsNone(s['data']['solutions'][2]['rho'])
        self.assertEqual(s['result']['eps_fit']['n'], 2)
        self.assertTrue(any('不足 3 组' in w for w in s['warnings']),
                        s['warnings'])
        self.assertTrue(any('读数不全' in w for w in s['warnings']),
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
        """存过一半的 JSON：读回来仍是那半份，缺的字段不被示例补齐。"""
        saved = {'T': 23.5, 'c_empty': [], 'solutions': [],
                 'cyclo': {'c_sample': [], 'rho': None},
                 'butanol': {'rho_de45': None, 'n': None},
                 'pycno': {'m0': None, 'mw': [], 'mB': None}}
        with open(self.srv.DEFAULT_DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(saved, fh)
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertAlmostEqual(s['data']['T'], 23.5, places=6)
        self.assertEqual(s['data']['cyclo']['c_sample'], [])
        self.assertEqual(s['data']['solutions'], [])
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
        for bad in ('', [], 42, {}):
            self.assertEqual(n(bad), EMPTY_SHAPE, repr(bad))
        self.assertIsNone(n({'T': ''})['T'])
        self.assertIsNone(n({'T': 'abc'})['T'])
        self.assertIsNone(n({'T': None})['T'])
        self.assertEqual(n({'c_empty': ['x', '']})['c_empty'], [])
        self.assertEqual(n({'cyclo': {}})['cyclo'],
                         {'c_sample': [], 'rho': None})
        self.assertEqual(n({'butanol': {'n': ''}}),
                         dict(EMPTY_SHAPE, butanol={'rho_de45': None,
                                                    'n': None}))
        self.assertEqual(n({'pycno': {'m0': '—'}})['pycno'],
                         {'m0': None, 'mw': [], 'mB': None})
        # 残缺溶液行：保留可解析的部分，缺的数字是 None（不是 6.70/0.77875）
        row = n({'solutions': [{'m1': 6.70, 'c_sample': ['6.70', 'x', '']}]})
        self.assertEqual(row['solutions'],
                         [{'m1': 6.7, 'm2': None, 'c_sample': [6.7],
                           'rho': None}])
        # 整行皆空 = 界面上刚点「+ 添加一行」还没填 → 丢掉，不占组号
        self.assertEqual(n({'solutions': [{}, None]})['solutions'], [])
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
        """空表是首屏正常状态：渲染函数必须按「没有行」写过守卫。

        运行时那条靠 smoke_app（状态栏出现 undefined 就判失败），这条守住
        「以后有人改渲染函数时别把空表当成有数据」。
        """
        src = (support.REPO_ROOT / TOOL / 'web' / 'app.js').read_text(
            encoding='utf-8')
        self.assertIn('function dataIsEmpty', src, '缺少空表判定')
        self.assertIn('还没有数据（待输入）', src, '空表时没有占位文案')
        self.assertIn('待输入：数据表为空', src, '状态栏没有「待输入」提示')
        self.assertIn('function statusFor', src, '状态栏文案没收敛到一个函数')


if __name__ == '__main__':
    unittest.main()
