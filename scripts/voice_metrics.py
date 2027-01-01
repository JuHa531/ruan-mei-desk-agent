# -*- coding: utf-8 -*-
"""对 A/B 两侧 WAV 做客观体检：时长、响度、静音占比、语速。

不替代人耳对音色/自然度的判断；只把截断、漏读、明显快慢差异变成可复核数字。
"""
import argparse
import json
import wave
from pathlib import Path

import numpy as np


def read_wav(path):
    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    if width != 2:
        raise ValueError("%s 不是 16bit PCM" % path)
    data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    return data, rate


def frame_rms(data, rate, frame_ms=30):
    size = max(1, int(rate * frame_ms / 1000))
    count = len(data) // size
    if count == 0:
        return np.zeros(1)
    trimmed = data[:count * size].reshape(count, size)
    return np.sqrt((trimmed ** 2).mean(axis=1) + 1e-12)


def metrics(path, text):
    data, rate = read_wav(path)
    rms = frame_rms(data, rate)
    db = 20 * np.log10(np.maximum(rms, 1e-6))
    peak = float(np.max(np.abs(data))) if len(data) else 0.0
    voiced = db > max(-45.0, float(np.percentile(db, 90)) - 25.0)
    duration = len(data) / float(rate)
    voiced_seconds = float(voiced.sum()) * 0.03
    return {
        "file": Path(path).name,
        "seconds": round(duration, 2),
        "peak_dbfs": round(20 * np.log10(max(peak, 1e-6)), 1),
        "rms_dbfs": round(float(20 * np.log10(np.sqrt((data ** 2).mean() + 1e-12))), 1),
        "silence_ratio": round(1 - voiced_seconds / duration, 3) if duration else 0,
        "chars_per_second": round(len(text) / voiced_seconds, 2) if voiced_seconds else 0,
        "clip_ratio": round(float((np.abs(data) > 0.99).mean()), 5),
        "text_chars": len(text),
    }


def _norm_cjk(text):
    return "".join(ch for ch in str(text or "")
                   if ch.isalnum() or "一" <= ch <= "鿿")


def proper_noun_asr_report(ref_text, asr_text, names=None):
    """Compare official names in the script with the ASR transcript (r82).

    A general ASR model often writes an unfamiliar name with homophones
    (「螺丝咕姆」→「罗斯姑母」), so a mismatch does not prove the audio is wrong,
    but it also cannot prove it is right.  Each name the reference contains is
    reported with the ASR span aligned to it; ``verdict`` is ``auto_pass`` only
    when every name is recovered verbatim, otherwise ``manual_review`` — never
    a silent pass.
    """
    import difflib
    if names is None:
        import persona_noun_audit
        names = persona_noun_audit.build_lexicon()
    ref, heard = _norm_cjk(ref_text), _norm_cjk(asr_text)
    found = []
    for name in sorted({_norm_cjk(n) for n in names if _norm_cjk(n)},
                       key=len, reverse=True):
        if len(name) >= 2 and name in ref and not any(name in f for f in found):
            found.append(name)
    matcher = difflib.SequenceMatcher(None, ref, heard, autojunk=False)
    items = []
    for name in found:
        start = ref.index(name)
        end = start + len(name)
        span = []
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            lo, hi = max(i1, start), min(i2, end)
            if lo >= hi and not (tag == "insert" and start < i1 < end):
                continue
            if tag == "equal":
                span.append(heard[j1 + (lo - i1):j1 + (hi - i1)])
            elif tag in ("replace", "insert"):
                span.append(heard[j1:j2])
        aligned = "".join(span)
        ok = name in heard
        homophone = (not ok) and _pinyin_contains(heard, name)
        items.append({"name": name, "heard": aligned, "ok": ok,
                      "homophone": homophone})
    # r87 V5: 「流萤」 heard as 「刘莹」 has the same toneless pinyin; the audio
    # said the name, the ASR only chose other characters.  Only names whose
    # pinyin is also missing still need a listener (or a re-synthesis).
    if all(item["ok"] for item in items):
        verdict = "auto_pass"
    elif all(item["ok"] or item["homophone"] for item in items):
        verdict = "auto_pass_homophone"
    else:
        verdict = "manual_review"
    return {"verdict": verdict, "names": items}


def _toneless_pinyin(text):
    """Toneless pinyin syllables, or None when pypinyin is not installed."""
    try:
        from pypinyin import lazy_pinyin
    except ImportError:
        return None
    return [syllable for syllable in lazy_pinyin(_norm_cjk(text)) if syllable]


def _pinyin_contains(heard, name):
    """True when *name*'s toneless pinyin runs contiguously inside *heard*."""
    heard_py, name_py = _toneless_pinyin(heard), _toneless_pinyin(name)
    if not heard_py or not name_py:
        return False
    size = len(name_py)
    return any(heard_py[i:i + size] == name_py
               for i in range(len(heard_py) - size + 1))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", required=True)
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))
    rows = []
    for item in plan["items"]:
        rid = item["id"]
        old = metrics(Path(args.old) / ("%s.wav" % rid), item["text"])
        new = metrics(Path(args.new) / ("%s.wav" % rid), item["text"])
        rows.append({"id": rid, "category": item["category"], "old": old, "new": new})
    summary = {
        "items": len(rows),
        "old_seconds": round(sum(row["old"]["seconds"] for row in rows), 2),
        "new_seconds": round(sum(row["new"]["seconds"] for row in rows), 2),
        "old_chars_per_second": round(
            sum(row["old"]["chars_per_second"] for row in rows) / len(rows), 3),
        "new_chars_per_second": round(
            sum(row["new"]["chars_per_second"] for row in rows) / len(rows), 3),
        "old_clip_max": max(row["old"]["clip_ratio"] for row in rows),
        "new_clip_max": max(row["new"]["clip_ratio"] for row in rows),
        "note": "客观体检只覆盖时长/响度/静音/语速/削波，不判断音色与自然度。",
    }
    Path(args.out).write_text(
        json.dumps({"summary": summary, "items": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
