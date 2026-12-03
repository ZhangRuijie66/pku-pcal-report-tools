# -*- coding: utf-8 -*-
"""循环伏安法实验的绘图（复刻 2025 参考报告里 Origin 图的样式）。

样式约定（与参考报告逐图对齐）：
    · CV 曲线图纵轴一律倒置（阴极电流向下、阳极电流向上），与 CHI/Origin 显示一致
    · 图2 三个扫速：0.5 黑 / 0.2 红 / 0.1 蓝；图4：N₂ 黑、静止 红、低速 蓝、快速 绿
    · 图5/图7 叠加图：待测曲线深红、空白浅粉
    · 图8 扣空白曲线按电流量值画（普通轴向，峰朝上）
"""
from __future__ import annotations

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

DPI = 600
DPI_PREVIEW = 130

plt.rcParams['font.family'] = ['Times New Roman', 'Microsoft YaHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['mathtext.fontset'] = 'stix'
plt.rcParams['path.simplify'] = True
plt.rcParams['path.simplify_threshold'] = 0.5
plt.rcParams['agg.path.chunksize'] = 10000

C_N2 = 'black'
C_STILL = '#d62728'      # 红
C_SLOW = '#1f77b4'       # 蓝
C_FAST = '#2ca02c'       # 绿
C_MAIN = '#c00000'       # 叠加图里的待测曲线（深红）
C_SINGLE = '#2f5597'     # 单线图（深蓝，不用黑线）
C_BLANK = '#e8a8b0'      # 空白（浅粉）
C_ORR = 'black'
C_MOR = '#d62728'

E_LABEL = r'$E$ (vs. SCE) / V'
I_LABEL = r'$i$ / $10^{-6}$A'

XLIM = (-0.4, 1.2)


def _style_axes(ax):
    for spine in ax.spines.values():
        spine.set_linewidth(1.0)
    ax.tick_params(direction='in', length=3.5, width=0.9, labelsize=14,
                   top=False, right=False)
    ax.xaxis.label.set_size(15)
    ax.yaxis.label.set_size(15)


def _cv_axes(ax, y_ua=None, cathodic_sign=1, xlim=None, e_v=None):
    """CV 图的公共轴样式：**让阴极电流朝下**、电势窗口。

    ⚠️ 不能无条件 ``invert_yaxis()``。纵轴该怎么倒取决于电流极性：

    * 阴极电流为**正**（CHI 默认约定，2025 参照数据）：默认坐标是「正向上」，
      必须倒置才能让还原峰朝下 → 轴标签自上而下 −5 … 15；
    * 阴极电流为**负**（Polarity 反了，用户 2026-11-11 那批）：负值本来就在
      下方，**不能倒置** → 轴标签自上而下 40 … −30。

    2026-11-11 用户的原话是「图像 y 轴还是需要上面大下面小」。当时正是因为他
    那批数据阴极电流为负、却照样倒置，于是还原峰被画到上方去了
    （轴成了上面 −30、下面 40），既和 CV 惯例相反，也和参考报告看起来不一样。

    判据统一用 ``CvFile.cathodic_sign``（负扫段的峰高符号），不再猜。
    """
    ax.set_xlabel(E_LABEL)
    ax.set_ylabel(I_LABEL)
    if xlim is not None:
        ax.set_xlim(*xlim)
    elif e_v is not None and len(e_v):
        lo, hi = float(np.min(e_v)), float(np.max(e_v))
        pad = max(0.015, 0.025 * (hi - lo))
        ax.set_xlim(lo - pad, hi + pad)
    else:
        ax.set_xlim(*XLIM)
    if y_ua is not None and len(y_ua):
        lo, hi = float(np.min(y_ua)), float(np.max(y_ua))
        pad = max(0.08 * (hi - lo), 0.3)
        ax.set_ylim(lo - pad, hi + pad)
    if cathodic_sign > 0:
        ax.invert_yaxis()
    _style_axes(ax)


def _cath(an):
    """整份数据的阴极电流符号（取空白 CV 的判定；没有就按 CHI 默认 +1）。"""
    f = an.file('n2_blank') if an is not None else None
    return int(getattr(f, 'cathodic_sign', 1) or 1) if f is not None else 1


def branch_labels(seg):
    """按实际扫描方向生成还原/氧化支与反扫/顺扫支说明。"""
    delta = float(seg[-1, 0] - seg[0, 0])
    branch = '还原支' if delta < 0 else '氧化支'
    direction = '反扫支' if delta < 0 else '顺扫支'
    return branch, '%s（%s）' % (branch, direction)


def _smooth(y, w):
    w = int(w)
    if w <= 1:
        return np.asarray(y, float)
    if w % 2 == 0:
        w += 1
    # 反射填充后再卷积：'same' 模式的零填充会让曲线两端假性跌落
    y = np.asarray(y, float)
    pad = w // 2
    yp = np.pad(y, pad, mode='reflect')
    return np.convolve(yp, np.ones(w) / w, mode='same')[pad:-pad]


# ---------------------------------------------------------------- 图2 三扫速
def make_n2_series_figure(an):
    """N₂ 饱和硫酸溶液三个扫速的整圈 CV 叠加（图2）。"""
    fig, ax = plt.subplots(figsize=(5.5, 4.05), dpi=DPI_PREVIEW,
                           layout='constrained')
    colors = {'0.5': 'black', '0.2': '#d62728', '0.1': '#1f77b4'}
    ys, es = [], []
    for rate_label, key in (('0.5', 'n2_05'), ('0.2', 'n2_02'),
                            ('0.1', 'n2_blank')):
        f = an.file(key)
        if f is None:
            continue
        cyc = f.cycle()
        E, I = cyc[:, 0], cyc[:, 1] * 1e6
        ax.plot(E, _smooth(I, an.cfg.get('smooth_window', 9)),
                color=colors[rate_label], linewidth=1.5,
                label='%s V·s⁻¹' % rate_label)
        ys.append(I)
        es.append(E)
    ax.legend(frameon=False, fontsize=13, loc='lower right',
              handlelength=1.8, labelspacing=0.45)
    _cv_axes(ax, np.concatenate(ys) if ys else None, cathodic_sign=_cath(an),
             e_v=np.concatenate(es) if es else None)
    return fig


# ---------------------------------------------------------------- 图3 ESA
def make_esa_figure(an):
    """0.1 V·s⁻¹ 的 CV 与氢脱附峰积分区域（图3，阴影 = 扣基线后的积分区）。"""
    esa = an.esa
    f = an.file('n2_blank')
    cyc = f.cycle()
    E, I = cyc[:, 0], cyc[:, 1] * 1e6
    w = an.cfg.get('smooth_window', 9)
    Is = _smooth(I, w)
    base = esa['baseline'] * 1e6

    fig, ax = plt.subplots(figsize=(5.5, 4.05), dpi=DPI_PREVIEW,
                           layout='constrained')
    ax.plot(E, Is, color=C_SINGLE, linewidth=1.5)
    ax.axhline(base, color='gray', linewidth=0.9, linestyle='--')
    # 阴影只取**氧化支**（氢脱附峰）那一段，不能用整圈数组——负扫段的尾巴
    # （氢吸附峰）也落在同一电势窗口里。段号按电位方向自动判定：CHI 的
    # Init P/N 决定段序，写死 S6 时 P 起扫的数据会取到还原支，阴影整个错位。
    s6 = f.oxidative_seg()
    E6, I6 = s6[:, 0], _smooth(s6[:, 1], w) * 1e6
    m = (E6 >= esa['lo']) & (E6 <= esa['hi'])
    ax.fill_between(E6[m], base, I6[m],
                    color='gray', alpha=0.25, linewidth=0)
    _cv_axes(ax, I, cathodic_sign=_cath(an), e_v=E)
    return fig


# ---------------------------------------------------------------- 图4 O₂ 搅拌系列
def make_o2_series_figure(an):
    """N₂ 饱和空白与不同搅拌条件下的 O₂ 还原支叠加（图4）。"""
    fig, ax = plt.subplots(figsize=(5.5, 4.05), dpi=DPI_PREVIEW,
                           layout='constrained')
    ys, es = [], []
    b = an.file('n2_blank')
    if b is not None:
        seg = b.reductive_seg()
        E, I = seg[:, 0], _smooth(seg[:, 1], an.cfg.get('smooth_window', 9)) * 1e6
        ax.plot(E, I, color=C_N2, linewidth=1.5, label='N₂')
        ys.append(I)
        es.append(E)
    for cond, color in (('still', C_STILL), ('slow', C_SLOW), ('fast', C_FAST)):
        it = an.o2.get(cond)
        if not it:
            continue
        f = an.file('o2_' + cond)
        seg = f.reductive_seg()
        E, I = seg[:, 0], _smooth(seg[:, 1], an.cfg.get('smooth_window', 9)) * 1e6
        ax.plot(E, I, color=color, linewidth=1.5, label='O₂-' + it['label'])
        ys.append(I)
        es.append(E)
    ax.legend(frameon=False, fontsize=13, loc='lower right',
              handlelength=1.8, labelspacing=0.45)
    _cv_axes(ax, np.concatenate(ys) if ys else None, cathodic_sign=_cath(an),
             e_v=np.concatenate(es) if es else None)
    return fig


# ---------------------------------------------------------------- 图5 N₂/O₂ 对比
def make_orr_overlay_figure(an):
    """O₂ 低速搅拌与 N₂ 空白的整圈 CV 叠加（图5）。"""
    fig, ax = plt.subplots(figsize=(6.2, 4.6), dpi=DPI_PREVIEW,
                           layout='constrained')
    ys, es = [], []
    b = an.file('n2_blank')
    if b is not None:
        cyc = b.cycle()
        E, I = cyc[:, 0], _smooth(cyc[:, 1], an.cfg.get('smooth_window', 9)) * 1e6
        ax.plot(E, I, color=C_BLANK, linewidth=1.5, label='N₂饱和')
        ys.append(I)
        es.append(E)
    o = an.file('o2_slow')
    if o is not None:
        cyc = o.cycle()
        E, I = cyc[:, 0], _smooth(cyc[:, 1], an.cfg.get('smooth_window', 9)) * 1e6
        ax.plot(E, I, color=C_MAIN, linewidth=1.5, label='O₂饱和')
        ys.append(I)
        es.append(E)
    ax.legend(frameon=False, fontsize=13, loc='lower right')
    _cv_axes(ax, np.concatenate(ys) if ys else None, cathodic_sign=_cath(an),
             e_v=np.concatenate(es) if es else None)
    return fig


# ---------------------------------------------------------------- 图6 甲醇 CV
def make_meoh_figure(an):
    """N₂ 饱和甲醇 + 硫酸的整圈 CV（图6）。"""
    f = an.file('meoh')
    if f is None:
        fig, ax = plt.subplots()
        ax.text(0.5, 0.5, 'no methanol data', ha='center', va='center')
        return fig
    cyc = f.cycle()
    E, I = cyc[:, 0], _smooth(cyc[:, 1], an.cfg.get('smooth_window', 9)) * 1e6
    fig, ax = plt.subplots(figsize=(6.2, 4.6), dpi=DPI_PREVIEW,
                           layout='constrained')
    ax.plot(E, I, color=C_MAIN, linewidth=1.5)
    _cv_axes(ax, I, cathodic_sign=_cath(an), e_v=E)
    return fig


# ---------------------------------------------------------------- 图7 甲醇/空白
def make_mor_overlay_figure(an):
    """甲醇与空白溶液整圈 CV 叠加（图7）。"""
    fig, ax = plt.subplots(figsize=(6.2, 4.6), dpi=DPI_PREVIEW,
                           layout='constrained')
    ys, es = [], []
    b = an.file('n2_blank')
    if b is not None:
        cyc = b.cycle()
        E, I = cyc[:, 0], _smooth(cyc[:, 1], an.cfg.get('smooth_window', 9)) * 1e6
        ax.plot(E, I, color=C_BLANK, linewidth=1.5, label='空白')
        ys.append(I)
        es.append(E)
    f = an.file('meoh')
    if f is not None:
        cyc = f.cycle()
        E, I = cyc[:, 0], _smooth(cyc[:, 1], an.cfg.get('smooth_window', 9)) * 1e6
        ax.plot(E, I, color=C_MAIN, linewidth=1.5, label='甲醇')
        ys.append(I)
        es.append(E)
    ax.legend(frameon=False, fontsize=13, loc='upper left')
    _cv_axes(ax, np.concatenate(ys) if ys else None, cathodic_sign=_cath(an),
             e_v=np.concatenate(es) if es else None)
    return fig


# ---------------------------------------------------------------- 图8 ORR/MOR
def make_orr_mor_figure(an):
    """扣空白后的 ORR（还原支）与 MOR（氧化支）电流量值曲线（图8）。"""
    fig, ax = plt.subplots(figsize=(6.8, 4.4), dpi=DPI_PREVIEW,
                           layout='constrained')
    ys = []
    has_mor = an.mor.get('E6') is not None
    if an.orr.get('E5') is not None:
        i = np.abs(an.orr['d5']) * 1e6
        ax.plot(an.orr['E5'], i, color=C_ORR if has_mor else C_SINGLE,
                linewidth=1.5, label='ORR')
        ys.append(i)
    if has_mor:
        i = np.abs(an.mor['d6']) * 1e6
        ax.plot(an.mor['E6'], i, color=C_MOR, linewidth=1.5, label='MOR')
        ys.append(i)
    ax.axhline(0, color='gray', linewidth=0.7)
    if ys:
        top = max(float(np.max(y)) for y in ys)
        ax.set_ylim(-0.6, top * 1.12)
    ax.set_xlabel(E_LABEL)
    ax.set_ylabel(I_LABEL)
    es = [an.orr['E5']] if an.orr.get('E5') is not None else []
    if an.mor.get('E6') is not None:
        es.append(an.mor['E6'])
    if es:
        all_e = np.concatenate(es)
        pad = max(0.015, 0.025 * float(np.ptp(all_e)))
        ax.set_xlim(float(np.min(all_e)) - pad, float(np.max(all_e)) + pad)
    ax.legend(frameon=False, fontsize=13, loc='upper right')
    _style_axes(ax)
    return fig


# ---------------------------------------------------------------- 图9 极化曲线
def make_dmfc_polarization_figure(an):
    """DMFC 极化曲线（图9）：横轴电流量值（正值向右增大），纵轴电极电势。

    ⚠️ 横轴**不再画成负值**（用户 2026-11-11 报「DMFC 横轴电流是负数」）。

    原来的写法是 ``ax.plot(-i, ...)`` + ``set_xlim(0, -max)``，把电流轴整个
    镜像到负半轴（0 在左、−8 在右）。那是从 2025 参考报告抄来的，而参考报告
    自己也没写为什么——``d5``/``d6`` 在 ``analysis`` 里早就取了 ``np.abs()``，
    进到绘图的已经是**正的电流量值**，这个负号纯属多余。

    燃料电池的极化曲线本来就应该横轴电流从左到右增大：0 → I_max。
    硬加一个负号只会让读者以为电流是负的（物理上说不通：这是电池放电，
    两支的电流方向相反，用同一个带符号的轴画本来就需要统一取量值）。
    """
    d = an.dmfc
    if not d:
        fig, ax = plt.subplots()
        ax.text(0.5, 0.5, 'no DMFC data', ha='center', va='center')
        return fig
    fig, ax = plt.subplots(figsize=(6.4, 4.4), dpi=DPI_PREVIEW,
                           layout='constrained')
    i = np.abs(d['i_grid']) * 1e6          # μA，正值
    ax.plot(i, d['E_orr'], color=C_ORR, linewidth=1.5, label='ORR')
    ax.plot(i, d['E_mor'], color=C_MOR, linewidth=1.5, label='MOR')
    ax.set_xlabel(r'$i$ / $10^{-6}$A')
    ax.set_ylabel(r'$E$(vs. SCE) / V')
    ax.set_xlim(0, float(np.max(i)) * 1.08)
    potentials = np.concatenate([d['E_orr'], d['E_mor']])
    pad = max(0.015, 0.03 * float(np.ptp(potentials)))
    ax.set_ylim(max(0, float(np.min(potentials)) - pad),
                float(np.max(potentials)) + pad)
    # 图例放右下：曲线在右端收拢到交点，左下与右上都有实测曲线
    ax.legend(frameon=False, fontsize=13, loc='lower right')
    _style_axes(ax)
    return fig


# ---------------------------------------------------------------- 图10 功率曲线
def make_dmfc_power_figure(an):
    """DMFC 输出电压-输出功率曲线（图10）。"""
    d = an.dmfc
    if not d:
        fig, ax = plt.subplots()
        ax.text(0.5, 0.5, 'no DMFC data', ha='center', va='center')
        return fig
    fig, ax = plt.subplots(figsize=(5.6, 4.0), dpi=DPI_PREVIEW,
                           layout='constrained')
    E_cell, P = d['E_cell'], d['P'] * 1e9   # nW
    ax.plot(E_cell, P, color=C_SINGLE, linewidth=1.5)
    k = int(np.argmax(P))
    ax.plot([E_cell[k]], [P[k]], 'o', color=C_SINGLE, markersize=5)
    ax.annotate('%.2f nW' % P[k], (E_cell[k], P[k]),
                textcoords='offset points', xytext=(8, 2), fontsize=13)
    ax.set_xlabel(r'$E_{cell}$ / V')
    ax.set_ylabel(r'$P$ / $10^{-9}$W')
    ax.set_xlim(0, float(np.max(E_cell)) * 1.06)
    ax.set_ylim(bottom=min(0, float(np.min(P))),
                top=max(1.0, float(np.max(P)) * 1.08))
    _style_axes(ax)
    return fig
