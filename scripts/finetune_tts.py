# -*- coding: utf-8 -*-
r"""
用命令行驱动 GPT-SoVITS 精调（不用开 WebUI）。

GPT-SoVITS 的训练脚本从**环境变量**读路径，WebUI 也只是帮忙设了这些变量。
这个脚本做同样的事，但可以无人值守地跑完三步：

    1A  格式化      1-get-text → 2-get-hubert-wav32k → 3-get-semantic
    1B  训 SoVITS   s2_train.py
    1C  训 GPT      s1_train.py

用法
----
    D:\ai\envs\tts\python.exe scripts\finetune_tts.py --step 1a
    D:\ai\envs\tts\python.exe scripts\finetune_tts.py --step 1b
    D:\ai\envs\tts\python.exe scripts\finetune_tts.py --step 1c

    # 也可以一次跑完
    D:\ai\envs\tts\python.exe scripts\finetune_tts.py --step all
"""

import argparse
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = r"H:\ai\GPT-SoVITS\GPT-SoVITS-main"
PY = r"D:\ai\envs\tts\python.exe"
EXP_NAME = "ruanmei"
EXP_ROOT = r"H:\ai\GPT-SoVITS\logs"
OPT_DIR = os.path.join(EXP_ROOT, EXP_NAME)
WAV_DIR = "H:/ai/voice/dataset"
LIST_FILE = "H:/ai/voice/list.txt"
BERT_DIR = os.path.join(ROOT, "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large")
FFMPEG_BIN = r"H:\ai\ffmpeg\ffmpeg-9.0.2-essentials_build\bin"
S2G = os.path.join(ROOT, "GPT_SoVITS/pretrained_models/gsv-v2final-pretrained/s2G2333k.pth")


def run(script, env=None, extra=None):
    cmd = [PY, "-s", script] + (extra or [])
    e = dict(os.environ)
    e["PYTHONIOENCODING"] = "utf-8"
    # GPT-SoVITS 的脚本会 import text.cleaner / tools.xxx，
    # 这些模块在 GPT_SoVITS/ 目录下，必须把该目录加进 PYTHONPATH。
    gs = os.path.join(ROOT, "GPT_SoVITS")
    e["PYTHONPATH"] = gs + os.pathsep + e.get("PYTHONPATH", "")
    # 2-get-hubert 会用 ffmpeg 命令行把音频重采样到 32k，系统 PATH 里没有就得手动加
    if os.path.isdir(FFMPEG_BIN):
        e["PATH"] = FFMPEG_BIN + os.pathsep + e.get("PATH", "")
    if env:
        e.update({k: str(v) for k, v in env.items()})
    print("  $ %s" % " ".join(cmd))
    p = subprocess.run(cmd, cwd=ROOT, env=e,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0:
        sys.exit("[错误] %s 退出码 %d" % (script, p.returncode))


def merge_semantic_part(part_path, output_path):
    # The GPT dataset reads TSV column names from the first line.
    header = "item_name\tsemantic_audio"
    text = Path(part_path).read_text(encoding="utf-8-sig").strip("\r\n")
    if not text:
        sys.exit("[错误] 语义特征为空：%s" % part_path)
    if text.splitlines()[0] != header:
        text = header + "\n" + text
    Path(output_path).write_text(text + "\n", encoding="utf-8")


def step_1a(gpu=0):
    os.makedirs(OPT_DIR, exist_ok=True)
    base = {
        "inp_text": LIST_FILE,
        "inp_wav_dir": WAV_DIR,
        "exp_name": EXP_NAME,
        "opt_dir": OPT_DIR,
        "bert_pretrained_dir": BERT_DIR,
        # 注意变量名是 cnhubert_base_dir（不是 _path），2-get-hubert 脚本读这个
        "cnhubert_base_dir": os.path.join(
            ROOT, "GPT_SoVITS/pretrained_models/chinese-hubert-base"),
        # 3-get-semantic 需要 s2G 模型来算语义 token
        "pretrained_s2G": S2G,
        # 3-get-semantic 还要 s2 的配置文件路径 + 版本号
        "s2config_path": os.path.join(ROOT, "GPT_SoVITS/configs/s2.json"),
        "version": "v2",
        "i_part": "0",
        "all_parts": "1",
        "_CUDA_VISIBLE_DEVICES": str(gpu),
        "is_half": "True",
    }
    print("[1A] 文本与音素")
    run("GPT_SoVITS/prepare_datasets/1-get-text.py", base)
    print("[1A] HuBERT 特征")
    run("GPT_SoVITS/prepare_datasets/2-get-hubert-wav32k.py", base)
    print("[1A] 语义 token")
    run("GPT_SoVITS/prepare_datasets/3-get-semantic.py", base)
    # i_part=0/all_parts=1 时脚本只产出带 -0 的文件；训练配置读的是合并名。
    opt = Path(OPT_DIR)
    phoneme_part = opt / "2-name2text-0.txt"
    if phoneme_part.is_file():
        shutil.copyfile(phoneme_part, opt / "2-name2text.txt")
    semantic_part = opt / "6-name2semantic-0.tsv"
    if semantic_part.is_file():
        merge_semantic_part(semantic_part, opt / "6-name2semantic.tsv")
    print("[1A] 完成，产出：")
    for f in sorted(os.listdir(OPT_DIR)):
        print("    %s" % f)


def backup_preprocess():
    """换数据集时强制重建 1A：GPT-SoVITS 见 2-name2text-0.txt 存在就会跳过。"""
    stamp = time.strftime("%Y%m%d_%H%M%S")
    bak = os.path.join(OPT_DIR, "pre_" + stamp)
    os.makedirs(bak, exist_ok=True)
    for name in ("2-name2text-0.txt", "2-name2text.txt", "3-bert",
                 "4-cnhubert", "5-wav32k", "6-name2semantic-0.tsv", "6-name2semantic.tsv"):
        src = os.path.join(OPT_DIR, name)
        if os.path.exists(src):
            shutil.move(src, os.path.join(bak, name))
    print("[1A] 旧预处理已备份到 %s" % bak)


def write_s2_config(epochs, batch):
    src = os.path.join(ROOT, "GPT_SoVITS/configs/s2.json")
    cfg = json.load(open(src, encoding="utf-8"))
    # 完全照 WebUI 的写法（webui.py 里 open1Ba 那一段），少一个字段就报 AttributeError
    pre = os.path.join(ROOT, "GPT_SoVITS/pretrained_models/gsv-v2final-pretrained")
    opt = OPT_DIR.replace("\\", "/")
    cfg["train"]["batch_size"] = batch
    cfg["train"]["epochs"] = epochs
    cfg["train"]["text_low_lr_rate"] = 0.4
    cfg["train"]["pretrained_s2G"] = os.path.join(pre, "s2G2333k.pth").replace("\\", "/")
    cfg["train"]["pretrained_s2D"] = os.path.join(pre, "s2D2333k.pth").replace("\\", "/")
    cfg["train"]["if_save_latest"] = True
    cfg["train"]["if_save_every_weights"] = True
    cfg["train"]["save_every_epoch"] = 5
    cfg["train"]["gpu_numbers"] = "0"
    # 8GB 显存上必须开梯度检查点，否则训练第一个 batch 就 OOM
    # （实测：不开时只剩 4.27GB 可用，还差 20MB；开了之后能跑）
    cfg["train"]["grad_ckpt"] = True
    cfg["train"]["lora_rank"] = 32
    cfg["model"]["version"] = "v2"
    cfg["data"]["exp_dir"] = opt
    cfg["s2_ckpt_dir"] = opt
    cfg["save_weight_dir"] = "SoVITS_weights_v2"
    cfg["name"] = EXP_NAME
    cfg["version"] = "v2"
    # Upstream save_checkpoint does not create this directory in CLI mode.
    os.makedirs(os.path.join(OPT_DIR, "logs_s2_v2"), exist_ok=True)
    os.makedirs(OPT_DIR, exist_ok=True)
    out = os.path.join(OPT_DIR, "s2.json")
    json.dump(cfg, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return out


def step_1b(epochs=20, batch=4):
    cfg = write_s2_config(epochs, batch)
    print("[1B] 训练 SoVITS（%d 轮，batch %d）" % (epochs, batch))
    run("GPT_SoVITS/s2_train.py", {"_CUDA_VISIBLE_DEVICES": "0"},
        ["--config", os.path.relpath(cfg, ROOT).replace("\\", "/")])


def write_s1_config(epochs, batch, pretrained=None, learning_rate=None):
    import re
    import yaml
    src = os.path.join(ROOT, "GPT_SoVITS/configs/s1longer-v2.yaml")
    cfg = yaml.safe_load(open(src, encoding="utf-8"))
    pre = os.path.join(ROOT, "GPT_SoVITS/pretrained_models/gsv-v2final-pretrained",
                       "s1bert25hz-5kh-longer-epoch=12-step=369668.ckpt").replace("\\", "/")
    opt = OPT_DIR.replace("\\", "/")
    # 完全照 WebUI 的写法（webui.py 里 open1C 那一段），少一个字段就 KeyError
    cfg["train"]["batch_size"] = batch
    cfg["train"]["epochs"] = epochs
    # 注意：之前"每 5 轮保存就崩溃"的真凶不是保存本身，而是本机 hosts 文件
    # 里缺 `127.0.0.1 localhost`（被深信服替换掉了），导致 PyTorch 分布式
    # 初始化连不上 localhost。修好 hosts 后恢复正常设置即可。
    cfg["train"]["save_every_n_epoch"] = 5
    cfg["train"]["if_save_every_weights"] = True
    cfg["train"]["if_save_latest"] = True
    cfg["train"]["if_dpo"] = False
    cfg["train"]["half_weights_save_dir"] = "GPT_weights_v2"
    cfg["train"]["exp_name"] = EXP_NAME
    cfg["pretrained_s1"] = pretrained or pre
    if learning_rate is not None:
        cfg['optimizer'].update(lr_init=learning_rate, lr=learning_rate, lr_end=learning_rate)
    cfg["train_semantic_path"] = os.path.join(opt, "6-name2semantic.tsv").replace("\\", "/")
    cfg["train_phoneme_path"] = os.path.join(opt, "2-name2text.txt").replace("\\", "/")
    cfg["output_dir"] = os.path.join(opt, "logs_s1_v2").replace("\\", "/")
    os.makedirs(os.path.join(OPT_DIR, "logs_s1_v2"), exist_ok=True)
    out = os.path.join(OPT_DIR, "s1.yaml")
    with open(out, "w", encoding="utf-8") as f:
        yaml.dump(cfg, f, default_flow_style=False, allow_unicode=True)
    return out


def step_1c(epochs=15, batch=4, pretrained=None, learning_rate=None):
    cfg = write_s1_config(epochs, batch, pretrained, learning_rate)
    print("[1C] 训练 GPT（%d 轮，batch %d）" % (epochs, batch))
    wrapper = str(Path(__file__).resolve().with_name('gptsovits_train_wrapper.py'))
    run(wrapper, {"_CUDA_VISIBLE_DEVICES": "0", "hz": "25hz"},
        ["--config_file", os.path.relpath(cfg, ROOT).replace("\\", "/")])


def main():
    global EXP_NAME, OPT_DIR, LIST_FILE, WAV_DIR
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description="GPT-SoVITS 精调（命令行）")
    ap.add_argument("--step", required=True, choices=["1a", "1b", "1c", "train", "all"])
    ap.add_argument("--s2-epochs", type=int, default=20)
    ap.add_argument("--s2-batch", type=int, default=2)
    ap.add_argument("--s1-epochs", type=int, default=15)
    ap.add_argument("--s1-batch", type=int, default=4)
    ap.add_argument("--s1-pretrained", help="已有 GPT 半精度权重；从该权重继续微调，优化器重新初始化")
    ap.add_argument("--s1-learning-rate", type=float, help="固定 GPT 学习率，包含首次更新；保守续训可用 0.00005")
    ap.add_argument("--force", action="store_true",
                    help="1A 前备份旧文本/特征，强制按当前 list.txt 重建")
    ap.add_argument("--experiment", default=EXP_NAME, help="独立实验名，避免覆盖当前音色权重")
    ap.add_argument("--list", default=LIST_FILE, help="已校验的训练清单")
    ap.add_argument("--wav-dir", default=WAV_DIR)
    ap.add_argument("--validate-only", action="store_true")
    args = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", args.experiment):
        ap.error("experiment 只能包含字母、数字、下划线和连字符")
    if min(args.s2_epochs, args.s2_batch, args.s1_epochs, args.s1_batch) < 1:
        ap.error("epochs / batch 必须为正整数")
    if args.s1_pretrained and not os.path.isfile(args.s1_pretrained):
        ap.error("找不到 s1-pretrained 权重")
    if args.s1_learning_rate is not None and not 1e-7 <= args.s1_learning_rate <= 1e-3:
        ap.error('s1-learning-rate 必须在 1e-7 至 1e-3 之间')
    EXP_NAME = args.experiment
    OPT_DIR = os.path.join(EXP_ROOT, EXP_NAME)
    LIST_FILE = os.path.abspath(args.list)
    WAV_DIR = os.path.abspath(args.wav_dir)

    if not os.path.exists(LIST_FILE):
        sys.exit("[错误] 找不到 %s，先跑 build_tts_dataset.py" % LIST_FILE)
    if not os.path.isdir(ROOT):
        sys.exit("[错误] 找不到 GPT-SoVITS：%s" % ROOT)
    import wave
    with open(LIST_FILE, encoding="utf-8") as f:
        lines = [l.strip() for l in f if l.strip()]
    seconds = 0
    for i, line in enumerate(lines, 1):
        parts = line.split("|", 3)
        if len(parts) != 4 or not parts[3].strip():
            sys.exit("[错误] 训练清单第 %d 行格式不正确" % i)
        path = parts[0] if os.path.isabs(parts[0]) else os.path.join(WAV_DIR, parts[0])
        with wave.open(path) as w:
            duration = w.getnframes() / w.getframerate()
        if not 1 <= duration <= 30:
            sys.exit("[错误] 不合理的训练片段时长：%s" % path)
        seconds += duration
    if len(lines) < 10:
        sys.exit("[错误] 至少需要 10 条有效训练片段")
    print("[校验] %d 条 / %.1f 分钟" % (len(lines), seconds / 60))
    if args.validate_only:
        return

    print("=" * 56)
    print("  实验名: %s" % EXP_NAME)
    print("  数据  : %s" % LIST_FILE)
    print("  输出  : %s" % OPT_DIR)
    print("=" * 56)

    if args.step in ("1a", "all"):
        if args.force:
            backup_preprocess()
        step_1a()
    if args.step in ("1b", "train", "all"):
        step_1b(args.s2_epochs, args.s2_batch)
    if args.step in ("1c", "train", "all"):
        step_1c(args.s1_epochs, args.s1_batch, args.s1_pretrained, args.s1_learning_rate)
    print("")
    print("[完成] step=%s" % args.step)


if __name__ == "__main__":
    main()
