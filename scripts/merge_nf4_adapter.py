# -*- coding: utf-8 -*-
"""Merge a LoRA adapter into an nf4 base as 16bit weights (CPU only).

Unsloth refuses ``save_method="merged_16bit"`` when the base is bnb-nf4.
This utility dequantizes each ``Linear4bit`` with bitsandbytes, loads the
adapter on the resulting ordinary ``nn.Linear`` layers, merges and writes a
float16 checkpoint that ``convert_hf_to_gguf.py`` can consume.

Usage::

    python scripts/merge_nf4_adapter.py \
        --base H:/ai/models/Qwen3-4B-Instruct-2507-unsloth-bnb-4bit \
        --adapter H:/ai/out/persona-v27/adapter \
        --out H:/ai/out/persona-v27/merged_16bit
"""

import argparse
import gc
from pathlib import Path

import torch
from torch import nn


def dequantize_linear4bit(module, functional):
    """Return a float16 ``nn.Linear`` with the same weights/bias."""
    weight = functional.dequantize_4bit(module.weight.data, module.weight.quant_state)
    weight = weight.to(torch.float16).cpu()
    out = nn.Linear(module.in_features, module.out_features,
                    bias=module.bias is not None, dtype=torch.float16,
                    device="cpu")
    with torch.no_grad():
        out.weight.copy_(weight)
        if module.bias is not None:
            out.bias.copy_(module.bias.data.to(torch.float16).cpu())
    return out


def replace_quantized(module, functional, prefix=""):
    replaced = 0
    for name, child in list(module.named_children()):
        path = ("%s.%s" % (prefix, name)).lstrip(".")
        if child.__class__.__name__ == "Linear4bit":
            setattr(module, name, dequantize_linear4bit(child, functional))
            del child
            replaced += 1
            if replaced % 40 == 0:
                gc.collect()
                print("[merge] dequantized %d layers (%s)" % (replaced, path),
                      flush=True)
        else:
            replaced += replace_quantized(child, functional, path)
    return replaced


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--dtype", default="float16")
    args = parser.parse_args()

    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    import bitsandbytes.functional as F

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    print("[merge] loading nf4 base on CPU: %s" % args.base, flush=True)
    quantization = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.float16,
    )
    model = AutoModelForCausalLM.from_pretrained(
        args.base,
        device_map={"": "cpu"},
        torch_dtype=torch.float16,
        quantization_config=quantization,
        low_cpu_mem_usage=True,
    )
    tokenizer = AutoTokenizer.from_pretrained(args.base)
    total = replace_quantized(model, F)
    print("[merge] replaced %d Linear4bit layers" % total, flush=True)
    gc.collect()

    from peft import PeftModel
    print("[merge] applying adapter: %s" % args.adapter, flush=True)
    model = PeftModel.from_pretrained(model, args.adapter, is_trainable=False)
    model = model.merge_and_unload()
    # ``model.to(dtype)`` refuses on any model carrying a bitsandbytes marker.
    # Every Linear4bit was replaced above, so cast the remaining floating
    # tensors (embeddings, norms) one by one instead.
    for _, param in model.named_parameters():
        if param.is_floating_point() and param.dtype != torch.float16:
            param.data = param.data.to(torch.float16)
    model.is_loaded_in_4bit = False
    model.config.quantization_config = None
    if hasattr(model.config, "torch_dtype"):
        model.config.torch_dtype = "float16"
    print("[merge] saving 16bit checkpoint: %s" % out, flush=True)
    model.save_pretrained(str(out), safe_serialization=True, max_shard_size="4GB",
                          save_original_format=False)
    tokenizer.save_pretrained(str(out))
    print("[merge] done", flush=True)


if __name__ == "__main__":
    main()
