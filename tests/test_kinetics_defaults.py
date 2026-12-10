# -*- coding: utf-8 -*-
"""化学动力学：打开网页**不再**默认载入内置示例数据，而是铺示例同规模空壳。

背景（用户 2026-11-28 / 11-29 两条要求）：

  · ``server._current_data()`` 不能回退 ``kinetics.sample_data()``——双击打开
    就看到 2025 年别人的 5 组读数，表格、图、报告里全是示例数字；
  · 但表格也不许是 0 行：默认要按**示例数据的行列规模铺空行**（5 组 ×
    16/17/18/15/12 个 t–α 空格、8 行标定），只借形状、不借数值。
    「+ 添加一行 / 添加一组」在已有空行时也必须继续一次多一行——
    任何 readData / _normalize_data 都不许吞掉空行。

判据（SKILL §27：算不了时要**明确表示**，不能蒙一个看起来正常的数）：

  · 「空」必须是明确的空——读数一律 None（不用 0 冒充），且响应里
    不出现示例特征值；空壳的键必须与 ``_normalize_data`` 输出同键同形
    （来回传形状不变）；
  · 空壳下 /api/state、/api/calc、/api/preview 一律正常回包并给出
    「待输入」告警；导出报告回一条可读错误（400）而不是半份假报告；
    「填没填」按**填过数的行**判断，不是按行数；
  · 有存档时**存档优先**；/api/sample 的数值逐字不变；
    ``run.py --test`` 与 ``Analysis(data=None)`` 继续直接用示例数据（钉值）；
  · 前端 app.js 在空壳下能 boot（``smoke_app.js`` 真跑，挡的就是
    2026-11-14 那种「语法合法、一加载就整页初始化失败」）。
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

#: 2025 示例数据的行列规模——空壳必须与之同形（只借形状，不借数值）。
SAMPLE_CAL_ROWS = 8
SAMPLE_GROUP_POINTS = [16, 17, 18, 15, 12]

#: 响应里绝不该出现的示例特征值（温度 30.0 与换算系数 0.5 除外：
#: 前者是 analyze 的默认口径、后者来自 config，都与读数无关）。
SAMPLE_SIGNATURES = ('6M', '5M', '4M', '3M', '2M', '3.015', '2.27748',
                     '131.879', '6.88', '16.25', '1.530')
#: 渲染 HTML 的探针只查数值特征——「编号（如 4M）」是界面固定提示文字，
#: 不是数据泄漏。
SAMPLE_VALUE_SIGNATURES = ('3.015', '2.27748', '131.879', '6.88', '16.25',
                           '1.530')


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
        """空壳与 normalize 的输出**同键同形**：来回传一次形状不变。

        行数/组数/每组点数与示例一致（2026-11-29 要求默认铺合理行数），
        但读数一律 None（不许带示例数值，也不许用 0 冒充）。
        """
        empty = self.kin.empty_data()
        sample = self.kin.sample_data()
        norm = self.srv._normalize_data(None)
        self.assertEqual(set(empty), set(norm))
        self.assertEqual(set(empty), set(self.srv._normalize_data({})))
        self.assertEqual(set(empty), set(self.kin.DATA_KEYS))
        # 键的集合就是内核真的会读的那些（外加 groups/calibration 的骨架）
        self.assertEqual(set(sample) - set(empty), set())
        # 规模与示例一致：8 行标定、5 组 × 16/17/18/15/12 个空格
        self.assertEqual(len(empty['calibration']), SAMPLE_CAL_ROWS)
        self.assertEqual([len(g['data']) for g in empty['groups']],
                         SAMPLE_GROUP_POINTS)
        # 标定行补齐 normalize 的键，读数为 None
        for p in empty['calibration']:
            self.assertEqual(set(p), {'c', 'alpha', 'n', 'sd'})
            self.assertIsNone(p['c'], '占位行 c 必须是 None，不能是 0')
            self.assertIsNone(p['alpha'])
            self.assertIsNone(p['sd'])
            self.assertEqual(p['n'], 1)
        self.assertEqual(empty['calibration_exclude'], [])
        for g in empty['groups']:
            self.assertEqual(set(g), {'label', 'acid_nominal', 'acid_true',
                                      'alpha_inf', 'exclude', 'data'})
            self.assertEqual(g['label'], '', '占位组不许预填编号')
            self.assertEqual(g['exclude'], [])
            self.assertIsNone(g['acid_nominal'])
            self.assertIsNone(g['acid_true'])
            self.assertIsNone(g['alpha_inf'])
            for t, a in g['data']:
                self.assertIsNone(t)
                self.assertIsNone(a)
        for key in ('temperature_c', 'sucrose_stock', 'alpha_inf_measured',
                    'alpha_inf_sd'):
            self.assertIsNone(empty[key], '%s 必须是 None，不能是 0' % key)
        self.assertEqual(empty['alpha_inf_n'], 1)
        # normalize 幂等：空壳再规整一次不丢行、不折形
        self.assertEqual(norm['calibration'], empty['calibration'])
        self.assertEqual(norm['groups'], empty['groups'])
        # 与示例同规模但不含任何示例数值
        self.assertEqual(len(sample['groups']), len(empty['groups']))
        blob = json.dumps(empty, ensure_ascii=False)
        for probe in SAMPLE_SIGNATURES:
            self.assertNotIn(probe, blob, '空壳里漏出了示例值 %r' % probe)
        # 每次调用给新对象，改一份不会串到下一份
        empty['groups'].append({'label': 'X'})
        empty['calibration'][0]['c'] = 9.9
        fresh = self.kin.empty_data()
        self.assertEqual(len(fresh['groups']), len(sample['groups']))
        self.assertIsNone(fresh['calibration'][0]['c'])

    def test_skeleton_only_borrows_shape_not_values(self):
        """skeleton：数值→None、字符串→''、列表等长；下标清单在 empty_data 清空。"""
        src = {'a': 1.5, 's': 'x', 'l': [[1, 2], [3, 4]], 'd': {'n': 3},
               'b': True}
        out = self.kin.skeleton(src)
        self.assertEqual(out, {'a': None, 's': '', 'l': [[None, None],
                                                          [None, None]],
                               'd': {'n': None}, 'b': True})
        # 传入自定义模板也同形
        custom = self.kin.skeleton(self.kin.sample_data())
        self.assertEqual([len(g['data']) for g in custom['groups']],
                         SAMPLE_GROUP_POINTS)
        self.assertEqual(custom['calibration_exclude'], [None])  # empty_data 里才清掉
        self.assertEqual(custom['groups'][4]['exclude'], [None])

    def test_normalize_non_dict_is_empty_not_sample(self):
        """坏存档 / 请求没带 data → 空壳（示例同规模、读数全 None），绝不回退示例。"""
        for bad in (None, [], 'x', 0, object()):
            out = self.srv._normalize_data(bad)
            self.assertEqual([len(g['data']) for g in out['groups']],
                             SAMPLE_GROUP_POINTS,
                             '输入 %r 应铺示例同规模空行' % (bad,))
            self.assertTrue(all(not self.kin.group_filled(g)
                                for g in out['groups']),
                            '空壳组不许有填过的读数')
            self.assertTrue(all(not self.kin.cal_row_filled(p)
                                for p in out['calibration']))
            self.assertNotIn('6M', [g.get('label') for g in out['groups']])
            self.assertIsNone(out['temperature_c'])

    def test_normalize_keeps_blank_rows_and_groups(self):
        """空行/空组过一遍 normalize 不丢——「添加一行被吞」的后端病根。"""
        data = self.kin.empty_data()
        data['groups'].append({'label': '新组', 'acid_nominal': None,
                               'acid_true': None, 'alpha_inf': None,
                               'exclude': [], 'data': []})
        data['calibration'].append({'c': None, 'alpha': None})
        out = self.srv._normalize_data(data)
        self.assertEqual(len(out['groups']), len(data['groups']),
                         'normalize 丢掉了空组')
        self.assertEqual(len(out['calibration']), len(data['calibration']),
                         'normalize 丢掉了空标定点行')
        self.assertEqual(out['groups'][-1]['label'], '新组')
        self.assertEqual(out['groups'][-1]['data'], [])
        self.assertIsNone(out['calibration'][-1]['c'])
        # 半填的点也保留空位（t 有 α 无）
        g = out['groups'][-1]
        g['data'] = [[60, None], [None, 1.2]]
        again = self.srv._normalize_data(out)
        self.assertEqual(again['groups'][-1]['data'],
                         [[60, None], [None, 1.2]])

    def test_current_data_without_file_is_empty_shell(self):
        """无存档时：行数与示例一致、读数全 None、不含示例特征值。"""
        self.assertFalse(os.path.exists(self.data_file))
        cur = self.srv._current_data()
        sample = self.kin.sample_data()
        self.assertEqual([len(g['data']) for g in cur['groups']],
                         [len(g['data']) for g in sample['groups']])
        self.assertTrue(all(not self.kin.group_filled(g) for g in cur['groups']))
        self.assertTrue(all(not self.kin.cal_row_filled(p)
                            for p in cur['calibration']))
        blob = json.dumps(cur, ensure_ascii=False)
        for probe in SAMPLE_SIGNATURES:
            self.assertNotIn(probe, blob)
        # 半截 JSON 同样只能是空壳，不能是示例
        with open(self.data_file, 'w', encoding='utf-8') as fh:
            fh.write('{"groups": [')
        cur2 = self.srv._current_data()
        self.assertTrue(all(not self.kin.group_filled(g) for g in cur2['groups']))
        self.assertTrue(all(g['label'] == '' for g in cur2['groups']))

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
        # 数据段是空壳：行数/点数与示例一致，读数全 None
        self.assertEqual(set(body['data']), set(self.kin.DATA_KEYS))
        self.assertEqual([len(g['data']) for g in body['data']['groups']],
                         SAMPLE_GROUP_POINTS)
        self.assertEqual(len(body['data']['calibration']), SAMPLE_CAL_ROWS)
        self.assertTrue(all(g['label'] == '' for g in body['data']['groups']))
        self.assertTrue(all(not self.kin.group_filled(g)
                            for g in body['data']['groups']))
        self.assertTrue(all(not self.kin.cal_row_filled(p)
                            for p in body['data']['calibration']))
        # 响应里不出现示例特征值（config 段除外：order_group 默认就叫 '4M'）
        for seg in (body['data'], body['groups'], body['calibration'],
                    body['alpha_inf']):
            blob = json.dumps(seg, ensure_ascii=False, default=str)
            for probe in SAMPLE_SIGNATURES:
                self.assertNotIn(probe, blob, '段里漏出示例值 %r' % probe)
        # 计算段没有任何示例结果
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
        # 并且明确告诉用户「待输入」——空壳有行但没读数，不能骗它「有数据」
        self.assertTrue(any('待输入' in w for w in body['warnings']),
                        '空数据必须给出「待输入」告警，实际：%s'
                        % body['warnings'])
        # 空壳也不该刷**逐组**噪声（「X：有效数据点只有 0 个」这类）。
        # 整体性的「数据不足/标定点少于 2 个」是实话，允许保留。
        noisy = [w for w in body['warnings']
                 if '有效数据点只有' in w or '检查 α−α∞' in w]
        self.assertEqual(noisy, [], '空壳刷了逐组噪声：%s' % body['warnings'])

    def test_api_calc_with_empty_data_warns_and_does_not_crash(self):
        for payload in (self._calc_payload(self.kin.empty_data()),
                        self._calc_payload(None),          # 没带 data
                        {'config': self._cfg()}):          # 整个 data 段缺失
            code, body = self._json('POST', '/api/calc', payload)
            self.assertEqual(code, 200, body.get('error'))
            self.assertTrue(body['ok'])
            self.assertEqual(body['groups'], [])
            # 回传的 data 是示例同规模空壳（不丢行），读数全 None
            self.assertEqual([len(g['data']) for g in body['data']['groups']],
                             SAMPLE_GROUP_POINTS)
            self.assertTrue(all(not self.kin.group_filled(g)
                                for g in body['data']['groups']))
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
        """没有填过数就导出 → 可读错误（400），不是 500、也不是半份示例报告。

        ⚠ 判据是「填没填」而不是「有没有行」：空壳有 8 行标定、5 组空格，
        按行数判断会放行一份满屏「—」的假报告。
        """
        self.assertTrue(self.srv._is_blank(self.kin.empty_data()))
        self.assertTrue(self.srv._is_blank(self.srv._normalize_data(None)))
        self.assertTrue(self.srv._is_blank(
            {'calibration': [], 'groups': [{'label': 'A', 'data': []}]}))
        self.assertTrue(self.srv._is_blank('不是 dict'))     # 请求体写错也不能抛
        self.assertTrue(self.srv._is_blank(          # 空壳行没填数，仍算空
            {'calibration': [{'c': None, 'alpha': None, 'n': 1, 'sd': None}],
             'groups': [{'label': 'A', 'data': [[None, None], [None, None]]}]}))
        self.assertTrue(self.srv._is_blank(          # 半填（只有 t）也不算读数
            {'groups': [{'label': 'A', 'data': [[60, None]]}]}))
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
                        group='3', group_no='8', date='2026/12/01',
                        room_temp=22.0, pressure=101.3,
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
        # 取示例不会顺手把示例写进当前数据（/api/state 之后仍是空壳）
        code2, after = self._json('GET', '/api/state')
        self.assertEqual(code2, 200)
        self.assertEqual([len(g['data']) for g in after['data']['groups']],
                         SAMPLE_GROUP_POINTS)
        self.assertTrue(all(not self.kin.group_filled(g)
                            for g in after['data']['groups']),
                        '取示例后当前数据仍应是空壳')
        blob = json.dumps(after['data'], ensure_ascii=False)
        for probe in SAMPLE_SIGNATURES:
            self.assertNotIn(probe, blob)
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
        """存档里只有分组、一条 t–α 都没有 → 照实报空，绝不回填示例。

        用意（保留）：保存过但缺点数的组必须被点名（「有效数据点只有 0 个」），
        而不是被当成空壳悄悄丢掉；同时空壳的其余占位行不许跟着刷噪声。
        """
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
        # 填过数的判据：空壳标定行不算读数 → 仍然「待输入」
        self.assertTrue(any('待输入' in w for w in state['warnings']),
                        state['warnings'])
        # X1 是保存过的组：进结果表并被点名，不能静默消失
        self.assertEqual([g['label'] for g in state['groups']], ['X1'])
        self.assertEqual(state['groups'][0]['n'], 0)
        self.assertTrue(any('X1' in w and '有效数据点只有 0 个' in w
                            for w in state['warnings']),
                        '保存过但缺点数的组要报「空白」：%s' % state['warnings'])

    # ------------------------------------------------------------ 前端
    def test_app_boots_on_empty_state(self):
        """真跑 web/app.js：空壳状态下 boot 正常，且不渲染出 undefined/NaN/null。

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
        # 默认就要有合理行数：5 张分组卡片（组 0~4），读数格子是空的
        self.assertIn('data-idx="4"', html, '空壳应铺出 5 张分组卡片')
        self.assertNotIn('data-idx="5"', html)
        self.assertIn('已填 0 点', html, '空壳卡片要说明一条都没填')
        for bad in ('undefined', 'NaN', 'null', '[object Object]'):
            self.assertNotIn(bad, html, '分组卡片里漏出了 %r' % bad)
        for probe in SAMPLE_VALUE_SIGNATURES:
            self.assertNotIn(probe, html, '分组卡片漏出示例读数 %r' % probe)
        # 空态分支在源码里（渲染函数遇到 0 条不能只剩光秃秃的表头）
        src = (support.REPO_ROOT / TOOL / 'web' / 'app.js').read_text(
            encoding='utf-8')
        self.assertIn('待输入', src, 'app.js 需要有「待输入」空态提示')
        self.assertIn('function milli(', src,
                      'k₁ 换算成 10⁻³ 前必须先判空（null*1e3===0 会印成 0.000）')

    def test_app_add_row_twice_keeps_both(self):
        """「+ 添加一行 / 添加一组」在已有空行时连点两次，必须真的多两行。

        病因（用户长期要求修的那条）：addXxx() 先 readData()，而旧 readData
        把空行过滤掉——表格只剩空行时点加行就像没反应。现在 readCal/readGroups
        保留空行，这里在 node 里给 DOM 桩补上「按已渲染 HTML 读行」的能力，
        真跑 addCal/addGroup 各两次钉住行为。
        """
        import shutil
        import subprocess

        node = shutil.which('node')
        self.assertIsNotNone(node, '应有 node')
        state = self._json('GET', '/api/state')[1]
        sf = os.path.join(self.tmp.name, 'shell_state.json')
        with open(sf, 'w', encoding='utf-8') as fh:
            json.dump(state, fh, ensure_ascii=False)
        script = os.path.join(self.tmp.name, 'addrow_probe.js')
        # 复用 smoke_app.js 的 DOM 桩（截到触发 boot 之前），不能改共用本体。
        harness = (support.REPO_ROOT / 'tests' / 'smoke_app.js').read_text(
            encoding='utf-8')
        head = harness.split('// 触发 boot')[0]
        app_js = str(support.REPO_ROOT / TOOL / 'web' / 'app.js')
        shim = r"""
// —— 探针用的最小 DOM 读回：把已渲染的 innerHTML 解析成行对象 ——
function parseCalRows() {
  const html = String(store.get('calTable').innerHTML || '');
  const out = [];
  html.split('<tr data-cal="').slice(1).forEach((chunk) => {
    const tr = {
      _vals: {}, _checked: {},
      querySelector(sel) {
        const m = /\[data-f="(\w+)"\]/.exec(sel);
        if (!m || !(m[1] in this._vals)) return null;
        return { value: this._vals[m[1]], checked: !!this._checked[m[1]] };
      },
    };
    const re = /<input\b[^>]*>/g;
    let tm;
    while ((tm = re.exec(chunk))) {
      const tag = tm[0];
      const f = (/data-f="(\w+)"/.exec(tag) || [])[1];
      if (!f) continue;
      const v = (/value="([^"]*)"/.exec(tag) || [])[1];
      tr._vals[f] = (v === undefined) ? '' : v;
      if (/\bchecked\b/.test(tag)) tr._checked[f] = true;
    }
    const sd = (/data-sd="([^"]*)"/.exec(chunk) || [])[1];
    tr._sd = (sd === undefined || sd === '') ? null : Number(sd);
    tr.getAttribute = (k) => (k === 'data-sd' ? (sd === undefined ? null : sd) : null);
    out.push(tr);
  });
  return out;
}
function parseGroupBoxes() {
  const html = String(store.get('groups').innerHTML || '');
  const out = [];
  html.split('<div class="group" data-idx=').slice(1).forEach((chunk) => {
    const box = {
      _vals: {},
      querySelector(sel) {
        const m = /\[data-g="(\w+)"\]/.exec(sel);
        if (!m || !(m[1] in this._vals)) return null;
        return { value: this._vals[m[1]] };
      },
    };
    const re = /<input\b[^>]*>/g;
    let tm;
    while ((tm = re.exec(chunk))) {
      const tag = tm[0];
      const gkey = (/data-g="(\w+)"/.exec(tag) || [])[1];
      if (!gkey) continue;
      const v = (/value="([^"]*)"/.exec(tag) || [])[1];
      box._vals[gkey] = (v === undefined) ? '' : v;
    }
    const ta = /<textarea data-g="data" rows="\d+">([\s\S]*?)<\/textarea>/.exec(chunk);
    box._vals.data = ta
      ? ta[1].replace(/&quot;/g, '"').replace(/&lt;/g, '<')
          .replace(/&gt;/g, '>').replace(/&amp;/g, '&')
      : '';
    out.push(box);
  });
  return out;
}
const realQS = document.querySelectorAll;
document.querySelectorAll = (sel) => {
  if (sel === '#calTable tbody tr[data-cal]') return parseCalRows();
  if (sel === '#groups .group[data-idx]') return parseGroupBoxes();
  return realQS(sel);
};
"""
        probe = r"""
;(async () => {
  await new Promise((r) => setTimeout(r, 900));
  // 顶层 `let DATA` 不挂在 vm context 上：以「已渲染的行数」为准（等价物，
  // renderCal/renderGroups 画的正是 DATA）。
  const countCal = () => ((String(store.get('calTable').innerHTML)
    .match(/<tr data-cal="/g) || []).length);
  const countGrp = () => ((String(store.get('groups').innerHTML)
    .match(/<div class="group" data-idx=/g) || []).length);
  const calBefore = countCal();
  const grpBefore = countGrp();
  if (calBefore !== 8 || grpBefore !== 5)
    { console.log('FAIL shell not rendered: cal=' + calBefore +
      ' groups=' + grpBefore); process.exit(1); }
  context.addCal();
  context.addCal();
  if (countCal() !== calBefore + 2)
    { console.log('FAIL addCal swallowed blank rows: ' + calBefore + ' -> ' +
      countCal()); process.exit(1); }
  const d1 = context.readData();
  if (d1.calibration.length !== calBefore + 2)
    { console.log('FAIL readData dropped blank cal rows: got ' +
      d1.calibration.length); process.exit(1); }
  if (!d1.calibration.slice(calBefore).every((p) => p.c === null &&
      p.alpha === null))
    { console.log('FAIL new cal rows are not blank placeholders'); process.exit(1); }
  context.addGroup();
  context.addGroup();
  if (countGrp() !== grpBefore + 2)
    { console.log('FAIL addGroup swallowed blank groups: ' + grpBefore + ' -> ' +
      countGrp()); process.exit(1); }
  const d2 = context.readData();
  if (d2.groups.length !== grpBefore + 2)
    { console.log('FAIL readData dropped blank groups: got ' +
      d2.groups.length); process.exit(1); }
  if (!d2.groups.slice(grpBefore).every((g) => g.label === '新组'))
    { console.log('FAIL added group labels: ' +
      JSON.stringify(d2.groups.slice(grpBefore).map((g) => g.label)));
      process.exit(1); }
  if (!d2.groups.slice(0, grpBefore).every((g) => g.label === ''))
    { console.log('FAIL shell groups lost their blank labels'); process.exit(1); }
  console.log('ADDROW_OK cal ' + calBefore + '->' + d1.calibration.length +
    ' groups ' + grpBefore + '->' + d2.groups.length);
  process.exit(0);
})();
"""
        with open(script, 'w', encoding='utf-8') as fh:
            fh.write(head + shim + probe)
        r = subprocess.run([node, script, app_js, sf],
                           capture_output=True, timeout=180)
        out = ((r.stdout or b'') + (r.stderr or b'')).decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0, '加行探针失败：\n%s' % out[-1500:])
        self.assertIn('ADDROW_OK', out)

    def test_kernel_blank_warning_does_not_touch_sample_numbers(self):
        """「待输入」只在真没**填过数**时出现：示例数据的告警数一字不变。"""
        an = self.kin.analyze(self.kin.sample_data(), self._cfg())
        self.assertEqual(an['warnings'], [], '示例数据不该多出告警：%s'
                         % an['warnings'])
        self.assertEqual(self.kin.analyze({'groups': [{'label': 'A',
                                                      'data': []}]},
                                         self._cfg())['warnings'][0][:3],
                         '待输入')
        # 空壳（8 个空标定行 + 5 组空格）同样是「没填」：首条就是待输入，
        # 且不为空壳组刷「有效数据点只有 0 个」这类噪声
        shell = self.kin.analyze(self.kin.empty_data(), self._cfg())
        self.assertEqual(shell['warnings'][0][:3], '待输入')
        self.assertEqual(shell['groups'], [])
        self.assertEqual([w for w in shell['warnings']
                          if '有效数据点只有' in w or '检查 α−α∞' in w], [],
                         '空壳刷了逐组噪声：%s' % shell['warnings'])
        # 钉值：示例数据的 k₁ 与回归基准逐位一致（空壳改动不许碰）
        by_label = {g['label']: g['k1'] for g in an['groups']}
        for label, ref in BASELINE_K1.items():
            self.assertAlmostEqual(by_label[label], ref, places=15)

    def test_export_mixed_shell_and_partial_readings(self):
        """空壳里填少量数：导出照常成功，空行不毁表格（列数、「—」补行）。

        2026-11-29 修过「组间点数不等时末行写『—』」——空壳占位行
        （[None, None]）混在中间也不许把那一逻辑撞坏：表 5 列数一致、
        短组缺的行补「—」，空壳组根本不进表。
        """
        data = self.srv._normalize_data(None)          # 空壳（8 行标定、5 组空格）
        data['temperature_c'] = 25.0
        data['sucrose_stock'] = 0.05
        data['alpha_inf_measured'] = -1.2
        data['calibration'] = [
            {'c': 0.01, 'alpha': 1.5, 'n': 1, 'sd': None},
            {'c': None, 'alpha': None, 'n': 1, 'sd': None},   # 空壳行留在中间
            {'c': 0.05, 'alpha': 6.8, 'n': 3, 'sd': 0.02},
            {'c': 0.09, 'alpha': 12.1, 'n': 1, 'sd': None},
        ]
        g0, g1 = data['groups'][0], data['groups'][1]
        g0['label'], g0['acid_nominal'] = 'A', 2.0
        g0['data'] = [[60, 3.0], [120, 2.0], [180, 1.2]]
        g1['label'], g1['acid_nominal'] = 'B', 4.0
        g1['data'] = [[60, 3.1], [120, 1.0]]           # 比 A 少一个点 → 末行「—」
        cfg = self._cfg(student_name='测', student_id='2',
                        group='3', group_no='8', date='2026/12/01',
                        room_temp=22.0, pressure=101.3, order_group='A')
        self.assertFalse(self.srv._is_blank(data))
        r = self.srv._export(cfg, data)
        self.assertTrue(r['ok'])
        self.assertTrue(os.path.isfile(r['path']))
        # 生成的 docx 里：α–t 表按 A、B 两组列 4 列；B 组第 3 行是「—」
        import zipfile
        from xml.etree import ElementTree as ET
        with zipfile.ZipFile(r['path']) as z:
            doc = ET.fromstring(z.read('word/document.xml'))
        W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        tables = doc.findall('.//' + W + 'tbl')
        self.assertTrue(tables, '报告里应有表格')
        for tbl in tables:
            widths = {len(tr.findall(W + 'tc')) for tr in tbl.findall(W + 'tr')}
            self.assertEqual(len(widths), 1,
                             '有表格列数错位：%s' % sorted(widths))
        # 表 1 只示出填过数的标定行（空壳行不进表、也不毁「重复次数」列）
        xml = ET.tostring(doc, encoding='unicode')
        self.assertIn('A', xml)
        self.assertIn('B', xml)


if __name__ == '__main__':
    unittest.main()
