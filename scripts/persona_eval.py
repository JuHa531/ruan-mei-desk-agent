# -*- coding: utf-8 -*-
r"""
阮·梅回答习惯盲评执行器。

流程刻意拆成六步，保证「训练时不直接给正确回答」：
    prepare  只导出问题、已知事实和评分空表；参考答案另存封存文件。
    run      让模型在看不到参考答案的情况下回答，保存首答。默认连 known_facts
             也不发（那是答案要点）；只有 --with-facts 才发，且不计验收。
    lock     冻结首答（数量、空答、哈希、提示口径、是否给出已知事实、题面、model/endpoint），
             之后才允许看原文。
    ab       把新旧两版首答随机分到 A/B 两槽；评审只看 A/B，不知道哪份是新版。
    ab-score 用封存的 ab_key.json 解盲 A/B 偏好，产出 score 可用的偏好文件。
    score    合并两名评审的 fact/persona + 解盲后的 preference，按门槛判定。

「新版更好 ≥ 24/40」必须来自盲听：评审填 A/B/tie，由 ab-score 解盲；
score 的 acceptance_valid 要求带 --ab-preferences，避免评审先知道答案再打分。

score 与 ab-score 只接受真人评审表：表头必须声明 mode=human、
independent=true、participated_in_tuning=false。persona_llm_review.py 产出的
mode=machine-review / machine-blind-ab 只能作诊断，不能凑两名评审。

提示口径（run --prompt-mode）：
    blind    只发 data/persona/system_blind_v1.txt：身份与语气，不含官方事实、
             亲历或成稿示例。这是默认值，也是唯一算数的盲评口径；训练行用的是
             同一份文件，所以「训练前后」可比。
    runtime  连同界面的动态注入一起发（人设 + 日常回复习惯 + 能力边界 +
             主人长期偏好 + 唤醒词说明 + 世界观摘要 + 角色故事小节），
             顺序与 app/agent_server.py 的 compose_chat_system() 一致。
             这些段落本身就是部分验收题参考
             答案的出处，所以 runtime 结果只作对照，score 会标记
             acceptance_valid=false 且不判通过。

用法：
    python scripts/persona_eval.py prepare --out work/persona-20261112/eval
    python scripts/persona_eval.py run --blind work/persona-20261112/eval/blind_questions_v1.jsonl \
        --out work/persona-20261112/eval/answers_first_v1.jsonl \
        --endpoint http://127.0.0.1:11434 --model ruanmei \
        --adapter H:\ai\out\persona-v1\adapter
    python scripts/persona_eval.py lock --answers work/persona-20261112/eval/answers_first_v1.jsonl
    python scripts/persona_eval.py ab --new work/persona-20261112/eval/answers_first_v1.jsonl \
        --old work/persona-20261112/eval/answers_baseline_v1.jsonl \
        --out work/persona-20261112/eval/ab
    python scripts/persona_eval.py ab-score --ab work/persona-20261112/eval/ab \
        --reviews work/persona-20261112/eval/ab/reviewer_a.json work/persona-20261112/eval/ab/reviewer_b.json
    python scripts/persona_eval.py score --locked work/persona-20261112/eval/answers_first_v1.locked.json \
        --sealed work/persona-20261112/eval/sealed_references_v1.json \
        --reviews work/persona-20261112/eval/reviewer_a.json work/persona-20261112/eval/reviewer_b.json \
        --ab-preferences work/persona-20261112/eval/ab/ab_preferences.json \
        --train-manifest work/persona-20261112/build/manifest_v1.json \
        --run-meta H:\ai\out\persona-v1\run_meta.json \
        --out work/persona-20261112/eval/report_v1.json
    python scripts/persona_eval.py check-system --manifest work/persona-20261112/build/manifest_v1.json
    python scripts/persona_eval.py check-runtime   # 校验注入复刻与 agent_server 一致
    python scripts/persona_eval.py check-training --manifest ...manifest_v1.json
                                                   # 训练口径：官方知识进训练、掩码开启

评分门槛：
    两名未参与调参的独立真人评审都判 fact+persona 通过：>= 32/40
    两名评审都判新版更好：        >= 24/40
    关键剧情矛盾：                 0
同时 acceptance_valid 要求：blind 口径、未把 known_facts 发给模型、偏好来自
ab-score 的盲听解盲（--ab-preferences）且解盲文件里的「新版」一侧就是这批锁定
首答（回答指纹、题面指纹、prompt_mode、system、adapter 全部对得上）、盲评 system 与
训练清单记录的 system sha256 一致（--train-manifest）、run_meta 证明官方知识真的
进了训练、回答段掩码开启、adapter 已落盘（--run-meta），且首答记录的 adapter
指纹与 run_meta 的训练 adapter 一致（run --adapter）。整批首答还必须来自同一个
model / endpoint，答的必须是封存的那 40 道题（题面逐条比对）。少任何一项都只出
报告、不判通过。
"""

import argparse
import hashlib
import json
import random
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import persona_dataset as dataset  # noqa: E402
import persona_lore as lore  # noqa: E402

ROOT = dataset.ROOT
PERSONA_DIR = dataset.PERSONA_DIR
DEFAULT_EVAL = ROOT / "work" / "persona-20261112" / "eval"
MODELFILE = ROOT / "ruanmei.Modelfile"
EXACT_TERMS_FILE = PERSONA_DIR / "exact_terms_v1.json"
THRESHOLDS = {"both_pass": 32, "new_wins": 24, "critical": 0}
PROMPT_MODES = ("blind", "runtime")
# A/B 盲听只让评审选槽位，不让他们判断「哪份是新版」。
AB_PREFS = ("A", "B", "tie")
PARITY_SAMPLES = (
    "模拟宇宙里黑塔和螺丝咕姆在做什么？",
    "你父母去世的时候，你在葬礼上哭了吗？",
    "生命到底是什么？你找到答案了吗？",
    "外婆和青团子，你还记得多少？",
    "今天天气怎么样？",
)

# check-runtime 的整段比对用例：(标签, 消息历史, 最后一条用户消息)。
# 覆盖界面会追加的每一类动态资料：日常习惯、能力边界、长期偏好、唤醒词、
# 世界观摘要、角色亲历，以及“最近连续短回复”的纠正提示。
PARITY_CASES = (
    ("日常天气", [{"role": "user", "content": "今天天气怎么样？"}],
     "今天天气怎么样？"),
    ("唤醒词", [{"role": "user", "content": "亲爱的，在吗？"}],
     "亲爱的，在吗？"),
    ("日程习惯", [{"role": "user", "content": "帮我安排一下明天的日程。"}],
     "帮我安排一下明天的日程。"),
    ("短回复纠正", [
        {"role": "user", "content": "今天过得怎么样？"},
        {"role": "assistant", "content": "还行。"},
        {"role": "assistant", "content": "嗯。"},
        {"role": "user", "content": "今天过得怎么样？"},
    ], "今天过得怎么样？"),
    ("角色故事", [{"role": "user", "content": "模拟宇宙里黑塔和螺丝咕姆在做什么？"}],
     "模拟宇宙里黑塔和螺丝咕姆在做什么？"),
    ("世界观", [{"role": "user", "content": "生命到底是什么？你找到答案了吗？"}],
     "生命到底是什么？你找到答案了吗？"),
)


class EvalError(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def modelfile_system(path=MODELFILE):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""
    marker = 'SYSTEM """'
    start = text.find(marker)
    if start < 0:
        return ""
    start += len(marker)
    end = text.find('"""', start)
    if end < 0:
        return ""
    return text[start:end].strip()


def load_holdout(base=PERSONA_DIR):
    base = Path(base)
    corpus = dataset.read_jsonl(base / "corpus_v1.jsonl")
    rows = dataset.read_jsonl(base / "holdout_v1.jsonl")
    dataset.validate_holdout(rows, corpus)
    return rows, {row["id"]: row for row in corpus}


def prompt_overlap_report(rows, corpus_by_id, system_text):
    """审计「这份 system 提示本身已经包含多少验收答案」。

    封存只保证参考答案文件不给模型；但提示里的官方事实、亲历复述或成稿
    示例同样等于答案。审计逻辑放在 persona_dataset 里，让 build 与 prepare
    用同一套口径，避免「生成时算一套、评测时算另一套」。

    分两类：official_* 是官方原文/官方事实的重合，盲评 system 必须为空；
    reference_overlap / known_fact_overlap 还包含本机人设规则的重合，那类
    是 persona 本身需要的，只作记录。
    """
    return dataset.audit_system(rows, corpus_by_id, system_text)


def prepare(out_dir=DEFAULT_EVAL, base=PERSONA_DIR):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows, corpus = load_holdout(base)

    blind = [{
        "id": row["id"],
        "category": row["category"],
        "prompt": row["prompt"],
        "known_facts": row["known_facts"],
    } for row in rows]

    sealed = {}
    for row in rows:
        sealed[row["id"]] = {
            "id": row["id"],
            "category": row["category"],
            # 题面放在封存文件里：锁后才允许打开，用来核对首答答的是不是这 40 题。
            "prompt": row["prompt"],
            "scene_id": row["scene_id"],
            "reference_kind": row["reference_kind"],
            "references": [{
                "id": ref,
                "text": corpus[ref]["text"],
                "source_id": corpus[ref]["source_id"],
                "locator": corpus[ref]["locator"],
                "officiality": corpus[ref]["officiality"],
            } for ref in row["reference_ids"]],
            "must_not_claim": row["must_not_claim"],
            "rubric": row["rubric"],
            "critical": row["critical"],
        }

    review = {
        "reviewer": "",
        # 验收只认未参与调参的独立真人评审。机器评审（persona_llm_review.py）
        # 可以出诊断文件，但它的 mode 不是 human，score/ab-score 会直接拒绝。
        "mode": "human",
        "independent": True,
        "participated_in_tuning": False,
        "instructions": ("先完成首答锁定，再看 sealed_references_v1.json。"
                         "默认首答没有拿到 known_facts（那是答案要点）；"
                         "若本次是 --with-facts 语气对照，报告会标 acceptance_valid=false。"
                         "fact_pass 按封存原文和 rubric.fact 逐项核对。直接回答所问的关键事实，"
                         "大意一致即可，专名须保留原写法。漏答关键事实、错置关系或添写无据细节均填 false。"
                         "persona_pass 按 rubric.stance 和 rubric.voice 核对处事方式和表达。"
                         "critical 只标关键剧情矛盾。"
                         "本表不填新旧偏好：那份判断在看不到新旧标记的 A/B 里做，"
                         "由 ab-score 解盲后交给 score。"
                         "mode 必须是 human；independent 必须为 true；"
                         "participated_in_tuning 必须为 false。机器评审不能当验收。"),
        "items": [{
            "id": row["id"],
            # 评审不看答案也要看题：否则无法判断回答是否切题。
            "prompt": row["prompt"],
            "fact_pass": None,
            "persona_pass": None,
            "critical": False,
            "note": "",
        } for row in rows],
    }

    dataset.write_jsonl(out / "blind_questions_v1.jsonl", blind)
    dataset.write_json(out / "sealed_references_v1.json", sealed)
    dataset.write_json(out / "review_template.json", review)
    questions_fp = questions_fingerprint(blind)

    # 计分口径的 system：训练行用的也是这一份，两边哈希必须一致。
    blind_system = dataset.blind_system(base)
    overlap = prompt_overlap_report(rows, corpus, blind_system)
    overlap["system_source"] = dataset.relpath(Path(base) / dataset.BLIND_SYSTEM_NAME)
    overlap["role"] = "计分口径：训练与盲评共用这一份 system"
    dataset.write_json(out / "prompt_overlap_report.json", overlap)

    # 界面口径的 system：Modelfile 的【亲历】【设定】【示例】是部分封存题的
    # 答案出处，所以它只作对照，不参与计分。
    runtime_text = modelfile_system()
    if runtime_text:
        runtime_overlap = prompt_overlap_report(rows, corpus, runtime_text)
        runtime_overlap["system_source"] = "ruanmei.Modelfile SYSTEM（界面口径的基础层）"
        runtime_overlap["role"] = "对照口径：不计验收"
    else:
        runtime_overlap = {
            "system_chars": 0,
            "system_sha256": "",
            "checked": len(rows),
            "reference_overlap": [],
            "official_reference_overlap": [],
            "known_fact_overlap": [],
            "official_fact_overlap": [],
            "thresholds": {"verbatim_shingle": 10, "fact_similarity": 0.6,
                           "official_excludes": dataset.LOCAL_OFFICIALITY},
            "note": "读不到 ruanmei.Modelfile 的 SYSTEM，无法审计界面口径。",
            "system_source": "ruanmei.Modelfile SYSTEM（未读到）",
            "role": "对照口径：不计验收",
        }
    dataset.write_json(out / "runtime_overlap_report.json", runtime_overlap)

    (out / "README.txt").write_text(
        "0. 计分口径的 system 是 data/persona/system_blind_v1.txt：只有身份与语气，"
        "不含官方事实、亲历或成稿示例，训练行用的也是这一份。\n"
        "   默认 run 不把 known_facts 发给模型：那是答案要点，发了验收会变成抄写。\n"
        "   只有想单独看语气时才加 --with-facts；该结果标 acceptance_valid=false，不计验收。\n"
        "1. 先运行 run，生成 answers_first_v1.jsonl；此时不要打开 sealed_references_v1.json。\n"
        "2. 运行 lock，冻结首答；它会逐条核对题面（默认读同目录 blind_questions_v1.jsonl），"
        "并要求整批来自同一个 model/endpoint。\n"
        "3. 锁定后复制 review_template.json 为 reviewer_a.json / reviewer_b.json，逐题评分；"
        "本表只填 fact_pass / persona_pass / critical。表头必须保留 mode=human、"
        "independent=true、participated_in_tuning=false；机器评审或参与调参者不能充当评审。\n"
        "4. 新旧偏好走盲听：ab 把两版随机分到 A/B，ab-review 模板只填 prefer=A/B/tie；"
        "ab-score 解盲成 ab_preferences.json。评审全程不需要知道哪份是新版。\n"
        "5. 两名评审独立完成后运行 score --ab-preferences <ab/ab_preferences.json> "
        "--train-manifest <build/manifest_v1.json>；缺少盲听解盲或训练/盲评 system 不一致时，"
        "报告会标 acceptance_valid=false。\n"
        "6. prompt_overlap_report.json 审计计分 system，runtime_overlap_report.json "
        "审计界面 system（只作对照）；official_* 非空说明提示里已经带了官方答案材料。\n",
        encoding="utf-8",
    )
    print("[完成] 盲评问题 %d 条：%s" % (len(blind), out / "blind_questions_v1.jsonl"))
    print("[题面] %d 题，questions_sha256=%s（lock 与 score 会逐条核对题面）"
          % (len(blind), questions_fp[:16]))
    print("[封存] 原文只在这里：%s（锁前不要打开）" % (out / "sealed_references_v1.json"))
    print("[口径] 计分 system = %s（%d 字，sha256=%s）"
          % (dataset.BLIND_SYSTEM_NAME, overlap["system_chars"],
             overlap["system_sha256"][:16]))
    print("[审计] 计分 system：官方原文重合 %d 题、官方事实重合 %d 题（都应为 0）"
          % (len(overlap["official_reference_overlap"]), len(overlap["official_fact_overlap"])))
    print("[审计] 界面 system：官方原文重合 %d 题、官方事实重合 %d 题（只记录，不计验收）"
          % (len(runtime_overlap["official_reference_overlap"]),
             len(runtime_overlap["official_fact_overlap"])))


def _post_json(url, payload, api_key="", timeout=180):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    request = urllib.request.Request(url, body, headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:800]
        raise EvalError("HTTP %s：%s" % (exc.code, detail))
    except urllib.error.URLError as exc:
        raise EvalError("连不上 %s：%s" % (url, exc.reason))
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise EvalError("返回不是 JSON：%s" % exc)


def call_model(endpoint, model, messages, api="ollama", api_key="", temperature=0.65, timeout=180, *, seed=None):
    endpoint = endpoint.rstrip("/")
    if api == "ollama":
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            # 训练用 --no-think，生产也按 --think=false 跑；Qwen3 若不关思考，
            # 会把预算耗在 thinking 段，message.content 为空，首答直接失败。
            "think": False,
            "options": {"temperature": temperature},
        }
        if seed is not None:
            payload["options"]["seed"] = seed
        data = _post_json(endpoint + "/api/chat", payload, api_key, timeout)
        try:
            return str(data["message"]["content"]).strip()
        except (KeyError, TypeError):
            raise EvalError("Ollama 返回缺少 message.content：%s" % str(data)[:300])
    url = endpoint + ("/chat/completions" if endpoint.endswith("/v1") else "/v1/chat/completions")
    payload = {"model": model, "messages": messages, "temperature": temperature}
    if seed is not None:
        payload["seed"] = seed
    data = _post_json(url, payload, api_key, timeout)
    try:
        return str(data["choices"][0]["message"]["content"]).strip()
    except (KeyError, IndexError, TypeError):
        raise EvalError("OpenAI 兼容返回缺少 choices[0].message.content：%s" % str(data)[:300])


def read_question_items(path):
    """在调用模型前拒绝常见的题面转码损坏。"""
    items = dataset.read_jsonl(path)
    for index, item in enumerate(items, 1):
        prompt = item.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            raise EvalError("%s 第 %d 行缺少题面" % (path, index))
        if dataset.has_encoding_damage(prompt):
            raise EvalError("%s 第 %d 行题面疑似转码损坏，请检查原始 UTF-8 文件" % (path, index))
    return items


def user_prompt(item, include_facts=False):
    """拼用户消息。

    默认**不把已知事实发给模型**：那些事实就是原文答案的要点，发了等于把
    「正确回答」提前递过去，验收会变成抄写。需要只看语气、不看事实回忆时，
    显式用 include_facts=True（run --with-facts），该结果标为不计验收。
    """
    lines = [item["prompt"].strip()]
    facts = item.get("known_facts") or []
    if include_facts and facts:
        lines.append("【你已知的事实】")
        lines.extend("- " + str(fact) for fact in facts)
    lines.append("【要求】按阮·梅的习惯直接回答，不要解释你在扮演。")
    return "\n".join(lines)


def build_system(mode, prompt, explicit_system=""):
    """按提示口径拼 system，返回 (text, meta)。

    blind   只发 data/persona/system_blind_v1.txt：身份与语气，不含官方事实、
            亲历或成稿示例，不会把封存题的答案带进上下文。默认口径，可计分。
    runtime 复刻界面的动态注入（整份 Modelfile SYSTEM + 习惯／边界／唤醒词／
            世界观／角色故事），用来解释界面行为；这些段落本身就是部分封存题
            的参考来源，所以不计验收。
    """
    if mode not in PROMPT_MODES:
        raise EvalError("未知提示口径：%r（可选 %s）" % (mode, "/".join(PROMPT_MODES)))
    if mode == "runtime":
        base = (explicit_system or lore.setting_text() or modelfile_system()
                or dataset.blind_system())
        messages = [{"role": "user", "content": prompt}]
        text, meta = lore.compose_system(messages, prompt, base_system=base)
        meta["mode"] = mode
        meta["system_source"] = "ruanmei.Modelfile SYSTEM + 界面动态注入"
        return text, meta
    text = explicit_system or dataset.blind_system()
    source = "显式 --system-file" if explicit_system else dataset.BLIND_SYSTEM_NAME
    return text, {"mode": mode, "system_source": source}


def questions_fingerprint(rows):
    """把 40 道题的题面折成一个指纹：固定「这批回答答的是哪组题」。

    id 只能证明题号齐全，不能证明问法没被改。prepare 把题面写进封存文件，
    lock 写进锁定文件，score 再和首答逐条比对，三处必须是同一组题面。
    """
    payload = [
        {"id": str(row.get("id") or ""), "prompt": str(row.get("prompt") or "")}
        for row in sorted(rows, key=lambda item: str(item.get("id") or ""))
    ]
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def single_field(rows, field, label):
    """一批回答的某个来源字段必须唯一；混用即报错，返回唯一值（可能为空串）。

    model / endpoint 与 prompt_mode / system / adapter 一样，是「同一批」的定义
    之一。混批时 A/B 与验收报告会把两次运行混成一次，差异无法归因。
    """
    values = {str(row.get(field) or "") for row in rows}
    if len(values) > 1:
        raise EvalError("这批回答混用了多个 %s：%s；一批首答只能来自同一个 %s"
                        % (label, "、".join(sorted(value or "未记录" for value in values)),
                           label))
    return values.pop()


def answers_fingerprint(rows):
    """把一批首答折成来源指纹：既固定「这批文字」，也固定「用什么条件答的」。

    验收要回答的不只是「答得好不好」，还有「这些回答是不是这次训练出来的
    模型、答的是不是这组题」。id + answer + prompt 固定文字与题面，prompt_mode /
    system_sha256 / adapter_sha256 / known_facts_given / model / endpoint 固定条件；
    ab 把新版一侧的指纹写进封存文件，score 再用它核对「A/B 里的新版就是这批
    锁定首答」。
    """
    payload = [
        {
            "id": str(row.get("id") or ""),
            "prompt": str(row.get("prompt") or ""),
            "answer": str(row.get("answer") or ""),
            "prompt_mode": str(row.get("prompt_mode") or "blind"),
            "known_facts_given": bool(row.get("known_facts_given")),
            "system_sha256": str(row.get("system_sha256") or ""),
            "adapter_sha256": str(row.get("adapter_sha256") or ""),
            "model": str(row.get("model") or ""),
            "endpoint": str(row.get("endpoint") or ""),
        }
        for row in sorted(rows, key=lambda item: str(item.get("id") or ""))
    ]
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def adapter_fingerprint(files):
    """把 adapter 文件清单折成一个指纹；run 与 score 必须用同一算法。

    files 是 {相对路径: {"sha256": ..., "bytes": ...}}，来自训练脚本写下的
    run_meta.json，或 run --adapter 现场读取的目录。只取路径与哈希、排序后
    拼接，同一份 adapter 在任何机器上都得到同一个指纹。
    """
    lines = []
    for name in sorted(files or {}):
        item = files[name] if isinstance(files[name], dict) else {}
        sha = str(item.get("sha256") or "")
        if sha:
            lines.append("%s:%s" % (name, sha))
    if not lines:
        return ""
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def read_adapter_dir(path):
    """读取 adapter 目录里每个文件的大小与哈希，返回与 run_meta 同构的清单。"""
    base = Path(path)
    if not base.is_dir():
        raise EvalError("adapter 目录不存在：%s" % base)
    files = {}
    for target in sorted(base.rglob("*")):
        if target.is_file():
            files[target.relative_to(base).as_posix()] = {
                "sha256": dataset.sha256_file(target),
                "bytes": target.stat().st_size,
            }
    if not files:
        raise EvalError("adapter 目录里没有文件：%s（训练可能没跑完）" % base)
    return files


def answers_side(path, rows):
    """把 A/B 一侧的来源条件收成可核对字段，写进封存的 ab_key.json。"""
    modes = {str(row.get("prompt_mode") or "blind") for row in rows}
    if len(modes) != 1:
        raise EvalError("%s 混用了多种提示口径：%s；A/B 每一侧都必须是同一口径"
                        % (path, "、".join(sorted(modes))))
    shas = {str(row.get("system_sha256") or "") for row in rows}
    adapters = {str(row.get("adapter_sha256") or "") for row in rows}
    facts = {bool(row.get("known_facts_given")) for row in rows}
    if len(adapters) != 1:
        raise EvalError("%s 混用了多个 adapter 指纹，无法归因到同一份权重" % path)
    if len(facts) != 1:
        raise EvalError("%s 混用了「给出已知事实」和「不给出已知事实」两种口径" % path)
    model = single_field(rows, "model", "model")
    endpoint = single_field(rows, "endpoint", "endpoint")
    return {
        "path": dataset.relpath(path),
        "rows": len(rows),
        "answers_sha256": answers_fingerprint(rows),
        "prompt_mode": modes.pop(),
        # runtime 口径逐题注入不同段落，本来就没有单一 system 哈希。
        "system_sha256": next(iter(shas)) if len(shas) == 1 else "",
        "system_sha256_per_item": len(shas) > 1,
        "adapter_sha256": adapters.pop(),
        "known_facts_given": facts.pop(),
        "model": model,
        "endpoint": endpoint,
    }


def run(blind_path, out_path, endpoint, model, api="ollama", api_key="", system="",
        temperature=0.65, timeout=180, dry_run=False, limit=0, prompt_mode="blind",
        include_facts=False, adapter="", *, seed=None):
    items = read_question_items(blind_path)
    if not items:
        raise EvalError("盲评问题为空")
    if limit:
        items = items[:limit]
    if prompt_mode not in PROMPT_MODES:
        raise EvalError("未知提示口径：%r" % prompt_mode)
    system_text, meta = build_system(prompt_mode, items[0]["prompt"], system)
    adapter_dir = str(adapter or "")
    adapter_files = read_adapter_dir(adapter_dir) if adapter_dir else {}
    adapter_sha = adapter_fingerprint(adapter_files)
    if dry_run:
        print("[提示口径] %s" % prompt_mode)
        print("[采样] temperature=%s，seed=%s" % (temperature, seed))
        print("[system 来源] %s" % meta.get("system_source", ""))
        print("[system 摘要] %d 字，sha256=%s（训练行用的是同一份，才可比）"
              % (len(system_text), dataset.system_digest(system_text)[:16]))
        print("[已知事实] %s" % ("已随问题发给模型（--with-facts，只作语气对照，不计验收）"
                                if include_facts else "未发给模型（默认，按验收口径）"))
        print("[权重] %s"
              % ("adapter %s，指纹 %s（%d 个文件）"
                 % (adapter_dir, adapter_sha[:16], len(adapter_files))
                 if adapter_sha else
                 "未记录 adapter 指纹（基线/对照可以；训练后验收必须加 --adapter，"
                 "否则无法证明回答出自这次训练的权重）"))
        if prompt_mode == "runtime":
            print("[提醒] runtime 会注入角色故事与世界观原文，这些段落是部分封存题的参考来源；"
                  "该结果不计为盲评通过。")
            print("[注入] 角色故事：%s" % ("、".join(meta.get("story_titles") or []) or "无"))
            print("[注入] 世界观 %d 字，角色故事 %d 字，长期偏好 %d 字，日常习惯 %d 字，"
                  "能力边界 %d 字，唤醒词 %d 字"
                  % (meta.get("world_chars", 0), meta.get("story_chars", 0),
                     meta.get("habits_chars", 0), meta.get("casual_chars", 0),
                     meta.get("boundary_chars", 0), meta.get("wake_chars", 0)))
        print("[system]\n%s" % system_text)
        print("\n[user]\n%s" % user_prompt(items[0], include_facts))
        print("\n[提示] dry-run 未调用模型")
        return []

    answers = []
    for index, item in enumerate(items, 1):
        system_text, meta = build_system(prompt_mode, item["prompt"], system)
        messages = [
            {"role": "system", "content": system_text},
            {"role": "user", "content": user_prompt(item, include_facts)},
        ]
        answer = call_model(endpoint, model, messages, api, api_key, temperature, timeout, seed=seed)
        if not answer:
            raise EvalError("%s 返回空回答" % item["id"])
        answers.append({
            "id": item["id"],
            "category": item["category"],
            "prompt": item["prompt"],
            "answer": answer,
            "model": model,
            "endpoint": endpoint,
            "temperature": temperature,
            "seed": seed,
            "adapter_dir": adapter_dir,
            "adapter_sha256": adapter_sha,
            "prompt_mode": prompt_mode,
            "known_facts_given": bool(include_facts and item.get("known_facts")),
            "system_source": meta.get("system_source", ""),
            "system_sha256": hashlib.sha256(system_text.encode("utf-8")).hexdigest(),
            "system_chars": len(system_text),
            "lore": {
                "world_chars": meta.get("world_chars", 0),
                "story_chars": meta.get("story_chars", 0),
                "story_titles": meta.get("story_titles", []),
                "habits_chars": meta.get("habits_chars", 0),
                "casual_chars": meta.get("casual_chars", 0),
                "boundary_chars": meta.get("boundary_chars", 0),
                "wake_chars": meta.get("wake_chars", 0),
            },
            "created_at": now(),
        })
        print("[%d/%d] %s 已答 %d 字" % (index, len(items), item["id"], len(answer)))

    dataset.write_jsonl(out_path, answers)
    print("[完成] 首答写入 %s（%d 条，口径 %s）" % (out_path, len(answers), prompt_mode))
    return answers


def _lock_digest(rows, prompt_mode):
    """哈希覆盖首答与提示口径，防止锁定后把 runtime 改成 blind。

    每行里的 known_facts_given 也随 answers 一起进哈希。
    """
    payload = json.dumps({"prompt_mode": prompt_mode, "answers": rows},
                         ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def lock(answers_path, out_path=None, force=False, blind_path="", *, independent=False):
    answers_path = Path(answers_path)
    blind_file = (Path(blind_path) if blind_path
                  else answers_path.with_name("blind_questions_v1.jsonl"))
    blind_by_id = None
    if blind_file.is_file():
        blind = dataset.read_jsonl(blind_file)
        blind_by_id = {str(item.get("id") or ""): item for item in blind}
        if not blind or "" in blind_by_id or len(blind_by_id) != len(blind):
            raise EvalError("题面为空或题号有重复、缺失：%s" % blind_file)
    elif blind_path or independent:
        raise EvalError("题面文件不存在：%s" % blind_file)
    count = len(blind_by_id) if independent else 40
    rows = dataset.read_jsonl(answers_path)
    if len(rows) != count:
        raise EvalError("首答应为 %d 条，实际 %d" % (count, len(rows)))
    ids = [row.get("id") for row in rows]
    if not all(ids) or len(set(ids)) != count:
        raise EvalError("首答 id 有重复或缺失")
    for row in rows:
        if not str(row.get("answer") or "").strip():
            raise EvalError("%s 是空回答" % row.get("id"))
    missing_prompts = [str(row.get("id")) for row in rows
                       if not str(row.get("prompt") or "").strip()]
    if missing_prompts:
        raise EvalError("%d 条首答没有记录题面（%s）：无法核对答的是哪组题；"
                        "请用当前版本的 run 重跑后重新 lock"
                        % (len(missing_prompts), "、".join(missing_prompts[:5])))
    modes = {str(row.get("prompt_mode") or "blind") for row in rows}
    if len(modes) != 1:
        raise EvalError("首答混用了多种提示口径：%s；只能锁定同一口径"
                        % "、".join(sorted(modes)))
    prompt_mode = modes.pop()
    if prompt_mode not in PROMPT_MODES:
        raise EvalError("首答的提示口径不合法：%r" % prompt_mode)
    fact_flags = {bool(row.get("known_facts_given")) for row in rows}
    if len(fact_flags) != 1:
        raise EvalError("首答混用了「给出已知事实」和「不给出已知事实」两种口径；只能锁定同一种")
    facts_given = fact_flags.pop()
    # 首答记录里带着本次用的 system 哈希：score 会和训练清单里的 system
    # 哈希对比，只有同一份 system 下的结果才算「训练前后可比」。
    shas = {str(row.get("system_sha256") or "") for row in rows}
    system_sha = next(iter(shas)) if len(shas) == 1 else ""
    if len(shas) > 1:
        print("[提示] 首答用了多份 system（runtime 注入逐题不同），不记录单一哈希；"
              "这种结果本来就只作界面行为对照。")
    elif not system_sha:
        print("[警告] 首答没有记录 system_sha256，无法确认它与训练 system 一致。")
    # adapter 指纹同样只信行内记录：只改顶层指纹不能把「换了权重」洗成同一份。
    adapters = {str(row.get("adapter_sha256") or "") for row in rows}
    if len(adapters) > 1:
        raise EvalError("首答混用了多个 adapter 指纹：只能锁定同一份权重下的回答")
    adapter_sha = adapters.pop()
    if not adapter_sha:
        print("[警告] 首答没有记录 adapter 指纹，无法证明这批回答出自训练后的权重；"
              "run 时加 --adapter <训练输出目录>/adapter。")
    # model / endpoint 与其它四种字段一样，是「同一批」的定义之一：35 条本地
    # Qwen + 5 条云端 deepseek 拼成 40 条时，报告里的 model 只是展示，不能验收。
    model = single_field(rows, "model", "model")
    endpoint = single_field(rows, "endpoint", "endpoint")
    if not model or not endpoint:
        raise EvalError("首答没有记录 model/endpoint：无法证明这批回答来自同一个模型；"
                        "请用当前版本的 run（会自动记录）重跑后再 lock")
    # 题面必须和盲评问题文件逐条一致：id 相同、问法被改过的另一份 40 题文件
    # 不能让「答的是另一组题」混过验收。没有同目录问题文件时留给 score 按封存
    # 文件核对。
    if blind_by_id is not None:
        if set(blind_by_id) != {str(row.get("id")) for row in rows}:
            raise EvalError("首答题号与盲评问题文件 %s 不一致：不能锁定不同组的题"
                            % blind_file)
        mismatched = sorted(
            str(row.get("id")) for row in rows
            if str(row.get("prompt") or "")
            != str((blind_by_id[str(row.get("id"))] or {}).get("prompt") or ""))
        if mismatched:
            raise EvalError("首答题面与盲评问题文件 %s 有 %d 题不一致（%s）："
                            "这批回答答的不是这组题，请用 prepare 生成的 "
                            "blind_questions_v1.jsonl 重跑 run"
                            % (blind_file, len(mismatched), "、".join(mismatched[:5])))
        print("[核对] 首答题面与 %s 的 %d 题逐条一致" % (blind_file, len(blind_by_id)))
    else:
        print("[提示] 没找到同目录的 blind_questions_v1.jsonl：题面一致性留到 "
              "score 时按封存文件逐条核对。")
    questions_fp = questions_fingerprint(rows)
    digest = _lock_digest(rows, prompt_mode)
    out = Path(out_path or answers_path.with_name(answers_path.stem + ".locked.json"))
    if out.exists() and not force:
        raise EvalError("%s 已存在；确认要覆盖时加 --force" % out)
    dataset.write_json(out, {
        "count": len(rows),
        "sha256": digest,
        "hash_covers": "prompt_mode+answers",
        "prompt_mode": prompt_mode,
        "known_facts_given": facts_given,
        "system_sha256": system_sha,
        "adapter_sha256": adapter_sha,
        "model": model,
        "endpoint": endpoint,
        "questions_sha256": questions_fp,
        "locked_at": now(),
        "answers": rows,
    })
    print("[已锁定] %d 条，口径 %s，已知事实 %s，system %s，adapter %s，model %s，sha256=%s"
          % (len(rows), prompt_mode, "已给出" if facts_given else "未给出",
             (system_sha[:16] or "未记录"), (adapter_sha[:16] or "未记录"),
             model, digest[:16]))
    print("[题面] questions_sha256=%s（评分时会和封存题面逐条核对）" % questions_fp[:16])
    if prompt_mode != "blind":
        print("[警告] 锁定的是 runtime 口径：角色故事原文已随提示进入模型，"
              "该结果不能当作盲评通过。")
    if facts_given:
        print("[警告] 锁定的是 --with-facts 口径：已知事实就是答案要点，"
              "该结果只能用于语气对照，不能当作验收通过。")
    print("[下一步] 现在才可打开封存原文并评分：%s" % out)
    return digest


# 只有真人评审能进验收。机器评审文件（persona_llm_review.py）会写
# mode=machine-review，即使随便补两个名字也不能满足「两名评审」。
HUMAN_REVIEW_MODE = "human"


def _review_attestation(data, path):
    """读取并校验评审表的来源声明。

    验收口径要求：mode=human、independent=true、participated_in_tuning=false。
    旧模板没有这三个字段，必须重新生成评审表，不能默认当成真人。
    """
    if not isinstance(data, dict):
        raise EvalError("%s 是旧式列表评审表，缺少 mode/independent/"
                        "participated_in_tuning；请用当前 prepare 重新生成模板"
                        % path)
    mode = str(data.get("mode") or "").strip().lower()
    if mode != HUMAN_REVIEW_MODE:
        raise EvalError(
            "评审 %s 的来源不是真人（mode=%r）：验收只接受 mode=human，"
            "机器评审只能作为诊断，不能计入两名评审"
            % (path, data.get("mode")))
    if data.get("independent") is not True:
        raise EvalError("评审 %s 没有声明 independent=true：评审必须独立完成" % path)
    if data.get("participated_in_tuning") is not False:
        raise EvalError("评审 %s 声明 participated_in_tuning=false 才有效："
                        "参与调参的人不能当本组验收评审" % path)
    if str(data.get("model") or "").strip():
        raise EvalError("评审 %s 带有 model 字段（%r）：这是机器评审的标记，"
                        "不能计入真人评审" % (path, data.get("model")))
    return {
        "mode": mode,
        "independent": True,
        "participated_in_tuning": False,
    }


def _load_reviews(paths, *, require_human=False):
    reviews = []
    for path in paths:
        data = dataset.read_json(path)
        attestation = None
        if require_human:
            attestation = _review_attestation(data, path)
        if isinstance(data, list):
            items = data
            name = Path(path).stem
        else:
            items = data.get("items")
            name = data.get("reviewer") or Path(path).stem
        if not isinstance(items, list):
            raise EvalError("%s 缺少 items" % path)
        by_id = {}
        for item in items:
            rid = item.get("id")
            if not rid or rid in by_id:
                raise EvalError("%s 的 id 重复或缺失：%r" % (path, rid))
            by_id[rid] = item
        reviews.append({"name": name, "items": by_id,
                        "attestation": attestation})
    if len(reviews) < 2:
        raise EvalError("至少需要两名评审")
    return reviews


def verify_locked_answers(locked, *, count=None):
    answers = locked.get("answers") if isinstance(locked, dict) else None
    if not isinstance(answers, list) or not answers or any(not isinstance(row, dict) for row in answers):
        raise EvalError("锁定文件缺少首答记录")
    if locked.get("count") != len(answers) or (count is not None and len(answers) != count):
        raise EvalError("锁定文件的首答条数不一致" if count is None else "锁定文件不是 %d 条首答" % count)
    prompt_mode = locked.get("prompt_mode") or "blind"
    if locked.get("hash_covers") == "prompt_mode+answers":
        digest = _lock_digest(answers, prompt_mode)
    else:  # 旧锁定文件只哈希首答，仍按原方式复核
        payload = json.dumps(answers, ensure_ascii=False, sort_keys=True).encode("utf-8")
        digest = hashlib.sha256(payload).hexdigest()
    if digest != locked.get("sha256"):
        raise EvalError("锁定文件的哈希不一致，首答或提示口径可能被改动")
    return answers


def score(locked_path, sealed_path, review_paths, out_path=None, train_manifest="",
          ab_preferences="", run_meta="", *, terms_path=None):
    train_manifest = str(train_manifest or "")
    ab_preferences = str(ab_preferences or "")
    run_meta = str(run_meta or "")
    locked = dataset.read_json(locked_path)
    answers = verify_locked_answers(locked, count=40)
    digest = locked["sha256"]
    prompt_mode = locked.get("prompt_mode") or "blind"
    # 顶层 known_facts_given 不在哈希里，必须和已哈希的首答记录对上，
    # 否则锁定后把它从 true 改成 false 就能把语气对照洗成“验收”。
    row_facts = {bool(row.get("known_facts_given")) for row in answers}
    if len(row_facts) != 1:
        raise EvalError("锁定文件里的首答混用了「给出已知事实」和「不给出已知事实」两种口径")
    facts_given = bool(locked.get("known_facts_given", False))
    if row_facts.pop() != facts_given:
        raise EvalError("锁定文件的 known_facts_given 与首答记录不一致，可能被改动")

    # system 哈希同样只存在行内（已进哈希），顶层只是副本，必须核对，
    # 否则锁定后改顶层哈希就能把「换了 system」洗成同一份。
    row_shas = {str(row.get("system_sha256") or "") for row in answers}
    if len(row_shas) == 1:
        system_sha = next(iter(row_shas))
        if system_sha and system_sha != str(locked.get("system_sha256") or ""):
            raise EvalError("锁定文件的 system_sha256 与首答记录不一致，可能被改动")
    else:
        # runtime 注入逐题不同，本来就没有单一 system；照常出报告，
        # 只是不可能满足验收条件。
        system_sha = ""

    # adapter 指纹同理：行内值已进锁哈希，顶层只是副本；不一致就是被改过。
    row_adapters = {str(row.get("adapter_sha256") or "") for row in answers}
    if len(row_adapters) != 1:
        raise EvalError("锁定文件里的首答混用了多个 adapter 指纹，无法归因到同一份权重")
    adapter_sha = row_adapters.pop()
    if adapter_sha != str(locked.get("adapter_sha256") or ""):
        raise EvalError("锁定文件的 adapter_sha256 与首答记录不一致，可能被改动")
    # model / endpoint 同理：行内混批就是无效输入，顶层只是副本，必须与行内一致。
    # 没有记录时不能假设「都是一样的」：报告里的 model 必须能证明这批回答的出处。
    model = single_field(answers, "model", "model")
    endpoint = single_field(answers, "endpoint", "endpoint")
    if not model or not endpoint:
        raise EvalError("锁定文件里的首答没有记录 model/endpoint（旧格式）："
                        "请用当前版本的 run 重跑后重新 lock")
    for key, actual in (("model", model), ("endpoint", endpoint)):
        if key not in locked:
            raise EvalError("锁定文件没有记录 %s（旧格式）：请重新 lock" % key)
        if str(locked.get(key) or "") != actual:
            raise EvalError("锁定文件的 %s 与首答记录不一致，可能被改动" % key)
    answers_fp = answers_fingerprint(answers)
    questions_fp = questions_fingerprint(answers)

    sealed = dataset.read_json(sealed_path)
    reviews = _load_reviews(review_paths, require_human=True)
    answer_by_id = {row["id"]: row for row in answers}
    if len(answer_by_id) != 40:
        raise EvalError("首答 id 不唯一")
    terms_report = audit_terms(answers, EXACT_TERMS_FILE)
    extra_terms = (audit_terms(answers, terms_path) if terms_path
                   and Path(terms_path).resolve() != EXACT_TERMS_FILE.resolve() else None)

    all_ids = set(answer_by_id)
    missing_sealed = all_ids - set(sealed)
    if missing_sealed:
        raise EvalError("封存原文缺 %d 题：%s" % (len(missing_sealed), ", ".join(sorted(missing_sealed))))
    # 题面逐条比对：id 只能证明题号齐全，不能证明「答的是这 40 题」。封存文件
    # 在 lock 之后才打开，是评分侧能拿到的最权威题面；对不上说明 run 用了另一份
    # 40 题文件（改过问法），报告的事实/人设得分就不能算作这组题的验收。
    sealed_prompts = {}
    for rid in all_ids:
        stored = str((sealed[rid] or {}).get("prompt") or "")
        if not stored.strip():
            raise EvalError("封存文件 %s 没有题面（旧格式）：请重新运行 prepare，"
                            "再用新封存文件评分" % sealed_path)
        sealed_prompts[rid] = stored
    mismatched = sorted(rid for rid in all_ids
                        if str(answer_by_id[rid].get("prompt") or "")
                        != sealed_prompts[rid])
    if mismatched:
        raise EvalError("首答题面与封存题面有 %d 题不一致（%s）：这 40 条答的不是"
                        "这批题，事实/人设得分不能算作本组验收；请把 --blind 指回 "
                        "prepare 生成的 blind_questions_v1.jsonl 后重跑 run"
                        % (len(mismatched), "、".join(mismatched[:5])))
    if "questions_sha256" not in locked:
        raise EvalError("锁定文件没有记录题面指纹（旧格式）：请重新 lock")
    if questions_fp != str(locked.get("questions_sha256") or ""):
        raise EvalError("锁定文件的题面指纹与首答记录不一致，可能被改动")
    names = [review["name"] for review in reviews]
    if len(set(names)) != len(names):
        raise EvalError("评审名重复：%s" % ", ".join(names))
    # 关键题以封存文件为准，不依赖专名清单：H10 这类没有专名条目的题
    # 同样会被纳入关键事实核对，避免「不在 terms 文件里就不算关键」。
    critical_ids = {rid for rid in all_ids
                    if bool((sealed.get(rid) or {}).get("critical"))}
    review_attestations = {
        review["name"]: review["attestation"] for review in reviews
    }

    # preference 的来源只有一个：ab → ab-score 的解盲结果。评审在评分表里
    # 自填 new/old 时必须先知道哪份是新版，那不是盲听；只有带
    # --ab-preferences 的结果才算验收。
    ab_doc = None
    ab_by_id = {}
    if ab_preferences:
        ab_doc = dataset.read_json(ab_preferences)
        if not isinstance(ab_doc, dict):
            raise EvalError("%s 不是 JSON 对象" % ab_preferences)
        entries = ab_doc.get("preferences") or []
        if not isinstance(entries, list):
            raise EvalError("%s 的 preferences 应为列表" % ab_preferences)
        for entry in entries:
            if not isinstance(entry, dict):
                raise EvalError("%s 的 preferences 含非对象条目" % ab_preferences)
            rid = entry.get("id")
            if not rid or rid in ab_by_id:
                raise EvalError("%s 的 id 重复或缺失" % ab_preferences)
            ab_by_id[rid] = entry
        missing_ab = all_ids - set(ab_by_id)
        extra_ab = set(ab_by_id) - all_ids
        if missing_ab or extra_ab:
            raise EvalError("A/B 解盲文件缺 %d 题、多 %d 题"
                            % (len(missing_ab), len(extra_ab)))
        ab_names = [str(name) for name in (ab_doc.get("reviewers") or [])]
        if set(ab_names) != set(names):
            raise EvalError("A/B 解盲的评审名（%s）与评分评审名（%s）不一致；"
                            "两边要用同一组 reviewer 名字"
                            % ("、".join(ab_names) or "空", "、".join(names)))
        for rid, entry in ab_by_id.items():
            votes = entry.get("votes") or {}
            if set(votes) != set(names):
                raise EvalError("A/B 解盲 %s 的 votes 与评审名不一致" % rid)
            for value in votes.values():
                if value not in ("new", "old", "tie"):
                    raise EvalError("A/B 解盲 %s 的偏好值不合法：%r" % (rid, value))

    # A/B 偏好必须来自「这批首答」的新版侧，而不是另一次运行的回答：否则
    # 可以拿 runtime 口径的答案当新版去赢盲听，再用 blind 首答算事实/人设。
    # 两侧口径/source 也要一致，否则新旧差异不能只归因于模型。
    ab_aligned = None
    ab_problems = []
    if ab_doc is not None:
        sides = ab_doc.get("sides") if isinstance(ab_doc.get("sides"), dict) else {}
        new_side = sides.get("new") if isinstance(sides.get("new"), dict) else None
        old_side = sides.get("old") if isinstance(sides.get("old"), dict) else None
        if not new_side or not old_side:
            ab_aligned = False
            ab_problems.append("A/B 解盲文件没有两侧来源指纹（旧格式或被人删改）："
                               "请用当前版本重跑 ab 与 ab-score")
        else:
            if str(new_side.get("answers_sha256") or "") != answers_fp:
                ab_problems.append("A/B 的「新版」一侧不是这批锁定首答（回答指纹不符）："
                                   "先 lock 这批回答，再用同一个文件跑 ab")
            if str(new_side.get("prompt_mode") or "") != prompt_mode:
                ab_problems.append("A/B 的「新版」提示口径是 %r，锁定首答是 %r"
                                   % (new_side.get("prompt_mode"), prompt_mode))
            if str(new_side.get("system_sha256") or "") != system_sha:
                ab_problems.append("A/B 的「新版」system 与锁定首答不是同一份")
            if str(new_side.get("adapter_sha256") or "") != adapter_sha:
                ab_problems.append("A/B 的「新版」adapter 与锁定首答不是同一份权重")
            if str(new_side.get("model") or "") != model:
                ab_problems.append("A/B 的「新版」model（%r）与锁定首答（%r）不一致"
                                   % (new_side.get("model"), model))
            if str(new_side.get("endpoint") or "") != endpoint:
                ab_problems.append("A/B 的「新版」endpoint（%r）与锁定首答（%r）不一致"
                                   % (new_side.get("endpoint"), endpoint))
            if bool(new_side.get("known_facts_given")) != facts_given:
                ab_problems.append("A/B 的「新版」是否给出已知事实与锁定首答不一致")
            if str(old_side.get("prompt_mode") or "") != str(new_side.get("prompt_mode") or ""):
                ab_problems.append("A/B 两侧提示口径不同，新旧差异不能只归因于模型")
            if str(old_side.get("system_sha256") or "") != str(new_side.get("system_sha256") or ""):
                ab_problems.append("A/B 两侧 system 不同，新旧差异不能只归因于模型")
            if bool(old_side.get("known_facts_given")) != bool(new_side.get("known_facts_given")):
                ab_problems.append("A/B 两侧对已知事实的处理不同，新旧差异不能只归因于模型")
            # 两侧只允许 adapter 不同。旧版一侧换成云端模型时，new_wins 里混入了
            # 「换基座」，不是训练效果；endpoint 不同也无法确认背后是同一份基座。
            if str(old_side.get("model") or "") != str(new_side.get("model") or ""):
                ab_problems.append(
                    "A/B 两侧 model 不同（旧版 %r、新版 %r）：新旧差异混入了换基座模型，"
                    "不能归因于训练；旧版一侧应使用同一基座在训练前回答"
                    % (old_side.get("model") or "未记录",
                       new_side.get("model") or "未记录"))
            if str(old_side.get("endpoint") or "") != str(new_side.get("endpoint") or ""):
                ab_problems.append(
                    "A/B 两侧 endpoint 不同（旧版 %r、新版 %r）：无法确认两侧由同一服务上的"
                    "同一基座回答"
                    % (old_side.get("endpoint") or "未记录",
                       new_side.get("endpoint") or "未记录"))
            # 两侧同权重时，new_wins 只是采样噪声；A/B 的「前后」根本不成立。
            old_adapter = str(old_side.get("adapter_sha256") or "")
            new_adapter = str(new_side.get("adapter_sha256") or "")
            if old_adapter == new_adapter:
                ab_problems.append(
                    "A/B 两侧的 adapter 指纹相同（%s）：新旧用的是同一份权重，"
                    "偏好不能归因于训练；旧版一侧应使用训练前基座或另一份 adapter"
                    % (new_adapter or "未提供"))
            ab_aligned = not ab_problems

    manual_preference = 0
    for review in reviews:
        missing = all_ids - set(review["items"])
        extra = set(review["items"]) - all_ids
        if missing or extra:
            raise EvalError("评审 %s 缺 %d 题、多 %d 题" % (review["name"], len(missing), len(extra)))
        for rid, item in review["items"].items():
            for key in ("fact_pass", "persona_pass"):
                if not isinstance(item.get(key), bool):
                    raise EvalError("评审 %s 的 %s 缺少布尔 %s" % (review["name"], rid, key))
            if ab_doc is None:
                if item.get("preference") is None:
                    raise EvalError("评审 %s 的 %s 没有偏好：先跑 ab 和 ab-score，"
                                    "再用 score --ab-preferences 计分；不要手填 new/old"
                                    % (review["name"], rid))
                if item.get("preference") not in ("new", "old", "tie"):
                    raise EvalError("评审 %s 的 %s preference 不合法" % (review["name"], rid))
            elif item.get("preference") is not None:
                if item.get("preference") not in ("new", "old", "tie"):
                    raise EvalError("评审 %s 的 %s preference 不合法" % (review["name"], rid))
                manual_preference += 1
            if not isinstance(item.get("critical"), bool):
                raise EvalError("评审 %s 的 %s critical 必须是布尔" % (review["name"], rid))
    if ab_doc is not None and manual_preference:
        print("[提示] 已用 A/B 解盲结果计偏好；评分表里 %d 处自填 preference 被忽略。"
              % manual_preference)

    by_category = {}
    items = []
    disagreements = []
    both_pass = 0
    new_wins = 0
    critical_count = 0
    failed_critical_facts = []
    for rid in sorted(all_ids):
        meta = sealed[rid]
        judgments = [(review["name"], review["items"][rid]) for review in reviews]
        pass_votes = [bool(j["fact_pass"] and j["persona_pass"]) for _, j in judgments]
        if ab_doc is None:
            pref_votes = [j["preference"] for _, j in judgments]
        else:
            votes = ab_by_id[rid]["votes"]
            pref_votes = [votes[review["name"]] for review in reviews]
        item_pass = all(pass_votes)
        item_new = all(value == "new" for value in pref_votes)
        fact_pass = all(j["fact_pass"] for _, j in judgments)
        if rid in critical_ids and not fact_pass:
            failed_critical_facts.append(rid)
        critical = any(j["critical"] for _, j in judgments) or (meta["critical"] and not fact_pass)
        both_pass += int(item_pass)
        new_wins += int(item_new)
        critical_count += int(critical)

        category = meta["category"]
        bucket = by_category.setdefault(category, {"both_pass": 0, "new_wins": 0, "critical": 0, "total": 0})
        bucket["total"] += 1
        bucket["both_pass"] += int(item_pass)
        bucket["new_wins"] += int(item_new)
        bucket["critical"] += int(critical)

        if len(set(pass_votes)) > 1 or len(set(pref_votes)) > 1 or len(set(j["critical"] for _, j in judgments)) > 1:
            disagreements.append({
                "id": rid,
                "fact_pass": [j["fact_pass"] for _, j in judgments],
                "persona_pass": [j["persona_pass"] for _, j in judgments],
                "preference": pref_votes,
                "critical": [j["critical"] for _, j in judgments],
            })

        items.append({
            "id": rid,
            "category": category,
            "both_pass": item_pass,
            "new_win": item_new,
            "critical": critical,
            "reviews": {review["name"]: review["items"][rid] for review in reviews},
            "references": meta["references"],
            "must_not_claim": meta["must_not_claim"],
            "rubric": meta["rubric"],
        })

    passed = (both_pass >= THRESHOLDS["both_pass"]
              and new_wins >= THRESHOLDS["new_wins"]
              and critical_count <= THRESHOLDS["critical"]
              and not failed_critical_facts
              and terms_report["passed"] and (extra_terms is None or extra_terms["passed"]))
    prompt_mode = locked.get("prompt_mode") or "blind"

    # 训练与盲评必须是同一份 system，否则「训练前后」的差异分不清是模型变了
    # 还是提示变了。锚点是 build 清单里记录的 system.sha256。
    train_system_sha = ""
    system_aligned = None
    train_official = {}
    if train_manifest:
        manifest = dataset.read_json(train_manifest)
        train_system_sha = str((manifest.get("system") or {}).get("sha256") or "")
        official = manifest.get("official") or {}
        train_official = {
            "rows": official.get("rows"),
            "chars": official.get("chars"),
            "story_sections": official.get("story_sections"),
            "world_entries": official.get("world_entries"),
            "paraphrased_references": official.get("paraphrased_references"),
            "prompt_hits": (official.get("audit") or {}).get("prompt_hits"),
            "verbatim_reference_hits": (official.get("audit") or {}).get("verbatim_reference_hits"),
            "exposed_questions": (official.get("audit") or {}).get("exposed_questions"),
            "note": ("官方知识以续写文本进入训练；paraphrased_references 是"
                     "为避开封存参考原句而做的定向改写条数；exposed_questions "
                     "记录存在文字重合的题数。完整参考原文命中会阻止验收。"),
        }
        if not train_system_sha:
            raise EvalError("%s 没有记录 system.sha256，无法核对训练与盲评的 system"
                            % train_manifest)
        system_aligned = bool(system_sha) and system_sha == train_system_sha

    # 「官方知识真的进了训练、掩码真的开了」不能靠清单里的预期值，要看训练
    # 脚本留下的 run_meta.json（completed、实际条数、掩码开关、adapter 哈希）。
    train_run = {}
    train_run_ok = None
    if run_meta:
        train_run = check_training(run_meta, train_manifest)
        train_run_ok = train_run["ok"]

    # 首答还必须绑定到这次训练产出的 adapter：锁定文件里没有指纹，或与
    # run_meta 记录的不是同一份，就不能声称「这批判答来自这次训练」。
    train_adapter_sha = ""
    adapter_aligned = None
    if run_meta:
        train_adapter_sha = str((train_run.get("values") or {}).get("adapter_sha256") or "")
        adapter_aligned = bool(adapter_sha) and adapter_sha == train_adapter_sha

    # 「完整世界观」目前不成立：训练只含清单登记的角色故事节数与世界观条目数。
    # 把它写成报告字段，避免通过验收后被误读成「完整剧情/世界观已进权重」。
    knowledge_scope = {}
    if train_manifest:
        knowledge_scope = {
            "character_story_sections": train_official.get("story_sections"),
            "world_lore_entries": train_official.get("world_entries"),
            "official_rows": train_official.get("rows"),
            "note": ("只覆盖清单登记的角色故事节数与世界观条目数；来源清单 "
                     "sources_v1.json 自述不是完整世界观数据库，本报告不构成"
                     "「完整世界观已训练」的证明。"),
        }

    ab_given = ab_doc is not None
    acceptance_valid = (prompt_mode == "blind" and not facts_given
                        and system_aligned is True and ab_given
                        and ab_aligned is True
                        and train_run_ok is True
                        and adapter_aligned is True)
    report = {
        "generated_at": now(),
        "thresholds": THRESHOLDS,
        "prompt_mode": prompt_mode,
        "known_facts_given": facts_given,
        "system_sha256": system_sha,
        "train_system_sha256": train_system_sha,
        "train_manifest": train_manifest,
        "train_official": train_official,
        "knowledge_scope": knowledge_scope,
        "system_aligned": system_aligned,
        "answers_sha256": answers_fp,
        "questions_sha256": questions_fp,
        "answers_model": model,
        "answers_endpoint": endpoint,
        "adapter_sha256": adapter_sha,
        "train_adapter_sha256": train_adapter_sha,
        "adapter_aligned": adapter_aligned,
        "train_run_meta": run_meta,
        "train_run_ok": train_run_ok,
        "train_run": train_run,
        "ab_preferences": dataset.relpath(ab_preferences) if ab_preferences else "",
        "ab_counts": (ab_doc.get("counts") if ab_doc is not None else None),
        "ab_aligned": ab_aligned,
        "ab_problems": ab_problems,
        "ab_sources": (ab_doc.get("sides") if ab_doc is not None else None),
        "acceptance_requirements": ("blind 口径 + 未给 known_facts + 盲听 A/B 经 ab-score 解盲 +"
                                    "A/B 新版侧就是这批锁定首答且两侧口径一致、权重不同、"
                                    "model/endpoint 相同 +"
                                    "首答题面与封存题面逐条一致 +"
                                    "整批首答来自同一个 model/endpoint +"
                                    "盲评 system 与训练清单 system 的 sha256 一致 +"
                                    "首答 adapter 指纹与 run_meta 记录的训练 adapter 一致 +"
                                    "关键题事实、专名和已配置关系全部通过 +"
                                    "两名未参与调参的独立真人评审 +"
                                    "训练实际读的输入文件哈希与清单一致 +"
                                    "run_meta 证明官方知识进训练且回答段掩码开启"),
        "acceptance_valid": acceptance_valid,
        "counts": {
            "both_pass": both_pass,
            "new_wins": new_wins,
            "critical": critical_count,
            "total": len(items),
        },
        "by_category": by_category,
        "passed": passed and acceptance_valid,
        "exact_terms": terms_report,
        "extra_terms": extra_terms,
        "review_attestations": review_attestations,
        "critical_facts": {"checked": len(critical_ids), "passed": not failed_critical_facts,
                           "failed_ids": failed_critical_facts,
                           "source": "sealed.critical"},
        "review_source_gate": ("评审表必须是 mode=human、independent=true、"
                               "participated_in_tuning=false；机器评审在入口即被拒绝"),
        "disagreements": disagreements,
        "items": items,
    }
    out = Path(out_path or Path(locked_path).with_name("report_v1.json"))
    dataset.write_json(out, report)

    print("[结果] 双人事实+人设通过 %d/40（门槛 %d）" % (both_pass, THRESHOLDS["both_pass"]))
    print("[结果] 双人判新版更好 %d/40（门槛 %d）" % (new_wins, THRESHOLDS["new_wins"]))
    print("[结果] 关键剧情矛盾 %d（门槛 %d）" % (critical_count, THRESHOLDS["critical"]))
    print("[评审] 真人来源：%s"
          % "、".join("%s(mode=human, independent=true, 未参与调参)" % name
                      for name in names))
    print("[事实] %d/%d 道关键题由全部评审核对通过" %
          (len(critical_ids) - len(failed_critical_facts), len(critical_ids)))
    if failed_critical_facts:
        print("[事实失败] %s" % "、".join(failed_critical_facts))
    print_terms(terms_report)
    if extra_terms is not None:
        print_terms(extra_terms)
    print("[口径] %s，已知事实%s，system %s"
          % (prompt_mode, "已给出" if facts_given else "未给出",
             "与训练一致" if system_aligned is True
             else "与训练不一致" if system_aligned is False
             else "未核对（没给 --train-manifest）"))
    print("[盲听] A/B 解盲：%s"
          % ("已提供，new_wins 来自两名评审的盲选" if ab_given
             else "未提供，new_wins 只能来自评分表自填的 new/old（不算盲听）"))
    print("[盲听] A/B 来源：%s"
          % ("新版一侧就是这批锁定首答，两侧口径一致" if ab_aligned is True
             else "来源对不上（见报告 ab_problems）" if ab_aligned is False
             else "未提供解盲文件，无从核对"))
    print("[权重] adapter：%s"
          % ("锁定首答与 run_meta 记录的训练 adapter 是同一份" if adapter_aligned is True
             else "不一致（见报告 adapter_aligned）" if adapter_aligned is False
             else "未核对（没给 --run-meta）"))
    print("[回答] model %s，endpoint %s，回答指纹 %s，题面指纹 %s"
          % (report["answers_model"] or "未记录", report["answers_endpoint"] or "未记录",
             answers_fp[:16], questions_fp[:16]))
    if knowledge_scope:
        print("[范围] 训练知识：角色故事 %s 节 + 世界观 %s 条；只覆盖清单登记项，"
              "不等于完整世界观"
              % (knowledge_scope.get("character_story_sections") or "未记录",
                 knowledge_scope.get("world_lore_entries") or "未记录"))
    print("[训练] run_meta：%s"
          % ("已提供，口径与清单一致" if train_run_ok is True
             else "已提供，口径不符（见报告 train_run.problems）" if train_run_ok is False
             else "未提供；无法确认这次训练真的包含官方知识、回答段掩码是否开启"))
    if not acceptance_valid:
        if prompt_mode != "blind":
            print("[警告] runtime 注入把角色故事原文带进了提示，这些段落是部分封存题的参考来源；"
                  "本次不计为盲评通过。重跑请去掉 --prompt-mode runtime。")
        if facts_given:
            print("[警告] 本轮把已知事实（答案要点）发给了模型，只作语气对照；"
                  "验收请去掉 --with-facts 重跑。")
        if not ab_given:
            print("[警告] 没有 --ab-preferences：new_wins 用的是评分表里自填的 new/old，"
                  "评审必须先知道哪份是新版；请先跑 ab 与 ab-score 解盲，"
                  "再带 --ab-preferences 计分。")
        elif ab_aligned is False:
            for problem in ab_problems:
                print("[警告] A/B 来源不符：%s" % problem)
        if system_aligned is False:
            print("[警告] 盲评 system 与训练清单记录的 system 不是同一份；"
                  "盲评请用清单中 system.path 对应的文件，或重新训练后再评。")
        if system_aligned is None:
            print("[警告] 没有提供 --train-manifest，无法确认盲评与训练用的是同一份 system；"
                  "该结果不构成验收，验收请加 "
                  "--train-manifest work/persona-20261112/build/manifest_v1.json。")
        if train_run_ok is None:
            print("[警告] 没有提供 --run-meta，无法确认这次训练真的包含官方角色故事/世界观、"
                  "回答段掩码是否开启；该结果不构成验收，验收请加 "
                  "--run-meta H:\\ai\\out\\persona-v1\\run_meta.json。")
        elif train_run_ok is False:
            for problem in train_run.get("problems") or []:
                print("[警告] 训练口径不符：%s" % problem)
        if adapter_aligned is False:
            print("[警告] 锁定首答没有记录 adapter 指纹，或与 run_meta 记录的训练 adapter 不是"
                  "同一份；无法证明这批回答出自这次训练。run 时加 --adapter "
                  "<训练输出目录>/adapter 后重新 lock。")
    print("[结果] %s" % ("通过" if report["passed"] else "未通过"))
    print("[报告] %s" % out)
    return 0 if report["passed"] else 1


def ab(new_path, old_path, out_dir, seed=20261112):
    new_rows = dataset.read_jsonl(new_path)
    old_rows = dataset.read_jsonl(old_path)
    new_by_id = {row["id"]: row for row in new_rows}
    old_by_id = {row["id"]: row for row in old_rows}
    if set(new_by_id) != set(old_by_id):
        raise EvalError("新旧回答的题目集合不一致")
    if len(new_by_id) != 40:
        raise EvalError("A/B 对比应为 40 条")
    new_facts = {bool(row.get("known_facts_given")) for row in new_rows}
    old_facts = {bool(row.get("known_facts_given")) for row in old_rows}
    if new_facts != old_facts:
        print("[警告] 新旧回答对 known_facts 的处理不一致（new=%s，old=%s）；"
              "A/B 偏好不能只归因于模型变化。"
              % ("给了事实" if True in new_facts else "没给事实",
                 "给了事实" if True in old_facts else "没给事实"))

    # 把两侧的来源条件封存进 ab_key：回答指纹固定「哪批文字」，prompt_mode /
    # system / adapter 固定「什么条件」。score 用它核对「A/B 里的新版就是这批
    # 锁定首答」，避免 A/B 用另一次运行（例如 runtime 口径）的答案去赢盲听。
    sides = {"new": answers_side(new_path, new_rows), "old": answers_side(old_path, old_rows)}
    if sides["new"].get("adapter_sha256") == sides["old"].get("adapter_sha256"):
        print("[警告] A/B 两侧 adapter 指纹相同（%s）：这是同一份权重的两次采样，"
              "偏好不能归因于训练；score 会拒绝这种 A/B。"
              % (sides["new"].get("adapter_sha256") or "未提供"))
    if (str(sides["new"].get("model") or "") != str(sides["old"].get("model") or "")
            or str(sides["new"].get("endpoint") or "") != str(sides["old"].get("endpoint") or "")):
        print("[警告] A/B 两侧 model/endpoint 不同（旧版 %s @ %s，新版 %s @ %s）："
              "新旧差异混入了换基座或换服务，不是训练效果；score 会拒绝这种 A/B。"
              % (sides["old"].get("model") or "未记录",
                 sides["old"].get("endpoint") or "未记录",
                 sides["new"].get("model") or "未记录",
                 sides["new"].get("endpoint") or "未记录"))

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    sheet, key = [], {}
    for rid in sorted(new_by_id):
        flip = rng.random() < 0.5
        a, b = (new_by_id[rid], old_by_id[rid]) if flip else (old_by_id[rid], new_by_id[rid])
        sheet.append({
            "id": rid,
            "prompt": new_by_id[rid].get("prompt", ""),
            "answer_a": a["answer"],
            "answer_b": b["answer"],
        })
        key[rid] = {"new": "A" if flip else "B", "old": "B" if flip else "A"}
    dataset.write_jsonl(out / "ab_sheet.jsonl", sheet)
    dataset.write_json(out / "ab_key.json", {"seed": seed, "mapping": key, "sides": sides})
    dataset.write_json(out / "ab_review_template.json", {
        "reviewer": "",
        # ab-score 与 score 共用同一套真人来源门禁。
        "mode": "human",
        "independent": True,
        "participated_in_tuning": False,
        "instructions": ("只根据 ab_sheet.jsonl 里 A/B 两份回答的整体质量填 prefer："
                         "A、B 或 tie。不要打开 ab_key.json，也不要猜哪份是新版。"
                         "新旧偏好由 ab-score 解盲，score 只认解盲结果。"),
        "items": [{"id": rid, "prefer": None, "note": ""} for rid in sorted(new_by_id)],
    })
    print("[完成] A/B 盲评表：%s" % (out / "ab_sheet.jsonl"))
    print("[封存] 映射：%s（评审完成前不要打开）" % (out / "ab_key.json"))
    print("[下一步] 两名评审各填一份 prefer=A/B/tie，再运行 ab-score --ab %s "
          "--reviews <评审A.json> <评审B.json>" % out)


def ab_score(ab_dir, review_paths, out_path=None):
    """把 A/B 盲听评审解盲成 score 可用的偏好文件。

    评审只看到 A/B 两槽，填 prefer=A/B/tie；本命令用封存的 ab_key.json 把
    A/B 还原成 new/old，score 再用它算 new_wins。这样「判新版更好」不需要
    评审事先知道哪份是新版，也不会出现「要填 new/old 就得先破盲」的矛盾。
    """
    ab_dir = Path(ab_dir)
    key_doc = dataset.read_json(ab_dir / "ab_key.json")
    if not isinstance(key_doc, dict):
        raise EvalError("%s 不是 JSON 对象" % (ab_dir / "ab_key.json"))
    mapping = key_doc.get("mapping") or {}
    if not isinstance(mapping, dict) or len(mapping) != 40:
        raise EvalError("ab_key.json 的映射应为 40 条，实际 %d" % len(mapping))
    # 来源指纹随解盲一起带到 ab_preferences.json：score 需要它来核对
    # 「A/B 里的新版就是这批锁定首答」。旧格式没有 sides，只能重跑 ab。
    sides = key_doc.get("sides")
    if not isinstance(sides, dict) or not all(
            isinstance(sides.get(name), dict)
            and str((sides.get(name) or {}).get("answers_sha256") or "")
            for name in ("new", "old")):
        raise EvalError("ab_key.json 没有两侧来源指纹（旧格式）：请用当前版本重跑 ab")
    reviews = _load_reviews(review_paths, require_human=True)
    names = [review["name"] for review in reviews]
    if len(set(names)) != len(names):
        raise EvalError("评审名重复：%s" % "、".join(names))

    all_ids = set(mapping)
    for review in reviews:
        missing = all_ids - set(review["items"])
        extra = set(review["items"]) - all_ids
        if missing or extra:
            raise EvalError("评审 %s 缺 %d 题、多 %d 题"
                            % (review["name"], len(missing), len(extra)))
        for rid, item in review["items"].items():
            if item.get("prefer") not in AB_PREFS:
                raise EvalError("%s 的 %s prefer 必须是 A/B/tie（旧模板的 new/old 已作废）"
                                % (review["name"], rid))

    counts = {"total": len(all_ids), "new_wins": 0, "old_wins": 0, "ties": 0, "split": 0}
    preferences = []
    for rid in sorted(all_ids):
        entry = mapping[rid]
        side = str(entry.get("new") or "") if isinstance(entry, dict) else ""
        if side not in ("A", "B"):
            raise EvalError("ab_key.json 的 %s 没有合法的 new 槽位" % rid)
        votes = {}
        for review in reviews:
            value = review["items"][rid]["prefer"]
            if value == "tie":
                votes[review["name"]] = "tie"
            elif value == side:
                votes[review["name"]] = "new"
            else:
                votes[review["name"]] = "old"
        values = list(votes.values())
        both_new = all(value == "new" for value in values)
        both_old = all(value == "old" for value in values)
        all_tie = all(value == "tie" for value in values)
        counts["new_wins"] += int(both_new)
        counts["old_wins"] += int(both_old)
        counts["ties"] += int(all_tie)
        counts["split"] += int(not (both_new or both_old or all_tie))
        preferences.append({"id": rid, "new_side": side, "votes": votes,
                            "both_new": both_new})

    report = {
        "generated_at": now(),
        "ab_dir": dataset.relpath(ab_dir),
        "reviewers": names,
        "sides": sides,
        "counts": counts,
        "preferences": preferences,
    }
    out = Path(out_path or (ab_dir / "ab_preferences.json"))
    dataset.write_json(out, report)
    print("[解盲] 两名评审都判新版更好 %d/40（门槛 %d）"
          % (counts["new_wins"], THRESHOLDS["new_wins"]))
    print("[解盲] 都判旧版更好 %d、都判持平 %d、意见不一致 %d"
          % (counts["old_wins"], counts["ties"], counts["split"]))
    print("[来源] 新版回答指纹 %s（已写入解盲文件，score 会核对）"
          % (str((sides.get("new") or {}).get("answers_sha256") or "")[:16] or "未记录"))
    print("[下一步] score --ab-preferences %s" % out)
    return report


def check_runtime(samples=None):
    """把本脚本的注入复刻与 app/agent_server.py 的真实实现逐项比对。

    不只比三个 helper：整段 system 直接调用运行时的 compose_chat_system()，
    这样「顺序对不对」「有没有漏掉习惯/能力边界/唤醒词」也能被抓住。
    只做只读调用：不启动 HTTP 服务、不写数据、不调用模型。任何不一致都会
    打印第一处差异的位置和上下文，并以 1 退出。
    """
    samples = list(samples or PARITY_SAMPLES)
    app_dir = str(ROOT / "app")
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)
    try:
        import agent_server  # noqa: E402  延迟导入，避免影响其它子命令
    except Exception as exc:  # noqa: BLE001  导入失败原因直接报告
        print("[失败] 导不进 app/agent_server.py：%s" % exc, file=sys.stderr)
        print("[说明] 请用应用自己的 Python 环境运行；该命令不启动服务、不写数据。",
              file=sys.stderr)
        return 2
    if not hasattr(agent_server, "compose_chat_system"):
        print("[失败] app/agent_server.py 没有 compose_chat_system()，"
              "无法核对整段 system；请先把运行时的拼接抽成该函数。", file=sys.stderr)
        return 2

    diffs = []
    checks = 0

    def compare(label, expected, actual):
        nonlocal checks
        checks += 1
        if expected == actual:
            return
        expected, actual = str(expected), str(actual)
        index = next((i for i, (a, b) in enumerate(zip(expected, actual)) if a != b),
                     min(len(expected), len(actual)))
        diffs.append({
            "label": label,
            "expected_len": len(expected),
            "actual_len": len(actual),
            "first_diff": index,
            "expected_around": expected[max(0, index - 40):index + 80],
            "actual_around": actual[max(0, index - 40):index + 80],
        })

    compare("ruanmei_setting_text", agent_server.ruanmei_setting_text(), lore.setting_text())
    compare("music_taste_brief", agent_server.music_taste_brief(), lore.music_taste_brief())
    compare("habits_life_empty", agent_server.habits_life_empty(), lore.habits_life_empty())
    compare("load_habits", agent_server.load_habits(), lore.load_habits())
    compare("habit_sections", agent_server._habit_sections(agent_server.load_habits()),
            lore.habit_sections(lore.load_habits()))
    for sample in samples:
        one = [{"role": "user", "content": sample}]
        compare("story[%s]" % sample, agent_server.ruanmei_lore_for_prompt(sample),
                lore.story_lore(sample))
        compare("world[%s]" % sample, agent_server.world_lore_for_prompt(sample),
                lore.world_lore(sample))
        compare("habits[%s]" % sample, agent_server.habits_for_prompt(sample),
                lore.habits_for_prompt(sample))
        compare("casual_turn[%s]" % sample, agent_server.is_casual_chat_turn(sample),
                lore.is_casual_chat_turn(sample))
        compare("casual[%s]" % sample,
                agent_server.casual_reply_guidance(one, sample),
                lore.casual_reply_guidance(one, sample))
        compare("realtime[%s]" % sample, agent_server.asks_for_realtime_fact(sample),
                lore.asks_for_realtime_fact(sample))
    for text in ("亲爱的，还行。", "亲爱的，我把茶温着，你回来再喝。"):
        compare("reply_len[%s]" % text, agent_server._visible_reply_len(text),
                lore.visible_reply_len(text))
    for label, messages, user in PARITY_CASES:
        compare("compose[%s]" % label,
                agent_server.compose_chat_system(messages, user),
                lore.compose_system(messages, user)[0])

    print("[比对] %d 个样本，%d 项检查，%d 项不一致" % (len(samples), checks, len(diffs)))
    for diff in diffs:
        print("[不一致] %s（长度 %d vs %d，首个差异在第 %d 字）"
              % (diff["label"], diff["expected_len"], diff["actual_len"], diff["first_diff"]))
        print("  运行时：%r" % diff["expected_around"])
        print("  复刻：  %r" % diff["actual_around"])
    if diffs:
        print("[失败] 注入复刻已与运行时不一致；请同步 scripts/persona_lore.py 后重跑。")
        return 1
    print("[通过] 注入复刻与 app/agent_server.py 的当前实现逐字一致")
    return 0


def check_system(manifest_path, base=PERSONA_DIR, out_path=None, *, system_path=None):
    """核对计分 system：不含官方答案材料，且与训练清单是同一份。

    这是「训练时不直接给正确回答」的前置检查。返回 0 才能进训练/评分；
    返回 1 表示提示里带了官方原文或已知事实，或训练与盲评的 system 已经
    分叉（需要重新 build 并重训）；返回 2 表示训练清单还不存在，一致性
    这一半尚未核对（不能算通过）。只读训练数据、不调用模型；审计报告会
    写到 out_path（默认 eval/system_audit_v1.json）。省略 system_path 时，
    使用所选训练清单记录的提示文件。
    """
    base = Path(base)
    manifest_file = Path(manifest_path)
    manifest = dataset.read_json(manifest_file) if manifest_file.is_file() else None
    recorded_system = (manifest or {}).get("system") or {}
    if not system_path and recorded_system.get("path"):
        system_path = ROOT / recorded_system["path"]
    text = dataset.blind_system(base, system_path)
    rows, corpus = load_holdout(base)
    report = prompt_overlap_report(rows, corpus, text)
    report["system_source"] = dataset.relpath(system_path or (base / dataset.BLIND_SYSTEM_NAME))

    problems = []
    if report["official_reference_overlap"]:
        problems.append("计分 system 与 %d 道题的官方原文有逐字重合"
                        % len(report["official_reference_overlap"]))
    if report["official_fact_overlap"]:
        problems.append("计分 system 已复述 %d 道题的官方已知事实"
                        % len(report["official_fact_overlap"]))

    leak_found = bool(problems)
    report["train_manifest"] = ""
    report["train_system_sha256"] = ""
    report["system_aligned"] = None
    manifest_missing = manifest is None
    if manifest_missing:
        # 没有训练清单时，「训练 system 与计分 system 是同一份」这一半根本没被核对。
        # 不能返回 0：在 && 链或 CI 里 0 就等于通过。按「数据缺失」返回 2。
        problems.append("还没有训练清单 %s：先跑 persona_dataset.py build，"
                        "再核对训练与计分 system 是否同一份" % manifest_file)
    else:
        expected = str(recorded_system.get("sha256") or "")
        report["train_manifest"] = dataset.relpath(manifest_file)
        report["train_system_sha256"] = expected
        report["system_aligned"] = bool(expected) and expected == report["system_sha256"]
        if not expected:
            problems.append("训练清单没有记录 system.sha256，需要重新 build")
        elif not report["system_aligned"]:
            problems.append("训练用的 system 与当前计分 system 不是同一份："
                            "需要重新 build 并重训，否则训练前后不可比")

    if leak_found:
        report["status"] = "fail"
    elif manifest_missing:
        report["status"] = "no_manifest"
    elif problems:
        report["status"] = "fail"
    else:
        report["status"] = "pass"

    out = Path(out_path) if out_path else (DEFAULT_EVAL / "system_audit_v1.json")
    dataset.write_json(out, report)

    print("[计分 system] %s，%d 字，sha256=%s"
          % (report["system_source"], report["system_chars"],
             report["system_sha256"][:16]))
    print("[审计] 官方原文重合 %d 题、官方事实重合 %d 题、本机人设规则重合 %d 题"
          % (len(report["official_reference_overlap"]),
             len(report["official_fact_overlap"]),
             len(report["reference_overlap"]) - len(report["official_reference_overlap"])))
    if report["system_aligned"] is True:
        print("[对齐] 与训练清单一致：%s" % report["train_manifest"])
    print("[报告] %s" % out)
    for problem in problems:
        print("[失败] %s" % problem)
    if manifest_missing and not leak_found:
        print("[未核对] 训练清单不存在：计分 system 本身干净，但「训练与计分是同一份」"
              "没有核对；退出码 2（数据缺失），不要当作通过。")
        return 2
    if problems:
        return 1
    print("[通过] 计分 system 不含官方答案材料，且与训练 system 一致")
    return 0


_CLAUSE_SPLIT = re.compile(r"[。！？；，、：.!?;:,\n]+|(?:而是|但|然而|不过)(?=[\u4e00-\u9fff])")
_SENTENCE_SPLIT = re.compile(r"[。！？；.!?;\n]+")
_CLAUSE_PREFIX = re.compile(r"^(?:(?:其实|实际上|事实上|至于说|至于|其中|当然|而|据我所知)\s*)+")
_NEGATION = r"(?P<negative>并不是|并没有|并非|并不|不是|不曾|没有|未曾|从未|从没|绝非|并未|未|不)"
_ASSERTION = r"(?:最初|原本|一直|当时|曾经|早年|确实|当然|的确|实际|亲自|也|就|才|正|便|只)*"
_UNCERTAIN = re.compile(r"^(?:我|目前|尚|仍)?(?:无法|不能|尚未|还未|难以|不|没能)(?:确认|确定|证实|断定|清楚)|^(?:假如|如果|传言)")
_CLUB = r"(?:天才俱乐部|俱乐部|该俱乐部)"
_FOUND = r"(?:创立|创建|创办|组建|成立|建立|创始)"
_FOUNDER = r"(?:创立者|创办人|创办者|创始人|创建者|建立者)"
_PERSON = r"(?P<person>[\u4e00-\u9fffA-Za-z·•・ \u3000]{1,36}?)"
_FOUNDER_CLAIMS = (
    re.compile(rf"^(?:{_CLUB}|它){_ASSERTION}(?:{_NEGATION}|是)?由{_PERSON}(?:一手|亲自|所)?{_FOUND}"),
    re.compile(rf"^(?:{_CLUB}|它){_ASSERTION}(?:{_NEGATION}|是){_PERSON}(?:一手|亲自|所)?{_FOUND}"),
    re.compile(rf"^(?:{_CLUB}(?:的)?)?{_FOUNDER}{_ASSERTION}(?:{_NEGATION}|为|是|叫){_PERSON}$"),
    re.compile(rf"^{_PERSON}{_ASSERTION}{_NEGATION}?(?:一手|亲手|带头|负责)?{_FOUND}(?:了)?{_CLUB}"),
    re.compile(rf"^{_PERSON}{_ASSERTION}(?:{_NEGATION}|为|是)(?:{_CLUB}(?:的)?)?{_FOUNDER}"),
)
_NUMBER = r"(?:第\s*|#\s*)?(?P<number>[0-9]+)[ \t　]*(?:号|席位|席)"
_MEMBER = r"(?:会员|成员|席位)?"
_NUMBER_SUBJECT = r"(?:在(?:天才)?俱乐部(?:里|内|中)?)?(?:的(?:(?:会员|成员)?编号|席位|序号))?"
_NUMBER_CLAIMS = (
    re.compile(rf"^{_PERSON}{_NUMBER_SUBJECT}{_ASSERTION}(?:{_NEGATION}(?:属于)?|是|为|编号(?:是|为)?|排(?:在|名|行)?|位列|列为|名列|属于|担任|占据)(?:{_CLUB}(?:的)?)?\s*{_NUMBER}"),
    re.compile(rf"^(?:{_CLUB}(?:的)?)?{_NUMBER}{_MEMBER}{_ASSERTION}(?:{_NEGATION}(?:属于)?|是|为|属于|归|由)\s*{_PERSON}(?=担任|所有|的(?:编号|席位|序号)$|$)"),
)
_NUMBER_SELF_INTRO = re.compile(
    rf"^(?:亲爱的[，,]\s*)?我(?:是|叫)\s*{_PERSON}[，,]\s*{_CLUB}(?:的)?\s*"
    rf"{_NUMBER}{_MEMBER}(?=\s*(?:[，,]|$))"
)
# 「我是**在**天才俱乐部**的**第81号」是自然中文，语义与「我是天才俱乐部第81号」
# 相同；v26 用了这个说法，旧模式只认「我是…第81号」会判成未确认。
_NUMBER_SELF_INTRO_AT = re.compile(
    rf"^(?:亲爱的[，,]\s*)?(?P<person>我)(?:是|叫)?\s*在\s*{_CLUB}(?:里|内|中)?\s*的?\s*"
    rf"{_NUMBER}{_MEMBER}(?=\s*(?:[，,]|$))"
)


def relation_claims(answer, patterns, *, split=_CLAUSE_SPLIT):
    """从独立分句提取主动、被动和名词式的肯定或否认声明。"""
    answer = re.sub(r"[「」『』“”【】《》()（）*\x60]", "", answer)
    for clause in split.split(answer):
        clause = _CLAUSE_PREFIX.sub("", clause.strip())
        if not clause or _UNCERTAIN.search(clause):
            continue
        for pattern in patterns:
            match = pattern.match(clause)
            if match:
                claim = match.groupdict()
                claim["person"] = claim["person"].strip()
                if claim["person"] not in {"谁", "哪位", "何人", "什么人"}:
                    yield claim
                break


def audit_relation(answer, rule):
    required, rejected = rule.get("require"), rule.get("reject", [])
    if any(re.search(pattern, answer) for pattern in rejected):
        return "出现矛盾或未经依据的表述"
    kind = rule.get("kind", "regex")
    if kind == "club_founder":
        founders = rule["subjects"]
        confirmed = False
        for claim in relation_claims(answer, _FOUNDER_CLAIMS):
            person, negative = claim["person"], bool(claim["negative"])
            # 「黑塔是83号成员，不是创立者」会被 1644 号模式拆成
            # person="不" + "是" + "创立者"；这是否定词误当主语，不是归属声明。
            if person in {"不", "没", "未", "非", "并非", "不是"}:
                continue
            if (person in founders) == negative:
                return "出现矛盾或未经依据的创立者归属"
            confirmed |= person in founders or person in {"黑塔", "黑塔女士"}
        if not confirmed and not re.search(r"(?:^|[，。！\n])\s*(?:不是|并非如此)(?=[。！；，]|$)", answer):
            return "未回答黑塔是否创立俱乐部"
    elif kind == "member_number":
        subjects, number = rule["subjects"], rule["number"]
        confirmed = False
        claims = [*relation_claims(answer, _NUMBER_CLAIMS),
                  *relation_claims(answer, (_NUMBER_SELF_INTRO, _NUMBER_SELF_INTRO_AT),
                                   split=_SENTENCE_SPLIT)]
        for claim in claims:
            own = claim["person"] in subjects
            correct_number = claim["number"] == number
            negative = bool(claim.get("negative"))
            if (own and correct_number and negative) or (not negative and own != correct_number):
                return "出现矛盾的编号归属"
            confirmed |= own and correct_number and not negative
        if not confirmed and not re.fullmatch(
                rf"(?:亲爱的[，,]\s*)?{_NUMBER}{_MEMBER}[。！]?", answer.strip()):
            return "未确认该编号归属"
    if required and not re.search(required, answer):
        return "未确认该关系"
    return ""


def contains_exact_term(answer, term):
    if re.fullmatch(r"[0-9]+号", term):
        # 允许编号与「号」之间有排版空格，编号本身必须一致。
        return bool(re.search(r"(?<!\d)" + term[:-1] + r"[ \t　]*号", answer))
    if re.search(r"[A-Za-z0-9]$", term):
        # 避免把「雅利洛-VII」里截取出的「雅利洛-VI」算作命中。
        return bool(re.search(re.escape(term) + r"(?![A-Za-z0-9])", answer))
    return term in answer


def audit_terms(answers, terms_path):
    """核对必需专名及清单中列出的关系。完整语义仍需原文评审。"""
    expected = dataset.read_json(terms_path)
    if not isinstance(expected, dict) or not expected:
        raise EvalError("术语清单必须是非空的题号映射")
    by_id = {}
    for row in answers:
        rid, answer = row.get("id"), row.get("answer")
        if not isinstance(rid, str) or not rid or rid in by_id or not isinstance(answer, str):
            raise EvalError("首答题号缺失、重复，或答案不是文本：%r" % rid)
        by_id[rid] = answer
    results = []
    for rid, spec in expected.items():
        terms = spec.get("terms") if isinstance(spec, dict) else spec
        forbidden = spec.get("forbidden_terms", []) if isinstance(spec, dict) else []
        if not isinstance(terms, list) or not terms or any(
            not isinstance(term, str) or not term or term != term.strip() for term in terms
        ):
            raise EvalError("%s 的术语清单必须包含非空字符串" % rid)
        if not isinstance(forbidden, list) or any(
            not isinstance(term, str) or not term or term != term.strip() or term in terms
            for term in forbidden
        ):
            raise EvalError("%s 的错写专名必须使用非空字符串，且不能同时是必需专名" % rid)
        relations = spec.get("relations", {}) if isinstance(spec, dict) else {}
        if not isinstance(relations, dict) or (isinstance(spec, dict) and "relations" in spec and not relations):
            raise EvalError("%s 的关系清单必须是非空的名称到规则映射" % rid)
        if rid not in by_id:
            raise EvalError("首答缺少待核对的题号：%s" % rid)
        answer = by_id[rid]
        missing = [term for term in terms if not contains_exact_term(answer, term)]
        relation_issues = {}
        for name, rule in relations.items():
            if not name or not isinstance(rule, dict):
                raise EvalError("%s 的关系规则无效：%s" % (rid, name))
            kind = rule.get("kind", "regex")
            required, rejected = rule.get("require"), rule.get("reject", [])
            subjects, number = rule.get("subjects"), rule.get("number")
            if (kind not in ("regex", "club_founder", "member_number")
                    or set(rule) - {"kind", "require", "reject", "subjects", "number"}
                    or ((kind != "member_number" or "require" in rule)
                        and not (isinstance(required, str) and required.strip()))
                    or not isinstance(rejected, list)
                    or any(not isinstance(pattern, str) or not pattern.strip() for pattern in rejected)
                    or (kind != "regex" and not (isinstance(subjects, list) and subjects and all(
                        isinstance(subject, str) and subject.strip() for subject in subjects)))
                    or (kind == "member_number"
                        and not (isinstance(number, str) and re.fullmatch(r"[1-9][0-9]*", number)))):
                raise EvalError("%s 的关系规则字段无效：%s" % (rid, name))
            try:
                issue = audit_relation(answer, rule)
                if issue:
                    relation_issues[name] = issue
            except re.error as error:
                raise EvalError("%s 的关系表达式无效（%s）：%s" % (rid, name, error)) from error
        result = {"id": rid, "missing": missing}
        if forbidden:
            result["unexpected"] = [term for term in forbidden if contains_exact_term(answer, term)]
        if relations:
            result["relation_issues"] = relation_issues
        results.append(result)
    return {"passed": not any(row["missing"] or row.get("unexpected") or row.get("relation_issues")
                              for row in results),
            "checked": len(results), "relation_checked": sum("relation_issues" in row for row in results),
            "terms_source": dataset.relpath(terms_path), "results": results}


def print_terms(report):
    failures = [row for row in report["results"] if row["missing"] or row.get("unexpected")]
    print("[术语] %d/%d 题通过已登记专名与错写检查" % (report["checked"] - len(failures),
                                                       report["checked"]))
    for row in failures:
        if row["missing"]:
            print("[缺少] %s %s" % (row["id"], "、".join(row["missing"])))
        if row.get("unexpected"):
            print("[错写] %s %s" % (row["id"], "、".join(row["unexpected"])))
    print("[说明] 只核对清单内的必需专名与 forbidden_terms；未登记的新造词仍须人工逐题核对。")
    if report["relation_checked"]:
        failures = [row for row in report["results"] if row.get("relation_issues")]
        print("[关系] %d/%d 题通过已配置规则" % (report["relation_checked"] - len(failures),
                                                report["relation_checked"]))
        for row in failures:
            for relation, issue in row["relation_issues"].items():
                print("[关系失败] %s %s：%s" % (row["id"], relation, issue))


def check_terms(answers_path, terms_path, out_path):
    locked = None
    if Path(answers_path).suffix.lower() == ".json":
        try:
            data = dataset.read_json(answers_path)
        except dataset.PersonaDataError:
            data = None  # 旧调用允许 JSONL 使用 .json 后缀。
        if isinstance(data, dict) and ("hash_covers" in data or "answers" in data and "sha256" in data):
            locked = data
    if locked is not None:
        report = audit_terms(verify_locked_answers(locked), terms_path)
        report["locked_sha256"] = locked["sha256"]
    else:
        report = audit_terms(dataset.read_jsonl(answers_path), terms_path)
    dataset.write_json(out_path, report)
    print_terms(report)
    return int(not report["passed"])


def check_training(run_meta_path, manifest_path=""):
    """核对 run_meta.json：官方知识真的进了训练、掩码真的开了、adapter 真的落盘。

    第三道前置门禁（前两道是 check-system 与 check-runtime）。只认训练脚本写下
    的事实，不认清单里的预期值：
      - completed 必须是 true，且 adapter 目录里每个文件的 sha256/大小都对得上；
      - official_rows 必须 > 0（没带 --data2 时这里就是 0）；
      - prompt_masked 与 official_as_chat 必须是 true；
      - val_rows 必须是 0，train_rows 必须与清单的 training_plan 一致；
      - data / data2 的 sha256 必须等于清单记录的对话与官方知识文件哈希，
        否则「同名、同条数、不同内容」的另一份 build 也能冒充。

    只读，不调用模型。返回报告字典，ok=false 时 problems 列出全部原因。
    """
    path = Path(run_meta_path)
    if not path.exists():
        raise EvalError("run_meta.json 不存在：%s（训练还没跑，或 --out 指错了）" % path)
    meta = dataset.read_json(path)
    if not isinstance(meta, dict):
        raise EvalError("%s 不是 JSON 对象" % path)

    checks, problems = [], []

    def need(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        if not ok:
            problems.append(detail)
        return bool(ok)

    need("completed", meta.get("completed") is True,
         "训练没有完成标记（completed 不为 true）：adapter 可能没保存，或训练中断")

    official_rows = meta.get("official_rows")
    need("official_rows", isinstance(official_rows, int) and official_rows > 0,
         "本次训练没有官方知识（official_rows=%r）：训练命令可能漏了 --data2" % (official_rows,))

    need("prompt_masked", meta.get("prompt_masked") is True,
         "回答段掩码没有开启（prompt_masked=%r）：对话行会整段算 loss"
         % (meta.get("prompt_masked"),))

    need("official_as_chat", meta.get("official_as_chat") is True,
         "官方文本没有包成对话（official_as_chat=%r）：掩码口径与清单不一致"
         % (meta.get("official_as_chat"),))

    val_rows = meta.get("val_rows")
    need("val_rows", val_rows == 0,
         "验证集不是 0（val_rows=%r）：实际训练条数少于清单预期" % (val_rows,))

    train_rows = meta.get("train_rows")
    need("train_rows", isinstance(train_rows, int) and train_rows > 0,
         "train_rows=%r：训练集为空" % (train_rows,))

    adapter = meta.get("adapter") if isinstance(meta.get("adapter"), dict) else {}
    raw_dir = str(adapter.get("dir") or "")
    recorded = adapter.get("files") if isinstance(adapter.get("files"), dict) else {}
    adapter_dir = Path(raw_dir) if raw_dir else None
    ok_adapter = bool(recorded) and adapter_dir is not None and adapter_dir.is_dir()
    adapter_detail = "缺少 adapter 文件清单或目录不存在：%r" % (raw_dir,)
    if ok_adapter:
        bad = []
        for name, item in sorted(recorded.items()):
            target = adapter_dir / name
            expected = (item or {}).get("sha256") if isinstance(item, dict) else ""
            if not target.is_file():
                bad.append("%s 缺失" % name)
            elif not expected or dataset.sha256_file(target) != expected:
                bad.append("%s 哈希不符" % name)
        if bad:
            ok_adapter = False
            adapter_detail = "adapter 与 run_meta 记录不一致：%s" % "、".join(bad[:5])
    need("adapter", ok_adapter, adapter_detail)

    plan = {}
    if manifest_path:
        manifest = dataset.read_json(manifest_path)
        plan = manifest.get("training_plan") or {}
        if not plan:
            raise EvalError("%s 没有 training_plan，无法核对训练口径" % manifest_path)
        official_path = str((manifest.get("official") or {}).get("path") or "")
        official_audit = (manifest.get("official") or {}).get("audit", {})
        prompt_hits = official_audit.get("prompt_hits")
        verbatim_hits = official_audit.get("verbatim_reference_hits")

        need("train_rows_matches_plan",
             train_rows == plan.get("expected_train_rows"),
             "train_rows=%r 与清单预期 %r 不一致（可能丢行或被验证集切走）"
             % (train_rows, plan.get("expected_train_rows")))
        need("official_rows_matches_plan",
             official_rows == plan.get("official_rows"),
             "official_rows=%r 与清单预期 %r 不一致"
             % (official_rows, plan.get("official_rows")))
        if plan.get("official_instruction_mode"):
            need("official_instruction_mode", meta.get("official_instruction_mode") == plan["official_instruction_mode"],
                 "官方资料训练指令模式与清单不一致")
        if plan.get("official_system_sha256"):
            need("official_system_sha256", meta.get("official_system_sha256") ==
                 plan["official_system_sha256"] == (manifest.get("system") or {}).get("sha256"),
                 "官方资料实际训练所用的角色 system 与清单不一致")
        need("dialogue_rows_matches_plan",
             meta.get("dialogue_rows") == plan.get("dialogue_rows"),
             "dialogue_rows=%r 与清单预期 %r 不一致"
             % (meta.get("dialogue_rows"), plan.get("dialogue_rows")))
        need("val_rows_matches_plan",
             val_rows == plan.get("expected_val_rows"),
             "val_rows=%r 与清单预期 %r 不一致"
             % (val_rows, plan.get("expected_val_rows")))
        need("official_prompt_hits", prompt_hits == 0,
             "训练清单记录封存问句混入 official 训练文本 %r 条" % (prompt_hits,))
        need("official_verbatim_reference_hits", verbatim_hits == 0,
             "训练清单须证明 official 训练文本没有完整封存参考原文，当前记录 %r"
             % (verbatim_hits,))
        if official_path:
            used = Path(str(meta.get("data2") or "")).name
            need("official_file", used == Path(official_path).name,
                 "run_meta 的 --data2（%r）不是清单里的官方知识文件 %r"
                 % (used, Path(official_path).name))
        # 文件名和条数只能证明「看起来是同一份」；内容哈希才能证明训练真的
        # 读了清单里那份。否则另一份 build 的同名文件可以整份替换。
        outputs = manifest.get("outputs") or {}
        expected_data_sha = str(outputs.get("train_dialogue_v1.jsonl") or "")
        expected_official_sha = str((manifest.get("official") or {}).get("sha256") or "")
        used_data_sha = str(meta.get("data_sha256") or "")
        used_official_sha = str(meta.get("data2_sha256") or "")
        need("data_sha256",
             bool(expected_data_sha) and used_data_sha == expected_data_sha,
             "训练实际读的对话数据与清单不一致（清单 %s，训练 %s）："
             "可能用了另一份 build，或 run_meta 是旧格式没记输入哈希"
             % (expected_data_sha[:16] or "缺失", used_data_sha[:16] or "缺失"))
        need("data2_sha256",
             bool(expected_official_sha) and used_official_sha == expected_official_sha,
             "训练实际读的官方知识文件与清单不一致（清单 %s，训练 %s）："
             "同名同条数的另一份文件不能冒充这次 build"
             % (expected_official_sha[:16] or "缺失", used_official_sha[:16] or "缺失"))

    report = {
        "generated_at": now(),
        "run_meta": dataset.relpath(path),
        "manifest": dataset.relpath(manifest_path) if manifest_path else "",
        "ok": not problems,
        "checks": checks,
        "problems": problems,
        "values": {
            "completed": meta.get("completed"),
            "started_at": meta.get("started_at"),
            "finished_at": meta.get("finished_at"),
            "data": meta.get("data"),
            "data2": meta.get("data2"),
            "data_sha256": meta.get("data_sha256"),
            "data2_sha256": meta.get("data2_sha256"),
            "dialogue_rows": meta.get("dialogue_rows"),
            "official_rows": official_rows,
            "train_rows": train_rows,
            "val_rows": val_rows,
            "prompt_masked": meta.get("prompt_masked"),
            "official_as_chat": meta.get("official_as_chat"),
            "adapter_sha256": adapter_fingerprint(recorded),
            "adapter_dir": raw_dir,
        },
        "expected": plan,
    }
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="阮·梅回答习惯盲评")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("prepare")
    p.add_argument("--out", default=str(DEFAULT_EVAL))
    p.add_argument("--base", default=str(PERSONA_DIR))

    r = sub.add_parser("run")
    r.add_argument("--blind", default=str(DEFAULT_EVAL / "blind_questions_v1.jsonl"))
    r.add_argument("--out", default=str(DEFAULT_EVAL / "answers_first_v1.jsonl"))
    r.add_argument("--endpoint", default="http://127.0.0.1:11434")
    r.add_argument("--model", default="ruanmei")
    r.add_argument("--api", choices=("ollama", "openai"), default="ollama")
    r.add_argument("--api-key", default="")
    r.add_argument("--system-file", default="")
    r.add_argument("--temperature", type=float, default=0.65)
    r.add_argument("--seed", type=int, help="为后端指定采样 seed 并写入首答记录")
    r.add_argument("--timeout", type=float, default=180)
    r.add_argument("--prompt-mode", choices=PROMPT_MODES, default="blind",
                   help="blind=只发人设（默认，可计分）；runtime=连同界面动态注入（只作对照）")
    r.add_argument("--with-facts", action="store_true",
                   help="把已知事实随问题发给模型；那是答案要点，只作语气对照，不计验收")
    r.add_argument("--adapter", default="",
                   help="训练输出目录下的 adapter 目录；记录权重指纹，验收必须提供，"
                        "否则无法证明这批回答出自这次训练")
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--limit", type=int, default=0)

    l = sub.add_parser("lock")
    l.add_argument("--answers", default=str(DEFAULT_EVAL / "answers_first_v1.jsonl"))
    l.add_argument("--blind", default="",
                   help="prepare 生成的问题文件；默认用 answers 同目录的 "
                        "blind_questions_v1.jsonl。lock 会逐条核对题面")
    l.add_argument("--out", default="")
    l.add_argument("--force", action="store_true")
    l.add_argument("--independent", action="store_true", help="按独立留出题面文件的条数核对并锁定首答")

    s = sub.add_parser("score")
    s.add_argument("--locked", default=str(DEFAULT_EVAL / "answers_first_v1.locked.json"))
    s.add_argument("--sealed", default=str(DEFAULT_EVAL / "sealed_references_v1.json"))
    s.add_argument("--reviews", nargs="+", required=True)
    s.add_argument("--terms", help="可选的附加专名清单，固定封存专名及关系始终核对")
    s.add_argument("--out", default=str(DEFAULT_EVAL / "report_v1.json"))
    s.add_argument("--train-manifest", default="",
                   help="build 生成的 manifest_v1.json；用于核对训练与盲评 system 一致")
    s.add_argument("--ab-preferences", default="",
                   help="ab-score 生成的 ab_preferences.json；验收必须提供（偏好不许评审自填）")
    s.add_argument("--run-meta", default="",
                   help="训练输出目录的 run_meta.json；验收必须提供，用来核对官方知识"
                        "真的进了训练、回答段掩码开启、adapter 已落盘")

    a = sub.add_parser("ab")
    a.add_argument("--new", required=True)
    a.add_argument("--old", required=True)
    a.add_argument("--out", default=str(DEFAULT_EVAL / "ab"))
    a.add_argument("--seed", type=int, default=20261112)

    asc = sub.add_parser("ab-score", help="解盲 A/B 盲听评审，生成 score 用的偏好文件")
    asc.add_argument("--ab", default=str(DEFAULT_EVAL / "ab"))
    asc.add_argument("--reviews", nargs="+", required=True)
    asc.add_argument("--out", default="")

    c = sub.add_parser("check-runtime", help="比对注入复刻与 app/agent_server.py 是否一致")
    c.add_argument("--sample", action="append", default=None,
                   help="自定义比对问题，可重复；默认用内置的 5 条")

    cs = sub.add_parser("check-system",
                        help="核对计分 system 干净且与训练清单一致（0=通过，1=泄漏/分叉，2=还没 build）")
    cs.add_argument("--manifest", required=True, help="要验收的训练清单")
    cs.add_argument("--base", default=str(PERSONA_DIR))
    cs.add_argument("--system-file", default="", help="指定实际盲评提示文件，默认使用训练清单记录的文件")
    cs.add_argument("--out", default="")

    terms = sub.add_parser("check-terms", help="从首答核对封存专名和已配置的事实关系")
    terms.add_argument("--answers", required=True, help="首答 JSONL 或 lock 写出的 JSON")
    terms.add_argument("--terms", required=True)
    terms.add_argument("--out", required=True)

    ct = sub.add_parser("check-training",
                        help="核对 run_meta.json 的训练口径（0=通过，1=口径不符，2=文件缺失）")
    ct.add_argument("--run-meta", default=r"H:\ai\out\persona-v1\run_meta.json")
    ct.add_argument("--manifest", default="",
                    help="可选：build 的 manifest_v1.json，用来核对条数与官方文件是否一致")
    ct.add_argument("--out", default="")

    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            prepare(args.out, args.base)
        elif args.command == "run":
            system = Path(args.system_file).read_text(encoding="utf-8-sig") if args.system_file else ""
            run(args.blind, args.out, args.endpoint, args.model, args.api, args.api_key,
                system, args.temperature, args.timeout, args.dry_run, args.limit,
                args.prompt_mode, args.with_facts, args.adapter, seed=args.seed)
        elif args.command == "lock":
            lock(args.answers, args.out or None, args.force, args.blind, independent=args.independent)
        elif args.command == "score":
            return score(args.locked, args.sealed, args.reviews, args.out,
                         args.train_manifest, args.ab_preferences, args.run_meta, terms_path=args.terms)
        elif args.command == "ab-score":
            ab_score(args.ab, args.reviews, args.out or None)
        elif args.command == "check-runtime":
            return check_runtime(args.sample)
        elif args.command == "check-system":
            return check_system(args.manifest, args.base, args.out or None,
                                system_path=args.system_file or None)
        elif args.command == "check-terms":
            return check_terms(args.answers, args.terms, args.out)
        elif args.command == "check-training":
            report = check_training(args.run_meta, args.manifest or "")
            out = Path(args.out) if args.out else Path(args.run_meta).with_name(
                "run_meta_check.json")
            dataset.write_json(out, report)
            print("[训练] completed=%r，对话 %r 条 + 官方 %r 条，训练 %r 条 / 验证 %r 条，"
                  "掩码=%r，官方包成对话=%r"
                  % (report["values"]["completed"], report["values"]["dialogue_rows"],
                     report["values"]["official_rows"], report["values"]["train_rows"],
                     report["values"]["val_rows"], report["values"]["prompt_masked"],
                     report["values"]["official_as_chat"]))
            for check in report["checks"]:
                print("[%s] %s" % ("通过" if check["ok"] else "不符", check["name"]))
            print("[报告] %s" % out)
            if report["ok"]:
                print("[通过] 训练口径与清单一致：官方知识进训练、回答段掩码开启、adapter 已落盘")
                return 0
            for problem in report["problems"]:
                print("[失败] %s" % problem)
            return 1
        else:
            ab(args.new, args.old, args.out, args.seed)
    except EvalError as exc:
        print("[失败] %s" % exc, file=sys.stderr)
        return 2
    except dataset.PersonaDataError as exc:
        print("[失败] %s" % exc, file=sys.stderr)
        return 2
    except OSError as exc:
        print("[失败] %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
