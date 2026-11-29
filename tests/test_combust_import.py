# -*- coding: utf-8 -*-
"""燃烧热：导出数据表 → 整表回读（pcal/exportdata.py + importdata.py）的回归测试。

仿 表面吸附工具 2026-11-19 v1.3.8 已验收的往返口径（test_adsorption_import）。
为什么单列一个文件：这条链路的失败模式**全是静默的**——
读数少读一段、取点被当成手动、称量参数读丢一位小数，界面都不报错，
只是报告里的 W / Q_V 悄悄变了。所以每条用例都对比「回读前后重新分析的结果」。

⚠ sys.modules 隔离必须带上（2026-11-09 / 2026-11-25 的硬教训）：本文件把
燃烧热的 pcal 以裸包名载入（server.py 的 `from pcal import …`），不清理
就会让后面别的工具的测试拿到错的 pcal，症状是全量跑时顺序相关的
ImportError。见 test_vapor_read.py / support.py 的同一段说明。

用例覆盖（对应三条设计口径）：
  · 数量：轮数 2 / 3、每轮读数行数不写死（709 vs 734 原样读回）；
  · 只认导出格式：坏文件、缺小节、表头对不上 → 明确报错并列「认识的列名」；
  · 换算值不当实测：改「结果」表里的派生量，回读后数字不变（内核重算）。
"""
from __future__ import annotations

import base64
import copy
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support                                        # noqa: E402
from support import FIXTURES, drop_bare_pcal, load_module  # noqa: E402

TOOL = '燃烧热工具'

_MODS = None


def setUpModule():
    global _MODS
    drop_bare_pcal()                 # 清掉前面文件留下的裸 pcal
    _MODS = set(sys.modules)


def tearDownModule():
    drop_bare_pcal(_MODS)


class _CombustBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cb = load_module(TOOL, 'combustion')
        cls.analysis = load_module(TOOL, 'analysis')
        cls.exportdata = load_module(TOOL, 'exportdata')
        cls.importdata = load_module(TOOL, 'importdata')

    # ------------------------------------------------------------ 构造
    def _build(self, extra_rounds=0):
        """苯甲酸（标准）+ 方糖（样品）[+ 再来一轮方糖]，真实 fixtures 数据。"""
        analysis = self.analysis
        cfg = analysis.default_config()
        cfg.update(pressure_kPa=101.3, temperature_C=27.1, water_volume_mL=3000,
                   student_name='张三', student_id='2300000000',
                   group='10', group_no='2', date='2026-10-01')
        base = FIXTURES / '燃烧热'
        specs = [('苯甲酸.csv', 'standard', '苯甲酸'),
                 ('方糖.csv', 'sample', '方糖')]
        rounds = []
        for i in range(2 + extra_rounds):
            fn, role, name = specs[i] if i < 2 else ('方糖.csv', 'sample',
                                                     '方糖重复%d' % i)
            r = analysis.default_round(i + 1)
            r.update(role=role, name=name,
                     substance='benzoic' if role == 'standard' else 'sucrose',
                     file=str(base / fn))
            rounds.append(r)
        cfg['rounds'] = rounds
        datasets = {}
        for r in rounds:
            with open(r['file'], encoding='utf-8-sig', errors='replace') as fh:
                datasets[r['file']] = self.cb.parse_combustion_csv(
                    fh.read(), r['name'])
        an = analysis.Analysis(cfg)
        an.run(datasets)
        return cfg, datasets, an

    def _analyze_from_table(self, res):
        """按 server.build_state 同款逻辑，把回读结果重新算一遍。"""
        rounds2 = res['data']['rounds']
        datasets2 = {}
        for i, r in enumerate(rounds2):
            key = r.get('file') or ('round%d' % i)
            if r.get('text'):
                datasets2[key] = self.cb.parse_combustion_csv(
                    r['text'], r.get('name') or key)
            elif r.get('file') and os.path.isfile(r['file']):
                datasets2[key] = self.cb.load_combustion_csv(r['file'])
        cfg2 = dict(self.cfg_ref)
        cfg2.update(res['config'])
        cfg2['rounds'] = rounds2
        an2 = self.analysis.Analysis(cfg2)
        an2.run(datasets2)
        return an2, rounds2, datasets2

    def _roundtrip(self, fmt='xlsx', extra_rounds=0, base_rounds=None,
                   mutate=None):
        self.cfg_ref, datasets, an = self._build(extra_rounds)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ('t.' + fmt)
            self.exportdata.write(self.cfg_ref, datasets, an, str(path), fmt)
            if mutate:
                mutate(path)
            raw = path.read_bytes()
        res = self.importdata.read(path.name, raw,
                                   base_rounds if base_rounds is not None
                                   else copy.deepcopy(self.cfg_ref['rounds']))
        an2, _rounds2, _ds2 = self._analyze_from_table(res)
        return an, an2, res, datasets

    # ------------------------------------------------------------ 断言
    def _assert_same_analysis(self, an1, an2, label=''):
        self.assertEqual(len(an1.rounds), len(an2.rounds), label)
        for x, y in zip(an1.rounds, an2.rounds):
            self.assertEqual(x['points'], y['points'],
                             '%s：取点回读后变了' % label)
            self.assertEqual(x['role'], y['role'], label)
            self.assertEqual(x['substance'], y['substance'],
                             '%s：主成分回读后变了' % label)
            self.assertAlmostEqual(x['dT'], y['dT'], places=12,
                                   msg='%s：ΔT 回读后变了' % label)
            self.assertAlmostEqual(x['sum_q'], y['sum_q'], places=10,
                                   msg='%s：Σq 回读后变了' % label)
            self.assertAlmostEqual(x['D_Cw'], y['D_Cw'], places=8,
                                   msg='%s：D·Cw 回读后变了' % label)
            self.assertAlmostEqual(x['sample_mass'], y['sample_mass'],
                                   places=12, msg='%s：样品质量回读后变了' % label)
            self.assertEqual(x['temperature'], y['temperature'],
                             '%s：采用室温回读后变了' % label)
            for key in ('Qv_per_gram', 'sigma_Qv_per_gram'):
                a, b = x.get(key), y.get(key)
                if a is None or b is None:
                    self.assertIs(a, b, '%s：%s 一边有一边没有' % (label, key))
                else:
                    self.assertAlmostEqual(a, b, places=10,
                                           msg='%s：%s 回读后变了' % (label, key))
        self.assertAlmostEqual(an1.W, an2.W, places=9,
                               msg='%s：量热计常数 W 回读后变了' % label)
        self.assertAlmostEqual(float(an1.sigma_W), float(an2.sigma_W), places=9,
                               msg='%s：σ(W) 回读后变了' % label)


class DataTableRoundTripTests(_CombustBase):

    def test_xlsx_roundtrip_exact(self):
        """xlsx：导出 → 整表回读 → 重算，与导出前逐位一致。"""
        an1, an2, res, datasets = self._roundtrip('xlsx')
        self._assert_same_analysis(an1, an2, 'xlsx')
        self.assertEqual(res['info']['format'], 'xlsx')
        self.assertEqual(res['info']['counts']['rounds'], 2)
        self.assertEqual(res['info']['counts']['series_rounds'], 2)
        # 每轮的读数行数原样（709 / 734，行数不写死）
        pts = [len(d.t) for d in datasets.values()]
        self.assertEqual(res['info']['counts']['points'], sum(pts))
        for r in res['data']['rounds']:
            self.assertIsNone(r['file'])      # 表里绝不落本机路径
            self.assertTrue(r['text'])

    def test_csv_roundtrip_exact(self):
        """csv（分段长表）与 xlsx 等价：读数行内嵌完整序列，无「均值退化」。

        与表面吸附的 csv 不同处：燃烧热每轮是一条时间序列，取平均没有
        意义，所以这里的 csv 同样带全部原始读数，回读后逐位一致、
        且不该出现「按 1 次读数处理」那类 warning。
        """
        an1, an2, res, _ds = self._roundtrip('csv')
        self._assert_same_analysis(an1, an2, 'csv')
        self.assertEqual(res['info']['format'], 'csv')
        self.assertEqual(res['info']['counts']['series_rounds'], 2)

    def test_three_rounds_and_config_back(self):
        """轮数不写死：3 轮（含同文件复测）全部读回；条件回填 config。"""
        an1, an2, res, _ds = self._roundtrip('xlsx', extra_rounds=1)
        self.assertEqual(res['info']['counts']['rounds'], 3)
        self._assert_same_analysis(an1, an2, '3 轮')
        cfg = res['config']
        for key in ('student_name', 'student_id', 'group', 'group_no', 'date',
                    'pressure_kPa', 'water_volume_mL', 'temperature_C',
                    'cotton_heat', 'nickel_heat', 'benzoic_enthalpy',
                    'e_balance', 'e_temperature', 'std_limit', 'point_prefer',
                    'force_temperature'):
            self.assertIn(key, cfg, 'config 应回填 %s' % key)
        # 白名单口径：不该出现 rounds / data_dir（本机路径）
        self.assertNotIn('rounds', cfg)
        self.assertNotIn('data_dir', cfg)
        self.assertEqual(cfg['temperature_C'], 27.1)
        self.assertEqual(cfg['point_prefer'], 'software')
        self.assertAlmostEqual(cfg['nickel_heat'], -3243.0, places=6)
        self.assertAlmostEqual(cfg['cotton_heat'], -16736.0, places=6)

    def test_disabled_round_survives(self):
        """禁用轮次：表里保留元数据，回读后仍不参与计算。"""
        self.cfg_ref, datasets, an = self._build(extra_rounds=1)
        self.cfg_ref['rounds'][2]['enabled'] = False
        an2tmp = self.analysis.Analysis(self.cfg_ref)
        an2tmp.run(datasets)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 't.xlsx'
            self.exportdata.write(self.cfg_ref, datasets, an2tmp, str(path), 'xlsx')
            res = self.importdata.read(path.name, path.read_bytes(),
                                       self.cfg_ref['rounds'])
        self.assertEqual(len(res['data']['rounds']), 3)
        self.assertFalse(res['data']['rounds'][2]['enabled'])
        an3, _, _ = self._analyze_from_table(res)
        self.assertEqual(len(an3.rounds), 2)          # 只算 enabled 的两轮
        self._assert_same_analysis(an2tmp, an3, '禁用轮次')

    def test_manual_points_kept_auto_reprobed(self):
        """取点方式：手动 → 原样回读；自动 → 由内核重新寻点。"""
        self.cfg_ref, datasets, an = self._build()
        pts = list(an.rounds[1]['points'])
        self.cfg_ref['rounds'][1]['points'] = pts     # 第二轮改为手动钉点
        an2tmp = self.analysis.Analysis(self.cfg_ref)
        an2tmp.run(datasets)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 't.xlsx'
            self.exportdata.write(self.cfg_ref, datasets, an2tmp, str(path), 'xlsx')
            res = self.importdata.read(path.name, path.read_bytes(),
                                       self.cfg_ref['rounds'])
        r1, r2 = res['data']['rounds']
        self.assertIsNone(r1['points'])               # 自动：交给内核
        self.assertEqual(r2['points'], pts)           # 手动：原样
        an3, _, _ = self._analyze_from_table(res)
        self.assertEqual(an3.rounds[1]['points'], pts)
        self._assert_same_analysis(an2tmp, an3, '取点')

    # ------------------------------------------------------------ 口径
    def test_result_sheet_is_derived_only(self):
        """「结果」表的派生量被改掉也不影响回读结果（内核重算）。"""
        import openpyxl

        def mutate(path):
            wb = openpyxl.load_workbook(str(path))
            ws = wb['结果']
            for row in ws.iter_rows(min_row=2, max_row=3):
                row[3].value = 999.0        # ΔT_校正
            ws.cell(row=2, column=12).value = -12345.6   # W
            wb.save(str(path))
        an1, an2, res, _ds = self._roundtrip('xlsx', mutate=mutate)
        self._assert_same_analysis(an1, an2, '改结果表')

    def test_no_local_paths_in_table(self):
        """数据表里绝不出现本机绝对路径（可移植性）。"""
        import openpyxl
        cfg, datasets, an = self._build()
        blobs = []
        with tempfile.TemporaryDirectory() as tmp:
            for fmt in ('xlsx', 'csv'):
                path = Path(tmp) / ('t.%s' % fmt)
                self.exportdata.write(cfg, datasets, an, str(path), fmt)
                if fmt == 'xlsx':
                    wb = openpyxl.load_workbook(str(path))
                    for ws in wb.worksheets:
                        for row in ws.iter_rows(values_only=True):
                            for cell in row:
                                if isinstance(cell, str):
                                    blobs.append(cell)
                else:
                    blobs.append(path.read_text(encoding='utf-8-sig'))
        hits = [s for s in blobs if ':\\' in s or re.search(r'[A-Za-z]:/', s)
                or s.startswith('/tmp') or str(FIXTURES) in s]
        self.assertEqual(hits, [], '表里出现了疑似绝对路径：%r' % hits[:2])

    # ------------------------------------------------------------ 兼容/报错
    def test_renamed_sheets_guessed(self):
        """工作表被改名：按表头辨认并在 warnings 里说明。"""
        import openpyxl

        def mutate(path):
            wb = openpyxl.load_workbook(str(path))
            wb['轮次'].title = 'Sheet1'
            wb['温度时间数据'].title = 'Sheet2'
            wb.save(str(path))
        an1, an2, res, _ds = self._roundtrip('xlsx', mutate=mutate)
        self.assertEqual(res['info']['counts']['rounds'], 2)
        self.assertTrue(any('改名' in w for w in res['warnings']), res['warnings'])
        self._assert_same_analysis(an1, an2, '改名')

    def test_garbage_raises_with_helpful_message(self):
        """不是本工具导出的表 → 明确报错并列「认识的列名」，绝不静默填数。"""
        with self.assertRaises(self.importdata.ImportDataError):
            self.importdata.read('bad.xlsx', b'PK\x03\x04garbage', None)
        with self.assertRaises(self.importdata.ImportDataError) as cm:
            self.importdata.read('bad.csv', 'a,b,c\n1,2,3\n'.encode('utf-8'), None)
        self.assertIn('小节', str(cm.exception))
        # xlsx：轮次表表头完全对不上 → 报错列出认识的列名
        import openpyxl
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'wrong.xlsx'
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = '轮次'
            ws.append(['姓名', '班级', '备注'])
            ws.append(['张三', '3 班', ''])
            wb.save(str(path))
            with self.assertRaises(self.importdata.ImportDataError) as cm:
                self.importdata.read('wrong.xlsx', path.read_bytes(), None)
        self.assertIn('认识的列名', str(cm.exception))

    def test_missing_series_falls_back_to_current_source(self):
        """表里某轮缺读数：沿用当前界面该轮的数据来源，并给 warning。"""
        import openpyxl

        def mutate(path):
            wb = openpyxl.load_workbook(str(path))
            ws = wb['温度时间数据']
            # 删掉第 2 轮的全部数据行（保留表头与第 1 轮）
            cut = None
            for row in ws.iter_rows(min_row=2):
                if row[0].value == 2:
                    cut = row[0].row
                    break
            if cut:
                ws.delete_rows(cut, ws.max_row - cut + 1)
            wb.save(str(path))
        an1, an2, res, _ds = self._roundtrip('xlsx', mutate=mutate)
        self.assertTrue(any('沿用当前界面' in w for w in res['warnings']),
                        res['warnings'])
        self.assertEqual(res['data']['rounds'][1]['file'],
                         str(FIXTURES / '燃烧热' / '方糖.csv'))
        self._assert_same_analysis(an1, an2, '缺读数轮沿用文件')


class CombustTableEndpointTests(_CombustBase):
    """起真服务打 /api/export_data / /api/import_table / /api/preview /
    /api/fileb64 四个端点（绑 127.0.0.1:0，用完即关，不留常驻服务）。"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = load_module(TOOL, 'server')
        cls.tmp = tempfile.TemporaryDirectory()
        cls._orig_out = cls.server.OUT_DIR
        cls._orig_settings = cls.server.SETTINGS_FILE
        cls.server.OUT_DIR = os.path.join(cls.tmp.name, 'out')
        cls.server.SETTINGS_FILE = os.path.join(cls.tmp.name, 'settings.json')
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), cls.server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = 'http://127.0.0.1:%d' % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=5)
        cls.server.OUT_DIR = cls._orig_out
        cls.server.SETTINGS_FILE = cls._orig_settings
        cls.server.STATE.update(analysis=None, config=None, datasets={})
        cls.tmp.cleanup()

    # ------------------------------------------------------------ HTTP
    def _post(self, path, obj):
        req = urllib.request.Request(
            self.url + path, data=json.dumps(obj).encode('utf-8'),
            headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode('utf-8'))

    def _post_expect_error(self, path, obj):
        req = urllib.request.Request(
            self.url + path, data=json.dumps(obj).encode('utf-8'),
            headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            return json.loads(e.read().decode('utf-8'))

    def _get_bytes(self, path):
        with urllib.request.urlopen(self.url + path, timeout=120) as r:
            return r.read()

    def _calc_payload(self):
        cfg, _datasets, _an = self._build()
        rounds = [dict((k, r.get(k)) for k in
                       ('index', 'name', 'role', 'substance', 'file', 'params',
                        'points', 'sample_mass', 'enabled')) for r in cfg['rounds']]
        return {'config': {k: v for k, v in cfg.items() if k != 'rounds'},
                'rounds': rounds}

    def test_calc_export_import_calc(self):
        """完整往返：calc → 导出 xlsx → 整表回读 → 再 calc，数字逐位一致。"""
        payload = self._calc_payload()
        first = self._post('/api/calc', payload)
        self.assertTrue(first['ok'])
        for fmt in ('xlsx', 'csv'):
            exp = self._post('/api/export_data?fmt=' + fmt,
                             {'config': payload['config'],
                              'data': {'rounds': payload['rounds']}})
            self.assertTrue(exp['ok'], exp)
            self.assertTrue(os.path.isfile(exp['path']))
            self.assertIn('-数据.' + fmt, exp['path'])
            with open(exp['path'], 'rb') as fh:
                raw = fh.read()
            imp = self._post('/api/import_table', {
                'b64': base64.b64encode(raw).decode('ascii'),
                'name': os.path.basename(exp['path']),
                'config': payload['config'],
                'data': {'rounds': payload['rounds']},
            })
            self.assertTrue(imp['ok'], imp)
            self.assertEqual(imp['info']['counts']['rounds'], 2)
            self.assertNotIn('evil', imp['config'])    # 白名单
            second = self._post('/api/calc', {
                'config': imp['config'], 'rounds': imp['data']['rounds']})
            self.assertTrue(second['ok'], second)
            self.assertAlmostEqual(first['W'], second['W'], places=9,
                                   msg='%s 回读后 W 变了' % fmt)
            for r1, r2 in zip(first['rounds'], second['rounds']):
                self.assertAlmostEqual(r1['dT'], r2['dT'], places=9,
                                       msg='%s 回读后 ΔT 变了' % fmt)
                self.assertEqual(r1['points'], r2['points'])
                self.assertEqual(r1['n'], r2['n'])

    def test_import_config_whitelist(self):
        """回读的 config 过白名单：payload 里的野键不许透传。"""
        payload = self._calc_payload()
        payload['config']['evil_key'] = 42
        exp = self._post('/api/export_data?fmt=xlsx',
                         {'config': payload['config'],
                          'data': {'rounds': payload['rounds']}})
        with open(exp['path'], 'rb') as fh:
            raw = fh.read()
        imp = self._post('/api/import_table', {
            'b64': base64.b64encode(raw).decode('ascii'), 'name': 't.xlsx',
            'config': payload['config'], 'data': {'rounds': payload['rounds']}})
        self.assertNotIn('evil_key', imp['config'])

    def test_import_garbage_returns_error(self):
        out = self._post_expect_error('/api/import_table', {
            'b64': base64.b64encode(b'not-a-table').decode('ascii'),
            'name': 'bad.csv', 'config': {}, 'data': {'rounds': []}})
        self.assertFalse(out['ok'])
        self.assertTrue(out.get('error'))

    def test_preview_kinds_return_png(self):
        payload = self._calc_payload()
        self._post('/api/calc', payload)
        for path in ('/api/preview?kind=reynolds&i=0',
                     '/api/preview?kind=reynolds&i=1',
                     '/api/preview?kind=overview'):
            raw = self._get_bytes(path)
            self.assertEqual(raw[:8], b'\x89PNG\r\n\x1a\n', path)
            self.assertGreater(len(raw), 3000, path)

    def test_preview_placeholder_without_calc(self):
        """没算过时不 500：返回「no data」占位 PNG。"""
        prev = self.server.STATE.get('analysis')
        try:
            self.server.STATE['analysis'] = None
            raw = self._get_bytes('/api/preview?kind=reynolds&i=0')
            self.assertEqual(raw[:8], b'\x89PNG\r\n\x1a\n')
        finally:
            self.server.STATE['analysis'] = prev

    def test_fileb64_scoped_to_browse_dir(self):
        """fileb64：只认 dir+rel；../ 越界与绝对路径一律拒绝。"""
        data_dir = os.path.join(self.tmp.name, 'browse')
        os.makedirs(data_dir, exist_ok=True)
        payload = self._calc_payload()
        exp = self._post('/api/export_data?fmt=xlsx',
                         {'config': payload['config'],
                          'data': {'rounds': payload['rounds']}})
        target = os.path.join(data_dir, '往返-数据.xlsx')
        with open(exp['path'], 'rb') as src, open(target, 'wb') as dst:
            dst.write(src.read())
        with urllib.request.urlopen(
                self.url + '/api/fileb64?dir=' + urllib.parse.quote(data_dir)
                + '&rel=' + urllib.parse.quote('往返-数据.xlsx'), timeout=60) as resp:
            j = json.loads(resp.read().decode('utf-8'))
        self.assertTrue(j['ok'])
        self.assertEqual(base64.b64decode(j['b64'])[:2], b'PK')
        # 白名单后缀之外的文件不给读（这里用 .json 设置文件试越界+越类型）
        for rel in ('../settings.json', '/etc/passwd',
                    self.server.SETTINGS_FILE):
            with urllib.request.urlopen(
                    self.url + '/api/fileb64?dir=' + urllib.parse.quote(data_dir)
                    + '&rel=' + urllib.parse.quote(rel), timeout=60) as resp:
                bad = json.loads(resp.read().decode('utf-8'))
            self.assertFalse(bad['ok'], rel)

    def test_old_abs_path_endpoint_still_dead(self):
        """已下线的 /api/file（按绝对路径读任意文件）必须还是 404。"""
        try:
            with urllib.request.urlopen(
                    self.url + '/api/file?path=C:/Windows/win.ini',
                    timeout=60) as resp:
                body = json.loads(resp.read().decode('utf-8'))
            self.assertFalse(body['ok'])
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 404)


if __name__ == '__main__':
    unittest.main()
