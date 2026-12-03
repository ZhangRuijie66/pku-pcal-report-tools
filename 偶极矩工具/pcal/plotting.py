# -*- coding: utf-8 -*-
"""偶极矩实验的绘图（复刻课程软件样式）。"""
from __future__ import annotations

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

DPI = 600
DPI_PREVIEW = 150

plt.rcParams['font.family'] = ['Times New Roman', 'Microsoft YaHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['mathtext.fontset'] = 'stix'

C_DATA = '#696969'      # dimgray，课程软件的散点色
C_FIT = '#ff8c00'       # darkorange，拟合直线

# report.py 的两张拟合图均以 11.5 cm 宽度插入。
REPORT_SCALE = 6.2 / (11.5 / 2.54)


def _style_axes(ax):
    for spine in ax.spines.values():
        spine.set_linewidth(1.0 * REPORT_SCALE)
    ax.tick_params(direction='in', length=3.5 * REPORT_SCALE,
                   width=0.9 * REPORT_SCALE, labelsize=14 * REPORT_SCALE,
                   top=False, right=False)
    ax.xaxis.label.set_size(15 * REPORT_SCALE)
    ax.yaxis.label.set_size(15 * REPORT_SCALE)


def _empty_figure(xlabel='', ylabel='', text='暂无数据（待输入）'):
    """一格有效读数都没有时的占位图（预览/导出都不该因此报错）。"""
    fig, ax = plt.subplots(figsize=(6.2, 4.2), dpi=120)
    ax.text(0.5, 0.5, text, ha='center', va='center',
            fontsize=13 * REPORT_SCALE, color='#98a2b3')
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.axis('off')
    fig.tight_layout()
    return fig


def _fit_figure(xs, ys, fit, xlabel, ylabel, eq_text, name):
    """散点 + 拟合直线。

    ⚠ 数据可能只填了一半（默认首屏是空表，不再是内置示例）：
      · 一个有效点都没有 → 出占位图，绝不让 ``x.min()`` 在空数组上抛
        ValueError（预览 500、报告导出崩）；
      · 点有但拟合退化（少于 3 组 / x 全相同 → 斜率截距是 NaN）→ 只画点，
        不画线、不写 R²，否则 ``set_ylim(nan, nan)`` 会报错。
    """
    fig, ax = plt.subplots(figsize=(6.2, 4.2), dpi=120)
    x = np.asarray(xs, float)
    y = np.asarray(ys, float)
    both = np.isfinite(x) & np.isfinite(y)
    xf, yf = x[both], y[both]
    if xf.size == 0:
        return _empty_figure(xlabel, ylabel)
    ax.plot(xf, yf, 'o', color=C_DATA, markersize=5.5 * REPORT_SCALE,
            zorder=3, label='实验点')
    pad_x = max(0.004, (xf.max() - xf.min()) * 0.08)
    pad_y = max(0.01, (yf.max() - yf.min()) * 0.10)
    xx = np.linspace(xf.min() - pad_x, xf.max() + pad_x, 80)
    lo, hi = yf.min(), yf.max()
    line_ok = np.isfinite([fit['slope'], fit['intercept']]).all()
    if line_ok:
        yy = fit['slope'] * xx + fit['intercept']
        ax.plot(xx, yy, color=C_FIT, linewidth=1.5 * REPORT_SCALE,
                zorder=2, label='线性拟合')
        lo = min(lo, yy.min())
        hi = max(hi, yy.max())
    ax.set_ylim(lo - pad_y, hi + pad_y)
    # 横轴范围交给 autoscale（与改动前一致：原来画了拟合线，autoscale 覆盖
    # xx 的范围）。这里不写 set_xlim——autoscale 会在数据范围外再留一圈边距，
    # 手动 set_xlim 反而把图裁窄了（报告里的图会变形）。
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.legend(fontsize=13 * REPORT_SCALE, loc='upper left')
    if line_ok:
        ax.text(0.05, 0.16, eq_text, transform=ax.transAxes,
                fontsize=13 * REPORT_SCALE, va='bottom')
        if np.isfinite(fit['r2']):
            ax.text(0.05, 0.06, r'$R^{2}=%.4f$' % fit['r2'],
                    transform=ax.transAxes, fontsize=13 * REPORT_SCALE,
                    va='bottom')
    else:
        ax.text(0.05, 0.06, '有效点不足，无法拟合',
                transform=ax.transAxes, fontsize=13 * REPORT_SCALE,
                va='bottom')
    _style_axes(ax)
    fig.tight_layout()
    return fig


def _finite_fit(fit):
    return all(np.isfinite([fit['slope'], fit['intercept'],
                             fit['sigma_slope'], fit['sigma_intercept']]))


def make_eps_figure(r):
    fit = r['eps_fit']
    eq = (r'$\varepsilon=(%.3f\pm%.3f)\,x+(%.3f\pm%.3f)$'
          % (fit['slope'], fit['sigma_slope'],
             fit['intercept'], fit['sigma_intercept']))
    return _fit_figure([s['x'] for s in r['solutions']],
                       [s['eps'] for s in r['solutions']],
                       fit, r'$x$', r'$\varepsilon$',
                       eq if _finite_fit(fit) else '', 'eps')


def make_rho_figure(r):
    fit = r['rho_fit']
    eq = (r'$\rho=(%.4f\pm%.4f)\,x+(%.5f\pm%.5f)$'
          % (fit['slope'], fit['sigma_slope'],
             fit['intercept'], fit['sigma_intercept']))
    return _fit_figure([s['x'] for s in r['solutions']],
                       [s['rho'] for s in r['solutions']],
                       fit, r'$x$', r'$\rho$ / (g$\cdot$cm$^{-3}$)',
                       eq if _finite_fit(fit) else '', 'rho')
