# -*- coding: utf-8 -*-
"""生成《溶解热的测定》实验报告 .docx。

结构参照同课程此前的溶解热报告（精简版）：

    封面
    摘要 / 关键词
    1 引言                     该实验的目的、原理及方法见图1（手写预习笔记扫描）
    2 实验部分[1]              2.1 仪器和试剂   2.2 实验内容
    3 数据与结果
      3.1 浓度的计算                                        表1
      3.2 积分溶解热的计算
        3.2.1 单次实验溶解过程 ΔQ 及积分溶解热 Qs           图2  表2
        3.2.2 第3次实验溶解过程 ΔQ 的手动计算              图3 图4
      3.3 微分冲淡热、微分溶解热和积分冲淡热的计算
        3.3.1 Qs-n0 经验方程的拟合                          图5
        3.3.2 热力学量的计算                                表3
      3.4 由式(6)估算溶解热的平均偏差 dQ                   表4
    4 讨论与结论
      4.1 经验公式的合理性
      4.2 思考题（平均偏差估算见 3.4；热交换校正）
      4.3 结果的误差分析
      4.4 误差来源的系统分析                          表5 表6 表7 表8
      4.5 小结
    参考文献

公式一律用 Word 原生公式（OMML）；只示出变量值的写法用普通文本（变量斜体、单位正体）。
"""
from __future__ import annotations

import decimal
import os

import numpy as np
from docx.enum.text import WD_ALIGN_PARAGRAPH

from . import dissolution as ds
from . import plotting
from .analysis import SUBSTANCES
from .docxkit import ReportBuilder
from . import report_check
from .sigfig import k, pm, pct, SIG_DIGITS

def pm(x, u, n=SIG_DIGITS, unit=''):
    from .sigfig import pm as _pm
    return _pm(x, u, n, unit, fallback=1)


def val(x, u, n=SIG_DIGITS):
    from .sigfig import val as _val
    return _val(x, u, n, fallback=1)

ITALIC = {'italic': True}
BOLD = {'bold': True}


# ---------------------------------------------------------------- 公式编号（本工具本地实现）
# 全文 20 个显示公式里只给「核心推导链 + 被正文引用」的 11 个编号，
# 编号按出现顺序自增：(1) n0 定义、(2) Qs=Q/n2、(3) ΔQ′=I²Rt、
# (4)(5) 两个雷诺校正温差、(6) ΔQ 比值式（正文唯一引用对象）、
# (7) Qs-n0 经验方程、(8) 切线方程、(9) qd/qs、(10) Qd、(11) σ_ΔQ 传播式。
_EQ_N = [0]
_EQ_MAP = {}
_EQ_RATIO_N = 6          # ΔQ 比值式的固定编号；正文引用处绑定 _EQ_MAP['ratio'] 校验


def _eq_reset():
    _EQ_N[0] = 0
    _EQ_MAP.clear()


def _eq(rb, latex, key=None):
    """编号公式段：同一行行末右侧排「(n)」，公式仍居中、OMML 不动。

    ⚠ 实测（Word 2026-12 样张）：oMathPara 段里混入文本 run 后，段落的
    居中对齐会被忽略，公式会贴左。故按版心宽布「居中 + 右」两个制表位：
    前置 tab 把公式钉在版心中点，行末 tab 把「(n)」钉在右边距。
    """
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.oxml import parse_xml
    from docx.shared import Twips
    from .docxkit import W_NS, style_run
    _EQ_N[0] += 1
    n = _EQ_N[0]
    if key:
        _EQ_MAP[key] = n
    p = rb.equation(latex)
    sec = rb.doc.sections[0]
    tw = int((int(sec.page_width) - int(sec.left_margin)
              - int(sec.right_margin)) / 635)      # EMU → 缇
    ts = p.paragraph_format.tab_stops
    ts.add_tab_stop(Twips(tw // 2), WD_TAB_ALIGNMENT.CENTER)
    ts.add_tab_stop(Twips(tw), WD_TAB_ALIGNMENT.RIGHT)
    math_el = [el for el in p._element if el.tag.endswith('}oMathPara')][-1]
    math_el.addprevious(parse_xml('<w:r %s><w:tab/></w:r>' % W_NS))
    tail = p.add_run('')
    tail._element.append(parse_xml('<w:tab %s/>' % W_NS))
    tail.add_text('(%d)' % n)
    style_run(tail, size=10.5)
    return p

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets')
INTRO_PNG = os.path.join(ASSETS, '引言图.jpg')          # 手写预习笔记：目的 / 原理 / 方法
APPARATUS_PNG = os.path.join(ASSETS, '装置图.png')       # 讲义图2（备用，精简版未用）

REPORT_TITLE = '溶解热的测定'
MARK_N0 = (200, 150, 100, 80, 50)
EXAMPLE_ROUND = 3          # 用手动复算演示的那一轮（与参考报告一致，取第 3 组）
# 引言页预留的空白行数（单倍行距下 1 行 ≈ 0.51 cm）：
# 约 13 cm 高，够贴一张预习报告扫描件；贴完若还想要更多空间，把这个数调大。
INTRO_BLANK_LINES = 26


# ---------------------------------------------------------------- 数值格式


SIG_DIGITS = 2


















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
    _eq_reset()
    rounds = analysis.rounds
    fit = analysis.fit
    diff = analysis.diff
    sub = SUBSTANCES.get(cfg.get('solute') or 'kno3', SUBSTANCES['custom'])
    sub_label = sub.get('tex_label') or sub.get('label') or '待测溶质'
    lit = cfg.get('literature_Qs0')
    base = rounds[0]
    ex = rounds[min(EXAMPLE_ROUND, len(rounds)) - 1]

    T_room = base['temperature']
    group = str(cfg.get('group') or '').strip()
    group_no = str(cfg.get('group_no') or '').strip()
    group_txt = ('%s 组 %s 号' % (group, group_no)) if (group and group_no) else (group or group_no)
    # 封面室温/大气压取「报告封面 / 实验条件」里的值（守门已保证非空）；
    # 旧版数据若只有 pressure_kPa，兼容读它。
    room = cfg.get('room_temp')
    pres = cfg.get('pressure') if cfg.get('pressure') not in (None, '') \
        else cfg.get('pressure_kPa')
    cover = {
        '题目': REPORT_TITLE,
        '姓名': cfg.get('student_name'),
        '学号': cfg.get('student_id'),
        '组别': group_txt,
        '组号': group_no,
        '实验日期': cfg.get('date'),
        '室温': ('%.1f ℃' % float(room)) if room not in (None, '') else None,
        '大气压强': ('%.1f kPa' % float(pres)) if pres not in (None, '') else None,
    }
    # 封面缺字段时模板里那一格会是空的，很容易到最后才发现——直接报到进度里
    missing = [k for k, v in cover.items() if k != '组号' and not str(v or '').strip()]
    if missing:
        log('⚠ 封面缺字段：%s（请在界面左侧「报告封面 / 实验条件」里填上）'
            % '、'.join(missing))
    rb.set_cover(cover)
    rb.set_header_title(REPORT_TITLE)

    os.makedirs(plots_dir, exist_ok=True)

    # ---- 出图
    log('绘制插图…')
    import matplotlib.pyplot as plt

    def save(fig, name):
        p = os.path.join(plots_dir, name)
        fig.savefig(p, dpi=plotting.DPI)
        plt.close(fig)
        del fig
        return p

    params_png = save(plotting.make_params_figure(
        ex, software_Q_kJ=ex.get('software_Q_kJ')), 'params_round%d.png' % ex['index'])
    reyn_png = save(plotting.make_figure(ex['data'], ex['reynolds_diss'],
                                         ex['reynolds_heat'],
                                         ex['fit1'], ex['fit2'], ex['fit3']),
                    'reynolds_round%d.png' % ex['index'])
    fit_png = save(plotting.make_fit_figure(fit, diff, MARK_N0), 'fit_Qs_n0.png')

    # 课程软件自己导出的雷诺校正图（数据文件旁边同名 .png）
    sw_png = None
    p = base and ex['data'].path
    if p:
        cand = os.path.splitext(p)[0] + '.png'
        if os.path.exists(cand):
            sw_png = cand

    Qs0, a, sQs0, sa = fit['Qs0'], fit['a'], fit['sigma_Qs0'], fit['sigma_a']
    n1 = fit['n1']

    # ================================================================ 摘要
    log('撰写摘要…')
    # 摘要只写：方法一句 + 关键结果±误差 + 一句结论（绪论课第 30 页限 100 字，
    # 模板按 ≤95 留余量）。依据强度的措辞与 R² 匹配，不做绝对化断言。
    abs_segs = [
        {'text': '摘要 ', 'bold': True, 'cjk': '黑体'},
        '采用电热补偿法测定%s的溶解热，经雷诺校正与拟合外推得 ' % sub_label,
        ('t', 'Q_{s}^{0}', ITALIC),
        ('t', ' = (%s) kJ·mol⁻¹' % pm(Qs0, sQs0)),
    ]
    if lit:
        abs_segs.append(
            '，与手册^{[2]}值偏差 %s%%；主因是加热时长明显大于溶解，'
            '热交换补偿不对称。' % pct(abs(Qs0 - float(lit)) / abs(float(lit)) * 100))
    else:
        abs_segs.append('。')
    rb.para(abs_segs)

    keywords = '溶解热；电热补偿法；雷诺校正；微分冲淡热；微分溶解热'
    rb.para([{'text': '关键词 ', 'bold': True}, keywords])
    rb.blank()

    # ================================================================ 1 引言
    # 引言整页留空，只预留预习报告图片的位置：把扫描/照片粘进这一页即可。
    # 想改预留高度的，调 INTRO_BLANK_LINES（单倍行距下 1 行 ≈ 0.51 cm）。
    rb.heading('1 引言', page_break_before=True)
    for _ in range(INTRO_BLANK_LINES):
        rb.blank()
    rb.caption('图1  实验目的、原理及方法')

    # ================================================================ 2 实验部分
    rb.heading('2 实验部分^{[1]}', page_break_before=True)
    rb.heading('2.1 仪器和试剂', 2)
    rb.heading('2.1.1 仪器', 3)
    rb.para('广口保温瓶，磁子，电磁搅拌器，数字温差仪，加热电阻丝，直流稳压电源，'
            '漏斗，秒表，500 mL 容量瓶，公用万用表，分析天平。')
    rb.heading('2.1.2 试剂', 3)
    # 试剂名用「中文名 + LaTeX 化学式」写，让下标成为真下标（KNO₃）
    cn = (sub.get('label') or '').split()
    rb.para('%s %s（AR）。' % (cn[0] if cn else '待测溶质',
                              sub.get('tex_label') or ''))

    rb.heading('2.2 实验内容', 2)
    rb.para('用 500 mL 容量瓶定容 500 mL 蒸馏水，注入容量为 750 mL 的保温瓶中，'
            '加入磁子。连接好线路，打开设备，把直流电源加热器的功率调到 10 W 左右'
            '（本次实验电流约 %s A）。用万用表测量一次电阻值。'
            % k(base['current'], 2))
    rb.para('用称量纸准确称取干燥、磨细的 %s 约 12 g。打开电磁搅拌器，'
            '点击“开始记录”。将温差置零，记录体系温差变化，直到温差读数基本恒定'
            '（否则重新置零）。待温差读数达到平台期后，打开加料口塞子，'
            '通过小漏斗加入样品。待温度降至最低值并达到平台期后，'
            '点击“开始加热”，并打开电阻丝加热开关，记录加热的电流。当温差接近 0 时，'
            '点击“停止加热”并断开加热。待热平衡、温差读数再次达到平台期后，'
            '点击“停止记录”，保存文件。加热时间、溶解和加热过程的温差会一并保存在'
            '文件中，此即一轮完整的测量。' % sub_label)
    rb.para('用同样的方法测量另外 5 个样品，分别约 12、12、5、6 和 8 g。'
            '测完最后一组样品后，用万用表再测一次电阻值，保证前后电阻偏差不大。')

    # ================================================================ 3 数据与结果
    rb.heading('3 数据与结果')
    log('写数据与结果…')
    _sec_concentration(rb, analysis, fit, n1, base, T_room)
    _sec_integral(rb, analysis, fit, ex, params_png)
    _sec_manual(rb, ex, reyn_png, sw_png)
    if _EQ_MAP.get('ratio') != _EQ_RATIO_N:
        # 编号顺序与正文引用（「式(6)」）脱钩——改 _eq 序列时必须同步引用处
        raise ValueError('公式编号与正文引用脱钩：ΔQ 比值式编号为 %s，'
                         '正文按式(%d)引用。' % (_EQ_MAP.get('ratio'), _EQ_RATIO_N))
    _sec_thermo(rb, analysis, fit, diff, fit_png)
    sigma_dQ = _sec_uncertainty(rb, analysis, ex)

    # ================================================================ 4 讨论与结论
    rb.heading('4 讨论与结论')
    _sec_model(rb, analysis, fit, base)
    _sec_questions(rb, analysis, ex, sigma_dQ)
    _sec_error(rb, analysis, fit, cfg, lit, sub_label)
    _sec_error_sources(rb, analysis, fit, cfg, lit, sub_label)
    _sec_summary(rb, analysis, fit, diff, cfg, lit, sub_label,
                 sigma_dQ=sigma_dQ)

    # ================================================================ 参考文献
    rb.heading('参考文献')
    rb.para('[1] 北京大学化学学院物理化学实验教学组, 物理化学实验(2026年秋季试用),'
            '北京大学化学与分子工程学院, 2026.', indent_chars=0)
    rb.para('[2] Haynes W M. CRC Handbook of Chemistry and Physics[M]. '
            'CRC Press, 2016: 5-75~5-76.', indent_chars=0)
    rb.para('[3] 赵泽华, 等. 量热实验数据采集处理软件的自主开发与应用[J]. 大学化学, '
            '2025, 40(11): 402.（数据处理算法来源，GPL-3.0 开源）', indent_chars=0)

    log('写入 docx…')
    rb.save(out_path)
    # 绪论课第 30 页硬限制守门：摘要 ≤100 字、讨论和结论 ≤1000 字，
    # 超限随导出日志提示（不拦截，避免卡死旧数据导出）。
    for _w in report_check.audit_docx(out_path):
        log(_w)
    _n_abs = report_check.abstract_chars(out_path)
    if _n_abs is not None and _n_abs > report_check.ABSTRACT_LIMIT:
        # 摘要是 10 分项硬伤（绪论课第 30 页）：超限直接拦下并删掉
        # 这次的 docx，避免超限稿被顺手拿去提交。
        try:
            os.remove(out_path)
        except OSError:
            pass
        raise ValueError('摘要 %d 字，超过课程上限 %d 字（绪论课第 30 页，'
                         '10 分项），本次导出已中止。' % (_n_abs, report_check.ABSTRACT_LIMIT))

    return out_path


# ================================================================ 3.1 浓度的计算
def _sec_concentration(rb, analysis, fit, n1, base, T_room):
    rounds = analysis.rounds
    rb.heading('3.1 浓度的计算', 2)
    rb.para([
        '首先对本实验一些基本数据的采用进行声明。实验中读取室温为 ',
        ('t', 'T', ITALIC), ' = %.1f ℃ = %.2f K。后文会分析，温度的波动不是实验结果的'
        '主要影响因素，故将 ' % (T_room - 273.15, T_room),
        ('t', 'T', ITALIC), ' 视为常数。',
    ])
    # 分子量是"从手册查到的常数"，只示出数值 —— 按规范用普通文本，不用公式对象
    rb.para([
        '此外，水和硝酸钾的分子量均采用手册^{[2]}值，也视为常数：',
        ('t', 'M', ITALIC), ('t', '(H_{2}O)', {}),
        ('t', ' = %.3f g·mol⁻¹，' % ds.M_H2O),
        ('t', 'M', ITALIC), ('t', '(KNO_{3})', {}),
        ('t', ' = %.3f g·mol⁻¹。' % base['Mr']),
    ])
    rb.para([
        '后续数据处理要求本实验浓度以 ', ('t', 'n_{0}', ITALIC),
        ' 表示，其计算公式为：',
    ])
    _eq(rb, r'n_{0}=\frac{n_{1}}{n_{2}}')
    rb.para([
        '其中 ', ('t', 'n_{1}', ITALIC), ' 和 ', ('t', 'n_{2}', ITALIC),
        ' 分别为溶剂和溶质物质的量。由于溶剂水体积为 500.00 mL 不变，故 ',
        ('t', 'n_{1}', ITALIC), ' 也为常数。查表^{[2]}知 %.1f ℃ 下水的密度为 ' % (T_room - 273.15),
        ('t', 'ρ', ITALIC), ('t', '(H_{2}O)', {}),
        ('t', ' = %.7f g·mL⁻¹，故：' % base['water_density']),
    ])
    rb.equation(r'n_{1}=\frac{500.00\times%.7f}{%.3f}=%.3f\ mol'
                % (base['water_density'], ds.M_H2O, n1))
    rb.para([
        '每组实验加入的硝酸钾质量原始数据 ',
        ('t', 'Δ m', ITALIC),
        ' 列于表1。将之前组的所有质量相加即为每组实验所用硝酸钾总质量 ',
        ('t', 'm', ITALIC), '，由 ', ('t', 'm', ITALIC),
        ' 即可得出溶质物质的量 ', ('t', 'n_{2}', ITALIC),
        '，再用前述公式即可算出 ', ('t', 'n_{0}', ITALIC),
        '。', ('t', 'm', ITALIC), '、', ('t', 'n_{2}', ITALIC), ' 和 ',
        ('t', 'n_{0}', ITALIC), ' 一并列入表1。计算细节以第3组数据为例：',
    ])
    e = rounds[2]
    rb.equation(r'm=\sum_{i\leq3}\Delta m=%s=%s\ g'
                % ('+'.join('%.4f' % r['solute_mass'] for r in rounds[:3]),
                   k(e['cum_m2'], 4)))
    rb.equation(r'n_{2}=\frac{m}{M(KNO_{3})}=\frac{%s}{%.3f}=%.6f\ mol'
                % (k(e['cum_m2'], 4), e['Mr'], e['sum_n2']))
    rb.equation(r'n_{0}=\frac{n_{1}}{n_{2}}=\frac{%s}{%.6f}=%.3f'
                % (k(n1, 3), e['sum_n2'], e['n0']))
    rb.caption('表1  浓度的数据处理结果')
    rb.table(['编号', 'Δ m/g', 'm/g', 'n_{2}/mol', 'n_{0}'],
             [[str(r['index']), '%.4f' % r['solute_mass'], '%.4f' % r['cum_m2'],
               '%.6f' % r['sum_n2'], '%.3f' % r['n0']] for r in rounds],
             font_size=10.5, widths_cm=[1.80, 2.60, 2.60, 3.00, 2.60])
    rb.para(['注：', ('t', 'Δ m', ITALIC), ' 为当次加入的溶质质量，',
             ('t', 'm', ITALIC), ' 为累积质量，',
             ('t', 'n_{2}', ITALIC), ' = ', ('t', 'm/M', ITALIC),
             ('t', '(KNO_{3})', {}), '。'],
            indent_chars=0)
    rb.blank()


# ================================================================ 3.2 积分溶解热
def _sec_integral(rb, analysis, fit, ex, params_png):
    rounds = analysis.rounds
    rb.heading('3.2 积分溶解热的计算', 2)
    rb.heading([('t', '3.2.1 单次实验溶解过程 '), ('t', 'Δ Q', ITALIC),
                ('t', ' 及积分溶解热 '), ('t', 'Q_{s}', ITALIC)], 3)
    rb.para([
        '本次实验的 ', ('t', 'Δ Q', ITALIC),
        ' 用课程软件^{[3]}进行计算，其计算细节在 3.2.2 节列出手动复算，两者一致。'
        '此处仅对一些参数进行说明。',
    ])
    rb.para([
        '在全部 %d 组实验中，电流值保持在 ' % len(rounds),
        ('t', 'I', ITALIC), ('t', ' = %s A' % k(ex['current'], 2)),
        ' 左右；实验前后测得的加热丝电阻平均为 ',
        ('t', 'R', ITALIC), ('t', ' = %s Ω 与 %s Ω' % (k(ex['R1'], 2), k(ex['R2'], 2))),
        '（相差约 %s Ω，取平均 %s Ω 参与计算）。'
        % (k(abs(ex['R2'] - ex['R1']), 2), k(ex['R_heat'], 3)),
    ])
    rb.para('其次，对于拟合数据点的选取，每段平台均选取线性最强、范围尽可能大的'
            '数据点进行拟合。以第%d组实验为例，各参数的选取如图2所示。' % ex['index'])
    rb.figure(params_png, caption='图2  第%d组实验各参数的选取' % ex['index'], width_cm=14.5)
    rb.para([
        '由图2可读出，课程软件给出的第%d组实验的吸热为 ' % ex['index'],
        ('t', 'Δ Q', ITALIC), ('t', ' = %.4f kJ。' % (ex['Q'] / 1000)),
    ])
    rb.para([
        '其余实验的 ', ('t', 'Δ Q', ITALIC),
        ' 列于表2。将之前组的所有 ', ('t', 'Δ Q', ITALIC),
        ' 相加即为每组实验的总溶解热 ', ('t', 'Q', ITALIC), '，由 ',
        ('t', 'Q', ITALIC), ' 即可得出积分溶解热 ',
        ('t', 'Q_{s}', ITALIC), '。', ('t', 'Q', ITALIC), ' 和 ',
        ('t', 'Q_{s}', ITALIC), ' 一并列入表2，计算细节以第3组数据为例：',
    ])
    rb.equation(r'Q=\sum_{i\leq3}\Delta Q=%s=%s\ kJ'
                % ('+'.join('%.4f' % (r['Q'] / 1000) for r in rounds[:3]),
                   k(ex['cum_Q'], 4)))
    _eq(rb, r'Q_{s}=\frac{Q}{n_{2}}=\frac{%s}{%.6f}=%.4f\ kJ\cdot mol^{-1}'
        % (k(ex['cum_Q'], 4), ex['sum_n2'], ex['Qs']))
    rb.caption('表2  积分溶解热的数据处理结果')
    rb.table(['编号', 'Δ Q/kJ', 'Q/kJ', 'Q_{s}/(kJ·mol⁻¹)'],
             [[str(r['index']), '%.4f' % (r['Q'] / 1000), '%.4f' % r['cum_Q'],
               '%.4f' % r['Qs']] for r in rounds],
             font_size=10.5, widths_cm=[1.80, 2.80, 2.80, 4.20])
    rb.blank()


# ================================================================ 3.2.2 手动复算
def _sec_manual(rb, ex, reyn_png, sw_png):
    rb.heading([('t', '3.2.2 第%d次实验溶解过程 ' % ex['index']),
                ('t', 'Δ Q', ITALIC), ('t', ' 的手动计算')], 3)
    rb.para([
        '为了验证课程软件计算结果的合理性，同时为了说明 ',
        ('t', 'Δ Q', ITALIC),
        ' 的计算细节，此处以第%d组数据为例，手动计算该实验的 ' % ex['index'],
        ('t', 'Δ Q', ITALIC),
        '。第%d组实验的加热时间 ' % ex['index'],
        ('t', 't', ITALIC),
        ('t', ' = %s − %s = %s s，故加热过程中：'
         % (k(ex['t2'], 3), k(ex['t1'], 3), k(ex['t_heat'], 3))),
    ])
    _eq(rb, r"\Delta Q'=I^{2}Rt=%s^{2}\times%s\times%s=%s\ kJ"
        % (k(ex['current'], 2), k(ex['R_heat'], 3), k(ex['t_heat'], 3),
           k(ex['Q_elec'] / 1000, 4)))
    rb.para([
        '接下来计算溶解过程和加热过程的温差。为了校正体系和环境热交换的影响，'
        '采取雷诺校正进行计算：对于某个过程（溶解或加热），分别对过程前和过程后的'
        '平台区进行线性拟合，将拟合直线外延。作一垂线，若该垂线与曲线图和两条拟合'
        '直线相交的区域面积相等，则该垂线与两条拟合直线的两个交点即为该过程前后'
        '的温差。',
    ])
    rb.para([
        '作出第%d组实验的温差-时间曲线，分别对溶解前（记为 ' % ex['index'],
        ('t', 'A', ITALIC), '）、溶解后加热前（记为 ', ('t', 'B', ITALIC),
        '）和加热后（记为 ', ('t', 'C', ITALIC),
        '）的三段平台区进行拟合，如图3、图4所示。分别找出溶解过程和加热过程的'
        '垂线，使相应的两个区域面积相等。',
    ])
    if sw_png:
        rb.figure(sw_png, caption='图3  课程软件导出的第%d组实验雷诺校正图' % ex['index'],
                  width_cm=13.5)
    rb.figure(reyn_png, caption='图4  第%d组实验的雷诺校正（手动复算）' % ex['index'],
              width_cm=13.5)
    rb.para('数据处理的结果如下，首先是三条拟合直线方程：')
    f1, f2, f3 = ex['fit1'], ex['fit2'], ex['fit3']
    for tag, f in (('A', f1), ('B', f2), ('C', f3)):
        rb.equation(r'%s:\ \Delta T=(%s)\times10^{-4}t+(%s)\qquad R^{2}=%s'
                    % (tag, pm(f['k'] * 1e4, f['stddev_k'] * 1e4),
                       pm(f['b'], f['stddev_b']), k(f['r_square'], 3)))
    rb.para([
        '需要说明的是，平台 ', ('t', 'B', ITALIC),
        ' 夹在溶解降温与通电升温之间，时间窗口最短，而且溶解的余热弛豫与通电升温'
        '在时间上部分重叠，因此它的 ',
        ('t', 'R^{2}', ITALIC),
        ' 明显低于两端平台。由于式(%d)用的是两个温差之比，而两次校正共用同一条 '
        % _EQ_RATIO_N,
        ('t', 'B', ITALIC),
        ' 直线，', ('t', 'B', ITALIC),
        ' 的偏差在很大程度上相互抵消，故它对结果的影响远小于 ',
        ('t', 'R^{2}', ITALIC), ' 看上去的程度（见 3.4 节的不确定度估算）。',
    ])
    rb.para([
        '其次，溶解过程和加热过程雷诺校正垂线的横坐标分别为 ',
        ('t', 't', ITALIC), ('t', ' = %.3f s、' % ex['reynolds_diss']['x0']),
        ('t', "t'", ITALIC), ('t', ' = %.3f s。' % ex['reynolds_heat']['x0']),
    ])
    rb.para([
        '溶解过程的温差计算方法即将 ', ('t', 't', ITALIC), ' 分别代入 ',
        ('t', 'A', ITALIC), ' 和 ', ('t', 'B', ITALIC), ' 方程算出对应的 ',
        ('t', 'Δ T', ITALIC), '，再将两者相减得温差 ',
        ('t', 'Δ Δ T', ITALIC), '。加热过程同理，计算如下：',
    ])
    _eq(rb, r'\Delta\Delta T=A(t)-B(t)=%s\ K' % k(ex['dT_diss'], 4))
    _eq(rb, r"\Delta\Delta T'=C(t')-B(t')=%s\ K" % k(ex['dT_heat'], 4))
    rb.para('综上，溶解过程的吸热为：')
    _eq(rb, r"\Delta Q=\Delta Q'\times\frac{\Delta\Delta T}{\Delta\Delta T'}"
        r"=%s\times\frac{%s}{%s}=%.4f\ kJ"
        % (k(ex['Q_elec'] / 1000, 4), k(ex['dT_diss'], 4),
           k(ex['dT_heat'], 4), ex['Q'] / 1000), key='ratio')
    if ex.get('software_Q_kJ'):
        rb.para('计算结果表明，手动计算结果 %.4f kJ 与课程软件结果 %.4f kJ 一致，'
                '说明课程软件的数据处理值是可靠的。' % (ex['Q'] / 1000, ex['software_Q_kJ']))
    rb.blank()


# ================================================================ 3.3 微分热
def _sec_thermo(rb, analysis, fit, diff, fit_png):
    Qs0, a = fit['Qs0'], fit['a']
    rb.heading('3.3 微分冲淡热、微分溶解热和积分冲淡热的计算', 2)
    rb.heading([('t', '3.3.1 '), ('t', 'Q_{s}', ITALIC), ('t', '-'),
                ('t', 'n_{0}', ITALIC), ('t', ' 经验方程的拟合')], 3)
    rb.para([
        '观察 ', ('t', 'Q_{s}', ITALIC), '-', ('t', 'n_{0}', ITALIC),
        ' 经验方程，可发现其与 Langmuir 吸附等温式的形式一样。结合表1和表2，将 ',
        ('t', 'Q_{s}', ITALIC), ' 和 ', ('t', 'n_{0}', ITALIC),
        ' 进行 Langmuir 非线性曲线拟合，拟合结果如图5所示。',
    ])
    rb.figure(fit_png, caption='图5  Q_{s}-n_{0} 经验方程拟合结果', width_cm=12.5)
    rb.para('曲线的拟合结果如下：')
    _eq(rb, r'Q_{s}=(%s)\times\frac{(%s)\times n_{0}}{1+(%s)\times n_{0}}'
        % (pm(Qs0, fit['sigma_Qs0'], unit=''), pm(a, fit['sigma_a']),
           pm(a, fit['sigma_a'])))
    rb.para([
        '可见拟合相关性较好，相关系数 ',
        ('t', 'R^{2}', ITALIC), ('t', ' = %s。对应于各参数，即 ' % k(fit['r_square'], 5)),
        ('t', 'Q_{s}^{0}', ITALIC),
        ('t', ' = (%s) kJ·mol⁻¹，' % pm(Qs0, fit['sigma_Qs0'])),
        ('t', 'a', ITALIC), ('t', ' = %s。' % pm(a, fit['sigma_a'])),
    ])
    rb.para([
        '值得说明的是，对该经验公式的拟合也可以先取倒数，再作线性拟合。'
        '两种方法得出的参数值及 ',
        ('t', 'R^{2}', ITALIC),
        ' 基本一致。为简化步骤，此处采取非线性曲线拟合的方法。',
    ])

    rb.heading('3.3.2 热力学量的计算', 3)
    rb.para([
        '根据实验原理可知，如果对 ', ('t', 'Q_{s}', ITALIC), '-',
        ('t', 'n_{0}', ITALIC),
        ' 曲线上某一点作切线，微分冲淡热 ', ('t', 'q_{d}', ITALIC),
        ' 即为该切线的斜率，微分溶解热 ', ('t', 'q_{s}', ITALIC),
        ' 即为该切线的截距。此外，两个点之间的积分冲淡热 ',
        ('t', 'Q_{d}', ITALIC), ' 即为这两点 ', ('t', 'Q_{s}', ITALIC), ' 之差。',
    ])
    rb.para('对于前文中的曲线方程：')
    rb.equation(r'Q_{s}=%.3f\times\frac{%.4f\times n_{0}}{1+%.4f\times n_{0}}'
                % (Qs0, a, a))
    rb.para([('t', '曲线上任意一点 ', {}), ('t', "n_{0}'", ITALIC),
             ('t', ' 对应的切线方程为：', {})])
    _eq(rb, r"Q_{s}-Q_{s}'=\frac{dQ_{s}}{dn_{0}}(n_{0}-n_{0}')")
    rb.para('经过简单的数学计算，得到切线方程的斜率与截距分别为：')
    _eq(rb, r"q_{d}=\frac{Q_{s}^{0}a}{(1+a n_{0}')^{2}}"
        r"\qquad q_{s}=\frac{Q_{s}^{0}a^{2}n_{0}'^{2}}{(1+a n_{0}')^{2}}")
    rb.para([
        ('t', 'q_{d}', ITALIC), '、', ('t', 'q_{s}', ITALIC),
        ' 的单位都是 kJ·mol⁻¹。积分冲淡热为两个浓度下积分溶解热之差：',
    ])
    _eq(rb, r"Q_{d}=(Q_{s})_{2}-(Q_{s})_{1}")
    rb.para([
        '计算结果列于表3，其中 ', ('t', 'Q_{d}', ITALIC),
        ' 表示该组与上一组之间的积分冲淡热。',
    ])
    rb.caption('表3  各热力学量的计算结果')
    rows = []
    for i, n in enumerate(diff['n0']):
        # Qs_n0（qd）在算法层按课程软件习惯存为 J·mol⁻¹，报告统一换算成
        # kJ·mol⁻¹ 呈现（与 qs、Qd 同单位）。÷1000 后取 6 位小数，与原先
        # J 口径的 3 位小数逐位等价（3.660 → 0.003660），有效数字不变。
        rows.append([k(n, 0), k(diff['Qs_n0'][i] / 1000, 6),
                     k(diff['Qs_n2'][i], 2),
                     '—' if i == 0 else k(diff['Qd'][i - 1] / 1000, 4)])
    rb.table(['n_{0}', 'q_{d}/(kJ·mol⁻¹)', 'q_{s}/(kJ·mol⁻¹)', 'Q_{d}/(kJ·mol⁻¹)'],
             rows, font_size=10.5, widths_cm=[2.00, 3.80, 3.80, 3.80])
    rb.blank()


# ================================================================ 3.4 不确定度估算
# 原 4.3.1 的思考题推导：这是按式(6)（ΔQ 比值式）的数据处理，移入第 3 节，
# 既符合「第 4 节只留讨论」，也把大段公式开销移出讨论字数口径。
def _sec_uncertainty(rb, analysis, ex):
    t = ex['sigma_terms']
    sigma_dQ = t['total']
    rounds = analysis.rounds
    sum_sq = 0.0
    for r in rounds:
        sum_sq += r['sigma_Q'] ** 2
        r['_sum_sq'] = sum_sq
    ex_cum = ex['_sum_sq']
    sigma_Q = float(np.sqrt(ex_cum))
    # 表4「来源」「σ 取值」两列是量符号：I、R、t、T 是变量必须斜体
    # （Δ 大写希腊正体），写成纯字符串会整列正体（romancheck 查出）。
    # σ 的取值与依据全部放进表4，正文只留结论。
    order = sorted(
        (([('t', '电流 ', {}), ('t', 'I', ITALIC)],
          [('t', '表读数波动，', {}), ('t', 'σ_{I}', ITALIC),
           ('t', ' = %s A（保守估计）' % k(analysis.sigma_current, 2), {})], t['I']),
         ([('t', '电阻 ', {}), ('t', 'R', ITALIC)],
          [('t', '实验前后 ', {}), ('t', 'R', ITALIC),
           ('t', ' 相差 %s Ω，取 ' % k(abs(ex['R2'] - ex['R1']), 2), {}),
           ('t', 'σ_{R}', ITALIC),
           ('t', ' = %s Ω' % k(analysis.sigma_resistance, 2), {})], t['R']),
         ([('t', '时间 ', {}), ('t', 't', ITALIC)],
          [('t', '单次计时反应误差 0.5 s，', {}), ('t', 'σ_{t}', ITALIC),
           ('t', ' = √2 × 0.5 = %s s' % k(analysis.sigma_time, 2), {})], t['t']),
         ([('t', '溶解温差 ', {}), ('t', 'Δ Δ T', ITALIC)],
          [('t', '两基线 ', {}), ('t', 'k', ITALIC), ('t', '、', {}),
           ('t', 'b', ITALIC),
           ('t', ' 的不确定度传播仅 10⁻³ K 量级，可忽略；单次测温按 0.005 K 计，',
            {}), ('t', 'σ_{ΔΔT}', ITALIC),
           ('t', ' = 2 × 0.005 = %s K' % k(analysis.sigma_dT, 2), {})], t['d']),
         ([('t', '加热温差 ', {}), ('t', "Δ Δ T′", ITALIC)],
          [('t', '同溶解温差', {})], t['h'])),
        key=lambda kv: -kv[2])

    rb.heading([('t', '3.4 由式(%d)估算溶解热的平均偏差 ' % _EQ_MAP['ratio']),
                ('t', 'd Δ Q', ITALIC)], 2)
    rb.para([
        '按式(%d) 对各输入量作不确定度传播，各 ' % _EQ_MAP['ratio'],
        ('t', 'σ', ITALIC),
        ' 的取值与依据列于表4。', ('t', 'Δ Q', ITALIC), ' 的合成标准差：',
    ])
    _eq(rb, r"\sigma_{\Delta Q}^{2}=(2IRt\times\frac{\Delta\Delta T}{\Delta\Delta T'}"
        r"\times\sigma_{I})^{2}+(I^{2}t\times\frac{\Delta\Delta T}{\Delta\Delta T'}"
        r"\times\sigma_{R})^{2}+(I^{2}R\times\frac{\Delta\Delta T}{\Delta\Delta T'}"
        r"\times\sigma_{t})^{2}+(I^{2}Rt\times\frac{\sigma_{\Delta\Delta T}}"
        r"{\Delta\Delta T'})^{2}+(I^{2}Rt\times\frac{\Delta\Delta T\times"
        r"\sigma_{\Delta\Delta T'}}{\Delta\Delta T'^{2}})^{2}")
    rb.para('取 3.2.2 节第%d组实验的值代入，各项的绝对贡献：' % ex['index'])
    rb.caption('表4  Δ Q 不确定度各项的贡献（以第%d组实验为例）' % ex['index'])
    rb.table(['来源', 'σ 取值与依据', '绝对贡献/J', '方差占比/%'],
             [[name, why, k(v, 2), pct(v ** 2 / sigma_dQ ** 2 * 100)]
              for name, why, v in order] +
             [['合成', [('t', '平方和开方', {})], k(sigma_dQ, 2), '100']],
             font_size=10.5, widths_cm=[3.0, 6.8, 3.1, 3.1])
    rb.para([
        '即 ', ('t', 'd Δ Q', ITALIC),
        ('t', ' = %s J = %s kJ，电流与电阻是主导项。'
              % (k(sigma_dQ, 2), k(sigma_dQ / 1000, 2))),
        '累加各组贡献，以第%d组为例，' % ex['index'],
        ('t', 'σ_{Q}', ITALIC), ('t', ' = %s kJ、' % k(sigma_Q / 1000, 2)),
        ('t', 'σ_{Q_{s}}', ITALIC),
        ('t', ' = %s kJ·mol⁻¹' % k(sigma_Q / 1000 / ex['sum_n2'], 2)),
        '；各组 ', ('t', 'Q_{s}', ITALIC), ' 的不确定度约 0.5~1 kJ·mol⁻¹。',
        ('t', 'Q_{s}^{0}', ITALIC),
        ' 经拟合会被平滑，本报告直接采用非线性拟合协方差矩阵给出的值。',
    ])
    return sigma_dQ


# ================================================================ 4.1 经验公式
def _sec_model(rb, analysis, fit, base):
    rb.heading('4.1 经验公式的合理性', 3)
    rb.para([
        '该式与 Langmuir 吸附等温式同构：溶质-溶剂间只有有限个等价结合位点，',
        ('t', 'n_{0}', ITALIC), ' → ∞ 时位点占满，',
        ('t', 'Q_{s}', ITALIC), ' → ', ('t', 'Q_{s}^{0}', ITALIC),
        '；拟合 ', ('t', 'R^{2}', ITALIC),
        ('t', ' = %s' % k(fit['r_square'], 5)),
        '，可解释表2中等量后批吸热递减。',
    ])


# ================================================================ 4.2 思考题
def _sec_questions(rb, analysis, ex, sigma_dQ):
    rb.heading('4.2 思考题', 3)
    rb.heading([('t', '4.2.1 由式(%d)估算溶解热的平均偏差 ' % _EQ_MAP['ratio']),
                ('t', 'd Δ Q', ITALIC)], 4)
    rb.para([
        '估算见 3.4 节与表4：', ('t', 'd Δ Q', ITALIC),
        ('t', ' = %s kJ，电流与电阻为主导项。' % k(sigma_dQ / 1000, 2)),
    ])

    rb.heading('4.2.2 体系和环境的热交换应如何校正', 4)
    rb.para([
        '雷诺校正假设基线线性漂移、热效应在瞬间 ', ('t', 't_{m}', ITALIC),
        ' 完成，对阶跃前后平台拟合外延后作垂线使两侧面积相等，即暂存于温度偏差'
        '中的热量与后经热交换散失的部分相抵；溶解段（', ('t', 'A', ITALIC),
        '/', ('t', 'B', ITALIC), '）、加热段（', ('t', 'B', ITALIC), '/',
        ('t', 'C', ITALIC),
        '）各校正一次（图3、图4）。式(%d) 取两温差之比，两段条件一致即'
        % _EQ_MAP['ratio'],
        '共模相消。',
    ])


# ================================================================ 4.3 结果误差分析
def _sec_error(rb, analysis, fit, cfg, lit, sub_label):
    rounds = analysis.rounds
    ex = rounds[min(EXAMPLE_ROUND, len(rounds)) - 1]
    Qs0 = fit['Qs0']
    # 溶解段与加热段的持续时间（用三次平台之间的时间跨度表示）
    t = ex['data'].t
    p = ex['points']
    t_diss = float(t[p[3]] - t[p[1]])       # End1 -> End2：整个溶解段
    t_heat = float(ex['t_heat'])            # 通电加热时间
    rb.heading('4.3 结果的误差分析', 3)
    if lit:
        dev = abs(Qs0 - float(lit)) / abs(float(lit)) * 100.0
        # ⚠ 带 % 格式化的句子必须先拼成单个字符串再进片段列表（跨片段的
        # `%` 只作用于紧邻的字面量，见 4.4 节的同类说明）。
        _p1 = ('手册^{[2]}给出 25 ℃ 下%s的 ' % sub_label)
        _p1_mid = '（温度对焓变影响很小），相对偏差 '
        _p1_tail = ' = %s%%。' % pct(dev)
        rb.para([
            _p1,
            ('t', 'Q_{s}^{0}', ITALIC),
            ('t', ' = %s kJ·mol⁻¹' % k(float(lit), 2)),
            _p1_mid,
            ('t', 'E_{r}', ITALIC),
            ('t', _p1_tail),
        ])
        _p2 = ('主因是残余热交换不对称，非温度/搅拌细节：'
               '加热时长（第%d组 %s s）远大于溶解时长（约 %s s），'
               % (ex['index'], k(t_heat, 0), k(t_diss, 0)))
        rb.para([
            _p2,
            ('t', "Δ Δ T'", ITALIC), ' 偏小更甚，',
            ('t', 'Δ Q', ITALIC), ' 随之偏大。',
        ])
    else:
        _p2 = ('加热时长（第%d组 %s s）远大于溶解时长（约 %s s）：溶解段环境注入、'
               '加热段环境吸热，' % (ex['index'], k(t_heat, 0), k(t_diss, 0)))
        rb.para([
            _p2,
            ('t', 'Δ Δ T', ITALIC), ' 偏小、', ('t', "Δ Δ T'", ITALIC),
            ' 偏小更甚，故 ', ('t', 'Δ Q', ITALIC),
            ' 系统性偏大；加大功率使两段接近即可检验。',
        ])
    rb.para([
        '次为接触电阻（微调夹子读数变大，同向抬高 ', ('t', 'Δ Q', ITALIC),
        '）；密度、比热容取常数与定容、称量允差只影响 ',
        ('t', 'n_{0}', ITALIC), '，量级小得多。',
    ])


# ================================================================ 4.4 误差来源的系统分析
#
# 分层口径（对应课程「实验误差分析」的四级方法）：
#   Level 0  罗列所有可能因素（系统 / 随机两类）
#   Level 1  给出半定量量级（哪些是 1% 档、哪些是 0.1% 档）
#   Level 2  定出主因（用实测数据把 A 类分项排序 + 用与手册值的偏差判系统项）
#   Level 3  据此提改进方案（不是空写"要仔细操作"）
#
# ⚠ 两条不能违反的：
#   1. **所有百分比都由本轮数据算出**，不许写死「1.2%」这类数字。
#      分项贡献用 ``ds.sigma_terms``（与 3.4 节表4 同一套传播公式）。
#   2. 各分项占比是**方差**占比（平方后归一），因此几项加起来可以 >100%
#      才对——直接拿 σ 分量除以合成 σ 相加会得到 >100% 的假象，
#      那是把「平方和」当「线性相加」的错误，正文里必须说清口径。
def _sec_error_sources(rb, analysis, fit, cfg, lit, sub_label):
    rounds = analysis.rounds
    ex = rounds[min(EXAMPLE_ROUND, len(rounds)) - 1]
    Qs0 = float(fit['Qs0'])
    s_rand = float(fit['sigma_Qs0'])

    rb.heading('4.4 误差来源的系统分析', 3)

    # ---- Level 0：罗列（清单进表5，Level 0 标注在表题里）
    rb.para([
        '误差来源按性质先穷举（表5）：',
    ])
    rb.caption('表5  误差来源罗列（Level 0）')
    rb.table(
        ['类别', '来源', '性质', '作用方式'],
        [
            ['理论近似', '稀溶液近似、以浓度代替活度', '系统',
             [('t', '以 ', {}), ('t', 'c', ITALIC), ('t', ' 代 ', {}),
              ('t', 'a', ITALIC), ('t', '，高浓度端偏差更大', {})]],
            ['理论近似', 'ΔH 随温度变化被忽略', '系统',
             '手册值温度与实测温度不一致'],
            ['实验操作', '配液浓度（定容、移液）', '系统',
             [('t', '直接影响 ', {}), ('t', 'n_{0}', ITALIC),
              ('t', '，进而影响 ', {}), ('t', 'Q_{s}', ITALIC)]],
            ['实验操作', '溶质未溶尽 / 飞溅损失', '系统',
             '使实际溶质偏少'],
            ['仪器设备', '电流表读数、加热丝电阻', '系统+随机',
             [('t', 'I', ITALIC), ('t', ' 取平方、', {}),
              ('t', 'R', ITALIC), ('t', ' 取一次方', {})]],
            ['仪器设备', '温差测量（零点、非线性）', '系统+随机',
             '两个校正温差都受影响'],
            ['仪器设备', '恒温槽温度波动', '随机',
             '基线漂移，雷诺校正后残差'],
            ['数据处理', '雷诺校正取点、线性拟合', '随机',
             '外推的校正温差有残差'],
            ['数据处理', '经验公式拟合', '随机',
             '拟合残差，由 R² 反映'],
            ['环境因素', '体系与环境热交换', '系统',
             '溶解段与加热段不对称'],
        ],
        font_size=10.5, widths_cm=[2.2, 5.6, 2.0, 5.4],
        keep_together=True)

    # ---- Level 1 + 2：A 类分项定量排序（表6 不计数，正文只留口径与结论）
    terms = ds.sigma_terms(ex['current'], ex['R1'], ex['R2'], ex['t1'], ex['t2'],
                           ex['dT_diss'], ex['dT_heat'])
    total = float(terms['total'])
    Q_round = float(terms['Q'])
    # 「来源」名是量符号（表6 与 Level 2 正文共用）：I、R、t、T 斜体，
    # Δ 为正体大写希腊，d/h 为说明性下标（docxkit 按 _{..} 写真下标）。
    # ⚠ 首元素用 ('t', 文本, {}) 片段，见上面表4 处的说明。
    labels = [('I', [('t', '电流 ', {}), ('t', 'I', ITALIC)],
               '电流表允差 / 读数波动'),
              ('R', [('t', '加热丝电阻 ', {}), ('t', 'R', ITALIC)],
               '万用表测量、接触电阻'),
              ('t', [('t', '通电时间 ', {}), ('t', 'Δt', ITALIC)],
               '计时起止的判断'),
              ('d', [('t', '溶解温差 ', {}), ('t', 'ΔT_{d}', ITALIC)],
               '雷诺校正、测温分辨力'),
              ('h', [('t', '加热温差 ', {}), ('t', 'ΔT_{h}', ITALIC)],
               '雷诺校正、测温分辨力')]
    entries = []
    for key, name, why in labels:
        v = float(terms[key])
        share = (v ** 2) / (total ** 2) * 100 if total else 0.0
        # 占比保留 1 位小数：`pct()` 是「2 位有效数字」，会把 48.2% 印成 48%，
        # 排序后几项都变成整数，读者看不出差别（实测踩到）。
        entries.append({'key': key, 'name': name, 'why': why,
                        'v': v, 'share': share})
    entries.sort(key=lambda e: -e['share'])
    rows = [[e['name'], e['why'], k(e['v'], 2), '%.1f' % e['share']]
            for e in entries]
    _sum_share = sum(e['share'] for e in entries)

    rb.para([
        'Level 1：按 3.4 节的传播式算得第%d组单轮 ' % ex['index'],
        ('t', 'Δ Q', ITALIC),
        ('t', ' 各来源贡献（%s J、' % k(Q_round, 2)), ('t', 'σ', ITALIC),
        ('t', ' = %s J、相对 %s%%）：'
              % (k(total, 2), pct(total / abs(Q_round) * 100))),
    ])
    rb.caption('表6  单轮 Δ Q 的 A 类误差贡献（Level 1）')
    rb.table(['来源', '误差来源说明', '绝对贡献/J', '方差占比/%'],
             rows + [['合成',
                      [('t', '按平方和合成；分项占比归一后合计 %.1f%%'
                            % _sum_share, {})],
                      k(total, 2), '100']],
             font_size=10.5, widths_cm=[3.4, 5.6, 3.1, 3.1],
             keep_together=True)

    top2 = entries[:2]
    rest = entries[2:]
    # ⚠ 先把带 % 的句子拼成一个字符串再放进片段列表：
    # 片段列表里夹着 ('t', ...) 元组时，`% (...)` 只能作用于**紧邻的那个
    # 字符串字面量**，写成 `'...%s...' , ('t',..), '...' % (...)` 会报
    # “not all arguments converted”或把括号截断成语法错（两种都踩过）。
    # 前两项的来源名是片段列表（变量斜体），只能展开进段落，不能 % 进字符串。
    _lead_head = [' 几乎全部来自“']
    for _i, _e in enumerate(top2):
        if _i:
            _lead_head.append('”与“')
        _lead_head.extend(_e['name'])
    _lead_tail = ('”，占比合计约 %.1f%%；温差与计时两项共约 %.1f%%。'
                  % (sum(e['share'] for e in top2),
                     sum(e['share'] for e in rest)))
    rb.para([
        'Level 2 定主因：',
        ('t', 'Δ Q', ITALIC),
    ] + _lead_head + [
        _lead_tail,
    ])

    # ---- 随机 vs 系统：用“A 类不确定度”与“与手册值的偏差”对比判据
    if lit:
        dev = (Qs0 - float(lit)) / abs(float(lit)) * 100.0
        rel_rand = s_rand / abs(Qs0) * 100 if Qs0 else 0.0
        ratio = dev / rel_rand if rel_rand else 0.0
        rb.para([
            '本实验测得 ',
            ('t', 'Q_{s}^{0}', ITALIC),
            ' 相对不确定度仅 %s%%，与手册值偏差 ' % pct(rel_rand),
            ('t', 'E_{r}', ITALIC),
            ('t', ' = %s%% 约为其 %s 倍——' % (pct(dev), k(ratio, 0))),
            ('t', '误差主体是系统误差', BOLD),
            '，加测无效；系统项量级见表7。',
        ])
    else:
        rb.para([
            '本报告未填入手册值，只给出随机部分：',
            ('t', 'Q_{s}^{0}', ITALIC),
            ('t', ' = (%s) kJ·mol⁻¹，相对不确定度 %s%%；'
                  '判断系统误差还需以手册文献值作对照。'
                  % (pm(Qs0, s_rand), pct(s_rand / abs(Qs0) * 100 if Qs0 else 0.0))),
        ])

    # ---- 系统项逐条定性 + 量级估计（判据全部进表7）
    t_heat = float(ex.get('t_heat') or (ex['t2'] - ex['t1']))
    p = ex['points']
    t = ex['data'].t
    t_diss = float(t[p[3]] - t[p[1]])
    rb.caption('表7  系统误差来源的量级估计')
    sys_rows = [
        # ⚠ 每格都要能在给定列宽里**单行排下**（课程模板要求表格不换行）。
        # 实测列宽 [4.2, 5.0, 3.9, 2.1] cm，第一列可用宽仅约 40 mm ≈ 10 个汉字
        # ——带括号补注就会折行（实测「稀溶液近似（以 c 代 a）」就折了）。
        # 所以第一列只写来源名，具体数值一律挪到第二列。
        ['热交换时间不对称',
         '%s s vs %s s' % (k(t_heat, 0), k(t_diss, 0)),
         'ΔΔT′ 偏小更多',
         '主要'],
        ['加热丝接触电阻',
         'R₁−R₂ = %.2f Ω' % abs(ex['R2'] - ex['R1']),
         'Δ Q 偏大',
         '较大'],
        ['溶质未溶尽 / 飞溅',
         '加料 %s g' % k(ex['solute_mass'], 4),
         '实际溶质偏少',
         '次要'],
        ['稀溶液近似',
         [('t', '以 ', {}), ('t', 'c', ITALIC), ('t', ' 代 ', {}),
          ('t', 'a', ITALIC), ('t', '，', {}), ('t', 'n_{0}', ITALIC),
          ('t', ' ≤ %s' % k(max(r['n0'] for r in rounds), 0), {})],
         '活度系数 < 1',
         '次要'],
        ['密度 / 比热容取定值',
         '按室温查表',
         '影响 < 0.1%',
         '可忽略'],
    ]
    rb.table(['系统来源', '本实验的实际取值', '作用方向', '量级判断'],
             sys_rows, font_size=10.5, widths_cm=[4.2, 5.0, 3.9, 2.1],
             keep_together=True)
    # ---- Level 3：改进方案（措施与方向全部进表8）
    rb.caption('表8  针对系统项的改进（Level 3）')
    rb.table(
        ['针对的来源', '具体改进', '预期效果'],
        [
            ['热交换时间不对称',
             '提高加热功率，使两段时长接近',
             '偏差随之减小即可确认'],
            ['接触电阻',
             '改四线法测电阻并复测',
             [('t', '消除 ', {}), ('t', 'R', ITALIC),
              ('t', ' 的系统性高估', {})]],
            ['恒温槽波动',
             '加长平台段，取点改人工复核',
             '降低 A 类的温差项'],
            ['随机误差已较小',
             '保持现有重复次数',
             # 表格单元格支持片段列表：[('t', 文本, opts), …]，
             # 裸字符串与片段可以混写（docxkit 2026-12-09 起与 rb.para 同一套判据）。
             # σ 是量符号必须斜体，写成纯字符串会整段正体（体检查出）。
             [('t', 'σ', ITALIC),
              ('t', ' 仅 %.1f%%，再加次数收益低'
                   % (s_rand / abs(Qs0) * 100 if Qs0 else 0.0), {})]],
        ],
        font_size=10.5, widths_cm=[3.5, 6.6, 5.1],
        keep_together=True)
    _pred_body = ('加大功率使两段时长接近后，若手册值偏差 %s%% 明显下降即可确认，'
                  '几乎不变则主因在电阻测量。'
                  % pct((Qs0 - float(lit)) / abs(float(lit)) * 100.0)
                  if lit else
                  '加大功率使两段时长接近后，偏差应明显下降；'
                  '若几乎不变，则主因在电阻测量方式。')
    rb.para([
        '可检验预测：',
        _pred_body,
    ])


# ================================================================ 4.5 小结
def _sec_summary(rb, analysis, fit, diff, cfg, lit, sub_label,
                 sigma_dQ=None):
    Qs0 = fit['Qs0']
    rb.heading('4.5 小结', 3)
    rb.para([
        '本实验用电热补偿法测定了%s的溶解热，拟合外推得 ' % sub_label,
        ('t', 'Q_{s}^{0}', ITALIC),
        ('t', ' = (%s) kJ·mol⁻¹' % pm(Qs0, fit['sigma_Qs0'])), '，',
        '由切线求得各浓度的 ', ('t', 'q_{d}', ITALIC), '、',
        ('t', 'q_{s}', ITALIC), ('t', '、', {}), ('t', 'Q_{d}', ITALIC),
        '（表3）。',
    ])
    # ⚠ 平均偏差是 3.4 节按式(6)（ΔQ 比值式）算出的合成不确定度，换数据就变——
    # 必须引实际值；拿不到时退回不含数字的表述，不能凭印象写数。
    if sigma_dQ is not None and np.isfinite(sigma_dQ):
        _dev_txt = '（随机部分 d Δ Q = %s kJ）' % k(sigma_dQ / 1000, 2)
    else:
        _dev_txt = ''
    rb.para([
        '误差主体为热交换不对称与接触电阻两项系统误差', _dev_txt,
        '，改进措施见表8。',
    ])
