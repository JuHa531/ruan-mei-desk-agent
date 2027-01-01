# -*- coding: utf-8 -*-
r"""
阮·梅语音习惯 A/B 盲听工具。

它不负责跑 TTS，只负责把「旧配置」和「新配置」合成出的同名 WAV 变成
可盲听的 A/B 表，再按 15 条台词的门槛判定。

用法：
    # 1. 生成计划；旧/新两版分别合成到 old/ 和 new/，文件名用 V01.wav ... V15.wav
    python scripts/voice_ab_eval.py prepare --out work/persona-20261112/voice

    # 2. 先填 synthesis_conditions.json（同一参考音频/采样，只换 TTS 配置），
    #    再响度对齐并随机化 A/B；没有 ffmpeg 或前提缺项会直接拒绝
    python scripts/voice_ab_eval.py ab --old work/persona-20261112/voice/old \
        --new work/persona-20261112/voice/new --out work/persona-20261112/voice/ab

    # 3. 两名评审只填 prefer=A/B/tie 与 issues；新旧由 score 解盲
    python scripts/voice_ab_eval.py score --out work/persona-20261112/voice/ab \
        --reviews work/persona-20261112/voice/ab/reviewer_a.json \
                  work/persona-20261112/voice/ab/reviewer_b.json

门槛：两名评审都判新版更好的条目 >= 11/15，且新版没有漏读、重复或截断。
"""

import argparse
import hashlib
import json
import random
import shutil
import subprocess
import sys
import wave
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import persona_dataset as dataset  # noqa: E402

ROOT = dataset.ROOT
PERSONA_DIR = dataset.PERSONA_DIR
DEFAULT_OUT = ROOT / "work" / "persona-20261112" / "voice"
THRESHOLDS = {"new_wins": 11, "serious_issues": 0}
SERIOUS = ("omission", "repeat", "truncation")
ISSUES = SERIOUS + ("pronunciation", "other")

# 与 app/office_tools.py、scripts/finetune_tts.py 一致：先找装好的完整版，
# 再退回 PATH。只查 PATH 会让「系统里没有 ffmpeg」变成静默降级。
FFMPEG_CANDIDATES = (
    r"H:\ai\ffmpeg\ffmpeg-9.0.2-essentials_build\bin\ffmpeg.exe",
    r"C:\ffmpeg\bin\ffmpeg.exe",
)
CONDITION_FIELDS = ("reference_audio", "tts_config", "sampling")


class VoiceError(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_voice(base=PERSONA_DIR):
    rows = dataset.read_jsonl(Path(base) / "voice_holdout_v1.jsonl")
    dataset.validate_voice(rows)
    return rows


def find_ffmpeg():
    for candidate in FFMPEG_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    for name in ("ffmpeg.exe", "ffmpeg"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def texts_digest(texts):
    joined = "\n".join(str(text) for text in texts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def validate_conditions(data, expected_texts_sha=None):
    """校验「旧/新两版只差在 TTS 配置上」这个前提。

    同一参考音频、同一文本、同一采样参数是语音 A/B 能归因于模型的前提；
    旧/新配置还必须不同，否则 A/B 没有自变量。任何一项不成立都直接报错，
    不允许「先听再解释」。
    """
    if not isinstance(data, dict):
        raise VoiceError("synthesis_conditions.json 不是 JSON 对象")
    if expected_texts_sha and str(data.get("texts_sha256") or "") != expected_texts_sha:
        raise VoiceError("synthesis_conditions.json 的 texts_sha256 与当前台词不一致；"
                         "台词改过就要重新 prepare 并重填")
    blocks = {}
    for side in ("old", "new"):
        block = data.get(side)
        if not isinstance(block, dict):
            raise VoiceError("synthesis_conditions.json 缺少 %s 段" % side)
        clean = {}
        for field in CONDITION_FIELDS:
            value = str(block.get(field) or "").strip()
            if not value:
                raise VoiceError("synthesis_conditions.json 的 %s.%s 还没填" % (side, field))
            clean[field] = value
        blocks[side] = clean
    if blocks["old"]["reference_audio"] != blocks["new"]["reference_audio"]:
        raise VoiceError("旧/新两版用的不是同一参考音频；盲听差异会混入音色变化")
    if blocks["old"]["sampling"] != blocks["new"]["sampling"]:
        raise VoiceError("旧/新两版的采样参数不同；盲听差异会混入采样差异")
    if blocks["old"]["tts_config"] == blocks["new"]["tts_config"]:
        raise VoiceError("旧/新两版的 TTS 配置相同，A/B 没有自变量")
    # 保留 texts_sha256：ab 会把它写进 ab_key，score 再拿同一份做复核。
    return {"texts_sha256": str(data.get("texts_sha256") or ""),
            "old": blocks["old"], "new": blocks["new"]}


def prepare(out_dir=DEFAULT_OUT, base=PERSONA_DIR):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = load_voice(base)
    plan = {
        "version": 1,
        "created_at": now(),
        "seed": 20261112,
        "instructions": "用旧语音配置把每条合成到 old/<id>.wav，用新配置合成到 new/<id>.wav；文本必须逐字一致，不做外部变调。",
        "items": [{
            "id": row["id"],
            "category": row["category"],
            "emotion": row["emotion"],
            "text": row["text"],
            "old_audio": "old/%s.wav" % row["id"],
            "new_audio": "new/%s.wav" % row["id"],
        } for row in rows],
    }
    dataset.write_json(out / "voice_plan.json", plan)
    dataset.write_json(out / "synthesis_conditions.json", {
        "version": 1,
        "texts_sha256": texts_digest([row["text"] for row in rows]),
        "instructions": ("旧/新两版必须是同一参考音频、同一文本、同一采样参数，"
                         "只允许 TTS 模型/配置不同。两段都填满后 ab 才肯跑；"
                         "填不出来的前提就是还没落实的验收前提。"),
        "old": {"reference_audio": "", "tts_config": "", "sampling": ""},
        "new": {"reference_audio": "", "tts_config": "", "sampling": ""},
    })
    (out / "README.txt").write_text(
        "1. 用旧配置合成到 old/，新配置合成到 new/；文件名 V01.wav ... V15.wav。\n"
        "2. 每条文本必须与 voice_holdout_v1.jsonl 逐字一致。\n"
        "3. 填好 synthesis_conditions.json：同一参考音频、同一采样参数，只让 TTS 配置不同；"
        "填不满时 ab 会拒绝运行。\n"
        "4. 运行 ab 子命令做响度对齐和随机化；评审只打开 listen.html/听感表。\n"
        "5. 评审只填 prefer=A/B/tie 与 issues_a/issues_b；issues 取值：%s。\n"
        "6. score 解盲 A/B（评审不需要知道哪份是新版），只统计新版的问题；"
        "没有 normalized=true 的 A/B 不能计分。\n"
        % ", ".join(ISSUES),
        encoding="utf-8",
    )
    print("[完成] 语音计划 %d 条：%s" % (len(rows), out / "voice_plan.json"))
    print("[待填] 合成前提：%s" % (out / "synthesis_conditions.json"))
    print("[下一步] 合成 old/ 与 new/、填好前提后运行 ab 子命令")


def wav_duration(path):
    try:
        with wave.open(str(path), "rb") as handle:
            rate = handle.getframerate()
            frames = handle.getnframes()
    except (OSError, wave.Error) as exc:
        raise VoiceError("%s 不是可读 WAV：%s" % (path, exc))
    if not rate or not frames:
        raise VoiceError("%s 是空音频" % path)
    return frames / float(rate)


def normalize(src, dst, ffmpeg):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not ffmpeg:
        raise VoiceError("没有 ffmpeg，不能做响度匹配；不允许原样复制后直接盲听")
    command = [
        ffmpeg, "-y", "-loglevel", "error", "-i", str(src),
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "pcm_s16le", str(dst),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise VoiceError("ffmpeg 处理 %s 失败：%s" % (src, result.stderr[-500:]))
    return "ffmpeg loudnorm -16 LUFS"


def ab(old_dir, new_dir, out_dir, plan_path=None, seed=None, conditions_path=None):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    plan = dataset.read_json(plan_path or (out.parent / "voice_plan.json"))
    seed = plan.get("seed", 20261112) if seed is None else seed

    # 合成前提先于听感：同一参考音频、同一文本、同一采样参数，只让 TTS 配置
    # 不同。缺一项就不跑，免得把音色/采样差异误读成「新模型更像」。
    conditions_file = Path(conditions_path) if conditions_path else (
        out.parent / "synthesis_conditions.json")
    if not conditions_file.exists():
        raise VoiceError("找不到 %s：先填新旧两版的参考音频、TTS 配置与采样参数，"
                         "否则 A/B 的差异无法归因" % conditions_file)
    conditions = validate_conditions(
        dataset.read_json(conditions_file),
        texts_digest([item["text"] for item in plan["items"]]),
    )

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise VoiceError("找不到 ffmpeg，做不了响度匹配；盲听会偏向更响的一侧，不能计分。"
                         "请安装 ffmpeg 或把它加入 PATH；已检查：%s"
                         % "、".join(FFMPEG_CANDIDATES))

    rng = random.Random(seed)
    notes = []
    sheet, key = [], {}

    for item in plan["items"]:
        rid = item["id"]
        old_path = Path(old_dir) / ("%s.wav" % rid)
        new_path = Path(new_dir) / ("%s.wav" % rid)
        if not old_path.exists() or not new_path.exists():
            raise VoiceError("缺少 %s 的旧版或新版 WAV" % rid)
        old_norm = out / "_norm_old" / ("%s.wav" % rid)
        new_norm = out / "_norm_new" / ("%s.wav" % rid)
        notes.append("%s 旧版：%s" % (rid, normalize(old_path, old_norm, ffmpeg)))
        notes.append("%s 新版：%s" % (rid, normalize(new_path, new_norm, ffmpeg)))
        for label, path in (("old", old_norm), ("new", new_norm)):
            duration = wav_duration(path)
            if duration < 0.5:
                raise VoiceError("%s 的 %s 只有 %.2f 秒" % (rid, label, duration))

        flip = rng.random() < 0.5
        a_src, b_src = (new_norm, old_norm) if flip else (old_norm, new_norm)
        a_dst = out / "a" / ("%s.wav" % rid)
        b_dst = out / "b" / ("%s.wav" % rid)
        a_dst.parent.mkdir(parents=True, exist_ok=True)
        b_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(a_src, a_dst)
        shutil.copyfile(b_src, b_dst)
        sheet.append({
            "id": rid,
            "category": item["category"],
            "text": item["text"],
            "a": "a/%s.wav" % rid,
            "b": "b/%s.wav" % rid,
            "normalized": True,
        })
        key[rid] = {"new": "A" if flip else "B", "old": "B" if flip else "A"}

    dataset.write_jsonl(out / "listen_sheet.jsonl", sheet)
    dataset.write_json(out / "ab_key.json", {
        "seed": seed,
        "mapping": key,
        "notes": notes,
        "normalized": True,
        "normalizer": "ffmpeg loudnorm",
        "ffmpeg": ffmpeg,
        "loudness_target": "-16 LUFS",
        "conditions": conditions,
    })
    dataset.write_json(out / "review_template.json", {
        "reviewer": "",
        "instructions": ("只根据听感填 prefer=A/B/tie，issues_a/issues_b 可多选；"
                         "不要打开 ab_key.json，也不要猜哪份是新版。"),
        "items": [{
            "id": item["id"],
            "prefer": None,
            "issues_a": [],
            "issues_b": [],
            "note": "",
        } for item in sheet],
    })
    write_html(out / "listen.html", sheet)
    print("[完成] A/B 盲听表：%s（%d 条）" % (out / "listen_sheet.jsonl", len(sheet)))
    print("[封存] 映射：%s（评审完成前不要打开）" % (out / "ab_key.json"))


def write_html(path, sheet):
    rows = []
    for item in sheet:
        rows.append(
            "<section><h2>%s · %s</h2><p>%s</p>"
            "<p>A <audio controls preload=none src=\"%s\"></audio></p>"
            "<p>B <audio controls preload=none src=\"%s\"></audio></p></section>"
            % (item["id"], item["category"], item["text"], item["a"], item["b"])
        )
    html = (
        "<!doctype html><meta charset=utf-8><title>阮·梅语音 A/B 盲听</title>"
        "<style>body{font-family:system-ui;max-width:760px;margin:24px auto;line-height:1.6}"
        "section{border-top:1px solid #ddd;padding:12px 0}audio{width:100%}</style>"
        "<h1>语音 A/B 盲听</h1><p>不要打开 ab_key.json；按听感记录偏好与问题。</p>"
        + "".join(rows)
    )
    Path(path).write_text(html, encoding="utf-8")


def _load_reviews(paths):
    reviews = []
    for path in paths:
        data = dataset.read_json(path)
        items = data.get("items") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise VoiceError("%s 缺少 items" % path)
        by_id = {}
        for item in items:
            rid = item.get("id")
            if not rid or rid in by_id:
                raise VoiceError("%s 的 id 重复或缺失" % path)
            by_id[rid] = item
        name = (data.get("reviewer") if isinstance(data, dict) else "") or Path(path).stem
        reviews.append({"name": name, "items": by_id})
    if len(reviews) < 2:
        raise VoiceError("至少需要两名评审")
    if len({review["name"] for review in reviews}) != len(reviews):
        raise VoiceError("评审名重复")
    return reviews


def score(ab_dir, review_paths, out_path=None):
    ab_dir = Path(ab_dir)
    key_doc = dataset.read_json(ab_dir / "ab_key.json")
    if not isinstance(key_doc, dict):
        raise VoiceError("ab_key.json 不是 JSON 对象")
    key = key_doc.get("mapping") or {}
    if not isinstance(key, dict) or len(key) != 15:
        raise VoiceError("ab_key.json 的映射应为 15 条，实际 %d"
                         % (len(key) if isinstance(key, dict) else 0))
    # 没有响度匹配的 A/B 不能计分：旧/新音量不等时，偏好会系统性偏向更响的一侧。
    # 以前这里只读 mapping，note 里的「未做响度匹配」永远到不了判据。
    if key_doc.get("normalized") is not True:
        raise VoiceError("ab_key.json 没有 normalized=true：音频可能没做响度匹配，"
                         "盲听偏好会偏向更响的一侧，不能计分。请重跑 ab。")
    conditions = key_doc.get("conditions")
    if not conditions:
        raise VoiceError("ab_key.json 没有记录合成前提（参考音频/采样参数），不能计分；"
                         "请填好 synthesis_conditions.json 后重跑 ab。")
    plan_file = ab_dir.parent / "voice_plan.json"
    texts_sha = None
    if plan_file.exists():
        plan = dataset.read_json(plan_file)
        texts_sha = texts_digest([item["text"] for item in plan.get("items") or []])
    validate_conditions(conditions, texts_sha)

    reviews = _load_reviews(review_paths)
    all_ids = set(key)
    for review in reviews:
        missing = all_ids - set(review["items"])
        extra = set(review["items"]) - all_ids
        if missing or extra:
            raise VoiceError("评审 %s 缺 %d 题、多 %d 题" % (review["name"], len(missing), len(extra)))
        for rid, item in review["items"].items():
            if item.get("prefer") not in ("A", "B", "tie"):
                raise VoiceError("%s 的 %s prefer 必须是 A/B/tie（评审只选槽位，"
                                 "新旧由 score 解盲）" % (review["name"], rid))
            for key_name in ("issues_a", "issues_b"):
                values = item.get(key_name) or []
                if not isinstance(values, list) or any(value not in ISSUES for value in values):
                    raise VoiceError("%s 的 %s %s 含未知问题" % (review["name"], rid, key_name))

    new_wins = 0
    ties = 0
    old_wins = 0
    serious = []
    by_category = {}
    items = []
    sheet = {item["id"]: item for item in dataset.read_jsonl(ab_dir / "listen_sheet.jsonl")}
    unnormalized = sorted(rid for rid in all_ids
                          if sheet.get(rid, {}).get("normalized") is not True)
    if unnormalized:
        raise VoiceError("listen_sheet.jsonl 有 %d 条没有响度匹配记录（如 %s），不能计分"
                         % (len(unnormalized), unnormalized[0]))
    for rid in sorted(all_ids):
        entry = key[rid]
        side = str(entry.get("new") or "") if isinstance(entry, dict) else ""
        if side not in ("A", "B"):
            raise VoiceError("ab_key.json 的 %s 没有合法的 new 槽位" % rid)
        # 评审填的是槽位 A/B/tie，这里才解盲成 new/old。
        prefs = []
        for review in reviews:
            raw = review["items"][rid]["prefer"]
            prefs.append("tie" if raw == "tie" else ("new" if raw == side else "old"))
        item_new = all(pref == "new" for pref in prefs)
        item_old = all(pref == "old" for pref in prefs)
        item_tie = all(pref == "tie" for pref in prefs)
        new_wins += int(item_new)
        old_wins += int(item_old)
        ties += int(item_tie)

        # 新版在 A 槽就取 issues_a，在 B 槽就取 issues_b；取错一侧会让
        # 漏读/重复/截断永远数不到，门槛形同虚设。
        new_issue_key = "issues_a" if side == "A" else "issues_b"
        issues = []
        for review in reviews:
            issues.extend(review["items"][rid].get(new_issue_key) or [])
        serious_here = sorted(set(issues) & set(SERIOUS))
        if serious_here:
            serious.append({"id": rid, "issues": serious_here})

        category = sheet.get(rid, {}).get("category", "")
        bucket = by_category.setdefault(category, {"total": 0, "new_wins": 0, "serious": 0})
        bucket["total"] += 1
        bucket["new_wins"] += int(item_new)
        bucket["serious"] += int(bool(serious_here))
        items.append({
            "id": rid,
            "category": category,
            "new_side": side,
            "preference": prefs,
            "new_issues": sorted(set(issues)),
            "serious": serious_here,
        })

    passed = new_wins >= THRESHOLDS["new_wins"] and len(serious) <= THRESHOLDS["serious_issues"]
    report = {
        "generated_at": now(),
        "thresholds": THRESHOLDS,
        "normalized": key_doc.get("normalized"),
        "ffmpeg": key_doc.get("ffmpeg", ""),
        "loudness_target": key_doc.get("loudness_target", ""),
        "conditions": key_doc.get("conditions"),
        "counts": {"total": len(all_ids), "new_wins": new_wins, "old_wins": old_wins, "ties": ties, "serious_items": len(serious)},
        "by_category": by_category,
        "serious": serious,
        "passed": passed,
        "items": items,
    }
    out = Path(out_path or (ab_dir / "voice_report.json"))
    dataset.write_json(out, report)
    print("[结果] 双人一致偏好新版 %d/15（门槛 %d）" % (new_wins, THRESHOLDS["new_wins"]))
    print("[结果] 新版漏读/重复/截断 %d 条（门槛 %d）" % (len(serious), THRESHOLDS["serious_issues"]))
    print("[结果] %s" % ("通过" if passed else "未通过"))
    print("[报告] %s" % out)
    return 0 if passed else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description="阮·梅语音 A/B 盲听")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("prepare")
    p.add_argument("--out", default=str(DEFAULT_OUT))
    p.add_argument("--base", default=str(PERSONA_DIR))

    a = sub.add_parser("ab")
    a.add_argument("--old", required=True)
    a.add_argument("--new", required=True)
    a.add_argument("--out", default=str(DEFAULT_OUT / "ab"))
    a.add_argument("--plan", default="")
    a.add_argument("--seed", type=int, default=None)
    a.add_argument("--conditions", default="",
                   help="默认读 <out>/../synthesis_conditions.json；缺项会拒绝运行")

    s = sub.add_parser("score")
    s.add_argument("--out", default=str(DEFAULT_OUT / "ab"))
    s.add_argument("--reviews", nargs="+", required=True)
    s.add_argument("--report", default="")

    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            prepare(args.out, args.base)
        elif args.command == "ab":
            ab(args.old, args.new, args.out, args.plan or None, args.seed,
               args.conditions or None)
        else:
            return score(args.out, args.reviews, args.report or None)
    except (VoiceError, dataset.PersonaDataError, OSError) as exc:
        print("[失败] %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
