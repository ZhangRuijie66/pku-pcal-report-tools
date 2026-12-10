# -*- coding: utf-8 -*-
"""磁化率：默认**不**载入示例数据的回归测试。

背景：server 原来在 STATE 与已保存数据文件都为空时回退
`magnetic.sample_data()`（2025 年参照报告表 1 的称量），打开网页就把
别人的读数当成"当前数据"。现在默认是空结构（empty_data，键齐全、
读数全空），示例只能通过界面上的「载入示例数据」（/api/sample）显式
载入；空数据下 /api/state、/api/calc、/api/preview 不崩，导出报告不拦截但
回包带「空壳」醒目告警（前端警示色呈现）。

用例：
  (a) 无保存文件时 /api/state 的 data 不含示例特征值，**行壳与示例同行列规模**
      （11 组 × m[6]/B[6]）、读数一律为空，警告有「待输入」；
  (b) 空数据下 /api/calc 不崩（内核 None 容忍）、/api/preview 出占位 PNG；
  (c) 存在已保存 json 时仍优先加载它；
  (d) /api/sample 仍返回示例数据（POST，不落盘）；
  (e) 空壳数据 /api/export → 200 + 「空壳」醒目告警（不拦截，可导模板看
      版式）；/api/export_data 仍 400 + 友好错误；
  (f) 空数据的 /api/state 喂给前端冒烟脚本，boot 正常；
  (g) 「+ 添加一行」追加的**空行不被丢弃**：normalize /api/calc 回包行数保持，
      m/B 空位保留 None、字符串读数不被折成 float（不丢末尾 0）；
  (h) 半填数据（有行缺标定链读数）过报告不崩，表 3/表 4 留 '—'；
  (i) 报告版本 report_version（绪论课第 39 页：磁化率一个交完整版一个交
      简写版，简写版讨论按满分计）：默认 'full'、进白名单、随
      run_analysis 带出；简写版第 4 节为「结果与结论」（不单列讨论），
      完整版小节树不变，两版表/图号连续无断号。

回归基准 `磁化率工具/run.py --test` 直接调 sample_data，不走服务器回退。
"""
from __future__ import annotations

import json
import re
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
# 封面七项（绪论课第 41 页守门）：build_report 缺项直接 raise，
# 报告用例把它并进 default_config 再导出。
COVER = {'student_name': '测试同学', 'student_id': '2300000000',
         'group': '3', 'group_no': '8', 'date': '2026-10-24',
         'room_temp': 22.0, 'pressure': 101.3}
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
        # 默认不是「0 行」：打开就是与示例同行列规模的空壳（2 长期要求）
        rows = s['data']['rows']
        sample_rows = self.mag.sample_data()['rows']
        self.assertEqual(len(rows), len(sample_rows),
                         '默认空壳行数应与示例一致（11 组）')
        self.assertEqual([(r['name'], r['height_cm'], r['run']) for r in rows],
                         [(r['name'], r['height_cm'], r['run'])
                          for r in sample_rows],
                         '默认空壳的组别应与示例逐行一致')
        for r in rows:
            self.assertEqual(len(r['m']), 6, '每行应有 6 个 m 空位')
            self.assertEqual(len(r['B']), 6, '每行应有 6 个 B 空位')
            self.assertTrue(all(v is None or v == '' for v in r['m'] + r['B']),
                            '空壳不许带任何读数：%r' % r)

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
        # skeleton：与模板同行列规模、数值/字符串全清空
        sk = self.mag.skeleton()
        self.assertEqual(len(sk['rows']), len(self.mag.sample_data()['rows']))
        for r in sk['rows']:
            self.assertEqual(r['name'], '')
            self.assertIsNone(r['height_cm'])
            self.assertEqual([len(r['m']), len(r['B'])], [6, 6])
            # 数值→None、字符串→''：m/B 在原始数据里是字符串，空化成 ''
            self.assertTrue(all(v is None or v == '' for v in r['m'] + r['B']))

    def test_normalize_keeps_blank_rows_and_slots(self):
        """(g) 前端「+ 添加一行」追加的空行不许被 normalize 吞掉。

        典型病因：normalize/readData 把空行过滤掉，刚点的「添加一行」
        下次读取就消失。这里从内核侧锁死：空行保留、m/B 补齐 6 位、
        空位是 None；字符串读数原样保留（有效位/末尾 0 不许在回包里丢）。
        """
        data = self.mag.empty_data()
        for _ in range(2):                      # 连点两次「添加一行」
            data['rows'].append({'name': '', 'height_cm': None, 'run': 1,
                                 'm': [None] * 6, 'B': [None] * 6})
        norm = self.mag.normalize(data)
        self.assertEqual(len(norm['rows']), 13, '空行被 normalize 丢了')
        for r in norm['rows']:
            self.assertEqual(len(r['m']), 6)
            self.assertEqual(len(r['B']), 6)
        # 空壳过计算不崩、结论仍是「没有数据」
        self.assertTrue(self.mag.is_empty_data(norm))
        res = self.mag.process_all(norm)
        self.assertEqual(res['samples'], {})
        self.assertEqual(res['by_sample'], {})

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

    def test_calc_echoes_added_blank_rows_and_raw_strings(self):
        """(g) 服务端：/api/calc 的回包不丢追加的空行；m 字符串原样回显。

        前端打字期间 state.data 就是这个回包——空行若被丢，下一次重绘
        刚加的「+ 添加一行」就没了；若字符串被折成 float，8.3660 会掉成
        8.366（本模块 m/B 用字符串存读数就是为了保有效位）。
        """
        rows = self.mag.empty_data()['rows']
        rows[0]['m'][0] = '8.3660'              # 字符串读数（含末尾 0）
        rows[0]['m'][1] = ''                    # 空串格子
        for _ in range(2):                      # 连点两次「添加一行」
            rows.append({'name': '', 'height_cm': None, 'run': 1,
                         'm': [None] * 6, 'B': [None] * 6})
        data = {'temperature_C': '21.5', 'rows': rows,
                'tube': {}, 'mohr_salt': {}}
        code, s = self.post_json('/api/calc', {'config': {}, 'data': data})
        self.assertEqual(code, 200)
        self.assertTrue(s['ok'])
        echo = s['data']['rows']
        self.assertEqual(len(echo), 13, '回包丢了空行（下次重绘就少行）')
        self.assertEqual(echo[0]['m'][0], '8.3660',
                         '字符串读数被换算丢了有效位：%r' % echo[0]['m'][0])
        self.assertIn(echo[0]['m'][1], (None, ''))
        self.assertTrue(all(len(r['m']) == 6 for r in echo))

    def test_export_import_with_blank_rows_lossless(self):
        """(§27) 加过空行的数据「导出→回读」仍逐字段无损。

        表 1 里没有名字的占位行回读时不入库，但 ``_merge_rows`` 会从
        base（当前界面数据）原样并回来——空行不能因此被吞，
        已填读数/自定义样品必须逐位回到原位置。
        """
        import base64
        from unittest import mock
        data = self.mag.empty_data()
        data['temperature_C'] = 21.5
        data['rows'][0]['m'][0], data['rows'][0]['m'][1] = '8.3660', '8.3654'
        data['rows'][1]['m'][0], data['rows'][1]['m'][1] = '10.4654', '10.4905'
        data['rows'][3]['m'][0], data['rows'][3]['m'][1] = '10.8382', '10.8430'
        data['rows'].append({'name': '自定义样', 'height_cm': 5, 'run': 1,
                             'm': ['9.1234', '9.2345'] + [None] * 4,
                             'B': [None] * 6})
        data['rows'].append({'name': '', 'height_cm': None, 'run': 1,
                             'm': [None] * 6, 'B': [None] * 6})
        data['rows'].append({'name': '', 'height_cm': None, 'run': 1,
                             'm': [None] * 6, 'B': [None] * 6})
        cfg = dict(self.server.default_config(), data_dir=self.tmp.name)
        with mock.patch.object(self.server, 'OUT_DIR', self.tmp.name):
            r = self.server._export_data(cfg, data, 'xlsx')
            self.assertTrue(r['ok'])
            raw = Path(r['path']).read_bytes()
            res = self.server._import_table(
                {'b64': base64.b64encode(raw).decode('ascii'),
                 'name': Path(r['path']).name, 'data': data, 'config': cfg},
                cfg)
        rows = res['data']['rows']
        by_key = {(x['name'], x['height_cm'], x['run']): x for x in rows}
        self.assertIn(('自定义样', 5.0, 1), by_key, '自定义样品行回读丢了')
        self.assertAlmostEqual(float(by_key[('自定义样', 5.0, 1)]['m'][0]),
                               9.1234, places=6)
        self.assertAlmostEqual(float(by_key[('空管', None, 1)]['m'][0]),
                               8.3660, places=6)
        self.assertEqual(sum(1 for x in rows if x['name'] in ('', None)), 2,
                         '两条未命名的空行必须从 base 并回来（不被吞）')
        self.assertEqual(len(rows), 14, '行数应为 11 讲义行 + 自定义 + 2 空行')

    # ------------------------------------------------------------ (h) 半填数据出报告
    def test_partial_data_builds_report_without_crash(self):
        """只填了部分读数（标定链缺环）时报告照出，表 3/表 4 相应格印 '—'。

        曾经的崩点：`a['chi_m'][3.0] * 1e8` 在 chi_m 为 None 时抛
        TypeError——用户给样品行录了数、但莫尔盐/空管那几行还空着，
        一键导出直接 500。
        """
        from unittest import mock
        data = self.mag.empty_data()
        data['temperature_C'] = 21.5
        r0 = data['rows'][0]                     # 空管：只填 0 A 与 3 A 上行
        r0['m'][0], r0['m'][1] = '8.3660', '8.3654'
        ru = data['rows'][7]                     # 未知样 5cm(1)：填了但没有标样
        ru['m'][0], ru['m'][1] = '10.4895', '10.4972'
        an = self.server.run_analysis(data)
        self.assertEqual(an['by_sample'].get('未知样', {}).get(5.0, {})
                         .get('chi_m', {}).get(3.0), None,
                         '缺标样读数时 χ_m 必须留 None，不许造数')
        report = support.load_module(TOOL, 'report')
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / 'partial.docx')
            with mock.patch.object(report, 'INTRO_IMG', ''):
                report.build_report(an, dict(self.server.default_config(), **COVER), out,
                                    str(Path(tmp) / 'figures'),
                                    self.server.TEMPLATE)
            self.assertTrue(Path(out).is_file())
            self.assertGreater(Path(out).stat().st_size, 10000)
            # 缺温度（None）也不能崩：室温句印 '—'
            data['temperature_C'] = None
            an2 = self.server.run_analysis(data)
            out2 = str(Path(tmp) / 'partial-notemp.docx')
            with mock.patch.object(report, 'INTRO_IMG', ''):
                report.build_report(an2, dict(self.server.default_config(), **COVER), out2,
                                    str(Path(tmp) / 'figures2'),
                                    self.server.TEMPLATE)
            self.assertTrue(Path(out2).is_file())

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
        """「清空数据」：写 11 组空表、清空内存，再读 state 仍为空。

        清空后的行壳仍须与示例同行列规模（清的是读数，不是表格本身）。
        """
        with open(self.server.DATA_FILE, 'w', encoding='utf-8') as fh:
            json.dump(self.mag.sample_data(), fh)
        code, r = self.post_json('/api/clear',
                                 {'config': {'data_dir': self.tmp.name}})
        self.assertEqual(code, 200)
        self.assertEqual(r['samples'], {})
        self.assertTrue(all(v is None for row in r['data']['rows']
                            for v in row['m'] + row['B']))
        with open(r['saved_path'], encoding='utf-8') as fh:
            saved = json.load(fh)
        self.assertEqual(len(saved['rows']), 11)
        self.assertTrue(all(len(row['m']) == 6 and len(row['B']) == 6
                            for row in saved['rows']))
        self.assertTrue(all(v is None for row in saved['rows']
                            for v in row['m'] + row['B']))
        _code, s = self.get_json('/api/state')
        self.assertEqual(s['samples'], {})

    # ---------------------------------------- (e) 空壳数据：导出告警、不拦截
    def test_export_on_empty_data_warns_without_blocking(self):
        """空壳数据（所有读数为 null）不再 400 拦截：可能要导模板看版式。

        回包必须带「空壳」醒目告警（前端警示色 toast），progress 通道
        （logs）随包返回；数据表导出（/api/export_data）维持 400 拦截。
        """
        from unittest import mock
        with mock.patch.object(self.server, 'OUT_DIR', self.tmp.name):
            code, r = self.post_json('/api/export',
                                     {'config': dict(COVER), 'data': None})
            self.assertEqual(code, 200, r)
            self.assertTrue(r['ok'])
            self.assertTrue(any('空壳' in w for w in r.get('warnings', [])), r)
            self.assertTrue(Path(r['path']).exists())
            self.assertTrue(r.get('logs'), '导出日志未随回包返回')
            # 数据非空时不带空壳告警
            code2, r2 = self.post_json('/api/export',
                                       {'config': dict(COVER),
                                        'data': self.mag.sample_data()})
            self.assertEqual(code2, 200, r2)
            self.assertFalse(any('空壳' in w for w in r2.get('warnings', [])), r2)
        for p in (r['path'], r2['path']):
            Path(p).unlink(missing_ok=True)

    def test_export_data_on_empty_data_is_friendly_error(self):
        code, r = self.post_json('/api/export_data',
                                 {'config': {}, 'data': None, 'fmt': 'xlsx'})
        self.assertEqual(code, 400)
        self.assertFalse(r['ok'])

    # ------------------------------------------------- (i) 报告版本：完整 / 简写
    def test_report_version_in_config_and_analysis(self):
        """report_version 进白名单并随 run_analysis 带出（偶极矩同一口径）。

        依据绪论课第 39 页：偶极矩、磁化率一个交完整版一个交简写版，
        简写版讨论部分不要求写、该部分成绩按满分计。
        """
        cfg = self.server.default_config()
        self.assertEqual(cfg['report_version'], 'full')
        self.assertIn('report_version', self.server.PERSIST_KEYS)
        data = self.mag.sample_data()
        self.assertEqual(self.server.run_analysis(data)['report_version'],
                         'full', '旧调用 run_analysis(data) 默认完整版')
        self.assertEqual(
            self.server.run_analysis(data, {'report_version': 'lite'})
            ['report_version'], 'lite')
        # 只认 'lite'：空/乱填一律回落完整版，导出路径不会因为脏配置崩
        for bad in ({}, {'report_version': ''}, {'report_version': '简写版'},
                    {'report_version': None}):
            self.assertEqual(
                self.server.run_analysis(data, bad)['report_version'], 'full',
                '非法 report_version 应回落 full：%r' % bad)
        # 白名单过滤（_merge_config）也得带上这个键
        merged = self.server._merge_config(cfg, {'report_version': 'lite'})
        self.assertEqual(merged['report_version'], 'lite')

    def test_state_calc_echoes_report_version(self):
        """/api/calc 回显 config.report_version（纯算不落盘，不碰 settings）。"""
        code, s = self.post_json('/api/calc',
                                 {'config': {'report_version': 'lite'},
                                  'data': None})
        self.assertEqual(code, 200)
        self.assertEqual(s['config']['report_version'], 'lite')

    def test_lite_report_section_tree(self):
        """简写版 4 = 结果与结论（4.1 实验结果 / 4.2 实验结论），不单列讨论；

        完整版章节树与改动前一致（4.1/4.2/4.3 连续）。两版表 1~4、图 1~4
        编号都连续无断号；3.1 里指向讨论的「见 4.2 节」在简写版改指
        「4.1 节末段」，不留悬空引用。
        """
        from unittest import mock
        import docx
        report = support.load_module(TOOL, 'report')
        data = self.mag.sample_data()
        with tempfile.TemporaryDirectory() as tmp:
            for ver, expect, forbid in (
                ('full', ('4 结果与讨论', '4.1 实验结果', '4.2 实验讨论',
                          '4.3 实验结论'), ('4 结果与结论', '4.2 实验结论')),
                ('lite', ('4 结果与结论', '4.1 实验结果', '4.2 实验结论'),
                 ('4 结果与讨论', '4.2 实验讨论', '4.3 实验结论')),
            ):
                cfg = dict(self.server.default_config(), report_version=ver, **COVER)
                an = self.server.run_analysis(data, cfg)
                out = str(Path(tmp) / ('mag-%s.docx' % ver))
                with mock.patch.object(report, 'INTRO_IMG', ''):
                    report.build_report(an, cfg, out,
                                        str(Path(tmp) / ('fig-' + ver)),
                                        self.server.TEMPLATE)
                texts = [p.text.strip()
                         for p in docx.Document(out).paragraphs]
                for h in expect:
                    self.assertIn(h, texts,
                                  '%s 版缺小节 %r' % (ver, h))
                for h in forbid:
                    self.assertNotIn(h, texts,
                                     '%s 版不应出现小节 %r' % (ver, h))
                # 表/图号按出现顺序连续（表1~表4、图1~图4），无断号
                caps = [t for t in texts
                        if re.match(r'^[表图]\d', t)]
                for kind in ('表', '图'):
                    seq = [int(c[1]) for c in caps if c.startswith(kind)]
                    self.assertEqual(seq, [1, 2, 3, 4],
                                     '%s 版 %s 号断档：%r' % (ver, kind, seq))
                # 讨论指向：完整版「见 4.2 节」、简写版「见 4.1 节末段」
                joined = '\n'.join(texts)
                if ver == 'lite':
                    self.assertIn('见4.1节末段', joined.replace(' ', ''))
                else:
                    self.assertIn('见4.2节', joined.replace(' ', ''))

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
