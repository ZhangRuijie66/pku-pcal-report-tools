# -*- coding: utf-8 -*-
"""偶极矩实验的绘图（复刻课程软件样式）。"""
from __future__ import annotations

import decimal

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import ticker as mticker
import numpy as np

DPI = 600
DPI_PREVIEW = 150

plt.rcParams['font.family'] = ['Times New Roman', 'SimSun', 'DejaVu Serif']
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


def _set_clean_ticks(axis, ticks):
    """给定刻度值统一小数位：所有刻度小数位一致并保留末尾 0（老师批注：坐标有效数字）。"""
    if len(ticks) < 2:
        return
    nd = 0
    for v in ticks:
        d = decimal.Decimal('%.10g' % float(v))
        nd = max(nd, max(0, -d.as_tuple().exponent))
    axis.set_ticks(ticks)
    axis.set_ticklabels(['%.*f' % (nd, float(t)) for t in ticks])


def _fit_figure(xs, ys, fit, xlabel, ylabel):
    """散点 + 拟合直线。

    图里不写拟合方程与 R²：这两条信息在报告正文（图后的公式与文字）和网页
    结果表格里都有，而直线从左下升到右上，图内没有能放下长公式的空白区，
    硬放进去会压住数据点（用户 2026-12-09 指出「字挡住图了」）。

    ⚠ 数据可能只填了一半（默认首屏是空表，不再是内置示例）：
      · 一个有效点都没有 → 出占位图，绝不让 ``x.min()`` 在空数组上抛
        ValueError（预览 500、报告导出崩）；
      · 点有但拟合退化（少于 3 组 / x 全相同 → 斜率截距是 NaN）→ 只画点，
        不画线，否则 ``set_ylim(nan, nan)`` 会报错。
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
    span_x = float(xf.max() - xf.min())
    pad_x = span_x * 0.08 if span_x > 0 else max(abs(float(xf.max())) * 0.05, 0.01)
    xx = np.linspace(xf.min() - pad_x, xf.max() + pad_x, 80)
    lo, hi = float(yf.min()), float(yf.max())
    line_ok = np.isfinite([fit['slope'], fit['intercept']]).all()
    if line_ok:
        yy = fit['slope'] * xx + fit['intercept']
        ax.plot(xx, yy, color=C_FIT, linewidth=1.5 * REPORT_SCALE,
                zorder=2, label='线性拟合')
        lo = min(lo, float(yy.min()))
        hi = max(hi, float(yy.max()))
    span_y = hi - lo
    # 边距按数据自身跨度比例给，不设 0.01 这类绝对下限（否则 ρ 跨度 0.002
    # 时 y 轴会被撑成 0.765–0.785，数据全挤在中间，老师批「坐标范围」）。
    pad_y = span_y * 0.14 if span_y > 0 else max(abs(hi) * 1e-4, 1e-6)
    x_lo, x_hi = float(xx.min()), float(xx.max())
    y_lo, y_hi = lo - pad_y, hi + pad_y
    ax.set_xlim(x_lo, x_hi)
    ax.set_ylim(y_lo, y_hi)
    _set_clean_ticks(ax.xaxis, [
        t for t in mticker.MaxNLocator(
            nbins=5, steps=[1, 2, 2.5, 5, 10]).tick_values(x_lo, x_hi)
        if x_lo <= t <= x_hi])
    _set_clean_ticks(ax.yaxis, [
        t for t in mticker.MaxNLocator(
            nbins=5, steps=[1, 2, 2.5, 5, 10]).tick_values(y_lo, y_hi)
        if y_lo <= t <= y_hi])
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.legend(fontsize=13 * REPORT_SCALE, loc='upper left')
    if not line_ok:
        ax.text(0.05, 0.06, '有效点不足，无法拟合',
                transform=ax.transAxes, fontsize=13 * REPORT_SCALE,
                va='bottom')
    _style_axes(ax)
    fig.tight_layout()
    return fig


def make_eps_figure(r):
    return _fit_figure([s['x'] for s in r['solutions']],
                       [s['eps'] for s in r['solutions']],
                       r['eps_fit'], r'$x$', r'$\varepsilon$')


def make_rho_figure(r):
    return _fit_figure([s['x'] for s in r['solutions']],
                       [s['rho'] for s in r['solutions']],
                       r['rho_fit'], r'$x$', r'$\rho$ / (g$\cdot$cm$^{-3}$)')
