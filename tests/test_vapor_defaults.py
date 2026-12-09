# -*- coding: utf-8 -*-
"""蒸气压：默认**不**载入示例数据的回归测试。

背景：`server._current_data()` 原来在没有已保存数据文件时回退
`vapor.sample_data()`，于是网页一打开就把 2025 年那批示例读数当成
「当前数据」——用户没注意就一路点到导出报告，报告里全是别人的数据。
现在默认是「空壳」（与示例数据同行列规模、读数全空；行数照 2025 那批示例
铺，一个读数都不填），示例只能通过界面上的「载入示例数据」
（`GET /api/sample`）显式载入。同时空壳/占位行在服务器回显与落盘时
**不丢行**（否则「添加一行」加到第二行会被空行过滤吞掉）。

用例（对应改动要求）：
  (a) 无保存文件时 /api/state 的当前数据不含任何示例特征值；
  (b) 空数据下 /api/calc、/api/preview 不崩，且给出「待输入」类警告；
      空数据点导出 → 400 + 友好错误（不是 500，也不是半截报告）；
  (c) 存在已保存 json 时仍优先加载它（含只有一支有数据的情形）；
  (d) /api/sample 行为不变，且只是回数据、不改当前数据、不落盘；
  (e) 诊断缓存：清空表格后，上一次导入的「被排除的读数」不许挂到空表上
      （_data_key 按内容取指纹，空表 ≠ 示例）；
  (f) 空数据的 /api/state 快照喂给前端冒烟脚本，boot 正常。

注意：回归基准 `蒸气压工具/run.py --test` 与 tests/module_cases.py 都直接
调 `vapor.sample_data()`，不走服务器这条回退，因此数值逐位不变
（由 test_portable 的自检用例与 test_vapor_read 守着）。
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

TOOL = '蒸气压工具'
FIX = support.FIXTURES / '蒸气压'
# 示例数据（2025 那批）里最有辨识度的读数与拟合值：空数据的回包里
# 一个都不许出现。取值都用 JSON 序列化后的字面形式（97.6 而不是 97.60），
# 4969.648… 是水那支的 A（示例拟合结果，见 README §27.7 的基准）。
SAMPLE_MARKERS = ('81.93', '84.69', '92.82', '58.67', '80.14', '4969.648')


def _blank_rows(n):
    return [[None, None] for _ in range(n)]


# 默认空壳 = 与示例数据同行列规模、读数全空（vapor.skeleton 的口径）：
# 水 atm 1 行 + series 10 行，环己烷同构（见 SAMPLE_ROWS 的分裂结果）。
SHELL_ROWS = {'water': {'atm': 1, 'series': 10},
              'cyclo': {'atm': 1, 'series': 10}}
EMPTY_SHAPE = {k: {p: _blank_rows(n) for p, n in parts.items()}
               for k, parts in SHELL_ROWS.items()}


class VaporDefaultDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # sys.modules 快照/还原：pcal/server.py 里有 sys.path.insert(0, ROOT) +
        # `from pcal import …`，导入 server 必然把**这个工具**的 pcal 以裸包名
        # 留在 sys.modules 里，收摊时不还原就会串味到后面别的工具
        # （见 support.py 的 drop_bare_pcal 说明、test_vapor_read 同款处理）。
        cls._mods_before = set(sys.modules)
        cls.server = support.load_module(TOOL, 'server')
        cls.v = cls.server.vapor                      # server 实际用的那份
        cls.tmp = tempfile.TemporaryDirectory()
        # 数据文件指到临时目录：测试绝不碰用户真实的 data/蒸气压数据.json。
        cls._data_file_saved = cls.server.DATA_FILE
        cls.server.DATA_FILE = str(Path(cls.tmp.name) / '蒸气压数据.json')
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
        # STATE 里若留着上一条算好的 data，_current_data 就不读盘了；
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

    def post_json(self, path, payload, query=''):
        req = urllib.request.Request(
            self.url(path + query),
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode('utf-8'))

    def _import_fixture(self, name='水.csv'):
        with open(str(FIX / name), 'rb') as fh:
            b64 = __import__('base64').b64encode(fh.read()).decode('ascii')
        return self.post_json('/api/import', {'b64': b64, 'name': name},
                              query='?kind=file')

    # ------------------------------------------------------------ (a) 默认为空
    def test_state_without_saved_file_has_no_sample_values(self):
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertTrue(s['ok'])
        self.assertEqual(s['data'], EMPTY_SHAPE,
                         '默认当前数据必须是与示例同行列规模的空壳（读数全空）')
        self.assertFalse(s['has_data'])
        blob = json.dumps(s['data'], ensure_ascii=False)
        for marker in SAMPLE_MARKERS:
            self.assertNotIn(marker, blob,
                             '默认当前数据里混进了示例特征值 %r' % marker)
        whole = json.dumps(s, ensure_ascii=False)
        for marker in SAMPLE_MARKERS:
            self.assertNotIn(marker, whole,
                             '/api/state 回包里混进了示例特征值 %r' % marker)
        # 结果侧：两支都没有拟合量（前端显示「—」），也没有残留诊断
        self.assertIsNone(s['water']['fit'])
        self.assertIsNone(s['cyclo']['fit'])
        self.assertEqual(s['water']['atm'], [])
        self.assertEqual(s['cyclo']['series'], [])
        self.assertEqual(s['rejected'], [])
        self.assertEqual(s['lines'], [])
        # 警告卡：一句总账 + 内核按支给的「还没有数据」
        self.assertTrue(any('尚未录入' in w for w in s['warnings']), s['warnings'])
        self.assertTrue(any('还没有数据' in w for w in s['warnings']), s['warnings'])

    def test_current_data_falls_back_to_empty_not_sample(self):
        self.assertEqual(self.server._current_data(), EMPTY_SHAPE)
        self.assertFalse(self.server._is_sample_data(EMPTY_SHAPE),
                         '空表不能被当成示例')

    def test_normalize_non_dict_gives_empty_shape(self):
        for bad in (None, '', [], 42, 'x'):
            out = self.server._normalize_data(bad)
            self.assertEqual(out, EMPTY_SHAPE, '%r 应整理成空表' % (bad,))
            self.assertTrue(self.v.is_empty_data(out))

    def test_empty_data_shape_matches_sample_keys(self):
        """空壳与示例数据同键、同行列规模，但读数一格都没有（只借形状不借数值）。"""
        empty = self.v.empty_data()
        sample = self.v.normalize_data(self.v.sample_data())
        self.assertEqual(sorted(empty), sorted(self.v.sample_data()))
        self.assertEqual(sorted(empty['water']), sorted(sample['water']))
        for key in ('water', 'cyclo'):
            for part in ('atm', 'series'):
                self.assertEqual(len(empty[key][part]), len(sample[key][part]),
                                 '%s.%s 行数应与示例一致' % (key, part))
                for r in empty[key][part]:
                    self.assertIsNone(r[0], '空壳不许预填压强')
                    self.assertIsNone(r[1], '空壳不许预填温度')
        self.assertTrue(self.v.is_empty_data(empty))
        self.assertTrue(self.v.is_empty_data(None))
        self.assertFalse(self.v.is_empty_data(self.v.sample_data()))
        # 内核口径（keep_blank=False）只看填过数的行：空壳归零，不会制造告警
        self.assertEqual(self.v.normalize_data(empty),
                         {'water': {'atm': [], 'series': []},
                          'cyclo': {'atm': [], 'series': []}})

    def test_data_key_of_empty_differs_from_sample(self):
        """_data_key 按内容取指纹：空表与示例的键不同，诊断不会互相错挂。"""
        self.assertNotEqual(self.server._data_key(EMPTY_SHAPE),
                            self.server._data_key(self.v.sample_data()))

    # ------------------------------------------------------------ (b) 空数据不崩
    def test_calc_on_empty_data_warns_without_crash(self):
        code, s = self.post_json('/api/calc', {'config': {}, 'data': None})
        self.assertEqual(code, 200)
        self.assertTrue(s['ok'])
        self.assertEqual(s['data'], EMPTY_SHAPE)
        self.assertTrue(any('尚未录入' in w for w in s['warnings']), s['warnings'])
        self.assertTrue(any('无法拟合' in w or '还没有数据' in w
                            for w in s['warnings']), s['warnings'])
        self.assertIsNone(s['water']['fit'])
        self.assertIsNone(s['water']['atm_avg'])
        self.assertIsNone(s['water']['rel_tb'])
        # 前端表单原样提交（键在、值全空）也要能算
        code2, s2 = self.post_json('/api/calc',
                                   {'config': {}, 'data': self.v.empty_data()})
        self.assertEqual(code2, 200)
        self.assertTrue(s2['ok'])
        self.assertEqual(s2['data'], EMPTY_SHAPE)

    def test_preview_on_empty_data_returns_png(self):
        for kind in ('water_curve', 'water_fit', 'cyclo_curve', 'cyclo_fit'):
            code, body = self.get('/api/preview?kind=' + kind)
            self.assertEqual(code, 200, kind)
            self.assertTrue(body.startswith(b'\x89PNG'), kind)

    def test_export_on_empty_data_is_friendly_error(self):
        code, r = self.post_json('/api/export', {'config': {}, 'data': None})
        self.assertEqual(code, 400)                  # 不是 500
        self.assertFalse(r['ok'])
        self.assertTrue(any(w in r['error'] for w in ('载入示例', '导入', '填写')),
                        r['error'])
        # 内核层面同样拒绝（直接调 _export 的调用方也拿不到半截报告）
        with self.assertRaises(ValueError) as ctx:
            self.server._export(self.server._config_from(),
                                self.v.empty_data())
        self.assertIn('导出报告', str(ctx.exception))
        self.assertFalse(Path(self.server.DATA_FILE).exists(),
                         '导出失败不该改动数据文件')

    def test_blank_rows_are_preserved_not_dropped(self):
        """回显/落盘不丢占位行：混合「占位空行 + 半填行 + 完整行」原样保留。

        这正是「添加一行必须能连续点」的服务器侧保证：前端 readData 把
        [null, null] 发回来，若这里丢行，下一次渲染空行就消失了。"""
        payload = {'water': {'atm': [[None, None]],
                             'series': [[None, None], [None, None],
                                        [60.0, None], [60.0, 85.0]]},
                   'cyclo': {'atm': [[None, None], [101.2, None]],
                             'series': []}}
        code, s = self.post_json('/api/calc', {'config': {}, 'data': payload})
        self.assertEqual(code, 200)
        self.assertEqual(s['data']['water']['series'],
                         [[None, None], [None, None], [60.0, None],
                          [60.0, 85.0]])
        self.assertEqual(s['data']['water']['atm'], [[None, None]])
        self.assertEqual(s['data']['cyclo']['atm'], [[None, None],
                                                     [101.2, None]])
        # 水只有 1 个完整行 → 「数据点不足」（填过数的行参与判定）；
        # 环己烷一格都没有 → 「还没有数据」，占位行不许把它当成有数据。
        self.assertTrue(any('水的数据点不足' in w for w in s['warnings']),
                        s['warnings'])
        self.assertTrue(any('环己烷还没有数据' in w for w in s['warnings']),
                        s['warnings'])
        # 半填的行必须点名：被丢掉的读数不能静默消失，且按液体/表分别报告
        self.assertTrue(any('水的变压系列表有 1 行只填了' in w
                            for w in s['warnings']), s['warnings'])
        self.assertTrue(any('环己烷的大气压沸点表有 1 行只填了' in w
                            for w in s['warnings']), s['warnings'])

    def test_pure_placeholder_rows_make_no_noise(self):
        """纯空壳喂 /api/calc：除了「待输入」类提示，不许有别的噪声告警。"""
        code, s = self.post_json('/api/calc',
                                 {'config': {}, 'data': self.v.empty_data()})
        self.assertEqual(code, 200)
        self.assertFalse(any('只填了' in w for w in s['warnings']), s['warnings'])
        self.assertFalse(any('数据点不足' in w for w in s['warnings']),
                         '占位空行触发了「数据点不足」：%s' % s['warnings'])
        self.assertEqual(s['rejected'], [])

    # ------------------------------------------------------------ (c) 已保存优先
    def test_saved_json_is_still_loaded(self):
        with open(self.server.DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(self.v.sample_data(), fh)
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertTrue(s['has_data'])
        self.assertEqual(len(s['data']['water']['series']), 10)
        self.assertEqual(len(s['data']['cyclo']['series']), 10)
        self.assertAlmostEqual(s['data']['water']['series'][0][0], 50.05, places=6)
        self.assertIsNotNone(s['water']['fit'])
        self.assertFalse(any('尚未录入' in w for w in s['warnings']), s['warnings'])

    def test_saved_partial_json_is_not_padded_with_sample(self):
        """已保存文件只有一支时，另一支保持为空，**不许**用示例补齐。"""
        saved = {'water': {'atm': [], 'series': [[60.0, 85.0], [70.0, 90.0],
                                                 [80.0, 94.0]]},
                 'cyclo': {'atm': [], 'series': []}}
        with open(self.server.DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(saved, fh)
        code, s = self.get_json('/api/state')
        self.assertEqual(code, 200)
        self.assertEqual(s['data']['water']['series'], saved['water']['series'])
        self.assertEqual(s['data']['cyclo'], {'atm': [], 'series': []})
        self.assertIsNone(s['cyclo']['fit'])
        self.assertTrue(any('环己烷还没有数据' in w for w in s['warnings']),
                        s['warnings'])

    # ------------------------------------------------------------ (d) 示例端点保留
    def test_sample_endpoint_still_returns_sample(self):
        code, r = self.get_json('/api/sample')
        self.assertEqual(code, 200)
        self.assertTrue(r['ok'])
        self.assertEqual(len(r['data']['water']['series']), 10)
        self.assertAlmostEqual(r['data']['water']['series'][0][0], 50.05, places=6)
        self.assertEqual(len(r['data']['cyclo']['series']), 10)
        self.assertAlmostEqual(r['data']['cyclo']['series'][-1][1], 58.67, places=6)
        # /api/sample 只是回给你数据，不改变当前数据、不落盘
        self.assertIsNone(self.server.STATE.get('data'))
        self.assertFalse(Path(self.server.DATA_FILE).exists())
        _code, s = self.get_json('/api/state')
        self.assertEqual(s['data'], EMPTY_SHAPE)
        self.assertFalse(s['has_data'])

    def test_load_sample_then_state_shows_it(self):
        """界面上的「载入示例数据」这条路仍然能把数字填回来（前端 loadSample）。"""
        _code, r = self.get_json('/api/sample')
        code, s = self.post_json('/api/calc', {'config': {}, 'data': r['data']})
        self.assertEqual(code, 200)
        self.assertTrue(s['has_data'])
        self.assertIsNotNone(s['water']['fit'])
        self.assertAlmostEqual(s['water']['fit']['A'] / 1e3, 4.969648358730787,
                               places=6)

    # ------------------------------------------------------------ (e) 诊断缓存
    def test_cleared_table_does_not_inherit_previous_diag(self):
        """导入 → 清空 → 重算：「被排除的读数」必须跟着数据走，不能留在空表上。"""
        code, out = self._import_fixture('水.csv')
        self.assertEqual(code, 200, out)
        self.assertTrue(out['ok'], out.get('error'))
        self.assertEqual(len(out['rejected']), 4, out.get('rejected'))
        _c, s = self.post_json('/api/calc', {'config': {}, 'data': out})
        self.assertEqual(len(s['rejected']), 4)
        # 清空表格（界面上把行删干净 = 空表）再算
        _c2, s2 = self.post_json('/api/calc',
                                 {'config': {}, 'data': self.v.empty_data()})
        self.assertEqual(s2['data'], EMPTY_SHAPE)
        self.assertEqual(s2['rejected'], [],
                         '空表认领了上一次的「被排除的读数」')
        self.assertEqual(s2['lines'], [])
        _c3, s3 = self.get_json('/api/state')       # 缓存重算路径也一样
        self.assertEqual(s3['rejected'], [])
        self.assertTrue(any('尚未录入' in w for w in s3['warnings']))

    def test_first_import_replaces_sample_left_in_saved_file(self):
        """旧 data 文件里存着上一次载入的示例时，导入真实文件整份替换。"""
        with open(self.server.DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(self.v.sample_data(), fh)
        code, out = self._import_fixture('环己烷.csv')
        self.assertEqual(code, 200, out)
        self.assertTrue(out['ok'], out.get('error'))
        self.assertEqual(len(out['water']['series']), 0,
                         '示例的水不该混进真实数据')
        self.assertEqual(len(out['cyclo']['series']), 10)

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
                           capture_output=True, timeout=180)
        out = ((r.stdout or b'') + (r.stderr or b'')).decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0,
                         '空数据下前端 boot 报错：\n%s' % out)
        # 冒烟脚本会把状态栏里出现 undefined / 失败 当成错误，这里再兜一遍
        self.assertNotIn('NaN', out, out)
        self.assertNotIn('undefined', out, out)

    def test_frontend_has_empty_state_guards(self):
        """空表是首屏正常状态：渲染函数必须按「行数为 0」写过守卫。

        运行时那条靠 smoke_app（状态栏出现 undefined 就判失败），这里守住
        「以后有人改渲染函数时别把空表当成有数据」——
        数值单元格统一走 num()/pm()（null → 「—」），空表另有「待输入」文案。
        """
        src = (support.REPO_ROOT / TOOL / 'web' / 'app.js').read_text(
            encoding='utf-8')
        self.assertIn('function branchCount', src, '缺少按支读数计数的助手')
        self.assertIn('function dataIsEmpty', src, '缺少空表判定')
        self.assertIn('待输入', src, '空表时界面没有「待输入」提示')
        self.assertIn("Math.max(rows.length, 1)", src,
                      '大气压表要在空数据时留 1 行空白可填')
        # 空行必须原样收集：readBranch 里不能再出现「丢掉空行」的过滤，
        # 否则「添加一行」加到第二行就被吞（用户看到的“加行没反应”）。
        self.assertIn('function hasReading', src,
                      '缺少「这行填过数吗」判定（行数 ≠ 读数）')
        self.assertNotIn('if (cells[0] != null && cells[1] != null)', src,
                         'readBranch 又在丢弃空行了')
        self.assertNotIn(".filter((r) => r && (r[0] != null || r[1] != null))",
                         src, 'readBranch 又在过滤 atm 空行了')
        self.assertIn('series.push([cells[0], cells[1]])', src,
                      'series 应当逐行原样收集（含空行）')



if __name__ == '__main__':
    unittest.main()
