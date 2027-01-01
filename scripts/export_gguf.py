# -*- coding: utf-8 -*-
r"""
把 LoRA adapter 合并回基座，导出 GGUF，并生成 Ollama Modelfile。

与旧版的区别：不再依赖 unsloth 自动调用的 llama.cpp 可执行文件。合并后的
16bit 权重直接交给 llama.cpp 仓库自带的 convert_hf_to_gguf.py 转成目标
类型（默认 q8_0），因此只需要 Python 依赖，不需要编译 llama-quantize。

用法
----
    python scripts/export_gguf.py --adapter H:\ai\out\run1\adapter --out H:\ai\out\run1\gguf
    python scripts/export_gguf.py --base-only --out H:\ai\out\base-gguf

`--base-only` 导出未套 adapter 的同一基座，供 A/B 的旧版一侧使用。
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

LLAMA_CPP = Path(r"H:\ai\llama_cpp\llama.cpp-master")

# Qwen3 的 ChatML 模板。Ollama 从 GGUF 导入时不一定认得 Qwen3 的模板，
# 补全 tokenizer 在关闭思考时生成的空思考块，保持与训练的前缀一致。
QWEN_CHATML = """{{ if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{ if .Prompt }}<|im_start|>user
{{ .Prompt }}<|im_end|>
{{ end }}<|im_start|>assistant
<think>

</think>

{{ .Response }}<|im_end|>
"""


def build_modelfile(gguf_name, system_prompt="", temperature=0.65):
    lines = [
        "FROM ./" + gguf_name,
        "",
        'TEMPLATE """' + QWEN_CHATML + '"""',
        "",
        "PARAMETER temperature %s" % temperature,
        "PARAMETER top_p 0.9",
        "PARAMETER repeat_penalty 1.05",
        "PARAMETER num_ctx 8192",
        "PARAMETER stop <|im_end|>",
        "PARAMETER stop <|im_start|>",
        "",
    ]
    if system_prompt.strip():
        lines += ['SYSTEM """', system_prompt.strip(), '"""', ""]
    return "\n".join(lines)


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--adapter", default="", help="train_qlora.py 输出的 adapter 目录")
    p.add_argument("--base", default="unsloth/Qwen3-4B-Instruct-2507-unsloth-bnb-4bit")
    p.add_argument("--base-only", action="store_true",
                   help="不套 adapter，导出基座本身（A/B 旧版一侧）")
    p.add_argument("--out", required=True, help="导出目录")
    p.add_argument("--outtype", default="q8_0",
                   help="convert_hf_to_gguf 的 --outtype：q8_0 / f16 / bf16")
    p.add_argument("--llama-cpp", default=str(LLAMA_CPP),
                   help="llama.cpp 源码目录（提供 convert_hf_to_gguf.py）")
    p.add_argument("--system-file", default="", help="可选：写进 Modelfile 的 system 文本")
    p.add_argument("--merged-dir", default="", help="可选：保留的 16bit 合并权重目录")
    p.add_argument("--temperature", type=float, default=0.65)
    return p.parse_args()


def convert(merged_dir, out_file, outtype, llama_cpp):
    script = Path(llama_cpp) / "convert_hf_to_gguf.py"
    if not script.is_file():
        raise SystemExit("[错误] 找不到 %s" % script)
    cmd = [sys.executable, str(script), str(merged_dir),
           "--outfile", str(out_file), "--outtype", outtype]
    print("[3/4] 转换 GGUF（%s）：%s" % (outtype, " ".join(cmd)))
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    result = subprocess.run(cmd, cwd=str(Path(llama_cpp)), env=env)
    if result.returncode != 0 or not Path(out_file).is_file():
        raise SystemExit("[错误] convert_hf_to_gguf.py 退出码 %s，未生成 %s"
                         % (result.returncode, out_file))
    return out_file


def main():
    args = parse_args()
    if not args.adapter and not args.base_only:
        raise SystemExit("[错误] 要么给 --adapter，要么显式加 --base-only")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tag = "base" if args.base_only else "adapter"
    merged = Path(args.merged_dir) if args.merged_dir else (out / "merged_16bit")
    gguf = out / ("%s-%s.gguf" % (tag, args.outtype))

    try:
        from unsloth import FastLanguageModel
    except ImportError:
        raise SystemExit("[错误] 没找到 unsloth，先激活训练环境：D:\\ai\\envs\\llm")

    target = args.base if args.base_only else args.adapter
    print("[1/4] 加载 %s：%s" % ("基座" if args.base_only else "adapter", target))
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=target,
        max_seq_length=1024,
        dtype=None,
        load_in_4bit=True,
    )

    print("[2/4] 合并并保存 16bit 权重：%s" % merged)
    merged.mkdir(parents=True, exist_ok=True)
    model.save_pretrained_merged(str(merged), tokenizer, save_method="merged_16bit")
    for name in ("config.json", "tokenizer_config.json"):
        if not (merged / name).is_file():
            raise SystemExit("[错误] 合并目录缺少 %s，转换会失败" % name)

    convert(merged, gguf, args.outtype, args.llama_cpp)

    print("[4/4] 生成 Modelfile")
    system_prompt = ""
    if args.system_file:
        system_prompt = Path(args.system_file).read_text(encoding="utf-8-sig")
    modelfile = out / "Modelfile"
    modelfile.write_text(
        build_modelfile(gguf.name, system_prompt, args.temperature), encoding="utf-8")

    size_gb = gguf.stat().st_size / 1024 ** 3
    print("")
    print("[完成] %s（%.2f GB）" % (gguf, size_gb))
    print('  ollama create <模型名> -f "%s"' % modelfile)
    print("提示：相对 FROM 需要在该目录执行 ollama create，或把 FROM 改成绝对路径。")

    if not args.merged_dir:
        shutil.rmtree(merged, ignore_errors=True)
        print("已清理中间 16bit 权重：%s" % merged)


if __name__ == "__main__":
    main()
