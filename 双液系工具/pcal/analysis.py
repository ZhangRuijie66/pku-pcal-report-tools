# -*- coding: utf-8 -*-
"""双液系实验 —— 参数模型与一次完整计算。"""
from __future__ import annotations

import copy
import json

from . import phase
from .atomicio import atomic_write_json


def default_config():
    return {
        # ---- 封面
        'student_name': '',
        'student_id': '',
        'group': '',
        'group_no': '',
        'date': '',
        'room_temp': None,
        'pressure': None,
        # ---- 处理
        'composition_mode': 'frac',    # 'frac' 质量分数（讲义口径，默认）/ 'ratio' 质量比（旧报告对照）
        # 折射率平行读数次数（只控制表格列数与报告表头；数据里有几个读数就平均几个）
        'curve_rep': phase.CURVE_REP_DEFAULT,   # 标准曲线：讲义要求每瓶读三次
        'boil_rep': phase.BOIL_REP_DEFAULT,     # 沸点测定：气/液各读一次
        'sigma_n': 0.0005,             # 折射率读数标准差（最后一位估读）
        'lit_T_K': 337.95,             # 文献恒沸点（CRC，见参照报告引用）
        'lit_w': 0.3128,               # 文献恒沸组成：乙醇质量分数（会按口径换算）
        # 浏览/挑数据文件的文件夹（数据本体在 data/双液系数据.json）。
        # None = 交给 server.default_data_dir() 运行时推导，不写死盘符。
        'data_dir': None,
        'report_title': '双液体系沸点-成分图的绘制',
    }


PERSIST_KEYS = (
    'student_name', 'student_id', 'group', 'group_no', 'date',
    'room_temp', 'pressure', 'composition_mode', 'curve_rep', 'boil_rep',
    'sigma_n', 'lit_T_K', 'lit_w', 'data_dir',
)


def normalize_rep(value, default):
    """读数次数：取 1~6 的整数，非法值退回默认。"""
    try:
        i = int(round(float(value)))
    except (TypeError, ValueError):
        return int(default)
    return i if i in phase.REP_CHOICES else int(default)


def merge_saved(cfg, saved):
    for key, value in (saved or {}).items():
        if key in PERSIST_KEYS and value is not None:
            cfg[key] = value
    return cfg


def default_config_with_saved(saved):
    return merge_saved(default_config(), saved)


class Analysis:
    def __init__(self, config, data=None):
        self.cfg = copy.deepcopy(config) if config else default_config()
        self.data = copy.deepcopy(data) if data is not None else phase.sample_data()
        self.result = None

    def run(self):
        self.result = phase.analyze(self.data, self.cfg)
        return self


def load_data(path):
    with open(path, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def save_data(path, data):
    """原子写盘：先在内存里序列化成功，再整体替换。

    旧写法 ``open(path, 'w')`` 会**先把文件截断成 0 字节**，之后 ``json.dump``
    中途抛异常就把用户的实验读数留在半截状态，而且没有任何备份。
    """
    return atomic_write_json(path, data)
