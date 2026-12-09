# -*- coding: utf-8 -*-
"""偶极矩：导出的数据表回读（pcal/exportdata.py + pcal/importdata.py）的回归测试。

仿照 test_adsorption_import.py（表面吸附，2026-11-19 v1.3.8 验收）的结构，
按偶极矩的数据模型适配：这条链路的失败模式**全是静默的**——
读少一列、把 x/ε 换算列当实测列、说明表里某项漏掉后沿用旧值，界面都不报错，
只是报告里的数字悄悄变了。所以每条用例都对「回读前后的输入逐字段」+
「回读后重算的 μ 等最终量」双重比对。

用例覆盖：
  · 数量：浓度组 3 / 8、平行电容读数 1 / 4、平行密度读数 1 / 2、
    C′空 / m_w 三个标量列表；
  · 口径：换算值（x、ε、「结果」表）不当实测回读；缺失项沿用当前值并告警；
  · 路径：文件名不带后缀、工作表被改名、课程表/坏文件明确报错并指路入口；
  · 端点：/api/export_data → /api/import_table 走真 HTTP（127.0.0.1:0 用完即关），
    且**纯读**不回写 settings.json / 数据 JSON。
"""
from __future__ import annotations

import base64
import copy
import io
import json
import math
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from support import drop_bare_pcal, load_module

# 必须带 sys.modules 隔离：本文件把某工具的 pcal 以裸包名载入后
# （server 里 `from pcal import …`），后面的模块会拿到错的 pcal。
# 反过来，**别人**留在 sys.modules 里的裸 pcal 也会让本文件导入 server 时
# 拿到别家的 pcal。见 test_echem_assign / test_kinetics_import / test_vapor_read
# 的同一段（§28.5），照抄其快照/还原模式。
_MODS = None


def setUpModule():
    global _MODS
    drop_bare_pcal()                 # 清掉前面文件留下的裸 pcal
    _MODS = set(sys.modules)


def tearDownModule():
    drop_bare_pcal(_MODS)


class DataTableRoundTripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dipole = load_module('偶极矩工具', 'dipole')
        cls.analysis = load_module('偶极矩工具', 'analysis')
        cls.exportdata = load_module('偶极矩工具', 'exportdata')
        cls.importdata = load_module('偶极矩工具', 'importdata')

    # ------------------------------------------------------------ 工具
    def _cfg(self, **kw):
        cfg = self.analysis.default_config()
        cfg.update(dict(student_name='测试甲', student_id='T0000001',
                        group='3', group_no='8', date='2026-11-30',
                        room_temp=20.7, pressure=102.2))
        cfg.update(kw)
        return cfg

    def _data(self, **kw):
        """示例数据（2025 参考基准）的深拷贝，可按关键字替换局部字段。"""
        d = copy.deepcopy(self.dipole.sample_data())
        for key, val in kw.items():
            if key == 'c_empty':
                d['c_empty'] = list(val)
            elif key == 'solutions':
                d['solutions'] = val
            elif key == 'mw':
                d['pycno']['mw'] = list(val)
            elif key == 'cyclo_c':
                d['cyclo']['c_sample'] = list(val)
            else:
                d[key] = val
        return d

    def _sols(self, n):
        """n 组溶液：不足复制示例、多了造新组（m₁/ρ/C′ 各不相同）。"""
        base = copy.deepcopy(self.dipole.sample_data()['solutions'])
        if n <= len(base):
            return base[:n]
        out = base[:]
        for i in range(len(base), n):
            s = copy.deepcopy(base[i % len(base)])
            s['m1'] = round(s['m1'] + 0.13 * (i + 1), 3)
            # ρ 现在是平行读数列表：新组按位加增量，保持列表形状
            s['rho'] = [round(v + 0.00002 * (i + 1), 6) for v in s['rho']]
            s['c_sample'] = [round(v + 0.05 * (i + 1), 2) for v in s['c_sample']]
            out.append(s)
        return out

    def _parallel(self, d, k):
        """把每组 C′样 平行读数改成 k 次（多了截尾、少了按 +0.01 递增补齐）。"""
        for s in d['solutions']:
            cs = list(s['c_sample'])
            while len(cs) < k:
                cs.append(round(cs[-1] + 0.01, 3))
            s['c_sample'] = cs[:k]
        return d

    def _parallel_rho(self, d, k):
        """把**密度**平行读数改成 k 次：环己烷、正丁醇 ρ(DE45)、每组溶液都算。
        多了截尾、少了按 +0.00001 递增补齐（6 位小数内导出/回读逐位无损）。"""
        def scale(vals):
            vals = list(vals or [])
            while len(vals) < k:
                vals.append(round(vals[-1] + 0.00001, 6))
            return vals[:k]
        d['cyclo']['rho'] = scale(d['cyclo']['rho'])
        d['butanol']['rho_de45'] = scale(d['butanol']['rho_de45'])
        for s in d['solutions']:
            s['rho'] = scale(s['rho'])
        return d

    def _an(self, data, cfg):
        dn = self.dipole.normalize_data(data)
        return self.exportdata.attach(self.dipole.analyze(dn, cfg), dn, cfg)

    def _roundtrip(self, data, cfg, fmt='xlsx', base=None):
        an = self._an(data, cfg)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ('t.' + fmt)
            self.exportdata.write(an, str(path), fmt)
            res = self.importdata.read(path.name, path.read_bytes(),
                                       base if base is not None
                                       else self.dipole.normalize_data(data))
        cfg2 = dict(cfg)
        cfg2.update(res['config'])
        return an, self.dipole.analyze(res['data'], cfg2), res

    def _assert_inputs_identical(self, d1, d2, label=''):
        """可回读字段**逐个**比对——防「回读后沿用旧值」（静默假通过）。"""
        self.assertEqual(d1['T'], d2['T'], '%s T' % label)
        self.assertEqual(d1['c_empty'], d2['c_empty'], '%s c_empty' % label)
        self.assertEqual(d1['cyclo']['rho'], d2['cyclo']['rho'], '%s 环己烷ρ' % label)
        self.assertEqual(d1['cyclo']['c_sample'], d2['cyclo']['c_sample'],
                         '%s 环己烷C′' % label)
        self.assertEqual(d1['butanol']['rho_de45'], d2['butanol']['rho_de45'],
                         '%s 正丁醇ρ' % label)
        self.assertEqual(d1['butanol']['n'], d2['butanol']['n'], '%s n_D' % label)
        for key in ('m0', 'mB'):
            self.assertEqual(d1['pycno'][key], d2['pycno'][key],
                             '%s 比重瓶%s' % (label, key))
        self.assertEqual(d1['pycno']['mw'], d2['pycno']['mw'], '%s 比重瓶mw' % label)
        self.assertEqual(len(d1['solutions']), len(d2['solutions']),
                         '%s 组数' % label)
        for a, b in zip(d1['solutions'], d2['solutions']):
            self.assertEqual(a['m1'], b['m1'], '%s m₁' % label)
            self.assertEqual(a['m2'], b['m2'], '%s m₂' % label)
            self.assertEqual(a['rho'], b['rho'], '%s ρ' % label)
            self.assertEqual(a['c_sample'], b['c_sample'], '%s C′样' % label)

    def _assert_cfg_identical(self, cfg, res, label=''):
        for key in ('report_title', 'student_name', 'student_id', 'group',
                    'group_no', 'date', 'room_temp', 'pressure', 'M1', 'M2',
                    'lit_mu', 'sigma_n', 'sigma_rho2', 'sigma_c_check',
                    'sigma_T_check', 'P_atom_frac'):
            self.assertIn(key, res['config'], '%s：config 缺 %s' % (label, key))
            self.assertEqual(res['config'][key], cfg[key],
                             '%s：%s 回读后变了（%r → %r）'
                             % (label, key, cfg[key], res['config'][key]))

    def _assert_same_results(self, a1, a2, label=''):
        for name in ('mu', 's_mu', 'P_inf', 's_P', 'R_molar', 's_R',
                     'a', 's_a', 'eps1', 'b', 'rho1', 'C0', 'C_dist',
                     'eps_cyc', 'rhoB_pyc'):
            x, y = a1[name], a2[name]
            if isinstance(x, float) and math.isnan(x):
                self.assertTrue(isinstance(y, float) and math.isnan(y),
                                '%s %s: %r vs %r' % (label, name, x, y))
                continue
            self.assertAlmostEqual(
                x, y, places=15,
                msg='%s：%s 回读后变了（%r → %r）' % (label, name, x, y))

    # ------------------------------------------------------------ 逐字段往返
    def test_xlsx_roundtrip_fields_and_results(self):
        """xlsx：全部可回读字段逐个一致，且回读后重算的 μ 与导出前逐位一致。"""
        cfg = self._cfg()
        an1, an2, res = self._roundtrip(self._data(), cfg, 'xlsx')
        self._assert_inputs_identical(self.dipole.normalize_data(self._data()),
                                      res['data'], 'xlsx')
        self._assert_cfg_identical(cfg, res, 'xlsx')
        self.assertEqual(res['info']['format'], 'xlsx')
        self.assertEqual(res['info']['counts'], {'solutions': 5})
        self.assertFalse(res['warnings'], res['warnings'])
        self.assertEqual(an2['mu'], an1['mu'])          # 逐位（不是约等）
        self.assertEqual(an2['s_mu'], an1['s_mu'])
        self._assert_same_results(an1, an2, 'xlsx')

    def test_csv_roundtrip_fields_and_results(self):
        """csv 长表：同样**无损**回读（与表面吸附的均值宽表 csv 不同）。"""
        cfg = self._cfg(lit_mu=1.65, sigma_n=0.0003)
        an1, an2, res = self._roundtrip(self._data(), cfg, 'csv')
        self._assert_inputs_identical(self.dipole.normalize_data(self._data()),
                                      res['data'], 'csv')
        self._assert_cfg_identical(cfg, res, 'csv')
        self.assertEqual(res['info']['format'], 'csv')
        self.assertEqual(an2['mu'], an1['mu'])
        self._assert_same_results(an1, an2, 'csv')

    def test_scalar_readings_lists_roundtrip(self):
        """C′空 / m_w / 环己烷 C′样 各 3 个读数：说明表里用分隔符串也逐个保真。"""
        data = self._data(c_empty=[4.05, 4.06, 4.05], mw=[25.555, 25.56, 25.553],
                          cyclo_c=[6.51, 6.52, 6.5])
        _an1, _an2, res = self._roundtrip(data, self._cfg(), 'xlsx')
        d = res['data']
        self.assertEqual(d['c_empty'], [4.05, 4.06, 4.05])
        self.assertEqual(d['pycno']['mw'], [25.555, 25.56, 25.553])
        self.assertEqual(d['cyclo']['c_sample'], [6.51, 6.52, 6.5])
        self.assertEqual(res['info']['repeat']['c_empty'], 3)

    # ------------------------------------------------------------ 数量
    def test_concentration_counts_not_hardcoded(self):
        """浓度组数 3 / 8：行数与读数都按表内容来，不假定 5 组。"""
        for n in (3, 8):
            data = self._data(solutions=self._sols(n))
            an1, an2, res = self._roundtrip(data, self._cfg(), 'xlsx')
            self.assertEqual(res['info']['counts'], {'solutions': n},
                             'n=%d' % n)
            self._assert_inputs_identical(self.dipole.normalize_data(data),
                                          res['data'], 'n=%d' % n)
            self._assert_same_results(an1, an2, 'n=%d' % n)

    def test_parallel_readings_count_from_header(self):
        """平行 1 / 4 次：C′样 列数由数据决定、由表头数字读回（口径 1）。"""
        for k in (1, 4):
            data = self._parallel(self._data(), k)
            headers = self.exportdata.solution_headers(
                self._an(data, self._cfg()))
            self.assertEqual(
                [h for h in headers if h.startswith('C′样')],
                ['C′样%d /pF' % (j + 1) for j in range(k)], 'k=%d' % k)
            _an1, _an2, res = self._roundtrip(data, self._cfg(), 'xlsx')
            self.assertEqual(res['info']['repeat']['solutions'], k, 'k=%d' % k)
            for s in res['data']['solutions']:
                self.assertEqual(len(s['c_sample']), k, 'k=%d' % k)

    def test_density_readings_roundtrip(self):
        """密度是平行读数（2026-12-09 口径）：1 / 2 次读数都按表头数字还原成
        同长度列表，xlsx 与 csv 都逐字段无损；1 次读数的表与旧版单列 ρ 同形。"""
        for k in (1, 2):
            data = self._parallel_rho(self._data(), k)
            headers = self.exportdata.solution_headers(
                self._an(data, self._cfg()))
            rho_cols = [h for h in headers if h.startswith('ρ')]
            self.assertEqual(
                rho_cols,
                ['ρ /(g·cm⁻³)'] if k == 1
                else ['ρ%d /(g·cm⁻³)' % (j + 1) for j in range(k)], 'k=%d' % k)
            for fmt in ('xlsx', 'csv'):
                label = 'k=%d %s' % (k, fmt)
                an1, an2, res = self._roundtrip(data, self._cfg(), fmt)
                self._assert_inputs_identical(self.dipole.normalize_data(data),
                                              res['data'], label)
                d = res['data']
                self.assertEqual(d['cyclo']['rho'],
                                 self.dipole.normalize_data(data)['cyclo']['rho'],
                                 '%s 环己烷ρ 列表长度' % label)
                self.assertEqual(len(d['butanol']['rho_de45']), k,
                                 '%s 正丁醇ρ 列表长度' % label)
                for s in d['solutions']:
                    self.assertEqual(len(s['rho']), k, '%s 每组 ρ 读数个数' % label)
                self.assertEqual(res['info']['repeat']['rho'], k, label)
                self.assertEqual(an2['mu'], an1['mu'], '%s μ 逐位' % label)

    def test_old_single_value_density_still_reads(self):
        """向后兼容：旧版导出（说明表 ρ 是单个数字、溶液表只有一列 ρ）
        必须照样读回，且读回来是**长度 1 的列表**、数值不丢。"""
        import openpyxl
        data, cfg = self._data(), self._cfg()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'old.xlsx'
            self.exportdata.write(self._an(data, cfg), str(src), 'xlsx')
            # 手动把 ρ 列表退化回旧版形态：说明表两行写成单个数字，
            # 溶液表本来就是单列 ρ（k=1 的导出与旧版同形），不用动。
            wb = openpyxl.load_workbook(str(src))
            ws = wb['说明']
            for row in range(2, ws.max_row + 1):
                label = str(ws.cell(row=row, column=1).value or '')
                if label.startswith('环己烷 ρ') or label.startswith('正丁醇 ρ'):
                    cell = ws.cell(row=row, column=2)
                    cell.value = float(str(cell.value))
            wb.save(str(src))
            res = self.importdata.read('old.xlsx', src.read_bytes(),
                                       self.dipole.normalize_data(data))
        self.assertEqual(res['data']['cyclo']['rho'], [0.77845])
        self.assertEqual(res['data']['butanol']['rho_de45'], [0.80955])
        for s in res['data']['solutions']:
            self.assertIsInstance(s['rho'], list)
            self.assertEqual(len(s['rho']), 1)
            self.assertIsNotNone(s['rho'][0])

    # ------------------------------------------------------------ 口径
    def test_derived_columns_not_reimported(self):
        """x / ε 列与「结果」表都是换算值：篡改它们不许影响回读与重算（口径 3）。"""
        import openpyxl
        data, cfg = self._data(), self._cfg()
        an1 = self._an(data, cfg)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'a.xlsx'
            self.exportdata.write(an1, str(src), 'xlsx')
            wb = openpyxl.load_workbook(str(src))
            ws = wb['溶液数据']
            for j, h in enumerate(ws[1], 1):
                if str(h.value or '').startswith(('x（', 'ε（')):
                    for row in range(2, ws.max_row + 1):
                        ws.cell(row=row, column=j, value=999.0)
            ws2 = wb['结果']
            for row in range(2, ws2.max_row + 1):
                if str(ws2.cell(row=row, column=1).value or '').startswith('μ'):
                    ws2.cell(row=row, column=2, value=0.0)
            wb.save(str(src))
            res = self.importdata.read('a.xlsx', src.read_bytes(),
                                       self.dipole.normalize_data(data))
        an2 = self.dipole.analyze(res['data'], cfg)
        self._assert_inputs_identical(self.dipole.normalize_data(data),
                                      res['data'], 'tamper')
        self._assert_same_results(an1, an2, 'tamper')

    def test_missing_info_item_keeps_current(self):
        """说明表缺某行（如 C′空）：该项沿用界面当前值，并且**必须告警**。"""
        import openpyxl
        base = self.dipole.normalize_data(self._data(c_empty=[9.99, 9.99]))
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'a.xlsx'
            self.exportdata.write(self._an(self._data(), self._cfg()),
                                  str(src), 'xlsx')
            wb = openpyxl.load_workbook(str(src))
            ws = wb['说明']
            for row in range(2, ws.max_row + 1):
                if str(ws.cell(row=row, column=1).value or '').startswith('C′空'):
                    ws.delete_rows(row)
                    break
            wb.save(str(src))
            res = self.importdata.read('a.xlsx', src.read_bytes(), base)
        self.assertEqual(res['data']['c_empty'], [9.99, 9.99],
                         '缺失项应沿用当前界面值，不是示例默认值')
        self.assertTrue(any('C′空' in w for w in res['warnings']), res['warnings'])

    def test_export_covers_all_backfillable_fields(self):
        """导出表必须覆盖全部可回读字段——防「回读后沿用旧值」的结构性保证。"""
        an = self._an(self._data(), self._cfg())
        sheets = dict((name, (headers, rows))
                      for name, headers, rows in self.exportdata.tables(an))
        info_keys = set(self.importdata._head_key(r[0])
                        for r in sheets['说明'][1])
        missing = [k for k in self.importdata._INFO_MAP if k not in info_keys]
        self.assertEqual(missing, [], '说明表缺行：%s' % missing)
        sol_head = set(self.importdata._head_key(h)
                       for h in sheets['溶液数据'][0])
        for need in ('m1', 'm2', 'ρ'):
            self.assertIn(need, sol_head)

    def test_data_vs_config_split(self):
        """T/C′空 等属于 data，M₁/σ 假设等属于 config —— 放错边会静默不生效。"""
        res = self._roundtrip(self._data(), self._cfg())[2]
        for key in ('T', 'c_empty', 'solutions', 'butanol', 'pycno'):
            self.assertNotIn(key, res['config'],
                             '%s 不该出现在 config 里（server._coerce 会丢掉）' % key)
        for key in ('M1', 'M2', 'lit_mu', 'sigma_n', 'sigma_rho2',
                    'sigma_c_check', 'sigma_T_check', 'P_atom_frac',
                    'room_temp', 'pressure'):
            self.assertIn(key, res['config'], '%s 应回填到 config' % key)

    def test_incomplete_solution_row_skipped_with_warning(self):
        """某行缺 ρ/读数：跳过该行并告警，绝不留残缺行。

        （v1.5 之前 normalize_data 还会把残缺行按序号回退成示例值——静默造假；
        现在缺的就是 None、残缺行不进拟合并另报「读数不全」，但回读时
        直接把这种行跳掉仍然更干脆，所以这条校验的意图不变。）"""
        import openpyxl
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'a.xlsx'
            self.exportdata.write(self._an(self._data(), self._cfg()),
                                  str(src), 'xlsx')
            wb = openpyxl.load_workbook(str(src))
            ws = wb['溶液数据']
            rho_col = [j for j, h in enumerate(ws[1], 1)
                       if self.importdata._head_key(h.value) == 'ρ'][0]
            # 注意：ws.cell(..., value=None) 在 openpyxl 里是**读**不是清空，
            # 必须显式给 .value 赋 None。
            ws.cell(row=3, column=rho_col).value = None   # 第 2 组缺 ρ
            wb.save(str(src))
            res = self.importdata.read('a.xlsx', src.read_bytes(),
                                       self.dipole.normalize_data(self._data()))
        self.assertEqual(res['info']['counts']['solutions'], 4)
        self.assertTrue(any('跳过' in w for w in res['warnings']), res['warnings'])

    # ------------------------------------------------------------ 兼容/报错
    def test_filename_without_extension(self):
        """文件名没后缀时按内容头判格式（zip → xlsx）。"""
        an = self._an(self._data(), self._cfg())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'x.xlsx'
            self.exportdata.write(an, str(path), 'xlsx')
            raw = path.read_bytes()
        res = self.importdata.read('未命名-数据', raw,
                                   self.dipole.normalize_data(self._data()))
        self.assertEqual(res['info']['format'], 'xlsx')
        self.assertEqual(res['info']['counts'], {'solutions': 5})

    def test_renamed_sheets(self):
        """工作表被改名也要按表头认出来，并在 warnings 里说明。"""
        import openpyxl
        an = self._an(self._data(), self._cfg())
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'a.xlsx'
            self.exportdata.write(an, str(src), 'xlsx')
            wb = openpyxl.load_workbook(str(src))
            wb['说明'].title = 'Sheet1'
            wb['溶液数据'].title = 'Sheet2'
            dst = Path(tmp) / 'b.xlsx'
            wb.save(str(dst))
            res = self.importdata.read('b.xlsx', dst.read_bytes(),
                                       self.dipole.normalize_data(self._data()))
        self.assertEqual(res['info']['counts'], {'solutions': 5})
        self.assertTrue(any('改名' in w for w in res['warnings']), res['warnings'])

    def _course_workbook_bytes(self):
        """仿课程「数据处理2.xlsx」布局的一份工作簿（不是本工具导出的表）。"""
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = '数据处理'
        ws.append(['环己烷', 0.77845, 6.51])
        ws.append(['1', 0.496, 11.488, 0.017, 0.77875, 6.70])
        ws.append(['2', 0.804, 11.501, 0.028, 0.77920, 6.87])
        bio = io.BytesIO()
        wb.save(bio)
        return bio.getvalue()

    def test_rejects_course_and_garbage_files(self):
        """只认导出格式：对不上就报错并列出认识的内容、说明该走哪个入口。"""
        self.assertIn('数据处理2', self.importdata._entry_hint())
        with self.assertRaises(self.importdata.ImportDataError) as ctx:
            self.importdata.read('数据处理2.xlsx', self._course_workbook_bytes(),
                                 None)
        msg = str(ctx.exception)
        self.assertTrue('说明' in msg or '溶液数据' in msg, msg)
        self.assertIn('/api/import', msg)
        with self.assertRaises(self.importdata.ImportDataError):
            self.importdata.read('bad.xlsx', b'PK\x03\x04garbage', None)
        with self.assertRaises(self.importdata.ImportDataError):
            self.importdata.read('bad.csv', 'a,b,c\n1,2,3\n'.encode('utf-8'), None)
        with self.assertRaises(self.importdata.ImportDataError):
            self.importdata.read('empty.csv', b'', None)


class ServerEndpointTests(unittest.TestCase):
    """端点级验收：/api/export_data → /api/import_table 走真 HTTP 往返，
    并且 import_table 是**纯读**（不写 settings.json / 数据 JSON）。

    ⚠ 导入 server 必须带 sys.modules 快照/还原（2026-11-09 硬教训，见 support）：
    server 的 ``sys.path.insert(0, ROOT)`` + ``from pcal import …`` 会把本工具的
    pcal 以**裸包名**注册进 sys.modules，别的工具随后导入就串味。
    """

    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.srv = load_module('偶极矩工具', 'server')

    @classmethod
    def tearDownClass(cls):
        for name in [m for m in sys.modules if m not in cls._mods_before]:
            if name == 'pcal' or name.startswith('pcal.'):
                del sys.modules[name]

    def setUp(self):
        import threading
        from http.server import ThreadingHTTPServer
        with self.srv.LOCK:
            self.srv.STATE.update(analysis=None, config=None, data=None, key=None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self._old_out = self.srv.OUT_DIR
        self.srv.OUT_DIR = self.tmp.name
        self.addCleanup(setattr, self.srv, 'OUT_DIR', self._old_out)
        self._old_settings = self._settings_bytes()
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), self.srv.Handler)
        t = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        t.start()
        # addCleanup 是后进先出：先注册 server_close、再注册 shutdown，
        # 保证 shutdown() 先执行（它阻塞到 serve_forever 退出），再关 socket，
        # 否则 WinError 10038 会在线程里打一串无害但碍眼的 traceback。
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = 'http://127.0.0.1:%d' % self.httpd.server_address[1]

    def tearDown(self):
        with self.srv.LOCK:
            self.srv.STATE.update(analysis=None, config=None, data=None, key=None)

    def _settings_bytes(self):
        path = Path(self.srv.SETTINGS_FILE)
        return path.read_bytes() if path.is_file() else None

    def _post(self, path, obj):
        req = urllib.request.Request(
            self.base + path, data=json.dumps(obj).encode('utf-8'),
            headers={'Content-Type': 'application/json'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as exc:
            body = json.loads(exc.read().decode('utf-8'))
            raise self.srv.importdata.ImportDataError(body.get('error', ''))

    def _get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=30) as resp:
            return json.loads(resp.read().decode('utf-8'))

    def _payload(self):
        cfg = dict(student_name='测试甲', student_id='T0000001',
                   group='3', group_no='8', date='2026-11-30')
        return {'config': cfg,
                'data': self.srv.dipole.sample_data()}

    def test_http_export_then_import_table(self):
        """导出 xlsx 与 csv → 整表回读 → 数据/配置一致，μ 逐位一致。"""
        payload = self._payload()
        calc0 = self._post('/api/calc', payload)   # 导出前的基准（走同一条服务链路）
        for fmt in ('xlsx', 'csv'):
            r = self._post('/api/export_data?fmt=' + fmt, payload)
            self.assertTrue(r['ok'])
            self.assertEqual(r['fmt'], fmt)
            self.assertTrue(r['path'].endswith('-偶极矩-数据.%s' % fmt), r['path'])
            raw = Path(r['path']).read_bytes()
            imp = self._post('/api/import_table', {
                'b64': base64.b64encode(raw).decode('ascii'),
                'name': Path(r['path']).name,
                'config': payload['config'], 'data': payload['data']})
            self.assertTrue(imp['ok'])
            dn = self.srv.dipole.normalize_data(payload['data'])
            self.assertEqual(imp['data']['T'], dn['T'])
            self.assertEqual(imp['data']['c_empty'], dn['c_empty'])
            self.assertEqual([s['c_sample'] for s in imp['data']['solutions']],
                             [s['c_sample'] for s in dn['solutions']])
            # config 只含白名单键（_coerce 过滤后不应冒出野键）
            allowed = set(self.srv.default_config())
            self.assertLessEqual(set(imp['config']), allowed)
            # 回读后重算：/api/calc 的 μ 与导出前逐位一致
            calc = self._post('/api/calc', {'config': imp['config'],
                                            'data': imp['data']})
            self.assertEqual(calc['result']['mu'], calc0['result']['mu'])
            self.assertEqual(calc['result']['s_mu'], calc0['result']['s_mu'])

    def test_import_table_is_pure_read(self):
        """纯读口径：export/import 之后 settings.json 与数据 JSON 一字节不变。"""
        payload = self._payload()
        data_path = Path(self.srv._data_path(self.srv.default_config()))
        old_data = data_path.read_bytes() if data_path.is_file() else None
        r = self._post('/api/export_data?fmt=xlsx', payload)
        self._post('/api/import_table', {
            'b64': base64.b64encode(Path(r['path']).read_bytes()).decode('ascii'),
            'name': Path(r['path']).name,
            'config': payload['config'], 'data': payload['data']})
        self.assertEqual(self._settings_bytes(), self._old_settings,
                         '/api/import_table 不许回写 settings.json')
        now = data_path.read_bytes() if data_path.is_file() else None
        self.assertEqual(now, old_data, '/api/import_table 不许回写数据 JSON')

    def test_import_table_rejects_course_file(self):
        """课程处理表误入本入口：400 + 指路该用 /api/import。"""
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = '数据处理'
        ws.append(['1', 0.496, 11.488, 0.017, 0.77875, 6.70])
        bio = io.BytesIO()
        wb.save(bio)
        with self.assertRaises(self.srv.importdata.ImportDataError) as ctx:
            self._post('/api/import_table', {
                'b64': base64.b64encode(bio.getvalue()).decode('ascii'),
                'name': '数据处理2.xlsx',
                'config': self._payload()['config']})
        self.assertIn('/api/import', str(ctx.exception))

    def test_fileb64_guards(self):
        """GET /api/fileb64：限浏览目录内 + 白名单后缀 + ../ 拒绝。"""
        payload = self._payload()
        r = self._post('/api/export_data?fmt=xlsx', payload)
        rel = '子目录/' + Path(r['path']).name
        os.makedirs(os.path.join(self.tmp.name, '子目录'), exist_ok=True)
        Path(os.path.join(self.tmp.name, '子目录', Path(r['path']).name)
             ).write_bytes(Path(r['path']).read_bytes())
        got = self._get('/api/fileb64?dir=%s&rel=%s'
                        % (urllib.parse.quote(self.tmp.name),
                           urllib.parse.quote(rel)))
        self.assertTrue(got['ok'])
        self.assertEqual(base64.b64decode(got['b64']),
                         Path(r['path']).read_bytes())
        bad = self._get('/api/fileb64?dir=%s&rel=%s'
                        % (urllib.parse.quote(self.tmp.name),
                           urllib.parse.quote('../偶极矩工具/settings.json')))
        self.assertFalse(bad['ok'])
        bad2 = self._get('/api/fileb64?dir=%s&rel=%s'
                         % (urllib.parse.quote(self.tmp.name), 'x.docx'))
        self.assertFalse(bad2['ok'])


if __name__ == '__main__':
    unittest.main()
