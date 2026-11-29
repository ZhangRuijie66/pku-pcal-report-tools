# -*- coding: utf-8 -*-
"""双液系：默认不再载入内置示例数据的回归测试。

改动点（对应 2026-11 的默认值调整）：
  · server._current_data() 在无已保存数据文件时回退为**空数据**
    （键齐全、读数为空），不再是 phase.sample_data()（2025 年参照数据）；
  · server._normalize_data() 非 dict / 清空字段一律透传 None，
    不再逐字段回填示例值（旧 server.py 约 182 行的行为）；
  · 内核 phase.analyze 对空数据返回 fit=None + 「待输入」警告，不崩；
  · /api/sample（载入示例数据按钮）保持原样。

pcal 快照/还原模式照抄 tests/test_adsorption_import.py 的 setUp/tearDown
思路：load_module 载入后在 tearDownClass 里把新引入的裸 pcal 从
sys.modules 摘掉（support.load_module 对 server 已自动清一次，这里再兜底），
并把 DATA_FILE / STATE 还原。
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

import support
from support import load_module

# 示例数据（2025 年参照）里足够独特的特征值：只要出现在响应里，
# 就说明「默认载入示例」的老毛病又回来了。
SAMPLE_MARKERS = ('1.4203', '6.1820', '1.3919', '78.40')


def _reset_state(srv):
    srv.STATE.update(analysis=None, config=None, data=None, key=None)


class PhaseDefaultsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.srv = load_module('双液系工具', 'server')
        cls.tmp = tempfile.TemporaryDirectory()
        cls._data_file_saved = cls.srv.DATA_FILE
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), cls.srv.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.thread.join(timeout=10)
        cls.srv.DATA_FILE = cls._data_file_saved
        _reset_state(cls.srv)
        cls.tmp.cleanup()
        for name in [m for m in sys.modules
                     if m not in cls._mods_before
                     and (m == 'pcal' or m.startswith('pcal.'))]:
            del sys.modules[name]

    def setUp(self):
        # 每个用例都从「无已保存数据文件、内存无 STATE」的干净默认出发。
        self.srv.DATA_FILE = os.path.join(self.tmp.name, '不存在.json')
        _reset_state(self.srv)

    # ------------------------------------------------------------ HTTP 工具
    def _request(self, method, path, payload=None):
        req = urllib.request.Request(
            'http://127.0.0.1:%d%s' % (self.port, path), method=method)
        body = None
        if payload is not None:
            body = json.dumps(payload).encode('utf-8')
            req.add_header('Content-Type', 'application/json')
        try:
            with urllib.request.urlopen(req, body, timeout=60) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def _json(self, method, path, payload=None):
        status, raw = self._request(method, path, payload)
        return status, json.loads(raw.decode('utf-8'))

    # ------------------------------------------------------------ (a) 默认空
    def test_state_without_saved_file_has_no_sample_data(self):
        status, s = self._json('GET', '/api/state')
        self.assertEqual(status, 200)
        self.assertTrue(s['ok'])
        d = s['data']
        # 空数据形状与 normalize 输出同键：数组为空、标量为 None。
        for key in ('note', 'n_cyclohexane', 'n_ethanol',
                    'curve_exclude', 'curve', 'boiling'):
            self.assertIn(key, d)
        self.assertEqual(d['curve'], [])
        self.assertEqual(d['curve_exclude'], [])
        self.assertEqual(d['boiling'], [])
        self.assertIsNone(d['n_cyclohexane'])
        self.assertIsNone(d['n_ethanol'])
        # 拟合退化为 None，恒沸点定位失败但给出原因，警告提示待输入。
        self.assertIsNone(s['curve']['fit'])
        self.assertFalse(s['azeotrope']['ok'])
        self.assertTrue(any('工作曲线' in w for w in s['warnings']), s['warnings'])
        # 整个响应里不许出现示例数据的特征值。
        text = json.dumps(s, ensure_ascii=False)
        for marker in SAMPLE_MARKERS:
            self.assertNotIn(marker, text,
                             '默认 /api/state 里混进了示例数据特征值 %s' % marker)

    def test_normalize_empty_shape_matches_sample_keys(self):
        d = self.srv._normalize_data(None)
        self.assertEqual(set(d.keys()),
                         set(self.srv.phase.sample_data().keys()))
        self.assertEqual(d['curve'], [])
        self.assertEqual(d['boiling'], [])

    # ------------------------------------------------------------ (b) 空数据不崩
    def test_calc_with_empty_data_warns_but_survives(self):
        status, s = self._json('POST', '/api/calc', {'data': {}})
        self.assertEqual(status, 200, s)
        self.assertTrue(s['ok'])
        self.assertIsNone(s['curve']['fit'])
        self.assertEqual(s['rows'], [])
        self.assertFalse(s['azeotrope']['ok'])
        self.assertTrue(any('待输入' in w or '录入' in w for w in s['warnings']),
                        s['warnings'])
        # 空形状（键齐全）同样要能算。
        status2, s2 = self._json('POST', '/api/calc',
                                 {'data': self.srv.phase.empty_data()})
        self.assertEqual(status2, 200)
        self.assertTrue(s2['ok'])

    def test_preview_with_empty_data_returns_png(self):
        for kind in ('curve', 'curve_refit', 'phase', 'bogus'):
            status, raw = self._request(
                'GET', '/api/preview?kind=' + kind)
            self.assertEqual(status, 200, kind)
            self.assertTrue(raw.startswith(b'\x89PNG'), kind)

    def test_export_with_empty_data_is_friendly_error(self):
        status, s = self._json('POST', '/api/export', {'data': {}})
        self.assertEqual(status, 400)
        self.assertFalse(s['ok'])
        self.assertIn('数据', s['error'])

    # ------------------------------------------------------------ (c) 已保存优先
    def test_saved_json_takes_precedence(self):
        path = os.path.join(self.tmp.name, '双液系数据.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(self.srv.phase.sample_data(), fh, ensure_ascii=False)
        self.srv.DATA_FILE = path
        _reset_state(self.srv)
        status, s = self._json('GET', '/api/state')
        self.assertEqual(status, 200)
        self.assertEqual(s['data']['n_cyclohexane'], 1.4203)
        self.assertEqual(len(s['data']['curve']), 7)
        self.assertEqual(len(s['data']['boiling']), 16)
        self.assertIsNotNone(s['curve']['fit'])
        self.assertTrue(s['azeotrope']['ok'])

    def test_export_with_saved_data_succeeds(self):
        """有已保存数据时导出照常（防止友好错误把正常路径也挡了）。"""
        path = os.path.join(self.tmp.name, 'ok.json')
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(self.srv.phase.sample_data(), fh, ensure_ascii=False)
        self.srv.DATA_FILE = path
        _reset_state(self.srv)
        status, s = self._json('POST', '/api/export',
                               {'config': {'student_name': '测试',
                                           'student_id': '000000000'},
                                'data': None})
        self.assertEqual(status, 200, s)
        self.assertTrue(s['ok'])
        self.assertTrue(os.path.isfile(s['path']))
        shutil.rmtree(os.path.dirname(s['path']), ignore_errors=True)

    # ------------------------------------------------------------ (d) 回填回归守卫
    def test_cleared_fields_not_backfilled_by_sample(self):
        """旧 server.py 约 182 行：字段清空会被示例值悄悄填回。回归守卫。"""
        d = self.srv._normalize_data({'n_cyclohexane': '', 'n_ethanol': None,
                                      'curve': [], 'boiling': []})
        self.assertIsNone(d['n_cyclohexane'])
        self.assertIsNone(d['n_ethanol'])
        # 非数字也不能回填
        d2 = self.srv._normalize_data({'n_cyclohexane': 'abc',
                                       'n_ethanol': '1.4000'})
        self.assertIsNone(d2['n_cyclohexane'])
        self.assertAlmostEqual(d2['n_ethanol'], 1.4000)
        # 走一遍 /api/calc：清空后的响应里不能再出现示例值
        status, s = self._json('POST', '/api/calc', {'data': {
            'n_cyclohexane': None, 'n_ethanol': None,
            'curve': [], 'curve_exclude': [], 'boiling': []}})
        self.assertEqual(status, 200)
        self.assertIsNone(s['data']['n_cyclohexane'])
        self.assertIsNone(s['data']['n_ethanol'])

    # ------------------------------------------------------------ (e) 示例端点不变
    def test_sample_endpoint_unchanged(self):
        status, s = self._json('GET', '/api/sample')
        self.assertEqual(status, 200)
        self.assertTrue(s['ok'])
        self.assertEqual(s['data'], self.srv.phase.sample_data())
        self.assertEqual(s['data']['n_cyclohexane'], 1.4203)
        self.assertEqual(len(s['data']['boiling']), 16)

    # ------------------------------------------------------------ 前端冒烟
    def test_frontend_boots_with_empty_state(self):
        """把真实的空数据 /api/state 喂给 smoke_app.js，boot 不许报错。"""
        node = shutil.which('node')
        if not node:
            self.skipTest('没有 node')
        status, s = self._json('GET', '/api/state')
        self.assertEqual(status, 200)
        state_file = os.path.join(self.tmp.name, 'empty_state.json')
        with open(state_file, 'w', encoding='utf-8') as fh:
            json.dump(s, fh, ensure_ascii=False)
        harness = support.REPO_ROOT / 'tests' / 'smoke_app.js'
        app = support.REPO_ROOT / '双液系工具' / 'web' / 'app.js'
        r = subprocess.run([node, str(harness), str(app), state_file],
                           capture_output=True, timeout=120)
        out = ((r.stdout or b'') + (r.stderr or b'')).decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0, out[-500:])


if __name__ == '__main__':
    unittest.main()
