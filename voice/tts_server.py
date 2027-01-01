# -*- coding: utf-8 -*-
r"""
零依赖的 OpenAI 兼容 TTS 服务 —— 把本地语音模型包装成 /v1/audio/speech。

支持两种后端
------------
gpt_sovits （默认）  音色克隆强、中文好；情绪靠「切换参考音频」实现
index_tts           音色与情绪解耦；支持 8 维情绪向量和情绪描述文字

为什么需要它
------------
这些模型自带的接口各家不一样，而 Open WebUI、AnythingLLM 等客户端认的是
OpenAI 那套 /v1/audio/speech。这个小服务负责翻译两边，只用 Python 标准库；
启用 voice 的 speed_mode="post" 时额外调用现有的 ffmpeg 做变速和轻量修音。

情绪怎么用
----------
请求里加 emotion 字段，或把情绪写在音色名后面：
    {"input": "你怎么才回来？", "voice": "my-voice", "emotion": "生气"}
    {"input": "太好了！",       "voice": "my-voice:happy"}
emotion_strength 控制强度（0~1，默认 1.0）。八种内置情绪开箱即用：
    happy / angry / sad / afraid / disgusted / melancholic / surprised / calm

启动
----
    python tts_server.py --config voices.json

启动后：
    GET  http://127.0.0.1:9881/v1/models         列出可用音色
    POST http://127.0.0.1:9881/v1/audio/speech   合成语音
    GET  http://127.0.0.1:9881/healthz           检查后端通不通

自测（不需要任何客户端）：
    python tts_server.py --config voices.json --say "你好，我在本地运行。"

注意
----
--say 会把合成结果存成 out.wav，用它验证「模型是否真的在出声」最快。
"""

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'app'))
from local_security import LocalRequestHandler
from role_prosody import role_emotion
from opening_trim import trim_stray_openings
from mood_pitch_client import apply_mood_pitch


# ---------------------------------------------------------------------------
# 朗读前的文本清理
# ---------------------------------------------------------------------------
# 为什么要做：AI 的回复是 Markdown，直接念会把 ```、**、#、| 这些符号也读出来，
# 而且代码块、表格念出来毫无意义、还特别长。这里先把它们处理掉再送进语音模型。
_CODE_FENCE = re.compile(r"```.*?```", re.S)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_HEADING = re.compile(r"(?m)^[ \t]{0,3}#{1,6}[ \t]*")
_LIST_MARK = re.compile(r"(?m)^[ \t]*(?:[-*+\u2022]|\d+[.)])[ \t]+")
_EMPHASIS = re.compile(r"(\*\*|__|~~|\*|_)")
_TABLE_SEP = re.compile(r"(?m)^[ \t]*\|?[ \t:|-]{4,}\|?[ \t]*$")
_PIPE = re.compile(r"[ \t]*\|[ \t]*")
_EMOJI = re.compile(
    "[\U0001F300-\U0001FAFF\U0001F000-\U0001F2FF"
    "\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\uFE0F\u2B00-\u2BFF]")
_ARROWS = re.compile(r"(->|=>|\u2192|\u21d2)")


def clean_for_speech(text, skip_code="这一段是代码，我就不念了。"):
    """把 Markdown 收拾成适合朗读的纯文本。"""
    t = str(text or "")
    t = _CODE_FENCE.sub(lambda m: "\n" + skip_code + "\n"
                        if len(m.group(0)) > 8 else "\n", t)
    t = _TABLE_SEP.sub("", t)
    t = _MD_LINK.sub(r"\1", t)
    t = _INLINE_CODE.sub(r"\1", t)
    t = _HEADING.sub("", t)
    t = _LIST_MARK.sub("", t)
    t = _PIPE.sub("，", t)
    t = _ARROWS.sub("，", t)
    t = _EMPHASIS.sub("", t)
    t = _EMOJI.sub("", t)
    # Parenthetical prose is spoken as an aside with comma pauses, not as
    # unpaired symbols (streaming used to split before a closing bracket).
    t = re.sub(r'[（(【\[]', '，', t)
    t = re.sub(r'[）)】\]]', '，', t)
    t = re.sub(r'，\s*([。！？!?；;])', r'\1', t)
    t = re.sub(r'([。！？!?；;])\s*，', r'\1', t)
    t = re.sub(r'[ \t]+', ' ', t)
    t = re.sub(r"(?m)^[ \t]+", "", t)
    # 换行当断句，避免一口气连读
    t = re.sub(r"\n+", "。", t)
    t = re.sub(r"。{2,}", "。", t)
    t = re.sub(r"[。、，]{2,}", lambda m: '。' if '。' in m.group() else '，', t)
    t = re.sub(r"[：:、，]+(?=。)", "", t)
    t = t.strip(" \t").lstrip("。，")
    t = re.sub(r"[，、：:；;]+$", "。", t)
    return t


# OpenAI 的 response_format -> GPT-SoVITS 的 media_type
# 注意：GPT-SoVITS api_v2 只支持 wav / ogg / aac / raw，其余一律退回 wav
FORMAT_MAP = {
    "wav": ("wav", "audio/wav"),
    "opus": ("ogg", "audio/ogg"),
    "ogg": ("ogg", "audio/ogg"),
    "aac": ("aac", "audio/aac"),
    "pcm": ("raw", "application/octet-stream"),
    "mp3": ("wav", "audio/wav"),
    "flac": ("wav", "audio/wav"),
}


def load_config(path):
    with open(path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    if "backend" not in cfg or "base_url" not in cfg.get("backend", {}):
        sys.exit("[错误] 配置里缺少 backend.base_url，参考 voices.example.json")
    if not cfg.get("voices"):
        sys.exit("[错误] 配置里没有任何音色，参考 voices.example.json")
    english_path = os.path.join(os.path.dirname(os.path.abspath(path)), 'english.local.json')
    if os.path.isfile(english_path):
        try:
            with open(english_path, encoding='utf-8') as f:
                cfg['english'] = json.load(f)
            cfg['english']['_config_path'] = english_path
        except (ValueError, OSError, TypeError) as error:
            cfg.pop('english', None)
            sys.stderr.write('[English config] %s\n' % error)
    return cfg


def normalize_ref_path(p):
    """GPT-SoVITS 两端路径都按「后端所在机器」解释，这里统一成正斜杠更稳。

    后端在 GPT-SoVITS 自己的目录里运行，相对路径会被解释到那里；
    因此仓库自带的相对路径（如 voice/ref/ruanmei_warm.wav）在本项目根目录下存在时转成绝对路径。
    项目里不存在的相对路径原样交给后端，保持以 GPT-SoVITS 目录为基准的旧写法可用。
    """
    p = os.path.expandvars(os.path.expanduser(str(p)))
    if p and not os.path.isabs(p):
        local = os.path.join(PROJECT_ROOT, p)
        if os.path.isfile(local):
            p = local
    return p.replace("\\", "/")


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ffmpeg_exe(cfg):
    """返回可用的 ffmpeg 路径；没有就返回空字符串。"""
    path = os.path.expandvars(os.path.expanduser(str(cfg.get("ffmpeg") or "")))
    if path and os.path.isfile(path):
        return path
    return shutil.which("ffmpeg") or ""


def use_post_speed(cfg, vcfg, media_type):
    """GPT-SoVITS 原生速度合成后，再用 ffmpeg 变速/修音。"""
    return (cfg.get("backend", {}).get("type", "gpt_sovits") == "gpt_sovits"
            and vcfg.get("speed_mode") == "post"
            and media_type == "wav"
            and bool(ffmpeg_exe(cfg)))


def fix_wav_stream_sizes(data):
    """
    ffmpeg 输出到管道时不能回填长度，RIFF/data 会写成 0xFFFFFFFF。
    Python wave 和部分播放器会误判成超长音频；这里按实际字节数补回。
    """
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return data
    import struct
    out = bytearray(data)
    struct.pack_into("<I", out, 4, len(out) - 8)
    pos = out.find(b"data", 12)
    if pos >= 0 and pos + 8 <= len(out):
        struct.pack_into("<I", out, pos + 4, len(out) - pos - 8)
    return bytes(out)


def polish_audio(cfg, vcfg, data, speed):
    """
    对 GPT-SoVITS 的 WAV 做保守后处理。

    这是可选的历史后处理路径，只有 speed_mode=post 时服务才调用。
    本机用户的同源A/B确认旧滤波与变速链会加重电音；当前角色配置
    使用模型原生节奏，直接返回模型WAV，不进入这里做时间伸缩或滤波。
    """
    if not vcfg.get("post_filter") and abs(float(speed) - 1.0) < 0.01:
        return data
    filters = []
    if abs(float(speed) - 1.0) >= 0.01:
        if vcfg.get("tempo_filter") == "rubberband":
            filters.append("rubberband=tempo=%.5f:pitch=1:transients=smooth:detector=soft:formant=preserved" % float(speed))
        else:
            filters.append("atempo=%.5f" % float(speed))
    if vcfg.get("post_filter"):
        filters.append(str(vcfg["post_filter"]))
    if not filters:
        return data

    cmd = [
        ffmpeg_exe(cfg), "-hide_banner", "-loglevel", "error",
        "-i", "pipe:0", "-af", ",".join(filters),
        "-c:a", "pcm_s16le", "-f", "wav", "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=60,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode == 0 and proc.stdout:
            return fix_wav_stream_sizes(proc.stdout)
        detail = proc.stderr.decode("utf-8", "replace")[:200]
        sys.stderr.write("[语音后处理] ffmpeg 失败，保留原始音频：%s\n" % detail)
    except Exception as e:
        sys.stderr.write("[语音后处理] 跳过，保留原始音频：%s\n" % e)
    return data


def soften_highs(cfg, vcfg, data, text):
    """按 high_soften_db 压低 2.5kHz 以上的高频（4.5kHz 起到满量），减轻发干发涩。

    只改频响，不变速、不降噪、不改音量包络。纯英文走另一套模型，没有试听过，不处理。
    任何失败或长度变化都返回原始音频，不影响出声。
    """
    try:
        depth = max(0.0, min(abs(float(vcfg.get("high_soften_db") or 0)), 6.0))
    except (TypeError, ValueError):
        return data
    exe = ffmpeg_exe(cfg)
    if not depth or not exe or not re.search(r"[\u3400-\u9fff]", text):
        return data
    try:
        import io
        import wave
        with wave.open(io.BytesIO(data)) as w:
            frames, lead = w.getnframes(), round(w.getframerate() * 0.02)
    except (EOFError, OSError, ValueError, wave.Error):
        return data
    # 滤波器自带 0.02 秒延迟，首尾按采样点裁齐，保证长度和停顿不变。
    curve = "if(lt(f,2500),0,if(gt(f,4500),-%.2f,-%.2f*log(f/2500)/log(1.8)))" % (depth, depth)
    cmd = [exe, "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
           "-af", "firequalizer=gain='%s':delay=0.02,atrim=start_sample=%d:end_sample=%d"
           % (curve, lead, lead + frames),
           "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"]
    try:
        proc = subprocess.run(cmd, input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=30,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode == 0 and proc.stdout:
            out = fix_wav_stream_sizes(proc.stdout)
            before, after = wav_duration(data), wav_duration(out)
            if before and after and abs(before - after) < 0.001:
                return out
        sys.stderr.write("[柔化高频] 未生效，保留原始音频：%s\n"
                         % proc.stderr.decode("utf-8", "replace")[:200])
    except (OSError, subprocess.SubprocessError) as e:
        sys.stderr.write("[柔化高频] 跳过，保留原始音频：%s\n" % e)
    return data


def role_speech_segments(text, limit=48, min_segment=18):
    """Preserve punctuation and context without synthesizing a tiny greeting alone."""
    pairs={'《':'》','“':'”','「':'」','『':'』','（':'）','(':')'}
    stack=[]
    parts=[]
    buf=''
    soft=0
    for char in text:
        buf+=char
        if char in pairs:
            stack.append(pairs[char])
        elif stack and char==stack[-1]:
            stack.pop()
        if stack:
            continue
        if char in '，、,:： ':
            soft=len(buf)
        if char in '。！？!?；;\n':
            if buf.strip(): parts.append(buf.strip())
            buf='';soft=0
        elif len(buf)>=limit:
            cut=soft if soft>=12 else (len(buf) if not char.isascii() else 0)
            if cut:
                parts.append(buf[:cut].strip())
                buf=buf[cut:];soft=0
    if buf.strip(): parts.append(buf.strip())
    grouped=[]
    pending=''
    for part in parts:
        if pending:
            if len(pending)+len(part)<=limit:
                part=pending+part
            else:
                grouped.append(pending)
            pending=''
        if len(part)<min_segment:
            pending=part
        else:
            grouped.append(part)
    if pending:
        if grouped and len(grouped[-1])+len(pending)<=limit:
            grouped[-1]+=pending
        else:
            grouped.append(pending)
    return '\n'.join(grouped)


def prepare_spoken_text(text, voice):
    """Normalize pronunciation without rewriting displayed replies or English titles."""
    lang = voice.get('text_lang', 'zh')
    if lang not in ('zh', 'all_zh', 'auto', 'en'):
        return text, lang
    # Chinese app names and version labels have established spoken forms.
    # Do not transliterate arbitrary English words or translate song titles.
    text = re.sub(r'(?<![A-Za-z])QQ\s*(?:Music|音乐)(?![A-Za-z])', '扣扣音乐', text, flags=re.I)
    text = re.sub(r'([（(])\s*Live\s*([)）])', r'\1现场版\2', text, flags=re.I)
    for original, spoken in (voice.get('pronunciation_overrides') or {}).items():
        if isinstance(original, str) and original and isinstance(spoken, str) and spoken:
            text = re.sub(r'(?<![A-Za-z])' + re.escape(original) + r'(?![A-Za-z])',
                          lambda _: spoken, text, flags=re.I)
    # Known initialisms must be read as letters, not guessed as unknown words.
    text = re.sub(r'(?<![A-Za-z])(?:QQ|AI|CPU|GPU|USB|PDF|ADB|TTS|ASR|VIP|DJ)(?![A-Za-z])',
                  lambda m: ' '.join(m.group()), text)
    if re.search(r'[A-Za-z]', text):
        has_cjk = bool(re.search(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]', text))
        if lang in ('zh', 'all_zh'):
            lang = 'zh' if has_cjk else 'en'
        # Keep English spans and their Chinese context in one inference call.
        text = re.sub(r'([\u3400-\u9fff])([A-Za-z])', r'\1 \2', text)
        text = re.sub(r'([A-Za-z])([\u3400-\u9fff])', r'\1 \2', text)
    return text, lang


def build_gptsovits_payload(cfg, vcfg, text, speed, media_type, emo=None):
    """
    GPT-SoVITS 没有情绪参数，情绪完全由「参考音频」带出来。
    所以这里的情绪实现方式就是：换一套参考音频和对应的原文。
    """
    merged = dict(vcfg)
    if emo and "ref_audio_path" in emo:
        for k in ("ref_audio_path", "prompt_text", "prompt_lang"):
            if k in emo:
                merged[k] = emo[k]
    elif emo and "no_emo_ref" not in _warned:
        _warned.add("no_emo_ref")
        sys.stderr.write(
            "[警告] GPT-SoVITS 没有情绪参数，情绪只能靠换参考音频实现。\n"
            "       请在配置的 emotions 里为每种情绪指定 ref_audio_path，\n"
            "       或者把 backend.type 换成 index_tts 使用真正的情绪控制。\n")
    text, lang = prepare_spoken_text(text, merged)
    # post uses a native-speed model plus optional FFmpeg; native asks the model to pace speech.
    native = use_post_speed(cfg, vcfg, media_type)
    speed_factor = speed if native else merged.get("speed", 1.0) * speed
    split_method = merged.get("text_split_method", "cut5")
    if split_method == 'role_sentences':
        text = role_speech_segments(text)
        split_method = 'cut0'
    return {
        "text": text,
        "text_lang": lang,
        "ref_audio_path": normalize_ref_path(merged["ref_audio_path"]),
        "prompt_text": merged.get("prompt_text", ""),
        "prompt_lang": merged.get("prompt_lang", lang),
        "top_k": merged.get("top_k", 15),
        "top_p": merged.get("top_p", 1.0),
        "temperature": merged.get("temperature", 1.0),
        "text_split_method": split_method,
        # 分句之间的静音时长。默认 0.3 秒太短，听起来"一句接一句喘不上气"；
        # 实测加到 0.65 秒明显自然。
        "fragment_interval": merged.get("fragment_interval", 0.3),
        "batch_size": merged.get("batch_size", 1),
        "speed_factor": speed_factor,
        "seed": merged.get("seed", -1),
        "media_type": media_type,
        "streaming_mode": False,
        "parallel_infer": merged.get("parallel_infer", True),
        "repetition_penalty": merged.get("repetition_penalty", 1.35),
        "sample_steps": merged.get("sample_steps", 32),
        "super_sampling": merged.get("super_sampling", False),
    }


# ---- 情绪控制 ----
# IndexTTS2 的 8 维情绪向量顺序，来自官方 README
EMO_ORDER = ["happy", "angry", "sad", "afraid",
             "disgusted", "melancholic", "surprised", "calm"]

# 中文叫法也认，方便直接在配置里写中文
EMO_ALIAS = {
    "开心": "happy", "高兴": "happy", "快乐": "happy",
    "生气": "angry", "愤怒": "angry",
    "难过": "sad", "悲伤": "sad", "伤心": "sad",
    "害怕": "afraid", "恐惧": "afraid",
    "厌恶": "disgusted", "嫌弃": "disgusted",
    "低落": "melancholic", "忧郁": "melancholic",
    "惊讶": "surprised", "吃惊": "surprised",
    "平静": "calm", "中性": "calm",
}

_warned = set()


def emotion_vector(name, intensity=1.0):
    key = EMO_ALIAS.get(name, name)
    if key not in EMO_ORDER:
        raise KeyError(f"不认识的情绪 {name!r}。可用：{', '.join(EMO_ORDER)}")
    vec = [0.0] * 8
    vec[EMO_ORDER.index(key)] = float(intensity)
    return vec


def resolve_emotion(vcfg, name, strength=1.0):
    """
    情绪有三种来源，优先级从高到低：
      1. 配置里 emotions 的显式定义（可给参考音频，也可给完整 8 维向量）
      2. 请求里直接传 8 个数字的向量
      3. 内置情绪名，不写任何配置就能用
    返回 None 表示不做情绪控制，交给模型默认行为。
    """
    if not name:
        return None
    if isinstance(name, (list, tuple)):
        if len(name) != 8:
            raise KeyError("情绪向量必须是 8 个数字")
        return {"emo_vector": [float(x) for x in name]}
    preset = (vcfg.get("emotions") or {}).get(str(name))
    if preset is not None:
        e = dict(preset)
        if "emo_vector" in e:
            e["emo_vector"] = [float(x) for x in e["emo_vector"]]
        if "emo_alpha" not in e and strength != 1.0:
            e["emo_alpha"] = strength
        return e
    if EMO_ALIAS.get(str(name), str(name)) in EMO_ORDER:
        # 向量给满强度，强度只用 emo_alpha 表达，避免缩放两次
        return {"emo_vector": emotion_vector(str(name), 1.0),
                "emo_alpha": strength}
    raise KeyError(f"没有名为 {name!r} 的情绪。内置可用：{', '.join(EMO_ORDER)}")


# IndexTTS 的语言代码
IDX_LANG = {"zh": "ZH", "en": "EN", "ja": "JA", "ko": "KO",
            "es": "ES", "ar": "AR", "auto": "ZH"}


def build_indextts_payload(vcfg, text, speed, media_type, emo=None):
    """IndexTTS2 的音色和情绪是解耦的，可以分别指定。"""
    payload = {
        "spk_audio_prompt": normalize_ref_path(vcfg["ref_audio_path"]),
        "text": text,
        "lang": IDX_LANG.get(str(vcfg.get("text_lang", "zh")).lower(), "ZH"),
    }
    if emo:
        for k in ("emo_vector", "emo_audio_prompt", "emo_text", "emo_alpha"):
            if k in emo:
                payload[k] = (normalize_ref_path(emo[k])
                              if k == "emo_audio_prompt" else emo[k])
        if "emo_text" in payload:
            payload["use_emo_text"] = True
    if vcfg.get("use_random") is not None:
        payload["use_random"] = vcfg["use_random"]
    if vcfg.get("max_mel_tokens"):
        payload["max_mel_tokens"] = vcfg["max_mel_tokens"]
    return payload


def build_request(cfg, vcfg, text, speed, media_type, emo):
    if cfg["backend"].get("type", "gpt_sovits") == "index_tts":
        return build_indextts_payload(vcfg, text, speed, media_type, emo)
    return build_gptsovits_payload(cfg, vcfg, text, speed, media_type, emo)


def wav_duration(data):
    """读 wav 的时长（秒）。解析失败返回 None。"""
    try:
        import wave
        import io
        with wave.open(io.BytesIO(data)) as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except Exception:
        return None


def space_speech_pauses(data, text, pause_padding=0.0, opening_pause=0.0, breath_guard=False):
    """Insert silence in existing quiet gaps; retain every original PCM sample.

    Short addresses stay in their original synthesis context.  Only internal
    low-energy runs of at least 160ms qualify; no phoneme alignment is assumed.
    The opening-address preference is conservative and only applies to 亲爱的，.
    """
    import array
    import io
    import wave
    pause_padding=max(0.0,min(float(pause_padding),0.3))
    opening_pause=max(0.0,min(float(opening_pause),1.0))
    if not pause_padding and not opening_pause:
        return data
    try:
        with wave.open(io.BytesIO(data)) as w:
            params=w.getparams()
            if w.getnchannels()!=1 or w.getsampwidth()!=2 or w.getcomptype()!='NONE':
                return data
            rate=w.getframerate()
            pcm=w.readframes(w.getnframes())
        samples=array.array('h',pcm)
        if sys.byteorder!='little':samples.byteswap()
        step=max(1,rate//100)
        block_quiet=[]
        for start in range(0,len(samples)-step+1,step):
            block=samples[start:start+step]
            block_quiet.append(max(abs(v) for v in block)<=512
                and sum(v*v for v in block)<=len(block)*128*128)
        runs=[];start=None;voiced=0
        for i,quiet in enumerate(block_quiet+[False]):
            if quiet and start is None:start=i
            if not quiet:
                if start is not None:
                    if start>0 and i<len(block_quiet) and (i-start)*step/rate>=.16:
                        runs.append((start*step,i*step,voiced*step/rate))
                    start=None
                voiced+=1
        is_address=bool(re.match(r'^[\s“「\"\']*亲爱的[，,：:]',text))
        opening_done=False
        insertions=[]
        # Without forced alignment, punctuation is only an upper bound, never a timestamp.
        punctuation_budget = len(re.findall(r'[，,；;：:。！？!?…]+', text.rstrip('。！？!?… ')))
        for start,end,prior_voiced in runs:
            if breath_guard and len(insertions) >= punctuation_budget:
                break
            enough_opening_audio = prior_voiced >= .35 and start/rate >= .45
            # A quiet gap before enough of the address has been spoken cannot
            # consume the punctuation slot for the pause after the address.
            if breath_guard and is_address and not opening_done and not enough_opening_audio:
                continue
            extra=pause_padding
            if breath_guard and (end-start)/rate >= .70:
                extra=0.0
            if is_address and not opening_done and enough_opening_audio and start/rate <= 2.5:
                extra=max(extra,opening_pause-(end-start)/rate)
                opening_done=True
            count=round(extra*rate)
            if count<=0:continue
            # Insert near a zero crossing in the quietest 20ms window.  This
            # avoids an audible jump without fading or modifying the speech.
            window=max(1,rate//50)
            candidates=range(start,max(start+1,end-window+1),max(1,step//2))
            if breath_guard:
                # Require a contiguous 40ms near-silent core: low-energy breath alone
                # is not silence. Insert only in this core, preserving every sample.
                core=max(1,rate//25)
                candidates=[p for p in range(start,max(start+1,end-core+1),max(1,step//2))
                            if max(abs(v) for v in samples[p:p+core]) <= 64
                            and sum(v*v for v in samples[p:p+core]) <= core*24*24]
                if not candidates:
                    continue
            center=min(candidates,key=lambda p:sum(v*v for v in samples[p:p+window]))
            position=min(range(center,min(end,center+window)),key=lambda p:abs(samples[p]))
            insertions.append((position*2,b'\x00\x00'*count))
        if not insertions:return data
        pieces=[];previous=0
        for position,silence in insertions:
            pieces.extend((pcm[previous:position],silence));previous=position
        pieces.append(pcm[previous:])
        output=io.BytesIO()
        with wave.open(output,'wb') as w:
            w.setparams(params);w.writeframes(b''.join(pieces))
        return output.getvalue()
    except (EOFError,OSError,ValueError,wave.Error):
        return data


def looks_truncated(data, text, min_rate=5.0):
    """
    判断这次的合成是不是明显"念短了"。

    背景：这个模型偶发会只念出开头一小段就结束（实测 89 字的文本有时只出 3 秒音频，
    正常应该是 25 秒左右）。语速再快也不会超过每秒 5 个字（速度因子 0.8 时约 3.4 字/秒），
    所以低于 字数/5 秒 的基本可以判定是截断，直接重试。
    """
    dur = wav_duration(data)
    if dur is None:
        return False
    # Punctuation is silence, and an English word is not spoken one letter at a time.
    chars = len(re.findall(r"[\u3400-\u9fff]|[A-Za-z]+|\d+", text))
    if chars < 12:
        return False          # 太短的句子本来就没几秒，别误判
    return dur < chars / min_rate


def speech_min_rate(vcfg, speed):
    """按最终语速估算最短合理时长；0.8 倍速时约 4 字/秒。"""
    return max(3.5, 7.0 * float(vcfg.get("speed", 1.0)) * float(speed))


def wav_quality_issue(data, text, min_rate=5.0, *, chinese_speed=None):
    """Reject corrupt, near-silent or severely clipped WAVs, including long silent failures.

    This is a signal guard, not an assessment of naturalness or voice identity.
    """
    import array
    import io
    import wave
    try:
        with wave.open(io.BytesIO(data)) as w:
            if not w.getnframes():
                return "空音频"
            if w.getsampwidth() != 2:
                return None
            samples = array.array("h", w.readframes(w.getnframes()))
        if sys.byteorder != "little":
            samples.byteswap()
        sampled = samples[::max(1, len(samples) // 32000)]
        peak = max(abs(v) for v in sampled)
        rms = math.sqrt(sum(v*v for v in sampled) / len(sampled))
        if peak < 130 or (rms < 6.5 and peak < 262):
            return "近乎静音"
        if sum(abs(v) >= 32760 for v in sampled) / len(sampled) > 0.02:
            return "严重削波"
    except (EOFError, OSError, ValueError, ZeroDivisionError, wave.Error):
        return "无效 WAV"
    if looks_truncated(data, text, min_rate):
        return "疑似截断"
    if chinese_speed is not None and not re.search(r"[A-Za-z0-9]", text):
        chars = len(re.findall(r"[\u3400-\u9fff]", text))
        if chars >= 12:
            duration = wav_duration(data)
            pauses = len(re.findall(r"[。！？；]+", text))
            # Leave room for deliberate pauses and the requested playback speed.
            max_duration = max(10.0, chars / (2.6 * chinese_speed) + min(pauses, chars / 6) * 0.7)
            if duration is not None and duration > max_duration:
                return "疑似异常拉长或卡读"
    return None


_BACKEND_LOCK = threading.Lock()
_BACKEND_LAST_OK = 0.0


def language_speech_payloads(payload):
    """Use native English for complete clauses; keep short embedded titles in context."""
    text = payload.get('text', '')
    if (payload.get('media_type', 'wav') != 'wav'
            or payload.get('text_lang') not in ('zh', 'all_zh', 'auto')
            or not re.search(r'[\u3400-\u9fff]', text)):
        return [payload]
    groups = []
    for part in re.split(r'(?<=[，,。！？.!?\n])\s*(?=[A-Za-z\u3400-\u9fff])', text):
        part = part.strip()
        if not part:
            continue
        words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", part)
        english = (bool(words) and not re.search(r'[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]', part)
                   and (len(words) >= 3 or part.endswith(('.', '!', '?'))))
        lang = 'en' if english else payload['text_lang']
        if groups and groups[-1][0] == lang:
            groups[-1][1] += (' ' if lang == 'en' else '') + part
        else:
            groups.append([lang, part])
    if not any(lang == 'en' for lang, _ in groups):
        return [payload]
    return [dict(payload, text=(role_speech_segments(text)
                               if lang != 'en' and payload.get('text_split_method') == 'cut0' else text),
                 text_lang=lang) for lang, text in groups]


def join_speech_wavs(clips, gap_seconds=.22):
    """Join same-voice PCM with a small pause, without filtering or time stretching."""
    import io
    import wave
    if len(clips) == 1:
        return clips[0]
    pcm = []
    params = None
    try:
        for clip in clips:
            with wave.open(io.BytesIO(clip), 'rb') as source:
                current = (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype())
                if current[3] != 'NONE' or (params is not None and current != params):
                    raise ValueError('中英文音频格式不一致')
                params = current
                pcm.append(source.readframes(source.getnframes()))
        silence = b'\0' * (round(params[2] * gap_seconds) * params[0] * params[1])
        output = io.BytesIO()
        with wave.open(output, 'wb') as target:
            target.setnchannels(params[0]); target.setsampwidth(params[1]); target.setframerate(params[2])
            target.writeframes(silence.join(pcm))
        return output.getvalue()
    except (OSError, EOFError, ValueError, wave.Error) as e:
        raise RuntimeError('中英文语音衔接失败：%s' % e) from e


def call_backend(cfg, payload, path=None):
    global _BACKEND_LAST_OK
    path = path or cfg["backend"].get("tts_path", "/tts")
    url = cfg["backend"]["base_url"].rstrip("/") + path
    timeout = cfg.get("timeout_seconds", 300)
    try:
        # GPT-SoVITS 后端不是并发安全的。前端或其它客户端同时提两段时，
        # 请求会互相拖慢甚至偶发 HTTP 错误；这里只串行保护真正耗时的模型调用。
        with _BACKEND_LOCK:
            pieces = (language_speech_payloads(payload)
                      if cfg['backend'].get('type', 'gpt_sovits') == 'gpt_sovits' else [payload])
            clips = []
            for piece in pieces:
                from english_client import eligible, synthesize
                if eligible(cfg.get('english', {}), piece):
                    try:
                        clips.append(synthesize(cfg['english'], piece))
                        _BACKEND_LAST_OK = time.monotonic()
                        continue
                    except RuntimeError as error:
                        sys.stderr.write('[English fallback] %s\n' % error)
                req = urllib.request.Request(url, data=json.dumps(piece).encode('utf-8'),
                                             headers={'Content-Type':'application/json'}, method='POST')
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    clips.append(r.read())
                    _BACKEND_LAST_OK = time.monotonic()
            return join_speech_wavs(clips) if len(clips) > 1 else clips[0]
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"语音后端返回 {e.code}：{detail}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"连不上语音后端（{url}）：{e.reason}\n"
            "先确认语音服务已经启动，且端口和配置里一致。"
        ) from e


def call_backend_retry(cfg, payload, path=None):
    """瞬时连接/后端错误重试；不改文本，避免重复逻辑。"""
    tries = max(1, min(3, int(cfg.get("backend_retry", 2))))
    last_err = None
    for attempt in range(tries):
        try:
            return call_backend(cfg, payload, path)
        except RuntimeError as e:
            last_err = e
            if attempt + 1 < tries:
                time.sleep(0.25 * (attempt + 1))
    raise last_err


def resolve_voice(cfg, name):
    """
    支持两种写法：'my-voice' 和 'my-voice:angry'。
    返回 (音色名, 音色配置, 从名字里带出的情绪名或 None)。
    """
    voices = cfg["voices"]
    if not name:
        name = cfg.get("default_voice") or next(iter(voices))
    name = str(name)
    emo_name = None
    if name not in voices and ":" in name:
        base, _, emo_name = name.partition(":")
        if base in voices:
            name = base
    if name in voices:
        return name, voices[name], emo_name
    # 允许直接塞一个参考音频路径，方便临时试新音色，不用改配置
    if any(name.lower().endswith(x) for x in (".wav", ".mp3", ".flac", ".m4a", ".ogg")):
        return os.path.basename(name), {"ref_audio_path": name, "text_lang": "zh"}, emo_name
    raise KeyError(f"没有名为 {name!r} 的音色。可用：{', '.join(voices)}")


class Handler(LocalRequestHandler):
    cfg = None
    server_version = "LocalTTSAdapter/1.0"

    def log_message(self, fmt, *a):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % a))

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        global _BACKEND_LAST_OK
        if self.path.split("?")[0] in ("/v1/models", "/models"):
            is_idx = self.cfg["backend"].get("type") == "index_tts"
            ids = []
            for name, vcfg in self.cfg["voices"].items():
                ids.append(name)
                for emo in (vcfg.get("emotions") or {}):
                    if not emo.startswith("_"):
                        ids.append(f"{name}:{emo}")
                if is_idx:
                    ids.extend(f"{name}:{e}" for e in EMO_ORDER)
            seen, uniq = set(), []
            for i in ids:
                if i not in seen:
                    seen.add(i)
                    uniq.append(i)
            data = [{"id": i, "object": "model", "owned_by": "local"} for i in uniq]
            self._json({"object": "list", "data": data})
        elif self.path.split("?")[0] == "/healthz":
            backend = self.cfg["backend"]["base_url"].rstrip("/")
            # Upstream blocks its event loop during inference. A recent healthy
            # backend doing synthesis should not appear offline every 3 seconds.
            if (_BACKEND_LOCK.locked() and _BACKEND_LAST_OK > 0
                    and 0 <= time.monotonic() - _BACKEND_LAST_OK < 120):
                self._json({'ok':True, 'busy':True, 'backend':backend})
                return
            probe = "/healthz"
            try:
                with urllib.request.urlopen(backend + probe, timeout=3) as r:
                    ok = r.status == 200 and json.load(r).get('ok', True)
            except urllib.error.HTTPError as e:
                # Unwrapped third-party GPT-SoVITS versions have no healthz.
                ok = False
                if e.code == 404 and self.cfg['backend'].get('type', 'gpt_sovits') == 'gpt_sovits':
                    try:
                        with urllib.request.urlopen(backend + '/openapi.json', timeout=3) as r:
                            ok = r.status == 200
                    except (OSError, urllib.error.URLError):
                        pass
            except (OSError, urllib.error.URLError, ValueError):
                ok = False
            if ok:
                _BACKEND_LAST_OK = time.monotonic()
            from english_client import status as english_status
            self._json({"ok": ok, "backend": backend,
                        "english": english_status(self.cfg.get('english', {})),
                        "type": self.cfg["backend"].get("type", "gpt_sovits"),
                        "emotions": EMO_ORDER,
                        "voices": list(self.cfg["voices"])}, 200 if ok else 503)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if self.path.split("?")[0] not in ("/v1/audio/speech", "/audio/speech"):
            self._json({"error": "not found"}, 404)
            return

        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
            if not isinstance(body,dict):
                raise ValueError('请求体必须是JSON对象')
        except Exception as e:
            self._json({"error": f"请求体不是合法 JSON：{e}"}, 400)
            return

        if not isinstance(body.get('input',''),str) or len(body.get('input',''))>10000:
            self._json({'error':'input必须是不超过10000字的文本'},400);return
        if any(body.get(key) is not None and not isinstance(body[key],str) for key in ('voice','emotion')):
            self._json({'error':'voice和emotion必须是文本'},400);return
        text = (body.get("input") or "").strip()
        if not text:
            self._json({"error": "缺少 input 字段"}, 400)
            return
        if self.cfg.get("clean_markdown", True):
            text = clean_for_speech(text) or "这段内容不适合朗读。"

        try:
            speed = float(body.get("speed") or 1.0)
        except (TypeError, ValueError):
            speed = 1.0
        if not math.isfinite(speed) or not 0.5 <= speed <= 2.0:
            self._json({"error": "speed 必须在 0.5 到 2.0 之间"}, 400)
            return

        fmt = str(body.get("response_format") or "wav").lower()
        media_type, content_type = FORMAT_MAP.get(fmt, ("wav", "audio/wav"))

        try:
            voice_name, vcfg, emo_from_name = resolve_voice(self.cfg, body.get("voice"))
        except KeyError as e:
            self._json({"error": str(e)}, 400)
            return

        try:
            strength = float(body.get("emotion_strength") or 1.0)
        except (TypeError, ValueError):
            strength = 1.0

        emo_name = body.get("emotion") or emo_from_name
        if voice_name == "ruanmei":
            emo_name = role_emotion(text, emo_name)
        try:
            emo = resolve_emotion(vcfg, emo_name, strength)
        except KeyError as e:
            self._json({"error": str(e)}, 400)
            return

        try:
            payload = build_request(self.cfg, vcfg, text, speed, media_type, emo)
            audio = call_backend_retry(self.cfg, payload)
            if use_post_speed(self.cfg, vcfg, media_type):
                audio = polish_audio(self.cfg, vcfg, audio,
                                     float(vcfg.get("speed", 1.0)) * speed)
            # 过短和异常拉长都可能漏读，重试只接受通过相同检查的完整候选。
            tries = int(self.cfg.get("max_retry", 3))
            attempt = 1
            min_rate = speech_min_rate(vcfg, speed)
            chinese_speed = None
            if voice_name == 'ruanmei' and self.cfg['backend'].get('type', 'gpt_sovits') == 'gpt_sovits':
                chinese_speed = float(vcfg.get("speed", 1.0)) * speed
            issue = (wav_quality_issue(audio, text, min_rate, chinese_speed=chinese_speed)
                     if media_type == "wav" else None)
            while issue and attempt < tries:
                attempt += 1
                sys.stderr.write("[重试] 第 %d 次合成：%s，重新采样\n" % (attempt, issue))
                retry = dict(payload)
                seed = payload.get("seed", -1)
                retry["seed"] = (seed + attempt - 1) % (2 ** 32) if seed >= 0 else -1
                try:
                    cand = call_backend_retry(self.cfg, retry)
                except RuntimeError:
                    break
                if use_post_speed(self.cfg, vcfg, media_type):
                    cand = polish_audio(self.cfg, vcfg, cand,
                                        float(vcfg.get("speed", 1.0)) * speed)
                candidate_issue = wav_quality_issue(cand, text, min_rate, chinese_speed=chinese_speed)
                if not candidate_issue:
                    audio = cand
                    issue = None
                    break
            if issue:
                raise RuntimeError("合成音频未通过检查（%s），请重试；文字回复已保留。" % issue)
            if media_type == 'wav':
                # 固定种子下，模型常在正文前多发一声「呵」和一口气；只剪掉文字里没有的这段。
                if vcfg.get('trim_stray_opening', voice_name == 'ruanmei'):
                    audio = trim_stray_openings(audio, str(payload.get('text') or text).split('\n'))
                audio=space_speech_pauses(audio,text,vcfg.get('pause_padding_seconds',0),
                                          vcfg.get('opening_pause_seconds',0), breath_guard=(voice_name == 'ruanmei'))
                audio = soften_highs(self.cfg, vcfg, audio, text)
                audio, _ = apply_mood_pitch(vcfg.get("mood_pitch") or {}, audio, text)
        except RuntimeError as e:
            self._json({"error": str(e)}, 502)
            return

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Voice", voice_name.encode("ascii", "replace").decode("ascii"))
        if emo_name:
            self.send_header("X-Emotion",
                             str(emo_name).encode("ascii", "replace").decode("ascii"))
        self.send_header("Content-Length", str(len(audio)))
        self.end_headers()
        self.wfile.write(audio)


def do_say(cfg, args):
    say_text = args.say
    if cfg.get("clean_markdown", True):
        say_text = clean_for_speech(say_text) or say_text
    try:
        name, vcfg, emo_from_name = resolve_voice(cfg, args.say_voice)
        emo_name = args.say_emotion or emo_from_name
        if name == "ruanmei":
            emo_name = role_emotion(say_text, emo_name)
        emo = resolve_emotion(vcfg, emo_name, args.say_strength)
    except KeyError as e:
        sys.exit(f"[错误] {e}")
    tag = f"，情绪 {emo_name}（强度 {args.say_strength}）" if emo_name else ""
    print(f"[信息] 后端 {cfg['backend']['base_url']}，音色 {name}{tag}")
    audio = call_backend_retry(cfg, build_request(cfg, vcfg, say_text, 1.0, "wav", emo))
    if use_post_speed(cfg, vcfg, "wav"):
        audio = polish_audio(cfg, vcfg, audio, float(vcfg.get("speed", 1.0)))
    audio=space_speech_pauses(audio,say_text,vcfg.get('pause_padding_seconds',0),
                              vcfg.get('opening_pause_seconds',0), breath_guard=(name == 'ruanmei'))
    audio = soften_highs(cfg, vcfg, audio, say_text)
    audio, _ = apply_mood_pitch(vcfg.get("mood_pitch") or {}, audio, say_text)
    with open(args.say_out, "wb") as f:
        f.write(audio)
    print(f"[完成] {len(audio) / 1024:.0f} KB 已写入 {os.path.abspath(args.say_out)}")
    print("       播放它，确认音色和情绪对不对。")


def warmup_backend(cfg):
    """Move one-time model initialization to startup; no audio is played or saved."""
    text = cfg.get("warmup_text")
    if not text:
        return
    try:
        with urllib.request.urlopen(cfg['backend']['base_url'].rstrip('/') + '/healthz', timeout=2) as response:
            if json.load(response).get('mode') == 'on_demand':
                return  # Health checks and startup must not keep idle models alive.
    except (OSError, ValueError):
        pass
    probe = cfg["backend"]["base_url"].rstrip("/") + (
        "/openapi.json" if cfg["backend"].get("type", "gpt_sovits") == "gpt_sovits" else "/healthz")
    for attempt in range(90):
        try:
            with urllib.request.urlopen(probe, timeout=2):
                pass
            break
        except (OSError, urllib.error.URLError):
            time.sleep(2)
    else:
        return
    try:
        _, vcfg, _ = resolve_voice(cfg, None)
        start = time.perf_counter()
        call_backend(cfg, build_request(cfg, vcfg, str(text), 1.0, "wav", None))
        sys.stderr.write("[预热] 完成，耗时 %.1f 秒\n" % (time.perf_counter() - start))
    except RuntimeError as e:
        sys.stderr.write("[预热] 未完成，首次请求会重试：%s\n" % e)


def main():
    p = argparse.ArgumentParser(description="OpenAI 兼容的本地 TTS 适配器")
    p.add_argument("--config", default="voices.json")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9881)
    p.add_argument("--say", help="不启服务，直接合成一句话用于验证")
    p.add_argument("--say-voice", default=None, help="配合 --say 指定音色名")
    p.add_argument("--say-emotion", default=None,
                   help="配合 --say 指定情绪，如 sad / 生气 / my-emo")
    p.add_argument("--say-strength", type=float, default=1.0,
                   help="情绪强度 0~1，默认 1.0")
    p.add_argument("--say-out", default="out.wav")
    args = p.parse_args()

    if not os.path.exists(args.config):
        sys.exit(f"[错误] 找不到配置文件 {args.config}\n"
                 "把 voices.example.json 复制成 voices.json 再改。")
    cfg = load_config(args.config)

    if args.say:
        do_say(cfg, args)
        return

    Handler.cfg = cfg
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    btype = cfg["backend"].get("type", "gpt_sovits")
    print(f"[启动] 监听 http://{args.host}:{args.port}")
    print(f"[后端] {cfg['backend']['base_url']}（{btype}）")
    print(f"[音色] {', '.join(cfg['voices'])}")
    if btype == "index_tts":
        print(f"[情绪] 内置 {', '.join(EMO_ORDER)}，用 音色:情绪 选择")
    elif any(v.get("emotions") for v in cfg["voices"].values()):
        print("[情绪] 通过切换参考音频实现，用 音色:情绪 选择")
    print("")
    print("Open WebUI 里填：")
    print(f"  TTS 引擎        OpenAI")
    print(f"  API Base URL    http://{args.host}:{args.port}/v1")
    print(f"  API Key         随便填（本地服务不校验）")
    print(f"  TTS Voice       {cfg.get('default_voice') or next(iter(cfg['voices']))}")
    print("")
    print("按 Ctrl+C 停止。")
    threading.Thread(target=warmup_backend, args=(cfg,), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[退出]")


if __name__ == "__main__":
    main()
