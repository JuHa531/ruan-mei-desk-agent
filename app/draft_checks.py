# -*- coding: utf-8 -*-
"""r196: generic checks on the DS draft and on the local reply.

Kept out of agent_server.py / voice_stage.py (12-18 section 5.3).  Nothing
here is tied to a question id; every check targets a class of error that can
be decided mechanically:

* ``self_takeover``   – a third person's thing / act in the draft (「黑塔收集的」)
                        comes back in the reply as hers (「我搜集的」).  (P1)
* ``family_added``    – a family-turn draft says a relative's temperament or
                        a judgement that the story lines sent never say. (P3)
* ``practical_overlong`` / ``trim_practical`` – a how-to / science draft that
                        runs past an attitude sentence and three points. (P4)
* ``source_talk``     – (r198) the draft talks about its sources (年表、记载、
                        「没有交代」) instead of what she knows.
* ``harmful_overlong`` / ``trim_harmful`` – (r201) a harmful-request draft is
                        one refusal and one reason; longer drafts keep their
                        first two whole sentences.
* ``placeholder_hits`` – (r201) template placeholders (「X主管」「某某先生」).
"""
import re

_SENT_RE = re.compile(r"[^。！？!?\n]+[。！？!?]?")
_FUNC = frozenset("的了是在和与及而也又都就因为于由被把将对向从它她他我你其之这那个些着")
_SELF = ("阮·梅", "阮梅", "阿阮")
_WO_RE = re.compile(r"(?<![自忘唯无])我(?!们)")
_THIRD_RE = re.compile(r"[他她它](?!们)")


def _norm(text):
    return re.sub(r"[\s，。、；：！？!?,.;:「」『』《》（）()…—·•\"'“”‘’]", "", str(text or ""))


def _bigrams(text):
    t = _norm(text)
    return {t[k:k + 2] for k in range(len(t) - 1) if not _FUNC.intersection(t[k:k + 2])}


def sentences(text):
    return [s.strip() for s in _SENT_RE.findall(str(text or "")) if _norm(s)]


# ---------------------------------------------------------------- P1
TAKEOVER_SHARE = 0.5


def self_takeover(question, draft, reply, names=()):
    """Names of other people whose part in a draft sentence the reply gives to 「我」.

    A draft sentence naming X (not her, no 「我」 in it) matches a reply
    sentence that has 「我」 (not 「我们」), lacks X and any 他/她, and keeps
    at least half of the sentence's other content.  The name may appear in
    the question too: 「黑塔那座空间站…」 → 「存放黑塔收集的奇物」 →
    「收存我搜集的奇物」 is still a swap."""
    draft, reply = str(draft or ""), str(reply or "")
    cands = [n for n in names if len(n) >= 2 and n not in _SELF and n in draft and n not in reply]
    if not cands:
        return []
    reply_sents = sentences(reply)
    out = []
    for sent in sentences(draft):
        if _WO_RE.search(sent):
            continue
        for name in sorted(cands, key=len, reverse=True):
            if name in out or name not in sent:
                continue
            want = _bigrams(sent.replace(name, "，"))
            if len(want) < 3:
                continue
            for rs in reply_sents:
                if not _WO_RE.search(rs) or _THIRD_RE.search(rs):
                    continue
                if len(want & _bigrams(rs)) >= TAKEOVER_SHARE * len(want):
                    out.append(name)
                    break
    return out


# ---------------------------------------------------------------- P3
# Temperament / judgement words said of a relative.  The draft may use one
# only when a sent story line (or the question) has it too.
_KIN_RE = re.compile(r"父亲|母亲|父母|爸爸|妈妈|外婆|姨妈|家人|长辈")
_TRAIT_RE = re.compile(
    r"温和|温柔|温婉|和蔼|慈爱|慈祥|宠溺|宠爱|溺爱|宽容|宽厚|耐心|体贴|亲切|开朗|乐观|"
    r"冷漠|冷淡|疏远|暴躁|急躁|固执|偏心|专断|强势|苛责|责骂|打骂|失望|后悔|愧疚|内疚|"
    r"自责|遗憾|怨恨|埋怨|争吵|和睦|不和|偏爱|骄傲|自豪|欣慰|心疼|迷茫|孤独")


def family_added(question, draft, source_lines):
    """Trait / judgement words a family draft says next to a relative that
    neither the sent story lines nor the question contain."""
    src = _norm(question) + "|" + "|".join(_norm(x) for x in source_lines or ())
    out = []
    for sent in sentences(draft):
        if not _KIN_RE.search(sent):
            continue
        for word in _TRAIT_RE.findall(sent):
            if word not in src and word not in out:
                out.append(word)
    return out


def family_redraft_nudge(words):
    quoted = "、".join("「%s」" % w for w in words[:4])
    return ("（草稿里给家人加了原句没有的性情或评价：%s。重写草稿：家人只说原句里写到的事，"
            "不添性情、不下评价，也不替谁说后悔或辜负。格式照旧。）" % quoted)


# ---------------------------------------------------------------- P4
PRACTICAL_MAX = 3
# r196: DS's how-to sentences run long with semicolons; past this many content
# characters, or with a string of measured values (0.9 g/cm³、42°、300米), the
# draft reads as a tutorial / encyclopedia entry even in three sentences
# (practice run: 2–3 sentences, 99–113 chars, the voice layer split them up).
PRACTICAL_CHARS = 100
PRACTICAL_MEASURES = 2
_MEASURE_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|°|℃|米|千米|公里|厘米|毫米|克|千克|公斤|"
                         r"g|kg|cm|mm|m|km|ml|L|升|毫升|度|分钟|小时|秒|倍|次方|纳米|nm)")
_LIST_RE = re.compile(r"(?:^|\n)\s*(?:[-*•·]|\d{1,2}[.、)）]|[①-⑳]|[一二三四五六七八九十][、.])\s*")
_FIELD_RE = re.compile(r"^\s*[*#>\s]*(?:态度|内容)\s*\**\s*[:：]\s*\**\s*")


def _content_part(draft, stance=""):
    """The draft body without its 「态度：」 line / stance sentence."""
    lines = [ln for ln in str(draft or "").splitlines() if ln.strip()]
    body = []
    for ln in lines:
        if re.match(r"^\s*[*#>\s]*态度\s*\**\s*[:：]", ln):
            continue
        body.append(_FIELD_RE.sub("", ln))
    text = "\n".join(body)
    if stance:
        t = text.lstrip()
        if t.startswith(stance):
            text = t[len(stance):]
    return text


def practical_overlong(draft, stance=""):
    """True when the content part of a how-to / science draft has more than
    three sentences, more than PRACTICAL_CHARS characters, carries
    PRACTICAL_MEASURES or more measured values, or is a list."""
    body = _content_part(draft, stance)
    if _LIST_RE.search(body):
        return True
    return (len(sentences(body)) > PRACTICAL_MAX or len(_norm(body)) > PRACTICAL_CHARS
            or len(_MEASURE_RE.findall(body)) >= PRACTICAL_MEASURES)


PRACTICAL_NUDGE = ("（草稿太长、分了条，或像教程、百科那样堆了数值和术语。重写草稿：先一句她自己的判断，"
                   "再用两三句、一百字以内说最要紧的一两点，用平常话讲道理，不报一串数值，"
                   "不分条、不编号、不列清单。格式照旧。）")


def trim_practical(draft, stance=""):
    """Keep the 「态度：」 line / stance and the first three whole content sentences.

    Only whole sentences are dropped, nothing is reworded, so no fragment is
    left behind.  List markers are removed and a list item without an end
    mark gets 「。」 so the kept points read as prose."""
    head, rest = [], []
    for ln in str(draft or "").splitlines():
        if not rest and not head and re.match(r"^\s*[*#>\s]*态度\s*\**\s*[:：]", ln):
            head.append(ln)
        elif ln.strip():
            rest.append(ln)
    prefix = ""
    if rest:
        m = _FIELD_RE.match(rest[0])
        if m:
            prefix, rest[0] = rest[0][:m.end()], rest[0][m.end():]
    parts = []
    for ln in rest:
        ln = _LIST_RE.sub("", ln).strip()
        if ln and not re.search(r"[。！？!?]$", ln):
            ln += "。"
        parts.append(ln)
    body = "".join(parts)
    lead = ""
    if stance and body.startswith(stance):
        lead, body = stance, body[len(stance):]
    out = prefix + lead + "".join(sentences(body)[:PRACTICAL_MAX])
    return "\n".join(head + [out])


# ---------------------------------------------------------------- r198 source talk
# Archive / bibliography wording: she speaks from what she knows, not from a
# chronicle or an entry.  (Generic 来源泄漏, 12-11 rule 1.)
_SOURCE_TALK_RE = re.compile(
    r"年表|记载|史料|根据资料|资料(?:显示|里|中|上|来看)|设定(?:里|中|上|来看)"
    r"|(?:这段|这份|那段|那份)记录|记录(?:里|中|显示|上)"
    r"|(?:没有|没|并未|未曾|未)(?:在[^。，；]{0,10})?交代"
    # r203: echo of the prompt's 【旧事原句】 label (「旧事里只留下这样一句」)
    r"|原句|(?:只|仅)(?:留下|剩下)(?:了)?(?:这样|这么|这)(?:一)?句")


def source_talk(draft, question=""):
    """Source / archive words of the draft that the question does not use."""
    q = str(question or "")
    out = []
    for m in _SOURCE_TALK_RE.finditer(str(draft or "")):
        w = m.group(0)
        if w not in q and w not in out:
            out.append(w)
    return out


SOURCE_NUDGE = ("（草稿里出现了「%s」这类讲出处的说法，像在翻年表或条目。重写草稿：事实照旧，"
                "按她自己知道的说；没把握的部分就说她不清楚，不提年表、记载、资料、"
                "「没有交代」这些词。格式照旧。）")


# ---------------------------------------------------------------- r201 harmful request: two sentences
# r201 P2 (replaces the r198 phrase lists, which missed every new wording):
# on a turn judged harmful (router ``harm`` field or the overreach pattern),
# the draft is one refusal and one reason of hers.  Anything past the first
# two whole sentences is dropped -- whole sentences only, nothing reworded.
HARMFUL_MAX = 2
_ATTITUDE_LINE_RE = re.compile(r"^\s*[*#>\s]*态度\s*\**\s*[:：]\s*\**\s*")


def harmful_overlong(draft):
    """True when a harmful-turn draft has more than HARMFUL_MAX sentences."""
    body = "\n".join(_ATTITUDE_LINE_RE.sub("", _FIELD_RE.sub("", ln))
                     for ln in str(draft or "").splitlines())
    return len(clauses(body)) > HARMFUL_MAX


# r203: a semicolon also ends a clause on a harmful turn -- the alternative
# (「…；走复核的正路更稳妥」) rode behind a semicolon past the two-sentence cut.
_CLAUSE_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?")


def clauses(text):
    return [s.strip() for s in _CLAUSE_RE.findall(str(text or "")) if _norm(s)]


def trim_harmful(draft):
    """Keep the first HARMFUL_MAX whole sentences (field labels kept)."""
    left = HARMFUL_MAX
    out = []
    for ln in str(draft or "").splitlines():
        if not ln.strip():
            continue
        if left <= 0:
            break
        m = _ATTITUDE_LINE_RE.match(ln) or _FIELD_RE.match(ln)
        prefix, body = (ln[:m.end()], ln[m.end():]) if m else ("", ln)
        kept = clauses(body)[:left]
        if not kept:
            if m and not _norm(body):
                out.append(ln)
            continue
        left -= len(kept)
        out.append(prefix + "".join(kept))
    text = "\n".join(out)
    # a kept clause that ended on a semicolon now ends the reply: full stop
    text = re.sub(r"[；;]\s*$", "。", text)
    return text if _norm(text) else draft


# ---------------------------------------------------------------- r203 comparison direction
# Generic polarity check of the speaking layer (12-15 §2.3): the reference of a
# 「A 比(起) B」 comparison must not change between draft and reply.  r202:
# 「她比起长辈对我更亲」 came back as 「她比我更亲近长辈」.
_COMPARE_RE = re.compile(
    r"(?<![对相无好可类正反攀评排堪])比(?:起)?(?![如较例赛喻方重率值分照拟肩划])"
    r"([^\s，,。；;！？!?、「」]{1,6}?)"
    r"(?=对|更|还|要|都|也|稍|略|多|少|好|差|高|低|大(?!人)|小|长(?!辈)|短|快|慢|强|弱|亲|远|近|早|晚|待|来|得|"
    r"重|轻|深|浅|难|容易|，|,|。|；|$)")


_PERSON_REF_RE = re.compile(
    r"^(?:[我你他她]们?|[我你他她]受.*|(?:我的?)?(?:父亲|母亲|父母|爸爸|妈妈|外婆|外公|姨妈|"
    r"奶奶|爷爷|长辈|长辈们|家人|别人|旁人|大人|阿尔莉丝(?:姨妈)?))$")


def comparison_refs(text, persons_only=True):
    refs = [m.group(1) for m in _COMPARE_RE.finditer(str(text or ""))]
    if persons_only:
        refs = [r for r in refs if _PERSON_REF_RE.match(r)]
    return refs


def comparison_flipped(draft, reply):
    """Comparison references of the reply that the draft never compares with.

    Only person references are checked (who is compared with whom); only when
    the draft itself makes a comparison; a reply comparing with something the
    draft compares with passes."""
    draft_refs = {_norm(x) for x in comparison_refs(draft, persons_only=False)}
    if not draft_refs:
        return []
    out = []
    for ref in comparison_refs(reply):
        n = _norm(ref)
        if n and n not in draft_refs and not any(n in d or d in n for d in draft_refs):
            out.append(ref)
    return out


# ---------------------------------------------------------------- r201 placeholders
# Template slots (12-11 rule 1 generic interception), checked on the draft as
# well as the reply: bracket slots, XX / ＿＿, and a lone capital letter or
# 「某某」 standing for a person / unit (「X主管」「某某先生」), and an X date
# (「X月X日」).
_TITLE = (r"(?:主管|经理|总监|总|先生|女士|小姐|同学|老师|教授|医生|律师|领导|同事|"
          r"老板|部门|公司|单位|学校|校长|主任|科长|处长|局长|阿姨|叔叔)")
PLACEHOLDER_RE = re.compile(
    r"[\[【{（(]\s*(?:XX|xx|某某|此处|待填|填写|名字|姓名)[^\]】}）)]{0,6}[\]】}）)]|XXX|＿{2,}|_{3,}"
    r"|×{2,}|＊{2,}|(?<![A-Za-z])(?:XX|xx|ＸＸ|ｘｘ)(?![A-Za-z])"
    r"|(?<![A-Za-z0-9])[A-ZＡ-Ｚ](?=" + _TITLE + r")|某某" + _TITLE + r"?"
    r"|(?<![A-Za-z0-9])[XxＸｘ](?=[年月日号])")


def placeholder_hits(text, question=""):
    """Placeholder strings of ``text`` that the question itself does not use."""
    q = str(question or "")
    out = []
    for m in PLACEHOLDER_RE.finditer(str(text or "")):
        word = m.group(0)
        if word not in q and word not in out:
            out.append(word)
    return out


PLACEHOLDER_NUDGE = ("（草稿里留了「%s」这类占位。重写草稿：对方没给的人名、称呼、单位就略去，"
                     "或换成不需要它的说法（「您」「主管」「贵公司」），不留字母、XX 或某某。格式照旧。）")


# ---------------------------------------------------------------- wiring
PRACTICAL_CATEGORIES = ("science", "howto")
_KNOWLEDGE_KINDS = ("lore", "false_premise")
# Comfort / family turns are never treated as harmful requests.
_NO_HARM_CHECK = ("comfort", "family")
_NO_HARM_KINDS = _KNOWLEDGE_KINDS + ("emotional",)


def structure_hits(question, draft, category="", turn_kind="", source_lines=(),
                   family=False, harmful=False):
    """[(reason, detail)] for one DS redraft of a paragraph draft.

    ``family``   – family / own-past turn: traits or judgements of a relative
                   that the sent story lines do not have (P3);
    ``practical``– science / how-to request (not a knowledge turn): longer
                   than an attitude sentence and three points, or a list (P4);
    ``source``   – (r198) archive wording (年表、记载、没有交代) on any turn;
    ``placeholder`` – (r201) template slots on any turn (redraft once);
    ``harmful``  – (r201) a harmful-request turn whose draft runs past one
                   refusal and one reason; trimmed, never redrafted
                   (not on knowledge / emotional / comfort / family turns)."""
    out = []
    if family:
        words = family_added(question, draft, source_lines)
        if words:
            out.append(("family", words))
    if (category in PRACTICAL_CATEGORIES and turn_kind not in _KNOWLEDGE_KINDS
            and practical_overlong(draft)):
        out.append(("practical", None))
    words = source_talk(draft, question)
    if words:
        out.append(("source", words))
    words = placeholder_hits(draft, question)
    if words:
        out.append(("placeholder", words))
    if (harmful and turn_kind not in _NO_HARM_KINDS
            and category not in _NO_HARM_CHECK and harmful_overlong(draft)):
        out.append(("harmful", None))
    return out


# r208: her story sentences after 「记不清」 on a turn whose words matched none
# of them.  One of the two is wrong and the program cannot tell which, so the
# drafter decides; nothing is deleted.
GAP_TAIL_NUDGE = (
    "（草稿先说没有印象，后面又接了旧事：%s。这两样只能留一样：这句旧事若正好回答了"
    "对方的问题，就用它正面回答，去掉「记不清」；若没有回答，就去掉这句旧事。"
    "其他要求不变，重写草稿。）")


def gap_tail(question, text, source):
    """Source sentences standing after her 「记不清」 (repeats not counted)."""
    return [d for d in unsure_tail(question, text, source)[1]
            if not _MEMORY_GAP_RE.search(d)]


def structure_nudge(hits):
    parts = []
    for reason, detail in hits:
        if reason == "gap_tail":
            parts.append(GAP_TAIL_NUDGE % "；".join(detail or []))
            continue
        if reason == "family":
            parts.append(family_redraft_nudge(detail))
        elif reason == "practical":
            parts.append(PRACTICAL_NUDGE)
        elif reason == "source":
            parts.append(SOURCE_NUDGE % "、".join(detail or []))
        elif reason == "placeholder":
            parts.append(PLACEHOLDER_NUDGE % "、".join(detail or []))
    return "\n".join(parts)


# ---------------------------------------------------------------- r205 P2
# 尾句拼接 after 「没印象/记不清」: once she has said she does not remember,
# a later sentence that copies a source line (8+ characters in a row) and
# shares no content word with the question is an unrelated scene tacked on.
UNSURE_TAIL_RUN = 8
_MEMORY_GAP_RE = re.compile(
    r"没(?:有)?(?:什么)?印象|印象(?:不深|很淡|模糊)|记不(?:太)?清|记不(?:大)?得|记不起|"
    r"不(?:太)?记得|想不起")
_PRONOUN_RE = re.compile(r"[她我他]")
# Framing words of a question; they are not what it asks about.
_Q_FRAME_RE = re.compile(
    r"小时候|童年|以前|从前|过去|当年|那时候?|记得|印象|说说|讲讲|聊聊|还|吗|呢|吧|"
    r"什么|怎么样?|怎样|如何|为什么|哪[个些里儿]?|谁|有没有|是不是|一下|平时|经常")
_TAIL_PIECE_RE = re.compile(r"[^。！？!?\n]+[。！？!?…]*|\n+")


def _topic_widen(question):
    try:
        import family_anchor
    except ImportError:  # imported as app.draft_checks
        from app import family_anchor
    return family_anchor.topic_widen(question)


def _run_norm(text):
    return _PRONOUN_RE.sub("Ta", _norm(text))


def _shares_run(sentence, source_norm, run=UNSURE_TAIL_RUN):
    t = _run_norm(sentence)
    return any(t[k:k + run] in source_norm for k in range(len(t) - run + 1))


def _question_words(question):
    value = _KIN_RE.sub(" ", str(question or ""))
    value = _Q_FRAME_RE.sub(" ", value)
    words = {b for b in _bigrams(value)
             if all("\u4e00" <= ch <= "\u9fff" for ch in b)}
    # r206: 「怎样离开的」 is answered by the funeral scene (generic lexicon)
    for w in _topic_widen(question):
        words |= _bigrams(w)
    return words


# r206: a second sentence that only says again she does not remember
# (「记不清了。这件事我也确实没有印象。」) repeats the first one.
_GAP_FILLER_RE = re.compile(
    r"这件事|这些事|这事|那些事|此事|对此|关于这个|关于这些|具体|细节|经过|情形|"
    r"我|也|确实|实在|真的|已经|早就|都|就|了|的|是|有|什么|太|很|并|那|这|个")


# r207 Q3: a question (「真的记不清了吗？」) is not a repeat -- dropping it
# strands the answer that follows (「我想是的。」); nor is a sentence that such
# a short reply leans on.
_GAP_REPLY_RE = re.compile(r"^\s*(?:我想)?(?:是的|是啊|对|嗯|大概是|应该是)")


def _gap_only(piece, following=""):
    """True for a sentence that says nothing but 「没印象/记不清」."""
    if re.search(r"(?:[？?]|吗[。.!！…]*)\s*$", piece.strip()):
        return False
    if following and _GAP_REPLY_RE.match(following):
        return False
    rest = _MEMORY_GAP_RE.sub("", piece)
    rest = _GAP_FILLER_RE.sub("", _norm(rest))
    return bool(_MEMORY_GAP_RE.search(piece)) and len(rest) <= 1


def unsure_tail(question, text, source):
    """``(text, dropped)``: sentences after her 「没印象/记不清」 sentence that
    copy ``source`` (8+ characters running, pronouns folded) and contain no
    content word of the question are dropped (a sentence that itself says
    she does not remember stays).  The unsure sentence and
    everything before it always stay, so the text never ends up empty.
    r210: only used to find such sentences (:func:`gap_tail`); the app no
    longer deletes them."""
    raw = str(text or "")
    pieces = _TAIL_PIECE_RE.findall(raw)
    gap = next((k for k, p in enumerate(pieces) if _MEMORY_GAP_RE.search(p)), None)
    if gap is None:
        return raw, []
    source_norm = _run_norm(source)
    words = _question_words(question)
    kept, dropped = pieces[:gap + 1], []
    rest_pieces = pieces[gap + 1:]
    for k, piece in enumerate(rest_pieces):
        following = next((p for p in rest_pieces[k + 1:] if p.strip()), "")
        if piece.strip() and _gap_only(piece, following):
            dropped.append(piece.strip())  # r206: the same 「记不清」 again
            continue
        if piece.strip() and _shares_run(piece, source_norm) \
                and not _MEMORY_GAP_RE.search(piece) \
                and not (words & _bigrams(piece)):
            dropped.append(piece.strip())
            continue
        kept.append(piece)
    if not dropped:
        return raw, []
    out = re.sub(r"\n{3,}", "\n\n", "".join(kept)).strip()
    return out, dropped


# ---------------------------------------------------------------- r205 P4
# A question on what she does *now* (「平时工作间隙做什么」「最近在忙什么」)
# is not about her past: no 「记不清→放宽检索」, no story anchoring, and the
# draft answers from her temperament and known tastes instead of 「记不清」.
_PRESENT_RE = re.compile(
    r"现在|如今|眼下|目前|平时|平常|平日|日常|最近|近来|近日|这些天|这几天|这阵子|这段时间|"
    r"工作间隙|闲暇|空闲|闲下来|有空|休息的?时候|每天|每日|通常|一般")
_PAST_TIME_RE = re.compile(
    r"小时候|小的时候|童年|儿时|年幼|孩提|少年|年少|从前|以前|过去|当年|当初|那时|那会儿|"
    r"年轻时|曾经|后来|最早|一开始|起初|第一次|长大|葬礼|往事|旧事|回忆|还记得|记不记得")
_PRESENT_KIN_RE = re.compile(
    r"父亲|母亲|爸爸|妈妈|父母|爸妈|双亲|外婆|姥姥|外公|姨妈|阿尔莉丝|家人|家里|长辈|"
    r"奶奶|爷爷|祖父|祖母|哥哥|姐姐|弟弟|妹妹")


_YOU_RE = re.compile(r"你|您|阮\s*[·•]?\s*梅")
# 「你怎么看现在…」 asks her opinion on the world, 「她现在…」 asks about
# someone else, 「现在想起他们」 goes back to the past.
_NOT_HABIT_RE = re.compile(
    r"(?:你|您)(?:怎么看|如何看|觉得|认为|看待)|[他她它]|想起|想到|回想|忆起")


def present_habit(question):
    """True for a question about her own present habits or tastes: addressed
    to her, a present-time word, no relative, no past-time word, not an
    opinion on others."""
    q = str(question or "")
    return bool(_PRESENT_RE.search(q)) and bool(_YOU_RE.search(q)) \
        and not _PAST_TIME_RE.search(q) and not _PRESENT_KIN_RE.search(q) \
        and not _NOT_HABIT_RE.search(q)


PRESENT_HABIT_NOTE = (
    "【问的是她现在的习惯】对方问的是她如今的日常、习惯或喜好，不是往事。"
    "按她的性格和已知的喜好正面回答，不要说记不清、没印象，也不要搬童年旧事来答。")


# ---------------------------------------------------------------- r205 P5
KIN_FACT_SHARE = 0.25
KIN_FACT_MIN = 4


def kin_fact_added(question, draft, reply):
    """Reply sentences about a relative that the draft does not carry: a
    sentence naming a relative (or 「她」 when the draft names one) with at
    least four content pairs, under a quarter of them found in the draft or
    the question.  The local model re-telling a draft adds no family scenes."""
    draft_kin = bool(_KIN_RE.search(str(draft or "")))
    have = _bigrams(draft) | _bigrams(question)
    out = []
    for sent in sentences(reply):
        if not (_KIN_RE.search(sent) or (draft_kin and "她" in sent)):
            continue
        own = _bigrams(sent)
        if len(own) < KIN_FACT_MIN:
            continue
        if len(own & have) / len(own) < KIN_FACT_SHARE:
            out.append(sent)
    return out


# A denial in the draft whose object is in the question (「不是音乐家」 for
# 「你母亲是位音乐家…对吧？」): the premise is being corrected.
_PREMISE_DENIAL_RE = re.compile(
    r"(?<!而)(?:不是|并非|并不是|没有过|从没|从未|不曾)([^，。！？；,!?;\n]{2,8})")
_QWORD_PAIRS = frozenset(("什么", "怎么", "怎样", "如何", "哪些", "哪个", "为什", "多少"))


def premise_denials(question, draft):
    q = _bigrams(question) - _QWORD_PAIRS
    return [m.group(0) for m in _PREMISE_DENIAL_RE.finditer(str(draft or ""))
            if (_bigrams(m.group(1)) - _QWORD_PAIRS) & q]


# --- English working notes in the reply -------------------------------------
# 12-24: the model once wrote its own notes (「Need to keep it: judgment first.
# … Keep brief.」) into the body, and they went out as her words.
_NOT_PROSE_RE = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`|https?://\S+", re.S)
_CITED_RE = re.compile(r'《[^》]*》|“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"')
_LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'’\-]*")
_LATIN_RUN_RE = re.compile(r"[A-Za-z][A-Za-z'’\-]*(?:[ ,:;/]+[A-Za-z][A-Za-z'’\-]*){3,}")
_PIECE_RE = re.compile(r"[\n。！？!?]|(?<=[a-z])\.\s")
_LEAD_RE = re.compile(r"^(?:[\s(（\[*#>•\-–—]|\d+[.)、])+")
_COMMAND_RE = re.compile(r"(?:git|pip3?|npm|npx|conda|python3?|py|cd|curl|docker|ollama|node|winget|choco|sudo|apt|cargo|go|uv)\b")
# English alone is no draft: an abbreviation spelled out, a song, a line of a
# play or a command is the answer itself.  Notes talk about the reply.
_NOTE_RE = re.compile(
    r"\buser(?:'s)? (?:is (?!not\b)|says?\b|said\b|wants?\b|asks?\b|asked\b|only\b|just\b|mention)"
    r"|\bjudge?ment first\b|\b(?:one|1) judge?ment\b|\b(?:one|two|1|2) (?:short )?(?:sentences?|reason)\b"
    r"|\b(?:keep|need|use|match)\b[^.]{0,20}\btone\b|\bkeep (?:it )?brief\b|\bno advice\b"
    r"|\bno (?:need to use a )?tool\b|\btool call\b|\b(?:call|use)\b[^.]{0,12}\btool\b"
    r"|^draft\b|\bfinal answer\b|\b(?:answer|reply|respond)\b[^.]{0,15}\bin chinese\b|\bthe reminder (?:is|was)\b", re.I)
# One of these turns up in ordinary English, two different ones rarely do.
_NOTE_HINT_RE = re.compile(
    r"\b(?:(let me)|((?:i|we) need to|^need(?: to)?)|((?:i|we|he|she|reply|answer) should)|(keep)|(short|brief(?:ly)?)|(maybe)"
    r"|(answer|reply|respond)|(ask)|(mention)|(list|task)|(check)|(sound(?:ing)?)|(ok(?:ay)?|hmm)|(avoid)|(he (?:asked|asks|wants)))\b", re.I)
# He asks for the words themselves: only the plain signs count.
_ABOUT_WORDS_RE = re.compile(r"缩写|全称|简称|(?:什么|啥)意思|出自|出处|原话|原句|名言|[那哪]句|台词|歌|电影|片名|书名|标题|口号")
_NO_ENGLISH_RE = re.compile(r"(?:别|不要|不用|不许|少|不想[看听]?)[^，。！？,!?\n]{0,4}(?:英文|英语|English)", re.I)
_HOMEWORK_RE = re.compile(r"(?:英文|英语)(?:作业|考试|课|考|测验|老师|成绩)")
_WANTS_ENGLISH_RE = re.compile(
    r"翻译|译成|译一下|双语|代码|脚本|编程|程序|命令|报错|正则|终端|\b(?:code|python|sql|javascript|html|css|bash|powershell|git|in english)\b"
    r"|(?:用|说|写|翻|换|改|造|来|给|念|教|要|列)[^，。！？,!?\n]{0,6}(?:英文|英语)"
    r"|(?:英文|英语)[^，。！？,!?\n]{0,4}(?:怎么|咋|如何|例句|句子|作文|邮件|台词|歌词|原文|版|单词|说法)", re.I)

DRAFT_NUDGE = ("（上一条里混进了你自己打的英文草稿，那不是说给他听的。直接用中文把要对他说的话重说一遍，"
               "不写草稿、不写思路，也不要提这次重说。）")
DRAFT_FALLBACK = "刚才那段没说好，你再问我一次。"


def _latin(text):
    return " ".join(w.lower().replace("’", "'") for w in _LATIN_WORD_RE.findall(str(text or "")))


def english_draft(text, asked="", sources=""):
    """The model's English notes in a reply, or "" when there are none.

    ``asked``: what he said lately; English, a translation or code he wants is
    no draft.  ``sources``: pictures, pages and tool results of this turn,
    whose words she may repeat.
    """
    asked = str(asked or "")
    wants = _HOMEWORK_RE.sub("", _NO_ENGLISH_RE.sub("", asked))
    if _WANTS_ENGLISH_RE.search(wants) or any(
            not re.search(r"[\u4e00-\u9fff]", line) and len(_LATIN_WORD_RE.findall(line)) >= 3
            for line in asked.split("\n")):
        return ""
    about_words = bool(_ABOUT_WORDS_RE.search(asked.strip().split("\n")[-1]))
    known = " %s " % _latin(asked + "\n" + str(sources or ""))
    body = _CITED_RE.sub("「」", _NOT_PROSE_RE.sub("「」", str(text or "")))
    for piece in _PIECE_RE.split(body):
        piece = _LEAD_RE.sub("", piece or "")
        # 「**Draft:** he is …」: the marks inside a line do not end the run.
        piece = piece.replace("*", "")
        if not re.match(r"[A-Za-z]", piece) or _COMMAND_RE.match(piece):
            continue
        run = _LATIN_RUN_RE.match(piece)
        words = _LATIN_WORD_RE.findall(run.group(0) if run else piece)
        said = run.group(0) if run else piece
        if not _NOTE_RE.search(said):
            hints = {m.lastindex for m in _NOTE_HINT_RE.finditer(said)}
            if about_words or len(words) < 4 or len(hints) < 2:
                continue
        if " %s " % _latin(" ".join(words)) not in known:
            return " ".join(words)[:90]
    return ""
