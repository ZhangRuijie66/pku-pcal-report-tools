# -*- coding: utf-8 -*-
# canonical 版本：由 _core/sync_core.py 同步到各实验工具的 pcal/docxkit.py。
"""把一次 Analysis 的结果写成与“物理化学实验报告”模板同款的 .docx。"""
from __future__ import annotations

import os
import re

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from . import omml

FONT_HEI = '黑体'
FONT_SONG = '宋体'
FONT_FANG = '仿宋'
FONT_LATIN = 'Times New Roman'
EMU_PER_CM = 360000

# 各级标题的字体（跟课程 2026 模板一致，都是五号）：
#   一级 黑体加粗 / 二级 Arial+宋体加粗 / 三级 Arial+仿宋不加粗
HEAD_FONTS = {
    1: {'cjk': FONT_HEI, 'latin': FONT_HEI, 'bold': True},
    2: {'cjk': FONT_SONG, 'latin': 'Arial', 'bold': True},
    3: {'cjk': FONT_FANG, 'latin': 'Arial', 'bold': False},
}

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
M_NS = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'


# ---------------------------------------------------------------- 基础排版
def style_run(run, size=10.5, bold=False, cjk=FONT_SONG, latin=FONT_LATIN,
              italic=False, color=None, sub=False, sup=False):
    run.font.name = latin
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    if sub:
        run.font.subscript = True
    if sup:
        run.font.superscript = True
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    rpr = run._element.get_or_add_rPr()
    rf = rpr.find(qn('w:rFonts'))
    if rf is None:
        rf = parse_xml('<w:rFonts %s/>' % W_NS)
        rpr.insert(0, rf)
    rf.set(qn('w:ascii'), latin)
    rf.set(qn('w:hAnsi'), latin)
    rf.set(qn('w:eastAsia'), cjk)
    rf.set(qn('w:cs'), latin)
    if cjk == FONT_HEI:
        rf.set(qn('w:hint'), 'eastAsia')


# w:pPr 子元素的 schema 顺序（ECMA-376 CT_PPr）。用 insert_element_before
# 按这个表插入，元素才会落在合法位置——直接 insert(0, …) / append 会把
# pStyle、ind、jc 排错位。Word 容错强能正常渲染，但 LibreOffice 等渲染器
# 会忽略顺序错误的属性（ind 在 jc 之后时首行缩进会丢）。
_PPR_SEQ = (
    'w:pStyle', 'w:keepNext', 'w:keepLines', 'w:pageBreakBefore', 'w:framePr',
    'w:widowControl', 'w:numPr', 'w:suppressLineNumbers', 'w:pBdr', 'w:shd',
    'w:tabs', 'w:suppressAutoHyphens', 'w:kinsoku', 'w:wordWrap',
    'w:overflowPunct', 'w:topLinePunct', 'w:autoSpaceDE', 'w:autoSpaceDN',
    'w:bidi', 'w:adjustRightInd', 'w:snapToGrid', 'w:spacing', 'w:ind',
    'w:contextualSpacing', 'w:mirrorIndents', 'w:suppressOverlap', 'w:jc',
    'w:textDirection', 'w:textAlignment', 'w:textboxTightWrap',
    'w:outlineLvl', 'w:divId', 'w:cnfStyle', 'w:rPr', 'w:sectPr', 'w:pPrChange')

_PPR_TAG_INDEX = {qn(name): i for i, name in enumerate(_PPR_SEQ)}


def _ppr_insert(ppr, elem):
    """按 CT_PPr 的 schema 顺序把 elem 插进 ppr（重复的同类元素先删掉）。"""
    tag = elem.tag
    old = ppr.find(tag)
    if old is not None:
        ppr.remove(old)
    idx = _PPR_TAG_INDEX.get(tag)
    if idx is None:
        ppr.append(elem)
        return elem
    ppr.insert_element_before(elem, *_PPR_SEQ[idx + 1:])
    return elem


# w:tblPr 子元素的 schema 顺序（ECMA-376 CT_TblPr）。和 pPr 同一个坑：
# 原来 _set_cell_margins 直接 tblpr.append(tblCellMar)，于是它排在 tblLook
# 之后——Word 容错、看不出来，严格渲染器会忽略 tblCellMar，单元格边距退回
# 默认值，本来"刚好不换行"的表头就被挤成两行。（§24.5 只修了 pPr，tblPr 漏了。）
_TBLPR_SEQ = (
    'w:tblStyle', 'w:tblpPr', 'w:tblOverlap', 'w:bidiVisual',
    'w:tblStyleRowBandSize', 'w:tblStyleColBandSize', 'w:tblW', 'w:jc',
    'w:tblCellSpacing', 'w:tblInd', 'w:tblBorders', 'w:shd', 'w:tblLayout',
    'w:tblCellMar', 'w:tblLook', 'w:tblCaption', 'w:tblDescription',
    'w:tblPrChange')

_TBLPR_TAG_INDEX = {qn(name): i for i, name in enumerate(_TBLPR_SEQ)}


def _tblpr_insert(tblpr, elem):
    """按 CT_TblPr 的 schema 顺序把 elem 插进 tblpr（重复的同类元素先删掉）。"""
    tag = elem.tag
    old = tblpr.find(tag)
    if old is not None:
        tblpr.remove(old)
    idx = _TBLPR_TAG_INDEX.get(tag)
    if idx is None:
        tblpr.append(elem)
        return elem
    tblpr.insert_element_before(elem, *_TBLPR_SEQ[idx + 1:])
    return elem


def _clean_cell_paragraph(cell):
    """取单元格唯一的段落，并清掉里面的旧 run。

    ⚠ 不要用 ``cell.text = ''`` 清空：python-docx 的 setter 会 ``add_run('')``，
    于是每个单元格段落里都留下一个 ``<w:r/>`` 空 run（一张 9 列的表就是几十个）。
    它不打印、不影响排版，但属于无意义噪音，排查「表格里有奇怪的线」时最先被怀疑。
    """
    for extra in cell.paragraphs[1:]:
        extra._element.getparent().remove(extra._element)
    p = cell.paragraphs[0]
    for r in list(p._element.findall(qn('w:r'))):
        p._element.remove(r)
    return p


def _para_fmt(p, indent_chars=2.0, space_before=0, space_after=0,
              line_spacing=1.0, align=None, left_chars=0.0,
              page_break_before=False):
    """默认单倍行距、首行缩进 2 字符——跟课程模板的正文一致。"""
    pf = p.paragraph_format
    pf.space_before = Pt(space_before)
    pf.space_after = Pt(space_after)
    pf.line_spacing = line_spacing
    if align is not None:
        p.alignment = align
    ppr = p._element.get_or_add_pPr()
    if page_break_before:
        # 段前分页：w:pageBreakBefore 按 schema 排在 keepNext 之后、spacing 之前
        _ppr_insert(ppr, parse_xml('<w:pageBreakBefore %s/>' % W_NS))
    ind = parse_xml('<w:ind %s/>' % W_NS)
    if indent_chars:
        # 1 个五号汉字 = 10.5 pt = 210 twips，所以 N 字符 = N × 210。
        # firstLineChars 是相对字符数的属性，Word 优先用它；firstLine 是
        # 绝对 twips 的兜底，给不认 firstLineChars 的渲染器用——两个值必须
        # 指向同一个缩进量，否则在 LibreOffice/在线预览里会缩成一半。
        ind.set(qn('w:firstLineChars'), str(int(indent_chars * 100)))
        ind.set(qn('w:firstLine'), str(int(indent_chars * 210)))
    if left_chars:
        ind.set(qn('w:leftChars'), str(int(left_chars * 100)))
        ind.set(qn('w:left'), str(int(left_chars * 210)))
    if indent_chars or left_chars:
        _ppr_insert(ppr, ind)


# ---------------------------------------------------------------- 富文本
_RICH_RE = re.compile(r'([_^])\{([^{}]*)\}')

# Unicode 上下标字符 -> 普通字符。正文里 "J·g⁻¹"、"10⁻³"、"C₁₂H₂₂O₁₁" 这种写法
# 原来是一个固定的 Unicode 字形，字号不可控、和真正的上下标也不一致；
# 统一改写成 '^{-1}' / '_{12}' 标记，交给下面的真上下标逻辑（字号跟随正文五号）。
_UNI_SUP = {'⁰': '0', '¹': '1', '²': '2', '³': '3', '⁴': '4', '⁵': '5',
            '⁶': '6', '⁷': '7', '⁸': '8', '⁹': '9', '⁻': '-', '⁺': '+'}
_UNI_SUB = {'₀': '0', '₁': '1', '₂': '2', '₃': '3', '₄': '4', '₅': '5',
            '₆': '6', '₇': '7', '₈': '8', '₉': '9', '₋': '-', '₊': '+'}

# 符号位上的连字符（负号/减号）：前面不是字母数字或右括号，后面紧跟数字
_MINUS_RE = re.compile(r'(?<![\w)])-(?=\d)')


def _minus_signs(text):
    """
    把"负号/减号"的 ASCII 连字符换成真减号 U+2212。

    只改真正的符号位：前面不是字母数字或右括号、后面紧跟数字。
    这样 '−26424'、'^{-1}'、'10^{-3}' 会换，而 'm_{Ni-1}'、'5-75'、'GPL-3.0' 不会。
    """
    return _MINUS_RE.sub('\u2212', text)


def _scripts_to_markers(text):
    """把 Unicode 上下标改写成 ^{..} / _{..} 标记。"""
    if not any((ch in _UNI_SUP) or (ch in _UNI_SUB) for ch in text):
        return text
    out = []
    i, n = 0, len(text)
    while i < n:
        if text[i] in _UNI_SUP:
            table, mark = _UNI_SUP, '^'
        elif text[i] in _UNI_SUB:
            table, mark = _UNI_SUB, '_'
        else:
            out.append(text[i])
            i += 1
            continue
        buf = []
        while i < n and text[i] in table:
            buf.append(table[text[i]])
            i += 1
        out.append('%s{%s}' % (mark, ''.join(buf)))
    return ''.join(out)


# 正斜体判定（普通文本里的"变量 run"）：
#   · 拉丁字母、小写希腊字母 = 变量 → 斜体
#   · 大写希腊字母（Δ、Σ…）、数字、运算符、空格 = 正体
# 所以 'Δ T' 要写成两个 run：正体的 Δ + 斜体的 T。
#
# ⚠ 但「大写希腊字母一律正体」这条只对**算子**成立：Δ（增量）、Σ（求和）、
# Π（连乘）、∫ 之类。有些大写希腊字母本身是**量符号**，按 §3.2 必须斜体，
# 典型的就是摩尔电导率 Λ（电导率报告表 1/表 7 的表头 Λ_{m}）。早先这里把
# 大写字母一律判正体，于是 Λ 正体、而它的下标 m 反而斜体，两处都反了
# （审计 B P1-4）。这份白名单就是「大写里当量符号、要斜体」的那几个。
_GREEK_LOWER = set('αβγδεζηθικλμνξοπρστυφχψω')
_GREEK_UPPER = set('ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ')
_GREEK_UPPER_QUANTITY = set('ΛΓΩΦ')      # 量符号：Λ_m 摩尔电导率、Γ_∞ 表面过剩、
                                         # Ω 旋光度、Φ 逸度系数 → 斜体
# 「不是量符号」的大写希腊字母 = 算子 + 其余：一律正体
_GREEK_UPPER_UPRIGHT = _GREEK_UPPER - _GREEK_UPPER_QUANTITY


def _is_var_char(ch):
    """斜体变量字符：拉丁字母 + 小写希腊字母 + 作量符号的大写希腊字母（Λ…）。"""
    return (('a' <= ch <= 'z') or ('A' <= ch <= 'Z')
            or (ch in _GREEK_LOWER) or (ch in _GREEK_UPPER_QUANTITY))


# 函数名与单位要正体：`_is_var_char` 会把 ln、lg 当成变量排成斜体。
# 斜体片段里出现这些**整词**时单独拎出来排正体（按最长优先匹配）。
UPRIGHT_WORDS = ('arcsinh', 'arccosh', 'arctan', 'arcsin', 'arccos',
                 'sinh', 'cosh', 'tanh', 'log', 'exp', 'sin', 'cos', 'tan',
                 'max', 'min', 'ln', 'lg')
_UPRIGHT_WORD_RE = re.compile(
    r'(?<![A-Za-z])(?:%s)(?![A-Za-z])'
    % '|'.join(sorted(UPRIGHT_WORDS, key=len, reverse=True)))


def _split_runs_by_italic(text):
    """把一段变量文本按正/斜体切成 [(子串, italic), …]。

    与单纯的「字母=斜体」不同，这里先把函数名（ln、lg、exp…）单独切出来
    排正体——否则 `('t', 'ln(α−α_{∞})', ITALIC)` 会印成斜体的 *ln*，
    而函数名按规范是正体。
    """
    if not text:
        return []
    out = []
    pos = 0
    for m in _UPRIGHT_WORD_RE.finditer(text):
        if m.start() > pos:
            out.extend(_split_by_var_char(text[pos:m.start()]))
        if out and out[-1][1] is False:
            out[-1][0] += m.group(0)
        else:
            out.append([m.group(0), False])
        pos = m.end()
    if pos < len(text):
        out.extend(_split_by_var_char(text[pos:]))
    return out


def _split_by_var_char(text):
    """按「变量字符 → 斜体」逐字符切分（不含函数名判定）。"""
    out = []
    for ch in text:
        it = _is_var_char(ch)
        if out and out[-1][1] is it:
            out[-1][0] += ch
        else:
            out.append([ch, it])
    return out


def _split_header_symbol(text):
    """表头/单元格里的「量符号」串 → [(片段, 是否斜体), …]。

    只处理**化学式部分要正体**这一件事：``c(H⁺)`` → 斜体 ``c`` + 正体 ``(H⁺)``；
    ``c_{suc}``（纯量符号）整块斜体；``6M``（编号）正体。

    判据与 `_split_caption_runs` 一致，但用途不同：题注是整段文字，这里是
    一个短的量符号串。分开写避免互相牵制——题注还要判 Voigt/μmol 这类词。
    """
    if not text:
        return []
    # 整串是「编号」：6M、3M、A3、B2 —— 正体（组别/样品标签，不是量符号）
    if re.fullmatch(r'\d+[A-Z]?|[A-Z]\d+', text.strip()):
        return [(text, False)]
    out = []
    buf = []
    italic_run = True            # 量符号部分默认斜体（调用方只在斜杠前调用）

    def flush():
        if buf:
            out.append((''.join(buf), italic_run))
            del buf[:]

    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        # 化学式括号 (H⁺)、(KNO₃)：整块正体
        if ch in '(（':
            close = ')' if ch == '(' else '）'
            j = text.find(close, i)
            if j > i:
                flush()
                out.append((text[i:j + 1], False))
                italic_run = True
                i = j + 1
                continue
        # 独立元素符号紧跟电荷/下标：H^{+} 这种在量符号串里少见，先按原样
        buf.append(ch)
        i += 1
    flush()
    # 合并相邻同斜体片段
    merged = []
    for seg, it in out:
        if merged and merged[-1][1] is it:
            merged[-1] = (merged[-1][0] + seg, it)
        else:
            merged.append((seg, it))
    return merged


#: 化学元素符号（供题注/下标判断「单字母+数字下标」是不是化学物种）。
#: 只收常出现在本套报告里的元素，够用即可——判断标准是「这个字母能不能
#: 当元素符号」，N/O/H/C/S 都在其中，而 k/R/c/t/n 不在，所以 k_{1} 不会被
#: 误判成化学式。
_ELEMENTS = frozenset('''H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca
Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd
Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf
Ta W Re Os Ir Pt Au Hg Tl Pb Bi'''.split())


def _split_caption_runs(text, next_body=None):
    """图题/表题里只把**量符号**排斜体，普通单词与编号保持正体：
        'A3'      → 正体 A3（分子编号）
        'Voigt'   → 正体（人名）
        'μmol'    → 正体（单位，μ 是词头）
        'L−1'     → 正体 L（单位升）
        'A–c'     → 斜体 A、正体 –、斜体 c
        'A 类'    → 正体 A（类别标签）

    next_body：紧随其后的上下标内容（题注切分时的「下标预览」）——
    单字母 + 纯数字下标（N_{2}、O_{2}）是化学物种，字母正体；
    单字母 + 字母下标（Q_{s}）才是变量，斜体。
    """
    out = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ('a' <= ch <= 'z') or ('A' <= ch <= 'Z'):
            j = i
            while j < n and (('a' <= text[j] <= 'z') or ('A' <= text[j] <= 'Z')):
                j += 1
            word, nxt = text[i:j], (text[j] if j < n else '')
            if len(word) > 1:
                it = False                      # Voigt、mol、nm…
            else:
                it = True
                # 「1M、2M、6M」这类组别编号：字母前面紧贴数字 → 正体。
                # 题注里「表2 1M、2M、3M 盐酸下…」的 M 一度被排成斜体
                # （用户 2026-11-10 抓到），因为只判了「字母后跟数字」。
                prev = text[i - 1] if i > 0 else ''
                if prev.isdigit():
                    it = False
                elif nxt.isdigit():             # A3、B2：编号正体
                    it = False
                elif word == 'L' and nxt in '·−':   # L·mol⁻¹ / L−1：单位升
                    it = False
                elif nxt == ' ' and text[j + 1:j + 2] == '类':   # A 类
                    it = False
                elif next_body is not None and nxt in ('_', '^', ''):
                    body = next_body.strip()
                    # 「单字母 + 纯数字下标」是化学物种（N₂、O₂）→ 正体；
                    # 但前提是这个字母**确实是化学元素**。k_{1}、R^{2}、c_{0}
                    # 的底数是量符号（k、R、c 都不是元素符号）→ 保持斜体。
                    #
                    # ⚠ 判据不能要求「字母在文本末尾」（j >= n）：题注常写成
                    # `N_{2} 的吸收峰`，字母后面紧跟 `_`，末尾是"的吸收峰"。
                    # 那样 N₂ 的 N 会被排成斜体（2026-11-10 用户报的那一类）。
                    if (not body or not any(c.isalpha() for c in body)) \
                            and word in _ELEMENTS:
                        it = False              # N_{2}：化学式下标纯数字
            out.append([word, it])
            i = j
            continue
        if ch in _GREEK_LOWER:
            prev_letter = i > 0 and text[i - 1].isascii() and text[i - 1].isalpha()
            nxt_letter = i + 1 < n and text[i + 1].isascii() and text[i + 1].isalpha()
            it = not (ch == 'μ' and nxt_letter and not prev_letter)  # μmol/μm 正体
            out.append([ch, it])
            i += 1
            continue
        if ch in _GREEK_UPPER_QUANTITY:      # Λ_{m}、Γ_{∞}：量符号，斜体
            out.append([ch, True])
            i += 1
            continue
        out.append([ch, False])
        i += 1
    # 合并相邻同样式的片段
    merged = []
    for chunk, it in out:
        if merged and merged[-1][1] is it:
            merged[-1][0] += chunk
        else:
            merged.append([chunk, it])
    return merged


_SUB_CHUNK_RE = re.compile(r'[A-Za-z]+|\d+|[^A-Za-z\d]+')


#: 作**说明性**下标时用正体的单字母（元素/物种）。
#: 只收语义明确的：H（氢离子）、C/N/O/S（原子/物种）。其余单字母下标
#: （V、p、l、r、m、n…）仍是变量，保持斜体。
_UPRIGHT_SUB_SINGLE = frozenset('HCNOS')


def _sub_chunks(body):
    """
    下标的逐块正斜体：多字母（元素符号、sam/cot/tot 这类缩写）与数字、
    连字符一律正体；单字母是变量本身，斜体。
    'V-Ni' → 斜体的 V + 正体的 '-' + 正体的 Ni

    ⚠ 例外 1：整个下标是**编号**时整块正体。`t_{1M}`、`α_{3M}` 里的 1M/3M 是
    组别标签（不是变量），逐个字符判会把尾字母 M 排成斜体——表 2/表 3 的
    列头就印出斜体 M（用户 2026-11-10 抓到）。
    ⚠ 例外 2：说明性单字母下标。`k_{H}` 的 H 表示「氢离子」（不是变量 H），
    `c_{H}` 同理——这些是化学元素/物种，按规范正体。
    """
    if re.fullmatch(r'\d+[A-Za-z]{0,2}', (body or '').strip()):
        return [(body, True)]
    if (body or '').strip() in _UPRIGHT_SUB_SINGLE:
        return [(body, True)]
    out = []
    for m in _SUB_CHUNK_RE.finditer(body):
        s = m.group(0)
        # 重复索引 i/j（h_{ii}、ε_{ij}）是变量本身，保持斜体（与 omml 一致）
        if s.isalpha() and (len(s) == 1 or all(c in 'ij' for c in s)):
            # 单个汉字下标（C'_{空}、C'_{样}、ε_{环}、C_{分}）是说明性标记，
            # 不是变量；Python 里汉字 .isalpha() 也是 True，不能按单字母变量处理
            up = any('\u3400' <= c <= '\u9fff' for c in s)
        else:
            up = (not s.isalpha()) or len(s) > 1
        out.append((s, up))
    return out


def _emit_text(p, text, opts):
    """按 opts 写一段文本；斜体 run 里的大写希腊字母 / 数字 / 符号自动改正体。"""
    if not text:
        return
    if (opts or {}).get('caption_italic'):
        for chunk, italic in _split_caption_runs(text):
            o = {k: v for k, v in opts.items() if k != 'caption_italic'}
            o['italic'] = italic
            style_run(p.add_run(chunk), **o)
        return
    if not (opts or {}).get('italic'):
        style_run(p.add_run(text), **(opts or {}))
        return
    for chunk, italic in _split_runs_by_italic(text):
        o = dict(opts)
        o['italic'] = italic
        style_run(p.add_run(chunk), **o)


def _write_script(p, body, opts, sup):
    """
    上下标逐块写：说明性文字（sam、Ni…）与数字、符号一律正体，
    单字母变量（V、p、n…）在变量 run 里保持斜体。
    所以 Q_{V-Ni} → 斜体 V + 正体 -Ni；R^{2} → 斜体 R + 正体上标 2。

    ⚠ 底数正体不代表上下标也正体：`c(H^{+})^{n}` 里 `(H^{+})` 是化学式
    （正体），但指数 `n` 是**变量**（反应级数），必须斜体。
    以前只在 `opts['italic']` 为真时才按块判正斜，底数为正体时整块正体，
    上标 n 就印成了正体（用户 2026-11-10 抓到）。
    """
    for chunk, upright in _sub_chunks(body):
        o = {k: v for k, v in opts.items() if k != 'caption_italic'}
        # 按块决定：说明性/数字 → 正体；单字母变量 → 斜体。
        # 与底数本身是否斜体无关。
        o['italic'] = not upright
        r = p.add_run(chunk)
        if sup:
            r.font.superscript = True
        else:
            r.font.subscript = True
        style_run(r, **o)


def _rich_tokens(text):
    r"""把含 _{..} / ^{..} 标记的文本切成 [(kind, body), …]，kind: t/sub/sup。

    ⚠️ 花括号要**配对扫描**，不能用单层正则 `([_^])\{([^{}]*)\}`：
    那样 `σ_{P₂^{∞}}` 会被切坏——`_{P₂^{∞}` 里的内层 `^{∞}` 先被外层匹配吃掉，
    结果是文本 `σ_{P₂` + 上标 `∞` + 游离的 `}`，报告里直接印出字面 `_{` 和 `}`。
    （偶极矩报告 2026-11-07 审计时被这一条印错 3 句。）

    嵌套时内层标记降级处理：Word 的 run 只有一档 vertAlign，没法在"下标里再套上标"。
    所以 `_{P₂^{∞}}` → 下标 `P₂` + 上标 `∞`（视觉上与原意一致，且不会漏出标记符）。
    """
    out = []
    buf = []
    i, n = 0, len(text)

    def flush_text():
        if buf:
            out.append(('t', ''.join(buf)))
            del buf[:]

    while i < n:
        ch = text[i]
        # 只有 `_` / `^` 紧跟 `{` 才算标记起点
        if ch in '_^' and i + 1 < n and text[i + 1] == '{':
            depth, j = 0, i + 1
            while j < n:
                if text[j] == '{':
                    depth += 1
                elif text[j] == '}':
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if depth != 0:                 # 花括号没闭合：当普通文本，别吞掉
                buf.append(ch)
                i += 1
                continue
            body = text[i + 2:j]
            flush_text()
            out.append(('sub' if ch == '_' else 'sup', body))
            i = j + 1
            continue
        buf.append(ch)
        i += 1
    flush_text()
    return out


def _render_nested_markers(p, body, opts, sub_scale=1.0, sup=False):
    """写上下标内容；内容里若还嵌套 `^{..}` / `_{..}`，把内层降级成相邻的
    上标/下标 run（Word 只有一档 vertAlign，不能再套）。"""
    inner = _rich_tokens(body)
    if all(k == 't' for k, _ in inner):
        sub = dict(opts)
        if sub_scale != 1.0:
            sub['size'] = round(sub.get('size', 10.5) * sub_scale, 1)
        _write_script(p, body, sub, sup=sup)
        return
    for kind, chunk in inner:
        if kind == 't':
            if not chunk:
                continue
            sub = dict(opts)
            if sub_scale != 1.0:
                sub['size'] = round(sub.get('size', 10.5) * sub_scale, 1)
            _write_script(p, chunk, sub, sup=sup)
        else:
            _render_nested_markers(
                p, chunk, opts, sub_scale=sub_scale, sup=(kind == 'sup'))


def add_rich_text(p, text, base_opts=None, sub_scale=1.0, caption=False):
    """
    把 'm_{Ni-1}/g'、'10^{-5}' 这类写法写成真正的 Word 下标 / 上标。

    用于表格表头、正文里的化学式等场合——这些地方只是记录物理量的名字，
    不应该（也不需要）用公式对象。

    sub_scale=1.0：上下标的字号属性与正文同为五号（10.5 pt）。Word 显示上下标
    时本来就会自己缩小并升降，这里再乘一次系数会让它们小得看不清。
    """
    opts = dict(base_opts or {})
    text = _minus_signs(_scripts_to_markers(str(text)))
    if caption:
        # 题注：正斜体切分要看得到下标内容（N_{2} 是化学式 → 正体，Q_{s} 是变量 → 斜体）
        toks = _rich_tokens(text)
        for idx, (kind, body) in enumerate(toks):
            if kind != 't':
                sub = dict(opts)
                # 交给 _write_script 按块判定：单字母变量 / 重复索引 i/j 斜体，
                # 数字、单位、说明性缩写（sam、Ni）正体。不能在这里一律置 False，
                # 否则 Q_{s} 的 s 会被排成正体（题注规范要求斜体）。
                sub['italic'] = True
                # 嵌套标记（σ_{P₂^{∞}}）要交给递归渲染：直接 _write_script 会把
                # 内层 '^{∞}' 当普通字符印出来，题注里就漏出字面 _{ 和 }。
                _render_nested_markers(p, body, sub, sub_scale=sub_scale,
                                       sup=(kind == 'sup'))
                continue
            nxt = None
            if idx + 1 < len(toks) and toks[idx + 1][0] != 't':
                nxt = toks[idx + 1][1]
            for chunk, italic in _split_caption_runs(body, next_body=nxt):
                o = dict(opts)
                o['italic'] = italic
                style_run(p.add_run(chunk), **o)
        return
    for kind, body in _rich_tokens(text):
        if kind == 't':
            if body:
                _emit_text(p, body, opts)
            continue
        _render_nested_markers(p, body, opts, sub_scale=sub_scale,
                               sup=(kind == 'sup'))


def _add_text(p, text, opts=None):
    """写一段正文：含 _{..} / ^{..} 时用真上下标，否则走单个 run（快）。"""
    text = _minus_signs(_scripts_to_markers('' if text is None else str(text)))
    if _RICH_RE.search(text):
        add_rich_text(p, text, opts)
    else:
        _emit_text(p, text, opts or {})


class ReportBuilder:
    def __init__(self, template_path, cover_tail_blanks=1):
        self.doc = docx.Document(template_path)
        self.template_dir = os.path.dirname(os.path.abspath(template_path))
        self._head_styles = {}
        if cover_tail_blanks is not None:
            self._trim_cover_blanks(cover_tail_blanks)

    # ------------------------------------------------------------ 样式
    def _heading_style(self, level):
        """
        取模板里的「标题 1/2/3」样式。用样式（而不是直接排版）是课程要求的：
        导出 PDF 时才会带上书签目录。模板里这几个样式的 styleId 是 1/2/3。

        模板只有三级标题；四级（4.3.1 这种）沿用「标题 3」的样式，
        字体由 HEAD_FONTS.get(level, HEAD_FONTS[3]) 兜底，
        这样报告里可以出现 4.3.1，而 PDF 书签最多到三级。
        """
        if level in self._head_styles:
            return self._head_styles[level]
        names = {1: ('heading 1', '标题 1'), 2: ('heading 2', '标题 2'),
                 3: ('heading 3', '标题 3')}.get(level, ('heading 3', '标题 3'))
        want_id = str(min(level, 3))
        found = None
        for st in self.doc.styles:
            try:
                nm = (st.name or '').strip().lower()
            except Exception:                                  # noqa: BLE001
                continue
            if nm in names:
                found = st
                break
            if found is None and getattr(st, 'style_id', None) == want_id:
                found = st            # 名称对不上就用 styleId 兜底
        self._head_styles[level] = found
        return found

    def _trim_cover_blanks(self, keep):
        """
        删掉封面信息表之后、正文之前多余的空行，好让「摘要」「关键词」留在第一页。

        模板封面结构：标题 + 题目表 + 空行 + 信息表 + N 行空行。
        从末尾往前数，跳过纯装饰段（带 drawing 的空段），把多余的空行删掉。
        """
        body = self.doc.element.body
        paras = body.findall(qn('w:p'))
        if not paras:
            return
        blanks = []
        for p in reversed(paras):
            has_text = bool(''.join(t.text or '' for t in p.iter(qn('w:t'))).strip())
            if has_text:
                break
            if p.findall('.//' + qn('w:drawing')):
                continue                    # 装饰段留着，不算空行
            blanks.append(p)
        for p in blanks[:max(0, len(blanks) - keep)]:
            body.remove(p)

    # ------------------------------------------------------------ 封面
    @staticmethod
    def _norm_label(text):
        s = (text or '').strip()
        for ch in (' ', '\u3000', ':', '：', '\t'):
            s = s.replace(ch, '')
        return s

    def set_cover(self, mapping, title_size=26.0):
        """
        按“字段名 -> 值”更新封面表格（只覆盖右侧单元格）。返回命中的字段。

        字号跟课程模板的段落标记一致：题目默认 26 pt 黑体；其余字段 14 pt 黑体加粗。
        题目过长（例如本实验的 25 字题目）时用 title_size 调小，否则会撑破单元格。
        """
        matched = []
        for table in self.doc.tables:
            for row in table.rows:
                cells = row.cells
                if len(cells) < 2:
                    continue
                label = self._norm_label(cells[0].text)
                for key, value in mapping.items():
                    if label == self._norm_label(key) and value not in (None, ''):
                        cell = cells[1]
                        for p in cell.paragraphs[1:]:
                            p._element.getparent().remove(p._element)
                        p = cell.paragraphs[0]
                        for r in list(p.runs):
                            r._element.getparent().remove(r._element)
                        big = label in ('题目', '实验题目', '题目名称')
                        size = float(title_size) if big else 14.0
                        r = p.add_run(str(value))
                        style_run(r, size=size,
                                  cjk=FONT_HEI, latin=FONT_HEI,
                                  bold=not big)
                        if big:
                            # 长题目要能折行：单倍行距，并把单元格加高、垂直居中
                            p.paragraph_format.line_spacing = 1.0
                            p.paragraph_format.space_before = 0
                            p.paragraph_format.space_after = 0
                            trpr = row._tr.get_or_add_trPr()
                            trh = trpr.find(qn('w:trHeight'))
                            if trh is not None:
                                trh.set(qn('w:val'), '1100')
                                trh.set(qn('w:hRule'), 'atLeast')
                            tcpr = cell._tc.get_or_add_tcPr()
                            va = tcpr.find(qn('w:vAlign'))
                            if va is not None:
                                va.set(qn('w:val'), 'center')
                        # 段落标记也带上同样格式，模板里单元格是空的，靠这个定字号
                        ppr = p._element.get_or_add_pPr()
                        rpr = ppr.find(qn('w:rPr'))
                        if rpr is not None:
                            ppr.remove(rpr)
                        ppr.append(parse_xml(
                            '<w:rPr %s><w:rFonts w:ascii="%s" w:eastAsia="%s" '
                            'w:hAnsi="%s"%s/><w:sz w:val="%d"/><w:szCs w:val="%d"/>'
                            '%s</w:rPr>'
                            % (W_NS, FONT_HEI, FONT_HEI, FONT_HEI,
                               ' w:hint="eastAsia"',
                               int(size * 2), int(size * 2),
                               '' if big else '<w:b/>')))
                        matched.append(key)
        return matched

    def add_cover_row(self, label, value, after=None, size=14.0):
        """在封面信息表里插入一行「标签 / 值」（模板本身没有这一行时用）。

        模板封面是 姓名/学号/组别/实验日期/室温/大气压强 六行；某些实验需要
        额外字段（如紫外光谱是两人合作，要写合作者）。set_cover 只能填已有行，
        所以这里复制相邻行的格式再插一行，保持字号、加粗、行高与对齐一致。

        after: 插在哪一行的标签之后（默认插在最后一行）。
        返回是否成功。
        """
        table = None
        for t in self.doc.tables:
            labels = [self._norm_label(r.cells[0].text) if len(r.cells) >= 2 else ''
                      for r in t.rows]
            if any(lab in ('姓名', '学号') for lab in labels):
                table = t
                break
        if table is None:
            return False

        anchor = None
        for row in table.rows:
            if len(row.cells) < 2:
                continue
            lab = self._norm_label(row.cells[0].text)
            if after is not None and lab == self._norm_label(after):
                anchor = row
                break
        if anchor is None:
            anchor = table.rows[-1]

        import copy as _copy
        new_tr = _copy.deepcopy(anchor._tr)
        anchor._tr.addnext(new_tr)

        from docx.table import _Row
        row = _Row(new_tr, table)
        left, right = row.cells[0], row.cells[1]
        for cell, text, bold in ((left, label, False), (right, str(value or ''), True)):
            for p in cell.paragraphs[1:]:
                p._element.getparent().remove(p._element)
            p = cell.paragraphs[0]
            for r in list(p.runs):
                r._element.getparent().remove(r._element)
            if text:
                run = p.add_run(text)
                style_run(run, size=size, cjk=FONT_HEI, latin=FONT_HEI, bold=bold)
            ppr = p._element.get_or_add_pPr()
            rpr = ppr.find(qn('w:rPr'))
            if rpr is not None:
                ppr.remove(rpr)
            ppr.append(parse_xml(
                '<w:rPr %s><w:rFonts w:ascii="%s" w:eastAsia="%s" w:hAnsi="%s"'
                ' w:hint="eastAsia"/><w:sz w:val="%d"/><w:szCs w:val="%d"/>%s</w:rPr>'
                % (W_NS, FONT_HEI, FONT_HEI, FONT_HEI,
                   int(size * 2), int(size * 2), '<w:b/>' if bold else '')))
        return True

    def set_header_title(self, title):
        """把页眉里的「实验题目」换成真正的题目（模板页眉是 左 | 中 | 右 的制表位布局）。"""
        for section in self.doc.sections:
            for p in section.header.paragraphs:
                for r in p.runs:
                    if '实验题目' in (r.text or ''):
                        r.text = str(title)
                        return True
        return False

    # ------------------------------------------------------------ 文本
    def heading(self, text, level=1, page_break_before=False):
        """
        text —— 字符串，或与 para() 相同的片段列表。
        标题里可能带引用上标（「2 实验部分^{[1]}」）或量符号
        （「3.2.2 量热计常数 W 的计算」→ W 用 ('t','W',ITALIC)）。

        标题**必须套模板里的「标题 1/2/3」样式**：一来字体字号跟课程模板一致，
        二来导出 PDF 才会带书签目录（课程模板里用红字专门要求过）。
        """
        p = self.doc.add_paragraph()
        st = self._heading_style(level)
        if st is not None:
            p.style = st
        _para_fmt(p, indent_chars=0, line_spacing=1.0,
                  space_before=6, space_after=6,
                  page_break_before=page_break_before)
        # 标题不能孤零零留在页底：跟后面的正文/公式绑在一页
        _ppr = p._element.get_or_add_pPr()
        if _ppr.find(qn('w:keepNext')) is None:
            _ppr_insert(_ppr, parse_xml('<w:keepNext %s/>' % W_NS))
        # 段落标记也要压到五号，否则模板样式里的 22 pt 会把标题行高撑大
        ppr = p._element.get_or_add_pPr()
        old = ppr.find(qn('w:rPr'))
        if old is not None:
            ppr.remove(old)
        ppr.append(parse_xml('<w:rPr %s><w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr>'
                             % W_NS))
        opts = {'size': 10.5}
        opts.update(HEAD_FONTS.get(level, HEAD_FONTS[3]))
        self._write_segments(p, text, opts)
        return p

    def para(self, segments, indent_chars=2.0, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
             line_spacing=1.0, keep_next=False):
        """
        segments —— 字符串，或段落片段列表。片段可以是：
            '普通文本'                     默认正文格式
            ('t', '文本')                  带格式的文本
            ('t', '文本', {'bold': True})  指定格式（cjk/size/latin/bold/italic）
            ('m', latex)                   行内公式
            ('文本', {'bold': True})       等价写法，向后兼容
        """
        p = self.doc.add_paragraph()
        _para_fmt(p, indent_chars=indent_chars, align=align, line_spacing=line_spacing)
        if keep_next:
            ppr = p._element.get_or_add_pPr()
            if ppr.find(qn('w:keepNext')) is None:
                _ppr_insert(ppr, parse_xml('<w:keepNext %s/>' % W_NS))
        self._write_segments(p, segments)
        return p

    def _write_segments(self, p, segments, base_opts=None):
        """把片段列表写进段落；base_opts 是整段的默认格式（标题会用）。"""
        base = dict(base_opts or {})
        if isinstance(segments, str):
            segments = [segments]
        for seg in segments:
            if isinstance(seg, str):
                _add_text(p, seg, base)
                continue
            if isinstance(seg, dict):
                opts = dict(base)
                opts.update({k: v for k, v in seg.items() if k != 'text'})
                _add_text(p, seg.get('text', ''), opts)
                continue
            if not isinstance(seg, (tuple, list)) or not seg:
                _add_text(p, str(seg), base)
                continue
            kind = seg[0]
            if kind == 'm':
                self._add_math(p, seg[1], display=False)
                continue
            if kind == 't':
                extra = seg[2] if len(seg) > 2 and isinstance(seg[2], dict) else {}
                text = seg[1]
            else:
                # 旧式 ('文本', {opts}) / ('文本', {})
                extra = seg[1] if len(seg) > 1 and isinstance(seg[1], dict) else {}
                text = seg[0]
            opts = dict(base)
            opts.update(extra)
            _add_text(p, text, opts)
        return p

    def equation(self, latex):
        """独立成行的居中公式（Word 原生公式）。"""
        p = self.doc.add_paragraph()
        _para_fmt(p, indent_chars=0, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.5)
        self._add_math(p, latex, display=True)
        return p

    def _add_math(self, p, latex, display=False):
        # 公式通道也要做 Unicode 上下标转换：正文里 'χ_m'、'P₂^{∞}' 这类写法
        # 混进 latex 是常事（尤其最后迁移过来的偶极矩/磁化率），不转就会以
        # 固定 Unicode 字形印出来，字号不跟随、和真上下标不一致。
        latex = _scripts_to_markers('' if latex is None else str(latex))
        if display:
            xml = ('<m:oMathPara %s %s><m:oMathParaPr><m:jc m:val="center"/></m:oMathParaPr>'
                   '<m:oMath>%s</m:oMath></m:oMathPara>') % (W_NS, M_NS, omml.to_omml_body(latex))
        else:
            xml = '<m:oMath %s %s>%s</m:oMath>' % (W_NS, M_NS, omml.to_omml_body(latex))
        p._element.append(parse_xml(xml))

    def caption(self, text, keep_next=True):
        """图题 / 表题：居中，「表1」「图2」这几个字加粗（跟课程模板一致）。"""
        p = self.doc.add_paragraph()
        _para_fmt(p, indent_chars=0, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.0,
                  space_before=0, space_after=6)
        # keepNext：题注必须与紧随其后的表格 / 图片留在同一页，
        # 否则表题会孤零零地留在上一页页底。
        if keep_next:
            ppr = p._element.get_or_add_pPr()
            if ppr.find(qn('w:keepNext')) is None:
                _ppr_insert(ppr, parse_xml('<w:keepNext %s/>' % W_NS))
        head = ''
        rest = text or ''
        m = re.match(r'^([表图]\s*\d+)(.*)$', rest)
        if m:
            head, rest = m.group(1), m.group(2)
        if head:
            style_run(p.add_run(head), size=10.5, bold=True)
        # 题注里可能出现量符号（Q_s、A–c…）：真上/下标 + 只把量符号排斜体
        # （A3、Voigt、μmol、L 这类编号/单词/单位保持正体）
        add_rich_text(p, rest, {'size': 10.5}, caption=True)
        return p

    def blank(self, size=10.5):
        p = self.doc.add_paragraph()
        _para_fmt(p, indent_chars=0, line_spacing=1.0)
        r = p.add_run('')
        style_run(r, size=size)
        return p

    # ------------------------------------------------------------ 图片
    def figure(self, image_path, caption=None, width_cm=14.0):
        """插入图片 + 图题。图片不存在时返回 False（不写题注）。

        ⚠ 原来写的是 `if not os.path.exists(image_path): return`，
        传 None 会抛 `TypeError: stat: path should be string...`，
        传不存在的路径则**静默连题注一起丢掉**——报告里的图号从 N 跳到
        N+2，而正文「如图 N 所示」是按顺序加的，文字就指向了下一张图。
        现在统一返回 bool，调用方可以据此决定要不要顺延图号。
        """
        if not image_path or not os.path.exists(image_path):
            return False
        p = self.doc.add_paragraph()
        _para_fmt(p, indent_chars=0, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.0)
        if caption:
            ppr = p._element.get_or_add_pPr()      # 图片与图题不能分家
            if ppr.find(qn('w:keepNext')) is None:
                _ppr_insert(ppr, parse_xml('<w:keepNext %s/>' % W_NS))
        r = p.add_run()
        r.add_picture(image_path, width=Cm(width_cm))
        if caption:
            self.caption(caption, keep_next=False)
        return True

    # ------------------------------------------------------------ 表格
    def table(self, headers, rows, widths_cm=None, font_size=10.5,
              cell_margin_mm=0.9, keep_together=False):
        """表格默认用五号字（10.5 pt）；不自动换行，靠给定列宽排开。"""
        rows = list(rows)
        for i, row in enumerate(rows):
            if len(row) != len(headers):
                raise ValueError(
                    '表格第 %d 行有 %d 列，表头是 %d 列（列数不一致会把整行左移）'
                    % (i + 1, len(row), len(headers)))
        # 列宽数量也必须与表头一致：少了会静默用默认宽度把后几列挤变形，
        # 多了会在下面按 index 取值时抛 IndexError。跟列数校验并列，别只校验一半。
        if widths_cm and len(widths_cm) != len(headers):
            raise ValueError(
                'widths_cm 有 %d 个，表头是 %d 列（数量必须一致）'
                % (len(widths_cm), len(headers)))
        t = self.doc.add_table(rows=1 + len(rows), cols=len(headers))
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        self._three_line(t)
        self._set_cell_margins(t, cell_margin_mm)
        tblpr = t._tbl.tblPr
        layout = tblpr.find(qn('w:tblLayout'))
        if layout is None:
            layout = parse_xml('<w:tblLayout %s w:type="fixed"/>' % W_NS)
            tblpr.append(layout)
        for j, h in enumerate(headers):
            p = _clean_cell_paragraph(t.cell(0, j))
            _para_fmt(p, indent_chars=0, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.0)
            # 表头同样是普通文本（支持 m_{Ni-1} 这类真下标），不用公式对象
            self._write_header(p, h, font_size)
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                p = _clean_cell_paragraph(t.cell(i + 1, j))
                _para_fmt(p, indent_chars=0, align=WD_ALIGN_PARAGRAPH.CENTER, line_spacing=1.0)
                self._write_cell(p, v, font_size)
        if widths_cm:
            for j, w in enumerate(widths_cm):
                for row in t.rows:
                    row.cells[j].width = Cm(w)
        self._row_props(t)
        if keep_together:
            # 小表不要跨页：除最后一行外，每行的段落都加 keepNext
            for row in t.rows[:-1]:
                for cell in row.cells:
                    for p in cell.paragraphs:
                        ppr = p._element.get_or_add_pPr()
                        if ppr.find(qn('w:keepNext')) is None:
                            _ppr_insert(ppr, parse_xml('<w:keepNext %s/>' % W_NS))
        return t

    @staticmethod
    def _three_line(table):
        """三线表（课程模板口径）：顶/底线 1.5 pt（sz=12）、表头下线 0.75 pt
        （sz=6），无竖线、无其余横线。线宽反解自旧报告数据表的
        tblBorders / tcBorders；直接格式化六条边全写，不依赖表格样式。

        ⚠ 无竖线必须写 w:val="nil"，不能写 "none"：Word 打开后再保存（例如
        手动贴预习报告照片）会把与默认等同的 "none" 边删掉，只剩 top/bottom；
        WPS / 微信预览等渲染器对缺省的 left / insideV 会补出竖线（用户看到的
        「表格左侧小竖线」）。"nil" 会被 Word 保留，任何渲染器都按无边框处理。
        """
        _tblpr_insert(table._tbl.tblPr, parse_xml(
            '<w:tblBorders %s>'
            '<w:top w:val="single" w:sz="12" w:space="0" w:color="auto"/>'
            '<w:left w:val="nil"/>'
            '<w:bottom w:val="single" w:sz="12" w:space="0" w:color="auto"/>'
            '<w:right w:val="nil"/>'
            '<w:insideH w:val="nil"/>'
            '<w:insideV w:val="nil"/>'
            '</w:tblBorders>' % W_NS))
        for cell in table.rows[0].cells:
            tcpr = cell._tc.get_or_add_tcPr()
            if tcpr.find(qn('w:tcBorders')) is None:
                tcpr.append(parse_xml(
                    '<w:tcBorders %s>'
                    '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="auto"/>'
                    '</w:tcBorders>' % W_NS))

    @staticmethod
    def _row_props(table):
        """
        表格跨页时的两条规矩：
          · 表头行加 w:tblHeader，续页自动重复表头；
          · 每一行加 w:cantSplit，绝不把一行从中间劈开
            （否则「第3轮」会被断成「第3」/「轮」分处两页）。
        """
        for i, row in enumerate(table.rows):
            trpr = row._tr.get_or_add_trPr()
            tags = ['w:cantSplit'] + (['w:tblHeader'] if i == 0 else [])
            for tag in tags:
                if trpr.find(qn(tag)) is None:
                    trpr.append(parse_xml('<%s %s/>' % (tag, W_NS)))

    @staticmethod
    def _write_header(p, text, font_size):
        """
        表头：'m_{Ni-1}/g' 里量符号是变量（斜体），'/' 之后的单位是正体。
        中文表头（轮次、用途）不受影响。

        ⚠️ 没有单位的表头（如 'n_{0}'，一列纯量符号）也必须按量符号排斜体 ——
        早先只在含 '/' 时才对斜杠前那段做斜体，于是 'n_{0}' 走了 else 分支
        整块正体，表 1 / 表 3 的 n₀ 列头就成了粗正体（用户 2026-09-23 抓到）。
        判据：表头里出现拉丁字母或小写希腊字母 → 是量符号，斜体；纯中文才正体。
        """
        base = {'size': font_size, 'bold': True}
        # 片段列表表头：'ln(p/p^{⊖})' 这类形式按 '/' 切会切错位置，
        # 允许直接给 [(片段, opts), …]；也接受纯字符串列表。
        if isinstance(text, (list, tuple)):
            for seg in text:
                if isinstance(seg, (list, tuple)):
                    seg_text = seg[0] if seg else ''
                    seg_opts = seg[1] if len(seg) > 1 and isinstance(seg[1], dict) else {}
                else:
                    seg_text, seg_opts = seg, {}
                opts = dict(base)
                opts.update(seg_opts or {})
                add_rich_text(p, seg_text, opts)
            return
        text = '' if text is None else str(text)
        # '/' 可能是变量与单位的分隔符，也可能在 _{1/2} 里：
        # 只在花括号外的第一个 '/' 处切（t_{1/2} / s、m_{Ni-1}/g 都正确）。
        cut = None
        depth = 0
        for i, ch in enumerate(text):
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth = max(0, depth - 1)
            elif ch == '/' and depth == 0:
                cut = i
                break
        if cut is not None:
            sym, unit = text[:cut], text[cut:]
            # 量符号部分不能整块斜体：c(H⁺) 里 c 是量符号（斜体）、(H⁺) 是化学式
            # （正体）。整块给 italic 会把 H 也排斜——用户 2026-11-10 抓到的
            # 「有的 H⁺ 的 H 是斜体」就出在这里，也出在正文的整块 ITALIC 片段里。
            # 用化学式识别把 (…)/元素符号切出来单独正体。
            for seg, seg_italic in _split_header_symbol(sym):
                add_rich_text(p, seg, dict(base, italic=seg_italic))
            add_rich_text(p, unit, base)
        elif re.search(r'[A-Za-zα-ω]', text):
            add_rich_text(p, text, dict(base, italic=True))
        else:
            add_rich_text(p, text, base)

    @staticmethod
    def _set_cell_margins(table, mm):
        """收紧单元格内边距，避免因为默认边距把文字挤到换行。"""
        twips = int(round(mm * 56.7))
        tblpr = table._tbl.tblPr
        mar = parse_xml(
            '<w:tblCellMar %s>'
            '<w:top w:w="%d" w:type="dxa"/><w:left w:w="%d" w:type="dxa"/>'
            '<w:bottom w:w="%d" w:type="dxa"/><w:right w:w="%d" w:type="dxa"/>'
            '</w:tblCellMar>' % (W_NS, twips, twips, twips, twips))
        _tblpr_insert(tblpr, mar)

    def _write_cell(self, p, value, font_size):
        if isinstance(value, tuple) and value and value[0] == 'm':
            self._add_math(p, value[1])
            return
        # 片段列表单元格：('α–t' 这类含希腊字母的单元格整体正体是错的，
        # 允许调用方写成 [(片段, opts), …] 逐块指定正/斜体。
        # 与 _write_header 的片段列表同一套写法，避免两处行为不一致。
        #
        # ⚠ 判据必须同时认「列表」和「元组片段」两种写法：
        #   [('t', 'α', {…}), ('t', '–', {})]      ← list of tuples
        #   (('t', 'α', {…}), ('t', '–', {}))      ← tuple of tuples
        #   ['时间 ', ('t', 't', ITALIC)]          ← 纯字符串和片段混着写
        # 但 ('t', 'k_{1}', ITALIC) 这种**单个片段**不能当片段列表，
        # 否则会把 't' 当成文本、把整串印成 "ttt"（2026-11-10 踩过：
        # 表 3「线性化关系」列被印成了 'ttt' / 'tttttt'）。
        #
        # ⚠ 2026-12-09 修：原来只认「**第一个**元素是片段」的列表，
        # `['电流 ', ('t', 'I', ITALIC)]` 这种以裸字符串开头的写法会掉到
        # `str(value)` 通道，把 Python 列表的 repr 原样印进 docx
        # （溶解热表 4 的「来源」列实测印成 "['电流 ', ('t', 'I', …)]"）。
        # 现在统一交给 `_write_segments`——它和 rb.para 是同一套片段判据，
        # 支持 't'/'m'/旧式 (文本, opts)/dict，不会再出现 repr 漏字。
        def _is_seg(x):
            return (isinstance(x, (list, tuple)) and len(x) >= 2
                    and isinstance(x[0], str) and x[0] in ('t', 'm', 'seg'))

        def _is_pair(x):
            return (isinstance(x, (list, tuple)) and len(x) == 2
                    and isinstance(x[0], str) and isinstance(x[1], dict))

        if isinstance(value, str) or value is None:
            _add_text(p, '' if value is None else value, {'size': font_size})
            return
        if isinstance(value, (list, tuple)):
            if len(value) == 2 and value[0] == 'm' and isinstance(value[1], str):
                self._add_math(p, value[1])
                return
            if _is_seg(value) or _is_pair(value):
                self._write_segments(p, [tuple(value)], {'size': font_size})
                return
            if value and all(isinstance(s, str) or _is_seg(s) or _is_pair(s)
                             for s in value):
                self._write_segments(p, list(value), {'size': font_size})
                return
        # 纯文本单元格：支持 m_{Ni-1}/g 这种真下标写法，不再使用公式对象
        _add_text(p, str(value), {'size': font_size})

    # ------------------------------------------------------------ 保存
    def save(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.doc.save(path)
        return path
