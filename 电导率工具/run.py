# -*- coding: utf-8 -*-
"""电导率实验报告一键生成 —— 启动入口。

    python run.py                 启动本地网页界面
    python run.py --test          无界面自检：读默认数据并生成一份报告
    python run.py --port 8751     指定端口
    python run.py --no-browser    不自动打开浏览器
"""
from __future__ import annotations

import os
import sys


# GBK 控制台兜底：自检会打印 ⚠/·/Δ/α 这类字符，cp936 编不出来会抛
# UnicodeEncodeError 把整个 --test 打断（只影响打印，不该中止计算）。
def _safe_stdout():
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, 'encoding', '') or '').lower()
        if stream is None or 'utf' in enc:
            continue
        try:
            stream.reconfigure(errors='replace')
        except (AttributeError, ValueError, OSError):
            pass


_safe_stdout()

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def self_test():
    # 封面字段从个人档案读：可移植包被别人解压后，自检报告不该印出作者的名字。
    # 没填就到入口页「个人档案」里补，这里留空也能跑通（只在报告里空着）。
    from pcal import profile as _profile
    _who, _missing = _profile.personal(required=('student_name', 'student_id'))
    if _missing:
        print('提示：个人档案里还没填 %s，自检报告的封面会是空的。'
              % '、'.join(_missing))
    from pcal.analysis import Analysis, default_config
    from pcal import conduct as _conduct
    from pcal import report as rpt
    from pcal.server import TEMPLATE, OUT_DIR

    cfg = default_config()
    cfg.update(student_name=_who["student_name"], student_id=_who["student_id"], group=_who["group"], group_no=_who["group_no"],
               date='2026/10/16', room_temp=21.3, pressure=102.2)
    an = Analysis(cfg)
    # 自检回归钉在 **2025 示例数据** 上：Λm∞ 与 K° 的基准值全靠 sample_data()。
    # 2026-12 起「无已保存数据」落盘的是 empty_data() 空壳（读数留空），
    # 若这里还走 Analysis(cfg).run() 从磁盘读，干净机器上自检会拿空壳
    # 算出一排 NaN（或误读用户真实数据）。显式注入，不读盘也不写盘。
    an.data = _conduct.sample_data()
    an.data_dir = '(内置示例数据——自检专用)'
    an.data_path = None
    an.compute()
    print('数据文件：', an.data_dir)
    if an.warnings:
        for w in an.warnings:
            print('  ⚠', w)
    for key in ('NaCl', 'NaAc', 'HCl'):
        f = an.fits[key]
        print('%s: Λm∞=(%.5f ± %.5f) S·m²·mol⁻¹  r=%.2f'
              % (key, f['lam_inf'], f['sigma_inf'], f['r']))
    print('Λm∞(HAc) = (%.5f ± %.5f) S·m²·mol⁻¹'
          % (an.esa['lam_inf'], an.esa['sigma']))
    km, kf = an.kmean, an.kfit
    print('K° 求平均法  = (%.4f ± %.4f)×10⁻⁵' % (km['mean'] * 1e5, km['sigma'] * 1e5))
    print('K° 拟合直线法 = (%.4f ± %.4f)×10⁻⁵  r=%.5f'
          % (kf['K'] * 1e5, kf['sigma_K'] * 1e5, kf['r']))
    print('Ka 文献 = %.4g' % __import__('pcal.conduct', fromlist=['x']).KA_HAC)

    out_dir = os.path.join(OUT_DIR, '自检报告（电导率）')
    out = os.path.join(out_dir, '自检报告.docx')
    # 自检报告不是提交稿：个人档案没填时用占位值兜底，绕开导出封面守门
    # （绪论课第 41 页：封面七项缺一不得分——只拦真实导出，不拦自检）。
    for _k, _ph in (('student_name', '自检'), ('student_id', '0000000000'),
                    ('group', '0'), ('group_no', '0'),
                    ('date', '—'), ('room_temp', 25.0), ('pressure', 101.3)):
        if cfg.get(_k) in (None, ''):
            cfg[_k] = _ph
    rpt.build_report(an, cfg, out, os.path.join(out_dir, 'figures'),
                     TEMPLATE, progress=lambda m: print('  ·', m))
    print('已生成：', out, os.path.getsize(out), 'bytes')


def main():
    if '--test' in sys.argv:
        self_test()
        return
    from pcal.server import main as serve
    serve()


if __name__ == '__main__':
    main()
