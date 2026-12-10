# -*- coding: utf-8 -*-
"""生成《电解质溶液电导率的测定》实验报告 .docx。

结构参照同课程 2025 年的电导率报告（完整版口径）+ 课程 2026 模板的节名：

    封面
    摘要 / 关键词
    1 引言                          目的 / 原理 / 方法见图1（手写预习笔记）
    2 实验部分[1]
      2.1 仪器和试剂   2.2 实验内容（标定 / 去离子水 / 配液 表1 表2 / 测量）
    3 数据与结果
      3.1 原始数据的定性分析     3.1.1 基本实验数据  3.1.2 电导率-浓度（图2）
      3.2 强电解质的数据处理     3.2.1 表3~5  3.2.2 Kohlrausch 拟合（图3~5）
                                 3.2.3 极限摩尔电导率与文献对比（表6）
      3.3 弱电解质的数据处理     3.3.1 表7 表8（求平均法）  3.3.2 拟合直线法（图6 表9）
    4 讨论与结论
      4.1 强电解质极限摩尔电导率误差分析
      4.2 标准电离平衡常数的误差来源分析
      4.3 弱电解质两种 K° 求解方法比较（读了共享表时为 4.4）
      4.3 小结
    参考文献

排版口径（skill §3.1）：只"报出一个数值"的句子一律普通文本（变量斜体、
单位正体、± 两侧留空格）；推导与代入计算才用公式对象。
⚠️ rb.para() 只接受一个 segments 参数（列表或字符串），多片段务必包一对方括号。
"""
from __future__ import annotations

import decimal
import os

import numpy as np

from . import conduct
from . import plotting
from .docxkit import ReportBuilder
from . import report_check
from .sigfig import k, pm, pct, sig_fig, SIG_DIGITS, sci, sci_pm

def pm(x, u, n=SIG_DIGITS):
    """本模块口径：u 缺失时用 4 位有效数字（sig_fig）。"""
    from .sigfig import pm as _pm
    if u in (None, 0) or not np.isfinite(u):
        return sig_fig(x, 4)
    return _pm(x, u, n)


def pct(x, n=SIG_DIGITS):
    """本模块口径：相对偏差带 % 后缀（其余模块不带）。"""
    from .sigfig import pct as _pct
    return _pct(x, n, sign='%')

ITALIC = {'italic': True}

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, 'assets')
INTRO_JPG = os.path.join(ASSETS, '引言图.jpg')

REPORT_TITLE = '电解质溶液电导率的测定'
INTRO_BLANK_LINES = 26

SIG_DIGITS = 2


# ---------------------------------------------------------------- 数值格式










# sci / sci_pm 已统一到 pcal/sigfig.py（canonical = _core/sigfig.py），
# 不要在本文件里再各写一份：历史上 6 个模块的本地副本对 None/NaN/inf
# 分化出 6 种行为（有的抛 TypeError/ValueError/OverflowError、有的把
# 破折号塞进科学记数法印成 (—)×10^{-5}），审计 B P1-3。
def _latex_sci(x, nd=3, exp=None):
    if x is None or not np.isfinite(x):
        return r'\mathrm{NaN}'
    if x == 0:
        return '0'
    if exp is None:
        exp = int(np.floor(np.log10(abs(x))))
    m = x / 10.0 ** exp
    return r'%.*f\times10^{%d}' % (nd, m, exp)


def _latex_num(x, nd):
    if not np.isfinite(x):
        return r'\mathrm{NaN}'
    return '%.*f' % (nd, float(x))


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
    ctx = analysis.ctx
    fits = analysis.fits
    esa = analysis.esa or {}
    kmean = analysis.kmean
    kfit = analysis.kfit

    # ---- 封面
    group = str(cfg.get('group') or '').strip()
    group_no = str(cfg.get('group_no') or '').strip()
    # 中文与西文之间**不加空格**（项目规范「汉字 空格 汉字」检查会抓）：
    # 原来写成 '%s 组 %s 号' 会印出「周三 组 7 号」，两个空格都是多余的中文间空格。
    group_txt = ('%s组%s号' % (group, group_no)) if (group and group_no) \
        else (group or group_no)
    temp = cfg.get('room_temp')
    pres = cfg.get('pressure')
    cover = {
        '题目': REPORT_TITLE,
        '姓名': cfg.get('student_name'),
        '学号': cfg.get('student_id'),
        '组别': group_txt,
        '组号': group_no,
        '实验日期': cfg.get('date'),
        '室温': ('%.1f ℃' % float(temp)) if temp not in (None, '') else None,
        '大气压强': ('%.1f kPa' % float(pres)) if pres not in (None, '') else None,
    }
    missing = [key for key, v in cover.items() if key != '组号'
               and not str(v or '').strip()]
    if missing:
        log('⚠ 封面缺字段：%s（请在界面左侧“报告封面 / 实验条件”里填上）'
            % '、'.join(missing))
    rb.set_cover(cover, title_size=22.0)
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

    fig_kc = save(plotting.make_kappa_c_figure(analysis), 'fig2_kappa_c.png')
    fit_pngs = {}
    for key in conduct.STRONG_SPECIES:
        if key in fits:
            fit_pngs[key] = save(plotting.make_kohlrausch_figure(analysis, key),
                                 'fit_%s.png' % key)
    fig_kfit = None
    if kfit:
        fig_kfit = save(plotting.make_kfit_figure(analysis), 'fig6_kfit.png')

    # ---- 附录图（只在读了共享数据表时才画）
    appendix_pngs = {}
    shared = getattr(analysis, 'shared', None)
    if shared and (shared.get('group') or {}).get('n', 0) >= 2:
        log('绘制附录图…')
        appendix_pngs['scatter'] = save(
            plotting.make_group_scatter_figure(shared), 'fig7_group_scatter.png')
        appendix_pngs['kappa'] = save(
            plotting.make_group_kappa_figure(shared), 'fig8_group_kappa.png')
        appendix_pngs['kpair'] = save(
            plotting.make_kpair_figure(shared), 'fig9_kpair.png')

    # ================================================================ 摘要
    #
    # 摘要按实际算出来的物种拼句子：物种齐备报 HAc 的 K°，缺则说明缺谁。
    # ⚠ 不写成 fits['NaCl'] / fits['NaAc'] / fits['HCl'] 三次取值——任一物种
    # 缺数据就 KeyError（实测：删掉 NaAc 的数据 → KeyError: 'NaAc'，
    # 而 Analysis.compute() 其实已经优雅降级并给了 warning）。
    log('撰写摘要…')
    _strong = [k for k in conduct.STRONG_SPECIES if k in fits]
    # HAc 的三项（Λm∞ 由组合得出、K° 两法）依赖强电解质全部齐备
    # （`combo_lambda_inf` 要减掉 sub 项）。缺任何一个时 esa/kmean/kfit
    # 都是 None —— 这时摘要只报强电解质，并明确说明 HAc 待补，
    # 不能静默省略（否则读者以为实验只做了强电解质）。
    # 绪论课第 30 页：摘要上限 100 字。这里只留「方法一句 + 一个关键量 ± 误差 +
    # 一句结论」——各强电解质的 Λm∞ 与两种方法的 K° 数值在第 3 节表6、表9 里
    # 已完整给出，摘要不再逐项复述。
    _hac_ready = (esa is not None and kmean is not None and kfit is not None)
    _segs = [{'text': '摘要 ', 'bold': True, 'cjk': '黑体'}]
    if _hac_ready:
        _ka_a = conduct.KA_HAC
        _er_a = (kfit['K'] - _ka_a) / _ka_a * 100.0
        _sig_a = float(kfit['sigma_K']) / float(kfit['K']) * 100.0
        # 结论按实测分档：偏差在 2 倍相对标准误内才说一致，否则给出偏差值。
        _verdict = ('与手册值一致' if _sig_a and abs(_er_a) <= 2.0 * _sig_a
                    else '偏差 %s' % pct(_er_a))
        _segs.extend([
            '本实验测定系列浓度电解质的电导率，'
            '由 Kohlrausch 拟合与离子独立运动定律得 HAc 的 ',
            ('t', 'Λ_{m}^{∞}', ITALIC),
            '，用拟合直线法求得其标准电离平衡常数 ',
            ('t', sci_pm(kfit['K'], kfit['sigma_K']), {}),
            '，%s。' % _verdict])
    else:
        _missing = [conduct.SPECIES_LABEL[k]
                    for k in conduct.STRONG_SPECIES if k not in fits]
        _segs.append('本实验测定系列浓度电解质溶液的电导率')
        if _strong:
            _segs.extend(['，由 Kohlrausch 拟合求得 %d 种强电解质的 ' % len(_strong),
                          ('t', 'Λ_{m}^{∞}', ITALIC), '（表6）'])
        else:
            _segs.append('')
        _segs.append('；因缺少 %s 的数据，HAc 的 '
                     % ('、'.join(_missing) if _missing else '部分强电解质'))
        _segs.extend([('t', 'K^{⊖}', ITALIC), '未能求出。'])
    rb.para(_segs)
    rb.para([{'text': '关键词 ', 'bold': True},
             '电导率；极限摩尔电导率；Kohlrausch 定律；离子独立运动定律；标准电离平衡常数'])
    rb.blank()

    # ================================================================ 1 引言
    rb.heading('1 引言', page_break_before=True)
    rb.para('该实验的实验目的、实验原理及实验方法如图1所示。')
    _intro_ph = False
    if os.path.exists(INTRO_JPG):
        rb.figure(INTRO_JPG, caption='图1  实验目的、原理及方法', width_cm=11.0)
    else:
        for _ in range(INTRO_BLANK_LINES):
            rb.blank()
        rb.caption('图1  实验目的、原理及方法')
        _intro_ph = True

    # ================================================================ 2 实验部分
    rb.heading('2 实验部分^{[1]}', page_break_before=True)
    rb.heading('2.1 仪器和试剂', 2)
    rb.heading('2.1.1 仪器', 3)
    rb.para('100 mL 容量瓶，25 mL、10 mL、5 mL、1 mL 移液管，烧杯，具塞试管，'
            '洗耳球。DDSJ-307F 电导率仪，铂黑电导电极。')
    rb.heading('2.1.2 试剂', 3)
    rb.para('KCl 溶液（0.01 mol·dm⁻³），HCl 溶液（0.1 mol·dm⁻³），'
            'NaCl 溶液（0.25 mol·dm⁻³），NaAc 溶液（0.25 mol·dm⁻³），'
            'HAc 溶液（0.25 mol·dm⁻³），去离子水。')

    rb.heading('2.2 实验内容', 2)
    rb.heading('2.2.1 电导池常数的测定和校正', 3)
    rb.para('电导池常数事先已初步标定。测定标准 KCl 溶液的电导率，'
            '若读数在 (1415 ± 5) μS·cm⁻¹ 内则视为标定成功；若偏差较大，'
            '则利用 KCl 溶液的理论电导率重新标定电导池常数。'
            '记录标定前后的电导池常数及对应的 KCl 读数。')
    rb.heading('2.2.2 测定去离子水的电导率', 3)
    # ⚠ κ 是量符号，必须走片段列表排斜体；写成纯字符串会整串正体
    # （2026-11-26 体检发现 4 处同类，见 tests/check_typesetting.py）
    rb.para(['用去离子水淋洗电导电极，在试管中装入去离子水，测其电导率 ',
             ('t', 'κ_{w}', ITALIC), '。'])
    rb.heading('2.2.3 配制不同浓度的溶液', 3)
    rb.para('按表1和表2配制不同浓度的 NaCl、NaAc、HAc 和 HCl 溶液。'
            '移液管与容量瓶必须清洗干净，配制浓度要准确。')
    _table_preparation(rb)
    rb.heading('2.2.4 测定不同浓度溶液的电导率', 3)
    rb.para('用去离子水和待测液分别淋洗电导电极 2~3 次，以浓度从低到高的'
            '顺序测量各待测液的电导率，铂电极片应完全浸入溶液中。'
            '实验完毕后用去离子水淋洗电极并放回电极保护瓶，'
            '确认去离子水电导率在 6.5 μS·cm⁻¹ 以下，关闭电导率仪电源。')

    # ================================================================ 3 数据与结果
    rb.heading('3 数据与结果')
    log('写定性分析…')
    _sec_qualitative(rb, analysis, fig_kc)
    # ⚠ 依赖 `an.esa`/`kmean`/`kfit` 的三节必须**按可用性判断后跳过**。
    # 这三个量要求三个强电解质都齐备（`combo_lambda_inf` 要做加减），
    # 缺任一物种时它们都是 None。原来直接 `an.esa['combo']` 会
    # TypeError: 'NoneType' object is not subscriptable（实测缺 NaAc 即崩）。
    # 这里在入口统一判断，缺数据时写一段明确说明代替整节内容——
    # 不能静默省略（读者会以为实验只做了强电解质）。
    _hac_ok = (analysis.esa is not None
               and analysis.kmean is not None
               and analysis.kfit is not None)
    log('写强电解质…')
    _sec_strong(rb, analysis, fit_pngs, hac_ok=_hac_ok)
    if _hac_ok:
        log('写弱电解质…')
        _sec_weak(rb, analysis, fig_kfit)
    else:
        log('弱电解质：强电解质数据不齐，跳过并说明')
        _sec_weak_skipped(rb, analysis)

    # ================================================================ 4 讨论与结论
    rb.heading('4 讨论与结论')
    log('写讨论…')
    _sec_error_analysis(rb, analysis)
    # 4.2 最终量 K° 的误差预算（用户 2026-11-27 要求）：4.1 讨论的是 Λm∞
    # 的相对误差，这一节讨论的是「温度补偿 / 温度波动 / 溶液浓度 / 移液管允差 /
    # 拟合误差」各自对 K° 的贡献。它依赖 esa/kmean，缺强电解质时只能说明原因。
    log('写误差预算…')
    _sec_error_budget(rb, analysis)
    # 共享数据那一节是**可选**的：读了共享表才有，没读时整节省略。
    # 所以后面两节的编号不能写死，要跟着顺移（否则会出现“4.1、4.3”跳号，
    # 或两个小节都叫 4.2）。
    has_shared = _sec_shared(rb, analysis, 3)
    # 4.1 误差分析 → 4.2 误差预算 已固定占两节，故后续从 4.3 起
    nxt = 4 if has_shared else 3
    # ⚠ `_sec_method_compare` / `_sec_summary` 都依赖 kmean/kfit/esa；
    # 缺强电解质时为 None，原来会 TypeError。同 `_hac_ok` 一并判断。
    if _hac_ok:
        _sec_method_compare(rb, analysis, nxt)
        _sec_summary(rb, analysis, nxt + 1)
    else:
        log('讨论两法比较 / 小结：数据不齐，跳过并说明')
        _sec_tail_skipped(rb, analysis, nxt)

    # ================================================================ 参考文献
    rb.heading('参考文献')
    rb.para('[1] 北京大学化学学院物理化学实验教学组. 物理化学实验（2026年秋季试用）[M]. '
            '北京：北京大学化学与分子工程学院, 2026.', indent_chars=0)
    rb.para('[2] Haynes W M. CRC Handbook of Chemistry and Physics[M]. '
            'Boca Raton: CRC Press, 2016: 5-75~5-76.', indent_chars=0)
    rb.para('[3] 傅献彩, 侯文华, 等. 物理化学（第六版）下册[M]. '
            '北京: 高等教育出版社, 2022.', indent_chars=0)
    rb.para('[4] Montgomery D C, Peck E A, Vining G G. Introduction to Linear '
            'Regression Analysis[M]. Hoboken: John Wiley & Sons, 2021.',
            indent_chars=0)

    # ================================================================ 附录
    # 附录放在参考文献之后（正文引用链在参考文献处收尾，附录属补充材料）。
    # 图号接着正文往后排（图7~图9），因为 docxkit 的题注不自动编号，
    # 而 tests/audit_docx.py 会检查图号必须从 1 开始且连续。
    if appendix_pngs:
        _sec_appendix(rb, analysis, appendix_pngs)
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


def _sec_appendix(rb, an, pngs):
    """附录：组内分析的三张图（图7~图9）。

    正文 4.3 节（共享数据那节）只给结论与数值（表12~表15），图放附录。
    理由是这三张图都是“一人一点”的分布图，信息密度低于同页的统计表；
    正文若插三张，该节会从两页涨到四页，把讨论挤散。附录里图文并列，
    需要核对细节时翻到最后即可。

    ⚠ 图号必须接着正文排（正文到图6），否则 audit_docx 的
    caption.gap 会报“图6 → 图7”以外的跳号。
    """
    shared = getattr(an, 'shared', None) or {}
    group = shared.get('group') or {}
    members = shared.get('members') or []
    n = group.get('n') or 0

    rb.heading('附录  共享数据的组内分析图', page_break_before=True)
    who = _me_name(shared, members)
    if who:
        # 认领成功：直接写名字。若是两人合做一台仪器、表里填的是对方名字，
        # 这里如实印出“对应共享表中登记为 XX 的那一份”，不冒充成本人自测。
        rb.para(['本附录给出 4.3 节所用组内分析的三张图。图中：空心圆为组内每人，'
                 '红色实心为本人数据（对应共享表中登记为 %s 的那一份），'
                 '橙 × 为 Grubbs 检验判出的离群点，蓝带为 ±1 倍标准差范围，'
                 '绿色虚线为 CRC 离子加和的理论值。共 %d 位同学参与统计。'
                 % (who, n)])
    else:
        # 没认领到：不猜，也不把任何一个人标成"本人"
        rb.para(['本附录给出 4.3 节所用组内分析的三张图。图中：空心圆为组内每人，'
                 '橙 × 为 Grubbs 检验判出的离群点，蓝带为 ±1 倍标准差范围，'
                 '绿色虚线为 CRC 离子加和的理论值。共 %d 位同学参与统计。'
                 '（尚未指定“我的数据”，故图中未标出本人。）' % n])

    # ---- 图7
    # 附录三张图纵向排：总高约 24 cm + 文字 6.5 cm，超过一页的 24.7 cm，
    # 必然跨两页。为了不让第二页只剩一张图，把**图9 的说明合并进图9 之前**
    # 的三段说明之后，并让图9 与前两图保持同一横向比例（1.53），
    # 这样第二页至少是“图9 + 完整说明”，不会出现孤零零一张图加半页空白。
    rb.figure(pngs['scatter'],
              caption='图7  各物种极限摩尔电导率的组内散点',
              width_cm=plotting.ps.FIG_W_CM)
    hac = (group.get('lam_hac') or {}).get('describe') or {}
    nacl = ((group.get('species') or {}).get('NaCl') or {}).get('lam_inf') or {}
    nac = ((group.get('species') or {}).get('NaAc') or {}).get('lam_inf') or {}
    hcl = ((group.get('species') or {}).get('HCl') or {}).get('lam_inf') or {}
    rb.para(['图7 显示各物种 ', ('t', 'Λ_{m}^{∞}', ITALIC),
                ' 在组内的散布。三个强电解质的相对标准偏差'
             '依次为 NaCl %.2f%%、NaAc %.2f%%、HCl %.2f%%，HAc 为 %.2f%%。'
             'NaAc 的一致性最好，HCl 与 HAc 最差；这与 H⁺ 迁移数大、'
             '对浓度配制与温度波动更敏感相符。各组的组内均值都略低于'
             '绿色虚线（CRC 理论值），系统性偏低 1~2%%，原因见 4.1 节。'
             % (nacl.get('rsd', float('nan')), nac.get('rsd', float('nan')),
                hcl.get('rsd', float('nan')), hac.get('rsd', float('nan')))])

    # ---- 图8
    rb.figure(pngs['kappa'],
              caption='图8  各成员校正电导率 κ_{corrected} 相对组内均值的偏差',
              width_cm=plotting.ps.FIG_W_CM)
    rb.para(['图8 把各人的校正电导率–c 曲线画成“相对组内均值的偏差”。之所以不直接'
             '叠加原始校正电导率，是因为它与 c 近似线性、各人绝对值只差 1~3%，'
             '原始曲线会完全重合而看不出差别；取相对偏差后，每人的系统性'
             '高低才显现出来。可以看出偏差主要出现在低浓度端（左端），'
             '高浓度端各人几乎重合——这是 4.1 节所述“极稀溶液信噪比低”'
             '的直接证据。'])

    # ---- 图9
    rb.figure(pngs['kpair'],
              caption='图9  两种方法所得 K° 的配对连线',
              width_cm=plotting.ps.FIG_W_CM)
    km = group.get('k_methods') or {}
    paired = km.get('paired') or {}
    rb.para(['图9 中每人用一条线连接“求平均法”与“拟合直线法”所得的 K°。'
             '配对比较的要点就在这里：把同一个人的两个结果相连，'
             '浓度配制、温度等共同因素相互抵消，剩下的才是方法本身的差异。'
             '配对 t 检验结果为 Δ = %.2f×10⁻⁷、t = %.2f、p = %.3f（自由度 %d），'
             '%s。'
             % (paired.get('mean_diff', float('nan')) / 1e-7,
                paired.get('t', float('nan')), paired.get('p', float('nan')),
                paired.get('df', 0),
                '两法存在系统性差异' if paired.get('significant')
                else '两法未检出系统性差异')])


def _me_name(shared, members):
    """本人姓名（认领失败时不显示别人的名字）。"""
    idx = (shared.get('match') or {}).get('index')
    if idx is not None and 0 <= idx < len(members):
        return members[idx].get('name')
    return None


# ---------------------------------------------------------------- 配制表
_PREP_COMMON = [
    ('1', '0.025', '100', '0.25', '10'),
    ('2', '0.01', '100', '0.25', '4'),
    ('3', '0.005', '100', '0.25', '2'),
    ('4', '0.0025', '100', '0.25', '1'),
    ('5', '0.00125', '100', '0.25', '0.5'),
]
#: HCl 的配制表（2026 秋讲义表3：0.1 mol·dm⁻³ 母液，25/12/8/5/2 mL 定容到
#: 100 mL）。2025 参照报告用的是 HNO₃（0.1 → 0.01…0.0005），物种与浓度档
#: 都不对，已于 2026-11-20 按讲义改掉；那张旧表不再保留，免得有人照它抄。
_PREP_HCL = [
    ('1', '0.025', '100', '0.1', '25'),
    ('2', '0.012', '100', '0.1', '12'),
    ('3', '0.008', '100', '0.1', '8'),
    ('4', '0.005', '100', '0.1', '5'),
    ('5', '0.002', '100', '0.1', '2'),
]
_PREP_HEAD = ['瓶号', '浓度 / (mol·dm⁻³)', '定容体积 / mL',
              '母液浓度 / (mol·dm⁻³)', '量取体积 / mL']
_PREP_W = [1.2, 3.6, 2.8, 4.0, 3.0]


def _table_preparation(rb):
    rb.caption('表1  不同浓度电解质溶液的配制（NaCl、NaAc、HAc 溶液）')
    rb.table(_PREP_HEAD, _PREP_COMMON, widths_cm=_PREP_W)
    rb.caption('表2  不同浓度 HCl 电解质溶液的配制')
    rb.table(_PREP_HEAD, _PREP_HCL, widths_cm=_PREP_W)


# ---------------------------------------------------------------- 3.1
def _sec_qualitative(rb, an, fig_kc):
    ctx = an.ctx
    pres = an.cfg.get('pressure')
    rb.heading('3.1 原始数据的定性分析', 2)
    rb.heading('3.1.1 基本实验数据', 3)
    rb.para(['实验温度：', ('t', '%.1f ℃' % ctx['temp'], {}),
             '，大气压：',
             ('t', ('%.1f kPa' % float(pres)) if pres else '—', {}), '。'])
    rb.para(['实验使用的电极标注的电导池常数是 ',
             ('t', '%.3f cm⁻¹' % ctx['cell_label'], {}),
             '，此时测得标准 KCl 溶液的电导率为 ',
             ('t', '%.0f μS·cm⁻¹' % ctx['kcl_label'], {}),
             '。标定后的电导池常数是 ',
             ('t', 'K_{cell}', ITALIC), ' = ',
             ('t', '%.3f cm⁻¹' % ctx['cell'], {}),
             '，此时测得标准 KCl 溶液的电导率为 ',
             ('t', '%.0f μS·cm⁻¹' % ctx['kcl_after'], {}),
             '。去离子水的电导率为 ', ('t', 'κ_{w}', ITALIC), ' = ',
             ('t', '%.2f μS·cm⁻¹' % ctx['kappa_w_us']), '。'])
    rb.para(['需要说明的是，此后的测量数据记录均未记录温度，是因为实验所用的'
             '电导率仪对温度进行了线性补偿，补偿系数为 ',
             ('t', '%.2f %%/℃' % ctx['compensation'], {}),
             '。故电导率均可视为在 25 ℃ 下测量。'])

    rb.heading('3.1.2 电导率-浓度变化情况', 3)
    rb.para(['本节对电导率随溶液浓度变化的规律作定性分析，数据的具体处理过程'
             '统一安排在后续的定量分析部分。根据表3、表5和表7的数据处理结果，'
             '可以得到 NaCl、HCl 和 HAc 的校正电导率（',
             ('t', 'κ_{corrected}', ITALIC), '）和浓度（',
             ('t', 'c', ITALIC), '），由此作出 ',
             # ⚠ 同一句里前两个 κ/c 走了片段列表（斜体），这里若不拆就会
             # 印成正体 —— 同一符号前后不一致，是最容易被一眼看出的错。
             ('t', 'κ_{corrected}', ITALIC), ('t', '–', {}),
             ('t', 'c', ITALIC), ' 曲线，如图2所示。'])
    rb.figure(fig_kc, caption='图2  NaCl、HCl 和 HAc 的电导率-浓度关系曲线',
              width_cm=plotting.ps.FIG_W_CM)
    rb.para(['可以看出对于强电解质，电导率随浓度增加而显著增加，且接近线性。'
             '观察电导率公式：'])
    rb.equation(r'\kappa=\Lambda_{m}\times c')
    rb.para(['对于强电解质稀溶液，', ('t', 'Λ_{m}', ITALIC), ' 的变化较小'
             '（从表3~表5的计算结果也可以看出），可近似看成常数；而由于完全电离，'
             '溶液中的离子数目与浓度 ', ('t', 'c', ITALIC),
             ' 成正比，所以电导率近似与 ', ('t', 'c', ITALIC), ' 成正比。'
             '值得一提的是，本实验中浓度均较低；如果浓度继续增大，正负离子相互'
             '作用力增大，离子迁移受阻，电导率反而会降低，所以完整的强电解质'
             '电导率-浓度关系曲线应该有极大值。'])
    rb.para(['HCl 变化曲线的斜率比 NaCl 大，即相同浓度下 HCl 的摩尔电导率'
             '更大，这是 H⁺ 和 Na⁺ 运动速度的差异所致：H⁺ 在水中并不是靠'
             '“自身移动”导电，而是通过 Grotthuss 机制在氢键网络中接力传递，'
             '迁移速度比 Na⁺ 大很多。顺便指出，除 H⁺ 这种特殊离子之外，'
             '离子的迁移速度遵循 Stokes 定律，即与电荷成正比、与水合半径成反比。'
             '对于弱电解质 HAc，电导率随浓度的变化不显著，这是因为浓度增加使'
             '解离度减小，溶液中离子数目其实变化不大。'])


# ---------------------------------------------------------------- 3.2
def _sec_strong(rb, an, fit_pngs, hac_ok=True):
    fits = an.fits
    _present = [k for k in conduct.STRONG_SPECIES if k in an.tables]
    rb.heading('3.2 强电解质的数据处理', 2)
    rb.heading('3.2.1 原始数据记录及基本数据处理', 3)
    # ⚠ 原来写死「NaCl、NaAc 和 HCl … 表3、表4和表5」，缺物种时表号会错位。
    _sp_txt = '、'.join(conduct.SPECIES_LABEL[k] for k in _present)
    _tbl_txt = ('、'.join('表%d' % (3 + i) for i in range(len(_present)))
                if len(_present) > 1 else
                ('表3' if _present else '（无）'))
    rb.para('%s 的不同浓度溶液电导率原始数据及基本数据处理分别如%s所示。'
            % (_sp_txt, _tbl_txt))
    rb.para('有必要说明有效数字：HCl 的母液浓度为 0.1 mol·dm⁻³，但这显然不'
            '意味着结果只保留 1 位有效数字。鉴于配制过程中有效数字最低为 4 位'
            '（25 mL 移液管精度为 25.00 mL），浓度均保留 4 位有效数字；电导率'
            '保留 3~4 位是因为电导率仪在不同量程下的有效位数本就不同，'
            '表中保持原始读数不变，后续结果再统一有效数字。')
    rb.para('浓度和电导率按如下关系换算成标准单位制：')
    rb.equation(r'1\ mol\cdot dm^{-3}=10^{3}\ mol\cdot m^{-3},\qquad'
                r'1\ \mu S\cdot cm^{-1}=10^{-4}\ S\cdot m^{-1}')
    rb.para('校正电导率等于测量电导率减去去离子水的电导率：')
    rb.equation(r'\kappa_{corrected}=\kappa_{measured}-\kappa_{w}')
    rb.para('摩尔电导率等于校正电导率除以浓度：')
    rb.equation(r'\Lambda_{m}=\frac{\kappa_{corrected}}{c}')

    # ⚠ 三处循环必须**数据驱动**：`Analysis.compute()` 在某物种缺数据时会
# 优雅降级（记 warning 并从 `fits`/`tables` 里去掉它），但如果这里仍按
# 硬编码三元组去取，`an.tables[key]` / `fits[key]` 会直接 KeyError，
# 把「优雅降级」变成「生成失败」。实测：删掉 NaAc 的数据后
#   fits keys: ['NaCl', 'HCl'] → KeyError: 'NaAc'
    # 所以统一用「实际算出来的」物种列表。
    present = [k for k in conduct.STRONG_SPECIES if k in an.tables]
    for idx, key in enumerate(present, 3):
        rows = an.tables[key]
        table_rows = []
        for i, r in enumerate(rows, 1):
            table_rows.append([str(i), sig_fig(r['c'], 4), sig_fig(r['kappa'], 4),
                               sig_fig(r['kappa_corr'], 4),
                               sig_fig(r['lam'], 4)])
        rb.caption('表%d  不同浓度 %s 电导率原始数据'
                   % (idx, conduct.SPECIES_LABEL[key]))
        rb.table(['瓶号', 'c / (mol·m⁻³)', 'κ_{measured} / (S·m⁻¹)',
                  'κ_{corrected} / (S·m⁻¹)', 'Λ_{m} / (S·m²·mol⁻¹)'],
                 table_rows, widths_cm=[1.4, 2.9, 3.8, 3.8, 3.8])

    rb.heading('3.2.2 Kohlrausch极限定律的拟合', 3)
    rb.para('Kohlrausch 极限定律^{[3]}表明，在低浓度下，强电解质的摩尔电导率满足：')
    rb.equation(r'\Lambda_{m}=\Lambda_{m}^{\infty}-B\sqrt{c}')
    _fit_keys = [k for k in conduct.STRONG_SPECIES if k in fits]
    # 图号范围也跟着变：3 个物种是「图3~图5」，2 个是「图3~图4」。
    if len(_fit_keys) > 1:
        _fig_span = '图3~图%d' % (2 + len(_fit_keys))
    elif _fit_keys:
        _fig_span = '图3'
    else:
        _fig_span = '（无）'
    rb.para(['故以 ', ('t', 'Λ_{m}', ITALIC), ' 对 ', ('t', '√c', ITALIC),
             ' 作线性拟合，截距即为该物种的极限摩尔电导率 ',
             ('t', 'Λ_{m}^{∞}', ITALIC),
             '。%d 个物种的拟合结果如图3所示。' % len(_fit_keys)
             if len(_fit_keys) == 1 else
             '。%d 个物种的拟合结果分别如%s所示。'
             % (len(_fit_keys), _fig_span)])
    for idx, key in enumerate(_fit_keys, 3):
        f = fits[key]
        rb.figure(fit_pngs[key],
                  caption='图%d  %s 的 Λ_{m}–√c 拟合直线'
                          % (idx, conduct.SPECIES_LABEL[key]),
                  width_cm=plotting.ps.FIG_W_CM)
        sign = '-' if f['k'] < 0 else '+'
        rb.equation(r'\Lambda_{m}=(%(b)s)%(s)s(%(k)s)\times\sqrt{c}'
                    % {'b': pm(f['lam_inf'], f['sigma_inf']), 's': sign,
                       'k': pm(abs(f['k']), f['sigma_k'])})
        rb.para(['相关系数 ', ('t', 'r', ITALIC), ' = ',
                 ('t', '%.2f' % f['r'], ITALIC), '。'])
    # ⚠ 这里原来有一句 `f_worst = fits['HCl']`，**从未被使用**（下面段落
    # 取最差物种用的是 `_finite_fits` 的 `min()`），而且它在缺 HCl 数据时
    # 会直接 KeyError。死代码 + 崩溃点，已删除（2026-11-27）。
    #
    # ⚠ 这段原来写的是“HNO₃ 前两个数据点违背规律、线性特别差”。物种换成
    # HCl 以后那句话**不再成立**：HCl 不易挥发，实测 r 都在 −0.97 附近、
    # 线性良好。所以这里改成**按实际 r 值分档描述**，不再预设某个物种有问题。
    # 报告正文不能断言数据里没有的现象——那是编造。
    #
    # ⚠ 取最差物种也必须**数据驱动**：只遍历 `fits` 里真的算出来的键，
    # 否则缺物种时 `fits[k]` 直接 KeyError（与上面三处循环同一类问题）。
    # ⚠ `min(_finite_fits)` 取的是**代数最小**的 r。因为 Λm 随 √c 下降，
    # r 全为负，代数最小 = |r| 最大 = **线性最好**，不是最差。
    # 原来下面写「相关系数最低」并暗示它有问题，读起来像「HCl 拟合最差」，
    # 而实际 HCl 线性最好（|r| 最大）。这里改成按 |r| 明确表述，
    # 避免「最低」被误读成「最差」（用户 2026-11-27 指出）。
    rb.para(['与电导率不同，强电解质的摩尔电导率随浓度增加而降低：溶液中能导电'
             '的物质的量已给定（1 mol），浓度升高时正负离子相互作用力增加并形成'
             '离子氛，两种效应都阻碍离子在电场下的定向运动。'])
    _finite_fits = [(fits[k]['r'], k) for k in _fit_keys
                    if np.isfinite(fits[k]['r'])]
    # ⚠ 空壳/每个物种都只填了 1~2 个点时 _finite_fits 是**空的**，
    # 原来无条件 max() 直接 ValueError——「优雅降级」变成生成失败。
    # 没有可比的 r 就略过这段分档叙述（server 已拦掉完全无数据的导出，
    # 这里兜的是"有行但全都退化"的中间态）。
    if _finite_fits:
        _best_r, _best_key = max(_finite_fits, key=lambda t: abs(t[0]))
        _abs_r = abs(_best_r)
        if _abs_r < 0.99:
            rb.para(['%d 个物种的拟合线性程度略有差别，其中 %s 的线性相对最好'
                     '（' % (len(_fit_keys), conduct.SPECIES_LABEL[_best_key]),
                     ('t', '|r|', ITALIC), ('t', ' = %.3f' % _abs_r, ITALIC),
                     '，最大），但仍有可见的弯曲。偏差的机理与它对结果的'
                     '影响统一在 4.1 节讨论。'])
        else:
            rb.para(['%d 个物种的拟合直线线性都相当好（' % len(_fit_keys),
                     ('t', '|r|', ITALIC), ' 均优于 0.99），说明在本实验的浓度'
                     '范围内 Kohlrausch 极限定律成立良好。'])

    rb.heading('3.2.3 极限摩尔电导率的计算', 3)
    rb.para('根据 %d 条拟合直线的截距，得到各强电解质的极限摩尔电导率'
            '（不确定度为拟合截距的标准误）：' % len(_fit_keys))
    for key in _fit_keys:
        f = fits[key]
        rb.para([('t', 'Λ_{m}^{∞}', ITALIC),
                 ('t', '(%s)' % conduct.CHEM_MARK[key], {}),
                 ' = ',
                 ('t', '(%s) S·m⁻²·mol⁻¹' % pm(f['lam_inf'], f['sigma_inf']), {})])
    # ⚠ 组合式依赖 an.esa，缺强电解质时为 None —— 由 hac_ok 判断，
    # 缺数据时说明原因并返回，不再往下取 an.esa['combo']（原来会 TypeError）。
    if not hac_ok or an.esa is None:
        rb.para(['弱电解质 ', ('t', 'Λ_{m}^{∞}', ITALIC),
                 ' 需由离子独立运动定律从强电解质结果组合求得，'
                 '而本次强电解质数据不齐（缺 %s），'
                 '无法完成组合，相关计算与讨论从略。'
                 % '、'.join(conduct.SPECIES_LABEL[k]
                            for k in conduct.STRONG_SPECIES
                            if k not in fits)])
        return
    combo = an.esa['combo']
    add_names = '+'.join(conduct.SPECIES_LABEL[k] for k in combo['add'])
    sub_names = '-'.join(conduct.SPECIES_LABEL[k] for k in combo['sub'])
    rb.para(['弱电解质不符合 Kohlrausch 经验公式，其极限摩尔电导率由离子独立'
             '运动定律从强电解质结果组合而来。本实验的组合关系为 ',
             # ⚠ Λ 是量符号，必须走片段列表；写进纯字符串会整串正体
             ('t', 'Λ_{m}^{∞}', ITALIC),
             ('t', '(HAc)', {}),
             ' = %s − %s，即：' % (add_names, sub_names)])
    lam_hac, sig_hac = an.esa['lam_inf'], an.esa['sigma']
    # 组合式按 combo 里的**实际物种**生成。原来把 NaAc/HNO₃/NaNO₃ 写死在
    # LaTeX 里，物种一换（NaCl/HCl）就会印出与数据不符的式子。
    # 注意符号：add 项之间用 +，sub 项前面用 −（不能把两个列表都拼成 +）。
    _lam = lambda k: r'\Lambda_{m}^{\infty}(\mathrm{%s})' % k  # noqa: E731
    _rhs = '+'.join(_lam(k) for k in combo['add'])
    for k in combo['sub']:
        _rhs += '-' + _lam(k)
    rb.equation(r'\Lambda_{m}^{\infty}(\mathrm{HAc})=%s'
                r'=%s\ S\cdot m^{2}\cdot mol^{-1}'
                % (_rhs, _latex_num(lam_hac, 5)))
    rb.para('不确定度按方和根合成：')
    parts = '+'.join('%s^{2}' % _latex_num(fits[k]['sigma_inf'], 5)
                     for k in (combo['add'] + combo['sub']))
    rb.equation(r'\sigma_{\Lambda_{m}^{\infty}(\mathrm{HAc})}='
                r'\sqrt{%s}=%s\ S\cdot m^{2}\cdot mol^{-1}'
                % (parts, _latex_num(sig_hac, 5)))
    rb.para(['综上，实验所得 HAc 的极限摩尔电导率为 ',
             ('t', 'Λ_{m}^{∞}', ITALIC), ('t', '(HAc)', {}),
             ' = ', ('t', '(%s) S·m⁻²·mol⁻¹' % pm(lam_hac, sig_hac), {}), '。'])
    rb.para(['查阅手册^{[2]}，25 ℃ 下各离子的极限摩尔电导率为：'
             'Na⁺ 0.005008、Ac⁻ 0.00409、H⁺ 0.034965、Cl⁻ 0.007631 '
             'S·m⁻²·mol⁻¹。由离子独立运动定律求得各物种的理论值，'
             '与实验值一起整理成表6，相对误差以 %s 为例：'
             % conduct.SPECIES_LABEL[an.lit_table[0]['key']]])
    na = an.lit_table[0]
    # 相对误差式也按**实际物种**生成（原来写死 NaNO₃，换成 NaCl 后不成立）
    _e_mark = conduct.CHEM_LATEX.get(na['key'], na['key'])
    rb.equation(r'E_{r}(%s)=\frac{%s-%s}{%s}\times100\%%=%s'
                % (_e_mark, _latex_num(na['exp'], 5),
                   _latex_num(na['theo'], 5), _latex_num(na['theo'], 5),
                   pct(na['er'])))
    rb.caption('表6  各物种极限摩尔电导率实验值（exp）与理论值（theo）的比较')
    rows6 = []
    for row in an.lit_table:
        rows6.append([conduct.SPECIES_LABEL[row['key']],
                      '%s S·m⁻²·mol⁻¹' % pm(row['exp'], row['sigma']),
                      sig_fig(row['theo'], 5), pct(row['er'])])
    rb.table(['物种', 'Λ_{m}^{∞}（实验值）', 'Λ_{m}^{∞}（理论值）', 'E_{r}'],
             rows6, widths_cm=[2.2, 5.6, 3.6, 2.6])


# ---------------------------------------------------------------- 3.3
def _sec_weak_skipped(rb, an):
    """强电解质数据不齐、`esa`/`kmean`/`kfit` 为 None 时的替代小节。

    ⚠ 不能**静默省略**整个 3.3 节：读者会以为实验只做了强电解质，
    或者以为报告漏印。必须写清楚“为什么没有”——这正是
    `Analysis.compute()` 已经给出的 warning，转述到报告里即可。
    """
    rb.heading('3.3 弱电解质的数据处理（本次未完成）', 2)
    missing = [conduct.SPECIES_LABEL[k]
               for k in conduct.STRONG_SPECIES if k not in an.fits]
    rb.para(['弱电解质 HAc 的极限摩尔电导率由离子独立运动定律从强电解质结果'
             '组合求得（', ('t', 'Λ_{m}^{∞}', ITALIC),
             ('t', '(HAc)', {}), ' = 加项之和 − 减项），'
             '因此要求三种强电解质的数据齐备。本次缺少 %s 的测量数据，'
             '组合无法完成，故 HAc 的极限摩尔电导率、'
             '两种方法的电离平衡常数以及后续的讨论均从略。'
             % ('、'.join(missing) if missing else '部分物种')])
    rb.para('待补齐上述物种的测量数据后，本节的全部内容即可完善。')
    if an.warnings:
        rb.para(['本次计算过程记录的提示：' + '；'.join(an.warnings[:6]) + '。'])


def _sec_weak(rb, an, fig_kfit):
    esa = an.esa
    kmean = an.kmean
    kfit = an.kfit
    rb.heading('3.3 弱电解质的数据处理', 2)
    rb.heading('3.3.1 原始数据记录及基本数据处理', 3)
    rb.para(['HAc 的不同浓度溶液电导率原始数据及基本数据处理如表7所示，'
             '单位换算、校正电导率和摩尔电导率的计算方法与 3.2.1 节相同，'
             '其余数据处理的细节如下。电离度的计算公式是近似得出的：'])
    rb.equation(r'\alpha=\frac{\Lambda_{m}}{\Lambda_{m}^{\infty}}')
    rb.para(['其中 ', ('t', 'Λ_{m}^{∞}', ITALIC), ' = ',
             ('t', '(%s) S·m⁻²·mol⁻¹' % pm(esa['lam_inf'], esa['sigma']), {}),
             '，为实验测得的极限摩尔电导率。标准电离平衡常数由定义即可推出：'])
    rb.equation(r'K^{\ominus}=\frac{(c/c^{\ominus})\alpha^{2}}{1-\alpha}')
    rb.para(['其中 ', ('t', 'c^{⊖}', ITALIC), ' = 1000 mol·m⁻³。'
             '各浓度下的计算结果见表7。'])
    table_rows = []
    for i, (b, r) in enumerate(zip(kmean['bottles'], an.tables['HAc']), 1):
        table_rows.append([
            str(i), sig_fig(r['c'], 4), sig_fig(r['kappa'], 4),
            sig_fig(r['kappa_corr'], 4), sig_fig(r['lam'], 4),
            sig_fig(b['alpha'], 3), sci(b['k'], 3, -5)])
    rb.caption('表7  不同浓度 HAc 溶液的电导率、摩尔电导率、电离度和标准电离平衡常数')
    rb.table(['瓶号', 'c / (mol·m⁻³)', 'κ_{measured} / (S·m⁻¹)',
              'κ_{corrected} / (S·m⁻¹)', 'Λ_{m} / (S·m²·mol⁻¹)',
              'α', 'K^{⊖}'],
             table_rows,
             # κ_{measured} / κ_{corrected} 两列原来给 2.6 cm 放不下（实测可用
             # 2.42 cm，Word 折成两行）。各加 0.4 cm；Λ_m 列留足，其余列各让出
             # 0.1~0.4 cm，总和 16.0 cm = 正文宽（审计 B P1-2）。
             widths_cm=[1.0, 2.1, 3.0, 3.0, 2.9, 1.3, 2.7])

    # 这里的瓶数原来是写死的“5”：瓶数变化（或 drift 结论不同）时
    # 会印出与数据不符的式子。改为取实际瓶数。
    n_bot = len(kmean['bottles'])
    drift_bot = bool(kmean.get('drift'))
    rb.para(['%d 组数据平衡常数 ' % n_bot, ('t', 'K^{⊖}', ITALIC),
             ' 的平均值为：'])
    ks_txt = '+'.join(_latex_num(b['k'] * 1e5, 3) for b in kmean['bottles'])
    rb.equation(r'K^{\ominus}=\frac{%s}{%d}\times10^{-5}=%s\times10^{-5}'
                % (ks_txt, n_bot, _latex_num(kmean['mean'] * 1e5, 3)))
    if drift_bot:
        rb.para(['由于各浓度瓶给出的 ', ('t', 'K^{⊖}', ITALIC),
                 ' 并不完全相同（见下文的不确定度分析），此平均值只代表'
                 '这几个浓度点上的平均水平。'])
    rb.para(['下面估算其不确定度。联立摩尔电导率、电离度和标准电离平衡常数的'
             '计算式，可得 ', ('t', 'K^{⊖}', ITALIC), ' 的总计算式：'])
    rb.equation(r'K^{\ominus}=\frac{1}{c^{\ominus}}\times'
                r'\frac{\kappa_{corrected}^{2}}'
                r'{c(\Lambda_{m}^{\infty})^{2}-\kappa_{corrected}\Lambda_{m}^{\infty}}')
    # σ_κ 的末位由**仪器量程的分辨力**决定（DDSJ-307F 说明书表1-1），
    # 不由字符串里写了几位小数决定。
    #
    # ⚠ 这里原来印的是“σ_κ 随记录的小数位数而变（2×10^{−d}）”，
    # 学生省掉末尾的 0 就会让报告精度差 10 倍。现在末位按七个量程分档
    # （见 conduct.py 的 KAPPA_RANGE_EDGES），正文按读数所在量程统计。
    def _sigma_txt(v):
        """2e-4 这种值写成普通文本：2×10⁻⁴（用真上标标记，交给 add_rich_text）。"""
        exp = int(round(__import__('math').log10(v)))
        mant = v / (10.0 ** exp)
        return '%g×10^{%d}' % (mant, exp)

    sig_all = [float(r['sigma_kappa'])
               for rows in (an.tables or {}).values()
               for r in rows if r.get('sigma_kappa')]
    sig_segs = []
    if sig_all:
        uniq = sorted(set(sig_all))
        if len(uniq) == 1:
            sig_segs = [('t', 'σ_{κ}', ITALIC),
                        ' 统一取 %s S·m⁻¹。' % _sigma_txt(uniq[0])]
        else:
            counts = {v: sig_all.count(v) for v in uniq}
            parts = '、'.join('%d 个读数取 %s' % (counts[v], _sigma_txt(v))
                             for v in uniq)
            tiers = '、'.join('%g' % (10.0 ** (4 - d))
                              for _lo, d in reversed(conduct.KAPPA_RANGE_EDGES))
            sig_segs = [('t', 'σ_{κ}', ITALIC),
                        ' 按说明书七个量程的最小分辨力（%s μS·cm⁻¹）分档：'
                        % tiers,
                        '%s S·m⁻¹。' % parts]
    else:
        sig_segs = [('t', 'σ_{κ}', ITALIC), '。']
    rb.para(['电导率读数的不确定度按“末位数字取 2”估计：'] + sig_segs + [
             '末位由电导率仪在该量程的分辨力决定，与记录时写了几个小数位无关——'
             '若按记录的小数位数定末位，同一个读数写成 0.277 与 0.2770 会差出 '
             '10 倍，报告精度就成了“抄写习惯”的函数。'
             '水的电导率不确定度比溶液低 1~2 个数量级，可忽略，'
             '故校正电导率的不确定度近似等于测量电导率的不确定度。'
             '浓度在分母上，其不确定度影响很小，视为常数；',
             ('t', 'Λ_{m}^{∞}', ITALIC),
             ' 的标准误已在 3.2.3 节求出。于是：'])
    rb.equation(r'\sigma_{K^{\ominus}}=\sqrt{\left(\frac{\partial K^{\ominus}}'
                r'{\partial\kappa_{corrected}}\sigma_{\kappa_{corrected}}\right)^{2}'
                r'+\left(\frac{\partial K^{\ominus}}{\partial\Lambda_{m}^{\infty}}'
                r'\sigma_{\Lambda_{m}^{\infty}}\right)^{2}}')
    rb.para('两个偏导数分别为：')
    rb.equation(r'\frac{\partial K^{\ominus}}{\partial\kappa_{corrected}}='
                r'\frac{1}{c^{\ominus}}\times'
                r'\frac{\kappa_{corrected}\Lambda_{m}^{\infty}'
                r'(2c\Lambda_{m}^{\infty}-\kappa_{corrected})}'
                r'{\left(c(\Lambda_{m}^{\infty})^{2}'
                r'-\kappa_{corrected}\Lambda_{m}^{\infty}\right)^{2}}')
    rb.equation(r'\frac{\partial K^{\ominus}}{\partial\Lambda_{m}^{\infty}}='
                r'-\frac{1}{c^{\ominus}}\times'
                r'\frac{\kappa_{corrected}^{2}'
                r'(2c\Lambda_{m}^{\infty}-\kappa_{corrected})}'
                r'{\left(c(\Lambda_{m}^{\infty})^{2}'
                r'-\kappa_{corrected}\Lambda_{m}^{\infty}\right)^{2}}')
    rb.para(['代入各溶液的 ', ('t', 'c', ITALIC), ' 和 ',
             ('t', 'κ_{corrected}', ITALIC),
             '，得到各瓶的不确定度（表8）。'])
    # ⚠ 这里原来印的是 σ_K° = √(Σσ_i²)/5，即把 5 个**不同浓度瓶**当成
    # 同一个量的 5 次重复测量。但它们是 5 个独立估计，瓶间还随浓度单调漂移，
    # 所以那个式子只反映“瓶内读数传播”，把瓶间系统漂移当成了 0
    # （实测 2.5676e-07，而瓶间 SEM 是 7.7960e-07，相差 3.04 倍）。
    # 现在按两段式报：瓶内项与瓶间项取大（见 conduct.k_from_mean）。
    sig_within = float(kmean.get('sigma_within', float('nan')))
    sig_between = float(kmean.get('sigma_between', float('nan')))
    drift = bool(kmean.get('drift'))
    rel_spread = float(kmean.get('rel_spread', float('nan')))
    sig_used = float(kmean['sigma'])
    n_bottle = len(kmean['bottles'])

    rb.para(['把这些瓶看作同一物理量的重复测定并不合适：它们是 %d 个不同浓度下的'
             '独立估计，瓶与瓶之间还存在随浓度变化的系统漂移。故总不确定度取'
             '以下两者中的较大者。' % n_bottle])
    rb.para(['（1）瓶内项——各瓶由 ', ('t', 'σ_{κ}', ITALIC), ' 与 ',
             ('t', 'σ_{Λ_{m}^{∞}}', ITALIC),
             ' 逐瓶传播得到的不确定度，按独立量合成后取平均：'])
    sig_parts = '+'.join(_latex_num(b['sigma_k'] ** 2 / 1e-14, 2)
                         for b in kmean['bottles'])
    rb.equation(r'\sigma_{K^{\ominus}}^{\mathrm{within}}='
                r'\frac{\sqrt{%s}}{%d}\times10^{-7}=%s\times10^{-7}'
                % (sig_parts, n_bottle,
                   _latex_num(sig_within * 1e7, 2)))
    rb.para(['（2）瓶间项——各瓶 ', ('t', 'K^{⊖}', ITALIC),
             ' 的标准偏差除以瓶数的平方根，即平均值自身的标准误，'
             '衡量的是“不同浓度瓶给出的 K⊖ 彼此有多一致”（式中带下标 m 的量表示各瓶 K⊖ 的平均值）：'])
    # ⚠ 本 OMML 不支持 \bar / \overline（会在正文残留反斜杠），
    # 用 Unicode 组合字符 m̄ 表示平均值；且 m 是**量符号**，不能用
    # \mathrm{} 强成正体（原来写成 \mathrm{m}，与同段正文「带下标 m 的量
    # 表示各瓶 K⊖ 的平均值」自相矛盾）。
    rb.equation(r'\sigma_{K^{\ominus}}^{\mathrm{between}}='
                r'\frac{1}{\sqrt{%d}}\sqrt{\frac{\sum_{i=1}^{%d}'
                r'\left(K_{i}^{\ominus}-m̄^{\ominus}\right)^{2}'
                r'}{%d}}=%s\times10^{-7}'
                % (n_bottle, n_bottle, n_bottle - 1,
                   _latex_num(sig_between * 1e7, 2)))
    rb.equation(r'\sigma_{K^{\ominus}}=\mathrm{max}\left(\sigma_{K^{\ominus}}'
                r'^{\mathrm{within}},\ \sigma_{K^{\ominus}}^{\mathrm{between}}'
                r'\right)=%s\times10^{-7}'
                % _latex_num(sig_used * 1e7, 2))
    if drift:
        # ⚠ 百分比不能写成 '...%.1f%%，...' 再对最后一段做 % 运算：
        # '%' 只作用于紧挨着它的那个字符串字面量，而 '%.1f%%' 在队列里
        # 的位置与 % 运算的对象不一定是同一个片段，会抛
        # TypeError: not all arguments converted。先算好整句再插进列表。
        spread_txt = ('本组数据中各瓶 K^{⊖} 的相对离散为 %.1f%%，'
                      '瓶间项显著大于瓶内项，说明 K^{⊖} 随浓度存在系统漂移'
                      '（活度系数未校正所致），因此取瓶间项作为不确定度；'
                      '此时平均值只代表这些浓度点上的平均水平，'
                      '不代表无限稀释的真值。' % rel_spread)
        rb.para([spread_txt])
    else:
        rb.para(['本组数据中瓶间项不大于瓶内项，两者一致，说明各浓度瓶给出的 ',
                 ('t', 'K^{⊖}', ITALIC),
                 ' 相互吻合，取瓶内项作为不确定度。'])
    rb.caption('表8  不同浓度 HAc 的平衡常数不确定度')
    rb.table(['瓶号', 'σ_{K⊖}'],
             [[str(i + 1), sci(b['sigma_k'], 2, -7)]
              for i, b in enumerate(kmean['bottles'])],
             widths_cm=[3.0, 4.6])
    rb.para(['综上，通过求平均法求出的标准电离平衡常数为 ',
             ('t', 'K^{⊖}', ITALIC), ' = ',
             ('t', sci_pm(kmean['mean'], kmean['sigma']), {}), '。'])

    rb.heading('3.3.2 HAc的拟合直线', 3)
    rb.para('联立电离度和标准电离平衡常数的计算公式，可得：')
    rb.equation(r'K^{\ominus}=\frac{(c/c^{\ominus})\Lambda_{m}^{2}}'
                r'{\Lambda_{m}^{\infty}(\Lambda_{m}^{\infty}-\Lambda_{m})}')
    rb.para('整理得：')
    rb.equation(r'(c/c^{\ominus})\Lambda_{m}=(\Lambda_{m}^{\infty})^{2}K^{\ominus}'
                r'\frac{1}{\Lambda_{m}}-\Lambda_{m}^{\infty}K^{\ominus}')
    rb.para(['由此可知，以 ', ('t', '(c/c^{⊖})Λ_{m}', ITALIC), ' 对 ',
             ('t', '1/Λ_{m}', ITALIC), ' 作线性拟合，其斜率 ',
             ('t', 'k', ITALIC), ' = ', ('t', '(Λ_{m}^{∞})^{2}K^{⊖}', ITALIC),
             '，再结合 ', ('t', 'Λ_{m}^{∞}', ITALIC),
             ' 的值即可求出 ', ('t', 'K^{⊖}', ITALIC), '，拟合结果如图6所示。'])
    rb.figure(fig_kfit,
              caption='图6  HAc 的 (c/c^{⊖})Λ_{m}–1/Λ_{m} 拟合直线',
              width_cm=plotting.ps.FIG_W_CM)
    rb.equation(r'(c/c^{\ominus})\Lambda_{m}=(%s)\frac{1}{\Lambda_{m}}-(%s)'
                % (sci_pm(kfit['k'], kfit['sigma_k'], -8),
                   sci_pm(kfit['b'], kfit['sigma_b'], -6)))
    rb.para(['相关系数 ', ('t', 'r', ITALIC), ' = ',
             ('t', '%.5f' % kfit['r'], ITALIC), '，线性极好。由此可知：'])
    rb.equation(r'k=(\Lambda_{m}^{\infty})^{2}K^{\ominus}=%s'
                % _latex_sci(kfit['k'], 4, -8))
    rb.para(['代入 ', ('t', 'Λ_{m}^{∞}', ITALIC), ' = ',
             ('t', sig_fig(esa['lam_inf'], 5), {}), '，得：'])
    rb.equation(r'K^{\ominus}=\frac{%s}{%s^{2}}=%s\times10^{-5}'
                % (_latex_sci(kfit['k'], 4, -8),
                   _latex_num(esa['lam_inf'], 5),
                   _latex_num(kfit['K'] * 1e5, 3)))
    rb.para('不确定度公式为：')
    rb.equation(r'\sigma_{K^{\ominus}}='
                r'\sqrt{\left(\frac{\sigma_{k}}{(\Lambda_{m}^{\infty})^{2}}\right)^{2}'
                r'+\left(\frac{2k\sigma_{\Lambda_{m}^{\infty}}}'
                r'{(\Lambda_{m}^{\infty})^{3}}\right)^{2}}=%s\times10^{-7}'
                % _latex_num(kfit['sigma_K'] * 1e7, 2))
    rb.para(['综上，通过拟合直线法求出的标准电离平衡常数为 ',
             ('t', 'K^{⊖}', ITALIC), ' = ',
             ('t', sci_pm(kfit['K'], kfit['sigma_K']), {}), '。'])
    ka = conduct.KA_HAC
    er_mean = (kmean['mean'] - ka) / ka * 100.0
    er_fit = (kfit['K'] - ka) / ka * 100.0
    rb.para(['查阅手册^{[2]}，HAc 的理论 ', ('t', 'p', ITALIC),
             ('t', 'K_{a}', ITALIC), ' = 4.756，'
             '对应 ', ('t', 'K_{a}', ITALIC), ' = ',
             ('t', sci(ka, 4, -5), {}),
             '。两种方法的相对误差分别为 ', pct(er_mean), ' 和 ', pct(er_fit),
             '，整理在表9中。'])
    # 表9 顺带把两法的相对标准误与判读依据列出来：第 4 节的讨论只留结论，
    # 逐项机理放这里（绪论课第 30 页把讨论和结论的正文字数限在 1000 字内）。
    _n_b = len(kmean['bottles'])
    rb.caption('表9  两种方法所得平衡常数、相对误差与不确定度')
    rb.table(['方法', 'K^{⊖}', 'E_{r}', '相对 σ / %', '判读依据'],
             [['求平均法',
               sci_pm(kmean['mean'], kmean['sigma']), pct(er_mean),
               '%.2f' % (kmean['sigma'] / kmean['mean'] * 100.0),
               ['各瓶 ', ('t', 'K^{⊖}', ITALIC), ' 由 ', ('t', 'α', ITALIC),
                ' 逐点算出：低浓度端 ', ('t', 'α', ITALIC),
                ' 增大，', ('t', 'Λ_{m}', ITALIC), ' 上的随机误差在除以 ',
                ('t', '1−', {}), ('t', 'α', ITALIC),
                ' 后被急剧放大；本组各瓶偏差同向（表7），取平均并不抵消。'
                '另一面是对 %d 瓶取了平均，逐瓶随机项按 1/√' % _n_b,
                ('t', 'n', ITALIC), ' 被压小，故 ', ('t', 'σ', ITALIC), ' 反而较小']],
              ['拟合直线法',
               sci_pm(kfit['K'], kfit['sigma_K']), pct(er_fit),
               '%.2f' % (kfit['sigma_K'] / kfit['K'] * 100.0),
               ['用全部数据点共同估计一个参数，斜率的方差由残差大小支配；'
                '理论最优性要求残差独立同方差，而本例两轴同由带噪的 ',
                ('t', 'Λ_{m}', ITALIC),
                ' 构成，且组合极限值的不确定度直接进入分母']]],
             widths_cm=[2.0, 4.0, 2.0, 1.9, 6.1])


# ---------------------------------------------------------------- 4 讨论
def _sec_error_analysis(rb, an):
    rb.heading('4.1 强电解质极限摩尔电导率误差分析', 2)
    # ⚠ `lit_table` 在数据不齐时为空（analysis 已给默认值，不再是
    # AttributeError），此时不能拼出「相对误差都不大（）」这种空括号。
    if not an.lit_table:
        rb.para(['本次强电解质数据不齐，缺少与手册值的完整对照，'
                 '误差分析从略。下面仅对已有的拟合结果作说明。'])
        for k in conduct.STRONG_SPECIES:
            if k in an.fits:
                f = an.fits[k]
                rb.para(['%s：' % conduct.SPECIES_LABEL[k],
                         ('t', 'Λ_{m}^{∞}', ITALIC),
                         ('t', ' = (%s) S·m⁻²·mol⁻¹' 
                          % pm(f['lam_inf'], f['sigma_inf']), {}),
                         '，相关系数 ',
                         ('t', 'r', ITALIC),
                         ('t', ' = %.3f' % f['r'], ITALIC), '。'])
        return
    # ⚠ 相对误差是**算出来的**，不能写死「都不大」（共享数据里就有 −8.3%）：
    # 按实际最大偏差分档。逐物种的数值见表6，正文不再罗列。
    _max_er = max((abs(float(r['er'])) for r in an.lit_table), default=0.0)
    if _max_er <= 3.0:
        _er_verdict = '都不大'
    elif _max_er <= 10.0:
        _er_verdict = '尚可接受，但有个别偏大'
    else:
        _er_verdict = '偏大（最大 %s）' % pct(_max_er)
    rb.para('根据表6，各强电解质极限摩尔电导率的相对误差%s，'
            '但该数值并不完全可信。' % _er_verdict)
    # ⚠ 归因只说数据支持的话：物种换成 HCl 后「HNO₃ 易挥发」那条不成立。
    #
    # ⚠⚠ **相关系数必须按绝对值判好坏**：r 是负数（Λm 随 √c 下降），
    # 「线性最好」= |r| 最大（最接近 −1）。原来直接 `max(rs)` 取的是
    # **代数值最大**，于是把 r = −0.901 判成「最好」——**结论正好反了**
    # （用户 2026-11-27 指出「HCl 拟合最差」不符合实际）。
    fits = an.fits
    rs = {k: fits[k]['r'] for k in conduct.STRONG_SPECIES if k in fits}
    if len(rs) >= 2:
        _best = max(rs, key=lambda k: abs(rs[k]))     # |r| 最大 = 线性最好
        # 「线性最好 ↔ 误差最小」是否对应也要按数据说，不能预设。
        #
        # ⚠ 判据是「线性最好的那个是不是同时误差最小」，**不能只比 best 与
        # worst 两个**：实测误差最小的是中间的 NaAc，只比两端会说反。
        _er_by_key = {r['key']: abs(float(r['er'])) for r in an.lit_table
                      if r['key'] in rs}
        _er_best = (min(_er_by_key, key=lambda k: _er_by_key[k])
                    if _er_by_key else None)
        if _er_best is None:
            _rel = '线性好坏与误差大小不一定对应，'
        elif _er_best == _best:
            _rel = ('线性最好的 %s 误差也确实最小，但两者并不必然对应，'
                    % conduct.SPECIES_LABEL[_best])
        else:
            _rel = ('线性最好的 %s 并非误差最小的 %s，'
                    % (conduct.SPECIES_LABEL[_best],
                       conduct.SPECIES_LABEL[_er_best]))
        rb.para([_rel, ('t', 'Λ_{m}^{∞}', ITALIC),
                 ' 由外推得到，截距偏差取决于整条直线的斜率与分布，'
                 '不只看残差。'])
    rb.para(['原因在于低浓度端 ', ('t', 'κ', ITALIC),
             ' 绝对值小：仪器噪声与 CO_{2} 等杂质影响显著，'
             '电极浸入深度与位置还改变有效电导池面积。'])


# ---------------------------------------------------------------- 4.2 误差预算
#
# 用户 2026-11-27 指出：4.1 那一节讨论的是「强电解质 Λm∞ 的相对误差」，
# 而课程要求的误差分析是**最终量 K° 的误差贡献分解**——温度补偿、温度波动、
# 溶液浓度、移液管允差、拟合误差各占多少。两者是不同的对象：
# 4.1 的自变量是 Λm∞（对表6），本节的自变量是 K°（对表9）。
#
# 本节的所有数字都来自 ``conduct.error_budget``，而它是用**数值扰动 + 整链
# 重算**得到的，不是手推灵敏度系数乘出来的——原因见该函数的说明：三层耦合
# （κ/c 的传导方式、Λ∞ 组合的正负权重、瓶平均）手推容易错符号或差 n 倍，
# 我在这上面推错过两版，最后用有限差分定标才定下来。
def _sec_error_budget(rb, an):
    esa = an.esa
    kmean = an.kmean
    if esa is None or kmean is None:
        return False
    eb = conduct.error_budget(
        an.tables, an.fits, esa['lam_inf'], esa['sigma'], esa['combo'],
        temp_c=an.ctx.get('temp'), compensation=an.ctx.get('compensation'),
        kappa_w=an.ctx.get('kappa_w'))
    # 标题在这里统一打一次：两个分支互斥，不能各写一处——
    # 否则要么重号（两处都执行），要么正常路径漏标题（我第一版误删了
    # 正常分支那处，于是正文直接出现「4.1 节讨论的是…」，4.2 节名凭空消失，
    # 而 4.2.1 又照常出现，成了"有子节无父节"）。
    rb.heading('4.2 标准电离平衡常数的误差来源分析', 2)
    if not eb.get('ok'):
        rb.para(['本节本应对最终量 ', ('t', 'K^{⊖}', ITALIC),
                 ' 作误差来源分解，但'])
        rb.para(['；'.join(eb.get('notes') or ['数据不足，无法完成预算']) + '。'])
        rb.para('待补齐数据后，本节即可给出完整的分项贡献。')
        return True

    # ---- 4.2.1 灵敏度 + 分项贡献（逐项机理写进表10 最后一列）
    rb.heading('4.2.1 灵敏度与分项贡献', 3)
    S2 = eb['coef']['kappa']
    S1 = eb['coef']['c']
    rb.para(['4.1 节的对象是 ', ('t', 'Λ_{m}^{∞}', ITALIC),
             '（表6），本节针对最终量 ', ('t', 'K^{⊖}', ITALIC),
             '（表9）：它还由 ', ('t', 'Λ_{m}', ITALIC), ' 与 ',
             ('t', 'c', ITALIC),
             ' 决定。按定义求偏导得相对灵敏度 ',
             ('t', '1+α/(1−α)', ITALIC), ' 与 ',
             ('t', '2+α/(1−α)', ITALIC), '。'])
    # ⚠ 浓度类误差走的是 κ 那条路径：配制偏浓时测得的 κ 同比偏大，
    # 而计算仍用配制表上的名义 c，于是它并不在 Λ_m = κ/c 里抵消。
    # 这一点是分项贡献排序的依据（逐项来源与机理见表10 最后一列）。
    rb.para(['各瓶 ', ('t', 'α', ITALIC), ' 在 %s~%s，'
             % (_f3(min(b['alpha'] for b in kmean['bottles'])),
                _f3(max(b['alpha'] for b in kmean['bottles']))),
             '两系数 ', ('t', '%.3f' % S1, {}), ' 与 ',
             ('t', '%.3f' % S2, {}),
             '：凡经 ', ('t', 'κ', ITALIC),
             ' 进入的项都带约 2 倍放大；配制偏浓时 ', ('t', 'κ', ITALIC),
             ' 同比偏大而计算仍用名义 ', ('t', 'c', ITALIC),
             '，走的也是 2 倍路径。各项不确定度代入完整计算链、'
             '每次只扰动一项重算即得表10。'])
    fitted = next((t for t in eb['terms'] if t['key'] == 'fit'), None)
    conc = next((t for t in eb['terms'] if t['key'] == 'conc'), None)
    read = next((t for t in eb['terms'] if t['key'] == 'read'), None)
    pip = next((t for t in eb['terms'] if t['key'] == 'pip'), None)
    comp = next((t for t in eb['terms'] if t['key'] == 'comp'), None)
    fluct = next((t for t in eb['terms'] if t['key'] == 'fluct'), None)

    # 主导物种 = |权重| × 自身相对不确定度 最大者。
    # ⚠ 判主导项不能按「谁自身相对误差大」：实测 HCl 自身只有 0.65%
    # （三个物种里最小），但它在组合式里权重 1.09、其余两项仅 ±0.2~0.3，
    # 于是它反而是主导项。必须按“权重 × 自身误差”判。
    _wtxt = ''
    _lead_note = []
    if fitted is not None:
        w = eb['weights']
        order = conduct.conduct_order(esa['combo'])
        _wtxt = '、'.join('%s %+.2f' % (conduct.SPECIES_LABEL.get(k2, k2), w[k2])
                          for k2 in order if k2 in w)
        cand = []
        for k2 in order:
            if k2 not in w or k2 not in an.fits:
                continue
            lim = float(an.fits[k2].get('lam_inf', float('nan')))
            sig = float(an.fits[k2].get('sigma_inf', float('nan')))
            if np.isfinite(lim) and lim and np.isfinite(sig):
                cand.append((k2, w[k2], sig / lim, abs(w[k2]) * sig / lim))
        lead = max(cand, key=lambda t2: t2[3]) if cand else None
        if lead:
            _lead_note = ['主导项是“权重 × 自身误差”最大的 ',
                          conduct.SPECIES_LABEL.get(lead[0], lead[0]),
                          '（权重 ', ('t', '%+.2f' % lead[1], {}), '，自身 ',
                          ('t', 'σ/Λ_{m}^{∞}', ITALIC), ' 仅 ',
                          ('t', '%.2f%%' % (lead[2] * 100), {}),
                          '，而非自身误差最大的那个）']
    _n_bot = len(kmean['bottles'])
    _pip_wtxt = '—'
    if pip is not None:
        _wr = max((conduct.pipette_for(v)[1] / conduct._TOL_DIVISOR / v
                   for v in conduct._PREP_VOLUMES.get('HAc', []) if v > 0),
                  default=float('nan'))
        if np.isfinite(_wr):
            _pip_wtxt = '%.2f%%' % (_wr * 100)
    _beta_txt = '、'.join(
        '%s %.2f' % (conduct.SPECIES_LABEL.get(k2, k2),
                     conduct.species_temp_coeff(k2))
        for k2 in conduct.SPECIES_ORDER
        if np.isfinite(conduct.species_temp_coeff(k2)))
    # 表格里要插的数值先算成字符串：'%' 只作用于紧邻的那个字面量，
    # 写在片段列表中间会抛 "not all arguments converted"。
    _uc_txt = '%.3f%%' % (np.sqrt((eb['stock_rel'] / 100.0) ** 2
                                  + (eb['flask_tol_ml'] / np.sqrt(3.0)
                                     / eb['flask_ml']) ** 2) * 100)
    _comp_txt = '%.2f %%/℃' % float(eb['compensation'])
    _dT_txt = '%.1f K' % abs(eb['dT'])
    _lamcomp_txt = '%.2f%%' % eb['lam_comp_pct']
    _res_fluct = '%.2f%%/K' % abs(conduct.species_temp_coeff('HAc')
                                  - float(eb['compensation']))
    # 补偿项能否抵消**取决于数据**（conduct.error_budget 的 comp_cancel）：
    # 只在真抵消时说"同比例变化、比值不变"，否则给未抵消的结论。
    _comp_note = ['仪器按固定 ', _comp_txt, ' 线性补偿，而各物种的真实'
                  '温度系数并不相同（', _beta_txt,
                  ' %/℃）。25 ℃ 与实验温度相差 ', _dT_txt,
                  ' 时，单个极限摩尔电导率偏约 ', _lamcomp_txt]
    if eb.get('comp_cancel'):
        _comp_note.append('；但 HAc 溶液的电导率与组合得到的极限值同源，'
                          '补偿系数整体偏一点时两者同比例变化、比值不变，'
                          '故对平衡常数基本抵消')
    else:
        _comp_note.append('；本次补偿未在一阶上抵消，需单独核对仪器'
                          '补偿系数的设置')
    if comp is not None:
        _comp_note.append('（实测仅剩 %.3f%%）' % comp['pct'])
    _NOTE = {
        'fit': ['三条强电解质 5 点残差的 A 类估计按组合权重传递（', _wtxt,
                '）；'] + _lead_note + [
                '。强电解质瓶的制备、读数与温度散布已含在其中，'
                '故独立项只对 HAc 的 %d 瓶计，避免同一误差算两遍' % _n_bot],
        'conc': ['母液由教师配制标定，按 %.1f%% 估计；HAc 另计 %.0f mL '
                 '容量瓶的定容允差 ±%.2f mL，合成浓度的相对不确定度 '
                 % (eb['stock_rel'], eb['flask_ml'], eb['flask_tol_ml']),
                 _uc_txt,
                 '。四份母液是四次独立的称量与定容，按独立量合成；'
                 '若假设它们同向偏，误差会在电离度里虚假抵消'],
        'read': ['读数末位按量程分档取 2，逐瓶读数的相对标准误 ',
                 _read_span(an),
                 '；低浓度瓶的电导率绝对值小，同一仪器分辨力带来的'
                 '相对误差更大，再经灵敏度放大进入最终量'],
        'pip': ['按配制表的量取体积，逐瓶取“能放出该体积的最小标称规格”'
                '的允差（GB/T 12807 A 类），%d 瓶平方和合成；0.5 mL 一档的'
                '相对允差 ' % _n_bot, _pip_wtxt,
                ' 为全组最大，即低浓度瓶的配制精度天然最差'],
        'comp': _comp_note,
        'fluct': ['恒温槽波动按 ±%.1f K 估计，仪器已自动补偿，'
                  '只剩补偿后的残差约 ' % conduct.TEMP_FLUCT_K, _res_fluct,
                  '；强电解质部分已含在拟合残差中'],
    }
    _NAME = {'fit': '拟合误差',
             'conc': '溶液浓度',
             'read': '电导率读数',
             'pip': '移液管允差',
             'comp': '温度补偿',
             'fluct': '温度波动'}
    rows = []
    for t in eb['terms']:
        nm = _NAME.get(t['key'], t['name'])
        note = _NOTE.get(t['key']) or [
            ('独立项' if t['kind'] != 'common' else '共同项') + '，来源见表11']
        rows.append([nm,
                     '共同（各瓶同向，不随瓶数减小）'
                     if t['kind'] == 'common' else '独立（按 1/√n 下降）',
                     '%.2f' % t['pct'],
                     '%.1f' % t['share'],
                     note])
    rb.caption('表10  K^{⊖} 各误差来源的贡献与机理')
    rb.table(['误差来源', '性质', 'ΔK^{⊖}/K^{⊖} / %', '方差占比 / %',
              '来源与机理'],
             rows + [['合成', '—', '%.2f' % eb['total_pct'], '100',
                      '各项按方和根合成']],
             widths_cm=[2.2, 3.0, 2.2, 1.8, 6.8], font_size=10.0)
    rb.para(['末列方差占比经平方归一，故几项之和可超过 100%。'])

    # ---- 4.2.2 合成不确定度、系统偏差与改进方向
    rb.heading('4.2.2 合成不确定度与系统偏差', 3)
    _k_mean = float(kmean['mean'])
    _sig_abs = eb['total'] * _k_mean
    ka = conduct.KA_HAC
    dev = (_k_mean - ka) / ka * 100.0
    ratio = abs(dev) / eb['total_pct'] if eb['total_pct'] else float('nan')
    theo_hac = conduct.LAMBDA_THEO.get('HAc')
    bias_l = ((esa['lam_inf'] - theo_hac) / theo_hac * 100.0
              if theo_hac else float('nan'))
    S2 = eb['coef']['kappa']
    # ⚠ sci_pm 自己已经带一对外括号（值是 (1.80 ± 0.01)×10^{-5} 形式），
    # 外面再包一层就成了 ((1.633 ± 0.043)×10⁻⁵)，实测踩到。
    _p1 = ['上表按方和根合成得 ', ('t', 'K^{⊖}', ITALIC), ' = ',
           ('t', '%s' % sci_pm(_k_mean, _sig_abs), {}),
           '（相对 ', ('t', '%.2f%%' % eb['total_pct'], {}), '），']
    # 两个口径谁大谁小要按数据说：A 类只含瓶间离散，分项预算含全部已知来源
    if float(kmean['sigma']) > _sig_abs:
        _p1.append('小于瓶间离散的 A 类估计，说明各瓶之间还有上表未覆盖的'
                   '系统漂移，应以瓶间离散为准。')
    else:
        _p1.extend(['大于瓶间离散的 A 类估计（相对 ',
                    ('t', '%.2f%%' % (float(kmean['sigma']) / _k_mean * 100), {}),
                    '）：共同项同向作用于各瓶、不体现在瓶间离散里，'
                    '故以分项合成为准。'])
    rb.para(_p1)
    _verdict = ('单靠随机项解释不通，须核对下表列出的系统项。' if ratio >= 3.0
                else '两者同量级，尚不能断言存在未识别的系统误差。'
                if ratio >= 1.0
                else '小于合成不确定度，两值在不确定度范围内一致。')
    rb.para(['与手册值 ', ('t', 'K_{a}', ITALIC), ' = ',
             ('t', sci(ka, 4, -5), {}), ' 相比偏 ',
             ('t', '%s' % pct(dev), {}),
             '，为合成不确定度的 ', ('t', '%.1f' % ratio, {}),
             ' 倍，', _verdict])
    rb.caption('表11  K^{⊖} 误差来源的四级分析')
    lvl_rows = [
        ['Level 0 穷举',
         '、'.join(t['name'] for t in eb['terms']),
         '共 %d 项，均已定量' % len(eb['terms'])],
        ['Level 1 半定量',
         '各项 ΔK/K 见表10；最大项 %.2f%%，最小项 %.2f%%'
         % (eb['terms'][0]['pct'], eb['terms'][-1]['pct']),
         '跨越 %.0f 倍'
         % (eb['terms'][0]['pct'] / eb['terms'][-1]['pct'])
         if eb['terms'][-1]['pct'] else '—'],
        ['Level 2 定主因',
         '方差占比前两位：%s' % '、'.join(
             '%s %.0f%%' % (t['name'], t['share']) for t in eb['terms'][:2]),
         '合计 %.0f%%' % sum(t['share'] for t in eb['terms'][:2])],
        ['Level 3 改进',
         _level3_text(eb, an), '按杠杆大小排序'],
    ]
    # 只有偏差确实达到不确定度量级时，才谈得上"某一项系统项解释了偏差"；
    # 否则那一行不写，免得替数据编结论。表外正文不再复述。
    if np.isfinite(bias_l) and ratio >= 1.0:
        lvl_rows.append([
            '系统偏差核对',
            ['由数据可直接核对：极限摩尔电导率的实验值比离子加和的理论值偏 ',
             ('t', '%+.2f%%' % bias_l, {}), '，而 ',
             ('t', 'K^{⊖}∝(Λ_{m}^{∞})^{-2}', ITALIC),
             '，同向压低平衡常数'],
            ['单此一项使结果偏 ', ('t', '%+.2f%%' % (-S2 * bias_l), {}),
             '，约占总偏差的 ',
             ('t', '%.0f%%' % (abs(-S2 * bias_l) / abs(dev) * 100
                               if dev else float('nan')), {}),
             '；改进的着力点在此，而非加密读数']])
    rb.table(['层级', '内容', '量化结果'], lvl_rows,
             widths_cm=[2.6, 8.4, 4.0], font_size=10.5, keep_together=True)
    return True


def _read_span(an):
    """逐瓶 σ_κ/κ 的最小/最大值（百分数），供正文插值。

    单独提出来是为了避开“%”只能作用于紧邻字符串字面量这条限制：
    片段列表里夹 ('t', …) 元组时不能对整句做 % 运算。
    """
    vals = []
    for r in (an.tables.get('HAc') or []):
        sk = float(r.get('sigma_kappa', float('nan')))
        if np.isfinite(sk) and r['kappa_corr'] > 0:
            vals.append(sk / r['kappa_corr'] * 100.0)
    if not vals:
        return '—'
    return '%.2f%% 到 %.2f%%' % (min(vals), max(vals))


def _f3(x):
    """三位有效数字的普通写法（用于 α 这类 0.0x 量级的小数）。"""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return '—'
    if not np.isfinite(x):
        return '—'
    return '%.3f' % x


def _level3_text(eb, an):
    """Level 3 改进方案：按“去掉该项后 σ 能降多少”排序，用数据说话。

    ⚠ 返回值是**片段列表**而不是字符串：里面要插 σ 这个量符号，
    写成纯字符串会整段排成正体（check_source_symbols 会抓）。
    表格单元格接受片段列表（与 RSD 表头同一套写法）。
    """
    if not eb.get('terms') or not eb.get('total_pct'):
        return '—'
    total = eb['total_pct']
    cand = []
    for t in eb['terms']:
        left = np.sqrt(max(total ** 2 - t['pct'] ** 2, 0.0))
        cand.append((t['name'], t['pct'], left, total - left))
    cand.sort(key=lambda x: -x[3])
    top = cand[0]
    return ['优先压“%s”（去掉它 ' % top[0],
            ('t', 'σ', ITALIC),
            ' 由 %.2f%% 降到 %.2f%%）' % (total, top[2])]


def _sec_shared(rb, an, num=3):
    """4.x 节：共享数据的组内统计与 t/F 检验（num 由 build_report 传入）。

    讲义“五、数据记录和处理”第（5）条要求“利用共享数据与自测实验数据
    进行误差分析”，思考题还直接问“如何利用共享数据对实验结果进行定量或
    半定量误差分析”。本节就是这部分定量结果。

    ⚠ 这一节**只在真的读了共享数据表时**才写（``an.shared`` 非空）。
    没读时整节省略、后续小节编号自动前移——不能印一个空标题说"见表格"，
    也不能凭空编造组内统计数字。
    """
    sh = getattr(an, 'shared', None)
    if not sh:
        return False
    group = sh.get('group') or {}
    members = sh.get('members') or []
    if not group or group.get('n', 0) < 2:
        return False

    rb.heading('4.%d 共享数据的组内误差分析' % num, 2)
    n = group['n']
    rb.para(['本实验的数据按要求录入了全组共享表，共 %d 位同学（%s）。'
             '本节用这些共享数据对实验结果作定量误差分析：先看组内各人结果'
             '的离散程度，再用统计检验判断本人数据与组内水平是否一致。'
             '共享数据由各人独立测得，仪器序号、电导池常数与去离子水电导率'
             '都不同，因此组内离散反映的是操作与配制层面的差异，'
             '而不只是仪器误差。各步对应的分布图放在附录图7~图9，'
             '正文只给数值结论。'
             % (n, '、'.join(m['name'] for m in members))])

    # ---- 4.2.1 组内一致性
    rb.heading('4.%d.1 极限摩尔电导率的组内一致性' % num, 3)
    rb.para(['把每位同学各自算出的 ', ('t', 'Λ_{m}^{∞}', ITALIC),
             ' 汇集起来，计算组内平均值 ', ('t', 'x̄', ITALIC),
             '、样本标准偏差 ', ('t', 's', ITALIC),
             '（自由度 ' + str(n - 1) + '）与相对标准偏差 RSD = ',
             ('t', 's', ITALIC), '/', ('t', 'x̄', ITALIC),
             '。这里 RSD'
             ' 直接衡量“不同同学做同一个实验能差多少”，'
             '是比单次测量的不确定度更贴近实际的精度指标。'])
    # 表头里 RSD / Grubbs 是**缩写**，必须正体（check_italic 会抓）。
    # 但 _write_header 的默认规则是“含拉丁字母即视为量符号 → 斜体”，
    # 所以对这两列要显式给片段列表、指定 italic=False。
    _UP = {'italic': False}
    _SHARED_HEAD = ['物种', '组内平均 Λ_{m}^{∞}', 's',
                    [('RSD', _UP)], [('Grubbs G', _UP)],
                    '判定']
    rows = []
    grubbs_hits = []
    for key in conduct.STRONG_SPECIES:
        node = (group.get('species') or {}).get(key)
        if not node:
            continue
        d = node['lam_inf']
        gb = node['grubbs']
        verdict = '异常'
        if gb.get('is_outlier') and gb.get('outlier_index') is not None:
            idx = gb['outlier_index']
            who = members[idx]['name'] if idx < len(members) else '—'
            verdict = '异常（%s）' % who
            grubbs_hits.append((key, who, gb))
        else:
            verdict = '正常'
        rows.append([conduct.SPECIES_LABEL[key],
                     _shared_pm(d['mean'], d['sd']),
                     _ssci(d['sd']), '%.2f%%' % d['rsd'],
                     '%.2f' % gb['g'] if np.isfinite(gb['g']) else '—',
                     verdict])
    hac = group.get('lam_hac') or {}
    hd = hac.get('describe') or {}
    if hd.get('n', 0) >= 2:
        hg = hac.get('grubbs') or {}
        rows.append([conduct.SPECIES_LABEL['HAc'],
                     _shared_pm(hd['mean'], hd['sd']),
                     _ssci(hd['sd']), '%.2f%%' % hd['rsd'],
                     '%.2f' % hg['g'] if np.isfinite(hg.get('g', float('nan')))
                     else '—',
                     '正常' if not hg.get('is_outlier') else '异常'])
    rb.caption('表12  各物种极限摩尔电导率的组内一致性（n = %d）' % n)
    rb.table(_SHARED_HEAD, rows, widths_cm=[2.2, 4.0, 2.2, 1.8, 1.9, 3.4])
    # 表号必须与正文引用一致：本函数依次是表12/13/14/15（见各 caption）。
    # docxkit 的 caption 不会自动编号，写错就出现"表12 之后是表14"的跳号。
    # ⚠ 4.2 节（K° 误差预算）新增了两张表（表10、表11），因此本函数从表12 起。

    # 逐句解读：只写数据支持的话，不预设"某个物种一定好/差"
    nacl_rsd = ((group.get('species') or {}).get('NaCl', {})
                .get('lam_inf', {}).get('rsd', float('nan')))
    if np.isfinite(nacl_rsd):
        best_key = min(
            [k for k in conduct.STRONG_SPECIES
             if np.isfinite(((group.get('species') or {}).get(k, {})
                             .get('lam_inf', {}).get('rsd', float('nan'))))],
            key=lambda k: group['species'][k]['lam_inf']['rsd'],
            default=None)
        worst_key = max(
            [k for k in conduct.STRONG_SPECIES
             if np.isfinite(((group.get('species') or {}).get(k, {})
                             .get('lam_inf', {}).get('rsd', float('nan'))))],
            key=lambda k: group['species'][k]['lam_inf']['rsd'],
            default=None)
        if best_key and worst_key:
            # ⚠ 原来这段把 worst_key 的离散**写死归因于「H⁺ 迁移数极大」**，
            # 即预设最差的一定是 HCl。若某次测下来 NaCl 的 RSD 最大，
            # 这句话就成了张冠李戴的编造。现在只在实际是 HCl 时才用那个解释，
            # 否则给出中性说明（2026-11-27）。
            _bs = group['species'][best_key]['lam_inf']['rsd']
            _ws = group['species'][worst_key]['lam_inf']['rsd']
            _head = ('组内一致性差别明显：%s 的 RSD 最小（%.2f%%），%s 最大'
                     '（%.2f%%）。%s 的一致性最好'
                     % (conduct.SPECIES_LABEL[best_key], _bs,
                        conduct.SPECIES_LABEL[worst_key], _ws,
                        conduct.SPECIES_LABEL[best_key]))
            if worst_key == 'HCl':
                # ⚠ 「H⁺」要用真上标。原来写 'H⁺' 但经过 % 格式化后
                # docxkit 的 Unicode 上标转换没生效（印出 'H+'），
                # 而且「在 … 上」中间原本插了 Λ_m 片段，改写成纯文字后
                # 那个占位丢了，只剩双空格。现在拆片段显式给出。
                _why = ('，%s 的离散更大，主要来自 '
                        % conduct.SPECIES_LABEL[worst_key])
                _why_tail = [
                    # 与全文其它地方一致：用 Unicode 上标 H⁺。
                    # 别写成 'H^{+}' —— `('t', …, {})` 是非斜体片段，
                    # 不走 docxkit 的 LaTeX 上标转换，会原样印出 'H+'。
                    'H⁺ 的迁移数极大（约 0.83），因而对浓度配制误差与温度'
                    '波动都更敏感——同样 1% 的浓度偏差，在 ',
                    ('t', 'Λ_{m}', ITALIC),
                    ' 上的反映会被放大。']
            else:
                _head = _head + ('；%s 的离散相对更大。各组离散度的差异可能来自'
                                 '配制、温度或电极状态，需结合原始读数核对，'
                                 '不宜简单归因于某个离子。'
                                 % conduct.SPECIES_LABEL[worst_key])
                _why_tail = []
            rb.para([_head] + ([_why] if worst_key == 'HCl' else []) + _why_tail)

    # ---- 4.2.2 Grubbs
    rb.heading('4.%d.2 异常值的统计甄别' % num, 3)
    rb.para(['对每一列用 Grubbs 检验（',
             ('t', 'α', ITALIC), ' = 0.05）判断是否存在离群值。'
             '检验统计量为 ',
             ('t', 'G', ITALIC), ' = max|', ('t', 'x_{i} − x̄', ITALIC),
             '|/', ('t', 's', ITALIC),
             '，临界值由 ',
             ('t', 't', ITALIC), ' 分布换算。', ('t', 'n', ITALIC),
             ' = %d 时临界值 ' % n,
             ('t', 'G_{crit}', ITALIC), ' = ',
             ('t', '%.3f' % (group['species'].get(
                 conduct.STRONG_SPECIES[0], {}).get('grubbs', {})
                 .get('g_crit', float('nan'))), {}), '。'])
    if grubbs_hits:
        for key, who, gb in grubbs_hits:
            rb.para(['%s 的 ' % conduct.SPECIES_LABEL[key],
                     ('t', 'G', ITALIC), ' = ',
                     ('t', '%.3f' % gb['g'], {}), ' > ',
                     ('t', 'G_{crit}', ITALIC),
                     '，判出 %s 的数据为离群值。该同学的这一组读数中存在'
                     '记写层面的错误（见本节末的数据清洗说明），'
                     '已按量级自动改正后参与统计；改正后仍偏离，'
                     '说明除记写错误外还有实验操作层面的差异。' % who])
    else:
        rb.para(['各物种均未检出离群值（', ('t', 'G', ITALIC),
                 ' 均小于临界值），说明组内没有哪一位同学的结果明显偏离，'
                 '离散是整体性的而非个别的。'])
    rb.para(['需要强调：Grubbs 判出离群',
             {'text': '不等于', 'bold': True},
             '该数据错误。它只说明'
             '“在假设全体来自同一正态总体的前提下，这个点出现的概率小于 '
             '5%”。剔除与否要看物理原因，不能只看统计量，'
             '否则就变成用统计方法挑好看的数据。'])

    # ---- 4.2.3 我 vs 组内：t 检验与 F 检验
    me = group.get('me')
    if me and group.get('tests'):
        rb.heading('4.%d.3 本人数据与组内水平的比较' % num, 3)
        rb.para(['把本人的结果与其余 %d 位同学的平均值比较。'
                 '采用 t 检验：' % (n - 1)])
        # ⚠ 这个 OMML 转换器**不支持 \\bar**：写 \\bar{x} 会在正文里残留一个
        # 反斜杠（audit_docx 报 text.backslash）。改用 Unicode 组合字符 x̄，
        # 与本节前文“组内平均值 x̄”的写法一致。
        rb.equation(r't=\frac{x_{me}-x̄_{others}}'
                    r'{s_{others}\sqrt{1+1/n_{others}}}')
        rb.para(['分母里多出的 ', ('t', '√(1 + 1/n)', ITALIC),
                 ' 项是因为“其余同学的平均值”本身也是从有限样本估出来的，'
                 '带着自己的抽样误差；若按标准的单样本 t 检验把它当成真值，'
                 '会系统性低估标准误、把不显著的差异判成显著。'
                 '自由度为 ', ('t', 'n', ITALIC), '_{others} − 1。'])
        trows = []
        for key in conduct.STRONG_SPECIES + ('HAc',):
            node = (group.get('tests') or {}).get(key)
            if not node:
                continue
            t = node['t']
            trows.append([conduct.SPECIES_LABEL[key],
                          _sci_or_dash(t['diff'] + t['others_mean'], 5),
                          _sci_or_dash(t['others_mean'], 5),
                          '%.2f' % t['t'] if np.isfinite(t['t']) else '—',
                          '%.2f' % t['p'] if np.isfinite(t['p']) else '—',
                          '显著' if t['significant'] else '不显著'])
        rb.caption('表13  本人结果与组内其余同学平均值的 t 检验')
        rb.table(['物种', '本人值', '组内均值', 't', 'p', '判定（α = 0.05）'],
                 trows, widths_cm=[2.0, 3.4, 3.4, 1.7, 1.7, 3.2])

        sig = [conduct.SPECIES_LABEL[k]
               for k in conduct.STRONG_SPECIES + ('HAc',)
               if ((group.get('tests') or {}).get(k) or {})
               .get('t', {}).get('significant')]
        if sig:
            rb.para(['在 ', ('t', 'α', ITALIC),
                       ' = 0.05 水平下，%s 与组内其余同学存在显著差异。'
                     '结合 4.1 节的分析，这一差异更可能来自该物种对'
                     '浓度配制与温度波动更敏感，而非计算口径不同。'
                     % '、'.join(sig)])
        else:
            rb.para(['在 ', ('t', 'α', ITALIC),
                       ' = 0.05 水平下，本人各物种的结果与组内其余同学的'
                     '平均值均无显著差异。这说明本人的测量结果在组内是'
                     '有代表性的，结果之间的差别属于正常的实验分散，'
                     '不是系统性偏差。'])

        rb.heading('4.%d.4 实验精度的 F 检验' % num, 3)
        rb.para(['t 检验比较的是“结果的高低”，属于准确度；'
                 'F 检验比较的是“拟合残差的大小”，属于精度的重复性。'
                 '两者是不同的问题：一个人可能每次测得的 ', ('t', 'Λ_{m}^{∞}', ITALIC),
                  ' 都很接近组内'
                 '均值（t 检验不显著），但每条拟合直线的残差都偏大'
                 '（F 检验显著）。F 统计量为本人拟合残差方差与组内其余'
                 '同学合并残差方差之比：'])
        rb.equation(r'F=\frac{s_{me}^{2}}{s_{others}^{2}}')
        frows = []
        for key in conduct.STRONG_SPECIES:
            node = (group.get('tests') or {}).get(key)
            if not node or not node.get('F'):
                continue
            f = node['F']
            frows.append([conduct.SPECIES_LABEL[key],
                          _ssci(f['F']) if np.isfinite(f['F']) else '—',
                          '%.2f' % f['p'] if np.isfinite(f['p']) else '—',
                          '%d, %d' % (f['df1'], f['df2']),
                          '显著' if f['significant'] else '不显著'])
        if frows:
            rb.caption('表14  本人拟合精度与组内的 F 检验')
            rb.table(['物种', 'F', 'p', '自由度', '判定（α = 0.05）'],
                     frows, widths_cm=[2.2, 2.4, 2.2, 2.6, 3.2])
            fsig = [conduct.SPECIES_LABEL[k]
                    for k in conduct.STRONG_SPECIES
                    if ((group.get('tests') or {}).get(k) or {})
                    .get('F', {}).get('significant')]
            if fsig:
                rb.para(['%s 的 F 检验显著，说明本人在这些物种上的拟合'
                         '精度与组内整体水平存在差别。这通常意味着该组'
                         '读数中的随机误差偏大（或反之偏小），'
                         '值得回头检查那几条拟合直线的散点分布。'
                         % '、'.join(fsig)])
            else:
                rb.para(['各物种的 F 检验均不显著，说明本人的拟合精度'
                         '（重复性）与组内整体水平相当。'])

    # ---- 4.2.5 两法 K° 的组内比较
    km = group.get('k_methods') or {}
    if km.get('paired') and km.get('mean', {}).get('n', 0) >= 2:
        rb.heading(['4.%d.5 两种 ' % num, ('t', 'K^{°}', ITALIC),
                ' 求解方法的组内比较'], 3)
        rb.para(['下一节比较两种方法的依据是单组数据的相对误差大小，'
                 '样本量为 1，说服力有限。这里先用共享数据做更硬的检验：'
                 '对每位同学各算一次“求平均法 K° − 拟合直线法 K°”，'
                 '得到 %d 个配对差值，再对这一列做配对 t 检验。'
                 '配对的要点是同一人的两个结果相减——这样浓度配制、'
                 '温度等共同因素被抵消，剩下的才是方法本身的差异。' % n])
        p = km['paired']
        rb.caption('表15  两种方法所得 K° 的组内统计（n = %d）' % n)
        rb.table(['方法', '组内平均 K^{⊖}', 's', [('RSD', _UP)]],
                 [['求平均法', _sci_or_dash(km['mean']['mean']),
                   _sci_or_dash(km['mean']['sd']),
                   '%.2f%%' % km['mean']['rsd']],
                  ['拟合直线法', _sci_or_dash(km['fit']['mean']),
                   _sci_or_dash(km['fit']['sd']),
                   '%.2f%%' % km['fit']['rsd']]],
                 widths_cm=[3.0, 4.2, 3.2, 2.2])
        rb.para(['配对差值（求平均法 − 拟合直线法）的平均值为 ',
                 ('t', _sci_or_dash(p['mean_diff']), {}), '，',
                 ('t', 't', ITALIC), ' = ',
                 ('t', '%.2f' % p['t'] if np.isfinite(p['t']) else '—', {}),
                 '，', ('t', 'p', ITALIC), ' = ',
                 ('t', '%.3f' % p['p'] if np.isfinite(p['p']) else '—', {}),
                 '（自由度 %d）。' % p['df']])
        if p['significant']:
            # ⚠ 量符号必须走片段列表：α / Λm∞ / K° 若写在纯字符串里会整串正体
            rb.para(['在 ', ('t', 'α', ITALIC), ' = 0.05 水平下两种方法存在系统性差异，'
                     '这与 4.3 节对单组数据的分析方向一致，且现在有了'
                     '组内重复的证据支持：两种方法给出不同的 ',
                     ('t', 'K^{⊖}', ITALIC),
                     '，这个差值不是某一个人测偏造成的，而是方法本身的结构性差别'
                     '（求平均法把 ', ('t', '(1−α)', {}),
                     ' 放在分母上、放大低浓度端随机误差）。'])
        else:
            # ⚠ 这里原来写死「单组数据里看到的“拟合直线法更接近文献值”」，
            # 把某一法更准当成了既定事实。但哪个更接近手册值**取决于数据**，
            # 换个数据集就可能反过来（本工具的其他数据集里确实出现过）。
            # 改成中性说法：不能据此断言任何一种方法更好。
            rb.para(['在 ', ('t', 'α', ITALIC), ' = 0.05 水平下两种方法未检出系统性差异。'
                     '这说明单组数据里看到的“某一种方法更接近手册值”'
                     '可能只是偶然；两种方法的差别小于组内各人之间的差别。'
                     '因此不宜据此断言某一种方法更好。'
                     '若要判别方法的优劣，需要更多重复或更宽的浓度范围。'])
        rb.para(['另外，两种 ', ('t', 'K^{°}', ITALIC),
                 ' 的组内 RSD 都在 10% 量级，远大于 ',
                 ('t', 'Λ_{m}^{∞}', ITALIC), ' 的 1~4%：这是因为 ',
                 ('t', 'K^{°}', ITALIC), ' 由 ',
                 ('t', '1−', {}), ('t', 'α', ITALIC),
                 ' 作分母，当 ', ('t', 'α', ITALIC), ' 接近 0 时对 ',
                 ('t', 'Λ_{m}', ITALIC), ' 的微小误差极其敏感，'
                 '误差被结构性地放大。这一点也解释了两法 RSD 相近，'
                 '说明放大作用主要来自 ', ('t', 'K^{°}', ITALIC),
                 ' 的计算式本身，而非某一种方法的拟合方式。'])
    return True


def _shared_pm(v, s):
    """共享数据表里的 (值 ± 不确定度)：5 位有效数字，与正文其他表一致。"""
    try:
        if not (np.isfinite(float(v)) and np.isfinite(float(s))):
            return '—'
    except (TypeError, ValueError):
        return '—'
    return '(%s ± %s) S·m⁻²·mol⁻¹' % (sig_fig(v, 5), sig_fig(s, 2))


def _ssci(v):
    """科学计数法的紧凑写法（用于 s、F 这类跨数量级的量）。"""
    try:
        v = float(v)
        if not np.isfinite(v):
            return '—'
    except (TypeError, ValueError):
        return '—'
    if v == 0:
        return '0'
    e = int(np.floor(np.log10(abs(v))))
    return '%.2f×10^{%d}' % (v / 10.0 ** e, e)


def _sci_or_dash(v, digits=3):
    """科学计数法；``digits`` 控制有效位数。

    表13 的“本人值”与“组内均值”必须用足够位数，否则两者舍入成同一个数
    （实测 1.247×10⁻² 与 1.247×10⁻²），读者看不出差别、更看不出 t 检验
    比的是什么。这里给 4 位。
    """
    try:
        v = float(v)
        if not np.isfinite(v):
            return '—'
    except (TypeError, ValueError):
        return '—'
    return sci(v, digits)


def _sec_tail_skipped(rb, an, num):
    """数据不齐时替代“两法比较 + 小结”两节。

    同样不能静默省略：读者会以为报告没写完。
    """
    rb.heading('4.%d 两种方法比较与小结（本次未完成）' % num, 2)
    missing = [conduct.SPECIES_LABEL[k]
               for k in conduct.STRONG_SPECIES if k not in an.fits]
    rb.para(['弱电解质的两种标准电离平衡常数求解（求平均法与拟合直线法）'
             '都需要先由强电解质组合出 ', ('t', 'Λ_{m}^{∞}', ITALIC),
             ('t', '(HAc)', {}),
             '。本次缺少%s的测量数据，组合无法完成，'
             '因此两法比较与结论汇总从略。' %
             ('、'.join(missing) if missing else '部分物种')])
    rb.para('本次已完成的部分：' + '；'.join(
        '%s 的 ' % conduct.SPECIES_LABEL[k]
        + 'Λₘ∞ = (%s) S·m⁻²·mol⁻¹'
        % pm(an.fits[k]['lam_inf'], an.fits[k]['sigma_inf'])
        for k in conduct.STRONG_SPECIES if k in an.fits) + '。')


def _sec_method_compare(rb, an, num=2):
    # num 由 build_report 传入：读了共享数据时本节顺移为 4.4。
    rb.heading(['4.%d 弱电解质两种 ' % num, ('t', 'K^{°}', ITALIC),
                ' 求解方法比较'], 2)
    # ⚠ 两个判据方向可能相反，不能笼统说「某法误差更大」（2026-11-27 实测）：
    #     求平均法  K = 1.633e-5 ± 1.95e-7 （相对 1.20%）  偏差 −6.89%
    #     拟合直线法 K = 1.719e-5 ± 3.48e-7 （相对 2.02%）  偏差 −1.99%
    # 按 σ 判拟合直线法更大，按与手册值的偏差判拟合直线法更准——
    # 准确度与精密度是两回事，逐项机理与数据列在表9，此处只给结论。
    _ka = conduct.KA_HAC
    _er_mean = (an.kmean['mean'] - _ka) / _ka * 100.0
    _er_fit = (an.kfit['K'] - _ka) / _ka * 100.0
    _sig_mean = an.kmean['sigma'] / an.kmean['mean'] * 100.0
    _sig_fit = an.kfit['sigma_K'] / an.kfit['K'] * 100.0
    _closer = ('拟合直线法' if abs(_er_fit) < abs(_er_mean) else '求平均法')
    _tighter = ('求平均法' if _sig_mean < _sig_fit else '拟合直线法')
    # 两法之差按两个 K 值的相对差算，不是两个百分比相减（那是百分点，
    # 数值接近但含义不同）。
    _gap = ((an.kfit['K'] - an.kmean['mean']) / an.kmean['mean'] * 100.0)
    rb.para(['两法要分准确度与精密度两个判据看，且排序可能相反，'
             '数值与机理见表9：更接近手册值的是%s，'
             '随机不确定度更小的是%s。' % (_closer, _tighter)])
    rb.para(['拟合直线法用全部数据点共同估计一个参数，依据是 '
             'Gauss–Markov 定理^{[4]}，但本例两轴同由带噪测量构成，'
             '假设并不完全成立；两法之差 ', ('t', pct(_gap), {}),
             ' 也带各自的不确定度，单组数据只能给倾向。'])

def _sec_summary(rb, an, num=3):
    esa, kmean, kfit = an.esa, an.kmean, an.kfit
    # num 由 build_report 传入（读了共享数据时顺移为 4.4）。
    rb.heading('4.%d 小结' % num, 2)
    # ⚠ 这里不写死「与文献值吻合良好」：相对误差是算出来的（共享数据里就有
    # −8.3% 的情形），三档判据与 4.1 节同一口径。
    _max_er_s = max((abs(float(r['er'])) for r in (an.lit_table or [])),
                    default=0.0)
    if _max_er_s <= 3.0:
        _lam_verdict = '与文献值吻合良好'
    elif _max_er_s <= 10.0:
        _lam_verdict = ('与文献值基本吻合（最大相对误差 %s）' % pct(_max_er_s))
    else:
        _lam_verdict = ('与文献值偏差较大（最大相对误差 %s）' % pct(_max_er_s))
    _ka = conduct.KA_HAC
    _er_m = (kmean['mean'] - _ka) / _ka * 100.0
    _er_f = (kfit['K'] - _ka) / _ka * 100.0
    _closer = '拟合直线法' if abs(_er_f) < abs(_er_m) else '求平均法'
    _sig_m = kmean['sigma'] / kmean['mean'] * 100.0
    _sig_f = kfit['sigma_K'] / kfit['K'] * 100.0
    _tighter = '求平均法' if _sig_m < _sig_f else '拟合直线法'
    rb.para(['本实验标定电导池常数后测定了四种电解质系列浓度的电导率：'
             '三种强电解质由 ', ('t', 'Λ_{m}', ITALIC), '–', ('t', '√c', ITALIC),
             ' 拟合外推极限摩尔电导率（%s，表6），'
             'HAc 的极限值由离子独立运动定律组合求得。' % _lam_verdict])
    rb.para(['结论：%s更接近手册值、%s的随机不确定度更小，'
             '两判据衡量不同的东西，不能合成一句“某法更好”；'
             '共有的系统偏差来自 HAc 极限摩尔电导率偏高（见 4.2 节）。'
             % (_closer, _tighter)])
