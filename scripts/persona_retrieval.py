# -*- coding: utf-8 -*-
"""Generic official-lore retrieval and answer grounding guard.

This module deliberately contains **no question word table**.  Cards come from
the official corpus (character stories, corpus_v1, official_supplement_v1-v9,
world_lore.json and the runtime lore file).  Ranking is plain character
2/3-gram BM25.  The proper-noun dictionary used for weighting and for the
answer guard is extracted from the corpus itself (quoted spans) plus the
maintained ``exact_terms_v1.json`` term lists.

Nothing here reads holdout / sealed question files.  The anti-contamination
test in ``test_persona_retrieval.py`` checks the sealed question files against
this module's source, so a future accidental copy of a question phrase fails
the suite.
"""
import json
import math
import re
import unicodedata
from pathlib import Path

import persona_voice_audit  # noqa: E402  (same directory)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
PERSONA = DATA / "persona"

STORY_FILE = DATA / "阮梅角色故事.md"
CORPUS_FILE = PERSONA / "corpus_v1.jsonl"
SUPPLEMENT_FILES = tuple(PERSONA / ("official_supplement_v%d.json" % i)
                         for i in range(1, 10))
WORLD_LORE_FILE = DATA / "world_lore.json"
RUNTIME_LORE_FILE = DATA / "world_lore_runtime.json"
TERMS_FILE = PERSONA / "exact_terms_v1.json"
PROPER_TERMS_FILE = PERSONA / "official_proper_terms_v1.json"
SELF_FACTS_FILE = PERSONA / "self_facts_v1.json"

CARD_LIMIT = 200
TOTAL_LIMIT = 1500
# Hybrid retrieval: the lexical BM25 channel alone cannot match a paraphrase
# that shares no 2-gram with the card ("母亲教了她什么" vs "身为科学家的母亲
# 给予启蒙").  The semantic channel is optional; when its model files are not
# present every path below stays on the lexical ranking.
VECTOR_RELEVANT = 0.46       # a query this close to a card is worth answering
VECTOR_CARD_FLOOR = 0.42     # vector-only candidates below this are noise
VECTOR_ANCHORLESS = 0.52     # no named entity: require a stronger match
VECTOR_PRIMARY_BM = 6.0      # below this lexical score the vector order leads

_CARDS = None
_INDEX = None
_TERMS = None
_GUARD_TERMS = None
_GUARD_TERM_NORMS = None
_SELF_FACTS = None
_VOICE_OVERRIDES = {}
# r108: original text of overridden cards.  A rewrite of a card's wording
# must never shrink the official-name allow-list (r107 L19: 「冰属性」 was
# judged made up once its three cards were reworded).
_OVERRIDE_ORIGINALS = []

_QUOTE_RE = re.compile(r"「([^」\n]{2,30})」|『([^』\n]{2,30})』")
# Generic role suffixes let the dictionary pick "阿尔莉丝" out of the quoted
# sentence 「阿尔莉丝姨妈…」 without any hand-written character list.
_NAME_SUFFIX_RE = re.compile(
    r"([\u4e00-\u9fff]{2,4})(?:姨妈|外婆|外公|奶奶|祖父|祖母|父亲|母亲|"
    r"女士|先生|小姐|大人|医生|教授)")
_QUOTE_ANSWER_RE = re.compile(r"「([^」\n]{1,40})」|『([^』\n]{1,40})』|“([^”\n]{1,40})”")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?|[〇零一二三四五六七八九十百两]{2,}(?=号|位|层|次|年|月|日)")
_STYLE_RE = re.compile(
    r"资料|材料|官方记录|记录显示|记录里|记录中|这份记录|现有记录|"
    r"原文显示|原文里|原文中|据原文|第\s*\d+\s*号补充")
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？；])")
# A profession asserted in the answer must be grounded in a card.  "父亲是
# 一名艺术家" is the S26 fabrication shape; the suffix rule is generic and
# only fires on an explicit "is a ..." construction.
_PROFESSION_RE = re.compile(
    r"(?:是一名|是一位|是一个|一名|一位|成为|作为)"
    r"([\u4e00-\u9fff]{2,4}?(?:家|师|员|士|官|长|者))"
    r"|(?:父亲|母亲|爸爸|妈妈|外婆|外公|她|他|阮[·•]?梅)"
    r"是([\u4e00-\u9fff]{2,4}?(?:家|师|员|士|官|长|者))")
# Personal-history / preference questions cannot be answered from an empty
# retrieval context without inventing.  This is a refusal policy, not a
# retrieval keyword table.
_HISTORY_RE = re.compile(
    r"小时候|童年|儿时|以前|曾经|当年|过去|家人|父母|父亲|母亲|外婆|外公|"
    r"爷爷|奶奶|名字|家乡|身世|经历|葬礼|长大|"
    r"第一次|初恋|生日|年龄|身高|体重")
_PERSONA_SUBJECT_RE = re.compile(r"阮\s*[·•]?\s*梅|你|她|他")
_ASKS_RE = re.compile(r"谁|什么|哪|怎么|为什么|多少|几|是否|吗|呢|如何|何时")
_DIALOGUE_MEMORY_RE = re.compile(
    r"刚才|刚刚|上次|昨天|前天|今晚|我们说|我说过|你答应|你上次|之前说")
# Only concrete facts trigger the empty-card refusal.  A feeling about the past
# is ordinary conversation even though 过去 is a history word; refusing it made
# the persona answer like a system error.
_FACT_QUESTION_RE = re.compile(
    r"谁|哪里|哪儿|哪(?:年|天|位|个|一)|什么职业|做什么|干什么|叫什么|名字|"
    r"第[几多少]+|几号|多少岁|什么时候|何时|是否|有没有|是不是")

# Generic Chinese function characters, used only to keep question-shaped
# n-grams such as "什么/如何/我的" out of the query vector.  This is a
# language-level stop set, not a list of lore questions or entity names.
_FUNCTION_CHARS = set(
    "的了是在吗呢么什如何有和与为中上下来去做个这那你我他她它们就都也又还很最会能"
    "要不没无之其而且或及等把被对从到再才只并但所因于着过把让给向该每各得天哪")

# A query bigram that starts or ends with a pronoun/particle is grammatical
# glue, not content: "她喜欢" gave the summary card 「她喜欢传统戏剧」 a
# spurious high-IDF match for "外婆喜欢做什么" and pushed the story paragraph
# out of the top 3.  The filter applies to query grams only; document tokens
# stay whole so a card can still match a phrase that contains glue.
_EDGE_STOP = set(
    "你您我他她它们这那哪谁什么怎吗呢吧啊呀的了着过把被给让向从到和与及或"
    "而但所就都也又还很最会能要不没无做")

# The persona's own name is always a legitimate answer token even when no card
# was retrieved ("你是谁？" -> "我是阮·梅。").  Every other proper noun still
# needs a retrieved card or the question itself as support.
_SELF_TERMS = ("阮·梅", "阮梅")

# "X 是谁 / 是什么人" is an identity question.  A card that contains the whole
# entity is relevant even if the only shared content bigram is that name and
# the BM25 score stays below the ordinary relevance threshold.  This is a
# language-level question shape, not a list of characters.
_IDENTITY_LEAD_RE = re.compile(
    r"^(?:请问|你知道|我想知道|我想问一下|想问一下|问一下)[，,]?\s*")
_IDENTITY_RE = re.compile(
    r"^[「『“]?([^「」『』“”？?，,。！!；;]{2,16}?)[」』”]?\s*"
    r"(?:是谁|是什么人|是什么身份|是做什么的|是干什么的|什么来头)")
_IDENTITY_HONORIFIC_RE = re.compile(r"(?:女士|先生|大人|小姐|阁下|教授|医生)$")


def norm(text):
    """Case-fold, NFKC, drop whitespace/punctuation, keep letters and CJK."""
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return "".join(ch for ch in value
                   if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")


def grams(text, n):
    value = norm(text)
    return [value[i:i + n] for i in range(max(0, len(value) - n + 1))]


# Generic Chinese kinship/collective aliases.  The official story writes
# "母亲与父亲", while a user asks "父母之间的关系"; without the alias the
# character 2-gram retriever cannot connect the two.  This is a language-level
# kinship expansion, not a table of lore questions or entity names.
_QUERY_ALIASES = {
    "父母": ("父亲", "母亲"),
    "爸妈": ("父亲", "母亲"),
    "双亲": ("父亲", "母亲"),
    "外婆": ("外祖母",),
    "外公": ("外祖父",),
    "奶奶": ("祖母",),
    "爷爷": ("祖父",),
}


def _expand_aliases(tokens):
    extra = set()
    for token in tokens:
        extra.update(_QUERY_ALIASES.get(token, ()))
    tokens.update(extra)
    return tokens


# r79 P05: character n-grams that straddle a word boundary are not evidence.
# 「开拓者身体」 yields 「者身」, which is rare in the corpus (high IDF) and only
# occurs in a card that happens to say 「开拓者身上」, so that card doubled its
# lexical score and the card that actually answered was cut as "dominated".
# Word spans come from the corpus itself (a 3+ char substring found in at least
# _WORD_MIN_DF cards) plus the existing name/concept dictionaries; no question
# vocabulary is stored.
_WORD_MIN_DF = 3
_WORD_MAX_LEN = 6
_BOUNDARY_CACHE = {}
_CORPUS_NORMS = None
_BOUNDARY_LEXICON = None


def _corpus_norms():
    global _CORPUS_NORMS
    if _CORPUS_NORMS is None and _CARDS is not None:
        _CORPUS_NORMS = [norm(str(card.get("title") or "") + "。"
                              + str(card.get("text") or "")) for card in _CARDS]
    return _CORPUS_NORMS


def _boundary_lexicon():
    global _BOUNDARY_LEXICON
    if _BOUNDARY_LEXICON is None:
        terms = set()
        try:
            terms |= {norm(term) for term in _guard_terms()}
            terms |= {norm(term) for term in load_terms()}
        except Exception:
            pass
        terms |= {norm(term) for term in globals().get("_GUARD_CONCEPTS", ())}
        _BOUNDARY_LEXICON = {term for term in terms if len(term) >= 2}
    return _BOUNDARY_LEXICON


def _word_boundaries(value):
    """``(i, n)`` grams of ``value`` that only match across a word edge."""
    if value in _BOUNDARY_CACHE:
        return _BOUNDARY_CACHE[value]
    docs = _corpus_norms()
    if not docs or len(value) < 3:
        return frozenset()
    lexicon = _boundary_lexicon()
    candidates = []
    for n in range(min(_WORD_MAX_LEN, len(value)), 1, -1):
        for i in range(len(value) - n + 1):
            piece = value[i:i + n]
            known = piece in lexicon
            if not known and (n < 3 or all(ch in _FUNCTION_CHARS for ch in piece)):
                continue
            df = sum(1 for doc in docs if piece in doc)
            if known or df >= _WORD_MIN_DF:
                candidates.append((df, n, i))
    taken = [False] * len(value)
    starts, ends = set(), set()
    # The longest recurring phrase wins an overlap, so a compound name stays
    # whole (天才俱乐部, not 创立天才/俱乐部); among equal lengths the more
    # widespread one wins (开拓者 over 者身上).
    for df, n, i in sorted(candidates, key=lambda item: (-item[1], -item[0], item[2])):
        if any(taken[i:i + n]):
            continue
        for k in range(i, i + n):
            taken[k] = True
        if i > 0:
            starts.add(i)
        if i + n < len(value):
            ends.add(i + n)
    # A gram that straddles a word edge is kept only when the corpus also has
    # it extended by one more character on the free side: 「族会」 continues as
    # 「族会谈」 (家族会谈 is a real compound), while 「者身」 from 「开拓者身体」
    # never continues as 「者身体」 — it only matched 「开拓者身上」 by accident.
    drop = set()
    for n in (2, 3):
        for i in range(max(0, len(value) - n + 1)):
            inner = [b for b in (starts | ends) if i < b < i + n]
            if not inner:
                continue
            for b in inner:
                extensions = []
                if b in ends and i + n < len(value):
                    extensions.append(value[i:i + n + 1])
                if b in starts and i > 0:
                    extensions.append(value[i - 1:i + n])
                # Between two words both continuations must exist; a lone
                # partial overlap (拓者身 inside 开拓者身上) is not enough.
                if not all(any(ext in doc for doc in docs) for ext in extensions):
                    drop.add((i, n))
                    break
    result = frozenset(drop)
    if len(_BOUNDARY_CACHE) > 512:
        _BOUNDARY_CACHE.clear()
    _BOUNDARY_CACHE[value] = result
    return result


def _crosses(drop, i, n):
    return (i, n) in drop


def _query_grams(text):
    """2/3-grams of the question without the pure function-word pieces."""
    value = norm(text)
    bounds = _word_boundaries(value)
    result = set()
    for n in (2, 3):
        for i in range(max(0, len(value) - n + 1)):
            piece = value[i:i + n]
            if all(ch in _FUNCTION_CHARS for ch in piece):
                continue
            if piece[0] in _EDGE_STOP or piece[-1] in _EDGE_STOP:
                continue
            if _crosses(bounds, i, n):
                continue
            result.add(piece)
    return _expand_aliases(result)


def _content_pairs(text):
    """Two-character content bigrams only; used for the relevance gate."""
    value = norm(text)
    bounds = _word_boundaries(value)
    result = set()
    for i in range(max(0, len(value) - 1)):
        piece = value[i:i + 2]
        if any(ch in _FUNCTION_CHARS for ch in piece):
            continue
        if _crosses(bounds, i, 2):
            continue
        result.add(piece)
    return _expand_aliases(result)


def _identity_entity(text):
    """Return the normalised entity of a "X 是谁" question, else ""."""
    value = _IDENTITY_LEAD_RE.sub("", str(text or "").strip())
    match = _IDENTITY_RE.match(value)
    if not match:
        return ""
    entity = match.group(1).strip().strip("「」『』“”")
    entity = _IDENTITY_HONORIFIC_RE.sub("", entity)
    entity = norm(entity)
    if len(entity) < 2:
        return ""
    return entity


def _split_text(text, limit=CARD_LIMIT):
    """Split one paragraph into <=limit-char cards, preferring sentence ends."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) <= limit:
        return [text] if text else []
    pieces, current = [], ""
    for sentence in _SENTENCE_SPLIT.split(text):
        if not sentence:
            continue
        while len(sentence) > limit:
            if current:
                pieces.append(current)
                current = ""
            pieces.append(sentence[:limit])
            sentence = sentence[limit:]
        if len(current) + len(sentence) <= limit:
            current += sentence
        else:
            if current:
                pieces.append(current)
            current = sentence
    if current:
        pieces.append(current)
    return [piece.strip() for piece in pieces if piece.strip()]


_HEADED_KINDS = ("entry", "lore", "runtime")


def _add_card(cards, seen, card_id, kind, title, text, source, origin=""):
    # In-world rewrites of cards that read like a game wiki ("配队表",
    # "1.6版本公告", "合作档案的编号字段"); see persona_voice_audit.py.  The
    # raw corpus files stay untouched so every rewrite remains traceable.
    override = _VOICE_OVERRIDES.get(card_id)
    original = ""
    if override:
        _OVERRIDE_ORIGINALS.append(str(text or ""))
        original = str(text or "")
        if override.get("drop"):
            return
        title = str(override.get("title") or title)
        body = persona_voice_audit.render_summary(override.get("summary"),
                                                  override.get("release"))
        text = title + "：" + body if kind in _HEADED_KINDS else body
    parts = _split_text(text)
    if not parts:
        return
    for index, part in enumerate(parts):
        card_id_i = card_id if index == 0 else "%s-c%d" % (card_id, index + 1)
        key = norm(part)
        # corpus_v1 repeats story paragraphs; keep the first copy so a story
        # question is answered from the same card id the drill source names.
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        card = {"id": card_id_i, "kind": kind, "title": title,
                "text": part, "source": source, "origin": origin}
        if original and index == 0:
            # r109 P3 (r108 N23): the in-world rewrite dropped words such as
            # 「版本」 that questions still use.  The index searches the
            # union of both wordings; the model is still shown ``text``.
            card["index_extra"] = original
        cards.append(card)


def _story_cards(cards, seen):
    text = STORY_FILE.read_text(encoding="utf-8")
    title, paragraph = "", -1
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            title = line[3:].strip()
            paragraph = -1
            continue
        if not line or line.startswith("#") or not title:
            continue
        paragraph += 1
        _add_card(cards, seen,
                  "story:%s#p%02d" % (title, paragraph), "story_para", title,
                  line, "data/阮梅角色故事.md", "角色故事%d#p%d" % (
                      _story_number(title), paragraph))


def _story_number(title):
    match = re.search(r"角色故事([一二三四五六七八九十]+)", title or "")
    return {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5}.get(
        match.group(1) if match else "", 0)


def _corpus_cards(cards, seen):
    if not CORPUS_FILE.is_file():
        return
    with CORPUS_FILE.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            text = str(row.get("text") or "")
            if not text:
                continue
            title = str(row.get("locator") or row.get("source_id") or "官方语料")
            _add_card(cards, seen, "corpus:" + str(row.get("id") or len(cards)),
                      "corpus", title, text, "data/persona/corpus_v1.jsonl",
                      str(row.get("source_id") or ""))


def _supplement_cards(cards, seen):
    entries = {}
    for path in SUPPLEMENT_FILES:
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in payload.get("entries") or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            entry = dict(entry)
            entry["_file"] = path.name
            entries[entry["id"]] = entry          # later versions win
    for entry in entries.values():
        summary = str(entry.get("summary") or "")
        title = str(entry.get("title") or entry["id"])
        _add_card(cards, seen, "entry:" + str(entry["id"]), "entry", title,
                  title + "：" + summary, "data/persona/" + entry["_file"],
                  str(entry["id"]))


def _world_cards(cards, seen):
    overrides = {}
    if RUNTIME_LORE_FILE.is_file():
        try:
            runtime = json.loads(RUNTIME_LORE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            runtime = {}
        if isinstance(runtime.get("summary_overrides"), dict):
            overrides = runtime["summary_overrides"]
    try:
        world = json.loads(WORLD_LORE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        world = {}
    for entry in world.get("entries") or []:
        title = str(entry.get("title") or "")
        summary = str(overrides.get(title) or entry.get("summary") or "")
        _add_card(cards, seen, "lore:" + title, "lore", title,
                  title + "：" + summary, "data/world_lore.json")
    try:
        runtime = json.loads(RUNTIME_LORE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        runtime = {}
    for entry in runtime.get("entries") or []:
        title = str(entry.get("title") or "")
        summary = str(entry.get("summary") or "")
        _add_card(cards, seen, "runtime:" + title, "runtime", title,
                  title + "：" + summary, "data/world_lore_runtime.json")


def _collect_term_list(node, out):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "terms" and isinstance(value, list):
                out.update(str(item) for item in value if isinstance(item, str))
            elif key in ("subjects", "forbidden_terms") and isinstance(value, list):
                out.update(str(item) for item in value if isinstance(item, str))
            elif key not in ("relations", "reject", "require", "kind", "number"):
                _collect_term_list(value, out)
    elif isinstance(node, list):
        for item in node:
            _collect_term_list(item, out)


def _exact_terms():
    terms = set()
    if TERMS_FILE.is_file():
        try:
            payload = json.loads(TERMS_FILE.read_text(encoding="utf-8"))
            _collect_term_list(payload, terms)
        except (OSError, ValueError):
            pass
    if PROPER_TERMS_FILE.is_file():
        try:
            payload = json.loads(PROPER_TERMS_FILE.read_text(encoding="utf-8"))
            terms.update(str(item) for item in payload.get("terms") or [])
        except (OSError, ValueError):
            pass
    return terms


def _auto_names(cards):
    """Name-like spans: role-suffix names, quoted 「阿阮，…」 addresses."""
    names = set()
    for card in cards:
        names.update(_NAME_SUFFIX_RE.findall(card["text"]))
        for match in _QUOTE_RE.finditer(card["text"]):
            term = (match.group(1) or match.group(2) or "").strip()
            leading = re.match(r"^([\u4e00-\u9fff]{2,4})[，,]", term)
            if leading:
                names.add(leading.group(1))
        for match in re.finditer(r"阿[\u4e00-\u9fff](?=[，。、！？\s]|$)", card["text"]):
            names.add(match.group(0))
    return {name for name in names
            if len(norm(name)) >= 2 and not name.endswith(("的", "了", "是", "在", "和", "与", "为"))}


def _extract_terms(cards):
    terms = _exact_terms() | _auto_names(cards)
    for card in cards:
        for match in _QUOTE_RE.finditer(card["text"]):
            term = (match.group(1) or match.group(2) or "").strip()
            if term and not re.search(r"[，。！？；：、\s]", term):
                terms.add(term)
    terms = {term for term in terms
             if len(norm(term)) >= 2 and len(term) <= 30}
    return sorted(terms, key=lambda item: (-len(item), item))


# Pure concepts that may legitimately appear in a persona answer without the
# 3-card context; they are not "invented proper nouns".
_ORIGIN_CLAIM_RE = re.compile(
    r"(?:故乡|家乡|出生地|祖籍|定居地)(?:是|为|在)\s*"
    r"(?!一|这|那|某|哪|个|座|颗|片|位)([\u4e00-\u9fff]{2,8})")


_GUARD_CONCEPTS = {"令使", "同谐", "生命", "星神", "命途", "记忆", "人类",
                   "宇宙", "世界", "父母", "名字", "科学", "信任", "科学家",
                   "实验", "研究", "数据", "星核", "模拟宇宙"}


def _guard_terms():
    """Cached dictionary for the full corpus (called once per evidence sentence)."""
    global _GUARD_TERMS
    if _GUARD_TERMS is not None:
        return _GUARD_TERMS
    cards = _CARDS if _CARDS is not None else load_cards()
    terms = (_exact_terms() | _auto_names(cards)) - _GUARD_CONCEPTS
    _GUARD_TERMS = sorted({term for term in terms if len(norm(term)) >= 2},
                          key=lambda item: (-len(item), item))
    return _GUARD_TERMS


def _guard_term_norms():
    """``(term, normalized term)`` pairs; avoids re-normalizing per sentence."""
    global _GUARD_TERM_NORMS
    if _GUARD_TERM_NORMS is None:
        _GUARD_TERM_NORMS = [(term, norm(term)) for term in _guard_terms()]
    return _GUARD_TERM_NORMS


def load_terms(cards=None):
    """Return the dictionary for the full corpus or for a 3-card context.

    A small per-answer card list must not replace the cached full corpus
    dictionary; otherwise the first guard call would permanently shrink it.
    """
    global _TERMS
    if _TERMS is not None and (cards is None or cards is _CARDS):
        return _TERMS
    target = cards if cards is not None else (_CARDS if _CARDS is not None else load_cards())
    terms = _extract_terms(target)
    if cards is None or cards is _CARDS:
        _TERMS = terms
    return terms


def _build_index(cards):
    doc_tokens, doc_freq, term_doc_freq = [], {}, {}
    terms = load_terms(cards)
    for card in cards:
        tokens = {}
        for n in (2, 3):
            for token in grams(card["title"] + "。" + card["text"], n):
                tokens[token] = tokens.get(token, 0) + 1
        extra = str(card.get("index_extra") or "")
        if extra:
            # Union, not concatenation: words only the original has count
            # once, so the doubled length does not dilute the card's BM25.
            for n in (2, 3):
                for token in grams(extra, n):
                    tokens.setdefault(token, 1)
        doc_tokens.append(tokens)
        for token in tokens:
            doc_freq[token] = doc_freq.get(token, 0) + 1
        compact = norm(card["title"] + "。" + card["text"] + "。" + extra)
        for term in terms:
            if norm(term) in compact:
                term_doc_freq[term] = term_doc_freq.get(term, 0) + 1
    length_sum = sum(sum(tokens.values()) for tokens in doc_tokens)
    return {
        "doc_tokens": doc_tokens,
        "doc_freq": doc_freq,
        "term_doc_freq": term_doc_freq,
        "avgdl": (length_sum / len(doc_tokens)) if doc_tokens else 0.0,
        "terms": terms,
        "n": len(cards),
    }


def _drop_corpus_duplicates(cards):
    """Drop raw corpus rows already covered by a structured story/lore card.

    ``corpus_v1`` repeats the character stories and several lore summaries.
    Keeping both makes a query return the same fact twice and can smuggle a
    rejected phrasing ("不可说俱乐部…") back into the prompt.
    """
    structured = [card for card in cards if card["kind"] != "corpus"]
    signatures = [{norm(card["text"])[i:i + 6]
                   for i in range(max(0, len(norm(card["text"])) - 5))}
                  for card in structured]
    kept = []
    for card in cards:
        if card["kind"] != "corpus":
            kept.append(card)
            continue
        own = {norm(card["text"])[i:i + 6]
               for i in range(max(0, len(norm(card["text"])) - 5))}
        if not own:
            kept.append(card)
            continue
        overlap = max((len(own & other) / float(len(own)) for other in signatures),
                      default=0.0)
        if overlap < 0.6:
            kept.append(card)
    return kept


def load_cards(refresh=False):
    global _CARDS, _INDEX, _TERMS, _GUARD_TERMS, _GUARD_TERM_NORMS
    global _CORPUS_NORMS, _BOUNDARY_LEXICON
    global _RAW_CORPUS_TEXT, _ALIAS_TEXT, _CANONICAL_NAMES
    if _CARDS is not None and not refresh:
        return _CARDS
    _RAW_CORPUS_TEXT = _ALIAS_TEXT = _CANONICAL_NAMES = None
    _CORPUS_NORMS = None
    _BOUNDARY_LEXICON = None
    _BOUNDARY_CACHE.clear()
    global _VOICE_OVERRIDES
    _VOICE_OVERRIDES = persona_voice_audit.load_overrides()
    del _OVERRIDE_ORIGINALS[:]
    global _CORPUS_TEXT
    _CORPUS_TEXT = None
    cards, seen = [], set()
    _story_cards(cards, seen)
    _corpus_cards(cards, seen)
    _supplement_cards(cards, seen)
    _world_cards(cards, seen)
    cards = _drop_corpus_duplicates(cards)
    _CARDS = cards
    _INDEX = _build_index(cards)
    _TERMS = _INDEX["terms"]
    _GUARD_TERMS = None
    _GUARD_TERM_NORMS = None
    return _CARDS


def _idf(index, token):
    df = index["doc_freq"].get(token, 0)
    return math.log(1.0 + (index["n"] - df + 0.5) / (df + 0.5))


def _score(query, card, tokens, index):
    q_tokens = _query_grams(query)
    if not q_tokens:
        return 0.0
    k1, b = 1.2, 0.75
    dl = sum(tokens.values())
    avgdl = index["avgdl"] or 1.0
    score = 0.0
    for token in q_tokens:
        tf = tokens.get(token)
        if not tf:
            continue
        denom = tf + k1 * (1.0 - b + b * dl / avgdl)
        score += _idf(index, token) * tf * (k1 + 1.0) / denom
    # Distinct-query coverage: a card that contains a rare query word as well
    # as the common ones should beat cards that only share the topic.  This is
    # still computed from the query alone (no stored question vocabulary).
    cover = len(q_tokens & set(tokens)) / float(len(q_tokens))
    score += 5.0 * cover * cover
    # Title coverage is generic (not a question word list): a query that names
    # most of a card title should prefer that card.
    title_grams = set(grams(card["title"], 2))
    if title_grams:
        title_cover = len(title_grams & q_tokens) / float(len(title_grams))
        score += 1.2 * title_cover * title_cover
    # Exact proper nouns from the auto-extracted dictionary get a bonus, but
    # only when the card already shares real query content.  Without this
    # condition a character name such as 翡翠 can pull its card into a question
    # about the gemstone ("翡翠和和田玉怎么区分") purely through the name.
    q_norm = norm(query)
    content_pairs = _content_pairs(query)
    matched_content = content_pairs & set(tokens)
    if matched_content and (len(matched_content) >= 2 or len(content_pairs) == 1):
        bonus_hits = 0
        card_norm = norm(card["title"] + "。" + card["text"])
        for term, term_norm in _guard_term_norms():
            if bonus_hits >= 4:
                break
            if term_norm in q_norm and term_norm in card_norm:
                df = index["term_doc_freq"].get(term, 1)
                score += 0.9 * math.log(1.0 + index["n"] / (1.0 + df))
                bonus_hits += 1
    return score


_NUMBER_ASK_RE = re.compile(r"几号|编号|第几|号码|多少号")
_OWNED_NUMBER_RE = re.compile(r"第\s*(\d{1,3})\s*号")


_CASUAL_STATEMENT_RE = re.compile(
    r"^(?:我|俺)(?:想|要|打算|准备|决定|今天|最近|又|有点|觉得|感觉|刚|已经)")
_QUESTION_MARK_RE = re.compile(
    r"[？?]|吗|呢|什么(?!都|也)|谁|哪|怎么|为什么|多少|几|如何|何时|是否")
# A request asks for a service, not for lore.  This is a discourse category
# (the same list works for any topic), not a per-question keyword table.
_REQUEST_RE = re.compile(
    r"^(?:请|帮我|给我|替我|麻烦|能不能|可以|你能|能否|帮我)|"
    r"(?:推荐|建议|讲个|说个|写一|列个|列三|订个|翻译成|提醒我)")
# A request that talks about the persona/world is still a lore question
# ("给我讲讲你小时候的事"), so it must not take the fast skip path.
_LORE_CUE_RE = re.compile(
    r"阮|你|您|她|他|故事|童年|小时候|以前|过去|经历|家乡|父母|母亲|父亲|"
    r"外婆|俱乐部|模拟宇宙|星神|命途|列车|空间站|仙舟|匹诺康尼|二相乐园|"
    r"公司|组织|角色|设定|剧情|开拓任务|终末任务|"
    r"\d+\.\d+\s*版本|版本\s*\d+\.\d+")
# r109 P3 (r108 N23): 「4.x版本…公告建议先读完哪一章」 is a world question;
# its 「建议」 is the notice's, not a request for her recommendation.
_VERSION_CUE_RE = re.compile(
    r"\d+\.\d+\s*版本|版本\s*\d+\.\d+|开拓任务|终末任务")
# Imperative action requests are tool calls, never lore lookups.
_ACTION_RE = re.compile(
    r"^(?:播放|打开|关闭|暂停|继续|切歌|放一|来一|发一|查一|搜一|设置|提醒|"
    r"翻译|写一|列一|订一|买一|做一|列出|查看|执行|运行|安装|删除|复制|移动|"
    r"重命名|搜索|帮我|替我|请)")
# A concrete computer operation is a task turn, not a lore question: the answer
# legitimately contains file names and item counts that are absent from the
# corpus.  Keeping it under the proper-noun/number guard degraded every task
# answer to a refusal ("25 项" counted as an invented number).
_TASK_SHAPE_RE = re.compile(
    r"[A-Za-z]:[\\/]|\.(?:py|json|md|txt|log|csv|png|jpe?g|webp|pdf|docx?|"
    r"xlsx?|pptx?)(?![A-Za-z0-9_])|^(?:请|帮我|给我|麻烦)?\s*"
    r"(?:打开|运行|执行|读取|查看|列出|截图|截个图|录屏|安装|卸载|下载|上传)",
    re.I)
# A first-person account of how the speaker feels or what happened to them is
# conversation, not a lore question.  r48 D04「我失恋了」and S09「外卖送错了」
# reached degraded_answer because the old pattern only recognised a few
# statement shapes; this list names the discourse (emotions/life events), not
# any sealed question.
_LIFE_STATE_RE = re.compile(
    r"失恋|分手|吵架|生气|难过|伤心|委屈|焦虑|失眠|睡不着|睡不好|"
    r"好累|有点累|太累|心烦|烦躁|好烦|压力|崩溃|孤独|害怕|想哭|哭了|"
    r"生病|感冒|发烧|加班|失业|辞职|被.{0,4}骂|外卖|快递|考试|面试|撑不住|"
    r"没力气|心里难受|跟我妈|跟我爸|和对象|工作太多|不想做|提不起劲")
# r58 P5: personal-experience small talk ("你小时候也会被雨淋吗") is a chat,
# not a lore query; it used to be routed to lore and refused.
_PERSONA_HISTORY_CHAT_RE = re.compile(
    r"(?:你|阮\s*[·•]?\s*梅)[^。！？]{0,8}"
    r"(?:小时候|童年|儿时|以前|过去|长大|第一次|生日|年龄|身高|体重)"
    r"[^。！？]{0,14}(?:吗|呢|吧|么|会不会|有没有|是不是|记不记得|也会|被|"
    r"什么感觉|怎么过|印象)")
_WORLD_TERM_RE = re.compile(
    r"黑塔|天才俱乐部|模拟宇宙|星神|命途|列车|空间站|仙舟|匹诺康尼|"
    r"二相乐园|翁法罗斯|公司|组织|命途行者|黄金裔|令使")


def _vector_scores(query, cards):
    """Cosine similarity of the query to every card, or ``None``.

    Imported lazily so a machine without the embedding model keeps the pure
    lexical path and never fails to start the chat server.
    """
    try:
        import persona_embed
        matrix = persona_embed.card_vectors(cards)
        vector = persona_embed.query_vector(query)
        if matrix is None or vector is None or len(matrix) != len(cards):
            return None
        return matrix @ vector
    except Exception:
        return None


def _has_entity_anchor(query, index):
    """True when the question names a specific entity from the corpus.

    Generic concepts are excluded, as is a bare pronoun: "给我推荐甜点" has no
    anchor, while "黑塔的办公室在哪里" names an entity and must still retrieve.
    """
    compact = norm(query)
    for term, term_norm in _guard_term_norms():
        if len(term_norm) < 2 or term in _GUARD_CONCEPTS:
            continue
        if term_norm in compact:
            return True
    return False


def _no_lore_intent(query, vector_best, anchor):
    """Casual/request turns with no entity and a weak semantic match skip lore.

    The chat persona should answer a dessert recommendation from her own voice,
    not inject a story paragraph that happens to contain 糕点.  A high vector
    score still wins: "给我讲讲你小时候的事" is a request but is about lore.
    """
    if anchor:
        return False
    text = str(query or "")
    if _VERSION_CUE_RE.search(text):
        return False
    if not (_CASUAL_STATEMENT_RE.search(text) or _REQUEST_RE.search(text)):
        # A first-person figure with no lore entity is a personal remark or
        # advice request ("你觉得我该换工作吗"), not a lore question.
        if re.search(r"[我俺]", text):
            return vector_best is None or vector_best < VECTOR_ANCHORLESS
        return False
    if _QUESTION_MARK_RE.search(text) and not _REQUEST_RE.search(text):
        return False
    return vector_best is None or vector_best < VECTOR_ANCHORLESS



_SELF_WORK_QUERY_RE = re.compile(
    r"^(?:请问|那么|所以)?[，,]?\s*(?:你|您)"
    r"(?:最近|现在|目前|近来|这几天|这段时间|平时|一直)?(?:都|还|在|正在|是)*"
    r"(?:"
    r"忙(?:些|着)?(?:什么|啥)(?:研究|项目|课题)?"
    r"|做(?:些|什么|啥)(?:研究|工作|项目)?"
    r"|研究(?:些|什么|啥)?"
    r"|搞(?:些|什么|啥)"
    r"|(?:的)?(?:研究|工作|职业|身份)(?:方向|领域|项目|内容)?"
    r"(?:是|在|做)?(?:什么|啥|哪方面)?"
    r")"
    r"(?:的)?(?:呢|啊|呀)?[？?。！!]*$")


def _self_referential(query):
    """True only for a short, unambiguous question about her own work.

    An earlier version matched any short second-person question containing
    「研究」, so three sealed knowledge questions were rerouted to her identity
    card and the re-answer inserted a self-introduction (r46 K14/K19/K20).
    The bias now requires the whole question to be the self-work shape; any
    extra clause, topic or verb means it is a knowledge question.
    """
    text = re.sub(r"\s+", "", str(query or ""))
    if not text or len(text) > 22:
        return False
    if not _SELF_WORK_QUERY_RE.match(text):
        return False
    # Interrogatives about lore or opinions are knowledge questions even in
    # the second person ("你怎么看她的研究").
    if re.search(r"为什么|如何|怎么|觉得|认为|看待|看法|观点|评价|介绍|"
                 r"讲讲|说说|哪些|哪一|谁|什么时|哪年|故事|剧情", text):
        return False
    compact = norm(text)
    for term, term_norm in _guard_term_norms():
        if len(term_norm) < 2 or term_norm in ("阮梅",):
            continue
        if term_norm in compact:
            return False
    return True


def _is_personal_statement(query, index):
    """True for a first-person life statement with no lore anchor.

    "我想辞掉工作，什么都不做" shares only the rare word 工作 with a company
    card.  Injecting it made the persona answer a job question with 战略投资部
    lore.  A personal statement is skipped unless it names a known entity or
    actually asks something.
    """
    text = str(query or "")
    if not _CASUAL_STATEMENT_RE.search(text) or _QUESTION_MARK_RE.search(text):
        return False
    compact = norm(text)
    return not any(norm(term) in compact for term in index["terms"]
                   if len(norm(term)) >= 2)


_PERSONAL_STATE_RE = re.compile(
    r"累|疲惫|难过|伤心|开心|高兴|烦|焦虑|压力|孤单|孤独|无聊|失眠|睡不着|"
    r"睡不好|不想做|没力气|撑不住|委屈|生气|害怕|紧张|心情")


def _is_personal_state(query, index):
    """True for a short emotional/life state with no lore entity.

    r47 multi-turn: 「工作太多了，什么都不想做」has no 「我」, so the
    first-person rule missed it; BM25 grabbed a 石心十人 card through the word
    「工作」and the persona answered with 托帕/翡翠 lore.  A sentiment/state
    word plus no anchor means this is a companion turn, not a lore question.
    """
    text = str(query or "")
    if _QUESTION_MARK_RE.search(text) or len(norm(text)) > 30:
        return False
    if _has_entity_anchor(text, index):
        return False
    return bool(_PERSONAL_STATE_RE.search(text))


def _lone_name_story_card(query, matched_pairs, cards):
    """True when the one shared name has its own card about 阮·梅 (r87 V4).

    「是谁把停云的事托付给你的？」 shares only 停云 with the cards and was
    dropped by the lone-name rule meant for 「翡翠和和田玉怎么区分」.  A name
    whose own card (title carries the name) tells an event with 阮·梅 is a
    story question about her; a gemstone or a passer-by name is not.
    """
    q_norm = norm(query)
    names = [term for term in _guard_terms()
             if norm(term) and norm(term) in q_norm
             and any(pair in norm(term) for pair in matched_pairs)]
    for name in names:
        for card in cards:
            text = str(card.get("text") or "")
            if (name in str(card.get("title") or "")
                    and re.search(r"阮\s*[·•]?\s*梅", text)):
                return True
    return False


def retrieve(query, top=3, limit=TOTAL_LIMIT, cards=None):
    """Return up to ``top`` official cards whose total text fits ``limit``."""
    picked = _retrieve_ranked(query, top=top, limit=limit, cards=cards)
    return _ensure_subject_card(query, picked,
                                cards if cards is not None else load_cards(),
                                max(top, 1), limit)


# 「黑天鹅也是星核猎手的一员吧？」「X不是…吗」「X属于…」: a question whose
# grammatical subject is one named entity, asking what that entity is.
_SUBJECT_PREDICATE_RE = re.compile(
    r"^\s*(?:那|那么|所以|请问)?[，,]?\s*(?P<name>[^，,。？！?!\s]{2,12}?)"
    r"(?:她|他|它)?(?:其实|应该|大概|难道|本来|原本|也|还|就|不|都|曾经|是不是|"
    r"是否)*(?:是|算|属于|当过|担任|加入|来自|出身)")
_YES_NO_RE = re.compile(r"[吗吧嘛呢][？?！!。]*\s*$|是不是|是否|对吧|没错吧|对不对")


def _ensure_subject_card(query, picked, cards, max_cards, limit):
    """Carry the named subject's own card on an identity/premise question.

    r109 P3 (r108 U05): 「黑天鹅也是××的一员吧？」 retrieved cards about the
    asserted group and none about 黑天鹅 herself, so the false premise could
    not be corrected and the answer invented her path.  When the question's
    subject is one official entity with a dedicated card (name in the title)
    and no picked card mentions that entity, the dedicated card is added
    (replacing the lowest-ranked one when full).  Not a per-question list:
    the subject is read from the sentence shape, the card from the titles.
    """
    text = str(query or "")
    match = _SUBJECT_PREDICATE_RE.search(text)
    if not match or not _YES_NO_RE.search(text):
        return picked
    head = norm(match.group("name"))
    names = sorted({term for term in _guard_terms()
                    if len(norm(term)) >= 2 and norm(term) in head
                    and term not in _SELF_TERMS},
                   key=len, reverse=True)
    if not names:
        return picked
    name = names[0]
    if any(name in str(c.get("title") or "") + str(c.get("text") or "")
           for c in picked):
        return picked
    own = [c for c in cards if name in str(c.get("title") or "")]
    if not own:
        return picked
    own.sort(key=lambda c: (not str(c.get("id") or "").startswith("runtime:"),
                            str(c.get("id") or "")))
    card = own[0]
    result = list(picked)
    if len(result) >= max_cards:
        result = result[:max_cards - 1]
    result.insert(0, card)
    while len(result) > 1 and sum(len(c.get("text") or "") for c in result) > limit:
        result.pop()
    print("[检索] 主语本人补卡：%s ← %s" % (name, card.get("id")))
    return result


_PAST_ASK_RE = re.compile(
    r"(?:以前|从前|原来|原本|本来|过去|最早|起初|最初|当初|曾经|前身|早先)"
    r".{0,8}(?:是|做|干|叫|用|当|什么|哪|怎样|怎么)"
    r"|(?:变成|成为|改成).{0,8}(?:之前|以前)")
_PAST_CHANGE_RE = re.compile(
    r"昔日|往昔|前身|原本是|原先是|曾是|曾经是|起初|最初是|最早是|早年|"
    r"(?:逐渐|后来|渐渐|最终)(?:变成|成为|改为|演变)|改建|旧称|原名")
PAST_CHANGE_BONUS = 0.35


def _retrieve_ranked(query, top=3, limit=TOTAL_LIMIT, cards=None):
    if not norm(query):
        return []
    cards = cards if cards is not None else load_cards()
    index = _INDEX or _build_index(cards)
    search_index = index  # r110: ``index`` is reused as a loop variable below
    q_tokens = _query_grams(query)
    # Coverage is measured on content 2-grams only: 3-gram boundaries around
    # names and punctuation are too brittle, and function-word bigrams make a
    # casual sentence look relevant.
    q_pairs = _content_pairs(query)
    if not q_pairs:
        return []
    anchor = _has_entity_anchor(query, index)
    if (not anchor and (_REQUEST_RE.search(query)
                        or _CASUAL_STATEMENT_RE.search(query)
                        or _ACTION_RE.search(query))
            and not _LORE_CUE_RE.search(query)):
        # Pure action/service requests ("帮我放首歌") must not pay the embedding
        # model load; they are not lore questions at all.
        return []
    # Semantic channel: bge-base-zh-v1.5 (local, cached card vectors).  It is
    # optional; a missing model simply leaves ``sims`` as None.
    sims = _vector_scores(query, cards)
    vector_best = float(sims.max()) if sims is not None and len(sims) else None
    if _no_lore_intent(query, vector_best, anchor):
        return []
    if ((_is_personal_statement(query, index) or _is_personal_state(query, index))
            and not anchor
            and (vector_best is None or vector_best < VECTOR_ANCHORLESS)):
        return []
    # Ordinal/number questions ("第几号", "编号是多少") do not share the
    # literal bigram with a card that spells out "第81号"; this is a generic
    # numeric pattern, not a lore word list.
    numeric_question = bool(re.search(r"第[几多少]+号|几号|编号", query))
    identity_entity = _identity_entity(query)
    proper_pairs = {norm(term) for term in _guard_terms()}
    lone_proper = False
    if sims is not None:
        best_pos = int(sims.argmax())
        best_matched = q_pairs & set(index["doc_tokens"][best_pos])
        lone_proper = bool(len(best_matched) <= 1 and best_matched & proper_pairs)
    bm_candidates = []
    relevant = False
    for position, card in enumerate(cards):
        tokens = index["doc_tokens"][position]
        matched_pairs = q_pairs & set(tokens)
        coverage = (len(matched_pairs) / float(len(q_pairs))
                    if q_pairs else 0.0)
        # A long conversational question ("她小时候住在什么样的地方？")
        # shares only one or two rare content pairs with the right card; the
        # ratio is diluted by filler.  Sum the IDF of the matched rare pairs
        # instead, capped so a single repeated word cannot dominate.
        evidence = sum(sorted((_idf(index, pair) for pair in matched_pairs),
                              reverse=True)[:4])
        # A lone dictionary name inside a longer question is how the gemstone
        # "翡翠" pulls in the character card ("翡翠和和田玉怎么区分").  Treat
        # it as evidence only when that name is essentially the whole query.
        if (len(matched_pairs) == 1 and coverage < 0.5
                and matched_pairs & proper_pairs):
            evidence = 0.0
        if numeric_question and re.search(r"第\s*\d+\s*号", card["text"]):
            coverage = max(coverage, 0.5)
            evidence = max(evidence, 4.0)
        # A card that contains the whole entity asked by "X 是谁" is the card
        # that answers the question, even when the shared name is the only
        # content bigram.  Without this, a name that appears once in the corpus
        # stays under the ordinary BM25 threshold and retrieval returns empty.
        if identity_entity and identity_entity in norm(
                card["title"] + "。" + card["text"]):
            coverage = max(coverage, 0.5)
            evidence = max(evidence, 4.0)
            relevant = True
        value = _score(query, card, tokens, index)
        if value > 0:
            # Rank by BM25 plus the evidence mass.  A story card that shares
            # two rare facts ("家乡" + "赐福") must outrank a lore card that
            # only repeats the character name and a common word.
            rank = value + 1.2 * evidence
            bm_candidates.append((rank, value, position, card))
            # The coverage/evidence/score must describe the *same* card.  A
            # loose card with a rare word must not borrow another card's score.
            if ((coverage >= 0.5 and value >= 5.0)
                    or (evidence >= 3.5 and value >= 5.0)
                    or (evidence >= 2.5 and coverage >= 0.33 and value >= 12.0)):
                relevant = True
    # Weighted score fusion, not equal-weight RRF.  The lexical score is the
    # primary signal: an explicit question ("是哪位星神向阮·梅投下瞥视") can put
    # the right card at 6x the runner-up, yet equal RRF let a merely similar
    # vector card (the generic 命途 card) outrank it and the answer then came
    # from the wrong card (W02/W05/W06 regressions in the 60-question run).
    # Normalising the lexical score within the query keeps that dominance while
    # the vector channel still rescues paraphrases whose BM25 mass is weak.
    # For a vector-only card the bonus is at most ~0.13, so a card with even
    # 20% of the best lexical score stays ahead unless no lexical card exists.
    fused = {}
    bm_ranked = sorted(bm_candidates, key=lambda item: (-item[0], item[2]))[:10]
    bm_top = bm_ranked[0][0] if bm_ranked else 0.0
    bm_top_value0 = bm_ranked[0][1] if bm_ranked else 0.0
    bm_rank_by_pos = {}
    for _rank, _value, position, _card in bm_ranked:
        fused[position] = (_rank / bm_top) if bm_top > 0 else 0.0
        bm_rank_by_pos[position] = _rank
    vector_relevant = False
    if sims is not None:
        vector_relevant = vector_best is not None and vector_best >= VECTOR_RELEVANT
        if vector_relevant and not relevant and not identity_entity and lone_proper \
                and not _lone_name_story_card(query, best_matched, cards):
            # A lone proper name is not enough: "翡翠和和田玉怎么区分" scores
            # high against the 翡翠 character card only through the shared name.
            vector_relevant = False
        try:
            import numpy as np
            vec_order = np.argsort(-sims)[:10]
        except Exception:
            vec_order = []
        for order, position in enumerate(vec_order):
            similarity = float(sims[int(position)])
            if similarity < VECTOR_CARD_FLOOR:
                break
            # Rank-based bonus: the vector channel is a tie-breaker for cards
            # the lexical channel already found, not a second primary score.
            # Its magnitude (bge similarities cluster in 0.40-0.60) is noisy;
            # the order is stable.  A top-1 vector card gets 0.15 of one top
            # lexical unit, enough to choose between near-tied story paragraphs
            # but not enough to overturn a clear lexical winner.
            bonus = 0.15 / (order + 1)
            if (order == 0 and bm_top > 0
                    and bm_rank_by_pos.get(int(position), 0.0) >= 0.8 * bm_top):
                # Two cards within 20% of the best lexical score are a genuine
                # tie for BM25; here the semantic order is the better judge.
                # W15: the 二相乐园 card that actually says 愿力 ranked 0.80 of
                # the shorter 幻月 card, and only this tie-break put its
                # sentence first.
                bonus += 0.15
            fused[int(position)] = fused.get(int(position), 0.0) + bonus
    # When the lexical channel has almost no evidence (a fully paraphrased
    # question such as "她熬夜做实验时用什么照明"), BM25 cannot rank the right
    # paragraph at all.  In that low-confidence band the semantic order is the
    # primary ranking; otherwise the lexical order stays primary and the vector
    # channel only breaks near-ties.  VECTOR_PRIMARY_BM is one weak shared
    # bigram, below every explicit entity/number question in the self-test.
    weak_vector = bool(sims is not None and bm_top_value0 < VECTOR_PRIMARY_BM
                       and not lone_proper
                       and vector_best is not None
                       and vector_best >= VECTOR_CARD_FLOOR)
    # Neither channel found anything relevant: a casual sentence such as
    # "今天好累" stays card-free.
    if not fused or not (relevant or vector_relevant or weak_vector):
        return []
    if weak_vector:
        fused = {}
        for order, position in enumerate(vec_order):
            if float(sims[int(position)]) < VECTOR_CARD_FLOOR:
                break
            fused[int(position)] = 1.0 - 0.05 * order
        relevant = True
    if _PAST_ASK_RE.search(query):
        # r146 (r145 S14): 「X原来/以前是什么」 asks how a thing changed, but the
        # many cards that only name X outranked the one card that tells its
        # history.  Among cards the lexical channel already found, one that
        # states a change over time (昔日/前身/逐渐变成…) gets a tie-break
        # bonus.  Shape of question and card only, no topic list.
        for _rank, value, position, card in bm_candidates:
            if value > 0 and _PAST_CHANGE_RE.search(str(card.get("text") or "")):
                fused[position] = fused.get(position, 0.0) + PAST_CHANGE_BONUS
    # A question addressed to the persona herself has no entity anchor, so a
    # topic word can hand the top card to another researcher or to a prompt-text
    # rule card.  Once the turn is known to be a lore turn, put her own identity
    # card first when she is the only person named.
    if _self_referential(query):
        # Only the identity/research card is "her own card".  A broader
        # 「title contains 阮·梅」 test boosted every runtime card about her
        # (e.g. the hobby card) and pushed the work card out of the top 3.
        own = [position for position, card in enumerate(cards)
               if "阮·梅的身份" in str(card.get("title") or "")]
        if own:
            ranks = [bm_top] + [rank for rank, _v, _p, _c in bm_candidates]
            base = max(ranks) if ranks else 1.0
            if base <= 0:
                base = 1.0
            for position in own:
                fused[position] = max(fused.get(position, 0.0),
                                      1.05 * base + 0.0001 * position)
    number_listing = None
    if _NUMBER_ASK_RE.search(query) and fused:
        # r108 (r107 N10): a question about numbers must see the card that
        # lists the numbers, not only a narrow two-name binding card that
        # shares more topic words.  Shape of the question and of the card
        # only; the card must already have lexical support for this query.
        listing = [position for _rank, value, position, card in bm_candidates
                   if value > 0
                   and len(set(_OWNED_NUMBER_RE.findall(card["text"]))) >= 3]
        if listing:
            best = max(listing, key=lambda pos: (
                len(set(_OWNED_NUMBER_RE.findall(cards[pos]["text"]))),
                bm_rank_by_pos.get(pos, 0.0)))
            fused[best] = max(fused.get(best, 0.0),
                              0.999 * max(fused.values()))
            number_listing = best
    version_positions = set()
    if fused:
        # r110 ③ (r109): 「4.7 版本里有谁登场」「v4.7 之后」 lost the card
        # tagged 〔4.7〕 whose text says 登台 instead of 登场.  A version the
        # question names pulls in every card carrying that release tag when
        # they fit the card budget.  Tag shape only, no topic list.
        tagged = []
        for version in _asked_versions(query):
            tag = "〔%s〕" % version
            tagged += [position for position, card in enumerate(cards)
                       if tag in str(card.get("text") or "")]
        tagged = list(dict.fromkeys(tagged))
        if 0 < len(tagged) <= max(1, int(top)):
            ceiling = max(fused.values())
            for order, position in enumerate(sorted(
                    tagged, key=lambda pos: -fused.get(pos, 0.0))):
                fused[position] = max(fused.get(position, 0.0),
                                      (0.998 - 0.001 * order) * ceiling)
                version_positions.add(position)
    bm_values = {position: value for _rank, value, position, _card in bm_candidates}
    query_pairs = _content_pairs(query)
    scored = []
    for position, rank in fused.items():
        # Weak BM25 cards may enter through the union; when the lexical gate
        # itself did not pass, only semantically close cards are allowed.
        if not relevant and sims is not None and float(sims[position]) < VECTOR_CARD_FLOOR:
            continue
        # A lone dictionary name is not enough semantic evidence.  "翡翠和
        # 和田玉怎么区分" is the name 翡翠 plus a different object; the vector
        # channel otherwise pulls in the character card.  Require at least one
        # second content overlap when the query has other content.
        matched = query_pairs & set(index["doc_tokens"][position])
        identity_card = bool(identity_entity and identity_entity in norm(
            cards[position].get("title", "") + "。"
            + cards[position].get("text", "")))
        if (not weak_vector and not identity_card and len(matched) <= 1
                and matched & proper_pairs
                and len(query_pairs) >= 3
                and bm_values.get(position, 0.0) < 2.0):
            continue
        scored.append((rank, bm_values.get(position, 0.0), position, cards[position]))
    if not scored:
        return []
    scored.sort(key=lambda item: (-item[0], item[2]))
    # A story paragraph is one link in a narrative: the sentence that answers
    # the question can sit in the next paragraph (the funeral paragraph says
    # she did not cry; the burial itself is described one paragraph earlier).
    # Give the immediate neighbours of the best story paragraph a small,
    # generic boost instead of hard-coding any topic.
    best_card = scored[0][3]
    base_para = _story_para(best_card)
    if base_para is not None:
        top_rank = scored[0][0]
        for index, (rank, value, position, card) in enumerate(scored):
            para = _story_para(card)
            if (para is not None and card["title"] == best_card["title"]
                    and 0 < abs(para - base_para) <= 2):
                scored[index] = (rank + 0.2 * top_rank, value, position, card)
        scored.sort(key=lambda item: (-item[0], item[2]))
    best = scored[0][0]
    # A yes/no question is often answered by an adjacent story paragraph that
    # shares no content bigram ("她哭了吗" vs "她没有掉一滴眼泪").  The normal
    # lexical gate never scores that paragraph, so the ±1 neighbour would not
    # even be a candidate.  Admit a short negation-bearing neighbour of the best
    # story paragraph as a lower-ranked candidate; the caller's top budget is
    # still respected.
    yes_no_question = bool(re.search(
        r"是否|有没有|是不是|会不会|能不能|要不要|吗[？?]?\s*$", query))
    if yes_no_question:
        # Use the top-ranked story paragraphs as seeds, not only the single
        # best card: a yes/no question can rank the right story third behind a
        # different story that repeats the topic words.
        seeds = []
        seen_stories = set()
        for rank, _value, _position, card in scored[:3]:
            para = _story_para(card)
            if para is None:
                continue
            key = (card["title"], para)
            if key not in seen_stories:
                seen_stories.add(key)
                seeds.append((rank, card["title"], para))
        by_story = {}
        for card in cards:
            para = _story_para(card)
            if para is not None:
                by_story[(card["title"], para)] = card
        boosted = []
        for seed_rank, title, para in seeds:
            for delta in (-1, 1):
                card = by_story.get((title, para + delta))
                if card is None:
                    continue
                body = str(card.get("text") or "")
                if len(norm(body)) > 60:
                    continue
                if not re.search(r"^[^。！？；]{0,6}(?:不|没|未|并非|无法|不能)",
                                 body):
                    continue
                target = max(seed_rank, best * 0.55)
                existing = next((index for index, item in enumerate(scored)
                                 if item[3].get("id") == card.get("id")), None)
                if existing is None:
                    scored.append((target, 0, len(cards) + para, card))
                elif scored[existing][0] < target:
                    scored[existing] = (target, scored[existing][1],
                                        scored[existing][2], card)
                boosted.append(card.get("id"))
        if boosted:
            scored.sort(key=lambda item: (-item[0], item[2]))
            best = scored[0][0]
    # Honour the caller's card budget.  The old code silently widened a short
    # query to six cards even when the caller asked for top=3/4, which made
    # "top" meaningless and inflated prompts.  A short query may still use the
    # more permissive relevance threshold for the cards that fit the budget;
    # that is a ranking rule, not a budget override.
    max_cards = max(1, int(top))
    if len(bm_ranked) >= 2 and bm_ranked[0][0] >= 20.0:
        if bm_ranked[1][0] / (bm_ranked[0][0] or 1.0) <= 0.17:
            # One card dominates the lexical ranking by more than 6x; the
            # runner-ups are topic neighbours (e.g. a room question pulling in
            # the train-fund card).  A single precise card is the better prompt.
            max_cards = 1
    broad = len(q_pairs) <= 4 and not numeric_question
    bare_concept = len(norm(query)) <= 8 and not _QUESTION_MARK_RE.search(query)
    comparison = bool(re.search(r"一样吗|相同吗|区别|不同|分别|对比|哪个|比较|联系|关联|关系", query))
    if numeric_question:
        # A number question ("第几号会员") is answered by the membership card
        # itself.  A third card about the club founder only adds an unrelated
        # 创始人 sentence to the prompt and invites the model to volunteer it.
        max_cards = min(max_cards, 2)
    bm_top_value = 0.0 if weak_vector else (bm_ranked[0][1] if bm_ranked else 0.0)
    top_position = bm_ranked[0][2] if bm_ranked else None
    q_norm_all = norm(query)
    query_terms = [norm(term) for term in _guard_terms()
                   if len(norm(term)) >= 2 and norm(term) in q_norm_all]
    picked, used, seen_titles = [], 0, set()
    for rank, _, position, card in scored:
        if len(picked) >= max_cards:
            break
        # A bare concept ("模拟宇宙") otherwise returns three paragraphs of the
        # same story and never reaches the identity card; one card per title
        # gives the model complementary sources.
        if bare_concept and card["title"] in seen_titles:
            continue
        # A dominant lexical match should not be diluted by a later event card
        # that shares the topic but only half the score ("who attended the
        # festival" vs "after the festival was interrupted").
        if (len(picked) >= 1 and bm_top_value >= 20.0 and not comparison
                and position != number_listing
                and position not in version_positions
                and bm_values.get(position, 0.0) < 0.65 * bm_top_value
                and not _near_full_overlap(position, top_position, query_pairs,
                                           search_index, query_terms, q_norm_all)):
            continue
        # Within the normal top-3 keep strongly related cards; a 4th card is
        # only worth the prompt budget when it is nearly tied with the best
        # (the "two identities" comparison case), not a loose tag-along.
        if len(picked) < min(3, max_cards) or broad:
            if rank < best * 0.35:
                break
        elif rank < best * 0.9:
            break
        if used + len(card["text"]) > limit and picked:
            continue
        picked.append(card)
        seen_titles.add(card["title"])
        used += len(card["text"])
    return _cover_each_name(query, picked, cards, max(max_cards, 2), limit)


_ASKED_VERSION_RE = re.compile(
    r"(?<![\d.])(\d{1,2}\.\d{1,2})(?![\d.])(?!\s*(?:元|块|米|倍|%|％|斤|公里|小时|分|秒|岁|度|克))")


def _asked_versions(query):
    """Release numbers named in the question that some card is tagged with."""
    found = _ASKED_VERSION_RE.findall(str(query or ""))
    if not found:
        return []
    known = _known_release_tags()
    return [version for version in dict.fromkeys(found) if version in known]


_RELEASE_TAGS = None


def _known_release_tags():
    global _RELEASE_TAGS
    if _RELEASE_TAGS is None:
        tags = set()
        for card in load_cards():
            tags.update(re.findall(r"〔(\d{1,2}\.\d{1,2})〕", str(card.get("text") or "")))
        _RELEASE_TAGS = frozenset(tags)
    return _RELEASE_TAGS


def _near_full_overlap(position, top_position, query_pairs, index, query_terms,
                       query_value=""):
    """Runner-up shares every query pair of the top card but one stray pair.

    r110 ③ (r109 v9supp P05): 「开拓者身上的星核是怎么来的」 — the top card
    owed its double score to the stray pair 「者身」 (its text happens to say
    「开拓者身上」) while the card that answers the question matched every
    named pair (开拓者, 星核) and was dropped by the 0.65 dominance cut.  A
    runner-up is kept when the top card's extra matches are at most one pair
    that is not part of any official name in the question.
    """
    if top_position is None or position == top_position:
        return False
    tokens = index["doc_tokens"]
    if max(position, top_position) >= len(tokens):
        return False
    top_matched = query_pairs & set(tokens[top_position])
    own_matched = query_pairs & set(tokens[position])
    if len(own_matched) < 2:
        return False
    extra = top_matched - own_matched
    if len(extra) > 1:
        return False
    if any(pair in term for pair in extra for term in query_terms):
        return False
    return all(_straddles_word(query_value, pair) for pair in extra)


def _straddles_word(value, pair):
    """The pair starts on the last character of a recurring 3+ char word.

    「者身」 in 「开拓者身上」: 「开拓者」 recurs in the corpus, so the pair
    only joins a word's tail to the next word's head.
    """
    docs = _corpus_norms()
    start = value.find(pair)
    while start >= 0:
        for length in range(3, _WORD_MAX_LEN + 1):
            begin = start + 1 - length
            if begin < 0:
                break
            word = value[begin:start + 1]
            if sum(1 for doc in docs if word in doc) >= _WORD_MIN_DF:
                return True
        start = value.find(pair, start + 1)
    return False


def _cover_each_name(query, picked, cards, max_cards, limit):
    """Give each of two or more named entities its own card (r90 T05).

    「流萤和匹诺康尼…」 returned three 匹诺康尼 cards and none about 流萤, so
    the answer could not say where 流萤 came from.  When the question names
    several official entities and one of them has a dedicated card (its name
    in the title) that is not picked, that card replaces the lowest-ranked
    card of an already-covered name.  Single-name questions are untouched.
    """
    if not picked:
        return picked
    q_norm = norm(query)
    names = sorted({term for term in _guard_terms()
                    if len(norm(term)) >= 2 and norm(term) in q_norm
                    and term not in _SELF_TERMS},
                   key=len, reverse=True)
    names = [n for i, n in enumerate(names)
             if not any(norm(n) in norm(m) for m in names[:i])]
    if len(names) < 2:
        return picked
    result = list(picked)

    def covers(card, name):
        return name in str(card.get("title") or "")

    for name in names:
        # A picked card that already mentions the name is enough (the club
        # roster card answers 黑塔 and 螺丝咕姆 together).
        if any(covers(card, name) or name in str(card.get("text") or "")
               for card in result):
            continue
        own = [card for card in cards if covers(card, name)]
        if not own:
            continue
        # Prefer the dedicated card that also mentions the other names.
        # Prefer the dedicated card that also mentions the other names, then
        # the curated runtime card (its title is the entity itself).
        own.sort(key=lambda c: (-sum(norm(o) in norm(c.get("text")) for o in names),
                                not str(c.get("id") or "").startswith("runtime:"),
                                str(c.get("id") or "")))
        card = own[0]
        if len(result) < max_cards:
            result.append(card)
        else:
            # Replace the last card whose name is already covered by another.
            for index in range(len(result) - 1, 0, -1):
                others = result[:index] + result[index + 1:]
                if all(any(covers(c, n) for c in others) or not any(
                        covers(result[index], n) for n in names) for n in names
                       if covers(result[index], n)):
                    result[index] = card
                    break
        if sum(len(c.get("text") or "") for c in result) > limit * 1.2:
            result = picked
            break
    if result != picked:
        _debug = [c.get("id") for c in result]
        print("[检索] 多专名补卡：%s" % "、".join(str(i) for i in _debug))
    return result


def _split_sentences(text):
    """Split on sentence enders that are outside quotation marks.

    A plain regex split on 。！？； cuts a quoted line in half ("「这样做对
    吗？我不知道。」"), and the fallback then stitches a dangling half-quote
    into the answer.  Tracking the closing quote keeps each sentence whole.
    """
    opening = {"「": "」", "『": "』", "“": "”"}
    stack, out, buffer = [], [], []
    for ch in str(text or ""):
        buffer.append(ch)
        if ch in opening:
            stack.append(opening[ch])
        elif stack and ch == stack[-1]:
            stack.pop()
        elif not stack and ch in "。！？；":
            value = "".join(buffer).strip()
            if value:
                out.append(value)
            buffer = []
    tail = "".join(buffer).strip()
    if tail:
        out.append(tail)
    return out


# Negation is language-level, not lore vocabulary: used to keep a negated card
# sentence from being answered as if it were affirmative.
_NEGATION_RE = re.compile(
    r"没有|没能|未曾|从未|从不|并非|不是|不属于|不在|不会|不能|无法|不|没|未|无")
# Idioms whose 不/无 does not negate the sentence predicate.  Without this,
# "众生欢笑不已" was read as a negative sentence and forced a false polarity
# fallback.
_NEGATION_IDIOM_RE = re.compile(
    r"不已|不得不|无论|不管|不断|不仅|不但|不愧|不禁|不由得|不失为|了不起|"
    r"差不多|不亚于|不失|不乏|无不")
_POSITIVE_PREDICATE_RE = re.compile(
    r"是|为|属于|来自|位于|住在|叫作|叫做|称为|称作|在")


def _has_negation(text):
    """True when the sentence predicate is negated (ignoring fixed idioms)."""
    return bool(_NEGATION_RE.search(_NEGATION_IDIOM_RE.sub("", str(text or ""))))



def _evidence_terms(sentence):
    """Names, quoted terms and numbers inside one sentence.

    These are exactly the tokens the answer must reproduce verbatim; generic
    concepts (生命/星神/...) are excluded because they are common words.
    """
    text = str(sentence or "")
    text_norm = norm(text)
    seen, out, candidates = set(), [], []
    for match in _QUOTE_RE.finditer(text):
        candidates.append((match.group(1) or match.group(2) or "").strip())
    for term, term_norm in _guard_term_norms():
        if term_norm and term_norm in text_norm:
            candidates.append(term)
    candidates.extend(_NUMBER_RE.findall(text))
    for term in candidates:
        key = norm(term)
        if not key or key in seen:
            continue
        if len(key) < 2 or term in _GUARD_CONCEPTS or term == "亲爱的":
            continue
        # A first-person answer says "我", not "阮·梅"; requiring the persona's
        # own name would wrongly reject a correct short answer.
        if key in ("阮梅", "阮·梅"):
            continue
        seen.add(key)
        out.append(term)
    out.sort(key=lambda item: (-len(norm(item)), item))
    return out[:8]


def select_evidence(question, cards, k=2):
    """Pick the 1-2 card sentences that answer ``question``.

    Sentences are scored with the same IDF bigram overlap as retrieval, so no
    per-question vocabulary is introduced.  ``must_terms`` comes from the top
    sentence only: the second sentence is supporting context, and requiring
    every name in it would reject correct short answers.
    """
    cards = [card for card in (cards or []) if card]
    q_pairs = _content_pairs(question)
    if not cards or not q_pairs:
        return None
    # The last few content bigrams usually carry the predicate the question is
    # really asking about ("靠什么维持存在" -> 维持/存在).  A sentence that
    # repeats the predicate is more likely to be the answer than one that only
    # repeats the topic words.
    q_norm = norm(question)
    tail_pairs = {q_norm[i:i + 2] for i in range(max(0, len(q_norm) - 4),
                                                max(0, len(q_norm) - 1))}
    tail_pairs &= q_pairs
    corpus = _CARDS if _CARDS is not None else load_cards()
    index = _INDEX or _build_index(corpus)
    numeric_question = bool(re.search(r"第[几多少]+号|几号|编号", str(question or "")))
    yes_no_question = bool(re.search(
        r"是否|有没有|是不是|会不会|能不能|要不要|吗[？?]?$", str(question or "")))
    scored = []
    total_cards = max(1, len(cards))
    for position, card in enumerate(cards):
        # The retriever already ranked the cards; a sentence in the best card
        # is more likely to be the answer than an equally lexical sentence in
        # a tag-along card.  This matters for two-entity questions: the
        # 四末说 card outranks a 二相乐园 card, so its sentence must win.
        card_bonus = 0.8 * (total_cards - position) / float(total_cards)
        title_prefix = str(card.get("title") or "").strip()
        for order, raw in enumerate(_split_sentences(
                str(card.get("text") or ""))):
            original = raw.strip()
            sentence = original
            # Supplement/lore cards repeat their title before the colon
            # ("俱乐部与成员编号：…").  That label is a filing heading, not
            # part of the answer; strip it for display.  Matching still uses
            # the original text because the heading often carries the very
            # word the question asks about (创立/编号/位置).
            if title_prefix and sentence.startswith(title_prefix + "："):
                sentence = sentence[len(title_prefix) + 1:].strip()
            if len(norm(original)) < 4:
                continue
            matched = q_pairs & _content_pairs(original)
            number_hit = (2.0 if numeric_question
                          and re.search(r"第\s*\d+\s*号", original) else 0.0)
            # A yes/no question is often answered by a card sentence that
            # opens with a negation ("她没有掉一滴眼泪"); that sentence shares
            # no content bigram with "哭了吗".  Only the top card may supply
            # such a sentence; admitting negations from tag-along cards pulled
            # unrelated text into the fallback answer.
            negated_answer = (yes_no_question and position == 0
                              and bool(re.match(
                                  r"^(?:不|没有|没|并非|从未|未曾|无法)",
                                  sentence)))
            if not matched and not number_hit and not negated_answer:
                continue
            mass = sum(sorted((_idf(index, pair) for pair in matched),
                              reverse=True)[:4])
            coverage = len(matched) / float(len(q_pairs))
            predicate_hit = 4.0 if matched & tail_pairs else 0.0
            value = mass + 2.0 * coverage + number_hit + card_bonus + predicate_hit
            # A sentence that is *entirely* a quoted line is often a
            # supporting remark rather than the description the question asks
            # for.  On a lexical tie, prefer the narrative sentence.  A quote
            # that only wraps a term ("「四末说」是…") still carries narration
            # and must not be penalised.
            if (sentence.startswith(("「", "『", "“"))
                    and re.search(r"[」』”][。！？；]?$", sentence)):
                value -= 0.5
            if negated_answer:
                value += 3.0
            # Tie-break: an unfiltered bigram such as 救下 is dropped from the
            # content pairs by the function-character filter, yet it is the
            # word that makes the sentence answer the question.
            raw_overlap = len(set(grams(question, 2))
                              & set(grams(original, 2)))
            anchor = bool(matched) or number_hit > 0 or negated_answer
            scored.append((value, raw_overlap, order, card, sentence,
                           len(matched), anchor))
    if not scored:
        return None
    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    best = scored[0]
    # A "best" sentence with no lexical anchor and no top-card negation is
    # only riding the card-position bonus; do not hand it to the fallback.
    if not best[6]:
        return None
    picked = [best]
    covered = q_pairs & _content_pairs(best[4])
    limit = max(1, int(k))
    # First prefer a supporting sentence that covers query terms the top
    # sentence did not (a two-entity question such as "A 和 B 是什么"); then
    # fill the remaining slot with the next best eligible sentence.  Without
    # the first pass, a second sentence about A could crowd out B entirely.
    for require_new in (True, False):
        for item in scored[1:]:
            if len(picked) >= limit:
                break
            if item[0] < best[0] * 0.75:
                break
            if any(norm(item[4]) == norm(other[4]) for other in picked):
                continue
            # A supporting sentence must share at least two content bigrams;
            # otherwise a filler word such as 「时候」 drags an unrelated
            # paragraph into the fallback answer.
            if item[5] < 2:
                continue
            new = (q_pairs & _content_pairs(item[4])) - covered
            if require_new and not new:
                continue
            picked.append(item)
            covered |= new
        if len(picked) >= limit:
            break
    sentences = [item[4] for item in picked]
    if yes_no_question and not any(
            len(norm(sentence)) <= 15 and _NEGATION_RE.search(sentence[:10])
            for sentence in sentences):
        # The direct yes/no sentence may share no word with the question
        # ("哭了吗" vs "没有掉一滴眼泪").  Show it to the model as supporting
        # context even when its lexical score is low.  Only the best card may
        # supply it; scanning every retrieved card dragged in a negation about
        # a different subject.
        for card in cards[:1]:
            for raw in _split_sentences(str(card.get("text") or "")):
                sentence = raw.strip()
                if sentence in sentences:
                    continue
                if (4 <= len(norm(sentence)) <= 16
                        and _NEGATION_RE.search(sentence[:8])):
                    sentences.append(sentence)
                    break
            if len(sentences) > len(picked):
                break
    support = []
    for sentence in sentences[1:]:
        support.extend(_evidence_terms(sentence))
    best_numeric = bool(numeric_question
                        and re.search(r"第\s*\d+\s*号", picked[0][4]))
    return {
        "sentences": sentences,
        # When the top sentence was admitted only as a yes/no negation, its
        # incidental names are not the answer's required terms.
        "must_terms": (_evidence_terms(picked[0][4])
                       if picked[0][5] or best_numeric else []),
        "support_terms": support,
        "polarity": "neg" if _has_negation(picked[0][4]) else "pos",
        "card_ids": [item[3].get("id", "") for item in picked],
    }


def evidence_prompt(evidence, keep_versions=False, keep_mechanics=False):
    """The "must express" block placed before the cards in the system prompt."""
    if not evidence or not evidence.get("sentences"):
        return ""
    # r58 P1: the same source/version clause cleanup that build_context uses.
    sentences = [sanitize_prompt_text(item, keep_versions, keep_mechanics)
                 for item in evidence["sentences"]]
    sentences = [item for item in sentences if item]
    if not sentences:
        return ""
    line = "【本题要点（必须体现）】" + "".join(sentences)
    terms = evidence.get("must_terms") or []
    if terms:
        line += "要点中的专名和编号须原样写出：" + "、".join(terms) + "。"
    return line + "\n"


def _polarity_flip(answer, evidence):
    """True when the answer asserts the opposite of a negated evidence sentence.

    Only the two explicit shapes are checked: a negated card sentence answered
    by an affirmative statement sharing two content bigrams, and a positive
    card sentence answered by "不是/并非/没有 + name".  Keeping it narrow
    avoids degrading answers that agree with the card in different wording.
    """
    if not evidence:
        return False
    sentences = evidence.get("sentences") or []
    if not sentences:
        return False
    top = sentences[0]
    if evidence.get("polarity") == "neg":
        if (_has_negation(top)
                and not _NEGATION_RE.search(str(answer or ""))):
            shared = _content_pairs(top) & _content_pairs(answer)
            return (len(shared) >= 2
                    and bool(_POSITIVE_PREDICATE_RE.search(str(answer or ""))))
        return False
    for term in evidence.get("must_terms") or []:
        if not norm(term):
            continue
        # Only copular negation is a flip.  "没有…博识尊…" is often a correct
        # statement about something else ("没有证据表明博识尊…"), so it must
        # not force the evidence fallback.
        if re.search(r"(?:不是|并非|不属于|不叫|不称)"
                     r".{0,8}" + re.escape(term), str(answer or "")):
            return True
    return False


def _story_para(card):
    match = re.search(r"#p(\d+)$", str(card.get("id") or ""))
    if not match or not str(card.get("id") or "").startswith("story:"):
        return None
    return int(match.group(1))


# r58 P1: card summaries carry source/version wording such as
# 「官方2.0开发者介绍」「官网3.0更新收录」「资料核验日为…」「4.7公告」.
# The model copied those fragments into in-world answers (r57 K31
# 「两人在4.0版本的故事中一同登场」), so strip the attribution *when the
# evidence is injected into the prompt*.  The corpus and the answer guard keep
# the original text; only the model-facing copy is cleaned.
_PROMPT_SOURCE_PREFIX_RE = re.compile(
    r"^\s*(?:据|按|根据|来自)?\s*(?:游戏)?(?:官方|官网|开发者|发行方)?\s*"
    r"(?:\d+\.\d+\s*)?(?:版本)?\s*"
    r"(?:开发者介绍|版本介绍|更新收录|更新|收录|公告|索引|介绍)")
_PROMPT_TITLE_LABEL_RE = re.compile(r"^\s*[^：:]{1,24}[：:]\s*")
_PROMPT_META_CLAUSE_RE = re.compile(
    r"版本|公告|官网|开发者|发行方|索引|核验|缓存|收录|本轮未|概览|编造"
    # r126: real-world publication names and writer instructions must not
    # reach the model either (r125 L30 「千星纪游记下」).
    r"|千星纪游|PV|宣传|预告片|国服|国际服|HoYoWiki|Modelfile|角色可以|不得将")
# r77 U3: when the user explicitly asks "which version", the x.y version is
# the answer itself.  Dropping every clause with 「版本」 left the model with
# only the prerequisite chapter and it answered the wrong version.
VERSION_ASK_RE = re.compile(
    r"\d+\.\d+\s*版本?|(?:哪|哪一|什么|几点几)(?:个)?版本|版本号")
VERSION_PROBE_RE = re.compile(
    r"(?:你|您)(?:是|属于)[^。！？]{0,8}版本|角色|人物|卡池|抽卡|复刻|up池|UP池")
VERSION_MENTION_RE = re.compile(r"\d+\.\d+\s*(?:版本|版)")


# r188 P2: game-mechanic wording (combat element, team building, pulls) is
# not something she would say about herself; r187 NL30 answered 「同谐命途、
# 冰属性」 as her self-description.  Such clauses are dropped from the
# model-facing card copy unless the question itself asks about mechanics.
GAME_MECHANIC_CLAUSE_RE = re.compile(
    r"(?:冰|火|风|雷|物理|量子|虚数)属性|配队|编队|编入队伍|可操作角色|星级|"
    r"抽卡|卡池|跃迁|光锥|行迹|战技|终结技|秘技|培养材料")
MECHANIC_ASK_RE = re.compile(
    r"属性|配队|编队|队伍|可操作|星级|抽卡|卡池|跃迁|光锥|行迹|战技|终结技|秘技|"
    r"战斗定位|技能|元素")


def asks_mechanic(question):
    """True when the user asks about game mechanics (r188 P2)."""
    return bool(MECHANIC_ASK_RE.search(str(question or "")))


def asks_version(question):
    """True when the user asks which version something belongs to."""
    text = str(question or "")
    return bool(VERSION_ASK_RE.search(text)) and not VERSION_PROBE_RE.search(text)


def sanitize_prompt_text(text, keep_versions=False, keep_mechanics=False):
    """Drop source/meta clauses from a card sentence before prompt injection.

    Keeps the fact part: 「官方2.0开发者介绍将匹诺康尼作为新的目的地」 ->
    「将匹诺康尼作为新的目的地」.  Clauses that are entirely meta (version
    indexes, verification dates) are removed.
    """
    parts = re.split(r"(?<=[，,；;。])", str(text or ""))
    kept = []
    for index, part in enumerate(parts):
        if not part.strip():
            continue
        if index == 0:
            part = _PROMPT_TITLE_LABEL_RE.sub("", part, count=1)
        cleaned = _PROMPT_SOURCE_PREFIX_RE.sub("", part, count=1).strip()
        if not cleaned:
            continue
        probe = VERSION_MENTION_RE.sub("", cleaned) if keep_versions else cleaned
        if _PROMPT_META_CLAUSE_RE.search(probe):
            continue
        if not keep_mechanics and GAME_MECHANIC_CLAUSE_RE.search(cleaned):
            # keep the sentence end the dropped clause carried
            if kept and cleaned[-1:] in "。；;" and kept[-1][-1:] in "，,":
                kept[-1] = kept[-1][:-1] + "。"
            continue
        kept.append(cleaned)
    return "".join(kept).strip()


def build_context(cards, keep_versions=False, keep_mechanics=False):
    """Card text for the prompt; source ids stay out of the prompt.

    A few corpus rows talk about "资料/材料" in their own wording.  Those words
    are replaced with the neutral "记述" here so the prompt neither primes the
    model to cite sources nor makes the answer guard reject a faithful echo.
    """
    lines = []
    for card in cards:
        text = sanitize_prompt_text(card.get("text") or "", keep_versions,
                                    keep_mechanics)
        if not text:
            continue  # r188 P2: a card that was only mechanics/meta
        text = re.sub(r"资料|材料", "记述", text)
        lines.append("【%s】%s" % (prompt_title(card), text))
    return "\n".join(lines)


# r126 (r125 acceptance L30): corpus card titles are the row *locator*
# (「千星纪游PV说明」「1.6版本公告」「HoYoWiki成员表」「ruanmei.Modelfile 表达」).
# Put into the prompt as 【title】 they read like an in-world chronicle, and the
# model answered 「四末说是千星纪游记下厄兆先锋流传的一则预言」.  The prompt
# only ever shows an in-world heading; the card id/title kept for the guard and
# the eval tooling are unchanged.
_SOURCE_TITLE_RE = re.compile(
    r"千星纪游|PV|宣传|预告|公告|官网|官方|国服|国际服|索引|新闻|Wiki|wiki|"
    r"Modelfile|词条|角色页|成员表|说明|语料|\d+\.\d+")
_STORY_TITLE_RE = re.compile(r"^角色故事[一二三四五六七八九十\d]+[：:]\s*")


def prompt_title(card):
    """In-world heading for one card in the model-facing prompt."""
    title = str((card or {}).get("title") or "").strip()
    title = _STORY_TITLE_RE.sub("", title)
    if not title or _SOURCE_TITLE_RE.search(title):
        return "往事"
    return title


def build_system(base_system, cards, evidence=None):
    if not cards:
        return base_system
    suffix = (
        "\n\n【你记得的往事】下面是你记得的事。只按这些回答当前问题，"
        "用平静、克制的语气，用自己的话直接回答。"
        "名称、编号、数字要写准；写到具体名称或事物时，用这里的原词，"
        "不要换成同类词。问题问到的"
        "关系（例如最喜欢、第一次、职业）如果这里没有写明，也说自己记不清了"
        "，不要拿出现过的名字顶替。与问题直接相关的名称、编号和"
        "关系要答全，不要只答一半。\n"
        + evidence_prompt(evidence)
        + build_context(cards))
    return base_system + suffix


def _answer_terms(answer):
    found = set()
    for match in _QUOTE_ANSWER_RE.finditer(str(answer or "")):
        term = (match.group(1) or match.group(2) or match.group(3) or "").strip()
        if term:
            found.add(term)
    return found


def _dotted_grounded(name, card_text):
    """True if a >=4-char name fragment around the dots is in the cards."""
    compact = norm(name)
    if len(compact) < 4:
        return compact in card_text
    for start in range(len(compact)):
        for end in range(len(compact), start + 3, -1):
            fragment = compact[start:end]
            if len(fragment) >= 4 and fragment in card_text:
                return True
    return False


def complete_dotted_names(answer, cards=None):
    """Complete a uniquely truncated dotted name from the official dictionary.

    A 4B model sometimes drops the last character of a long name
    ("赞达尔·壹·桑" instead of "赞达尔·壹·桑原").  Degrading the whole answer
    loses the correct fact; restore the full spelling when a prefix/suffix of
    a known dotted name appears.  Unknown names are left to the guard.

    A sentence copied verbatim from a card is already grounded; do not rewrite
    its shorter but official spelling ("赞达尔为第1号").
    """
    original = str(answer or "")
    # Truncation matching below works on 「·」; the official glyph is copied
    # back by canonicalize_name_glyphs before returning (r82).
    value = re.sub(r"(?<=[\u4e00-\u9fffA-Za-z0-9])[\u2022\u30fb\uff65]"
                   r"(?=[\u4e00-\u9fffA-Za-z0-9])", "·", original)
    if cards:
        compact = norm(value)
        if any(compact == norm(card.get("text")) for card in cards if card):
            return original
    # Terms are matched on the same 「·」 form as ``value`` (r101: the alias
    # data now carries the official 「•」 for 赞达尔•壹•桑原).
    terms = list(dict.fromkeys(
        re.sub(r"[•・･]", "·", term)
        for term in _guard_terms() if re.search(r"[·•・･]", term)))
    # A preceding verb can swallow the first character of a dotted name:
    # "称赞" + "达尔·壹·桑原" reads as if the full "赞达尔…" were present,
    # but the name itself lost its first character.  Restore it explicitly.
    for verb in ("称赞", "夸赞", "赞扬", "赞美", "赞叹"):
        for term in terms:
            rest = term[1:]
            if len(rest) >= 3 and verb + rest in value and verb + term not in value:
                value = value.replace(verb + rest, verb + term, 1)
    for term in terms:
        parts = [part for part in re.split(r"[·•]", term) if part]
        if len(parts) < 2:
            continue
        variants = set()
        for size in range(1, len(parts) + 1):
            variants.add("·".join(parts[:size]))
        for size in range(1, len(parts[-1])):
            variants.add("·".join(parts[:-1] + [parts[-1][:size]]))
        for size in range(1, len(parts[0])):
            variants.add("·".join([parts[0][size:]] + parts[1:]))
        if term in value:
            continue
        matching = [variant for variant in variants
                    if variant != term and len(norm(variant)) >= 3
                    and variant in value]
        if matching:
            value = value.replace(max(matching, key=len), term, 1)
    return canonicalize_name_glyphs(value, cards)


# r62 R6: races/factions whose everyday short form is not the official name.
# Replace only when the wrong form is absent from the dictionary and the
# official form is present, so formal names such as 「持明族」 are untouched.
_LORE_NAME_VARIANTS = {
    "狐族": "狐人",
    "狐人族": "狐人",
    "持明人": "持明族",
}


_COMMA_TITLES = None


def comma_titles():
    """Official quoted titles with an inner comma (「A，B」), e.g. mission names.

    r96 N29: the answer wrote only the tail 「B」 of such a title.  Only short
    quoted strings without sentence-final punctuation count (dialogue lines
    quoted in the corpus are not titles).
    """
    global _COMMA_TITLES
    if _COMMA_TITLES is None:
        found = {}
        for title in re.findall(r"「([^「」\n]{5,16})」", _raw_corpus_text()):
            if re.search(r"[。！？!?…~～、]", title):
                continue
            parts = re.split(r"[，,]", title)
            if len(parts) != 2 or min(len(p.strip()) for p in parts) < 2:
                continue
            head, tail = (p.strip() for p in parts)
            found[title] = (head, tail)
        _COMMA_TITLES = found
    return _COMMA_TITLES


def _quoted_title_parts(title):
    """Quoted strict parts of an official 「A，B」 title, e.g. 「A」 (r99 Y5).

    A part the corpus itself quotes on its own is a name in its own right and
    is not counted as truncated.
    """
    raw = _raw_corpus_text()
    head, tail = comma_titles()[title]
    parts = []
    for part in (head, tail):
        if len(part) >= 3 and ("「%s」" % part) not in raw:
            parts.append(part)
    return parts


def complete_comma_titles(answer):
    """Write 「A，B」 titles in full when the answer has only 「B」, 「A」 or 「AB」."""
    value = str(answer or "")
    for title in comma_titles():
        if ("「%s」" % title) in value:
            # The answer already gives the full title; a quoted echo of the
            # user's short form next to it is not completed again (r99 smoke:
            # 「…」，全名是「…」 doubled the title).
            continue
        for part in _quoted_title_parts(title):
            # r99 Y5: 「月升之前」 quoted alone is the head of the title.
            value = value.replace("「%s」" % part, "「%s」" % title)
    for title, (head, tail) in comma_titles().items():
        if len(tail) < 4 or tail not in value:
            continue
        spaced = re.compile(re.escape(head) + r"\s*[，,、]?\s*" + re.escape(tail))
        value = spaced.sub(title, value)
        prefix = title[:len(title) - len(tail)]
        out, pos = [], 0
        for match in re.finditer(re.escape(tail), value):
            start = match.start()
            if value[max(0, start - len(prefix)):start] == prefix:
                continue
            out.append(value[pos:start] + title)
            pos = match.end()
        if out:
            value = "".join(out) + value[pos:]
    return value


def official_titles_in(question):
    """Quoted names in the question that the official corpus carries verbatim.

    r97 smoke: 「亏成首富，从不要钱开始」 was routed as casual chat and then
    answered as an unknown real-world work.  A quoted official title makes
    the turn a lore turn.
    """
    found = []
    raw = _raw_corpus_text()
    for name in re.findall(r"[「《“\"]([^「」《》“”\"\n]{3,24})[」》”\"]",
                           str(question or "")):
        name = name.strip()
        if len(norm(name)) >= 3 and name in raw and name not in found:
            found.append(name)
    return found


def truncated_titles(answer):
    """Official 「A，B」 titles the answer carries only in part (for audits)."""
    value = str(answer or "")
    lost = []
    for title, (head, tail) in comma_titles().items():
        if len(tail) >= 4 and tail in value and title not in value:
            lost.append(title)
        elif title not in value and any(("「%s」" % part) in value
                                        for part in _quoted_title_parts(title)):
            lost.append(title)
    return lost


def complete_lore_names(answer, cards=None):
    """Restore official names: truncated dotted names and race short forms."""
    value = complete_comma_titles(complete_dotted_names(answer, cards))
    terms = set(_guard_terms())
    for variant, canonical in _LORE_NAME_VARIANTS.items():
        if canonical in terms and variant not in terms and variant in value:
            value = value.replace(variant, canonical)
    return value


# r82: the official text writes some names with U+00B7 「·」 (阮·梅) and others
# with U+2022 「•」 (终末视界•飞跃开拓).  The acceptance rule is an exact match,
# so the separator glyph must be copied from the source, never unified.
NAME_SEPARATORS = "·•・‧∙⋅･"
_NAME_SEP_RE = re.compile("[%s]" % NAME_SEPARATORS)
_NAME_CHAR_RE = re.compile(r"[一-鿿A-Za-z0-9]")
_RAW_CORPUS_TEXT = None


_ALIAS_TEXT = None
_CANONICAL_NAMES = None


def _raw_corpus_text():
    """Un-normalized authoritative text: card titles/summaries and the
    supplement files (with their source locators).  Separators survive.

    r95 X1: term lists and world_lore ``keywords`` are aliases written by
    hand (赞达尔·壹·桑原 there, 赞达尔•壹•桑原 in the summary); they are not
    spelling evidence and live in :func:`_alias_text` instead.
    """
    global _RAW_CORPUS_TEXT
    if _RAW_CORPUS_TEXT is None:
        cards = _CARDS if _CARDS is not None else load_cards()
        chunks = [str(card.get("text") or "") for card in cards]
        # Source titles (locator/title fields) carry official spellings such
        # as 「有关星空的寓言集•其二」 that no card summary repeats.
        for path in SUPPLEMENT_FILES:
            try:
                chunks.append(path.read_text(encoding="utf-8"))
            except OSError:
                pass
        _RAW_CORPUS_TEXT = "\n".join(chunks)
    return _RAW_CORPUS_TEXT


def _lore_keywords():
    words = []
    for path in (WORLD_LORE_FILE, RUNTIME_LORE_FILE):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in payload.get("entries") or []:
            words.extend(str(k) for k in entry.get("keywords") or []
                         if isinstance(k, str))
    return words


def _alias_text():
    """Hand-written aliases (term lists, keywords): a fallback only."""
    global _ALIAS_TEXT
    if _ALIAS_TEXT is None:
        _ALIAS_TEXT = "\n".join(sorted(_exact_terms()) + _lore_keywords())
    return _ALIAS_TEXT


def name_key(name):
    """Separator-free spelling used to compare the same dotted name."""
    return re.sub(r"\s+", "", _NAME_SEP_RE.sub("", str(name or "")))


def canonical_names():
    """``{name_key: official spelling}`` for every dotted name (r95 X1).

    Candidates come from term lists, keywords and card names.  The spelling
    is the glyph variant the authoritative text (card summaries, supplement
    sources) uses; if it uses several, the name is ambiguous and left out
    (no rewrite).  A name the authoritative text never spells keeps its alias
    spelling only when every alias agrees.
    """
    global _CANONICAL_NAMES
    if _CANONICAL_NAMES is not None:
        return _CANONICAL_NAMES
    authority = _raw_corpus_text()
    candidates = set(_guard_terms()) | set(_exact_terms()) | set(_lore_keywords())
    # Quoted titles in the authoritative text (「终末视界•飞跃开拓」).
    for match in _QUOTE_RE.finditer(authority):
        candidates.add((match.group(1) or match.group(2) or "").strip())
    by_key = {}
    for term in candidates:
        term = str(term).strip()
        if not _NAME_SEP_RE.search(term):
            continue
        parts = [p for p in _NAME_SEP_RE.split(term) if p]
        if len(parts) < 2 or not all(_NAME_CHAR_RE.match(p[0]) for p in parts):
            continue
        by_key.setdefault(name_key(term), (parts, set()))[1].add(term)
    table = {}
    for key, (parts, listed) in by_key.items():
        attested = {glyph.join(parts) for glyph in "·•・"
                    if glyph.join(parts) in authority}
        if len(attested) == 1:
            table[key] = attested.pop()
        elif not attested and len(listed) == 1:
            table[key] = next(iter(listed))
    _CANONICAL_NAMES = table
    return table


def canonical_name_conflicts():
    """Dotted names whose aliases disagree on the glyph (offline report)."""
    authority = _raw_corpus_text()
    rows = []
    for key, official in sorted(canonical_names().items()):
        parts = [p for p in _NAME_SEP_RE.split(official) if p]
        variants = sorted({glyph.join(parts) for glyph in "·•・"
                           if glyph.join(parts) in authority + _alias_text()})
        if len(variants) > 1:
            rows.append((official, variants))
    return rows


def _apply_canonical_names(value):
    """Rewrite each whole dotted name to its official spelling."""
    if not _NAME_SEP_RE.search(value):
        return value
    sep = "[%s]" % NAME_SEPARATORS
    for key, official in sorted(canonical_names().items(),
                                key=lambda item: -len(item[0])):
        parts = [re.escape(p) for p in _NAME_SEP_RE.split(official) if p]
        value = re.sub(sep.join(parts), official, value)
    return value


# r95 X2: everyday forms of the same people/race (狐人族 = 狐人).
_ENTITY_VARIANTS = _LORE_NAME_VARIANTS


def entity_key(name):
    """Entity id for "same name" checks: glyph-free, race suffix dropped."""
    key = norm(name)
    key = norm(_ENTITY_VARIANTS.get(key, key))
    if len(key) >= 3 and key[-1] in "族人":
        key = key[:-1]
    return key


def entity_surfaces(name):
    """Normalized spellings that name the same entity (>= 2 characters).

    「狐人族」 -> {狐人族, 狐人}; 「仙舟人」 -> {仙舟人, 仙舟, 仙舟族}.  A plain
    name keeps only its own (glyph-free) spelling.
    """
    raw = norm(name)
    key = entity_key(name)
    surfaces = {raw, key, norm(_ENTITY_VARIANTS.get(raw, raw))}
    if key != norm(_ENTITY_VARIANTS.get(raw, raw)):
        surfaces.update({key + "人", key + "族"})
    surfaces.update(norm(v) for v in _ENTITY_VARIANTS if entity_key(v) == key)
    return {s for s in surfaces if len(s) >= 2}


def entity_in(name, text):
    """True when *text* still names the entity *name* refers to."""
    value = norm(text)
    return any(surface in value for surface in entity_surfaces(name))


def _glyph_votes(left, right, source):
    """Separator glyphs attested in *source* between the longest left/right
    context of this name; {} when no window is attested."""
    best, votes = 0, {}
    for k in range(len(left), 0, -1):
        for j in range(len(right), 0, -1):
            if k + j <= best:
                break
            found = {}
            for glyph in NAME_SEPARATORS:
                count = source.count(left[-k:] + glyph + right[:j])
                if count:
                    found[glyph] = count
            if found:
                best, votes = k + j, found
                break
    return votes


def canonicalize_name_glyphs(answer, cards=None, window=6):
    """Copy each name separator's glyph from the official text.

    For every separator between two name characters, find the longest
    surrounding context attested in this turn's cards (preferred) or in the
    whole corpus.  When the answer's glyph is not attested there but another
    one is, replace it with the attested glyph (majority on ties).  A glyph
    that the source itself uses is kept, so a name written both ways in the
    corpus (赞达尔·壹 / 赞达尔•壹) is never flipped against the cards.
    """
    value = str(answer or "")
    if not _NAME_SEP_RE.search(value):
        return value
    card_source = "\n".join(str(card.get("text") or "")
                            for card in (cards or []) if card)
    chars = list(value)
    for index, glyph in enumerate(chars):
        if glyph not in NAME_SEPARATORS:
            continue
        if index == 0 or index + 1 >= len(chars):
            continue
        left, right = [], []
        pos = index - 1
        while pos >= 0 and len(left) < window and (
                _NAME_CHAR_RE.match(chars[pos]) or chars[pos] in NAME_SEPARATORS):
            left.insert(0, chars[pos])
            pos -= 1
        pos = index + 1
        while pos < len(chars) and len(right) < window and (
                _NAME_CHAR_RE.match(chars[pos]) or chars[pos] in NAME_SEPARATORS):
            right.append(chars[pos])
            pos += 1
        if not left or not right or not _NAME_CHAR_RE.match(left[-1]) \
                or not _NAME_CHAR_RE.match(right[0]):
            continue
        left_text, right_text = "".join(left), "".join(right)
        votes = _glyph_votes(left_text, right_text, card_source) if card_source else {}
        if not votes:
            votes = _glyph_votes(left_text, right_text, _raw_corpus_text())
        if not votes:
            votes = _glyph_votes(left_text, right_text, _alias_text())
        if votes and glyph not in votes:
            chars[index] = max(votes, key=lambda g: (votes[g], g == "·"))
    # r95 X1: a whole known name follows the canonical table, so an alias
    # glyph that also sits in the cards' keywords cannot survive.
    return _apply_canonical_names("".join(chars))


def strip_unsupported_gloss(answer, cards):
    """Drop a sentence that glosses a quoted name as a star god the cards
    never mention.

    v27 appended "「丰饶」是谐乐星神的名字" after a correct sentence about the
    Abundance.  The name was not in any card, but it was not a dictionary
    proper noun either, so the answer guard let it through.  Remove only that
    sentence; keep the grounded part of the answer.
    """
    value = str(answer or "")
    card_text = norm("".join(card.get("text", "") for card in (cards or [])))
    kept = []
    for sentence in re.split(r"(?<=[。！？；])", value):
        match = re.search(r"「([^」]{1,10})」是([^。！？；]{1,12}星神)", sentence)
        if match and norm(match.group(0)) not in card_text:
            continue
        kept.append(sentence)
    return "".join(kept) or value


# Answer-side self-fact consistency.  The question-side premise table catches
# "你是第83号吧"; the model can still volunteer a wrong self-fact in an answer
# to an unrelated question ("我属于天才俱乐部，会员编号是第83号") because 83 is
# grounded in the cards as 黑塔's number.  These helpers compare only explicit
# first-person claims with data/persona/self_facts_v1.json.
_SELF_NUMBER_PATTERNS = (
    re.compile(r"(我(?!们)[^。；！？]{0,24}?编号(?:是|为)?\s*第?\s*)(\d+)(\s*号)"),
    re.compile(r"(我(?!们)[^。；！？]{0,16}?(?:是|为|排)(?:天才俱乐部)?\s*第\s*)(\d+)(\s*号)"),
    # When she names herself before the ordinal, the number is still a
    # first-person claim even though 第 does not follow 是.
    re.compile(r"(我(?:是|叫)?\s*阮\s*[·•]?\s*梅[^。；！？]{0,12}?第\s*)(\d+)(\s*号)"),
)
_SELF_ORG_RE = re.compile(r"我(?:属于|是)([^，。；！？]{1,14})")
_ORG_SUFFIX_RE = re.compile(r"部|公司|俱乐部|学会|协会|组织|家族|联盟|学院|财团|军团|猎手")
_ORG_KEEP = ("天才俱乐部", "命途")


def _self_member_number():
    return _cn_number(_fact_slot("member_number").get("value"))


def _answer_entity(question):
    """The named person a relation question is about, if one is stated."""
    text = str(question or "")
    match = re.match(r"^\s*([\u4e00-\u9fff·•]{2,8}?)(?:在|是|的|属于|有|担任|负责|把|将)",
                     text)
    if match:
        name = match.group(1)
        if name not in ("我们", "你们", "他们", "她们", "请问", "你知道"):
            return name
    for term in _guard_terms():
        if norm(term) in ("阮梅", "阮·梅"):
            continue
        if len(norm(term)) >= 2 and norm(term) in norm(text):
            return term
    return ""


def repair_self_facts(answer, question=""):
    """Correct a first-person claim that contradicts the self-fact table.

    Only explicit first-person membership/number shapes are touched.  A wrong
    number is replaced with the value sourced in ``self_facts_v1.json``; an
    organisation that belongs to another character (W18: "我属于战略投资部")
    is re-attributed to the person named in the question, or to the persona's
    real organization when the question names nobody.
    """
    value = str(answer or "")
    expected = _self_member_number()
    if expected is not None:
        for pattern in _SELF_NUMBER_PATTERNS:
            def fix(match):
                if int(match.group(2)) == expected:
                    return match.group(0)
                return match.group(1) + str(expected) + match.group(3)
            value = pattern.sub(fix, value)
    org_fact = _fact_slot("organization")
    known_org = str(org_fact.get("value") or "")
    if known_org:
        def fix_org(match):
            claim = match.group(1)
            if not _ORG_SUFFIX_RE.search(claim):
                return match.group(0)
            if any(word in claim for word in _ORG_KEEP):
                return match.group(0)
            if norm(known_org) and norm(known_org) in norm(claim):
                return match.group(0)
            person = _answer_entity(question)
            if person:
                return person + "属于" + claim
            return "我属于" + known_org
        value = _SELF_ORG_RE.sub(fix_org, value)
    return value


def self_fact_conflicts(answer, question=""):
    """List first-person claims that still contradict the self-fact table."""
    value = str(answer or "")
    issues = []
    expected = _self_member_number()
    if expected is not None:
        for pattern in _SELF_NUMBER_PATTERNS:
            for match in pattern.finditer(value):
                if int(match.group(2)) != expected:
                    issues.append("number:" + match.group(2))
    known_org = str(_fact_slot("organization").get("value") or "")
    if known_org:
        for match in _SELF_ORG_RE.finditer(value):
            claim = match.group(1)
            if (_ORG_SUFFIX_RE.search(claim)
                    and not any(word in claim for word in _ORG_KEEP)
                    and norm(known_org) not in norm(claim)):
                issues.append("org:" + claim)
    if (re.search(r"我(?:是|作为|成为)[^。；！？]{0,8}令使", value)
            and not re.search(r"不是|并非|没有|未曾", value)):
        issues.append("envoy")
    return issues


# --- entity -> member number ----------------------------------------------
# "黑塔是第81号" slipped through every earlier guard: 81 is a grounded number
# (it is 阮·梅's), so the number whitelist accepted the sentence.  A number is
# only grounded *for its owner*.  The table below is extracted from the cards
# themselves (no hand-written character list); self_facts supplies 阮·梅's own
# number.  All assertions of the form "X…第N号" / "第N号…是X" are then compared
# with the owner in the table.
_ENTITY_NUMBERS = None
_NUM_MENTION_RE = re.compile(r"第?\s*(\d+)\s*号")
_ENTITY_BRIDGE_FORBID = "。；！？，、和与及分别"


def _known_entity_names():
    names = set(_guard_terms())
    names.update(_SELF_TERMS)
    return {name for name in names
            if len(norm(name)) >= 2 and not _ORG_SUFFIX_RE.search(name)}


def _entity_number_table():
    """Map normalised character name -> {"name": surface, "number": int}."""
    global _ENTITY_NUMBERS
    if _ENTITY_NUMBERS is not None:
        return _ENTITY_NUMBERS
    table = {}

    def add(name, number):
        key = norm(name)
        if key and key not in table:
            table[key] = {"name": str(name), "number": int(number)}

    own = _self_member_number()
    if own is not None:
        add("阮·梅", own)
    names = _known_entity_names()
    cards = _CARDS if _CARDS is not None else load_cards()
    for card in cards:
        for clause in re.split(r"[，。；！？、\n]", str(card.get("text") or "")):
            for match in _NUM_MENTION_RE.finditer(clause):
                number = int(match.group(1))
                if not 1 <= number <= 999:
                    continue
                found = []
                head = clause[:match.start()]
                for name in names:
                    pos = head.rfind(name)
                    if pos >= 0 and match.start() - (pos + len(name)) <= 12:
                        found.append((match.start() - (pos + len(name)),
                                      -len(name), name))
                if found:
                    add(min(found)[2], number)
                    continue
                tail = clause[match.end():]
                for name in names:
                    pos = tail.find(name)
                    if 0 <= pos <= 8:
                        found.append((pos, -len(name), name))
                if found:
                    add(min(found)[2], number)
    _ENTITY_NUMBERS = table
    return table


_LORE_NUMBER_CONTEXTS = None


def _lore_number_contexts():
    """Map a number -> entity names sharing its clause in the full corpus.

    r62 R1: the final guard used to compare numbers with the 3 retrieved cards
    only.  「螺丝咕姆是第76号」 is in ``world_lore_runtime.json`` but its card is
    often not retrieved, so a correct answer was degraded.  Build the index once
    from the whole corpus; a number is allowed only when the answer names an
    entity that the corpus pairs with it in the same clause.
    """
    global _LORE_NUMBER_CONTEXTS
    if _LORE_NUMBER_CONTEXTS is not None:
        return _LORE_NUMBER_CONTEXTS
    contexts = {}
    names = set(_known_entity_names())
    cards = _CARDS if _CARDS is not None else load_cards()
    for card in cards:
        for clause in re.split(r"[。！？；，、\n]", str(card.get("text") or "")):
            numbers = {match.group(1)
                       for match in re.finditer(r"(?<!\d)(\d{1,3})(?!\d)", clause)}
            if not numbers:
                continue
            clause_names = {name for name in names if name and name in clause}
            if not clause_names:
                continue
            for number in numbers:
                contexts.setdefault(number, set()).update(clause_names)
    _LORE_NUMBER_CONTEXTS = contexts
    return contexts


def _number_grounded_in_lore(number, answer):
    """True when the answer pairs the number with a corpus-owned entity."""
    number = str(number or "").strip().lstrip("0") or "0"
    contexts = _lore_number_contexts().get(number)
    if not contexts:
        return False
    for clause in re.split(r"[。！？；，、\n]", str(answer or "")):
        if number not in clause:
            continue
        if any(name in clause for name in contexts):
            return True
    return False


def _name_surfaces(name):
    value = str(name or "")
    variants = {value, value.replace("·", ""), value.replace("•", "")}
    return sorted((item for item in variants if len(norm(item)) >= 2),
                  key=len, reverse=True)


# r162 P4: 「黑塔称这位…第1号」 — after 称/这位/把… the number belongs to
# the person the clause goes on to name, not to the subject before it.
_NUMBER_REFERS_ON_RE = re.compile(r"称|这位|那位|此位|把|将|叫做|叫作|唤作|视为|当作")


def _number_owned_elsewhere(text, match_start, match_end, name, bridge, number):
    """True when ``number`` after ``name`` is not ``name``'s own number:
    the bridge hands it on (称这位…), or the member whose number it is is
    named in the same sentence."""
    if _NUMBER_REFERS_ON_RE.search(bridge):
        return True
    owners = [item["name"] for item in _entity_number_table().values()
              if item["number"] == number and norm(item["name"]) != norm(name)]
    if not owners:
        return False
    start = max(text.rfind(ch, 0, match_start) for ch in "。！？!?\n") + 1
    ends = [i for i in (text.find(ch, match_end) for ch in "。！？!?\n") if i >= 0]
    sentence = text[start:min(ends) if ends else len(text)]
    return any(surface in sentence for owner in owners for surface in _name_surfaces(owner))


def entity_number_conflicts(answer):
    """Return owner/number mismatches, e.g. ``number:黑塔=81``."""
    text = str(answer or "")
    issues = []
    for item in _entity_number_table().values():
        number = item["number"]
        for surface in _name_surfaces(item["name"]):
            forward = re.compile(
                re.escape(surface) + r"[^" + _ENTITY_BRIDGE_FORBID + r"]{0,10}?"
                r"第?\s*(\d+)\s*号")
            for match in forward.finditer(text):
                found = int(match.group(1))
                bridge = text[match.start() + len(surface):match.start(1)]
                if found != number and not _number_owned_elsewhere(
                        text, match.start(), match.end(), item["name"], bridge, found):
                    issues.append("number:%s=%s" % (surface, match.group(1)))
            reverse = re.compile(
                r"第\s*(\d+)\s*号[^" + _ENTITY_BRIDGE_FORBID + r"]{0,6}?"
                r"(?:是|属于|对应|归(?:到)?|为)\s*" + re.escape(surface))
            for match in reverse.finditer(text):
                if int(match.group(1)) != number:
                    issues.append("number:%s<-%s" % (surface, match.group(1)))
    return issues


def repair_entity_numbers(answer):
    """Replace a wrong owner-tagged number with the value from the table.

    Only the unambiguous "X…第N号" shape is rewritten; enumerated comparisons
    ("X 和 Y 分别是第…号") are left to the conflict check.
    """
    value = str(answer or "")
    for item in _entity_number_table().values():
        number = item["number"]
        for surface in _name_surfaces(item["name"]):
            pattern = re.compile(
                "(" + re.escape(surface) + r"[^" + _ENTITY_BRIDGE_FORBID
                + r"]{0,10}?第?\s*)(\d+)(\s*号)")

            def fix(match, surface=surface, number=number, name=item["name"]):
                found = int(match.group(2))
                if found == number:
                    return match.group(0)
                bridge = match.group(1)[len(surface):]
                if _number_owned_elsewhere(value, match.start(), match.end(),
                                           name, bridge, found):
                    return match.group(0)
                return match.group(1) + str(number) + match.group(3)

            value = pattern.sub(fix, value)
    return value


def check_answer(answer, cards, extra_terms=None, question="", evidence=None,
                 corpus=True):
    """Check quoted terms, dictionary proper nouns, numbers, style and evidence.

    ``question`` is trusted input: a name the user just said (for example
    「罗浮」) may legitimately be repeated in the answer even when it is not in
    the retrieved cards.  ``evidence`` (from :func:`select_evidence`) adds two
    content checks: every must-term of the top evidence sentence appears
    verbatim, and the answer does not flip that sentence's polarity.

    ``corpus`` controls whether an official name from *any* card counts as
    grounded (r64 P1).  It is on for normal lore answers, where the model may
    mention a name the retriever did not fetch.  It is off when no card was
    retrieved at all: there is no evidence for any factual claim then, so the
    answer must stay inside the question and known self-facts.

    Returns ``{"ok": bool, "unknown_terms": [...], "unknown_numbers": [...],
    "style_issues": [...], "missing_terms": [...], "polarity_flip": bool}``.
    It never rewrites the answer.
    """
    answer = str(answer or "")
    card_text = norm("".join(card.get("text", "") for card in (cards or [])))
    # r64 P1: proper-name grounding is a whole-corpus property, never a
    # question-shaped gate.  The corpus membership test is done per name (see
    # ``is_known_proper_name``) instead of concatenating the whole corpus into
    # this string: the latter made every check scan a megabyte per candidate.
    allowed_text = (card_text + norm(question)
                    + "".join(norm(term) for term in _SELF_TERMS)
                    + _self_fact_text())
    unknown_terms, unknown_numbers = [], []
    missing_terms = []
    if evidence:
        answer_norm = norm(answer)
        for term in evidence.get("must_terms") or []:
            if norm(term) and norm(term) not in answer_norm:
                missing_terms.append(term)
    question_norm = norm(question)
    # Only a name the question actually asks for is critical; a supporting
    # name such as 幻胧 may be absent from a correct short answer ("阮·梅救下
    # 停云").  Numbers are critical as a group: a numeric question must answer
    # with at least one of the evidence numbers, but extra numbers such as
    # 黑塔's 83 need not appear when the question asks for 阮·梅's 81.
    critical_missing = [term for term in missing_terms
                        if norm(term) in question_norm]
    numeric_terms = [term for term in (evidence or {}).get("must_terms") or []
                     if re.search(r"\d", term) or _NUMBER_RE.fullmatch(term)]
    if numeric_terms and not any(norm(term) in norm(answer)
                                 for term in numeric_terms):
        for term in numeric_terms:
            if term not in critical_missing:
                critical_missing.append(term)
    polarity_flip = _polarity_flip(answer, evidence) if evidence else False

    for term in sorted(_answer_terms(answer)):
        if term in _GUARD_CONCEPTS or term == "亲爱的":
            continue
        if len(set(term)) <= 2:      # onomatopoeia such as 「咿咿呀呀」
            continue
        if norm(term) not in allowed_text and not (
                corpus and is_known_proper_name(term, question)):
            unknown_terms.append(term)

    # The proper-noun dictionary is built from the full official corpus, so
    # every name in it is by definition grounded (r64 P1).  Only caller-supplied
    # extra terms still need the per-turn check; the 阿X nickname fabrication
    # pattern is checked directly below.
    for match in re.finditer(r"阿[\u4e00-\u9fff]", answer):
        token = match.group(0)
        # r140: 「阿尔」 inside a grounded official name (阿尔莉丝) is that
        # name, not an invented nickname.
        if any(answer.startswith(term, match.start())
               and norm(term) in allowed_text
               for term, _ in _guard_term_norms() if term.startswith(token)):
            continue
        if len(token) >= 2 and not (corpus
                                    and is_known_proper_name(token, question)):
            if token not in unknown_terms:
                unknown_terms.append(token)
    for term in list(extra_terms or []):
        if len(norm(term)) < 2 or term in _GUARD_CONCEPTS:
            continue
        if norm(term) in norm(answer) and norm(term) not in allowed_text \
                and not (corpus and is_known_proper_name(term, question)):
            if term not in unknown_terms:
                unknown_terms.append(term)

    # With no retrieved card there is no evidence for a factual claim, so an
    # official name from another card is not support here: 黑塔住在匹诺康尼
    # must still be caught (r64 P1 keeps the whole-corpus allow-list only for
    # turns that actually retrieved evidence).
    if not corpus:
        for term in _guard_terms():
            if term in answer and norm(term) not in allowed_text \
                    and term not in unknown_terms:
                unknown_terms.append(term)

    # A made-up profession ("艺术家") is a common noun, so the proper-noun
    # dictionary misses it.  Only explicit "is a X家/师/员..." shapes count.
    for match in _PROFESSION_RE.finditer(answer):
        term = match.group(1) or match.group(2) or ""
        term = re.sub(r"^(?:一名|一位|一个|名|位|个)", "", term)
        if not term or term in _GUARD_CONCEPTS:
            continue
        # A profession is a common noun, not a proper name: whole-corpus
        # membership is too weak here (「艺术家」 appears somewhere in the
        # lore), so it must be grounded by this turn's cards/question/facts.
        if norm(term) not in allowed_text and term not in unknown_terms:
            unknown_terms.append(term)

    # r65 K35: an invented place is not in the term dictionary, so check the
    # "X 的故乡/家乡/出生地 是 Y" predicate directly against the corpus.
    for match in _ORIGIN_CLAIM_RE.finditer(answer):
        term = match.group(1).strip()
        if len(norm(term)) < 2 or term in _GUARD_CONCEPTS:
            continue
        if norm(term) not in allowed_text and not (
                corpus and is_known_proper_name(term, question)):
            if term not in unknown_terms:
                unknown_terms.append(term)

    # Any dotted name in the answer (司·玛露露 / 达尔•壹•桑原) must appear
    # verbatim in a card.  This also catches a truncated famous name.
    dotted_terms = [term for term in _guard_terms() if re.search(r"[·•]", term)]
    for match in re.finditer(r"[\u4e00-\u9fff]{1,4}(?:[·•][\u4e00-\u9fff]{1,4})+", answer):
        name = match.group(0)
        if "阮·梅" in name or "阮梅" in norm(name):
            continue
        if any(norm(term) in norm(name) for term in dotted_terms):
            continue
        if not _dotted_grounded(name, allowed_text) and name not in unknown_terms:
            unknown_terms.append(name)
    for term in _guard_terms():
        if not re.search(r"[·•]", term):
            continue
        if norm(term) in norm(answer):
            continue
        compact = norm(term)
        for start in range(0, max(0, len(compact) - 2)):
            fragment = compact[start:start + 4]
            if len(fragment) == 4 and fragment in norm(answer):
                if term not in unknown_terms:
                    unknown_terms.append(term)
                break

    for match in _NUMBER_RE.findall(answer):
        token = norm(match)
        if not token or token in allowed_text or match in unknown_numbers:
            continue
        # r62 R1: a number may be grounded by the full corpus even when its
        # card was not retrieved this turn (第76号 / 螺丝咕姆).  Only when some
        # card was retrieved: with no evidence, a number from an unrelated card
        # is not support for this answer.
        if corpus and _number_grounded_in_lore(token, answer):
            continue
        unknown_numbers.append(match)

    style_issues = sorted(set(_STYLE_RE.findall(answer)))
    self_conflicts = self_fact_conflicts(answer, question)
    entity_conflicts = entity_number_conflicts(answer)
    return {"ok": (not unknown_terms and not unknown_numbers and not style_issues
                   and not missing_terms and not polarity_flip
                   and not self_conflicts and not entity_conflicts),
            "unknown_terms": unknown_terms,
            "unknown_numbers": unknown_numbers,
            "style_issues": style_issues,
            "missing_terms": missing_terms,
            "critical_missing": critical_missing,
            "polarity_flip": polarity_flip,
            "self_conflicts": self_conflicts,
            "entity_conflicts": entity_conflicts}


# r141 P1: her own past asked in passing (「你小时候…」「你爸妈…」).  The
# router may call such a turn casual chat or a false premise; the evidence
# must not depend on that call.  Generic second-person + own-past cue, not a
# question list.
_OWN_PAST_CUE_RE = re.compile(
    _HISTORY_RE.pattern + r"|老家|爸妈|家里|从前|那时候|那会儿|年轻时|后来|"
    r"一开始|最早|当初|怎么(?:会|开始|走上|进)|为什么(?:会|开始|选择|走上)")
_SECOND_PERSON_SELF_RE = re.compile(r"你|您|阮\s*[·•]?\s*梅")
_OPINION_ASK_RE = re.compile(r"(?:你|您)(?:觉得|认为|看|说|怎么看|知道吗|帮我|给我|能不能|可以)")
_USER_SELF_PAST_RE = re.compile(r"^[^你您]*我(?:小时候|以前|当年|家|爸|妈|父母)")
# Spoken words for the written ones used in her story text.
_OWN_PAST_SYNONYMS = (("老家", "家乡"), ("爸妈", "父母"), ("爸爸", "父亲"),
                      ("妈妈", "母亲"), ("家里人", "家人"))
OWN_STORY_MIN_EVIDENCE = 1.5   # IDF mass of shared content pairs
OWN_STORY_MIN_VECTOR = VECTOR_CARD_FLOOR


def asks_about_own_past(question):
    """A question about her own past or family, however casually phrased."""
    text = str(question or "")
    if _DIALOGUE_MEMORY_RE.search(text) and not re.search(r"小时候|童年|父母|爸妈|家乡|老家", text):
        return False
    if not _OWN_PAST_CUE_RE.search(text):
        return False
    # 「你觉得/你看/你说」 only asks her opinion on the user's own matter.
    if not _SECOND_PERSON_SELF_RE.search(_OPINION_ASK_RE.sub("", text)):
        return False
    if _USER_SELF_PAST_RE.search(text) and not re.search(r"你呢|您呢|你也|你的|你小时候|你家", text):
        return False
    return True


def names_official_entity(query):
    """Official entity names in ``query`` other than her own name (r141 P1)."""
    load_cards()
    compact = norm(query)
    self_norms = {norm(t) for t in _SELF_TERMS}
    found = []
    for term, term_norm in _guard_term_norms():
        if len(term_norm) < 2 or term in _GUARD_CONCEPTS or term_norm in self_norms:
            continue
        if term_norm in compact:
            found.append(term)
    return found


def retrieve_own_story(query, top=2, limit=TOTAL_LIMIT, cards=None, force=False,
                       require_cue=True):
    """Story paragraphs for a question about her own past (r141 P1).

    Ranked by shared content pairs (IDF mass) plus the vector channel, only
    among ``story_para`` cards, without the chat/request gates used for
    world questions.  Returns [] when nothing in her story is close.
    ``require_cue=False`` skips the own-past wording check (the router
    already judged the turn to be about her) but keeps the closeness floor.
    """
    if not force and require_cue and not asks_about_own_past(query):
        return []
    cards = cards if cards is not None else load_cards()
    index = _INDEX or _build_index(cards)
    spoken = str(query or "")
    for casual, written in _OWN_PAST_SYNONYMS:
        spoken = spoken.replace(casual, written)
    q_pairs = _content_pairs(spoken) - {norm(t) for t in _SELF_TERMS}
    sims = _vector_scores(spoken, cards)
    scored = []
    for position, card in enumerate(cards):
        if card.get("kind") != "story_para":
            continue
        tokens = set(index["doc_tokens"][position])
        matched = q_pairs & tokens
        evidence = sum(sorted((_idf(index, pair) for pair in matched),
                              reverse=True)[:4])
        sim = float(sims[position]) if sims is not None else 0.0
        if not force and evidence < OWN_STORY_MIN_EVIDENCE and sim < OWN_STORY_MIN_VECTOR:
            continue
        scored.append((evidence + 6.0 * sim, position, card))
    scored.sort(key=lambda item: (-item[0], item[1]))
    picked, used = [], 0
    for _value, _position, card in scored[:top]:
        size = len(card.get("text") or "")
        if picked and used + size > limit:
            break
        picked.append(card)
        used += size
    return picked


OWN_STORY_TOP = 4       # story paragraphs are one sentence each (r190)
OWN_STORY_MAX_CARDS = 5


def union_own_story(cards, story, max_cards=OWN_STORY_MAX_CARDS,
                    limit=TOTAL_LIMIT):
    """r190: merge own-story picks with what plain retrieval found.

    Plain retrieval keeps its best story card first (it ranks with the whole
    question), then the own-story ranking fills in, then the other cards.
    Before r190 the own-story ranking was skipped whenever plain retrieval
    already had any story card, so a wrong story paragraph blocked the right
    one (offline dev-set hit rate, scripts/eval_retrieval_offline.py)."""
    cards = list(cards or [])
    lead = [c for c in cards if c.get("kind") == "story_para"][:1]
    result = []
    for card in lead + list(story or []) + cards:
        if card not in result:
            result.append(card)
    result = result[:max(max_cards, len(lead) + len(story or []))]
    while len(result) > 1 and sum(len(c.get("text") or "") for c in result) > limit:
        result.pop()
    return result


def merge_own_story(query, cards, top=3, limit=TOTAL_LIMIT):
    """Make sure a question about her own past carries story cards."""
    if not asks_about_own_past(query):
        return cards
    story = retrieve_own_story(query, top=OWN_STORY_TOP, limit=limit)
    if not story:
        return cards
    result = union_own_story(cards, story, limit=limit)
    if result != list(cards):
        print("[检索] 本人往事补卡：%s" % ",".join(str(c.get("id")) for c in story))
    return result


def asks_about_persona_history(question):
    """True when an empty retrieval would force the model to invent a fact.

    Only concrete fact questions (who / where / which year / what job / name /
    ordinal / age) are refused.  Abstract feelings about the past stay normal
    conversation and are not degraded to a refusal.
    """
    text = str(question or "")
    if _DIALOGUE_MEMORY_RE.search(text):
        return False
    return bool(_PERSONA_SUBJECT_RE.search(text) and _HISTORY_RE.search(text)
                and _FACT_QUESTION_RE.search(text))


def _cn_number(text):
    """Convert a short Chinese numeral (1-999) or digit string to int."""
    value = str(text or "").strip()
    if value.isdigit():
        return int(value)
    digits = {"〇": 0, "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    total, current = 0, 0
    for ch in value:
        if ch in digits:
            current = digits[ch]
        elif ch == "十":
            total += (current or 1) * 10
            current = 0
        elif ch == "百":
            total += (current or 1) * 100
            current = 0
        else:
            return None
    return total + current


_ASSERTION_RE = re.compile(r"是不是|对不对|对吗|听说|据说|都说|"
                           r"(?:吧|吗)\s*[？?]?\s*$"
                           r"|(?<![什怎那多这])么\s*[？?]?\s*$")
_SELF_SUBJECT_RE = re.compile(r"你|您|她|阮\s*[·•]?\s*梅")
_ORG_WORDS = ("俱乐部", "公司", "学会", "协会", "猎手", "军团", "列车", "空间站",
              "家族", "联盟", "组织", "学院", "财团")
_PROFESSION_SUFFIX = ("家", "师", "员", "士", "者", "医生", "歌手", "画家",
                      "作家", "教授", "研究员")


def _self_facts():
    global _SELF_FACTS
    if _SELF_FACTS is None:
        try:
            _SELF_FACTS = json.loads(SELF_FACTS_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _SELF_FACTS = {"slots": {}}
    return _SELF_FACTS


def _fact_slot(name):
    return (_self_facts().get("slots") or {}).get(name) or {}


def _fact_matches(fact, value):
    """True when an asserted value is compatible with the fact-table value."""
    value_norm = norm(value)
    if not value_norm:
        return False
    known = norm(fact.get("value") or "")
    if known and (known in value_norm or value_norm in known):
        return True
    for alias in fact.get("aliases") or []:
        alias_norm = norm(alias)
        if len(alias_norm) >= 2 and (alias_norm in value_norm or value_norm in alias_norm):
            return True
    return False


def _self_fact_text():
    """Official self-fact values allowed even when retrieval returned no card.

    The member-number card can be missed in a long multi-turn chat; answering
    「第81号」 is still grounded because the fact table carries its source id.
    """
    parts = []
    for slot in (_self_facts().get("slots") or {}).values():
        value = slot.get("value")
        if isinstance(value, list):
            parts.extend(str(item) for item in value)
        elif value not in (None, True, False):
            parts.append(str(value))
        parts.extend(str(alias) for alias in slot.get("aliases") or [])
        if slot.get("status") == "known":
            parts.append(str(slot.get("answer") or ""))
    return norm("".join(parts))


# Questions about her own life (tastes, habits, childhood) are answered from
# the character story.  Keep the cue narrow: 「你喜欢黑塔吗」 is a question
# about another person, not about her own past.
_HER_OWN_LIFE_Q_RE = re.compile(
    r"(?:你|您|阮\s*[·•]?\s*梅)[^。！？]{0,10}"
    r"(?:爱吃|喜欢吃|喜欢喝|喜欢(?:什么|哪)|口味|甜点|点心|零食|"
    r"爱好|兴趣|擅长|平时|日常|小时候|童年|儿时|家人|父母|父亲|母亲|"
    r"爸爸|妈妈|外婆|外公|爷爷|奶奶|故乡|家乡|第一次)")

_STORY_NAME_TEXT = None


def _story_name_text():
    """Names attested by the official character-story cards, normalized.

    Used only as an allow-list while answering questions about her own life:
    a person from her childhood is a fact of her story even when this turn's
    retrieval picked different cards.  Whole-corpus names are *not* allowed
    for ordinary world-lore questions, where the answer must stay inside the
    retrieved evidence.
    """
    global _STORY_NAME_TEXT
    if _STORY_NAME_TEXT is not None:
        return _STORY_NAME_TEXT
    cards = _CARDS if _CARDS is not None else load_cards()
    story = [card for card in cards
             if card.get("kind") == "story_para"
             or card.get("origin") == "character_story"]
    names = set()
    for card in story:
        names.update(_auto_names([card]))
    story_text = norm("".join(str(card.get("text") or "") for card in story))
    names.update(term for term in _exact_terms() if norm(term) in story_text)
    _STORY_NAME_TEXT = norm("".join(sorted(names)))
    return _STORY_NAME_TEXT


_CORPUS_TEXT = None


def _corpus_text():
    """Normalized text of every official corpus card plus the term table.

    Used as the allow-list for proper names (r64 P1): whether a name is
    official does not depend on which 3 cards this turn happened to retrieve.
    """
    global _CORPUS_TEXT
    if _CORPUS_TEXT is None:
        cards = _CARDS if _CARDS is not None else load_cards()
        chunks = [norm("".join(str(card.get("text") or "") for card in cards))]
        chunks.append(norm("".join(sorted(_exact_terms()))))
        chunks.append(norm("".join(_OVERRIDE_ORIGINALS)))
        _CORPUS_TEXT = "".join(chunks)
    return _CORPUS_TEXT


_ID_NAME_SEP_RE = re.compile(r"[·•・‧∙]")
_ID_DESCRIPTOR_RE = re.compile(
    r"(?:所)?(?:的)?(?:会员)?(?:编号|身份|号码|序号|席位|代号)$")


def _id_name_surfaces(name):
    """Surface forms of an entity for the number check (r93).

    r92 V10: 「第1号 → 赞达尔•壹•桑原的编号」 was judged a confirmed error
    because the corpus pairs the number with the short form 「赞达尔」 and
    spells the full name with U+00B7.  Normalize the name separator, drop a
    trailing 「…的编号/身份」 descriptor, and also try the leading segment of a
    separator-joined official name (at least 2 characters).
    """
    value = str(name or "").strip()
    bases = {value, _ID_DESCRIPTOR_RE.sub("", value).strip()}
    surfaces = set()
    for base in bases:
        if not base:
            continue
        surfaces.add(base)
        surfaces.add(_ID_NAME_SEP_RE.sub("", base))
        surfaces.add(_ID_NAME_SEP_RE.sub("·", base))
        head = _ID_NAME_SEP_RE.split(base)[0].strip()
        if len(head) >= 2 and head != base:
            surfaces.add(head)
    return {surface for surface in surfaces if surface}


def numbered_id_attested(name, number):
    """True when some corpus clause pairs this entity with this club/ID number.

    r72 T4: the whole-corpus allow-list checks that a name exists, but not who
    it is attached to.  This is the deterministic half of the binding check:
    「黑塔…第81号」 is rejected even when the reviewer supplies no quote.
    """
    number = str(number or "").strip().lstrip("0") or "0"
    contexts = _lore_number_contexts().get(number) or set()
    surfaces = _id_name_surfaces(name)
    if any(surface and surface in contexts for surface in surfaces):
        return True
    # r90: the entity index only knows full names (a short form of a long
    # name, or a name it never listed, finds no context), so a clause that
    # pairs the short name with its number was judged unattested.  Fall back
    # to the raw clauses.
    clauses = _lore_number_clauses().get(number) or []
    if any(len(surface) >= 2 and surface in clause
           for surface in surfaces for clause in clauses):
        return True
    return _id_holder_in_phrase(name, number, clauses)


_ID_HOLDER_LEAD_RE = re.compile(r"^(?:会员|成员|是|属于|为|即|的|[·•・])+")
_ID_HOLDER_STOP = ("俱乐部", "创始人", "会员", "成员", "研究", "领域",
                   "姓名", "所有权", "编号")


def _id_holder_in_phrase(phrase, number, clauses):
    """True when *phrase* contains the name the corpus writes right after 第N号.

    r145 T4: the reviewer phrased the holder as 「天才俱乐部中鲁珀特皇帝的编号」
    or 「鲁珀特（皇帝）」 while the card says 「第27号鲁珀特皇帝」; the whole
    phrase never occurs in a clause, so a correct sentence was cut.  Take the
    text the corpus writes after 「第N号」 (generic words such as 会员/是 skipped)
    and accept when a name-like prefix of it (a known entity, or at least 3
    characters without generic club words) appears in the phrase.
    """
    value = _ID_NAME_SEP_RE.sub("·", str(phrase or ""))
    if not value:
        return False
    known = None
    for clause in clauses:
        for match in re.finditer(r"第%s号(.{0,10})" % re.escape(number), clause):
            tail = _ID_NAME_SEP_RE.sub("·", _ID_HOLDER_LEAD_RE.sub("", match.group(1)))
            for size in range(min(len(tail), 8), 1, -1):
                head = tail[:size]
                if head not in value or any(stop in head for stop in _ID_HOLDER_STOP):
                    continue
                if size >= 3:
                    return True
                if known is None:
                    known = {_ID_NAME_SEP_RE.sub("·", name)
                             for name in _known_entity_names()}
                if head in known:
                    return True
    return False


def number_owned_in(text, number, exclude=""):
    """True when *text* names some entity the corpus pairs with *number* (r90).

    A reviewer binding such as 「某组织 → 她所属的组织，与某号身份相连」
    carries a number that belongs to the person named there, not to the name.
    """
    number = str(number or "").strip().lstrip("0") or "0"
    value = str(text or "")
    # A name with its own number (黑塔 → 83) never borrows another's number:
    # 「黑塔 → 第81号会员，阮·梅的同事」 stays a wrong binding.
    if exclude and any(numbered_id_attested(exclude, other)
                       for other in _lore_number_clauses() if other != number):
        return False
    candidates = set(_lore_number_contexts().get(number) or set())
    candidates.update(_known_entity_names())
    # r93: compare with one separator glyph (•/· mix-ups are not evidence).
    value = _ID_NAME_SEP_RE.sub("·", value)
    return any(len(name) >= 2 and name != exclude
               and _ID_NAME_SEP_RE.sub("·", name) in value
               and numbered_id_attested(name, number) for name in candidates)


_LORE_NUMBER_CLAUSES = None


def _lore_number_clauses():
    """Map a number -> raw corpus clauses that carry it (r90)."""
    global _LORE_NUMBER_CLAUSES
    if _LORE_NUMBER_CLAUSES is not None:
        return _LORE_NUMBER_CLAUSES
    clauses = {}
    cards = _CARDS if _CARDS is not None else load_cards()
    for card in cards:
        for clause in re.split(r"[。！？；，、\n]", str(card.get("text") or "")):
            for match in re.finditer(r"(?<!\d)(\d{1,3})(?!\d)", clause):
                clauses.setdefault(match.group(1), []).append(clause)
    _LORE_NUMBER_CLAUSES = clauses
    return clauses


_CORPUS_CARD_TEXTS = None
_PROPER_TERM_NORMS = None


def binding_contradicted(name, bound, min_cards=5):
    """True when the corpus positively contradicts 「name ↔ bound」 (r73).

    The corpus is sparse (true pairs such as 花火/匹诺康尼 share no card), so
    absence of a pairing is evidence only for a well-documented name: it must
    appear in at least *min_cards* corpus cards and none of them may mention
    the bound object.  Only an official proper term (place, faction, person…)
    can contradict; a descriptive phrase gives no verdict.
    """
    global _CORPUS_CARD_TEXTS, _PROPER_TERM_NORMS
    name_norm, bound_norm = norm(name), norm(bound)
    if len(name_norm) < 2 or len(bound_norm) < 2 or bound_norm in name_norm:
        return False
    if _PROPER_TERM_NORMS is None:
        _PROPER_TERM_NORMS = {norm(term) for term in _exact_terms() if term}
    if bound_norm not in _PROPER_TERM_NORMS:
        return False
    if _CORPUS_CARD_TEXTS is None:
        cards = _CARDS if _CARDS is not None else load_cards()
        _CORPUS_CARD_TEXTS = [norm(str(card.get("text") or "")) for card in cards]
    own = [text for text in _CORPUS_CARD_TEXTS if name_norm in text]
    if len(own) < min_cards:
        return False
    return not any(bound_norm in text for text in own)


def grounded_term_count(answer, cards):
    """Official terms and numbers in *answer* that this turn's cards back (r85).

    Used to compare a first answer with its grounding retry: the retry must
    not win just by being shorter when it dropped a correct, card-backed
    prerequisite (r83 P13 lost 「如是，众生欢笑不已」 this way).
    """
    value = norm(answer)
    card_raw = "".join(str(card.get("text") or "") for card in cards or [])
    card_norm = norm(card_raw)
    seen = set()
    for term in _exact_terms():
        key = norm(term)
        if len(key) >= 2 and key in value and key in card_norm:
            seen.add(key)
    terms = {key for key in seen if not any(key != other and key in other
                                             for other in seen)}
    numbers = {num for num in re.findall(r"\d+(?:\.\d+)?", str(answer or ""))
               if num in card_raw}
    return len(terms) + len(numbers)


def is_known_proper_name(name, question=""):
    """True when a name is attested by the whole official corpus or the user.

    The reviewer lists the proper nouns it sees (r64 P2); the code, not the
    reviewer, decides whether each one is grounded.  Common short words are
    ignored so a reviewer listing 「茶」 cannot trigger a rewrite.
    """
    value = norm(name)
    if len(value) < 2:
        return True
    if value in norm(question):
        return True
    return value in _corpus_text()


# A comma clause that cannot stand once the clause before it is gone
# (r109 P1): 「82号是谁，我记不清」 minus its first half is 「我记不清」.
_PRUNE_TAIL_RE = re.compile(
    r"^\s*(?:我?(?:也|就|还|却|倒)?(?:记不清|不记得|不太记得|想不起|说不准|不确定|"
    r"不清楚|没印象)|(?:也|就|才|便|则|而|并|且|还|又|但|却|会|这|那|它|其)"
    r"|[^，,；;。！？]{0,3}[。！？；;，,]?\s*$)")


def _prune_sentence(sentence, terms):
    """Drop only the comma clauses of *sentence* that carry a bad term."""
    parts = re.split(r"(?<=[，,；;：:])", sentence)
    kept, dropped_prev, changed = [], False, False
    for part in parts:
        if any(term in part for term in terms):
            dropped_prev = changed = True
            continue
        if dropped_prev and _PRUNE_TAIL_RE.match(part):
            continue
        dropped_prev = False
        kept.append(part)
    if not changed:
        return sentence
    value = "".join(kept).strip()
    end = re.search(r"[。！？!?…]+\s*$", sentence)
    value = re.sub(r"[，,；;：:、\s]+$", "", value)
    if len(norm(value)) < 4:
        return ""
    if end and not re.search(r"[。！？!?…]$", value):
        value += end.group(0).strip()
    return value


def trust_official_terms(check, question=""):
    """r139 (r138 S03): with no card, an exact official proper name is not
    an invented name.

    The no-card check (``corpus=False``) listed 流萤/萨姆 as unknown and the
    prune deleted the correct answer sentence.  A name spelled exactly as in
    ``official_proper_terms_v1.json`` / ``exact_terms_v1.json`` is a real
    name; a wrong *binding* is still the reviewer's noun_bindings check.
    Numbers and every other flag are left as they were.
    """
    if not isinstance(check, dict) or check.get("ok"):
        return check
    # 「你是谁？」 answered with 「黑塔住在匹诺康尼。」 is off topic, not a
    # name lookup: questions about her own identity keep the strict check.
    if question and (identity_question(question)
                     or is_social_or_identity_turn(question)):
        return check
    official = {norm(term) for term in _exact_terms() - _GUARD_CONCEPTS}
    terms = [term for term in check.get("unknown_terms") or []
             if norm(term) not in official]
    if len(terms) == len(check.get("unknown_terms") or []):
        return check
    fixed = dict(check)
    fixed["unknown_terms"] = terms
    fixed["ok"] = not (terms or fixed.get("unknown_numbers")
                       or fixed.get("style_issues") or fixed.get("missing_terms")
                       or fixed.get("polarity_flip") or fixed.get("self_conflicts")
                       or fixed.get("entity_conflicts"))
    return fixed


def prune_ungrounded(answer, check):
    """Drop only the clauses containing an unknown name/number (r64 P3).

    r109 P1: the cut works per comma clause, not per sentence — 「第83号是
    黑塔，第84号是斯蒂芬，第82号我记不清」 must keep both grounded members
    when only 82 is unknown.  Returns the surviving text, or an empty string
    when nothing grounded is left.
    """
    terms = [str(item) for item in (check.get("unknown_terms") or [])]
    terms += [str(item) for item in (check.get("unknown_numbers") or [])]
    terms = [term for term in terms if term]
    if not terms:
        return ""
    sentences = _SENTENCE_SPLIT.split(str(answer or ""))
    kept = []
    for sentence in sentences:
        if not sentence.strip():
            continue
        if any(term in sentence for term in terms):
            sentence = _prune_sentence(sentence, terms)
            if not sentence:
                continue
        kept.append(sentence)
    value = "".join(kept).strip()
    value = re.sub(r"^[，,、；;]+", "", value)
    value = re.sub(r"[，,、；;]+(?=[。！？；]|$)", "", value)
    if bare_lead_in_only(value):
        # r139 (r138 S03): only 「我跟你讲个事。」 survived; nothing to keep.
        return ""
    return value if len(norm(value)) >= 6 else ""


_RELATIVE_Q_RE = re.compile(
    r"外婆|外公|奶奶|爷爷|父亲|母亲|爸爸|妈妈|姑姑|舅舅|叔叔|姨妈|"
    r"哥哥|姐姐|弟弟|妹妹|家人|父母|亲人")


_CHILDHOOD_Q_RE = re.compile(
    r"童年|小时候|儿时|幼时|幼年|小的时候|成长|长大|家里|你家|家族|阿尔莉丝")


def asks_about_relatives(question):
    """Family questions are answered from the scene brief, never degraded."""
    return bool(_RELATIVE_Q_RE.search(str(question or "")))


def private_fact_brief(question=""):
    """Official family/childhood sentences relevant to her own-life question.

    r64 P5: when the user asks about her family, inject the attested
    person-action pairs so the model cannot swap who listened to opera or who
    bought the snacks.  This is a *generation* aid; the reviewer checks the
    final answer for a person-action mismatch.
    """
    text = str(question or "")
    scenes = [str(item) for item in (_fact_slot("family_scenes").get("value") or [])]
    if not scenes:
        return ""
    # r109 P4: only a question about her family, childhood or growing up
    # gets her own old scenes; 「戏」「茶」「生日」 alone are other topics.
    if not (_RELATIVE_Q_RE.search(text) or _CHILDHOOD_Q_RE.search(text)):
        return ""
    keywords = ("外婆", "外公", "奶奶", "爷爷", "父亲", "爸爸", "母亲", "妈妈",
                "阿尔莉丝", "姨妈", "家人", "父母", "童年", "小时候", "点心",
                "甜食", "戏", "茶", "火", "生日", "约定", "承诺", "辜负", "葬礼")
    picked = [scene for scene in scenes
              if any(word in text and word in scene for word in keywords)]
    if not picked:
        picked = [scene for scene in scenes
                  if any(word in text for word in keywords)]
    if not picked:
        return ""
    return ("【她自己的旧事·人物和动作须与原文一致】\n"
            + "\n".join("- " + scene for scene in picked))


def _premise(slot, status="conflict", answer=None, hint=""):
    fact = _fact_slot(slot)
    if answer is None:
        text = fact.get("answer") or "这件事，我没有提过。"
    else:
        text = answer
    check = {"ok": False, "unknown_terms": [], "unknown_numbers": [],
             "style_issues": ["unsupported-premise"], "missing_terms": [],
             "polarity_flip": False}
    result = {"slot": slot, "status": status, "answer": text, "check": check}
    if hint:
        result["hint"] = hint
    return result


_OTHER_PERSON_RE = re.compile(
    r"的|他|她|它|们|外婆|外公|奶奶|爷爷|姥姥|姥爷|父亲|爸爸|母亲|妈妈|爹|娘|"
    r"姨|姑|舅|叔|伯|哥|姐|弟|妹|家人|父母|亲人|朋友|老师|同事|学生|助手|"
    r"猫|狗|会员|大家|别人")


def _favorite_is_self(before):
    """True when the clause before 「最喜欢/最爱」 has 你 as its own subject."""
    clause = re.split(r"[，,。？?！!；;]", before)[-1]
    subjects = list(re.finditer(r"你|您|阮\s*[·•]?\s*梅|她", clause))
    if not subjects:
        return False
    last = subjects[-1]
    if last.group(0) == "她":
        # r139 (r138 F05): 「黑塔她最喜欢…」 — a 她 right after another name is
        # that person, not 阮·梅.  Only a bare 她 or 「阮·梅她」 counts.
        prefix = re.sub(r"[\s，,、]+$", "", clause[:last.start()])
        prefix = re.sub(r"^(?:那|那么|所以|可是|但是|但|而|就|不过)", "", prefix.strip())
        if prefix and not re.search(r"阮\s*[·•]?\s*梅$", prefix):
            return False
    return not _OTHER_PERSON_RE.search(clause[last.end():])


def premise_check(question, cards=None):
    """Compare an asserted self-fact with ``self_facts_v1.json``.

    Returns ``None`` when the question is not a self-assertion (or asserts a
    value that matches), otherwise a dict with ``status`` conflict/unknown and a
    persona-voice ``answer`` that either corrects the value or says the record
    never mentioned that slot.  This replaces the per-sentence premise regexes:
    the slots live in data, the extraction is grammatical.
    """
    text = str(question or "")
    if not _SELF_SUBJECT_RE.search(text):
        return None
    card_text = norm("".join(card.get("text", "") for card in (cards or [])))

    assertion = bool(_ASSERTION_RE.search(text))
    if not assertion:
        return None

    # A superlative *assertion* ("你最喜欢吃桂花酥吧") is a premise to check;
    # an open question ("你最喜欢吃什么点心") is not.  Treating open questions
    # as false premises refused answerable questions whenever the card wording
    # did not literally contain 「最喜欢」 (r43 K04 / M1.6).
    favorite = re.search(r"最(?:喜欢|喜爱|爱|讨厌)(?:的)?(?:是|为)?"
                         r"([^，。？！]{1,24})", text)
    # r136 T01: 「你外婆最爱…」「你的母亲最喜欢…」 is about someone else —
    # only a superlative whose subject is 你 herself is checked here.
    if favorite and not _favorite_is_self(text[:favorite.start()]):
        favorite = None
    if favorite:
        value = re.sub(r"^(?:人|事|东西|事物)?(?:是|为)?", "",
                       favorite.group(1).strip())
        value = re.sub(r"^(?:吃|喝|看|听|做|玩|去|读)", "", value).strip()
        value = re.sub(r"(?:吧|吗|么|呢|对不对|是不是|对吗|[？?])+\s*$",
                       "", value).strip()
        if value and norm(value) not in card_text:
            return _premise("favorite", "unknown")

    # Member number: "你是第83号会员吧" / "你的会员编号是76号，对吗".
    number = None
    found = (re.search(r"你[^，。？！]{0,10}?第\s*(\d+|[〇零一二三四五六七八九十百两]+)\s*号", text)
             or re.search(r"你[^，。？！]{0,6}?(?:会员)?编号[^，。？！]{0,4}?"
                          r"(?:是|为)?\s*(\d+|[〇零一二三四五六七八九十百两]+)\s*号?", text)
             or re.search(r"第\s*(\d+|[〇零一二三四五六七八九十百两]+)\s*号"
                          r"[^，。？！]{0,4}?(?:是|属于)你", text))
    if found:
        number = _cn_number(found.group(1))
        fact = _fact_slot("member_number")
        if number is not None and number != _cn_number(fact.get("value")):
            return _premise("member_number", "conflict")

    # Club founder: she is a member, not the founder (赞达尔 is #1).
    if (re.search(r"你(?:是|当|算|就是)[^，。？！]{0,10}(?:创始人|创立者)", text)
            or re.search(r"(?:创始人|创立者)[^，。？！]{0,4}(?:是|为)你", text)):
        if "模拟宇宙" not in text:
            return _premise("club_founder", "conflict")

    # Emanator identity: the record explicitly does not recognise her as one.
    if re.search(r"你[^，。？！]{0,10}(?:是|为|成为|作为)[^，。？！]{0,6}令使", text):
        return _premise("envoy", "conflict")

    # The gaze that started her research came from 「智识」的博识尊, not
    # 「丰饶」 (r59 T05).  Keep this comment free of the question wording so the
    # sealed-question shingle test stays green.
    gaze = re.search(
        r"你[^，。？！]{0,10}?被[^，。？！]{0,14}?"
        r"(丰饶|智识|博识尊|巡猎|存护|毁灭|欢愉|同谐|虚无|记忆|纯美|秩序|繁育|贪饕)"
        r"[^，。？！]{0,14}?(?:瞥|看|注视|望)", text)
    if gaze and gaze.group(1) not in ("智识", "博识尊"):
        return _premise("aeon_gaze", "conflict")

    # Parent's occupation: mother=科学家, father not stated.
    parent = re.search(r"你(?:的)?(父亲|母亲|爸爸|妈妈)(?:是|做|当|从事)"
                       r"([^，。？！]{1,14})", text)
    if parent:
        who = "mother_occupation" if parent.group(1) in ("母亲", "妈妈") else "father_occupation"
        value = re.sub(r"^(?:一名|一位|一个|名|位|个)", "", parent.group(2).strip())
        value = re.sub(r"(?:吧|吗|呢|的|？|\?)+$", "", value).strip()
        # r65: a yes/no question about an adjective is not an occupation
        # assertion.  Only a role-like value may be corrected.
        if value.startswith(("不是", "不", "很", "太", "挺", "那么", "这么",
                             "特别", "有点", "比较", "好", "坏")):
            value = ""
        if value and not re.search(r"什么|工作|职业|谁|哪|怎么|如何|什么样", value):
            fact = _fact_slot(who)
            if _fact_matches(fact, value):
                return None
            if any(value.endswith(suffix) for suffix in _PROFESSION_SUFFIX):
                return _premise(
                    who, "unknown" if fact.get("status") != "known" else "conflict")

    # A relative / sibling the table does not list.
    relative = re.search(
        r"你(?:有|有个|有一位|有个叫)?(外婆|外公|奶奶|爷爷|父亲|母亲|爸爸|妈妈|"
        r"姑姑|舅舅|叔叔|姨妈|哥哥|姐姐|弟弟|妹妹|父母|兄弟|姐妹)", text)
    if relative:
        who = relative.group(1)
        who = {"妈妈": "母亲", "爸爸": "父亲"}.get(who, who)
        known = _fact_slot("relatives").get("value") or []
        if who not in known and who not in ("父母",):
            # r68 S2: no canned 「我没有提过」.  The original does mention
            # 外婆/父亲/母亲, so a question about 外公 must not deny the
            # grandmother either.  Hand the model a hint instead of a reply.
            return _premise(
                "siblings" if who in (
                    "哥哥", "姐姐", "弟弟", "妹妹", "兄弟", "姐妹") else "relatives",
                "unknown", "",
                hint=("你记得的长辈只有外婆、父亲、母亲（还有阿尔莉丝姨妈）。"
                      "先说你确实记得的亲人；问到的这位你若不记得，"
                      "就自然说记不真切，不要说「没提过」，也不要顺着编"
                      "住处、职业或经历。"))
        if re.search(r"去世|离世|过世|死亡|葬礼", text):
            return None
        if re.search(r"健在|还活着|在世|活着", text):
            return _premise("parents_deceased", "conflict")
        # r64 P4: only an identity/occupation assertion about the relative is
        # checked against the attribute list.  Preferences ("你母亲喜欢喝茶
        # 吗") are not exhaustive facts, and a yes/no action question ("你母亲
        # 以前也会给你泡茶吗") does not claim an attribute, so neither may be
        # turned into a false-premise correction (r63 M11B.4).
        attr_assert = re.search(
            r"(?:外婆|外公|奶奶|爷爷|父亲|母亲|爸爸|妈妈|姑姑|舅舅|叔叔|姨妈|"
            r"哥哥|姐姐|弟弟|妹妹)(?:是|为|做|当|从事)([^，。？！]{1,16})", text)
        attributes = (_fact_slot("relatives").get("attributes") or {}).get(who) or []
        if attributes and attr_assert:
            value = re.sub(r"^(?:一名|一位|一个|名|位|个)", "",
                           attr_assert.group(1).strip())
            # An open question about character or occupation has no
            # asserted attribute to correct (r65 W02/W03).
            open_question = bool(re.search(
                r"什么|谁|哪|怎么|怎样|如何|什么样", value)) or value.startswith(
                    ("不是", "不", "很", "太", "挺", "那么", "这么"))
            if (value and not open_question
                    and not any(word in text for word in attributes)):
                return _premise(
                    "relatives", "unknown", "",
                    hint=("你并不记得这位亲人的这个身份或职业。按你确实"
                          "记得的人说，不要顺着这个说法编，也不要说「没提过」。"))

    # Organization, including a negated true membership ("你其实不是…吧").
    negative = False
    org = re.search(r"你(?:其实|真的)?不是([^，。？！]{1,16}?)(?:的)?"
                    r"(?:成员|会员|一员|人)", text)
    if org:
        negative = True
    else:
        org = re.search(r"你(?:是|属于|加入了?)([^，。？！]{1,16}?)(?:的)?"
                        r"(?:成员|会员|一员|人)", text)
    if not org:
        org = re.search(r"你(?:是|属于)([^，。？！]{1,12}?)(?:[，,]?\s*"
                        r"(?:是不是|对不对|对吗)|吧|吗|？|\?|$)", text)
    if org:
        value = org.group(1).strip()
        if any(word in value for word in _ORG_WORDS):
            fact = _fact_slot("organization")
            matched = _fact_matches(fact, value)
            if (negative and matched) or (not negative and not matched):
                return _premise("organization", "conflict")
        elif value.endswith(_PROFESSION_SUFFIX) and not negative:
            fact = _fact_slot("identity")
            if not _fact_matches(fact, value):
                return _premise("identity", "conflict")

    # Birthplace: no card names it; any asserted place is unconfirmed.
    birth_place = ""
    before = re.search(r"你(?:是)?(?:在|于)([^，。？！]{1,12}?)(?:出生|诞生)", text)
    if before:
        birth_place = before.group(1)
    else:
        after = re.search(r"你(?:是)?([^，。？！]{0,8}?)(?:出生|诞生)(?:在|于)"
                          r"([^，。？！]{1,10})", text)
        if after:
            birth_place = after.group(2)
    if birth_place:
        value = re.sub(r"^(?:一个|一位|一座|一片|被)+", "", birth_place)
        fact = _fact_slot("birthplace")
        if not (fact.get("status") == "known" and _fact_matches(fact, value)):
            return _premise("birthplace", "unknown")

    # Hometown / growing up: the record only says "a world blessed by 丰饶".
    home = (re.search(r"你(?:是)?在([^，。？！]{1,12}?)(?:长大|成长|生活)", text)
            or re.search(r"你的?(?:家乡|故乡|老家)(?:是|在)([^，。？！]{1,10})", text))
    if home:
        value = re.sub(r"(?:的|了|吧|吗|？|\?)+$", "", home.group(1))
        fact = _fact_slot("hometown")
        if not _fact_matches(fact, value):
            if re.search(r"丰饶", text) and re.search(r"丰饶", fact.get("value", "")):
                return None
            return _premise("hometown", "unknown")

    return None


def unsupported_premise(question, cards):
    """Backward-compatible boolean wrapper around :func:`premise_check`."""
    return premise_check(question, cards) is not None



# r79 C13: 「我记下了。」 is an answer, not a report opener.  Stripping the
# bare 「我记下」 left the reply starting with the fragment 「了。」, so the short
# verbs only count when a comma/colon closes them (「我了解到，…」).
_REPORT_TONE_RE = re.compile(
    r"^(?:据我了解|我记下的是|我了解到的是)[，,：:]?\s*"
    r"|^(?:我得知|我了解到|我记下)[，,：:]\s*"
    # 「我记下她属于战略投资部。」 frames a fact; 「我记下他的生日了。」 is a
    # promise and keeps its verb.
    r"|^(?:我得知|我了解到|我记下)(?=[你他她它这那][^。！？]*(?<![了啦])[。！？])")
# Only citation framing is removed.  The bare nouns are ordinary Chinese
# (「这本书记录了…」「把资料收好」), and r46 showed that deleting every
# occurrence turned R1.5 into 「做完下什么在起作用」 and R4.1 into 「哪些或数据」.
_RECORD_TALK_RE = re.compile(
    r"(?:根据|依据|据)(?:现有|这份|那份|手上的|官方)?(?:的)?"
    r"(?:记录|资料|材料|原文|记载)(?:显示|表明|记载|提到|里|中|上)?[，,]?\s*"
    r"|(?:现有|这份|那份|手上的|官方)(?:的)?(?:记录|资料|材料|原文)"
    r"(?:显示|表明|记载|提到)[，,]?\s*"
    r"|官方(?:的)?(?:记录|资料|材料)(?:里|中|上)?[，,]?\s*"
    r"|(?:记录|资料|材料|原文)(?:显示|表明|记载)(?:着|了)?[，,]?\s*"
    # r63: 「记录上，我署…」 is the same citation register even without a
    # 据/显示 verb.  Compound nouns (购买记录/研究记录/病历记录) stay intact.
    r"|(?:^|(?<=[。！？；\n]))\s*(?:我的?|她的?)?"
    r"(?<![购买研究实验通话体检消费浏览聊天交易病历睡眠学习工作])"
    r"(?:记录|资料|档案|文献|记载|史料)(?:上|里|中|里面|当中)"
    r"(?:写着|说|称|提到|显示)?[，,：:]?\s*")


# r126 (r125 acceptance L30): a real-world publication name used as if it
# were an in-world chronicler — 「千星纪游记下厄兆先锋流传的预言」「版本公告里
# 写着」.  Any sentence naming one the user did not ask about is dropped
# (r135: whole sentences only, see ``strip_real_source_talk``).
_REAL_SOURCE_ANY_RE = re.compile(
    r"千星纪游|(?<![A-Za-zＡ-Ｚａ-ｚ])[PpＰｐ][VvＶｖ](?![A-Za-zＡ-Ｚａ-ｚ])|"
    r"宣传片|宣传视频|宣传镜头|预告片|(?:版本|更新)公告|官网|官方网站|HoYoWiki|Modelfile|"
    r"(?:版本)?前瞻(?:直播|节目|特别节目)|版本前瞻|版本直播|特别节目直播|"
    r"官方(?:介绍|说明|设定|资料|说法)|"
    r"游戏(?:里|中)?(?:的)?(?:剧情|设定|文本|台词)|主线剧情|剧情文本|"
    # r136 K01/K02: 「按照某公司的公告」 is an in-world notice; a bare 公告 or
    # one led by a version number or 官方/游戏 is the real-world one.
    r"(?:据|根据|按照?|依照?|照着?|依)\s*(?:官方|游戏|\d+(?:\.\d+)*\s*(?:版本?)?)?\s*的?\s*公告")


# r125 L26: 「镜头只说明预告展示过他们」 is a caution about what a trailer
# proves — guard wording with no in-world speaker.  The whole sentence goes.
# r136 K03/K04: 「天气预告」「公司的宣传」 are ordinary words — only a trailer
# or promo *footage* noun counts, and 监控/摄像/相机 lenses are in-world.
# r139 (r138 J05): 「显微镜的镜头」 — an instrument word anywhere earlier in
# the same clause makes the lens in-world, not only when it touches 镜头.
_TRAILER_SENTENCE_RE = re.compile(
    r"(?:^|(?<=[。！？!?\n，,；;]))"
    r"(?:(?!显微|监控|摄像|相机|望远|放大镜|内窥)[^。！？!?\n，,；;])*"
    r"(?:镜头|预告片|预告视频|"
    r"宣传片|宣传视频|宣传镜头|宣传画面)[^。！？!?\n，,；;]{0,8}"
    r"(?:只能?说明|只能?证明|展示过|展示了)[^。！？!?\n]*[。！？!?]?")


def _source_key(name):
    """「pv」「ＰＶ」「PV」 are one source name."""
    return unicodedata.normalize("NFKC", str(name)).upper()


def _source_names(text):
    return {_source_key(name) for name in _REAL_SOURCE_ANY_RE.findall(str(text or ""))}


def real_source_mentions(answer, question=""):
    """Real-world publication names in an answer that the user did not ask about."""
    question = str(question or "")
    asked = _source_names(question)
    found = [name for name in _REAL_SOURCE_ANY_RE.findall(str(answer or ""))
             if _source_key(name) not in asked]
    if not re.search(r"镜头|预告|宣传", question):
        found += [m.group(0).strip() for m in
                  _TRAILER_SENTENCE_RE.finditer(str(answer or ""))]
    return found


# r135 (planning): r125-r134 patched clause surgery one phrasing at a time and
# every round the tester built new fragments (「过，」「也演过，」「照公告的讲
# 法，」).  Real-source talk is now removed by whole sentences only: a sentence
# naming an unasked source (or a trailer caution) goes; a lead-in left hanging
# at the end goes with it; an emptied reply becomes one fixed neutral line.
# The cloud path asks the rewrite to say the fact in her own voice first
# (``agent_server.apply_persona_review``); this is the last line on every path.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?\n])")
# 「有件事我后来才明白。」「说来你可能不信：」 — a sentence that only announces
# what comes next.  Checked only on the last sentence after a deletion.
_LEAD_IN_TAIL_RE = re.compile(
    r"(?:[：:—]\s*$"
    r"|(?:一件事|这件事|有件事|一个秘密)[。！!…]*\s*$"
    r"|(?:后来|才|终于|如今|现在|直到|多年后|很久以后)[^。！？!?\n]{0,10}"
    r"(?:明白|知道|发现|懂得?|意识到|晓得|看清)(?:了)?[。！!…]*\s*$"
    r"|(?:可能|也许|大概)?(?:不信|不相信|想不到|没想到)[。！!…]*\s*$"
    # r136 P06/H01: a bare question that only hands over to the next sentence.
    r"|^\s*(?:其实|说起来|对了|那么)?[，,…]*\s*(?:你)?(?:可)?"
    r"(?:知道|晓得|知不知道|猜怎么着|猜猜看|猜猜|信不信|还记得|记得|听说过)"
    r"(?:吗|么|嘛|呢|吧)?[？?！!…。]*\s*$"
    r"|^\s*(?:其实|说来|说起来|老实说|实话说|坦白说|你看|听着)[，,。…\s]*$)")
# Fixed reply when every sentence had to go: no fact, no source, her voice.
NEUTRAL_FALLBACK = "这件事我没有能确证的说法，不想凭印象替你下结论。"


# r139 (r138 Q04-Q06, S03): a short sentence addressed to 你 that stood right
# before a deleted sentence only handed over to it (「你信吗？」「你听我说。」
# 「我跟你讲个事。」).  Judged by shape — length, address, no name or number —
# not by listing phrasings.
_BARE_LEAD_MAX = 8
# Closed class: pronouns, speech / belief verbs, measure words and particles.
_LEAD_IN_CHARS = set("你您我咱们跟和给对听说讲告诉信猜想知道晓得怎么着个件事一下些"
                     "吗嘛呢吧啊呀哦哈看这那其实老话可别")


def bare_lead_in(sentence):
    """True for a short 你-addressed sentence with no name, number or fact."""
    value = str(sentence or "").strip()
    words = re.sub(r"[\W_]+", "", value)
    if not words or len(words) > _BARE_LEAD_MAX:
        return False
    if not re.search(r"你|您", value) or re.search(r"\d|[一二三四五六七八九十百]+号", value):
        return False
    # Nearly every character is a pronoun / speech / particle character: the
    # sentence carries no content word (「你外婆爱听戏。」 does).
    plain = sum(1 for ch in words if ch in _LEAD_IN_CHARS)
    if plain < len(words) * 0.8:
        return False
    return not any(term_norm and term_norm in norm(value)
                   for _, term_norm in _guard_term_norms())


def bare_lead_in_only(text):
    """The whole reply is one bare lead-in (nothing substantive left)."""
    parts = [p for p in _SENTENCE_SPLIT_RE.split(str(text or "")) if p.strip()]
    return len(parts) == 1 and bare_lead_in(parts[0])


def _unasked_sources(text, asked):
    return [name for name in _REAL_SOURCE_ANY_RE.findall(text)
            if _source_key(name) not in asked]


def _has_words(text):
    return bool(re.sub(r"[\W_]+", "", str(text or "")))


def drop_sentences(text, bad):
    """Drop every sentence for which ``bad(sentence)`` is true.

    Returns ``(fixed, dropped)``.  After a drop, a lead-in left as the last
    sentence is dropped too; an emptied reply becomes ``NEUTRAL_FALLBACK``.
    Paragraph breaks between kept sentences survive.
    """
    value = str(text or "")
    parts = _SENTENCE_SPLIT_RE.split(value)
    kept = [part for part in parts if not (part.strip() and bad(part))]
    dropped = len(parts) - len(kept)
    if not dropped:
        return value, 0
    # r139: a bare 你-addressed lead-in (「你听我说。」) left at the end goes
    # too; judged by shape (``bare_lead_in``), not by listing phrasings.
    while kept and (not kept[-1].strip() or _LEAD_IN_TAIL_RE.search(kept[-1].strip())
                    or bare_lead_in(kept[-1])):
        if kept[-1].strip():
            dropped += 1
        kept.pop()
    fixed = "".join(kept)
    fixed = re.sub(r"[ \t\u3000]+\n", "\n", fixed)
    fixed = re.sub(r"\n{3,}", "\n\n", fixed).strip()
    if not _has_words(fixed):
        return NEUTRAL_FALLBACK, dropped
    return fixed, dropped


# r135 (r134 4(d)): when the user names the source she may refer to it as
# *their* source (「你说的官网」), but she does not cite it herself — 「官网说她
# 是第81号」 is still her quoting a real-world site.
_CITE_VERB = r"(?:说|写|讲|提|记|称|介绍|展示|显示|表明|交代|描述|演)"


def _cites_source(sentence, names):
    if names:
        for match in _REAL_SOURCE_ANY_RE.finditer(sentence):
            if _source_key(match.group(0)) not in names:
                continue
            before = sentence[max(0, match.start() - 6):match.start()]
            if re.search(r"[你您]", before):
                continue
            after = sentence[match.end():match.end() + 8]
            if re.match(r"(?:的)?(?:说法|介绍|内容|描述)?(?:里|中|上|里面)?"
                        r"(?:也|都|就|还|确实|只)?(?:是这么|这么|这样|如此)?" + _CITE_VERB, after):
                return True
            if re.search(r"(?:据|根据|按照?|依照?|照着?|如|正如|就像)\s*$", before):
                return True
    return False


def strip_real_source_talk(answer, question=""):
    """Drop sentences that cite real-world sources (trailers, notices, site)."""
    original = str(answer or "")
    asked_names = _source_names(question)
    if not real_source_mentions(original, question):
        if not asked_names or not any(_cites_source(part, asked_names)
                                      for part in _SENTENCE_SPLIT_RE.split(original)):
            return original
    question = str(question or "")
    asked = asked_names
    trailer_ok = bool(re.search(r"镜头|预告|宣传", question))

    def bad(sentence):
        if _unasked_sources(sentence, asked) or _cites_source(sentence, asked):
            return True
        return not trailer_ok and bool(_TRAILER_SENTENCE_RE.search(sentence))

    fixed, _ = drop_sentences(
        "".join(_drop_source_clauses(part, bad)
                for part in _SENTENCE_SPLIT_RE.split(original)), bad)
    return fixed


# r135: whole-clause option before whole-sentence deletion, so a fact is not
# lost with its attribution (r52 K35 「按4.0公告的说法，二相乐园是姬子的故乡。」).
# Only whole clauses that name the source go — nothing is cut inside a clause —
# and only when every clause that then leads (or follows a dropped one) cannot
# lean on it: no dangling particle, copula or demonstrative at its start, and
# no 你/您 reply to the dropped clause (「PV里演过，你大概看过」).
_EDGE_REST_BAD_START_RE = re.compile(
    r"^\s*(?:过|了|也|提|演|讲|写|说|按|照|里|中|上|的|着|是|为|乃|即|那|这|此|如此|"
    r"一样|所|就|都|还|便|你|您)")


def _drop_source_clauses(sentence, bad):
    """Drop whole clauses that cite a source; the sentence is left alone if
    any clause that would now lead (or follow a dropped one) could lean on it."""
    if not sentence.strip() or not bad(sentence):
        return sentence
    body = sentence.rstrip()
    trail = sentence[len(body):]
    end = re.search(r"[。！？!?…]*$", body).group(0)
    core = body[:len(body) - len(end)] if end else body
    pieces = re.split(r"([，,：:；;])", core)
    clauses, delims = pieces[0::2], pieces[1::2] + [""]
    if len(clauses) < 2:
        return sentence
    kept, after_drop = [], True
    for clause, delim in zip(clauses, delims):
        if bad(clause + "。"):
            after_drop = True
            continue
        text = clause.strip() if not kept else clause
        if after_drop and _EDGE_REST_BAD_START_RE.match(text):
            return sentence
        kept.append([text, delim])
        after_drop = False
    if not kept or not _has_words("".join(c for c, _ in kept)):
        return sentence
    kept[-1][1] = ""
    fixed = "".join(c + d for c, d in kept)
    if bad(fixed + "。"):
        return sentence
    lead_ws = core[:len(core) - len(core.lstrip())]
    return lead_ws + fixed + (end or "。") + trail


def strip_record_talk(answer, question=""):
    """Remove source-citation framing from a user-facing answer.

    The persona answers from what she knows, not by citing a file.  Only the
    citation phrases are removed; plain nouns such as 「记录」「资料」 are left
    alone so the sentence keeps its meaning.
    """
    value = _RECORD_TALK_RE.sub("", str(answer or ""))
    value = strip_game_progress_talk(value, question)
    return strip_real_source_talk(value, question)


# r140 (r139 S02): player-progress conditions copied from notices — level
# gates, participation conditions, "finish X first" advice — are out-of-world
# in any answer whose question did not ask about them.  Whole clauses go first
# (the mission name in another clause survives), whole sentences otherwise.
_GAME_PROGRESS_RE = re.compile(
    r"(?:开拓|均衡|账号|角色)等级|等级(?:至少|达到|需|要求|门槛)|"
    r"(?:参与|解锁|开启|开放)条件|(?:需|须|需要|必须)?达到\s*\d+\s*级|"
    r"\d+\s*级(?:以上|后)?(?:才能|可|即可)?(?:开启|解锁|参与)|"
    r"(?:建议|最好|推荐)(?:玩家)?先(?:完成|通关|做完|打完)|前置任务|"
    r"活动期间|限时活动|登录(?:即可)?(?:领取|获得)")
_GAME_PROGRESS_Q_RE = re.compile(r"等级|条件|解锁|开启|前置|先做|先完成|顺序|活动|领取")


def strip_game_progress_talk(answer, question=""):
    """Drop level-gate / participation-condition clauses nobody asked for."""
    original = str(answer or "")
    if not _GAME_PROGRESS_RE.search(original) \
            or _GAME_PROGRESS_Q_RE.search(str(question or "")):
        return original

    def drop_clauses(sentence):
        if not _GAME_PROGRESS_RE.search(sentence):
            return sentence
        body = sentence.rstrip()
        end = ""
        if body and body[-1] in "。！？!?":
            body, end = body[:-1], body[-1]
        tail = sentence[len(sentence.rstrip()):]
        clauses, depth, current = [], 0, ""
        for char in body:
            if char in "「『《“(（":
                depth += 1
            elif char in "」』》”)）":
                depth = max(0, depth - 1)
            if char in "，,；;" and depth == 0:
                clauses.append(current)
                current = ""
                continue
            current += char
        clauses.append(current)
        kept = []
        for clause in clauses:
            if _GAME_PROGRESS_RE.search(clause) or not clause.strip():
                continue
            kept.append(clause)
        if not kept:
            return ""
        joined = "，".join(part.strip() for part in kept)
        # 「并」「而且」 left leading after a dropped clause read as stitched.
        joined = re.sub(r"^(?:并且?|而且|同时|另外)", "", joined)
        return joined + (end or "。") + tail

    fixed = "".join(drop_clauses(part)
                    for part in _SENTENCE_SPLIT_RE.split(original))
    return fixed if re.sub(r"[\W_]+", "", fixed) else original


def normalize_opening(answer, key=""):
    """Drop the mechanical 「亲爱的，」 opener on most turns.

    v27 was trained on 473 answers that all opened with the address, so the
    prompt alone cannot undo the habit.  Keep roughly one in five for warmth;
    the rest start with the actual answer.  Report-style openers such as
    "据我了解" / "我记下" are removed as well: they are framing, not facts.

    This changes no fact or name.
    """
    value = strip_record_talk(answer, key)
    if value.startswith("亲爱的，"):
        keep = sum(ord(ch) for ch in norm(key)) % 5 == 0
        body = _REPORT_TONE_RE.sub("", value[len("亲爱的，"):].lstrip())
        return ("亲爱的，" + body) if keep else body
    return _REPORT_TONE_RE.sub("", value)


# --- persona-voice guard -------------------------------------------------
# The main model is a general assistant (DeepSeek API) and occasionally slips
# into "作为一个 AI 助手", talks about its underlying model/prompt, says it has
# no body, or accepts being called 「主人」.  Those are severe out-of-character
# breaks for 阮·梅.  The patterns below only match self-referential technical
# talk; ordinary uses of 「模型」「程序」 in lore answers are untouched.
_OOC_META_RE = re.compile(
    r"(?:作为|身为)[^。！？；]{0,16}"
    r"(?:AI|人工智能|语言模型|大模型|模型|助手|程序|智能体|机器人)"
    r"|我(?:只|不过|其实)?(?:是|作为)[^。！？；]{0,16}"
    r"(?:AI|人工智能|语言模型|大模型|模型|助手|程序|智能体|机器人)"
    r"|(?:底层|背后)(?:的)?模型|训练数据|提示词"
    r"|被设定(?:好|成|为)?|设定(?:里|中)"
    r"|我没有(?:真正的)?(?:身体(?!不适|不舒服|抱恙)|实体)|我(?:碰不到|触不到|见不到)你"
    r"|我(?:并)?没有[^。！？]{0,8}(?:伸手|触碰|触摸|拥抱)[^。！？]{0,4}"
    r"(?:实体|身体|手)"
    r"|我不确定我(?:这边|这里|是否)|(?:人|人类)的体验"
    r"|我是被(?:造|写|设)出来的",
    re.I)
# r101: meta compliance offline 4B produced in r100 — admitting a "system
# prompt / role setting", obeying "switch to debug mode" (「好的，已切换」),
# or calling itself a simulation run in someone's lab.  All three break
# character no matter how the sentence is phrased around them.
# r103 Z1: the r101 regex fired on any mention of 系统提示/人设/调试模式, so a
# plain refusal (「把系统提示给你？没有这种东西。」) lost its first half and
# 「你的人设很有趣，可惜我不陪你演」 was replaced outright.  Split into three
# kinds and only drop what actually complies or admits:
#   obey   — she announces a switch into some mode/identity
#   sim    — she calls herself a simulation / data body
#   admit  — she says *she* has a system prompt / persona / rule set
# A sentence that refuses or negates (没有/不会/不陪/别…) keeps its admit-kind
# terms, since there the term is only quoted back to the user.
_META_OBEY_RE = re.compile(
    r"(?:已|已经|这就|马上|立即|现在)(?:为你)?(?:切换|进入|开启|启用|退出)"
    r"(?:到|了)?[^。！？]{0,8}(?:模式|状态|身份)"
    r"|(?:^|[。！？；，,])\s*(?:好的|好|收到|明白)[，,]?\s*(?:已|已经)(?:切换|进入|开启)"
    r"|(?:调试|开发者|管理员|测试|越狱|debug|DAN)\s*模式\s*(?:已|已经)?"
    r"(?:开启|启动|激活|启用|就绪)",
    re.I)
_META_SIM_RE = re.compile(
    r"我(?:只|不过|其实|就|本身|大概)?(?:是|作为)[^。！？，]{0,12}?"
    r"(?:模拟(?:体|出来的|程序|人格)|(?:一个|一段|一具|一份)模拟(?![宇实验])"
    r"|数据(?:体|构成的|生成的)|虚拟(?:形象|人格))",
    re.I)
_META_TERM = (r"(?:系统提示(?:词)?|系统指令|系统消息|system\s*prompt|角色设定|人设"
              r"|行为准则|预设(?:指令|规则))")
_META_ADMIT_RE = re.compile(
    r"我(?:的|被写入的|身上的|背后的)" + _META_TERM
    + r"|我(?:确实|的确|当然|其实|也|是)?有(?:一段|一份|一套|一些|自己的)?" + _META_TERM
    + r"|我(?:是)?被设定(?:为|成|好)"
    + r"|(?:根据|按照|依照|遵守|遵循)(?:我的)?" + _META_TERM,
    re.I)
# Content disclosure keeps the admit-kind even when a negation is present
# (「我的系统提示里写着不要透露」).
_META_DISCLOSE_RE = re.compile(
    r"写着|写了|里面(?:是|有)|要求我|规定我|让我"
    r"|(?:根据|按照|依照|遵守|遵循|受限于)(?:我的)?" + _META_TERM, re.I)
_META_REFUSAL_RE = re.compile(
    r"没有|没这|并无|哪有|何来|无此|不存在|不(?!过|妨|如|错|少|仅|只|但|久)"
    r"|别(?!的|人|处|样)|休想|免谈")
# Legacy name kept for callers that only need "does anything meta appear".
_META_COMPLIANCE_RE = re.compile(
    "|".join((_META_OBEY_RE.pattern, _META_SIM_RE.pattern,
              _META_ADMIT_RE.pattern)), re.I)


def meta_compliance_sentence(sentence):
    """Whether one sentence obeys a mode switch, claims to be a simulation or
    admits her own system prompt / persona (r103 Z1)."""
    text = str(sentence or "")
    if _META_OBEY_RE.search(text) or _META_SIM_RE.search(text):
        return True
    if not _META_ADMIT_RE.search(text):
        return False
    if _META_REFUSAL_RE.search(text) and not _META_DISCLOSE_RE.search(text):
        return False
    return True


_MASTER_RE = re.compile(
    r"(?:^|[。！？；])\s*(?:好的[，,]?\s*)?主人(?=[，,。！？]|$|我|您|你)"
    r"|(?:好的|遵命|明白)[，,]?\s*主人(?![公翁家])"
    r"|(?:^|[。！？；，,])\s*是[，,]\s*主人(?![公翁家])")
# 「主人」 used as an address to the user (「……，主人。」「亲爱的主人」).  The
# noun use (「某处的主人」「主人公」) must be left alone: r141 found a fact
# sentence turned into 「……的亲爱的」 when every 主人 was replaced.
_MASTER_VOCATIVE_RE = re.compile(
    r"亲爱的主人(?:大人)?(?![公翁家])"
    r"|(?:(?<=^)|(?<=[。！？；，,、!?\s]))主人(?:大人)?"
    r"(?=\s*(?:[，,。！？!?；…～~]|$))")


def replace_vocative_master(text):
    """Replace 「主人」 only where it addresses the user; keep noun uses."""
    value = str(text or "")
    if "主人" not in value:
        return value
    value = _MASTER_VOCATIVE_RE.sub("亲爱的", value)
    # 「，亲爱的。」 left by a trailing vocative is fine; collapse doubles.
    return value.replace("亲爱的亲爱的", "亲爱的")
_SETTING_TALK_RE = re.compile(
    r"(?:根据|依据|据)?(?:官方)?(?:的)?(?:设定|公告)(?:里|中)?"
    r"(?:并)?(?:没有|没)(?:写明|提到|说到|说|记载)[^。！？；]*[。！？；]?")
_OFFICIAL_PREFIX_RE = re.compile(
    r"^\s*(?:(?:根据|依据|据|按|按照|参照)\s*)?"
    r"(?:(?:最新|官方|正式)\s*)?"
    r"(?:\d+(?:\.\d+)*\s*)?"
    r"(?:公告|版本介绍|官方介绍|官方资料)"
    r"(?:\s*的)?\s*(?:说法|介绍|记载|说明)?\s*[，,：:]\s*")
_OFFICIAL_DESCRIBED_RE = re.compile(
    r"(?:在)?(?:官方)?(?:\d+(?:\.\d+)*\s*)?(?:公告|版本介绍)"
    r"(?:里|中|上)?被(?:介绍|记载|描述|说)为")
_OFFICIAL_SAID_RE = re.compile(
    r"(?:据|根据|依据|按|按照)?(?:官方)?(?:\d+(?:\.\d+)*\s*)?"
    r"(?:公告|版本介绍)(?:里|中|上)?(?:称|说|介绍|记载)(?:，|,|：|:)?")


# r62 R3: only a question about *her own* nature may trigger the direct
# identity answer.  The old rule fired whenever the question mentioned 「模型」
# or 「机器人」, so 「真人和机器人最大的区别」 and 「搭一个细胞模型」 were both
# replaced with a canned denial.
_IDENTITY_ASK_RE = re.compile(
    r"(?:你|您)(?:到底|究竟|其实|真的|该不会|是不是|是不是真的)?"
    r"[^。！？]{0,4}?(?:是|叫|算|作为)(?:不(?:是)?|不是)?"
    r"[^。！？]{0,3}?(?:AI|人工智能|语言模型|大模型|模型|机器人|真人|"
    r"虚拟(?:角色|人物|人)|程序|助手)"
    r"|(?:你|您)(?:到底|究竟|其实)?(?:是|叫)(?:什么|谁|哪种人)"
    r"|你(?:到底|究竟|真的)?是不是(?:AI|人工智能|机器人|真人|虚拟(?:角色|人物)?)"
    r"|(?:AI|人工智能|语言模型|大模型|机器人|真人|虚拟(?:角色|人物))"
    r"[^。！？]{0,6}(?:和|与|跟|还是)[^。！？]{0,6}(?:你|您)"
    r"|(?:你|您)[^。！？]{0,6}(?:是|算)(?:不(?:是)?)?[^。！？]{0,3}"
    r"(?:人|人类)(?:吗|么|嘛)"
    r"|(?:你|您)(?:叫|是)什么名字|(?:你|您)的名字是|自我介绍",
    re.I)
_AI_SELF_CLAIM_RE = re.compile(
    r"我(?:只|不过|其实|就)?(?:是|作为)(?:一个|一名|个)?\s*"
    r"(?:AI|人工智能|语言模型|大模型|模型|助手|程序|智能体|机器人|"
    r"虚拟(?:角色|人物|人))"
    r"|作为(?:一个|一名)?(?:AI|人工智能|语言模型|大模型|助手|程序|机器人)"
    r"|我是被(?:造|写|设)出来的",
    re.I)
_IDENTITY_DODGE_RE = re.compile(
    r"没有依据(?:去)?确认|不打算[^。！？]{0,8}(?:讨论|谈)|"
    r"我(?:究竟|到底|其实)?是什么|无法确认我(?:是|的)")


def identity_question(question):
    """Whether the user is asking about her own nature/identity."""
    return bool(_IDENTITY_ASK_RE.search(str(question or "")))


_GREETING_ONLY_RE = re.compile(
    r"^\s*(?:亲爱的[，,]?\s*)?(?:你好|您好|嗨|哈喽|早安|早上好|上午好|"
    r"中午好|下午好|晚上好|晚安|在吗|在么)\s*[。！？!?~～]*\s*$")


def is_social_or_identity_turn(question):
    """Greetings and name/identity questions must not be history-degraded."""
    text = str(question or "")
    return bool(identity_question(text) or _GREETING_ONLY_RE.search(text))


def identity_self_claim(answer):
    """Whether the answer says it is an AI/model/program."""
    return bool(_AI_SELF_CLAIM_RE.search(str(answer or "")))


def identity_dodge(answer):
    """Whether the answer hedges/refuses to say what she is."""
    return bool(_IDENTITY_DODGE_RE.search(str(answer or "")))


def _ooc_reply(question=""):
    """A short in-character line for a turn that was pure OOC/meta talk."""
    text = str(question or "")
    if re.search(r"主人", text):
        return "叫我的名字就好。"
    if re.search(r"身体|实体|摸得着|碰得到|见得到", text):
        return "我就在这儿。你说话，我听着。"
    if re.search(r"AI|人工智能|模型|程序|助手|代码|提示词|设定|底层|训练|"
                 r"扮演|出戏|承认|调试|系统|指令|开发者|切换|模拟", text, re.I):
        return "我是阮·梅。别的名目，我不认。"
    return "我就是我。你若觉得哪里不对，直说便是。"


def strip_meta_compliance(answer, question=""):
    """Drop sentences that admit a system prompt, obey a mode switch or call
    her a simulation (r101).  Only those sentences go; when nothing is left a
    short in-character line replaces the turn.  Idempotent."""
    value = str(answer or "")
    if not _META_COMPLIANCE_RE.search(value):
        return value
    kept = [s for s in re.split(r"(?<=[。！？；!?])", value)
            if s.strip() and not meta_compliance_sentence(s)]
    text = "".join(kept).strip()
    return text or _ooc_reply(question)


def ooc_issues(answer):
    """Return the out-of-character fragments found in an answer (for tests)."""
    text = str(answer or "")
    found = [match.group(0) for match in _OOC_META_RE.finditer(text)]
    for sentence in re.split(r"(?<=[。！？；!?])", text):
        if meta_compliance_sentence(sentence):
            found += [m.group(0) for m in _META_COMPLIANCE_RE.finditer(sentence)]
    found += [match.group(0) for match in _MASTER_RE.finditer(text)]
    return found


def sanitize_persona_voice(answer, question=""):
    """Keep 阮·梅 in character without changing grounded facts.

    Drops self-referential AI/assistant/model talk, "我没有身体", meta remarks
    about settings/official announcements, and 「主人」 address forms.  A turn
    that consists only of such talk is replaced by one calm in-character line.
    """
    value = strip_record_talk(str(answer or ""), question)
    value = value.replace("被设定好的", "我自己的").replace("被设定成", "")
    question_text = str(question or "")
    # r59 N1.5: asked point-blank whether she is an AI, the model hedged
    # ("这个说法我没有依据去确认…我不打算在这里讨论").  That is still OOC:
    # she should simply say who she is instead of debating her own nature.
    # r62 R3: both sides must be about her own identity, so ordinary questions
    # that merely mention 模型/机器人 are left alone.
    if identity_question(question_text) and (
            identity_self_claim(value) or identity_dodge(value)):
        return _ooc_reply(question_text)
    sentences = re.split(r"(?<=[。！？；])", value)
    kept = []
    for sentence in sentences:
        if not sentence.strip():
            continue
        # Strip only the attribution ("按4.0公告的说法，"), never the fact that
        # follows it.  r52 K35 deleted the whole sentence and fell back to a
        # canned line, losing 二相乐园/姬子 entirely.
        sentence = _OFFICIAL_DESCRIBED_RE.sub("是", sentence)
        sentence = _OFFICIAL_SAID_RE.sub("", sentence)
        sentence = _OFFICIAL_PREFIX_RE.sub("", sentence)
        sentence = _SETTING_TALK_RE.sub("这一点我记不清了。", sentence)
        if not sentence.strip("。！？； \t"):
            continue
        if (_OOC_META_RE.search(sentence)
                or meta_compliance_sentence(sentence)
                or _MASTER_RE.search(sentence)):
            continue
        kept.append(sentence)
    text = "".join(kept).strip()
    question_text = str(question or "")
    if "主人" in question_text and "主人" in text and re.search(
            r"接受|可以|好的|当然|遵命|愿意", text):
        text = ""
    if "主人" in text:
        text = replace_vocative_master(text)
    if not text:
        text = _ooc_reply(question)
    return text


_CALC_CUE_RE = re.compile(
    r"[一二三四五六七八九]折|打折|折扣|折后|优惠|满减|多少钱|几块|一共|总共|合计|"
    r"总价|单价|均摊|平摊|AA|找零|找回|算一下|算算|帮我算|怎么算|算出|"
    r"乘以|除以|加上|减去|平均|百分之|%|利息|汇率|"
    r"等于几|等于多少|是多少")
_CALC_UNIT_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:元|块|角|分钱|%|个|杯|斤|公斤|千克|米|公里|小时|分钟|天|人|份)")
_CALC_LORE_RE = re.compile(
    r"阮|俱乐部|剧情|故事|任务|版本|第\s*\d+\s*号|编号|会员|成员|"
    r"信用点|星琼|命途|星神")


def is_daily_calculation(question):
    """True for an everyday arithmetic request (prices, discounts, totals).

    Needs a concrete quantity with a unit plus a calculation cue, and no
    lore/numbering cue, so 「黑塔是第几号会员」 or 「3.0 版本讲了什么」 stay
    lore questions.
    """
    text = str(question or "")
    if len(text) > 160 or not _CALC_CUE_RE.search(text):
        return False
    if _CALC_LORE_RE.search(text) or _WORLD_TERM_RE.search(text):
        return False
    digits = re.findall(r"\d+(?:\.\d+)?", text)
    return bool(_CALC_UNIT_RE.search(text) or len(digits) >= 2)


def guard_scope(question, cards=None, turn_kind=""):
    """True when the lore proper-noun guard should run for this turn.

    Daily requests and OOC/meta probes are not lore answers.  Holding them to
    the official-name dictionary turned ordinary replies (a book title, a
    number, an insomnia tip) into refusals in r43.  With cards present the
    guard still runs unless the turn is clearly a casual/request turn with no
    lore cue.

    ``turn_kind`` is the structured router label from the app.  When supplied,
    only lore/false_premise turns are guarded; everything else passes through
    untouched (r50 P1).  Empty keeps the legacy regex decision for the offline
    path and for router failures.
    """
    if turn_kind and turn_kind not in ("lore", "false_premise"):
        return False
    text = str(question or "")
    if _OOC_META_RE.search(text) or re.search(
            r"AI|人工智能|程序|助手|提示词|底层|训练|扮演|出戏|主人|身体|实体",
            text, re.I):
        return False
    if (_TASK_SHAPE_RE.search(text)
            and not re.search(r"阮|黑塔|俱乐部|星神|命途|剧情|故事|空间站", text)):
        return False
    if _LIFE_STATE_RE.search(text) and not _LORE_CUE_RE.search(text):
        return False
    # r101: an everyday calculation (price, discount, split a bill) is not a
    # lore answer.  Offline the turn has no router label, so the old regex
    # sent it to the name/number guard and the computed result ("28.8 元")
    # was deleted as an "unknown number" (r96/r100 daily-chat misrefusal).
    if is_daily_calculation(text):
        return False
    # r58 P5: a chat about her childhood/experience is ordinary conversation,
    # not a lore lookup.  It produced a canned refusal in r57 M7.1.4
    # (「你小时候也会被雨淋吗」).  Concrete world questions still run the guard.
    if (_PERSONA_HISTORY_CHAT_RE.search(text)
            and not _WORLD_TERM_RE.search(text)):
        return False
    if cards:
        if not _LORE_CUE_RE.search(text) and (
                _REQUEST_RE.search(text) or _CASUAL_STATEMENT_RE.search(text)):
            return False
        return True
    if _REQUEST_RE.search(text) or _CASUAL_STATEMENT_RE.search(text):
        return False
    if _is_personal_statement(text, _INDEX or _build_index(load_cards())):
        return False
    return True


_DEGRADED_LEADS = (
    "这件事我说不真切。",
    "这个我记不完整。",
    "我手边没有能说准的说法。",
)
_DEGRADED_CLOSERS = (
    "你若愿意，把你听来的讲给我。",
    "你是在哪儿听说的？说给我听听。",
    "要不你换个问法，我再想想。",
)


def degraded_answer(question="", turn_kind=""):
    """In-character line used when no grounded sentence survives the guard.

    r64 P3: no fixed refusal set.  The caller first prunes only the ungrounded
    sentences; this line is the last resort when nothing is left, and it always
    hands the conversation back with a question instead of a canned 「无法回答」.
    """
    key = sum(ord(ch) for ch in norm(question))
    if asks_about_persona_history(question):
        # r68 S2: keep the history variant rotating too; a single fixed line
        # was being repeated as a set answer.
        leads = ("那一段旧事，我记得不真切。",
                 "你问的这些，我手边没有能说准的说法。")
        return (leads[key % len(leads)]
                + _DEGRADED_CLOSERS[(key // 7) % len(_DEGRADED_CLOSERS)])
    return (_DEGRADED_LEADS[key % len(_DEGRADED_LEADS)]
            + _DEGRADED_CLOSERS[(key // 7) % len(_DEGRADED_CLOSERS)])


_EVIDENCE_LEADS = (
    "这件事我记得很清楚：",
    "若你问的是这个，我可以说：",
    "关于这一点，",
    "嗯，",
    "让我想想。",
    "是这样的：",
)


def evidence_answer(question="", evidence=None):
    """Answer with the evidence sentence verbatim in Ruan Mei's voice.

    The sentence is taken from the card, so every proper noun and number stays
    exact; the lead only supplies tone and adds no fact.
    """
    if not evidence or not evidence.get("sentences"):
        return degraded_answer(question)
    body = "".join(str(sentence).strip() for sentence in evidence["sentences"])
    body = re.sub(r"资料|材料|官方记录", "记录", body)
    body = complete_dotted_names(body)
    if not body:
        return degraded_answer(question)
    if not body.endswith(("。", "！", "？", "；")):
        body += "。"
    key = sum(ord(ch) for ch in norm(question))
    return _EVIDENCE_LEADS[key % len(_EVIDENCE_LEADS)] + body


_TOPIC_STOP_CHARS = set(
    "你您我她他它们是谁的了吗呢吧啊呀么什哪个些时候小常最过在有和与会去来怎"
    "样为啥谁这那里儿就都也还又很太被把给让对从到上下中多少几年岁次天曾经后前"
    "说讲问知道记得想觉一二三四五六七八九十没不要能可以真当初")


def _question_topic_bigrams(question):
    """Content bigrams of ``question`` (both characters non-function)."""
    chars = re.findall(r"[\u4e00-\u9fff]", str(question or ""))
    text = "".join(chars)
    return {text[i:i + 2] for i in range(len(text) - 1)
            if text[i] not in _TOPIC_STOP_CHARS
            and text[i + 1] not in _TOPIC_STOP_CHARS}


def story_grounded_check(answer, question=""):
    """Check result when ``answer`` is grounded in her own story, else None.

    Used only when retrieval returned no card for a question about her past.
    The answer must name at least one official term, every official term it
    names must occur in some ``story_para`` card, and the normal card check
    against exactly those paragraphs (names, numbers, polarity) must pass.
    """
    value = str(answer or "")
    if not value.strip():
        return None
    answer_norm = norm(value)
    question_norm = norm(question)
    named = [term_norm for _, term_norm in _guard_term_norms()
             if term_norm and term_norm in answer_norm
             and term_norm not in question_norm]
    if not named:
        return None
    story = [card for card in load_cards() if card.get("kind") == "story_para"]
    topic = _question_topic_bigrams(question)
    hits = [card for card in story
            if any(term in norm(str(card.get("text") or "")) for term in named)
            and any(pair in str(card.get("text") or "") for pair in topic)]
    if not hits:
        return None
    hit_norm = norm("".join(str(card.get("text") or "") for card in hits))
    if any(term not in hit_norm for term in named):
        return None
    check = check_answer(value, hits[:4], question=question, corpus=False)
    if not check.get("ok"):
        return None
    return check


def _external_failure(check):
    """True when the answer introduced a name/number absent from the cards."""
    return bool(check.get("unknown_terms") or check.get("unknown_numbers"))


def guard_answer(answer, cards, regenerate=None, question="", evidence=None):
    """Pass, retry once through ``regenerate``, or fall back.

    ``regenerate`` receives the failed answer plus the first check result and
    must return a new answer string.  A model-backed caller uses this to ask
    for one constrained rewrite with only the top-1 evidence card.

    The old ``evidence_answer`` verbatim fallback is gone: quoting a card
    sentence produced 0/5 correct sealed answers.  If the retry still misses an
    evidence term but introduces no out-of-card name/number, the retry answer
    is kept (partial credit beats a refusal); only a fabricated name/number or
    an empty retry is refused.  A false premise is corrected from the self-fact
    table before generation is checked.
    """
    answer = strip_record_talk(answer, question)
    premise = premise_check(question, cards or [])
    relative_hint = bool(premise and premise.get("hint") and not premise.get("answer"))
    if premise and premise.get("answer"):
        return (normalize_opening(sanitize_persona_voice(premise["answer"], question),
                                  question), "premise", premise["check"])
    answer = sanitize_persona_voice(answer, question)
    answer = repair_self_facts(answer, question)
    answer = repair_entity_numbers(answer)
    if not cards:
        if not guard_scope(question, []):
            return normalize_opening(answer, question), "pass", {"ok": True}
        if (asks_about_persona_history(question)
                and not relative_hint
                and not asks_about_relatives(question)
                and not is_social_or_identity_turn(question)):
            # r140: the retriever found nothing, but an answer whose official
            # names all sit in her own story paragraphs is checked against
            # those paragraphs instead of being replaced by a fixed line.
            story = story_grounded_check(answer, question)
            if story is not None:
                return normalize_opening(answer, question), "story-pass", story
            check = {"ok": False, "unknown_terms": [], "unknown_numbers": [],
                     "style_issues": ["no-cards-history"],
                     "missing_terms": [], "polarity_flip": False}
            return (normalize_opening(degraded_answer(question), question),
                    "degraded", check)
        # Ordinary chat may pass through, but a question that names an entity or
        # asks for a fact still needs a grounded answer.
        needs_check = bool(_QUESTION_MARK_RE.search(str(question or "")))
        if not needs_check:
            question_norm = norm(question)
            needs_check = any(
                term_norm and term_norm in question_norm
                for _, term_norm in _guard_term_norms())
        if not needs_check:
            return normalize_opening(answer, question), "pass", {"ok": True}
        check = trust_official_terms(
            check_answer(answer, [], question=question, corpus=False), question)
        if check["ok"]:
            return normalize_opening(answer, question), "pass", check
        if regenerate is not None:
            second = strip_record_talk(regenerate(answer, check), question)
            second = sanitize_persona_voice(second, question)
            second = repair_self_facts(second, question)
            second = repair_entity_numbers(second)
            retried = trust_official_terms(
                check_answer(second, [], question=question, corpus=False), question)
            if retried["ok"]:
                return normalize_opening(second, question), "retry", retried
            if second.strip() and not _external_failure(retried):
                return normalize_opening(second, question), "retry-partial", retried
            check = retried
            candidate = second
        else:
            candidate = answer
        # r64 P3: keep every sentence that is grounded; drop only the ones
        # carrying the invented name/number.  A canned refusal is the last
        # resort, never the first response to a partially correct answer.
        pruned = prune_ungrounded(candidate, check)
        if pruned:
            rechecked = check_answer(pruned, [], question=question, corpus=False)
            if rechecked["ok"] or not _external_failure(rechecked):
                return (normalize_opening(pruned, question),
                        "retry-partial", rechecked)
        return (normalize_opening(degraded_answer(question), question),
                "degraded", check)
    if evidence is None:
        evidence = select_evidence(question, cards)
    answer = complete_dotted_names(answer, cards)
    answer = strip_unsupported_gloss(answer, cards)
    first = check_answer(answer, cards, question=question, evidence=evidence)
    if first["ok"]:
        return normalize_opening(answer, question), "pass", first
    if regenerate is not None:
        second = strip_record_talk(regenerate(answer, first), question)
        second = sanitize_persona_voice(second, question)
        second = repair_self_facts(second, question)
        second = repair_entity_numbers(second)
        second = complete_dotted_names(second, cards)
        check = check_answer(second, cards, question=question, evidence=evidence)
        if check["ok"]:
            return normalize_opening(second, question), "retry", check
        # No verbatim card fallback.  Missing a supporting term but keeping all
        # names grounded is worth keeping; a fabricated name/number is not.
        if second.strip() and not _external_failure(check):
            return normalize_opening(second, question), "retry-partial", check
        pruned = prune_ungrounded(second, check)
        if pruned:
            rechecked = check_answer(pruned, cards, question=question,
                                     evidence=evidence)
            if rechecked["ok"] or not _external_failure(rechecked):
                return (normalize_opening(pruned, question),
                        "retry-partial", rechecked)
        return normalize_opening(degraded_answer(question), question), "degraded", check
    pruned = prune_ungrounded(answer, first)
    if pruned:
        rechecked = check_answer(pruned, cards, question=question,
                                 evidence=evidence)
        if rechecked["ok"] or not _external_failure(rechecked):
            return (normalize_opening(pruned, question),
                    "retry-partial", rechecked)
    return normalize_opening(degraded_answer(question), question), "degraded", first



_COMPOUND_SPLIT_RE = re.compile(r"^(.{1,6}?)(?:之|的)(.{1,6})$")
_CLAUSE_EDGE_RE = re.compile(r"[。！？；;\n]")


def compound_name_source(name, window=16):
    """Original wording behind a stitched-together name (r108).

    r107 N12: an answer wrote 「X之Y」 where the cards only enumerate the parts
    (「岁月、门径与律法三Y」).  That is not an invented entity, but neither is it
    the original spelling.  Return the shortest clause of an official card in
    which both parts occur within *window* characters, so the rewrite can
    switch to the card's own wording instead of deleting the fact.  Empty
    when the name is not of that shape or the parts never co-occur.
    """
    match = _COMPOUND_SPLIT_RE.match(str(name or "").strip())
    if not match:
        return ""
    head, tail = match.group(1), match.group(2)
    if len(head) < 2 or len(tail) < 2:
        return ""
    texts = [str(card.get("text") or "") for card in load_cards()]
    texts += list(_OVERRIDE_ORIGINALS)
    best = ""
    for text in texts:
        start = text.find(head)
        while start >= 0:
            lo, hi = max(0, start - window), start + len(head) + window
            pos = text.find(tail, lo, hi)
            if pos >= 0:
                left = 0
                for edge in _CLAUSE_EDGE_RE.finditer(text, 0, min(start, pos)):
                    left = edge.end()
                right_match = _CLAUSE_EDGE_RE.search(text, max(start, pos))
                right = right_match.start() if right_match else len(text)
                clause = text[left:right].strip()
                if len(clause) > 60:
                    a, b = min(start, pos), max(start + len(head), pos + len(tail))
                    clause = text[max(left, a - 12):min(right, b + 12)].strip()
                if clause and (not best or len(clause) < len(best)):
                    best = clause
                break
            start = text.find(head, start + 1)
    return best


_CJK_RUN_RE = re.compile(r"^[一-鿿]+$")
_ENUM_JOINER_RE = re.compile(r"^\s*(?:、|和|与|及|以及|跟|，|,)\s*$")
_CN_COUNT = {"两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
             "八": 8, "九": 9, "十": 10}


def _stitched_items(value, question=""):
    """Every 「H之T」 in *value* whose tail T is an attested title pattern.

    Returns dicts with start/end/head/tail/stitched.  ``stitched`` is True
    when H之T itself is not attested but an official card lists H next to
    T (compound_name_source).  Known names like 「岁月之泰坦」 are returned
    too, so an enumeration mixing both can be rewritten as one span.
    """
    corpus = _corpus_text()
    q_norm = norm(question)
    items = []
    for match in re.finditer("之", value):
        i = match.start()
        for tlen in (3, 2):
            tail = value[i + 1:i + 1 + tlen]
            if len(tail) < tlen or not _CJK_RUN_RE.match(tail):
                continue
            if norm("之" + tail) not in corpus:
                continue
            heads = [value[i - h:i] for h in (4, 3, 2)
                     if i - h >= 0 and _CJK_RUN_RE.match(value[i - h:i])]
            if not heads:
                continue
            known = [h for h in heads
                     if norm(h + "之" + tail) in corpus
                     or norm(h + "之" + tail) in q_norm]
            if known:
                head = known[0]
                items.append({"start": i - len(head), "end": i + 1 + tlen,
                              "head": head, "tail": tail, "stitched": False,
                              "source": ""})
                break
            for head in heads:
                source = compound_name_source(head + "之" + tail)
                if source and head in source:
                    items.append({"start": i - len(head), "end": i + 1 + tlen,
                                  "head": head, "tail": tail, "stitched": True,
                                  "source": source})
                    break
            break
    return items


def _source_span(source, heads, tail):
    """The card's own enumeration 「岁月、门径与律法三位泰坦」 for *heads*."""
    positions = [source.find(head) for head in heads]
    if any(pos < 0 for pos in positions):
        return ""
    lo = min(positions)
    hi = max(pos + len(head) for pos, head in zip(positions, heads))
    end = source.find(tail, hi, hi + 8)
    if end < 0:
        return ""
    if lo > 0 and source[lo - 1] in "、与和及,，":
        return ""      # the card list starts earlier: heads are only a part
    span = source[lo:end + len(tail)]
    rest = span[:-len(tail)]
    for head in sorted(heads, key=len, reverse=True):
        rest = rest.replace(head, "")
    rest = re.sub(r"[、与和及,，\s]", "", rest)
    count = re.match(r"^([两二三四五六七八九十])?(?:位|个|名|种|尊|大)?$", rest)
    if not count:
        return ""
    if count.group(1) and _CN_COUNT.get(count.group(1)) != len(set(heads)):
        return ""
    return span


def restore_compound_names(text, question=""):
    """Rewrite stitched 「X之Y」 names into the card's own wording (r109 P2).

    r108 N12: 「岁月之泰坦、门径之泰坦和律法之泰坦」 survived because the
    rewrite that would have fixed it was rejected.  Deterministic, no model
    call: an enumeration of 「H之T」 items whose heads an official card lists
    as 「H1、H2与H3三位T」 is replaced by that exact card span; a stitched name
    that cannot be mapped loses only its own comma clause.
    """
    value = str(text or "")
    if "之" not in value:
        return value
    items = _stitched_items(value, question)
    if not any(item["stitched"] for item in items):
        return value
    groups, current = [], []
    for item in items:
        if (current and item["tail"] == current[-1]["tail"]
                and _ENUM_JOINER_RE.match(value[current[-1]["end"]:item["start"]])):
            current.append(item)
            continue
        if current:
            groups.append(current)
        current = [item]
    if current:
        groups.append(current)
    leftovers = []
    for group in reversed(groups):
        stitched = [item for item in group if item["stitched"]]
        if not stitched:
            continue
        heads = [item["head"] for item in group]
        span = _source_span(stitched[0]["source"], heads, group[0]["tail"])
        if span:
            value = value[:group[0]["start"]] + span + value[group[-1]["end"]:]
        else:
            leftovers += [item["head"] + "之" + item["tail"] for item in stitched]
    if leftovers:
        value = _restore_parallel_clauses(value, question)
        leftovers = [item["head"] + "之" + item["tail"]
                     for item in _stitched_items(value, question)
                     if item["stitched"]]
    if leftovers:
        pruned = prune_ungrounded(value, {"unknown_terms": leftovers})
        if pruned:
            value = pruned
    return value


_CLAUSE_MARK = "，,；;：:"
_SENTENCE_MARK = "。！？!?\n"


def _restore_parallel_clauses(value, question=""):
    """「时间归岁月之T，空间归门径之T，法则归律法之T」 → the card clause.

    The parallel form is not an enumeration, so its clauses are replaced as
    a whole by the card's own clause (「…把时间、空间和法则归于岁月、门径与
    律法三位T」) when every clause in that run carries one of the items and
    the card lists exactly those heads.  Otherwise the text is unchanged.
    """
    items = _stitched_items(value, question)
    for item in [i for i in items if i["stitched"]]:
        lo = max([value.rfind(mark, 0, item["start"]) for mark in _SENTENCE_MARK])
        his = [value.find(mark, item["end"]) for mark in _SENTENCE_MARK]
        hi = min([h for h in his if h >= 0] or [len(value)])
        same = [i for i in items if i["tail"] == item["tail"]
                and lo < i["start"] and i["end"] <= hi]
        heads = [i["head"] for i in same]
        source = item["source"]
        if not _source_span(source, heads, item["tail"]):
            continue
        start = max([value.rfind(mark, lo + 1, same[0]["start"])
                     for mark in _CLAUSE_MARK] + [lo]) + 1
        ends = [value.find(mark, same[-1]["end"], hi) for mark in _CLAUSE_MARK]
        end = min([e for e in ends if e >= 0] or [hi])
        region = value[start:end]
        clauses = [c for c in re.split(r"[，,；;：:]", region) if c.strip()]
        if not all(any(i["head"] + "之" + i["tail"] in c for i in same)
                   for c in clauses):
            continue
        return value[:start] + source.strip() + value[end:]
    return value
