"""Deterministic proper-noun audit for evaluation answers (r82).

The r80 check only looked up 「」-quoted strings in the corpus, so it could
not see a wrong separator glyph (「终末视界·飞跃开拓」 vs the official
「终末视界•飞跃开拓」) or an unquoted misspelling.  This audit reports, per
answer:

* ``glyph``         a name separator differing from the official glyph;
* ``missing_sep``   a dotted official name written without its separator;
* ``near_miss``     a 3+ character span one substitution away from an official
                    name and not itself attested in the corpus (错写);
* ``quoted_unknown`` a 「」-quoted name attested neither in the corpus nor in
                    the question (possible 编造, needs a human look).

It never decides grading on its own: the tester reads every flagged item.

Usage::

    python scripts/persona_noun_audit.py answers.json [more.jsonl ...] \
        --out test-logs/noun-audit.json

Input may be JSON or JSONL; every object holding an ``answer``/``reply``/
``response`` string is audited (``id``/``qid`` and ``question`` are used when
present).
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import persona_retrieval as pr  # noqa: E402

ANSWER_KEYS = ("answer", "reply", "response")
ID_KEYS = ("id", "qid", "case_id")
QUESTION_KEYS = ("question", "user", "prompt", "q")
# r85: the term tables also carry everyday words; as "official names" they
# produced near-miss noise (亲爱的、数据、生命、研究).  Names never end in a
# particle, and these ordinary words are not names.
COMMON_WORDS = frozenset("""
亲爱的 数据 生命 研究 研究员 实验 实验室 科学 科学家 宇宙 世界 星球 文明 生物
时间 空间 记忆 梦境 故事 朋友 孩子 母亲 父亲 家人 老师 学生 问题 答案 东西
事情 时候 地方 今天 明天 昨天 现在 过去 未来 自己 我们 你们 他们 她们 什么
""".split())
_QUOTED_RE = re.compile(r"「([^」\n]{2,16})」")
_LEXICON = None


def _runtime_keywords():
    """``keywords`` lists of the runtime lore cards (official names)."""
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "data" / "world_lore_runtime.json"
    found = set()

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "keywords" and isinstance(value, list):
                    found.update(str(v).strip() for v in value if str(v).strip())
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    try:
        walk(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()
    # Keywords also hold search phrases (「平时喜欢什么」「翡翠在公司」); keep
    # only name-like entries.
    return {k for k in found if not _KEYWORD_PHRASE_RE.search(k)
            and k not in _KEYWORD_COMMON}


_KEYWORD_PHRASE_RE = re.compile(
    r"的|在|什么|喜欢|前往|建议|结局|提议|落败|会谈|身份|房间|[，,]")
_KEYWORD_COMMON = {"兴趣", "刺绣"}


def build_lexicon():
    """Official names: term tables plus 「」-quoted names in the source files."""
    global _LEXICON
    if _LEXICON is None:
        pr.load_cards()
        names = {str(t) for t in pr._guard_terms()} | {str(t) for t in pr._exact_terms()}
        # r90 R11: 「格拉默」 is only an unquoted runtime-card keyword, so the
        # voice check had no name to compare and passed 「格拉木」 silently.
        names |= _runtime_keywords()
        for match in _QUOTED_RE.finditer(pr._raw_corpus_text()):
            value = match.group(1).strip()
            if value and not re.search(r"[，。！？；：,.!?;:\s]", value):
                names.add(value)
        _LEXICON = sorted((n for n in names if len(pr.norm(n)) >= 2
                           and n not in COMMON_WORDS
                           and not re.search(r"[的了着呢吧吗]$", n)),
                          key=len, reverse=True)
    return _LEXICON


def _attested(span, question=""):
    value = pr.norm(span)
    return bool(value) and (value in pr._corpus_text()
                            or value in pr.norm(pr._raw_corpus_text())
                            or value in pr.norm(question))


def audit_answer(answer, question="", cards=None):
    text = str(answer or "")
    issues = []
    fixed = pr.canonicalize_name_glyphs(text, cards)
    if fixed != text:
        for index, (a, b) in enumerate(zip(text, fixed)):
            if a != b:
                lo, hi = max(0, index - 6), index + 7
                issues.append({"kind": "glyph", "text": text[lo:hi],
                               "expected": fixed[lo:hi],
                               "detail": "U+%04X→U+%04X" % (ord(a), ord(b))})
    sep_re = pr._NAME_SEP_RE
    for name in build_lexicon():
        if not sep_re.search(name):
            continue
        bare = sep_re.sub("", name)
        if len(bare) >= 3 and bare in text:
            issues.append({"kind": "missing_sep", "text": bare, "expected": name})
    # r96 N29: only the tail of 「此刻，将群星付之一笑」 was written; the tail
    # is a substring of the official title, so the quoted check passed it.
    for title in pr.truncated_titles(text):
        head, tail = pr.comma_titles()[title]
        shown = tail if tail in text else head
        issues.append({"kind": "truncated", "text": shown, "expected": title})
    compact = text
    seen = set()
    for name in build_lexicon():
        size = len(name)
        if size < 3 or sep_re.search(name) or name in compact:
            continue
        for start in range(0, len(compact) - size + 1):
            span = compact[start:start + size]
            if span in seen or not re.fullmatch(r"[一-鿿A-Za-z0-9]+", span):
                continue
            diff = sum(1 for a, b in zip(span, name) if a != b)
            if diff == 1:
                if _attested(span, question):
                    continue
                seen.add(span)
                issues.append({"kind": "near_miss", "text": span, "expected": name})
    for match in _QUOTED_RE.finditer(text):
        value = match.group(1).strip()
        if not _attested(value, question):
            issues.append({"kind": "quoted_unknown", "text": value, "expected": ""})
    return issues


def _record_id(record):
    return next((str(record[k]) for k in ID_KEYS if record.get(k) is not None), "")


def _record_question(record):
    return next((str(record[k]) for k in QUESTION_KEYS
                 if isinstance(record.get(k), str)), "")


def _iter_records(payload, parent_id="", top=None):
    """Yield (record_id, top_record_id, question, answer).

    r85: nested multi-turn records (``{"id": "H01", "turns": [{...}]}``)
    lost the parent id, so every turn printed an empty id.  A turn now gets
    ``H01.t3`` and keeps the top-level id for per-case counting.
    """
    if isinstance(payload, dict):
        own_id = _record_id(payload) or parent_id
        top_id = top if top is not None else own_id
        answer = next((payload[k] for k in ANSWER_KEYS
                       if isinstance(payload.get(k), str)), None)
        if answer is not None:
            yield own_id, top_id, _record_question(payload), answer
        for key, value in payload.items():
            if isinstance(value, list):
                for index, item in enumerate(value, 1):
                    child = "%s.t%d" % (own_id, index) if own_id else ""
                    yield from _iter_records(item, child, top_id)
            elif isinstance(value, dict):
                yield from _iter_records(value, own_id, top_id)
    elif isinstance(payload, list):
        for item in payload:
            yield from _iter_records(item, parent_id, top)


def load_records(path):
    raw = Path(path).read_text(encoding="utf-8")
    try:
        payloads = [json.loads(raw)]
    except ValueError:
        payloads = [json.loads(line) for line in raw.splitlines() if line.strip()]
    for payload in payloads:
        # A JSON array file holds one record per element, like JSONL.
        items = payload if isinstance(payload, list) else [payload]
        for item in items:
            for rid, top_id, question, answer in _iter_records(item):
                yield rid, top_id, question, answer


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("inputs", nargs="+")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    rows, counts, records = [], {}, set()
    for path in args.inputs:
        for rid, top_id, question, answer in load_records(path):
            issues = audit_answer(answer, question)
            for issue in issues:
                counts[issue["kind"]] = counts.get(issue["kind"], 0) + 1
            records.add((str(path), top_id or rid or str(len(rows))))
            rows.append({"file": str(path), "id": rid, "record": top_id,
                         "issues": issues})
    flagged = [row for row in rows if row["issues"]]
    if args.out:
        Path(args.out).write_text(json.dumps({"records": len(records),
                                              "answers": len(rows),
                                              "lexicon": len(build_lexicon()),
                                              "counts": counts,
                                              "flagged": flagged},
                                             ensure_ascii=False, indent=1),
                                  encoding="utf-8")
    print("records=%d answers=%d flagged=%d counts=%s" % (
        len(records), len(rows), len(flagged), counts))
    for row in flagged[:20]:
        print(row["id"] or row["file"], [(i["kind"], i["text"], i["expected"])
                                         for i in row["issues"]][:4])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
