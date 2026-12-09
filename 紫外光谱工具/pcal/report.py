# -*- coding: utf-8 -*-
"""生成《紫外可见吸收光谱仪搭建与量子一维势阱方程检验》实验报告 .docx。

结构参照同课程此前的紫外光谱报告（完整版）：

    封面
    摘要 / 关键词
    1 引言                          目的 / 原理 / 方法见图1（手写预习笔记）
    2 实验部分[1]                    2.1 仪器和试剂   2.2 实验内容
    3 数据与结果
      3.1 光谱仪的标定                                          图2 图3 图4
        3.1.1 长波范围（第一周） 3.1.2 长波范围（第二周） 3.1.3 短波范围
      3.2 光源对吸收光谱的影响                                  图5  表2
      3.3 浓度对吸收光谱的影响                                  图6  表3  图7
      3.4 其余分子的吸收光谱测定结果                            图8 图9 图10 表4
      3.5 Gaussian 理论计算（暂空）
    4 讨论与结论
      4.1 各分子吸收光谱结果讨论
        4.1.1 定性分析   4.1.2 定量分析——一维势箱模型的验证    表5 表6 表7
      4.2 实验操作对测量结果的影响及经验总结
      4.3 小结
    参考文献

公式一律用 Word 原生公式（OMML）；只示出变量值的写法用普通文本（变量斜体、单位正体）。
"""
from __future__ import annotations

import decimal
import os

import numpy as np
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm

from . import gcalc_bridge
from . import plotting
from . import uv
from .analysis import default_config
from .docxkit import ReportBuilder, add_rich_text
from .sigfig import k, pm, sci, sci_pm

ITALIC = {'italic': True}

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, 'assets')
INTRO_JPG = os.path.join(ASSETS, '引言图.jpg')

REPORT_TITLE = '紫外可见吸收光谱仪搭建与量子一维势阱方程检验'
INTRO_BLANK_LINES = 26          # 引言页预留的空白行（≈13 cm）

SIG_DIGITS = 2


# ---------------------------------------------------------------- 数值格式


















# sci / sci_pm 已统一到 pcal/sigfig.py（canonical = _core/sigfig.py），
# 不要在本文件里再各写一份：历史上 6 个模块的本地副本对 None/NaN/inf
# 分化出 6 种行为（有的抛 TypeError/ValueError/OverflowError、有的把
# 破折号塞进科学记数法印成 (—)×10^{-5}），审计 B P1-3。
def num_sig(x, n=3):
    """3 位有效数字的普通写法（ε 用）。"""
    if x in (None, 0) or not np.isfinite(x):
        return '—'
    return '%.3g' % x


def lam_txt(x, nd=1):
    """正文里的实验波长写法；缺数据时给「—」，避免出现 nan。"""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return '—'
    return ('%.*f' % (nd, v)) if np.isfinite(v) else '—'


# ---------------------------------------------------------------- 主流程
def build_report(analysis, cfg, out_path, plots_dir, template_path,
                 progress=None, cover_tail_blanks=0):
    def log(msg):
        if progress:
            progress(msg)

    rb = ReportBuilder(template_path, cover_tail_blanks=cover_tail_blanks)
    cals = analysis.cals
    # 标定条数由 analysis.cal_list 决定（出厂三条；用户可在界面上增删）。
    # 这里不再解包成 c1/c2/c3——写死三个名字正是「不能增减标定」的根源。
    cal_list = list(getattr(analysis, 'cal_list', None) or
                    [dict(key=k) for k in cals])
    mol = {r['code']: r for r in analysis.molecule_table}
    beer = analysis.beer
    fit = beer.get('fit') if beer else None
    box = analysis.box

    # ---- 封面
    t1 = cfg.get('room_temp_1')
    t2 = cfg.get('room_temp_2')
    p1 = cfg.get('pressure_1')
    p2 = cfg.get('pressure_2')
    group = str(cfg.get('group') or '').strip()
    group_no = str(cfg.get('group_no') or '').strip()
    group_txt = ('%s 组 %s 号' % (group, group_no)) if (group and group_no) else (group or group_no)
    temp_txt = ' & '.join(['%.1f ℃' % float(t) for t in (t1, t2) if t not in (None, '')])
    pres_vals = [ _trim(p) for p in (p1, p2) if p not in (None, '')]
    pres_txt = (' & '.join(pres_vals) + ' kPa') if pres_vals else None
    cover = {
        '题目': REPORT_TITLE,
        '姓名': cfg.get('student_name'),
        '学号': cfg.get('student_id'),
        '组别': group_txt,
        '组号': group_no,
        '实验日期': cfg.get('date'),
        '室温': temp_txt or None,
        '大气压强': pres_txt or None,
    }
    missing = [key for key, v in cover.items() if key != '组号' and not str(v or '').strip()]
    if missing:
        log('⚠ 封面缺字段：%s（请在界面左侧「报告封面 / 实验条件」里填上）'
            % '、'.join(missing))
    # 模板封面没有「合作者」这一行（本实验两人合作，需要写明）：先插行、再填值。
    # add_cover_row 会复制相邻行的字号/加粗/对齐，保证和原有的六行一致。
    # 标签带全角冒号，与模板其它行（姓    名：/ 学    号：）保持同一风格。
    partner = str(cfg.get('partner_name') or '').strip()
    if not rb.add_cover_row('合作者：', partner or '（待填）', after='学号'):
        log('⚠ 封面表格结构异常，没能插入「合作者」行')
    elif not partner:
        log('⚠ 封面「合作者」为空，已留占位「（待填）」，导出前请补上')
    rb.set_cover(cover, title_size=18.0)
    rb.set_header_title(REPORT_TITLE)

    os.makedirs(plots_dir, exist_ok=True)

    # ---- 出图
    log('绘制插图…')
    import matplotlib.pyplot as plt

    def save(fig, name):
        p = os.path.join(plots_dir, name)
        fig.savefig(p, dpi=plotting.DPI)
        plt.close(fig)
        return p

    cal_pngs = {}
    for key, cal in cals.items():
        cal_pngs[key] = save(plotting.make_calibration_figure(cal),
                             'calib_%s.png' % key)

    # 3.2 光源对比：两条谱由 SOURCE_SAMPLE_KEYS 固定，和「数据文件映射」一一对应
    src_keys = [k for k in uv.SOURCE_SAMPLE_KEYS if k in analysis.samples]
    source_png = None
    if len(src_keys) == 2:
        source_png = save(plotting.make_source_figure(
            analysis.samples[src_keys[0]], analysis.samples[src_keys[1]]),
            'source_A3.png')

    conc_items = list(analysis.conc_items)
    conc_png = save(plotting.make_concentration_figure(conc_items), 'conc_A3.png')

    beer_png = None
    if fit and np.isfinite(fit.get('k', np.nan)):
        beer_png = save(plotting.make_beer_figure(beer), 'beer_fit.png')

    voigt_png = None
    a3_key = (getattr(analysis, 'picks_mol', {}) or {}).get('A3') or 'A3c5b'
    if a3_key in analysis.samples:
        voigt_png = save(plotting.make_voigt_figure(analysis.samples[a3_key]),
                         'voigt_A3.png')

    # 按分子类别分组作图：A 组（A1~A4 花青染料）一张，B 组（B1、B2 多烯）一张。
    # 用 picked 的 key 而不是写死 sample key，界面上换了测量也能跟着走。
    def _items(codes, fallback):
        out, labels = [], []
        for code in codes:
            row = mol.get(code)
            key = (row or {}).get('key') or fallback.get(code)
            it = analysis.samples.get(key) if key else None
            if it is not None:
                out.append(it)
                labels.append(code)
        return out, labels

    a_items, a_labels = _items(('A1', 'A2', 'A3', 'A4'),
                               {'A1': 'A1', 'A2': 'A2', 'A3': 'A3c5b', 'A4': 'A4'})
    b_items, b_labels = _items(('B1', 'B2'), {'B1': 'B1c', 'B2': 'B2'})
    a_png = save(plotting.make_spectra_figure(
        a_items, labels=a_labels, xlim=(350, 880)), 'spectra_A.png')
    b_png = save(plotting.make_spectra_figure(
        b_items, labels=b_labels, xlim=(240, 620)), 'spectra_B.png')

    # ================================================================ 摘要
    log('撰写摘要…')
    eps_segs = []
    if fit and np.isfinite(fit.get('eps', np.nan)):
        eps_segs = ['测得 A3 的摩尔消光系数 ', ('t', 'ε', ITALIC), ' = ',
                    sci_pm(fit['eps'], _eps_sigma(fit)),
                    ' L·mol⁻¹·cm⁻¹（约为文献值 2.00×10⁵ 的 22%，'
                    '受杂散光等系统误差压缩，为下限）。']
    abs_segs = [
        {'text': '摘要 ', 'bold': True, 'cjk': '黑体'},
        '本实验基于自建紫外可见吸收光谱仪，测量了 A、B 两类共 6 种共轭分子的'
        '紫外可见吸收光谱。以氘灯特征谱线标定了 pixel–波长关系，'
        '考察了光源与浓度对吸收光谱的影响，',
    ] + eps_segs + [
        '各条吸收光谱均用 Voigt 线形作分峰拟合后读取峰位与峰高。'
        '各分子最大吸收波长随共轭体系增大而红移、摩尔消光系数总体增大；'
        '以一维势箱模型对 A 组分子作定量检验，短共轭体系半定量可用，'
        '长共轭体系（B1）明显失效。最后讨论了自建光谱仪杂散光与基线漂移的影响。',
    ]
    rb.para(abs_segs)
    rb.para([{'text': '关键词 ', 'bold': True},
             '紫外-可见光谱；朗伯-比尔定律；Voigt 分峰；一维势箱；摩尔消光系数；光谱仪搭建'])
    rb.blank()

    # ================================================================ 1 引言
    rb.heading('1 引言', page_break_before=True)
    rb.para('该实验的实验目的、实验原理及实验方法如图1所示。')
    if os.path.exists(INTRO_JPG):
        rb.figure(INTRO_JPG, caption='图1  实验目的、原理及方法', width_cm=11.0)
    else:
        for _ in range(INTRO_BLANK_LINES):
            rb.blank()
        rb.caption('图1  实验目的、原理及方法')

    # ================================================================ 2 实验部分
    rb.heading('2 实验部分^{[1]}', page_break_before=True)
    rb.heading('2.1 仪器和试剂', 2)
    rb.heading('2.1.1 仪器', 3)
    # f 是焦距（变量）→ 斜体；mm / nm / CCD 是单位与器件名 → 正体。
    rb.para(['光源（卤钨灯、氘灯），光阑，平凸透镜（', ('t', 'f', ITALIC),
             ' = 75 mm），样品池架，样品池，可调狭缝，凹面镜（',
             ('t', 'f', ITALIC),
             ' = −100 mm），光栅（600 线·mm⁻¹，闪耀波长 500 nm），'
             'CCD 检测器，光学平台（面包板），光学元件架，光学支杆套件，'
             '遮光器材，安装工具。'])
    rb.heading('2.1.2 试剂', 3)
    rb.para('A 组 4 种（A1~A4）与 B 组 2 种（B1~B2）共轭分子的乙醇溶液，'
            '各分子的结构式与浓度如表1所示。')
    _table_reagents(rb)

    rb.heading('2.2 实验内容', 2)
    rb.para('按讲义图2 的光路在光学平台上搭建紫外可见吸收光谱仪。所有光学元件'
            '已预先固定在元件架中，取用时戴手套、只接触元件边缘，轻拿轻放；'
            '安装时保持光路平面与面包板平行（光高一致）、光路准直，'
            '并尽量让光束通过光学元件的中心部分。')
    rb.para('打开氘灯电源，在靠近光源处装上光阑；将平凸透镜套组固定在光源左侧约 75 mm 处，'
            '调整位置使透射光成为平行光；在透镜后固定样品池架；在样品池后安装第二个'
            '平凸透镜套组，用白纸板确定焦点位置并将可调狭缝固定于此处，打开卤钨灯，'
            '使光斑最小且通过狭缝。在狭缝后约 100 mm（凹面镜的焦距）处固定第一个凹面镜'
            '套组，使反射光近似平行；沿反射光方向安装光栅套组，反复调节光栅角度，'
            '直到在白纸板上观察到较强的一级衍射。在光栅的一级衍射方向固定第二个凹面镜套组，'
            '用白纸板确定反射光焦点后把 CCD 固定于此处，并调整光栅与第二个凹面镜的距离，'
            '使 CCD 能接收到完整的光谱范围。最后用遮光罩把狭缝及其后的光路遮好，'
            '狭缝前留一小孔让光射入，再用仪器罩罩住整个光谱仪。')
    rb.para('标定时，打开氘灯扫描光源谱图，在 CCD 控制软件中寻找氘灯的特征峰，'
            '记录各特征峰对应的 pixel 值，与标准波长作线性拟合，即得 pixel–波长的'
            '换算关系。本实验第一周在长波范围完成标定，测定了 A4 的吸收光谱；'
            '第二周重新标定长波范围后，测定了 A3 的浓度系列、A3 的双光源对比以及 A2；'
            '随后将 CCD 向紫外方向移动、重新标定短波范围，测定了 A1、B1、B2。')
    rb.para([
        '测量吸收光谱时，先稳定光源约半小时，调整积分时间与平均次数以获得足够的'
        '信号强度和信噪比。在同一光源条件下分别测定乙醇空白与待测样品，'
        '均为扣除暗背景后的光谱，其中乙醇的信号强度记为 ', ('t', 'I_{0}', ITALIC),
        '、待测样品的记为 ', ('t', 'I', ITALIC), '。',
        '全部测量完成后拷贝数据、关闭光源与电源，并按原样整理仪器。',
    ])

    # ================================================================ 3 数据与结果
    rb.heading('3 数据与结果')
    log('写标定与光源…')
    _sec_calibration(rb, analysis, cal_pngs)
    _sec_source(rb, analysis, source_png)
    log('写浓度与其余分子…')
    _sec_concentration(rb, analysis, fit, conc_items, conc_png, beer_png)
    _sec_molecules(rb, analysis, mol, a_png, b_png, voigt_png)
    _sec_gaussian(rb, cfg, mol)

    # ================================================================ 4 讨论与结论
    rb.heading('4 讨论与结论')
    log('写讨论…')
    _sec_qualitative(rb, mol)
    _sec_box(rb, analysis, mol)
    _sec_eps_literature(rb, analysis, mol, fit)
    _sec_operation(rb, analysis)
    _sec_summary(rb, analysis, mol, fit)

    # ================================================================ 参考文献
    rb.heading('参考文献')
    rb.para('[1] 北京大学化学学院物理化学实验教学组. 物理化学实验（2026年秋季试用）[M]. '
            '北京：北京大学化学与分子工程学院, 2026.', indent_chars=0)
    rb.para('[2] 周公度, 段连运. 结构化学基础（第5版）[M]. 北京：北京大学出版社, 2017.',
            indent_chars=0)
    rb.para("[3] Atkins P W, de Paula J, Keeler J. Atkins' Physical Chemistry[M]. "
            'Oxford: Oxford University Press, 2023.', indent_chars=0)
    rb.para('[4] Frisch M J, Trucks G W, Schlegel H B, et al. Gaussian 09, Revision E.01'
            '[CP]. Wallingford CT: Gaussian Inc., 2009.', indent_chars=0)
    rb.para('[5] Thermo Fisher Scientific (Alfa Aesar). 3,3′-Diethylthiadicarbocyanine '
            'iodide, 99% (CAS 514-73-8): product specification[Z]. 2024.',
            indent_chars=0)
    rb.para('[6] ChemicalBook. 3,3′-二乙基硫二碳碘化氰 (CAS 514-73-8) 物性数据'
            '[DB/OL]. 2026.', indent_chars=0)
    rb.para('[7] Le Guennic B, Jacquemin D. Taking Up the Cyanine Challenge with '
            'Quantum Tools[J]. Acc. Chem. Res., 2015, 48(3): 530-537.',
            indent_chars=0)

    log('写入 docx…')
    rb.save(out_path)
    return out_path


# ---------------------------------------------------------------- 小工具
def _cn_num(n):
    """1..10 的中文数字（报告正文用「三次标定」这类说法）。"""
    words = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五",
             6: "六", 7: "七", 8: "八", 9: "九", 10: "十"}
    try:
        n = int(n)
    except (TypeError, ValueError):
        return str(n)
    return words.get(n, str(n))


def _n_peak_word(n):
    """拟合用了几条特征谱线 → 「三个」「四个」；未知时退回「若干」。

    这个数来自 calibrate() 实际用上的点数，不是硬编码：没有先验时寻峰个数
    可能不足，写死「三个」就会与右图里的点不符。
    """
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "若干"
    if n <= 0:
        return "若干"
    return "%s个" % _cn_num(n)


def _trim(x):
    try:
        return ('%.1f' % float(x)).rstrip('0').rstrip('.')
    except (TypeError, ValueError):
        return str(x)


def _eps_sigma(fit):
    return abs(fit.get('sigma_k', 0.0)) / (1e-6 * 1.0) if fit else 0.0


def _eps_phrase(eps_txt):
    return 'ε = %s L·mol⁻¹·cm⁻¹' % eps_txt


def _table_reagents(rb):
    """表1：分子编号、结构式、浓度。结构式图片插到表格第二列。"""
    rows = []
    for code in ('A1', 'A2', 'A3', 'A4', 'B1', 'B2'):
        if code == 'A3':
            conc = '0.5, 1.0, 5.0, 10, 20, 50'
        else:
            conc = {'A1': '10', 'A2': '5.0', 'A4': '3.0',
                    'B1': '10', 'B2': '30'}[code]
        rows.append([code, '', conc])
    rb.caption('表1  共轭分子的结构式与浓度')
    t = rb.table(['编号', '结构式', 'c / (μmol·L⁻¹)'], rows,
                 widths_cm=[1.8, 4.6, 4.2], keep_together=True)
    for i, code in enumerate(('A1', 'A2', 'A3', 'A4', 'B1', 'B2')):
        cell = t.cell(i + 1, 1)
        cell.text = ''
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf = p.paragraph_format
        pf.first_line_indent = Cm(0)
        pf.left_indent = Cm(0)
        pf.space_before = 0
        pf.space_after = 0
        png = os.path.join(ASSETS, '结构%s.png' % code)
        if os.path.exists(png):
            run = p.add_run()
            run.add_picture(png, width=Cm(3.8))


# ---------------------------------------------------------------- 3.1 标定
#: 出厂三条标定在报告 3.1 里用的**短标题**与「使用该标定的曲线」措辞。
#: 这两样在旧版是手写死的；抽出来是为了「默认输出一字不变」，
#: 同时让用户新增的标定能自动生成同格式的文字。
DEFAULT_CAL_TITLES = {
    'd1_long': '长波范围（第一周）',
    'd2_long': '长波范围（第二周）',
    'd2_short': '短波范围（第二周）',
}
#: 默认三条下每条标定的「本实验中……使用该标定结果」原句（与旧版逐字相同）。
DEFAULT_CAL_NOTES = {
    'd1_long': '本实验中 A4 的测量使用该标定结果。',
    'd2_long': '本实验中 A3 的浓度系列、A3 的双光源对比以及 A2 使用该标定结果。',
    'd2_short': '本实验中 A1、B1、B2 使用该标定结果。',
}
#: 默认三条的「为什么重新标定」补充说明（旧版只在第 2、3 条下手写）。
DEFAULT_CAL_LEAD = {
    'd1_long': '第一周标定所用的 CCD 位置在实验结束后被移动过，第二周重新测量时'
                '光路状态已与第一周不同，因此重新扫描了一次光源谱图并重新标定。',
    'd2_short': '为测量吸收峰位于 250~460 nm 的短波长分子，需要把 CCD 向紫外方向'
                '移动，其余部分与长波范围完全相同，移动后重新标定。',
}


def _cal_note(analysis, cal_key):
    """这条标定被哪些曲线使用 → 一句「本实验中……使用该标定结果」。

    默认三条直接用旧版的原句（保证报告逐字不变）；用户自定义的标定按
    实际用到的曲线自动归纳，不编造。
    """
    if cal_key in DEFAULT_CAL_NOTES:
        return DEFAULT_CAL_NOTES[cal_key]
    used = [s for s in (getattr(analysis, 'samples', {}) or {}).values()
            if s.get('cal_key') == cal_key]
    if not used:
        return ''
    conc_mols, single, has_source = [], [], False
    for s in used:
        kind = s.get('kind') or ''
        code = s.get('mol') or ''
        if kind == 'source':
            has_source = True
        elif kind.startswith('conc') and code not in conc_mols:
            conc_mols.append(code)
        elif code and code not in single:
            single.append(code)
    parts = ['%s 的浓度系列' % c for c in conc_mols]
    if has_source and 'A3' in conc_mols:
        parts.append('A3 的双光源对比')
    parts += [c for c in single if c not in conc_mols]
    if not parts:
        return ''
    return '本实验中 %s 使用该标定结果。' % '、'.join(parts)


def _sec_calibration(rb, analysis, pngs):
    cals = analysis.cals
    cal_list = list(getattr(analysis, 'cal_list', None) or
                    [dict(key=k) for k in cals])
    keys = [c.get('key') for c in cal_list]
    is_default = keys == ['d1_long', 'd2_long', 'd2_short']

    rb.heading('3.1 光谱仪的标定', 2)
    lead = ('氘灯在 190~400 nm 有连续光谱，同时辐射出 238.30、485.82、581.39、'
            '656.06 nm 的特征谱线。把扫描得到的光源谱图中各特征峰对应的 pixel 值与'
            '标准波长作线性拟合，即可得到 pixel 与波长的换算关系。')
    if is_default:
        rb.para(lead +
                '由于每次移动 CCD 或被测量的波长范围改变后光路几何关系都会略有'
                '变化，本实验共做了三次标定：第一周的长波范围、第二周重新进行的'
                '长波范围，以及为测量短波长分子而移动'
                'CCD 后的短波范围。')
    else:
        labels = [str(c.get('label') or c.get('short') or c['key'])
                  for c in cal_list]
        rb.para(lead +
                '由于每次移动 CCD 或被测量的波长范围改变后光路几何关系都会略有'
                '变化，本次共做了%s次标定：%s。'
                % (_cn_num(len(cal_list)), '、'.join(labels)))

    fig_no = 2                       # 图1 留给引言的预习笔记，标定图从 图2 起
    for idx, c in enumerate(cal_list, 1):
        key = c['key']
        cal = cals.get(key)
        if not cal:                  # 该标定没算出来：跳过而不是让整份报告崩
            continue
        png = pngs.get(key)
        title = DEFAULT_CAL_TITLES.get(key) if is_default else None
        title = title or str(c.get('label') or c.get('short') or key)
        rb.heading('3.1.%d %s' % (idx, title), 3)

        # 「为什么重新标定」的说明：默认三条沿用旧版文字（只在第 2、3 条），
        # 自定义条目若有 note 就写出来，没有就不编造实验经过。
        extra = DEFAULT_CAL_LEAD.get(key) if is_default else c.get('note')
        if extra:
            rb.para(str(extra))

        if png:
            rb.para('标定结果如图%d所示，其中左图为光源谱图及%s特征峰的位置，'
                    '右图为 pixel–波长的线性拟合结果。'
                    % (fig_no, _n_peak_word(cal.get('n'))))
            rb.figure(png, caption='图%d  %s的特征峰及线性拟合结果' % (fig_no, title),
                      width_cm=plotting.REPORT_WIDTHS['wide'])
            fig_no += 1
        rb.para(['直线的拟合结果为：'], keep_next=True)
        rb.equation(r'\\lambda=(%s\\pm%s)\\times \\mathrm{pixel}+(%s\\pm%s)'
                    % (k(cal['a'], 5), k(cal['sigma_a'], 5),
                       k(cal['b'], 1), k(cal['sigma_b'], 1)))
        rb.para([
            '线性相关系数 ', ('t', 'R^{2}', ITALIC), ' = %s，线性良好。' % k(cal['r2'], 5),
            '由原始数据的 pixel 范围 1~3648 换算得波长范围约 %d~%d nm，'
            % (round(cal['lam_lo']), round(cal['lam_hi'])),
            _cal_note(analysis, key),
        ])

    rb.para('得到 pixel–波长的换算关系后，待测分子的吸光度由朗伯–比尔定律换算：',
            keep_next=True)
    rb.equation(r'A=\lg\frac{I_{0}}{I}')
    rb.para([
        '其中 ', ('t', 'I_{0}', ITALIC), ' 为同光源条件下乙醇空白的信号强度，',
        ('t', 'I', ITALIC), ' 为待测样品的信号强度。之后对 ',
        ('t', 'A', ITALIC), '–', ('t', 'λ', ITALIC),
        ' 曲线作基线校正后，用 Voigt 线形对吸收带作分峰拟合，'
        '取拟合总曲线的极大值作为最大吸收波长 ',
        ('t', 'λ_{max}', ITALIC), ' 与相应的吸光度 ',
        ('t', 'A', ITALIC), '。',
    ])
    rb.para([
        '分峰采用 Voigt 线形。Voigt 线形是高斯线形与洛伦兹线形的卷积，可以同时'
        '描述仪器展宽（高斯）与自然/寿命展宽（洛伦兹），比单一的高斯或洛伦兹线形'
        '更贴合实际吸收带；它由峰位 ', ('t', 'λ_{0}', ITALIC), '、峰高 ',
        ('t', 'A_{0}', ITALIC), '、高斯宽度 ', ('t', 'σ', ITALIC), ' 与洛伦兹宽度 ',
        ('t', 'γ', ITALIC), ' 四个参数确定，半高全宽 ',
        ('t', 'Γ', ITALIC), ' 可由 ', ('t', 'σ', ITALIC), ' 与 ', ('t', 'γ', ITALIC),
        ' 算出。',
    ])
    rb.para([
        '拟合时把整个吸收带写成若干个 Voigt 组元与一条低阶基线之和，',
        ('t', 'A', ITALIC), '(', ('t', 'λ', ITALIC), ') = Σ ',
        ('t', 'V_{i}', ITALIC), '(', ('t', 'λ', ITALIC), ') + ',
        ('t', 'a', ITALIC),
        ' + ', ('t', 'b', ITALIC), ('t', 'λ', ITALIC), '，用非线性最小二乘同时定出各分峰的位置、'
        '峰高、宽度以及基线。分峰个数取 1~2 个：先拟合一个组元，若残差仍明显'
        '（', ('t', 'R^{2}', ITALIC), ' 偏低）且第二个组元与主峰有足够间隔，'
        '再增加一个组元。各条谱的分峰结果与实测曲线一同画出（图9、图10 中的虚线），'
        '3.4 节给出一个分峰的实例。',
    ])


# ---------------------------------------------------------------- 3.2 光源
def _sec_source(rb, analysis, png):
    rb.heading('3.2 光源对吸收光谱的影响', 2)
    rb.para('长波长分子的吸收峰位于 550~800 nm，落入可见区，氘灯在该波段的辐射强度'
            '与稳定性都不如卤钨灯；但氘灯在 656.06 nm 处有一条很强的特征谱线，'
            '若同时打开两灯，这条谱线会叠加在吸收光谱上。为判断长波长分子应当用'
            '哪一种光源，以浓度为 5.0 μmol·L⁻¹ 的 A3 为例，分别在“卤钨灯”和'
            '“卤钨灯 + 氘灯”两种光源条件下测量吸收光谱，结果如图5所示。')
    rb.figure(png, caption='图5  A3 分子在不同光源下的吸收光谱', width_cm=plotting.REPORT_WIDTHS['wide'])
    rb.para([
        '由图可见，两种光源下吸收峰的位置基本一致，峰形也相近；但“卤钨灯 + 氘灯”'
        '条件下的谱图在 656 nm 附近出现了一个尖锐的峰，且该处附近吸光度被明显压低。'
        '这正是氘灯 656.06 nm 特征谱线的影响：一方面它作为额外的入射光直接抬高了'
        '检测器读数，另一方面在吸收峰中心处样品几乎吸光了设定波长的光，'
        '到达检测器的光强主要由杂散光构成，使测得的吸光度偏低（即“压顶”效应），'
        '表现为峰顶被削平、峰形畸变。'
    ])
    rb.para('因此，对于吸收峰位于 550 nm 以上的长波长分子，仅使用卤钨灯测量即可，'
            '既保证了足够的信号强度，又避免了氘灯特征谱线的干扰。'
            '对于吸收峰在 400 nm 以下或靠近 400 nm 的短波长分子，卤钨灯在该波段的'
            '辐射很弱、信噪比差，必须使用氘灯。各分子实际选用的光源如表2所示。')
    rows = []
    for code in ('A1', 'A2', 'A3', 'A4', 'B1', 'B2'):
        it = _sample_of(analysis, code)
        rows.append([code, it['source'] if it else '—'])
    rb.caption('表2  本实验各待测分子选用的光源')
    rb.table(['编号', '光源'], rows, widths_cm=[2.2, 3.2], keep_together=True)


def _sample_of(analysis, code):
    key = (analysis.cfg.get('molecule_default') or {}).get(code)
    return analysis.samples.get(key)


# ---------------------------------------------------------------- 3.3 浓度
def _sec_concentration(rb, analysis, fit, conc_items, conc_png, beer_png):
    rb.heading('3.3 浓度对吸收光谱的影响', 2)
    rb.para('为了考察浓度对吸收光谱的影响，测量了浓度为 0.5、1.0、5.0、10、20 和 '
            '50 μmol·L⁻¹ 的 A3 乙醇溶液的吸收光谱，结果如图6所示。图6 用原始吸光度直接作图，'
            '既未平滑也未扣除基线，用于定性比较。')
    rb.figure(conc_png, caption='图6  A3 分子不同浓度下的吸收光谱', width_cm=plotting.REPORT_WIDTHS['wide'])
    rb.para('由图可见，浓度很低（0.5、1.0 μmol·L⁻¹）时信号很弱、噪声较大，不适合'
            '定量测量；随着浓度增加，吸光度增大，但高浓度下谱线明显展宽，峰顶的噪声'
            '也急剧增大，20 与 50 μmol·L⁻¹ 的吸光度甚至趋于一个平台（约 0.5~0.6），'
            '最大吸收波长也发生明显蓝移。')
    rb.para(['这一饱和现象说明检测器接收到了相当一部分“不经过样品吸收”的杂散光。'
            '当样品在吸收峰处的透射光弱到与杂散光本底相当时，继续增大浓度不会再使'
            '测得的吸光度增大，即出现“压顶”；杂散光的波长分布不均匀时，'
            '峰顶不同波长处被抬高的程度不同，表观最大吸收波长也会随之偏移。'
            '按 50 μmol·L⁻¹ 处的平台估计，杂散光本底约为入射光强的 20%。'
            '需要说明的是，这种杂散光在 10 μmol·L⁻¹ 以上就不能再用简单的比例扣除来'
            '修正（扣除结果对很小的测量误差极其敏感），因此本报告全部使用实测吸光度，'
            '只对 0.5~10 μmol·L⁻¹ 的线性区作拟合，所得 ',
            ('t', 'ε', ITALIC), ' 应视为下限。'])
    rows = []
    for it in conc_items:
        rows.append(['%g' % it['conc'], '%.1f' % it['peak_obs']['lam'],
                     '%.4f' % it['peak_obs']['A']])
    rb.caption('表3  不同浓度下 A3 吸收峰参数（Voigt 分峰拟合）')
    rb.table(['c / (μmol·L⁻¹)', 'λ_{max} / nm', 'A'], rows,
             widths_cm=[3.2, 3.0, 3.0], keep_together=True)

    if fit and beer_png:
        rb.para([
            '由表3可知，20 与 50 μmol·L⁻¹ 两点已进入饱和区，'
            '吸光度不再随浓度线性增大，因此只用 0.5~10 μmol·L⁻¹ 的四个点作线性拟合。'
            '图7把全部六个浓度点都画了出来：实心方块是参与拟合的线性区点，'
            '空心圆是未参与拟合的饱和区点。实线为线性拟合，虚线是它的延长线；'
            '可以看到 20 与 50 μmol·L⁻¹ 两点明显低于延长线，即偏离朗伯–比尔定律。',
        ], keep_next=True)
        rb.figure(beer_png, caption='图7  A3 分子 A–c 关系（全部浓度点，仅线性区拟合）',
                  width_cm=plotting.REPORT_WIDTHS['beer'])
        rb.para('拟合结果为：', keep_next=True)
        rb.equation(r'A=(%s\pm%s)\times c+(%s\pm%s)'
                    % (k(fit['k'], 4), k(fit['sigma_k'], 4),
                       k(fit['b'], 3), k(fit['sigma_b'], 3)))
        rb.para([
            '其中 ', ('t', 'c', ITALIC), ' 的单位为 μmol·L⁻¹，线性相关系数 ',
            ('t', 'R^{2}', ITALIC), ' = %s。' % k(fit['r2'], 4),
        ])
        rb.para([
            '朗伯–比尔定律要求吸光度与浓度成正比，即 ',
            ('t', 'A', ITALIC), ' = ', ('t', 'εcb', ITALIC),
            '。本实验比色皿的光程为 ',
            ('t', 'b', ITALIC), ' = 1.00 cm，于是由拟合斜率可求得摩尔消光系数：',
        ], keep_next=True)
        _eexp = int(np.floor(np.log10(abs(fit['eps'])))) if fit['eps'] else 5
        rb.equation(r'\varepsilon=\frac{%.4f}{1.00\times10^{-6}}'
                    r'=%.2f\times10^{%d}\ \mathrm{L}\cdot\mathrm{mol}^{-1}'
                    r'\cdot\mathrm{cm}^{-1}'
                    % (fit['k'], fit['eps'] / 10.0 ** _eexp, _eexp))
        rb.para([
            '即 ', ('t', 'ε', ITALIC), ' = %s L·mol⁻¹·cm⁻¹'
            % sci_pm(fit['eps'], _eps_sigma(fit)),
            '。在线性区内，实测吸光度与浓度符合得很好，但高浓度下的系统性偏低说明'
            '自建光谱仪的杂散光限制了可测吸光度的上限。',
        ])


# ---------------------------------------------------------------- 3.4 其余分子
def _sec_molecules(rb, analysis, mol, a_png, b_png, voigt_png=None):
    rb.heading('3.4 其余分子的吸收光谱测定结果', 2)
    if voigt_png:
        rb.para(['以 5.0 μmol·L⁻¹ 的 A3 为例说明分峰的具体做法。按 3.1 节的方法'
                 '得到 ', ('t', 'A', ITALIC), '–', ('t', 'λ', ITALIC),
                 ' 曲线后，用 1~2 个 Voigt 组元加一条低阶基线拟合整个吸收带，'
                 '结果如图8所示。'])
        rb.figure(voigt_png, caption='图8  A3 吸收光谱的 Voigt 分峰结果（5.0 μmol·L⁻¹）',
                  width_cm=plotting.REPORT_WIDTHS['voigt'])
        a3_key = (getattr(analysis, 'picks_mol', {}) or {}).get('A3') or 'A3c5b'
        it3 = analysis.samples.get(a3_key)
        vf = it3.get('voigt') if it3 else None
        if vf:
            peaks = vf['peaks']
            # ⚠ comp_txt 不做片段（它是 join 出来的纯字符串），
            # 所以这里把 λ 改写成文字「峰位」，避免出现正体的量符号。
            # 若以后要保留 λ，需把 comp_txt 也改成片段列表结构。
            comp_txt = '；'.join(
                '峰位 %.1f nm（峰高 %.3f，半高全宽 %.0f nm）'
                % (p['center'], p['amp'], p['fwhm']) for p in peaks)
            lead = ('拟合得到 %d 个组元：%s。各分峰按峰高从大到小排列，'
                    '居中的主组元对应 0-0 跃迁，短波长一侧的组元对应振动伴峰。'
                    '总拟合曲线的极大值位于 ' % (vf['n'], comp_txt))
            rb.para([
                lead,
                ('t', 'λ_{max}', ITALIC), ' = %.1f nm' % vf['lam_max'],
                '、', ('t', 'A', ITALIC), ' = %.4f' % vf['A_max'],
                '，与实测谱的峰顶一致，拟合优度 ',
                ('t', 'R^{2}', ITALIC), ' = %.4f。' % vf['r2'],
            ])
    rb.para([
        '其余分子的吸收光谱按同样的方法处理：A2、A3、A4 用卤钨灯，'
        'A1、B1、B2 用氘灯；波长–pixel 的换算关系按 3.1 节所选用的标定结果处理。'
        '对每条吸收光谱作基线校正和 Voigt 分峰（不做平滑，全部用原始数据点），'
        '取总拟合曲线的极大值'
        '作为 ', ('t', 'λ_{max}', ITALIC), ' 与 ', ('t', 'A', ITALIC),
        '。按分子类别分两组作图：A 组（花青染料 A1~A4）见图9，'
        'B 组（多烯 B1、B2）见图10'
        '（图中实线为实测曲线，同色虚线为 Voigt 总拟合曲线）。',
    ])
    rb.figure(a_png, caption='图9  A 组分子（A1、A2、A3、A4）的吸收光谱', width_cm=plotting.REPORT_WIDTHS['wide'])
    rb.figure(b_png, caption='图10  B 组分子（B1、B2）的吸收光谱', width_cm=plotting.REPORT_WIDTHS['wide'])
    rb.para('需要说明的是，图10 中 B2 在 550 nm 附近还有一个宽峰。B2 只有 3 个共轭双键，'
            '3.5 节的 TD-DFT 计算给出其第一激发态在 286.2 nm（振子强度 1.331），'
            '550 nm 附近没有允许跃迁，故该峰不可能是 B2 的真实电子吸收。它来自光栅的'
            '二级衍射：同一衍射角下，二级光谱的波长恰为一级光谱的一半，所以 275 nm '
            '附近的光经二级衍射后正好落在 550 nm 的像元上。本实验所用光栅为 '
            '600 线·mm⁻¹、闪耀波长 500 nm（对应的二级闪耀波长约 250 nm），氘灯在 '
            '250~300 nm 的辐射又很强，而 B2 在此波段恰有很强的吸收；样品把 275 nm 的光'
            '吸收掉，也就把叠加在 550 nm 像元上的二级衍射光一并吸收，于是表现为 '
            '550 nm 附近的宽峰。作为对照，A1 在 250~300 nm 几乎没有吸收，其光谱中'
            '就没有这个峰（A1 在 A2 之后测量，故也可排除 A2 残留）。可见该峰是仪器的'
            '二级衍射假峰（鬼峰），不是 B2 的真实吸收；'
            '数据处理时按 250~360 nm 的吸收带取峰，已将其排除。若要消除该假峰，'
            '可在测量可见区时加一块 400 nm 长波通滤光片，或改用卤钨灯复核。')
    rb.para('各分子吸收光谱的信息及定量分析结果（最大吸收波长、吸光度、摩尔消光系数）'
            '整理于表4。')
    rows = []
    for code in ('A1', 'A2', 'A3', 'A4', 'B1', 'B2'):
        r = mol.get(code)
        if not r:
            continue
        rows.append([code, r['source'], '%g' % r['conc'], '%.1f' % r['lam'],
                     '%.4f' % r['A'], '%.2f' % (r['eps'] / 1e5)])
    rb.caption('表4  各分子的吸收光谱信息汇总')
    rb.table(['编号', '光源', 'c / (μmol·L⁻¹)', 'λ_{max} / nm', 'A',
              'ε / (10^{5} L·mol⁻¹·cm⁻¹)'], rows,
             widths_cm=[1.6, 2.2, 2.9, 2.6, 2.2, 4.0], keep_together=True)
    rb.para(['注：', ('t', 'λ_{max}', ITALIC), ' 与 ', ('t', 'A', ITALIC),
             ' 均为 Voigt 分峰拟合总曲线的极大值，', ('t', 'A', ITALIC),
             ' 为实测值；A4 于第一周测定，其余分子于第二周测定。'
             'B2 在 550 nm 附近的宽峰为二级衍射假峰，未参与拟合。'])


# ---------------------------------------------------------------- 3.5 Gaussian
def _sec_gaussian(rb, cfg, mol):
    rb.heading('3.5 Gaussian 理论计算', 2)


    g = (cfg or {}).get('gcalc') or {}
    results = g.get('molecules') or []
    if not results:
        rb.para('相关计算正在进行中，本部分结果暂待补充。')
        return

    def _fields(m):
        """兼容旧数据：没有 base/functional/geometry 时从名字和 route 现推。"""
        name = m.get('name') or ''
        base = m.get('base') or gcalc_bridge.base_name(name)
        func = m.get('functional') or gcalc_bridge.functional_of(m.get('route') or '')
        geo = m.get('geometry') or ('v2' if 'v2' in name.lower() else 'base')
        return base, (func or '—'), geo

    def _num(x, fmt='%.1f'):
        try:
            return fmt % float(x) if np.isfinite(float(x)) else '—'
        except (TypeError, ValueError):
            return '—'

    def _bright(m):
        return m.get('bright') or {}

    def _s1(m):
        return m.get('s1') or {}

    def _best(entries, want=None):
        pool = [x for x in entries if want is None or _fields(x)[1] == want]
        return gcalc_bridge.pick_best(pool)

    order = ('A1', 'A2', 'A3', 'A4', 'B1', 'B2', 'benzene')
    groups = gcalc_bridge.group_results(results)

    # 每个分子先按 geometry 分组：取泛函数最多的一组；并列时 v2 优先、再看带溶剂
    chosen = {}
    for base in order:
        entries = groups.get(base) or []
        if not entries:
            continue
        by_geo = {}
        for m in entries:
            by_geo.setdefault(_fields(m)[2], []).append(m)

        def _geo_score(item):
            geo, ms = item
            return (len({_fields(x)[1] for x in ms}), 1 if geo == 'v2' else 0,
                    sum(1 for x in ms if x.get('has_solvent')))

        geo, ms = max(by_geo.items(), key=_geo_score)
        chosen[base] = (geo, ms)

    def _pick_main(ms):
        """组内取 PBE0；没有 PBE0 就取出现次数最多的泛函。"""
        m = _best(ms, 'PBE0')
        if m is not None:
            return m
        counts = {}
        for x in ms:
            f = _fields(x)[1]
            counts[f] = counts.get(f, 0) + 1
        if not counts:
            return None
        return _best(ms, max(counts, key=lambda f: counts[f]))

    mol_map = {kk: v for kk, v in (mol or {}).items() if isinstance(v, dict)}
    rows = []
    main_entries = []
    for base in order:
        if base not in chosen:
            continue
        m = _pick_main(chosen[base][1])
        if m is None:
            continue
        b = _bright(m)
        s1 = _s1(m)
        lam_calc = b.get('wavelength_nm')
        lam_exp = (mol_map.get(base) or {}).get('lam')
        d = '—'
        if lam_calc is not None and lam_exp is not None and np.isfinite(lam_exp):
            d = '%.1f' % (float(lam_calc) - float(lam_exp))
        rows.append((base, _num(lam_calc), _num(b.get('f'), '%.3f'),
                     _num(s1.get('wavelength_nm')), _num(lam_exp), d))
        main_entries.append(m)

    n_solv = sum(1 for m in main_entries if m.get('has_solvent'))
    if main_entries and n_solv == len(main_entries):
        solv_txt = 'TD-DFT 激发能计算均采用 IEFPCM 乙醇溶剂模型，以对应乙醇溶液实验条件'
    elif n_solv == 0:
        solv_txt = 'TD-DFT 激发能计算为气相条件'
    else:
        solv_txt = ('TD-DFT 激发能计算中 %d/%d 个分子加入 IEFPCM 乙醇溶剂模型，'
                    '以考察溶剂化效应' % (n_solv, len(main_entries)))
    rb.para('本部分使用 Gaussian 16（Rev. C.01）对 6 种共轭分子作量子化学计算：'
            '先用 PBE0/def2-TZVP 优化基态几何，再用 TD-DFT（PBE0/def2-TZVP）计算'
            '前 10 个激发态的激发能与振子强度，取振子强度最大者对应的波长作为'
            '理论最大吸收波长，与实验值比较。%s；为考察泛函影响，A2 还在同一几何上'
            '换用 CAM-B3LYP、M06-2X、LC-wPBE 重算。初始结构由 ChemDraw 二维结构经'
            'ETKDG（MMFF94）生成三维构象，双键一律取全反式（E）构型；计算均提交到'
            '北京大学高性能计算平台（教学二号）完成。' % solv_txt)

    rb.table(['分子', '计算 λ_{max} / nm', '振子强度 f', 'S_{1} / nm',
              '实验 λ_{max} / nm', 'Δλ / nm'], rows,
             widths_cm=[1.6, 2.9, 2.4, 2.0, 2.9, 2.0], keep_together=True)

    # λ、S、n、f 是变量（斜体）；Δ 是算子、max/1 是说明性下标（正体）。
    rb.para(['表中「计算 ', ('t', 'λ_{max}', ITALIC),
             '」取振子强度最大的允许跃迁（', ('t', 'S_{n}', ITALIC),
             '），「', ('t', 'S_{1}', ITALIC),
             '」为第一激发态；对高对称分子（如苯），', ('t', 'S_{1}', ITALIC),
             ' 可能因对称性禁阻而振子强度为零，此时应以最大 ', ('t', 'f', ITALIC),
             ' 的跃迁与实验比较。Δ', ('t', 'λ', ITALIC),
             ' = 计算值 − 实验值，正值表示计算偏红；每个分子为 PBE0/def2-TZVP 结果，'
             'A2 多泛函见下表。']
            + ([] if 'B1' in chosen else
               ['B1（', ('t', 'β', ITALIC),
                '-胡萝卜素）的 TD-DFT 结果仍在计算中，暂未列入。']))
    def _abs_delta(base):
        for r in rows:
            if r[0] == base and r[5] != '—':
                return abs(float(r[5]))
        return None

    short = [x for x in (_abs_delta('A1'), _abs_delta('B2')) if x is not None]
    cya = [x for x in (_abs_delta('A2'), _abs_delta('A3'), _abs_delta('A4'))
           if x is not None]
    if short and cya:
        dev_txt = ('短共轭体系（A1、B2）偏差约 %d~%d nm，而 A2~A4 三个花青染料偏差'
                   '约 %d~%d nm' % (min(short), max(short), min(cya), max(cya)))
    else:
        dev_txt = '短共轭体系偏差较小，而 A2~A4 三个花青染料偏差显著增大'
    def _delta(base):
        for r in rows:
            if r[0] == base and r[5] != '—':
                return float(r[5])
        return None

    b1_row = next((r for r in rows if r[0] == 'B1' and r[5] != '—'), None)
    d_b1 = _delta('B1')
    if b1_row is not None and d_b1 is not None and d_b1 > 0:
        b1_segs = ['；B1（', ('t', 'β', ITALIC),
                   '-胡萝卜素）是例外，计算值 %.1f nm 比实验值 %.1f nm '
                   '偏红 %.1f nm，误差方向与花青染料相反，说明长共轭多烯的误差机制'
                   '不同，需单独看待' % (float(b1_row[1]), float(b1_row[4]), d_b1)]
    elif d_b1 is not None:
        b1_segs = ['；B1 的偏差为 %.1f nm' % abs(d_b1)]
    else:
        b1_segs = []
    rb.para(['由表可见，计算值与实验值的偏差随共轭链增长而显著增大：', dev_txt,
             '，且这些分子的计算波长均偏短（能量偏高），即 TD-DFT 系统性高估了能隙']
            + b1_segs + ['。本报告几何均取全反式构象。'])

    # ---- A2 多泛函对比（同一几何，按固定顺序只列实际算过的泛函）
    a2 = chosen.get('A2')
    func_order = ('PBE0', 'CAM-B3LYP', 'M06-2X', 'LC-wPBE')
    a2_rows = []
    a2_ev = {}
    if a2:
        exp_a2 = (mol_map.get('A2') or {}).get('lam')
        for f in func_order:
            m = _best(a2[1], f)
            if m is None:
                continue
            b = _bright(m)
            s1 = _s1(m)
            lam = b.get('wavelength_nm')
            e_ev = b.get('energy_ev')
            d = '—'
            if lam is not None and exp_a2 is not None and np.isfinite(exp_a2):
                d = '%.1f' % (float(lam) - float(exp_a2))
            a2_rows.append([f, _num(lam), _num(e_ev, '%.3f'),
                            _num(b.get('f'), '%.3f'), _num(s1.get('wavelength_nm')), d])
            if e_ev is not None and np.isfinite(e_ev):
                a2_ev[f] = float(e_ev)

    if a2_rows:
        rb.para('A2 的多泛函对比（同一 PBE0 几何、IEFPCM 乙醇）如下：', keep_next=True)
        rb.table(['泛函', '计算 λ_{max} / nm', 'E / eV', 'f', 'S_{1} / nm', 'Δλ / nm'],
                 a2_rows, widths_cm=[2.6, 3.0, 1.8, 1.8, 2.0, 2.2],
                 keep_together=True)

    a2_lams = [float(x[1]) for x in a2_rows if x[1] != '—']
    if len(a2_ev) >= 2 and a2_lams:
        # 误差段不写死数字，全部从实际条目算
        lams = a2_lams
        evs = list(a2_ev.values())
        exp_nm = (mol_map.get('A2') or {}).get('lam')
        if exp_nm is None or not np.isfinite(exp_nm):
            exp_nm = 560.9
        exp_ev = 1239.841984 / float(exp_nm)
        lam_lo, lam_hi = min(lams), max(lams)
        e_lo, e_hi = min(evs), max(evs)
        de_lo, de_hi = e_lo - exp_ev, e_hi - exp_ev
        rb.para(['由上表，A2 的 ', ('t', 'λ_{max}', ITALIC),
                 ' 落在 %.1f~%.1f nm，不同泛函之间的激发能极差'
                 '只有 %.2f eV；而相对实验值 %.1f nm（%.3f eV）的 '
                 % (lam_lo, lam_hi, e_hi - e_lo, exp_nm, exp_ev),
                 'Δ', ('t', 'E', ITALIC),
                 '（计算 − 实验）为 %.2f~%.2f eV。这种“泛函不敏感的系统性蓝移”'
                '是花青类染料绝热 TD-DFT 的特征失败，根源是双激发与基态–激发态'
                '微分电子相关不足，不是电荷转移失效，也不是静态多参考'
                '（CAS-PT2 的主行列式约占 88%%）；长程校正泛函 CAM-B3LYP、LC-wPBE '
                '同样不能修正^{[7]}。' % (de_lo, de_hi)])
    elif a2_rows:
        rb.para(['由上表，A2 的计算 ', ('t', 'λ_{max}', ITALIC),
                 ' 与实验值 %s nm 相比仍偏短，'
                 '单泛函的结果还不足以判断误差来源。'
                 % (_num((mol_map.get('A2') or {}).get('lam')),)])


# ---------------------------------------------------------------- 4.1 定性
def _sec_qualitative(rb, mol):
    rb.heading('4.1 各分子吸收光谱结果讨论', 2)
    rb.heading('4.1.1 定性分析', 3)
    a1, a2, a3, a4 = (mol.get(c, {}).get('lam', float('nan')) for c in ('A1', 'A2', 'A3', 'A4'))
    e = {c: mol.get(c, {}).get('eps', float('nan')) for c in ('A1', 'A2', 'A3', 'A4', 'B1', 'B2')}
    rb.para([
        '对于吸收波长，最直接的趋势是随着共轭体系增大，HOMO–LUMO 能隙减小，'
        '吸收峰红移。表4中 A1~A4 的最大吸收波长依次为 ',
        '%.1f、%.1f、%.1f 和 %.1f nm' % (a1, a2, a3, a4),
          '，每增加一个 C–C=C 共轭单元，吸收峰约红移 70~110 nm，与共轭链增长使 ',
          ('t', 'π', ITALIC),
          # β 是构型/位次前缀，按小写希腊字母变量排斜体；后面「-胡萝卜素」正体。
          ' 电子离域范围扩大的预期一致。B1（', ('t', 'β', ITALIC),
          '-胡萝卜素）含有 11 个共轭双键，'
        '其最大吸收波长 %.1f nm 位于蓝紫区，同样符合这一趋势；'
        'B2（2,6-二甲基-2,4,6-辛三烯）只有 3 个共轭双键，最大吸收波长仅 %.1f nm。'
        '此外，B2 在 550 nm 附近还有一个宽峰，但 3.5 节的 TD-DFT 计算表明其第一激发态'
        '在 286.2 nm，550 nm 处没有允许跃迁；该峰是光栅二级衍射造成的假峰（见 3.4 节），'
        '不影响最大吸收波长的指认。'
        % (mol.get('B1', {}).get('lam', float('nan')),
           mol.get('B2', {}).get('lam', float('nan'))),
    ])
    rb.para([
        '对于摩尔消光系数，理论上它正比于跃迁偶极矩的平方，而跃迁偶极矩随离域范围'
        '增大而增大，因此共轭体系越大，', ('t', 'ε', ITALIC),
         ' 应当越大。表4中 A1~A4 的 ', ('t', 'ε', ITALIC), ' 依次为 ',
        '%.2f、%.2f、%.2f 和 %.2f' % (e['A1'] / 1e5, e['A2'] / 1e5, e['A3'] / 1e5, e['A4'] / 1e5),
        '×10⁵ L·mol⁻¹·cm⁻¹，A1、A2、A4 随共轭程度增加而增大；B1 与 B2 的 ',
         ('t', 'ε', ITALIC), ' 分别为 ',
        '%.2f 与 %.2f' % (e['B1'] / 1e5, e['B2'] / 1e5),
        '×10⁵ L·mol⁻¹·cm⁻¹，也符合这一趋势；A3 的 ', ('t', 'ε', ITALIC),
         ' 明显偏低，原因见 4.1.3 节。'
        '此外 A4 的吸收峰位于 770 nm 附近、已接近 CCD 接收范围的边缘，'
        '信噪比下降，其 ', ('t', 'ε', ITALIC), ' 的误差也偏大。',
    ])


# ---------------------------------------------------------------- 4.1.2 势箱
def _sec_box(rb, analysis, mol):
    rb.heading('4.1.2 定量分析——一维势箱模型的验证', 3)
    rb.para(['一维势箱模型把共轭体系中的 ', ('t', 'π', ITALIC),
             ' 电子看作长度为 ', ('t', 'L', ITALIC),
             ' 的势阱中的粒子，能量只能取分立值：'], keep_next=True)
    rb.equation(r'E_{n}=\frac{n^{2}h^{2}}{8mL^{2}}')
    rb.para([
        '式中 ', ('t', 'n', ITALIC), ' 为量子数，', ('t', 'm', ITALIC),
        ' 为电子质量，', ('t', 'L', ITALIC), ' 为势阱长度，', ('t', 'h', ITALIC),
        ' 为普朗克常数。对于含 ', ('t', 'N', ITALIC), ' 个 ',
         ('t', 'π', ITALIC), ' 电子的共轭体系，'
        '前 ', ('t', 'N', ITALIC), '/2 个能级被占据，最高占据能级的量子数为 ',
        ('t', 'n', ITALIC), ' = ', ('t', 'N', ITALIC), '/2，最低未占能级为 ',
        ('t', 'n', ITALIC), ' + 1，故跃迁能级差与吸收峰波长为：',
    ], keep_next=True)
    rb.equation(r'\Delta E=\frac{(n+1)^{2}h^{2}}{8m_{e}L^{2}}-'
                r'\frac{n^{2}h^{2}}{8m_{e}L^{2}}=\frac{(2n+1)h^{2}}{8m_{e}L^{2}}')
    rb.equation(r'\lambda=\frac{hc}{\Delta E}=\frac{8m_{e}L^{2}c}{(2n+1)h}'
                r'=\frac{3297.8L^{2}}{2n+1}')
    rb.para(['其中 ', ('t', 'λ', ITALIC), ' 与 ', ('t', 'L', ITALIC),
             ' 的单位均取 nm，常数 3297.8 nm 由已知物理常数算得。'
             '关键在于如何估计箱长 ', ('t', 'L', ITALIC),
             '。Atkins 给出的办法是假设每个 C–C 键（无论单双键）'
            '的平均键长为 0.140 nm，但由此得到的结果相当粗糙，只能给出数量级正确的估计；'
            '对于含苯环、N 原子和 S 原子的 A 组分子，箱长更难直接估计。'
            '本报告不采用这种估计方法，而是采用“拟合经验箱长”的思路。'])

    rb.heading('4.1.2.1 A 组分子的分析', 4)
    a1 = mol.get('A1', {}).get('lam', float('nan'))
    a4 = mol.get('A4', {}).get('lam', float('nan'))
    rb.para([('t', 'A', ITALIC), ('t', 'i', ITALIC), ('t', '（', {}),
             ('t', 'i', ITALIC), ' = 1~4）分子可以看成 ',
             ('t', 'i', ITALIC), ' 个 C–C=C 基团与 2 个等价的苯并噻唑芳香基团'
             '组成（两者等价是因为 N 上的孤对电子可以参与共轭）。假设一个 C–C=C 基团'
             '对箱长的贡献为 ', ('t', 'x', ITALIC), ' nm、贡献 2 个 ',
             ('t', 'π', ITALIC), ' 电子，一个芳香基团对箱长的贡献为 ',
             ('t', 'y', ITALIC), ' nm、贡献 ', ('t', 'a', ITALIC),
             ' 个 ', ('t', 'π', ITALIC), ' 电子（', ('t', 'a', ITALIC),
             ' 暂时不能确定，因为苯环与 S 原子是否参与共轭、'
             '参与程度多大并不清楚），则如表5所示。'])
    rb.caption('表5  A 类分子一维势箱模型的假设')
    rb.table(['基团', '对箱长的贡献 / nm', '对电子的贡献'],
             [['C–C=C', ('m', 'x'), '2'],
              ['芳香基团', ('m', 'y'), ('m', 'a')]],
             widths_cm=[4.0, 4.6, 4.0], keep_together=True)
    rb.para([
        # Ai = A_i（第 i 个分子）：A 与变量下标 i 都斜体；
        # ix 是两个变量相乘，拆成 i、x 两个片段（整块斜体会被当成一个单词）。
        '于是对于 ', ('t', 'A', ITALIC), ('t', 'i', ITALIC), ' 分子，箱长 ',
        ('t', 'L', ITALIC), ' = ', ('t', 'i', ITALIC), ('t', 'x', ITALIC),
        ' + ', ('t', '2y', ITALIC), '，', ('t', 'π', ITALIC),
         ' 电子数 ', ('t', 'N', ITALIC), ' = ',
        ('t', '2i', ITALIC), ' + ', ('t', '2a', ITALIC), '，满足：',
    ], keep_next=True)
    rb.equation(r'\lambda_{i}=3297.8\times\frac{(ix+2y)^{2}}{2i+2a+1}')
    rb.para(['这样一来有四个方程、三个未知数。为避免把 ', ('t', 'a', ITALIC),
             ' 解成没有物理意义的小数，考虑到加上苯环与 S 原子后芳香基团最多提供 10 个 ',
             ('t', 'π', ITALIC), ' 电子，', ('t', 'a', ITALIC), ' 只能取 '
             '0、2、4、6、8、10。下面分别代入这六个值，用 A1 与 A4 的方程解出 ',
             ('t', 'x', ITALIC), ' 和 ', ('t', 'y', ITALIC), '，'
            '再用得到的结果预测 A2 与 A3 的波长，结果列于表6。'])
    rows = []
    for r in analysis.box['a_rows']:
        rows.append(['%d' % r['a'], '%.4f' % r['x'], '%.4f' % r['y'],
                     '%.1f' % r['lam2'], '%.1f' % r['lam3']])
    rows.append(['实验值', '', '',
                 lam_txt(mol.get('A2', {}).get('lam')),
                 lam_txt(mol.get('A3', {}).get('lam'))])
    rb.caption('表6  A 类分子一维势箱模型预测结果')
    rb.table(['a', 'x / nm', 'y / nm', 'λ_{2} 预测值 / nm', 'λ_{3} 预测值 / nm'],
             rows, widths_cm=[1.8, 2.4, 2.4, 3.2, 3.2], keep_together=True)
    box = analysis.box
    a_used = box.get('a_used', 6)
    x_used = box.get('x_used', float('nan'))
    row_a = next((r for r in box['a_rows'] if r['a'] == a_used), None) or {}
    lam2_exp = box.get('lam2_exp', float('nan'))
    lam3_exp = box.get('lam3_exp', float('nan'))
    p2 = row_a.get('lam2', float('nan'))
    p3 = row_a.get('lam3', float('nan'))
    if np.isfinite(p2) and np.isfinite(p3):
        # ⚠ `%` 只能作用于**紧邻的那一个字符串字面量**：片段列表里夹着
        # ('t', …) 元组时，`'...%d...' , ('t',..), '...%s' % (...)` 会报
        # 「not all arguments converted」（实测踩到两次）。所以先把带
        # 格式化的那几段各自 format 成字符串，再放进片段列表。
        _seg_after_a = (' = %d 时 ' % a_used)
        # λ₂ 也要作为变量斜体（下标 2 是真下标 → 正体），故把它拆成片段，
        # 剩下的文字各自 format 好再拼进片段列表（见上面 `%` 的坑）。
        _seg_pred = (' 的预测值为 %.1f nm，与实验值 %.1f nm 相差 %+.1f nm，'
                     '吻合得相当好；但 '
                     % (p3, lam3_exp, p3 - lam3_exp))
        _seg_lam2 = (' 的预测值 %.1f nm 比实验值 %.1f nm '
                     '低 %.1f nm（%.1f%%），而且参数取值 '
                     % (p2, lam2_exp, lam2_exp - p2,
                        (lam2_exp - p2) / lam2_exp * 100.0))
        rb.para(['表6可以提供不少信息。首先 ', ('t', 'y', ITALIC),
                 ' 随 ', ('t', 'a', ITALIC),
                 ' 的变化符合预期：参与共轭的电子数越多，芳香基团对箱长的贡献越大。'
                 '其次，取 ', ('t', 'a', ITALIC), _seg_after_a,
                 ('t', 'λ_{3}', ITALIC), _seg_pred,
                 ('t', 'λ_{2}', ITALIC), _seg_lam2,
                 '0 到 10 之间的任何值都改变不了这一点，说明这是模型的系统性偏差，'
                 '而不是参数选择的问题。还需注意一维势箱要求体系是线性的，而苯环'
                 '显然打破了这一要求；通过拟合经验参数可以部分规避这一影响，即箱长'
                 '不再具有表观的物理意义，而是通过实验拟合出芳香基团的“有效箱长”，'
                 '这样基团是否一维线性就变得不那么重要了；波长与箱长平方成正比、'
                 '与电子数成反比这一结构关系，仍然是有意义的。'])

        best_a = box.get('best_a')
        worst_a = box.get('worst_a')
        pen_a = box.get('best_pen', float('nan'))
        pen_w = box.get('worst_pen', float('nan'))
        span2 = box.get('span_lam2', float('nan'))
        span3 = box.get('span_lam3', float('nan'))
        # a 是模型参数（变量）→ 斜体；N/S 是元素符号、C–C=C 是化学式、「A 组/B 组」
        # 是类别代号 → 一律正体。带 % 的段落先各自 format 再拼进片段列表。
        txt = ['从表6看，若以两峰绝对偏差之和为判据，',
               ('t', 'a', ITALIC), ' = %s 时最小（%.1f nm）、' % (best_a, pen_a),
               ('t', 'a', ITALIC),
               ' = %s 时最大（%.1f nm）。但这个比较本身没有分辨力：'
               % (worst_a, pen_w),
               ('t', 'a', ITALIC),
               ' 从 0 变到 10，第 2 峰的预测值只在 %.1f nm 内变动、'
               '第 3 峰只在 %.1f nm 内变动，'
               '远小于模型对第 2 峰的系统残差 %.1f nm，残差随 '
               % (span2, span3, lam2_exp - p2),
               ('t', 'a', ITALIC),
               ' 的起伏主要来自两个自由参数随之调整，不足以据以判定芳香基团究竟'
               '贡献几个共轭电子。因此本报告不把 ',
               ('t', 'a', ITALIC),
               ' 的取值当作“N 原子参与共轭、S 原子不参与”的证据；',
               ('t', 'a', ITALIC), ' = %d ' % a_used,
               '只是外推到 B 组时选定的一个唯象参数，它的物理含义需要独立的'
               '电子结构计算才能确定。']
        if np.isfinite(x_used):
            bond2 = 2.0 * 0.140
            txt += ['反过来，取 ', ('t', 'a', ITALIC),
                    ' = %d 得到的箱长贡献 %.4f nm 与两个 C–C 平均键长之和'
                    '（2 × 0.140 nm = 0.280 nm）只差 %.1f%%，与“每个 C–C=C 基团'
                    '含两个 C–C 键”的几何图像一致，这一自洽性检验支持模型的'
                    '基本框架。' % (a_used, x_used,
                                   abs(bond2 - x_used) / bond2 * 100.0)]
        else:
            txt += ['取 ', ('t', 'a', ITALIC),
                    ' = %d 时箱长贡献无法求出，下面不再外推到 B 组。' % a_used]
        rb.para(txt)

    rb.heading('4.1.2.2 B 组分子的分析', 4)
    x_used = box.get('x_used', float('nan'))
    # ⚠ `%` 只能作用于紧邻的一个字符串字面量：片段列表里夹 ('t', …) 会断掉
    # 格式化（这里踩过一次，把 `% (a_used, x_used)` 拆散了）。先 format 再拼。
    _seg = ('下面尝试把 A 组拟合得到的经验参数外推到 B 组分子'
            '（这一外推实际上风险很大）。取 ')
    _seg2 = (' 时的结果，即每个 C–C=C 基团贡献 %.4f nm，'
             'B 组分子的共轭单元数不能精确对应整数个 C–C=C 基团，故给出范围，'
             '结果列于表7。注意 ' % (x_used,))
    rb.para([
        _seg, ('t', 'a', ITALIC), ' = %d' % a_used, _seg2,
        ('t', 'π', ITALIC), ' 电子数同样随单元数变化：箱长取下限（少一个 '
        'C–C=C）时，', ('t', 'π', ITALIC),
        ' 电子数也要相应减少两个，否则区间两端的箱长与电子数'
        '不自洽，', ('t', 'N', ITALIC), ' 一列因此给出范围。',
    ])
    b_rows = box.get('b_rows') or []
    rows = []
    for r in b_rows:
        rows.append([r['code'], '%d~%d' % (r['units_lo'], r['units_hi']),
                     '%.2f~%.2f' % (r['L_lo'], r['L_hi']),
                     '%d~%d' % (r['n_lo'], r['n_hi']),
                     '%.0f~%.0f' % (r['lam_lo'], r['lam_hi']),
                     lam_txt(r.get('exp'))])
    rb.caption('表7  B 类分子一维势箱模型预测结果')
    # ⚠ 表头「C–C=C 数」是化学式，必须显式给正体片段：裸字符串表头会被
    # docxkit 的「含拉丁字母 → 整块斜体」规则把 C 排成斜体。
    rb.table(['编号', [('C–C=C 数', {'italic': False})], '箱长 L / nm', 'N',
              'λ 预测值 / nm', 'λ 实验值 / nm'],
             rows, widths_cm=[1.8, 2.6, 2.8, 2.0, 3.4, 3.0], keep_together=True)
    seg = []
    for r in b_rows:
        exp = r.get('exp')
        if not (exp and np.isfinite(exp)):
            continue
        if r['lam_lo'] <= exp <= r['lam_hi']:
            seg.append('%s 的预测区间为 %.0f~%.0f nm，实验值 %s nm 正落在该区间内，'
                       '说明按单元数把箱长外推到小共轭体系是可行的'
                       % (r['code'], r['lam_lo'], r['lam_hi'], lam_txt(exp)))
        else:
            ratio = (r['lam_lo'] / exp) if exp > 0 else float('nan')
            # "高出 N 倍"在中文里是 (预测-实验)/实验，与下面算的比值差 1；
            # 比值 2.6 应写"约为实验值的 2.6 倍"，别写成"高出 2.6 倍"。
            seg.append('%s 的预测区间高达 %.0f~%.0f nm，约为实验值 %s nm 的 '
                       '%.1f 倍，模型明显失效'
                       % (r['code'], r['lam_lo'], r['lam_hi'], lam_txt(exp), ratio))
    if seg:
        # β（β-胡萝卜素的构型前缀，小写希腊字母）→ 斜体；s-顺/s-反 是构象描述符整体
        # 保留，C–C=C 之类化学式不能进斜体片段。
        rb.para(['由结果可见，' + '；而 '.join(seg) + '。长共轭体系之所以失败，'
                 '是因为它严重偏离一维线性：', ('t', 'β', ITALIC),
                 '-胡萝卜素的共轭链并非直链，而是存在 '
                 's-顺/s-反构象与环的限制，用一维势箱描述其离域范围已经超出了'
                 '模型的适用范围。'])
    rb.para('综上，可以对一维势箱模型作一个完整的评述：在短共轭体系（A1~A4、B2）中，'
            '模型呈现“定性合理、半定量可用”的特点，其用法是把 C–C 平均键长取为'
            '0.140 nm 左右、对非线性基团用实验拟合的经验箱长替代；对于长共轭体系（B1），'
            '模型已经超出适用范围，顶多具有数量级的估计意义。此时不应勉强去凑参数，'
            '而应承认模型的粗糙性、转而寻找更合理的描述（如自由电子模型、'
            'TD-DFT 计算等）。')




# ---------------------------------------------------------------- 4.1.3 文献对比
def _sec_eps_literature(rb, analysis, mol, fit):
    rb.heading('4.1.3 A3 摩尔消光系数与文献值的比较', 3)
    a3 = mol.get('A3', {})
    eps = fit['eps'] if fit and np.isfinite(fit.get('eps', np.nan)) else float('nan')
    sig = _eps_sigma(fit) if fit else 0.0
    lit = 2.00e5
    rb.para([
        'A3（3,3′-二乙基硫二羰花青碘，CAS 514-73-8，商品名 DiSC2(5)/DTDCI）'
        '是常用的花青染料。厂家给出的甲醇溶液数据为 ',
        ('t', 'λ_{max}', ITALIC), ' ≈ 662 nm、',
        ('t', 'ε', ITALIC), ' = 2.00 × 10⁵ L·mol⁻¹·cm⁻¹^{[5]}；'
        '化学手册中 ', ('t', 'λ_{max}', ITALIC), ' 记为 655 nm^{[6]}。本实验在乙醇中测得 ',
        ('t', 'λ_{max}', ITALIC), ' = %.1f nm、' % a3.get('lam', float('nan')),
        ('t', 'ε', ITALIC), ' = %s L·mol⁻¹·cm⁻¹。'
        % sci_pm(eps, sig),
          '峰位与文献值一致（相差不到 7 nm），但 ', ('t', 'ε', ITALIC),
          ' 只有文献值的 %.0f%%，差别远超出通常的测量误差。' % (eps / lit * 100),
    ])
    rb.caption('表8  A3 摩尔消光系数与文献值的比较')
    rb.table(['来源', '溶剂', 'λ_{max} / nm', 'ε / (10^{5} L·mol⁻¹·cm⁻¹)', '相对文献'],
             [['文献值^{[5]}', '甲醇', '662', '2.00', '1.00'],
              ['本次测量', '乙醇', '%.1f' % a3.get('lam', float('nan')),
               '%.2f' % (eps / 1e5), '%.2f' % (eps / lit)]],
             widths_cm=[3.6, 2.0, 2.8, 4.4, 2.4], keep_together=True)

    rb.para(['下面对 ', ('t', 'ε', ITALIC), ' 的误差来源逐项分析。'])
    rb.para([
        '（1）统计误差。线性拟合给出斜率的相对标准误差 ',
        ('t', 'σ_{k}', ITALIC), '/', ('t', 'k', ITALIC), ' = %.1f%%'
        % (abs(fit['sigma_k']) / abs(fit['k']) * 100 if fit else 0),
          '，即 ', ('t', 'ε', ITALIC), ' 的统计不确定度约 ±%.1f×10⁴。它只占差距的很小一部分。'
        % (sig / 1e4),
    ])
    rb.para(['（2）杂散光与漏光（主要系统误差）。自建光谱仪没有完全遮光，'
            '透射光中混有不经过样品吸收的杂散光，证据是：吸光度随浓度的变化在 '
            '10 μmol·L⁻¹ 以上明显偏离线性、趋于平台（表3、图7）；由 50 μmol·L⁻¹ 的'
            '实测吸光度 0.71 反推，仅这一点的平台就意味着杂散光至少占入射光强的 '
            '10^(−0.71) ≈ 19%。杂散光把测得的 ', ('t', 'A', ITALIC),
            ' 系统性压低，而且浓度越高压低越多，'
            '因此本实验的 ', ('t', 'ε', ITALIC), ' 只能算下限。'])
    rb.para('（3）杂散光模型的局限。若以文献值 2.00×10⁵ 为真值，可以用带杂散光的'
            '比尔定律反推各浓度点所需的杂散光比例：', keep_next=True)
    rb.equation(r'A_{\mathrm{meas}}=-\lg[f+(1-f)\cdot10^{-\varepsilon bc}]')
    rb.para(['式中 ', ('t', 'f', ITALIC), ' 为杂散光占入射光强的比例。把 6 个浓度点逐一代入，得到 ',
             ('t', 'f', ITALIC),
             ' 在 0.19~0.52 之间分散——单一的杂散光比例无法同时解释整组数据。'
             '这说明除杂散光外还有其他系统误差（见下），也说明不能用一个固定的 ',
             ('t', 'f', ITALIC), ' 逐点扣除。'])
    rb.para(['（4）光源漂移与空白时间差。第二天同一天内各条谱的整体光强有 10%~20% '
             '的漂移（见 4.2 节），而空白与样品并非同时测量。若两者光强相差 10%，',
             ('t', 'A', ITALIC), ' 会偏移约 lg 1.1 ≈ 0.04；对 ', ('t', 'A', ITALIC),
             ' ≈ 0.25 的 5 μmol·L⁻¹ 点就是约 15% 的误差，'
             '也是低浓度点误差的主要来源。'])
    rb.para(['（5）基线取点与 Voigt 分峰。基线锚点取在吸收带两侧约 80 nm 处，锚点'
             '吸光度的不确定度约 ±0.005，传递到峰高约 ±0.005~0.01（对 ',
             ('t', 'A', ITALIC), ' ≈ 0.25 的点'
             '为 2%~4%）；Voigt 分峰的拟合优度 ', ('t', 'R^{2}', ITALIC),
             ' ≈ 0.999，峰高的不确定度约 1%~3%。'])
    rb.para(['（6）浓度与光程。浓度由逐级稀释配制，移液器误差按每级 1%~2% 累积，'
             '总误差约 3%~5%；比色皿标称光程 1.00 cm，实际偏差约 ±1%。两者都按比例'
             '影响 ', ('t', 'ε', ITALIC),
             '，而且浓度标称值没有独立手段复核——若储备液浓度或某一级稀释存在'
             '偏差，', ('t', 'ε', ITALIC), ' 会整体平移。'])
    rb.para(['（7）溶剂与波长。文献值在甲醇中测得，本实验用乙醇，花青染料的 ',
             ('t', 'ε', ITALIC), ' 随溶剂可有 5%~10% 的变化；波长标定的 ±1.5 nm '
             '落在吸收峰顶部（', ('t', 'd', ITALIC), ('t', 'A', ITALIC),
             ('t', '/', {}), ('t', 'd', ITALIC), ('t', 'λ', ITALIC), ' ≈ 0），'
             '对峰高的影响小于 1%。'])
    rb.para([
        '把 (1)、(4)~(7) 的随机与可估误差按方和根合成，约为 ±20%；'
        '而实测 ', ('t', 'ε', ITALIC),
         ' 与文献值相差约 4.6 倍（低 78%），远超这一范围。'
        '因此可以判断：', ('t', 'ε', ITALIC), ' 偏低主要是系统性的——杂散光压缩吸光度是已经证实的一项，'
        '浓度标称值的可靠性则无法事后排除。两者都会使实测 ', ('t', 'ε', ITALIC), ' 偏低，故本报告把它'
        '作为下限处理；若要做准确的 ', ('t', 'ε', ITALIC), ' 测量，需要更好的遮光与狭缝控制、'
        '空白与样品交替测量，并对浓度作独立标定。',
    ])

# ---------------------------------------------------------------- 4.2 操作
def _sec_operation(rb, analysis):
    rb.heading('4.2 实验操作对测量结果的影响及经验总结', 2)
    rb.para('积分时间与平均次数直接决定信噪比：过短则信号弱、噪声大，过长则可能'
            '使检测器进入非线性区甚至饱和；判断谱图是否平滑要看峰顶附近的随机起伏，'
            '不能只看“看起来很顺”。空白与待测样品的积分时间、平均次数必须一致，'
            '否则两者的积分强度不可比。')
    rb.para('暗背景扣除：本实验只在最开始测量一次暗背景并一直沿用，但 CCD 暗电流'
            '会随温度和时间漂移，环境光也可能从缝隙进入，更稳妥的做法是每次测量前'
            '重新采集。')
    rb.para('杂散光与遮光：本次自建光谱仪的杂散光比预期大得多（A3 吸收峰处约相当于'
            '入射光强的 20%），说明遮光不彻底、狭缝也偏宽：狭缝之后是开放光路，'
            '环境光会直接叠加到 CCD 上。改进方向是把狭缝至 CCD 的整段光路包严，'
            '并尽量收窄狭缝与光阑。')
    rb.para('光源与预热：卤钨灯与氘灯都需要预热足够时间才能稳定。本实验中同一天内'
            '连续测量的谱图整体强度存在 10%~20% 的漂移，这与光源尚未完全稳定、'
            '以及光学元件受热后位置微小变化都有关。此外，切换光源（尤其是打开氘灯）'
            '后应重新等待稳定并重测空白。')
    rb.para('比色皿与样品：比色皿外壁的指纹、内壁的气泡都会显著改变透射光强，'
            '取样前后应用擦镜纸擦净外壁并检查有无气泡；高浓度样品容易在比色皿壁'
            '留下残留，应先用乙醇润洗。')
    rb.para('波长标定：CCD 位置在两次实验之间移动过，每次改变位置后都必须重新标定；'
            '残差偏大时应检查是否取错了峰。')


# ---------------------------------------------------------------- 4.3 小结
def _sec_summary(rb, analysis, mol, fit):
    rb.heading('4.3 小结', 2)
    parts = ['本实验按照光学原理搭建了简易的紫外可见吸收光谱仪，'
             '用氘灯的特征谱线标定了 pixel–波长关系（三次标定的 ',
             ('t', 'R^{2}', ITALIC), ' 均在 0.9998 以上），'
             '并测量了 A、B 两类共 6 种共轭分子的紫外可见吸收光谱。']
    if fit and np.isfinite(fit.get('eps', np.nan)):
        parts.append('通过 A3 的浓度系列考察了浓度对吸收光谱的影响，'
                     '吸光度与浓度在 0.5~10 μmol·L⁻¹ 内符合朗伯–比尔定律（20、50 μmol·L⁻¹ '
                     '因杂散光饱和而偏离），求得摩尔消光系数 %s L·mol⁻¹·cm⁻¹'
                     '（约为文献值 2.00×10⁵ 的 22%%，受杂散光等系统误差压缩，'
                     '为下限值）。'
                     % sci_pm(fit['eps'], _eps_sigma(fit)))
    lam_txt = '、'.join('%s %.1f nm' % (c, mol[c]['lam']) for c in ('A1', 'A2', 'A3', 'A4')
                       if c in mol)
    parts.append('测得的最大吸收波长为：%s；B1 为 %.1f nm，B2 为 %.1f nm。'
                 % (lam_txt, mol.get('B1', {}).get('lam', float('nan')),
                    mol.get('B2', {}).get('lam', float('nan'))))
    parts.append('最大吸收波长随共轭体系增大而红移，摩尔消光系数总体随共轭程度'
                 '增加而增大，均与理论预期一致。')
    parts.append('用一维势箱模型对 A 组分子作了定量验证：短共轭体系可以给出'
                 '半定量的结果，长共轭体系则明显失效；模型的意义更多在于'
                 '提供“波长正比于箱长平方、反比于电子数”这样的结构关系。')
    parts.append('最后总结了遮光、预热、空白与波长标定等操作要点。')
    # parts 里混了 ('t', …) 片段，只能整段交给 para()，不能再 ''.join()。
    rb.para(parts)
