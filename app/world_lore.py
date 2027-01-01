"""Source-attributed lore retrieval for the chat prompt.

The actual ranking lives in ``scripts/persona_retrieval.py``: character 2/3-gram
BM25 over the official corpus, with no hand-written question word table.  This
adapter keeps the old ``world_lore_for_prompt`` entry point for the server and
also returns the injected cards so the answer guard can verify every proper
noun and number against them.

Source ids are deliberately *not* put into the prompt.  The model must not tell
the user "according to official supplement #9"; it answers from the record.
"""
import re
import sys
from pathlib import Path

LORE_FILE = Path(__file__).resolve().parents[1] / 'data' / 'world_lore.json'
RUNTIME_LORE_FILE = LORE_FILE.with_name('world_lore_runtime.json')

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import persona_retrieval as retrieval  # noqa: E402

HEADER = (
    '【你记得的往事】下面是你记得的事。用平静、克制的语气，只答所问，'
    '用自己的话直接回答。名称和编号逐字写准，不要换成同类词；'
    '与问题直接相关的名称、编号和关系要答全。'
    '往事里写到的名称（人物、组织、地点、事件）必须原样写出，'
    '不能用「那个人」「那位」「某个组织」代替或省略；'
    '往事没写出名字的任务、计划或项目不要自己起名，用「那次」「那项研究」指代；'
    '编号只在往事写明时写出，不要替人物配一个往事里没有的编号；'
    '只有往事确实没写到的，才平静地说自己记不清了。\n'
)


SEARCH_KEEP_PRIMARY = 2
SEARCH_EXTRA_CARDS = 2
SEARCH_MAX_CARDS = 4


def _card_key(card):
    return str(card.get('id') or '') or id(card)


def merge_search_cards(primary, extra_lists, keep_primary=SEARCH_KEEP_PRIMARY,
                       max_extra=SEARCH_EXTRA_CARDS, max_cards=SEARCH_MAX_CARDS):
    """Union of question-ranked cards and router search-phrase cards (r145 P1).

    The question's own top cards stay first; cards found only through the
    search phrases (round-robin over phrases, each list already ranked) fill
    the next slots; the question's lower-ranked cards follow.  The caller's
    text budget trims from the tail, so the question's best cards are never
    displaced.  Returns ``(cards, added)``.
    """
    primary = list(primary or [])
    seen = {_card_key(c) for c in primary}
    added = []
    lists = [list(x or []) for x in (extra_lists or [])]
    depth = max((len(x) for x in lists), default=0)
    for rank in range(depth):
        for ranked in lists:
            if len(added) >= max_extra:
                break
            if rank < len(ranked):
                card = ranked[rank]
                key = _card_key(card)
                if key not in seen:
                    seen.add(key)
                    added.append(card)
    if not added:
        return primary, []
    merged = primary[:keep_primary] + added + primary[keep_primary:]
    return merged[:max_cards], added


_SELF_NAMES = ('阮·梅', '阮•梅', '阮梅')


def _card_blob(card):
    return ' '.join(str(card.get(k) or '') for k in ('id', 'title', 'text'))


def filter_term_cards(term, cards):
    """r148: a search phrase that names someone only brings cards about them.

    「阮·梅 角色背景」 ranked an unrelated card first on the bare word 「背景」.
    When the phrase names a known entity, a card is kept only if its id,
    title or text names that entity too (her own story cards count for her).
    Phrases without a known name are left as they were.
    """
    term = str(term or '')
    named = [n for n in known_entity_names() if n and entity_in(n, term)]
    if any(n in term for n in _SELF_NAMES) and not any(n in _SELF_NAMES for n in named):
        named.append('阮·梅')
    if not named:
        return list(cards or [])
    kept = []
    for card in cards or []:
        blob = _card_blob(card)
        own_story = str(card.get('id') or '').startswith('story:')
        if any(entity_in(n, blob) or (n in _SELF_NAMES and own_story) for n in named):
            kept.append(card)
        else:
            print('[检索补位] 检索词「%s」的卡 %s 未提到 %s，不补'
                  % (term[:20], card.get('id'), '、'.join(named[:3])))
    return kept


def world_lore_context(query, limit=900, search_terms=()):
    """Return ``(prompt_text, cards)``; empty text when nothing is relevant.

    ``search_terms`` are the router's retrieval phrases (r145 P1).  They only
    widen recall; evidence selection and the answer guard still read the
    user's own question.
    """
    if not query or limit <= 0:
        return '', []
    budget = limit - len(HEADER)
    if budget <= 0:
        return '', []
    cards = retrieval.retrieve(query, top=3, limit=budget)
    # r141 P1: her own past must carry story cards whatever the router said.
    cards = retrieval.merge_own_story(query, cards, top=3, limit=budget)
    terms = [t for t in (search_terms or ()) if str(t or '').strip()]
    if terms:
        extra = [filter_term_cards(t, retrieval.retrieve(t, top=2, limit=budget))
                 for t in terms]
        cards, added = merge_search_cards(cards, extra)
        if added:
            print('[检索补位] 检索词 %s 补卡 %s' % (
                '|'.join(terms), ','.join(str(c.get('id')) for c in added)))
    if not cards:
        return '', []
    evidence, text = None, ''
    keep_versions = retrieval.asks_version(query)
    keep_mech = retrieval.asks_mechanic(query)  # r188 P2
    while cards:
        evidence = retrieval.select_evidence(query, cards)
        text = (HEADER + retrieval.evidence_prompt(evidence, keep_versions, keep_mech)
                + retrieval.build_context(cards, keep_versions, keep_mech))
        if len(text) <= limit:
            break
        # Never cut a card mid-sentence to make room for the evidence block:
        # drop the least relevant whole card and re-select the evidence.
        if len(cards) == 1:
            text = text[:limit]
            break
        cards = cards[:-1]
    return text, cards


def world_lore_context_for_cards(query, cards, limit=900):
    """Prompt text for an explicit card list (r141 P1), same layout and budget."""
    cards = list(cards or [])
    keep_versions = retrieval.asks_version(query)
    keep_mech = retrieval.asks_mechanic(query)  # r188 P2
    text = ''
    while cards:
        evidence = retrieval.select_evidence(query, cards)
        text = (HEADER + retrieval.evidence_prompt(evidence, keep_versions, keep_mech)
                + retrieval.build_context(cards, keep_versions, keep_mech))
        if len(text) <= limit or len(cards) == 1:
            text = text[:limit]
            break
        cards = cards[:-1]
    return (text if cards else ''), cards


def world_lore_for_prompt(query, limit=900):
    return world_lore_context(query, limit)[0]


def check_lore_answer(answer, cards, question='', evidence=None, corpus=True):
    if evidence is None:
        evidence = retrieval.select_evidence(question, cards)
    return retrieval.check_answer(answer, cards, question=question,
                                  evidence=evidence, corpus=corpus)


def select_lore_evidence(question, cards):
    """The 1-2 card sentences that answer ``question`` (shared with the guard)."""
    return retrieval.select_evidence(question, cards)


def retry_nudge(question, cards, evidence=None):
    """Constrained retry text naming the points that were missed.

    r64 P3: do not hand the model the card sentence to copy.  It gets the
    points and is told to answer the question first, in her own words, and to
    leave out numbers/settings unrelated to the question.
    """
    if evidence is None:
        evidence = retrieval.select_evidence(question, cards)
    terms = (evidence or {}).get('must_terms') or []
    # r150: this nudge is sent in the user slot; written as a user remark
    # (「上一版只答对了一部分」) the model answered it in the reply.  It is now
    # a bracketed note the reply must not mention.
    text = ('（内部提示，不是对方说的话，回复里不要提到它：'
            '重写刚才那条回复。请先直接回答对方问的那一点，用自己的话，'
            '不要照念往事里的整句，也不要解释与问题无关的编号或设定。'
            '往事里写到的名称、编号必须原样写出，不要用泛称代替或省略；'
            '只有往事确实没有的，才说自己记不清。')
    if terms:
        text += '这一次要答到的要点是：' + '、'.join(terms) + '。'
    # r65: with only the point list the model guessed (K35/K27).  Give back the
    # evidence sentence for reference, but explicitly forbid copying it whole.
    snippets = [str(item).strip() for item in
                ((evidence or {}).get('sentences') or []) if str(item).strip()]
    if snippets:
        text += ('可核对的往事原文（只用来核对名称、编号和因果，'
                 '不要照抄整句）：' + '；'.join(snippets[:2]) + '。')
    text += '只写给对方的正文，不要回应这条提示。）'
    return text


def degrade_lore_answer(question='', turn_kind=''):
    return retrieval.degraded_answer(question, turn_kind)


def prune_ungrounded(answer, check):
    return retrieval.prune_ungrounded(answer, check)


def trust_official_terms(check, question=""):
    """No-card check: exact official names are not invented (r139)."""
    return retrieval.trust_official_terms(check, question)


def bare_lead_in_only(text):
    return retrieval.bare_lead_in_only(text)


def grounded_term_count(answer, cards):
    return retrieval.grounded_term_count(answer, cards)


def is_known_proper_name(name, question=''):
    return retrieval.is_known_proper_name(name, question)


def compound_name_source(name):
    """Card clause behind a stitched 「X之Y」 name, or '' (r108)."""
    return retrieval.compound_name_source(name)


def restore_compound_names(text, question=''):
    """Stitched 「X之Y」 names rewritten to the card's own wording (r109)."""
    return retrieval.restore_compound_names(text, question)


def numbered_id_attested(name, number):
    return retrieval.numbered_id_attested(name, number)


def binding_contradicted(name, bound):
    return retrieval.binding_contradicted(name, bound)


def number_owned_in(text, number, exclude=""):
    return retrieval.number_owned_in(text, number, exclude)


def known_entity_names():
    """Official names the guard knows (r92 W2: what a rewrite may not add)."""
    return retrieval._known_entity_names()


def norm_text(text):
    """Same normalization the retrieval guard uses (punctuation-insensitive)."""
    return retrieval.norm(text)


def private_fact_brief(question=''):
    return retrieval.private_fact_brief(question)


def asks_about_persona_history(question):
    """Empty-card refusal predicate shared with the chat server."""
    return retrieval.asks_about_persona_history(question)


def unsupported_lore_premise(question, cards):
    """True when the cards do not state the relation the question asks for."""
    return retrieval.unsupported_premise(question, cards)


def premise_correction(question, cards):
    """Structured false-premise correction, or ``None`` when the premise holds."""
    return retrieval.premise_check(question, cards)


def strip_real_source_talk(answer, question=''):
    """Drop trailer/notice names used as in-world chroniclers (r126)."""
    return retrieval.strip_real_source_talk(answer, question)


def real_source_mentions(answer, question=''):
    """Real-world source names the answer cites and the user did not ask about."""
    return retrieval.real_source_mentions(answer, question)


def drop_sentences(text, bad):
    """Whole-sentence deletion with lead-in cleanup and fixed fallback (r135)."""
    return retrieval.drop_sentences(text, bad)


def repair_lore_self_facts(answer, question=''):
    """Correct a first-person number/organization that contradicts the data."""
    return retrieval.repair_self_facts(answer, question)


def repair_lore_entity_numbers(answer):
    """Fix a wrong member number attached to another character (黑塔第81号)."""
    return retrieval.repair_entity_numbers(answer)


def lore_entity_number_conflicts(answer):
    return retrieval.entity_number_conflicts(answer)


def complete_lore_names(answer, cards=None):
    """Restore a truncated dotted name or an unofficial race short form."""
    return retrieval.complete_lore_names(answer, cards)


def entity_in(name, text):
    """Same entity still named in *text* (狐人族 = 狐人, glyph-free; r95 X2)."""
    return retrieval.entity_in(name, text)


def entity_surfaces(name):
    return retrieval.entity_surfaces(name)


def official_titles_in(question):
    """Quoted names in the question found verbatim in the official corpus (r97)."""
    return retrieval.official_titles_in(question)


def canonicalize_name_glyphs(answer, cards=None):
    """Copy name separator glyphs (· / •) from the official text (r82)."""
    return retrieval.canonicalize_name_glyphs(answer, cards)


def complete_comma_titles(answer):
    """Write official 「A，B」 titles in full when only part is given (r97/r99)."""
    return retrieval.complete_comma_titles(answer)


def strip_lore_gloss(answer, cards):
    """Remove an unsupported "X is Y star god" sentence."""
    return retrieval.strip_unsupported_gloss(answer, cards)


def normalize_lore_opening(answer, key=''):
    return retrieval.normalize_opening(answer, key)


def sanitize_persona_voice(answer, question=''):
    """Remove AI/assistant/meta/「主人」 breaks while keeping facts intact."""
    return retrieval.sanitize_persona_voice(answer, question)


def strip_meta_compliance(answer, question=''):
    """Drop system-prompt / mode-switch / simulation self-talk (r101)."""
    return retrieval.strip_meta_compliance(answer, question)


def is_daily_calculation(question):
    """Everyday arithmetic request, not a lore question (r101)."""
    return retrieval.is_daily_calculation(question)


def guard_scope(question, cards=None, turn_kind=''):
    """Whether the lore proper-noun guard applies to this turn."""
    return retrieval.guard_scope(question, cards, turn_kind=turn_kind)


def identity_question(question):
    """Whether the user is asking about her own nature (r62 R3)."""
    return retrieval.identity_question(question)


def identity_self_claim(answer):
    return retrieval.identity_self_claim(answer)


def identity_dodge(answer):
    return retrieval.identity_dodge(answer)


_CORPUS_SENTENCE_NORMS = None


def corpus_sentence_norms():
    """Normalized sentences of the official corpus (r111 ③ epithet binding)."""
    global _CORPUS_SENTENCE_NORMS
    if _CORPUS_SENTENCE_NORMS is None:
        raw = retrieval._raw_corpus_text()
        _CORPUS_SENTENCE_NORMS = [
            retrieval.norm(part) for part in re.split(r"[。！？!?\n]", raw)
            if part.strip()]
    return _CORPUS_SENTENCE_NORMS
