# -*- coding: utf-8 -*-
"""绪论课硬要求守门（2026 绪论课第 30/35/41 页）。

三件事，全部在导出流程里调用，不改报告内容本身：

1. ``cover_missing(cfg)``  —— 封面七项缺一不得分（p41，5 分）。
   导出前调用，缺项直接抛 ValueError 拦下（前端 do_POST 的 _error
   统一回 400 + toast），避免交上去才发现。
2. ``audit_docx(path)``    —— 摘要限 100 字（p30/p41，10 分项）、
   讨论和结论限 1000 字（超限且无实质内容扣 5–10 分）。
   导出后重新读一遍生成的 docx 按段落统计：正文字数只算正文段落
   （python-docx 的 doc.paragraphs 天然不含表格单元格），
   与老师批阅口径一致。返回告警列表，随导出日志回前端。
3. ``count_chars(text)``   —— 字数口径：去掉所有空白后按字符数，
   数字/单位/标点各计 1 字，比 Word「字数」偏严，留安全余量。

「摘要」是正文段落的加粗标签（不是标题样式），以「摘要」开头即认定；
第 4 节标题各模块写法不一（4 讨论与结论 / 4 结果与讨论 / 4 结果与结论），
用前缀「4 」+ 关键词匹配，终点是「参考文献」标题。简写版没有讨论小节，
统计出的字数自然更小，不需要特判。
"""
from __future__ import annotations

ABSTRACT_LIMIT = 100
DISCUSSION_LIMIT = 1000

# (cfg 键, 封面项中文名)。group 与 group_no 合成「分组与组内编号」一项。
COVER_ITEMS = (
    ('student_name', '姓名'),
    ('student_id', '学号'),
    ('date', '实验日期'),
    ('room_temp', '室温'),
    ('pressure', '大气压'),
)


def count_chars(text):
    return len(''.join(str(text).split()))


def cover_missing(cfg):
    """返回封面缺失项的中文名列表（空 = 齐）。"""
    cfg = cfg or {}
    missing = []
    for key, label in COVER_ITEMS:
        val = cfg.get(key)
        if val in (None, '') or not str(val).strip():
            missing.append(label)
    group = '%s %s' % (cfg.get('group') or '', cfg.get('group_no') or '')
    if not group.strip():
        missing.append('分组与组内编号')
    return missing


def cover_guard_message(cfg):
    missing = cover_missing(cfg)
    if not missing:
        return None
    return ('封面七项缺：%s。绪论课第 41 页规定缺一不得分，'
            '请先在「报告信息」里补齐再导出。' % '、'.join(missing))


def abstract_chars(path):
    """摘要正文（去标签）字数；找不到摘要返回 None。"""
    import docx as _docx

    doc = _docx.Document(path)
    for p in doc.element.body:
        if not p.tag.endswith('}p'):
            continue
        t = ''.join(n.text or '' for n in p.iter()
                    if n.tag.endswith('}t')).strip()
        if t.startswith('摘要'):
            return count_chars(t[len('摘要'):].strip())
    return None


def audit_docx(path):
    """读回生成的 docx，检查摘要/讨论结论字数。返回告警文本列表。

    摘要超限的**拦截**由各工具 build_report 单独 raise（绪论课 10 分项，
    硬伤不留活口）；这里只负责统计与建议性告警（讨论超限课程口径是
    「超限且无实质内容扣 5–10 分」，简写版天然豁免，不能一刀切）。
    """
    import docx as _docx

    doc = _docx.Document(path)
    warnings = []

    def _para_text(el):
        # w:t 与 m:t（OMML 公式）都算：p.text 不含公式文字，会低估字数
        return ''.join(n.text or '' for n in el.iter()
                       if n.tag.endswith('}t')).strip()

    abstract = None
    for p in doc.element.body:
        if not p.tag.endswith('}p'):
            continue
        t = _para_text(p)
        if t.startswith('摘要'):
            abstract = t[len('摘要'):].strip()
            break
    if abstract is None:
        warnings.append('未找到「摘要」段落，请核对报告结构。')
    else:
        n = count_chars(abstract)
        if n > ABSTRACT_LIMIT:
            warnings.append('摘要 %d 字，超过课程上限 %d 字（绪论课第 30 页，'
                            '10 分项），请精简后重新导出。' % (n, ABSTRACT_LIMIT))

    body = list(doc.element.body)
    start = end = None
    for i, el in enumerate(body):
        if el.tag.endswith('}p'):
            t = _para_text(el)
            if start is None and t.startswith('4 ') and (
                    '讨论' in t or '结论' in t):
                start = i
            elif start is not None and t.startswith('参考文献'):
                end = i
                break
    if start is None:
        warnings.append('未找到「4 讨论和结论」章节，请核对报告结构。')
    else:
        total = 0
        for el in body[start + 1:end if end is not None else len(body)]:
            if el.tag.endswith('}p'):
                total += count_chars(_para_text(el))
        if total > DISCUSSION_LIMIT:
            warnings.append('讨论和结论正文约 %d 字，超过课程上限 %d 字'
                            '（绪论课第 30 页，超限扣 5–10 分），'
                            '可改用简写版或压缩误差分析段落。'
                            % (total, DISCUSSION_LIMIT))
    return warnings
