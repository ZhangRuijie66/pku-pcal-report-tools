# -*- coding: utf-8 -*-
"""全部模块的报告图：非双轴图不得显示上方/右侧刻度。

字号与线宽按各模块 report.py 的实际插入宽度换算，不能在这里用一个
全局 pt 值断言；但“上/右侧不出刻度”是跨模块的硬约束，适合在
真实报告出图时统一守门。
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import matplotlib.figure

sys.path.insert(0, str(Path(__file__).resolve().parent))
import module_cases


class AllReportFigureTickTests(unittest.TestCase):
    def test_every_report_axis_hides_top_and_right_ticks(self):
        cases, errors = module_cases.build_cases()
        self.assertFalse(errors, '基准数据构建失败：%s' % errors)
        original_savefig = matplotlib.figure.Figure.savefig
        checked = []

        def savefig(fig, *args, **kwargs):
            for ax in fig.axes:
                if not ax.axison:
                    continue
                path = args[0] if args else kwargs.get('fname', '<memory>')
                self.assertFalse(ax.xaxis.get_major_ticks()[0].tick2line.get_visible(),
                                 '%s：上方刻度未关闭' % path)
                self.assertFalse(ax.yaxis.get_major_ticks()[0].tick2line.get_visible(),
                                 '%s：右侧刻度未关闭' % path)
            checked.append(fig)
            return original_savefig(fig, *args, **kwargs)

        with mock.patch.dict(os.environ, {'PCAL_TEST_NOCACHE': '1'}), \
                mock.patch.object(matplotlib.figure.Figure, 'savefig', savefig):
            for label, case in cases.items():
                with self.subTest(module=label):
                    before = len(checked)
                    module_cases.generate_report(case)
                    self.assertGreater(len(checked), before, '%s 没有生成图' % label)

        self.assertGreaterEqual(len(checked), 40, '实际检查图数异常：%d' % len(checked))


if __name__ == '__main__':
    unittest.main(verbosity=2)
