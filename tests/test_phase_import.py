# -*- coding: utf-8 -*-
"""双液系：Excel / CSV 表格导入的回归测试。

覆盖 2026-12 新增的「从表格导入」：
  · 真实的数据文件（第三组双液系标准曲线.xlsx，只有质量列、没有折射率）；
  · 列名模糊匹配：m环己烷 / 环己烷质量/g / 折光率 nD20、乱序列、单位后缀；
  · 两行合并表头（上一行「质量/g」+ 本行「乙醇」）；
  · 沸点表的多列平行读数（气相折射率1/2、液相折射率1/2）；
  · GBK 编码 CSV；
  · 认不出的表头必须报错并列出已认识的列名，不许静默猜列；
  · /api/import_table 只读：返回解析结果但不动 STATE / 数据文件。
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import support
from support import load_module

FIXTURE = support.FIXTURES / '双液系' / '第三组双液系标准曲线.xlsx'


def _xlsx_bytes(rows):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class TableParseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.ti = load_module('双液系工具', 'tableimport')

    @classmethod
    def tearDownClass(cls):
        for name in [m for m in sys.modules
                     if m not in cls._mods_before
                     and (m == 'pcal' or m.startswith('pcal.'))]:
            del sys.modules[name]

    def test_reads_real_standard_curve(self):
        self.assertTrue(FIXTURE.is_file(), FIXTURE)
        r = self.ti.parse_file(str(FIXTURE))
        self.assertEqual(len(r['curve']), 8)
        self.assertEqual(r['boiling'], [])
        # m₁ = 乙醇、m₂ = 环己烷；文件里没有折射率列。
        self.assertEqual(r['curve'][0], {'m1': 0.7664, 'm2': 6.1514, 'n': []})
        self.assertEqual(r['curve'][-1], {'m1': 6.2341, 'm2': 0.7683, 'n': []})
        self.assertEqual(r['pure'], {})
        self.assertEqual(r['blocks'][0]['header_row'], 1)
        self.assertEqual(r['blocks'][0]['columns'],
                         {'1': '序号', '2': '环己烷质量', '3': '乙醇质量'})
        self.assertTrue(any('补填 n' in w for w in r['warnings']), r['warnings'])

    def test_fuzzy_headers_units_and_order(self):
        raw = _xlsx_bytes([
            ['瓶号', '乙醇质量/g', '环己烷质量/g', '折光率 nD20'],
            [1, 1.2, 5.9, 1.4001],
            [2, 2.3, 4.8, 1.3902],
        ])
        r = self.ti.parse_bytes(raw, '模糊表头.xlsx')
        self.assertEqual(r['curve'], [
            {'m1': 1.2, 'm2': 5.9, 'n': [1.4001]},
            {'m1': 2.3, 'm2': 4.8, 'n': [1.3902]},
        ])

    def test_english_headers(self):
        raw = _xlsx_bytes([
            ['No.', 'Ethanol mass (g)', 'Cyclohexane mass /g', 'n'],
            [1, 1.5, 5.5, 1.3988],
        ])
        r = self.ti.parse_bytes(raw, 'english.xlsx')
        self.assertEqual(r['curve'], [{'m1': 1.5, 'm2': 5.5, 'n': [1.3988]}])

    def test_curve_parallel_readings_kept(self):
        """标准曲线一列一个读数：原样保留，不预先平均（默认读三次）。"""
        raw = _xlsx_bytes([
            ['瓶号', '乙醇质量/g', '环己烷质量/g',
             '折射率 1', '折射率 2', '折射率 3'],
            [1, 1.2, 5.9, 1.4001, 1.4003, 1.3999],
            [2, 2.3, 4.8, 1.3902, 1.3905, ''],
        ])
        r = self.ti.parse_bytes(raw, '三次读数.xlsx')
        self.assertEqual(r['curve'], [
            {'m1': 1.2, 'm2': 5.9, 'n': [1.4001, 1.4003, 1.3999]},
            {'m1': 2.3, 'm2': 4.8, 'n': [1.3902, 1.3905]},
        ])
        self.assertTrue(any('平行读数' in w for w in r['warnings']), r['warnings'])

    def test_two_level_header(self):
        raw = _xlsx_bytes([
            ['质量 /g', None, None, '折射率'],
            ['乙醇', '环己烷', '水', None],
            [1.2, 5.9, 0, 1.4001],
            [2.3, 4.8, 0, 1.3902],
        ])
        r = self.ti.parse_bytes(raw, '两行表头.xlsx')
        self.assertEqual(len(r['curve']), 2)
        self.assertEqual(r['curve'][0], {'m1': 1.2, 'm2': 5.9, 'n': [1.4001]})

    def test_boiling_parallel_readings(self):
        raw = _xlsx_bytes([
            ['V(乙醇)/mL', 'V(环己烷)/mL', '气相折射率 1', '气相折射率 2',
             '液相折射率 1', '液相折射率 2', '沸点/℃', '大气压/kPa'],
            [20, 0, 1.3565, 1.3565, 1.3564, 1.3566, 78.40, 101.8],
            [19, 1, 1.3695, 1.3687, 1.3576, 1.3576, 75.60, 101.7],
        ])
        r = self.ti.parse_bytes(raw, '沸点表.xlsx')
        self.assertEqual(r['curve'], [])
        self.assertEqual(len(r['boiling']), 2)
        self.assertEqual(r['boiling'][0], {
            'v_ethanol': 20.0, 'v_cyclohexane': 0.0,
            'n_g': [1.3565, 1.3565], 'n_l': [1.3564, 1.3566],
            'T_c': 78.4, 'p_kpa': 101.8,
        })

    def test_pure_components_by_zero_mass(self):
        """表里用 m=0 的两行表示纯组分：不能当成滴瓶（纯乙醇会算成 x=NaN）。"""
        raw = _xlsx_bytes([
            ['m环己烷', 'm乙醇', '折射率'],
            [7.0, 0, 1.4203],      # 纯环己烷
            [6.1514, 0.7664, 1.4113],
            [0, 7.0, 1.3565],      # 纯乙醇
        ])
        r = self.ti.parse_bytes(raw, '含纯组分.xlsx')
        self.assertEqual(r['curve'], [{'m1': 0.7664, 'm2': 6.1514, 'n': [1.4113]}])
        self.assertEqual(r['pure'], {'n_cyclohexane': 1.4203,
                                     'n_ethanol': 1.3565})

    def test_pure_components_by_label(self):
        raw = _xlsx_bytes([
            ['样品', 'm乙醇/g', 'm环己烷/g', 'n'],
            ['纯环己烷', 0, 7.0, 1.4203],
            ['纯乙醇', 7.0, 0, 1.3565],
            ['1 号瓶', 0.7664, 6.1514, 1.4113],
        ])
        r = self.ti.parse_bytes(raw, '带名称列.xlsx')
        self.assertEqual(r['pure'], {'n_cyclohexane': 1.4203,
                                     'n_ethanol': 1.3565})
        self.assertEqual(len(r['curve']), 1)

    def test_gbk_csv(self):
        text = '序号,环己烷质量,乙醇质量,折射率\n1,6.1514,0.7664,1.4021\n'
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, '数据.csv')
            with open(path, 'wb') as fh:
                fh.write(text.encode('gbk'))
            r = self.ti.parse_file(path)
        self.assertEqual(r['curve'], [{'m1': 0.7664, 'm2': 6.1514, 'n': [1.4021]}])

    def test_unknown_headers_raise_with_hint(self):
        raw = _xlsx_bytes([['foo', 'bar'], [1, 2], [3, 4]])
        with self.assertRaises(self.ti.TableImportError) as ctx:
            self.ti.parse_bytes(raw, 'bad.xlsx')
        msg = str(ctx.exception)
        self.assertIn('已认识的列名', msg)
        self.assertIn('环己烷', msg)

    def test_old_xls_rejected(self):
        with self.assertRaises(self.ti.TableImportError) as ctx:
            self.ti.parse_bytes(b'xx', 'a.xls')
        self.assertIn('另存为', str(ctx.exception))

    def test_only_index_column_is_not_a_table(self):
        raw = _xlsx_bytes([['序号'], [1], [2]])
        with self.assertRaises(self.ti.TableImportError):
            self.ti.parse_bytes(raw, 'only_index.xlsx')


class ImportEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.srv = load_module('双液系工具', 'server')
        cls.tmp = tempfile.TemporaryDirectory()
        cls._saved_data_file = cls.srv.DATA_FILE
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), cls.srv.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.thread.join(timeout=10)
        cls.srv.DATA_FILE = cls._saved_data_file
        cls.srv.STATE.update(analysis=None, config=None, data=None, key=None)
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
        try:
            with urllib.request.urlopen(req, body, timeout=60) as r:
                return r.status, json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode('utf-8'))

    def test_import_by_path(self):
        status, r = self._json('POST', '/api/import_table',
                               {'path': str(FIXTURE)})
        self.assertEqual(status, 200)
        self.assertTrue(r['ok'], r)
        self.assertEqual(len(r['curve']), 8)
        self.assertEqual(r['curve'][0]['m2'], 6.1514)

    def test_import_by_base64(self):
        raw = FIXTURE.read_bytes()
        status, r = self._json('POST', '/api/import_table', {
            'name': '标准曲线.xlsx',
            'b64': base64.b64encode(raw).decode('ascii'),
        })
        self.assertEqual(status, 200)
        self.assertTrue(r['ok'], r)
        self.assertEqual(len(r['curve']), 8)

    def test_import_does_not_touch_state(self):
        status, before = self._json('GET', '/api/state')
        self.assertEqual(status, 200)
        self._json('POST', '/api/import_table', {'path': str(FIXTURE)})
        status, after = self._json('GET', '/api/state')
        self.assertEqual(before['data'], after['data'],
                         '/api/import_table 不该改 STATE 里的数据')
        self.assertFalse(os.path.exists(self.srv.DATA_FILE),
                         '/api/import_table 不该写盘')

    def test_missing_file_reports_error(self):
        status, r = self._json('POST', '/api/import_table',
                               {'path': os.path.join(self.tmp.name, '无.xlsx')})
        self.assertEqual(status, 200)
        self.assertFalse(r['ok'])
        self.assertIn('找不到文件', r['error'])

    def test_no_source_reports_error(self):
        status, r = self._json('POST', '/api/import_table', {})
        self.assertFalse(r['ok'])
        self.assertIn('path', r['error'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
