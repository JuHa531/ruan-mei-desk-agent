"""Family-past answers anchored to her story text (r149 P1).

Instead of letting the model retell her family past freely and deleting
sentences afterwards, a family turn gets 4-8 numbered story sentences
(S1..Sn) in the system prompt; every past-event sentence of the answer must
end with the [S#] of the sentence it retells.  Each answer sentence is then
checked locally against what it cites:

* most of its content characters must come from the cited sentence;
* relatives it names must be named there (「父母」 covers 父亲/母亲);
* for relation verbs (辜负、原谅、保护…) the doer / receiver must not
  contradict the cited sentence; a passive sentence without a doer
  (「常被原谅」) must not gain one;
* action / feeling words absent from the cited sentence must not appear;
* negation and 「无人知晓」-type markers must be kept.

Sentences that fail, and untagged sentences that tell a family event, are
removed; the tags are stripped.  Nothing here names a test question: the
rules read only the story file and the answer.
"""
import re

KIN_RE = re.compile(
    r"阿尔莉丝姨妈|阿尔莉丝|父亲|母亲|爸爸|妈妈|父母|爸妈|双亲|外婆|姥姥|外公|姨妈|家人|长辈|"
    r"奶奶|爷爷|祖父|祖母|哥哥|姐姐|弟弟|妹妹")
_KIN_NORMAL = {"阿尔莉丝姨妈": "姨妈", "阿尔莉丝": "姨妈", "爸爸": "父亲", "妈妈": "母亲",
               "爸妈": "父母", "双亲": "父母", "姥姥": "外婆"}
# Words the story uses for her in the third person; they read as 「我」 in her
# own retelling.
_STORY_SELF_RE = re.compile(r"少女|小女孩|女孩|阮\s*[·•]?\s*梅|阿阮|她")
TAG_RE = re.compile(r"\s*[\[［【]\s*[Ss]\s*\d+(?:\s*[,，、/]\s*[Ss]?\s*\d+)*\s*[\]］】]")
_TAG_NUM_RE = re.compile(r"\d+")
_SENT_RE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;…]*[」』”]?|[。！？!?；;\n]")

# Doer / receiver matter for these verbs (who failed whom, who forgave).
RELATION_VERBS = ("辜负", "原谅", "保护", "遵守", "履行", "要求", "启蒙", "责怪",
                  "责备", "抛下", "丢下", "注视", "爱着", "争执", "约定", "承诺")
# Actions and feelings the model tends to add to a remembered scene.
ADDED_ACTION_RE = re.compile(
    r"陪|旁听|坐在|抱|牵|领着|带着|带我|哄|喂|唱|讲故事|教我|教会|教给|教过|一点一点|夸|罚|骂|打我|"
    r"握|摸|守着|等我|接我|送我|做饭|煮|织|叮嘱|嘱咐|叫我|喊我|笑着|哭着|哭了|"
    r"掉了眼泪|流泪|拥抱|亲手|手把手|原谅了我|原谅我")
ADDED_FEELING_RE = re.compile(
    r"开心|高兴|快乐|难过|伤心|害怕|心疼|愧疚|内疚|后悔|欣慰|想念|思念|温暖|孤单|"
    r"孤独|委屈|生气|骄傲|失望|心酸|遗憾|感激|怨|恨")
_NEG_RE = re.compile(r"没|不|未|无|别|莫")
_UNKNOWN_SRC_RE = re.compile(r"不曾知晓|无人知晓|从未知晓|未曾知晓|不知道|无从得知")
_KNOWING_RE = re.compile(r"明白|知道|发现|懂了|才懂|意识到|看见|察觉")
_DECLINE_RE = re.compile(
    r"不记得|记不清|记不得|没留下|没有留下|没写|没说|不知道|说不上|没有印象|"
    r"无人知晓|不曾知晓|想不起|不清楚|没提过|不谈|不说了")
_PAST_RE = re.compile(r"小时候|那时|当时|那年|那天|童年|后来|曾经|从前|以前|当年|儿时")
_FUNCTION_CHARS = set("的了是在和与也都就还很着过把被对向从而又再才那这个些么呢吧啊呀嘛"
                      "我你她他们它其之所以因为但却并且或总常时候里上中会能要说一")
_YOU_RE = re.compile(r"[你您]")

CHAR_SHARE_MIN = 0.6
# r159: a clause sharing half its words with the story sentence its
# neighbours retell in full is a paraphrase of that sentence.
SOFT_SHARE_MIN = 0.5
# r152 P4: an untagged sentence this close to one story sentence (bigram
# share of the answer sentence) is a quotation, not an invention.
QUOTE_SHARE_MIN = 0.8
LINES_MIN, LINES_MAX = 4, 8
ATTITUDE_MAX = 1


def normalize_kin(value):
    value = str(value or "")
    for spoken, written in sorted(_KIN_NORMAL.items(), key=lambda kv: -len(kv[0])):
        value = value.replace(spoken, written)
    return value


def kin_names(value):
    names = set(KIN_RE.findall(normalize_kin(value)))
    return {_KIN_NORMAL.get(n, n) for n in names}


def _kin_covered(answer_kin, source_kin):
    for name in answer_kin:
        if name in source_kin:
            continue
        if name in ("父亲", "母亲") and "父母" in source_kin:
            continue
        if name == "父母" and source_kin & {"父亲", "母亲"}:
            continue
        if name in ("家人", "长辈") and source_kin:
            continue
        return False
    return True


def sentences(text):
    return [part for part in _SENT_RE.findall(str(text or "")) if part.strip()]


def _content_chars(value):
    value = TAG_RE.sub("", normalize_kin(value))
    value = KIN_RE.sub("", value)
    return {ch for ch in value if "一" <= ch <= "鿿" and ch not in _FUNCTION_CHARS}


def _bigrams(value):
    value = re.sub(r"[^一-鿿]", "", normalize_kin(value))
    return {value[i:i + 2] for i in range(len(value) - 1)}


# ---------------------------------------------------------------- roles
_PERSON_RE = re.compile(r"父亲|母亲|父母|外婆|外公|姨妈|奶奶|爷爷|哥哥|姐姐|弟弟|妹妹|他们|我|两人同")


def _persons_story(value):
    """Story text in her retelling: 少女/她 → 我, kin normalised."""
    return _STORY_SELF_RE.sub("我", normalize_kin(value))


def _same_person(a, b):
    if a == b:
        return True
    pair = {a, b}
    if "他们" in pair and pair <= {"他们", "父母", "父亲", "母亲"}:
        return True
    return pair in ({"父母", "父亲"}, {"父母", "母亲"})


def role_tuples(value, story=False):
    """(doer, verb, receiver, passive) for relation verbs, clause by clause.

    The doer of a clause with no person before its verb carries over from the
    previous clause of the same sentence (「我没能履行…，同样辜负了他们」).
    """
    text = _persons_story(value) if story else normalize_kin(value)
    text = _joint_subjects(text)
    out = []
    for sentence in re.split(r"[。！？!?；;\n]", text):
        carried = None
        named = []  # relatives named so far in this sentence (not 我)
        for clause in re.split(r"[，,：:—「」]", sentence):
            for verb in RELATION_VERBS:
                pos = clause.find(verb)
                if pos < 0:
                    continue
                head, tail = clause[:pos], clause[pos + len(verb):]
                passive = re.search(r"被([^被]{0,4})$", head)
                if passive:
                    doer_m = _PERSON_RE.findall(passive.group(1))
                    doer = doer_m[-1] if doer_m else None
                    before = _PERSON_RE.findall(head[:passive.start()])
                    receiver = before[-1] if before else carried
                    out.append((doer, verb, receiver, True))
                    continue
                before = _PERSON_RE.findall(head)
                doer = before[-1] if before else carried
                if not before and not story and _THIRD_PRONOUN_RE.search(head):
                    # r162: 「…母亲带我去…，那时她要求我」: 她 is the relative
                    # named earlier in the sentence, not the carried 我.
                    doer = named[-1] if named else None
                after = _PERSON_RE.findall(tail)
                receiver = after[0] if after else None
                out.append((doer, verb, receiver, False))
            persons = _PERSON_RE.findall(clause)
            if persons:
                carried = persons[0]
            named += [p for p in persons if p != "我"]
    return out


_THIRD_PRONOUN_RE = re.compile(r"[她他](?!们)")
_POSSESSIVE_RE = re.compile(r"我的?(?=父亲|母亲|父母|外婆|外公|姨妈|奶奶|爷爷|哥哥|姐姐|弟弟|妹妹)")
_PARENT_PAIR_RE = re.compile(r"(?:父亲|母亲)(?:和|与|跟|同|及)(?:父亲|母亲)")
def _joint_subjects(text):
    """r164: 「我的父母」「我外婆」 name the relative, not her; 「父亲和母亲」
    is both parents; any other pair (「外婆和母亲」) is a joint subject no
    single story person stands for."""
    text = _POSSESSIVE_RE.sub("", text)
    text = _PARENT_PAIR_RE.sub("父母", text)
    return _OTHER_PAIR_RE.sub("两人同", text)


_PAIR_MEMBER = r"(?:父亲|母亲|父母|外婆|外公|姨妈|奶奶|爷爷|哥哥|姐姐|弟弟|妹妹|我)"
_OTHER_PAIR_RE = re.compile(_PAIR_MEMBER + r"(?:和|与|跟|同|及)" + _PAIR_MEMBER)


def _tuple_fits(answer_tuple, source_tuple, line_persons):
    doer, _, receiver, passive = answer_tuple
    s_doer, _, s_recv, s_passive = source_tuple
    if s_passive and s_doer is None and doer and doer != "我":
        return False  # 「常被原谅」 must not gain a doer (「姨妈原谅我」)
    if s_passive and s_doer is None and doer and not passive:
        # r157: 「不再会被辜负」 has her on the receiving end; an active
        # 「我辜负了外婆」 makes her the doer.
        return False
    if not (s_doer or s_recv or s_passive):
        # 「是辜负。」: no roles in the clause; the people named must at least
        # be people of that story sentence.
        return all(any(_same_person(x, y) for y in line_persons)
                   for x in (doer, receiver) if x)
    if doer and s_doer and not _same_person(doer, s_doer):
        return False
    if receiver and s_recv and not _same_person(receiver, s_recv):
        return False
    if doer and not s_doer and s_recv and _same_person(doer, s_recv) and not passive:
        return False  # receiver made the doer
    return True


def role_conflict(plain, source_lines):
    """First relation verb of ``plain`` whose roles no source line allows."""
    for item in role_tuples(plain):
        verb = item[1]
        holders = [line for line in source_lines if verb in line]
        if not holders:
            continue  # a new verb is judged by the content check
        ok = False
        for line in holders:
            persons = set(_PERSON_RE.findall(_joint_subjects(_persons_story(line))))
            if any(_tuple_fits(item, t, persons)
                   for t in role_tuples(line, story=True) if t[1] == verb):
                ok = True
                break
        if not ok:
            return verb
    return ""


# ------------------------------------------------------------ selection
_STORY_CACHE = {}
_HEADINGS = {}
_CHILDHOOD_RE = re.compile(r"小时候|童年|儿时|小的时候|年幼|孩提")
# r155: a question about what she was called is answered by the story's
# quoted lines that address her (「阿阮，……」), which share no words with it.
_NAME_Q_RE = re.compile(r"昵称|小名|乳名|称呼|怎么叫|叫你|叫她|唤你|唤她|叫什么")
_VOCATIVE_RE = re.compile(r"^[「『“][^，,。！？」』”]{1,4}[，,…]")


def _split_outside_quotes(line):
    parts, buf, depth = [], "", 0
    for ch in line:
        buf += ch
        if ch in "「『“":
            depth += 1
        elif ch in "」』”":
            depth = max(0, depth - 1)
            if depth == 0 and buf.rstrip("」』”")[-1:] in "。！？!?":
                parts.append(buf.strip())
                buf = ""
        elif ch in "。！？!?" and depth == 0:
            parts.append(buf.strip())
            buf = ""
    if buf.strip():
        parts.append(buf.strip())
    return [p for p in parts if p]


def story_sentences(path):
    """Sentences of the story file (headings and the file note skipped)."""
    key = str(path)
    if key not in _STORY_CACHE:
        try:
            with open(path, encoding="utf-8") as handle:
                raw = handle.read()
        except OSError:
            raw = ""
        out, heading = [], ""
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("#"):
                heading = line.lstrip("# ")
                continue
            if not line or line.startswith(">"):
                continue
            for part in _split_outside_quotes(line):
                if len(re.findall(r"[一-鿿]", part)) >= 4:
                    out.append(part)
                    _HEADINGS[part] = heading
        _STORY_CACHE[key] = out
        for index, part in enumerate(out):
            _SPEAKERS[part] = _quote_speaker(part, out[index - 1] if index else "")
    return _STORY_CACHE[key]


# r167: who says a quoted story sentence.  Her own words carry 「我」 and do
# not address her; a line addressing her (「阿阮……」) belongs to the one
# relative the sentence before shows looking at or speaking to her; anything
# else is 「未写明」 and must not be put in a relative's mouth.
SELF_SPEAKER, UNKNOWN_SPEAKER = "她自己", "未写明"
_SPEAKERS = {}
_SPEECH_CUE_RE = re.compile(r"说|道|唤|叫|喊|嘱|叮咛|念叨|目光|注视|望着|看着")


def _quote_speaker(line, previous):
    if not (line.startswith(("「", "『", "“")) and line.endswith(("」", "』", "”"))):
        return ""
    if not _VOCATIVE_RE.match(line) and "我" in line:
        return SELF_SPEAKER
    if _VOCATIVE_RE.match(line):
        kin = kin_names(previous) - {"家人", "长辈"}
        if len(kin) == 1 and _SPEECH_CUE_RE.search(previous):
            return next(iter(kin))
    return UNKNOWN_SPEAKER


def quote_speaker(line):
    """``她自己``, a relative, ``未写明`` (quoted line) or "" (narration)."""
    return _SPEAKERS.get(line, "")


_SAYS_RE = re.compile(
    r"(" + KIN_RE.pattern + r")[^，,。！？「」『』]{0,8}?"
    r"(?:说|道|唤|叫|喊|称|嘱咐|叮嘱|叮咛|念叨|告诉)|(" + KIN_RE.pattern + r")的话")


def _speaker_calls_her(plain, sources):
    """A source line addressing her (「阿阮，…」) whose speaker is a relative
    ``plain`` names as the one calling her."""
    named = kin_names(plain)
    return any(_VOCATIVE_RE.match(line) and quote_speaker(line) in named
               for line in sources)


def quote_misattributed(plain, sources):
    """r167: the relative ``plain`` gives a story quotation to when the story
    says someone else spoke it (or does not say who did); "" otherwise."""
    norm = re.sub(r"[^一-鿿]", "", str(plain or ""))
    said = [normalize_kin(a or b) for a, b in _SAYS_RE.findall(str(plain or ""))]
    said = [k for k in said if k not in ("家人", "长辈")]
    if not said:
        return ""
    for line in sources:
        speaker = quote_speaker(line)
        if not speaker:
            continue
        core = re.sub(r"[^一-鿿]", "", re.sub(r"^[「『“]|[」』”]$", "", line))
        core = re.sub(r"^(?:阿阮|阮梅)", "", core) or core
        if len(core) < 4 or not any(core[i:i + 4] in norm for i in range(len(core) - 3)):
            continue
        for kin in said:
            if kin != speaker:
                return kin
    return ""


_QWORD_CHARS = set("什么怎样吗哪谁几为如何呢")


def _content_bigram(pair):
    return not any(ch in _FUNCTION_CHARS or ch in _QWORD_CHARS for ch in pair)


class AnchorSelection(list):
    """r167: the story sentences picked for a family turn.

    Truthy even when empty: an empty selection on a family turn means the
    question is about something the story does not tell (``unwritten``), and
    the turn is still anchored and checked against the whole story."""

    def __init__(self, lines=(), unwritten=False, unmatched=False):
        super().__init__(lines)
        self.unwritten = bool(unwritten)
        # r208: no story sentence shares a topic word with the question.  That
        # does not prove the story lacks the answer (「吵架」 / 「争执」); the
        # lines are only the closest candidates.
        self.unmatched = bool(unmatched) and not self.unwritten

    def __bool__(self):
        return True


# r167: relatives the story never names; a question about them is unwritten.
_ABSENT_KIN_RE = re.compile(
    r"兄弟姐妹|兄弟|姐妹|兄妹|姐弟|手足|外公|姥爷|爷爷|奶奶|祖父|祖母|叔叔|伯伯|"
    r"舅舅|姑姑|堂[哥姐弟妹兄]|表[哥姐弟妹兄]|哥哥|姐姐|弟弟|妹妹")
_GENERIC_KIN = {"家人", "长辈"}
_HOME_RE = re.compile(r"家里|家中|一家|家人")
# Words that only frame a family question; they are not its topic.
_TOPIC_STOP_RE = re.compile(
    r"小时候|小的时候|童年|儿时|年幼|孩提|往事|旧事|从前|以前|过去|当年|那时候?|"
    r"家里人?|记得|还记得|说说|讲讲|聊聊|谈谈|印象|一下|关于|有关|那些|这些|事情?|"
    r"样子|怎么样|怎样|如何|是不是|有没有|为什么|什么|哪[个些里儿]|谁|吗|呢|吧|啊|"
    r"喜欢|喜不喜欢|讨厌|觉得|经常|常常|平时|一般|最")
_TOPIC_SPLIT_CHARS = _FUNCTION_CHARS | _QWORD_CHARS | set("你您")


def _topic_tokens(question):
    """Content words of the question once kin and framing words are gone."""
    value = KIN_RE.sub(" ", normalize_kin(question))
    value = _ABSENT_KIN_RE.sub(" ", value)
    value = _TOPIC_STOP_RE.sub(" ", value)
    tokens, buf = [], ""
    for ch in value + " ":
        if "一" <= ch <= "鿿" and ch not in _TOPIC_SPLIT_CHARS:
            buf += ch
            continue
        if buf:
            tokens.append(buf)
        buf = ""
    return tokens


def _token_in(token, line):
    if len(token) == 1:
        return token in line
    return any(token[i:i + 2] in line for i in range(len(token) - 1))


def asks_absent_kin(question, story, history_text=""):
    """True when the question is about a relative no story sentence names:
    the only case where 「原文没有」 is certain (r208)."""
    present, absent = _asked_kin(question, story, history_text)
    return absent and not present


def _asked_kin(question, story, history_text=""):
    q = normalize_kin(question)
    q_kin = kin_names(q) - _GENERIC_KIN
    if not q_kin and re.search(r"[她他]", q):
        q_kin = kin_names(history_text) - _GENERIC_KIN  # 「她后来呢？」
    story_kin = set()
    for line in story:
        story_kin |= kin_names(line)
    absent = bool(_ABSENT_KIN_RE.search(q)) or bool(q_kin - story_kin)
    return q_kin & story_kin, absent


def asks_unwritten(question, story, history_text=""):
    """True when the question is about a relative or a thing the story never
    tells (no sentence of it shares the asked relative or topic)."""
    present, absent = _asked_kin(question, story, history_text)
    if absent and not present:
        return True
    q = normalize_kin(question)
    q_kin = kin_names(q) - _GENERIC_KIN
    if present or q_kin or (kin_names(q) & _GENERIC_KIN) or _HOME_RE.search(q) \
            or _NAME_Q_RE.search(q):
        return False
    tokens = _topic_tokens(question)
    if not tokens:
        return False
    # r167: one-character leftovers (「养」 of 「养过小狗」) say little; the
    # longer words carry the topic when there are any.
    longer = [token for token in tokens if len(token) > 1]
    tokens = longer or tokens
    return not any(_token_in(token, line) for token in tokens for line in story
                   if not line.rstrip("」』”").endswith(("？", "?")))


# r196 P2: a family question with a topic besides the relative (「宠还是严」
# 「走累了会等你吗」) gets only the lines on that topic and their continuations;
# lines that merely name the relative are not sent.  Words for how a parent
# treats a child are widened to the story's own wording for that (generic
# lexicon of the 宠/严 contrast, not tied to any question).
_ATTITUDE_WIDEN = (
    (re.compile(r"严|紧|管|凶|厉|苛|规矩"), ("严苛", "要求")),
    (re.compile(r"宠|惯|纵|宽松|温柔|温和|和气|慈"), ("原谅", "奖励", "温柔")),
)
# r206: a question on how a relative died (「怎样离开的」「去世」) is answered
# in the story by the funeral scene; the generic wording of death is widened
# to the words such scenes use.  Matched on the whole question, so 「离开家」
# (leaving home) does not count.
# r207 Q1: 「死」 only as a word on dying (not 「半死」「死海」); 「离开」 only
# with nothing, a pronoun or 人世 after it (not 「离开那间研究所」); 「走」 only
# as 「怎么走的」 (not 「你走了以后」).
DEATH_Q_RE = re.compile(
    r"去世|过世|离世|逝世|病逝|辞世|亡故|身故|葬礼|丧事|丧礼|下葬|不在人世|"
    r"(?<![半要该找累饿气笑烦])死(?:去|了|于|因|亡|后|掉|的)|之死|"
    r"(?:[她他]们?|父母|父亲|母亲|爸妈?|妈妈?|外婆|奶奶|爷爷|外公|姨妈|家人)"
    r"(?:都|早已|已经)?不在了|"
    r"(?:怎样|怎么|如何|何时|什么时候|哪年)走的(?=[\s，,。？?！!呢吗啊]|$)|"
    r"(?:怎样|怎么|如何|为什么|为何|何时|什么时候)离开(?:了)?"
    r"(?:人世|人间|你们?|我们?|她们?|他们?)?(?:的|了)?(?=[\s，,。？?！!呢吗啊]|$)|"
    r"离开(?:了)?(?:人世|人间)")
DEATH_WIDEN = ("葬礼", "丧服", "去世", "离世", "过世", "墓")


def topic_widen(question):
    """Extra topic words for a question by its generic wording (r206)."""
    return list(DEATH_WIDEN) if DEATH_Q_RE.search(str(question or "")) else []


# 「她是个怎样的人」「性格」: an open portrait, not a topic question.
_PORTRAIT_RE = re.compile(r"怎样的人|怎么样的人|什么样的人|哪种人|为人|性格|脾气|个性")


def _focus_tokens(question):
    """Topic words (≥2 chars) of a family question, widened for 宠/严."""
    if _PORTRAIT_RE.search(question):
        return []
    tokens = [t for t in _topic_tokens(question) if len(t) > 1]
    extra = []
    for t in _topic_tokens(question):
        for pat, words in _ATTITUDE_WIDEN:
            if pat.search(t):
                extra += [w for w in words if w not in extra]
    extra += [w for w in topic_widen(question) if w not in extra and w not in tokens]
    return tokens + extra


def _unmatched_selection(question, story, history_text, semantic, chosen=()):
    """r208: candidates for a question no story sentence shares a word with:
    the closest ones by meaning when a ranker is given, else ``chosen``."""
    if semantic is not None:
        asked = question
        if history_text and not kin_names(normalize_kin(question)):
            asked = "%s %s" % (history_text, question)  # 「她后来呢？」
        chosen = semantic(asked, story) or chosen
    return AnchorSelection([story[index] for index in sorted(chosen)],
                           unmatched=True)


def select_lines(question, story, history_text="", limit=LINES_MAX, semantic=None):
    """Story sentences related to the question (kin first, then words).

    r167: only sentences that share the asked relative, a topic word, a
    childhood heading (for an open childhood question) or continue such a
    sentence are picked; nothing is padded in, so the result may be empty.

    r208: ``semantic(question, story) -> indices`` ranks by meaning and is
    used only when the words match nothing.
    """
    if asks_absent_kin(question, story, history_text):
        return AnchorSelection([], unwritten=True)
    if asks_unwritten(question, story, history_text):
        return _unmatched_selection(question, story, history_text, semantic)
    q = normalize_kin(question)
    q_kin = kin_names(q)
    h_kin = kin_names(history_text)
    if not q_kin and re.search(r"[她他]", q):
        # 「她对你严格吗？」 after 「说说你母亲吧。」: the pronoun is that relative.
        q_kin = set(h_kin)
    generic_kin = bool(q_kin & _GENERIC_KIN) or bool(_HOME_RE.search(q))
    tokens = _topic_tokens(question)
    if not q_kin and not tokens:
        # 「然后呢？」: the relative talked about just before.
        q_kin = set(h_kin)
    q_chars = _content_chars(q) - set("你您吗呢啊吧")
    q_bi = {b for b in _bigrams(q) | _bigrams(history_text) if _content_bigram(b)}
    childhood = bool(_CHILDHOOD_RE.search(q))
    name_q = bool(_NAME_Q_RE.search(q))
    open_q = not q_kin and not tokens
    focus = None
    focus_words = _focus_tokens(question) if q_kin and not name_q else []
    if focus_words:
        hits = [i for i, line in enumerate(story)
                if not line.rstrip("」』”").endswith(("？", "?"))
                and (kin_names(line) or (i > 0 and kin_names(story[i - 1])))
                and any(_token_in(token, line) for token in focus_words)]
        if hits:
            focus = focus_words
    # r201 P1: the question has a topic besides the relative, but no line on
    # that topic: send at most two lines about the asked relative instead of
    # every line naming them (that is how unrelated scenes got into drafts).
    zero_focus = bool(focus_words) and focus is None
    raw, rel, scene = [], [], []
    for index, line in enumerate(story):
        if line.rstrip("」』”").endswith(("？", "?")):
            raw.append(None)  # the story's own questions carry no fact
            rel.append(False)
            scene.append(False)
            continue
        line_kin = kin_names(line)
        score = 0.0
        score += 3.0 * len(q_kin & line_kin)
        if "父母" in q_kin and line_kin & {"父亲", "母亲"}:
            # r196: 「母亲与父亲…」 is both parents, as good as 「父母」
            score += 3.0 if {"父亲", "母亲"} <= line_kin else 2.0
        if q_kin & {"父亲", "母亲"} and "父母" in line_kin:
            score += 2.0
        score += 1.0 * len(h_kin & line_kin)
        score += 0.8 * len(q_bi & _bigrams(line))
        score += 0.4 * len(q_chars & _content_chars(line))
        if line_kin:
            score += 0.5
        in_childhood = bool(_CHILDHOOD_RE.search(_HEADINGS.get(line, "")))
        if childhood and in_childhood:
            score += 1.0
        vocative = name_q and _VOCATIVE_RE.match(line)
        if vocative:
            # outranks a line that only names the asked relative (3.5)
            score += 5.0
        kin_hit = bool(q_kin & line_kin) or (
            "父母" in q_kin and line_kin & {"父亲", "母亲"}) or (
            q_kin & {"父亲", "母亲"} and "父母" in line_kin) or (
            generic_kin and line_kin)
        related = bool(kin_hit or vocative
                       or any(_token_in(token, line) for token in tokens if len(token) > 1)
                       or (open_q and (line_kin or (childhood and in_childhood))))
        if focus is not None:
            # r196 P2: on the asked topic, and either naming a relative or
            # right after a line that does (same scene)
            near_kin = bool(line_kin) or (index > 0 and bool(kin_names(story[index - 1])))
            related = bool(vocative or (near_kin and any(
                _token_in(token, line) for token in focus)))
        raw.append(score)
        rel.append(related)
        scene.append(bool(related and (
            (focus is not None and not vocative)
            or any(_token_in(token, line) for token in tokens if len(token) > 1))))
    own_score, own_rel = list(raw), list(rel)
    # A sentence that goes on about her (「她没有掉一滴眼泪。」) after a matching
    # one continues the same scene and inherits most of its score.
    for index in range(1, len(raw)):
        line = story[index]
        if raw[index] is not None and raw[index - 1] and not kin_names(line) \
                and re.match(r"她|少女", line):
            raw[index] = max(raw[index], 0.95 * raw[index - 1])
            rel[index] = rel[index] or rel[index - 1]
    scored = []
    for index, score in enumerate(raw):
        if score is None or not rel[index]:
            continue
        # A sentence right after a matching one usually continues the scene
        # (「在父母的葬礼上…」 → 「她没有掉一滴眼泪。」).
        prev = raw[index - 1] if index >= 1 and raw[index - 1] else 0.0
        prev2 = raw[index - 2] if index >= 2 and raw[index - 2] else 0.0
        total = score + 0.5 * prev + 0.35 * prev2
        if total > 0:
            scored.append((total, -index, index))
    scored.sort(reverse=True)
    if zero_focus:
        chosen = _zero_focus_pick(q, q_kin, generic_kin, story,
                                  [item[2] for item in scored])
        return _unmatched_selection(question, story, history_text, semantic, chosen)
    if limit == LINES_MAX:
        chosen = _ranked_pick(own_score, own_rel, rel, scene,
                              topic=focus is not None)
    else:
        chosen = sorted(item[2] for item in scored[:limit])
    if not chosen:
        return _unmatched_selection(question, story, history_text, semantic)
    return AnchorSelection([story[index] for index in chosen])


# r207 Q2: how many story lines one family turn gets.  r206w measured 4.4
# lines a turn, 58% of them unrelated to the question; the continuation bonus
# also ranked a follow-on line (「她是一个淡然的小女孩」) above the line that
# actually matched.  Lines are now ranked by their own score and only lines
# that match the question themselves are sent; a follow-on line is added only
# for a question naming a topic or scene (see _ranked_pick).
PICK_MAX = 3
PICK_OPEN_MAX = 4
PICK_RATIO = 0.7


def _ranked_pick(own_score, own_rel, rel, scene, topic=False, cap=None,
                 ratio=PICK_RATIO):
    """topic: the question's topic words hit lines (r196 focus); those lines
    are the answer, so no score bar applies among them.  Otherwise (an open
    question on a relative) lines below ``ratio`` of the best are dropped.
    scene[i]: line i matched a topic word of the question (not only the
    relative); the lines continuing it are added while there is room."""
    cap = cap or (PICK_MAX if topic else PICK_OPEN_MAX)
    primaries = [i for i, score in enumerate(own_score)
                 if score is not None and own_rel[i] and score > 0]
    if not primaries:
        return []
    primaries.sort(key=lambda i: (-own_score[i], i))
    best = own_score[primaries[0]]
    if not topic:
        primaries = [i for i in primaries if own_score[i] >= ratio * best]
    chosen = primaries[:cap]
    # A scene the question names (「葬礼那天你哭了吗」) goes on in the next
    # lines (「她依旧把头发束得很好」「她没有掉一滴眼泪」); they are added while
    # there is room.
    for i in sorted(chosen):
        if not scene[i]:
            continue
        nxt = i + 1
        while len(chosen) < cap and nxt < len(rel) and rel[nxt] \
                and not own_rel[nxt]:
            if nxt not in chosen:
                chosen.append(nxt)
            nxt += 1
    return sorted(chosen)


ZERO_FOCUS_MAX = 2


def _covers_kin(q_kin, line_kin, generic_kin):
    return bool(q_kin & line_kin) or (
        "父母" in q_kin and bool(line_kin & {"父亲", "母亲"})) or (
        bool(q_kin & {"父亲", "母亲"}) and "父母" in line_kin) or (
        generic_kin and bool(line_kin))


def _kin_share(q_kin, line_kin):
    """Share of the asked relatives a line names (「父母」 = father and mother)."""
    def persons(kin):
        out = set(kin) - _GENERIC_KIN
        if "父母" in out:
            out = (out - {"父母"}) | {"父亲", "母亲"}
        return out
    asked = persons(q_kin)
    if not asked:
        return 0.0
    return len(asked & persons(line_kin)) / len(asked)


def _zero_focus_pick(q, q_kin, generic_kin, story, candidates):
    """r201 P1 / r205 P1: lines for a family question whose topic words hit
    nothing in the story.

    The asked topic is not written, so no scene is sent (quarrel, funeral:
    r201 measured 66% of the old picks unrelated to the question and the
    draft tacked them on after 「没有印象」).  Only the earliest line naming
    the asked relative -- the one that introduces them -- is kept; a line
    naming more of the asked relatives wins (then the one sharing the
    question's own words), and a relative it misses gets their own earliest
    line.  No line on the relative: nothing is sent."""
    own = {b for b in _bigrams(KIN_RE.sub(" ", q)) if _content_bigram(b)}
    asked_lines = []
    for index in sorted(candidates):
        line_kin = kin_names(story[index])
        if _covers_kin(q_kin, line_kin, generic_kin):
            asked_lines.append((index, _kin_share(q_kin, line_kin)))
    if not asked_lines:
        return []
    best = max(share for _, share in asked_lines)
    if best == 0:
        # 「家人」「一家」 with no one named: the first lines on the family
        # introduce it; there is no single relative to pick.
        return [index for index, _ in asked_lines[:ZERO_FOCUS_MAX]]
    # among the lines naming the most asked relatives: the one sharing most
    # of the question's own words (「住在什么样的地方」), then the earliest
    first = min((index for index, share in asked_lines if share == best),
                key=lambda index: (-len(own & _bigrams(story[index])), index))
    chosen = [first]
    if 0 < best < 1:
        def persons(kin):
            out = set(kin) - _GENERIC_KIN
            return (out - {"父母"}) | {"父亲", "母亲"} if "父母" in out else out
        missing = persons(q_kin) - persons(kin_names(story[first]))
        for index, _ in asked_lines:
            if len(chosen) >= ZERO_FOCUS_MAX or not missing:
                break
            got = missing & persons(kin_names(story[index]))
            if got and index not in chosen:
                chosen.append(index)
                missing -= got
    return sorted(chosen[:ZERO_FOCUS_MAX])


UNMATCHED_NOTE = (
    "【先看这几句答不答得上】上面是和这一问意思最接近的旧事，用词可能和他问的不同，"
    "也可能没有写到他问的事。哪一句回答了他，就照那一句正面回答，不要先说记不清；"
    "都没有回答，就说没有印象或记不清，再说一句她此刻的看法，这几句旧事一句也不接在后面。")


UNWRITTEN_NOTE = (
    "【这一问旧事里没有】对方问到的人或事，她的旧事里没有。回答就两句："
    "第一句直接回应他问的那件事——没有印象，或记不清了；第二句是她此刻对这件事"
    "的看法。别的往事一句也不搬来；只说记不记得，不说自己会不会编、补、替它"
    "想象，也不提「这一问」「这件事我不答」这类话。")


def _speaker_label(line):
    speaker = quote_speaker(line)
    if not speaker:
        return ""
    if speaker == UNKNOWN_SPEAKER:
        return "（说话人原文未写明）"
    return "（%s说）" % speaker


def anchor_note(lines, story=None, cite=True):
    """r157 P1: with ``story`` the whole story is listed in its own order
    (fixed text, cache-friendly) and the selected ``lines`` are only named
    after it as the closest ones; numbers then refer to ``story``.
    r167: an empty ``AnchorSelection`` marked ``unwritten`` still lists the
    story (for checking) and ends with ``UNWRITTEN_NOTE``."""
    unwritten = bool(getattr(lines, "unwritten", False))
    unmatched = bool(getattr(lines, "unmatched", False))
    if not list(lines) and not ((unwritten or unmatched) and story):
        return ""
    if not cite:
        return plain_anchor_note(lines, story, unwritten)
    if story:
        body = "\n".join("S%d：%s%s" % (i + 1, _speaker_label(line), line)
                         for i, line in enumerate(story))
        near = [i + 1 for i, line in enumerate(story) if line in lines]
        if near:
            body += "\n★ 和这一问最相关的是：%s" % "、".join("S%d" % n for n in near)
    else:
        body = "\n".join("S%d：%s" % (i + 1, line) for i, line in enumerate(lines))
    return ("【旧事原句】讲到家人和童年往事时，事实只能取自下面这些原句：\n%s\n"
            "用法：讲往事的每一句都在句尾标上所依据原句的编号，例如「……[S2]」，"
            "一句只转述所标原句里有的内容，用第一人称「我」说；原句没有的人物、动作、"
            "地点、吃食和当时的心情一律不添，也不替当时的自己或家人补原因和解释"
            "（体力、性情、本事之类）；原句没写是谁做的，就不说是谁做的；"
            "谁对谁、谁辜负谁不换人；引语前括号里是说话人，引语只能安在这个人身上，"
            "写着说话人未写明的，不说是哪位家人说的；原句写着无人知晓、不曾知晓的，就照样说不知道，"
            "也不要用「那时我不曾知晓，……」把她不知道的那部分内容说出来。"
            "问到原句里没有的细节，直说不记得，接着说她此刻的看法，不声明自己"
            "编不编、补不补。往事之外最多再说一句"
            "她自己此刻的看法，这一句不标号，也不含家人做过的事。编号只是给核对用的，"
            "照常说话，不要提到「原句」「编号」。" % body
            + ("\n" + UNWRITTEN_NOTE if unwritten else "")
            + ("\n" + UNMATCHED_NOTE if unmatched else ""))



def plain_anchor_note(lines, story=None, unwritten=False):
    """r172 P1: past-event lines for the DS *content draft* (12-15 架构).

    Same facts and order as :func:`anchor_note` but as plain card lines: no
    ``S#`` numbers and no request to tag sentences, so nothing like ``[S2]``
    can reach the voice model or the user.  The closest lines are marked ★.
    """
    chosen = list(lines)
    unmatched = bool(getattr(lines, "unmatched", False))
    if unmatched and chosen:
        # r205 P1: the rest of the story is not sent; it only invited
        # unrelated scenes onto the end of 「没有印象」.
        story = None
    source = list(story or chosen)
    if unmatched:
        return ("【旧事原句】讲到她本人家人和童年往事时，事实只能取自下面这些原句：\n%s\n"
                "只转述原句里有的人物、动作和话；谁对谁做了什么、谁说的话都不换人，"
                "原句没写是谁做的就不说是谁；原句没有的细节、原因和心情不添。\n%s"
                % ("\n".join("- %s%s" % (_speaker_label(line), line) for line in source),
                   UNMATCHED_NOTE))
    body = "\n".join("%s%s%s" % ("★ " if story and line in chosen else "- ",
                                   _speaker_label(line), line) for line in source)
    return ("【旧事原句】讲到她本人家人和童年往事时，事实只能取自下面这些原句"
            "（★ 是和这一问最相关的；回答只用 ★ 原句，其余原句只帮你看清前后，"
            "不要捎进回答，也不要拿来收尾）：\n%s\n"
            "只转述原句里有的人物、动作和话；谁对谁做了什么、谁说的话都不换人，"
            "原句没写是谁做的就不说是谁；原句没有的细节、原因和心情不添，"
            "原句写着无人知晓的就照样说不知道；问到原句里没有的事，直接说没有印象或记不清。"
            % body + ("\n" + UNWRITTEN_NOTE if unwritten else ""))


# ---------------------------------------------------------- verification
# r150: framing words around a remembered detail (「外婆的事，我只记得…」
# 「我对他记得清楚的是…」) are not story content; a bare topic clause
# (「外婆的事」) is never a sentence on its own.
_FRAME_RE = re.compile(
    r"我(?:对[他她们]{1,2})?(?:只|还|倒是|最)?(?:记得|记住|记着)(?:清楚|最清楚)?的?(?:是|就是|只有)?|"
    r"(?:我)?(?:只|还)?(?:记得|记着)(?:的是|的就是|的只有)?")
_TOPIC_CLAUSE_RE = re.compile(r"^\s*(?:至于|说到|关于)?[^，,。；;]{1,6}的(?:事情?|话)\s*$")


def _frame_free(value):
    return _FRAME_RE.sub("", value)


# r152 P3: a first-person knowing frame (「我记得」「后来才明白」「如今」…) that is
# not itself negated (「并不知道」「不曾知晓」 are the story's own stance).
_KNOW_FRAME_RE = re.compile(
    r"记得|知道|明白|晓得|知晓|懂得?|发现|发觉|意识到|察觉|后来才|才知|如今|现在想来|回头看")
_KNOW_NEG_RE = re.compile(r"(?:不|没有?|未|从未|不曾|未曾|并不|从不)(?:曾)?$")
_UNKNOWN_CLAUSE_SPLIT_RE = re.compile(r"[，,；;：:—]")


def _know_frame(plain):
    for match in _KNOW_FRAME_RE.finditer(plain):
        if not _KNOW_NEG_RE.search(plain[max(0, match.start() - 4):match.start()]):
            return True
    return False


def _hidden_chars(line):
    """Content of a story line that the line says she did not know."""
    story = _persons_story(line)
    marker = _UNKNOWN_SRC_RE.search(story)
    if not marker:
        return set()
    # 「无人知晓她问了什么，但此后…」: only the rest of the marker clause is
    # hidden.  「少女不曾知晓，外婆一直…」: the marker clause is bare, so the
    # clauses after it are the hidden part.
    clauses = _UNKNOWN_CLAUSE_SPLIT_RE.split(story)
    for index, clause in enumerate(clauses):
        hit = _UNKNOWN_SRC_RE.search(clause)
        if not hit:
            continue
        rest = clause[hit.end():]
        if len(_content_chars(rest)) < 2:
            rest = "".join(clauses[index + 1:])
        return _content_chars(rest) - _content_chars("不曾知晓无人从未得")
    return set()


# r153: on strict (family) turns the outer frame does not matter.  「那时我不曾
# 知晓，外婆的目光一直…」 negates the knowing and still tells, in her own voice,
# what the narration kept from her.  Only a sentence that leaves the hidden part
# open (「我不知道外婆是否一直看着我」) may touch it.
_UNCERTAIN_RE = re.compile(r"是否|是不是|有没有|会不会|可曾|或许|也许|兴许|大概|说不定")
# 「我不知道她问了什么」 keeps the hidden part open: not-knowing + a question word.
_NOT_KNOWN_RE = re.compile(r"不(?:曾|会)?(?:知道|知晓|晓得|清楚)|无人知|没人知|不知")
_OPEN_QUESTION_RE = re.compile(r"什么|谁|哪|何|怎样|怎么|为何|为什么")


def fills_unknown(plain, sources, strict=False):
    """True when ``plain`` tells what a source line says was unknown.

    Non-strict (lore routes): only a knowing frame counts (r143 ruling: the
    fact itself is true).  Strict (her family past): any restatement of the
    hidden part counts, negated frame or not, unless it is left uncertain.
    Saying 「不曾知晓」 as well does not help: 「我记得自己不曾知晓，外婆一直…」
    still tells, from her side, the part the narration kept from her.
    """
    plain = TAG_RE.sub("", str(plain or ""))
    if strict:
        if _UNCERTAIN_RE.search(plain) or (
                _NOT_KNOWN_RE.search(plain) and _OPEN_QUESTION_RE.search(plain)):
            return False
    elif not _know_frame(plain):
        return False
    have = _content_chars(plain)
    for line in sources or []:
        hidden = _hidden_chars(line)
        if len(hidden) >= 3 and len(hidden & have) >= 0.5 * len(hidden):
            return True
        if strict:
            # A hidden part told in pieces: each hidden clause on its own.
            for clause in _hidden_clauses(line):
                if len(clause & have) >= HIDDEN_CLAUSE_SHARE * len(clause):
                    return True
    return False


_STANCE_RE = re.compile(r"不曾知晓|从未知晓|未曾知晓|无从得知|不得而知")


def keeps_unknown_open(plain, sources):
    """A sentence that says she does not know what a story line leaves unknown.

    It must touch that line (a relative it names or two hidden characters),
    leave the hidden part open (already checked by ``fills_unknown``), and add
    no action or feeling the line does not carry.
    """
    plain = TAG_RE.sub("", str(plain or ""))
    if not (_NOT_KNOWN_RE.search(plain) or _STANCE_RE.search(plain)
            or _UNCERTAIN_RE.search(plain)):
        return False
    have = _content_chars(plain)
    kin = kin_names(plain)
    norm = normalize_kin(plain)
    for line in sources or []:
        hidden = _hidden_chars(line)
        if len(hidden) < 3:
            continue
        if not ((kin and _kin_covered(kin, kin_names(line)))
                or len(hidden & have) >= 2):
            continue
        story = _persons_story(line)
        if any(word not in story for pattern in (ADDED_ACTION_RE, ADDED_FEELING_RE)
               for word in set(pattern.findall(norm))):
            continue
        # Any other clause naming a person (「只知道她偷偷哭过」) must be
        # backed by the story like an ordinary past sentence.
        if any(_PERSON_CLAUSE_RE.search(clause)
               and _sentence_pass(clause, sources, "")
               for clause in _UNKNOWN_CLAUSE_SPLIT_RE.split(plain)
               if clause.strip() and not (_NOT_KNOWN_RE.search(clause)
                                          or _STANCE_RE.search(clause)
                                          or _UNCERTAIN_RE.search(clause))):
            continue
        return True
    return False


_PERSON_CLAUSE_RE = re.compile(r"她|他|" + KIN_RE.pattern)


HIDDEN_CLAUSE_SHARE = 0.6
# Clauses that only say "for however long / every night" carry no hidden fact.
_DURATION_ONLY_RE = re.compile(
    r"^(?:无论|不论|不管)?[^，,]{0,6}(?:多久|多少年|多少日子|几年)$|"
    r"^(?:日日|夜夜|天天|年年|每日|每夜)(?:如此|皆然|如是)?$|^(?:始终|一直)?如此$")


def _hidden_clauses(line):
    story = _persons_story(line)
    clauses = _UNKNOWN_CLAUSE_SPLIT_RE.split(story)
    for index, clause in enumerate(clauses):
        hit = _UNKNOWN_SRC_RE.search(clause)
        if not hit:
            continue
        # Same split as _hidden_chars: 「无人知晓X，但此后…」 hides X only.
        rest = [clause[hit.end():]]
        if len(_content_chars(rest[0])) < 2:
            rest = clauses[index + 1:]
        out = []
        for piece in rest:
            piece = re.sub(r"[。！？!?…]+$", "", piece.strip())
            chars = _content_chars(piece) - _content_chars("不曾知晓无人从未得")
            if len(chars) >= 4 and not _DURATION_ONLY_RE.match(piece):
                out.append(chars)
        return out
    return []


def _near_quote(plain, quotes):
    """The story sentence ``plain`` all but quotes, or None.

    The quoted sentence must also carry every relative, added action and
    feeling ``plain`` names, so a new family event still fails.
    """
    view = _persons_story(TAG_RE.sub("", plain))
    mine = _bigrams(view)
    if len(mine) < 4:
        return None
    for line in quotes or []:
        story = _persons_story(line)
        if len(mine & _bigrams(story)) < QUOTE_SHARE_MIN * len(mine):
            continue
        if not _kin_covered(kin_names(plain), kin_names(line)):
            continue
        if any(_swapped_person(clause, line) for clause in re.split(r"[，,；;：:—]", plain)):
            continue
        norm = normalize_kin(plain)
        if any(word not in story for pattern in (ADDED_ACTION_RE, ADDED_FEELING_RE)
               for word in set(pattern.findall(norm))):
            continue
        return line
    return None


# r157 P3: a leading clause that only says she remembers (「记得清的地方不多：」)
# frames the memory; it holds no family fact of its own.
_LEAD_FRAME_RE = re.compile(
    r"^([^，,：:；;。！？]{0,14}?(?:记得|记住|记着|印象|想起|说起|提起|记忆)"
    r"[^，,：:；;。！？]{0,10})[：:，,]\s*")
_QUOTED_RE = re.compile(r"「([^「」]{1,40})」")
# what is left of a clause around a verbatim quotation: who said or called it
_SPEECH_CHARS = set("唤叫喊称呼管说讲道问答")
QUOTE_FRAME_MAX = 2


_COLON_FRAME_RE = re.compile(r"^([^，,：:；;。！？]{2,16})[：:]\s*")
# r157: everyday words for what the story says in its own words.
_PARAPHRASES = (
    (re.compile(r"(?:落|流|掉)(?:下|了)?(?:一滴)?(?:眼)?泪"), "掉一滴眼泪"),
    (re.compile(r"(?:去世|离世|过世)"), "葬礼"),
    # r159: travelling together — 「母亲带我去过冰川星球」 retells
    # 「母亲…一同行于巨大的冰川星球」.
    (re.compile(r"(?:带着?我|陪着?我|和我一起|与我一同)(?:去过|去了|去|走过|到过|行于)"),
     "一同行于"),
    # r164: everyday synonyms for the story's own relationship words, so a faithful paraphrase is not judged new.
    (re.compile(r"(?:彼此)?相爱(?:着)?"), "爱着彼此"),
    (re.compile(r"(?:吵架|争吵|拌嘴|吵嘴|起争执|起冲突)"), "争执"),
)


def paraphrase(plain):
    for pattern, story_word in _PARAPHRASES:
        plain = pattern.sub(story_word, plain)
    return plain


def strip_lead_frame(plain):
    """``plain`` without a leading remembering frame (「记得清的地方不多：」
    「留下的多半是声音：」), or ``plain`` itself."""
    m = _LEAD_FRAME_RE.match(plain) or _COLON_FRAME_RE.match(plain)
    if not m or kin_names(m.group(1)) or re.search(r"[她他]", m.group(1)):
        return plain
    rest = plain[m.end():]
    return rest if len(re.findall(r"[\u4e00-\u9fff]", rest)) >= 4 else plain


def _literal_quotes(plain, literal_text):
    """Quotations in ``plain`` that the story carries word for word."""
    flat = re.sub(r"\s+", "", literal_text or "")
    found = []
    for m in _QUOTED_RE.finditer(plain):
        inner = re.sub(r"\s+", "", m.group(1)).strip("，,。…")
        if inner and inner in flat:
            found.append(m.group(0))
    return found


# r164: time / connective words carry no story fact of their own (「后来，」
# 「作了如今的名字」); a clause is judged on what is left.
_TIME_WORD_RE = re.compile(
    r"再后来|后来|如今|现在|当时|那时候|那时|此后|之后|从此|起初|最初|除此之外|此外|另外|至于|"
    # memory frames: 「父亲留在我记忆里的，是…」「留给我的印象」
    r"留(?:在|给)(?:我的?)?(?:记忆|印象)(?:里|中)?的?|(?:我的?)?(?:记忆|印象)(?:里|中)的?|"
    r"印象(?:最深|不深)的?|只记得|还记得")
# r164: a sentence that only says she does not know / remember something.
_UNKNOWING_RE = re.compile(
    r"不记得|记不清|记不太清|记不得|记得的不多|记得不多|想不起|没有(?:这样|这种|什么)?的?印象|"
    r"不清楚|不知道|说不上|说不准|不晓得|答不上来?|不敢多说|说不清")
UNKNOWING_EXTRA_MAX = 4


def only_unknowing(plain, sources, question=""):
    """True when ``plain`` asserts nothing beyond her not knowing (「父亲待我是否
    严厉，我没有这样的印象。」「除此之外，她喜欢什么，我记得的不多。」).

    Each clause is the not-knowing clause itself, a question / topic clause
    whose words come from the user's question or one story sentence, or a
    bare connective.  Added actions, feelings and relation verbs never pass.
    """
    plain = TAG_RE.sub("", str(plain or "")).strip()
    if not _UNKNOWING_RE.search(plain) or _YOU_RE.search(plain):
        return False
    if ADDED_ACTION_RE.search(plain) or ADDED_FEELING_RE.search(plain) \
            or any(verb in plain for verb in RELATION_VERBS):
        return False
    q_chars = _content_chars(question)
    line_chars = [_content_chars(_persons_story(line)) for line in sources]
    for clause in re.split(r"[，,；;：:—]", plain):
        rest = _UNKNOWING_RE.sub("", _TIME_WORD_RE.sub("", clause))
        extra = _content_chars(normalize_kin(rest)) - q_chars - set("父母亲外婆姨妈")
        asks = bool(_OPEN_QUESTION_RE.search(clause) or _UNCERTAIN_RE.search(clause))
        if len(extra) <= (UNKNOWING_EXTRA_MAX if asks or _UNKNOWING_RE.search(clause)
                          else UNKNOWING_EXTRA_MAX - 2):
            continue
        if not asks:
            return False  # a statement of its own: the normal check judges it
        best = max((len(extra & lc) for lc in line_chars), default=0)
        if best < CHAR_SHARE_MIN * len(extra):
            return False
    return True


def _sentence_pass(sentence, sources, question="", literal=None):
    """Why ``sentence`` is not supported by ``sources`` ("" = supported).

    Words the user's own question supplies (「谁最宠你」 → 「最宠」) count as
    known for the content share; the action / feeling lists are judged
    against the story only.  ``literal`` (default ``sources``): text whose
    verbatim quotations (「阿阮」) count as backed wherever they appear.
    """
    if not sources:
        return "no_source"
    # r167: judged before the lead frame (「母亲对我说：」) is stripped.
    if quote_misattributed(TAG_RE.sub("", sentence), sources):
        return "role:speaker"
    plain = paraphrase(strip_lead_frame(TAG_RE.sub("", sentence).strip()))
    if _YOU_RE.search(plain):
        return "addressee"
    quoted = _literal_quotes(plain, "".join(literal if literal is not None else sources))
    for q in quoted:
        plain = plain.replace(q, "「」")
    story_text = "".join(sources)
    story_view = _persons_story(story_text)
    chars = _content_chars(plain)
    q_chars = _content_chars(question)
    line_chars = [_content_chars(_persons_story(line)) for line in sources]
    # Each clause must rest on one story sentence; the union of many lines
    # would let any wording through.
    polar, soft = [], []
    for clause in re.split(r"[，,；;：:—]", plain):
        if _TOPIC_CLAUSE_RE.match(clause):
            continue
        c_chars = _content_chars(_frame_free(_TIME_WORD_RE.sub("", clause))) - q_chars
        if "「」" in clause and len(c_chars - _SPEECH_CHARS) <= QUOTE_FRAME_MAX:
            continue  # 「家里唤我「阿阮」」: the quotation is the content
        if len(c_chars) < 2:
            continue
        best_i = max(range(len(line_chars)), key=lambda i: len(c_chars & line_chars[i]))
        best = len(c_chars & line_chars[best_i])
        if best < CHAR_SHARE_MIN * len(c_chars):
            if best >= SOFT_SHARE_MIN * len(c_chars) and not kin_names(clause):
                # r159: a short clause in everyday words (「我在途中会停下来」
                # for 「在途中喘息、驻足」) may lean on the story sentence its
                # neighbouring clauses retell in full; judged after the loop.
                soft.append((clause, best_i))
                continue
            return "content"
        polar.append((clause, best_i, best))
    anchored = {i for _, i, share in polar}
    for clause, best_i in soft:
        if best_i not in anchored:
            return "content"
    story_kin = kin_names(story_text)
    if "他们" in story_text and story_kin:
        story_kin = story_kin | {"父母"}  # r167: see ``_swapped_person``
    if not _kin_covered(kin_names(plain), story_kin):
        return "kin"
    for pattern in (ADDED_ACTION_RE, ADDED_FEELING_RE):
        for word in set(pattern.findall(normalize_kin(plain))):
            if quoted and word in ("叫我", "喊我"):
                continue  # 「家里叫我「阿阮」」: the verbatim name is the fact
            if word in ("叫我", "喊我", "唤我") and _speaker_calls_her(plain, sources):
                continue  # r167: 「外婆这样叫我」 for her own 「阿阮……」 line
            if word not in story_view:
                return "added:" + word
    verb = role_conflict(plain, sources)
    if verb:
        return "role:" + verb
    best = max(sources, key=lambda line: len(_content_chars(plain)
                                             & _content_chars(_persons_story(line))))
    if _UNKNOWN_SRC_RE.search(best) and not _NEG_RE.search(plain):
        return "unknown_filled"
    if fills_unknown(plain, [best]):
        return "unknown_filled"
    if _UNKNOWN_SRC_RE.search(best) and _KNOWING_RE.search(plain) \
            and not _UNKNOWN_SRC_RE.search(plain) and "不" not in plain:
        return "unknown_filled"
    # r157 P3: polarity is compared clause by clause with the sentence each
    # clause rests on (「穿一身丧服，没有掉一滴眼泪」 spans two story lines).
    for clause, best_i, share in polar:
        source = sources[best_i]
        if _swapped_person(clause, source):
            return "role:swap"
        if share < 2:
            continue
        if _polarity_differs(clause, _persons_story(source)):
            return "polarity"
    return ""


def _neg_targets(value):
    """Content characters a negation in ``value`` applies to (next 3 chars)."""
    out = set()
    for m in _NEG_RE.finditer(value):
        out |= _content_chars(value[m.end():m.end() + 3]) - set("能有曾得")
    return out


def _polarity_differs(clause, source):
    """One side negates what the other affirms (「没有掉眼泪」/「掉了眼泪」).

    A negation about something the clause does not mention (「是辜负。他们
    没能遵守…」 vs 「辜负的是约定」) is no contradiction.
    """
    c_neg, s_neg = bool(_NEG_RE.search(clause)), bool(_NEG_RE.search(source))
    if c_neg == s_neg:
        return False
    if s_neg:
        return bool(_neg_targets(source) & _content_chars(clause))
    return bool(_neg_targets(clause) & _content_chars(source))


def _swapped_person(clause, source):
    """``clause`` gives a relative what the story gives another one
    (「父亲爱听戏」 when the story says 外婆 did): the part of ``source`` the
    clause matches best names other relatives only."""
    c_kin = kin_names(clause) - {"家人", "长辈"}
    if not c_kin:
        return False
    if not (kin_names(source) - {"家人", "长辈"}) and _STORY_SELF_RE.search(source) \
            and not re.search(r"我", clause):
        # r159: a story sentence about her alone (「她只借着火萤微弱的光…」)
        # retold with a relative as the doer (「父母…借着火萤的光做研究」).
        return True
    c_chars = _content_chars(clause)
    segs = [seg for seg in re.split(r"[；;。]", source) if seg.strip()]
    if len(segs) < 2:
        return False
    seg = max(segs, key=lambda part: len(c_chars & _content_chars(part)))
    s_kin = kin_names(seg)
    if "他们" in seg and s_kin:
        # r167: 「他们没能遵守和外婆的约定」 retold as 「父母没能…」; the story's
        # 他们 stands for the parents as in ``_same_person``.
        s_kin = s_kin | {"父母"}
    if not s_kin or not (c_chars & _content_chars(seg)):
        return False
    return not _kin_covered(c_kin, s_kin)


_THIRD_RE = re.compile(r"[她他]")
_TAG_AFTER_STOP_RE = re.compile(r"([。！？!?；;]+)(\s*(?:" + TAG_RE.pattern.lstrip("\\s*") + r"))")


def move_tags(text):
    """「…毛烘烘的。[S1]」 → 「…毛烘烘的[S1]。」 so the tag stays with its sentence."""
    return _TAG_AFTER_STOP_RE.sub(lambda m: m.group(2).strip() + m.group(1), str(text or ""))


# r155: 「跟不上大人们」 — the grown-ups of her childhood are her relatives.
_ELDERS_RE = re.compile(r"大人们|大人(?!物)")


# r157: 「家里唤我「X」」 — what she was called at home is a family fact.
_CALLED_RE = re.compile(r"(?:唤|叫|喊|称呼|管)(?:我|她)?(?:作|做|为)?「")


def _family_event(sentence):
    plain = TAG_RE.sub("", sentence)
    if _YOU_RE.search(plain):
        return False
    if _CALLED_RE.search(plain):
        return True
    # 「这份偏爱只在她那里最明显」: a relative named only by pronoun.
    return bool(kin_names(plain)) or bool(_THIRD_RE.search(plain)) \
        or bool(_ELDERS_RE.search(plain))


# r155: after a dropped sentence, a short clause with no person of its own
# (e.g. 「数完那些针脚。」) only finished the dropped one; kept alone it is a fragment.
_ORPHAN_PERSON_RE = re.compile(r"我|你|您|她|他|咱|它|" + KIN_RE.pattern)
ORPHAN_MAX_HAN = 8
_BACKREF_HEAD_RE = re.compile(
    r"^\s*(?:那|这|此)(?:也|便|就|正|倒)?(?:是|算是|件事|些事|些|事|一点|一句|一层)"
    r"|^\s*(?:那|这)(?:样|般)(?:的|说来|看来)")
_JOINT_END_RE = re.compile(r"[；;：:，,、—…]\s*$")


def orphan_after_drop(plain, joint):
    """True when ``plain`` cannot stand once the sentence before it is gone.

    ``joint``: the dropped sentence ended mid-thought (；：，), so this one
    continues it.
    """
    if _BACKREF_HEAD_RE.match(plain):
        # r164: 「那是后来的事了，我…」 points back at the sentence just
        # dropped; with it gone the pointer has nothing to point at.
        return True
    if _ORPHAN_PERSON_RE.search(plain):
        return False
    han = len(re.findall(r"[\u4e00-\u9fff]", plain))
    return joint or han <= ORPHAN_MAX_HAN


def _named_in(value):
    return bool(kin_names(value))


def restore_pronoun(sentence, sources, before, question=""):
    """A kept sentence opening on 她/他 whose relative was never named (its
    naming sentence was dropped) gets the name of the story line it rests on."""
    head = re.match(r"\s*([她他])", sentence)
    if not head or _named_in(before) or _named_in(question) or _named_in(sentence):
        return sentence
    best = max(sources, key=lambda line: len(_content_chars(sentence)
                                             & _content_chars(_persons_story(line))),
               default="")
    names = [n for n in KIN_RE.findall(best) if n not in ("家人", "长辈")]
    surfaces = {normalize_kin(n): n for n in names}
    if len(surfaces) != 1:
        return sentence
    return sentence[:head.start(1)] + names[0] + sentence[head.end(1):]


# r157 P2 thresholds for ``replacement``.  r162: ``verify`` no longer
# replaces failed sentences (it only drops them); the helper stays for probes.
REPLACE_SHARE_MIN = 0.5
SAID_SHARE_MAX = 0.7


def _cited_index(sentence, lines):
    nums = []
    for tag in TAG_RE.findall(sentence):
        nums += [int(n) for n in _TAG_NUM_RE.findall(tag)]
    return [n - 1 for n in nums if 1 <= n <= len(lines)], bool(nums)


def _window(indices, lines):
    """Cited sentences plus one on each side, in story order."""
    keep = sorted({j for i in indices for j in (i - 1, i, i + 1) if 0 <= j < len(lines)})
    return [lines[j] for j in keep]


REPLACE_SHARED_MIN = 3

# r159: a story sentence that opens on something the previous sentence set up
# (「将那花纹层层剥去后，……」) hangs in the air when quoted alone.
_ANAPHOR_LEAD_RE = re.compile(r"^[^，,。：:]{0,6}?[那这](?:些|份|种|个|张|只)?([\u4e00-\u9fff]{2})")
_CONNECTOR_LEAD_RE = re.compile(r"^(?:于是|然而|但是|可是|但|接着|随后)[，,]?\s*")


def dangling(line, said=""):
    """``line`` points back with 那/这 to a thing ``said`` never named."""
    lead = re.split(r"[，,：:]", strip_tags(line).strip(), 1)[0]
    m = _ANAPHOR_LEAD_RE.match(lead)
    if not m or m.group(1) in ("时候", "以后", "之后", "一年", "一天", "一刻"):
        return False
    return m.group(1) not in _persons_story(str(said or ""))


def _without_connector(text):
    rest = _CONNECTOR_LEAD_RE.sub("", text, count=1)
    return rest if len(re.findall(r"[\u4e00-\u9fff]", rest)) >= 4 else text


def replacement(plain, candidates, said=""):
    """``first_person`` of the candidate sentence ``plain`` retells, or "".

    The story sentence must share at least REPLACE_SHARED_MIN content
    characters and half of the sentence's, and name every relative it names.
    """
    view = paraphrase(strip_lead_frame(plain))
    chars = _content_chars(_frame_free(view))
    if len(chars) < 2:
        return ""
    kin = kin_names(view) - {"家人", "长辈"}
    best, share = "", 0
    for line in candidates:
        if _UNKNOWN_SRC_RE.search(line) or re.search(r"[？?]", line):
            continue
        if kin and not _kin_covered(kin, kin_names(line)):
            continue
        if not kin_names(line) and not _NARRATION_SELF_RE.search(
                re.sub(r"「[^」]*」", "", line)):
            continue  # not a family scene (her words about others, places)
        n = len(chars & _content_chars(_persons_story(line)))
        if n > share:
            best, share = line, n
    if not best or share < max(REPLACE_SHARED_MIN, REPLACE_SHARE_MIN * len(chars)):
        return ""
    if dangling(best, said + plain):
        return ""  # dropping is better than a sentence hanging in the air
    text = _without_connector(first_person(best))
    t_chars = _content_chars(text)
    if not text or (t_chars and len(t_chars & _content_chars(said))
                    >= SAID_SHARE_MAX * len(t_chars)):
        return ""  # already said: dropping is enough
    return text


# r157 P2: no predicate left — only a time/place phrase (「再大些的时候。」
# 「后来夜里在实验室的屏幕前。」) or a few characters with no verb.
_VERB_CHARS = set("是有说做去来看听吃穿哭笑想爱给买学走留回问叫唤喊记忘带教陪等住离"
                  "辜负遵守履行保护原谅要求启蒙责怪察觉知道明白懂掉束剥制作演算研究")
_ADVERBIAL_END_RE = re.compile(
    r"(?:的时候|时候|那时|之后|以后|以前|之前|那年|那天|那会儿|时|前|后|上|里|中|旁|边)$")


_NOT_VERB_WORDS_RE = re.compile(r"后来|原来|本来|从来|向来|未来|将来|说来|看来|想来")


_NOUN_PHRASE_RE = re.compile(
    r"^[\u4e00-\u9fff]{1,8}的(?:那|这)(?:份|种|个|些|段|件|句|次)[\u4e00-\u9fff]{1,3}$")


def is_fragment(plain):
    body = re.sub(r"[^\u4e00-\u9fff]", "", strip_tags(plain))
    if not body:
        return False
    verbs = any(ch in _VERB_CHARS for ch in _NOT_VERB_WORDS_RE.sub("", body))
    if _ADVERBIAL_END_RE.search(body) and len(body) <= 14 and not verbs:
        return True
    if _NOUN_PHRASE_RE.match(body) and not re.search(r"是|有", body):
        return True  # 「她给的那份爱。」: a modifier and its noun, no predicate
    # 「她给的那份爱。」-like remnants; short judgements (「这事不难答。」
    # 「很遗憾。」「罢了。」) carry negation, degree or a final particle.
    return len(body) < 6 and not verbs and not re.search(r"[我你她他]", body) \
        and not _NEG_RE.search(body) and not re.search(r"[很太真好最更挺]", body) \
        and not re.search(r"[了吧呢啊呀罢嘛么哦]$", body)


def verify(text, lines, strict=True, question="", pool=None, quotes=None):
    """Check an answer against numbered story ``lines``.

    Returns ``(clean_text, report)``; ``report`` has ``kept`` (sentences
    kept or replaced), ``dropped`` (list of (sentence, reason)), ``tagged``,
    ``replaced`` (list of (sentence, story retelling)).
    Each family/past sentence ends one of three ways (r157): it passes and is
    kept as written, it is replaced by ``first_person`` of the story sentence
    it retells, or it is dropped whole.  Tags [S#] index ``lines`` (the whole
    story on the app path); a tagged sentence is judged against the cited
    sentences and one neighbour on each side.
    ``strict`` (family turns): untagged past/family sentences must pass
    against some line, at most ATTITUDE_MAX other sentences are kept.
    Non-strict: only sentences naming her relatives are checked.
    ``pool`` (default ``lines``) backs untagged sentences.
    ``quotes`` (whole story) lets an untagged sentence that all but quotes a
    story sentence stand.
    """
    pool = list(lines) + [p for p in (pool or []) if p and p not in lines]
    literal = pool + [q for q in (quotes or []) if q not in pool]
    report = {"kept": 0, "dropped": [], "tagged": 0, "replaced": []}
    text = move_tags(text)
    q_kin = kin_names(question)
    out, attitude = [], 0
    drops_seen, prev_plain = 0, ""

    def settle(plain, sentence_view, reason, candidates):
        """Drop a failed sentence whole (r162: the check judges, it never
        splices story text into her answer; ``replaced`` stays empty)."""
        report["dropped"].append((plain, reason))
        return ""

    for sentence in sentences(text):
        plain = TAG_RE.sub("", sentence).strip()
        if not re.search(r"[一-鿿A-Za-z0-9]", plain):
            if out:
                out[-1] = out[-1] + plain
            continue
        prev_dropped = len(report["dropped"]) > drops_seen
        prev_joint = prev_dropped and bool(_JOINT_END_RE.search(prev_plain))
        drops_seen, prev_plain = len(report["dropped"]), plain
        if prev_dropped and not _cited_index(sentence, lines)[1] \
                and orphan_after_drop(plain, prev_joint):
            report["dropped"].append((plain, "orphan"))
            drops_seen = len(report["dropped"])
            continue
        # r153: whose point of view a sentence takes does not depend on the
        # route; every anchored (family) turn uses the strict hidden-part test.
        if fills_unknown(plain, pool + list(quotes or []), strict=True):
            report["dropped"].append((plain, "unknown_filled"))
            continue
        if only_unknowing(plain, pool + list(quotes or []), question):
            # r164: 「…是什么，我不记得。」 adds no fact, tagged or not.
            report["kept"] += 1
            out.append(plain)
            continue
        if keeps_unknown_open(plain, pool + list(quotes or [])):
            # r153: 「外婆是否一直看着，我不知道」 is the story's own stance.
            report["kept"] += 1
            out.append(plain)
            continue
        idx, tagged = _cited_index(sentence, lines)
        if tagged:
            report["tagged"] += 1
            window = _window(idx, lines)
            reason = _sentence_pass(sentence, window, question, literal) if window \
                else "bad_tag"
            if reason and window:
                # The model sometimes cites a farther line.
                alt = _sentence_pass(sentence, pool, question, literal)
                reason = "" if not alt else reason
            if reason:
                plain = settle(plain, sentence, reason, window or list(lines))
                if not plain:
                    continue
                report["kept"] += 1
                out.append(plain)
                continue
            report["kept"] += 1
            out.append(restore_pronoun(plain, window or pool, "".join(out), question))
            continue
        family = _family_event(sentence)
        declines = bool(_DECLINE_RE.search(plain))
        if declines and (not family or _kin_covered(kin_names(plain) - q_kin,
                                                    kin_names("".join(lines)))) \
                and not ADDED_ACTION_RE.search(plain) and not ADDED_FEELING_RE.search(plain):
            out.append(plain)
            continue
        if family or (strict and _PAST_RE.search(plain)):
            reason = _sentence_pass(sentence, pool, question, literal)
            if reason and _near_quote(plain, quotes):
                reason = ""
            if reason:
                plain = settle(plain, sentence, reason, list(lines))
                if not plain:
                    continue
                report["kept"] += 1
                out.append(plain)
                continue
            report["kept"] += 1
            out.append(restore_pronoun(plain, pool, "".join(out), question))
            continue
        if strict:
            if attitude >= ATTITUDE_MAX and report["kept"]:
                report["dropped"].append((plain, "extra_attitude"))
                continue
            attitude += 1
        out.append(plain)
    if any(reason == "unknown_filled" for _, reason in report["dropped"]):
        # r153: a bare yes/no (「是的，她一直在看。」) beside a dropped
        # hidden-part sentence confirms the same thing.
        for item in [o for o in out if _BARE_CONFIRM_RE.match(o.strip())]:
            out.remove(item)
            report["dropped"].append((item, "unknown_filled"))
    if strict or report["dropped"]:
        # r162: whatever a drop leaves behind must still read as sentences.
        for item in [o for o in out if is_fragment(o)]:
            out.remove(item)
            report["dropped"].append((item, "fragment"))
    clean = "".join(out).strip()
    return clean, report


_BARE_CONFIRM_RE = re.compile(
    r"^(?:亲爱的[，,])?(?:是的|是啊|是|对|对的|没错|确实|当然|的确|嗯)(?:[，,。！]|$)"
    r"[^。！？]{0,12}[。！？]?$")


def strip_tags(text):
    return TAG_RE.sub("", str(text or ""))


# r162: side effects of a drop, not sentences that failed the check.
_AFTERMATH_REASONS = ("extra_attitude", "orphan", "fragment", "dangling")


def failed_sentences(report):
    return [s for s, reason in report["dropped"] if reason not in _AFTERMATH_REASONS]


def needs_retry(report):
    """r162: any past sentence failed the check: the whole reply is said
    again once (instead of patching sentences in code)."""
    return bool(failed_sentences(report))


def retry_note(report):
    bad = failed_sentences(report)[:4]
    return ("（刚才这几句在旧事原句里找不到依据：%s。把整段回答重新说一遍：往事只转述"
            "【旧事原句】里有的内容，每句句尾标 [S#]；人物、动作、心情都不能替换或添加；"
            "原句没写的就直说记不清；别的句子照你自己的口吻说，不要提原句、记载或这些标号；"
            "直接从回答本身说起，不要说「重新说」「改正」之类的话，不要辩解或解释改了什么，"
            "也不要说半句再改口。）"
            % "；".join("「%s」" % s[:40] for s in bad))


THIN_REPLY_CHARS = 20
# r159: a supplement must share the question's relative or two of its words.
SUPPLEMENT_SCORE_MIN = 2.0


# r157 P5: narration names her as 她/少女/阮·梅; inside a quotation the
# words belong to the speaker and stay as they are.
_NARRATION_SELF_RE = re.compile(r"少女|小女孩|女孩|阮\s*[·•]?\s*梅|她")
_WHOLE_QUOTE_RE = re.compile(r"^\s*「(.*)」\s*$")
_ADDRESSED_TO_HER_RE = re.compile(r"阿阮|阮\s*[·•]?\s*梅")


def first_person(line):
    """The story sentence ``line`` as she would say it, or "" when it cannot
    be hers (a relative's words to her, 「阿阮，……」).

    Narration: 她/少女 → 我 outside quotation marks only.  A sentence that is
    wholly her own quotation loses the marks; another speaker's quotation is
    never turned into her words.
    """
    line = str(line or "").strip()
    whole = _WHOLE_QUOTE_RE.match(line)
    if whole and "「" not in whole.group(1):
        inner = whole.group(1).strip()
        if _ADDRESSED_TO_HER_RE.search(inner):
            return ""
        text = inner
    else:
        parts = re.split(r"(「[^」]*」)", line)
        text = "".join(part if part.startswith("「") else _NARRATION_SELF_RE.sub("我", part)
                       for part in parts)
    text = text.strip()
    if text and text[-1] not in "。！？…":
        text += "。"
    return text


def supplement_line(lines, question, said=""):
    """The selected line closest to the question that ``said`` does not
    already carry, retold in the first person (for a reply the check left
    too thin).  "" when none fits."""
    q_kin = kin_names(question)
    q_chars = _content_chars(question)
    said_chars = _content_chars(said)
    best, best_score = "", 0.0
    for line in lines:
        if _UNKNOWN_SRC_RE.search(line) or re.search(r"[？?]", line):
            continue
        l_chars = _content_chars(line)
        if l_chars and len(l_chars & said_chars) >= 0.5 * len(l_chars):
            continue
        if q_kin and not (q_kin & kin_names(line)):
            continue  # r159: a line about other people is not on topic
        if dangling(line, said):
            continue
        score = 2.0 * len(q_kin & kin_names(line)) + len(q_chars & l_chars)
        if score >= SUPPLEMENT_SCORE_MIN and score > best_score and first_person(line):
            best, best_score = line, score
    return _without_connector(first_person(best)) if best else ""


def thin(text):
    return len(re.findall(r"[\u4e00-\u9fff]", str(text or ""))) < THIN_REPLY_CHARS


def fallback_line(lines):
    """A first-person retelling of the first usable line (last resort).
    r208: candidates that may not answer the question are never retold."""
    if getattr(lines, "unmatched", False):
        return ""
    for line in lines:
        if _UNKNOWN_SRC_RE.search(line) or re.search(r"[？?]", line):
            continue
        if dangling(line):
            continue
        text = first_person(line)
        if text:
            return _without_connector(text)
    return ""


# r157 P4: the persona review names a sentence that judges her family beyond
# the story; the code drops that sentence whole (never rewrites it).
def _norm(value):
    return re.sub(r"[\W_]+", "", strip_tags(value))


QUOTE_MIN_CHARS = 4


def drop_quoted_sentence(text, quote):
    """``(text_without_it, removed)``; ``removed`` is "" when ``quote`` is not
    (part of) one sentence of ``text``."""
    value = str(text or "")
    q = _norm(quote)
    if len(q) < QUOTE_MIN_CHARS:
        return value, ""
    parts = sentences(value)
    hits = [i for i, part in enumerate(parts) if q in _norm(part)
            or (len(_norm(part)) >= QUOTE_MIN_CHARS and _norm(part) in q)]
    if not hits:
        return value, ""
    removed = "".join(parts[i] for i in hits).strip()
    kept = "".join(part for i, part in enumerate(parts) if i not in hits).strip()
    return kept, removed
