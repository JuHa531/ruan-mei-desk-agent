# -*- coding: utf-8 -*-
r"""
QLoRA 微调脚本 —— 按 8GB 显存（RTX 4060 Laptop）调好默认参数。

装环境（在 H:\ai\envs\llm 这个 conda 环境里，Python 3.11/3.12，不要用系统里的 3.13）
------------------------------------------------------------------------------
    pip install torch --index-url https://download.pytorch.org/whl/cu124
    pip install "unsloth[cu124-torch250] @ git+https://github.com/unslothai/unsloth.git"
    pip install hf_transfer          # 可选，下载模型更快

开跑
----
    python train_qlora.py --data H:\ai\data\train.jsonl --out H:\ai\out\run1

显存不够（报 CUDA out of memory）时，按这个顺序往下降：
    --max-seq-length 1024  ->  --lora-r 8  ->  --model unsloth/Qwen3-1.7B-unsloth-bnb-4bit

支持三种数据格式，自动识别：
    {"text": "..."}                                     续写式（原始笔记直接用这个）
    {"instruction": "...", "output": "..."}             指令式（最常用）
    {"messages": [{"role": "user", ...}, ...]}          多轮对话

官方角色故事与世界观用续写式单独放在 --data2：
    python train_qlora.py --data work/.../train_dialogue_v1.jsonl `
        --data2 work/.../train_official_v1.jsonl --out H:\ai\out\persona-v1 ...
    主数据是对话格式时，脚本会把每条 --data2 文本包成「中性资料指令 + 原文
    作为回答」，因此仍可只对回答段算 loss；只有主数据本身就是纯文本、或显式
    加了 --no-mask-prompt 时才整段算 loss。实际口径写进输出目录的
    run_meta.json，验收报告不必再靠猜：训练前先写 completed=false，
    adapter 保存成功后才覆盖成 completed=true 并附上 adapter 文件哈希。
"""

import os

# 必须在 import torch 之前设置：缓解 8GB 显存下的碎片化问题
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True, help="训练数据 .jsonl")
    p.add_argument("--data2", default="",
                   help="额外的续写式数据 .jsonl（每行 {\"text\": ...}），比如官方角色故事与"
                        "世界观原文；与 --data 一起训练。主数据是对话格式时，这些文本会"
                        "被包成「资料指令 + 原文作为回答」，以保住回答段掩码。")
    p.add_argument("--official-instruction", default="请阅读并记住下面这份关于阮·梅的官方资料。",
                   help="把 --data2 文本包成对话时使用的 user 指令；它只提供训练上下文，"
                        "不会发给推理时的用户")
    p.add_argument("--out", required=True, help="输出目录，LoRA adapter 会存这里")
    p.add_argument("--require-new-out", action="store_true", help="输出目录已存在时停止，保护已有训练产物")
    p.add_argument("--resume-from", default="",
                   help="从输出目录里的 checkpoint-N 继续被中断的训练；"
                        "会核对数据哈希与模型，沿用原 started_at")
    p.add_argument("--resume-latest", action="store_true",
                   help="自动从 --out 里编号最大的 checkpoint-N 续训；没有检查点时从头开始。"
                        "训练被超时/停止打断后，用同一条命令加这个参数重跑即可，不必从头训")
    p.add_argument("--save-steps", type=int, default=25,
                   help="每多少个优化步保存一次检查点（只保留最近 2 个）。"
                        "0 表示只在每个 epoch 结束时保存（旧行为）")
    p.add_argument("--model", default="unsloth/Qwen3-4B-Instruct-2507-unsloth-bnb-4bit",
                   help="基座模型；默认用 Instruct 版。v21 及以前误用了预训练基座 "
                        "Qwen3-4B，244 条数据不足以让它稳定遵从指令，事实问答会退化成"
                        "续写式编造。8GB 显存建议 4B，想试 8B 换成对应的 Instruct 版")
    p.add_argument("--max-seq-length", type=int, default=2048)
    p.add_argument("--epochs", type=float, default=3.0)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--batch", type=int, default=1)
    p.add_argument("--grad-accum", type=int, default=8)
    p.add_argument("--lora-r", type=int, default=16)
    p.add_argument("--val-split", type=float, default=0.0,
                   help="留多少做验证集，默认 0（全量训练）。验收数据是封存集，"
                        "不从训练集里再切；要留验证集请显式给值，并在报告里注明")
    p.add_argument("--seed", type=int, default=3407)
    p.add_argument("--no-mask-prompt", action="store_true",
                   help="默认只在「回答」部分算 loss，加这个参数就整段都算")
    p.add_argument("--offline", action="store_true",
                   help="强制离线：只用本地缓存，不联网检查更新。"
                        "模型已经下载过、或者没有网络时建议加上，避免卡在超时等待")
    p.add_argument("--no-think", action="store_true",
                   help="在回答前预先填空思考块（<think></think>），让带思考模式的模型"
                        "（Qwen3 等）直接说话。训练数据和推理格式一致时效果最好")
    p.add_argument("--mask-thinking-prefix", action="store_true",
                   help="将推理时预填的空思考块排除在回答损失之外，需要 --no-think")
    return p.parse_args()


def latest_checkpoint(out_dir):
    """返回 out_dir 里编号最大的 checkpoint-N 目录；没有则返回空字符串。"""
    best, best_step = "", -1
    if not os.path.isdir(out_dir):
        return best
    for name in os.listdir(out_dir):
        path = os.path.join(out_dir, name)
        if name.startswith("checkpoint-") and os.path.isdir(path):
            try:
                step = int(name.split("-", 1)[1])
            except ValueError:
                continue
            # 只认写完整的检查点：trainer_state.json 是 HF Trainer 最后写入的文件之一
            if step > best_step and os.path.exists(os.path.join(path, "trainer_state.json")):
                best, best_step = path, step
    return best


def load_records(path):
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as e:
                sys.exit(f"[错误] 第 {i} 行不是合法 JSON：{e}")
    if not records:
        sys.exit("[错误] 数据文件是空的。")
    return records


def detect_mode(records):
    if any("text" in r for r in records):
        return "text"
    if any("messages" in r for r in records):
        return "chat"
    if all(("instruction" in r and ("output" in r or "response" in r)) for r in records):
        return "chat"
    sys.exit("[错误] 字段不认识。每行需要 text / instruction+output / messages 之一。")


def can_mask_prompt(mode, no_mask_prompt=False):
    """主数据是对话格式且未显式关闭时，回答段掩码仍可生效。

    官方文本会被 official_as_chat() 包成对话，所以「有没有 --data2」不再影响
    这个判断；只有主数据本身是纯文本，或用户显式 --no-mask-prompt 才不掩码。
    """
    return mode == "chat" and not no_mask_prompt


def official_as_chat(records, instruction):
    """把 --data2 的 {"text": ...} 包成 instruction/output，而不是丢掉掩码。

    instruction 只用于给这段资料一个训练上下文，并在 loss 里被掩掉；官方原文
    放在 output，仍只学「资料内容 + 表达」，不涉及任何封存题的问答对。
    """
    rows = []
    for num, rec in enumerate(records, 1):
        text = str(rec.get("text") or "").strip()
        if not text:
            sys.exit("[错误] --data2 第 %d 行缺少 text。" % num)
        prompt = rec.get("instruction", instruction)
        if not isinstance(prompt, str) or not prompt.strip():
            sys.exit("[错误] --data2 第 %d 行的 instruction 必须是非空字符串。" % num)
        row = {"instruction": prompt.strip(), "output": text,
               "id": rec.get("id", "official-%d" % num)}
        if "system" in rec:
            system = rec["system"]
            if not isinstance(system, str) or not system.strip():
                sys.exit("[错误] --data2 第 %d 行的 system 必须是非空字符串。" % num)
            row["system"] = system.strip()
        rows.append(row)
    return rows


def write_run_meta(path, meta):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def adapter_files(adapter_dir):
    """列出 adapter 目录里的文件与哈希，作为「训练真的跑完」的证据。

    run_meta.json 在训练前会先写一次（completed=false），adapter 保存成功后再
    覆盖成 completed=true 并带上这里的文件清单。验收侧核对清单与实际文件，
    只改 run_meta 里的布尔值无法伪造出「已经跑完」。
    """
    base = Path(adapter_dir)
    files = {}
    for path in sorted(base.rglob("*")):
        if path.is_file():
            files[path.relative_to(base).as_posix()] = {
                "sha256": sha256_file(path),
                "bytes": path.stat().st_size,
            }
    return files


def answer_chars(rec):
    """估算主数据里「回答」部分的字符数，用于检查官方资料是否压过对话。"""
    messages = rec.get("messages")
    if messages:
        return sum(len(str(m.get("content") or ""))
                   for m in messages if m.get("role") == "assistant")
    return len(str(rec.get("output") or rec.get("response") or rec.get("text") or ""))


NO_THINK_PREFIX = "<think>\n\n</think>\n\n"
ASSISTANT_HEADER = "<|im_start|>assistant\n"


def mask_prefilled_thinking(row, marker_ids):
    token_ids = row["input_ids"]
    labels = list(row["labels"])
    size = len(marker_ids)
    found = False
    for start in range(len(token_ids) - size):
        end = start + size
        if token_ids[start] == marker_ids[0] and token_ids[start:end] == marker_ids:
            if labels[end] != -100:
                labels[start:end] = [-100] * size
                found = True
    if not found:
        raise ValueError("预填空思考块与有监督的回答正文边界不一致")
    return {"labels": labels}


def to_text(rec, tokenizer, no_think=False):
    messages = rec.get("messages")
    if messages is None:
        messages = [
            {"role": "user", "content": rec["instruction"]},
            {"role": "assistant", "content": rec.get("output") or rec.get("response")},
        ]
    if rec.get("system") and not any(m.get("role") == "system" for m in messages):
        messages = [{"role": "system", "content": rec["system"]}] + messages

    # 关键：如果模型默认会「思考」，就在回答前预先填空思考块。
    # 这样模型学到的模式是「思考已经结束了，直接回答」，
    # 推理时配合同样的模板，就不会再输出一大段通用推理。
    if no_think:
        messages = [dict(m) for m in messages]
        for m in messages:
            if m.get("role") == "assistant":
                m["content"] = NO_THINK_PREFIX + m["content"]

    text = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=False
    )
    # 补上 EOS，否则模型学不会「该停下来了」
    if tokenizer.eos_token and not text.rstrip().endswith(tokenizer.eos_token):
        text += tokenizer.eos_token
    return text


def main():
    args = parse_args()
    prior_meta = {}
    if args.resume_latest and not args.resume_from:
        latest = latest_checkpoint(args.out)
        if latest:
            args.resume_from = latest
            print("[续训] 找到最新检查点：%s" % latest)
        elif os.path.exists(os.path.join(args.out, "adapter")):
            sys.exit("[错误] %s 里已有训练完成的 adapter，没有可续的检查点；"
                     "如需重训请换一个新的 --out" % args.out)
        else:
            print("[续训] %s 里没有检查点，从头开始训练" % args.out)
    if args.resume_from:
        if not os.path.isdir(args.resume_from):
            sys.exit("[错误] --resume-from 目录不存在：%s" % args.resume_from)
        meta_path = os.path.join(args.out, "run_meta.json")
        if os.path.exists(meta_path):
            with open(meta_path, "r", encoding="utf-8") as handle:
                prior_meta = json.load(handle)
    if (args.require_new_out and os.path.lexists(args.out) and not args.resume_from
            and not (args.resume_latest and not os.path.exists(os.path.join(args.out, "adapter")))):
        sys.exit("[错误] 训练输出目录已存在：%s" % args.out)

    # 必须在 import transformers/unsloth 之前设置
    if args.offline:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        print("[设置] 已启用离线模式（只用本地缓存）")

    try:
        import torch
        from unsloth import FastLanguageModel, is_bfloat16_supported
        from datasets import Dataset
        from trl import SFTTrainer
        from transformers import TrainingArguments
    except ImportError as e:
        sys.exit(
            f"[错误] 缺少依赖：{e}\n"
            "先激活训练环境并安装：\n"
            "  conda activate H:\\ai\\envs\\llm\n"
            '  pip install torch --index-url https://download.pytorch.org/whl/cu124\n'
            '  pip install "unsloth[cu124-torch250] @ git+https://github.com/unslothai/unsloth.git"'
        )

    if not torch.cuda.is_available():
        sys.exit("[错误] 没有检测到可用的 CUDA 显卡，训练无法进行。检查 NVIDIA 驱动。")

    props = torch.cuda.get_device_properties(0)
    print(f"[环境] GPU: {props.name}，显存 {props.total_memory / 1024**3:.1f} GB")

    records = load_records(args.data)
    mode = detect_mode(records)
    mask_requested = can_mask_prompt(mode, args.no_mask_prompt)
    if args.mask_thinking_prefix and not (args.no_think and mask_requested):
        sys.exit("[错误] --mask-thinking-prefix 需要 --no-think 和回答段掩码。")
    extra = []
    if args.data2:
        extra = load_records(args.data2)
        bad = [i for i, rec in enumerate(extra, 1) if not str(rec.get("text") or "").strip()]
        if bad:
            sys.exit("[错误] %s 第 %s 行缺少 text；--data2 只接受续写式数据。"
                     % (args.data2, ", ".join(map(str, bad))))
        print(f"[数据] 续写式官方知识 {len(extra)} 条：{args.data2}")
    print(f"[数据] 主数据 {len(records)} 条，格式识别为：{mode}；合计 {len(records) + len(extra)} 条")

    if len(records) + len(extra) < 50:
        print("[警告] 样本少于 50 条，微调大概率不值得，建议先把系统提示词写扎实。")

    try:
        os.makedirs(args.out, exist_ok=not args.require_new_out)
    except FileExistsError:
        sys.exit("[错误] 训练输出目录已存在：%s" % args.out)

    # ---- 加载基座模型（4bit 量化，才能塞进 8GB）----
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=args.model,
        max_seq_length=args.max_seq_length,
        dtype=None,
        load_in_4bit=True,
    )

    if tokenizer.chat_template is None:
        from unsloth import get_chat_template
        tokenizer = get_chat_template(tokenizer, chat_template="qwen-2.5")

    # ---- 挂 LoRA ----
    model = FastLanguageModel.get_peft_model(
        model,
        r=args.lora_r,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                        "gate_proj", "up_proj", "down_proj"],
        lora_alpha=args.lora_r,
        lora_dropout=0,
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=args.seed,
    )

    # ---- 数据集 ----
    rows = []
    official_system_sha256 = ""
    for r in records:
        rows.append({"text": r["text"] if mode == "text"
                     else to_text(r, tokenizer, args.no_think)})
    if extra:
        if mask_requested:
            # 关键：不要因为混入纯文本就关掉全部对话的掩码。把官方资料包成
            # 「资料指令（掩掉） + 原文作为回答（计入 loss）」，45 条对话和 15 条
            # 官方资料就仍走同一套回答段训练。
            official_chat = official_as_chat(extra, args.official_instruction)
            systems = {r.get("system", "") for r in official_chat}
            if systems != {""}:
                dialogue_systems = {
                    tuple(m["content"] for m in r.get("messages") or [] if m["role"] == "system")
                    or (r.get("system", ""),) for r in records
                }
                # RAFT dialogue rows append retrieved cards to the same base
                # system used by the official continuation rows.  Accept an
                # exact match or the base system followed by the card block;
                # any unrelated system is still rejected.
                base_system = next(iter(systems)) if len(systems) == 1 else None
                allowed = base_system is not None and all(
                    len(item) == 1 and (item[0] == base_system
                                        or item[0].startswith(base_system + "\n\n"))
                    for item in dialogue_systems)
                if not allowed:
                    sys.exit("[错误] 对话和官方资料必须使用同一份角色 system。")
                system = base_system
                official_system_sha256 = hashlib.sha256(system.encode("utf-8")).hexdigest()
            for r in official_chat:
                rows.append({"text": to_text(r, tokenizer, args.no_think)})
            print("[数据] 官方知识已包成对话行：仍保留回答段掩码")
        else:
            eos = tokenizer.eos_token or ""
            for r in extra:
                text = str(r["text"]).rstrip()
                rows.append({"text": text + eos if eos and not text.endswith(eos) else text})
    official_instruction_mode = ""
    if extra and mask_requested:
        count = sum("instruction" in record for record in extra)
        official_instruction_mode = "per_record" if count == len(extra) else "mixed" if count else "shared"
    if mask_requested:
        for index, row in enumerate(rows, 1):
            size = len(tokenizer(row["text"], add_special_tokens=False)["input_ids"])
            if size > args.max_seq_length:
                sys.exit(f"[错误] 训练第 {index} 行有 {size} 个 token，超过 {args.max_seq_length}，回答可能被截断。")
    ds = Dataset.from_list(rows)

    eval_ds = None
    if args.val_split > 0 and len(ds) >= 20:
        split = ds.train_test_split(test_size=args.val_split, seed=args.seed)
        ds, eval_ds = split["train"], split["test"]
        print(f"[数据] 训练集 {len(ds)} 条，验证集 {len(eval_ds)} 条")

    # ---- 训练参数 ----
    train_kwargs = dict(
        output_dir=args.out,
        per_device_train_batch_size=args.batch,
        gradient_accumulation_steps=args.grad_accum,
        num_train_epochs=args.epochs,
        learning_rate=args.lr,
        warmup_ratio=0.03,
        lr_scheduler_type="linear",
        optim="adamw_8bit",
        weight_decay=0.01,
        logging_steps=1,
        save_strategy="steps" if args.save_steps > 0 else "epoch",
        save_steps=args.save_steps if args.save_steps > 0 else 500,
        save_total_limit=2,
        eval_strategy="epoch" if eval_ds is not None else "no",
        seed=args.seed,
        fp16=not is_bfloat16_supported(),
        bf16=is_bfloat16_supported(),
        report_to="none",
    )

    # TRL 新版把数据集相关参数移进了 SFTConfig，这里做兼容
    try:
        from trl import SFTConfig
        cfg = SFTConfig(
            **train_kwargs,
            dataset_text_field="text",
            max_length=args.max_seq_length,
            dataset_num_proc=2,
            packing=False,
        )
        trainer = SFTTrainer(
            model=model,
            processing_class=tokenizer,
            train_dataset=ds,
            eval_dataset=eval_ds,
            args=cfg,
        )
    except ImportError:
        trainer = SFTTrainer(
            model=model,
            tokenizer=tokenizer,
            train_dataset=ds,
            eval_dataset=eval_ds,
            dataset_text_field="text",
            max_seq_length=args.max_seq_length,
            dataset_num_proc=2,
            packing=False,
            args=TrainingArguments(**train_kwargs),
        )

    # ---- 只在回答部分算 loss（效果提升明显）----
    # 官方知识已在上面包成对话行；这里不再因为「有 --data2」而关闭掩码。
    mask_applied = False
    if mask_requested:
        try:
            from unsloth.chat_templates import train_on_responses_only
        except ImportError:
            try:
                from unsloth import train_on_responses_only
            except ImportError as e:
                print(f"[警告] 找不到 train_on_responses_only，只能训练整段文本：{e}")
                train_on_responses_only = None
        if train_on_responses_only is not None:
            try:
                trainer = train_on_responses_only(
                    trainer,
                    instruction_part="<|im_start|>user\n",
                    response_part=ASSISTANT_HEADER,
                )
                mask_applied = True
                print("[设置] 已启用 prompt 掩码：只训练回答部分（含官方资料段）")
            except Exception as e:
                print(f"[警告] prompt 掩码未启用，将训练整段文本（效果会差一些）：{e}")
        if not mask_applied:
            sys.exit("[错误] 已请求回答掩码，无法启用。训练已停止。")
        expected_splits = (("train_dataset", len(ds)),
                           ("eval_dataset", len(eval_ds) if eval_ds is not None else 0))
        marker_ids = tokenizer(ASSISTANT_HEADER + NO_THINK_PREFIX,
                               add_special_tokens=False)["input_ids"] if args.mask_thinking_prefix else None
        for name, expected_size in expected_splits:
            split = getattr(trainer, name)
            if split is None:
                continue
            if len(split) != expected_size or any(all(label == -100 for label in row["labels"]) for row in split):
                sys.exit("[错误] 回答掩码后有训练或验证样本缺少监督 token。训练已停止。")
            if marker_ids:
                try:
                    masked = split.map(mask_prefilled_thinking, fn_kwargs={"marker_ids": marker_ids},
                                       desc="屏蔽预填空思考块")
                except ValueError as exc:
                    sys.exit(f"[错误] {exc}。训练已停止。")
                setattr(trainer, name, masked)
    elif mode != "chat":
        print("[设置] 主数据是纯文本，没有回答段可掩：整段文本都算 loss。")
    elif args.no_mask_prompt:
        print("[设置] 显式 --no-mask-prompt：整段文本都算 loss。")

    # 训练口径落盘，验收时不必猜「新版到底改了哪些自变量」。
    dialogue_chars = sum(answer_chars(r) for r in records)
    official_chars = sum(len(str(r.get("text") or "")) for r in extra)
    run_meta = {
        "data": os.path.abspath(args.data),
        "data2": os.path.abspath(args.data2) if args.data2 else "",
        # 只记路径挡不住「同名、同条数、不同内容」：验收清单里的
        # official.sha256 / outputs 必须和训练真正读的那份文件对上。
        "data_sha256": sha256_file(args.data),
        "data2_sha256": sha256_file(args.data2) if args.data2 else "",
        "model": args.model,
        "mode": mode,
        "dialogue_rows": len(records),
        "official_rows": len(extra),
        "dialogue_chars": dialogue_chars,
        "official_chars": official_chars,
        "dataset_rows": len(rows),
        "train_rows": len(ds),
        "val_rows": len(eval_ds) if eval_ds is not None else 0,
        "val_split": args.val_split,
        "prompt_masked": mask_applied,
        "prompt_mask_requested": mask_requested,
        "official_as_chat": bool(extra) and mask_requested,
        "official_instruction": args.official_instruction if extra and mask_requested else "",
        "official_instruction_mode": official_instruction_mode,
        "official_system_sha256": official_system_sha256,
        "no_think": args.no_think,
        "thinking_prefix_masked": args.mask_thinking_prefix,
        "epochs": args.epochs,
        "learning_rate": args.lr,
        "batch_size": args.batch,
        "gradient_accumulation_steps": args.grad_accum,
        "lora_rank": args.lora_r,
        "max_seq_length": args.max_seq_length,
        "seed": args.seed,
        "started_at": prior_meta.get("started_at") or _now(),
        "finished_at": None,
        "completed": False,
        "adapter": None,
    }
    if prior_meta:
        # 续训必须还是同一份数据、同一个基座；否则 checkpoint 的优化器状态
        # 不能和这批样本对上，续出来的 adapter 也无法归因。
        for key, current in (("data_sha256", run_meta["data_sha256"]),
                             ("data2_sha256", run_meta["data2_sha256"]),
                             ("model", run_meta["model"])):
            old = str(prior_meta.get(key) or "")
            if old and old != str(current):
                sys.exit("[错误] 续训数据/基座与 %s 不一致：%s 原为 %s，现为 %s"
                         % (args.resume_from, key, old, current))
    write_run_meta(os.path.join(args.out, "run_meta.json"), run_meta)
    print("[数据] 训练 %d 条 / 验证 %d 条；prompt 掩码=%s；口径见 %s"
          % (len(ds), run_meta["val_rows"],
             "开" if mask_applied else "关", os.path.join(args.out, "run_meta.json")))
    if official_chars > dialogue_chars:
        print("[提示] 官方资料 %d 字 > 对话回答 %d 字：官方叙事可能在 loss 中占主导，"
              "训练后必须用 A/B 检查语气是否被第三人称叙事带偏"
              % (official_chars, dialogue_chars))

    # ---- 开跑 ----
    print("[开始] 训练中…… 第一次跑遇到 CUDA out of memory 是正常的，按提示降参数。")
    stats = trainer.train(resume_from_checkpoint=args.resume_from or None)

    adapter_dir = os.path.join(args.out, "adapter")
    model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)

    files = adapter_files(adapter_dir)
    if not files:
        sys.exit("[错误] adapter 目录里没有文件，训练结果没有落盘：%s" % adapter_dir)

    used = getattr(stats, "metrics", {}).get("train_runtime")
    # 只有 adapter 真正落盘后才写 completed=true；中断的训练会留下 completed=false。
    run_meta["completed"] = True
    run_meta["finished_at"] = _now()
    run_meta["adapter"] = {"dir": os.path.abspath(adapter_dir), "files": files}
    run_meta["train_runtime_minutes"] = round(used / 60.0, 2) if used else None
    write_run_meta(os.path.join(args.out, "run_meta.json"), run_meta)

    if used:
        print(f"[完成] 耗时 {used / 60:.1f} 分钟")
    print(f"[完成] LoRA adapter 已保存到：{adapter_dir}")
    print("[完成] 训练口径已写入 %s（completed=true，%d 个 adapter 文件）"
          % (os.path.join(args.out, "run_meta.json"), len(files)))
    print("")
    print("下一步 —— 合并权重并导出成 Ollama 能用的 GGUF：")
    print(f'  python export_gguf.py --adapter "{adapter_dir}" '
          f'--base "{args.model}" --out {os.path.join(args.out, "gguf")}')


if __name__ == "__main__":
    main()
