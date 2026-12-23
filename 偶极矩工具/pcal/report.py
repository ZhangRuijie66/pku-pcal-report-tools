# -*- coding: utf-8 -*-
"""生成《稀溶液法测定极性分子的偶极矩》实验报告 .docx。

结构照同课程 2025 年参考报告（2300012602-李晨曦-偶极矩）：
    封面
    摘要 / 关键词
    1 引言（预留预习图片位置）
    2 实验部分（2.1 仪器和试剂 / 2.2 实验内容：配制、电容、密度、折射率）
    3 数据与结果
      3.1 摩尔分数的计算（表1）
      3.2 介电常数的数据处理（表2 电容、表3 ε、图2 ε–x 拟合）
      3.3 密度的数据处理（表4 密度、图3 ρ–x 拟合、表5 比重瓶）
      3.4 偶极矩的计算（A/B/C → P̄₂^∞ → R → μ）
    4 讨论与结论
      4.1 主要误差来源（表6 置零归因 + 电容误差假设；4.1.2 温度；4.1.3 原子极化度）
      4.2 直接测量法和外延法所得结果比较（表7）
      4.3 DE45 密度计和比重瓶的比较
      4.4 小结
    参考文献

排版口径与 skill 一致：只报数值的式子一律普通文本；代入计算才用公式对象；
结果末位与不确定度末位对齐（± 两侧留空格）。
"""
from __future__ import annotations

import decimal
import os

import numpy as np
from docx.shared import Cm

from . import dipole
from . import plotting
from .docxkit import ReportBuilder
from . import report_check
from .sigfig import k, val, unc, pm, pct, sci, sci_pm

ITALIC = {'italic': True}
TITLE = '稀溶液法测定极性分子的偶极矩'
INTRO_BLANK_LINES = 26
SIG_DIGITS = 2

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, 'assets')
INTRO_IMG = os.path.join(ASSETS, '引言图.jpg')

MATH = lambda s: ('m', s)          # 表格里的公式单元格


def _ok(v):
    """这一项到底算出来了没有（None / NaN / inf 都算「还没有」）。

    默认首屏是空表（服务器不再自动载入示例），残缺数据时内核把算不出的量
    给成 NaN（见 dipole._f）。这里判的是「能不能举数值算例」：不能就只写
    公式本身，绝不把 nan 印进报告。
    """
    try:
        return bool(np.isfinite(float(v)))
    except (TypeError, ValueError):
        return False


def _filled_sols(r):
    """只取**填过任何读数**的溶液行。

    默认表格按示例规模铺了空白占位行（全 None，见 dipole.skeleton）：
    这种行不进报告表格——全「—」的行没有信息量，还把有效数据挤出版面；
    保留原始编号 s['no']，表格里行号仍与界面一致。缺读数格照常显示「—」。
    """
    return [s for s in (r.get('solutions') or []) if s.get('filled', True)]


def _example_sol(r, *keys):
    """报告举例用的溶液行：第一条指定量都能算出来的行（未必是 1 号）。"""
    for s in _filled_sols(r):
        if all(_ok(s.get(k)) for k in keys):
            return s
    return None


# ---------------------------------------------------------------- 数字格式


















# sci / sci_pm 已统一到 pcal/sigfig.py（canonical = _core/sigfig.py），
# 不要在本文件里再各写一份：历史上 6 个模块的本地副本对 None/NaN/inf
# 分化出 6 种行为（有的抛 TypeError/ValueError/OverflowError、有的把
# 破折号塞进科学记数法印成 (—)×10^{-5}），审计 B P1-3。
def _cell(*parts):
    """表头单元格统一包成片段列表：docxkit 按元素个数数表头列数。"""
    segs = []
    for p in parts:
        segs.append(tuple(p) if isinstance(p, (list, tuple)) else (str(p), {}))
    return segs


def _u1(u):
    """不确定度四舍六入五成双修约到 1 位有效数字，返回 (修约值, 量级指数)。"""
    d = decimal.Decimal(repr(abs(float(u))))
    q = decimal.Decimal(1).scaleb(d.adjusted())
    f = float(d.quantize(q, rounding=decimal.ROUND_HALF_EVEN))
    return f, decimal.Decimal(repr(f)).adjusted()


def unc1(u):
    """不确定度取 1 位有效数字（老师批注：取一位有效数字）。"""
    if not _ok(u) or float(u) == 0:
        return '—'
    f, e = _u1(u)
    return '%.*f' % (max(0, -e), f)


def val1(x, u):
    """测得值末位与 1 位有效数字的不确定度对齐。"""
    if not _ok(x) or not _ok(u) or float(u) == 0:
        return '—'
    _, e = _u1(u)
    v = decimal.Decimal(repr(float(x))).quantize(
        decimal.Decimal(1).scaleb(e), rounding=decimal.ROUND_HALF_EVEN)
    return '%.*f' % (max(0, -e), float(v))


def pm1(x, u):
    """「值 ± 不确定度」：不确定度 1 位有效数字、值末位对齐。"""
    if not _ok(x):
        return '—'
    if not _ok(u) or float(u) == 0:
        return k(x, 3)
    return '%s ± %s' % (val1(x, u), unc1(u))


def _dev_pct(v, ref):
    if not _ok(v) or not _ok(ref) or not float(ref):
        return '—'
    return pct(abs(float(v) - float(ref)) / float(ref) * 100.0)


def _temp_compare_segs(r):
    """比重瓶与 DE45 密度比较的温度口径（老师批注：温度不同不能直接比较）。"""
    rho_t, py_t, t_py = r.get('rho_temp'), r.get('pykno_temp'), r.get('T_py')
    diff = pct(r['E_r_pyc']) if _ok(r.get('E_r_pyc')) else '—'
    if rho_t is not None and py_t is not None and abs(rho_t - py_t) > 0.5:
        txt = ('两次测量温度不同（比重瓶 %s ℃、DE45 密度计 %s ℃），温度不同不能直接比较：'
               '正丁醇密度随温度升高而降低，上述相对偏差 %s%% 中包含温度差贡献，'
               '不能直接归因于两种方法的精度差异；应在同一温度下测量或换算至同一温度后再比较。'
               % (k(py_t, 1), k(rho_t, 1), diff))
    elif rho_t is not None and py_t is None:
        txt = ('比重瓶温度按 %s ℃ 计而 DE45 密度计槽温未单独记录，两次测量温度可能不同，'
               '温度不同不能直接比较：上述相对偏差 %s%% 可能包含温度差的影响，'
               '不能据此断定两种方法测量精度无显著差异。' % (k(t_py, 1), diff))
    elif rho_t is None and py_t is not None:
        txt = ('比重瓶测量温度为 %s ℃，而 DE45 密度计槽温未单独记录，两次测量温度可能不同，'
               '温度不同不能直接比较：上述相对偏差 %s%% 可能包含温度差的影响，'
               '不能据此断定两种方法测量精度无显著差异。' % (k(py_t, 1), diff))
    elif rho_t is None and py_t is None:
        txt = ('两次测量各自的温度均未单独记录（比重瓶水密度暂按实验温度 %s ℃ 取值，'
               '密度计槽温未知），温度不同不能直接比较：正丁醇密度对温度敏感，'
               '上述相对偏差 %s%% 可能部分来自温度差而非方法精度差异，'
               '比较前应使两次测量处于同一温度。' % (k(t_py, 1), diff))
    else:
        txt = ('两次测量温度分别为比重瓶 %s ℃、DE45 %s ℃，温度基本一致，'
               '相对偏差 %s%% 较小，两种方法结果吻合。'
               % (k(py_t, 1), k(rho_t, 1), diff))
    return [txt]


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
    r = analysis
    title = str(cfg.get('report_title') or TITLE)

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
        '题目': title,
        '姓名': cfg.get('student_name'),
        '学号': cfg.get('student_id'),
        '组别': group_txt,
        '实验日期': cfg.get('date'),
        '室温': room_txt,
        '大气压强': pres_txt,
    }
    missing = [key for key, v in cover.items() if not str(v or '').strip()]
    if missing:
        log('⚠ 封面缺字段：%s（请在界面左侧“报告封面”里填上）' % '、'.join(missing))
    rb.set_cover(cover, title_size=18.0)
    rb.set_header_title(title)

    os.makedirs(plots_dir, exist_ok=True)

    # ---- 出图
    log('绘制插图…')
    import matplotlib.pyplot as plt

    def save(fig, name):
        path = os.path.join(plots_dir, name)
        fig.savefig(path, dpi=plotting.DPI)
        plt.close(fig)
        return path

    png_eps = save(plotting.make_eps_figure(r), 'eps_x.png')
    png_rho = save(plotting.make_rho_figure(r), 'rho_x.png')

    # ================================================================ 摘要
    log('撰写摘要…')
    rb.para([
        {'text': '摘要 ', 'bold': True, 'cjk': '黑体'},
        '本实验通过测定不同浓度正丁醇在环己烷溶液中的介电常数（桥法测电容换算）'
        '和密度（DE45 型数字密度计测量），结合 Hedestrand 经验公式外推得总摩尔'
        '极化度 ', ('t', 'P₂^{∞}', ITALIC), ' = (%s)×10^{-5} m^{3}·mol^{-1}。'
        % pm1(r['P_inf'] / 10.0, r['s_P'] / 10.0),
        '再由折射率和密度求得摩尔折射度 ', ('t', 'R', ITALIC),
        ' = (%s)×10^{-5} m^{3}·mol^{-1} 作为电子极化度，进而计算转向极化度并得到偶极矩 '
        % pm1(r['R_molar'] / 10.0, r['s_R'] / 10.0),
        ('t', 'μ', ITALIC), ' = (%s) D，与文献值 %.2f D 的相对偏差为 %s%%。'
        % (pm1(r['mu'], r['s_mu']), r['lit_mu'],
           _dev_pct(r['mu'], r['lit_mu'])),
    ])
    rb.para([{'text': '关键词 ', 'bold': True},
             '偶极矩；摩尔极化度；正丁醇；介电常数；Hedestrand 公式'])
    rb.blank()

    # ================================================================ 1 引言
    rb.heading('1 引言', page_break_before=True)
    rb.para('该实验的实验目的、实验原理及实验方法如图1所示。')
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
    rb.heading('2.1.1 仪器', 3)
    rb.para('PCM-1 型精密电容测量仪，电容池，注射器，洗耳球，50 mL 磨口锥形瓶'
            '（7 个），滴管，吸量管，比重瓶，烧杯（50 mL、200 mL 各一个），'
            '电子天平，阿贝折射仪，DE45 型数字密度计，循环水真空泵。')
    rb.heading('2.1.2 试剂', 3)
    rb.para('正丁醇，环己烷，丙酮，去离子水。')
    rb.heading('2.2 实验内容', 2)
    rb.heading('2.2.1 溶液的配制', 3)
    rb.para(['取 2 个磨口锥形瓶用于盛正丁醇和环己烷，另外 5 个用于配制摩尔分数'
             '分别约为 0.05、0.08、0.10、0.12、0.15 的正丁醇/环己烷溶液各 15 mL。'
             '每份溶液的配制如下：将锥形瓶质量去皮。先移取事先计算好体积的正丁醇，'
             '称取此时的质量 ', ('t', 'm_{1}', ITALIC), '；再移取环己烷，'
             '称取此时的总质量 ', ('t', 'm_{2}', ITALIC),
             '，用于计算正丁醇摩尔分数。'])
    rb.heading('2.2.2 介电常数（电容）的测定', 3)
    rb.para(["打开测量仪预热 20 min。拔下“电容池座”屏蔽线插头，按“校零”"
             "按钮使仪器读数为 000.00。插上插头，此时显示值为 ",
             ('t', "C'_{空}", ITALIC), '。取下电容池上盖，将电容池白色容器中'
             '加入环己烷溶液至满池，盖上上盖，读取此时显示值 ',
             ('t', "C'_{环}", ITALIC), '。用滴管吸取容器内溶液，并用洗耳球或'
             '吹风机吹干整个电容池，盖上上盖后显示值为 ',
             ('t', "C'_{空}", ITALIC), '。若 ', ('t', "C'_{空}", ITALIC),
             ' 与初始值相差 0.01 pF 以内方可继续实验（后同）。重复上述步骤'
             '再测一次 ', ('t', "C'_{环}", ITALIC), '，两次 ', ('t', "C'_{环}", ITALIC),
             ' 数据差在 0.01 pF 以内方可继续实验。同法测定 5 组溶液的 ',
             ('t', "C'_{样}", ITALIC), '（平行测定两次）。'])
    rb.heading('2.2.3 密度的测定', 3)
    rb.para('用 DE45 型数字密度计测定正丁醇、环己烷以及各溶液的密度。基本方法'
            '如下：用对应的针管及针头吸取一定量溶液，将溶液注入密度计至气泡被'
            '排出。点击测量，测量完成后先用针管将溶液尽可能吸出，再将排出管与'
            '空气泵相连，等待仪器将残留液完全泵出，进行下一次测量。')
    rb.para(['再用比重瓶测定正丁醇的密度。先称取空瓶质量 ',
             ('t', 'm_{0}', ITALIC), '，再往比重瓶中加入去离子水（标准液），'
             '称取含瓶的总质量 ', ('t', 'm_{w}', ITALIC), '（平行测量两次，'
             '两次数据差小于 2 mg 方可继续实验）。将去离子水倒掉，'
             '加入正丁醇（先用正丁醇润洗比重瓶），称取含瓶的总质量 ',
             ('t', 'm_{B}', ITALIC), '。'])
    rb.heading('2.2.4 折射率的测定', 3)
    rb.para('利用阿贝折射仪测量正丁醇的折射率，平行测定两次取平均。')

    # ================================================================ 3 数据与结果
    rb.heading('3 数据与结果')
    _sec_x(rb, r)
    _sec_eps(rb, r, png_eps)
    _sec_rho(rb, r, png_rho)
    _sec_mu(rb, r)

    # ================================================================ 4 讨论与结论
    lite = (r.get('report_version') or 'full') == 'lite'
    if not lite:
        rb.heading('4 讨论与结论')
        _sec_error(rb, r)
        _sec_extrap(rb, r)
        _sec_compare(rb, r)
        _sec_summary(rb, r)
    else:
        _sec_lite(rb, r)

    # ================================================================ 参考文献
    rb.heading('参考文献')
    rb.para('[1] 北京大学化学学院物理化学实验教学组. 物理化学实验（2026年秋季试用）'
            '[M]. 北京：北京大学化学与分子工程学院, 2026.', indent_chars=0)
    rb.para('[2] Haynes W M. CRC handbook of chemistry and physics[M]. '
            'CRC press, 2016: 5-75~5-76, 6-196~6-198.', indent_chars=0)
    rb.para("[3] Atkins P W, De Paula J, Keeler J. Atkins' physical chemistry"
            '[M]. Oxford university press, 2023.', indent_chars=0)

    log('写入 docx…')
    rb.save(out_path)
    # 绪论课第 30 页硬限制守门：摘要 ≤100 字、讨论和结论 ≤1000 字。
    # 偶极矩摘要沿用原始详细版（含 P₂∞、R、μ 三个带误差的结果），约 215 字，
    # 按用户要求不再因超 100 字拦截删稿，也不在导出日志里报「请精简」；
    # 讨论超限等其余告警照旧输出。
    for _w in report_check.audit_docx(out_path):
        if not _w.startswith('摘要 '):
            log(_w)

    return out_path


# ---------------------------------------------------------------- 4（简写版）结果与结论
def _sec_lite(rb, r):
    """简写版第 4 节：4 讨论与结论（4.1 讨论 + 4.2 结论）。

    按老师批改：标题改「讨论与结论」，讨论不能略（删去「本节未逐项展开」），
    写出实质的误差来源、浓度偏高、温度不一致与两种密度方法比较的讨论。
    """
    rb.heading('4 讨论与结论')
    rb.heading('4.1 讨论', 2)

    contrib = r.get('contrib') or {}
    finite_c = {k_: v for k_, v in contrib.items() if _ok(v)}
    dom_map = {'a': '介电常数拟合斜率', 'eps1': '介电常数拟合截距',
               'b': '密度拟合斜率', 'rho1': '密度拟合截距'}
    # contrib 是「把某量不确定度置 0 后剩下的残余 σ_P」：残余越小，说明被置零的那项越主导
    dom_key = min(finite_c, key=finite_c.get) if finite_c else 'a'
    dom_txt = dom_map.get(dom_key, '拟合斜率')
    if dom_key in ('a', 'eps1'):
        follow = ('介电常数拟合参数的不确定度与电容读数散射、电容池吹干重复性密切相关，'
                  '提高电容测量精度是减小偶极矩不确定度的关键。')
    else:
        follow = ('密度测量或配比的微小偏差会传递到密度拟合参数并影响外推，'
                  '保持测量温度稳定与称量配比准确同样重要。')
    rb.para([
        '从误差传递看，总摩尔极化度的不确定度（',
        unc1(r['s_P']), ' cm^{3}·mol^{-1}）大于摩尔折射度的不确定度（',
        unc1(r['s_R']), ' cm^{3}·mol^{-1}），偶极矩的不确定度主要来自外推求总摩尔极化度'
        '这一步；不确定度分量置零分析表明 ', dom_txt, '是主导项。' + follow,
    ])

    xs = [s['x'] for s in _filled_sols(r) if _ok(s.get('x'))]
    x_hi = max(xs) if xs else None
    x_lo = min(xs) if xs else None
    s_max = max((s for s in _filled_sols(r) if _ok(s.get('x'))),
                key=lambda s: s['x'], default=None)
    conc_segs = ['稀溶液法要求溶质处于理想稀溶液区。']
    if x_hi is not None and x_lo is not None:
        conc_segs += ['本实验溶液摩尔分数介于 %s~%s，' % (k(x_lo, 4), k(x_hi, 4))]
    if s_max is not None and x_hi > 0.15:
        conc_segs += ['其中第 %d 组摩尔分数 ' % s_max['no'],
                      ('t', 'x', ITALIC), ' = %s 高于预定的约 0.15，浓度偏高，'
                      % k(x_hi, 4),
                      '高浓度端偏离稀溶液线性假设更远，会拉动拟合直线使外推截距失真。']
    conc_segs += [
        '表中纯溶剂介电常数与密度的外推截距分别为 ',
        ('t', 'ε_{1}', ITALIC), ' = %s、' % val(r['eps1'], r['s_eps1']),
        ('t', 'ρ_{1}', ITALIC), ' = %s g·cm^{-3}，与实测环己烷的介电常数 %s、'
        % (k(r['rho1'], 5), k(r['eps_cyc'], 4)),
        '密度 %s g·cm^{-3} 存在偏离，说明线性外推本身带有系统偏差；'
        % k(r['rho_cyc_measured'], 5),
        '相关系数较高只能说明线性相关性较好，不能排除截距的系统偏移。',
    ]
    rb.para(conc_segs)

    rb.para(_temp_compare_segs(r))
    rb.para([
        '此外，忽略摩尔原子极化度与温度对偶极矩公式中温度因子的直接影响较小；'
        '阿贝折射仪测量折射率时的温度若与密度、介电常数测量温度不一致，'
        '也会通过摩尔折射度与溶剂介电常数间接影响偶极矩结果。',
    ])

    rb.heading('4.2 结论', 2)
    ratio = (abs(r['mu'] - r['lit_mu']) / r['s_mu']
             if _ok(r.get('mu')) and _ok(r.get('s_mu')) and r['s_mu'] else None)
    concl = [
        '本实验用稀溶液法测得正丁醇的偶极矩 ', ('t', 'μ', ITALIC),
        ' = (%s) D，文献值 %.2f D，相对偏差 %s%%'
        % (pm1(r['mu'], r['s_mu']), r['lit_mu'], _dev_pct(r['mu'], r['lit_mu'])),
    ]
    if _ok(ratio):
        concl += ['（约为标准不确定度的 %.1f 倍）' % ratio]
    if ratio is not None and ratio > 2.0:
        concl += [
            '，偏差超出随机不确定度范围，主要受高浓度点偏离稀溶液假设、电容测量散射'
            '或测量温度不一致等因素限制；控制配比接近预定浓度并保持温度一致，可望减小偏差。',
        ]
    else:
        concl += [
            '；测得值与文献值的偏离在不确定度量级之内，主要误差来源仍是电容测量散射'
            '与线性外推假设，保持各测量环节温度一致有助于稳定结果。',
        ]
    rb.para(concl)


# ---------------------------------------------------------------- 3.1 摩尔分数
def _sec_x(rb, r):
    sols = _filled_sols(r)
    s1 = _example_sol(r, 'x')
    total_mode = (r.get('mass_mode') or 'total') == 'total'
    rb.heading('3.1 摩尔分数的计算', 2)
    rb.para([
        '本报告环己烷（cyc）摩尔质量 = %s g·mol^{-1}、'
        '正丁醇（BuOH）摩尔质量 = %s g·mol^{-1}，均采用手册值^{[2]}且视为常数。'
        % (k(r['M1'], 3), k(r['M2'], 3)),
        '表1列出各组溶液称取的正丁醇质量 ', ('t', 'm_{BuOH}', ITALIC), '，以及',
        ('溶液总质量 ' if total_mode else '环己烷质量 '),
        ('t', 'm_{sol}' if total_mode else 'm_{cyc}', ITALIC),
        ('（环己烷质量 = 总质量 − 正丁醇质量）' if total_mode else '（直接称量的那一份）'),
        '。摩尔分数由下式计算' +
        ('（以 %d 号溶液为例）：' % s1['no'] if s1 else '：'),
    ], keep_next=True)
    # 一组能算出 x 的溶液都没有（默认首屏就是空表/只填了部分读数）：
    # 这时不举实例（会 IndexError 或印 nan），只给公式本身。
    if total_mode:
        formula = (r'x=\frac{m_{\text{BuOH}}/M_{\text{BuOH}}}'
                   r'{m_{\text{BuOH}}/M_{\text{BuOH}}+(m_{\text{sol}}'
                   r'-m_{\text{BuOH}})/M_{\text{cyc}}}')
    else:
        formula = (r'x=\frac{m_{\text{BuOH}}/M_{\text{BuOH}}}'
                   r'{m_{\text{BuOH}}/M_{\text{BuOH}}'
                   r'+m_{\text{cyc}}/M_{\text{cyc}}}')
    if s1:
        rb.equation(formula + r'=\frac{%.3f/%.3f}{%.3f/%.3f+%.3f/%.3f}=%.4f'
                    % (s1['m_butanol'], r['M2'], s1['m_butanol'], r['M2'],
                       s1['m_cyclohexane'], r['M1'], s1['x']))
    else:
        rb.equation(formula)
    rb.para('后文将会讨论，本实验的主要误差来源是拟合的不确定度，'
            '故不计算摩尔分数的不确定度。')
    rows = [[str(s['no']), k(s['m_butanol'], 3),
             k(s['m_solvent'], 3), k(s['x'], 4)] for s in sols]
    rb.caption('表1  各溶液原始数据及摩尔分数（第二列是%s）'
               % ('称的溶液总质量' if total_mode else '称的环己烷质量'))
    rb.table([_cell('编号'),
              _cell(('m_{BuOH}', ITALIC), '（正丁醇）/ g'),
              _cell(('m_{sol}' if total_mode else 'm_{cyc}', ITALIC),
                    ('（溶液总质量）/ g' if total_mode else '（环己烷）/ g')),
              _cell(('x', ITALIC))],
             rows, widths_cm=[2.2, 4.6, 4.6, 4.6], keep_together=False)
    xs = [s for s in sols if _ok(s.get('x'))]
    s_max = max(xs, key=lambda s: s['x'], default=None)
    if s_max is not None and s_max['x'] > 0.15:
        rb.para([
            '其中第 %d 组摩尔分数 ' % s_max['no'],
            ('t', 'x', ITALIC), ' = %s，高于第 5 组预定的约 0.15，浓度偏高；'
            % k(s_max['x'], 4),
            '高浓度端偏离稀溶液较远，对线性拟合与外推结果的影响见第 4 节讨论。',
        ])


# ---------------------------------------------------------------- 3.2 介电常数
def _sec_eps(rb, r, png_eps):
    rb.heading('3.2 介电常数的数据处理', 2)
    rb.heading('3.2.1 电容测量结果', 3)
    # 与 3.3.1 的表4同口径：server 导出报告时会把原始平行读数挂在
    # analysis['inputs'] 上（exportdata.attach）。拿得到就按行印两次原始
    # 读数（示例数据里 7.08/7.07 这类两读并不相同，旧版把同一个均值印两遍
    # 还声称「两次结果相同」，与数据不符）；拿不到 inputs（run.py --test
    # 等直接调 analyze 的路径）就退回单列平均值表，正文不声称两列是两次
    # 读数——绝不凭模板虚构。
    inp = r.get('inputs') or {}
    inp_sols = inp.get('solutions') or []
    sols = _filled_sols(r)
    c_readings = {}
    e_readings = {}
    for s in sols:
        i = int(s.get('no', 1)) - 1
        raw_i = inp_sols[i] if 0 <= i < len(inp_sols) else {}
        c_readings[s.get('no')] = _rho_readings(raw_i.get('c_sample'))
        empty_i = raw_i.get('c_empty')
        if empty_i is None and inp.get('c_empty') is not None:
            empty_i = inp.get('c_empty')      # 旧数据只有顶层全局 C′空 的兜底
        e_readings[s.get('no')] = _rho_readings(empty_i)
    cyc_c = _rho_readings((inp.get('cyclo') or {}).get('c_sample'))
    cyc_empty = _rho_readings((inp.get('cyclo') or {}).get('c_empty'))
    if not cyc_empty:
        cyc_empty = _rho_readings(inp.get('c_empty'))
    nrep = max([len(v) for v in list(c_readings.values())
                + list(e_readings.values()) + [cyc_c, cyc_empty]] + [1])

    def _cells(vals):
        v = list(vals or [])
        v += [None] * (nrep - len(v))
        return [k(x, 2) if x is not None else '—' for x in v[:nrep]]

    if nrep <= 1:
        rb.para(["电容测量的结果如表2所示，表中列出参与后续计算的空池电容与"
                 "溶液电容的平均值。其中 ",
                 ('t', "C'_{空}", ITALIC), ' 为每组测量结束、将电容池吹干后的'
                 '测量值。'])
        rows = [['环己烷', k(r['c_empty'], 2), k(r['c_cyc'], 2)]]
        for s in sols:
            rows.append([str(s['no']), k(s.get('c_empty', r['c_empty']), 2),
                         k(s['c_mean'], 2)])
        rb.caption('表2  电容测量结果（平均值）')
        rb.table(['编号', "C'_{空}（平均） / pF", "C'_{样}（平均） / pF"], rows,
                 widths_cm=[2.4, 3.6, 3.6], keep_together=False)
    else:
        n_blank = sum(1 for v in list(c_readings.values())
                      + list(e_readings.values()) + [cyc_c, cyc_empty]
                      if len(v) < nrep)
        rb.para(["电容测量的原始数据如表2所示，每组平行测量 %d 次，取平均值"
                 "参与后续计算%s。其中 " % (nrep, '（未读满的格子以“—”表示）'
                 if n_blank else ''),
                 ('t', "C'_{空}", ITALIC), ' 为每组测量结束、将电容池吹干后的'
                 '读数。'])
        rows = [['环己烷'] + _cells(cyc_empty) + _cells(cyc_c)]
        for s in sols:
            rows.append([str(s['no'])] + _cells(e_readings.get(s['no']))
                        + _cells(c_readings.get(s['no'])))
        rb.caption('表2  各溶液电容测量原始数据')
        if nrep == 2:
            heads = ['编号', "C'_{空} / pF", "C'_{空} / pF",
                     "C'_{样} / pF", "C'_{样} / pF"]
        else:
            heads = (['编号']
                     + ["C'_{空%d} / pF" % (j + 1) for j in range(nrep)]
                     + ["C'_{样%d} / pF" % (j + 1) for j in range(nrep)])
        w = 2.9 if nrep <= 2 else max(2.0, 11.6 / (2 * nrep))
        rb.table(heads, rows, widths_cm=[2.0] + [w] * (2 * nrep),
                 keep_together=False)

    rb.heading('3.2.2 介电常数的计算', 3)
    # 「见 4.1.2」是完整版才有的小节，简写版不能引用（同 3.4.2 末尾那句一样）。
    lite = (r.get('report_version') or 'full') == 'lite'
    rb.para(['本实验的温度为 ', ('t', 'T', ITALIC), ' = %s ℃ = %s K。'
             % (k(r['T_c'], 1), k(r['T_K'], 2)),
             '虽然温度会有一定波动，但并不是本实验的主要误差来源'
             + ('' if lite else '（见 4.1.2）')
             + '，故可将温度视为常数。首先按手册公式计算环己烷的介电常数：'],
            keep_next=True)
    rb.equation(r'ε_{环}=2.023-0.0016\times(T-293)=%s' % k(r['eps_cyc'], 4))
    rb.para(['以环己烷的 ', ('t', "C'_{空}", ITALIC), '、',
             ('t', "C'_{环}", ITALIC), ' 读数计算分布电容和空气电容：'],
            keep_next=True)
    rb.equation(r"C_{分}=C'_{空}-\frac{C'_{环}-C'_{空}}{ε_{环}-1}=%s\ pF"
                % k(r['C_dist'], 2))
    rb.equation(r"C₀=\frac{C'_{环}-C'_{空}}{ε_{环}-1}=%s\ pF" % k(r['C0'], 2))
    s1 = _example_sol(r, 'c_mean', 'eps', 'c_dist')
    rb.para(['每次测量后吹干电容池测得的 ', ('t', "C'_{空}", ITALIC),
             ' 用于该组分布电容 ', ('t', 'C_{分}', ITALIC), ' = ',
             ('t', "C'_{空}", ITALIC), ' − ', ('t', 'C_{0}', ITALIC),
             ' 的修正；故各溶液的介电常数为：'], keep_next=True)
    if s1:
        rb.equation(r"ε=\frac{C'_{样}-C_{分}}{C₀}=\frac{%s-%s}{%s}=%.2f"
                    % (k(s1['c_mean'], 2), k(s1['c_dist'], 2),
                       k(r['C0'], 2), s1['eps']))
    else:
        rb.equation(r"ε=\frac{C'_{样}-C_{分}}{C₀}")
    rb.para('各溶液的计算结果如表3所示。同理，本实验的主要误差来源是线性拟合，'
            '故不计算介电常数的不确定度。')
    rows = [[str(s['no']), k(s['eps'], 2)] for s in _filled_sols(r)]
    rb.caption('表3  各溶液介电常数计算结果')
    rb.table(['编号', 'ε'], rows, widths_cm=[2.4, 3.0], keep_together=False)

    rb.heading(['3.2.3 ', ('t', 'ε', ITALIC), '–', ('t', 'x', ITALIC),
                ' 拟合'], 3)
    rb.para(['结合表1和表3，将介电常数 ', ('t', 'ε', ITALIC), ' 和摩尔分数 ',
             ('t', 'x', ITALIC), ' 进行线性拟合，拟合直线如图2所示。'])
    rb.figure(png_eps, caption='图2  介电常数-摩尔分数拟合直线', width_cm=11.5)
    rb.para('拟合结果如下：', keep_next=True)
    rb.equation(r'ε=(%s\pm%s)x+(%s\pm%s)'
                % (val(r['a'], r['s_a']), unc(r['s_a']),
                   val(r['eps1'], r['s_eps1']), unc(r['s_eps1'])))
    rb.para(['线性相关系数 ', ('t', 'R^{2}', ITALIC), ' = %s。'
             % k(r['eps_fit']['r2'], 4),
             '结果表明拟合的线性还不错。由此得出各参数：'
             '斜率 ', ('t', 'a', ITALIC), ' = (%s ± %s)、' % (val(r['a'], r['s_a']),
                                                             unc(r['s_a'])),
             '截距 ', ('t', 'ε_{1}', ITALIC), ' = (%s ± %s)。'
             % (val(r['eps1'], r['s_eps1']), unc(r['s_eps1']))])


# ---------------------------------------------------------------- 3.3 密度
def _rho_readings(v):
    """把一组平行读数取成列表（密度/电容通用）：None → []；标量（旧数据）→ 长度 1 的列表。"""
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def _sec_rho(rb, r, png_rho):
    rb.heading('3.3 密度的数据处理', 2)
    rb.heading('3.3.1 密度计测量结果', 3)
    # 密度与电容同为平行读数（2026-12-09 口径）：server 导出报告时会把
    # 原始读数挂在 analysis['inputs'] 上（exportdata.attach）；拿不到
    # inputs（run.py --test 等直接调 analyze 的路径）就退回旧的单列均值表。
    inp = r.get('inputs') or {}
    inp_sols = inp.get('solutions') or []
    sols = _filled_sols(r)
    readings = {}
    for s in sols:
        i = int(s.get('no', 1)) - 1
        readings[s.get('no')] = _rho_readings(
            (inp_sols[i].get('rho') if 0 <= i < len(inp_sols) else None))
    cyc_rho = _rho_readings((inp.get('cyclo') or {}).get('rho'))
    but_rho = _rho_readings((inp.get('butanol') or {}).get('rho_de45'))
    nrep = max([len(v) for v in list(readings.values())
                + [cyc_rho, but_rho]] + [1])
    rho_t = r.get('rho_temp')
    rho_t_txt = ('%s ℃' % k(rho_t, 1)) if rho_t is not None else '槽温未单独记录'
    if rho_t is None:
        rho_t_cap = '室温 %s ℃，槽温未单独记录' % k(r['T_c'], 1)
    else:
        rho_t_cap = '测量温度 %s' % rho_t_txt
    t_note = ('密度计测量温度见表题；温度一致性在 3.3.3 与第 4 节讨论。'
              if rho_t is not None else
              '密度计控温槽温度未单独记录（实验温度为 %s ℃），槽温可能与室温不同，'
              '故表内密度值须结合温度条件使用。' % k(r['T_c'], 1))
    if nrep <= 1:
        rb.para('DE45 型数字密度计测量的原始数据如表4所示，取平均读数参与后续计算。'
                + t_note)
        rows = [[str(s['no']), k(s['rho'], 5)] for s in sols]
        rows.append(['环己烷', k(r['rho_cyc_measured'], 5)])
        rows.append(['正丁醇', k(r['rhoB_de45'], 5)])
        rb.caption('表4  DE45 型密度计测量原始数据（%s）' % rho_t_cap)
        rb.table(['编号', 'ρ / (g·cm^{-3})'], rows,
                 widths_cm=[2.6, 4.0], keep_together=False)
    else:
        n_blank = sum(1 for v in list(readings.values()) + [cyc_rho, but_rho]
                      if len(v) < nrep)
        rb.para('DE45 型数字密度计测量的原始数据如表4所示，每组溶液平行测量'
                '%d 次，取平均值参与后续计算%s。%s'
                % (nrep, '（未读满的格子以“—”表示）' if n_blank else '', t_note))

        def row_of(label, vals, mean):
            vals = list(vals or [])
            vals += [None] * (nrep - len(vals))
            return [label] + [k(v, 5) if v is not None else '—'
                              for v in vals[:nrep]] + [k(mean, 5)]

        rows = [row_of(str(s['no']), readings.get(s['no']), s['rho'])
                for s in sols]
        rows.append(row_of('环己烷', cyc_rho, r['rho_cyc_measured']))
        rows.append(row_of('正丁醇', but_rho, r['rhoB_de45']))
        headers = (['编号']
                   + ['ρ_{%d} / (g·cm^{-3})' % (j + 1) for j in range(nrep)]
                   + ['平均 / (g·cm^{-3})'])
        rb.caption('表4  DE45 型密度计测量原始数据（%s）' % rho_t_cap)
        rb.table(headers, rows, widths_cm=[2.6] + [2.9] * nrep + [3.2],
                 keep_together=False)

    rb.heading(['3.3.2 ', ('t', 'ρ', ITALIC), '–', ('t', 'x', ITALIC),
                ' 拟合'], 3)
    rb.para(['结合表1和表4，将溶液密度 ', ('t', 'ρ', ITALIC), ' 和摩尔分数 ',
             ('t', 'x', ITALIC), ' 进行线性拟合，拟合直线如图3所示。'])
    rb.figure(png_rho, caption='图3  密度-摩尔分数拟合直线', width_cm=11.5)
    rb.para('拟合结果如下：', keep_next=True)
    rb.equation(r'ρ=(%s\pm%s)x+(%s\pm%s)'
                % (val(r['b'], r['s_b']), unc(r['s_b']),
                   val(r['rho1'], r['s_rho1']), unc(r['s_rho1'])))
    rb.para(['线性相关系数 ', ('t', 'R^{2}', ITALIC), ' = %s。'
             % k(r['rho_fit']['r2'], 4),
             '由此得出各参数：斜率 ', ('t', 'b', ITALIC), ' = (%s ± %s)、'
             % (val(r['b'], r['s_b']), unc(r['s_b'])),
             '截距 ', ('t', 'ρ_{1}', ITALIC), ' = (%s ± %s) g·cm^{-3}。'
             % (val(r['rho1'], r['s_rho1']), unc(r['s_rho1']))])

    rb.heading('3.3.3 比重瓶测量结果', 3)
    py = r['pycno']
    mw = py['mw']
    rb.para(['利用比重瓶测量密度，空瓶质量 ', ('t', 'm_{0}', ITALIC), '、'
             '注满去离子水后含瓶的总质量 ', ('t', 'm_{w}', ITALIC),
             '（平行两次）以及注满正丁醇后含瓶的总质量 ',
             ('t', 'm_{B}', ITALIC),
             ' 的原始数据如表5所示；三种质量之差即为液体净重。'])
    rb.caption('表5  比重瓶测量原始数据')
    rb.table([_cell(('m_{0}', ITALIC), '（空瓶）/ g'),
              _cell(('m_{w1}', ITALIC), '（瓶+水）/ g'),
              _cell(('m_{w2}', ITALIC), '（瓶+水）/ g'),
              _cell(('m_{B}', ITALIC), '（瓶+丁醇）/ g')],
             [[k(py['m0'], 3), k(mw[0], 3) if mw else '—',
               k(mw[1], 3) if len(mw) > 1 else '—', k(py['mB'], 3)]],
             widths_cm=[3.0, 3.2, 3.2, 3.6], keep_together=False)
    if r.get('pykno_temp') is not None:
        t_segs = ['比重瓶测量温度为 ', ('t', 'T', ITALIC),
                  ' = %s ℃。' % k(r['pykno_temp'], 1)]
    else:
        t_segs = ['比重瓶测量未单独记录温度，水的密度暂按实验温度 ',
                  ('t', 'T', ITALIC), ' = %s ℃ 取值。' % k(r['T_py'], 1)]
    rb.para(t_segs + ['由水的密度多项式算得 ', ('t', 'ρ_{w}', ITALIC),
                      ' = %s g·cm^{-3}，' % k(r['rho_w'], 6),
                      '故正丁醇密度的计算公式为：'], keep_next=True)
    rb.equation(r'ρ_{B}=\frac{m_{B}-m_{0}}{m_{w}-m_{0}}ρ_{w}=%s\ g\cdot cm^{-3}'
                % val(r['rhoB_pyc'], 0.00005))
    rb.para(['与 DE45 型密度计的结果（', ('t', 'ρ_{B}', ITALIC), ' = %s '
             % val(r['rhoB_de45'], 0.00005), ' g·cm^{-3}）相比，两者的相对差值为：'],
            keep_next=True)
    rb.equation(r'E_{r}=\frac{%s-%s}{%s}\times100\%%=%s\%%'
                % (val(r['rhoB_pyc'], 0.00005), val(r['rhoB_de45'], 0.00005),
                   val(r['rhoB_de45'], 0.00005), pct(r['E_r_pyc'])))
    rb.para(_temp_compare_segs(r))



# ---------------------------------------------------------------- 3.4 偶极矩
def _sec_mu(rb, r):
    vA, uA = val(r['A'], r['s_A']), unc(r['s_A'])
    vB, uB = val(r['B'], r['s_B']), unc(r['s_B'])
    vC, uC = val(r['C'], r['s_C']), unc(r['s_C'])
    va, ua = val(r['a'], r['s_a']), unc(r['s_a'])
    vb, ub = val(r['b'], r['s_b']), unc(r['s_b'])
    vP = val1(r['P_inf'], r['s_P'])
    vR = val1(r['R_molar'], r['s_R'])
    vmu = val1(r['mu'], r['s_mu'])

    rb.heading('3.4 偶极矩的计算', 2)
    rb.heading(['3.4.1 总摩尔极化度 ', ('t', 'P₂^{∞}', ITALIC),
                ' 的计算'], 3)
    rb.para([('t', 'P₂^{∞}', ITALIC),
             ' 由 Hedestrand 经验公式计算。首先计算必要的参数，'],
            keep_next=True)
    rb.para([('t', 'A', ITALIC), '、', ('t', 'B', ITALIC), '、',
             ('t', 'C', ITALIC), ' 及其不确定度的计算公式如下：'], keep_next=True)
    rb.equation(r'A=\frac{ε_{1}-1}{ε_{1}+2}\times\frac{1}{ρ_{1}}'
                r'=%s\ cm^{3}\cdot g^{-1}' % vA)
    rb.equation(r'σ_{A}=\sqrt{(\frac{3σ_{ε_{1}}}{(ε_{1}+2)^{2}}'
                r'\times\frac{1}{ρ_{1}})^{2}+(\frac{ε_{1}-1}{ε_{1}+2}'
                r'\times\frac{σ_{ρ_{1}}}{ρ_{1}^{2}})^{2}}=%s\ cm^{3}\cdot g^{-1}'
                % uA)
    rb.equation(r'B=\frac{M_{1}}{ρ_{1}}=%s\ cm^{3}\cdot mol^{-1}' % vB)
    rb.equation(r'σ_{B}=M_{1}\times\frac{σ_{ρ_{1}}}{ρ_{1}^{2}}'
                r'=%s\ cm^{3}\cdot mol^{-1}' % uB)
    rb.equation(r'C=\frac{3M_{1}}{(ε_{1}+2)^{2}}\times\frac{1}{ρ_{1}}'
                r'=%s\ cm^{3}\cdot mol^{-1}' % vC)
    rb.equation(r'σ_{C}=3M_{1}\times\sqrt{(\frac{2σ_{ε_{1}}}{(ε_{1}+2)^{3}}'
                r'\times\frac{1}{ρ_{1}})^{2}+(\frac{1}{(ε_{1}+2)^{2}}'
                r'\times\frac{σ_{ρ_{1}}}{ρ_{1}^{2}})^{2}}'
                r'=%s\ cm^{3}\cdot mol^{-1}' % uC)
    rb.para([('t', 'P₂^{∞}', ITALIC), ' 的计算公式与代入结果如下：'],
            keep_next=True)
    rb.equation(r'P₂^{∞}=A(M_{2}-bB)+aC=%s\times(%s-%s\times%s)'
                r'+%s\times%s=%s\ cm^{3}\cdot mol^{-1}'
                r'=%s\times10^{-5}\ m^{3}\cdot mol^{-1}'
                % (vA, k(r['M2'], 3), vb, vB, va, vC, k(r['P_inf'], 2),
                   k(r['P_inf'] / 10.0, 3)))
    # σ_P 与内核 dipole._sigma_P 同口径：A、B、C 都是拟合量 ε₁、ρ₁ 的函数，
    # 并不独立（A 与 C 对 ε₁ 的偏导符号相反），只能对 (ε₁, ρ₁, a, b)
    # 作全微分、先把同源项合并再平方。若印成「σ_A、σ_B、σ_C 分开平方相加」
    # 的版本，按式手算会把 ε₁ 的误差重复计入（示例数据下 σ_P 手算 2.75、
    # 表6 的 a 行 0.47，均对不上正文的 2.7、0.10），审查口径要求公式与
    # 数值一致，故这里改为全微传播形式。
    rb.para(['式中 ', ('t', 'A', ITALIC), '、', ('t', 'B', ITALIC), '、',
             ('t', 'C', ITALIC), ' 均由拟合量 ', ('t', 'ε_{1}', ITALIC), '、',
             ('t', 'ρ_{1}', ITALIC), ' 算出，', ('t', 'σ_{A}', ITALIC), '、',
             ('t', 'σ_{B}', ITALIC), '、', ('t', 'σ_{C}', ITALIC),
             ' 彼此并不独立，故求 ', ('t', 'σ_{P₂^{∞}}', ITALIC),
             ' 时须对相互独立的 ', ('t', 'ε_{1}', ITALIC), '、',
             ('t', 'ρ_{1}', ITALIC), '、', ('t', 'a', ITALIC), '、',
             ('t', 'b', ITALIC),
             ' 作全微分，先把同一来源的偏导项合并、再平方相加；'
             '若把上面各 ', ('t', 'σ', ITALIC),
             ' 直接分开平方相加，同一份拟合误差会被重复计入而显著偏大。',
             ('t', 'P₂^{∞}', ITALIC), ' 对这四个量的偏导为：'],
            keep_next=True)
    rb.equation(r'\frac{∂P₂^{∞}}{∂ε_{1}}=(M_{2}-bB)\frac{∂A}{∂ε_{1}}'
                r'+a\frac{∂C}{∂ε_{1}}=\frac{3(M_{2}-bB)}{(ε_{1}+2)^{2}ρ_{1}}'
                r'-\frac{6aM_{1}}{(ε_{1}+2)^{3}ρ_{1}}')
    rb.equation(r'\frac{∂P₂^{∞}}{∂ρ_{1}}=(M_{2}-bB)\frac{∂A}{∂ρ_{1}}'
                r'-Ab\frac{∂B}{∂ρ_{1}}+a\frac{∂C}{∂ρ_{1}}'
                r'=-\frac{(ε_{1}-1)(M_{2}-bB)}{(ε_{1}+2)ρ_{1}^{2}}'
                r'+\frac{AbM_{1}}{ρ_{1}^{2}}'
                r'-\frac{3aM_{1}}{(ε_{1}+2)^{2}ρ_{1}^{2}}')
    rb.equation(r'\frac{∂P₂^{∞}}{∂a}=C,\qquad'
                r'\frac{∂P₂^{∞}}{∂b}=-AB')
    rb.equation(r'σ_{P₂^{∞}}=\sqrt{(\frac{∂P₂^{∞}}{∂ε_{1}}σ_{ε_{1}})^{2}'
                r'+(\frac{∂P₂^{∞}}{∂ρ_{1}}σ_{ρ_{1}})^{2}+(Cσ_{a})^{2}'
                r'+(ABσ_{b})^{2}}=%s\ cm^{3}\cdot mol^{-1}' % unc1(r['s_P']))
    rb.para([('t', 'P₂^{∞}', ITALIC), ' 的 SI 单位结果为 ',
             ('t', 'P₂^{∞}', ITALIC), ' = (%s)×10^{-5} m^{3}·mol^{-1}。'
             % pm1(r['P_inf'] / 10.0, r['s_P'] / 10.0)])

    rb.heading(['3.4.2 摩尔折射度 ', ('t', 'R', ITALIC), ' 的计算'], 3)
    rb.para(['利用阿贝折射仪测量正丁醇的折射率，平均值为 ',
             ('t', 'n', ITALIC), ' = %s。' % val(r['n_d'], r['s_n']),
             '根据实际情况，不妨假设 ', ('t', 'σ_{n}', ITALIC), ' = %s、'
             % k(r['s_n'], 4),
             ('m', r'\sigma_{\rho_{2}}'), ' = %s g·cm^{-3}。' % k(r['s_rho2'], 5),
             '摩尔折射度 ', ('t', 'R', ITALIC), ' 及其不确定度的计算公式如下：'],
            keep_next=True)
    rb.equation(r'R=\frac{n^{2}-1}{n^{2}+2}\times\frac{M_{2}}{ρ_{2}}'
                r'=%s\ cm^{3}\cdot mol^{-1}=%s\times10^{-5}\ m^{3}\cdot mol^{-1}'
                % (vR, k(r['R_molar'] / 10.0, 3)))
    rb.equation(r'σ_{R}=M_{2}\times\sqrt{(\frac{6nσ_{n}}{(n^{2}+2)^{2}}'
                r'\times\frac{1}{ρ_{2}})^{2}+(\frac{n^{2}-1}{n^{2}+2}'
                r'\times\frac{σ_{ρ_{2}}}{ρ_{2}^{2}})^{2}}'
                r'=%s\ cm^{3}\cdot mol^{-1}' % unc1(r['s_R']))

    rb.heading(['3.4.3 偶极矩 ', ('t', 'μ', ITALIC), ' 的计算'], 3)
    rb.para('根据实验原理，偶极矩及其不确定度的计算公式如下：', keep_next=True)
    rb.equation(r'μ=12.81\times\sqrt{(P₂^{∞}-R)\times T}'
                r'=12.81\times\sqrt{(%s-%s)\times10^{-5}\times%s}=%s\ D'
                % (k(r['P_inf'] / 10.0, 2), k(r['R_molar'] / 10.0, 3),
                   k(r['T_K'], 2), vmu))
    rb.equation(r'σ_{μ}=12.81\times\sqrt{T}\times'
                r'\frac{\sqrt{σ_{P₂^{∞}}^{2}+σ_{R}^{2}}}'
                r'{2\sqrt{P₂^{∞}-R}}=%s\ D' % unc1(r['s_mu']))
    rb.para(['综上，实验测得正丁醇分子的偶极矩为 ', ('t', 'μ', ITALIC),
             ' = (%s) D。' % pm1(r['mu'], r['s_mu']),
             '查阅手册^{[2]}，正丁醇分子的偶极矩 ', ('t', 'μ_{0}', ITALIC),
             ' = %.2f D，相对偏差 %s%%。'
             % (r['lit_mu'], _dev_pct(r['mu'], r['lit_mu']))])


# ---------------------------------------------------------------- 4 讨论
def _sec_error(rb, r):
    rb.heading('4.1 本次实验的主要误差来源', 2)
    rb.heading('4.1.1 不确定度传递与电容测量', 3)
    cc = r['c_check']
    s_c_est = cc['sigma_c'] * r['s_a'] / cc['s_a'] if cc['s_a'] else float('nan')
    rb.para(['精密度上，', ('t', 'σ_{P₂^{∞}}', ITALIC), '（%s cm^{3}·mol^{-1}）'
             % unc1(r['s_P']),
             '远大于 ', ('t', 'σ_{R}', ITALIC), '，是 ',
             ('t', 'σ_{μ}', ITALIC), ' 的主要来源；温度因子对 ',
             ('t', 'μ', ITALIC), ' 的直接影响小（见 4.1.2）。',
             ('t', 'P₂^{∞}', ITALIC),
             ' 由拟合量 ', ('t', 'a', ITALIC), '、', ('t', 'ε_{1}', ITALIC),
             '、', ('t', 'b', ITALIC), '、', ('t', 'ρ_{1}', ITALIC),
             ' 决定；各量不确定度置零重算后 ', ('t', 'σ_{P₂^{∞}}', ITALIC),
             ' 如表6所示。'])
    rows = [
        [MATH('a'), k(r['contrib']['a'], 2)],
        [MATH('ε_{1}'), k(r['contrib']['eps1'], 2)],
        [MATH('b'), k(r['contrib']['b'], 2)],
        [MATH('ρ_{1}'), k(r['contrib']['rho1'], 2)],
    ]
    rb.caption('表6  不确定度主要贡献者探究')
    rb.table(['物理量（不确定度改为 0）', 'σ_{P} / (cm^{3}·mol^{-1})'], rows,
             widths_cm=[6.0, 5.2], keep_together=False)
    rb.para(['斜率 ', ('t', 'a', ITALIC), ' 的误差源于 ', ('t', 'ε', ITALIC),
             ' 数据点的散射，而 ', ('t', 'ε', ITALIC),
             ' 取决于电容测定，故主要误差来自电容测量。倒推：设每个读数有 ',
             ('t', "σ_{C'}", ITALIC), ' = %s pF，误差传递得 '
             % k(cc['sigma_c'], 2),
             ('t', 'σ_{a}', ITALIC), ' ≈ %s，约为实测 %s 的两倍；反推本次'
             '电容精度约 %s pF。若吹干、恒温使精度达 0.001 pF，'
             % (k(cc['s_a'], 2), unc(r['s_a']), k(s_c_est, 3)),
             ('t', 'σ_{a}', ITALIC), ' 可降至约 %s。'
             % k(cc['s_a'] * 0.1, 3)])

    rb.heading('4.1.2 温度波动对偶极矩公式的直接影响', 3)
    tc = r['T_check']
    rb.para(['假设温度有 ',
             ('t', 'σ', ITALIC), ('t', '_{T}', {}),
             ' = %.1f ℃ 波动，重算得 ' % tc['sigma_T'],
             ('t', 'σ_{μ}', ITALIC), ' = %s D，' % unc1(tc['s_mu']),
             '变化很小，说明温度通过偶极矩公式中的温度因子项直接贡献不大；'
             '但温度不一致对密度、介电常数与折射率的影响仍需另加注意。'])

    rb.heading('4.1.3 摩尔原子极化度忽略的影响', 3)
    pa = r['P_atom']
    rb.para(['查阅教材^{[3]}，摩尔原子极化度约占总摩尔极化度的 %d%%'
             % round(pa['frac'] * 100),
             '，修正后 ', ('t', 'σ_{μ}', ITALIC), ' = %s D，' % unc1(pa['s_mu']),
             '相对其本身的不确定度偏移很小，该忽略不是主要误差来源。'])


def _sec_extrap(rb, r):
    rb.heading('4.2 直接测量法和外延法所得结果比较', 2)
    rb.para(['外推得到的纯溶剂 ', ('t', 'ε_{1}', ITALIC), '、',
             ('t', 'ρ_{1}', ITALIC), ' 与环己烷实测值的比较见表7。'])
    rows = [
        [MATH('ε_{1}'), k(r['eps_cyc'], 3), val(r['eps1'], r['s_eps1'])],
        [MATH('ρ_{1}'), k(r['rho_cyc_measured'], 5),
         val(r['rho1'], r['s_rho1'])],
    ]
    rb.caption('表7  环己烷物理量实测值和外推值比较')
    rb.table(['物理量', '实测值', '外推值'], rows,
             widths_cm=[3.4, 3.4, 3.4], keep_together=False)
    xs = [s['x'] for s in _filled_sols(r) if _ok(s.get('x'))]
    seg = ['偏差主要出自线性外推假设：']
    if xs:
        seg += ['本实验浓度范围为 ',
                ('t', 'x', ITALIC), ' = %s~%s，' % (k(min(xs), 4), k(max(xs), 4))]
    if xs and max(xs) > 0.15:
        seg += ['最高浓度点高于预定的约 0.15（浓度偏高），偏离稀溶液线性区更远，'
                '拟合外推至纯溶剂端时截距易偏离真值。']
    else:
        seg += ['若部分点偏离稀溶液线性区，拟合截距同样会偏离纯溶剂真值。']
    seg += ['改进方向是压低配制浓度、减小高浓度端跨度，并在更低浓度区间核对线性。']
    rb.para(seg)


def _sec_compare(rb, r):
    rb.heading('4.3 DE45 型数字密度计和比重瓶（管）的比较', 2)
    rb.para('密度计测量快、省样、易操作，但受控温槽温度设定影响；'
            '比重瓶属基准方法、准确度高，但耗时耗样，且液面与气泡控制影响读数。')
    rb.para(_temp_compare_segs(r))


def _sec_summary(rb, r):
    rb.heading('4.4 结论', 2)
    rb.para(['本实验测定稀溶液介电常数与密度，由外推总摩尔极化度减去摩尔折射度'
             '得转向极化度，测得正丁醇偶极矩 ', ('t', 'μ', ITALIC),
             ' = (%s) D，文献值 %.2f D，相对偏差 %s%%。'
             % (pm1(r['mu'], r['s_mu']), r['lit_mu'],
                _dev_pct(r['mu'], r['lit_mu']))])
    rb.para('主要误差来源为电容测量散射与外推系统偏差；改进方向是提高电容精度、'
            '控制浓度接近预定稀溶液配比并保持各测量环节温度一致。')


