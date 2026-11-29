# -*- coding: utf-8 -*-
"""溶解热：数据表导出 / 整表回读（pcal/exportdata.py + importdata.py）与图表预览。

为什么单列一个文件（照 ``tests/test_adsorption_import.py`` 的路子）：
这条链路的失败模式**全是静默的**——

  · 导出表少写一行实验条件 → 回读后沿用界面上的旧值，报告数字与表不一致；
  · 「结果」表里的派生量被当成实测读回来 → 改了取点还算旧温差；
  · 曲线行数写死 → 换一组采样间隔就悄悄少读几百个点。

界面不会报错，只是数字悄悄变了。所以断言一律落在**回读前后重新计算的数值**上
（Q、ΔT、n₀、Q_s、拟合 Q_s⁰/a 逐位比对），而不是「没抛异常」。

⚠️ ``tearDownClass`` 里还原 ``sys.modules`` 是必须的：本模块 ``pcal/server.py``
有 ``sys.path.insert(0, ROOT)`` + ``from pcal import …``，导入它会把**溶解热的
pcal 以裸包名**留在 ``sys.modules`` 里，之后别的工具的 server（紫外的
``from pcal import gcalc_bridge``）拿到的就是这一份，报 ImportError。
2026-11-09 电化学踩过：单跑全绿、全量跑 3 项 ERROR（蒸气压 11-25 又踩一次）。
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support                                          # noqa: E402

TOOL = '溶解热工具'
FIX = support.FIXTURES / '溶解热'
PNG_MAGIC = b'\x89PNG\r\n\x1a\n'

#: 逐轮要逐位一致的派生量（回读后必须一模一样）
ROUND_KEYS = ('dT_diss', 'dT_heat', 'Q_elec', 'Q', 'sigma_Q', 'R_heat',
              't_heat', 'n0', 'Qs', 'cum_m2', 'cum_Q', 'sum_n2', 'solute_mass',
              'Mr', 'temperature', 'water_volume', 'water_density',
              'water_capacity')
FIT_KEYS = ('Qs0', 'a', 'sigma_Qs0', 'sigma_a', 'r_square', 'n1')


class DissolTableTestCase(unittest.TestCase):
    """公共夹具：真实数据（课程软件导出的 dissolutiondata-*.csv）+ 分析对象。"""

    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.ds = support.load_module(TOOL, 'dissolution')
        cls.analysis = support.load_module(TOOL, 'analysis')
        cls.exportdata = support.load_module(TOOL, 'exportdata')
        cls.importdata = support.load_module(TOOL, 'importdata')
        cls.files = sorted(str(p) for p in FIX.glob('*dissolutiondata-*.csv'))
        if len(cls.files) < 3:                        # pragma: no cover
            raise unittest.SkipTest('tests/fixtures/溶解热 里的数据文件不足 3 个')

    @classmethod
    def tearDownClass(cls):
        # 只删本类导入 pcal 时新出现的裸包名，别把外层已装好的删掉
        for name in [m for m in sys.modules if m not in cls._mods_before]:
            if name == 'pcal' or name.startswith('pcal.'):
                del sys.modules[name]

    # ------------------------------------------------------------ 造数据
    @classmethod
    def _cfg(cls, n=2, **kw):
        cfg = cls.analysis.default_config()
        cfg.update(dict(student_name='测试', student_id='0000000000',
                        group='3', group_no='8', date='2026-09-23',
                        pressure_kPa=101.3, water_volume_mL=500.0,
                        temperature_C=26.7, solute='kno3',
                        literature_Qs0=34.89, point_source='file',
                        data_dir=str(FIX)))
        cfg.update(kw)
        cfg['rounds'] = [{'index': i + 1, 'enabled': True,
                          'name': '第%d轮' % (i + 1), 'file': f,
                          'params': {}, 'points': None, 'solute_mass': None,
                          'ref_Q_kJ': None}
                         for i, f in enumerate(cls.files[:n])]
        return cfg

    @classmethod
    def _loaders(cls, rounds):
        """把轮次列表变成 ``Analysis.run`` 要的 datasets（内联 text 优先）。"""
        out = {}
        for i, r in enumerate(rounds):
            key = r.get('file') or ('round%d' % i)
            if r.get('text'):
                out[key] = cls.ds.parse_dissolution_csv(r['text'], r.get('name'))
            else:
                with open(r['file'], encoding='utf-8-sig') as fh:
                    d = cls.ds.parse_dissolution_csv(fh.read(),
                                                     os.path.basename(r['file']))
                d.path = r['file']
                out[key] = d
        return out

    @classmethod
    def _analyze(cls, cfg):
        an = cls.analysis.Analysis(cfg)
        an.run(cls._loaders(cfg['rounds']))
        return an

    def _roundtrip(self, cfg, fmt='xlsx', base_rounds=None, base_cfg=None,
                   data_dir=None):
        """导出 → 读回 → 用读回的东西重新算一遍。"""
        an1 = self._analyze(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 't.' + fmt)
            self.exportdata.write(an1, path, fmt, self._loaders(cfg['rounds']))
            with open(path, 'rb') as fh:
                raw = fh.read()
        res = self.importdata.read('t.' + fmt, raw,
                                   cfg['rounds'] if base_rounds is None
                                   else base_rounds,
                                   cfg if base_cfg is None else base_cfg,
                                   str(FIX) if data_dir is None else data_dir)
        cfg2 = dict(cfg)
        cfg2.update(res['config'])
        cfg2['rounds'] = res['data']
        an2 = self._analyze(cfg2)
        return an1, an2, res, cfg2

    # ------------------------------------------------------------ 断言工具
    def _same(self, a, b, msg):
        if isinstance(a, str) or isinstance(b, str) or a is None or b is None:
            self.assertEqual(a, b, msg)
            return
        self.assertAlmostEqual(float(a), float(b), places=12, msg=msg)

    def _assert_same_results(self, a1, a2, label=''):
        self.assertEqual(len(a1.rounds), len(a2.rounds),
                         '%s：回读后轮次数变了' % label)
        self.assertEqual([it['points'] for it in a1.rounds],
                         [it['points'] for it in a2.rounds],
                         '%s：回读后取点变了' % label)
        for it1, it2 in zip(a1.rounds, a2.rounds):
            for k in ROUND_KEYS:
                self._same(it1.get(k), it2.get(k),
                           '%s：第 %s 轮 %s 回读后变了（%r → %r）'
                           % (label, it1['index'], k, it1.get(k), it2.get(k)))
        for k in FIT_KEYS:
            self._same(a1.fit[k], a2.fit[k],
                       '%s：拟合 %s 回读后变了（%r → %r）'
                       % (label, k, a1.fit[k], a2.fit[k]))


class RoundTripTests(DissolTableTestCase):
    """口径 1/2/3：行数不写死、只认导出格式、派生量不当实测。"""

    def test_xlsx_roundtrip_is_bitwise_identical(self):
        an1, an2, res, _cfg2 = self._roundtrip(self._cfg(n=2), 'xlsx')
        self.assertEqual(res['warnings'], [], res['warnings'])
        self.assertEqual(res['info']['format'], 'xlsx')
        self._assert_same_results(an1, an2, 'xlsx')

    def test_csv_roundtrip_is_bitwise_identical(self):
        an1, an2, res, _cfg2 = self._roundtrip(self._cfg(n=2), 'csv')
        self.assertEqual(res['warnings'], [], res['warnings'])
        self.assertEqual(res['info']['format'], 'csv')
        self._assert_same_results(an1, an2, 'csv')

    def test_full_real_dataset_both_formats(self):
        """整份真实实验（6 轮 / 近 5000 个读数）xlsx 与 csv 都要逐位回来。"""
        cfg = self._cfg(n=len(self.files))
        cfg['rounds'][0]['solute_mass'] = 12.0015
        cfg['rounds'][1]['points'] = [0, 59, 219, 262, 854, 941]
        cfg['rounds'][1]['ref_Q_kJ'] = 4.468
        cfg['rounds'][2]['enabled'] = False
        cfg['rounds'][2]['note'] = '这一轮作废'
        for fmt in ('xlsx', 'csv'):
            an1, an2, res, cfg2 = self._roundtrip(cfg, fmt)
            self.assertEqual(res['info']['counts']['rounds'], len(self.files), fmt)
            self._assert_same_results(an1, an2, '真实数据 %s' % fmt)
            self.assertEqual(cfg2['rounds'][0]['solute_mass'], 12.0015, fmt)
            self.assertEqual(cfg2['rounds'][1]['points'],
                             [0, 59, 219, 262, 854, 941], fmt)
            self.assertFalse(cfg2['rounds'][2]['enabled'], fmt)
            self.assertEqual(cfg2['rounds'][2]['note'], '这一轮作废', fmt)
            self.assertAlmostEqual(cfg2['rounds'][1]['ref_Q_kJ'], 4.468,
                                   places=9, msg=fmt)

    def test_row_counts_come_from_the_table(self):
        """轮次数与每轮读数行数都从表结构读出：2/3/4 轮、长短不一的曲线。"""
        for n in (2, 3, 4):
            cfg = self._cfg(n=n)
            an = self._analyze(cfg)
            want = [len(it['data'].t) for it in an.rounds]
            self.assertTrue(len(set(want)) > 1, '这几条曲线长度一样，测不出写死')
            loaders = self._loaders(cfg['rounds'])
            with tempfile.TemporaryDirectory() as tmp:
                for fmt in ('xlsx', 'csv'):
                    path = os.path.join(tmp, 't.' + fmt)
                    self.exportdata.write(an, path, fmt, loaders)
                    with open(path, 'rb') as fh:
                        res = self.importdata.read('t.' + fmt, fh.read(),
                                                   cfg['rounds'], cfg, str(FIX))
            self.assertEqual(res['info']['counts']['rounds'], n,
                             '%s：轮次数不是表里的 %d' % (fmt, n))
            self.assertEqual(res['info']['counts']['points'], sum(want),
                             '%s：读数总行数不对' % fmt)
            self.assertEqual([res['info']['per_round'][str(i + 1)]
                              for i in range(n)], want,
                             '%s：每轮的行数与曲线长度不一致' % fmt)

    def test_curve_sheet_has_one_row_per_reading(self):
        """「曲线」表逐点导出（不是均值、不是抽样）—— 否则回读算不出同一份结果。"""
        cfg = self._cfg(n=2)
        an = self._analyze(cfg)
        sheets = dict((name, (headers, rows))
                      for name, headers, rows in self.exportdata.tables(an))
        self.assertEqual(list(sheets), ['说明', '轮次', '曲线', '结果'])
        headers, rows = sheets['曲线']
        self.assertEqual([str(h) for h in headers],
                         [c[0] for c in self.exportdata.CURVE_COLUMNS])
        self.assertEqual(len(rows), sum(len(it['data'].t) for it in an.rounds))
        t0 = [r[2] for r in rows if r[0] == 1]
        self.assertEqual(t0, [float(v) for v in an.rounds[0]['data'].t])

    def test_points_roundtrip_and_auto_stays_auto(self):
        """显式取点原样回来；没指定取点的轮次回读后仍是自动寻点（不把算出的下标写死）。"""
        cfg = self._cfg(n=2)
        cfg['rounds'][0]['points'] = [0, 40, 190, 235, 860, 950]
        an1, an2, res, _c2 = self._roundtrip(cfg, 'xlsx')
        self.assertEqual(res['data'][0]['points'], [0, 40, 190, 235, 860, 950])
        self.assertIsNone(res['data'][1]['points'])
        self._assert_same_results(an1, an2, '取点')

    def test_partial_points_warns_and_falls_back(self):
        """只填了 4 个取点：不能拿半截下标去算，必须提示并改回自动寻点。"""
        import openpyxl
        cfg = self._cfg(n=2)
        cfg['rounds'][0]['points'] = [0, 40, 190, 235, 860, 950]
        an = self._analyze(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, 'a.xlsx')
            self.exportdata.write(an, src, 'xlsx', self._loaders(cfg['rounds']))
            wb = openpyxl.load_workbook(src)
            ws = wb['轮次']
            head = [c.value for c in ws[1]]
            for name in ('Start 3', 'End 3'):
                ws.cell(row=2, column=head.index(name) + 1).value = None
            dst = os.path.join(tmp, 'b.xlsx')
            wb.save(dst)
            with open(dst, 'rb') as fh:
                res = self.importdata.read('b.xlsx', fh.read(), cfg['rounds'],
                                           cfg, str(FIX))
        self.assertIsNone(res['data'][0]['points'])
        self.assertTrue(any('取点' in w for w in res['warnings']), res['warnings'])

    def test_result_sheet_is_display_only(self):
        """「结果」表里的 Q 改成 999：回读结果不许有任何变化（派生量不读回）。"""
        import openpyxl
        cfg = self._cfg(n=2)
        an1 = self._analyze(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, 'a.xlsx')
            self.exportdata.write(an1, src, 'xlsx', self._loaders(cfg['rounds']))
            wb = openpyxl.load_workbook(src)
            ws = wb['结果']
            head = [str(c.value) for c in ws[1]]
            col = head.index('Q /kJ') + 1
            for row in range(2, ws.max_row + 1):
                ws.cell(row=row, column=col).value = 999.0
            dst = os.path.join(tmp, 'b.xlsx')
            wb.save(dst)
            with open(dst, 'rb') as fh:
                raw = fh.read()
        res = self.importdata.read('b.xlsx', raw, cfg['rounds'], cfg, str(FIX))
        self.assertNotIn(999.0, [r.get('ref_Q_kJ') for r in res['data']])
        cfg2 = dict(cfg)
        cfg2.update(res['config'])
        cfg2['rounds'] = res['data']
        self._assert_same_results(an1, self._analyze(cfg2), '结果表被改')

    def test_readback_does_not_freeze_file_params_as_overrides(self):
        """表里的九项参数是「数据文件头」的内容 → 进内联文本，不进 params 覆盖值。

        混进 params 的话，用户后来换成另一个数据文件（前端只清 text）就会被
        上一轮的旧电流 / 旧电阻悄悄盖住 —— 典型的静默错数。
        """
        cfg = self._cfg(n=2)
        an1, an2, res, _c2 = self._roundtrip(cfg, 'xlsx')
        for r in res['data']:
            self.assertEqual(r['params'], {},
                             '文件参数不该被当成界面上的覆盖值')
            self.assertIn('room_temperature(K)', r['text'] or '')
            self.assertIn('current(A)', r['text'] or '')
        self._assert_same_results(an1, an2, 'params 归属')

    def test_inline_curve_does_not_need_the_original_file(self):
        """换台电脑（原 csv 不在了）：表里的曲线要能独立支撑计算。"""
        cfg = self._cfg(n=2)
        an1 = self._analyze(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 't.xlsx')
            self.exportdata.write(an1, path, 'xlsx', self._loaders(cfg['rounds']))
            with open(path, 'rb') as fh:
                raw = fh.read()
            nowhere = os.path.join(tmp, '空目录')
            os.makedirs(nowhere)
            # base_rounds 传空 + 数据目录指到一个空目录 → 路径找不到，只能靠表里的曲线
            res = self.importdata.read('t.xlsx', raw, [], {}, nowhere)
        self.assertEqual(res['info']['inline'], 2, res['info'])
        cfg2 = self.analysis.default_config()
        cfg2['rounds'] = res['data']
        self._assert_same_results(an1, self._analyze(cfg2), '原文件不在')


class ConfigFieldTests(DissolTableTestCase):
    """导出表必须覆盖全部可回读字段 —— 少一行就会静默沿用旧值（表面吸附踩过）。"""

    def test_info_sheet_lists_every_field(self):
        cfg = self._cfg(n=2)
        an = self._analyze(cfg)
        name, headers, rows = self.exportdata.tables(an)[0]
        self.assertEqual((name, headers), ('说明', ['项目', '值']))
        labels = [r[0] for r in rows if len(r) >= 2]
        for label, _key, _kind in self.exportdata.INFO_FIELDS:
            self.assertIn(label, labels, '说明表少了「%s」这一行' % label)

    def test_every_config_field_comes_back(self):
        """逐字段断言：说明表里写的每一项，读回来都必须等于原值。"""
        cfg = self._cfg(n=2, water_volume_mL=498.5, temperature_C=25.4,
                        force_temperature=True, water_density=0.99704,
                        water_capacity=4.1813, solute='kcl',
                        solute_molarmass=74.551, literature_Qs0=17.22,
                        sigma_current=0.02, sigma_resistance=0.25,
                        sigma_time=0.8, sigma_dt=0.02, e_balance=0.0005,
                        point_source='auto', win_seconds=28.0, lead_seconds=5.0,
                        lag_seconds=12.0, dx=0.2, pressure_kPa=100.65,
                        group_no='11', date='2026-10-08')
        _an1, _an2, res, cfg2 = self._roundtrip(cfg, 'xlsx')
        for _label, key, _kind in self.exportdata.INFO_FIELDS:
            self.assertIn(key, res['config'],
                          '「%s」没从说明表读回来（导出漏行或读回漏项）' % key)
            self.assertEqual(cfg2[key], cfg[key],
                             '%s 回读后变了（%r → %r）' % (key, cfg[key], cfg2[key]))
        self.assertEqual(cfg2['group'], '3')
        self.assertEqual(cfg2['group_no'], '11')

    def test_solute_label_maps_back_to_key(self):
        cfg = self._cfg(n=2, solute='nh4no3')
        res = self._roundtrip(cfg, 'xlsx')[2]
        self.assertEqual(res['config'].get('solute'), 'nh4no3')

    def test_blank_temperature_stays_blank(self):
        """留空＝按数据文件里的室温：读回来必须是 None，不能变成 0 或界面旧值。"""
        cfg = self._cfg(n=2, temperature_C=None)
        res = self._roundtrip(cfg, 'xlsx')[2]
        self.assertIsNone(res['config']['temperature_C'])

    def test_missing_info_row_is_reported(self):
        """旧版表少几行：不许静默，必须点名「哪几行沿用界面上的值」。"""
        import openpyxl
        cfg = self._cfg(n=2, temperature_C=26.7)
        an = self._analyze(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, 'a.xlsx')
            self.exportdata.write(an, src, 'xlsx', self._loaders(cfg['rounds']))
            wb = openpyxl.load_workbook(src)
            ws = wb['说明']
            for row in list(ws.iter_rows(min_row=2)):
                if str(row[0].value or '').startswith('自动寻点'):
                    ws.delete_rows(row[0].row)
            dst = os.path.join(tmp, 'b.xlsx')
            wb.save(dst)
            with open(dst, 'rb') as fh:
                res = self.importdata.read('b.xlsx', fh.read(), cfg['rounds'], cfg,
                                           str(FIX))
        self.assertTrue(any('缺了' in w for w in res['warnings']), res['warnings'])
        self.assertNotIn('win_seconds', res['config'])

    def test_unknown_info_row_is_reported(self):
        import openpyxl
        cfg = self._cfg(n=2)
        an = self._analyze(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, 'a.xlsx')
            self.exportdata.write(an, src, 'xlsx', self._loaders(cfg['rounds']))
            wb = openpyxl.load_workbook(src)
            wb['说明'].append(['手抖加的一行', 123])
            dst = os.path.join(tmp, 'b.xlsx')
            wb.save(dst)
            with open(dst, 'rb') as fh:
                res = self.importdata.read('b.xlsx', fh.read(), cfg['rounds'], cfg,
                                           str(FIX))
        self.assertTrue(any('看不懂' in w and '手抖加的一行' in w
                            for w in res['warnings']), res['warnings'])


class FormatGuardTests(DissolTableTestCase):
    """只认导出格式：认不出来就报错，绝不静默填近似值。"""

    def setUp(self):
        self.cfg = self._cfg(n=2)
        self.an = self._analyze(self.cfg)
        self.tmp = tempfile.mkdtemp(prefix='pcal_diss_fmt_')
        self.xlsx = os.path.join(self.tmp, 'a.xlsx')
        self.exportdata.write(self.an, self.xlsx, 'xlsx',
                              self._loaders(self.cfg['rounds']))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _read(self, name, raw):
        return self.importdata.read(name, raw, self.cfg['rounds'], self.cfg,
                                    str(FIX))

    def test_garbage_xlsx_raises(self):
        with self.assertRaises(self.importdata.ImportDataError):
            self._read('bad.xlsx', b'PK\x03\x04garbage')
        with self.assertRaises(self.importdata.ImportDataError):
            self._read('bad.xlsx', b'')

    def test_foreign_csv_raises_and_names_sections(self):
        raw = 'time(s),Delta_T(K)\n1,0.002\n2,0.001\n'.encode('utf-8')
        with self.assertRaises(self.importdata.ImportDataError) as cm:
            self._read('课程软件导出的.csv', raw)
        self.assertIn('工作表', str(cm.exception))

    def test_renamed_round_column_lists_known_columns(self):
        """表头对不上时报错要列出「认识哪些列名」，而不是含糊一句格式错。"""
        import openpyxl
        wb = openpyxl.load_workbook(self.xlsx)
        ws = wb['轮次']
        ws.cell(row=1, column=1).value = '编号（被改过名）'
        other = os.path.join(self.tmp, 'b.xlsx')
        wb.save(other)
        with self.assertRaises(self.importdata.ImportDataError) as cm:
            self._read('b.xlsx', Path(other).read_bytes())
        msg = str(cm.exception)
        self.assertIn('本工具认识的列名', msg)
        self.assertIn('序号', msg)

    def test_curve_sheet_missing_warns_instead_of_crashing(self):
        """没有「曲线」表：能读回条件与取点，但必须说明曲线不会被还原。"""
        import openpyxl
        wb = openpyxl.load_workbook(self.xlsx)
        del wb['曲线']
        other = os.path.join(self.tmp, 'b.xlsx')
        wb.save(other)
        res = self._read('b.xlsx', Path(other).read_bytes())
        self.assertTrue(any('曲线' in w for w in res['warnings']), res['warnings'])
        self.assertEqual(res['info']['inline'], 0)
        self.assertEqual(res['info']['counts']['rounds'], 2)
        self.assertEqual([r.get('text') for r in res['data']],
                         [None, None], '没有曲线表时不该凭空造出内联读数')

    def test_renamed_sheets_are_guessed_from_headers(self):
        import openpyxl
        wb = openpyxl.load_workbook(self.xlsx)
        for old, new in (('说明', 'Sheet1'), ('轮次', 'Sheet2'),
                         ('曲线', 'Sheet3'), ('结果', 'Sheet4')):
            wb[old].title = new
        other = os.path.join(self.tmp, 'b.xlsx')
        wb.save(other)
        res = self._read('b.xlsx', Path(other).read_bytes())
        cfg2 = dict(self.cfg)
        cfg2.update(res['config'])
        cfg2['rounds'] = res['data']
        self.assertTrue(any('改名' in w for w in res['warnings']), res['warnings'])
        self.assertEqual(res['info']['counts']['rounds'], 2)
        self._assert_same_results(self.an, self._analyze(cfg2), '工作表改名后')

    def test_filename_without_extension_uses_magic_bytes(self):
        res = self._read('别人发来的数据表', Path(self.xlsx).read_bytes())
        self.assertEqual(res['info']['format'], 'xlsx')
        self.assertEqual(res['info']['counts']['rounds'], 2)

    def test_csv_is_decoded_from_gbk_too(self):
        """别人用 Excel 另存为「CSV(GBK)」：读回端要认得（utf-8-sig 失败再试 gbk）。"""
        csv_path = os.path.join(self.tmp, 'a.csv')
        self.exportdata.write(self.an, csv_path, 'csv',
                              self._loaders(self.cfg['rounds']))
        text = Path(csv_path).read_text(encoding='utf-8-sig')
        res = self._read('a.csv', text.encode('gbk'))
        self.assertEqual(res['info']['format'], 'csv')
        self.assertEqual(res['info']['counts']['rounds'], 2)
        self.assertEqual(res['info']['inline'], 2)

    def test_unknown_round_column_warns(self):
        import openpyxl
        wb = openpyxl.load_workbook(self.xlsx)
        ws = wb['轮次']
        ws.cell(row=1, column=ws.max_column + 1).value = '自己加的列'
        other = os.path.join(self.tmp, 'b.xlsx')
        wb.save(other)
        res = self._read('b.xlsx', Path(other).read_bytes())
        self.assertTrue(any('自己加的列' in w for w in res['warnings']),
                        res['warnings'])


class ServerEndpointTests(DissolTableTestCase):
    """端点层：/api/export_data、/api/import_table、/api/preview、/api/fileb64。

    服务绑 ``127.0.0.1:0``（内核分配端口），``tearDownClass`` 里 shutdown +
    server_close，不留常驻进程。
    """

    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        super(ServerEndpointTests, cls).setUpClass()   # 载入 pcal 模块 + sys.modules 快照
        cls.server = support.load_module(TOOL, 'server')
        cls._state_before = dict(cls.server.STATE)
        cls._out_before = cls.server.OUT_DIR
        cls.tmp = tempfile.mkdtemp(prefix='pcal_diss_out_')
        cls.server.OUT_DIR = cls.tmp
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), cls.server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.cfg = cls._cfg(n=2)

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.server.STATE.clear()
        cls.server.STATE.update(cls._state_before)
        cls.server.OUT_DIR = cls._out_before
        shutil.rmtree(cls.tmp, ignore_errors=True)
        for name in [m for m in sys.modules if m not in cls._mods_before]:
            if name == 'pcal' or name.startswith('pcal.'):
                del sys.modules[name]

    # ------------------------------------------------------------ HTTP 小工具
    def _get(self, path):
        req = urllib.request.Request('http://127.0.0.1:%d%s' % (self.port, path))
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, r.read(), r.headers.get('Content-Type')
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers.get('Content-Type')

    def _post(self, path, obj):
        req = urllib.request.Request(
            'http://127.0.0.1:%d%s' % (self.port, path),
            data=json.dumps(obj).encode('utf-8'),
            headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode('utf-8'))

    def _calc(self):
        return self._post('/api/calc', {'config': self.cfg,
                                        'rounds': self.cfg['rounds']})

    def _q(self, **kw):
        return urllib.parse.urlencode(kw)

    # ------------------------------------------------------------ 用例
    def test_export_then_import_endpoints(self):
        st, calc = self._calc()
        self.assertEqual(st, 200, calc)
        for fmt in ('xlsx', 'csv'):
            st, r = self._post('/api/export_data?fmt=' + fmt,
                               {'config': self.cfg, 'data': self.cfg['rounds']})
            self.assertEqual(st, 200, r)
            self.assertTrue(r['ok'] and os.path.isfile(r['path']), r)
            self.assertTrue(r['path'].startswith(self.tmp),
                            '数据表要写进报告输出目录（OUT_DIR 已指到临时目录）：%s'
                            % r['path'])
            self.assertTrue(r['path'].endswith('.' + fmt), r['path'])
            st2, imp = self._post('/api/import_table', {
                'b64': base64.b64encode(Path(r['path']).read_bytes()).decode('ascii'),
                'name': os.path.basename(r['path']),
                'data': self.cfg['rounds'], 'config': self.cfg})
            self.assertEqual(st2, 200, imp)
            self.assertEqual(imp['info']['format'], fmt)
            st3, again = self._post('/api/calc', {'config': imp['config'],
                                                  'rounds': imp['data']})
            self.assertEqual(st3, 200, again)
            for k in FIT_KEYS:
                self.assertEqual(again['fit'][k], calc['fit'][k],
                                 '%s：整表回读后拟合 %s 变了' % (fmt, k))
            self.assertEqual([r2['Q'] for r2 in again['rounds']],
                             [r2['Q'] for r2 in calc['rounds']], fmt)

    def test_readback_then_reexport_still_identical(self):
        """表 → 读回 → 再导一张表 → 再读回：第二份表要与第一份等价。

        真实场景是「上周导的表，今天改一个取点又导一份给别人」，第二份表
        依赖的是第一份读回来的内联曲线（原 csv 可能已经不在本机了）。
        """
        st, calc = self._calc()
        self.assertEqual(st, 200)
        st, r1 = self._post('/api/export_data', {'config': self.cfg,
                                                 'data': self.cfg['rounds']})
        st, imp = self._post('/api/import_table', {
            'b64': base64.b64encode(Path(r1['path']).read_bytes()).decode('ascii'),
            'name': os.path.basename(r1['path']), 'data': [], 'config': {}})
        st, r2 = self._post('/api/export_data', {'config': imp['config'],
                                                 'data': imp['data']})
        self.assertEqual(st, 200, r2)
        st, imp2 = self._post('/api/import_table', {
            'b64': base64.b64encode(Path(r2['path']).read_bytes()).decode('ascii'),
            'name': os.path.basename(r2['path']), 'data': [], 'config': {}})
        self.assertEqual(imp2['info']['counts'], imp['info']['counts'],
                         '第二次导出的表读回来的行数变了')
        self.assertEqual([x['points'] for x in imp2['data']],
                         [x['points'] for x in imp['data']])
        st, again = self._post('/api/calc', {'config': imp2['config'],
                                             'rounds': imp2['data']})
        self.assertEqual(st, 200, again)
        for k in FIT_KEYS:
            self.assertEqual(again['fit'][k], calc['fit'][k],
                             '表 → 表 两跳之后拟合 %s 变了' % k)

    def test_import_accepts_empty_payload_and_is_read_only(self):
        """表里没有的项沿用 payload；且回读绝不写 settings.json / 数据文件。"""
        self._calc()
        st, r = self._post('/api/export_data', {'config': self.cfg,
                                                'data': self.cfg['rounds']})
        raw = Path(r['path']).read_bytes()
        settings = os.path.join(support.REPO_ROOT, TOOL, 'settings.json')
        before = Path(settings).read_bytes() if os.path.exists(settings) else None
        stat_before = {f: os.stat(f) for f in self.files}
        st2, imp = self._post('/api/import_table', {
            'b64': base64.b64encode(raw).decode('ascii'),
            'name': '从目录里读的那份.xlsx', 'data': [], 'config': {}})
        self.assertEqual(st2, 200, imp)
        self.assertEqual(imp['info']['counts']['rounds'], 2, imp['info'])
        self.assertTrue(all(x.get('text') for x in imp['data']),
                        '回读后每轮都应带上表里的曲线')
        if before is not None:
            self.assertEqual(before, Path(settings).read_bytes(),
                             'import_table 是纯读端点，不该写 settings.json')
        self.assertEqual({f: os.stat(f) for f in self.files}, stat_before,
                         'import_table 不该改动数据文件')

    def test_import_filters_unknown_config_keys(self):
        """表里的陌生配置项必须被白名单挡掉（default_config 之外的键不进 config）。"""
        self._calc()
        st, r = self._post('/api/export_data', {'config': self.cfg,
                                                'data': self.cfg['rounds']})
        st2, imp = self._post('/api/import_table', {
            'b64': base64.b64encode(Path(r['path']).read_bytes()).decode('ascii'),
            'name': os.path.basename(r['path']), 'data': [],
            'config': {'hack_me': 1, 'water_volume_mL': 500.0}})
        self.assertEqual(st2, 200, imp)
        self.assertNotIn('hack_me', imp['config'])
        self.assertIn('water_volume_mL', imp['config'])
        self.assertNotIn('rounds', imp['config'],
                         '轮次属于 data，不该混进 config')

    def test_bad_table_returns_http_400_with_message(self):
        st, body = self._post('/api/import_table', {
            'b64': base64.b64encode(b'PK\x03\x04not a workbook').decode('ascii'),
            'name': 'x.xlsx'})
        self.assertEqual(st, 400, body)
        self.assertFalse(body['ok'])
        self.assertIn('xlsx', body['error'])

    def test_preview_kinds_return_png(self):
        st, _calc = self._calc()
        self.assertEqual(st, 200)
        self.assertTrue(self.server.PREVIEW_KINDS, '预览图种类没定义')
        for kind in self.server.PREVIEW_KINDS:
            st2, png, ctype = self._get('/api/preview?' + self._q(kind=kind, i=0))
            self.assertEqual(st2, 200, kind)
            self.assertEqual(ctype, 'image/png', kind)
            self.assertTrue(png.startswith(PNG_MAGIC),
                            '%s：返回的不是 PNG（%r）' % (kind, png[:8]))
            self.assertGreater(len(png), 4000, '%s：预览图小得不像画了东西' % kind)
        a = self._get('/api/preview?' + self._q(kind='curve', i=0))[1]
        b = self._get('/api/preview?' + self._q(kind='curve', i=1))[1]
        self.assertNotEqual(a, b, '切换轮次预览图没变')

    def test_preview_unknown_kind_and_before_calc(self):
        """未知 kind 与「还没计算」都回占位 PNG：``<img>`` 拿到 JSON 只会变破图。"""
        self._calc()
        st, png, ctype = self._get('/api/preview?' + self._q(kind='不存在的图'))
        self.assertEqual((st, ctype), (200, 'image/png'))
        self.assertTrue(png.startswith(PNG_MAGIC))
        saved = self.server.STATE.get('analysis')
        try:
            self.server.STATE['analysis'] = None
            st2, png2, _ct = self._get('/api/preview?' + self._q(kind='curve'))
            self.assertEqual(st2, 200)
            self.assertTrue(png2.startswith(PNG_MAGIC))
            self.assertLess(len(png2), len(png), '占位图应该比真图小')
        finally:
            self.server.STATE['analysis'] = saved

    def test_fitplot_endpoint_shares_the_preview_renderer(self):
        self._calc()
        st, png, ctype = self._get('/api/fitplot')
        self.assertEqual((st, ctype), (200, 'image/png'))
        self.assertTrue(png.startswith(PNG_MAGIC))
        self.assertEqual(png, self._get('/api/preview?' + self._q(kind='fit'))[1],
                         '/api/fitplot 与 /api/preview?kind=fit 必须是同一张图')

    def test_fileb64_scoped_to_browse_dir(self):
        st, body, _ct = self._get('/api/fileb64?' + self._q(
            dir=str(FIX), rel=os.path.basename(self.files[0])))
        r = json.loads(body.decode('utf-8'))
        self.assertEqual(st, 200, r)
        self.assertTrue(r['ok'] and r['b64'], r)
        self.assertIn('room_temperature(K)',
                      base64.b64decode(r['b64']).decode('utf-8-sig')[:200])
        # 1) ../ 穿越：拒绝
        r2 = json.loads(self._get('/api/fileb64?' + self._q(
            dir=str(FIX), rel='../../README.md'))[1].decode('utf-8'))
        self.assertFalse(r2['ok'], r2)
        # 2) 白名单之外的后缀：拒绝
        other = os.path.join(self.tmp, '备份.bin.bak')
        Path(other).write_text('x', encoding='utf-8')
        r3 = json.loads(self._get('/api/fileb64?' + self._q(
            dir=self.tmp, rel='备份.bin.bak'))[1].decode('utf-8'))
        self.assertFalse(r3['ok'], r3)
        self.assertIn('不是数据文件', r3['error'])
        # 3) 不存在的文件：报错而不是崩
        r4 = json.loads(self._get('/api/fileb64?' + self._q(
            dir=str(FIX), rel='没有这个文件.csv'))[1].decode('utf-8'))
        self.assertFalse(r4['ok'], r4)

    def test_state_payload_shape_is_unchanged(self):
        """/api/state 的键不能动：``tests/fixtures/web_state/溶解热工具.json`` 绑着它。"""
        st, body, _ct = self._get('/api/state')
        got = set(json.loads(body.decode('utf-8')).keys())
        snap = support.REPO_ROOT / 'tests' / 'fixtures' / 'web_state' / (TOOL + '.json')
        self.assertTrue(snap.is_file(), '缺少 /api/state 快照 %s' % snap)
        want = set(json.loads(snap.read_text(encoding='utf-8')).keys())
        self.assertEqual(got, want, '/api/state 响应结构变了')


class ExportFallbackTests(DissolTableTestCase):
    """目标文件被占用（PermissionError）时换带序号的文件名重试。"""

    def test_permission_error_retries_with_numbered_name(self):
        cfg = self._cfg(n=2)
        an = self._analyze(cfg)
        loaders = self._loaders(cfg['rounds'])
        srv = support.load_module(TOOL, 'server')
        out = tempfile.mkdtemp(prefix='pcal_diss_lock_')
        state_before, out_before = dict(srv.STATE), srv.OUT_DIR
        real_write = srv.exportdata.write
        calls = []

        def flaky(obj, path, fmt, ds=None):
            calls.append(path)
            if len(calls) == 1:
                raise PermissionError('被 Excel 占用')
            return real_write(obj, path, fmt, ds)

        srv.OUT_DIR = out
        srv.exportdata.write = flaky
        try:
            res = srv._export_data(cfg, cfg['rounds'], 'xlsx')
        finally:
            srv.exportdata.write = real_write
            srv.OUT_DIR = out_before
            srv.STATE.clear()
            srv.STATE.update(state_before)
        self.assertTrue(res['ok'], res)
        self.assertEqual(len(calls), 2, calls)
        self.assertNotEqual(calls[0], calls[1], '重试必须换个文件名')
        self.assertIn('(2)', os.path.basename(res['path']), res['path'])
        self.assertTrue(os.path.isfile(res['path']), res['path'])
        self.assertIn('占用', res['note'])
        shutil.rmtree(out, ignore_errors=True)


class FrontendWiringTests(DissolTableTestCase):
    """前端接线：草稿组件、数据表按钮、预览图选择器都得在位。"""

    def _read(self, rel):
        return (support.REPO_ROOT / TOOL / 'web' / rel).read_text(encoding='utf-8')

    def test_draft_component_is_wired(self):
        html, js = self._read('index.html'), self._read('app.js')
        self.assertIn('/static/draft.js', html)
        self.assertIn('/static/app.js', html)
        self.assertLess(html.index('/static/draft.js'), html.index('/static/app.js'),
                        'draft.js 要在 app.js 之前加载')
        for marker in ('PcalDraft.init(', 'PcalDraft.save()', 'PcalDraft.clear()',
                       "'pcal-draft-dissol-v1'"):
            self.assertIn(marker, js, 'app.js 缺少 %s' % marker)

    def test_table_and_preview_controls_exist(self):
        html, js = self._read('index.html'), self._read('app.js')
        for el in ('btnXlsx', 'btnCsv', 'btnImportTable', 'tableInput',
                   'tableHint', 'chartKind', 'previewImg'):
            self.assertIn('id="%s"' % el, html, 'index.html 缺少 #%s' % el)
            self.assertIn("'%s'" % el, js, 'app.js 里没有用到 #%s' % el)
        for api in ('/api/export_data', '/api/import_table', '/api/preview'):
            self.assertIn(api, js, 'app.js 缺少 %s 调用' % api)

    def test_preview_kinds_match_between_front_and_back(self):
        html = self._read('index.html')
        srv = support.load_module(TOOL, 'server')
        for kind in srv.PREVIEW_KINDS:
            self.assertIn('value="%s"' % kind, html,
                          '后端有 %s 这种图，前端下拉框里没有' % kind)


if __name__ == '__main__':
    unittest.main()
