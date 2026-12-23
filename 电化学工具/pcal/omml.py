# -*- coding: utf-8 -*-
# canonical 版本：由 _core/sync_core.py 同步到各实验工具的 pcal/omml.py。
"""
极简 LaTeX -> OMML（Office Math Markup Language）转换器。

只覆盖物理化学实验报告所需的数学子集：
    花括号分组、上下标、\\frac、\\sqrt、\\sum、\\int、\\left\\right 定界符、
    希腊字母、常见算子与关系符、\\text{...}、\\mathrm{...}、\\;\\,\\ 间距、\\cdot \\times。

生成的是 Word 原生公式（可在 Word 中双击编辑），而不是图片或纯文本。
"""
from __future__ import annotations

import re
import unicodedata

from xml.sax.saxutils import escape

M = 'http://schemas.openxmlformats.org/officeDocument/2006/math'
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'

# ---------------------------------------------------------------- 符号表
GREEK = {
    r'\alpha': 'α', r'\beta': 'β', r'\gamma': 'γ', r'\delta': 'δ', r'\Delta': 'Δ',
    r'\epsilon': 'ε', r'\varepsilon': 'ε', r'\zeta': 'ζ', r'\eta': 'η', r'\theta': 'θ',
    r'\Gamma': 'Γ', r'\Theta': 'Θ', r'\Xi': 'Ξ', r'\Upsilon': 'Υ',
    r'\iota': 'ι', r'\kappa': 'κ', r'\lambda': 'λ', r'\Lambda': 'Λ',
    r'\mu': 'μ', r'\nu': 'ν', r'\xi': 'ξ', r'\pi': 'π', r'\Pi': 'Π', r'\rho': 'ρ',
    r'\sigma': 'σ', r'\Sigma': 'Σ', r'\tau': 'τ', r'\upsilon': 'υ', r'\phi': 'φ',
    r'\varphi': 'φ', r'\Phi': 'Φ', r'\chi': 'χ', r'\psi': 'ψ', r'\Psi': 'Ψ',
    r'\omega': 'ω', r'\Omega': 'Ω',
}

SYMBOLS = {
    r'\cdot': '⋅', r'\times': '×', r'\div': '÷', r'\pm': '±', r'\mp': '∓',
    r'\le': '≤', r'\leq': '≤', r'\ge': '≥', r'\geq': '≥', r'\ne': '≠', r'\neq': '≠',
    r'\approx': '≈', r'\equiv': '≡', r'\propto': '∝', r'\infty': '∞',
    r'\rightarrow': '→', r'\to': '→', r'\leftarrow': '←', r'\Rightarrow': '⇒',
    r'\partial': '∂', r'\nabla': '∇', r'\prime': '′',
    r'\ominus': '⊖', r'\oplus': '⊕', r'\circ': '∘',
    r'\ldots': '…', r'\cdots': '⋯', r'\dots': '…',
    r'\degree': '°', r'\circ': '∘', r'\angle': '∠',
    r'\sum': '∑', r'\prod': '∏', r'\int': '∫',
    r'\lbrack': '[', r'\rbrack': ']', r'\{': '{', r'\}': '}',
    r'\%': '%', r'\&': '&', r'\#': '#', r'\_': '_',
    # 间距一律用普通 ASCII 空格：Cambria Math / WPS 对 U+2003 等 Unicode
    # 空格会缺字形显示成方块（用户 2026-12-15 截图：\qquad → □□）。
    # 普通空格 1 个约 2.3 pt（10.5 pt 字号），4 个≈\quad、8 个≈\qquad。
    r'\quad': '    ', r'\qquad': '        ',
    r'\;': ' ', r'\:': ' ', r'\,': ' ', r'\!': '',
    r'\\': '        ',          # 换行符在单行公式里当作宽间隔
}

RELATION_OPS = set('=<>≤≥≠≈≡∝→←⇒+-±∓⋅×÷')
BINARY_FUNCS = ('sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'log', 'lg', 'ln', 'exp',
                'sinh', 'cosh', 'tanh', 'lim', 'max', 'min')

# 公式里的正斜体（GB 3102 / ISO 80000-2，口径 2026-11-20 由用户与课程材料核定）：
#
#   · 拉丁字母、**量符号用的大小写希腊字母** → 斜体
#   · 数字、运算符、单位、函数名        → 正体
#   · **算子**（∂ 偏导、∑ 求和、∏ 连乘、Δ 差分算子）→ 正体
#
# ⚠ 原来这里写的是「大写希腊字母一律正体」，把 Λ 也一并正体化了。
#   但 Λ（摩尔电导率）是**物理量符号**，不是算子，必须斜体：
#     - 课程参照报告（2300012602-李晨曦-电导率.docx）：Λ 斜体 92 次，无一处正体
#     - 讲义：Λ 斜体 7 次（另有 56 次正体，是老师手工漏改，不作依据）
#   真正的算子正体要求只对 ∂/∑/∏/Δ 成立——用户 2026-11-20 明确
#   「偏微分号应该是正体」，与讲义里 ∂ 正体 40 次一致。
#
#   所以这里改成**白名单**：只有列在 _UPRIGHT_OPERATORS 里的才正体，
#   其余希腊字母（含大写）按量符号走斜体。
_GREEK_UPPER = set('ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ')

#: 必须正体的数学算子（不是量符号）。∂ 偏导、∑ 求和、∏ 连乘、Δ 差分。
_UPRIGHT_OPERATORS = set('∂∑∏∐Δ∇')


def _math_sty(c):
    """数学 run 的字体样式：'i'（斜体，即不写 m:sty，用 Word 默认）/ 'p'（正体）。"""
    if c in _UPRIGHT_OPERATORS:
        return 'p'
    if '\u3400' <= c <= '\u9fff':
        # 公式里的汉字下标（ε_{环}、C'_{空}、C_{分}、C'_{样}）是说明性标记，正体
        return 'p'
    if unicodedata.combining(c):
        # 组合附加符（U+0304 上划线 m̄、U+0302 x̂ …）必须跟**基字符**同体，
        # 否则会印成「斜体 m + 正体 ̄」，两者错位像两个字符。
        # 组合符自身 isalpha() 是 False，会被下面判成正体——所以提前返回斜体。
        return 'i'
    if not c.isalpha():
        return 'p'
    return 'i'

# ---------------------------------------------------------------- 化学式
# 元素符号（长的放前面，保证贪婪匹配正确）
_ELEMENTS = [e.strip() for e in (
    'He|Li|Be|Ne|Na|Mg|Al|Si|Cl|Ar|Ca|Sc|Ti|Cr|Mn|Fe|Co|Ni|Cu|Zn|Ga|Ge|As|Se|Br|'
    'Kr|Rb|Sr|Zr|Nb|Mo|Ru|Rh|Pd|Ag|Cd|In|Sn|Sb|Te|Xe|Cs|Ba|La|Ce|Pt|Au|Hg|Pb|Bi|'
    'H|B|C|N|O|F|P|S|K|V|Y|I|W|U').split('|')]
_ELEMENTS.sort(key=len, reverse=True)          # 长符号优先
_NUM_RE = re.compile(r'\d+(?:\.\d+)?')
_SUB_RE = re.compile(r'_\{([0-9]+)\}')


def _match_element(s, i):
    for e in _ELEMENTS:
        if s.startswith(e, i):
            return e
    return None


def _scan_chem(s, i):
    """
    从 s[i:] 尝试扫描一个化学式，返回结束位置或 None。

    语法： [系数]{元素}[_{下标}] 或 [系数](基团) 重复；至少出现一次“元素_下标”。
    注意每个 token 都必须真的吃进字符，否则像 'C_{12}...+' 里的 '+' 会被当成系数。

    ⚠ 两个额外约束（都是为了不把变量误判成化学式）：

    1. **至少两个元素符号**：单字母元素 + 纯数字下标（C_{0}、P_{2}、V_{2}）
       在物化报告里几乎总是变量而不是化学式（浓度 C₀、压力 P₂），
       只看「一个元素 + 数字下标」会把它们误排成正体。
       H_{2}O、C_{12}H_{22}O_{11}、C_{7}H_{6}O_{2} 这类真正的化学式都有
       多个元素，不受影响。
    2. **下标必须是纯数字**：`h_{ii}` 会被 H + I 拼成「两个元素」，
       但 ii 不是化学计量数，那是变量的重复索引（协方差矩阵元素），
       必须保持斜体。
    """
    n = len(s)
    j = i
    saw_sub = False
    n_elements = 0
    while j < n:
        start = j
        if s[j] == '(':
            k = s.find(')', j)
            if k < 0:
                return None
            j = k + 1
            continue
        el = _match_element(s, j)
        if el is None:
            m = _NUM_RE.match(s, j)          # 系数必须后面紧跟元素或括号
            if not m:
                break
            k = m.end()
            if k >= n or (_match_element(s, k) is None and s[k] != '('):
                break
            j = k
            continue
        n_elements += 1
        j += len(el)
        sm = _SUB_RE.match(s, j)
        if sm:
            j = sm.end()
            saw_sub = True
        if j == start:
            break
    if j <= i or not saw_sub or n_elements < 2:
        return None
    # 下标里的花括号段必须全是数字（C_{12} 可以，h_{ii} 不行）
    for sub in re.findall(r'_\{([^{}]*)\}', s[i:j]):
        if not sub.isdigit():
            return None
    return j


#: 元素符号表（供离子识别用；与化学式扫描器共用同一份）
_ION_ELEMENTS = None


def _ion_elements():
    global _ION_ELEMENTS
    if _ION_ELEMENTS is None:
        _ION_ELEMENTS = set('''H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca
Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd
Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf
Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf
Es Fm Md No Lr'''.split())
    return _ION_ELEMENTS


def _ion_span_end(s, i):
    """s[i:] 是「元素符号 + 电荷」时返回结束下标，否则 None。

    只认**明确带电荷**的形式（``H^{+}``、``Na^{+}``、``Cl^{-}``、``O^{2-}``）：
    不带电荷的单字母（H、N、O…）在公式里多半是量符号，必须保持斜体——
    判错方向会静默把变量排成正体，比漏改更难发现。
    """
    if i > 0 and (s[i - 1].isalnum() or s[i - 1] in '_}{'):
        return None
    m = re.match(r'[A-Z][a-z]?', s[i:])
    if not m:
        return None
    el = m.group(0)
    if el not in _ion_elements():
        return None
    j = i + len(el)
    ch = re.match(r'\^\{([^{}]*)\}', s[j:])
    if not ch:
        return None
    body = ch.group(1).strip()
    # 电荷内容必须像电荷：+、-、2+、3-、\pm …
    if not re.fullmatch(r'[0-9]*[+\-−]|[+\-−][0-9]*', body):
        return None
    return j + ch.end()


def _is_chem_span(s, i):
    """s[i:] 开头是否是一段化学式；返回结束下标或 None。"""
    if i > 0 and (s[i - 1].isalnum() or s[i - 1] in '_}{'):
        return None
    end = _scan_chem(s, i)
    if end is None:
        return None
    # 结尾不能把后面的公式命令截断（例如 C_{12}H_{22}O_{11}(s) 后的 + 没问题，
    # 但 'T' 后面紧跟字母就不该被当成元素）
    if end < len(s) and s[end] == '_':
        return None
    return end


def _chem_parts(formula):
    """
    把一个化学式片段拆成 [(元素, 下标或None)]，整体正体。
    下标必须挂在元素符号上（C_{12} 而不是 空的_{12}）。
    """
    parts = []
    i = 0
    n = len(formula)
    while i < n:
        m = _NUM_RE.match(formula, i)
        if m:
            parts.append((m.group(0), None))          # 化学计量系数
            i = m.end()
            continue
        if formula[i] == '(':
            j = formula.find(')', i)
            j = n - 1 if j < 0 else j
            parts.append((formula[i:j + 1], None))
            i = j + 1
            continue
        el = _match_element(formula, i)
        if el:
            i += len(el)
            sm = _SUB_RE.match(formula, i)
            sub = sm.group(1) if sm else None
            if sm:
                i = sm.end()
            parts.append((el, sub))
            continue
        parts.append((formula[i], None))
        i += 1
    return parts


def _braces_balanced(s):
    """s 里的花括号是否配对（用来判断能否在这里切开 tex / chem 片段）。"""
    depth = 0
    i = 0
    while i < len(s):
        c = s[i]
        if c == '\\':
            i += 2
            continue
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth < 0:
                return False
        i += 1
    return depth == 0


def to_omml_body(latex):
    """
    把 LaTeX 转成 oMath 内部 XML 片段（不带 <m:oMath> 外壳）。

    化学式（如 C_{12}H_{22}O_{11}、H_{2}O）会整段按正体排版，
    下标数字也用正体——这是化学式的标准写法。

    ⚠️ 切分 tex / chem 片段时必须检查花括号是否配对：像
    `\\frac{m}{M(KNO_{3})}` 这种，若在 `KNO_{3}` 处切开，前一段
    `\\frac{m}{M(` 的第二个花括号就没闭合，分母会被截断成 `M(`，
    剩下的 `KNO_{3})` 掉到分数线外面（真实踩过）。
    切不了就整段交给解析器，解析器自己认得化学式。
    """
    pieces = []
    pos = 0
    i = 0
    while i < len(latex):
        end = _is_chem_span(latex, i)
        if end and end > i and _braces_balanced(latex[pos:i]):
            if i > pos:
                pieces.append(('tex', latex[pos:i]))
            pieces.append(('chem', latex[i:end]))
            i = end
            pos = end
            continue
        i += 1
    if pos < len(latex):
        pieces.append(('tex', latex[pos:]))
    if not any(k == 'chem' for k, _ in pieces):
        pieces = [('tex', latex)]

    out = []
    for kind, seg in pieces:
        if kind == 'chem':
            for text, sub in _chem_parts(seg):
                if sub:
                    out.append(_s_sub(_mrun(text, 'p'), _mrun(sub, 'p')))
                else:
                    out.append(_mrun(text, 'p'))
            continue
        # 再按“单位”切段：单位用正体，其余照常按变量解析
        # ⚠️ 切段不能切在花括号里：`\frac{n^{2}h}{8mL^{2}}` 若在分母的 8m
        # 处被当成单位切开，前半段 `\frac{n^{2}h}{8` 就不配对，分母会被吞掉。
        # 切完只要有一段括号不配对，就整段退回“不切单位”的解析。
        unit_cuts = _upright_units(seg)
        if not all(_braces_balanced(s) for s, _ in unit_cuts):
            unit_cuts = [(seg, False)]
        for sub_seg, is_unit in unit_cuts:
            if is_unit:
                _append_unit(out, sub_seg)
                continue
            p = _Parser(sub_seg)
            guard = 0
            while not p.eof():
                before = p.i
                out.append(p.parse_unit().xml)
                if p.i == before:
                    p.i += 1
                guard += 1
                if guard > 200000:
                    raise RuntimeError('OMML 解析超出步数上限：' + sub_seg[:120])
    return ''.join(out)


def _append_unit(out, text):
    """写出一段单位，整体正体。上下标要挂在单位符号上（K^{-1} 而不是 空的^{-1}）。"""
    i = 0
    n = len(text)
    while i < n:
        if text.startswith('\\cdot', i):
            out.append(_mrun('\u22c5', 'p'))
            i += 5
            continue
        if text.startswith('\\times', i):
            out.append(_mrun('\u00d7', 'p'))
            i += 6
            continue
        if text.startswith('\\,', i) or text.startswith('\\ ', i):
            out.append(_mrun(' ', 'p'))
            i += 2
            continue
        if text.startswith('\u22c5', i) or text.startswith('\u00b7', i):
            out.append(_mrun('\u22c5', 'p'))
            i += 1
            continue
        m = re.match(r'([A-Za-z]+|\([a-z]+\))', text[i:])
        if m:
            run = _mrun(m.group(1), 'p')
            i += m.end()
            # 紧跟的上下标直接挂到单位符号上（K^{-1} 而不是 空的^{-1}）
            m2 = re.match(r'(?:\^\{[^}]*\}|_\{[^}]*\})+', text[i:])
            if m2:
                for op, arg in re.findall(r'(\^|_)\{([^}]*)\}', m2.group(0)):
                    if op == '^':
                        run = _s_sup(run, _mrun(arg, 'p'))
                    else:
                        run = _s_sub(run, _mrun(arg, 'p'))
                i += m2.end()
            out.append(run)
            continue
        out.append(_mrun(text[i], 'p'))
        i += 1

# 单字母变量默认斜体（Word 数学区默认即斜体，函数名/单位用正体）
UPRIGHT_FUNCS = set(BINARY_FUNCS) | {'mol', 'g', 'mL', 'K', 's', 'J', 'kJ', 'Pa', 'kPa'}


# 公式里每个数学 run 的显式字号：五号 = 10.5 pt = 21 半磅，与正文一致。
# 不写的话公式继承 docDefaults（模板里恰好也是 21），写死可以避免换了模板以后
# 公式比正文大的情况。
_SZ = '<w:sz w:val="21"/><w:szCs w:val="21"/>'


def _mrun(text, sty='i'):
    """一个数学 run。sty: 'i' 斜体(默认), 'p' 正体。

    w:rFonts 必须显式带 w:eastAsia，且写成非默认的「仿宋」：公式里有中文
    下标（ε_{环}、C'_{空}、C_{分}、C'_{样}），Cambria Math 没有汉字字形，
    不写 eastAsia 时 Word 会自己回退、但 WPS / 微信预览等渲染器按 Cambria
    Math 找字，汉字全变成正方形方框（用户反馈「公式有几个正方形框」）。
    不能写 docDefaults 的默认字体「宋体」——Word 另存时会把它当冗余裁掉，
    而「仿宋」会被保留（课程参考报告的公式中文下标用的也是仿宋）。
    """
    if text == '':
        return ''
    fonts = ('<w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"'
             ' w:eastAsia="仿宋"/>')
    rpr = ''
    if sty == 'p':
        rpr = ('<m:rPr><m:sty m:val="p"/></m:rPr>'
               '<w:rPr>' + fonts + _SZ + '</w:rPr>')
    else:
        rpr = '<w:rPr>' + fonts + _SZ + '</w:rPr>'
    return '<m:r>%s<m:t xml:space="preserve">%s</m:t></m:r>' % (rpr, escape(text))


class _Node:
    """把 OMML 片段按 变量/算子 分组，供上下标判定使用。"""

    def __init__(self, xml, is_atom=False, is_op=False):
        self.xml = xml
        self.is_atom = is_atom
        self.is_op = is_op


def _frac(num, den):
    return ('<m:f><m:fPr><m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/>'
            '<w:i/></w:rPr></m:ctrlPr></m:fPr>'
            '<m:num>%s</m:num><m:den>%s</m:den></m:f>' % (num, den))


def _rad(inner):
    return ('<m:rad><m:radPr><m:degHide m:val="1"/>'
            '<m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/><w:i/></w:rPr></m:ctrlPr>'
            '</m:radPr><m:deg/><m:e>%s</m:e></m:rad>' % inner)


def _s_sub(base, sub):
    return ('<m:sSub><m:sSubPr><m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/>'
            '<w:i/></w:rPr></m:ctrlPr></m:sSubPr>'
            '<m:e>%s</m:e><m:sub>%s</m:sub></m:sSub>' % (base, sub))


def _upright_xml(xml):
    """把一段 oMath 片段里的变量 run 改成正体（<m:sty m:val="p"/>）。"""
    if '<m:rPr>' in xml:
        # 已有 rPr：把斜体去掉，补上正体
        xml = re.sub(r'<m:rPr>(?!<m:sty)', '<m:rPr><m:sty m:val="p"/>', xml)
        xml = xml.replace('<m:sty m:val="i"/>', '<m:sty m:val="p"/>')
        return xml
    return xml.replace('<m:r>', '<m:r><m:rPr><m:sty m:val="p"/></m:rPr>')


# 说明性下标白名单：多字母元素符号 / 英文缩写，按排版规范用正体。
# 单字母下标（V、c、m、p、r、w、H、C、N、O…）在数学语境里都是变量本身，保持斜体；
# 化学式里的单字母元素走 _CHEM_PAT 专门通道，不受这里影响。
UPRIGHT_SUBSCRIPTS = {
    # 多字母元素符号
    'Ni', 'Fe', 'Cu', 'Zn', 'Al', 'Ca', 'Mg', 'Na', 'Cl', 'Br', 'Ag', 'Pt', 'Hg', 'Pb',
    # 英文缩写
    'cot', 'tot', 'sam', 'Ni-1', 'Ni-2', 'max', 'min', 'out', 'in',
    # 相变说明性下标（Δ_vap H_m 一类）
    'vap', 'fus', 'sub',
}


def _sub_is_upright(sub_xml):
    """下标是说明性文字（元素符号 / 缩写）时用正体，是变量时保持斜体。"""
    if '<m:sSub>' in sub_xml or '<m:frac' in sub_xml:
        return False
    txt = ''.join(re.findall(r'<m:t[^>]*>([^<]*)</m:t>', sub_xml)).strip()
    if not txt:
        return False
    if txt in UPRIGHT_SUBSCRIPTS:
        return True
    # 例如 m_{cot} 展开后可能带空格
    compact = txt.replace(' ', '')
    return compact in UPRIGHT_SUBSCRIPTS


# 简单下标（只有字母/数字/连字符/加号）：可以逐块决定正斜体。
#   V     -> 斜体（变量本身）
#   sam   -> 正体（说明性缩写）
#   Ni-1  -> 正体（元素符号 + 编号）
#   V-Ni  -> 斜体的 V + 正体的 Ni
_SIMPLE_SUB_RE = re.compile(r'^[A-Za-z0-9+\- ]+$')
_SUB_CHUNK_RE = re.compile(r'[A-Za-z]+|\d+|[^A-Za-z\d]+')


#: 底数 → 该底数下单字母下标属于「说明性文字」、应排正体的集合。
#:
#: 为什么需要底数：下标 ``H`` 既可能是变量（某物理量 H），也可能是说明文字
#: （``k_H`` = 对氢离子的速率常数）。单从下标本身无法判断，必须看底数。
#: 只收**语义明确**的组合，宁缺勿滥——判错会把变量排成正体，比漏改更难发现。
_UPRIGHT_SUB_BY_BASE = {
    'k': {'H', '0', '1', '2', 'obs', 'cat'},     # k_H、k_0、k_1：速率常数记号
    'K': {'H', 'w', 'a', 'b', 'sp'},             # K_H、K_w：平衡常数记号
    'c': {'H', 'Na', 'Cl'},                      # c(H) 类浓度记号（少见）
}


def _simple_sub_xml(txt, base_txt=''):
    """把简单下标逐块排成正/斜体；不是简单下标时返回 None。"""
    if not txt or not _SIMPLE_SUB_RE.match(txt):
        return None
    allow = _UPRIGHT_SUB_BY_BASE.get((base_txt or '').strip(), set())
    out = []
    for m in _SUB_CHUNK_RE.finditer(txt):
        s = m.group(0)
        if not s.strip():
            continue
        # 重复索引 i/j（h_{ii}、ε_{ij} 这类）是变量本身，排斜体；
        # 说明性下标排正体：多字母（sam / tot / vap），或底数决定的单字母
        # （k_H 的 H 是「氢离子」，c(H⁺) 的 H 是化学元素 → 正体）。
        if s.isalpha() and (len(s) == 1 or all(c in 'ij' for c in s)):
            sty = 'p' if s in allow else 'i'
        else:
            sty = 'p'
        out.append(_mrun(s, sty))
    return ''.join(out) or None


# ---------------------------------------------------------------- 单位
# 单位按排版规范要用正体；这里列出本报告会用到的单位符号。
_UNIT_MULTI = ('mol', 'kJ', 'Pa', 'kPa', 'MPa', 'mL', 'kg', 'min', 'cal', 'atm',
               'cm', 'dm', 'mm', 'pF')
# 单字母单位。只收不会与常用物理量变量混淆的：
# 不收 V/W/N/C/A（既可能是单位也可能是变量），也不收 k/c（可能是变量）。
_UNIT_SINGLE = {'J', 'g', 'K', 's', 'm', 'L', 'h', 'l', 'N', 'A', 'S', 'D'}
_UNIT_TAIL = re.compile(r'(?:\^\{[^}]*\}|_\{[^}]*\})*')
# 状态符号 (s) (l) (g) (aq)
_STATE = ('(s)', '(l)', '(g)', '(aq)')


def _tail_is_symbolic(s, k):
    """单位后面若挂着「符号性上标」（⊖、∘、∞ 这类非数值指数），
    它就不是单位，而是带标准态/无穷记号的变量（如平衡常数 K^{⊖}）。
    数值指数（-1、2）仍是单位（mol^{-1}、m^{2}）。"""
    m = re.match(r'\^\{([^}]*)\}', s[k:])
    if not m:
        return False
    body = m.group(1).strip()
    if not body:
        return False
    return not re.fullmatch(r'[+-]?[0-9.]+', body)


def _unit_token(s, i):
    """s[i:] 开头是否是一个单位符号；返回长度或 0。"""
    for u in _UNIT_MULTI:
        if s.startswith(u, i):
            # 后面必须紧跟分隔符 / 上下标 / 行尾，避免把 'molten' 之类切开
            k = i + len(u)
            if k >= len(s) or s[k] in ' \t\\^_.,;)}+-=·':
                if not _tail_is_symbolic(s, k):
                    return len(u)
    if i < len(s) and s[i] in _UNIT_SINGLE:
        k = i + 1
        if k >= len(s) or s[k] in ' \t\\^_.,;)}+-=·':
            if not _tail_is_symbolic(s, k):
                return 1
    return 0


_MATH_SEP = ' \t\\'


def _prev_char(s, i):
    """i 之前第一个有意义的字符（跳过空格和 LaTeX 转义用的反斜杠）。"""
    for k in range(i - 1, -1, -1):
        if s[k] not in _MATH_SEP:
            return s[k]
    return None


def _unit_run(s, i, prev):
    """
    判断 s[i:] 开头是否是一串带单位的量（单位符号、\\cdot 连接、可带上下标）。

    prev —— 前一个有意义字符，用于区分变量与单位：
            前面是数字 / 右括号时，单字母按单位处理
            （如 0.0023 K、mol^{-1}、(g·K)^{-1}）。
            prev 为 None 表示**公式开头**：独立的单位串
            （J·mol⁻¹·K⁻¹ 这种换算式）只有按单位处理才对，否则会被整段
            排成斜体。但公式开头的**单个字母**不能当单位——`h_{ii}` 里的
            h 是变量（亨利 h 是单位、也是变量），开了这个口子会把
            h、s、m 这些当单位的单字母全排成正体。
    """
    if not _unit_token(s, i):
        return 0
    at_start = prev is None
    if not at_start and not (prev.isdigit() or prev in ')}]'):
        return 0
    j = i
    n = len(s)
    pieces = 0
    while j < n:
        start = j
        if s.startswith(_STATE, j):
            for st in _STATE:
                if s.startswith(st, j):
                    j += len(st)
                    break
            m = _UNIT_TAIL.match(s, j)
            j = m.end()
            pieces += 1
            continue
        # 括号包起来的复合单位，如 (g\cdot K)^{-1}
        if s[j] == '(':
            k = s.find(')', j)
            if k > j:
                j = k + 1
                m = _UNIT_TAIL.match(s, j)
                j = m.end()
                pieces += 1
                continue
        ln = _unit_token(s, j)
        if ln:
            j += ln
            m = _UNIT_TAIL.match(s, j)
            j = m.end()
            pieces += 1
            continue
        if s.startswith('\\cdot', j) or s.startswith('\\times', j) or s[j] == '·':
            j += 1 if s[j] == '·' else (5 if s.startswith('\\cdot', j) else 6)
            continue
        if s[j] in ' \t':
            j += 1
            continue
        if s.startswith('\\,', j) or s.startswith('\\ ', j):
            j += 2
            continue
        if s[j] == '\\':
            break
        if j == start:
            break
    if pieces == 0:
        return 0
    # 结尾去掉尾随空格
    while j > i and s[j - 1] in ' \t':
        j -= 1
    end = j - i
    if at_start:
        # 公式开头只认「多字母单位」或「带 \cdot/$· 连接的单位串」：
        # J·mol⁻¹·K⁻¹ 要整段正体，但单独的 h_{ii}、s、m 是变量。
        first = _unit_token(s, i) or 0
        has_dot = ('\\cdot' in s[i:j] or '\\times' in s[i:j] or '·' in s[i:j])
        multi = first > 1
        if not (multi or has_dot):
            return 0
    return end


def _upright_units(s):
    """把字符串里的单位片段标出来，返回 [(片段, 是否单位)]。"""
    out = []
    buf = []
    i = 0
    n = len(s)
    while i < n:
        prev = _prev_char(s, i)
        ln = _unit_run(s, i, prev)
        if ln > 0:
            if buf:
                out.append((''.join(buf), False))
                buf = []
            out.append((s[i:i + ln], True))
            i += ln
            continue
        buf.append(s[i])
        i += 1
    if buf:
        out.append((''.join(buf), False))
    return out


def _s_sup(base, sup):
    return ('<m:sSup><m:sSupPr><m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/>'
            '<w:i/></w:rPr></m:ctrlPr></m:sSupPr>'
            '<m:e>%s</m:e><m:sup>%s</m:sup></m:sSup>' % (base, sup))


def _s_subsup(base, sub, sup):
    return ('<m:sSubSup><m:sSubSupPr><m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/>'
            '<w:i/></w:rPr></m:ctrlPr></m:sSubSupPr>'
            '<m:e>%s</m:e><m:sub>%s</m:sub><m:sup>%s</m:sup></m:sSubSup>' % (base, sub, sup))


def _delim(inner, beg='(', end=')'):
    return ('<m:d><m:dPr><m:begChr m:val="%s"/><m:endChr m:val="%s"/>'
            '<m:ctrlPr><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/><w:i/></w:rPr></m:ctrlPr>'
            '</m:dPr><m:e>%s</m:e></m:d>' % (escape(beg), escape(end), inner))


class _Parser:
    def __init__(self, src):
        self.s = src
        self.i = 0

    def eof(self):
        return self.i >= len(self.s)

    def peek(self, n=1):
        return self.s[self.i:self.i + n]

    # -------------------------------------------------- 分组
    def parse_group(self, stop=None):
        """返回 _Node 列表；保证每轮循环都向前推进。"""
        parts = []
        while not self.eof() and not self.at_stop(stop):
            before = self.i
            parts.append(self.parse_unit())
            if self.i == before:
                self.i += 1          # 保险：绝不允许零推进
        return parts

    def at_stop(self, stop):
        if self.eof():
            return True
        c = self.s[self.i]
        if c == '}':
            return True
        return bool(stop) and c in stop

    def read_braced(self):
        """读取 { ... } 或单个 token，返回 _Node 列表。"""
        if self.peek() == '{':
            self.i += 1
            parts = self.parse_group(stop='}')
            if self.peek() == '}':
                self.i += 1
            return parts
        return [self.parse_unit()]

    def read_braced_xml(self):
        """读取 { ... } 或单个 token，返回 XML 字符串（含整体上下标）。"""
        return self.attach_scripts(
            _Node(''.join(p.xml for p in self.read_braced()), is_atom=True)).xml

    def attach_scripts(self, node):
        """反复吸收紧随其后的 ^ / _ 标记。"""
        while not self.eof() and self.peek() in ('^', '_'):
            mark = self.s[self.i]
            self.i += 1
            start = self.i
            operand = _Node(''.join(p.xml for p in self.read_braced()), is_atom=True)
            if not operand.xml.strip():
                # `x^{}` 这种空上下标会生成一个空的 <m:sSup>，Word 里显示
                # 一个空白上标位——同样报错，别让它静默产出坏公式。
                raise ValueError(
                    '上下标内容为空：%r（位置 %d）。完整公式：%s'
                    % (mark + '{}', start - 1, self.s[:120]))
            if mark == '^':
                node = _Node(_s_sup(node.xml, operand.xml), is_atom=True)
            else:
                raw = self.s[start:self.i]
                if raw.startswith('{') and raw.endswith('}'):
                    raw = raw[1:-1]
                # 底数文本：用来判断单字母下标是「说明性」（k_H 的 H = 氢离子）
                # 还是「变量本身」（Q_V 的 V = 体积）。传进去才能区分——
                # 用户 2026-11-10 抓到 c(H⁺) 与 k_H 里的 H 被排成斜体。
                base_txt = ''.join(re.findall(r'<m:t[^>]*>([^<]*)</m:t>',
                                              node.xml)).strip()
                sub_xml = _simple_sub_xml(raw, base_txt)
                if sub_xml is None:
                    sub_xml = operand.xml
                    if _sub_is_upright(sub_xml):
                        sub_xml = _upright_xml(sub_xml)
                node = _Node(_s_sub(node.xml, sub_xml), is_atom=True)
        return node

    # -------------------------------------------------- 单元
    def parse_unit(self):
        """解析一个原子，并把紧随其后的上下标吸收进来。"""
        c = self.s[self.i]
        if c in ' \t':
            # LaTeX 数学模式下裸露的空格一律忽略（要空格得写 '\ '）。
            # 之前把它保留成窄空格，结果 '\Delta Q' 会排成 "Δ Q"、
            # '\Delta\Delta T' 排成 "ΔΔ T"、'g\cdot mol' 排成 "g ⋅ mol"。
            while self.i < len(self.s) and self.s[self.i] in ' \t':
                self.i += 1
            return _Node('', is_atom=True)
        if c == '{':
            return self.attach_scripts(
                _Node(self.read_braced_xml(), is_atom=True))
        if c == '\\':
            return self.attach_scripts(self.parse_command())
        if c == '^' or c == '_':
            # 无基底的上下标：`^{2}` / `_{x}` 这种写法会把标记连同内容一起
            # 静默丢掉（渲染成普通的 2 / x），看不出问题在哪。这里直接报错，
            # 把 LaTeX 片段带出来，让作者在开发期就发现。
            raise ValueError(
                '上下标缺少基底：%r（位置 %d）。写 K^{-1} 时要先有 K，'
                '不能以 ^ 或 _ 开头。完整公式：%s'
                % (c, self.i, self.s[:120]))
        # 化学式（KNO_{3}、H_{2}O…）整段正体；必须放在"普通字符"之前，
        # 否则 \frac{m}{M(KNO_{3})} 这种括号里的化学式会被当成变量排成斜体。
        if c.isascii() and c.isupper():
            ion_end = _ion_span_end(self.s, self.i)
            if ion_end and ion_end > self.i:
                # 元素符号 + 电荷：H^{+}、Na^{+}、Cl^{-}、O^{2-} ——
                # 这是化学离子，按规范整体正体。以前 H 走普通字符通道被排成
                # 斜体（用户 2026-11-10 抓到「有的 H⁺ 的 H 是斜体」）。
                seg = self.s[self.i:ion_end]
                self.i = ion_end
                m = re.fullmatch(r'([A-Z][a-z]?)(?:\^\{([^{}]*)\})?', seg)
                el, charge = (m.group(1), m.group(2)) if m else (seg, None)
                xml = _mrun(el, 'p')
                if charge is not None:
                    xml = _s_sup(xml, _mrun(charge, 'p'))
                return _Node(xml, is_atom=True)
            end = _is_chem_span(self.s, self.i)
            if end and end > self.i:
                seg = self.s[self.i:end]
                self.i = end
                xml = ''.join(
                    _s_sub(_mrun(t, 'p'), _mrun(sb, 'p')) if sb else _mrun(t, 'p')
                    for t, sb in _chem_parts(seg))
                return self.attach_scripts(_Node(xml, is_atom=True))
        # 普通字符
        self.i += 1
        return self.attach_scripts(
            _Node(_mrun(c, _math_sty(c)), is_atom=True, is_op=c in RELATION_OPS))

    def parse_command(self):
        rest = self.s[self.i:]
        # 空格类命令要优先处理：'\\ '（反斜杠+空格）是 LaTeX 的显式空格，
        # 而 '\\\\' 在单行公式里当作宽间隔；两者都不能走符号表。
        nxt = rest[1:2]
        if nxt in (' ', '\t'):
            self.i += 2
            while not self.eof() and self.s[self.i] in ' \t':
                self.i += 1
            return _Node(_mrun(' ', 'p'), is_atom=True)
        if nxt == '\\':
            self.i += 2
            return _Node(_mrun('        ', 'p'), is_atom=True)

        # 先匹配最长命令名
        name = None
        for tbl in (GREEK, SYMBOLS):
            for k in tbl:
                if rest.startswith(k) and (name is None or len(k) > len(name)):
                    name = k
        for k in ('\\frac', '\\dfrac', '\\sqrt', '\\text', '\\mathrm', '\\operatorname',
                  '\\left', '\\right'):
            if rest.startswith(k) and (name is None or len(k) > len(name)):
                name = k
        # 函数名（\lg \log \ln \exp …）：整体正体，否则会被当成未知命令输出反斜杠
        for fn in UPRIGHT_FUNCS:
            k = '\\' + fn
            if rest.startswith(k) and (name is None or len(k) > len(name)):
                name = k
        if name is None:
            self.i += 1
            return _Node(_mrun(rest[0], 'p'), is_atom=True)
        self.i += len(name)

        if name in (r'\frac', r'\dfrac'):
            num = self.read_braced_xml()
            den = self.read_braced_xml()
            return _Node(_frac(num, den), is_atom=True)
        if name == r'\sqrt':
            return _Node(_rad(self.read_braced_xml()), is_atom=True)
        if name in (r'\text', r'\mathrm', r'\operatorname'):
            txt = self.s[self.i:]
            if txt.startswith('{'):
                depth = 0
                j = 0
                for j, ch in enumerate(txt):
                    if ch == '{':
                        depth += 1
                    elif ch == '}':
                        depth -= 1
                        if depth == 0:
                            break
                content = txt[1:j]
                self.i += j + 1
            else:
                content = txt[:1]
                self.i += 1
            return _Node(_mrun(content, 'p'), is_atom=True)
        if name == r'\left':
            beg = self.s[self.i]
            self.i += 1
            # 读到对应的 \right
            depth = 0
            j = self.i
            inner_parts = []
            while j < len(self.s):
                if self.s.startswith(r'\right', j):
                    if depth == 0:
                        break
                    depth -= 1
                if self.s.startswith(r'\left', j):
                    depth += 1
                j += 1
            seg = self.s[self.i:j]
            self.i = j + len(r'\right')
            end = self.s[self.i] if not self.eof() else ')'
            self.i += 1
            inner = to_omml_body(seg)
            if beg in ('.',):
                return _Node(_delim(inner, '', end), is_atom=True)
            if end in ('.',):
                return _Node(_delim(inner, beg, ''), is_atom=True)
            return _Node(_delim(inner, beg, end), is_atom=True)
        if name == r'\right':
            return _Node('', is_atom=True)
        if name in GREEK:
            # 样式**按替换出来的字符**判，不按命令名大小写判。
            # 原来写的是 `'i' if name[1:].islower() else 'p'`，即
            # "命令名首字母大写的希腊字母一律正体"——于是 \Lambda（Λ 摩尔
            # 电导率，是量符号）被排成正体。参照报告里 Λ 斜体 92 次、
            # 无一处正体，说明这条判据是错的。改为统一走 _math_sty，
            # 只有 ∂/∑/∏/Δ 这类**算子**才正体。
            ch = GREEK[name]
            return _Node(_mrun(ch, _math_sty(ch)),
                         is_atom=True, is_op=False)
        if name in SYMBOLS:
            val = SYMBOLS[name]
            return _Node(_mrun(val, 'p') if val else '', is_atom=True,
                         is_op=val in RELATION_OPS)
        if name in UPRIGHT_FUNCS:
            return _Node(_mrun(name[1:], 'p'), is_atom=True)
        return _Node(_mrun(name[1:], 'p'), is_atom=True)


def to_omml(latex, display=False):
    """返回完整的 <m:oMath>（行内）或 <m:oMathPara>（独立公式行）XML。"""
    body = to_omml_body(latex)
    omath = '<m:oMath>%s</m:oMath>' % body
    if display:
        return ('<m:oMathPara><m:oMathParaPr><m:jc m:val="center"/></m:oMathParaPr>'
                '<m:oMath>%s</m:oMath></m:oMathPara>' % body)
    return omath
