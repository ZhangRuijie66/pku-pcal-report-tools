# -*- coding: utf-8 -*-
"""化学动力学：打开网页**不再**默认载入内置示例数据。

背景（用户 2026-11-28 要求）：``server._current_data()`` 在没有存档时回退
``kinetics.sample_data()``，于是双击打开就看到 2025 年别人的 5 组读数——
表格、图、报告里全是示例数字，界面上没有任何地方说明这不是你的数据。
现在默认是**空结构**（键齐全、读数为空），示例数据只能通过
「载入示例数据」（GET /api/sample）或导入文件 / 手工输入进来。

判据（SKILL §27：算不了时要**明确表示**，不能蒙一个看起来正常的数）：

  · 「空」必须是明确的空——既不能回退成示例，也不能用 0 冒充读数；
    空数据的键必须与 ``_normalize_data`` 的输出同键（来回传不丢键）；
  · 空数据下 /api/state、/api/calc、/api/preview 一律正常回包并给出
    「待输入」告警；导出报告回一条可读错误（400）而不是半份假报告；
  · 有存档时**存档优先**；/api/sample 的数值逐字不变；
  · 前端 app.js 在空数据下能 boot（``smoke_app.js`` 真跑，挡的就是
    2026-11-14 那种「语法合法、一加载就整页初始化失败」）。

``pcal/analysis.py`` 里 ``Analysis(data=None)`` 仍回退示例数据——那是
``run.py --test`` 的回归基准，**故意保留**，见 test_analysis_default_keeps_sample。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support                                        # noqa: E402

TOOL = '化学动力学工具'

#: 2025 示例数据的回归基准（``run.py --test`` 打印的那批数，逐位钉住）。
BASELINE_K1 = {'2M': 3.1656675409373375e-04, '3M': 7.435429870092757e-04,
               '4M': 1.1011552744810064e-03, '5M': 1.463675746408441e-03,
               '6M': 2.260454314577324e-03}
BASELINE_N = 1.9342951649468723


class KineticsDefaultsTests(unittest.TestCase):
    """真的起一个 HTTP 服务（127.0.0.1:0，端口由内核分配）打各端点。"""

    @classmethod
    def setUpClass(cls):
        # ⚠ 每个工具的 server.py 都有 ``sys.path.insert(0, ROOT)`` +
        # ``from pcal import …``，会把本工具的 pcal 以**裸包名**留在
        # sys.modules 里，后面别的工具再 ``from pcal import xxx`` 就串味
        # （2026-11-09 电化学、2026-11-25 蒸气压都踩过）。
        # 导入前拍快照、tearDownClass 还原，见 support.drop_bare_pcal。
        cls._mods_before = set(sys.modules)
        cls.srv = support.load_module(TOOL, 'server')
        cls.ana = support.load_module(TOOL, 'analysis')
        # 用 server 自己那份 kinetics：一个解释器里可能有两份 pcal 副本，
        # 断言必须落在被测代码真正调用的那个模块对象上。
        cls.kin = cls.srv.kinetics
        from http.server import ThreadingHTTPServer
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), cls.srv.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        for name in [m for m in sys.modules if m not in cls._mods_before]:
            if name == 'pcal' or name.startswith('pcal.'):
                del sys.modules[name]

    # ------------------------------------------------------------ 隔离
    def setUp(self):
        """数据文件指到 TemporaryDirectory，并清空进程级 STATE。

        ``STATE`` / ``DATA_FILE`` / ``OUT_DIR`` 是模块级全局：不隔离的话，
        上一个用例（或本机真实的 data/化学动力学数据.json）就决定了返回值，
        换台机器结果还不一样。
        """
        self.tmp = tempfile.TemporaryDirectory(prefix='pcal_defaults_')
        self.data_file = os.path.join(self.tmp.name, '化学动力学数据.json')
        self._state_before = dict(self.srv.STATE)
        self._file_before = self.srv.DATA_FILE
        self._outdir_before = self.srv.OUT_DIR
        self.srv.DATA_FILE = self.data_file
        self.srv.OUT_DIR = os.path.join(self.tmp.name, '报告输出')
        self._clear_state()

    def tearDown(self):
        self.srv.DATA_FILE = self._file_before
        self.srv.OUT_DIR = self._outdir_before
        self.srv.STATE.clear()
        self.srv.STATE.update(self._state_before)
        self.tmp.cleanup()

    def _clear_state(self):
        """模拟「重新打开网页」：内存态清空，只剩磁盘上的存档。"""
        for key in ('analysis', 'config', 'data', 'key'):
            self.srv.STATE[key] = None

    # ------------------------------------------------------------ HTTP 工具
    def _req(self, method, path, payload=None):
        url = 'http://127.0.0.1:%d%s' % (self.port, path)
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        req = urllib.request.Request(url, data=body, method=method,
                                     headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def _json(self, method, path, payload=None):
        code, raw = self._req(method, path, payload)
        try:
            return code, json.loads(raw.decode('utf-8'))
        except ValueError:
            self.fail('%s %s → HTTP %d，回包不是合法 JSON：%r'
                      % (method, path, code, raw[:200]))

    def _cfg(self, **kw):
        cfg = self.srv.default_config()
        cfg.update(kw)
        return cfg

    def _calc_payload(self, data):
        return {'config': self._cfg(order_group='4M'), 'data': data}

    # ------------------------------------------------------------ 空结构本身
    def test_empty_data_shape_matches_normalize_output(self):
        """空数据与 normalize 的输出**同键**：来回传一次不会多出/丢失键。"""
        empty = self.kin.empty_data()
        self.assertEqual(set(empty), set(self.srv._normalize_data(None)))
        self.assertEqual(set(empty), set(self.srv._normalize_data({})))
        self.assertEqual(set(empty), set(self.kin.DATA_KEYS))
        # 键的集合就是内核真的会读的那些（外加 groups/calibration 的骨架）
        self.assertEqual(set(self.kin.sample_data()) - set(empty), set())
        # 读数为空，且不用 0 冒充真实测量
        self.assertEqual(empty['calibration'], [])
        self.assertEqual(empty['calibration_exclude'], [])
        self.assertEqual(empty['groups'], [])
        for key in ('temperature_c', 'sucrose_stock', 'alpha_inf_measured',
                    'alpha_inf_sd'):
            self.assertIsNone(empty[key], '%s 必须是 None，不能是 0' % key)
        self.assertEqual(empty['alpha_inf_n'], 1)
        # 每次调用给新对象，改一份不会串到下一份
        empty['groups'].append({'label': 'X'})
        self.assertEqual(self.kin.empty_data()['groups'], [])

    def test_normalize_non_dict_is_empty_not_sample(self):
        """坏存档 / 请求没带 data → 空结构，绝不回退示例数据（旧行为）。"""
        for bad in (None, [], 'x', 0, object()):
            out = self.srv._normalize_data(bad)
            self.assertEqual(out['groups'], [], '输入 %r 不该回退示例' % (bad,))
            self.assertEqual(out['calibration'], [])
            self.assertIsNone(out['temperature_c'])
            self.assertNotIn('6M', [g.get('label') for g in out['groups']])

    def test_current_data_without_file_is_empty(self):
        self.assertFalse(os.path.exists(self.data_file))
        cur = self.srv._current_data()
        self.assertEqual(cur['groups'], [])
        self.assertEqual(cur['calibration'], [])
        # 半截 JSON 同样只能是空，不能是示例
        with open(self.data_file, 'w', encoding='utf-8') as fh:
            fh.write('{"groups": [')
        self.assertEqual(self.srv._current_data()['groups'], [])

    def test_analysis_default_keeps_sample(self):
        """``run.py --test`` 的基准依赖 ``Analysis(data=None)`` → 示例，保留。"""
        an = self.ana.Analysis(self._cfg()).run()
        self.assertEqual([g['label'] for g in an.result['groups']],
                         sorted(BASELINE_K1))
        self.assertAlmostEqual(an.result['rate_law']['n'], BASELINE_N,
                               places=12)

    # ------------------------------------------------------------ (a) 首页是空的
    def test_api_state_without_saved_file_has_no_sample_values(self):
        code, body = self._json('GET', '/api/state')
        self.assertEqual(code, 200, body.get('error'))
        self.assertTrue(body['ok'])
        sample = self.kin.sample_data()
        # 数据段是空的
        self.assertEqual(body['data']['groups'], [])
        self.assertEqual(body['data']['calibration'], [])
        self.assertEqual(set(body['data']), set(self.kin.DATA_KEYS))
        # 计算段没有任何示例特征值
        self.assertEqual(body['groups'], [])
        self.assertEqual(body['calibration']['points'], [])
        self.assertEqual(body['calibration']['n'], 0)
        self.assertIsNone(body['calibration']['fit'])
        self.assertIsNone(body['rate_law'])
        self.assertIsNone(body['order'])
        self.assertIsNone(body['loglog'])
        self.assertIsNone(body['alpha_inf']['measured'])
        self.assertIsNone(body['alpha_inf']['used'])
        self.assertIsNone(body['alpha0'])       # 没有标定点 → α₀ 算不出来
        self.assertIsNone(body['c0'])           # 没有蔗糖浓度 → c₀ 算不出来
        # 换算系数来自 config，与数据无关，空数据时照常给出
        self.assertAlmostEqual(body['acid_ratio'], 0.5)
        self.assertEqual(body['group_labels'], [])
        self.assertEqual(body['acid_derived'], [])
        for label in [g['label'] for g in sample['groups']]:
            self.assertNotIn(label, body['group_labels'])
        self.assertNotIn(sample['alpha_inf_measured'],
                         [body['alpha_inf']['measured']])
        # 并且明确告诉用户「待输入」
        self.assertTrue(any('待输入' in w for w in body['warnings']),
                        '空数据必须给出「待输入」告警，实际：%s'
                        % body['warnings'])

    def test_api_calc_with_empty_data_warns_and_does_not_crash(self):
        for payload in (self._calc_payload(self.kin.empty_data()),
                        self._calc_payload(None),          # 没带 data
                        {'config': self._cfg()}):          # 整个 data 段缺失
            code, body = self._json('POST', '/api/calc', payload)
            self.assertEqual(code, 200, body.get('error'))
            self.assertTrue(body['ok'])
            self.assertEqual(body['groups'], [])
            self.assertIsNone(body['rate_law'])
            self.assertTrue(any('待输入' in w for w in body['warnings']),
                            payload)

    def test_api_calc_json_is_legal_and_finite(self):
        """回包必须能被标准 JSON 解析器读回（一个裸 NaN 就能让整页打不开）。"""
        code, raw = self._req('POST', '/api/calc',
                              self._calc_payload(self.kin.empty_data()))
        self.assertEqual(code, 200)
        self.assertNotIn(b'NaN', raw)
        self.assertNotIn(b'Infinity', raw)
        json.loads(raw.decode('utf-8'))       # 含裸 NaN/Infinity 会在这里抛

    def test_api_preview_kinds_on_empty_data(self):
        for kind in ('calibration', 'alpha_t', 'order', 'first_order',
                     'rate_law', 'loglog'):
            code, raw = self._req('GET', '/api/preview?kind=' + kind)
            self.assertEqual(code, 200, 'kind=%s → HTTP %d' % (kind, code))
            self.assertTrue(raw[:8].startswith(b'\x89PNG'),
                            'kind=%s 回的不是 PNG：%r' % (kind, raw[:40]))

    def test_api_export_empty_data_gives_friendly_error(self):
        """没有读数就导出 → 可读错误（400），不是 500、也不是半份示例报告。"""
        # _is_blank 的判据：有标定行或有任何 t–α 点就不算空
        self.assertTrue(self.srv._is_blank(self.kin.empty_data()))
        self.assertTrue(self.srv._is_blank(
            {'calibration': [], 'groups': [{'label': 'A', 'data': []}]}))
        self.assertTrue(self.srv._is_blank('不是 dict'))     # 请求体写错也不能抛
        self.assertFalse(self.srv._is_blank(
            {'calibration': [{'c': 0.01, 'alpha': 1.5}]}))
        self.assertFalse(self.srv._is_blank(
            {'groups': [{'label': 'A', 'data': [[60, 1.2]]}]}))
        code, body = self._json('POST', '/api/export',
                                self._calc_payload(self.kin.empty_data()))
        self.assertEqual(code, 400, body)
        self.assertFalse(body['ok'])
        self.assertIn('没有可导出的实验数据', body['error'])
        self.assertIn('示例', body['error'], '要告诉用户接下来怎么办')
        self.assertNotIn('trace', body)       # traceback 只在本机调试时附带
        # data 写成非法类型 → 同样是可读的「没数据」，而不是 AttributeError
        code2, body2 = self._json('POST', '/api/export',
                                  self._calc_payload('不是 dict'))
        self.assertEqual(code2, 400, body2)
        self.assertIn('没有可导出的实验数据', body2['error'])
        self.assertFalse(os.path.exists(self.srv.OUT_DIR),
                         '拒绝导出时不该先把输出目录建出来')
        self.assertFalse(os.path.exists(os.path.join(
            os.path.dirname(self.data_file), 'figures')))
        with self.assertRaises(self.srv.ReportDataMissing):
            self.srv._export(self._cfg(), self.kin.empty_data())
        # data=None（走 _current_data）同样被拦住
        with self.assertRaises(self.srv.ReportDataMissing):
            self.srv._export(self._cfg(), None)

    def test_api_export_still_works_with_readings(self):
        """新拦截只针对「一条读数都没有」，正常数据必须照常出报告。"""
        data = self.kin.sample_data()
        data['groups'] = data['groups'][:2]
        cfg = self._cfg(student_name='测', student_id='1',
                        order_group=data['groups'][-1]['label'])
        r = self.srv._export(cfg, data)
        self.assertTrue(r['ok'])
        self.assertTrue(os.path.isfile(r['path']))
        self.assertTrue(r['path'].endswith('.docx'))

    # ------------------------------------------------------------ (d) 示例端点
    def test_api_sample_unchanged(self):
        """GET /api/sample 保留且数值逐字不变（「载入示例数据」靠它）。"""
        code, body = self._json('GET', '/api/sample')
        self.assertEqual(code, 200)
        self.assertTrue(body['ok'])
        self.assertEqual(body['data'], self.kin.sample_data())
        d = body['data']
        self.assertEqual([g['label'] for g in d['groups']],
                         ['6M', '5M', '4M', '3M', '2M'])
        self.assertEqual(len(d['calibration']), 8)
        self.assertAlmostEqual(d['temperature_c'], 30.0)
        self.assertAlmostEqual(d['sucrose_stock'], 0.050)
        self.assertAlmostEqual(d['alpha_inf_measured'], -1.10)
        self.assertEqual(d['groups'][0]['data'][0], [131.879, 2.27748])
        # 取示例不会顺手把示例写进当前数据（/api/state 之后仍是空的）
        code2, after = self._json('GET', '/api/state')
        self.assertEqual(code2, 200)
        self.assertEqual(after['data']['groups'], [])
        self.assertFalse(os.path.exists(self.data_file),
                         '/api/sample 不该写存档')

    def test_load_sample_then_numbers_come_back(self):
        """空 → 载入示例 → 计算：k₁ 回到回归基准的那几个数。"""
        sample = self._json('GET', '/api/sample')[1]['data']
        code, body = self._json('POST', '/api/calc', self._calc_payload(sample))
        self.assertEqual(code, 200, body.get('error'))
        by_label = {g['label']: g for g in body['groups']}
        self.assertEqual(sorted(by_label), sorted(BASELINE_K1))
        for label, ref in BASELINE_K1.items():
            self.assertAlmostEqual(by_label[label]['k1'], ref, places=15,
                                   msg='%s 的 k₁ 与基准不符' % label)
        self.assertAlmostEqual(body['rate_law']['n'], BASELINE_N, places=12)
        self.assertFalse(any('待输入' in w for w in body['warnings']),
                         body['warnings'])

    # ------------------------------------------------------------ (c) 存档优先
    def test_saved_json_wins_over_empty(self):
        """/api/data 存过之后，重开（清内存态）仍以存档为准，且不再「待输入」。"""
        saved = self.kin.empty_data()
        saved['temperature_c'] = 25.0
        saved['sucrose_stock'] = 0.1
        saved['alpha_inf_measured'] = -4.41
        saved['calibration'] = [{'c': 0.01, 'alpha': 1.5},
                                {'c': 0.05, 'alpha': 6.7}]
        saved['groups'] = [{'label': 'X1', 'acid_nominal': 2.0,
                            'acid_true': 1.0, 'alpha_inf': None,
                            'exclude': [],
                            'data': [[60, 6.0], [180, 4.0], [300, 2.6],
                                     [420, 1.7]]}]
        code, body = self._json('POST', '/api/data', {'data': saved})
        self.assertEqual(code, 200, body.get('error'))
        self.assertTrue(os.path.exists(self.data_file))
        self._clear_state()                   # 模拟重新打开网页
        code, state = self._json('GET', '/api/state')
        self.assertEqual(code, 200, state.get('error'))
        self.assertAlmostEqual(state['data']['temperature_c'], 25.0)
        self.assertEqual(len(state['data']['calibration']), 2)
        self.assertEqual([g['label'] for g in state['data']['groups']], ['X1'])
        self.assertEqual(state['temperature'], 25.0)
        self.assertEqual([g['label'] for g in state['groups']], ['X1'])
        self.assertTrue(state['calibration']['fit'])
        self.assertFalse(any('待输入' in w for w in state['warnings']),
                         '有存档就不该再说「待输入」：%s' % state['warnings'])
        # k₁ 由**存档回读**的那 4 个点算出来（钉的是「存进去再读回来数字不变」
        # 这条链路，不是内核数值基准）
        self.assertAlmostEqual(state['groups'][0]['k1'], 0.001483836751057065,
                               places=12)
        self.assertEqual(state['groups'][0]['n'], 4)

    def test_saved_group_without_points_is_reported_blank(self):
        """存档里只有分组、一条 t–α 都没有 → 照实报空，绝不回填示例。"""
        saved = dict(self.kin.empty_data(),
                     groups=[{'label': 'X1', 'acid_nominal': None,
                              'acid_true': None, 'alpha_inf': None,
                              'exclude': [], 'data': []}])
        self.srv.save_data(self.data_file, saved)
        self._clear_state()
        code, state = self._json('GET', '/api/state')
        self.assertEqual(code, 200, state.get('error'))
        labels = [g['label'] for g in state['data']['groups']]
        self.assertEqual(labels, ['X1'])
        self.assertNotIn('4M', labels)
        self.assertTrue(any('待输入' in w for w in state['warnings']),
                        state['warnings'])

    # ------------------------------------------------------------ 前端
    def test_app_boots_on_empty_state(self):
        """真跑 web/app.js：空数据下 boot 正常，且不渲染出 undefined/NaN。

        用**真实**的 /api/state 响应当夹具（而不是手写假数据）：字段对不上
        时报的是假数据的错，会淹没真正的前端 bug。
        """
        import shutil
        import subprocess

        node = shutil.which('node')
        self.assertIsNotNone(node, '这台机器上应有 node（test_portable 同一条判据）')
        harness = support.REPO_ROOT / 'tests' / 'smoke_app.js'
        self.assertTrue(harness.is_file(), '缺少 tests/smoke_app.js')
        state = self._json('GET', '/api/state')[1]
        self.assertTrue(any('待输入' in w for w in state['warnings']))
        sf = os.path.join(self.tmp.name, 'empty_state.json')
        with open(sf, 'w', encoding='utf-8') as fh:
            json.dump(state, fh, ensure_ascii=False)
        r = subprocess.run(
            [node, str(harness),
             str(support.REPO_ROOT / TOOL / 'web' / 'app.js'), sf,
             '--dump-groups'],
            capture_output=True, timeout=180)
        out = ((r.stdout or b'') + (r.stderr or b'')).decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0,
                         '空数据下前端冒烟失败（页面会卡在「初始化失败」）：\n%s'
                         % out[-1500:])
        self.assertIn('GROUPS_HTML_BEGIN', out)
        html = out.split('GROUPS_HTML_BEGIN', 1)[1].split('GROUPS_HTML_END', 1)[0]
        self.assertIn('还没有分组', html, '空数据要说明「还没有分组」')
        for bad in ('undefined', 'NaN', 'null', '[object Object]'):
            self.assertNotIn(bad, html, '分组卡片里漏出了 %r' % bad)
        # 空态分支在源码里（渲染函数遇到 0 条不能只剩光秃秃的表头）
        src = (support.REPO_ROOT / TOOL / 'web' / 'app.js').read_text(
            encoding='utf-8')
        self.assertIn('待输入', src, 'app.js 需要有「待输入」空态提示')
        self.assertIn('function milli(', src,
                      'k₁ 换算成 10⁻³ 前必须先判空（null*1e3===0 会印成 0.000）')

    def test_kernel_blank_warning_does_not_touch_sample_numbers(self):
        """新增的「待输入」告警只在真没读数时出现，示例数据的告警数不变。"""
        an = self.kin.analyze(self.kin.sample_data(), self._cfg())
        self.assertEqual(an['warnings'], [], '示例数据不该多出告警：%s'
                         % an['warnings'])
        self.assertEqual(self.kin.analyze({'groups': [{'label': 'A',
                                                      'data': []}]},
                                         self._cfg())['warnings'][0][:3],
                         '待输入')


if __name__ == '__main__':
    unittest.main()
