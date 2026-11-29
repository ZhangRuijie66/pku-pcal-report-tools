# -*- coding: utf-8 -*-
"""表面吸附：默认**不**载入示例数据的回归测试。

背景：server 原来在没有已保存数据文件时回退 `adsorption.sample_data()`，
打开网页就把 2025 年的示例读数当成"当前数据"——用户没注意就导出，
报告里全是别人的数据。现在默认是空结构（键齐全、读数为空），
示例只能通过界面上的「载入示例数据」（/api/sample）显式载入。

用例（对应改动要求）：
  (a) 无保存文件时 /api/state 的 data 不含任何示例特征值；
  (b) 空数据下 /api/calc、/api/preview 不崩，且给出「待输入」警告；
  (c) 存在已保存 json 时仍优先加载它；
  (d) /api/sample 仍返回示例数据；
  (e) 空数据点导出报告 → 400 + 友好错误（不是 500，不是半截报告）；
  (f) 空数据的 /api/state 快照喂给前端冒烟脚本，boot 正常、界面空白。

注意：回归基准 `表面吸附工具/run.py --test` 直接调 sample_data，
不走服务器回退，因此不受本改动影响（由 test_portable 的自检用例守着）。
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

TOOL = '表面吸附工具'
# 示例数据里最有辨识度的特征值（空数据的回包中一个都不许出现）。
SAMPLE_MARKERS = ('0.0218', '0.74', '21.8', '72.5', '71.19')


class AdsorptionDefaultDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # sys.modules 快照：server 会把裸包名 'pcal' 留在里面，收摊时还原，
        # 免得串味到后面加载别的工具的 pcal（见 support.py 说明）。
        cls._mods_before = set(sys.modules)
        cls.server = support.load_module(TOOL, 'server')
        cls.ads = cls.server.adsorption               # server 实际用的那份
        cls.tmp = tempfile.TemporaryDirectory()
        cls._data_file_saved = cls.server.DATA_FILE
        cls.server.DATA_FILE = str(Path(cls.tmp.name) / '表面吸附数据.json')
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
        # STATE 里若留着上一条用例算好的 data，_current_data 就不读盘了；
        # 每条用例都从「无保存文件」的干净状态出发（(c) 自己再写盘）。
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
        d = s['data']
        self.assertEqual(d['bubble'], [])
        self.assertEqual(d['plate'], [])
        self.assertEqual(d['water_plate'], [])
        self.assertEqual(d['zero'], {'left': [], 'right': []})
        self.assertEqual(d['water_bubble'], {'left': [], 'right': []})
        # 标量缺省（交给内核默认值），不许带示例的 71.19/0.02 等
        for key in ('temperature_bubble', 'temperature_plate', 'gamma_water',
                    'sigma_read', 'sigma_plate'):
            self.assertNotIn(key, d, '%s 应缺省而不是填示例值' % key)
        # 结果侧：拟合量全空，警告卡有「待输入」说明
        self.assertEqual(s['bubble']['rows'], [])
        self.assertEqual(s['plate']['rows'], [])
        self.assertTrue(any('尚未录入' in w for w in s['warnings']), s['warnings'])

    def test_normalize_non_dict_gives_empty_shape(self):
        for bad in (None, '', [], 42):
            out = self.server._normalize_data(bad)
            self.assertIsInstance(out, dict)
            self.assertEqual(out['bubble'], [])
            self.assertEqual(out['plate'], [])
            self.assertEqual(out['water_plate'], [])
            self.assertTrue(self.ads.is_empty_data(out))

    def test_adsorption_empty_data_shape_matches_sample_keys(self):
        empty = self.ads.empty_data()
        self.assertEqual(sorted(empty), sorted(self.ads.sample_data()))
        self.assertTrue(self.ads.is_empty_data(empty))
        self.assertFalse(self.ads.is_empty_data(self.ads.sample_data()))

    # ------------------------------------------------------------ (b) 空数据不崩
    def test_calc_on_empty_data_warns_without_crash(self):
        code, s = self.post_json('/api/calc', {'config': {}, 'data': None})
        self.assertEqual(code, 200)
        self.assertTrue(s['ok'])
        self.assertEqual(s['data']['bubble'], [])
        self.assertTrue(any('尚未录入' in w for w in s['warnings']), s['warnings'])
        # 内核自身的「无法拟合」类提醒也在（复用既有 warnings 机制）
        self.assertTrue(any('无法拟合' in w for w in s['warnings']), s['warnings'])
        self.assertIsNone(s['bubble']['gamma_inf'])   # NaN → null（合法 JSON）
        self.assertIsNone(s['plate']['q'])
        # 前端表单原样提交（键在、值全 null）也要能算
        code2, s2 = self.post_json('/api/calc', {
            'config': {}, 'data': self.ads.empty_data()})
        self.assertEqual(code2, 200)
        self.assertTrue(s2['ok'])
        self.assertTrue(any('尚未录入' in w for w in s2['warnings']))

    def test_preview_on_empty_data_returns_png(self):
        for kind in ('bubble_curve', 'bubble_fit', 'plate_curve',
                     'plate_fit', 'qc'):
            code, body = self.get('/api/preview?kind=' + kind)
            self.assertEqual(code, 200, kind)
            self.assertTrue(body.startswith(b'\x89PNG'), kind)

    def test_export_on_empty_data_is_friendly_error(self):
        code, r = self.post_json('/api/export', {'config': {}, 'data': None})
        self.assertEqual(code, 400)                 # 不是 500
        self.assertFalse(r['ok'])
        self.assertTrue(any(w in r['error'] for w in ('载入示例', '录入', '回读')),
                        r['error'])

    # ------------------------------------------------------------ (c) 已保存优先
    def test_saved_json_is_still_loaded(self):
        with open(self.server.DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(self.ads.sample_data(), fh)
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertEqual(len(s['data']['bubble']), 8)
        self.assertEqual(len(s['data']['plate']), 8)
        self.assertAlmostEqual(s['data']['water_plate'][0], 72.50, places=6)
        self.assertFalse(any('尚未录入' in w for w in s['warnings']), s['warnings'])

    def test_saved_json_wins_over_state_after_reset(self):
        marker = {'bubble': [], 'plate': [{'c': 0.5, 'gamma': [40.0, 40.1, 40.2],
                                          'fit': True}], 'water_plate': [72.0]}
        with open(self.server.DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(marker, fh)
        data = self.server._current_data()
        self.assertEqual(len(data['plate']), 1)
        self.assertEqual(data['plate'][0]['c'], 0.5)
        self.assertFalse(self.ads.is_empty_data(data))

    # ------------------------------------------------------------ (d) 示例端点保留
    def test_sample_endpoint_still_returns_sample(self):
        code, r = self.get_json('/api/sample')
        self.assertEqual(code, 200)
        self.assertTrue(r['ok'])
        self.assertEqual(len(r['data']['bubble']), 8)
        self.assertAlmostEqual(r['data']['zero']['left'][0], 21.80, places=6)
        self.assertEqual(r['config'], {'zero_correction': False})
        # /api/sample 只是回给你数据，不改变当前数据/落盘
        self.assertEqual(self.server.STATE.get('data'), None)
        self.assertFalse(Path(self.server.DATA_FILE).exists())
        code2, s2 = self.get_json('/api/state')
        self.assertEqual(s2['data']['bubble'], [])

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
