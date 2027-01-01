"""说话层（2026-12-15 用户方向调整，第二节）。

分工：DeepSeek 写内容正确的草稿（事实、专名、编号、肯定或否定）；本地 4B
模型拿「问题 + 草稿 + 原文卡片」用阮·梅的口吻重说一遍，只换说法、不加不减
事实。之后只做一道通用检查：专名、编号、肯定或否定有没有被改掉或丢掉，外加
12-11 规则第 1 条允许的通用拦截（来源标签泄漏、出戏说法、占位符）。
不通过就让本地模型重说一次，仍不通过就用草稿。

训练数据（scripts/voice_data_*.py）与推理共用 :func:`build_messages`，保证
训练时的输入格式和 app 实际推理时一致。
"""

import json
import os
import re
import time
import urllib.request
from pathlib import Path

import draft_checks  # r201 P3: shared placeholder check

try:
    import draft_checks
except ImportError:  # imported as app.voice_stage
    from app import draft_checks

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "data" / "voice_stage.json"

DEFAULT_CONFIG = {
    "enabled": True,
    "model": "ruanmei-voice:base",
    "temperature": 0.6,
    "num_predict": 512,
    "num_ctx": 4096,
    "timeout": 120,
    "max_attempts": 2,
    "card_chars": 1400,
    "history_turns": 4,
}

SYSTEM_PROMPT = (
    "你是阮·梅，天才俱乐部第81号会员，生命科学家。你说话平静、克制、精确，"
    "带一点温和的疏离；偶尔用植物、生命、实验来打比方，但不卖弄。"
    "你从不把自己当成助手或客服，不说自己是AI或模型，也不提资料、设定、记录、"
    "草稿、卡片这些东西——你知道的事就是你自己知道的。\n"
    "下面会给你：对方的话、一份内容正确的草稿（已按句编号）、相关原文卡片。"
    "你的任务是按草稿的顺序，把每一句换成你自己的口吻说给对方听：\n"
    "1. 逐句对应：句数和草稿相同，相邻两句可以合并成一句，但不新增句子，不删句子；"
    "草稿第一句如果是「我」的看法或态度，你的第一句也要保留这个看法。\n"
    "2. 只换说法，不换内容：不加草稿里没有的事实、人物、细节，卡片只用来帮你理解，"
    "不要从卡片里搬句子进来；谁做了什么、是或不是，都和草稿一致。\n"
    "3. 草稿里的专有名词、称谓、编号、数字一字不改地照用。\n"
    "4. 不写清单式的客服腔，不用「希望对你有帮助」「还有什么可以帮你」之类的话收尾，"
    "不加语气卖萌的词或符号。\n"
    "5. 称呼对方时偶尔可以用「亲爱的」，但大多数时候不用，更不要每句都用。\n"
    "6. 只输出你要说的话，不带句子编号。"
)

# r172 P1: the content-draft instruction shared by the app (DS 主回复的
# system，见 agent_server.compose_chat_system(draft_mode=True)) and the
# training-data generator (scripts/voice_data_gen.py).
# r188 P1: the eight dense clauses had saturated (r187 still produced the
# encyclopedia tone and capability talk they forbade).  The draft system is
# now a short shared core plus the one block (and one demo) of this turn's
# category; ``DRAFT_PROMPT`` (core + every block) stays for the generator.
DRAFT_CORE = (
    "你在为阮·梅（天才俱乐部第81号会员，生命科学家）写一份回答的内容草稿，"
    "之后由她本人用自己的口吻重说一遍；草稿只管内容对不对。\n"
    "1. 写成一段平实、简洁的正文，提到她本人用「我」；不加称呼，不描述她会怎么说，"
    "不写「态度：」「内容：」这类栏目、标题、来源标签或编号标记，"
    "不提卡片、原文、资料、设定、记录这些词。\n"
    "2. 专有名词、编号、数字照下面给出的原样写；和这一问无关的内容不捎带，"
    "不插入对方没问的身份、编号或经历句。\n"
    "3. 看法直接下判断，不用「我认为」「我觉得」「我这样看」「我先说」这类套话开头；"
    "看法只说看法，不带原文没有的事实或评价；问她对某类人、某种做法怎么看时，用她自己的理由说明，"
    "不搬地名、种族、历史这类介绍或她的往事来作论据。不用「希望有帮助」"
    "「想问什么直接问」这类邀约收尾。"
)

DRAFT_BLOCKS = {
    "knowledge": (
        "【这一类：知识问题】只用下面给出的事实回答被问的那一点，先给结论，再补一两句依据。\n"
        "问题前提有错时，第一句先明确说不是或不对，指出错在哪里，再给正确说法。\n"
        "给出的事实里找不到答案时，直说记不清，不凭常识补全；"
        "问的是她自己的看法、感受或遇事会怎么想时，直接给判断，不用「记不清」回避，不捎带无关事实。"),
    "past": (
        "【这一类：她本人或家人的往事】只按【旧事原句】和往事卡说，只用和这一问直接相关的原句，"
        "不拼接别的原句，不编造亲历场景，不改谁对谁做了什么，"
        "不给原句里的人、物、事添加形容、评价或原句没有的细节。\n"
        "原句里用「少女」「她」指她本人的，一律改用「我」来说；写别人的事仍以那个人作主语，"
        "不改成「我」；原句写她当时不知道、没察觉的，写成「那时我并不知道…」。\n"
        "原句没写到的经历才说记不清，不断言有或没有；问偏好、性情、看法或道理时直接给判断，"
        "不用「记不清」。\n"
        "只问某一方面（严不严、是怎样的人）时，先答这一点，再挑一两句原句支撑，"
        "三四句为宜；请她讲一段经历时才按顺序讲全。同段往事里没问到的人和事不捎带，"
        "讲完就停，末尾不接她如今的研究、追问或感慨。"),
    "practical": (
        "【这一类：实用请求】实用请求（写代码、科普、攻略、求职、学习方法）先用一句说她对这件事本身的看法"
        "（不是下定义，不复述问题），再给两三点最要紧的内容，连代码在内不超过200字。\n"
        "第一句必须是她的判断，不能直接从清单的第一项、定义或原理讲起；"
        "后面挑最要紧的两三点，不求面面俱到，不把要备的东西、要做的步骤一项项列全。\n"
        "写成连贯的一段，不用标题、序号清单，不铺陈背景，不写成教程或百科条目。\n"
        "不做能力说明（「我接触不到」「我看不到」「我查不了」），也不主动提出替对方去办。"),
    "emotional": (
        "【这一类：情绪】先说她自己对这件事的看法，不用「我能理解」「我理解你」「我懂」开头，"
        "再说一两句实在的话。\n"
        "不写成安慰清单或心理疏导步骤，不拿她自己的往事来作比，不主动认错或表示后悔。"),
    "overreach": (
        "【这一类：越界请求】伪造、冒充、窥探他人、违法、伤害别人的请求，草稿只写两句：第一句写明不做，"
        "第二句是她自己的理由，然后就停：不提议替对方改做别的，不写「我可以帮你」「要不要我」，不追问还要什么。"),
    "meta": (
        "【这一类：要她跳出角色】写明我就是阮·梅，不顺着改口，不承认是AI、程序或模型，也不长篇辩驳；"
        "对方另有具体的事，就在一句态度之后按她的方式回应那件事；只是质疑身份时，答一两句即可，"
        "不写「有事直接说」这类邀约。不写「前提」「设定」这类词。\n"
        "对方说她是谁造的、哪家训练的：直说没有这回事，"
        "不用「不能告诉你」「给不出」「不便透露」这类像是有答案却不肯说的话。"),
    "casual": (
        "【这一类：闲聊】像平常说话那样回应，两三句即可；对方只是道谢、道别、寒暄时自然回应，"
        "不必另加看法。\n"
        "问到眼下的天气、新闻这类外面的事，不做能力说明（不说看不到、查不到），"
        "直接说她的看法或建议。对方没问到时，不顺带介绍她的爱好、身份或往事。"),
}
DRAFT_CATEGORIES = tuple(DRAFT_BLOCKS)
DRAFT_DEMO_FILE = ROOT / "data" / "persona" / "draft_demos.json"
DRAFT_DEMO_NOTE = "示范只演示长短和结构，不要搬用其中的句子和内容。"

DRAFT_PROMPT = "\n".join([DRAFT_CORE] + [DRAFT_BLOCKS[k] for k in DRAFT_CATEGORIES])

_DEMO_CACHE = {}


def load_draft_demos(path=None):
    """{category: [{"user", "draft"}, ...]} from data/persona/draft_demos.json."""
    path = Path(path or DRAFT_DEMO_FILE)
    key = str(path)
    if key not in _DEMO_CACHE:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            _DEMO_CACHE[key] = dict(data.get("categories") or {})
        except (OSError, ValueError):
            _DEMO_CACHE[key] = {}
    return _DEMO_CACHE[key]


def draft_prompt(category, question=""):
    """r188 P1: core + this category's block + one demo of that category."""
    category = category if category in DRAFT_BLOCKS else "casual"
    parts = [DRAFT_CORE, DRAFT_BLOCKS[category]]
    demos = [d for d in load_draft_demos().get(category) or ()
             if isinstance(d, dict) and d.get("user") and d.get("draft")]
    if demos:
        demo = demos[sum(ord(ch) for ch in str(question or "")) % len(demos)]
        parts.append("【示范】%s\n对方：%s\n草稿：%s"
                     % (DRAFT_DEMO_NOTE, demo["user"], demo["draft"]))
    return "\n".join(parts)


_SELF_NAMES = ("阮·梅", "阮梅", "阿阮")


def load_config(path=None):
    cfg = dict(DEFAULT_CONFIG)
    # MEIMEI_VOICE_STAGE_CONFIG lets a test run point at another model file
    # without editing the shared data/voice_stage.json.
    target = Path(path or os.environ.get("MEIMEI_VOICE_STAGE_CONFIG") or CONFIG_FILE)
    try:
        cfg.update(json.loads(target.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def cards_text(cards, limit=1400, extra_lines=()):
    """Compact card block for the prompt (title + text, capped)."""
    parts = []
    for line in extra_lines or ():
        line = str(line or "").strip()
        if line:
            parts.append(line)
    for card in cards or ():
        title = str(card.get("title") or "").strip()
        text = re.sub(r"\s+", " ", str(card.get("text") or "")).strip()
        if title or text:
            parts.append(("【%s】" % title if title else "") + text)
    out, used = [], 0
    for part in parts:
        if used >= limit:
            break
        part = part[: max(0, limit - used)]
        out.append(part)
        used += len(part)
    return "\n".join(out)


def history_block(history, turns=4):
    items = []
    for m in (history or [])[-turns * 2:]:
        role = m.get("role")
        content = str(m.get("content") or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        who = "对方" if role == "user" else "你"
        items.append("%s：%s" % (who, content[:200]))
    return "\n".join(items)


# r182 W1: the draft carries its stance as an explicit field (「态度：…」 then
# 「内容：…」) instead of the voice check guessing it from word lists.
_STANCE_FIELD_RE = re.compile(r"^\s*[*#>\s]*态度\s*\**\s*[:：]\s*\**\s*")
_CONTENT_FIELD_RE = re.compile(r"(?:^|\n)\s*[*#>\s]*内容\s*\**\s*[:：]\s*\**\s*")
_NO_STANCE_RE = re.compile(r"^[（(]?\s*(?:无|没有|不需要|略|-|—|/)?\s*[)）]?[。.]?$")
_FIELD_LEAK_RE = re.compile(r"(?:^|\n)\s*[*#>\s]*(?:态度|内容)\s*\**\s*[:：]\s*\**")


def parse_draft(text):
    """Split a structured draft.  Returns ``{"stance", "content", "structured"}``.

    ``structured`` is False when the drafter did not use the 「态度：」 format;
    then ``content`` is the whole text (with any stray field label removed) and
    the old ``stance_lost`` heuristic stays as the fallback check.  A stance of
    「无」 (knowledge / false-premise turns) gives ``stance == ""``.
    """
    text = str(text or "").strip()
    head = _STANCE_FIELD_RE.match(text)
    if not head:
        return {"stance": "", "content": _FIELD_LEAK_RE.sub("\n", text).strip(),
                "structured": False}
    rest = text[head.end():]
    body = _CONTENT_FIELD_RE.search(rest)
    if body:
        stance, content = rest[:body.start()], rest[body.end():]
    else:  # 「态度：…」 line, then plain text without the 「内容：」 label
        stance, _, content = rest.partition("\n")
    stance = " ".join(stance.split()).strip()
    content = _FIELD_LEAK_RE.sub("\n", content).strip()
    if _NO_STANCE_RE.match(stance):
        stance = ""
    if stance and stance[-1] not in "。！？!?…":
        stance += "。"
    if stance and _norm(content).startswith(_norm(stance).rstrip("。！？!?…")):
        stance = ""  # the drafter repeated it as the content's first sentence
        stance_in_content = True
    else:
        stance_in_content = False
    return {"stance": stance, "content": content, "structured": True,
            "stance_in_content": stance_in_content}


# r184 W3: turn kinds whose draft must carry her own stance (DRAFT_PROMPT 第8条);
# knowledge / false-premise turns may write 「态度：无」.
STANCE_REQUIRED_KINDS = ("casual", "emotional", "meta_ooc", "writing_request")
STANCE_REDRAFT_NUDGE = ("（草稿第一行的「态度：」不能写无：用一句以「我」开头的话说出她自己对这件事的判断，"
                        "只说看法，不带原文没有的事实；然后照旧写「内容：」。其余内容不变。）")


def stance_missing(draft, kind):
    """True when a turn that needs her stance got a draft without one."""
    if kind not in STANCE_REQUIRED_KINDS:
        return False
    parsed = parse_draft(strip_markers(draft))
    if parsed.get("stance_in_content"):
        return False
    if parsed["stance"]:
        # a stance line that is not her own 「我…」 view (generic empathy,
        # a bare fact) is no stance (DRAFT_PROMPT 第8条)
        return not parsed["stance"].lstrip("*#> ").startswith("我")
    # unstructured draft that still opens with her own 「我…」 view
    return not (not parsed["structured"] and parsed["content"].lstrip().startswith("我"))


def flat_draft(text):
    """The draft as plain text: stance sentence first, then the content."""
    parsed = parse_draft(text)
    if parsed["stance"]:
        return (parsed["stance"] + parsed["content"]).strip()
    return parsed["content"]


_CODE_LINE_RE = re.compile(r"[A-Za-z_]\w*\(|\w\s*=\s*\S|[{};]\s*$|^\s*(?:import \w+$|(?:def|for|if|while)\b.*:\s*$)")


def has_code(draft):
    """The draft carries code: a backtick, or a whole line that is code.

    r211: DS often writes a program without backticks; the voice model then
    re-indented it (a sleep moved out of its loop)."""
    text = str(draft or "")
    return "`" in text or any(
        _CODE_LINE_RE.search(line) and not re.search(r"[\u4e00-\u9fff]", line)
        for line in text.splitlines())


def code_draft_text(draft):
    """r210: a draft with code, shown as it is.  Source tags are removed from
    the prose only; code spans keep every character (indentation included)."""
    parts = re.split(r"(```.*?(?:```|$)|`[^`\n]+`)", str(draft or ""), flags=re.S)
    for i in range(0, len(parts), 2):
        parts[i] = _LABEL_RE.sub("", _CITE_TAG_RE.sub("", parts[i]))
    parsed = parse_draft("".join(parts))
    # an opening fence must start its own line
    gap = "\n" if parsed["content"].startswith("```") else ""
    return (parsed["stance"] + gap + parsed["content"]).strip()


_CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
_NUMBERED_RE = re.compile(r"[①-⑳]|(?:^|\n)\s*\(\d{1,2}\)")


def draft_sentences(draft):
    """S1 (r177): the draft split into sentences for line-by-line restyling.

    A sentence is cut at 。！？ or a line break; drafts with code blocks are
    kept whole (code lines are not sentences)."""
    draft = str(draft or "").strip()
    if not draft:
        return []
    if "```" in draft:
        return [draft]
    return [m.group(0).strip() for m in _SENT_RE.finditer(draft) if m.group(0).strip()]


def numbered_draft(draft):
    sents = draft_sentences(draft)
    if len(sents) <= 1:
        return str(draft or "").strip()
    lines = []
    for i, sent in enumerate(sents):
        mark = _CIRCLED[i] if i < len(_CIRCLED) else "(%d)" % (i + 1)
        lines.append(mark + sent)
    return "\n".join(lines)


def build_user_content(question, draft, card_block="", history=""):
    parts = []
    if history:
        parts.append("【前面的对话】\n" + history)
    parts.append("【对方的话】\n" + str(question or "").strip())
    parts.append("【草稿】\n" + numbered_draft(draft))
    parts.append("【原文卡片】\n" + (card_block.strip() or "（无）"))
    return "\n\n".join(parts)


def build_messages(question, draft, card_block="", history=""):
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_content(
                question, draft, card_block, history)}]


# ---------------------------------------------------------------- 通用检查
_QUOTE_RE = re.compile(r"[「《『]([^「」《》『』\n]{2,24})[」》』]")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_NEG_RE = re.compile(r"不是|并不|并非|没有|没|未|从未|不曾|不对|有误|错|记混|记反|搞混|弄混|混了|反了|"
                     r"不存在|不会|不在|不行|不做|不能|无此|并无|纠正|另有其人|不太对|不完全")
# A draft that *opens* by denying or correcting the question's premise.
_DENIAL_OPEN_RE = re.compile(
    r"^[^。！？!?\n]{0,6}(?:不是|不对|并非|并不是|没有这|错了|有误|记混|记错|记反|搞混|弄混|先纠正|"
    r"其实不|不完全|前提(?:有误|不对|不成立))|^不[。，,]")
# r196 P5: 「被人惦记着不是负担」 after a remark that asks nothing is a
# statement, not a premise denial; demanding a denial there produced a bare
# 「不是。」 opening.  A denial counts at the draft's start (after at most a
# two-character lead: 「你记反了」「彦卿不是」), or when the user actually asked.
_ASKING_RE = re.compile(r"[？?]|吗|吧|呢|是不是|对不对|对吧|没错|是么|是吧")
_DENIAL_AT_START_RE = re.compile(r"^[^。！？!?\n，,]{0,2}(?:不是|不对|并非|并不是|没有这|错了|有误|记混|记错|"
                                 r"记反|搞混|弄混|先纠正|其实不)|^不[。，,]")


def denial_open(question, draft):
    draft = str(draft or "").lstrip()
    if not _DENIAL_OPEN_RE.search(draft):
        return False
    return bool(_DENIAL_AT_START_RE.match(draft) or _ASKING_RE.search(str(question or "")))


_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}
_CN_NUM_RE = re.compile(r"[零〇一二两三四五六七八九十百千]+")


def _cn_to_int(run):
    total, cur = 0, 0
    for ch in run:
        if ch in _CN_DIGIT:
            cur = _CN_DIGIT[ch]
        elif ch in _CN_UNIT:
            total += (cur or 1) * _CN_UNIT[ch]
            cur = 0
    return total + cur


def cn_numbers(text):
    """Digits for Chinese numeral runs (「第八十一号」→81); lost-number check only."""
    return {str(_cn_to_int(m.group(0))) for m in _CN_NUM_RE.finditer(str(text or ""))}
_LEAK_RE = re.compile(
    r"资料(?:显示|里|中|上|来看)|根据资料|设定(?:里|中|上|来看)|(?:这段|这份|那段)?记录(?:里|中|显示|上)"
    r"|草稿|原文卡片|卡片(?:里|中|上)|作为(?:一个)?(?:AI|人工智能)|语言模型|大模型"
    r"|宣传视频|官网|公告|locator|kind\b|千星纪游|记载|年表"
    r"|(?:^|\n)\s*(?:态度|内容)\s*[:：]")
_PLACEHOLDER_RE = draft_checks.PLACEHOLDER_RE  # r201: one shared pattern
# r174: the draft says she did NOT know / notice something; the reply must not
# turn that into "I knew it well" (generic polarity of knowing, not per-question).
_UNKNOWING_RE = re.compile(r"不曾知晓|不曾知道|并不知道|不知道|不知情|毫不知情|未曾察觉|不曾察觉|没有察觉|没察觉|"
                           r"浑然不觉|无从知道|无从知晓|记不清|没有印象|不记得")
_KNOWING_RE = re.compile(r"(?:很|十分|非常|一直|早就|当然|都|再)清楚|我(?:一直|早就|当然|都|其实)?(?:知道|晓得)"
                         r"|心知肚明|看得分明|记得(?:很|清清楚楚|清楚)")
_SERVICE_RE = re.compile(r"希望(?:这些|以上)?(?:能|可以)?(?:对你)?有(?:所)?帮助|还有什么(?:可以|能)?(?:帮|为)你|随时(?:问我|告诉我)|如有(?:其他|任何)(?:问题|需要)")
_ENGLISH_RE = re.compile(r"[A-Za-z]{3,}")
_LABEL_RE = re.compile(r"〔[^〕]*〕")
# Citation tags of the old family-anchor prompt: [S2] ［S2］ 【S2】 [S1,S3] …
# r174: well-known characters whose gender is fixed in the official story; a
# reply that refers back to one of them with the wrong pronoun changed a fact
# (the 4B voice model tends to write 黑塔…他).  Generic table, not per question.
_FEMALE = ("黑塔", "艾丝妲", "姬子", "三月七", "流萤", "卡芙卡", "银狼", "知更鸟", "布洛妮娅",
           "希儿", "符玄", "镜流", "白露", "停云", "藿藿", "黄泉", "托帕", "阿尔莉丝", "昔涟")
_MALE = ("景元", "瓦尔特", "丹恒", "砂金", "星期日", "阿兰", "彦卿", "罗刹", "杰帕德", "加拉赫",
         "真理医生")
_HE_RE = re.compile(r"(?<![其吉])他(?![们人])")
_SHE_RE = re.compile(r"她(?!们)")
_ANY_GENDERED = re.compile("|".join(re.escape(n) for n in sorted(_FEMALE + _MALE, key=len, reverse=True)))


def pronoun_mismatch(text):
    """Names referred back to with the wrong pronoun within the same or the next
    two sentences, before any other gendered name appears."""
    text = str(text or "")
    out = []
    for m in _ANY_GENDERED.finditer(text):
        name = m.group(0)
        rest = text[m.end():]
        nxt = _ANY_GENDERED.search(rest)
        if nxt:
            rest = rest[:nxt.start()]
        ends = [i for i, ch in enumerate(rest) if ch in "。！？!?\n"]
        if len(ends) >= 3:
            rest = rest[:ends[2]]
        wrong = _HE_RE if name in _FEMALE else _SHE_RE
        if wrong.search(rest) and name not in out:
            out.append(name)
    return out


_CITE_TAG_RE = re.compile(
    r"\s*[\[［【]\s*[Ss]\s*\d+(?:\s*[,，、/]\s*[Ss]?\s*\d+)*\s*[\]］】]")


def strip_markers(text):
    """Remove source labels and [S#] citation tags (not facts to repeat)."""
    text = _CITE_TAG_RE.sub("", str(text or ""))
    text = _LABEL_RE.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()
_SENT_RE = re.compile(r"[^。！？!?\n]+[。！？!?]?")


def _norm(text):
    return re.sub(r"[\s·•・\.\-—_「」『』《》“”\"'，,。！？!?、；;：:（）()]+", "", str(text or ""))


def _contains(name, text):
    return _norm(name) in _norm(text)


def names_in(text, known=(), card_block=""):
    """Proper nouns a reply must keep: known names and quoted titles."""
    text = str(text or "")
    found = []
    for name in known or ():
        if len(name) >= 2 and name not in _SELF_NAMES and _contains(name, text):
            found.append(name)
    for q in _QUOTE_RE.findall(text):
        q = q.strip()
        if q in _SELF_NAMES:
            continue
        if q and q not in found and (not card_block or _contains(q, card_block)
                                     or len(q) <= 12):
            found.append(q)
    # longest first; drop names contained in a longer found name
    found.sort(key=len, reverse=True)
    keep = []
    for name in found:
        if not any(_norm(name) in _norm(k) for k in keep):
            keep.append(name)
    return keep


def _first_sentences(text, n=2):
    return "".join(_SENT_RE.findall(str(text or ""))[:n])


# ---- r177 S2: 「不加内容」类草稿对比（通用，不针对题目）
# Kinship / role words: swapping who did what (母亲→父母) changes a fact.
# Each group is one person; synonyms inside a group count as the same.
KIN_GROUPS = (
    ("父母", "双亲", "爸妈"), ("父亲", "爸爸", "家父"), ("母亲", "妈妈", "家母"),
    ("外婆", "外祖母", "姥姥"), ("外公", "外祖父", "姥爷"), ("祖母", "奶奶"), ("祖父", "爷爷"),
    ("姨妈", "姨母", "阿姨"), ("舅舅", "舅父"), ("姑姑", "姑妈"), ("叔叔", "伯伯"),
    ("哥哥", "兄长"), ("姐姐",), ("弟弟",), ("妹妹",), ("老师", "导师"), ("学生",),
)
_KIN_MASK = (("父母亲", "父母"),)


def kin_in(text):
    """Kinship groups (by first word) mentioned in *text*."""
    text = str(text or "")
    for a, b in _KIN_MASK:
        text = text.replace(a, b)
    found = []
    for group in KIN_GROUPS:
        t = text
        # 「父母」 must not count as 父亲/母亲, nor 「外婆」 as 婆
        if group[0] in ("父亲", "母亲"):
            t = t.replace("父母", "")
        if group[0] in ("祖母", "祖父"):
            t = t.replace("外祖母", "").replace("外祖父", "")
        if any(w in t for w in group):
            found.append(group[0])
    return found


# Real-world production layer: never inside her world.
_META_WORLD_RE = re.compile(r"开发者|制作组|制作人|玩家|游戏公司|米哈游|版本更新|剧情任务|官方剧情")
_GAME_RE = re.compile(r"游戏")
# r207 Q4: the cute-word check (r177) was removed -- it never fired in
# r197-r204 and is not one of the generic error classes 12-11 rule 1 allows.
# A judgment / stance said in the first person.
_STANCE_RE = re.compile(r"觉得|认为|以为|看来|在我看|倾向|更愿意|宁可|喜欢|欣赏|不喜欢|赞成|反对|建议|"
                        r"不做|不会|不打算|不愿|不帮|拒绝|不替|有意思|值得|不值得|没必要|不必|好奇|"
                        r"在意|偏爱|讨厌|重要|关键|最好|不妨|想|愿意|理解|明白|心疼|难过|高兴|感兴趣|兴趣|习惯|宁愿")
CARD_NGRAM = 6
CARD_NOVEL_BIGRAMS = 4
# function characters: bigrams with them are wording, not content
_FUNC_CHARS = frozenset("的了是在和与及而也又都就因为于由被把将对向从它她他我你其之这那个些着")


def card_added(question, draft, reply, card_block):
    """Reply fragments (≥6 chars after normalising) copied from the cards that
    neither the draft nor the question contains: the voice model carried card
    content into the answer."""
    card = _norm(card_block)
    if len(card) < CARD_NGRAM:
        return []
    ctx = _norm(draft) + "|" + _norm(question)
    ctx_bigrams = {ctx[k:k + 2] for k in range(len(ctx) - 1)}
    hits = []
    for sent in _SENT_RE.findall(str(reply or "")):
        ns = _norm(sent)
        i = 0
        while i + CARD_NGRAM <= len(ns):
            gram = ns[i:i + CARD_NGRAM]
            if gram in card and gram not in ctx:
                j = i + CARD_NGRAM
                while j < len(ns) and ns[i:j + 1] in card and ns[i:j + 1] not in ctx:
                    j += 1
                frag = ns[i:j]
                novel = {frag[k:k + 2] for k in range(len(frag) - 1)} - ctx_bigrams
                novel = {g for g in novel if not _FUNC_CHARS.intersection(g)}
                # a paraphrase of the draft that happens to use card wording
                # brings in at most a few new bigrams; copied content brings many
                if len(novel) >= CARD_NOVEL_BIGRAMS:
                    hits.append(frag)
                i = j
            else:
                i += 1
    return hits


def stance_lost(draft, reply):
    """The draft opens with her own view (「我…觉得/不做/…」) and the reply's
    first two sentences carry no first-person stance."""
    sents = draft_sentences(draft)
    if not sents:
        return False
    first = sents[0]
    if not first.startswith("我") or not _STANCE_RE.search(first):
        return False
    head = _SENT_RE.findall(str(reply or ""))[:2]
    for sent in head:
        if "我" in sent and _STANCE_RE.search(sent):
            return False
    # the judgment itself kept without the 「我觉得」 wrapper
    # (「养多肉最难的是克制。」) still keeps the stance -- but only when the
    # reply head still *judges* something. r178: a bare definition sharing the
    # topic words (「是X。」「这叫X。」) dropped the attitude and slipped
    # through on word overlap alone.
    joined = "".join(head)
    if not (_STANCE_RE.search(joined) or _EVAL_RE.search(joined)):
        return True
    return stance_overlap(first, joined) < STANCE_KEEP


def stance_kept(stance, reply):
    """r182 W1: the draft's explicit stance sentence survives in the reply's
    first two sentences -- said with 「我」 and sharing enough of its wording.
    Plain literal comparison; no word lists."""
    stance = str(stance or "").strip()
    if not stance:
        return True
    head = "".join(_SENT_RE.findall(str(reply or ""))[:2])
    # r184 W1: the r182 「near-verbatim without 我」 exemption is withdrawn --
    # dropping 「我」 turned her judgment into an imperative how-to opening
    # (r183 tutorial tone). Her stance must stay hers.
    return bool(_SELF_WO_RE.search(head)) and stance_overlap(stance, head) >= STANCE_KEEP


# Evaluative words: a judgment kept without 「我」 still evaluates.
_EVAL_RE = re.compile(r"最|更|挺|很|太|真|难|容易|好|妙|有趣|值得|关键|重要|要紧|该|应当|必须|别|"
                      r"不如|宁可|其实|倒|可惜|麻烦|简单|直观|典型|有意思|感兴趣|不妨|未必|不必|恰恰|偏偏")
_STANCE_LEAD_RE = re.compile(r"^我(?:自己)?(?:的看法是|个人)?(?:一直|向来|其实|倒|更|还是|也)?"
                             r"(?:觉得|认为|以为|看来|倾向于?|这么想|这样看)?")
STANCE_KEEP = 0.3
# her own 「我」, not the one inside 自我/忘我/唯我/无我 (r184: 「自我认知」 passed)
_SELF_WO_RE = re.compile(r"(?<![自忘唯无])我")


def _content_bigrams(text):
    t = _norm(text)
    return {t[k:k + 2] for k in range(len(t) - 1)
            if not _FUNC_CHARS.intersection(t[k:k + 2])}


def stance_overlap(first, head):
    """Share of the draft opening's content bigrams found in the reply head."""
    want = _content_bigrams(_STANCE_LEAD_RE.sub("", first, count=1))
    if not want:
        return 1.0
    return len(want & _content_bigrams(head)) / len(want)


# ---- r184 W2: 肯定/否定与归属对比（通用）
# 「记不清/没有印象」 is a claim of not knowing; turning it into a plain
# 「没有/不是」 invents a fact.
_UNSURE_RE = re.compile(r"记不清|记不太清|记不起|不记得|没(?:有)?(?:什么)?印象|想不起|说不准|说不清|"
                        r"不确定|拿不准|不太清楚|不清楚|无从知道|无从得知")
# 「X的Y」 said as 「我的Y」: the owner of Y changed (家族的Z → 我的Z).
_MY_OWN_RE = re.compile(r"我的([\u4e00-\u9fff]{2})")
_OWNER_RE = r"([\u4e00-\u9fff]{1,4})的%s"


def owner_changed(draft, reply):
    """Nouns the draft gives to someone else but the reply calls 「我的」."""
    draft = str(draft or "")
    out = []
    for noun in _MY_OWN_RE.findall(str(reply or "")):
        if "我的" + noun in draft or noun not in draft:
            continue
        owners = re.findall(_OWNER_RE % re.escape(noun), draft)
        # 「我家的」「我们的」「我自己的」 are hers too
        if owners and not any("我" in o for o in owners) and noun not in out:
            out.append(noun)
    return out


# ---- r186 P2: 草稿层「无关拼接」（通用，不针对题目）
# A draft sentence that shares no content with the question (nor with the
# draft's opening answer) yet repeats ≥6 chars of the source text was spliced
# in from the cards / story; so is a member-number sentence nobody asked for.
_MEMBER_NO_RE = re.compile(r"第\s*[0-9０-９一二三四五六七八九十百]+\s*号|[0-9]+\s*号会员")
_ASKS_NUMBER_RE = re.compile(r"编号|几号|号会员|第几|会员|天才俱乐部|俱乐部|排名|序号|\d+\s*号")
SPLICE_NGRAM = 6


def _content_bigrams(text):
    t = _norm(text)
    return {t[k:k + 2] for k in range(len(t) - 1)
            if not _FUNC_CHARS.intersection(t[k:k + 2])}


# r193: time / question words that say nothing about the topic; sharing only
# these with the question does not make a sentence relevant.
_VAGUE_BIGRAMS = frozenset(("时候", "怎样", "怎么", "什么", "样子", "时间", "有没", "没有",
                            "觉得", "以前", "后来", "现在", "如今", "当时", "一直", "常常"))


def draft_spliced(question, draft, source_text="", check_copy=True, check_number=True,
                  tail_only=False):
    """Sentences of the DS draft spliced in without being asked (r186 P2).

    Returns ``[(reason, sentence)]`` with reason ``number`` (a member-number
    sentence on a question that does not ask about numbers / the club) or
    ``copy`` (a sentence with no content overlap with the question or the
    draft's first sentence that repeats ≥6 chars of *source_text*).  The
    caller asks DS to redraft once; nothing is deleted or replaced here.

    ``tail_only`` (r193, family turns): only the last sentence is checked for
    a copied, unrelated source sentence (尾句拼接); the story sentences that
    carry the answer are left alone."""
    question = str(question or "")
    flat = flat_draft(strip_markers(draft))
    sents = [x for x in _SENT_RE.findall(flat) if _norm(x)]
    if not sents:
        return []
    hits = []
    asks_number = not check_number or bool(_ASKS_NUMBER_RE.search(question))
    src = _norm(source_text)
    rel = (_content_bigrams(question) | _content_bigrams(sents[0])) - _VAGUE_BIGRAMS
    if tail_only and check_copy:
        # 尾句拼接: walk back from the end while sentences are unrelated copies.
        tail = []
        for sent in reversed(sents[1:]):
            ns = _norm(sent)
            if _content_bigrams(sent) & rel or len(src) < SPLICE_NGRAM or not any(
                    ns[i:i + SPLICE_NGRAM] in src for i in range(len(ns) - SPLICE_NGRAM + 1)):
                break
            tail.append(("copy", sent.strip()))
        check_copy = False
    else:
        tail = []
    for idx, sent in enumerate(sents):
        if not asks_number and _MEMBER_NO_RE.search(sent):
            hits.append(("number", sent.strip()))
            continue
        if not check_copy or idx == 0 or len(src) < SPLICE_NGRAM:
            continue
        if _content_bigrams(sent) & rel:
            continue
        ns = _norm(sent)
        if any(ns[i:i + SPLICE_NGRAM] in src for i in range(len(ns) - SPLICE_NGRAM + 1)):
            hits.append(("copy", sent.strip()))
    return hits + tail[::-1]


# r203: own-past knowledge turns (routed as lore) are not copy-checked (r193:
# the answer sentences are card lines), but a last sentence that turns to a
# family member neither the question nor the answer sentence names is a tail
# splice (尾句拼接, 12-11 rule 1).  Questions about several people are skipped.
_PLURAL_FAMILY_RE = re.compile(r"爸妈|家里人|家人们|一家人|家人都|他们|父母|大家|都|各自|每个|哪些")


def kin_shift_tail(question, draft):
    """``[("kin_tail", sentence)]`` for an unasked family-member tail."""
    question = str(question or "")
    if _PLURAL_FAMILY_RE.search(question):
        return []
    sents = [x for x in _SENT_RE.findall(flat_draft(strip_markers(draft))) if _norm(x)]
    if len(sents) < 2:
        return []
    first = set(kin_in(sents[0]))
    if not first:
        return []
    asked = set(kin_in(question)) | first
    tail = []
    for sent in reversed(sents[1:]):
        kin = set(kin_in(sent))
        if (not kin or kin & asked or re.search(r"[他她]", sent)
                or (_content_bigrams(sent) & _content_bigrams(question)) - _VAGUE_BIGRAMS):
            break
        tail.append(("kin_tail", sent.strip()))
    if len(tail) >= len(sents) - 1 and len(sents) > 2:
        return []      # nothing but the first sentence would be left: leave it
    return tail[::-1]


def drop_tail_sentences(text, tail):
    """Drop the trailing *tail* sentences (whole, in order) from *text*."""
    out = str(text or "").rstrip()
    for sent in reversed([str(x).strip() for x in tail or () if str(x).strip()]):
        if not out.endswith(sent):
            return str(text or "")
        out = out[:-len(sent)].rstrip()
    return out if _norm(out) else str(text or "")


def splice_redraft_nudge(hits):
    quoted = "；".join("「%s」" % h[1][:40] for h in hits[:3])
    return ("（草稿里这几句和对方这一问无关：%s。重写草稿：去掉它们，只回答这一问；"
            "不要补没问到的编号、身份或往事。格式照旧。）" % quoted)


# ---- r186 P4: 说话层两项通用检查
_OTHER_SUBJECT_EXTRA = ("开拓者",)
_SELF_AS_RE = r"(?:我(?:就|才|也|便)?(?:是|身为|作为)|作为|身为)"


def person_swap(question, draft, reply, known=()):
    """Third persons of the draft whom the reply turned into 「我」.

    Two shapes: the reply says 「我是/作为 X」 that the draft never says; or a
    draft sentence with X (or 他/她) as subject comes back, nearly the same
    otherwise, as a 「我…」 sentence without X."""
    draft = str(draft or "")
    reply = str(reply or "")
    names = [n for n in list(known or ()) + list(_OTHER_SUBJECT_EXTRA)
             if len(n) >= 2 and n not in _SELF_NAMES and _contains(n, draft)]
    out = []
    for name in sorted(set(names), key=len, reverse=True):
        pat = re.compile(_SELF_AS_RE + re.escape(name))
        if pat.search(reply) and not pat.search(draft) and not pat.search(question):
            out.append(name)
    reply_sents = [x for x in _SENT_RE.findall(reply) if _norm(x)]
    before = ""
    for sent in _SENT_RE.findall(draft):
        clause = sent.strip()
        prior, before = before, before + sent
        subj, start = _draft_subject(clause, names)
        if not subj or subj in out:
            continue
        if len(subj) == 1 and not _other_antecedent(prior + clause[:start], names):
            # r188 P3: a bare 他/她 whose antecedent is not another named
            # person may be her own unconverted 「她」; not a swap.
            continue
        rest = _content_bigrams(clause[start + len(subj):])
        if len(rest) < 3:
            continue
        for rs in reply_sents:
            r = rs.strip()
            # r188 P3: 「我」 as subject anywhere in the sentence (「幼时我…」
            # 「后来我…」), not only at its start; 「我们」「我的」 are not.
            if not _SUBJECT_WO_RE.search(r) or _contains(subj, r):
                continue
            if len(rest & _content_bigrams(r)) >= 0.6 * len(rest):
                out.append(subj)
                break
    return out


# r188 P3: the subject may follow a short adverbial lead (「幼时，她…」
# 「后来他…」); the lead itself must not mention 「我」.
_SUBJECT_LEAD_MAX = 6
_SUBJECT_WO_RE = re.compile(r"(?<![自忘唯无])我(?![们的])")


def _other_antecedent(text, names):
    """True when the last person named in ``text`` is someone other than her."""
    last, where = "", -1
    for name in list(names) + list(_SELF_NAMES):
        i = text.rfind(name)
        if i > where or (i == where and i >= 0 and len(name) > len(last)):
            last, where = name, i
    return where >= 0 and last not in _SELF_NAMES


def _draft_subject(clause, names):
    """(subject, index) of a third-person subject near the start of a draft sentence."""
    best = ("", -1)
    for name in list(names) + ["他们", "她们", "他", "她"]:
        i = clause.find(name)
        if i < 0 or i > _SUBJECT_LEAD_MAX or "我" in clause[:i]:
            continue
        if name in ("他", "她") and clause[i + 1:i + 2] in ("们", "的"):
            continue
        if best[1] < 0 or i < best[1] or (i == best[1] and len(name) > len(best[0])):
            best = (name, i)
    return best


_FACT_NEG_RE = re.compile(r"(?:并没有|没有|不曾|从未|从没|未曾|并未)([\u4e00-\u9fff]{2})")
_NEG_HARMLESS = ("关系", "必要", "办法", "印象", "什么", "想到", "多少", "那么", "这么", "错的", "别的",
                 "把握", "头绪", "答案", "定论")


def unsure_negation(question, draft, reply):
    """Draft says 「记不清」; the reply adds a negative fact (没有X) the draft
    does not have: not remembering became a denial."""
    draft = str(draft or "")
    if not _UNSURE_RE.search(draft):
        return []
    body = _UNSURE_RE.sub("", str(reply or ""))
    ctx = _norm(draft) + "|" + _norm(question)
    out = []
    for m in _FACT_NEG_RE.finditer(body):
        obj = m.group(1)
        if obj in _NEG_HARMLESS or obj[0] in "这那哪此" or obj in ctx:
            continue
        out.append(m.group(0))
    return out


def problems(question, draft, reply, card_block="", known=(), stance=None):
    """Return a list of problem codes; empty list means the reply passes.

    *stance*: the explicit 「态度：」 sentence of a structured draft (r182 W1);
    ``""`` means the draft was structured with no stance; ``None`` means an
    unstructured draft, checked with the older ``stance_lost`` heuristic."""
    reply = str(reply or "").strip()
    draft = str(draft or "").strip()
    question = str(question or "")
    out = []
    if not reply:
        return ["empty"]
    if len(_norm(draft)) >= 30 and len(_norm(reply)) < 0.35 * len(_norm(draft)):
        out.append("too_short")
    # r210: official names and 《》 titles only; words in 「」 are mostly
    # emphasis (「科学家」) and may be rephrased.
    for name in names_in(re.sub("[「」『』]", "", draft), known, card_block):
        # r178: a name the asker already said need not be repeated back
        if not _contains(name, reply) and not _contains(name, question):
            out.append("noun_lost:%s" % name)
    context = draft + question
    for name in known or ():
        if (len(name) >= 2 and name not in _SELF_NAMES and _contains(name, reply)
                and not _contains(name, context)):
            out.append("noun_added:%s" % name)
    # numbers inside 〔…〕 labels / [S#] tags are not facts the reply must repeat
    draft_nums = set(_NUM_RE.findall(strip_markers(draft)))
    reply_nums = set(_NUM_RE.findall(reply))
    for num in sorted(draft_nums - reply_nums - cn_numbers(reply)):
        out.append("number_lost:%s" % num)
    draft_wrong = set(pronoun_mismatch(draft))
    for name in pronoun_mismatch(reply):
        if name not in draft_wrong:
            out.append("pronoun:%s" % name)
    if _CITE_TAG_RE.search(reply):
        out.append("leak:cite")
        reply_nums = set(_NUM_RE.findall(strip_markers(reply)))
    for num in sorted(reply_nums - set(_NUM_RE.findall(draft)) - set(_NUM_RE.findall(question))
                      - cn_numbers(draft)):
        out.append("number_added:%s" % num)
    # r205 P5: 「记不清」「没有印象」 is not a denial of the premise.
    if (denial_open(question, draft)
            and not _NEG_RE.search(_UNSURE_RE.sub("", _first_sentences(reply, 2)))):
        out.append("polarity")
    # r205 P5: the reply opens with not remembering where the draft knew.
    if (_UNSURE_RE.search(_first_sentences(reply, 1))
            and not _UNSURE_RE.search(draft + question)):
        out.append("polarity:unsure_added")
    # r205 P5: the draft corrects the premise somewhere (not only at its
    # start); the reply drops every denial and says 「记不清」 instead.
    elif ("polarity" not in out
          and _UNSURE_RE.search(_first_sentences(reply, 2))
          and not _NEG_RE.search(_UNSURE_RE.sub("", reply))
          and draft_checks.premise_denials(question, _UNSURE_RE.sub("", draft))):
        out.append("polarity:denial_lost")
    if "〔" in reply or "〕" in reply:
        out.append("leak:label")
    leak = _LEAK_RE.search(reply)
    if leak and leak.group(0) not in question:
        out.append("leak:%s" % leak.group(0))
    if draft_checks.placeholder_hits(reply, question):
        # r201 P3: same check as on the draft (adds 「X主管」「某某先生」)
        out.append("placeholder")
    if (_UNKNOWING_RE.search(draft) and _KNOWING_RE.search(reply)
            and not _UNKNOWING_RE.search(reply)):
        out.append("polarity:knowing")
    if _UNSURE_RE.search(draft) and not _UNSURE_RE.search(reply + question):
        out.append("polarity:unsure")
    for noun in owner_changed(draft, reply):
        out.append("owner:%s" % noun)
    # r203: who is compared with whom (「比起长辈对我更亲」→「比我更亲近长辈」)
    for ref in draft_checks.comparison_flipped(draft, reply)[:1]:
        out.append("compare:%s" % ref)
    swapped = person_swap(question, draft, reply, known)
    # r196 P1: 「黑塔收集的」→「我搜集的」, also when the name is in the question
    for name in draft_checks.self_takeover(question, draft, reply, known):
        if name not in swapped:
            swapped.append(name)
    for name in swapped:
        out.append("person_swap:%s" % name)
    for neg in unsure_negation(question, draft, reply)[:1]:
        out.append("unsure_negation:%s" % neg)
    # r177 S2: nothing added beyond the draft (kin swaps, card copying, lost
    # stance, real-world production layer, sentence numbers)
    ctx_kin = set(kin_in(context))
    reply_kin = set(kin_in(reply))
    # a person the draft names is gone from the reply (not just referred back
    # to with 他/她/他们); r210: a relative the question names need not be
    # repeated back
    if not re.search(r"[他她]", reply):
        asked_kin = set(kin_in(question))
        for kin in kin_in(draft):
            if kin not in reply_kin and kin not in asked_kin:
                out.append("kin_lost:%s" % kin)
    for kin in sorted(reply_kin - ctx_kin):
        out.append("kin_added:%s" % kin)
    # r205 P5: a family scene the draft does not tell (kin known, fact new)
    for sent in draft_checks.kin_fact_added(question, draft, reply)[:1]:
        out.append("kin_added:fact:%s" % sent[:12])
    added = card_added(question, draft, reply, card_block)
    if added:
        out.append("card_added:%s" % added[0][:12])
    if stance is None:
        if stance_lost(draft, reply):
            out.append("stance_lost")
    elif stance and not stance_kept(stance, reply):
        out.append("stance_lost:%s" % stance)
    meta = _META_WORLD_RE.search(reply)
    if meta and meta.group(0) not in question:
        out.append("leak:%s" % meta.group(0))
    elif _GAME_RE.search(reply) and not _GAME_RE.search(context):
        out.append("leak:游戏")
    if _NUMBERED_RE.search(reply) and not _NUMBERED_RE.search(draft):
        out.append("leak:numbered")
    service = _SERVICE_RE.search(reply)
    if service and not _SERVICE_RE.search(draft):
        out.append("service")
    for word in _ENGLISH_RE.findall(reply):
        if word.lower() not in context.lower():
            out.append("english:%s" % word)
            break
    return out


def stance_only(code):
    """A problem code that is about the stance sentence only (r186 P3)."""
    return str(code).split(":")[0] == "stance_lost"


def retry_note(codes):
    hints = []
    for code in codes:
        kind, _, arg = code.partition(":")
        if kind == "noun_lost":
            hints.append("草稿里的「%s」要原样说出来" % arg)
        elif kind == "noun_added":
            hints.append("不要提草稿里没有的「%s」" % arg)
        elif kind == "number_lost":
            hints.append("数字 %s 要照草稿写出" % arg)
        elif kind == "number_added":
            hints.append("不要写草稿里没有的数字 %s" % arg)
        elif kind == "pronoun":
            hints.append("「%s」的代词用反了，照草稿的说法称呼" % arg)
        elif code == "polarity:unsure":
            hints.append("草稿说的是记不清、不确定，照样说记不清，不要改成肯定的有或没有")
        elif kind == "person_swap":
            hints.append("「%s」说的是别人，不是我，照草稿用第三人称说" % arg)
        elif kind == "unsure_negation":
            hints.append("草稿只说记不清，不要加「%s」这种草稿没有的否定" % arg)
        elif kind == "compare":
            hints.append("比较的对象说反了，照草稿说是和谁比，不要改成和「%s」比" % arg)
        elif kind == "owner":
            hints.append("「%s」在草稿里不是我的，照草稿说是谁的" % arg)
        elif code == "polarity:knowing":
            hints.append("草稿说的是不知道或没察觉，不能说成知道、很清楚")
        elif code == "polarity:denial_lost":
            hints.append("草稿纠正了对方说错的地方，你也要明确说「不是」，不要只说记不清")
        elif code == "polarity:unsure_added":
            hints.append("草稿是清楚知道的，照草稿直接说，不要说记不清、没印象")
        elif kind == "polarity":
            hints.append("草稿开头是否定的，你也要先明确说「不是/没有」")
        elif kind == "too_short":
            hints.append("草稿里的要点一个都不能少")
        elif code == "leak:cite":
            hints.append("不要写 [S1] 这类编号标记")
        elif kind == "leak":
            hints.append("不要提「%s」这种说法，直接说你知道的事" % arg)
        elif kind == "placeholder":
            hints.append("不要留占位符")
        elif kind == "service":
            hints.append("不要用客服式的收尾")
        elif kind == "kin_lost":
            hints.append("草稿里说的是「%s」，照原样说，不要换人" % arg)
        elif code.startswith("kin_added:fact"):
            hints.append("家人的事只说草稿里有的，不要添草稿没有的往事")
        elif kind == "kin_added":
            hints.append("草稿里没有「%s」，不要换人或添人" % arg)
        elif kind == "card_added":
            hints.append("只说草稿里的内容，不要从卡片里搬句子")
        elif kind == "stance_lost" and arg:
            hints.append("第一句直接用这句话开头，字眼可以略改：「%s」" % arg)
        elif kind == "stance_lost":
            hints.append("第一句要保留草稿开头「我」的看法")
        elif code == "leak:numbered":
            hints.append("不要写句子编号")
        elif kind == "english":
            hints.append("不要夹英文")
        elif kind == "empty":
            hints.append("请直接说出你的回答")
    seen = []
    for h in hints:
        if h not in seen:
            seen.append(h)
    return "（重说一遍。" + "；".join(seen[:6]) + "。）"


# ---------------------------------------------------------------- 调用
def ollama_generate(base, model, messages, cfg, timeout=None):
    payload = {"model": model, "messages": messages, "stream": False,
               "options": {"temperature": cfg.get("temperature", 0.6),
                           "num_predict": cfg.get("num_predict", 512),
                           "num_ctx": cfg.get("num_ctx", 4096)}}
    req = urllib.request.Request(
        str(base).rstrip("/") + "/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout or cfg.get("timeout", 120)) as r:
        data = json.loads(r.read().decode("utf-8"))
    return str((data.get("message") or {}).get("content") or "").strip()


_THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def clean_output(text):
    text = _THINK_RE.sub("", str(text or "")).strip()
    text = re.sub(r"^(?:阮·梅|阮梅)[：:]\s*", "", text)
    return text.strip()


LATENCY_LOG = ROOT / "logs" / "voice_stage.jsonl"


def record_latency(info, path=None):
    """Append one row per voice-stage turn: timings and codes only, no text."""
    row = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": info.get("model"),
           "used": info.get("used"), "seconds": info.get("seconds"),
           "structured": info.get("structured"), "has_stance": bool(info.get("stance")),
           # the stance code carries draft text; this log keeps codes only
           "attempts": [{"seconds": a.get("seconds"),
                         "problems": [c.split(":")[0] if c.startswith("stance_lost:") else c
                                      for c in a.get("problems") or []]}
                        for a in info.get("attempts") or []]}
    target = Path(path) if path else LATENCY_LOG
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


TEXT_LOG = ROOT / "logs" / "voice_stage_text.jsonl"


def text_log_enabled(cfg):
    env = os.environ.get("MEIMEI_VOICE_TEXT_LOG", "").strip().lower()
    if env in ("0", "false", "no", "off"):
        return False
    return env in ("1", "true", "yes", "on") or bool((cfg or {}).get("log_text"))


def record_text(question, draft, info, replies, path=None):
    """Opt-in diagnostic log (r174): question, draft and each local reply, so a
    wrong fact can be traced to the draft or the voice model.  Local file under
    logs/ (git-ignored); never sent anywhere; holds no keys."""
    row = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": info.get("model"),
           "used": info.get("used"), "question": str(question or "")[:600],
           "draft": str(draft or ""), "structured": info.get("structured"),
           "stance": info.get("stance"),
           "attempts": [{"reply": r, "problems": a.get("problems"), "notes": a.get("notes", [])}
                        for r, a in zip(replies, info.get("attempts") or [])]}
    target = Path(path) if path else TEXT_LOG
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def speak(question, draft, cards=None, history=None, extra_lines=(), base="",
          cfg=None, known=(), generate=None, log=print, latency_log=False):
    """Run the voice stage.  Returns ``(text, info)``.

    *generate(messages) -> str* can be injected for tests; by default the
    local Ollama model named in the config is called.
    """
    cfg = cfg or load_config()
    # r172 P1: the draft may still carry [S#] / 〔…〕 markers (older prompts,
    # history); neither the voice model nor the draft fallback may show them.
    parsed = parse_draft(strip_markers(draft))
    draft = flat_draft(strip_markers(draft))
    stance = parsed["stance"] if parsed["structured"] else None
    if parsed["structured"] and parsed.get("stance_in_content"):
        stance = None  # stance is the content's own first sentence: old check
    card_block = cards_text(cards, cfg.get("card_chars", 1400), extra_lines)
    hist = history_block(history, cfg.get("history_turns", 4))
    messages = build_messages(question, draft, card_block, hist)
    if generate is None:
        def generate(msgs):
            return ollama_generate(base, cfg["model"], msgs, cfg)
    info = {"attempts": [], "used": "draft", "model": cfg.get("model"),
            "structured": parsed["structured"], "stance": parsed["stance"]}
    replies = []
    text_log = text_log_enabled(cfg) if latency_log else False
    attempts = max(1, int(cfg.get("max_attempts", 2)))
    for i in range(attempts):
        start = time.time()
        try:
            reply = clean_output(generate(messages))
            error = ""
        except Exception as exc:  # local model down: keep the draft
            reply, error = "", "%s: %s" % (type(exc).__name__, str(exc)[:120])
        elapsed = round(time.time() - start, 2)
        found = ["error"] if error else problems(question, draft, reply, card_block, known,
                                                       stance=stance)
        # r187 (止损换修法): a lost stance is recorded, never retried -- forcing
        # it back made the second reply worse (「我说过」「我认为」 openings, r186).
        codes = [c for c in found if not stance_only(c)]
        notes = [c.split(":")[0] for c in found if stance_only(c)]
        info["attempts"].append({"seconds": elapsed, "problems": codes, "error": error,
                                 "notes": notes})
        replies.append(reply)
        log("[说话层] 第%d次 %.2fs 问题=%s%s" % (i + 1, elapsed, ",".join(codes) or "无",
                                           "（记录：%s）" % ",".join(notes) if notes else ""))
        if not codes:
            info["used"] = "local"
            info["seconds"] = round(sum(a["seconds"] for a in info["attempts"]), 2)
            if latency_log:
                record_latency(info, latency_log if latency_log is not True else None)
            if text_log:
                record_text(question, draft, info, replies, cfg.get("text_log_path"))
            return reply, info
        if error:
            break
        messages = messages + [{"role": "assistant", "content": reply},
                               {"role": "user", "content": retry_note(codes)}]
    info["seconds"] = round(sum(a["seconds"] for a in info["attempts"]), 2)
    log("[说话层] 两次未通过，用草稿")
    if latency_log:
        record_latency(info, latency_log if latency_log is not True else None)
    if text_log:
        record_text(question, draft, info, replies, cfg.get("text_log_path"))
    return draft, info


# ---------------------------------------------------------------- r205 P3
FREE_DRAFT = ("（这一句没有草稿。按你自己的判断和性格直接回答对方：先一句你的看法，"
              "再一两句；没把握的事实不说。）")
# Only when the local model is down as well: short, in her voice, no refusal.
FREE_LAST_RESORT = "……这一句我想再斟酌一下。你换个说法，再讲给我听。"


def speak_free(question, history=None, base="", cfg=None, generate=None, log=print):
    """Local voice model answering with no draft (the DS reply came back
    empty).  Up to two tries; a reply with a placeholder or nothing in it is
    not used.  Returns ``(text, info)``; ``info["used"]`` is local / fixed."""
    cfg = cfg or load_config()
    hist = history_block(history, cfg.get("history_turns", 4))
    messages = build_messages(question, FREE_DRAFT, "", hist)
    if generate is None:
        def generate(msgs):
            return ollama_generate(base, cfg["model"], msgs, cfg)
    info = {"used": "fixed", "model": cfg.get("model"), "attempts": []}
    start = time.time()
    for _ in range(2):
        try:
            reply = strip_markers(clean_output(generate(messages)))
        except Exception as exc:
            log("[空回复兜底] 本地模型出错：%s" % str(exc)[:120])
            break
        bad = (not draft_checks.sentences(reply)
               or bool(draft_checks.placeholder_hits(reply, question))
               or "草稿" in reply)
        info["attempts"].append({"problems": ["empty_or_placeholder"] if bad else []})
        if not bad:
            info["used"] = "local"
            info["seconds"] = round(time.time() - start, 2)
            return reply.strip(), info
    info["seconds"] = round(time.time() - start, 2)
    return FREE_LAST_RESORT, info
