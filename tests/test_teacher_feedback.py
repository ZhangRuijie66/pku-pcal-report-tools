# -*- coding: utf-8 -*-
"""按老师批改（偶极矩批改 PDF + 磁化率网页截图反馈）的回归测试（不启 HTTP）。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support


class MagneticFormatTests(unittest.TestCase):
    def test_parallel_count_not_electron_dict(self):
        ana = support.load_module('磁化率工具', 'analysis')
        mag = support.load_module('磁化率工具', 'magnetic')
        res = mag.process_all(mag.sample_data())
        an = ana.run_analysis(mag.sample_data())
        txt = ana.format_results(an)
        self.assertIn('5 cm（1 次）', txt, txt)
        self.assertIn('5 cm（2 次）', txt, txt)
        self.assertNotIn('{3.0:', txt)
        self.assertEqual(res['by_sample']['未知样'][5.0]['count'], 2)
        self.assertIsInstance(res['by_sample']['未知样'][5.0]['n'], dict)

    def test_appendix_b0_table_matches_raw_readings(self):
        import docx
        from unittest import mock
        srv = support.load_module('磁化率工具', 'server')
        rep = support.load_module('磁化率工具', 'report')
        mag = support.load_module('磁化率工具', 'magnetic')
        data = mag.sample_data()
        cfg = dict(srv.default_config(), report_version='lite', student_name='测',
                   student_id='0', group='1', group_no='1', date='d',
                   room_temp=21.7, pressure=101.3)
        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / 'a.docx')
            with mock.patch.object(rep, 'INTRO_IMG', ''):
                rep.build_report(srv.run_analysis(data, cfg), cfg, out,
                                 str(Path(tmp) / 'f'), srv.TEMPLATE)
            doc = docx.Document(out)
            texts = [p.text for p in doc.paragraphs]
            self.assertIn('附录', texts)
            self.assertTrue(any(t.startswith('表A1') for t in texts))
            tb = doc.tables[-1]
            self.assertEqual(len(tb.columns), 7)
            # 第 2 行（空管）第 2 格应为 0 A 下的 B₀ 实测值 4.2
            self.assertEqual(tb.rows[1].cells[1].text, '4.2')
            self.assertEqual(tb.rows[1].cells[2].text, '206.0')

    def test_chi_m_plot_clean_ticks_and_unit_scale(self):
        import matplotlib.pyplot as plt
        plotting = support.load_module('磁化率工具', 'plotting')
        ana = support.load_module('磁化率工具', 'analysis')
        mag = support.load_module('磁化率工具', 'magnetic')
        an = ana.run_analysis(mag.sample_data())
        with tempfile.TemporaryDirectory() as tmp:
            p = str(Path(tmp) / 'chi.png')
            plotting.plot_molar_susceptibility(an['chart'], p)
            self.assertGreater(Path(p).stat().st_size, 1000)
        fig, ax = plt.subplots()
        try:
            plotting._clean_axis_ticks(ax, -0.4, 2.3)
            labels = [t.get_text() for t in ax.get_xticklabels()]
            self.assertTrue(labels, '应有刻度标签')
            decs = {(s.split('.')[1] if '.' in s else '') for s in labels}
            decs_len = {len(d) for d in decs}
            self.assertEqual(len(decs_len), 1,
                             '同一坐标轴刻度小数位必须一致：%r' % labels)
        finally:
            plt.close(fig)


class DipoleTeacherFeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dip = support.load_module('偶极矩工具', 'dipole')
        cls.rep = support.load_module('偶极矩工具', 'report')
        cls.ana_mod = support.load_module('偶极矩工具', 'analysis')
        cls.expd = support.load_module('偶极矩工具', 'exportdata')

    def _build(self, ver='lite', cfg_extra=None, high_conc=False):
        cfg = dict(self.ana_mod.default_config(), report_version=ver)
        for k, v in {
            'student_name': '测试', 'student_id': '0000000000', 'group': '3',
            'group_no': '8', 'date': '2026-12-09', 'room_temp': 22.5,
            'pressure': 102.7,
        }.items():
            cfg[k] = v
        cfg.update(cfg_extra or {})
        data = self.dip.sample_data()
        if high_conc:
            data['solutions'][-1]['m_butanol'] = 1.555
            data['solutions'][-1]['m_solvent'] = 9.980
        an = self.dip.analyze(data, cfg)
        self.expd.attach(an, data, cfg)
        tmp = tempfile.TemporaryDirectory()
        out = str(Path(tmp.name) / 'r.docx')
        tpl = str(Path(support.REPO_ROOT) / '偶极矩工具' / 'templates' / '偶极矩报告模板2026.docx')
        with mock.patch.object(self.rep, 'INTRO_IMG', ''):
            self.rep.build_report(an, cfg, out, str(Path(tmp.name) / 'figs'), tpl)
        return an, out, tmp

    def test_uncertainty_one_sig_digit_aligned(self):
        self.assertEqual(self.rep.pm1(1.545, 0.043), '1.54 ± 0.04')
        self.assertEqual(self.rep.unc1(0.00099), '0.001')
        self.assertEqual(self.rep.pm1(2.22493, 0.00099), '2.225 ± 0.001')

    def test_lite_discussion_and_temperature_text(self):
        import docx
        an, out, tmp = self._build('lite', high_conc=True)
        try:
            doc = docx.Document(out)
            texts = [p.text for p in doc.paragraphs]
            joined = '\n'.join(texts)
            self.assertIn('4 讨论与结论', joined)
            self.assertIn('4.1 讨论', texts)
            self.assertIn('4.2 结论', texts)
            self.assertNotIn('本节未逐项展开', joined)
            self.assertNotIn('温度仍取', joined)
            self.assertNotIn('表明测量准确可靠', joined)
            self.assertIn('温度不同不能直接比较', joined)
            self.assertTrue(any('表4' in t and '温度' in t for t in texts),
                            '表4 题注须注明温度条件：%r' % [t for t in texts if '表4' in t])
            self.assertIn('浓度偏高', joined)
            warns = self.rep.report_check.audit_docx(out)
            self.assertFalse([w for w in warns if w.startswith('讨论和结论')],
                             '讨论+结论字数不应超 1000：%r' % warns)
        finally:
            tmp.cleanup()

    def test_full_discussion_under_limit_and_temp_fields(self):
        import docx
        an, out, tmp = self._build('full', {'rho_temp_C': 26.0, 'pykno_temp_C': 22.5})
        try:
            self.assertAlmostEqual(an['rho_w'], self.dip.water_density(22.5), places=12)
            texts = '\n'.join(p.text for p in docx.Document(out).paragraphs)
            self.assertIn('两次测量温度不同', texts)
            self.assertIn('26.0 ℃', texts)
            warns = self.rep.report_check.audit_docx(out)
            self.assertFalse([w for w in warns if w.startswith('讨论和结论')],
                             '完整版讨论+结论字数不应超 1000：%r' % warns)
        finally:
            tmp.cleanup()

    def test_rho_figure_axis_range_and_ticks(self):
        import matplotlib.pyplot as plt
        plotting = support.load_module('偶极矩工具', 'plotting')
        an = self.dip.analyze(self.dip.sample_data(), self.ana_mod.default_config())
        fig = plotting.make_rho_figure(an)
        try:
            ax = fig.axes[0]
            lo, hi = ax.get_ylim()
            self.assertLess(hi - lo, 0.01,
                            'ρ 图 y 轴范围应紧贴数据，不能仍是 0.765–0.785：%r' % ((lo, hi),))
            labels = [t.get_text() for t in ax.get_yticklabels() if t.get_text()]
            self.assertTrue(labels)
            nd = {len(s.split('.')[1]) if '.' in s else 0 for s in labels}
            self.assertEqual(len(nd), 1, 'y 轴刻度小数位须一致：%r' % labels)
        finally:
            plt.close(fig)


if __name__ == '__main__':
    unittest.main()
