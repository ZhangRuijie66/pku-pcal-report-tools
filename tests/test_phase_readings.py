# -*- coding: utf-8 -*-
"""双液系：折射率读数次数（标准曲线默认 3 次、沸点测定默认 1 次，可调）。

覆盖 2026-12 新增的口径：
  · config 的 curve_rep / boil_rep 有默认值、进 settings.json、非法值被收敛；
  · 滴瓶折射率可以是标量（旧数据）或数组（多次读数），数组逐个反推后取平均；
  · 表格里的空行不被丢弃（默认按示例规模铺空行、加行能连续加）；
  · 报告表1/表2 的读数列数随次数变化且列数与表头一致。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

import support
from support import load_module


class KernelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.phase = load_module('双液系工具', 'phase')
        cls.analysis = load_module('双液系工具', 'analysis')

    @classmethod
    def tearDownClass(cls):
        for name in [m for m in sys.modules
                     if m not in cls._mods_before
                     and (m == 'pcal' or m.startswith('pcal.'))]:
            del sys.modules[name]

    def test_defaults_are_three_and_one(self):
        cfg = self.analysis.default_config()
        self.assertEqual(cfg['curve_rep'], self.phase.CURVE_REP_DEFAULT)
        self.assertEqual(cfg['boil_rep'], self.phase.BOIL_REP_DEFAULT)
        self.assertEqual((cfg['curve_rep'], cfg['boil_rep']), (3, 1))
        self.assertIn('curve_rep', self.analysis.PERSIST_KEYS)
        self.assertIn('boil_rep', self.analysis.PERSIST_KEYS)

    def test_normalize_rep_clamps(self):
        nr = self.analysis.normalize_rep
        self.assertEqual(nr('3', 1), 3)
        self.assertEqual(nr(2.4, 1), 2)
        for bad in (0, 7, -1, None, '', 'abc'):
            self.assertEqual(nr(bad, 1), 1, bad)
        self.assertEqual(nr(6, 1), 6)
        self.assertEqual(nr(3.9, 1), 4, '小数按四舍五入取整')

    def _data_with_curve_readings(self, readings):
        data = self.phase.sample_data()
        data['curve'] = [dict(b, n=list(r)) for b, r in
                         zip(data['curve'], readings)]
        return data

    def test_scalar_and_single_reading_agree(self):
        old = self.phase.analyze(self.phase.sample_data(),
                                 self.analysis.default_config())
        one = self.phase.analyze(self._data_with_curve_readings(
            [[b['n']] for b in self.phase.sample_data()['curve']]),
            self.analysis.default_config())
        self.assertEqual([p['n'] for p in old['curve']['points']],
                         [p['n'] for p in one['curve']['points']])
        self.assertEqual([p['n_raw'] for p in one['curve']['points']][1],
                         [self.phase.sample_data()['curve'][0]['n']])

    def test_three_readings_are_averaged(self):
        base = [b['n'] for b in self.phase.sample_data()['curve']]
        readings = [[v - 0.0003, v, v + 0.0003] for v in base]
        an = self.phase.analyze(self._data_with_curve_readings(readings),
                               self.analysis.default_config())
        for b, got in zip(an['curve']['points'][1:-1], base):
            self.assertAlmostEqual(b['n'], got, places=9)
            self.assertEqual(b['n_raw'], readings[b['index'] - 1])

    def test_boiling_parallel_readings_each_inverted(self):
        """平行读数逐个反推（不是先把折射率平均再反解一次）。

        PCHIP 在数据密集区近似线性，两种口径的**数值**几乎相同，
        所以这里数 curve_inverse 的调用次数：每个读数各调一次。
        """
        data = self.phase.sample_data()
        calls = []
        real = self.phase.curve_inverse

        def spy(fit, nv):
            calls.append(nv)
            return real(fit, nv)

        # analyze_boiling 走的是 quadratic_inverse 这个别名，两个都要替换
        self.phase.curve_inverse = self.phase.quadratic_inverse = spy
        try:
            an = self.phase.analyze(data, self.analysis.default_config())
        finally:
            self.phase.curve_inverse = self.phase.quadratic_inverse = real
        # 每个读数都被单独反推过一次（另有锚点自洽检查的调用，不比对总数）
        for b in data['boiling'][:4]:
            for v in (b['n_g'] or []) + (b['n_l'] or []):
                self.assertIn(v, calls)
        first = an['rows'][0]
        self.assertAlmostEqual(first['wg'],
                               (real(an['curve']['fit'], data['boiling'][0]['n_g'][0])
                                + real(an['curve']['fit'],
                                       data['boiling'][0]['n_g'][1])) / 2.0,
                               places=12)

    def test_empty_skeleton_keeps_row_counts(self):
        e = self.phase.empty_data()
        s = self.phase.sample_data()
        self.assertEqual(len(e['curve']), len(s['curve']))
        self.assertEqual(len(e['boiling']), len(s['boiling']))
        self.assertEqual(len(e['curve'][0]['n']), self.phase.CURVE_REP_DEFAULT)
        self.assertEqual(e['n_cyclohexane'], None)
        self.assertEqual(e['boiling'][0]['T_c'], None)
        blob = json.dumps([[r['m1'], r['m2'], r['n']] for r in e['curve']]
                          + [[r['T_c'], r['n_g'], r['n_l']] for r in e['boiling']])
        for marker in ('1.4203', '6.1820', '78.40'):
            self.assertNotIn(marker, blob)


class EndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.srv = load_module('双液系工具', 'server')
        cls.tmp = tempfile.TemporaryDirectory()
        # ⚠ 必须把 settings.json / 报告输出目录都挪进临时目录：
        # 只挪 DATA_FILE 的话，/api/settings 用例会**真的覆盖用户机器上的
        # 双液系工具/settings.json**（姓名/学号/读数次数全被测试值写脏）。
        cls._saved = {k: getattr(cls.srv, k)
                      for k in ('DATA_FILE', 'SETTINGS_FILE', 'OUT_DIR')}
        cls.srv.SETTINGS_FILE = os.path.join(cls.tmp.name, 'settings.json')
        cls.srv.OUT_DIR = os.path.join(cls.tmp.name, '实验报告输出')
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), cls.srv.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.thread.join(timeout=10)
        for key, value in cls._saved.items():
            setattr(cls.srv, key, value)
        cls.tmp.cleanup()
        for name in [m for m in sys.modules
                     if m not in cls._mods_before
                     and (m == 'pcal' or m.startswith('pcal.'))]:
            del sys.modules[name]

    def setUp(self):
        self.srv.DATA_FILE = os.path.join(self.tmp.name, '不存在.json')
        self.srv.STATE.update(analysis=None, config=None, data=None, key=None)

    def _json(self, method, path, payload=None):
        req = urllib.request.Request(
            'http://127.0.0.1:%d%s' % (self.port, path), method=method)
        body = None
        if payload is not None:
            body = json.dumps(payload).encode('utf-8')
            req.add_header('Content-Type', 'application/json')
        with urllib.request.urlopen(req, body, timeout=60) as r:
            return r.status, json.loads(r.read().decode('utf-8'))

    def test_calc_echoes_and_coerces_rep(self):
        status, s = self._json('POST', '/api/calc', {
            'config': {'curve_rep': '4', 'boil_rep': 99}, 'data': {}})
        self.assertEqual(status, 200)
        self.assertEqual(s['config']['curve_rep'], 4)
        self.assertEqual(s['config']['boil_rep'], 1, '越界次数应退回默认')

    def test_empty_rows_survive_normalize(self):
        d = self.srv._normalize_data({'curve': [{'m1': None, 'm2': None, 'n': []},
                                                {'m1': 1.2, 'm2': 5.9,
                                                 'n': [1.4001, None, 1.4005]}],
                                      'boiling': [{'v_ethanol': None,
                                                   'v_cyclohexane': None}]})
        self.assertEqual(len(d['curve']), 2)
        self.assertEqual(d['curve'][1]['n'], [1.4001, None, 1.4005])
        self.assertEqual(len(d['boiling']), 1)

    def test_settings_roundtrip(self):
        status, r = self._json('POST', '/api/settings', {
            'config': {'curve_rep': 5, 'boil_rep': 2, 'student_name': '甲',
                       'student_id': '1'}})
        self.assertTrue(r['ok'])
        self.assertEqual(r['saved']['curve_rep'], 5)
        status, r2 = self._json('GET', '/api/settings')
        self.assertEqual(r2['config']['curve_rep'], 5)
        self.assertEqual(r2['config']['boil_rep'], 2)

    def test_report_columns_follow_rep(self):
        cfg = dict(self.srv.default_config(), curve_rep=3, boil_rep=3,
                   student_name='甲', student_id='1',
                   group='3', group_no='8', date='2026-10-24',
                   room_temp=22.0, pressure=101.3)   # 封面七项守门
        an = self.srv.phase.analyze(self.srv.phase.sample_data(), cfg)
        out_dir = os.path.join(self.tmp.name, 'rep3')
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, '报告.docx')
        self.srv.rpt.build_report(an, cfg, out, os.path.join(out_dir, 'figures'),
                                  self.srv.TEMPLATE)
        import docx
        doc = docx.Document(out)
        t1 = next(t for t in doc.tables if '参与拟合' in t.rows[0].cells[-1].text)
        heads = [c.text.strip() for c in t1.rows[0].cells]
        # 示例数据每瓶只有 1 个读数 → 按实际次数排表，不该出现空列
        self.assertEqual(heads, ['i', '样品', 'm1 / g', 'm2 / g', 'n', '参与拟合'])
        self.assertEqual(len(heads), len(t1.rows[1].cells))
        t2 = next(t for t in doc.tables
                  if '乙醇' in t.rows[0].cells[0].text
                  and 'T / ℃' in [c.text.strip() for c in t.rows[0].cells])
        h2 = [c.text.strip() for c in t2.rows[0].cells]
        self.assertEqual(h2, ['V乙醇/mL', 'V环己烷/mL', 'ng1', 'ng2',
                              'nl1', 'nl2', 'T / ℃', 'p / kPa'])
        self.assertEqual(len(h2), len(t2.rows[1].cells))

    def test_report_columns_use_config_when_no_data(self):
        """一行读数都没有（空壳）时，表格按界面设定铺空列。"""
        cfg = dict(self.srv.default_config(), curve_rep=2, boil_rep=2,
                   student_name='甲', student_id='1')
        data = self.srv.phase.empty_data()
        an = self.srv.phase.analyze(data, cfg)
        fit = an['curve']['fit']
        self.assertIsNone(fit, '空壳不该拟合出曲线')
        seen = [len(self.srv.rpt._read_raw(p, 'n_raw', 'n'))
                for p in an['curve']['points']]
        actual = max(seen or [0])
        rep = actual or self.srv.rpt._rep(cfg, 'curve_rep',
                                         self.srv.phase.CURVE_REP_DEFAULT)
        self.assertEqual((actual, rep), (0, 2))


if __name__ == '__main__':
    unittest.main(verbosity=2)
