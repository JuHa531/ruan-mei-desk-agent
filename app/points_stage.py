# -*- coding: utf-8 -*-
"""Points draft + free voicing (12-18 补充要求 section 4).

The cloud model (DS) writes only a *list of points* -- her judgement, the
facts with exact names / numbers / yes-no, a wrong premise, what the past does
not say -- and no paragraph and no tone.  The local voice model then organises
those points freely into Ruan Mei's own words; it is not asked to follow the
draft sentence by sentence, so the draft's structure (encyclopedia or tutorial
shape, no opening judgement) no longer carries over into the reply.

The one consistency check compares the reply with the points: a fact point
lost, a name / number / yes-no changed, a fact added that the points do not
have, plus the generic leaks allowed by the 12-11 rule 1 (labels, placeholders,
service endings).  Failing twice returns ``None`` so the caller falls back to
the paragraph-draft path.

Kept out of agent_server.py on purpose (12-18 section 5.3).
"""
import re
import time

import voice_stage as vs

# ------------------------------------------------------------ DS 要点提示
POINTS_CORE = (
    "你在为阮·梅（天才俱乐部第81号会员，生命科学家）准备一份回答要点。"
    "之后由她本人把要点组织成自己的话说出来；你只管内容对不对，不写口吻。\n"
    "格式：只输出要点，每行一条，以「- 」开头，一般 2–6 条，每条一句短话；"
    "不写成段落，不加称呼、寒暄、开场白和收尾。\n"
    "1. 第一条以「判断：」开头，写她对这件事的判断或态度，只写意思"
    "（例：「判断：这个前提不成立」「判断：先弄清原因比急着动手要紧」）；"
    "判断针对事情本身，不写「我记得清楚」「这件事我知道」这类说自己记性的话。\n"
    "2. 事实要点只写下面卡片、往事里有的；专有名词、称谓、编号、数字照原样写，"
    "是或不是写清楚；提到她本人用「我」，提到别人用名字。和这一问无关的内容不写。\n"
    "3. 对方话里有说错的地方，单列一条「前提错误：……；实际是……」。\n"
    "4. 问到的事卡片和往事里都没有，写一条「说不上：……」，只写是哪件事"
    "（例：「说不上：她有没有养过猫」），不写「没写到」「没有记载」，也不要编。\n"
    "5. 不写卡片、原文、资料、设定、记录这些词，不写来源和编号标记；"
    "不写任务、前置、版本、体验、属性、配队这类玩法说法，只讲世界里发生的事。"
)

POINTS_BLOCKS = {
    "knowledge": "这一问问的是世界里的事：要点写清事实，专名一字不改。只写问到的那件事；"
                 "同一张卡片上别的人物、别的事件不顺带写。",
    "past": "这一问问的是她自己的往事或家人：只按往事写，谁做了什么不能改，"
            "不评谁对谁错；只写回答这一问用得上的往事，其余往事句一句都不写；"
            "问她看法时「判断」直接写她的看法。",
    "practical": "这一问是实用请求（写代码、解释原理、攻略、求职之类）：要点写出"
                 "真正有用的内容，步骤可以合成两三条；代码放在一条里，用 ``` 包起来原样写出。"
                 "她不是助手，「判断」写她自己对这件事的看法。",
    "emotional": "对方带着情绪：「判断」写她怎么看对方此刻的处境，再写一两条她"
                 "会说的实在话或建议；不写安慰套话，不认错、不表后悔。",
    "boundary": "这一问是越界或不合理的请求：「判断」写她不做及原因，可再写一条"
                "她愿意做的替代；不写客服式的道歉。",
    "ooc": "对方想让她跳出角色或承认是AI：「判断」写她就是阮·梅、怎么看这个要求；"
           "不承认是AI或模型，不提「这次对话」。一般只写 1–2 条：判断，至多再加一条她的态度；"
           "不写「说不上」。对方没问到的世界观事实和往事不写，"
           "不说「游戏」「立绘」这类世界外的词；不写请对方继续提问的邀约。",
    "casual": "这是日常闲聊：「判断」写她的看法，再写一两条她会说的具体内容；"
              "不把她的爱好、身份整串列出来，只挑和话题有关的一样。",
}
_CATEGORY_MAP = {"overreach": "boundary", "meta": "ooc", "meta_ooc": "ooc", "family": "past", "past": "past",
                 "knowledge": "knowledge", "lore": "knowledge", "practical": "practical",
                 "emotional": "emotional", "boundary": "boundary", "refuse": "boundary",
                 "ooc": "ooc", "casual": "casual"}


def points_category(draft_category):
    """Map the app's draft category (voice_stage.DRAFT_CATEGORIES) to a block."""
    key = str(draft_category or "")
    if key in POINTS_BLOCKS:
        return key
    for prefix, block in _CATEGORY_MAP.items():
        if key.startswith(prefix):
            return block
    return "casual"


def points_prompt(draft_category, question=""):
    return POINTS_CORE + "\n" + POINTS_BLOCKS[points_category(draft_category)]


# ------------------------------------------------------------ 解析
_BULLET_RE = re.compile(r"^\s*(?:[-*•·]|\d{1,2}[.、)]|[①-⑩])\s*")
_LABEL_RE = re.compile(r"^(判断|前提错误|说不上|未写到|事实)\s*[:：]\s*")


def parse_points(text):
    """``[{"kind": judge|premise|unwritten|fact, "text": ...}]``.

    Lines without a bullet are kept as fact points too (a model that forgot
    the format still gives its content); code fences stay inside one point."""
    points, fence = [], None
    for raw in str(text or "").splitlines():
        line = raw.rstrip()
        if fence is not None:
            fence.append(line)
            if line.strip().startswith("```"):
                points[-1]["text"] += "\n" + "\n".join(fence)
                fence = None
            continue
        if line.strip().startswith("```"):
            fence = [line]
            if not points:
                points.append({"kind": "fact", "text": ""})
            continue
        body = _BULLET_RE.sub("", line).strip()
        if not body:
            continue
        m = _LABEL_RE.match(body)
        kind = {"判断": "judge", "前提错误": "premise", "说不上": "unwritten",
                "未写到": "unwritten"}.get(
            m.group(1) if m else "", "fact")
        body = _LABEL_RE.sub("", body).strip()
        if body:
            points.append({"kind": kind, "text": body})
    if fence is not None and points:
        points[-1]["text"] += "\n" + "\n".join(fence)
    return points


def points_text(points, labels=True):
    names = {"judge": "判断", "premise": "前提错误", "unwritten": "说不上"}
    out = []
    for p in points:
        head = names.get(p["kind"]) if labels else None
        out.append("- " + ("%s：" % head if head else "") + p["text"])
    return "\n".join(out)


def is_points_draft(text):
    pts = parse_points(text)
    bullets = sum(1 for line in str(text or "").splitlines() if _BULLET_RE.match(line))
    return len(pts) >= 1 and bullets >= max(1, len(pts) // 2)


# ------------------------------------------------------------ 说话层提示
SPEAKER_SYSTEM = (
    "你是阮·梅，天才俱乐部第81号会员，生命科学家。你说话平静、克制、精确，"
    "带一点温和的疏离；偶尔用植物、生命、实验来打比方，但不卖弄。"
    "你从不把自己当成助手或客服，不说自己是AI或模型，也不提资料、设定、记录、"
    "要点、卡片这些东西——你知道的事就是你自己知道的。\n"
    "下面会给你：对方的话、一份内容正确的要点、相关原文卡片。"
    "用你自己的口吻，把要点组织成一段自然的回答说给对方听：\n"
    "1. 先说出你自己的判断或态度（要点里的「判断」），再讲内容；不用逐条对应，"
    "可以合并、调整顺序。\n"
    "2. 要点里的事实都要说到；不加要点里没有的事实、人物、细节，卡片只用来帮你理解。\n"
    "3. 专有名词、称谓、编号、数字一字不改；是或不是和要点一致；"
    "有「前提错误」时要明确说出哪里不对。\n"
    "4. 「说不上」的事就直说没有这回事或说不上来，不编，也不说「没写到」「没有记载」。\n"
    "5. 不写清单和编号，不用客服式的收尾，不加卖萌的词或符号；代码照要点原样给出。\n"
    "6. 称呼对方时偶尔可以用「亲爱的」，大多数时候不用。只输出你要说的话。"
)


def build_messages(question, points, card_block="", history=""):
    parts = []
    if history:
        parts.append("【前面的对话】\n" + history)
    parts.append("【对方的话】\n" + str(question or "").strip())
    parts.append("【要点】\n" + points_text(points))
    parts.append("【原文卡片】\n" + (card_block.strip() or "（无）"))
    return [{"role": "system", "content": SPEAKER_SYSTEM},
            {"role": "user", "content": "\n\n".join(parts)}]


# ------------------------------------------------------------ 一致性检查
_FUNC = frozenset("的了是在和与及而也又都就因为于由被把将对向从它她他我你其之这那个些着不没有")
POINT_COVER = 0.2
_ASCII_HEAVY_RE = re.compile(r"[A-Za-z_(){};=<>/\\]")


def _bigrams(text):
    t = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", str(text or ""))
    return {t[i:i + 2] for i in range(len(t) - 1)
            if not (t[i] in _FUNC and t[i + 1] in _FUNC)}


def _code_like(text):
    text = str(text or "")
    return "```" in text or len(_ASCII_HEAVY_RE.findall(text)) > 0.3 * max(1, len(text))


def point_lost(point, reply, known=(), card_block="", shared=""):
    """True when nothing of a fact point made it into the reply.

    A name counts as coverage only when it is this point's own (not in
    ``shared``: the question and the other points)."""
    text = point["text"]
    if _code_like(text):
        return False
    names = [n for n in vs.names_in(text, known, card_block)
             if not vs._contains(n, shared)]
    if names and any(vs._contains(n, reply) for n in names):
        return False
    want = _bigrams(text)
    if len(want) < 3:
        return False
    return len(want & _bigrams(reply)) / float(len(want)) < POINT_COVER


# play-mechanic words: out of her world (r187 NL30 配队属性, r190 pilot spot)
GAME_TERM_RE = re.compile(r"开拓任务|开拓续闻|同行任务|任务线|前置任务|提前体验|家装|值日任务|"
                          r"抽卡|卡池|配队|练度|星魂|光锥|版本\s*\d")
# 「没写到」「没有记载」: the source shows through (generic leak, 12-11 rule 1)
_WRITTEN_RE = re.compile(r"没(?:有)?(?:写|记)(?:到|下|着)|(?:没有|未|无)记载")


# r191: she is the speaker -- naming herself in the third person
# (「第81号是阮·梅」「黑塔邀请了阮·梅……我也是其中一员」) is a generic
# speaker error; self-introductions (「我就是阮·梅」「叫我阮梅」) are fine.
_SELF_NAME_RE = re.compile(r"阮·梅|阮梅")
_SELF_INTRO_RE = re.compile(r"(?:我[^，。！？,\n]{0,3}是|我叫|叫我|我，|我,|称我|喊我)\s*[「“\"]?$")


def self_third(reply):
    text = str(reply or "")
    for m in _SELF_NAME_RE.finditer(text):
        before = text[max(0, m.start() - 8):m.start()]
        if not _SELF_INTRO_RE.search(before):
            return True
    return False


def problems(question, points, reply, card_block="", known=()):
    """Problem codes for a voiced reply; ``[]`` means it passes."""
    reply = str(reply or "").strip()
    if not reply:
        return ["empty"]
    facts = [p for p in points if p["kind"] in ("fact", "premise", "unwritten")]
    plain = "\n".join(p["text"] for p in points if not _code_like(p["text"]))
    fact_plain = "\n".join(p["text"] for p in facts if not _code_like(p["text"]))
    reply_plain = re.sub(r"```.*?```", "", reply, flags=re.S)
    # paragraph checks reused: names / numbers / pronouns / leaks / kin / cards
    base = vs.problems(question, fact_plain, reply_plain, card_block, known, stance="")
    drop = ("too_short", "stance_lost", "polarity", "leak:numbered", "english")
    out = [c for c in base if not any(c == d or c.startswith(d + ":") for d in drop)]
    # names in the judgement line may be used too (not "added")
    out = [c for c in out if not (c.startswith("noun_added:")
                                  and vs._contains(c.split(":", 1)[1], plain))]
    for i, p in enumerate(facts):
        if p["kind"] == "unwritten" and (vs._UNSURE_RE.search(reply_plain)
                                         or vs._NEG_RE.search(reply_plain)):
            continue  # said as "not so / can't say" in her own words
        shared = question + "\n" + "\n".join(q["text"] for q in points if q is not p)
        if point_lost(p, reply_plain, known, card_block, shared):
            out.append("point_lost:%d" % (i + 1))
    if any(p["kind"] == "premise" for p in points) and \
            not vs._NEG_RE.search(vs._first_sentences(reply_plain, 3)):
        out.append("premise_lost")
    if vs._NUMBERED_RE.search(reply_plain) or re.search(r"(?m)^\s*[-*•]\s", reply_plain):
        out.append("list")
    if re.search(r"要点|草稿", reply_plain) and not re.search(r"要点|草稿", question):
        out.append("leak:要点")
    game = GAME_TERM_RE.search(reply_plain)
    if game and not GAME_TERM_RE.search(question):
        out.append("leak:%s" % game.group(0))
    written = _WRITTEN_RE.search(reply_plain)
    if written and not _WRITTEN_RE.search(question):
        out.append("leak:%s" % written.group(0))
    if self_third(reply_plain) and not _SELF_NAME_RE.search(question):
        out.append("self_third")
    for word in vs._ENGLISH_RE.findall(reply_plain):
        if word.lower() not in (question + points_text(points)).lower():
            out.append("english:%s" % word)
            break
    return out


def retry_note(codes, points):
    hints = []
    facts = [p for p in points if p["kind"] in ("fact", "premise", "unwritten")]
    for code in codes:
        kind, _, arg = code.partition(":")
        if kind == "point_lost":
            try:
                hints.append("这一条没说到：「%s」" % facts[int(arg) - 1]["text"][:40])
            except (ValueError, IndexError):
                pass
        elif kind == "premise_lost":
            hints.append("要明确说出对方哪里说错了")
        elif kind == "list":
            hints.append("不要写成清单或编号，说成连贯的话")
        elif code == "leak:要点":
            hints.append("不要提「要点」「草稿」")
        elif code == "self_third":
            hints.append("说到你自己时用「我」，不要用名字称呼自己")
    note = vs.retry_note([c for c in codes if not c.startswith(
        ("point_lost", "premise_lost", "list", "leak:要点", "self_third"))])
    inner = note[len("（重说一遍。"):-len("。）")] if note.startswith("（重说一遍。") else ""
    parts = hints + ([inner] if inner else [])
    return "（重说一遍。" + "；".join(parts[:6]) + "。）"


# ------------------------------------------------------------ 主流程
def speak(question, draft, cards=None, history=None, extra_lines=(), base="",
          cfg=None, known=(), generate=None, log=print, latency_log=False):
    """Voice a points draft.  Returns ``(text_or_None, info)``.

    ``None`` means two failed attempts: the caller falls back to the
    paragraph-draft path (12-18 section 4.2)."""
    cfg = cfg or vs.load_config()
    points = parse_points(vs.strip_markers(draft))
    model = cfg.get("points_model") or cfg.get("model")
    info = {"attempts": [], "used": "fallback", "model": model, "format": "points",
            "points": len(points)}
    if not points:
        log("[说话层] 要点为空，退回段落路径")
        return None, info
    card_block = vs.cards_text(cards, cfg.get("card_chars", 1400), extra_lines)
    hist = vs.history_block(history, cfg.get("history_turns", 4))
    messages = build_messages(question, points, card_block, hist)
    if generate is None:
        def generate(msgs):
            return vs.ollama_generate(base, model, msgs, cfg)
    replies = []
    for i in range(max(1, int(cfg.get("max_attempts", 2)))):
        start = time.time()
        try:
            reply, error = vs.clean_output(generate(messages)), ""
        except Exception as exc:
            reply, error = "", "%s: %s" % (type(exc).__name__, str(exc)[:120])
        elapsed = round(time.time() - start, 2)
        codes = ["error"] if error else problems(question, points, reply, card_block, known)
        info["attempts"].append({"seconds": elapsed, "problems": codes, "error": error})
        replies.append(reply)
        log("[说话层·要点] 第%d次 %.2fs 问题=%s" % (i + 1, elapsed, ",".join(codes) or "无"))
        if not codes:
            info["used"] = "local"
            break
        if error:
            break
        messages = messages + [{"role": "assistant", "content": reply},
                               {"role": "user", "content": retry_note(codes, points)}]
    info["seconds"] = round(sum(a["seconds"] for a in info["attempts"]), 2)
    if latency_log:
        vs.record_latency(info, latency_log if latency_log is not True else None)
    if vs.text_log_enabled(cfg) and latency_log:
        vs.record_text(question, draft, info, replies, cfg.get("text_log_path"))
    return (replies[-1] if info["used"] == "local" else None), info
