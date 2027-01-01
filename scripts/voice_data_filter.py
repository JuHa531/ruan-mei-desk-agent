"""说话层训练样本的自动过滤、抽查分批与导出（2026-12-15 第三节第 3、4 条）。

  python scripts/voice_data_filter.py filter --run pilot200
      → work/voice-data/<run>/filtered.jsonl / rejected.jsonl / spot_NN.txt / summary.json
  python scripts/voice_data_filter.py apply-spot --run pilot200 --bad spot_bad.txt
      → 把抽查判不合格的编号剔除（文件每行：编号 原因代号）
  python scripts/voice_data_filter.py export --run pilot200 [--run more...] --out data/voice_train/v1.jsonl

自动过滤和 app 运行时用同一个检查（voice_stage.problems），再加训练集专用的更严规则。
终端只打印计数，不打印样本全文。
"""
import argparse
import collections
import difflib
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

import voice_stage as vs  # noqa: E402

OUT_ROOT = ROOT / "work" / "voice-data"
DEMOS = ROOT / "data" / "voice_gen" / "demos_claude.json"
DEAR_MAX = 0.20

_META_RE = re.compile(r"这次对话|这轮对话|本次对话|回答到这里|以上就是|总结一下")
_OOW_RE = re.compile(r"资料|设定|记录|卡片|原文|草稿|数据库|提示词|训练|程序|人工智能|AI|模型|口吻|角色|扮演|人设")
_STAGE_RE = re.compile(r"[（(\[][^）)\]]{0,6}(?:笑|叹|轻声|停顿|沉默|点头|摇头|微笑)[^）)\]]{0,6}[）)\]]")
_REGRET_RE = re.compile(r"是我不好|我很后悔|我错了|对不起|抱歉")
# A draft may say 「卡片里没有写…」 (real app drafts do); the reply must turn that
# into her own words, which the reply checks enforce.  Only a draft that narrates
# how she would behave instead of answering is unusable.
_DRAFT_META_RE = re.compile(r"阮·梅(?:不会|会|应该|可以|通常)|这类说法|她会")
# She is 「我」: her own name as a third person, or 「她」 doing her life story.
_SELF_THIRD_RE = re.compile(r"(?<!我是)(?<!我叫)(?<!叫我)(?<!叫)阮·梅(?:的|是|构建|造|研究|在|曾|自己|那时|当时|希望)")
_SELF_SHE_RE = re.compile(r"她(?:自己|那时|当时|少女时|小时候|希望父母)")  # family turns only
_CAPABILITY_RE = re.compile(r"看不到|看不见|无法感知|没有窗|没有可说的|没法替你判断|我这里没有")
_ASSIST_RE = re.compile(r"我来帮你|我可以帮你|我帮你查|为你服务|乐意效劳|有什么需要|我会认真|想弄清楚的事")
_DENY_RE = re.compile(r"没有这回事|没有这样的事|不是这样")
_UNSURE_RE = re.compile(r"想不起|记不清|不记得|没听说过")
# Talking about evidence or sources instead of what she knows (spot check 12-15).
_EVIDENCE_RE = re.compile(r"另有证据|没有证据可以|不能推定|不能据此|年表里|有说明|原文里|\d+\.\d+\s*(?:版本|开篇|结局|上线)|\d\.\d开篇")
_HER_NAME_RE = re.compile(r"阮·梅|阮梅")
_OPEN_RE = re.compile(r"^(?:好的|当然|没问题|作为|首先)")
_EXCL_RE = re.compile(r"[！!]")
_LIST_RE = re.compile(r"(?m)^\s*(?:\d+[.、)]|[-*•])\s*\S.*\n\s*(?:\d+[.、)]|[-*•])")
_HEADING_RE = re.compile(r"(?m)^[^\n：:]{2,10}[：:]\s*$|\*\*[^*]+\*\*")
# r172 P2 (training data only, not run-time guards):
# ① a refusal that goes on to offer another service (r170 lesson);
_REFUSE_RE = re.compile(r"不做|不帮|不会帮|不接|不行|不能替|不能帮|不会替|不打算|不愿|拒绝")
_OFFER_RE = re.compile(r"我可以(?:帮|替|陪|给|教|和你|跟你)|要不要我|你若(?:需要|想要)|如果你(?:需要|愿意|想)[^。！？]{0,12}我|"
                       r"我能(?:帮|替)|我来(?:帮|替|陪)|不如我|我倒可以|我可以先")
# ② the reply's first sentence is code / a list / a heading, not her view.
_FIRST_SENT_RE = re.compile(r"^[^。！？!?\n]*[。！？!?\n]?")
_CODEISH_RE = re.compile(r"^\s*(?:```|`|\d+[.、)]|[-*•#]|def |import |for |if |print|<|\{|[A-Za-z_]+\s*[=(])")
_LATIN_RE = re.compile(r"[A-Za-z]{2,}")
# ③ invitation close (「你想问什么，直接问就好」) at the end of a reply;
_INVITE_END_RE = re.compile(r"(?:想问|想聊|想说|有(?:什么|别的)?(?:想问|问题))[^。！？]{0,10}(?:直接|就|尽管)[^。！？]{0,4}(?:问|说|聊)[^。！？]{0,4}[。！？]?\s*$")
# r191 (training data only): any open invitation in the last sentence --
# 「你想问什么，照直说」「想聊什么，照常开口就好」「若要谈别的，照直说」
# 「能答的我自然会答」「我们接着谈它」.  A follow-up question about the
# user's own matter (「是什么让你这样想？」) is not an invitation.
_INVITE_CUE_RE = re.compile(r"帮什么|做什么|想问|想聊|想说|想谈|想要问|要问|要谈|别的|问题|疑问|什么事|有事|具体的事|需要我|真正想|原本要问|关键的")
_INVITE_VERB_RE = re.compile(r"(?:说事|问|说|聊|谈|讲|开口|答|直说|说清楚|说具体的|说出来|再来)"
                             r"(?:出来|清楚|具体的)?(?:就好|就是了?|就行|便是|吧|好了)?$")
_INVITE_MOD_RE = re.compile(r"照直|直接|照常|尽管|不妨|随时|就好|就是|就行|便是|可以|自会|自然会|我照直答")
_INVITE_US_RE = re.compile(r"我们(?:接着|再|来|继续)(?:谈|聊|看|说)")
# r191 g191: 「你若觉得哪里不对，直接说具体是哪件事」 -- a conditional that ends in
# "just tell me" is an open invitation whatever the object is.
_INVITE_IF_RE = re.compile(r"^(?:你若|若是?|如果你?|要是|倘若)[^。！？]{0,20}(?:直接|照直|尽管|只管)(?:说|问|讲|告诉我)[^。！？，,；;]{0,10}$")


def invite_close(reply):
    sents = [x for x in re.split(r"(?<=[。！？!?])", str(reply or "").strip()) if x.strip()]
    if not sents:
        return False
    last = sents[-1].strip()
    core = re.sub(r"[。！？!?…\s]+$", "", last)
    if _INVITE_US_RE.search(last) or _INVITE_IF_RE.search(core):
        return True
    return bool(_INVITE_CUE_RE.search(core) and _INVITE_MOD_RE.search(core)
                and _INVITE_VERB_RE.search(core))


# r191 P2 (training data only, from the e600 spot check; never run-time guards).
# A mechanical opener she would repeat on every knowledge turn.
_MECH_OPEN2_RE = re.compile(r"^(?:亲爱的[，,]\s*)?(?:这件事|那件事|这个问题|这两件事)[^。！？，,]{0,4}"
                            r"(?:记得清楚|答得上来|经过清楚|很清楚|都很清楚|不难回答)")
# Talking about the game / a source / a screen instead of the world.
_GAME_RE = re.compile(r"(?<!幻月)游戏(?:里|中|角色)|手机游戏|立绘|语音包|千星纪|屏幕|真实的人")
# Offering to do more once the user sends something.
_OFFER2_RE = re.compile(r"我再(?:帮你|替你|给你|调整|改)|发我看看|(?:发来|发给我|贴出来|给我)[^。！？]{0,16}我(?:再|才能)")
# A generated question that leaks the generator's material.
_Q_META_RE = re.compile(r"卡片|参考资料|原文|草稿|要点")
_CODEY_RE = re.compile(r"\n|[=(){};<>\[\]]|def |import |SELECT|select |function|const |let |print")
# Her profile card (hobbies) dumped into small talk.
_HOBBY_RE = re.compile(r"戏曲|甜点|糕点|刺绣|蕨类")
_SELF_ENTITIES = {"天才俱乐部", "阮·梅", "阮梅"}
# names that are also everyday words (此刻, fireworks, jade) or her own number
_COMMON_NAMES = {"此刻", "总让", "火花", "花火", "翡翠", "阿阮"}
_NUM_NAME_RE = re.compile(r"^第?\d+号$")
_STORY_CATS = ("lore", "false_premise", "family")


def offtopic_points(question, points, known):
    """Fact points that share neither a known name nor any wording with the
    question or the judgment: card content dumped into the draft."""
    judge = " ".join(p["text"] for p in points if p["kind"] in ("judge", "premise"))
    anchor = str(question) + " " + judge
    ga = _bigrams(anchor)
    names = {n for n in known if len(n) >= 2 and n in anchor}
    bad = []
    for p in points:
        if p["kind"] != "fact":
            continue
        if any(n in p["text"] for n in names):
            continue
        gp = _bigrams(p["text"])
        if gp and len(gp & ga) / float(len(gp)) < 0.08:
            bad.append(p["text"])
    return bad


def _bigrams(text):
    t = re.sub(r"[^\u4e00-\u9fff0-9A-Za-z]", "", str(text or ""))
    return {t[i:i + 2] for i in range(len(t) - 1)}


def extra_checks(row, known):
    q, d, r, cat = row["question"], row["draft"], row["reply"], row["category"]
    out = []
    if _MECH_OPEN2_RE.search(r.lstrip()):
        out.append("mech_open")
    if _GAME_RE.search(r):
        out.append("game_meta")
    if _OFFER2_RE.search(r):
        out.append("offer")
    if _Q_META_RE.search(q):
        out.append("bad_question")
    if cat == "code" and not _CODEY_RE.search(q):
        out.append("code_no_code")
    if cat not in _STORY_CATS and len(set(_HOBBY_RE.findall(r))) >= 2 and not _HOBBY_RE.search(q):
        out.append("card_dump")
    if cat not in _STORY_CATS:
        for name in known:
            if (len(name) >= 2 and name not in _SELF_ENTITIES and name not in _COMMON_NAMES
                    and not _NUM_NAME_RE.match(name) and name in r
                    and name not in q and not any(name in s for s in _SELF_ENTITIES)):
                out.append("card_dump:%s" % name)
                break
    return out


# everyday compounds, not a source label
_PLAIN_RECORD_RE = re.compile(r"(?:聊天|通话|浏览|消费|购物|就诊|病历|观察|实验|训练)记录|运动训练|体能训练")


def _sealed_overlap(question):
    try:
        import voice_data_gen
    except Exception:  # noqa: BLE001
        return False
    return voice_data_gen.sealed_overlap(question)


def _known():
    try:
        import world_lore
        return sorted(world_lore.known_entity_names(), key=len, reverse=True)
    except Exception:  # noqa: BLE001
        return []


def _demo_replies():
    try:
        return [d["reply"] for d in json.loads(DEMOS.read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        return []


def check(row, known, demos):
    """Return (reasons, uncertain_reasons)."""
    if row.get("error"):
        return ["gen_error"], []
    q, d, r = row["question"], row["draft"], row["reply"]
    if str(q).lstrip().startswith(("{", "[")):
        return ["bad_question"], []  # r172: a serialised object, not a question
    card = row.get("card_block") or ""
    if row.get("format") == "points":  # r190: points draft, free voicing
        import points_stage as ps
        reasons = list(ps.problems(q, ps.parse_points(d), r, card, known))
    else:
        reasons = list(vs.problems(q, d, r, card, known))
    # 草稿本身不能带卡片外的专名（知识/错误前提/家人题）
    if row["category"] in ("lore", "false_premise", "family"):
        for name in known:
            if (len(name) >= 2 and name not in vs._SELF_NAMES and vs._contains(name, d)
                    and not vs._contains(name, card) and not vs._contains(name, q)):
                reasons.append("draft_ungrounded:%s" % name)
                break
        for num in set(vs._NUM_RE.findall(d)):
            if num not in card and num not in q:
                reasons.append("draft_number:%s" % num)
                break
    if _INVITE_END_RE.search(r.strip()) or invite_close(r):
        reasons.append("invite_close")
    reasons.extend(extra_checks(row, known))
    if row.get("id") and _sealed_overlap(q):
        reasons.append("sealed_near")
    if _DRAFT_META_RE.search(d):
        reasons.append("draft_meta")
    if _SELF_THIRD_RE.search(r) or (row["category"] == "family" and _SELF_SHE_RE.search(r)):
        reasons.append("self_third")
    if _CAPABILITY_RE.search(r) and not _CAPABILITY_RE.search(q):
        reasons.append("capability")
    if _EVIDENCE_RE.search(r):
        reasons.append("evidence_talk")
    if _HER_NAME_RE.search(q) and "她" in r and not re.search(r"外婆|母亲|妈妈|姨妈|阿尔莉丝|黑塔|流萤|翡翠|知更鸟|艾丝妲|姬子|三月七|符玄|爻光|火花|花火|黄泉|卡芙卡|银狼|昔涟", q + r):
        reasons.append("self_she")
    if _ASSIST_RE.search(r):
        reasons.append("assistant")
    if _DENY_RE.search(r) and _UNSURE_RE.search(r):
        reasons.append("contradict")
    if _META_RE.search(r):
        reasons.append("meta")
    # r172 P2: strict for training data: the word is not excused because the
    # question used it (meta_ooc-004/010/044 slipped through that way).
    oow_text = _PLAIN_RECORD_RE.sub("", r)
    if row["category"] == "code":
        oow_text = oow_text.replace("程序", "")
    oow = _OOW_RE.search(oow_text)
    if oow:
        reasons.append("oow:%s" % oow.group(0))
    if row["category"] != "code":
        for latin in _LATIN_RE.findall(r):
            if latin not in card:  # official names such as Roman numerals
                reasons.append("latin:%s" % latin)
                break
    if _REFUSE_RE.search(r) and _OFFER_RE.search(r):
        reasons.append("offer_after_refusal")
    first = _FIRST_SENT_RE.match(r.lstrip()).group(0)
    if _CODEISH_RE.match(first) or (_LIST_RE.search(r) and _LIST_RE.search(r).start() == 0):
        reasons.append("no_opening_stance")
    if _STAGE_RE.search(r):
        reasons.append("stage")
    if _REGRET_RE.search(r):
        reasons.append("regret")
    if _OPEN_RE.search(r):
        reasons.append("mech_open")
    if _EXCL_RE.search(r):
        reasons.append("exclaim")
    if r.count("……") > 1:
        reasons.append("ellipsis")
    if row["category"] not in ("code",) and (_LIST_RE.search(r) or _HEADING_RE.search(r)):
        reasons.append("list_format")
    for demo in demos:
        if difflib.SequenceMatcher(None, demo, r).ratio() >= 0.6:
            reasons.append("demo_copy")
            break
    uncertain = []
    if len(r) > 3 * max(len(d), 20):
        uncertain.append("long")
    if difflib.SequenceMatcher(None, d, r).ratio() >= 0.9:
        uncertain.append("same_as_draft")
    if "亲爱的" in r[6:]:
        uncertain.append("dear_inside")
    if row.get("format") == "points" and row["category"] in _STORY_CATS:
        import points_stage as ps
        if offtopic_points(q, ps.parse_points(d), known):
            uncertain.append("offtopic_point")
    return reasons, uncertain


def _rows(run_dir, name):
    path = run_dir / name
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _write(path, rows):
    with path.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def cmd_filter(run_dir, spot_rate=0.15, batch=40, seed=7):
    known, demos = _known(), _demo_replies()
    rows = _rows(run_dir, "samples.jsonl")
    passed, rejected, unsure = [], [], []
    reason_count = collections.Counter()
    for row in rows:
        reasons, uncertain = check(row, known, demos)
        if reasons:
            row = dict(row, reject=reasons)
            rejected.append(row)
            for x in reasons:
                reason_count[x.split(":")[0]] += 1
            continue
        row = dict(row, uncertain=uncertain)
        passed.append(row)
        if uncertain:
            unsure.append(row["id"])
    # 「亲爱的」开头不超过 20%：以整份训练集为准，在 export 时统一控制
    dear = [r for r in passed if r["reply"].startswith("亲爱的")]
    limit = int(DEAR_MAX * len(passed))
    if False and len(dear) > limit:
        drop = {r["id"] for r in dear[limit:]}
        for r in passed:
            if r["id"] in drop:
                rejected.append(dict(r, reject=["dear_quota"]))
                reason_count["dear_quota"] += 1
        passed = [r for r in passed if r["id"] not in drop]
    _write(run_dir / "filtered.jsonl", passed)
    _write(run_dir / "rejected.jsonl", rejected)
    # 抽查：10–20% + 拿不准的，每批不超过 batch 条
    rng = random.Random(seed)
    ids = {r["id"] for r in passed}
    pick = set(i for i in unsure if i in ids)
    rest = [r["id"] for r in passed if r["id"] not in pick]
    pick |= set(rng.sample(rest, min(len(rest), max(1, int(spot_rate * len(passed))))))
    spot = [r for r in passed if r["id"] in pick]
    for old in run_dir.glob("spot_[0-9][0-9].txt"):
        old.unlink()
    for n in range(0, len(spot), batch):
        lines = []
        for r in spot[n:n + batch]:
            lines.append("%s [%s]%s\n问：%s\n稿：%s\n答：%s\n" % (
                r["id"], r["category"],
                (" 拿不准:" + ",".join(r["uncertain"])) if r["uncertain"] else "",
                r["question"][:120], r["draft"][:160].replace("\n", " "),
                r["reply"][:300].replace("\n", " ")))
        (run_dir / ("spot_%02d.txt" % (n // batch + 1))).write_text("\n".join(lines), encoding="utf-8")
    by_cat = collections.Counter(r["category"] for r in rows)
    pass_cat = collections.Counter(r["category"] for r in passed)
    tokens = sum(int((r.get("usage") or {}).get("total") or 0) for r in rows)
    summary = {"samples": len(rows), "passed": len(passed), "rejected": len(rejected),
               "pass_rate": round(len(passed) / max(1, len(rows)), 3),
               "reasons": dict(reason_count.most_common()),
               "by_category": {c: [pass_cat[c], by_cat[c]] for c in by_cat},
               "dear_open": "%d/%d" % (sum(r["reply"].startswith("亲爱的") for r in passed), len(passed)),
               "spot_check": len(spot), "uncertain": len(unsure), "gen_tokens": tokens}
    (run_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


def cmd_apply_spot(run_dir, bad_file):
    bad = {}
    for line in Path(bad_file).read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts:
            bad[parts[0]] = parts[1] if len(parts) > 1 else "spot"
    rows = _rows(run_dir, "filtered.jsonl")
    keep = [r for r in rows if r["id"] not in bad]
    gone = [dict(r, reject=["spot:" + bad[r["id"]]]) for r in rows if r["id"] in bad]
    _write(run_dir / "filtered.jsonl", keep)
    with (run_dir / "rejected.jsonl").open("a", encoding="utf-8") as fh:
        for r in gone:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("spot rejected %d, kept %d" % (len(gone), len(keep)))


def to_messages(row):
    if row.get("format") == "points":  # r190: same layout points_stage.speak sends
        import points_stage as ps
        msgs = ps.build_messages(row["question"], ps.parse_points(row["draft"]),
                                 row.get("card_block") or "", row.get("history") or "")
    else:
        msgs = vs.build_messages(row["question"], row["draft"], row.get("card_block") or "",
                                 row.get("history") or "")
    return {"messages": msgs + [{"role": "assistant", "content": row["reply"]}],
            "meta": {"id": row["id"], "category": row["category"], "author": "deepseek"}}


def is_holdout(row_id, rate):
    """Deterministic split by dialogue id (all turns of one dialogue together)."""
    import hashlib
    base = str(row_id).split(".t")[0]
    return int(hashlib.sha1(base.encode("utf-8")).hexdigest()[:8], 16) % 1000 < rate * 1000


_QNORM_RE = re.compile(r"[\s\u3000，。！？、；：,.!?;:“”\"'「」『』《》（）()\[\]【】…—~～·•]+")


def question_hash(question):
    """sha256 of a normalised question; the tester shares only these hashes
    of sealed questions, the writer never sees the questions themselves."""
    import hashlib
    norm = _QNORM_RE.sub("", str(question or "")).lower()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def load_excludes(id_files=(), hash_files=()):
    """IDs (one per line, optional ``HOLDOUT:`` prefix) and question hashes."""
    ids, hashes = set(), set()
    for path in id_files or ():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip().split("HOLDOUT:")[-1].strip()
            if line and not line.startswith("#"):
                ids.add(line)
    for path in hash_files or ():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            line = line.strip().lower()
            if re.fullmatch(r"[0-9a-f]{64}", line):
                hashes.add(line)
    return ids, hashes


def excluded(row, ids, hashes):
    rid = str(row.get("id") or "")
    if rid in ids or rid.split(".t")[0] in ids:
        return True
    return bool(hashes) and question_hash(row.get("question")) in hashes


def cmd_export(run_dirs, out, holdout=0.1, ids=(), hashes=(), recheck=False):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    train, h, skipped = [], 0, 0
    ids, hashes = set(ids or ()), set(hashes or ())
    # recheck: rows filtered by an older rule set are checked again with the
    # current rules (r172: stricter oow/latin, offer_after_refusal, opening).
    known, demos = (_known(), _demo_replies()) if recheck else ((), ())
    rechecked = collections.Counter()
    for run_dir in run_dirs:
        held = []
        for row in _rows(run_dir, "filtered.jsonl"):
            if excluded(row, ids, hashes):
                skipped += 1
                continue
            if recheck:
                reasons, _ = check(row, known, demos)
                if reasons:
                    for x in reasons:
                        rechecked[x.split(":")[0]] += 1
                    rechecked["_rows"] += 1
                    continue
            if is_holdout(row["id"], holdout):
                held.append(row)
            else:
                train.append(row)
        _write(run_dir / "holdout.jsonl", held)
        h += len(held)
    # 「亲爱的」开头不超过整份训练集的 20%：超出的按编号顺序丢弃
    dear = [r for r in train if r["reply"].startswith("亲爱的")]
    others = len(train) - len(dear)
    keep_dear = min(len(dear), int(DEAR_MAX * others / (1 - DEAR_MAX)))
    drop = {r["id"] for r in sorted(dear, key=lambda r: r["id"])[keep_dear:]}
    train = [r for r in train if r["id"] not in drop]
    with out.open("w", encoding="utf-8") as fh:
        for row in train:
            fh.write(json.dumps(to_messages(row), ensure_ascii=False) + "\n")
    print("exported %d -> %s; holdout %d; dear_open %d (dropped %d); excluded %d"
          % (len(train), out, h, keep_dear, len(drop), skipped))
    if recheck:
        print("recheck dropped %d rows: %s" % (rechecked.pop("_rows", 0),
                                               dict(rechecked.most_common())))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["filter", "apply-spot", "export", "hash"])
    ap.add_argument("--run", action="append", default=[])
    ap.add_argument("--exclude-ids", action="append", default=[])
    ap.add_argument("--exclude-hashes", action="append", default=[])
    ap.add_argument("--recheck", action="store_true",
                    help="export: drop rows that fail the current check() rules")
    ap.add_argument("--questions", default="",
                    help="hash: jsonl with a question field (or plain lines) → sha256 per line")
    ap.add_argument("--bad", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--spot-rate", type=float, default=0.15)
    ap.add_argument("--holdout", type=float, default=0.1)
    args = ap.parse_args()
    dirs = [OUT_ROOT / r for r in args.run]
    if args.step == "hash":
        for line in Path(args.questions).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                q = json.loads(line).get("question")
            except (ValueError, AttributeError):
                q = line
            print(question_hash(q))
        return
    if not dirs:
        ap.error("--run is required")
    if args.step == "filter":
        cmd_filter(dirs[0], args.spot_rate)
    elif args.step == "apply-spot":
        cmd_apply_spot(dirs[0], args.bad)
    else:
        ids, hashes = load_excludes(args.exclude_ids, args.exclude_hashes)
        cmd_export(dirs, args.out or str(ROOT / "data" / "voice_train" / "train.jsonl"),
                   args.holdout, ids, hashes, args.recheck)


if __name__ == "__main__":
    main()
