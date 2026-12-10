# -*- coding: utf-8 -*-
"""生成《双液体系沸点-成分图的绘制》实验报告 .docx（完整版）。

    封面
    摘要 / 关键词
    1 引言（预留预习图片位置）
    2 实验部分
    3 数据与结果
      3.1 标准工作曲线的绘制（3.1.1 原始数据 / 3.1.2 拟合 /
          3.1.3 离群点判断 / 3.1.4 剔除后重新拟合）
      3.2 沸点和两相成分的测定（3.2.1 原始数据 / 3.2.2 相图 /
          3.2.3 最低恒沸点）
    4 结果与结论（4.1 实验结果 / 4.2 实验结论）[简写版，不单列讨论]
    参考文献
"""
from __future__ import annotations

import decimal
import os

import numpy as np

from . import phase, plotting
from .docxkit import ReportBuilder
from . import report_check
from .sigfig import k, val, unc, pm, pct

ITALIC = {'italic': True}
TITLE = '双液体系沸点-成分图的绘制'
INTRO_BLANK_LINES = 26
SIG_DIGITS = 2
#: 表1/表2 最多单列几个折射率读数：再多的读数只进平均值、并在表下注明，
#: 否则 12~14 列在 16 cm 正文宽里必然折行。
MAX_REP_COLS = 3

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, 'assets')
INTRO_IMG = os.path.join(ASSETS, '引言图.jpg')
APPARATUS_IMG = os.path.join(ASSETS, '讲义图2-恒沸点仪.jpg')


# ---------------------------------------------------------------- 数字格式


















def _vol(v):
    """体积显示：整数去掉小数点。"""
    if v is None:
        return '—'
    f = float(v)
    return str(int(round(f))) if abs(f - round(f)) < 1e-9 else ('%g' % f)


# ---------------------------------------------------------------- 折射率读数次数
def _rep(cfg, key, default):
    """报告按数据里的实际读数次数与界面设定取较大者，保证表格放得下。"""
    from .analysis import normalize_rep
    return normalize_rep((cfg or {}).get(key), default)


def _read_raw(row, *keys):
    """取原始读数列表：优先 *_raw，其次数组字段，最后标量字段。"""
    from .phase import _n_list
    for key in keys:
        v = row.get(key)
        if v:
            return _n_list(v)
    return []


def _read_counts(analysis):
    """数据里的实际折射率读数次数：(曲线每瓶最多几次, 沸点气/液最多几次)。

    2.2 实验步骤与 3.1.1/3.2.1 的表格、正文都用这一口径——数据里有几个
    读数就按几次写，一行读数都没有时才回退界面设定，两处不许互相矛盾。
    """
    pts = ((analysis or {}).get('curve') or {}).get('points') or []
    brows = (analysis or {}).get('rows') or []
    curve_actual = max([len(_read_raw(p, 'n_raw', 'n')) for p in pts] or [0])
    boil_actual = max([max(len(_read_raw(r, 'n_g_raw', 'n_g')),
                           len(_read_raw(r, 'n_l_raw', 'n_l')))
                       for r in brows] or [0])
    return curve_actual, boil_actual


def _rep_word(r):
    return '各读一次' if r <= 1 else '各平行测量 %d 次' % r


def _cell(*parts):
    """把一个表头单元格统一成「片段列表」：'V(乙醇) / mL'、('n_{g,1}', ITALIC) …
    每个单元格必须是一个 list，docxkit.table 才知道表头有几列。"""
    segs = []
    for p in parts:
        if isinstance(p, (list, tuple)):
            segs.append(tuple(p))
        else:
            segs.append((str(p), {}))
    return segs


def _n_head(prefix, j, total):
    """表头里的读数列表头（片段列表）：单次读数是 n，多次才带序号。"""
    if total <= 1:
        return _cell((prefix, ITALIC))
    return _cell(('%s_{%d}' % (prefix, j), ITALIC))


def _n_cells(vals, count):
    """一行读数按列数展开，缺的补「—」。"""
    cells = [k(v, 4) if v is not None else '—' for v in (vals or [])[:count]]
    cells += ['—'] * (count - len(cells))
    return cells


def _fit_deg(fit):
    return int((fit or {}).get('degree') or 2)


def _fit_name(fit):
    return '三次多项式' if _fit_deg(fit) >= 3 else '二次多项式'


def _is_pchip(fit):
    """三次拟合非单调、实际用保形插值作工作曲线。"""
    return _fit_deg(fit) >= 3 and (fit or {}).get('inversion') == 'pchip'


def _fit_desc(fit):
    """摘要/结果里的模型描述。"""
    if _is_pchip(fit):
        return '保形三次插值，三次拟合'
    return _fit_name(fit) + '拟合'


def _pressure(rows):
    """沸点数据里的最大大气压；全没记录时返回 None。"""
    ps = [r.get('p_kpa') for r in rows if r.get('p_kpa') not in (None, '')]
    return max(ps) if ps else None


def _dev_word(dev):
    """文献对比的方向：偏高 / 偏低。"""
    return '偏高' if (dev or 0) > 0 else '偏低'


def _fit_model_eq(fit):
    """拟合模型的 LaTeX（不含数值）。"""
    return r'n=Dx^{3}+Ax^{2}+Bx+C' if _fit_deg(fit) >= 3 else r'n=Ax^{2}+Bx+C'


def _fit_den_text(fit):
    """反解分母 3Dx²+2Ax+B（三次）或 2Ax+B（二次），供正文斜体片段使用。"""
    return '3Dx^{2}+2Ax+B' if _fit_deg(fit) >= 3 else '2Ax+B'


def _fit_den_value(fit, x):
    """反解分母的数值。"""
    if _fit_deg(fit) >= 3:
        return 3.0 * fit['D'] * x * x + 2.0 * fit['A'] * x + fit['B']
    return 2.0 * fit['A'] * x + fit['B']


def _write_fit_result(rb, fit):
    """写拟合结果：三次用「模型 + 系数句」，二次保留原来的数值方程。

    三次的四个系数带不确定度写成普通文本（会自然换行），避免长公式
    超出版心；R² 由调用方紧接着写。
    """
    rb.para('拟合结果为：', keep_next=True)
    if _fit_deg(fit) >= 3:
        rb.equation(_fit_model_eq(fit))
        rb.para([
            ('t', 'D', ITALIC), ' = (%s)，' % pm(fit['D'], fit['se_D']),
            ('t', 'A', ITALIC), ' = (%s)，' % pm(fit['A'], fit['se_A']),
            ('t', 'B', ITALIC), ' = (%s)，' % pm(fit['B'], fit['se_B']),
            ('t', 'C', ITALIC), ' = (%s)；' % pm(fit['C'], fit['se_C']),
        ])
    else:
        rb.equation(r'n=(%s\pm%s)x^{2}+(%s\pm%s)x+(%s\pm%s)'
                    % (val(fit['A'], fit['se_A']), unc(fit['se_A']),
                       val(fit['B'], fit['se_B']), unc(fit['se_B']),
                       val(fit['C'], fit['se_C']), unc(fit['se_C'])))


def _fit_note(rb, fit):
    """三次曲线非单调时说明反解为什么改用保形插值。"""
    if fit and fit.get('inversion') == 'pchip':
        rb.para('注：本组三次曲线在 [0, 1] 内并非严格单调（纯乙醇端出现轻微'
                '回升），直接解三次方程会得到两个可能的根。为保证组成反推唯一、'
                '且纯组分锚点严格回到 0 和 1，反解改用经过全部标准点的'
                '保形三次插值；三次多项式仍用于描述整体趋势。')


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
    curve = analysis['curve']
    rows = analysis['rows']
    azeo = analysis['azeotrope']
    fit = curve['fit']
    fit_all = curve['fit_all']
    mode = analysis['mode']
    fig_no = 1
    tbl_no = 0

    # ---- 封面
    group = str(cfg.get('group') or '').strip()
    group_no = str(cfg.get('group_no') or '').strip()
    group_txt = ('%s 组 %s 号' % (group, group_no)) if (group and group_no) \
        else (group or group_no)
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
        fig.savefig(path, dpi=plotting.DPI, bbox_inches='tight', pad_inches=0.08)
        plt.close(fig)
        return path

    has_removed = bool(curve['removed'])
    png_curve = save(plotting.make_curve_figure(curve, 'fit_all' if has_removed
                                               else 'fit'), 'curve.png')
    png_refit = save(plotting.make_curve_figure(curve, 'fit'),
                     'curve_refit.png') if has_removed else None
    png_phase = save(plotting.make_phase_figure(rows, azeo, mode), 'phase.png')

    # ================================================================ 摘要
    # 绪论课第 30 页 ≤100 字：方法一句 + 恒沸点/组成（带±）+ 一句结论。
    # 工作曲线拟合细节、与文献值的偏差对照正文都有，摘要不再展开。
    log('撰写摘要…')
    x_name = ('质量比 m(乙醇)/m(环己烷)' if mode == 'ratio' else '乙醇质量分数')
    abs_segs = [
        {'text': '摘要 ', 'bold': True, 'cjk': '黑体'},
        '本实验用回流冷凝法与阿贝折射仪绘制了环己烷-乙醇体系的沸点-成分图。',
    ]
    if azeo.get('ok'):
        abs_segs += [
            '恒沸点为 %s K，恒沸组成（%s）为 (%s)，'
            % (k(azeo['T_K'], 1), x_name, pm(azeo['w'], azeo['sigma_w'])),
            '该体系对拉乌尔定律呈正偏差。',
        ]
    else:
        abs_segs.append('本次数据不足以定出恒沸点，工作曲线仍可用于组成换算。')
    rb.para(abs_segs)
    rb.para([{'text': '关键词 ', 'bold': True},
             '环己烷-乙醇体系；沸点-成分图；折射率；阿贝折射仪；最低恒沸点'])
    rb.blank()

    # ================================================================ 1 引言
    rb.heading('1 引言', page_break_before=True)
    rb.para('该实验的实验目的、实验原理及实验方法如图1所示。')
    fig_no += 1
    if os.path.exists(INTRO_IMG):
        rb.figure(INTRO_IMG, caption='图1  实验目的、原理及方法', width_cm=11.0)
    else:
        for _ in range(INTRO_BLANK_LINES):
            rb.blank()
        rb.caption('图1  实验目的、原理及方法')
        log('⚠ 图1 为预留框：提交前请贴入预习报告照片'
            '（或把照片放到 assets/引言图.jpg）')

    # ================================================================ 2 实验部分
    rb.heading('2 实验部分^{[1]}', page_break_before=True)
    rb.heading('2.1 仪器和试剂', 2)
    rb.heading('2.1.1 试剂', 3)
    rb.para('环己烷（AR），乙醇（AR）。')
    rb.heading('2.1.2 仪器', 3)
    rb.para('恒沸点仪，阿贝折射仪，恒温水循环系统，冷却水循环系统，'
            '温度测量及加热控制仪，4 Ω 电阻丝，小滴瓶，刻度移液管数支。')

    rb.heading('2.2 实验内容', 2)
    fig_no = _sec_procedure(rb, analysis, fig_no, cfg)

    # ================================================================ 3 数据与结果
    rb.heading('3 数据与结果')
    log('写工作曲线…')
    fig_no, tbl_no = _sec_curve(rb, analysis, curve, png_curve, png_refit,
                                fig_no, tbl_no, cfg)
    log('写相图…')
    fig_no, tbl_no = _sec_boiling(rb, analysis, rows, azeo, png_phase,
                                  fig_no, tbl_no, cfg)

    # ================================================================ 4 结果与结论
    rb.heading('4 结果与结论')
    log('写结果与结论…')
    _sec_results(rb, analysis)
    _sec_conclusion(rb, analysis)

    # ================================================================ 参考文献
    rb.heading('参考文献')
    # 「宁可少而真」：只保留正文真实引用的条目（雷玲 2016 一条因正文
    # 仅在二次拟合分支引用它、多数数据下该分支不渲染，已删除并重编号）。
    rb.para('[1] 北京大学化学学院物理化学实验教学组. 物理化学实验（2026年秋季试用）[M]. '
            '北京：北京大学化学与分子工程学院, 2026.', indent_chars=0)
    rb.para('[2] Montgomery D C, Peck E A, Vining G G. Introduction to Linear '
            'Regression Analysis[M]. 6th ed. Hoboken: John Wiley & Sons, 2021.',
            indent_chars=0)
    rb.para('[3] Haynes W M. CRC Handbook of Chemistry and Physics[M]. '
            '97th ed. Boca Raton: CRC Press, 2016.', indent_chars=0)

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


# ---------------------------------------------------------------- 2.2 步骤
def _sec_procedure(rb, analysis, fig_no=2, cfg=None):
    rows = analysis['rows']
    # 与 3.1.1/3.2.1 同源：有读数按实际次数写口径，无读数才回退界面设定。
    _ca, _ba = _read_counts(analysis)
    curve_rep = _ca or _rep(cfg, 'curve_rep', phase.CURVE_REP_DEFAULT)
    boil_rep = _ba or _rep(cfg, 'boil_rep', phase.BOIL_REP_DEFAULT)
    b = [r for r in rows if r['v_ethanol'] == 20 and r['v_cyclohexane'] != 20]
    a = [r for r in rows if r['v_cyclohexane'] == 20 and r['v_ethanol'] != 20]

    def additions(rs, key):
        # 原始数据可能按体积从大到小记录，先排序再算相邻差，否则会出现负的加入量
        vols = sorted(r[key] for r in rs if r.get(key) is not None)
        adds = [vols[0]] + [vols[i] - vols[i - 1] for i in range(1, len(vols))]
        return '、'.join(_vol(v) for v in adds if v)

    cyc_add = additions(b, 'v_cyclohexane') if b else ''
    eth_add = additions(a, 'v_ethanol') if a else ''
    have_vols = bool(cyc_add and eth_add)

    rb.heading('2.2.1 标准工作曲线的绘制', 3)
    n_bottles = max(0, len(analysis['curve']['points']) - 2)
    segs = [
        '洗净并烘干 %d 个小滴瓶，冷却后称量、去皮。' % n_bottles,
        ('8 个滴瓶依次加入 1~8 mL 乙醇和 8~1 mL 环己烷。' if n_bottles == 8
         else '%d 个滴瓶按标准方法配制系列组成。' % n_bottles),
        '对第 ', ('t', 'i', ITALIC), ' 号滴瓶：用刻度移液管移取 ',
        ('t', 'i', ITALIC), ' mL 乙醇，称量质量，记为 ',
        ('t', 'm_{1}', ITALIC),
    ]
    if n_bottles == 8:
        segs += ['；再加入 (9 − ', ('t', 'i', ITALIC),
                 ') mL 环己烷，称量质量，记为 ']
    else:
        segs += ['；再加入环己烷，称量质量，记为 ']
    segs += [
        ('t', 'm_{2}', ITALIC), '。旋紧瓶盖摇匀，用阿贝折射仪测其折射率 ',
        ('t', 'n', ITALIC),
        ('（每瓶读数 %d 次取平均）' % curve_rep if curve_rep > 1 else '（单次测量）'),
        '。各瓶的实际组成一律由称量质量计算，'
        '不依赖移取体积。纯乙醇与纯环己烷的折射率在沸点测定时一并测得，'
        '与 1~%d 号瓶的数据一起作为工作曲线的数据点。' % n_bottles,
        '以上实验由全组同学分工完成并共享数据。',
    ]
    rb.para(segs)

    rb.heading('2.2.2 沸点和两相成分的测定', 3)
    if os.path.exists(APPARATUS_IMG):
        rb.para('实验装置为恒沸点仪（连接如图%d所示）。' % fig_no, keep_next=True)
        rb.figure(APPARATUS_IMG, caption='图%d  恒沸点仪连接示意图' % fig_no,
                  width_cm=8.0)
        fig_no += 1
    tail = ('随后往烧瓶中依次加入 %s mL 环己烷，重复上述测量。' % cyc_add) \
        if have_vols else '随后往烧瓶中逐次加入环己烷，重复上述测量。'
    rb.para(['先绘制相图的右侧支（乙醇为主）。洗净、烘干恒沸点仪，加入 20 mL 乙醇，'
             '装好仪器，通冷凝水，将电阻丝接在稳压电源输出端。加热使液体沸腾，'
             '待温度稳定（沸腾约 3~5 min）后记下沸点 ', ('t', 'T_{b}', ITALIC),
             ' 与大气压 ', ('t', 'p_{0}', ITALIC), '；'
             '切断电源，用两支干净的滴管分别取支管凹槽处的气相冷凝液和烧瓶中的'
             '液体各一滴，立即测折射率' +
             ('（气、液各读一次，可按需增加平行读数）' if boil_rep <= 1
              else '（气、液各平行读 %d 次取平均）' % boil_rep) + '。' + tail])
    fig_no_ret = fig_no
    tail2 = ('然后依次加入 %s mL 乙醇，各重复上述测量。' % eth_add) \
        if have_vols else '然后逐次加入乙醇，各重复上述测量。'
    rb.para('再绘制左侧支（环己烷为主）。回收母液，用少量环己烷洗涤蒸馏烧瓶 3~4 次，'
            '加入 20 mL 环己烷，先测纯环己烷的沸点与两相折射率，' + tail2)
    return fig_no_ret


# ---------------------------------------------------------------- 3.1 工作曲线
def _sec_curve(rb, analysis, curve, png_curve, png_refit, fig_no, tbl_no,
               cfg=None):
    fit = curve['fit']
    fit_all = curve['fit_all']
    mode = curve['mode']
    has_removed = bool(curve['removed'])
    x_name = '质量比' if mode == 'ratio' else '质量分数'
    # 有读数就按数据里的实际次数排表（只读一次的数据不该出现两列「—」），
    # 一行读数都没有时才用界面设定铺空列（口径与 2.2 同源，见 _read_counts）；
    # 表格最多单列 MAX_REP_COLS 个读数，
    # 其余只进平均值并在表下注明，否则 16 cm 宽里必然折行。
    actual = _read_counts(analysis)[0]
    rep = actual or _rep(cfg, 'curve_rep', phase.CURVE_REP_DEFAULT)
    cols = min(rep, MAX_REP_COLS)
    extra = max(0, actual - cols)

    rb.heading('3.1 标准工作曲线的绘制', 2)
    rb.heading('3.1.1 原始数据记录', 3)
    n_bottles = max(0, len(curve['points']) - 2)
    n_word = ('每瓶平行读数 %d 次' % rep) if rep > 1 else '折射率为单次测量值'
    rb.para(['工作曲线的原始数据列于表1。%s%s（平均值参与拟合与反解）；'
              '纯环己烷和纯乙醇的数据在沸点测定实验中获得，'
              '与 1~%d 号瓶一起按组成从小到大排列，合并编号 '
              % (n_word, ('，表中列出前 %d 次读数与平均值' % cols)
                   if cols < rep or extra
                   else ('，表中列出全部读数与平均值' if rep > 1 else ''), n_bottles),
             ('t', 'i', ITALIC), ' = 0~%d。' % (n_bottles + 1)])
    tbl_no += 1
    headers = [_cell(('i', ITALIC)), _cell('样品'),
               _cell(('m_{1}', ITALIC), ' / g'),
               _cell(('m_{2}', ITALIC), ' / g')]
    for j in range(1, cols + 1):
        headers.append(_n_head('n', j, rep))
    if rep > 1:
        headers.append(_cell('平均'))
    headers.append(_cell('参与拟合'))
    widths = [1.0, 1.9, 1.75, 1.75]
    n_w = round((16.0 - sum(widths) - 1.75 - (1.55 if rep > 1 else 0.0)) / cols, 3)
    widths += [n_w] * cols
    if rep > 1:
        widths.append(1.55)
    widths.append(1.75)
    rows = []
    for p in curve['points']:
        vals = _read_raw(p, 'n_raw', 'n')
        line = [str(p['index']), p['label'],
                val(p['m1'], 0.0001) if p['m1'] is not None else '—',
                val(p['m2'], 0.0001) if p['m2'] is not None else '—']
        line += _n_cells(vals, cols)
        if rep > 1:
            line.append(k(p['n'], 4) if p['n'] is not None else '—')
        line.append('是' if p['in_fit'] else '否')
        rows.append(line)
    rb.caption('表1  工作曲线原始数据（m_{1} 为乙醇质量，m_{2} 为环己烷质量）')
    rb.table(headers, rows, widths_cm=widths, keep_together=True)
    notes = []
    if extra:
        notes.append('个别样品读数超过 %d 次，未单列的读数已并入平均值' % cols)
    elif cols < rep:
        notes.append('表定读数 %d 次，表中列出前 %d 次' % (rep, cols))
    if rep > 1 and any(len(_read_raw(p, 'n_raw', 'n')) < rep
                       for p in curve['points']):
        notes.append('「—」表示该样品未读满 %d 次' % rep)
    if notes:
        rb.para('注：%s。' % '；'.join(notes))

    rb.heading('3.1.2 工作曲线的拟合', 3)
    if _is_pchip(fit):
        xs_b = [p['x'] for p in curve['points']
                if p['kind'] == 'bottle' and p['x'] is not None]
        if fit.get('monotonic', True):
            why = [('三次多项式的拟合优度不足（', {}), ('R^{2}', ITALIC),
                   (' = %s），对富乙醇端的弯曲描述不够。' % k(fit['r2'], 4), {})]
        else:
            why = ['三次多项式在纯乙醇端会出现小幅非单调（曲线在乙醇质量分数'
                   '大于 0.8 处回升），直接用它反解会得到两个可能的根。']
        rb.para(['折射率与组成之间没有简单的理论关系。以乙醇质量分数为'
                 '横坐标；本组滴瓶的质量分数覆盖 %s~%s。'
                 % (k(min(xs_b), 3) if xs_b else '—',
                    k(max(xs_b), 3) if xs_b else '—')]
                + why +
                ['因此工作曲线采用经过全部标准点的保形三次插值（PCHIP）：'
                 '它保持折射率随质量分数单调下降，纯组分锚点严格回到 0 和 1；'
                 '三次多项式只用于离群点判断。'], keep_next=True)
    elif _fit_deg(fit) >= 3:
        xs_b = [p['x'] for p in curve['points']
                if p['kind'] == 'bottle' and p['x'] is not None]
        rq = fit.get('r2_quad')
        if rq is not None and rq >= 0.999:
            why = ('二次与三次拟合的优度接近（分别为 %s 与 %s），'
                   '为兼顾富乙醇端的弯曲，采用三次多项式'
                   % (k(rq, 5), k(fit['r2'], 5)))
        else:
            why = '二次多项式无法同时拟合两端，故采用三次多项式'
        rb.para('折射率与组成之间没有简单的理论关系，需要根据数据点的排布选择'
                '拟合方式。以乙醇质量分数为横坐标；本组滴瓶的质量分数'
                '覆盖 %s~%s，折射率在富乙醇端变平，%s（次数再高会有过拟合风险）。'
                '拟合模型为：'
                % (k(min(xs_b), 3) if xs_b else '—',
                   k(max(xs_b), 3) if xs_b else '—', why), keep_next=True)
    else:
        rb.para('折射率与组成的严格定量关系十分复杂，难以从理论上导出，'
                '需要根据数据点的排布选择合适的拟合方式。'
                '理想溶液的摩尔折射率与摩尔分数呈线性关系，'
                '但折射率与组成之间并无线性关系；由表1数据点的散点也可以看出明显的'
                '曲率，线性拟合会引入较大误差。参照文献^{[2]}的做法，'
                '采用二次多项式拟合即可满足精度要求（次数过高有过拟合的风险），'
                '拟合方程为：', keep_next=True)
    if not _is_pchip(fit):
        rb.equation(_fit_model_eq(fit))
    if mode == 'ratio':
        rb.para(['式中组成变量 ', ('t', 'x', ITALIC),
                 ' 为乙醇与环己烷的质量比：'], keep_next=True)
        rb.equation(r'x=\frac{m_{1}}{m_{2}}')
        rb.para('质量比口径只用于复现 2025 年参照报告；若滴瓶的质量比超过 1，'
                '纯乙醇锚点 x=1 会落在数据中间，该口径不再适用。')
    else:
        rb.para(['式中组成变量 ', ('t', 'x', ITALIC),
                 ' 为乙醇的质量分数：'], keep_next=True)
        rb.equation(r'x=\frac{m_{1}}{m_{1}+m_{2}}')

    if not has_removed:
        if _is_pchip(fit):
            rb.para('以折射率对组成作图，结果如图%d所示（工作曲线为保形插值）。'
                    % fig_no)
            rb.figure(png_curve, caption='图%d  折射率-组成工作曲线（保形插值）'
                      % fig_no, width_cm=11.5)
            fig_no += 1
            rb.para([('t', 'R^{2}', ITALIC),
                     ' = %s（三次拟合，仅用于离群点判断）；' % k(fit['r2'], 4),
                     '工作曲线由表1的全部标准点作保形三次插值，'
                     '通过各点且保持单调，后续组成反解以此为准。'])
        else:
            rb.para('以折射率对组成作图并作%s拟合，结果如图%d所示。'
                    % ('三次' if _fit_deg(fit) >= 3 else '二次', fig_no))
            rb.figure(png_curve, caption='图%d  折射率-组成工作曲线' % fig_no,
                      width_cm=11.5)
            fig_no += 1
            _write_fit_result(rb, fit)
            rb.para([('t', 'R^{2}', ITALIC), ' = %s，拟合优度高，'
                     % k(fit['r2'], 4),
                     '后续气、液相组成的计算即以此曲线为准。'])
            _fit_note(rb, fit)
        return fig_no, tbl_no

    # 有剔除点：先展示全部数据的拟合
    if _is_pchip(fit_all):
        rb.para('先对全部 %d 个数据点作三次拟合，仅用于计算学生化残差^{[2]}；'
                '全部数据的保形插值如图%d所示。' % (fit_all['n'], fig_no))
    else:
        rb.para('先对全部 %d 个数据点作%s拟合，结果如图%d所示。'
                % (fit_all['n'],
                   '三次' if _fit_deg(fit_all) >= 3 else '二次', fig_no))
    rb.figure(png_curve, caption='图%d  折射率-%s散点图与%s（全部数据）'
              % (fig_no, x_name,
                 '保形插值' if _is_pchip(fit_all)
                 else ('三次拟合' if _fit_deg(fit_all) >= 3 else '二次拟合')),
              width_cm=11.5)
    fig_no += 1
    rb.para(['由学生化残差可见，合并序号 ',
             ('t', 'i', ITALIC), ' = %s 的数据点明显偏离趋势'
             % '、'.join(str(rm['index']) for rm in curve['removed']),
             '（', ('t', 'r', ITALIC), ' = %s），下面作定量判断。'
             % '、'.join('%.2f' % abs(rm['resid']) for rm in curve['removed']
                         if rm['resid'] is not None)])

    # ---- 3.1.3 离群点判断（有可疑点才写）
    suspects = [o for o in curve['outliers']]
    if suspects:
        rb.heading('3.1.3 离群点判断', 3)
        rb.para('为判断可疑点是否为离群点，采用经典教科书^{[2]}的方法计算'
                '学生化残差：', keep_next=True)
        rb.equation(r'r_{i}=\frac{e_{i}}{s_{-i}\sqrt{1-h_{ii}}}')
        rb.para(['其中 ', ('t', 'e_{i}', ITALIC),
                 ' 是用全部数据拟合%s模型后' % _fit_name(fit_all),
                 '第 ', ('t', 'i', ITALIC), ' 点的残差，', ('t', 'h_{ii}', ITALIC),
                 ' 是第 ', ('t', 'i', ITALIC), ' 点在'
                 '该模型中的杠杆值，', ('t', 's_{-i}', ITALIC),
                 ' 是剔除第 ', ('t', 'i', ITALIC), ' 点后重新拟合得到的回归标准误差。'
                 '按约定，|', ('t', 'r', ITALIC), '| > 2 时该点是潜在的离群点，'
                 '|', ('t', 'r', ITALIC), '| > 3 时基本可认定为离群点。'
                 '计算表明：'])
        for o in suspects:
            if abs(o['r']) > 3:
                tail = '是显著的离群点，应剔除后重新进行回归分析。'
            else:
                tail = ('为可疑点（|r| 在 2~3 之间），本次保留在拟合中；'
                        '如认为该点测量有误，可在表中勾选「剔除」后重算。')
            rb.para(['第 %d 号数据点（%s）的学生化残差 ' % (o['index'], o['label']),
                     ('t', 'r', ITALIC), ' = %s，' % ('%.2f' % o['r']), tail])

    # ---- 3.1.4 剔除后的工作曲线
    rb.heading('3.1.4 剔除离群点后的工作曲线', 3)
    if _is_pchip(fit):
        rb.para('剔除离群点后重新作保形插值，结果如图%d所示。' % fig_no)
        rb.figure(png_refit, caption='图%d  剔除离群点后的折射率-%s保形插值'
                  % (fig_no, x_name), width_cm=11.5)
        fig_no += 1
        rb.para([('t', 'R^{2}', ITALIC),
                 ' = %s（三次拟合，仅用于离群点判断），较剔除前（%s）显著提升；'
                 % (k(fit['r2'], 4), k(fit_all['r2'], 4)),
                 '工作曲线为经过保留下来的标准点的保形三次插值，后续反解以此为准。'])
    else:
        rb.para('将上述离群点剔除后重新进行%s拟合，'
                '结果如图%d所示。' % ('三次' if _fit_deg(fit) >= 3 else '二次',
                                     fig_no))
        rb.figure(png_refit, caption='图%d  剔除离群点后的折射率-%s回归曲线'
                  % (fig_no, x_name), width_cm=11.5)
        fig_no += 1
        _write_fit_result(rb, fit)
        rb.para([('t', 'R^{2}', ITALIC), ' = %s，较剔除前（%s）显著提升。'
                 % (k(fit['r2'], 4), k(fit_all['r2'], 4)),
                 '后续气、液相组成的计算即以此曲线为准。'])
        _fit_note(rb, fit)
    return fig_no, tbl_no


# ---------------------------------------------------------------- 3.2 相图
def _sec_boiling(rb, analysis, rows, azeo, png_phase, fig_no, tbl_no, cfg=None):
    fit = analysis['curve']['fit']
    mode = analysis['mode']
    actual = _read_counts(analysis)[1]   # 口径与 2.2 同源，见 _read_counts
    rep = actual or _rep(cfg, 'boil_rep', phase.BOIL_REP_DEFAULT)
    # 气、液两侧各占一列组：6 列读数已经吃满正文宽，再多就只列 2 组
    cols = min(rep, 2 if actual >= 4 else MAX_REP_COLS)
    extra = max(0, actual - cols)
    tbl_no += 1
    rb.heading('3.2 沸点和两相成分的测定', 2)
    rb.heading('3.2.1 原始数据记录', 3)
    n_eth_side = len([r for r in rows if r['v_ethanol'] == 20])
    boil_note = ''
    if rep > 1:
        boil_note = ('（平行读数分别反推后取平均，表2 只列出前 %d 次）' % cols
                     if cols < rep or extra else '（平行读数分别反推后取平均）')
    rb.para('沸点与两相折射率的原始数据列于表2，其中前 %d 组为往 20 mL 乙醇中'
            '依次加入环己烷，其余各组为往 20 mL 环己烷中依次加入乙醇。'
            '气相与液相的折射率%s%s。'
            % (n_eth_side, _rep_word(rep), boil_note))
    rows3 = []
    for r in rows:
        ng = _read_raw(r, 'n_g_raw', 'n_g')
        nl = _read_raw(r, 'n_l_raw', 'n_l')
        line = [_vol(r['v_ethanol']), _vol(r['v_cyclohexane'])]
        line += _n_cells(ng, cols)
        line += _n_cells(nl, cols)
        line += [k(r['T_c'], 2),
                 k(r['p_kpa'], 1) if r['p_kpa'] is not None else '—']
        rows3.append(line)
    headers = [_cell(('V_{乙醇}', ITALIC), '/mL'),
               _cell(('V_{环己烷}', ITALIC), '/mL')]
    for j in range(1, cols + 1):
        headers.append(_n_head('n_{g}', j, cols))
    for j in range(1, cols + 1):
        headers.append(_n_head('n_{l}', j, cols))
    headers += [_cell(('T', ITALIC), ' / ℃'), _cell(('p', ITALIC), ' / kPa')]
    # 列宽总和 = 16.0 cm（正文宽）：读数列越多，体积列让得越多。
    # 表头 'V_{环己烷}/mL' 需要 2.4 cm、'T / ℃'/'p / kPa' 需要 1.75 cm。
    n_cols = 2 * cols
    vw = 2.4
    n_w = round((16.0 - 2 * vw - 3.5) / n_cols, 3)
    widths = [vw, vw] + [n_w] * n_cols + [1.75, 1.75]
    widths[1] = round(widths[1] + (16.0 - sum(widths)), 2)   # 收尾凑满 16 cm
    rb.caption('表2  沸点-成分测定原始数据')
    rb.table(headers, rows3, widths_cm=[round(w, 2) for w in widths],
             keep_together=False)
    notes = []
    if extra:
        notes.append('个别读数超过 %d 次，未单列的读数已并入平均值' % cols)
    elif cols < rep:
        notes.append('表定读数 %d 次，表中列出前 %d 次' % (rep, cols))
    if rep > 1 and any(max(len(_read_raw(r, 'n_g_raw', 'n_g')),
                           len(_read_raw(r, 'n_l_raw', 'n_l'))) < rep
                       for r in rows):
        notes.append('「—」表示该相未读满 %d 次，表3 的平均值按实际读数计算' % rep)
    if notes:
        rb.para('注：%s。' % '；'.join(notes))

    rb.heading('3.2.2 沸点-成分相图的绘制', 3)
    tail = ('平行读数分别反推后取平均，作为该相的组成。'
            '将表2按气相组成从小到大重新排列成表3，'
            '温度换算为开尔文（%s）。')
    if rep <= 1:
        tail = tail.replace('平行读数分别反推后取平均，作为该相的组成。',
                            '每个组成的气、液两相各读一次折射率，直接反推为该相组成。')
    # 表2 气压列的措辞必须与数据一致：只写真正逐条记录过的大气压；
    # 内核不做气压校正（T_K 就是 T_c + 273.15 的实测值），缺写的行印「—」，
    # 正文如实说明未逐条记录、沸点按实测值使用。
    ps = [r['p_kpa'] for r in rows if r.get('p_kpa') is not None]
    p_miss = [i + 1 for i, r in enumerate(rows) if r.get('p_kpa') is None]
    if not ps:
        p_word = '各次测量的大气压未逐条记录，沸点按实测值使用，不作压力校正'
    elif not p_miss and max(ps) - min(ps) < 0.05:
        p_word = '各次测量的大气压均为 %s kPa' % k(ps[0], 1)
    elif not p_miss:
        p_word = ('各次测量的大气压在 %s~%s kPa 之间微小变化，可忽略其影响'
                  % (k(min(ps), 1), k(max(ps), 1)))
    else:
        p_word = ('第 %s 次测量未记录大气压，表2 对应位置记为「—」；'
                  '沸点按实测值使用，不作压力校正'
                  % '、'.join(str(i) for i in p_miss))
    tail = tail % p_word
    # 「取剔除离群点后的拟合值」只在真的有剔除时才能写（3.1.4 才会出现）；
    # 一个点都没剔时如实写拟合来源。
    fit_src = ('取剔除离群点后的拟合值' if analysis['curve'].get('removed')
               else '取全部标准点的拟合值（未剔除离群点）')
    if _is_pchip(fit):
        rb.para('为了得到沸点与气、液两相组成的关系，需把折射率换算为组成。'
                '工作曲线为保形三次插值（单调），按组成反解时用数值求根，'
                '根唯一；' + tail)
    elif _fit_deg(fit) >= 3:
        rb.para('为了得到沸点与气、液两相组成的关系，需把折射率换算为组成。'
                '工作曲线为三次多项式，按组成反解即解三次方程：', keep_next=True)
        rb.equation(r'Dx^{3}+Ax^{2}+Bx+C=n')
        rb.para(['其中 ', ('t', 'D', ITALIC), '、', ('t', 'A', ITALIC), '、',
                 ('t', 'B', ITALIC), '、', ('t', 'C', ITALIC),
                 ' %s，取 [0,1] 内的实根；' % fit_src + tail])
    else:
        rb.para('为了得到沸点与气、液两相组成的关系，需把折射率换算为组成。'
                '将工作曲线按组成反解（取 [0,1] 内的根，舍去另一个根）：',
                keep_next=True)
        rb.equation(r'x=\frac{-B-\sqrt{B^{2}-4A(C-n)}}{2A}')
        rb.para(['其中 ', ('t', 'A', ITALIC), '、', ('t', 'B', ITALIC), '、',
                 ('t', 'C', ITALIC), ' %s；' % fit_src + tail])
    tbl_no += 1
    srt = sorted(rows, key=lambda r: (r['wg'] if np.isfinite(r['wg']) else 9))
    rows4 = []
    for j, r in enumerate(srt):
        rows4.append([str(j + 1),
                      k(r['n_g'], 4) if np.isfinite(r['n_g']) else '—',
                      k(r['n_l'], 4) if np.isfinite(r['n_l']) else '—',
                      k(r['wg'], 4) if np.isfinite(r['wg']) else '—',
                      k(r['wl'], 4) if np.isfinite(r['wl']) else '—',
                      k(r['T_K'], 2) if r['T_K'] else '—'])
    rb.caption('表3  沸点-成分测定最终数据')
    rb.table(['序号', 'n_{g}', 'n_{l}', 'x_{g}', 'x_{l}', 'T_{b} / K'],
             rows4, widths_cm=[1.6, 2.5, 2.5, 2.5, 2.5, 2.8],
             keep_together=False)
    rb.para('根据表3绘制沸点-成分相图，数据点之间用弧长参数化的保形三次插值'
            '（PCHIP）连接，结果如图%d所示。' % fig_no)
    cap = '图%d  环己烷-乙醇体系的沸点-成分相图' % fig_no
    if azeo.get('ok'):
        cap += '（星号为最低恒沸点 %s K，乙醇质量分数 %s）' % (
            k(azeo['T_K'], 2), k(azeo['w'], 3))
    rb.figure(png_phase, caption=cap, width_cm=12.5)
    fig_no += 1
    rb.para('由图%d可见，液相线与气相线在最低点相遇，'
            '说明环己烷-乙醇体系是具有最低恒沸点的双液系；'
            '在环己烷一侧（左支）气相组成大于液相组成，'
            '在乙醇一侧（右支）正好相反。' % (fig_no - 1))

    rb.heading('3.2.3 最低恒沸点', 3)
    if not azeo.get('ok'):
        rb.para('数据不足以定位恒沸点：%s' % azeo.get('reason', ''))
        return fig_no, tbl_no
    rb.para('恒沸点由两支平滑曲线的交点（气相组成 = 液相组成）读取，结果为：')
    x_name = '质量比 m(乙醇)/m(环己烷)' if mode == 'ratio' else '乙醇质量分数'
    rb.para([('t', 'T', ITALIC), ' = %s K，%s = (%s)。'
             % (k(azeo['T_K'], 2), x_name, pm(azeo['w'], azeo['sigma_w']))])
    rb.para([('t', 'σ_{x}', ITALIC), ' = %s，由折射率读数误差经工作曲线反解放大得到。'
             '恒沸点附近两支曲线都较平缓，组成的微小变化对应的折射率变化很小，'
             '因此组成的不确定度较大。' % k(azeo['sigma_w'], 4)])

    lit_T = analysis.get('lit_T_K')
    lit_x = analysis.get('lit_x')
    if lit_x is not None:
        lit_name = '质量比' if mode == 'ratio' else '乙醇质量分数'
        dev = analysis.get('deviation')
        rb.para('文献^{[3]}给出该体系的最低恒沸点为 %s K、%s %s；'
                '本实验测得 %s K、(%s)，温度相差 %s K，组成%s约 %s%%。'
                % (k(lit_T, 2), lit_name, k(lit_x, 4),
                   k(azeo['T_K'], 2), pm(azeo['w'], azeo['sigma_w']),
                   k(azeo['T_K'] - lit_T, 2), _dev_word(dev),
                   pct(abs(dev) * 100) if dev is not None else '—'))
    return fig_no, tbl_no

# ---------------------------------------------------------------- 4 结果与结论
def _sec_results(rb, analysis):
    curve = analysis['curve']
    azeo = analysis['azeotrope']
    rows = analysis['rows']
    rb.heading('4.1 实验结果', 2)
    if _is_pchip(curve['fit']):
        lead = ['本实验由称量法建立环己烷-乙醇体系的折射率-组成标准工作曲线'
                '（保形三次插值）；三次拟合（仅用于离群点判断）的 ']
    else:
        lead = ['本实验由称量法建立环己烷-乙醇体系的折射率-组成标准工作曲线，'
                '%s拟合的 ' % _fit_name(curve['fit'])]
    segs = lead + [('t', 'R^{2}', ITALIC),
                   ' = %s；' % k(curve['fit']['r2'], 4),
                   '用回流冷凝法测定了 %d 个组成的沸点及气、液两相折射率，'
                   '绘制了体系的沸点-成分图。' % len(rows)]
    pure_eth = next((r for r in rows if r['v_ethanol'] == 20 and r['v_cyclohexane'] == 0), None)
    pure_cyc = next((r for r in rows if r['v_cyclohexane'] == 20 and r['v_ethanol'] == 0), None)
    if pure_eth and pure_cyc:
        segs += [
            '测得纯乙醇沸点 %s ℃、纯环己烷沸点 %s ℃。'
            % (k(pure_eth['T_c'], 2), k(pure_cyc['T_c'], 2)),
        ]
    if azeo.get('ok'):
        x_name = '质量比 m(乙醇)/m(环己烷)' if analysis['mode'] == 'ratio' \
            else '乙醇质量分数'
        segs += [
            '体系的最低恒沸点为 ', ('t', 'T', ITALIC), ' = %s K，' % k(azeo['T_K'], 2),
            '恒沸混合物的%s为 (%s)。' % (x_name, pm(azeo['w'], azeo['sigma_w'])),
        ]
        if analysis.get('deviation') is not None:
            dev = analysis['deviation']
            segs += [
                '与文献值（恒沸点 %s K、乙醇质量分数 %s）相比，'
                '温度相差 %s K，组成%s约 %s%%。'
                % (k(analysis['lit_T_K'], 2), k(analysis['lit_w'], 4),
                   k(azeo['T_K'] - analysis['lit_T_K'], 2),
                   _dev_word(dev), pct(abs(dev) * 100)),
            ]
    rb.para(segs)
    dev = analysis.get('deviation')
    if dev is not None and abs(dev) < 0.02:
        rb.para('恒沸组成与文献值相差约 %s%%，在不确定度范围内一致。'
                '组成的不确定度主要来自折射率读数经工作曲线反解的放大；'
                '样品与工作曲线的温度差也会带来系统偏差。'
                % pct(abs(dev) * 100))
    elif dev is not None:
        rb.para('恒沸组成较文献值%s，主要与多轮沸腾引起的分馏漂移有关：'
                '乙醇更易挥发，母液逐渐富环己烷。组成的不确定度主要来自折射率'
                '读数经工作曲线反解的放大；样品与工作曲线的温度差也会带来系统偏差。'
                % _dev_word(dev))


def _sec_conclusion(rb, analysis):
    azeo = analysis['azeotrope']
    curve = analysis['curve']
    rb.heading('4.2 实验结论', 2)
    n_rm = len(curve.get('removed') or [])
    if _is_pchip(curve['fit']):
        lead = ['本实验用称量法配制系列组成的环己烷-乙醇溶液，建立了'
                '折射率-组成标准工作曲线（保形三次插值；三次拟合仅用于'
                '离群点判断，']
    else:
        lead = ['本实验用称量法配制系列组成的环己烷-乙醇溶液，建立了'
                '折射率-组成标准工作曲线（%s拟合，' % _fit_name(curve['fit'])]
    segs = lead + [
        ('t', 'R^{2}', ITALIC),
        ' = %s%s）；' % (k(curve['fit']['r2'], 4),
                        '，剔除 %d 个离群点' % n_rm if n_rm else ''),
        '用回流冷凝法测定了 %d 个组成的沸点与气、液两相折射率，'
        '绘制了体系的沸点-成分图。' % len(analysis['rows']),
    ]
    if azeo.get('ok'):
        x_name = '质量比 m(乙醇)/m(环己烷)' if analysis['mode'] == 'ratio' \
            else '乙醇质量分数'
        p = _pressure(analysis['rows'])
        segs += [
            '测得%s体系的最低恒沸点为 %s K，恒沸混合物的%s为 (%s)，'
            '并与文献值作了比较。'
            % ((('%s kPa 下' % k(p, 1)) if p is not None else ''),
               k(azeo['T_K'], 2), x_name, pm(azeo['w'], azeo['sigma_w'])),
        ]
    dev = analysis.get('deviation')
    if dev is not None and abs(dev) < 0.02:
        segs += ['恒沸点与文献值接近，恒沸组成也在不确定度范围内一致。']
    elif dev is not None:
        segs += ['恒沸点与文献值接近，恒沸组成%s，主要与分馏漂移有关。'
                 % _dev_word(dev)]
    rb.para(segs)
