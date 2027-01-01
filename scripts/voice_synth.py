# -*- coding: utf-8 -*-
"""按 voice_plan.json 用指定 GPT-SoVITS 权重合成一侧语音。

盲听使用独立的 GPT-SoVITS 与 TTS 适配器实例。旧/新两侧指定同一份
适配器配置。合成前核对服务报告的已加载权重与适配器所用的后端。

用法：
    python scripts/voice_synth.py --side old \
        --api http://127.0.0.1:19883 --adapter http://127.0.0.1:19881 \
        --voices work/persona-20261112/voice/voices-ab.json --skip-set-weights \
        --gpt-weights H:/ai/GPT-SoVITS/GPT-SoVITS-main/GPT_weights_v2/ruanmei_refine_20261027-e10.ckpt \
        --out work/persona-20261112/voice/old
"""

import argparse
import hashlib
import io
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VOICE_PLAN = ROOT / "work" / "persona-20261112" / "voice" / "voice_plan.json"
VOICES_JSON = ROOT / "voice" / "voices.json"
CONDITIONS = ROOT / "work" / "persona-20261112" / "voice" / "synthesis_conditions.json"


class SynthError(Exception):
    pass


def http_json(url, payload=None, timeout=900):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if payload is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_bytes(url, payload, timeout=900):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def wav_seconds(data):
    with wave.open(io.BytesIO(data), "rb") as handle:
        return handle.getnframes() / float(handle.getframerate() or 1)


def set_weights(api, gpt_weights="", sovits_weights=""):
    if gpt_weights:
        doc = http_json("%s/set_gpt_weights?weights_path=%s"
                        % (api, urllib.parse.quote(gpt_weights)))
        if isinstance(doc, dict) and doc.get("message") not in (None, "success"):
            raise SynthError("设置 GPT 权重失败：%s" % doc)
        print("[权重] GPT = %s" % gpt_weights, flush=True)
    if sovits_weights:
        doc = http_json("%s/set_sovits_weights?weights_path=%s"
                        % (api, urllib.parse.quote(sovits_weights)))
        if isinstance(doc, dict) and doc.get("message") not in (None, "success"):
            raise SynthError("设置 SoVITS 权重失败：%s" % doc)
        print("[权重] SoVITS = %s" % sovits_weights, flush=True)


def sampling_text(cfg):
    v = cfg["voices"]["ruanmei"]
    return ("speed=%s(%s); seed=%s; top_k=%s; top_p=%s; temperature=%s; "
            "repetition_penalty=%s; sample_steps=%s; text_split=%s; "
            "fragment_interval=%s; max_retry=%s"
            % (v.get("speed"), v.get("speed_mode"), v.get("seed"), v.get("top_k"),
               v.get("top_p"), v.get("temperature"), v.get("repetition_penalty"),
               v.get("sample_steps"), v.get("text_split_method"),
               v.get("fragment_interval"), cfg.get("max_retry")))


def check_backend(api, adapter, gpt_weights, sovits_weights):
    health = http_json("%s/healthz" % api, timeout=30)
    weights = health.get("weights") or {}
    if not health.get("ok") or health.get("loaded") is False:
        raise SynthError("GPT-SoVITS 尚未加载权重，请使用已就绪的独立合成实例")
    for key, expected in (("gpt", gpt_weights), ("sovits", sovits_weights)):
        actual = weights.get(key)
        if not actual or not Path(actual).is_file():
            raise SynthError("服务未报告可读取的 %s 权重：%r" % (key, actual))
        if expected and Path(actual).resolve() != Path(expected).resolve():
            raise SynthError("%s 实际加载 %s，与请求的 %s 不符" % (key, actual, expected))
    adapter_health = http_json("%s/healthz" % adapter, timeout=30)
    if not adapter_health.get("ok") or adapter_health.get("backend", "").rstrip("/") != api:
        raise SynthError("TTS 适配器未连接到验收后端 %s" % api)
    return weights


def update_conditions(path, side, reference_audio, tts_config, sampling):
    doc = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    doc.setdefault(side, {})
    doc[side].update({"reference_audio": reference_audio,
                      "tts_config": tts_config,
                      "sampling": sampling})
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--side", choices=("old", "new"), required=True)
    parser.add_argument("--gpt-weights", required=True)
    parser.add_argument("--sovits-weights", default="")
    parser.add_argument("--out", required=True)
    parser.add_argument("--plan", default=str(VOICE_PLAN))
    parser.add_argument("--voices", default=str(VOICES_JSON))
    parser.add_argument("--api", default="http://127.0.0.1:9880")
    parser.add_argument("--adapter", default="http://127.0.0.1:9881")
    parser.add_argument("--conditions", default=str(CONDITIONS))
    parser.add_argument("--skip-set-weights", action="store_true")
    args = parser.parse_args()
    args.api = args.api.rstrip("/")
    args.adapter = args.adapter.rstrip("/")

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))
    cfg = json.loads(Path(args.voices).read_text(encoding="utf-8-sig"))
    if cfg["backend"]["base_url"].rstrip("/") != args.api:
        raise SynthError("--voices 指向的后端与 --api 不一致")
    voice = cfg["voices"]["ruanmei"]
    refs = {emotion: voice.get("emotions", {}).get(emotion, {}).get(
        "ref_audio_path", voice["ref_audio_path"])
        for emotion in sorted({item["emotion"] for item in plan["items"]})}
    ref = json.dumps({name: {"path": path, "sha256": sha256(path)}
                      for name, path in refs.items()}, ensure_ascii=False, sort_keys=True)
    sampling = "%s; voices_sha256=%s" % (sampling_text(cfg), sha256(args.voices))
    if not args.skip_set_weights:
        set_weights(args.api, args.gpt_weights, args.sovits_weights)
    weights = check_backend(args.api, args.adapter, args.gpt_weights, args.sovits_weights)
    weight_hashes = {key: sha256(weights[key]) for key in ("gpt", "sovits")}
    print("[服务] %s" % json.dumps(weights, ensure_ascii=False), flush=True)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    started = time.time()
    rows = []
    for item in plan["items"]:
        rid = item["id"]
        audio = http_bytes("%s/v1/audio/speech" % args.adapter,
                           {"input": item["text"], "voice": "ruanmei",
                            "emotion": item["emotion"],
                            "response_format": "wav"})
        seconds = wav_seconds(audio)
        if seconds < 0.5:
            raise SynthError("%s 只有 %.2f 秒，疑似截断" % (rid, seconds))
        target = out / ("%s.wav" % rid)
        target.write_bytes(audio)
        rows.append({"id": rid, "text": item["text"], "seconds": round(seconds, 2),
                     "bytes": len(audio), "wav": target.name})
        print("[%s] %.2fs %s" % (rid, seconds, item["text"][:24]), flush=True)

    check_backend(args.api, args.adapter, weights["gpt"], weights["sovits"])
    manifest = {
        "side": args.side,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "gpt_weights": weights["gpt"],
        "gpt_sha256": weight_hashes["gpt"],
        "sovits_weights": weights["sovits"],
        "sovits_sha256": weight_hashes["sovits"],
        "reference_audio": ref,
        "sampling": sampling,
        "items": rows,
        "elapsed_seconds": round(time.time() - started, 1),
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tts_config = "GPT sha256=%s; SoVITS sha256=%s" % (
        weight_hashes["gpt"], weight_hashes["sovits"])
    update_conditions(args.conditions, args.side, ref, tts_config, sampling)
    print("[完成] %d 条 -> %s（%.1fs）" % (len(rows), out, manifest["elapsed_seconds"]))


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as exc:
        sys.exit("[失败] %s %s" % (exc, exc.read(800).decode("utf-8", errors="replace")))
    except (SynthError, OSError) as exc:
        sys.exit("[失败] %s" % exc)
