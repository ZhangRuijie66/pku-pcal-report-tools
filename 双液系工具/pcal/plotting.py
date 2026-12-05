# -*- coding: utf-8 -*-
"""双液系实验的绘图（工作曲线、沸点-成分相图）。"""
from __future__ import annotations

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from scipy.interpolate import PchipInterpolator

DPI = 600
DPI_PREVIEW = 150

plt.rcParams['font.family'] = ['Times New Roman', 'SimSun', 'DejaVu Serif']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['mathtext.fontset'] = 'stix'
plt.rcParams['path.simplify'] = True

C_DATA = '#222222'
C_FIT = '#d62728'
C_LIQ = '#1f77b4'
C_VAP = '#d62728'

# report.py 的实际插入宽度：工作曲线 11.5 cm，相图 12.5 cm。
# Matplotlib 的字号/线宽以 pt 计，先按画布英寸换算，Word 缩窄后才接近目标值。
CURVE_SCALE = 6.6 / (11.5 / 2.54)
PHASE_SCALE = 7.0 / (12.5 / 2.54)


def _style(ax, scale):
    for spine in ax.spines.values():
        spine.set_linewidth(1.0 * scale)
    ax.tick_params(direction='in', length=3.5 * scale, width=0.9 * scale,
                   labelsize=14 * scale, top=False, right=False)
    ax.xaxis.label.set_size(15 * scale)
    ax.yaxis.label.set_size(15 * scale)


def _x_label(mode):
    return '质量比 m(乙醇)/m(环己烷)' if mode == 'ratio' else '乙醇质量分数'


def _poly_label(fit):
    deg = int(fit.get('degree') or 2)
    if deg >= 3:
        # 四次项太长，分成两行，避免在 11.5 cm 版面里超宽
        return ('$n=%.5f\\,x^3%+.5f\\,x^2$' % (fit['D'], fit['A']),
                '$%+.5f\\,x%+.5f$' % (fit['B'], fit['C']))
    return ('$n=%.5f\\,x^2%+.5f\\,x%+.5f$' % (fit['A'], fit['B'], fit['C']),)


def make_curve_figure(curve, which='fit'):
    """标准工作曲线：全部点 + 多项式拟合（which='fit_all' 为剔除前的拟合）。"""
    fit = curve[which]
    deg = int((fit or {}).get('degree') or 2)
    fig, ax = plt.subplots(figsize=(6.6, 4.4), dpi=120)
    inc = [p for p in curve['points'] if p['in_fit']]
    exc = [p for p in curve['points'] if not p['in_fit']]
    ax.plot([p['x'] for p in inc], [p['n'] for p in inc], 's', color=C_DATA,
            markersize=5 * CURVE_SCALE, label='数据点')
    if exc:
        ax.plot([p['x'] for p in exc], [p['n'] for p in exc], 'o', mfc='white',
                mec=C_DATA, markersize=5.5 * CURVE_SCALE, label='剔除点')
    xx = np.linspace(0.0, 1.0, 200)
    pchip = deg >= 3 and fit.get('inversion') == 'pchip'
    if pchip:
        px = np.asarray(fit.get('px') or [], float)
        pn = np.asarray(fit.get('pn') or [], float)
        order = np.argsort(px, kind='stable')
        px, pn = px[order], pn[order]
        ux, uy = [px[0]], [pn[0]]
        for xi, yi in zip(px[1:], pn[1:]):
            if abs(xi - ux[-1]) < 1e-12:
                uy[-1] = 0.5 * (uy[-1] + yi)
            else:
                ux.append(xi)
                uy.append(yi)
        yy = PchipInterpolator(np.asarray(ux), np.asarray(uy))(xx)
        curve_label = '保形插值'
    else:
        yy = ((float(fit.get('D') or 0.0) * xx ** 3 + fit['A'] * xx ** 2
               + fit['B'] * xx + fit['C']))
        curve_label = '三次拟合' if deg >= 3 else '二次拟合'
    ax.plot(xx, yy, color=C_FIT, linewidth=1.5 * CURVE_SCALE,
            label=curve_label)
    if pchip:
        ax.text(0.96, 0.96, '三次拟合仅用于离群点判断', transform=ax.transAxes,
                fontsize=13 * CURVE_SCALE, va='top', ha='right')
        ax.text(0.96, 0.86, '$R^2=%.5f$' % fit['r2'], transform=ax.transAxes,
                fontsize=13 * CURVE_SCALE, va='top', ha='right')
    else:
        lines = _poly_label(fit)
        y0 = 0.96
        for i, line in enumerate(lines):
            ax.text(0.96, y0 - 0.09 * i, line, transform=ax.transAxes,
                    fontsize=13 * CURVE_SCALE, va='top', ha='right')
        ax.text(0.96, y0 - 0.09 * len(lines), '$R^2=%.5f$' % fit['r2'],
                transform=ax.transAxes, fontsize=13 * CURVE_SCALE, va='top',
                ha='right')
    ax.set_xlabel(_x_label(curve['mode']))
    ax.set_ylabel('折射率 n')
    ax.legend(fontsize=13 * CURVE_SCALE, loc='lower left')
    _style(ax, CURVE_SCALE)
    fig.tight_layout(pad=1.2)
    return fig


def make_phase_figure(rows, azeo, mode):
    """沸点-成分相图：气相线、液相线与最低恒沸点。"""
    fig, ax = plt.subplots(figsize=(7.0, 5.0), dpi=120)
    T = [r['T_K'] for r in rows]
    if azeo.get('ok'):
        vc, lc = azeo['vapor_curve'], azeo['liquid_curve']
        ax.plot(lc[:, 0], lc[:, 1], '-', color=C_LIQ,
                linewidth=1.5 * PHASE_SCALE, label='液相线')
        ax.plot(vc[:, 0], vc[:, 1], '-', color=C_VAP,
                linewidth=1.5 * PHASE_SCALE, label='气相线')
        ax.plot([r['wl'] for r in rows], T, 'o', color=C_LIQ,
                markersize=4.5 * PHASE_SCALE)
        ax.plot([r['wg'] for r in rows], T, '^', color=C_VAP,
                markersize=4.5 * PHASE_SCALE)
        ax.plot([azeo['w']], [azeo['T_K']], '*', color=C_FIT,
                markersize=13 * PHASE_SCALE)
        ax.axhline(azeo['T_K'], color='0.6', linewidth=0.6 * PHASE_SCALE,
                   linestyle=':')
    else:
        ax.plot([r['wl'] for r in rows], T, 'o-', color=C_LIQ,
                markersize=4.5 * PHASE_SCALE, linewidth=1.5 * PHASE_SCALE,
                label='液相线')
        ax.plot([r['wg'] for r in rows], T, '^-', color=C_VAP,
                markersize=4.5 * PHASE_SCALE, linewidth=1.5 * PHASE_SCALE,
                label='气相线')
    ax.set_xlabel(_x_label(mode))
    ax.set_ylabel('$T$ / K')
    ax.legend(fontsize=13 * PHASE_SCALE, loc='upper center')
    _style(ax, PHASE_SCALE)
    fig.tight_layout(pad=1.2)
    return fig
