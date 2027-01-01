# -*- coding: utf-8 -*-
r"""
「先自行回答 → 只给反馈 → 重答」的训练数据生成器。

关键约束：审稿人和重写步骤都看不到封存原文，也不允许给出替代台词；
审稿只指出事实、立场、措辞、节奏四类问题。人工复核后才进入训练集。

用法：
    python scripts/persona_feedback.py run `
        --endpoint http://127.0.0.1:11434 --model ruanmei `
        --out work/persona-20261112/feedback/candidates_v1.jsonl

    # 人工填写 decisions_v1.json：
    # {"D01":{"accept":true,"output":"可选的人工改稿"},"D02":{"accept":false}}
    python scripts/persona_feedback.py review `
        --candidates work/persona-20261112/feedback/candidates_v1.jsonl `
        --decisions work/persona-20261112/feedback/decisions_v1.json `
        --out work/persona-20261112/feedback/train_feedback_v1.jsonl
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import persona_dataset as dataset  # noqa: E402
import persona_eval as peval  # noqa: E402

ROOT = dataset.ROOT
DEFAULT_OUT = ROOT / "work" / "persona-20261112" / "feedback"

CRITIC_SYSTEM = """你是人设审稿人。你只指出问题，不写替代台词，也不提供“正确回答”。
逐项检查：
事实：有没有把推测说成定论、编造亲历、违背已知事实？
立场：被质疑是否先问依据；被夸是否平静；被冒犯是否略过；不确定是否直说；别人出错是否直接但不责备？
措辞：是否以「亲爱的」开头；是否完整短句；是否不用感叹号、网络流行语、卖萌、空洞安慰；是否不反复说「样本」「研究」？
节奏：是否两到三句；是否先结论后解释；是否没有碎句、连续省略号或反复称呼？
只输出 JSON：{"facts":[],"stance":[],"wording":[],"rhythm":[]}。
没有问题就返回空数组。不要输出 JSON 以外的文字。"""

REVISE_TEMPLATE = """【对方的话】
{instruction}

【你的初答】
{first}

【审稿意见】
{critique}

【重写要求】
只按审稿意见修改，不解释修改过程，不新增未经给出的事实。
保持两到三句，第一句以「亲爱的」开头，不用感叹号。"""


class FeedbackError(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_critique(text):
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return {"raw": text.strip()}
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return {"raw": text.strip()}
    if not isinstance(data, dict):
        return {"raw": text.strip()}
    return {key: data.get(key, []) for key in ("facts", "stance", "wording", "rhythm")}


def load_scenarios(path=None):
    rows = dataset.read_jsonl(path or (dataset.PERSONA_DIR / "drills_v1.jsonl"))
    dataset.validate_drills(rows)
    return rows


def run(endpoint, model, out_path, scenarios_path=None, api="ollama", api_key="",
        temperature=0.65, timeout=180, dry_run=False, limit=0, resume=False):
    scenarios = load_scenarios(scenarios_path)
    if limit:
        scenarios = scenarios[:limit]
    system = dataset.blind_system()
    if dry_run:
        item = scenarios[0]
        print("[actor system]\n%s" % system)
        print("\n[actor user]\n%s" % item["instruction"])
        print("\n[critic system]\n%s" % CRITIC_SYSTEM)
        print("\n[提示] dry-run 未调用模型")
        return []

    # 每生成一条就落盘：旧实现整批跑完才写，中途任一条重答不合规则整批丢弃。
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    existing = dataset.read_jsonl(out_path) if (resume and out_path.exists()) else []
    done = {row.get("id") for row in existing}
    handle = out_path.open("a" if existing else "w", encoding="utf-8", newline="\n")
    try:
        for index, item in enumerate(scenarios, 1):
            if item["id"] in done:
                print("[跳过] %s 已在 %s 里" % (item["id"], out_path))
                continue
            first = peval.call_model(
                endpoint, model,
                [{"role": "system", "content": system}, {"role": "user", "content": item["instruction"]}],
                api, api_key, temperature, timeout,
            )
            critique_text = peval.call_model(
                endpoint, model,
                [{"role": "system", "content": CRITIC_SYSTEM},
                 {"role": "user", "content": "【对方的话】\n%s\n\n【待审回答】\n%s" % (item["instruction"], first)}],
                api, api_key, temperature, timeout,
            )
            critique = parse_critique(critique_text)
            revise_prompt = REVISE_TEMPLATE.format(
                instruction=item["instruction"],
                first=first,
                critique=json.dumps(critique, ensure_ascii=False),
            )
            revised = peval.call_model(
                endpoint, model,
                [{"role": "system", "content": system}, {"role": "user", "content": revise_prompt}],
                api, api_key, temperature, timeout,
            )
            if not revised.startswith("亲爱的"):
                raise FeedbackError("%s 的重答没有以「亲爱的」开头" % item["id"])
            record = {
                "id": item["id"],
                "category": item.get("category", ""),
                "scene_id": item.get("scene_id", ""),
                "system": system,
                "instruction": item["instruction"],
                "first_answer": first,
                "critique": critique,
                "output": revised,
                "model": model,
                "created_at": now(),
                "reviewed": False,
            }
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            existing.append(record)
            done.add(item["id"])
            print("[%d/%d] %s 初答 %d 字 → 重答 %d 字"
                  % (index, len(scenarios), item["id"], len(first), len(revised)))
    finally:
        handle.close()

    print("[完成] 候选 %d 条：%s" % (len(existing), out_path))
    print("[下一步] 人工复核后运行 review；未复核的候选不得直接训练")


def review(candidates_path, decisions_path, out_path):
    candidates = {row["id"]: row for row in dataset.read_jsonl(candidates_path)}
    decisions = dataset.read_json(decisions_path)
    if isinstance(decisions, list):
        decisions = {row["id"]: row for row in decisions}
    holdout_scenes = {row["scene_id"] for row in
                      dataset.read_jsonl(dataset.PERSONA_DIR / "holdout_v1.jsonl")}
    system_text = dataset.blind_system()
    accepted, rejected = [], []
    for rid, decision in decisions.items():
        if rid not in candidates:
            raise FeedbackError("决定里的 %s 不在候选中" % rid)
        if not isinstance(decision, dict):
            raise FeedbackError("%s 的决定不是对象" % rid)
        if not decision.get("accept"):
            rejected.append(rid)
            continue
        # 候选可能由旧版生成，system 里还带【示例】等答案材料；一旦并入训练，
        # 就会把「提示里给答案」重新带回来。这里只认当前盲评 system。
        if dataset.norm(candidates[rid].get("system", "")) != dataset.norm(system_text):
            raise FeedbackError(
                "%s 的候选 system 不是当前 blind system，请用当前版本重新生成候选" % rid)
        scene = str(candidates[rid].get("scene_id") or "").strip()
        if not scene:
            raise FeedbackError("%s 的候选缺少 scene_id" % rid)
        if scene in holdout_scenes:
            raise FeedbackError("%s 的场景 %s 与封存题冲突" % (rid, scene))
        instruction = str(candidates[rid].get("instruction") or "").strip()
        if not instruction:
            raise FeedbackError("%s 的候选缺少 instruction" % rid)
        # 候选缺 output 时旧实现直接 KeyError；这里改成明确的数据错误，
        # 便于人工复核发现候选文件不完整，而不是抛未捕获异常。
        fallback = candidates[rid].get("output")
        if decision.get("output"):
            output = str(decision["output"]).strip()
        elif fallback is None:
            raise FeedbackError("%s 的候选缺少 output，决定里也没有人工改稿" % rid)
        else:
            output = str(fallback).strip()
        if not output.startswith("亲爱的"):
            raise FeedbackError("%s 的最终稿没有以「亲爱的」开头" % rid)
        if "！" in output or "!" in output:
            raise FeedbackError("%s 的最终稿出现感叹号" % rid)
        accepted.append({
            "id": "FB-" + rid,
            "category": candidates[rid].get("category", ""),
            "scene_id": scene,
            "system": system_text,
            "instruction": instruction,
            "output": output,
            "source": "feedback_reviewed",
            "split": "train",
        })
    if not accepted:
        raise FeedbackError("没有已接受的候选")
    dataset.write_jsonl(out_path, accepted)
    print("[完成] 接受 %d 条，拒绝 %d 条：%s" % (len(accepted), len(rejected), out_path))


def main(argv=None):
    parser = argparse.ArgumentParser(description="阮·梅反馈重写训练数据")
    sub = parser.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run")
    r.add_argument("--scenarios", default="")
    r.add_argument("--out", default=str(DEFAULT_OUT / "candidates_v1.jsonl"))
    r.add_argument("--endpoint", default="http://127.0.0.1:11434")
    r.add_argument("--model", default="ruanmei")
    r.add_argument("--api", choices=("ollama", "openai"), default="ollama")
    r.add_argument("--api-key", default="")
    r.add_argument("--temperature", type=float, default=0.65)
    r.add_argument("--timeout", type=float, default=180)
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--limit", type=int, default=0)
    r.add_argument("--resume", action="store_true",
                   help="跳过 --out 里已有的 id，接着上次继续生成")

    v = sub.add_parser("review")
    v.add_argument("--candidates", default=str(DEFAULT_OUT / "candidates_v1.jsonl"))
    v.add_argument("--decisions", required=True)
    v.add_argument("--out", default=str(DEFAULT_OUT / "train_feedback_v1.jsonl"))

    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            run(args.endpoint, args.model, args.out, args.scenarios or None, args.api,
                args.api_key, args.temperature, args.timeout, args.dry_run, args.limit,
                args.resume)
        else:
            review(args.candidates, args.decisions, args.out)
    except (FeedbackError, peval.EvalError, dataset.PersonaDataError, OSError) as exc:
        print("[失败] %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
