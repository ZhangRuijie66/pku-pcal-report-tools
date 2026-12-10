# -*- coding: utf-8 -*-
"""表面吸附实验 —— 参数模型与一次完整计算。"""
from __future__ import annotations

import copy
import json

from . import adsorption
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
        'conc_axis': 'lg',          # 'lg' = γ–lg c；'ln' = γ–ln c
        'zero_correction': True,    # 是否扣除压力计零点
        'height_mode': 'both',      # 'both' 两侧都读；'left' 只读左侧；'right' 只读右侧
        'height_sum': 0.0,          # 两臂液柱高度之和 S / cm，0 = 自动估计
        'repeat_n_bubble': 3,       # 最大气泡压力法每个点的平行次数
        'repeat_n_plate': 3,        # 吊片法每个点的平行次数
        # 溶质名（讲义默认正丁醇，但该实验可换其它醇/表面活性剂）。
        # 报告的表题、摘要等处一律从这里取，不再写死「正丁醇」——
        # 换溶质时只改这一处，不用改 report.py（2026-11-27 体检后加的）。
        'solute_name': '正丁醇',
        # 报告版本（绪论课第 39 页 pairing）：本实验默认交**简写版**
        # （与化学动力学完整版配对），界面上可切回完整版。归一化见
        # adsorption.report_version_of。
        'report_version': 'lite',
        # 浏览/导入文件的文件夹（数据本体在 data/表面吸附数据.json）。
        # None = 交给 server.default_data_dir() 运行时推导，不写死盘符。
        'data_dir': None,
        'report_title': '溶液表面吸附的测定',
    }


PERSIST_KEYS = (
    'student_name', 'student_id', 'group', 'group_no', 'date',
    'room_temp', 'pressure', 'conc_axis', 'zero_correction',
    'height_mode', 'height_sum', 'repeat_n_bubble', 'repeat_n_plate',
    'data_dir',
    'solute_name', 'report_version',
)


def merge_saved(cfg, saved):
    saved = dict(saved or {})
    # 旧版只有一个 repeat_n（两法共用），升级时拆给两个方法
    legacy = saved.pop('repeat_n', None)
    for key, value in saved.items():
        if key in PERSIST_KEYS and value is not None:
            cfg[key] = value
    if legacy is not None:
        for key in ('repeat_n_bubble', 'repeat_n_plate'):
            if key not in saved:
                cfg[key] = legacy
    return cfg


def default_config_with_saved(saved):
    return merge_saved(default_config(), saved)


class Analysis:
    """一次完整的数据处理；换参数/换数据就重建一个并 run()。"""

    def __init__(self, config, data=None):
        self.cfg = copy.deepcopy(config) if config else default_config()
        self.data = copy.deepcopy(data) if data is not None else adsorption.sample_data()
        self.result = None

    def run(self):
        self.result = adsorption.analyze(self.data, self.cfg)
        return self

    # 便捷访问
    @property
    def bubble(self):
        return self.result['bubble']

    @property
    def plate(self):
        return self.result['plate']

    @property
    def warnings(self):
        return self.result['warnings']


def load_data(path):
    with open(path, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def save_data(path, data):
    """原子写盘：先在内存里序列化成功，再整体替换。

    旧写法 ``open(path, 'w')`` 会**先把文件截断成 0 字节**，之后 ``json.dump``
    中途抛异常就把用户的实验读数留在半截状态，而且没有任何备份。
    """
    return atomic_write_json(path, data)
