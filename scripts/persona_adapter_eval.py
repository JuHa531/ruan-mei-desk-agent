"""直接评估本地 QLoRA adapter，生成可锁定的盲答，或诊断资料复述与事实归属。"""

import argparse
import json
import math
import os
import sys
from pathlib import Path

import persona_dataset as dataset
import persona_eval as evaluation
from train_qlora import ASSISTANT_HEADER, NO_THINK_PREFIX, official_as_chat, to_text


def read_probes(questions, official, ids, *, contrast=None):
    if official:
        records = official_as_chat(dataset.read_jsonl(official), None)
        rows = [{"id": row["id"], "prompt": row["instruction"], "record": row}
                for row in records]
    elif contrast:
        rows = evaluation.read_question_items(contrast)
        for row in rows:
            rid = row.get("id")
            if not isinstance(rid, str) or not rid.strip():
                raise evaluation.EvalError("对照诊断缺少题号")
            expected = row.get("expected")
            alternatives = row.get("alternatives")
            if not isinstance(alternatives, list) or not alternatives:
                raise evaluation.EvalError("%s 缺少对照续句" % rid)
            choices = [expected, *alternatives]
            if (any(not isinstance(choice, str) or not choice or choice != choice.strip()
                    or dataset.has_encoding_damage(choice) for choice in choices)
                    or len(set(choices)) != len(choices)):
                raise evaluation.EvalError("%s 对照续句为空、重复或损坏" % rid)
    else:
        rows = [{"id": row["id"], "prompt": row["prompt"], "category": row.get("category", "")}
                for path in questions for row in evaluation.read_question_items(path)]
    by_id = {row["id"]: row for row in rows}
    if not rows or len(by_id) != len(rows):
        raise evaluation.EvalError("探针为空或题号有重复")
    unknown = set(ids or ()) - by_id.keys()
    if unknown:
        raise evaluation.EvalError("找不到题号：%s" % ", ".join(sorted(unknown)))
    return [by_id[rid] for rid in ids] if ids else rows


def ensure_no_think_prefix(prompt):
    """让生成前缀与训练文本一致。

    思考型模板在 add_generation_prompt 后自带空思考块；非思考型 Instruct
    模板只给 assistant 头，需要在这里补上同一段字面前缀。
    """
    if prompt.endswith(ASSISTANT_HEADER):
        prompt += NO_THINK_PREFIX
    if not prompt.endswith(ASSISTANT_HEADER + NO_THINK_PREFIX):
        raise evaluation.EvalError("生成模板未使用训练时的空思考前缀")
    return prompt


def response_nll(torch, model, tokenizer, prompt, inputs, record):
    full_text = to_text(record, tokenizer, no_think=True)
    full = tokenizer(full_text, add_special_tokens=False, return_tensors="pt").to(model.device)
    start = inputs.input_ids.shape[1]
    if not full_text.startswith(prompt) or not torch.equal(full.input_ids[:, :start], inputs.input_ids):
        raise evaluation.EvalError("%s 的资料正文与生成前缀边界不一致" % record["id"])
    labels = full.input_ids[0, start:]
    end = (labels == tokenizer.eos_token_id).nonzero()
    if not len(end) or end[0].item() == 0:
        raise evaluation.EvalError("%s 缺少资料正文或结束标记" % record["id"])
    count = end[0].item()
    labels = labels[:count]
    logits = model(**full, use_cache=False).logits[0, start - 1:start + count - 1]
    # 分块转 FP32，避免长故事一次复制整段词表 logits。
    loss = sum(torch.nn.functional.cross_entropy(logits[i:i + 32].float(),
                                               labels[i:i + 32], reduction="sum").item()
               for i in range(0, count, 32))
    if not math.isfinite(loss):
        raise evaluation.EvalError("%s 的资料正文 loss 无效" % record["id"])
    return {"body_tokens": count, "body_nll": loss / count}


def divergence_indices(token_lists):
    expected, *alternatives = token_lists
    indices = []
    for alternative in alternatives:
        for index, (left, right) in enumerate(zip(expected, alternative)):
            if left != right:
                indices.append(index)
                break
        else:
            raise evaluation.EvalError("对照续句 token 相同或互为前缀")
    return indices


def contrast_scores(torch, model, tokenizer, prompt, inputs, row):
    # 这些续句只用于诊断。对照两个 token 时，它们之前的上下文完全相同。
    candidates = [row["expected"], *row["alternatives"]]
    start = inputs.input_ids.shape[1]
    prompt_ids = inputs.input_ids.cpu()
    suffixes = []
    for candidate in candidates:
        full = tokenizer(prompt + candidate, add_special_tokens=False, return_tensors="pt")
        if not torch.equal(full.input_ids[:, :start], prompt_ids):
            raise evaluation.EvalError("%s 的对照续句改变了生成前缀边界" % row["id"])
        suffixes.append(full.input_ids[0, start:].tolist())
    expected, *alternatives = suffixes
    indices = divergence_indices(suffixes)
    # 最后一列 logits 预测下一个 token，因此无需把分歧 token 本身送入模型。
    shared_ids = prompt_ids.new_tensor([expected[:max(indices)]])
    prefix_ids = torch.cat((prompt_ids, shared_ids), dim=1).to(model.device)
    logits = model(input_ids=prefix_ids, use_cache=False).logits[0]
    comparisons = []
    for text, alternative, index in zip(candidates[1:], alternatives, indices):
        distribution = logits[start + index - 1].float()
        margin = (distribution[expected[index]] - distribution[alternative[index]]).item()
        if not math.isfinite(margin):
            raise evaluation.EvalError("%s 的对照续句分差无效" % row["id"])
        comparisons.append({"alternative": text, "shared_tokens": index,
                            "expected_token": tokenizer.decode([expected[index]]),
                            "alternative_token": tokenizer.decode([alternative[index]]),
                            "log_odds": margin})
    return {"expected": candidates[0], "comparisons": comparisons}


def generate_answer(torch, model, tokenizer, inputs, temperature, seed, repetition_penalty):
    torch.manual_seed(seed)
    sampling = {"temperature": temperature, "top_p": .9} if temperature else {}
    tokens = model.generate(**inputs, do_sample=bool(temperature), max_new_tokens=192,
                            repetition_penalty=repetition_penalty, **sampling)
    completion = tokens[0, inputs.input_ids.shape[1]:]
    return {"answer": tokenizer.decode(completion, skip_special_tokens=True).strip(),
            "completion_tokens": len(completion),
            "ended": bool(len(completion) and completion[-1].item() == tokenizer.eos_token_id)}


def run(args):
    rows = read_probes(args.questions, args.official, args.ids, contrast=args.contrast)
    system = dataset.blind_system(system_path=args.system_file)
    if args.official and any(row["record"].get("system") != system for row in rows):
        raise evaluation.EvalError("探针 system 与官方资料训练行不一致")
    model_path = args.base_model or str(args.adapter)
    identity = {"model": model_path, "endpoint": "local:unsloth-adapter",
                "adapter_dir": "", "adapter_sha256": "",
                "system_source": str(args.system_file), "system_sha256": dataset.system_digest(system),
                "system_chars": len(system), "known_facts_given": False,
                "temperature": args.temperature, "seed": args.seed,
                "repetition_penalty": args.repetition_penalty, "created_at": evaluation.now()}
    if args.adapter:
        files = evaluation.read_adapter_dir(args.adapter)
        config = dataset.read_json(args.adapter / "adapter_config.json")
        identity.update(model=config["base_model_name_or_path"], adapter_dir=str(args.adapter.resolve()),
                        adapter_sha256=evaluation.adapter_fingerprint(files))
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    # Unsloth 要先于 transformers/peft 导入；只读工具和单测无需训练依赖。
    from unsloth import FastLanguageModel
    import torch

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=model_path, max_seq_length=1024, load_in_4bit=True)
    FastLanguageModel.for_inference(model)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as output, torch.inference_mode():
        for row in rows:
            text = row["prompt"]
            messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]
            prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True,
                                                   enable_thinking=False)
            # 非思考型 Instruct 模板只输出 assistant 头，不会自己补空思考块；
            # 训练时回答前有这一段，推理必须补上同样的字面前缀。
            prompt = ensure_no_think_prefix(prompt)
            inputs = tokenizer(prompt, add_special_tokens=False, return_tensors="pt").to(model.device)
            prompt_mode = "blind"
            if args.contrast:
                prompt_mode = "contrast-diagnostic"
            elif args.official:
                prompt_mode = "official-diagnostic"
            result = {**identity, "id": row["id"], "prompt": text, "category": row.get("category", ""),
                      "prompt_mode": prompt_mode}
            if not args.official or args.generate_official:
                result.update(generate_answer(torch, model, tokenizer, inputs, args.temperature, args.seed,
                                              args.repetition_penalty))
                if not result["answer"] and not args.official:
                    raise evaluation.EvalError("%s 返回空回答" % row["id"])
            if args.official:
                result.update(response_nll(torch, model, tokenizer, prompt, inputs, row["record"]))
            if args.contrast:
                result.update(contrast_scores(torch, model, tokenizer, prompt, inputs, row))
            output.write(json.dumps(result, ensure_ascii=False) + "\n")
            output.flush()
            print("[%s] %d tokens" % (row["id"], result.get("completion_tokens", result.get("body_tokens"))),
                  flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    model = parser.add_mutually_exclusive_group(required=True)
    model.add_argument("--adapter", type=Path)
    model.add_argument("--base-model", help="同一基座的本地缓存模型名，用于无 adapter 对照")
    parser.add_argument("--system-file", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--temperature", type=float, default=.65)
    parser.add_argument("--seed", type=int, default=20261112)
    parser.add_argument("--repetition-penalty", type=float, default=1.05)
    parser.add_argument("--ids", nargs="+")
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--questions", type=Path, nargs="+", help="封存盲评题面或独立留出题面")
    inputs.add_argument("--official", type=Path, help="训练资料 JSONL，逐行记录正文 token loss")
    inputs.add_argument("--contrast", type=Path, help="独立诊断 JSONL，续写后比较两种归属的首个分歧 token")
    parser.add_argument("--generate-official", action="store_true", help="同时生成标题提示的续写诊断")
    args = parser.parse_args(argv)
    if not math.isfinite(args.temperature) or args.temperature < 0:
        parser.error("--temperature 必须为有限的非负数")
    if not math.isfinite(args.repetition_penalty) or args.repetition_penalty <= 0:
        parser.error("--repetition-penalty 必须为有限的正数")
    if args.ids and len(args.ids) != len(set(args.ids)):
        parser.error("--ids 不得重复")
    if args.generate_official and not args.official:
        parser.error("--generate-official 需要 --official")
    try:
        run(args)
    except (dataset.PersonaDataError, evaluation.EvalError, FileExistsError) as exc:
        print("[失败] %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
