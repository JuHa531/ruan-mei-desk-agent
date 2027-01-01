# -*- coding: utf-8 -*-
"""Manual LoRA merge for a bnb-nf4 base (no PEFT merge_and_unload).

PEFT's ``merge_and_unload`` silently left the r43 merged weights essentially
equal to the base (identity answers), so the LoRA delta is applied here
explicitly:

    W_target += (lora_B @ lora_A) * (lora_alpha / r)

The base is dequantized layer by layer on CPU, then written as a 16bit HF
checkpoint with an explicit ``lm_head.weight`` (the original model ties
embeddings; llama.cpp needs an output tensor when the config says untied).
"""

import argparse
import gc
import json
from pathlib import Path

import torch
from safetensors.torch import load_file, save_file
from torch import nn


def dequantize_linear4bit(module, functional):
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
        else:
            replaced += replace_quantized(child, functional, path)
    return replaced


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    parser.add_argument("--adapter", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--scaling", type=float, default=1.0)
    args = parser.parse_args()

    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    import bitsandbytes.functional as F

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    print("[manual] loading nf4 base on CPU", flush=True)
    model = AutoModelForCausalLM.from_pretrained(
        args.base, device_map={"": "cpu"}, torch_dtype=torch.float16,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True, bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.float16),
        low_cpu_mem_usage=True)
    tokenizer = AutoTokenizer.from_pretrained(args.base)
    replaced = replace_quantized(model, F)
    print("[manual] replaced %d Linear4bit layers" % replaced, flush=True)
    sd = {name: tensor.detach().to(torch.float16).cpu()
          for name, tensor in model.state_dict().items()}
    del model
    gc.collect()

    adapter = load_file(str(Path(args.adapter) / "adapter_model.safetensors"))
    merged = 0
    for key, a in list(adapter.items()):
        if ".lora_A.weight" not in key:
            continue
        prefix = key.split(".lora_A.weight")[0]
        b_key = prefix + ".lora_B.weight"
        if b_key not in adapter:
            continue
        target = prefix.replace("base_model.model.", "", 1) + ".weight"
        if target not in sd:
            print("[manual] skip missing target %s" % target, flush=True)
            continue
        b = adapter[b_key]
        delta = (b.to(torch.float32) @ a.to(torch.float32)) * args.scaling
        sd[target] = (sd[target].to(torch.float32) + delta).to(torch.float16)
        merged += 1
    print("[manual] merged %d LoRA modules" % merged, flush=True)

    sd["lm_head.weight"] = sd["model.embed_tokens.weight"].clone()
    save_file(sd, str(out / "model.safetensors"))
    del sd
    gc.collect()

    config = json.loads((Path(args.base) / "config.json").read_text(encoding="utf-8"))
    config.pop("quantization_config", None)
    config.pop("rope_parameters", None)
    config.update({"rope_theta": 5000000, "rope_scaling": None,
                   "tie_word_embeddings": False, "dtype": "float16"})
    (out / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    for name in ("generation_config.json", "tokenizer.json", "tokenizer_config.json",
                 "vocab.json", "merges.txt", "chat_template.jinja"):
        src = Path(args.base) / name
        if src.exists():
            (out / name).write_bytes(src.read_bytes())
    tokenizer.save_pretrained(str(out))
    print("[manual] done: %s" % (out / "model.safetensors"), flush=True)


if __name__ == "__main__":
    main()
