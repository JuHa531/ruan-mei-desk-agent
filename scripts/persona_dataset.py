# -*- coding: utf-8 -*-
r"""
阮·梅回答习惯数据生成器。

只做三件事：
  1. 校验原始语料、行为练习和封存验收题的字段与出处；
  2. 按 scene_id 切开训练/验收，拒绝同场景和近似题目；
  3. 生成可交给 train_qlora.py 的训练集与可复核的 manifest。

另外生成官方知识续写集（train_official_v1.jsonl）：角色故事原文 + 已核验世界观
摘要，交给 train_qlora.py --data2；它不是问答对，封存题问句由 official_audit()
拦在门外。训练脚本会把每行包成「资料指令 + 原文作为回答」，因此官方知识不会
连带关闭对话的回答段掩码。

用法：
    python scripts/persona_dataset.py build
    python scripts/persona_dataset.py stats
    python scripts/persona_dataset.py verify

默认输出在 work/persona-20261112/build/（work/ 已被 .gitignore 排除）。
"""

import argparse
import hashlib
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PERSONA_DIR = ROOT / "data" / "persona"
DEFAULT_OUT = ROOT / "work" / "persona-20261112" / "build"
REACTIONS = ROOT / "data" / "ruanmei_reaction_examples.jsonl"
MODELFILE = ROOT / "ruanmei.Modelfile"
STORY_FILE = ROOT / "data" / "阮梅角色故事.md"
WORLD_LORE_FILE = ROOT / "data" / "world_lore.json"
# 「先答 → 只给反馈 → 重答」人工复核后的产物。它是 build 的正式输入之一：
# 以前 review 只写文件、没有任何消费方，扩量通道实际是断的。
FEEDBACK_FILE = ROOT / "work" / "persona-20261112" / "feedback" / "train_feedback_v1.jsonl"


ADDRESS = "亲爱的"

CATEGORIES = ("研究说明", "日常关怀", "克制调侃", "世界观问答")
TRAIN_CATEGORIES = ("研究说明", "日常关怀", "克制调侃")
VOICE_CATEGORIES = ("研究说明", "日常关怀", "克制调侃")
KINDS = ("quote", "narration", "fact", "rule")

# 历史清单默认沿用 v1。训练与盲评可以共用清单记录的其他版本。
BLIND_SYSTEM_NAME = "system_blind_v1.txt"
LOCAL_OFFICIALITY = "local_interpretation"

# 这几条既有反应示例直接复述了封存场景的答案，保留会让对应验收题失真。
# 只排除与 story_02 / story_04 事实答案重叠的条目；日常语气的近似练习不算泄漏。
EXCLUDED_REACTIONS = {
    "CR06": "复述 story_02 父母去世与重造面容的答案",
    "CR10": "复述 story_04 对天才俱乐部的态度",
    "CR12": "复述 story_03 研究生命本质的答案",
    "CR13": "复述世界观问答里星神与命途的定义",
    "CR14": "复述 story_04 对黑塔的评价",
}


class PersonaDataError(Exception):
    """数据不满足切分、出处或泄漏约束。"""


def read_json(path):
    path = Path(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PersonaDataError("读不到 %s：%s" % (path, exc))
    except ValueError as exc:
        raise PersonaDataError("%s 不是合法 JSON：%s" % (path, exc))


def read_jsonl(path):
    path = Path(path)
    rows = []
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise PersonaDataError("读不到 %s：%s" % (path, exc))
    for lineno, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise PersonaDataError("%s 第 %d 行不是合法 JSON：%s" % (path, lineno, exc))
        if not isinstance(row, dict):
            raise PersonaDataError("%s 第 %d 行不是对象" % (path, lineno))
        rows.append(row)
    return rows


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def relpath(path):
    try:
        return str(Path(path).resolve().relative_to(ROOT))
    except ValueError:
        return str(Path(path).resolve())


def norm(text):
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", str(text or "")).casefold()


def shingles(text, n=10):
    value = norm(text)
    if len(value) < n:
        return set()
    return {value[i:i + n] for i in range(len(value) - n + 1)}


def similar(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def require(condition, message):
    if not condition:
        raise PersonaDataError(message)


def blind_system(base=PERSONA_DIR, system_path=None):
    """训练行与盲评 run 共用的 system。

    只允许身份与语气。官方事实、亲历和成稿示例会直接构成部分封存题的
    参考答案，所以这里用结构标记把它们挡在盲评提示之外——这正是
    「训练时不直接给正确回答」的前提。
    """
    path = Path(system_path) if system_path else Path(base) / BLIND_SYSTEM_NAME
    try:
        text = path.read_text(encoding="utf-8-sig").strip()
    except OSError as exc:
        raise PersonaDataError("读不到训练/盲评共用的 system：%s（%s）" % (path, exc))
    require(text, "%s 是空的" % path)
    for marker in ("【亲历】", "【设定】", "【示例】"):
        require(marker not in text,
                "%s 里出现 %s：盲评 system 不能带官方事实或成稿示例" % (path, marker))
    return text


def system_digest(text):
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


# 兼容旧调用点（persona_feedback 等）；数据文件缺失时置空，由实际使用处报错。
try:
    SYSTEM_BRIEF = blind_system()
except PersonaDataError:
    SYSTEM_BRIEF = ""


def _contained_ratio(text, grams):
    """text 的 10 字片段有多大比例原样出现在给定片段集合里。"""
    parts = shingles(text)
    if not parts:
        return 0.0
    return len(parts & grams) / float(len(parts))


def _is_official(row):
    return row.get("officiality") != LOCAL_OFFICIALITY


def story_sections(path=STORY_FILE):
    """把 data/阮梅角色故事.md 按「## 小节」切成官方原文段落。

    这里读的是官方角色故事原文，不是评测参考摘句。段落整体作为「续写式」
    训练材料（train_qlora.py 的 {"text": ...} 格式），不构成「问 → 答」对，
    因此不会把哪一道验收题的答案直接递给模型。
    """
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise PersonaDataError("读不到官方角色故事：%s（%s）" % (path, exc))
    sections, title, lines = [], "", []

    def flush():
        body = "\n".join(lines).strip()
        if title and body:
            sections.append({"title": title, "text": "## %s\n%s" % (title, body)})

    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            flush()
            title = stripped[3:].strip()
            lines = []
        elif stripped.startswith(">"):
            continue
        elif title and stripped:
            lines.append(stripped)
    flush()
    require(sections, "%s 里没有解析到任何角色故事小节" % path)
    return sections


def world_lore_texts(path=WORLD_LORE_FILE):
    """把已核验的世界观摘要转成续写式训练文本。"""
    path = Path(path)
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise PersonaDataError("读不到世界观资料：%s（%s）" % (path, exc))
    except ValueError as exc:
        raise PersonaDataError("%s 不是合法 JSON：%s" % (path, exc))
    entries = doc.get("entries") if isinstance(doc, dict) else None
    require(isinstance(entries, list) and entries, "%s 里没有 entries" % path)
    rows = []
    for index, entry in enumerate(entries, 1):
        require(isinstance(entry, dict), "世界观条目 %d 不是对象" % index)
        title = str(entry.get("title") or "").strip()
        summary = str(entry.get("summary") or "").strip()
        require(title and summary, "世界观条目 %d 缺少 title/summary" % index)
        rows.append({
            "id": "OFF-LORE-%02d" % index,
            "kind": "official_lore",
            "title": title,
            "text": "%s：%s" % (title, summary),
            "sources": entry.get("sources") or [],
            "source": relpath(path),
            "locator": "%s#%s" % (relpath(path), title),
        })
    return rows


def _apply_official_paraphrases(rows, paraphrase_path, corpus_by_id):
    """把会被验收参考逐字命中的句子换成同义改写。

    训练文本仍来自官方故事与已核验摘要，但不再原样包含封存参考句；
    改写只做定向替换，找不到原文就报错，避免静默漏改。
    """
    doc = read_json(paraphrase_path)
    spec = doc.get("replacements") if isinstance(doc, dict) else None
    require(isinstance(spec, dict) and spec, "%s 里没有 replacements" % paraphrase_path)
    texts = [str(row.get("text") or "") for row in rows]
    applied = []
    for rid, value in spec.items():
        require(rid in corpus_by_id, "改写表引用了不存在的参考 id：%s" % rid)
        pairs = value if isinstance(value, list) else [value]
        for pair in pairs:
            if isinstance(pair, dict):
                old = str(pair.get("old") or "")
                new = str(pair.get("new") or "")
            else:
                old = str(corpus_by_id[rid].get("text") or "")
                new = str(pair or "")
            require(old and new, "改写表 %s 缺 old/new" % rid)
            hit = False
            for index, text in enumerate(texts):
                if old in text:
                    texts[index] = text.replace(old, new, 1)
                    hit = True
                    break
            require(hit, "改写表 %s 的原文没有出现在官方训练文本里：%s" % (rid, old[:40]))
            applied.append(rid)
    for row, text in zip(rows, texts):
        row["text"] = text
    return applied


def official_paraphrase_file(base):
    current = Path(base) / "official_paraphrases_v2.json"
    return current if current.is_file() else current.with_name("official_paraphrases_v1.json")


def has_encoding_damage(text):
    compact = "".join(text.split())
    return "\ufffd" in text or ("????" in compact and compact.count("?") * 2 >= len(compact))


def official_texts(base=PERSONA_DIR, paraphrase_path=None, supplement_path=None):
    """官方知识训练集：角色故事原文 + 已核验世界观摘要。

    返回 (rows, meta)。这些行只写 text，交给 train_qlora.py --data2 做续写式
    训练；封存题的 prompt 一律不得出现在这里，由 official_audit() 拦截。
    若存在释义表，则定向改写会被参考逐字命中的句子：
    事实仍来自官方文本，但不把封存答案原句直接交给模型。
    """
    story = story_sections()
    lore = world_lore_texts()
    rows = []
    for index, section in enumerate(story, 1):
        rows.append({
            "id": "OFF-STORY-%02d" % index,
            "kind": "official_story",
            "title": section["title"],
            "text": section["text"],
            "sources": ["character_story"],
            "source": relpath(STORY_FILE),
            "locator": "%s#%s" % (relpath(STORY_FILE), section["title"]),
        })
    rows.extend(lore)
    meta = {"story_sections": len(story), "world_entries": len(lore),
            "paraphrased_references": 0, "paraphrase_path": ""}
    candidate = Path(paraphrase_path) if paraphrase_path else official_paraphrase_file(base)
    if candidate.is_file():
        corpus = {row["id"]: row for row in
                  read_jsonl(Path(base) / "corpus_v1.jsonl")}
        applied = _apply_official_paraphrases(rows, candidate, corpus)
        meta["paraphrased_references"] = len(applied)
        meta["paraphrase_path"] = relpath(candidate)
    if supplement_path:
        supplement = read_json(supplement_path)
        validate_sources(supplement)
        entries = supplement.get("entries")
        require(isinstance(entries, list) and entries, "补充资料缺少 entries")
        seen = {row["id"] for row in rows}
        for entry in entries:
            require(isinstance(entry, dict), "补充资料条目必须是对象")
            rid, title, summary = (entry.get(key) for key in ("id", "title", "summary"))
            require(all(isinstance(value, str) and value.strip() for value in (rid, title, summary)),
                    "补充资料条目缺少 id/title/summary")
            for field in ("title", "summary", "scene_prompt"):
                value = entry.get(field)
                if isinstance(value, str):
                    require(not has_encoding_damage(value), "补充资料 %s 的 %s 疑似转码损坏" % (rid, field))
            require(rid not in seen, "补充资料 id 重复：%s" % rid)
            source_id = entry.get("source_id")
            source = supplement["sources"].get(source_id) if isinstance(source_id, str) else None
            require(source and source.get("officiality") == "official_summary"
                    and str(source.get("url") or "").startswith("https://"),
                    "补充资料 %s 缺少可核验的官方开发者资料链接" % rid)
            for field in ("kind", "locator"):
                value = source[field]
                require(isinstance(value, str) and not has_encoding_damage(value),
                        "补充资料来源 %s 的 %s 无效或疑似转码损坏" % (source_id, field))
            seen.add(rid)
            row = {"id": rid, "title": title, "text": "%s：%s" % (title, summary),
                   "source": source["url"], "locator": source["locator"]}
            if "scene_prompt" in entry:
                prompt = entry["scene_prompt"]
                require(isinstance(prompt, str) and prompt.strip(),
                        "补充资料 %s 的 scene_prompt 必须是非空字符串" % rid)
                row["scene_prompt"] = prompt.strip()
            rows.append(row)
        meta["world_entries"] += len(entries)
    return rows, meta


def official_audit(holdout, corpus_by_id, official_rows):
    """审计官方训练集，拦截封存题面与完整参考原文。

    prompt_hits 必须为空——只要哪道验收题的问句原样或近乎原样进了训练文本，
    模型就有机会把「问题 + 答案」一起背下来，验收会变成抄写。判定用两种
    硬信号：规范化后整句包含，或与某个官方句子相似度 >= 0.9。刻意不用
    n 字片段：像「雅利洛-VI和仙舟罗浮」这种专名，本来就会同时出现在问句和
    世界观资料里，用片段会把正常训练材料误判成泄漏。
    参考原文的部分重合仅供复核。完整原文以规范化字符串检查，
    短于十字的引文也参与检查。
    """
    texts = [str(row.get("text") or "") for row in official_rows]
    instructions = [row["instruction"] for row in official_rows if row.get("instruction")]
    audited_texts = texts + instructions
    text = "\n".join(audited_texts)
    normalized_rows = [norm(value) for value in audited_texts]
    grams = {gram for value in audited_texts for gram in shingles(value)}
    text_norm = norm(text)
    sentences = [part for part in re.split(r"[。！？\n]+", text) if part.strip()]

    prompt_hits = []
    for item in holdout:
        prompt = str(item.get("prompt") or "")
        prompt_norm = norm(prompt)
        if prompt_norm and prompt_norm in text_norm:
            prompt_hits.append({"id": item["id"], "reason": "问句原文出现在训练文本里"})
            continue
        best, matched = 0.0, ""
        if prompt_norm:
            for sentence in sentences:
                score = similar(prompt, sentence)
                if score > best:
                    best, matched = score, sentence
        if best >= 0.9:
            prompt_hits.append({
                "id": item["id"],
                "reason": "问句与官方句子近乎重复（相似度 %.2f）" % best,
                "closest": matched[:80],
            })

    exposure, verbatim_hits = [], []
    for item in holdout:
        refs = []
        for ref in item["reference_ids"]:
            reference = corpus_by_id[ref]["text"]
            normalized_ref = norm(reference)
            complete = bool(normalized_ref) and any(
                normalized_ref in value for value in normalized_rows)
            if complete:
                verbatim_hits.append({"id": item["id"], "reference_id": ref})
            ratio = 1.0 if complete else _contained_ratio(reference, grams)
            if ratio > 0:
                refs.append({"reference_id": ref, "verbatim_ratio": round(ratio, 3)})
        if refs:
            exposure.append({"id": item["id"], "references": refs})

    return {
        "passed": not prompt_hits and not verbatim_hits,
        "rows": len(official_rows),
        "chars": sum(map(len, texts)),
        "prompt_hits": prompt_hits,
        "verbatim_reference_hits": verbatim_hits,
        "reference_exposure": exposure,
        "exposed_questions": len(exposure),
        "checked": len(holdout),
        "note": "封存问句与完整参考原文触发拦截，部分文字重合供复核。",
    }


def audit_system(rows, corpus_by_id, system_text):
    """审计一份 system 提示里已经带了哪些验收题的答案材料。

    分两类记录，因为两类材料的性质不同：
      - 官方原文/官方事实重合：这就是泄漏。盲评 system 必须为 0。
      - 本机人设规则（officiality=local_interpretation）重合：人设本来就要
        写表达与关怀规则，这类重合是预期的，只作记录。
    10 字片段重合是逐字复述的硬信号；已知事实与某一行相似度 >=0.6 是
    改写复述的复核线索，需要人工判断。
    """
    grams = shingles(system_text)
    normalized_system = norm(system_text)
    lines = [line.strip() for line in system_text.splitlines() if line.strip()]
    ref_all, ref_official, fact_all, fact_official = [], [], [], []
    for item in rows:
        official_refs = {ref for ref in item["reference_ids"]
                         if _is_official(corpus_by_id[ref])}
        hits, official_hits = [], []
        for ref in item["reference_ids"]:
            reference = corpus_by_id[ref]["text"]
            normalized_ref = norm(reference)
            ratio = (1.0 if normalized_ref and normalized_ref in normalized_system
                     else _contained_ratio(reference, grams))
            if ratio <= 0:
                continue
            entry = {
                "reference_id": ref,
                "officiality": corpus_by_id[ref].get("officiality", ""),
                "verbatim_ratio": round(ratio, 3),
            }
            hits.append(entry)
            if ref in official_refs:
                official_hits.append(entry)
        if hits:
            ref_all.append({"id": item["id"], "references": hits})
        if official_hits:
            ref_official.append({"id": item["id"], "references": official_hits})

        facts, official_facts = [], []
        for fact in item["known_facts"]:
            best, line = 0.0, ""
            for candidate in lines:
                score = similar(fact, candidate)
                if score > best:
                    best, line = score, candidate
            if best < 0.6:
                continue
            entry = {
                "fact": fact,
                "best_similarity": round(best, 3),
                "closest_line": line[:80],
            }
            facts.append(entry)
            if official_refs:
                official_facts.append(entry)
        if facts:
            fact_all.append({"id": item["id"], "known_facts": facts})
        if official_facts:
            fact_official.append({"id": item["id"], "known_facts": official_facts})

    return {
        "system_chars": len(system_text),
        "system_sha256": system_digest(system_text),
        "checked": len(rows),
        "reference_overlap": ref_all,
        "official_reference_overlap": ref_official,
        "known_fact_overlap": fact_all,
        "official_fact_overlap": fact_official,
        "thresholds": {
            "verbatim_shingle": 10,
            "fact_similarity": 0.6,
            "official_excludes": LOCAL_OFFICIALITY,
        },
        "note": ("official_* 是官方原文/官方事实的重合，盲评 system 必须为空；"
                 "reference_overlap/known_fact_overlap 还包含本机人设规则的重合，"
                 "那类是人设本身需要的，只作记录。10 字片段是逐字信号，"
                 "相似度 >=0.6 只是改写复述的复核线索。"),
    }


def validate_sources(doc):
    require(isinstance(doc, dict), "sources_v1.json 必须是对象")
    require(isinstance(doc.get("sources"), dict) and doc["sources"], "sources 不能为空")
    for key, item in doc["sources"].items():
        require(isinstance(item, dict), "来源 %s 不是对象" % key)
        require(item.get("kind"), "来源 %s 缺少 kind" % key)
        require(item.get("locator"), "来源 %s 缺少 locator" % key)
        require(item.get("officiality"), "来源 %s 缺少 officiality" % key)


def validate_corpus(rows, sources_doc):
    seen = set()
    source_ids = set(sources_doc["sources"])
    for row in rows:
        rid = row.get("id")
        require(rid and rid not in seen, "语料 id 缺失或重复：%r" % rid)
        seen.add(rid)
        require(row.get("kind") in KINDS, "语料 %s 的 kind 不合法" % rid)
        require(row.get("scene_id"), "语料 %s 缺少 scene_id" % rid)
        require(row.get("text"), "语料 %s 缺少 text" % rid)
        require(row.get("source_id") in source_ids, "语料 %s 的来源 %r 未登记" % (rid, row.get("source_id")))
        require(isinstance(row.get("trainable"), bool), "语料 %s 的 trainable 不是布尔值" % rid)
        if row.get("trainable"):
            require(row.get("kind") == "quote", "只有 quote 可直接进回答训练：%s" % rid)
            require(row.get("context"), "可训练 quote %s 缺少情境 context" % rid)


def validate_drills(rows, *, require_base_counts=True, max_address_ratio=None):
    seen = set()
    counts = {name: 0 for name in TRAIN_CATEGORIES}
    address_count = 0
    for row in rows:
        rid = row.get("id")
        require(rid and rid not in seen, "练习 id 缺失或重复：%r" % rid)
        seen.add(rid)
        require(row.get("category") in TRAIN_CATEGORIES, "练习 %s 的类目不在三类中" % rid)
        counts[row["category"]] += 1
        require(row.get("scene_id"), "练习 %s 缺少 scene_id" % rid)
        require(row.get("instruction"), "练习 %s 缺少 instruction" % rid)
        require(row.get("output"), "练习 %s 缺少 output" % rid)
        if str(row["output"]).startswith(ADDRESS):
            address_count += 1
        require("！" not in str(row["output"]) and "!" not in str(row["output"]), "练习 %s 出现感叹号" % rid)
        require(row.get("reviewed") is True, "练习 %s 尚未标记 reviewed" % rid)
    if max_address_ratio is not None and rows:
        ratio = address_count / float(len(rows))
        require(ratio <= max_address_ratio,
                "「亲爱的」开头占比 %.0f%% 超过上限 %.0f%%"
                % (ratio * 100, max_address_ratio * 100))
    if require_base_counts:
        for name, count in counts.items():
            require(count == 10, "练习类目 %s 应为 10 条，实际 %d" % (name, count))


def validate_holdout(rows, corpus_rows):
    require(len(rows) == 40, "封存题应为 40 条，实际 %d" % len(rows))
    seen = set()
    corpus_ids = {row["id"] for row in corpus_rows}
    counts = {name: 0 for name in CATEGORIES}
    for row in rows:
        rid = row.get("id")
        require(rid and rid not in seen, "封存题 id 缺失或重复：%r" % rid)
        seen.add(rid)
        require(row.get("category") in CATEGORIES, "封存题 %s 的类目不合法" % rid)
        counts[row["category"]] += 1
        for key in ("scene_id", "prompt", "reference_kind"):
            require(row.get(key), "封存题 %s 缺少 %s" % (rid, key))
        for key in ("known_facts", "must_not_claim", "reference_ids"):
            require(isinstance(row.get(key), list) and row[key], "封存题 %s 的 %s 不能为空" % (rid, key))
        require(len(row["known_facts"]) >= 2, "封存题 %s 至少需要两条已知事实" % rid)
        rubric = row.get("rubric")
        require(isinstance(rubric, dict), "封存题 %s 缺少 rubric" % rid)
        for key in ("fact", "stance", "voice"):
            require(rubric.get(key), "封存题 %s 的 rubric 缺少 %s" % (rid, key))
        require(isinstance(row.get("critical"), bool), "封存题 %s 的 critical 不是布尔值" % rid)
        for ref in row["reference_ids"]:
            require(ref in corpus_ids, "封存题 %s 引用了不存在的原文 %s" % (rid, ref))
    for name, count in counts.items():
        require(count == 10, "封存题类目 %s 应为 10 条，实际 %d" % (name, count))


def validate_voice(rows):
    require(len(rows) == 15, "语音验收台词应为 15 条，实际 %d" % len(rows))
    seen = set()
    counts = {name: 0 for name in VOICE_CATEGORIES}
    for row in rows:
        rid = row.get("id")
        require(rid and rid not in seen, "语音台词 id 缺失或重复：%r" % rid)
        seen.add(rid)
        require(row.get("category") in VOICE_CATEGORIES, "语音台词 %s 的类目不合法" % rid)
        counts[row["category"]] += 1
        require(row.get("text"), "语音台词 %s 缺少 text" % rid)
        require("！" not in row["text"] and "!" not in row["text"], "语音台词 %s 出现感叹号" % rid)
        require(row.get("emotion") in ("calm", "warm", "wry"), "语音台词 %s 的情绪不合法" % rid)
    for name, count in counts.items():
        require(count == 5, "语音类目 %s 应为 5 条，实际 %d" % (name, count))


def load_bundle(base=PERSONA_DIR):
    base = Path(base)
    sources = read_json(base / "sources_v1.json")
    corpus = read_jsonl(base / "corpus_v1.jsonl")
    drills = read_jsonl(base / "drills_v1.jsonl")
    holdout = read_jsonl(base / "holdout_v1.jsonl")
    voice = read_jsonl(base / "voice_holdout_v1.jsonl")
    reactions = read_jsonl(REACTIONS)
    validate_sources(sources)
    validate_corpus(corpus, sources)
    validate_drills(drills)
    validate_holdout(holdout, corpus)
    validate_voice(voice)
    return {
        "base": base,
        "sources": sources,
        "corpus": corpus,
        "drills": drills,
        "holdout": holdout,
        "voice": voice,
        "reactions": reactions,
    }


def load_feedback(path, holdout_scenes, system_text):
    """读取人工复核后的反馈重写样本，并逐条按训练行约束校验。

    review 的候选文件可能是旧版生成的，system 里还带【示例】等答案材料；
    也可能有人手工改稿时带进感叹号、或把封存场景写回训练。这里在 build
    入口一次挡住，避免「接上消费方」反而把污染带进权重。
    """
    path = Path(path)
    if not path.exists():
        return []
    rows = read_jsonl(path)
    seen = set()
    accepted = []
    for index, row in enumerate(rows, 1):
        rid = str(row.get("id") or "").strip()
        require(rid, "反馈样本第 %d 行缺少 id" % index)
        require(rid not in seen, "反馈样本 id 重复：%s" % rid)
        seen.add(rid)
        instruction = str(row.get("instruction") or "").strip()
        require(instruction, "反馈样本 %s 缺少 instruction" % rid)
        output = str(row.get("output") or "").strip()
        require(output.startswith(ADDRESS),
                "反馈样本 %s 的最终稿没有以「%s」开头" % (rid, ADDRESS))
        require("！" not in output and "!" not in output,
                "反馈样本 %s 的最终稿出现感叹号" % rid)
        require(norm(row.get("system", "")) == norm(system_text),
                "反馈样本 %s 的 system 不是当前盲评 system（%s）" % (rid, BLIND_SYSTEM_NAME))
        scene = str(row.get("scene_id") or "").strip()
        require(scene, "反馈样本 %s 缺少 scene_id" % rid)
        require(scene not in holdout_scenes,
                "反馈样本 %s 的场景 %s 与封存题冲突" % (rid, scene))
        accepted.append({
            "id": rid,
            "category": str(row.get("category") or "反馈重写"),
            "scene_id": scene,
            "system": system_text,
            "instruction": instruction,
            "output": output,
            "source": "feedback_reviewed",
            "split": "train",
        })
    return accepted


def _train_records(bundle, holdout_scenes, feedback_rows=(), *, system_text=None):
    rows, style, skipped = [], [], []
    seen = set()
    if system_text is None:
        system_text = blind_system(bundle["base"])

    def add_record(record):
        key = norm(record["output"])
        if key in seen:
            skipped.append({"id": record["id"], "reason": "重复回答"})
            return
        seen.add(key)
        rows.append(record)

    for index, item in enumerate(bundle["reactions"], 1):
        rid = "CR%02d" % index
        if rid in EXCLUDED_REACTIONS:
            skipped.append({"id": rid, "reason": EXCLUDED_REACTIONS[rid]})
            continue
        instruction = str(item.get("instruction") or "").strip()
        output = str(item.get("output") or "").strip()
        if not instruction or not output:
            skipped.append({"id": rid, "reason": "缺少 instruction/output"})
            continue
        add_record({
            "id": rid,
            "category": "日常反应",
            "scene_id": "curated_reaction",
            "system": system_text,
            "instruction": instruction,
            "output": output,
            "source": str(item.get("source") or "curated_reaction"),
            "split": "train",
        })

    for item in bundle["drills"]:
        add_record({
            "id": item["id"],
            "category": item["category"],
            "scene_id": item["scene_id"],
            "system": system_text,
            "instruction": item["instruction"],
            "output": item["output"],
            "source": item.get("source") or "curated_drill",
            "split": "train",
        })

    for item in bundle["corpus"]:
        if not item.get("trainable") or item.get("kind") != "quote":
            continue
        if item["scene_id"] in holdout_scenes:
            skipped.append({"id": item["id"], "reason": "场景已封存"})
            continue
        output = str(item["text"]).strip()
        style.append({
            "id": item["id"],
            "scene_id": item["scene_id"],
            "text": output,
            "source_id": item["source_id"],
            "locator": item["locator"],
            "split": "train",
        })
        # 官方原句不一定以本机称呼开头。它只进语气样本：混进指令式对话会让
        # SYSTEM 里「每次回复第一句以亲爱的开头」和这条答案自相矛盾，模型会
        # 学到「有时候可以不用称呼」。宁可少一条对话，也不破坏这条习惯。
        if not output.startswith(ADDRESS):
            skipped.append({"id": item["id"], "reason": "原文不带本机称呼，只进语气样本"})
            continue
        add_record({
            "id": "SFT-" + item["id"],
            "category": "原文语气",
            "scene_id": item["scene_id"],
            "system": system_text,
            "instruction": item["context"],
            "output": output,
            "source": item["source_id"] + " / " + item["locator"],
            "split": "train",
        })

    # 反馈重写样本放在最后：它们与 drills 同属「问题 → 回答」对，必须和
    # 其他对话一样过重复、场景、泄漏三道检查（后两道在 build 里统一跑）。
    for item in feedback_rows:
        add_record(dict(item))

    return rows, style, skipped


def _check_split(rows, style, holdout, corpus_by_id):
    train_scenes = {row["scene_id"] for row in rows} | {row["scene_id"] for row in style}
    holdout_scenes = {row["scene_id"] for row in holdout}
    overlap = train_scenes & holdout_scenes
    require(not overlap, "训练与验收共用场景：%s" % ", ".join(sorted(overlap)))
    for item in holdout:
        for ref in item["reference_ids"]:
            scene = corpus_by_id[ref]["scene_id"]
            require(scene not in train_scenes,
                    "封存题 %s 的参考原文场景 %s 进了训练集" % (item["id"], scene))


def _check_leakage(rows, style, holdout, corpus_by_id):
    reference_hits, prompt_hits = [], []
    train_items = []
    for row in rows:
        train_items.append((row["id"], row.get("instruction", ""), row.get("output", "")))
    for row in style:
        train_items.append((row["id"], "", row.get("text", "")))
    train_texts = [(rid, norm(instruction), norm(text), shingles(text))
                   for rid, instruction, text in train_items if instruction or text]

    for item in holdout:
        for ref in item["reference_ids"]:
            ref_text = corpus_by_id[ref]["text"]
            normalized_ref = norm(ref_text)
            ref_grams = shingles(ref_text)
            if not normalized_ref:
                continue
            for train_id, instruction, train_text, grams in train_texts:
                common = ref_grams & grams
                if common or normalized_ref in train_text or normalized_ref in instruction:
                    reference_hits.append({
                        "holdout_id": item["id"],
                        "train_id": train_id,
                        "reference_id": ref,
                        "sample": min(common) if common else normalized_ref,
                    })
                    break

        for row in rows:
            score = similar(item["prompt"], row.get("instruction", ""))
            if score >= 0.88:
                prompt_hits.append({
                    "holdout_id": item["id"],
                    "train_id": row["id"],
                    "similarity": round(score, 3),
                })

    return {
        "passed": not reference_hits and not prompt_hits,
        "reference_hits": reference_hits,
        "prompt_hits": prompt_hits,
        "checked_holdout": len(holdout),
        "checked_train": len(rows) + len(style),
    }


def input_paths(base=PERSONA_DIR, feedback_path=None, *, paraphrase_path=None):
    """build 记录、verify 复核的输入文件清单（同一份定义，避免两边漂移）。

    feedback 也在这里登记：它一旦变化（新增复核样本、改稿），旧清单就不能
    再用来验收，必须重新 build 并重训。文件不存在时哈希为 ""，一旦出现，
    verify 会按「输入被改过」失败——这正是我们要的提示。
    """
    base = Path(base)
    return {
        "sources": base / "sources_v1.json",
        "corpus": base / "corpus_v1.jsonl",
        "drills": base / "drills_v1.jsonl",
        "holdout": base / "holdout_v1.jsonl",
        "voice_holdout": base / "voice_holdout_v1.jsonl",
        "system": base / BLIND_SYSTEM_NAME,
        "reactions": REACTIONS,
        "modelfile": MODELFILE,
        "story": STORY_FILE,
        "world_lore": WORLD_LORE_FILE,
        "official_paraphrases": Path(paraphrase_path) if paraphrase_path else official_paraphrase_file(base),
        "feedback": Path(feedback_path) if feedback_path else FEEDBACK_FILE,
    }


def input_hashes(base=PERSONA_DIR, feedback_path=None, system_path=None, *, paraphrase_path=None):
    paths = input_paths(base, feedback_path, paraphrase_path=paraphrase_path)
    if system_path:
        paths["system"] = Path(system_path)
    return {name: sha256_file(path) if path.exists() else ""
            for name, path in paths.items()}


def build(base=PERSONA_DIR, out_dir=DEFAULT_OUT, feedback_path=None, supplement_path=None,
          *, system_path=None, persona_official=False, official_continuation=False,
          paraphrase_path=None, training_out=None, extra_drills_path=None):
    require(not (persona_official and official_continuation), "官方资料训练格式只能选一种")
    bundle = load_bundle(base)
    if extra_drills_path:
        extra_drills = read_jsonl(extra_drills_path)
        require(extra_drills, "独立情景练习为空")
        bundle["drills"].extend(extra_drills)
        validate_drills(bundle["drills"], require_base_counts=False)
    holdout_scenes = {row["scene_id"] for row in bundle["holdout"]}
    corpus_by_id = {row["id"]: row for row in bundle["corpus"]}
    feedback_file = Path(feedback_path) if feedback_path else FEEDBACK_FILE
    # 训练行自带的 system 也必须干净：它和盲评 system 是同一份文件，只要它
    # 带了官方原文或已知事实，训练与验收就同时被污染。
    system_text = blind_system(bundle["base"], system_path)
    feedback_rows = load_feedback(feedback_file, holdout_scenes, system_text)
    rows, style, skipped = _train_records(bundle, holdout_scenes, feedback_rows,
                                         system_text=system_text)
    _check_split(rows, style, bundle["holdout"], corpus_by_id)
    leakage = _check_leakage(rows, style, bundle["holdout"], corpus_by_id)
    system_audit = audit_system(bundle["holdout"], corpus_by_id, system_text)
    # 官方知识用续写式纯文本进入训练（角色故事原文 + 已核验世界观摘要），
    # 不是「问 → 答」对：这样既让官方内容真正进权重，又不会把哪道封存题的
    # 标准答案直接递过去。封存问句本身一律不得出现在这份文本里。
    official, official_meta = official_texts(bundle["base"], paraphrase_path=paraphrase_path,
                                             supplement_path=supplement_path)
    scene_rows = [row for row in official if "scene_prompt" in row]
    require(not scene_rows or official_continuation or persona_official,
            "场景资料需要 --official-continuation 或 --persona-official")
    if official_continuation:
        for row in official:
            if "scene_prompt" in row:
                continue
            title = row["title"]
            heading = "## %s\n" % title if row.get("kind") == "official_story" else title + "："
            require(row["text"].startswith(heading), "官方资料缺少标题：%s" % row["id"])
            row["instruction"] = "请续写资料卡正文。\n《%s》" % title
            row["text"] = row["text"][len(heading):]
            row["system"] = system_text
    elif supplement_path or persona_official:
        # 训练器直接读取这些指令，因此同样要对照封存题与参考原文审计。
        for row in official:
            if "scene_prompt" in row:
                continue
            row["instruction"] = "请整理这份档案的要点：《%s》。" % row["title"]
            if persona_official:
                row["system"] = system_text
                body = row["text"].removeprefix(row["title"] + "：")
                if row["title"] not in body:
                    body = row["text"]
                row["text"] = ADDRESS + "，" + body
    for row in scene_rows:
        row["instruction"] = row["scene_prompt"]
        row["system"] = system_text
        row["text"] = ADDRESS + "，" + row["text"].removeprefix(row["title"] + "：")
    official_leak = official_audit(bundle["holdout"], corpus_by_id, official)

    out = Path(out_dir)
    training_out = Path(training_out) if training_out else out / "qlora"
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "leak_report_v1.json", leakage)
    write_json(out / "system_audit_v1.json", system_audit)
    write_json(out / "official_audit_v1.json", official_leak)
    require(leakage["passed"], "发现训练/验收泄漏，见 leak_report_v1.json")
    require(not official_leak["prompt_hits"],
            "封存题的问句出现在官方训练文本里，见 official_audit_v1.json")
    require(not official_leak["verbatim_reference_hits"],
            "封存题的完整参考原文出现在官方训练文本里，见 official_audit_v1.json")
    require(not system_audit["official_reference_overlap"],
            "训练/盲评 system 与官方原文逐字重合，见 system_audit_v1.json")
    if system_audit["official_fact_overlap"]:
        # 相似度是复核线索，不是逐字证据；这里只警告，严格拦截由
        # persona_eval.py check-system 负责。
        print("[警告] 训练/盲评 system 有 %d 道题的已知事实相似度 >=0.6，"
              "请人工看 system_audit_v1.json"
              % len(system_audit["official_fact_overlap"]))

    # 指令式对话必须守住本机称呼习惯；官方原句只允许留在 train_style 里。
    bad = [row["id"] for row in rows if not str(row.get("output") or "").startswith(ADDRESS)]
    require(not bad, "训练对话没有以「%s」开头：%s" % (ADDRESS, ", ".join(bad)))

    dialogue_path = out / "train_dialogue_v1.jsonl"
    style_path = out / "train_style_v1.jsonl"
    official_path = out / "train_official_v1.jsonl"
    write_jsonl(dialogue_path, rows)
    write_jsonl(style_path, style)
    official_fields = ["text", "id", "source", "locator"]
    if supplement_path or persona_official or official_continuation:
        official_fields.append("instruction")
    if persona_official or official_continuation:
        official_fields.append("system")
    write_jsonl(official_path, [{key: row[key] for key in official_fields} for row in official])

    input_digests = input_hashes(bundle["base"], feedback_file, system_path,
                                 paraphrase_path=paraphrase_path)
    if supplement_path:
        input_digests["official_supplement"] = sha256_file(supplement_path)
    if extra_drills_path:
        input_digests["extra_drills"] = sha256_file(extra_drills_path)
    feedback_added = [row for row in rows if row["source"] == "feedback_reviewed"]

    counts = {}
    for row in rows:
        counts[row["category"]] = counts.get(row["category"], 0) + 1

    manifest = {
        "schema": 1,
        "dataset_version": "persona-v1",
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base": relpath(bundle["base"]),
        "system": {
            "path": relpath(system_path or (bundle["base"] / BLIND_SYSTEM_NAME)),
            "sha256": system_audit["system_sha256"],
            "chars": system_audit["system_chars"],
        },
        "inputs": input_digests,
        **({"extra_drills_path": relpath(extra_drills_path)} if extra_drills_path else {}),
        "counts": {
            "dialogue": len(rows),
            "style": len(style),
            "holdout": len(bundle["holdout"]),
            "voice_holdout": len(bundle["voice"]),
            "skipped": len(skipped),
            "official": len(official),
            "official_chars": sum(len(row["text"]) for row in official),
            "feedback": len(feedback_added),
            "categories": counts,
        },
        "feedback": {
            "path": relpath(feedback_file),
            "sha256": input_digests["feedback"],
            "rows_read": len(feedback_rows),
            "rows_used": len(feedback_added),
        },
        "official": {
            "path": relpath(official_path),
            "sha256": sha256_file(official_path),
            "rows": len(official),
            "chars": sum(len(row["text"]) for row in official),
            "story_sections": official_meta["story_sections"],
            "world_entries": official_meta["world_entries"],
            "paraphrased_references": official_meta["paraphrased_references"],
            "paraphrase_path": official_meta["paraphrase_path"],
            "format": "续写式纯文本（train_qlora.py --data2）",
            "audit": {
                "prompt_hits": len(official_leak["prompt_hits"]),
                "verbatim_reference_hits": len(official_leak["verbatim_reference_hits"]),
                "exposed_questions": official_leak["exposed_questions"],
            },
        },
        "scenes": {
            "train": sorted({row["scene_id"] for row in rows} | {row["scene_id"] for row in style}),
            "holdout": sorted(holdout_scenes),
        },
        "leakage": leakage,
        "system_audit": {
            "official_reference_overlap": len(system_audit["official_reference_overlap"]),
            "official_fact_overlap": len(system_audit["official_fact_overlap"]),
            "style_reference_overlap": len(system_audit["reference_overlap"])
            - len(system_audit["official_reference_overlap"]),
        },
        "skipped": skipped,
        "outputs": {
            dialogue_path.name: sha256_file(dialogue_path),
            style_path.name: sha256_file(style_path),
            official_path.name: sha256_file(official_path),
            "leak_report_v1.json": sha256_file(out / "leak_report_v1.json"),
            "system_audit_v1.json": sha256_file(out / "system_audit_v1.json"),
            "official_audit_v1.json": sha256_file(out / "official_audit_v1.json"),
        },
        "training_plan": {
            "dialogue_rows": len(rows),
            "official_rows": len(official),
            "feedback_rows": len(feedback_added),
            "expected_train_rows": len(rows) + len(official),
            "expected_val_rows": 0,
            "val_split": 0.0,
            "prompt_masked": True,
            "official_as_chat": True,
            "note": ("train_qlora.py 把 --data2 文本包成「资料指令 + 原文作为回答」，"
                     "因此仍只对回答段算 loss；实际数字与开关以训练输出目录的 "
                     "run_meta.json 为准。"),
        },
        "commands": {
            "train": (
                'python scripts/train_qlora.py --data "%s" --data2 "%s" --out "%s" '
                "--require-new-out --offline --no-think %s --max-seq-length 1024 --val-split 0"
                % (relpath(dialogue_path), relpath(official_path), relpath(training_out),
                   "--epochs 12 --lr 0.00030 --grad-accum 4 --lora-r 16"
                   if official_continuation else "--epochs 1")
            ),
            "verify": "python scripts/persona_dataset.py verify --manifest %s" % relpath(out / "manifest_v1.json"),
        },
    }
    if supplement_path:
        manifest["official"]["supplement_path"] = relpath(supplement_path)
    if supplement_path or persona_official or official_continuation:
        manifest["official"]["format"] = "按主题成对整理的官方资料（train_qlora.py --data2）"
        manifest["training_plan"]["official_instruction_mode"] = "per_record"
        manifest["training_plan"]["note"] = "官方资料行带独立主题指令，只对回答段算 loss。"
    if persona_official:
        manifest["official"]["persona_context"] = True
    if official_continuation:
        manifest["official"]["continuation"] = True
        manifest["official"]["format"] = "以资料卡标题续写正文（train_qlora.py --data2）"
        manifest["training_plan"]["note"] = "标题和指令为掩码上下文，只对资料正文算 loss。"
    if scene_rows:
        manifest["official"]["scene_rows"] = len(scene_rows)
        manifest["official"]["format"] += "，含角色场景"
        manifest["training_plan"]["note"] = "资料标题与场景指令均为掩码上下文，只对助手段算 loss。"
    if persona_official or official_continuation:
        manifest["training_plan"]["official_system_sha256"] = system_digest(system_text)
    write_json(out / "manifest_v1.json", manifest)
    return manifest


def verify(manifest_path=None, base=None):
    """只读复核：先比输入哈希，再在临时目录重建比对，绝不写回产物目录。

    旧实现在原输出目录直接 build()，会把正在复核的 train_*.jsonl、审计 JSON 和
    清单本身覆盖掉；同时清单里的 inputs 哈希只写不读，输入被改过也查不出来。
    现在两处都收紧：输入哈希不一致立即失败，重建只发生在 tempfile 目录。
    """
    manifest_path = Path(manifest_path or (DEFAULT_OUT / "manifest_v1.json"))
    manifest = read_json(manifest_path)
    parent = manifest_path.parent

    recorded_base = Path(manifest["base"])
    if base:
        base = Path(base)
    else:
        base = recorded_base if recorded_base.is_absolute() else ROOT / recorded_base

    # 1) 先确认训练输入没变。条数、场景都能保持不变，只有哈希能证明。
    expected_inputs = manifest.get("inputs")
    require(isinstance(expected_inputs, dict) and expected_inputs,
            "清单缺少 inputs 输入哈希，无法确认训练数据源未被改动")
    require("feedback" in expected_inputs,
            "清单缺少 feedback 输入哈希：这是反馈重写接入前的旧清单，请重新 build")
    feedback_rel = (manifest.get("feedback") or {}).get("path")
    feedback_path = None
    if feedback_rel:
        feedback_path = Path(feedback_rel)
        if not feedback_path.is_absolute():
            feedback_path = ROOT / feedback_path
    system_rel = (manifest.get("system") or {}).get("path")
    recorded_system = ROOT / system_rel if system_rel else None
    default_recorded_system = (ROOT / recorded_base / BLIND_SYSTEM_NAME).resolve()
    system_path = (recorded_system if recorded_system and
                   recorded_system.resolve() != default_recorded_system else None)
    persona_official = (manifest.get("official") or {}).get("persona_context", False)
    official_continuation = (manifest.get("official") or {}).get("continuation", False)
    recorded_paraphrase = (manifest.get("official") or {}).get("paraphrase_path")
    paraphrase_path = ROOT / recorded_paraphrase if recorded_paraphrase else Path(base) / "official_paraphrases_v1.json"
    if paraphrase_path.parent.resolve() == (ROOT / recorded_base).resolve():
        paraphrase_path = Path(base) / paraphrase_path.name
    actual_inputs = input_hashes(base, feedback_path, system_path, paraphrase_path=paraphrase_path)
    supplement_rel = (manifest.get("official") or {}).get("supplement_path")
    supplement_path = ROOT / supplement_rel if supplement_rel else None
    if supplement_path:
        require("official_supplement" in expected_inputs, "清单缺少官方补充资料输入哈希")
        require(supplement_path.is_file(), "官方补充资料不存在：%s" % supplement_path)
        actual_inputs["official_supplement"] = sha256_file(supplement_path)
    extra_drills_rel = manifest.get("extra_drills_path")
    extra_drills_path = ROOT / extra_drills_rel if extra_drills_rel else None
    if extra_drills_path:
        require("extra_drills" in expected_inputs, "清单缺少独立情景练习输入哈希")
        require(extra_drills_path.is_file(), "独立情景练习不存在：%s" % extra_drills_path)
        actual_inputs["extra_drills"] = sha256_file(extra_drills_path)
    missing = sorted(set(expected_inputs) - set(actual_inputs))
    changed = sorted(name for name, expected in expected_inputs.items()
                     if actual_inputs.get(name) != expected)
    if missing or changed:
        raise PersonaDataError(
            "训练输入在 build 之后被改过：%s；请重新 build，不要沿用旧清单"
            % ", ".join(sorted(set(missing) | set(changed))))

    # 2) 先核产物哈希。即使不重建，也能发现磁盘上的文件被改过。
    for name, expected in manifest.get("outputs", {}).items():
        path = parent / name
        require(path.exists(), "清单里的产物不存在：%s" % name)
        require(sha256_file(path) == expected, "产物哈希不一致：%s" % name)

    # 3) 只在临时目录重建，比对全部产物；原目录一个字节都不写。
    with tempfile.TemporaryDirectory(prefix="persona-verify-") as tmp:
        current = build(base, Path(tmp), feedback_path=feedback_path, supplement_path=supplement_path,
                        system_path=system_path, persona_official=persona_official,
                        official_continuation=official_continuation, paraphrase_path=paraphrase_path,
                        extra_drills_path=extra_drills_path)

    require(current["outputs"] == manifest.get("outputs"),
            "重新生成的产物哈希与清单不一致：代码或数据源已变，需要重新 build 并重新训练")
    require(current["counts"] == manifest["counts"], "重新生成的数量与清单不一致")
    require(current["training_plan"] == manifest.get("training_plan"),
            "重新生成的训练口径与清单不一致：对话/官方条数、掩码或验证集切分被改过")
    require(current["feedback"] == manifest.get("feedback"),
            "反馈重写样本被改过：条数或哈希与清单不一致，需要重新 build 并重新训练")
    require(current["scenes"] == manifest["scenes"], "重新生成的场景切分与清单不一致")
    require(current["leakage"]["passed"], "重新检查发现泄漏")
    require(current["official"]["audit"] == (manifest.get("official") or {}).get("audit"),
            "官方训练文本审计与清单不一致")
    if manifest.get("system"):
        require(current["system"]["sha256"] == manifest["system"].get("sha256"),
                "重新生成的 system 与清单不一致：训练/盲评 system 改过，需要重新训练")
    if manifest.get("official"):
        require(current["official"]["sha256"] == manifest["official"].get("sha256"),
                "官方训练文本被改过：角色故事或世界观资料变更，需要重新训练")
    return current


def stats(base=PERSONA_DIR):
    bundle = load_bundle(base)
    system_text = blind_system(bundle["base"])
    corpus_counts = {}
    for row in bundle["corpus"]:
        corpus_counts[row["kind"]] = corpus_counts.get(row["kind"], 0) + 1
    print("训练/盲评 system：%d 字，sha256=%s（%s）"
          % (len(system_text), system_digest(system_text)[:16], BLIND_SYSTEM_NAME))
    print("语料：%d 条 %s" % (len(bundle["corpus"]), corpus_counts))
    print("行为练习：%d 条" % len(bundle["drills"]))
    print("封存题：%d 条" % len(bundle["holdout"]))
    print("语音台词：%d 条" % len(bundle["voice"]))
    print("反应示例：%d 条" % len(bundle["reactions"]))
    official, meta = official_texts()
    print("官方知识：角色故事 %d 节 + 世界观 %d 条，共 %d 字（续写式训练）"
          % (meta["story_sections"], meta["world_entries"],
             sum(len(row["text"]) for row in official)))
    print("来源：%d 个；缺口：%d 项" % (len(bundle["sources"]["sources"]), len(bundle["sources"].get("gaps", []))))


def main(argv=None):
    parser = argparse.ArgumentParser(description="阮·梅回答习惯数据生成与校验")
    sub = parser.add_subparsers(dest="command", required=True)

    build_parser = sub.add_parser("build", help="生成训练集、泄漏报告和 manifest")
    build_parser.add_argument("--base", default=str(PERSONA_DIR))
    build_parser.add_argument("--out", default=str(DEFAULT_OUT))
    build_parser.add_argument("--training-out", help="清单里的训练输出目录，默认使用 <out>/qlora")
    build_parser.add_argument("--official-supplement", help="已核验的官方补充资料 JSON，启用按主题训练")
    build_parser.add_argument("--system-file", help="覆盖默认训练与盲评 system")
    build_parser.add_argument("--extra-drills", help="与封存题独立的情景练习 JSONL")
    official_format = build_parser.add_mutually_exclusive_group()
    official_format.add_argument("--persona-official", action="store_true",
                                 help="给官方资料行应用同一角色 system 与称呼规则")
    official_format.add_argument("--official-continuation", action="store_true",
                                 help="使用角色 system，只给资料卡标题并续写正文")
    build_parser.add_argument(
        "--feedback", default=str(FEEDBACK_FILE),
        help="persona_feedback.py review 的产出；不存在时按 0 条处理")

    verify_parser = sub.add_parser("verify", help="复核 manifest 与产物哈希")
    verify_parser.add_argument("--manifest", default=str(DEFAULT_OUT / "manifest_v1.json"))
    verify_parser.add_argument("--base", default="")

    stats_parser = sub.add_parser("stats", help="只读统计")
    stats_parser.add_argument("--base", default=str(PERSONA_DIR))

    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            manifest = build(args.base, args.out, args.feedback or None, args.official_supplement,
                             system_path=args.system_file, persona_official=args.persona_official,
                             training_out=args.training_out,
                             extra_drills_path=args.extra_drills,
                             official_continuation=args.official_continuation)
            print("[完成] 回答训练 %d 条（其中反馈重写 %d 条），语气样本 %d 条，官方知识 %d 条（%d 字），封存 %d 条，语音 %d 条"
                  % (manifest["counts"]["dialogue"], manifest["counts"]["feedback"],
                     manifest["counts"]["style"],
                     manifest["counts"]["official"], manifest["counts"]["official_chars"],
                     manifest["counts"]["holdout"], manifest["counts"]["voice_holdout"]))
            print("[反馈] 读取 %d 条，实际并入 %d 条：%s"
                  % (manifest["feedback"]["rows_read"], manifest["feedback"]["rows_used"],
                     manifest["feedback"]["path"]))
            print("[清单] %s" % (Path(args.out) / "manifest_v1.json"))
            print("[官方] 角色故事 %d 节 + 世界观 %d 条；封存问句命中 %d 题，"
                  "完整参考原文命中 %d 处，文字重合覆盖 %d 题"
                  % (manifest["official"]["story_sections"], manifest["official"]["world_entries"],
                     manifest["official"]["audit"]["prompt_hits"],
                     manifest["official"]["audit"]["verbatim_reference_hits"],
                     manifest["official"]["audit"]["exposed_questions"]))
            print("[system] 训练行与盲评共用 %s，%d 字，sha256=%s"
                  % (manifest["system"]["path"], manifest["system"]["chars"],
                     manifest["system"]["sha256"][:16]))
            print("[审计] 盲评 system 的官方原文重合 %d 题、官方事实重合 %d 题（都应为 0）：%s"
                  % (manifest["system_audit"]["official_reference_overlap"],
                     manifest["system_audit"]["official_fact_overlap"],
                     Path(args.out) / "system_audit_v1.json"))
            print("[训练命令] %s" % manifest["commands"]["train"])
        elif args.command == "verify":
            verify(args.manifest, args.base or None)
            print("[通过] 输入哈希、产物哈希、场景切分与泄漏检查一致（临时目录重建，未写回产物目录）")
        else:
            stats(args.base)
    except PersonaDataError as exc:
        print("[失败] %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
