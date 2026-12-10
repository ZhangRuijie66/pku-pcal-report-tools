# -*- coding: utf-8 -*-
"""生成《溶液表面吸附的测定》实验报告 .docx（完整版 / 简写版两档）。

版本开关 cfg['report_version']（界面「报告封面」卡里的下拉，归一化见
adsorption.report_version_of）。绪论课第 39 页 pairing：本实验默认交
**简写版**（与化学动力学完整版配对），简写版讨论部分不要求写、该部分
成绩按满分计；要交完整版时在界面切到「完整版」。

    封面
    摘要 / 关键词
    1 引言（预留预习图片位置）
    2 实验部分
    3 数据与结果
      3.1 最大气泡压力法
      3.2 吊片法
      3.3 两种方法的比较
    4 结果与结论（简写版，默认）
      4.1 实验结果（末段附一段简短讨论）/ 4.2 实验结论
    4 结果与讨论（完整版）
      4.1 实验结果 / 4.2 实验讨论 / 4.3 实验结论
    参考文献

两版小节编号均连续，表号图号不受版本影响。
"""
from __future__ import annotations

import decimal
import math
import os

import numpy as np
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm

from . import plotting
from .adsorption import gamma_water_default
from .docxkit import ReportBuilder
from . import report_check
from .sigfig import k, pm, pct, sci, sci_pm

ITALIC = {'italic': True}
TITLE = '溶液表面吸附的测定'
INTRO_BLANK_LINES = 26
SIG_DIGITS = 2

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, 'assets')
INTRO_IMG = os.path.join(ASSETS, '引言图.jpg')


# ---------------------------------------------------------------- 数字格式


_CN_NUM = {1: '一', 2: '两', 3: '三', 4: '四', 5: '五',
           6: '六', 7: '七', 8: '八', 9: '九', 10: '十'}


def cn_num(n):
    """平行次数写进正文用（3 → "三"）。"""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return '三'
    return _CN_NUM.get(n, str(n))


def _n_reads(n):
    """句子里的"几次读数"：1 → 单次，其余 → 两次/三次。"""
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 3
    return '单次' if n == 1 else '%s次' % cn_num(n)


def _zero_same(z):
    """零点两侧各次读数是否完全相同——决定"由于读数相同"那句能不能写。"""
    for side in ('left', 'right'):
        obj = z.get(side) if isinstance(z, dict) else None
        raw = (obj or {}).get('values')
        if raw is None:                       # numpy 数组不能用 or 判真假
            continue
        vals = [float(v) for v in list(raw)]
        if len(vals) > 1 and any(abs(v - vals[0]) > 1e-9 for v in vals):
            return False
    return True


















# sci / sci_pm 已统一到 pcal/sigfig.py（canonical = _core/sigfig.py），
# 不要在本文件里再各写一份：历史上 6 个模块的本地副本对 None/NaN/inf
# 分化出 6 种行为（有的抛 TypeError/ValueError/OverflowError、有的把
# 破折号塞进科学记数法印成 (—)×10^{-5}），审计 B P1-3。
def _rel(row):
    rel = row.get('rel')
    if rel is None or not np.isfinite(rel):
        return '—'
    return ('+' if rel >= 0 else '') + pct(rel) + '%'


def _c(c):
    return '%.4g' % float(c)


def _axis_label(axis):
    # 不换行空格：避免 “lg” 和 “c” 被分到两行
    return 'lg\u00a0c' if axis == 'lg' else 'ln\u00a0c'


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
    b = analysis['bubble']
    p = analysis['plate']
    axis = analysis['axis']

    # 报告版本（绪论课第 39 页 pairing：本实验默认简写版、动力学完整版）。
    # cfg 是导出的直接入参、优先采信；analysis 里的那份兜住旧调用只传
    # 其中一个的路径（与磁化率 report.py 同款双保险）。缺键/乱填一律按
    # 简写版，只有显式 'full' 才出完整版。
    lite = str((cfg or {}).get('report_version')
               or analysis.get('report_version') or 'lite') != 'full'

    # ⚠ 溶质名一律从配置取，不再写死「正丁醇」（2026-11-27 体检）。
    # 该实验按讲义是正丁醇，但换成其它醇/表面活性剂时，表题、摘要、
    # 讨论里十几处「正丁醇」都会变成错的。挂到 analysis 上供各小节读取，
    # 避免把 cfg 一层层往下传（这些辅助函数都只收 analysis）。
    _solute = str(cfg.get('solute_name') or '').strip() or '正丁醇'
    # 起个短名，正文里各处直接引用
    _so = _solute
    analysis['solute_name'] = _solute
    # 各小节函数只收 analysis / m（m 是 analysis 的子字典），
    # 所以把溶质名也放进两个子字典，省得改每个函数的签名。
    analysis['bubble']['solute_name'] = _solute
    analysis['plate']['solute_name'] = _solute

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
        log('⚠ 封面缺字段：%s（请在界面左侧「报告封面」里填上）' % '、'.join(missing))
    rb.set_cover(cover, title_size=22.0)
    rb.set_header_title(TITLE)

    os.makedirs(plots_dir, exist_ok=True)

    # ---- 出图
    log('绘制插图…')
    import matplotlib.pyplot as plt

    def save(fig, name):
        path = os.path.join(plots_dir, name)
        fig.savefig(path, dpi=plotting.DPI)
        plt.close(fig)
        return path

    png_bubble_curve = save(plotting.make_curve_figure(b), 'gamma_bubble.png')
    png_bubble_fit = save(plotting.make_fit_figure(b), 'fit_bubble.png')
    png_plate_curve = save(plotting.make_curve_figure(p), 'gamma_plate.png')
    png_plate_fit = save(plotting.make_fit_figure(p), 'fit_plate.png')
    png_qc = save(plotting.make_qc_figure(analysis), 'qc_compare.png')

    # ================================================================ 摘要
    log('撰写摘要…')
    # 绪论课第 30 页：摘要限 100 字，按 ≤95 字口径写——方法一句、
    # 主要结果 ± 误差一个（只报数据实际可得的 Γ∞，两法都有时取气泡法）、
    # 结论一句；数据缺失的一侧不断言结果。
    has_b = np.isfinite(b['gamma_inf'])
    has_p = np.isfinite(p['gamma_inf'])
    comp = analysis.get('comparison') or {}
    abs_segs = [
        {'text': '摘要 ', 'bold': True, 'cjk': '黑体'},
        '用最大气泡压力法和吊片法测定了不同浓度' + _so +
        '水溶液的表面张力，由 ',
        ('t', 'γ', ITALIC), '–', ('t', _axis_label(axis), ITALIC),
        ' 线性区斜率求 ', ('t', 'Γ_{∞}', ITALIC), ' 与分子面积 ',
        ('t', 'q', ITALIC), '。',
    ]
    if has_b or has_p:
        src, src_name = (b, '气泡法') if has_b else (p, '吊片法')
        abs_segs += [
            src_name, ('t', 'Γ_{∞}', ITALIC), ' = ',
            sci_pm(src['gamma_inf'], src['sigma_gamma_inf']), ' mol·m^{-2}',
        ]
        if comp:
            abs_segs += ['，两法结果存在系统偏差。']
        elif has_b and has_p:
            abs_segs += ['，两法结果有待核对。']
        else:
            abs_segs += ['。结果待另一方法的数据补充。']
    else:
        abs_segs += [
            '本次录入数据在高浓度线性区选点不足，', ('t', 'Γ_{∞}', ITALIC),
            ' 与 ', ('t', 'q', ITALIC), ' 待补录数据后求出。',
        ]
    rb.para(abs_segs)
    rb.para([{'text': '关键词 ', 'bold': True},
             '表面张力；饱和吸附量；最大气泡压力法；吊片法；Gibbs 吸附等温式'])
    rb.blank()

    # ================================================================ 1 引言
    rb.heading('1 引言', page_break_before=True)
    rb.para('该实验的实验目的、实验原理及实验方法如图1所示。')
    _intro_ph = False
    if os.path.exists(INTRO_IMG):
        rb.figure(INTRO_IMG, caption='图1  实验目的、原理及方法', width_cm=11.0)
    else:
        for _ in range(INTRO_BLANK_LINES):
            rb.blank()
        rb.caption('图1  实验目的、原理及方法')
        _intro_ph = True

    # ================================================================ 2 实验部分
    rb.heading('2 实验部分^{[1]}', page_break_before=True)
    rb.heading('2.1 仪器和试剂', 2)
    rb.heading('2.1.1 仪器', 3)
    rb.para('最大气泡压力法表面张力测定装置（试管、毛细管、调节活塞、安全阀、双联球、'
            '压力计、缓冲瓶），QBZY-2 型表面张力仪，超级恒温槽，酒精灯，'
            '镊子，样品皿，去离子水。')
    rb.heading('2.1.2 试剂', 3)
    concs = sorted({float(it['c']) for it in b['rows']} |
                   {float(it['c']) for it in p['rows']})
    conc_txt = '、'.join(_c(c) for c in concs)
    rb.para([
        '%s（AR）水溶液，浓度约为 ' % analysis.get('solute_name', '正丁醇'), conc_txt,
        ' mol·dm^{-3}；实验用去离子水。最大气泡压力法的测量温度为 ',
        '%.2f ℃，吊片法的测量温度为 %.1f ℃。'
        % (b['temperature'], p['temperature']),
    ])

    rb.heading('2.2 实验内容', 2)
    b_n = int(b.get('repeat_n', 3) or 3)
    p_n = int(p.get('repeat_n', 3) or 3)
    zero_step = ('只读取一次' if b_n == 1
                 else '重复%s次取平均' % cn_num(b_n))
    plate_step = ('每个样品测量一次' if p_n == 1
                  else '每个样品平行测量%s次' % cn_num(p_n))
    # ⚠ 这段有两个 % 参数（物种名 + zero_step）。`%` 只能作用于紧邻的
    # 一个字符串字面量，所以先把参数都内联到一个字符串再传，否则会
    # 出现「invalid syntax: perhaps you forgot a comma」（踩过一次）。
    _step_txt = ('最大气泡压力法：调节恒温槽至设定温度，将约 2 mL 待测液装入试管，'
                 '使毛细管尖端与液面刚好接触。读取压力计零点位置，%s。'
                 '用双联球给缓冲瓶加压，调节活塞使气泡从产生到爆裂的时间大于 8 s；'
                 '气泡逸出毛细管尖端时压力计水柱差突然下降，记录下降前左右两侧水柱位置，'
                 '重复 2~3 次。用同样方法依次测定纯水和各浓度%s溶液的液柱高度差，'
                 '每次测量前用新溶液润洗毛细管内壁和试管 2~3 次。'
                 % (zero_step, _so))
    rb.para(_step_txt)
    rb.para('吊片法：接通表面张力仪电源，挂上吊钩，预热稳定 30 min。'
            '用镊子夹取白金板，用去离子水冲洗，再用酒精灯灼烧 20~30 s 至变红，'
            '冷却后挂在吊钩上。用待测液润洗样品皿后加入待测液，置于升降样品台上；'
            '按去皮键清零，关上玻璃门，按手动/自动键切换至自动状态，'
            '按向上键开始自动测定，待读数稳定后记录表面张力。%s，'
            '更换样品前重新清洗并灼烧白金板。' % plate_step)
    rb.para('两种方法均由全组同学共同完成，每人负责部分浓度的测量，最后共享数据；'
            '本报告对全部浓度统一处理。')

    # ================================================================ 3 数据与结果
    rb.heading('3 数据与结果')
    log('写最大气泡压力法…')
    _sec_bubble(rb, b, axis, png_bubble_curve, png_bubble_fit)
    log('写吊片法…')
    _sec_plate(rb, p, axis, png_plate_curve, png_plate_fit)
    log('写方法比较…')
    _sec_compare(rb, analysis, png_qc, lite)

    # ================================================================ 4 结果与结论/讨论
    # 简写版（默认，绪论课第 39 页 pairing）：不单列「实验讨论」小节，
    # 讨论压成 4.1 实验结果末尾一段，小节编号仍连续（4.1 → 4.2 结论），
    # 表号图号不受版本影响；完整版保留 4.1/4.2/4.3 结构。
    rb.heading('4 结果与结论' if lite else '4 结果与讨论')
    _sec_results(rb, analysis, lite)
    if not lite:
        _sec_discussion(rb, analysis)
    _sec_conclusion(rb, analysis, lite)

    # ================================================================ 参考文献
    rb.heading('参考文献')
    rb.para('[1] 北京大学化学学院物理化学实验教学组. 物理化学实验（2026年秋季试用）[M]. '
            '北京：北京大学化学与分子工程学院, 2026.', indent_chars=0)
    rb.para('[2] Haynes W M. CRC Handbook of Chemistry and Physics[M]. 97th ed. '
            'Boca Raton, FL: CRC Press, 2016: 6-5.', indent_chars=0)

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

    if _intro_ph:
        log('图1 为预留框（贴图预览），正式提交前请贴入预习报告照片（或把照片放到 assets/引言图.jpg）')
    return out_path


# ---------------------------------------------------------------- 表头/小工具
def _zero_table(rb, m):
    z = m['zero']
    rows = []
    for i in range(max(z['left']['n'], z['right']['n'])):
        lv = z['left']['values'][i] if i < z['left']['values'].size else float('nan')
        rv = z['right']['values'][i] if i < z['right']['values'].size else float('nan')
        rows.append([str(i + 1), k(lv, 2), k(rv, 2), k(rv - lv, 2)])
    rows.append(['平均', pm(z['left']['mean'], z['left']['sigma']),
                 pm(z['right']['mean'], z['right']['sigma']),
                 pm(z['dh'], z['sigma_dh'])])
    rb.caption('表1  压力计零点液柱高度')
    rb.table(['组别', 'h_{left} / cm', 'h_{right} / cm', 'Δh_{0} / cm'], rows,
             widths_cm=[2.2, 3.5, 3.5, 3.5], keep_together=True)


def _water_table(rb, m):
    w = m['water']
    rows = []
    for i in range(max(w['left']['n'], w['right']['n'])):
        lv = w['left']['values'][i] if i < w['left']['values'].size else float('nan')
        rv = w['right']['values'][i] if i < w['right']['values'].size else float('nan')
        rows.append([str(i + 1), k(lv, 2), k(rv, 2), k(rv - lv, 2)])
    rows.append(['平均', pm(w['left']['mean'], w['left']['sigma']),
                 pm(w['right']['mean'], w['right']['sigma']),
                 pm(w['dh'], w['sigma_dh'])])
    rb.caption('表2  纯水液柱高度')
    rb.table(['组别', 'h_{left} / cm', 'h_{right} / cm', 'Δh_{w} / cm'], rows,
             widths_cm=[2.2, 3.5, 3.5, 3.5], keep_together=True)


def _bubble_raw_table(rb, m):
    rows = []
    for it in m['rows']:
        rows.append([_c(it['c']),
                     pm(it['left']['mean'], it['left']['sigma']),
                     pm(it['right']['mean'], it['right']['sigma']),
                     pm(it['dh'], it['sigma_dh'])])
    rb.caption('表3  不同浓度%s溶液的液柱高度' % m.get('solute_name', '正丁醇'))
    rb.table(['c / (mol·dm^{-3})', 'h_{left} / cm', 'h_{right} / cm', 'Δh / cm'],
             rows, widths_cm=[3.2, 3.5, 3.5, 3.5], keep_together=False)


def _gamma_table(rb, m, axis):
    rows = []
    for it in m['rows']:
        x = math.log10(it['c']) if axis == 'lg' else math.log(it['c'])
        rows.append([_c(it['c']), k(x, 4),
                     pm(it['gamma'], it['sigma_gamma'])])
    rb.caption('表4  不同浓度%s溶液的表面张力' % m.get('solute_name', '正丁醇'))
    rb.table(['c / (mol·dm^{-3})', _axis_label(axis),
              'γ / (mN·m^{-1})'], rows,
             widths_cm=[3.4, 3.4, 4.4], keep_together=False)


def _qc_table(rb, m, axis, no):
    rows = []
    for it in m['qc_rows']:
        x = math.log10(it['c']) if axis == 'lg' else math.log(it['c'])
        rows.append([_c(it['c']), k(x, 4), pm(it['qc'], it['sigma']), _rel(it)])
    rb.caption('表%d  线性区各溶液经浓度修正的分子面积' % no)
    rb.table(['c / (mol·dm^{-3})', _axis_label(axis),
              'q_{c} / nm^{2}', '相对偏差'], rows,
             widths_cm=[3.3, 3.3, 4.2, 3.0], keep_together=True)


def _unfit_split(m):
    """把未参与拟合的点分成「线性区外」和「线性区内离群」两类。"""
    fit_c = [r['c'] for r in m['fit_rows']]
    if not fit_c:
        return [], []
    lo, hi = min(fit_c), max(fit_c)
    outside, inside = [], []
    for r in m['rows']:
        if r['fit'] or r['c'] <= 0:
            continue
        (inside if lo <= r['c'] <= hi else outside).append(r['c'])
    return outside, inside


def _plate_raw_table(rb, m):
    rows = []
    w = m['water']
    has_water = w['n'] > 0 and np.isfinite(w['mean'])
    if has_water:
        wvals = list(w['values'])
        while len(wvals) < 3:
            wvals.append(float('nan'))
        rows.append(['0（水）'] +
                    [k(v, 2) if np.isfinite(v) else '—' for v in wvals[:3]] +
                    [pm(w['mean'], w['sigma'])])
    for it in m['rows']:
        vals = list(it['stats']['values'])
        while len(vals) < 3:
            vals.append(float('nan'))
        rows.append([_c(it['c'])] +
                    [k(v, 2) if np.isfinite(v) else '—' for v in vals[:3]] +
                    [pm(it['gamma'], it['sigma_gamma'])])
    rb.caption('表6  吊片法测得的%s表面张力'
               % ((('纯水与不同浓度%s溶液的' % m.get('solute_name', '正丁醇'))
                   if has_water else
                   ('不同浓度%s溶液的' % m.get('solute_name', '正丁醇')))))
    rb.table(['c / (mol·dm^{-3})', 'γ_{1} / (mN·m^{-1})',
              'γ_{2} / (mN·m^{-1})', 'γ_{3} / (mN·m^{-1})',
              '平均 γ / (mN·m^{-1})'], rows,
             widths_cm=[3.0, 3.0, 3.0, 3.0, 3.6], keep_together=False)


def _fit_equation(rb, m, axis):
    fit = m['fit']
    fn = r'\lg' if axis == 'lg' else r'\ln'
    rb.para('线性拟合结果为：', keep_next=True)
    rb.equation(r'\gamma=(%s\pm%s)%s c+(%s\pm%s)'
                % (k(fit['slope'] * 1e3, 4), k(fit['sigma_slope'] * 1e3, 4),
                   fn, k(fit['intercept'] * 1e3, 4),
                   k(fit['sigma_intercept'] * 1e3, 4)))
    rb.para([
        '其中 ', ('t', 'γ', ITALIC), ' 的单位为 mN·m^{-1}，',
        ('t', 'c', ITALIC), ' 的单位为 mol·dm^{-3}，线性相关系数 ',
        ('t', 'R^{2}', ITALIC), ' = %s。' % k(fit['r2'], 4),
    ])


def _gamma_inf_text(rb, m, axis):
    fit = m['fit']
    fn = r'\lg' if axis == 'lg' else r'\ln'
    factor = '2.303RT' if axis == 'lg' else 'RT'
    rb.para([
        '由 Gibbs 吸附公式，饱和吸附量为：',
    ], keep_next=True)
    rb.equation(r'\Gamma_{\infty}=-\frac{1}{%s}\frac{\mathrm{d}\gamma}'
                r'{\mathrm{d}%s c}=-\frac{1}{%s}\times(%s)'
                % (factor, fn, factor, k(fit['slope'], 5)))
    rb.para([
        '其中 ', ('t', 'R', ITALIC), ' = 8.314 J·mol^{-1}·K^{-1}，',
        ('t', 'T', ITALIC), ' = %.2f K。代入得 '
        % (m['temperature'] + 273.15),
        ('t', 'Γ_{∞}', ITALIC), ' = ',
        sci_pm(m['gamma_inf'], m['sigma_gamma_inf']), ' mol·m^{-2}。',
    ])


def _q_text(rb, m):
    rb.para([
        '每个分子在表面上所占的面积为：',
    ], keep_next=True)
    rb.equation(r'q=\frac{1}{\Gamma_{\infty}N_{A}}'
                r'=\frac{1}{%.4f\times10^{-6}\times6.022\times10^{23}}'
                r'=%.4f\times10^{-19}\ \mathrm{m}^{2}'
                r'=%.4f\ \mathrm{nm}^{2}'
                % (m['gamma_inf'] * 1e6, m['q'] * 10.0, m['q']))
    rb.para([
        '其不确定度由 ', ('t', 'Γ_{∞}', ITALIC),
        ' 的不确定度传播得到，', ('t', 'q', ITALIC), ' = ',
        pm(m['q'], m['sigma_q']), ' nm^{2}。',
        '对于较浓的溶液，表面上原有的溶质分子不能忽略，需作浓度修正：',
    ], keep_next=True)
    rb.equation(r'q_{c}=\frac{10^{18}}{\Gamma_{\infty}N_{A}'
                r'+100(cN_{A})^{2/3}}')
    rb.para([
        '式中 ', ('t', 'c', ITALIC), ' 以 mol·dm^{-3} 计，',
        ('t', 'q_{c}', ITALIC), ' 以 nm^{2} 计。线性区各浓度的 ',
        ('t', 'q_{c}', ITALIC), ' 见表5、表7；相对偏差以无修正的 ',
        ('t', 'q', ITALIC), ' 为基准。',
    ])


# ---------------------------------------------------------------- 3.1 气泡法
def _sec_bubble(rb, m, axis, png_curve, png_fit):
    rb.heading('3.1 最大气泡压力法', 2)
    rb.heading('3.1.1 原始数据记录', 3)
    hi = m.get('height') or {}
    n = m.get('repeat_n', 3)
    mode = hi.get('mode') or 'both'
    side_lr = (mode in ('left', 'right')) and bool(hi.get('sum'))
    if side_lr:
        read_side = '左' if mode == 'left' else '右'
        calc_side = '右' if mode == 'left' else '左'
        sub_read = 'left' if mode == 'left' else 'right'
        sub_calc = 'right' if mode == 'left' else 'left'
        rb.para([
            '最大气泡压力法的全部数据均在 %.2f ℃ 下测得。压差计两臂等截面、'
            '管内液体总量恒定，两臂液面高度之和为常数 ' % m['temperature'],
            ('t', 'S', ITALIC), ' = %.2f cm，故实验时只读取%s侧液柱 ' % (hi['sum'], read_side),
            ('t', 'h_{%s}' % sub_read, ITALIC), '，%s侧按 ' % calc_side,
            ('t', 'h_{%s} = S - h_{%s}' % (sub_calc, sub_read), ITALIC),
            ' 换算，表1~表3 中该侧数据均为换算值。加压前先读取压力计零点，'
            '%s读数的两侧液柱如表1所示；零点差 ' % _n_reads(n),
            ('t', 'Δh_{0}', ITALIC),
            ' 的不确定度来自读数误差与 ',
            ('t', 'S', ITALIC), ' 的定值误差。',
        ])
    else:
        same = _zero_same(m['zero'])
        if n == 1:
            tail = ' 如表1所示。零点只测量一次，零点差 '
            tail2 = ' 的不确定度只来自仪器读数误差。'
        elif same:
            tail = ' 如表1所示。由于%s次读数相同，零点差 ' % cn_num(n)
            tail2 = ' 的不确定度只来自仪器读数误差。'
        else:
            tail = ' 如表1所示。零点差 '
            tail2 = ' 由 %s次读数的标准误差与仪器读数误差合成。' % cn_num(n)
        rb.para([
            '最大气泡压力法的全部数据均在 %.2f ℃ 下测得。加压前先读取压力计零点，'
            '%s读数的左侧液柱 ' % (m['temperature'], _n_reads(n)),
            ('t', 'h_{left}', ITALIC),
            ' 和右侧液柱 ', ('t', 'h_{right}', ITALIC),
            tail,
            ('t', 'Δh_{0}', ITALIC), tail2,
        ])
        if hi.get('fallback') and hi.get('filled'):
            rb.para([
                '表1~表3 中另有 %d 个液柱读数只记录了一侧，另一侧按两臂液面高度之和 '
                % hi['filled'],
                ('t', 'S', ITALIC), ' = %.2f cm 换算补全（' % hi['sum'],
                ('t', 'h_{other} = S - h', ITALIC), '）。',
            ])
    _zero_table(rb, m)
    if n == 1:
        rb.para([
            '取仪器读数的不确定度 ', ('t', 'σ_{h}', ITALIC),
            ' = %.2f cm。只测量一次时平均值即该次读数，' % m['sigma_read'],
            ('t', 'σ_{s}', ITALIC), ' = 0，合成式退化为 ',
            ('t', 'σ_{h} = σ_{h,read}', ITALIC), '：',
        ], keep_next=True)
    else:
        rb.para([
            '取单次读数的不确定度 ', ('t', 'σ_{h}', ITALIC),
            ' = %.2f cm，%s次平均值的标准不确定度按 ' % (m['sigma_read'], cn_num(n)),
            ('t', 'σ_{s}', ITALIC), ' = ', ('t', 's/√n', ITALIC),
            ' 计算，再与读数误差合成：',
        ], keep_next=True)
    rb.equation(r'\sigma_{h}=\sqrt{\sigma_{s}^{2}+\sigma_{h,read}^{2}},'
                r'\qquad \sigma_{\Delta h}='
                r'\sqrt{\sigma_{h,left}^{2}+\sigma_{h,right}^{2}'
                r'+\sigma_{\Delta h_{0}}^{2}}')
    if side_lr:
        rb.para([
            '只读一侧时高度差为 ', ('t', 'Δh = S - 2h_{%s}' % sub_read, ITALIC),
            '，同一读数在 Δh 中用两次、灵敏度加倍，故不确定度改写为（',
            ('t', 'σ_{S}', ITALIC), ' 按单次读数误差计）：',
        ], keep_next=True)
        rb.equation(r'\sigma_{\Delta h}=\sqrt{4\sigma_{h,%s}^{2}'
                    r'+\sigma_{S}^{2}+\sigma_{\Delta h_{0}}^{2}}' % sub_read)
        rb.para('第 3.1 节其余计算与两侧同时读数时完全相同。')
    rb.para([
        '纯水的液柱高度及高度差列于表2。高度差按下式计算：',
    ], keep_next=True)
    rb.equation(r'\Delta h=h_{right}-h_{left}-\Delta h_{0}')
    _water_table(rb, m)
    rb.para([
        '各浓度%s溶液的液柱高度差列于表3，其中 ' % m.get('solute_name', '正丁醇'),
        ('t', 'Δh', ITALIC), ' 已按上式扣除零点。',
    ])
    _bubble_raw_table(rb, m)

    rb.heading(['3.1.2 表面张力 ', ('t', 'γ', ITALIC), ' 的计算'], 3)
    rb.para([
        '最大气泡压力法不需要知道毛细管半径：在同一支毛细管上分别测纯水和待测液的'
        '最大压力差，由 ', ('t', 'Δp = 2γ/r', ITALIC),
        ' 可得两种液体的表面张力之比等于液柱高度差之比，即',
    ], keep_next=True)
    rb.equation(r'\gamma=\gamma_{w}\frac{\Delta h}{\Delta h_{w}}')
    rb.para([
        '其中纯水在 %.2f ℃ 的表面张力 ' % m['temperature'],
        ('t', 'γ_{w}', ITALIC), ' = %.2f mN·m^{-1}。'
        % m['gamma_water'],
        '该值取自 CRC 手册表 6-5^{[2]}（IAPWS 认可值），与纯水高度差 ',
        ('t', 'Δh_{w}', ITALIC),
        ' 在同一温度下测定。各溶液的表面张力计算结果列于表4。',
    ])
    _gamma_table(rb, m, axis)

    rb.heading(['3.1.3 ', ('t', 'γ', ITALIC), '–', ('t', _axis_label(axis), ITALIC),
                ' 图与饱和吸附量的计算'], 3)
    rb.para([
        '以 ', ('t', 'γ', ITALIC), ' 对 ', ('t', _axis_label(axis), ITALIC),
        ' 作图，结果如图2所示，其中实线为 B 样条曲线，仅用于引导视线；'
        '实心方块为高浓度线性区的选点，空心圆为其余点。',
    ])
    rb.figure(png_curve, caption='图2  最大气泡压力法的 γ–%s 曲线'
              % _axis_label(axis), width_cm=11.5)
    rb.para('由图2可见，高浓度区数据点近似落在一条直线上，对该区作线性拟合，'
            '结果如图3所示。')
    rb.figure(png_fit, caption='图3  最大气泡压力法线性区的拟合直线',
              width_cm=10.5)
    if m['fit']:
        _fit_equation(rb, m, axis)
        _gamma_inf_text(rb, m, axis)
        rb.heading('3.1.4 分子面积与浓度修正', 3)
        _q_text(rb, m)
        if m['qc_rows']:
            _qc_table(rb, m, axis, 5)
    else:
        rb.para(['高浓度区可用于拟合的点少于 2 个，本报告未能完成 ',
                ('t', 'Γ^{∞}', ITALIC), ' 的计算；'
                '需重新选择高浓度线性区后再次计算。'])


# ---------------------------------------------------------------- 3.2 吊片法
def _sec_plate(rb, m, axis, png_curve, png_fit):
    rb.heading('3.2 吊片法', 2)
    rb.heading('3.2.1 原始数据记录', 3)
    outside, inside = _unfit_split(m)
    parts = []
    if inside:
        parts.append('线性区内偏离趋势线的 %s mol·dm^{-3}'
                     % '、'.join(_c(c) for c in inside))
    if outside:
        parts.append('位于选定线性区之外的 %s mol·dm^{-3}'
                     % '、'.join(_c(c) for c in outside))
    if parts:
        excl_txt = ('表中' + '；'.join(parts) + ' 的点未参与线性拟合，'
                    '在图4中以空心圆标出。')
    else:
        excl_txt = '全部浓度点均参与线性拟合。'
    p_n = int(m.get('repeat_n', 3) or 3)
    measure_txt = ('每个样品只测量一次' if p_n == 1
                   else '每个样品平行测量%s次' % cn_num(p_n))
    has_water = m['water']['n'] > 0 and np.isfinite(m['water']['mean'])
    table_txt = (['纯水与各浓度溶液的结果列于表6（纯水一行 ',
                  ('t', 'c', ITALIC), ' = 0）']
                 if has_water else ['结果列于表6'])
    rb.para([
        '吊片法在 %.1f ℃ 下测量。%s，' % (m['temperature'], measure_txt),
    ] + table_txt + [
        '。表面张力仪的读数为 mN·m^{-1}（1 mN·m^{-1} = 10^{-3} J·m^{-2}）。',
        excl_txt,
    ])
    _plate_raw_table(rb, m)
    if np.isfinite(m['water']['mean']):
        # 与 CRC 表 6-5（IAPWS 值）在同一温度下比对，给出具体偏差而不是笼统的“接近”
        ref = gamma_water_default(m['temperature'])
        dev = m['water']['mean'] - ref
        rel = dev / ref * 100.0
        signed = ('%+.2f' % dev).replace('-', '−')
        pct = ('%+.2f' % rel).replace('-', '−')
        if abs(rel) <= 0.3:
            judge = ('二者基本一致（相差 %s mN·m^{-1}，即 %s%%），'
                     '说明白金板的润湿状态与仪器零点正常。' % (signed, pct))
        else:
            side = '偏低' if dev < 0 else '偏高'
            judge = ('二者相差 %s mN·m^{-1}（%s%%），在 1%% 以内，'
                     '说明白金板的润湿状态与仪器零点基本正常；'
                     '但仪器读数整体%s，使吊片法算得的表面张力同比例%s。'
                     % (signed, pct, side, side))
        rb.para([
            '纯水的吊片法读数为 ', pm(m['water']['mean'], m['water']['sigma']),
            ' mN·m^{-1}；CRC 手册表 6-5^{[2]} 在 %.1f ℃ 给出 %.2f mN·m^{-1}，'
            % (m['temperature'], ref),
            judge,
        ])

    rb.heading(['3.2.2 ', ('t', 'γ', ITALIC), '–', ('t', _axis_label(axis), ITALIC),
                ' 图与饱和吸附量的计算'], 3)
    rb.para([
        '以 ', ('t', 'γ', ITALIC), ' 对 ', ('t', _axis_label(axis), ITALIC),
        ' 作图，结果如图4所示。',
    ])
    rb.figure(png_curve, caption='图4  吊片法的 γ–%s 曲线'
              % _axis_label(axis), width_cm=11.5)
    rb.para('去掉 0.439 mol·dm^{-3} 的离群点后，对高浓度区作线性拟合，'
            '结果如图5所示。')
    rb.figure(png_fit, caption='图5  吊片法线性区的拟合直线',
              width_cm=10.5)
    if m['fit']:
        _fit_equation(rb, m, axis)
        _gamma_inf_text(rb, m, axis)
        rb.heading('3.2.3 分子面积与浓度修正', 3)
        _q_text(rb, m)
        if m['qc_rows']:
            _qc_table(rb, m, axis, 7)
    else:
        rb.para(['高浓度区可用于拟合的点少于 2 个，本报告未能完成 ',
                ('t', 'Γ^{∞}', ITALIC), ' 的计算；'
                '需重新选择高浓度线性区后再次计算。'])


# ---------------------------------------------------------------- 3.3 比较
def _sec_compare(rb, analysis, png_qc, lite=False):
    b = analysis['bubble']
    p = analysis['plate']
    rb.heading('3.3 两种方法的比较', 2)
    if not (np.isfinite(b['gamma_inf']) and np.isfinite(p['gamma_inf'])):
        rb.para('两种方法中至少有一种未能完成线性拟合，暂不作定量比较。')
        return
    rb.para([
        '两种方法得到的饱和吸附量、分子面积及线性区拟合结果汇总于表8，',
        ('t', 'q_{c}', ITALIC), ' 随浓度的变化如图6所示。',
    ])
    rows = [
        ['最大气泡压力法', sci_pm(b['gamma_inf'], b['sigma_gamma_inf']),
         pm(b['q'], b['sigma_q']), k(b['fit']['r2'], 4)],
        ['吊片法', sci_pm(p['gamma_inf'], p['sigma_gamma_inf']),
         pm(p['q'], p['sigma_q']), k(p['fit']['r2'], 4)],
    ]
    rb.caption('表8  两种方法的结果对比')
    rb.table(['方法', 'Γ_{∞} / (mol·m^{-2})', 'q / nm^{2}', 'R^{2}'], rows,
             widths_cm=[3.6, 4.6, 3.8, 2.6], keep_together=True)
    rb.figure(png_qc, caption='图6  两种方法经浓度修正后的分子面积',
              width_cm=11.5)
    comp = analysis['comparison']
    g_word = '低' if comp['rel_gamma'] < 0 else '高'
    q_word = '高' if comp['rel_q'] > 0 else '低'
    rb.para([
        '与最大气泡压力法相比，吊片法的 ', ('t', 'Γ_{∞}', ITALIC),
        ' %s约 %s%%，' % (g_word, pct(abs(comp['rel_gamma']))),
        ('t', 'q', ITALIC), ' %s约 %s%%。' % (q_word, pct(abs(comp['rel_q']))),
        '两种方法给出的饱和吸附量并不一致，说明其中至少一种方法存在系统偏差；'
        + ('这一点将在 4.1 节末段简要讨论。' if lite else '这一点将在 4.2 节讨论。'),
    ])


# ---------------------------------------------------------------- 4 结果/讨论/结论
def _sec_results(rb, analysis, lite=False):
    b = analysis['bubble']
    p = analysis['plate']
    comp = analysis.get('comparison') or {}
    both = np.isfinite(b['gamma_inf']) and np.isfinite(p['gamma_inf'])
    rb.heading('4.1 实验结果', 2)
    segs = [
        '本实验用两种方法测定了%s水溶液的表面张力。'
        % analysis.get('solute_name', '正丁醇'),
    ]
    if np.isfinite(b['gamma_inf']):
        segs += [
            '最大气泡压力法得 ', ('t', 'Γ_{∞}', ITALIC), ' = ',
            sci_pm(b['gamma_inf'], b['sigma_gamma_inf']),
            ' mol·m^{-2}，', ('t', 'q', ITALIC), ' = ',
            pm(b['q'], b['sigma_q']), ' nm^{2}',
            '；' if np.isfinite(p['gamma_inf']) else '。',
        ]
    if np.isfinite(p['gamma_inf']):
        segs += [
            '吊片法得 ', ('t', 'Γ_{∞}', ITALIC), ' = ',
            sci_pm(p['gamma_inf'], p['sigma_gamma_inf']),
            ' mol·m^{-2}，', ('t', 'q', ITALIC), ' = ',
            pm(p['q'], p['sigma_q']), ' nm^{2}。',
        ]
    if b['fit'] and p['fit']:
        segs += [
            '两法线性拟合 ', ('t', 'R^{2}', ITALIC), ' 分别为 %s 和 %s'
            % (k(b['fit']['r2'], 4), k(p['fit']['r2'], 4)),
            ('，但饱和吸附量相差约 %s%%。' % pct(abs(comp['rel_gamma'])))
            if comp else '。',
        ]
    q_lit = analysis['q_literature']
    if np.isfinite(b['q']) and np.isfinite(p['q']):
        closer = ('最大气泡压力法'
                  if abs(b['q'] - q_lit) <= abs(p['q'] - q_lit) else '吊片法')
        segs += [
            '与%s分子截面积文献值（约 %.2f nm^{2}）相比，'
            % (analysis.get('solute_name', '正丁醇'), q_lit),
            ('t', 'q', ITALIC), ' 以%s更接近。' % closer,
        ]
    rb.para(segs)
    # 「图6」只在 3.3 节真的插入 qc_compare 图（两法 Γ∞ 均可得）时才存在；
    # 否则不写这段，不留悬空引用。
    if both:
        rb.para([
            '由图6可见，浓度增大时 ', ('t', 'q_{c}', ITALIC),
            ' 减小，表面原有溶质分子所占面积不可忽略；'
            '浓度修正不能消除两法间的系统偏差。',
        ])
    if lite:
        # 简写版不单列「实验讨论」小节（绪论课第 39 页，讨论部分按满分计），
        # 讨论压成 4.1 末尾这一段。
        parts = []
        if comp:
            parts.append(
                '系统偏差主要源于测量路径：气泡法在气泡形成的数秒内读数，'
                '鼓泡过快时溶质来不及扩散到新生界面，测得偏高的动态表面张力；'
                '吊片法在静止液面上读数，对白金板清洗与润湿状态敏感。')
        else:
            parts.append(
                '本次仅一侧录入了可比较的数据，暂不作两法定量比较。')
        parts.append(
            '两法测量温度分别为 %.2f ℃ 与 %.1f ℃，'
            '温度差同样贡献偏差；气泡法误差以压力计读数为主，'
            '吊片法以平行读数分散为主。'
            % (b['temperature'], p['temperature']))
        rb.para(parts)


def _sec_discussion(rb, analysis):
    # 仅完整版走这里（简写版的讨论已压成 4.1 末段）。
    b = analysis['bubble']
    p = analysis['plate']
    comp = analysis.get('comparison') or {}
    rb.heading('4.2 实验讨论', 2)
    rb.heading('4.2.1 两种方法的系统偏差', 3)
    if comp:
        g_word = '低' if comp['rel_gamma'] < 0 else '高'
        q_word = '高' if comp['rel_q'] > 0 else '低'
        rb.para([
            '两法给出的 ', ('t', 'Γ_{∞}', ITALIC),
            ' 相差约 %s%%，吊片法 ' % pct(abs(comp['rel_gamma'])),
            ('t', 'Γ_{∞}', ITALIC), ' %s、' % g_word,
            ('t', 'q', ITALIC), ' %s。' % q_word,
            '差异源于测量路径：气泡法在气泡形成的数秒内读数、界面不断更新，'
            '鼓泡过快时溶质来不及扩散到新生界面，测得偏高的动态表面张力，'
            '改变高浓度区斜率；吊片法在静止液面上待读数稳定。',
        ])
    else:
        rb.para('最大气泡压力法或吊片法一侧的数据未录入，暂不作两法定量比较，'
                '以下只讨论影响结果的测量条件。')
    rb.para([
        '两法测量温度亦不同（%.2f ℃ 与 %.1f ℃），'
        % (b['temperature'], p['temperature']),
        '表面张力随温度升高而降低，严格比较须同温；'
        '白金板被有机物污染或未完全浸入液面会使吊片读数偏低，'
        '改变 ', ('t', 'γ', ITALIC), ('t', '–', {}),
        ('t', _axis_label(b['axis']), ITALIC), ' 斜率。',
    ])
    rb.heading('4.2.2 误差来源', 3)
    sd = [float(r['sigma_dh']) for r in b['rows']
          if r.get('sigma_dh') is not None
          and np.isfinite(float(r['sigma_dh']))]
    rel = [abs(float(r['sigma_gamma']) / r['gamma']) * 100.0
           for r in b['rows']
           if r.get('gamma') and np.isfinite(float(r['gamma']))
           and r.get('sigma_gamma') is not None
           and np.isfinite(float(r['sigma_gamma']))]
    segs = [
        '气泡法误差以压力计读数为主：单次读数标准不确定度取 ',
        '%.2f cm，%s与零点差合成，'
        % (b['sigma_read'],
           '只测一次、直接' if int(b.get('repeat_n', 3) or 3) == 1
           else '%s次平均后再' % cn_num(b.get('repeat_n', 3))),
    ]
    if sd and rel:
        segs += [
            '得 ', ('t', 'σ_{Δh}', ITALIC),
            ' 中位值约 %s cm，' % k(float(np.median(sd)), 2),
            ('t', 'γ', ITALIC), ' 相对不确定度约 %s%%；'
            % k(float(np.median(rel)), 1),
        ]
    else:
        segs += ['录入的点不足以给出读数散布，', ('t', 'σ', ITALIC),
                 ' 只含仪器读数误差；']
    segs.append('浸入深度、鼓泡速度、恒温波动与配液误差亦有影响，'
                '其中鼓泡速度最大。')
    rb.para(segs)
    outside, inside = _unfit_split(p)
    if inside:
        excl_seg = ('线性区内 %s mol·dm^{-3} 明显偏离趋势线，按离群点处理，'
                    '取舍会改变拟合斜率（图4空心圆）。'
                    % '、'.join(_c(c) for c in inside))
    elif outside:
        excl_seg = ('选定线性区之外的 %s mol·dm^{-3} 未参与拟合，'
                    '但本身并非离群点。' % '、'.join(_c(c) for c in outside))
    else:
        excl_seg = '本次所有数据点都参与了拟合。'
    rb.para([
        ('吊片法只做了单次测量，给不出读数重复性，'
         '同批平行测量的经验是极差可达 1~2 mN·m^{-1}，大于仪器允差。'
         if int(p.get('repeat_n', 3) or 3) == 1 else
         '吊片法误差来自平行读数的分散：%s次读数极差可达 '
         '1~2 mN·m^{-1}，大于仪器允差。' % cn_num(p.get('repeat_n', 3))),
        '与白金板清洗/灼烧、液面蒸发及环境振动有关。',
        excl_seg,
    ])
    rb.heading('4.2.3 实验改进', 3)
    rb.para('（1）两法在同一恒温条件下测量并记录实际温度；（2）气泡法放慢鼓泡'
            '（气泡周期大于 8 s）、多点取平均，吊片法充分清洗灼烧白金板并待读数'
            '稳定；（3）用同一批溶液完成两法测量，适当加密线性区浓度点，'
            '减少配液与选点误差。')


def _sec_conclusion(rb, analysis, lite=False):
    b = analysis['bubble']
    p = analysis['plate']
    comp = analysis.get('comparison') or {}
    rb.heading('4.2 实验结论' if lite else '4.3 实验结论', 2)
    has_any = np.isfinite(b['gamma_inf']) or np.isfinite(p['gamma_inf'])
    segs = [
        '本实验用最大气泡压力法和吊片法测定了%s水溶液的表面张力'
        % analysis.get('solute_name', '正丁醇'),
        '，求得各自的饱和吸附量与分子面积（见 4.1 节）。'
        if has_any else
        '；本次录入数据未能完成线性区拟合，暂不给出饱和吸附量与分子面积。',
    ]
    if comp:
        segs += [
            '两法结果存在系统偏差，主要与动态表面张力、测量温度'
            '和吊片润湿状态有关。',
        ]
    if comp and (b['qc_rows'] or p['qc_rows']):
        segs += [
            '作浓度修正后 ', ('t', 'q_{c}', ITALIC),
            ' 随浓度增大而减小，浓溶液表面原有的溶质分子不可忽略。',
        ]
    rb.para(segs)
