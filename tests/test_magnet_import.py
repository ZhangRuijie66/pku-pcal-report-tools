# -*- coding: utf-8 -*-
"""磁化率：导出的数据表回读（pcal/exportdata + pcak/importdata）的回归测试。

为什么单列一个文件（照表面吸附 test_adsorption_import 的结构）：这条链路的
失败模式**全是静默的**——少读一个样品、温度沿用旧值、结果表的 χ 被当成
实测值带回来，界面都不报错，只是报告里的数字悄悄变了。所以每条用例都
对比「回读前后的原始字段 / 重新分析的结果」。

⚠ sys.modules 快照/还原（2026-11-09 硬教训，同 test_kinetics_import）：
本模块 server.py 有 ``sys.path.insert(0, ROOT)`` + ``from pcal import …``，
导入它会把**磁化率的 pcal** 以裸包名留在 sys.modules 里；同进程后跑的别的
工具 server 再 ``from pcal import xxx`` 就会拿到错的包 → ImportError。
导入前后快照、收尾时清掉新出现的裸 pcal（唯一别名 pcal_test_* 不受影响）。

用例覆盖（三条设计口径）：
  · 口径 1 数量：样品个数不写死（多一个自定义样品、少一个未知样都读得回）；
  · 口径 2 只认导出格式：表头对不上报错并列出认识的列名；改名可辨认；
  · 口径 3 换算值不当实测：结果表 χ/M 改动不污染回读，只出一致性提醒。
"""
from __future__ import annotations

import base64
import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support                                        # noqa: E402

TOOL = '磁化率工具'


def _cfg():
    return {'student_name': '测试员', 'student_id': '0000000000',
            'group': '甲', 'group_no': '3', 'date': '2026-11-19',
            'room_temp': 22.5, 'pressure': 101.3,
            'data_dir': ''}


class DataTableRoundTripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.magnetic = support.load_module(TOOL, 'magnetic')
        cls.analysis = support.load_module(TOOL, 'analysis')
        cls.exportdata = support.load_module(TOOL, 'exportdata')
        cls.importdata = support.load_module(TOOL, 'importdata')

    @classmethod
    def tearDownClass(cls):
        for name in [m for m in sys.modules if m not in cls._mods_before]:
            if name == 'pcal' or name.startswith('pcal.'):
                del sys.modules[name]

    # ------------------------------------------------------------ 工具
    def _data(self, **kw):
        d = copy.deepcopy(self.magnetic.sample_data())
        d.update(kw)
        return d

    def _roundtrip(self, data, cfg, fmt='xlsx', base=None):
        an = self.analysis.run_analysis(data)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ('t.' + fmt)
            self.exportdata.write(str(path), data, cfg, fmt, an=an)
            res = self.importdata.read(path.name, path.read_bytes(),
                                       base if base is not None else data)
        return an, res

    def _assert_raw_equal(self, res, data, label=''):
        """可回读字段逐位一致：温度 + 每一项 m_zero/m_field（口径 1/2 的底线，
        专门防「回读后沿用旧值」——字段级断言，不许用整体 dict 对比糊弄）。"""
        self.assertAlmostEqual(res['data']['temperature_C'],
                               data['temperature_C'], places=9,
                               msg='%s：温度回读后变了' % label)
        for key in ('tube', 'mohr_salt'):
            self.assertAlmostEqual(res['data'][key]['m_zero'],
                                   data[key]['m_zero'], places=9,
                                   msg='%s：%s m_zero 回读后变了' % (label, key))
            self.assertAlmostEqual(res['data'][key]['m_field'],
                                   data[key]['m_field'], places=9,
                                   msg='%s：%s m_field 回读后变了' % (label, key))
        seen = set()
        for key, val in data.items():
            if key in ('temperature_C', 'tube', 'mohr_salt') or \
                    not isinstance(val, dict):
                continue
            seen.add(key)
            self.assertIn(key, res['data'], '%s：样品 %s 没读回来' % (label, key))
            self.assertAlmostEqual(res['data'][key]['m_zero'], val['m_zero'],
                                   places=9, msg='%s：%s m_zero 变了' % (label, key))
            self.assertAlmostEqual(res['data'][key]['m_field'], val['m_field'],
                                   places=9, msg='%s：%s m_field 变了' % (label, key))
        self.assertTrue(seen, '示例数据里没有任何样品行，测试失效')

    def _assert_an_equal(self, an1, an2, label=''):
        self.assertAlmostEqual(an1['temperature_K'], an2['temperature_K'],
                               places=9, msg='%s：T_K 回读后变了' % label)
        self.assertAlmostEqual(an1['chi_std'], an2['chi_std'], places=15,
                               msg='%s：χ_标 回读后变了' % label)
        for name, s1 in an1['samples'].items():
            s2 = an2['samples'].get(name)
            self.assertIsNotNone(s2, '%s：样品 %s 回读后没了' % (label, name))
            self.assertAlmostEqual(s1['delta_m'], s2['delta_m'], places=9)
            self.assertAlmostEqual(s1['chi_mass'], s2['chi_mass'], places=15)
            if s1['chi_m'] is not None:
                self.assertAlmostEqual(s1['chi_m'], s2['chi_m'], places=15)
                self.assertEqual(s1['mu'] is None, s2['mu'] is None)

    # ------------------------------------------------------------ 往返（口径 1）
    def test_xlsx_roundtrip_fields_exact(self):
        """xlsx 导出→回读：全部可回读字段逐位一致（温度/空管/标样/各样品）。"""
        data = self._data()
        an1, res = self._roundtrip(data, _cfg())
        self.assertEqual(res['info']['format'], 'xlsx')
        self.assertEqual(res['info']['sheets'], ['说明', '称量读数', '结果'])
        self._assert_raw_equal(res, data, 'xlsx')
        an2 = self.analysis.run_analysis(res['data'])
        self._assert_an_equal(an1, an2, 'xlsx')

    def test_config_roundtrip(self):
        """封面 + 室温/压强从「说明」表回读到 config（白名单键）。"""
        _, res = self._roundtrip(self._data(), _cfg())
        got = res['config']
        for key in ('student_name', 'student_id', 'group', 'group_no', 'date'):
            self.assertEqual(got.get(key), _cfg()[key],
                             '%s 没从说明表回读' % key)
        self.assertAlmostEqual(got.get('room_temp'), 22.5, places=9)
        self.assertAlmostEqual(got.get('pressure'), 101.3, places=9)
        self.assertNotIn('data_dir', got, '数据目录绝不从表回填（会静默挪走存盘位置）')
        # 温度是 data 项，不能混进 config（放错边 = 静默不生效）
        self.assertNotIn('temperature_C', got, 'temperature_C 属于 data 不是 config')
        self.assertIn('temperature_C', res['data'])

    def test_sample_count_not_fixed(self):
        """样品个数不写死：多加一个自定义样品也要进表、也要读得回。"""
        data = self._data()
        data['自定义样'] = {'m_zero': 9.1234, 'm_field': 9.2345}
        _, res = self._roundtrip(data, _cfg())
        self.assertIn('自定义样', res['data'])
        self.assertAlmostEqual(res['data']['自定义样']['m_zero'], 9.1234, places=9)
        self.assertAlmostEqual(res['data']['自定义样']['m_field'], 9.2345, places=9)
        self._assert_raw_equal(res, data, '自定义样')

    def test_missing_items_keep_current(self):
        """表里没有的项沿用 payload/当前值：缺未知样 → 保留 base，不清空。"""
        data = self._data()
        del data['未知样']
        base = self._data()          # 当前界面上有未知样
        _, res = self._roundtrip(data, _cfg(), base=base)
        self.assertAlmostEqual(res['data']['未知样']['m_zero'],
                               base['未知样']['m_zero'], places=9)
        self.assertAlmostEqual(res['data']['未知样']['m_field'],
                               base['未知样']['m_field'], places=9)

    def test_extra_base_items_survive(self):
        """base 里有、表里没有的其它键原样保留（纯读，绝不静默清空）。"""
        data = self._data()
        base = self._data()
        base['备注框'] = 'hello'
        _, res = self._roundtrip(data, _cfg(), base=base)
        self.assertEqual(res['data'].get('备注框'), 'hello')

    # ------------------------------------------------------------ 口径 3
    def test_derived_values_not_reimported(self):
        """结果表全是换算值：改 χ/Δm/M 不污染回读数据；回读后重算逐位不变。"""
        import openpyxl
        data = self._data()
        cfg = _cfg()
        an1 = self.analysis.run_analysis(data)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 't.xlsx'
            self.exportdata.write(str(path), data, cfg, 'xlsx', an=an1)
            wb = openpyxl.load_workbook(str(path))
            ws = wb['结果']
            for row in ws.iter_rows(min_row=2):
                if row[0].value == '硫酸铜':
                    row[3].value = 9.9            # Δm 扣空管
                    row[5].value = 123.0          # χ_m —— 荒谬值
                    row[1].value = 999.0          # M —— 与内核常数不符
            wb.save(str(path))
            res = self.importdata.read('t.xlsx', path.read_bytes(), data)
        # 回读数据里只有原始称量：不含任何换算值字段
        for key, val in res['data'].items():
            if isinstance(val, dict):
                self.assertEqual(sorted(val.keys()), ['m_field', 'm_zero'],
                                 '样品 %s 带回了换算值：%r' % (key, val))
        self.assertNotIn('chi_m', res['data'])
        self.assertNotIn('delta_m', res['data'])
        # 重算结果与导出前逐位一致（内核不认结果表里的假 χ）
        an2 = self.analysis.run_analysis(res['data'])
        self._assert_an_equal(an1, an2, '结果表被改')
        self.assertTrue(any('M' in w and '内核' in w for w in res['warnings']),
                        'M 与内核常数不一致应有提醒：%r' % res['warnings'])

    # ------------------------------------------------------------ 口径 2
    def test_renamed_sheet_detected(self):
        """工作表被改名也要按表头认出来，并在 warnings 里说明。"""
        import openpyxl
        data = self._data()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'a.xlsx'
            self.exportdata.write(str(src), data, _cfg(), 'xlsx',
                                  an=self.analysis.run_analysis(data))
            wb = openpyxl.load_workbook(str(src))
            wb['称量读数'].title = 'Sheet1'
            dst = Path(tmp) / 'b.xlsx'
            wb.save(str(dst))
            res = self.importdata.read('b.xlsx', dst.read_bytes(), data)
        self._assert_raw_equal(res, data, '改名')
        self.assertTrue(any('改名' in w for w in res['warnings']), res['warnings'])

    def test_garbage_raises_with_known_columns(self):
        """不是数据表就明确报错，并列出认识哪些列名，绝不静默填近似值。"""
        with self.assertRaises(self.importdata.ImportDataError) as ctx:
            self.importdata.read('bad.xlsx', b'PK\x03\x04garbage', None)
        with self.assertRaises(self.importdata.ImportDataError) as ctx2:
            self.importdata.read('bad.csv',
                                 '名称,值\nA,1\nB,2\n'.encode('utf-8'), None)
        self.assertIn('项目', str(ctx2.exception))   # 报错要列出认识的列名

    def test_filename_without_extension(self):
        """文件名没后缀时按内容头判格式（zip → xlsx）。"""
        data = self._data()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'x.xlsx'
            self.exportdata.write(str(path), data, _cfg(), 'xlsx',
                                  an=self.analysis.run_analysis(data))
            raw = path.read_bytes()
        res = self.importdata.read('未命名-数据', raw, data)
        self.assertEqual(res['info']['format'], 'xlsx')
        self._assert_raw_equal(res, data, '无后缀')

    def test_info_sheet_missing_warns(self):
        """说明表缺失 → 封面/温度沿用当前值，读数照常回读，并给 warning。"""
        import openpyxl
        data = self._data()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'a.xlsx'
            self.exportdata.write(str(src), data, _cfg(), 'xlsx',
                                  an=self.analysis.run_analysis(data))
            wb = openpyxl.load_workbook(str(src))
            wb.remove(wb['说明'])
            dst = Path(tmp) / 'b.xlsx'
            wb.save(str(dst))
            res = self.importdata.read('b.xlsx', dst.read_bytes(), data)
        self.assertEqual(res['config'], {})
        self.assertTrue(any('说明' in w for w in res['warnings']), res['warnings'])
        self._assert_raw_equal(res, data, '缺说明表')

    # ------------------------------------------------------------ csv
    def test_csv_roundtrip(self):
        """csv 长表：温度 + 全部读数回读一致；封面沿用当前值并给出 warning。"""
        data = self._data()
        cfg = _cfg()
        an1, res = self._roundtrip(data, cfg, fmt='csv')
        self.assertEqual(res['info']['format'], 'csv')
        self._assert_raw_equal(res, data, 'csv')
        an2 = self.analysis.run_analysis(res['data'])
        self._assert_an_equal(an1, an2, 'csv')
        self.assertEqual(res['config'], {}, 'csv 无说明表，config 应为空')
        self.assertTrue(any('csv' in w for w in res['warnings']), res['warnings'])

    def test_csv_rejects_foreign_header(self):
        with self.assertRaises(self.importdata.ImportDataError):
            self.importdata.read('other.csv',
                                 'x,y\n1,2\n'.encode('gbk'), self._data())

    def test_csv_gbk_decodes(self):
        """csv 用 utf-8-sig / gbk 依次尝试：GBK 编码的导出表也能读。"""
        data = self._data()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 't.csv'
            self.exportdata.write(str(path), data, _cfg(), 'csv')
            utf8 = path.read_bytes()
            path.write_bytes(utf8.decode('utf-8-sig').encode('gbk'))
            res = self.importdata.read('t.csv', path.read_bytes(), data)
        self._assert_raw_equal(res, data, 'gbk csv')


class ServerImportExportTests(unittest.TestCase):
    """server 层：_export_data / _import_table / _merge_config 的契约。"""

    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.srv = support.load_module(TOOL, 'server')
        cls.magnetic = support.load_module(TOOL, 'magnetic')
        cls.analysis = support.load_module(TOOL, 'analysis')

    @classmethod
    def tearDownClass(cls):
        for name in [m for m in sys.modules if m not in cls._mods_before]:
            if name == 'pcal' or name.startswith('pcal.'):
                del sys.modules[name]

    def test_export_then_import_endpoints_shape(self):
        srv = self.srv
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(srv, 'OUT_DIR', tmp):
                cfg = dict(_cfg(), data_dir=tmp)
                data = copy.deepcopy(self.magnetic.sample_data())
                r = srv._export_data(cfg, data, 'xlsx')
                self.assertTrue(r['ok'])
                self.assertEqual(set(r), {'ok', 'path', 'fmt', 'note'})
                self.assertEqual(r['fmt'], 'xlsx')
                self.assertEqual(Path(r['path']).name,
                                 '0000000000-测试员-磁化率-数据.xlsx')
                raw = Path(r['path']).read_bytes()
                # 纯读防线：任何落盘口子被调用就直接炸
                with mock.patch.object(srv, 'save_data',
                                       side_effect=AssertionError('回写了数据文件')), \
                     mock.patch.object(srv, 'save_settings',
                                       side_effect=AssertionError('回写了 settings')):
                    res = srv._import_table(
                        {'b64': base64.b64encode(raw).decode('ascii'),
                         'name': Path(r['path']).name,
                         'data': data, 'config': cfg}, cfg)
                self.assertTrue(res['ok'])
                self.assertEqual(set(res),
                                 {'ok', 'name', 'data', 'config', 'info', 'warnings'})
                self.assertAlmostEqual(res['data']['tube']['m_zero'], 8.3660, places=9)
                self.assertAlmostEqual(res['data']['未知样']['m_field'],
                                       10.4972, places=9)
                self.assertAlmostEqual(res['config']['room_temp'], 22.5, places=9)
                self.assertEqual(res['config']['data_dir'], tmp,
                                 '数据目录必须沿用当前值，不被表携带')
                rc = srv._export_data(cfg, data, 'csv')
                self.assertEqual(rc['fmt'], 'csv')
                self.assertTrue(Path(rc['path']).exists())

    def test_merge_config_whitelist(self):
        srv = self.srv
        base = srv.default_config()
        merged = srv._merge_config(base, {'room_temp': '20.0', 'bogus': 1,
                                          'data_dir': '/somewhere/else',
                                          'student_name': None, 'group_no': 5})
        self.assertAlmostEqual(merged['room_temp'], 20.0, places=9)
        self.assertNotIn('bogus', merged)
        self.assertEqual(merged['data_dir'], base['data_dir'])
        self.assertEqual(merged['student_name'], '')
        self.assertEqual(merged['group_no'], '5')
        bad = srv._merge_config(srv.default_config(), {'room_temp': 'abc'})
        self.assertIsNone(bad['room_temp'])

    def test_fileb64_paths_and_whitelist(self):
        """GET /api/fileb64 语义：限数据目录内 + DATA_EXTS 白名单 + 体积上限 + 拒绝 ../。"""
        srv = self.srv
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / 'x.xlsx'
            good.write_bytes(b'PK\x03\x04dummy')
            q = {'dir': [tmp]}

            def ask(rel):
                return srv._file_b64(dict(q, rel=[rel]))

            r = ask('x.xlsx')
            self.assertTrue(r['ok'])
            self.assertEqual(r['name'], 'x.xlsx')
            self.assertIn('dir', r)
            self.assertFalse(ask('../outside.txt')['ok'], '../ 必须被拒绝')
            self.assertFalse(ask('x.exe')['ok'], '非 DATA_EXTS 白名单必须拒绝')
            self.assertFalse(ask('nope.xlsx')['ok'])
            big = Path(tmp) / 'big.csv'
            big.write_bytes(b'a' * (srv.MAX_BODY_BYTES + 10))
            self.assertIn('太大', ask('big.csv')['error'])


if __name__ == '__main__':
    unittest.main()
