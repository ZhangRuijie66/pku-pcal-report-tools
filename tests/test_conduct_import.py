# -*- coding: utf-8 -*-
"""电导率：导出数据表 + 整表回读（pcal/exportdata.py + importdata.py）的回归测试。

为什么单列一个文件（照表面吸附 v1.3.8 / tests/test_adsorption_import.py 的样子）：
这条链路的失败模式**全是静默的**——说明表漏一行、旧物种读不回来、组合式被默认
组合顶掉，界面都不报错，只是报告里的数字悄悄变了（表面吸附当年就是导出说明表
漏了三行，回读后这些项静默沿用旧值）。所以每条用例都做**逐字段**对比：
真实数据导出 xlsx / csv → 整表回读 → 与导出前的 data/config 逐位一致，
并用回读数据重算一遍，结果必须逐位相同。

⚠ sys.modules 快照/还原（2026-11-09 硬教训，见 support.drop_bare_pcal /
test_echem_assign）：server.py 的 ``from pcal import …`` 会把本工具的 pcal
以**裸包名**注册进 sys.modules，留着它、后面别的工具就会拿错包——单跑一个
文件全绿，全量跑才炸。导入前拍快照、tearDownClass 按快照删除。

用例覆盖（对应三条设计口径）：
  · 数量：每物种 1 / 2 / 8 瓶、组合式 1 加 2 减都照常读回（行数从表里读）；
  · 格式：旧物种 NaNO₃/HNO₃ 数据、工作表被改名、文件名不带后缀、
    缺表沿用当前值、坏文件明确报错；
  · 口径：「结果」表（换算值）不参与回读；共享数据/组内统计与本机路径
    不进表、不回读；/api/import_table 纯读，绝不写 电导率数据.json。
"""
from __future__ import annotations

import base64
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support                                        # noqa: E402

TOOL = '电导率工具'


def _rb(path):
    with open(path, 'rb') as fh:
        return fh.read()


class _ConductBase(unittest.TestCase):
    """公共装载：sys.modules 快照 + 四个内核模块（唯一别名，不串味）。"""

    @classmethod
    def setUpClass(cls):
        cls._mods_before = set(sys.modules)
        cls.conduct = support.load_module(TOOL, 'conduct')
        cls.analysis = support.load_module(TOOL, 'analysis')
        cls.exportdata = support.load_module(TOOL, 'exportdata')
        cls.importdata = support.load_module(TOOL, 'importdata')
        cls._load_server()

    @classmethod
    def _load_server(cls):
        cls.srv = None

    @classmethod
    def tearDownClass(cls):
        for name in [m for m in sys.modules if m not in cls._mods_before]:
            if name == 'pcal' or name.startswith('pcal.'):
                del sys.modules[name]

    # ------------------------------------------------------------ 数据/工具
    def _real_data(self):
        """真实手记读数（tests/fixtures/电导率/电导率数据.json，随仓库走）。"""
        path = support.FIXTURES / '电导率' / '电导率数据.json'
        with open(path, 'rb') as fh:
            return json.loads(fh.read().decode('utf-8'))

    def _legacy_data(self):
        """旧物种口径（NaNO₃/HNO₃）数据：/api/state 快照里的 data 段。"""
        path = support.FIXTURES / 'web_state' / '电导率工具.json'
        with open(path, 'rb') as fh:
            return json.loads(fh.read().decode('utf-8'))['data']

    def _cfg(self, **kw):
        cfg = self.analysis.default_config()
        cfg.update(student_name='某某', student_id='000000000',
                   group='3', group_no='7', date='2026-10-16',
                   room_temp=21.3, pressure=102.2)
        cfg.update(kw)
        return cfg

    def _analysis(self, data, cfg):
        an = self.analysis.Analysis(cfg)
        an.data = copy.deepcopy(data)
        an.compute()
        return an

    def _write(self, data, cfg, fmt, tmp, an=None):
        path = os.path.join(tmp, 't.' + fmt)
        self.exportdata.write(data, cfg, path, fmt, an=an)
        with open(path, 'rb') as fh:
            return path, fh.read()

    def _roundtrip(self, data, cfg, fmt='xlsx', base=None):
        """导出 → 读回，返回 (回读结果, 合并后的 config, 用回读数据重算)。"""
        an = self._analysis(data, cfg)
        with tempfile.TemporaryDirectory() as tmp:
            _path, raw = self._write(data, cfg, fmt, tmp, an=an)
        res = self.importdata.read('t.' + fmt, raw,
                                   copy.deepcopy(base if base is not None
                                                 else data))
        cfg2 = dict(cfg)
        cfg2.update(res['config'])
        return res, cfg2, self._analysis(res['data'], cfg2)

    def _env(self):
        """数据目录 + 输出目录都临时化：不写仓库、不写本机任何固定路径。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ddir = os.path.join(tmp.name, 'data')
        os.makedirs(ddir)
        out = os.path.join(tmp.name, 'out')
        if self.srv is not None:
            orig = self.srv.OUT_DIR
            self.srv.OUT_DIR = out
            self.addCleanup(setattr, self.srv, 'OUT_DIR', orig)
        return ddir, out


class ConductRoundTripTests(_ConductBase):

    # ------------------------------------------------------------ 逐位一致
    def test_xlsx_roundtrip_bitwise(self):
        """真实数据 xlsx：data 逐位一致、config 逐位一致、无告警。"""
        data, cfg = self._real_data(), self._cfg()
        res, cfg2, _an2 = self._roundtrip(data, cfg, 'xlsx')
        self.assertEqual(res['data'], data)
        self.assertEqual(cfg2, cfg)
        self.assertEqual(res['warnings'], [], '完整导出不该有任何告警')
        self.assertEqual(res['info']['format'], 'xlsx')
        self.assertEqual(res['info']['counts'],
                         {'NaCl': 5, 'NaAc': 5, 'HCl': 5, 'HAc': 5})

    def test_csv_roundtrip_bitwise(self):
        """真实数据 csv：同样逐位一致（长表按「区块」列完整回读）。"""
        data, cfg = self._real_data(), self._cfg()
        res, cfg2, _an2 = self._roundtrip(data, cfg, 'csv')
        self.assertEqual(res['data'], data)
        self.assertEqual(cfg2, cfg)
        self.assertEqual(res['warnings'], [])

    def test_recompute_identical(self):
        """回读数据重算：拟合 / Λm∞ / K° / 逐瓶 κ校 σ_κ 与导出前逐位相同。"""
        data, cfg = self._real_data(), self._cfg()
        an1 = self._analysis(data, cfg)
        for fmt in ('xlsx', 'csv'):
            _res, _cfg2, an2 = self._roundtrip(data, cfg, fmt)
            self._assert_recompute_same(an1, an2, fmt)

    def _assert_recompute_same(self, an1, an2, label=''):
        for key in sorted(set(an1.fits) | set(an2.fits)):
            self.assertIn(key, an2.fits, '%s：%s 回读后没了' % (label, key))
            f1, f2 = an1.fits[key], an2.fits[key]
            for name in ('k', 'b', 'sigma_k', 'sigma_b', 'r', 'n',
                         'lam_inf', 'sigma_inf'):
                self.assertTrue(self._same(f1.get(name), f2.get(name)),
                                '%s：%s 拟合 %s 回读后变了 %r→%r'
                                % (label, key, name, f1.get(name),
                                   f2.get(name)))
        for attr in ('esa', 'kmean', 'kfit'):
            o1, o2 = getattr(an1, attr), getattr(an2, attr)
            self.assertEqual(o1 is None, o2 is None,
                             '%s：%s 可用性回读后变了' % (label, attr))
            if o1 is None:
                continue
            for name, v1 in o1.items():
                if isinstance(v1, (int, float)) or v1 is None:
                    self.assertTrue(self._same(v1, o2.get(name)),
                                    '%s：%s.%s 回读后变了 %r→%r'
                                    % (label, attr, name, v1, o2.get(name)))
        for side in ('tables',):
            t1, t2 = getattr(an1, side), getattr(an2, side)
            self.assertEqual(sorted(t1), sorted(t2))
            for key in t1:
                self.assertEqual(
                    [(r['c'], r['kappa'], r['kappa_corr'], r['sigma_kappa'])
                     for r in t1[key]],
                    [(r['c'], r['kappa'], r['kappa_corr'], r['sigma_kappa'])
                     for r in t2[key]],
                    '%s：%s 逐瓶读数回读后变了' % (label, key))

    @staticmethod
    def _same(x, y):
        """NaN-safe 逐位比较（NaN==NaN 视为一致）。"""
        if x is None or y is None:
            return x is y
        if isinstance(x, float) and isinstance(y, float) \
                and x != x and y != y:
            return True
        return x == y

    def test_legacy_species_roundtrip(self):
        """旧口径 NaNO₃/HNO₃ 数据（web_state 快照）也要逐位读回。

        物种反查认下标写法（'NaNO₃'→NaNO3），组合式保持原顺序；
        「物种不在本版默认列表」只按**物种**告警一次，不许逐瓶刷屏。
        """
        data, cfg = self._legacy_data(), self._cfg()
        res, _cfg2, an2 = self._roundtrip(data, cfg, 'xlsx')
        self.assertEqual(res['data'], data)
        self.assertEqual(res['data']['combo'],
                         {'add': ['NaAc', 'HNO3'], 'sub': ['NaNO3']})
        sp_warns = [w for w in res['warnings'] if '不在本版默认物种' in w]
        self.assertEqual(len(sp_warns), 2, res['warnings'])
        # 计算内核按 SPECIES_ORDER 只算四个新物种（analysis.compute 的既有口径），
        # 旧物种读数必须**原样留在 data 里**（表不丢数），报告再按可用性提示
        self.assertEqual(sorted(an2.data['solutions']),
                         ['HAc', 'HNO3', 'NaAc', 'NaNO3'])

    def test_string_readings_preserved(self):
        """读数纪律：'0.0300' 读回还是字符串 '0.0300'，不许变成 0.03。

        末位有效位是报告口径的一部分（字符串保留原始写法）；
        σ_κ 由量程分档决定——两者都必须在回读后逐位不变。
        """
        data = self._real_data()
        res = self._roundtrip(data, self._cfg(), 'xlsx')[0]
        back = res['data']['solutions']['HAc']['kappa']
        self.assertEqual(back, data['solutions']['HAc']['kappa'])
        for a, b in zip(data['solutions']['HAc']['kappa'], back):
            self.assertIsInstance(b, str)
            self.assertEqual(self.conduct.sigma_kappa(a),
                             self.conduct.sigma_kappa(b))

    # ------------------------------------------------------------ 数量鲁棒
    def test_variable_bottle_counts(self):
        """每物种瓶数不写死（1 / 2 / 8 瓶），组合式项数不写死——行数从表读。"""
        data = self._real_data()
        data['solutions']['HAc'] = {'conc': ['25.00'], 'kappa': ['0.0256']}
        data['solutions']['NaAc'] = {'conc': ['25.00', '10.00'],
                                     'kappa': ['0.1990', '0.0820']}
        data['solutions']['NaCl'] = {
            'conc': ['%d.00' % (25 - i * 3) for i in range(8)],
            'kappa': ['0.%04d' % (2860 - i * 300) for i in range(8)]}
        data['combo'] = {'add': ['HAc'], 'sub': ['NaCl', 'NaAc']}
        res = self._roundtrip(data, self._cfg(), 'xlsx')[0]
        self.assertEqual(res['data'], data)
        self.assertEqual(res['info']['counts'],
                         {'NaCl': 8, 'NaAc': 2, 'HCl': 5, 'HAc': 1})
        res = self._roundtrip(data, self._cfg(), 'csv')[0]
        self.assertEqual(res['data'], data)

    def test_roundtrip_from_empty_base(self):
        """base 给空 dict 也能完整重建（表是完备的，不依赖当前值）。"""
        data, cfg = self._real_data(), self._cfg()
        res = self._roundtrip(data, cfg, 'xlsx', base={})[0]
        self.assertEqual(res['data'], data)

    def test_data_json_defaults_roundtrip(self):
        """内置默认数据（新物种口径）同样逐位往返。"""
        data = json.loads(json.dumps(self.conduct.DEFAULT_DATA))
        res = self._roundtrip(data, self._cfg(), 'xlsx')[0]
        self.assertEqual(res['data'], data)
        self.assertEqual(res['data']['combo'],
                         self.conduct.DEFAULT_COMBO)

    # ------------------------------------------------------------ 表结构/覆盖
    def test_all_readback_fields_covered(self):
        """导出表必须覆盖 电导率数据.json 的全部键（漏行是静默错数源头）。"""
        data = self._real_data()
        sheets = self.exportdata.tables(data, self._cfg(), None)
        self.assertEqual([n for n, _h, _r in sheets],
                         ['说明', '基础数据', '测量数据', '组合式', '结果'])
        base_labels = {r[0] for r in sheets[1][2]}
        scalar_labels = {lbl for lbl, _k, _u in self.exportdata.SCALAR_ROWS}
        self.assertEqual(base_labels, scalar_labels,
                         '基础数据表少行/多行（往返逐位断言的另一半保险）')
        scalar_keys = {k for _l, k, _u in self.exportdata.SCALAR_ROWS}
        for key in self.conduct.DEFAULT_DATA:
            self.assertTrue(key in scalar_keys or key in ('solutions', 'combo'),
                            'DEFAULT_DATA 里的 %s 在导出表里没有归宿' % key)
        self.assertEqual(sheets[2][2][:2],
                         [['NaCl', 1, '25.00', '0.2860'],
                          ['NaCl', 2, '10.00', '0.1176']])
        self.assertEqual({(r[0], r[1]) for r in sheets[3][2]},
                         {('加项', 'NaAc'), ('加项', 'HCl'), ('减项', 'NaCl')})
        info_labels = {r[0] for r in sheets[0][2]}
        for want in ('姓名', '学号', '组别 / 组号', '实验日期',
                     '室温 /℃', '大气压强 /kPa'):
            self.assertIn(want, info_labels, '说明表漏了封面行 %s' % want)

    def test_no_shared_or_local_paths_in_table(self):
        """本机路径与共享数据指针绝不进表（组内统计是外部数据）。"""
        cfg = self._cfg(data_dir='X:/某个/本机/目录',
                        shared_path='Y:/全组/共享数据表.xlsx',
                        shared_index=3)
        texts = []
        for _n, _h, rows in self.exportdata.tables(self._real_data(), cfg, None):
            for r in rows:
                texts.extend(str(cell) for cell in r)
        blob = ' | '.join(texts)
        for secret in ('X:/某个', 'Y:/全组', 'shared_path', 'shared_index',
                       'data_dir'):
            self.assertNotIn(secret, blob,
                             '导出表里出现了不该有的 %r' % secret)

    def test_results_sheet_ignored_on_readback(self):
        """「结果」表是换算值：即使被人改成 999，回读数据也不受任何影响。"""
        import openpyxl
        data, cfg = self._real_data(), self._cfg()
        with tempfile.TemporaryDirectory() as tmp:
            path, _raw = self._write(data, cfg, 'xlsx', tmp,
                                     an=self._analysis(data, cfg))
            wb = openpyxl.load_workbook(path)
            wb['结果'].cell(row=2, column=2, value=999.0)
            wb['结果'].cell(row=2, column=3, value=-1.0)
            wb.save(path)
            with open(path, 'rb') as fh:
                res = self.importdata.read('t.xlsx', fh.read(),
                                           copy.deepcopy(data))
        self.assertEqual(res['data'], data, '结果表的值被当成实测读了回来')
        self.assertIn('结果', res['info']['sheets'])   # 认得出，只是不读

    # ------------------------------------------------------------ 兼容/报错
    def test_missing_sheets_keep_current(self):
        """缺「说明/基础数据/组合式」表：沿用当前值并明说，绝不静默清空。"""
        import openpyxl
        data, cfg = self._real_data(), self._cfg()
        with tempfile.TemporaryDirectory() as tmp:
            path, _raw = self._write(data, cfg, 'xlsx', tmp,
                                     an=self._analysis(data, cfg))
            wb = openpyxl.load_workbook(path)
            for sheet in ('说明', '基础数据', '组合式'):
                wb.remove(wb[sheet])
            wb.save(path)
            with open(path, 'rb') as fh:
                res = self.importdata.read('m.xlsx', fh.read(),
                                           copy.deepcopy(data))
        self.assertEqual(res['data'], data, '缺表后读数被清空/覆盖了')
        self.assertEqual(res['config'], {}, '缺说明表时 config 应为空（沿用现值）')
        joined = '；'.join(res['warnings'])
        self.assertIn('说明', joined)
        self.assertIn('基础数据', joined)

    def test_renamed_sheets_and_extensionless_name(self):
        """工作表被改名 → 按表头辨认并告警；文件名没后缀 → 按内容头判格式。"""
        import openpyxl
        data, cfg = self._real_data(), self._cfg()
        with tempfile.TemporaryDirectory() as tmp:
            src, _raw = self._write(data, cfg, 'xlsx', tmp,
                                    an=self._analysis(data, cfg))
            wb = openpyxl.load_workbook(src)
            wb['测量数据'].title = 'Sheet1'
            wb['组合式'].title = '组合'
            dst = os.path.join(tmp, 'b.xlsx')
            wb.save(dst)
            with open(dst, 'rb') as fh:
                raw = fh.read()
        res = self.importdata.read('未命名-数据', raw, copy.deepcopy(data))
        self.assertEqual(res['data'], data)
        self.assertEqual(res['info']['format'], 'xlsx')
        self.assertTrue(any('改名' in w for w in res['warnings']),
                        res['warnings'])

    def test_garbage_raises_with_helpful_message(self):
        """不是本工具导出的表就明确报错（列出认识的列名），绝不静默填近似值。"""
        with self.assertRaises(self.importdata.ImportDataError):
            self.importdata.read('bad.xlsx', b'PK\x03\x04garbage', None)
        with self.assertRaises(self.importdata.ImportDataError) as ctx:
            self.importdata.read('bad.csv', 'a,b,c\n1,2,3\n'.encode('utf-8'),
                                 None)
        self.assertIn('区块', str(ctx.exception))
        with self.assertRaises(self.importdata.ImportDataError):
            self.importdata.read('空.xlsx', b'', None)
        # 有「测量数据」表头但没有任何数据行 → 报错而不是给空表
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = '测量数据'
        ws.append(['物种', '瓶号', '浓度 c / (mol·m⁻³)', 'κ / (S·m⁻¹)'])
        buf = io.BytesIO()
        wb.save(buf)
        with self.assertRaises(self.importdata.ImportDataError):
            self.importdata.read('e.xlsx', buf.getvalue(), None)
        # 完全没有测量数据的乱表头工作簿
        wb2 = openpyxl.Workbook()
        ws2 = wb2.active
        ws2.title = '随便'
        ws2.append(['foo', 'bar'])
        buf2 = io.BytesIO()
        wb2.save(buf2)
        with self.assertRaises(self.importdata.ImportDataError):
            self.importdata.read('x.xlsx', buf2.getvalue(), None)


class ConductServerEndpointTests(_ConductBase):
    """server 层 /api/export_data、/api/import_table、/api/fileb64 的契约。

    不真起 HTTP 服务（不留常驻进程、不占端口），直接调模块函数——
    路由分支只做 _body/_json 包装，逻辑全在这三个函数里。
    """

    @classmethod
    def _load_server(cls):
        cls.srv = support.load_module(TOOL, 'server')

    def test_export_then_import_bitwise_and_pure_read(self):
        data = self._real_data()
        ddir, out = self._env()
        self.conduct.save_data(ddir, data)
        json_path = os.path.join(ddir, self.conduct.DATA_FILENAME)
        before = _rb(json_path)
        cfg = self._cfg(data_dir=ddir)
        for fmt in ('xlsx', 'csv'):
            r = self.srv._export_data(cfg, None, fmt)
            self.assertTrue(r['ok'])
            self.assertTrue(r['path'].startswith(out),
                            '数据表应写到报告输出目录约定处')
            self.assertTrue(os.path.isfile(r['path']))
            with open(r['path'], 'rb') as fh:
                b64 = base64.b64encode(fh.read()).decode('ascii')
            ir = self.srv._import_table(
                {'b64': b64, 'name': os.path.basename(r['path'])}, cfg)
            self.assertTrue(ir['ok'])
            self.assertEqual(ir['data'], data, '%s 回读与导出前不一致' % fmt)
            for key in ('student_name', 'student_id', 'group', 'group_no',
                        'date', 'room_temp', 'pressure'):
                self.assertEqual(ir['config'][key], cfg[key],
                                 '%s 回读后封面字段变了' % key)
        # 纯读承诺：数据文件一个字节都没动，目录里也没多出文件
        self.assertEqual(_rb(json_path), before)
        self.assertEqual(sorted(os.listdir(ddir)),
                         [self.conduct.DATA_FILENAME])

    def test_export_uses_payload_edits_without_saving(self):
        """界面上未保存的编辑也要进导出表（与 /api/calc 的磁盘口径互补）。"""
        data = self._real_data()
        ddir, _out = self._env()
        self.conduct.save_data(ddir, data)
        cfg = self._cfg(data_dir=ddir)
        payload = copy.deepcopy(data)
        payload['solutions']['HAc']['kappa'][0] = '0.0260'
        r = self.srv._export_data(cfg, payload, 'xlsx')
        with open(r['path'], 'rb') as fh:
            b64 = base64.b64encode(fh.read()).decode('ascii')
        ir = self.srv._import_table({'b64': b64, 'name': 'x.xlsx',
                                     'data': payload}, cfg)
        self.assertEqual(ir['data']['solutions']['HAc']['kappa'][0], '0.0260')
        # 且没顺手落盘
        self.assertEqual(self.conduct.load_data(ddir)[0]['solutions']
                         ['HAc']['kappa'][0],
                         data['solutions']['HAc']['kappa'][0])

    def test_export_lockfile_renames(self):
        """同名表被 Excel 占用（~$ 锁文件）→ 换带序号文件名重试。"""
        data = self._real_data()
        ddir, out = self._env()
        self.conduct.save_data(ddir, data)
        cfg = self._cfg(data_dir=ddir)
        r1 = self.srv._export_data(cfg, None, 'xlsx')
        stem = os.path.splitext(self.srv._report_filename(cfg))[0]
        lock = os.path.join(out, stem, '~$%s-数据.xlsx' % stem)
        open(lock, 'w').close()
        r2 = self.srv._export_data(cfg, None, 'xlsx')
        self.assertNotEqual(os.path.basename(r2['path']),
                            os.path.basename(r1['path']))
        self.assertIn('Excel', r2['note'])

    def test_import_config_whitelist(self):
        """config 走白名单：野键不混进返回 config；表里被塞共享路径行也无效。"""
        data = self._real_data()
        ddir, _out = self._env()
        self.conduct.save_data(ddir, data)
        cfg = self._cfg(data_dir=ddir)
        r = self.srv._export_data(cfg, None, 'xlsx')
        with open(r['path'], 'rb') as fh:
            b64 = base64.b64encode(fh.read()).decode('ascii')
        evil = dict(cfg, evil='x')
        # 真实链路里 cfg 已过 _config_from（那里就把野键滤掉），
        # _import_table 再走一遍 _coerce 兜底
        cfg_clean = self.srv._config_from({'config': evil})
        self.assertNotIn('evil', cfg_clean)
        ir = self.srv._import_table({'b64': b64, 'name': 'x.xlsx',
                                     'config': evil}, cfg_clean)
        self.assertNotIn('evil', ir['config'])
        # 表里没有 data_dir/shared_*：一律沿用当前值，不被请求带跑
        self.assertEqual(ir['config']['data_dir'], ddir)
        self.assertEqual(ir['config']['shared_path'], cfg['shared_path'])
        # 篡改说明表，塞「共享数据路径 / shared_index」两行 → 仍无效
        import openpyxl
        wb = openpyxl.load_workbook(r['path'])
        wb['说明'].append(['共享数据路径', 'Y:/别人的/表.xlsx'])
        wb['说明'].append(['shared_index', 4])
        with tempfile.TemporaryDirectory() as tmp:
            p2 = os.path.join(tmp, 'tampered.xlsx')
            wb.save(p2)
            with open(p2, 'rb') as fh:
                b64t = base64.b64encode(fh.read()).decode('ascii')
        ir2 = self.srv._import_table({'b64': b64t, 'name': 'tampered.xlsx'},
                                     cfg)
        self.assertEqual(ir2['config'].get('shared_path'), cfg['shared_path'])
        self.assertEqual(ir2['config'].get('shared_index'),
                         cfg['shared_index'])
        self.assertEqual(ir2['data'], data)

    def test_fileb64_limits(self):
        """/api/fileb64：限数据目录内 + DATA_EXTS 白名单 + 文件存在。"""
        ddir, _out = self._env()
        self.conduct.save_data(ddir, self._real_data())
        ok = self.srv._file_b64({'dir': [ddir],
                                 'rel': [self.conduct.DATA_FILENAME]})
        self.assertTrue(ok['ok'])
        self.assertEqual(base64.b64decode(ok['b64']),
                         _rb(os.path.join(ddir, self.conduct.DATA_FILENAME)))
        bad = self.srv._file_b64({'dir': [ddir],
                                  'rel': ['..' + os.sep + 'secret.json']})
        self.assertFalse(bad['ok'], '../ 穿越必须被拒')
        for rel in ('x.exe', 'x.docx'):
            with open(os.path.join(ddir, rel), 'wb') as fh:
                fh.write(b'x' * 10)
            self.assertFalse(self.srv._file_b64({'dir': [ddir],
                                                 'rel': [rel]})['ok'],
                             '%s 不在数据后缀白名单里' % rel)
        self.assertFalse(self.srv._file_b64({'dir': [ddir],
                                             'rel': ['没这个文件.xlsx']})['ok'])

    def test_routes_registered_and_state_shape_untouched(self):
        """三条新路由挂在 Handler 上；/api/state 响应结构只增不减（快照绑定）。"""
        import inspect
        src = inspect.getsource(self.srv)
        for marker in ("'/api/export_data'", "'/api/import_table'",
                       "'/api/fileb64'"):
            self.assertIn(marker, src, '路由 %s 没接上' % marker)
        s = self.srv._summary(self._analysis(self._real_data(), self._cfg()))
        fixture = support.FIXTURES / 'web_state' / '电导率工具.json'
        with open(fixture, 'rb') as fh:
            want = set(json.loads(fh.read().decode('utf-8')))
        self.assertTrue(want.issubset(set(s)),
                        '/api/state 少了快照里的键：%s' % (want - set(s)))


if __name__ == '__main__':
    unittest.main()
