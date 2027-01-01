"""训练完成后的接线流水线（2026-12-15 第五节第 3、4 条）。

等训练结束 → 合并并导出 GGUF（q8_0）→ 用 ChatML 多消息模板建 Ollama 模型 →
在 holdout 练习题上跑「基座 vs 训练后」对照。不改 data/voice_stage.json：
对照结果确认训练后更好，再由下一步把 app 切到新模型。

  python scripts/voice_post_train.py --train-job work/detached/train-voice-v1-XXXX \
      --adapter H:/ai/out/voice-v1 --tag v1 --holdout work/voice-data/holdout_v1.jsonl
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = '''TEMPLATE """{{- range .Messages }}<|im_start|>{{ .Role }}
{{ .Content }}<|im_end|>
{{ end }}<|im_start|>assistant
"""

PARAMETER temperature 0.6
PARAMETER top_p 0.9
PARAMETER repeat_penalty 1.05
PARAMETER num_ctx 4096
PARAMETER stop <|im_end|>
PARAMETER stop <|im_start|>
'''


def step(msg):
    print("[%s] %s" % (time.strftime("%H:%M:%S"), msg), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train-job", required=True)
    ap.add_argument("--adapter", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--holdout", required=True)
    # one or more comparison models (e.g. base v1); blind A/B = last one vs new
    ap.add_argument("--base-model", nargs="+", default=["ruanmei-voice:base"])
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()
    job = Path(args.train_job)
    while not (job / "done.json").exists():
        time.sleep(30)
    adapter = Path(args.adapter)
    # r170: the training output dir holds the adapter one level down.
    if not (adapter / "adapter_config.json").exists() and \
            (adapter / "adapter" / "adapter_config.json").exists():
        adapter = adapter / "adapter"
    if not (adapter / "adapter_config.json").exists():
        sys.exit("[错误] 训练没有产出 adapter：%s（看 %s/output.log）" % (adapter, job))
    out = adapter / "gguf"
    step("导出 GGUF")
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "export_gguf.py"),
                        "--adapter", str(adapter), "--out", str(out), "--outtype", "q8_0"])
    ggufs = sorted(out.glob("*.gguf"))
    if r.returncode or not ggufs:
        sys.exit("[错误] 导出失败 rc=%s" % r.returncode)
    model = "ruanmei-voice:%s" % args.tag
    (out / "Modelfile.voice").write_text("FROM ./%s\n\n%s" % (ggufs[-1].name, TEMPLATE), encoding="utf-8")
    step("建 Ollama 模型 %s" % model)
    r = subprocess.run(["ollama", "create", model, "-f", "Modelfile.voice"], cwd=str(out))
    if r.returncode:
        sys.exit("[错误] ollama create 失败")
    step("对照：%s vs %s" % (" / ".join(args.base_model), model))
    cmd = [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "voice_stage_compare.py"),
           "--set", args.holdout, "--models", *args.base_model, model,
           "--out", str(ROOT / "test-logs" / ("voice-compare-%s" % args.tag))]
    if args.limit:
        cmd += ["--limit", str(args.limit)]
    r = subprocess.run(cmd)
    subprocess.run(["ollama", "stop", model])
    for other in args.base_model:
        subprocess.run(["ollama", "stop", other])
    step("完成 rc=%s" % r.returncode)


if __name__ == "__main__":
    main()
