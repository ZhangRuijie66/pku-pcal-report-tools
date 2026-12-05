# -*- coding: utf-8 -*-
"""磁化率：默认**不**载入示例数据的回归测试。

背景：server 原来在 STATE 与已保存数据文件都为空时回退
`magnetic.sample_data()`（2025 年参照报告表 1 的称量），打开网页就把
别人的读数当成"当前数据"。现在默认是空结构（empty_data，键齐全、
读数全空），示例只能通过界面上的「载入示例数据」（/api/sample）显式
载入；空数据下 /api/state、/api/calc、/api/preview 不崩，导出报告回
400 友好错误。

用例：
  (a) 无保存文件时 /api/state 的 data 不含示例特征值，警告有「待输入」；
  (b) 空数据下 /api/calc 不崩（内核 None 容忍）、/api/preview 出占位 PNG；
  (c) 存在已保存 json 时仍优先加载它；
  (d) /api/sample 仍返回示例数据（POST，不落盘）；
  (e) 空数据 /api/export 与 /api/export_data → 400 + 友好错误；
  (f) 空数据的 /api/state 喂给前端冒烟脚本，boot 正常。

回归基准 `磁化率工具/run.py --test` 直接调 sample_data，不走服务器回退。
"""
from __future__ import annotations

import json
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

TOOL = '磁化率工具'
# 示例称量里最有辨识度的数字（空数据的回包中一个都不许出现）。
SAMPLE_MARKERS = ('8.366', '10.4654', '10.8382', '10.6726', '10.4972')


class MagnetDefaultDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # sys.modules 快照：server 会把裸包名 'pcal' 留在里面，收摊时还原，
        # 免得串味到后面加载别的工具的 pcal（2026-11-09 的硬教训）。
        cls._mods_before = set(sys.modules)
        cls.server = support.load_module(TOOL, 'server')
        cls.mag = cls.server.magnetic                  # server 实际用的那份
        cls.tmp = tempfile.TemporaryDirectory()
        cls._data_file_saved = cls.server.DATA_FILE
        cls.server.DATA_FILE = str(Path(cls.tmp.name) / '磁化率数据.json')
        cls._reset_state()
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), cls.server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.server.DATA_FILE = cls._data_file_saved
        cls._reset_state()
        cls.tmp.cleanup()
        for name in [m for m in sys.modules
                     if m not in cls._mods_before
                     and (m == 'pcal' or m.startswith('pcal.'))]:
            del sys.modules[name]

    @classmethod
    def _reset_state(cls):
        with cls.server.LOCK:
            for k in list(cls.server.STATE):
                cls.server.STATE[k] = None

    def setUp(self):
        p = Path(self.server.DATA_FILE)
        if p.exists():
            p.unlink()
        self._reset_state()

    # ------------------------------------------------------------ HTTP 小工具
    def url(self, path):
        return 'http://127.0.0.1:%d%s' % (self.port, path)

    def get(self, path):
        try:
            with urllib.request.urlopen(self.url(path), timeout=120) as r:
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
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode('utf-8'))

    # ------------------------------------------------------------ (a) 默认为空
    def test_state_without_saved_file_has_no_sample_values(self):
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertTrue(s['ok'])
        blob = json.dumps(s['data'], ensure_ascii=False)
        for marker in SAMPLE_MARKERS:
            self.assertNotIn(marker, blob,
                             '默认当前数据里混进了示例特征值 %r：%s' % (marker, blob))
        self.assertIsNone(s['data']['temperature_C'])
        self.assertEqual(s['data']['tube'], {})
        self.assertEqual(s['data']['mohr_salt'], {})
        self.assertEqual(s['samples'], {})
        self.assertTrue(any('尚未录入' in w for w in s['warnings']), s['warnings'])

    def test_empty_and_sample_shapes(self):
        empty = self.mag.empty_data()
        self.assertTrue(self.mag.is_empty_data(empty))
        self.assertFalse(self.mag.is_empty_data(self.mag.sample_data()))
        self.assertTrue(self.mag.is_empty_data(None))
        self.assertTrue(self.mag.is_empty_data({}))
        # 只填了温度、没有任何称量读数，仍算「没有可算的数据」
        self.assertTrue(self.mag.is_empty_data({'temperature_C': 25.0,
                                                'tube': {}, 'mohr_salt': {}}))
        # 任一称量行有数字就不算空
        self.assertFalse(self.mag.is_empty_data(
            {'temperature_C': None, 'tube': {'m_zero': 8.0, 'm_field': 8.1}}))

    def test_kernel_tolerates_missing_readings(self):
        # 空数据过内核不抛异常，派生量全 None；缺除数也不 ZeroDivisionError
        res = self.mag.process_all(self.mag.empty_data())
        self.assertIsNone(res['temperature_C'])
        self.assertIsNone(res['chi_std'])
        self.assertIsNone(res['tube']['delta_m'])
        self.assertIsNone(res['mohr_salt']['m_net'])
        self.assertEqual(res['samples'], {})
        # 有样品行但没标样 → 样品原样在、计算量为 None
        res2 = self.mag.process_all({
            'temperature_C': None, 'tube': {}, 'mohr_salt': {},
            '硫酸铜': {'m_zero': 10.0, 'm_field': 10.1}})
        self.assertIn('硫酸铜', res2['samples'])
        self.assertIsNone(res2['samples']['硫酸铜']['chi_mass'])

    # ------------------------------------------------------------ (b) 空数据不崩
    def test_calc_on_empty_data_warns_without_crash(self):
        code, s = self.post_json('/api/calc', {'config': {}, 'data': None})
        self.assertEqual(code, 200)
        self.assertTrue(s['ok'])
        self.assertEqual(s['samples'], {})
        self.assertTrue(any('尚未录入' in w for w in s['warnings']), s['warnings'])

    def test_preview_on_empty_data_returns_png(self):
        for kind in ('chi_m', 'mu', 'n', 'bogus'):
            code, body = self.get('/api/preview?kind=' + kind)
            self.assertEqual(code, 200, kind)
            self.assertTrue(body.startswith(b'\x89PNG'), kind)

    # ------------------------------------------------------------ (c) 已保存优先
    def test_saved_json_is_still_loaded(self):
        with open(self.server.DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(self.mag.sample_data(), fh)
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertAlmostEqual(s['data']['tube']['m_zero'], 8.3660, places=6)
        self.assertIn('硫酸铜', s['samples'])
        self.assertFalse(any('尚未录入' in w for w in s['warnings']), s['warnings'])

    # ------------------------------------------------------------ (d) 示例端点保留
    def test_sample_endpoint_still_returns_sample(self):
        code, r = self.post_json('/api/sample', {})
        self.assertEqual(code, 200)
        self.assertTrue(r['ok'])
        self.assertAlmostEqual(r['data']['tube']['m_zero'], 8.3660, places=6)
        self.assertEqual(r['saved_path'], None)
        # /api/sample 只更新内存，不落盘；state 复位后默认仍是空
        self.assertFalse(Path(self.server.DATA_FILE).exists())
        self._reset_state()
        _code, s = self.get_json('/api/state')
        self.assertEqual(s['data']['tube'], {})

    def test_clear_endpoint_writes_empty_table(self):
        """「清空数据」：写 11 组空表、清空内存，再读 state 仍为空。"""
        with open(self.server.DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(self.mag.sample_data(), fh)
        code, r = self.post_json('/api/clear',
                                 {'config': {'data_dir': self.tmp.name}})
        self.assertEqual(code, 200)
        self.assertEqual(r['samples'], {})
        self.assertTrue(all(v is None for row in r['data']['rows']
                            for v in row['m']))
        with open(r['saved_path'], encoding='utf-8') as fh:
            saved = json.load(fh)
        self.assertEqual(len(saved['rows']), 11)
        self.assertTrue(all(v is None for row in saved['rows']
                            for v in row['m']))
        _code, s = self.get_json('/api/state')
        self.assertEqual(s['samples'], {})

    # ------------------------------------------------------------ (e) 导出友好错误
    def test_export_on_empty_data_is_friendly_error(self):
        code, r = self.post_json('/api/export', {'config': {}, 'data': None})
        self.assertEqual(code, 400)                    # 不是 500
        self.assertFalse(r['ok'])
        self.assertTrue(any(w in r['error'] for w in ('载入示例', '录入', '回读')),
                        r['error'])

    def test_export_data_on_empty_data_is_friendly_error(self):
        code, r = self.post_json('/api/export_data',
                                 {'config': {}, 'data': None, 'fmt': 'xlsx'})
        self.assertEqual(code, 400)
        self.assertFalse(r['ok'])

    # ------------------------------------------------------------ (f) 前端冒烟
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
                           capture_output=True, timeout=120)
        out = ((r.stdout or b'') + (r.stderr or b'')).decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0,
                         '空数据下前端 boot 报错：\n%s' % out)


if __name__ == '__main__':
    unittest.main()
