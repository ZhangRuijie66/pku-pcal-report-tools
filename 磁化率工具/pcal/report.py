# -*- coding: utf-8 -*-
"""生成《磁化率的测定》实验报告 .docx。

    封面
    摘要 / 关键词
    1 引言（预留预习图片位置）
    2 实验部分
    3 数据与结果
      3.1 实验数据记录
      3.2 莫尔盐标定
      3.3 各样品磁化率计算
    4 结果与讨论（完整版）
      4.1 实验结果 / 4.2 实验讨论 / 4.3 实验结论
    4 结果与结论（简写版，绪论课第 39 页：讨论部分不要求写、按满分计）
      4.1 实验结果（末尾一段简短讨论）/ 4.2 实验结论
    参考文献
"""
from __future__ import annotations

import decimal
import math
import os

import numpy as np
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm

from . import plotting
from .docxkit import ReportBuilder
from . import report_check
from .sigfig import k, pm, sci, sci_pm

ITALIC = {'italic': True}
TITLE = '磁化率的测定'
INTRO_BLANK_LINES = 26
SIG_DIGITS = 2

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, 'assets')
INTRO_IMG = os.path.join(ASSETS, '引言图.jpg')


# ---------------------------------------------------------------- 数字格式


















DASH = '—'


# sci / sci_pm 已统一到 pcal/sigfig.py（canonical = _core/sigfig.py），
# 不要在本文件里再各写一份：历史上 6 个模块的本地副本对 None/NaN/inf
# 分化出 6 种行为（有的抛 TypeError/ValueError/OverflowError、有的把
# 破折号塞进科学记数法印成 (—)×10^{-5}），审计 B P1-3。
# sci / sci_pm 已统一到 pcal/sigfig.py（canonical = _core/sigfig.py），
# 不要在本文件里再各写一份：历史上 6 个模块的本地副本对 None/NaN/inf
# 分化出 6 种行为（有的抛 TypeError/ValueError/OverflowError、有的把
# 破折号塞进科学记数法印成 (—)×10^{-5}），审计 B P1-3。
MU_B_SEGS = (' ', ('t', 'μ', ITALIC), ('t', '_{B}', {}))


def _g4(v):
    """表 1 的 4 位小数格：缺测（None / 空串 / 非数 / NaN）印 '—'，绝不印 'nan'。

    正常链路里 ``normalize`` 已把 m 转成 float；这里再兜一层字符串
    （该模块原始数据以字符串存读数保留有效位），防止绕过内核直接喂
    未 normalize 的行时 np.isfinite(str) 抛 TypeError。
    """
    if v is None:
        return DASH
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return DASH
        try:
            v = float(s)
        except ValueError:
            return s
    try:
        if not np.isfinite(v):
            return DASH
    except (TypeError, ValueError):
        return DASH
    return '%.4f' % v


def _num(v, nd):
    """表格数值格：None / 非数 / NaN 印 '—'（字符串先转数值再判）。

    反磁性物质（χ_m < 0，如 K₄Fe(CN)₆）没有永久磁矩，μ/n 是 None；
    直接 '%.*f' % None 会抛 TypeError，所以每一处都要先判 None。
    np.isfinite(str) 也会抛 TypeError，字符串读数一律先 float 化。
    """
    if v is None:
        return DASH
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return DASH
        try:
            v = float(s)
        except ValueError:
            return DASH
    try:
        if not np.isfinite(v):
            return DASH
    except (TypeError, ValueError):
        return DASH
    return '%.*f' % (nd, v)


def _scaled(v, k10):
    """先乘单位换算因子再格式化：缺值（None / 非有限）印 '—'。

    表 3/表 4 把 χ 换算成 10⁸ / 10⁷ 口径，直接 ``None * 1e8`` 会抛
    TypeError——「行填了数但标定链缺读数」时必须走这里留空。
    """
    if v is None:
        return DASH
    try:
        if not np.isfinite(v):
            return DASH
    except (TypeError, ValueError):
        return DASH
    return _num(v * k10, 2)


def _has_reading(r):
    """这一行是否录过任何读数（m / B 至少一格非空；空串按未录对待）。"""
    def filled(v):
        return v is not None and str(v).strip() != ''
    return any(filled(v) for v in (r.get('m') or [])) or \
        any(filled(v) for v in (r.get('B') or []))


def _report_rows(analysis):
    """进报告表 1/表 2 的行：讲义行（有名有姓，哪怕全空）全保留；
    界面上「+ 添加一行」追加、还没命名的空行不进报告——否则会留下
    一格空组别的全 '—' 行，白占一行还干扰表序号的观感。"""
    return [r for r in analysis['rows'] if str(r.get('name') or '')
            or _has_reading(r)]


# ---------------------------------------------------------------- 主流程
def build_report(analysis, cfg, out_path, plots_dir, template_path,
                 progress=None, cover_tail_blanks=0):
    def log(msg):
        if progress:
            progress(msg)

    # 绪论课第 41 页：封面七项缺一不得分，导出前拦截（前端回 400 + toast）。
    _cover_guard = report_check.cover_guard_message(cfg)
    if _cover_guard:
        raise ValueError(_cover_guard)

    rb = ReportBuilder(template_path, cover_tail_blanks=cover_tail_blanks)

    # 报告版本：简写版不单列 4.2 实验讨论（绪论课第 39 页，讨论部分按满分计）。
    # cfg 是导出的直接入参、优先采信；analysis 里的那份用于 run_analysis(data, cfg)
    # 之后两者本就一致，兜住旧调用只传其中一个的情况。
    lite = ((cfg or {}).get('report_version')
            or analysis.get('report_version') or 'full') == 'lite'

    # ---- 封面
    group = str(cfg.get('group') or '').strip()
    group_no = str(cfg.get('group_no') or '').strip()
    group_txt = ('%s 组 %s 号' % (group, group_no)) if (group and group_no) else (group or group_no)
    room = cfg.get('room_temp')
    pres = cfg.get('pressure')
    room_txt = ('%.1f ℃' % float(room)) if room not in (None, '') else None
    pres_txt = ('%.1f kPa' % float(pres)) if pres not in (None, '') else None
    cover = {
        '题目': TITLE,
        '姓名': cfg.get('student_name'),
        '学号': cfg.get('student_id'),
        '组别': group_txt,
        '实验日期': cfg.get('date'),
        '室温': room_txt,
        '大气压强': pres_txt,
    }
    missing = [key for key, v in cover.items() if not str(v or '').strip()]
    if missing:
        log('封面字段为空：%s' % '、'.join(missing))

    rb.set_cover(cover, title_size=26.0)
    # 页眉：模板页眉里第三段是占位符「物理化学实验 | 实验题目」，
    # 不替换的话每页页眉都印着「实验题目」四个字（其余 10 个模块各调用一次）。
    rb.set_header_title(TITLE)
    log('封面已生成')

    # ---- 摘要
    # ⚠ 「摘要」是**正文段落的加粗标签**，不是标题：早先写成 rb.heading('摘要', 1)
    # 会让 PDF 书签首项变成「摘要」、与「1 引言」同级（审计 B P1-5）。
    # 其余 10 个模块都是 {'text': '摘要 ', 'bold': True, 'cjk': '黑体'} 这种写法。
    # 摘要：用户要求详细版（同旧版结构），给出方法、各已知样 χ_m/μ/n
    # 与未知样合并 χ（含 RSD）；与偶极矩一致不按 100 字硬拦。
    samples = analysis['samples']
    abs_segs = [
        {'text': '摘要 ', 'bold': True, 'cjk': '黑体'},
        '本实验采用古埃磁天平法，以莫尔盐为标准样品标定仪器常数，测定了'
        '硫酸铜、亚铁氰化钾及未知样等样品的磁化率。计算中取 5、6 cm 装样高度'
        '与 3.00、4.00 A 上行电流下全部数据的合并平均。'
    ]
    for name in ('硫酸铜', '亚铁氰化钾'):
        s = samples.get(name)
        if not s or s['chi_m'] is None:
            continue
        abs_segs += [
            '实验测得%s的摩尔磁化率为 ' % name,
            ('t', 'χ_{m}', ITALIC), ' = ', sci(s['chi_m']), ' m^{3}·mol^{-1}',
        ]
        if s['mu'] is None:
            abs_segs.append('，为反磁性物质，无永久磁矩、未成对电子数为 0。')
        else:
            abs_segs += ['，分子磁矩为 ', '%.3f' % s['mu'], *MU_B_SEGS,
                         '，未成对电子数约为 %.1f。' % s['n']]
    _u = samples.get('未知样') or {}
    chi_u = _u.get('chi_mass')
    if chi_u is not None:
        abs_segs += ['未知样的比磁化率为 ', sci(chi_u), ' m^{3}·kg^{-1}']
        rsd = _u.get('rsd')
        if rsd is not None:
            abs_segs.append('（全部 %d 个数据合并平均，RSD %.2f%%）'
                            % (_u['count'], rsd * 100))
        else:
            abs_segs.append('（合并平均）')
        abs_segs.append('，其值为正，属顺磁性物质。' if chi_u > 0
                        else '，其值为负，属反磁性物质。')
    rb.para(abs_segs)
    rb.para([('关键词', {'bold': True}), ' 磁化率；古埃磁天平；未成对电子数；摩尔磁化率'])
    log('摘要已生成')

    # ---- 1 引言
    rb.heading('1 引言', 1, page_break_before=True)
    rb.para(['该实验的实验目的、实验原理及实验方法如图1所示。'])

    fig_no = 1
    if os.path.exists(INTRO_IMG):
        rb.figure(INTRO_IMG, caption='图1  实验目的、原理及方法', width_cm=14.5)
    else:
        rb.caption('图1  实验目的、原理及方法')
    log('引言已生成')

    # ---- 2 实验部分
    rb.heading('2 实验部分', 1)
    rb.heading('2.1 仪器和试剂', 2)
    rb.heading('2.1.1 仪器', 3)
    rb.para(['磁天平（配电子天平），样品管，研钵，小广口瓶，脱脂棉。'])
    rb.heading('2.1.2 试剂', 3)
    rb.para(['莫尔盐（AR），CuSO₄·5H₂O（AR），K₄Fe(CN)₆·3H₂O（AR），未知样。'])

    rb.heading('2.2 实验内容', 2)
    rb.para([
        '（1）将标样莫尔盐及其他固体物质在相应研钵中研细，各样品粉末粗细尽量均匀，'
        '装装在小广口瓶中备用，注意盖上瓶盖以防样品风化。'
    ])
    rb.para([
        '（2）在打开磁天平电源前确定已将励磁电流调回 0 A、电流细调调节旋钮左旋至最小。'
        '将擦拭干净的空样品管挂在磁天平悬钩上，调节极缝使样品管与两磁极距离距离相等，'
        '并调节样品管上吊线长度，使样品管的底部恰好处在极缝中心高度处。'
    ])
    rb.para([
        '（3）先在励磁电流为 0 A 时称重，然后调节电流，分别在励磁电流为 3 A 和 4 A 的磁场下称重。'
        '将励磁电流调至 4.5 A 并停留一定时间（至少 1 分钟），将励磁电流调小，'
        '再依次在 4 A、3 A 和 0 A 下称重。'
    ])
    rb.para([
        '（4）将莫尔盐粉末小心装入样品管中至 5 cm 高，将样品管挂在磁天平的悬钩上，'
        '在励磁电流分别为 0 A、3 A 和 4 A 下测定其质量，并记录磁场强度及此时的室温。'
    ])
    rb.para([
        '（5）按同样方法装样至 6 cm，重新测量。'
    ])
    rb.para([
        '（6）倒出样品管中的莫尔盐，将样品管里外用脱脂棉擦、擦净，依次小心装入 '
        'CuSO₄·5H₂O 及 K₄Fe(CN)₆·3H₂O 粉末，注意保持样品与莫尔盐标样在粉末粗细程度、'
        '装填高度及填充密实度的一致，按步骤（3）中的程序进行称量。'
    ])
    rb.para([
        '（7）同法测量未知样品，建议在每个高度平行测定 2 次，结果取平均值以增加可信性。'
    ])
    log('实验部分已生成')

    # ---- 3 数据与结果
    rb.heading('3 数据与结果', 1)
    rb.heading('3.1 实验数据记录', 2)

    T_C = analysis['temperature_C']
    T_K = analysis['temperature_K']
    chi_std = analysis['chi_std']

    def _label(r):
        s = r['name']
        if r['height_cm'] is not None:
            s += ' %g cm' % r['height_cm']
        if r['name'] == '未知样':
            s += '（%d）' % r['run']
        return s

    rb.para(['室温 %s（%s）。按讲义表 1 的组别，在 0 A、3 A、4 A 及'
             '回程 4 A、3 A、0 A 下分别记录磁场强度与称量值；计算只取上行支的'
             '3.00 A 与 4.00 A（下行支受磁滞影响，见%s）。'
             % (_num(T_C, 1) + ' ℃' if T_C is not None else '—',
                _num(T_K, 2) + ' K' if T_K is not None else '—',
                ' 4.1 节末段' if lite else ' 4.2 节')])

    headers = ['组别', '0 A', '3.00 A', '4.00 A', '4.00 A↓', '3.00 A↓', '0 A↓']
    rows = [[_label(r)] + [_g4(v) for v in (list(r['m']) + [None] * 6)[:6]]
            for r in _report_rows(analysis)]
    rb.caption('表1  各样品磁天平测量原始数据（m / g）')
    rb.table(headers, rows, widths_cm=[3.8, 2.0, 2.0, 2.0, 2.0, 2.0, 2.0])
    rb.para(['注：上行支为 0 A → 3 A → 4 A，下行支为 4.5 A 停留后 4 A → 3 A → 0 A。'
             '各电流下的磁感应强度 ', ('t', 'B_{0}', ITALIC),
             '（mT）随原始记录保存在数据文件中；比值法中标定与样品在同一电流下'
             '测量，', ('t', 'B_{0}', ITALIC), ' 在 Δ', ('t', 'm', ITALIC),
             ' 之比中约去。'],
            indent_chars=0)
    rb.blank()
    log('表1 已生成')

    rb.heading('3.2 无磁场时的质量与质量变化', 2)
    rb.para(['无磁场时的净质量 ', ('m', r"m' = m_{0,\text{样}} - m_{0,\text{管}}"),
             '；质量变化 ', ('m', r"\Delta m_{I} = m_{I} - m_{0}"),
             '（', ('t', 'I', ITALIC), ' = 3.00、4.00 A，取上行支）。'])
    headers2 = ['组别', 'm′ / g', 'Δm(3.00 A) / g', 'Δm(4.00 A) / g']
    rows2 = [[_label(r), _g4(r['m_net']), _num((r.get('delta') or {}).get(3.0), 4),
              _num((r.get('delta') or {}).get(4.0), 4)]
             for r in _report_rows(analysis)]
    rb.caption('表2  各样品在不同条件下的 m′ 与 Δm')
    rb.table(headers2, rows2, widths_cm=[5.0, 3.6, 3.7, 3.7])
    log('表2 已生成')

    rb.heading('3.3 莫尔盐标定与各样品磁化率', 2)
    rb.para(['由 ',
             ('m', r'\chi_{\text{莫}} = \frac{9500 \times 10^{-9}}{T + 1} \times 4\pi'),
             ' 计算莫尔盐的比磁化率，得 ', ('m', r'\chi_{\text{标}}'), ' = ',
             ('t', sci(chi_std), {}), ('m', r'\ \text{m}^{3}\cdot\text{kg}^{-1}'),
             '。'])
    rb.para(['样品按 ', ('m', r'\chi_{\text{样}} = \chi_{\text{标}}\cdot'
                        r'\frac{m_{\text{标}}^{\prime}}{m_{\text{样}}^{\prime}}'
                        r'\cdot\frac{\Delta m_{\text{样}}-\Delta m_{\text{空}}}'
                        r'{\Delta m_{\text{标}}-\Delta m_{\text{空}}}'),
             ' 计算比磁化率，再由 ', ('m', r'\chi_{m} = \chi \cdot M'),
             ' 得摩尔磁化率。每个样品先逐行算出 5、6 cm 与 3.00、4.00 A 上行'
             '支各组（含平行测量）的比磁化率，再把全部结果合并取算术平均；'
             '分子磁矩与未成对电子数由合并平均后的摩尔磁化率算出。'])

    headers3 = ['样品', 'χ_{m}', 'μ', 'n']
    rows3 = []
    for name in ('硫酸铜', '亚铁氰化钾'):
        s = samples.get(name) or {}
        rows3.append([
            name,
            _scaled(s.get('chi_m'), 1e8),
            _num(s.get('mu'), 2),
            _num(s.get('n'), 1),
        ])
    rb.caption('表3  已知样品的合并平均结果（χ_{m} 单位 10^{−8} m^{3}·mol^{−1}，μ 单位 μ_{B}）')
    rb.table(headers3, rows3, widths_cm=[4.0, 4.5, 3.8, 3.5])

    headers4 = ['样品', 'χ（合并平均）', '相对标准偏差', '数据个数']
    rows4 = []
    su4 = samples.get('未知样') or {}
    if su4:
        rows4.append([
            '未知样',
            _scaled(su4.get('chi_mass'), 1e7),
            ('%.2f%%' % (su4['rsd'] * 100)) if su4.get('rsd') is not None else '—',
            str(su4.get('count') or 0),
        ])
    rb.caption('表4  未知样的合并平均比磁化率（单位 10^{−7} m^{3}·kg^{−1}）')
    rb.table(headers4, rows4, widths_cm=[3.2, 4.6, 4.4, 3.6])
    log('表3/表4 已生成')

    # 生成图表
    chart_data = analysis['chart']
    if chart_data:
        plot_paths = plotting.generate_all_plots(chart_data, plots_dir)

        # 图 2：摩尔磁化率对比
        rb.heading('3.4 结果图示', 2)
        rb.figure(plot_paths['chi_m'], caption='图2  各样品摩尔磁化率对比', width_cm=13)
        rb.figure(plot_paths['mu'], caption='图3  各样品分子磁矩对比', width_cm=13)
        rb.figure(plot_paths['n'], caption='图4  各样品未成对电子数', width_cm=13)
        log('图表已生成')

    # ---- 4 结果与讨论（完整版）/ 4 结果与结论（简写版）
    # 简写版：绪论课第 39 页说明讨论部分不要求写、该部分成绩按满分计，
    # 不单列「实验讨论」小节；讨论压成 4.1 末尾一段，小节编号仍连续
    # （4.1 实验结果 → 4.2 实验结论），表号图号不受影响。
    rb.heading('4 结果与结论' if lite else '4 结果与讨论', 1)
    rb.heading('4.1 实验结果', 2)

    # 汇总各样品结果
    for name, s in samples.items():
        if s['chi_m'] is None:
            continue
        if s['mu'] is None:
            # 反磁性：没有永久磁矩，不能印「0 μ_B」
            rb.para([
                ('t', name, {}),
                ' 的摩尔磁化率为 ',
                ('t', 'χ_{m}', ITALIC), ' = ', sci(s['chi_m']), ' m^{3}·mol^{-1}',
                '，为反磁性物质，无永久磁矩，未成对电子数为 0。',
            ])
            continue
        rb.para([
            ('t', name, {}),
            ' 的摩尔磁化率为 ',
            ('t', 'χ_{m}', ITALIC), ' = ', sci(s['chi_m']), ' m^{3}·mol^{-1}',
            '，分子磁矩为 ', '%.3f' % s['mu'], *MU_B_SEGS,
            '，未成对电子数约为 ',
            ('t', '%.1f' % s['n'], {}),
            '。'
        ])

    # 未知样没有摩尔质量，只能报比磁化率（全部条件合并平均）
    su = samples.get('未知样') or {}
    if su.get('chi_mass') is not None:
        seg = ['未知样的比磁化率（5、6 cm 与 3.00、4.00 A 上行全部数据合并平均）为 ',
               sci(su['chi_mass']), ' m^{3}·kg^{-1}']
        if su.get('rsd') is not None:
            seg += ['，全部 %d 个数据的相对标准偏差为 %.2f%%'
                    % (su['count'], su['rsd'] * 100)]
        if su['chi_mass'] > 0:
            seg.append('。其值为正，说明未知样是顺磁性物质。')
        else:
            seg.append('。其值为负，说明未知样是反磁性物质。')
        rb.para(seg)

    if lite:
        # 简写版：不单列讨论小节，只留一段收束性的简短讨论。
        rb.para([
            '以上结果仅作简要说明：本实验以磁化率已知且稳定的莫尔盐为标准样品'
            '标定，是常用的磁化率标准物质^{[1]}；称量只取上行支——回程（下行支）'
            '存在磁滞，且受 4.5 A 停留时间的影响，两支行不能取平均。常温下顺磁性'
            '物质的测量值以顺磁贡献为主^{[3]}；亚铁氰化钾的 ',
            ('t', 'χ_{m}', ITALIC),
            ' 为负，说明反磁贡献占主导，与其 [Fe(CN)₆]⁴⁻ 低自旋 ',
            ('t', 'd^{6}', ITALIC),
            ' 组态（无未成对电子）一致^{[2]}。同一物质在不同装样高度、电流及'
            '平行测量间的差异主要来自粉末粗细与密实度重复性的不同，合并平均可'
            '减小单次测量的偶然偏差。'
            '本报告按简写版要求从简，未逐项展开误差分析。'
        ])
        rb.heading('4.2 实验结论', 2)
    else:
        rb.heading('4.2 实验讨论', 2)
        rb.para([
            '（1）本实验采用莫尔盐作为标准样品标定仪器常数。莫尔盐的磁化率已知且稳定，'
            '是常用的磁化率标准物质^{[1]}。'
        ])
        rb.para([
            '（2）样品的装填高度和密实度对测量结果有重要影响。装填不均匀会导致磁场中'
            '样品受力不均匀，引入系统误差。'
        ])
        rb.para([
            '（3）实验过程中应注意保持样品管与磁极的相对位置不变，避免机械振动对称量的影响。'
        ])
        rb.para([
            '（4）对于顺磁性物质，测得的磁化率包含了顺磁和反磁两部分贡献。'
            '在常温下，顺磁贡献远大于反磁贡献，因此可以近似认为测得的是顺磁磁化率^{[3]}。'
            '亚铁氰化钾的 ', ('t', 'χ_{m}', ITALIC), ' 为负，说明反磁贡献占主导，'
            '与其 [Fe(CN)₆]⁴⁻ 低自旋 ', ('t', 'd^{6}', ITALIC),
            ' 组态（无未成对电子）一致^{[2]}。'
        ])
        rb.para([
            '（5）同一电流下，回程（下行支）的称量值略大于去程（上行支），'
            '这是磁滞现象：磁畴在外场减弱时保持已有取向，磁化强度滞后于磁场。'
            '下行支还受 4.5 A 停留时间的影响，因此两支行不能取平均，'
            '本文只用上行支计算。'
        ])
        rb.para([
            '（6）同一物质在不同装样高度（5、6 cm）、励磁电流（3.00、4.00 A）'
            '及平行测量下给出的 ', ('t', 'χ_{m}', ITALIC), ' 理论上应当一致；'
            '实测值之间的分散主要来自手工装填密实度与样品位置的重复性。将上述'
            '上行支全部数据合并取平均可减小偶然偏差，其相对标准偏差反映了各次'
            '测量间的离散程度。'
        ])
        rb.heading('4.3 实验结论', 2)

    rb.para([
        '本实验成功测定了莫尔盐、硫酸铜、亚铁氰化钾等物质的磁化率，'
        '并计算了各样品的摩尔磁化率、分子磁矩和未成对电子数。'
        '实验结果与理论预期基本吻合，验证了古埃磁天平法的可靠性。'
    ])

    # ---- 参考文献
    rb.heading('参考文献', 1)
    rb.para(['[1] 杨文治. 物理化学实验技术[M]. 北京: 北京大学出版社, 1992: 159-183.'])
    rb.para(['[2] 徐光宪, 王祥云. 物质结构(第2版)[M]. 北京: 高等教育出版社, 1987: 457.'])
    rb.para(['[3] 游效曾. 结构分析导论[M]. 北京: 科学出版社, 1980: 328-355.'])

    # ---- 保存
    rb.save(out_path)
    # 摘要沿用用户要求的详细版，不按 100 字硬拦，也不在导出日志报摘要精简提示；
    # 讨论超限等其余告警照旧输出。
    for _w in report_check.audit_docx(out_path):
        if not _w.startswith('摘要 '):
            log(_w)

    log('报告已保存：%s' % out_path)
    return out_path
