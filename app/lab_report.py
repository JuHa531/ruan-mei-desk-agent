"""Lab reports: exact arithmetic, and a Word file with real formulas.

Two things a language model gets wrong in a lab report are guarded here: it
does not do the arithmetic (`calculate` does), and it may not invent readings
(`unsupported_numbers` compares every table number with what the user gave or
what was calculated).
"""
import ast
import json
import math
import os
import re
import subprocess
import sys
import tempfile

REQUEST_RE = re.compile(r'(?:写|做|生成|整理|完成|出|补|改|弄)[^。！？\n]{0,14}(?:实验报告|实验记录|实训报告)|(?:实验报告|实训报告)[^。！？\n]{0,10}(?:写|做|生成|整理|帮我|怎么写)')
NOT_REQUEST_RE = re.compile(r'写完|做完|交了|提醒|(?:下午|晚上|明天|今天|等下|待会)[^。！？\n]{0,6}(?:要|得|去)写')
FOLLOW_RE = re.compile(r'实验|数据|测|误差|表|图|公式|原理|步骤|结论|报告|可以|好|行|继续|就这样|改|\d')
BLANK = '【待填】'


def is_report_turn(text, history):
    text = str(text or '')
    if REQUEST_RE.search(text) and not NOT_REQUEST_RE.search(text):
        return True
    earlier = [str(m.get('content') or '') for m in (history or []) if isinstance(m, dict) and m.get('role') == 'user'][:-1][-3:]
    return bool(FOLLOW_RE.search(text) and any(REQUEST_RE.search(t) and not NOT_REQUEST_RE.search(t) for t in earlier))


TURN_NOTE = '''

【写实验报告】按这个做：
1. 先看缺什么。实验名称不清楚就先问；没有给测量数据，就在数据表里写「【待填】」，绝不自己编读数。
2. 原理、仪器、常数和注意事项拿不准就用 web_search 查，需要细节再用 web_read 打开；一份报告最多查 6 次。
3. 所有平均值、标准差、不确定度、拟合、代入计算都用 lab_calc 算，不要心算。
4. 最后用 make_report 生成 Word。正文用 Markdown，行内公式写 $...$，单独一行的公式写 $$...$$，表格用 | 分列。
   一般包括：实验目的、实验原理、实验仪器、实验步骤、数据记录与处理、误差分析、结论、思考题（有才写）。
   要画图就放一个 ```plot 代码块，内容是 JSON：{"x":[],"y":[],"xlabel":"","ylabel":"","title":"","fit":true}。
   sources 只填真的查到并用到的网址。
5. 报告正文用平实的书面语，不带角色口吻；和他说话时照常，但聊天里不写 $ 公式，用普通文字。概念性的说法（内接外接怎么选、误差偏大还是偏小）写完再核对一遍方向。最后告诉他哪些地方还待填、哪些内容需要他核对。'''

TOOLS = [
    {'type': 'function', 'function': {'name': 'web_search', 'description': '联网搜索资料（每月有费用上限）。返回标题、网址和摘要。',
     'parameters': {'type': 'object', 'properties': {'query': {'type': 'string', 'description': '要查的内容'}}, 'required': ['query']}}},
    {'type': 'function', 'function': {'name': 'web_read', 'description': '打开搜索结果里的一个网页看正文。',
     'parameters': {'type': 'object', 'properties': {'url': {'type': 'string', 'description': '搜索结果里的网址'}}, 'required': ['url']}}},
    {'type': 'function', 'function': {'name': 'lab_calc', 'description':
     '实验数据计算，结果精确。action=stats：一组读数的平均值、标准差、A 类不确定度，给了 b（仪器误差限）还算合成不确定度；'
     'action=fit：y=kx+b 直线拟合；action=eval：按 expression 计算，变量放 variables。',
     'parameters': {'type': 'object', 'properties': {
         'action': {'type': 'string', 'description': 'stats / fit / eval'},
         'values': {'type': 'array', 'items': {'type': 'number'}, 'description': 'stats 的读数'},
         'b': {'type': 'number', 'description': 'stats 可选：仪器误差限'},
         'x': {'type': 'array', 'items': {'type': 'number'}}, 'y': {'type': 'array', 'items': {'type': 'number'}},
         'expression': {'type': 'string', 'description': '如 8*F*L*D/(pi*d**2*b*dn)，可用 sqrt sin cos tan log log10 exp abs pi'},
         'variables': {'type': 'object', 'description': '变量名到数值'}}, 'required': ['action']}}},
    {'type': 'function', 'function': {'name': 'make_report', 'description': '把写好的实验报告生成 Word，公式可以在 Word 里编辑。',
     'parameters': {'type': 'object', 'properties': {
         'path': {'type': 'string', 'description': '文件名，如 杨氏模量实验报告.docx'},
         'title': {'type': 'string', 'description': '实验名称'},
         'info': {'type': 'object', 'description': '表头，如 {"课程":"大学物理实验","姓名":"","学号":"","日期":""}；不知道的留空'},
         'content': {'type': 'string', 'description': '正文 Markdown'},
         'sources': {'type': 'array', 'items': {'type': 'string'}, 'description': '参考资料网址，必须是这次查到的'}},
         'required': ['path', 'title', 'content']}}},
]
TOOL_NAMES = tuple(t['function']['name'] for t in TOOLS)


# --- arithmetic ------------------------------------------------------------
_FUNCTIONS = {n: getattr(math, n) for n in ('sqrt', 'sin', 'cos', 'tan', 'asin', 'acos', 'atan', 'log', 'log10', 'exp', 'radians', 'degrees')}
_FUNCTIONS['abs'] = abs
_OPERATORS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
              ast.Div: lambda a, b: a / b, ast.Pow: lambda a, b: a ** b}


def evaluate(expression, variables):
    names = {'pi': math.pi, 'e': math.e, **{str(k): float(v) for k, v in (variables or {}).items()}}

    def run(node):
        if isinstance(node, ast.Expression):
            return run(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id in names:
            return names[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -run(node.operand) if isinstance(node.op, ast.USub) else run(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPERATORS:
            left, right = run(node.left), run(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError('指数太大')
            return _OPERATORS[type(node.op)](left, right)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCTIONS and not node.keywords:
            return _FUNCTIONS[node.func.id](*[run(a) for a in node.args])
        raise ValueError('式子里有不认识的内容：%s' % ast.unparse(node))
    try:
        return float(run(ast.parse(str(expression).replace('^', '**'), mode='eval')))
    except (SyntaxError, ZeroDivisionError, OverflowError, TypeError) as error:
        raise ValueError('算不出来：%s' % error) from None


def _numbers(values, least):
    out = [float(v) for v in values or []]
    if len(out) < least or not all(math.isfinite(v) for v in out):
        raise ValueError('至少要 %d 个有效数据' % least)
    return out


def calculate(args):
    action = str(args.get('action') or '')
    show = lambda v: '%.6g' % v
    if action == 'eval':
        return '%s = %s' % (args.get('expression'), show(evaluate(args.get('expression') or '', args.get('variables'))))
    if action == 'stats':
        v = _numbers(args.get('values'), 2)
        n, mean = len(v), sum(v) / len(v)
        s = math.sqrt(sum((x - mean) ** 2 for x in v) / (n - 1))
        lines = ['n = %d' % n, '平均值 = %s' % show(mean), '标准差 s(n-1) = %s' % show(s), 'A 类不确定度 s/√n = %s' % show(s / math.sqrt(n))]
        if args.get('b') is not None:
            ub = float(args['b']) / math.sqrt(3)
            u = math.hypot(s / math.sqrt(n), ub)
            lines += ['B 类不确定度 Δ/√3 = %s' % show(ub), '合成不确定度 = %s' % show(u)]
            if mean:
                lines.append('相对不确定度 = %s%%' % show(abs(u / mean) * 100))
        return '\n'.join(lines)
    if action == 'fit':
        x, y = _numbers(args.get('x'), 3), _numbers(args.get('y'), 3)
        if len(x) != len(y):
            raise ValueError('x 和 y 的个数不一样')
        n, mx, my = len(x), sum(x) / len(x), sum(y) / len(y)
        sxx, syy = sum((a - mx) ** 2 for a in x), sum((b - my) ** 2 for b in y)
        sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
        if not sxx:
            raise ValueError('x 都一样，没法拟合')
        k = sxy / sxx
        b = my - k * mx
        rest = max(0.0, sum((q - k * p - b) ** 2 for p, q in zip(x, y)))
        r = sxy / math.sqrt(sxx * syy) if syy else 0.0
        return '斜率 k = %s\n截距 b = %s\n相关系数 r = %.6f\n斜率的标准误差 = %s' % (show(k), show(b), r, show(math.sqrt(rest / (n - 2) / sxx)))
    raise ValueError('action 只能是 stats / fit / eval')


# --- invented readings -----------------------------------------------------
_NUMBER_RE = re.compile(r'(?<![\w.])[-+−]?\d+(?:\.\d+)?')


def _tables(content):
    rows = []
    for line in content.split('\n'):
        if line.strip().startswith('|'):
            rows.append([c.strip() for c in line.strip().strip('|').split('|')])
    return rows


def _digits(text):
    """Significant digits without sign, point or outer zeros: 0.0520 -> 52."""
    return text.replace('−', '-').lstrip('+-').replace('.', '').strip('0')


def unsupported_numbers(content, evidence):
    """Table numbers that neither the user nor a calculation supplied."""
    known = {_digits(m) for m in _NUMBER_RE.findall(evidence)}
    values = [float(m.replace('−', '-')) for m in _NUMBER_RE.findall(evidence)]
    out = []
    for row in _tables(content):
        for cell in row:
            for text in _NUMBER_RE.findall(re.sub(r'\$[^$]*\$', '', cell)):
                digits = _digits(text)
                if len(digits) < 2 and '.' not in text or abs(float(text.replace('−', '-'))) <= 20 and '.' not in text:
                    continue            # row numbers and small counts
                places = len(text.split('.')[1]) if '.' in text else 0
                number = float(text.replace('−', '-'))
                if digits in known or any(round(v, places) == number for v in values):
                    continue
                out.append(text)
    return list(dict.fromkeys(out))


# --- formulas --------------------------------------------------------------
_SYMBOLS = dict(alpha='α', beta='β', gamma='γ', delta='δ', Delta='Δ', epsilon='ε', varepsilon='ε', zeta='ζ', eta='η', theta='θ', kappa='κ',
                lambda_='λ', mu='μ', nu='ν', xi='ξ', pi='π', rho='ρ', sigma='σ', Sigma='Σ', tau='τ', phi='φ', varphi='φ', Phi='Φ', chi='χ',
                psi='ψ', omega='ω', Omega='Ω', Gamma='Γ', Lambda='Λ', cdot='·', times='×', div='÷', pm='±', approx='≈', le='≤', leq='≤', ge='≥',
                geq='≥', ne='≠', neq='≠', infty='∞', partial='∂', propto='∝', degree='°', circ='°', to='→', rightarrow='→', sum='∑', int='∫',
                ldots='…', cdots='⋯', dots='…', quad='  ', qquad='    ', ell='ℓ', hbar='ℏ', angle='∠', parallel='∥', perp='⊥', nabla='∇', prime='′')
_SYMBOLS['lambda'] = _SYMBOLS.pop('lambda_')
_NAMES = {'sin', 'cos', 'tan', 'ln', 'log', 'lg', 'exp', 'max', 'min', 'lim', 'cot', 'arcsin', 'arccos', 'arctan'}
_ESCAPE = str.maketrans({'&': '&amp;', '<': '&lt;', '>': '&gt;'})


def _run(text, upright=False):
    style = '<m:rPr><m:sty m:val="p"/></m:rPr>' if upright else ''
    return '<m:r>%s<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr><m:t xml:space="preserve">%s</m:t></m:r>' % (style, text.translate(_ESCAPE))


class _Latex:
    """The part of LaTeX that lab reports use, as Office Math."""

    def __init__(self, text):
        self.tokens = re.findall(r'\\[a-zA-Z]+|\\.|[{}_^]|\s+|[^\\{}_^\s]', text)
        self.at = 0

    def peek(self):
        while self.at < len(self.tokens) and self.tokens[self.at].isspace():
            self.at += 1
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def group(self):
        """One argument: {…} or a single token."""
        if self.peek() == '{':
            self.at += 1
            return self.sequence('}')
        return self.atom()

    def raw_group(self):
        self.peek()
        if self.at < len(self.tokens) and self.tokens[self.at] == '{':
            depth, start = 1, self.at + 1
            self.at += 1
            while self.at < len(self.tokens) and depth:
                depth += {'{': 1, '}': -1}.get(self.tokens[self.at], 0)
                self.at += 1
            return ''.join(self.tokens[start:self.at - 1])
        return ''

    def bracket(self):
        token = self.peek() or '.'
        self.at += 1
        return '' if token == '.' else token.lstrip('\\').translate(_ESCAPE)

    def sequence(self, end=None):
        out = []
        while True:
            token = self.peek()
            if token is None:
                if end:
                    raise ValueError('公式括号不成对')
                return ''.join(out)
            if token == end:
                self.at += 1
                return ''.join(out)
            base = self.atom()
            low = high = None
            while self.peek() in ('_', '^'):
                mark = self.tokens[self.at]
                self.at += 1
                if mark == '_':
                    low = self.group()
                else:
                    high = self.group()
            if low is not None and high is not None:
                base = '<m:sSubSup><m:e>%s</m:e><m:sub>%s</m:sub><m:sup>%s</m:sup></m:sSubSup>' % (base, low, high)
            elif low is not None:
                base = '<m:sSub><m:e>%s</m:e><m:sub>%s</m:sub></m:sSub>' % (base, low)
            elif high is not None:
                base = '<m:sSup><m:e>%s</m:e><m:sup>%s</m:sup></m:sSup>' % (base, high)
            out.append(base)

    def atom(self):
        token = self.peek()
        if token is None:
            raise ValueError('公式不完整')
        self.at += 1
        if token == '{':
            return self.sequence('}')
        if token in '}_^':
            raise ValueError('公式写法不对')
        if not token.startswith('\\'):
            return _run(token)
        name = token[1:]
        if name in ('frac', 'dfrac', 'tfrac'):
            top = self.group()
            return '<m:f><m:num>%s</m:num><m:den>%s</m:den></m:f>' % (top, self.group())
        if name == 'sqrt':
            degree = ''
            if self.peek() == '[':
                self.at += 1
                degree = self.sequence(']')
            hide = '' if degree else '<m:radPr><m:degHide m:val="1"/></m:radPr>'
            return '<m:rad>%s<m:deg>%s</m:deg><m:e>%s</m:e></m:rad>' % (hide, degree, self.group())
        if name in ('bar', 'overline'):
            return '<m:bar><m:barPr><m:pos m:val="top"/></m:barPr><m:e>%s</m:e></m:bar>' % self.group()
        if name in ('vec', 'hat', 'dot', 'tilde'):
            mark = {'vec': '\u20d7', 'hat': '\u0302', 'dot': '\u0307', 'tilde': '\u0303'}[name]
            return '<m:acc><m:accPr><m:chr m:val="%s"/></m:accPr><m:e>%s</m:e></m:acc>' % (mark, self.group())
        if name in ('text', 'mathrm', 'rm', 'operatorname', 'textbf', 'mathbf'):
            return _run(self.raw_group(), True)
        if name == 'left':              # brackets that grow with their content
            opening = self.bracket()
            inner = self.sequence('\\right')
            return ('<m:d><m:dPr><m:begChr m:val="%s"/><m:endChr m:val="%s"/></m:dPr><m:e>%s</m:e></m:d>'
                    % (opening, self.bracket(), inner))
        if name in ('displaystyle', 'limits', 'big', 'Big'):
            return ''
        if name in _NAMES:
            return _run(name, True)
        if name in _SYMBOLS:
            return _run(_SYMBOLS[name])
        if len(name) == 1 and not name.isalpha():
            return _run({',': ' ', ';': ' ', '!': '', ' ': ' '}.get(name, name))
        raise ValueError('公式里有不支持的写法：\\' + name)


def omml(latex):
    return ('<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
            ' xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">%s</m:oMath>' % _Latex(latex.strip()).sequence())


# --- charts ----------------------------------------------------------------
_PLOT = r'''
import json,sys
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
s=json.load(open(sys.argv[1],encoding='utf-8'))
plt.rcParams.update({'font.sans-serif':['Microsoft YaHei','SimSun'],'axes.unicode_minus':False,'font.size':10.5})
x,y=[float(v) for v in s['x']],[float(v) for v in s['y']]
f,a=plt.subplots(figsize=(5.6,3.7),dpi=200)
a.plot(x,y,'o',color='#1d6f63',ms=5,label='测量值')
if s.get('fit'):
    n=len(x);mx,my=sum(x)/n,sum(y)/n;k=sum((p-mx)*(q-my) for p,q in zip(x,y))/sum((p-mx)**2 for p in x);b=my-k*mx
    a.plot([min(x),max(x)],[k*min(x)+b,k*max(x)+b],'-',color='#c0803a',lw=1.4,label='拟合直线 y = %.4g x %s %.4g'%(k,'+' if b>=0 else '-',abs(b)))
a.set_xlabel(s.get('xlabel') or 'x');a.set_ylabel(s.get('ylabel') or 'y');a.grid(alpha=.3);a.legend(frameon=False);f.tight_layout();f.savefig(sys.argv[2])
'''


def draw_plot(spec, folder):
    data = json.loads(spec)
    x, y = _numbers(data.get('x'), 2), _numbers(data.get('y'), 2)
    if len(x) != len(y):
        raise ValueError('图里 x 和 y 的个数不一样')
    source, target = os.path.join(folder, 'plot.json'), os.path.join(folder, 'plot%d.png' % len(os.listdir(folder)))
    with open(source, 'w', encoding='utf-8') as handle:
        json.dump(data, handle)
    # The window's own environment has no matplotlib; the one it is built on has.
    python = os.path.join(sys.base_prefix, 'python.exe')
    done = subprocess.run([python, '-X', 'utf8', '-c', _PLOT, source, target], capture_output=True, timeout=90,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if done.returncode or not os.path.isfile(target):
        raise ValueError('图没画出来：%s' % done.stderr.decode('utf-8', 'replace').strip().split('\n')[-1][:120])
    return target, str(data.get('title') or '')


# --- Word ------------------------------------------------------------------
def build_report(path, title, info, content, sources, doubtful=(), find_image=None):
    """Write the file; returns the places the user still has to fill or check."""
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
    from docx.oxml import parse_xml
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    for section in doc.sections:
        section.page_width, section.page_height = Cm(21), Cm(29.7)
        section.left_margin = section.right_margin = Cm(2.8)
        section.top_margin = section.bottom_margin = Cm(2.5)

    def style(name, size, east, bold=False, before=0, after=0):
        st = doc.styles[name]
        st.font.name, st.font.size, st.font.bold, st.font.color.rgb = 'Times New Roman', Pt(size), bold, RGBColor(0, 0, 0)
        fonts = st.element.get_or_add_rPr().get_or_add_rFonts()
        for attribute in ('w:asciiTheme', 'w:hAnsiTheme', 'w:eastAsiaTheme', 'w:cstheme'):
            if fonts.get(qn(attribute)) is not None:
                del fonts.attrib[qn(attribute)]
        fonts.set(qn('w:ascii'), 'Times New Roman')
        fonts.set(qn('w:hAnsi'), 'Times New Roman')
        fonts.set(qn('w:eastAsia'), east)
        st.paragraph_format.space_before, st.paragraph_format.space_after = Pt(before), Pt(after)
        st.paragraph_format.line_spacing = 1.5
    style('Normal', 12, '宋体')
    style('Heading 1', 15, '黑体', True, 12, 6)
    style('Heading 2', 13, '黑体', True, 8, 4)
    style('Heading 3', 12, '黑体', True, 6, 2)
    notes = []

    def write(paragraph, text):
        for piece in re.split(r'(\$[^$\n]+\$|\*\*[^*]+\*\*)', text):
            if not piece:
                continue
            if piece.startswith('$') and len(piece) > 2:
                try:
                    paragraph._p.append(parse_xml(omml(piece.strip('$'))))
                    continue
                except ValueError as error:
                    notes.append('公式要手动改：%s（%s）' % (piece, error))
                    paragraph.add_run(piece).font.highlight_color = WD_COLOR_INDEX.YELLOW
                    continue
            bold = piece.startswith('**')
            piece = re.sub(r'`([^`]+)`', r'\1', piece.strip('*') if bold else piece)
            marks = [re.escape(BLANK)] + [r'(?<![\d.])%s(?![\d.])' % re.escape(d) for d in doubtful]
            for part in re.split('(%s)' % '|'.join(marks), piece):
                if part:
                    run = paragraph.add_run(part)
                    run.bold = bold or None
                    if part == BLANK or part in doubtful:
                        run.font.highlight_color = WD_COLOR_INDEX.YELLOW

    head = doc.add_paragraph()
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = head.add_run(title if '报告' in title else title + ' 实验报告')
    run.bold, run.font.size = True, Pt(18)
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn('w:eastAsia'), '黑体')
    info = {str(k): str(v or '').strip() for k, v in (info or {}).items()} or {}
    for key in ('课程', '姓名', '学号', '日期'):
        info.setdefault(key, '')
    items = list(info.items())
    grid = doc.add_table(rows=(len(items) + 1) // 2, cols=4)
    grid.style, grid.alignment = 'Table Grid', WD_TABLE_ALIGNMENT.CENTER
    for i, (key, value) in enumerate(items):
        cells = grid.rows[i // 2].cells
        cells[i % 2 * 2].text = key
        write(cells[i % 2 * 2 + 1].paragraphs[0], value or BLANK)
        if not value:
            notes.append('表头的「%s」' % key)
    doc.add_paragraph()

    folder = tempfile.TemporaryDirectory()
    figures = tables = 0
    lines = content.replace('\r\n', '\n').split('\n')
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line or re.fullmatch(r'[-*_]{3,}', line):
            continue
        if line.startswith('```'):
            block = []
            while i < len(lines) and not lines[i].strip().startswith('```'):
                block.append(lines[i])
                i += 1
            i += 1
            if line[3:].strip() != 'plot':
                for text in block:
                    doc.add_paragraph(text)
                continue
            try:
                picture, caption = draw_plot('\n'.join(block), folder.name)
            except (ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
                notes.append('有一张图没画出来：%s' % error)
                write(doc.add_paragraph(), '（图：%s）' % BLANK)
                continue
            figures += 1
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(picture, width=Cm(12.5))
            p = doc.add_paragraph('图 %d  %s' % (figures, caption))
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            continue
        image = re.fullmatch(r'!\[([^\]]*)\]\(([^)]+)\)', line)
        if image:
            found = find_image(image.group(2)) if find_image else None
            if not found:
                notes.append('没找到图片 %s' % image.group(2))
                continue
            figures += 1
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.add_run().add_picture(found, width=Cm(12.5))
            p = doc.add_paragraph('图 %d  %s' % (figures, image.group(1)))
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            continue
        if line.startswith('$$'):
            formula = line[2:]
            while not formula.rstrip().endswith('$$') and i < len(lines):
                formula += ' ' + lines[i].strip()
                i += 1
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            write(p, '$%s$' % formula.rstrip().removesuffix('$$').strip().replace('$', ''))
            continue
        if line.startswith('|'):
            rows = [line]
            while i < len(lines) and lines[i].strip().startswith('|'):
                rows.append(lines[i].strip())
                i += 1
            rows = [[c.strip() for c in r.strip('|').split('|')] for r in rows if not re.fullmatch(r'[|\s:\-]+', r)]
            width = max(len(r) for r in rows)
            tables += 1
            table = doc.add_table(rows=len(rows), cols=width)
            table.style, table.alignment = 'Table Grid', WD_TABLE_ALIGNMENT.CENTER
            for r, row in enumerate(rows):
                for c, text in enumerate(row):
                    p = table.cell(r, c).paragraphs[0]
                    p.alignment, p.paragraph_format.line_spacing = WD_ALIGN_PARAGRAPH.CENTER, 1.15
                    # A short table stays on one page, a long one at least keeps its head.
                    p.paragraph_format.keep_with_next = r < len(rows) - 1 and (len(rows) <= 15 or r == 0)
                    write(p, '**%s**' % text if r == 0 and text and '$' not in text and '*' not in text else text)
            doc.add_paragraph()
            continue
        heading = re.match(r'(#{1,6})\s+(.*)', line)
        if heading:
            text = re.sub(r'[*`$]', '', heading.group(2))
            if re.sub(r'\s', '', text) in (re.sub(r'\s', '', title), re.sub(r'\s', '', title) + '实验报告'):
                continue
            doc.add_heading(text, level=min(3, max(1, len(heading.group(1)) - (0 if re.search(r'^# ', content, re.M) else 1))))
            continue
        bullet = re.match(r'[-*+•]\s+(.*)', line)
        p = doc.add_paragraph(style='List Bullet') if bullet else doc.add_paragraph()
        if not bullet and not re.match(r'(?:\d+[.)、]|[(（]\d+[)）]|(?:表|图)\s*\d)', line):
            p.paragraph_format.first_line_indent = Pt(24)
        if re.match(r'(?:表|图)\s*\d', line) and len(line) < 40:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        write(p, bullet.group(1) if bullet else line)
    if sources:
        doc.add_heading('参考资料', level=1)
        for number, (name, url) in enumerate(sources, 1):
            doc.add_paragraph('[%d] %s. %s' % (number, name, url))
    doc.save(path)
    folder.cleanup()
    blanks = content.count(BLANK)
    if blanks:
        notes.append('正文和表格里有 %d 处「待填」' % blanks)
    if doubtful:
        notes.append('这些数字不是你给的、也不是算出来的，已标黄，请核对：%s' % '、'.join(doubtful))
    return notes
