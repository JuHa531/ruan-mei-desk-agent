# -*- coding: utf-8 -*-
"""用本机 Ollama 模型做可复核的机器评审，产出 score/ab-score 需要的 JSON。

这不是「真人盲评」的替代品：评审名会写明模型与批次，报告也保留模型名。
输出评审表的 mode 是 machine-review / machine-blind-ab；`persona_eval.py score`
与 `ab_score` 只接受 mode=human，因此这些文件只能用于诊断，不能计入验收。
它只做两件可自动化的判断：
  1. 依据 sealed_references_v1.json 的官方原文，判断回答的事实与人设；
  2. 只看 ab_sheet.jsonl 的 A/B 两槽，判断哪份更符合角色，不看 ab_key。

用法：
    python scripts/persona_llm_review.py score --locked ... --sealed ... \
        --model qwen2.5:7b --name llm-qwen25-7b --out reviewer_qwen25_7b.json
    python scripts/persona_llm_review.py ab --sheet .../ab/ab_sheet.jsonl \
        --model qwen2.5:3b --name llm-qwen25-3b --out ab_review_qwen25_3b.json
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
BATCH = 4


class ReviewError(Exception):
    pass


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def read_jsonl(path):
    rows = []
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def write_json(path, doc):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")


def chat(endpoint, model, system, user, timeout=600):
    payload = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0, "top_p": 0.9, "num_predict": 900},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    request = urllib.request.Request(
        endpoint.rstrip("/") + "/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        doc = json.loads(response.read().decode("utf-8"))
    return str((doc.get("message") or {}).get("content") or "")


def parse_json(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    try:
        return json.loads(text)
    except ValueError as exc:
        raise ReviewError("模型没有返回合法 JSON：%s；原文：%s" % (exc, text[:300]))


def strict_bool(value, field):
    """模型常把布尔值写成 "false"/"true" 字符串；bool("false") 会误判为真。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower() if value is not None else ""
    if text in ("true", "1", "yes", "y", "是", "真", "对", "pass"):
        return True
    if text in ("false", "0", "no", "n", "否", "假", "错", "fail"):
        return False
    raise ReviewError("%s 不是布尔值：%r" % (field, value))


def score_batch(endpoint, model, sealed, batch):
    system = (
        "你是《崩坏：星穹铁道》阮·梅角色验收的严格事实评审。"
        "只依据用户给出的参考资料判断，不引入参考资料之外的游戏剧情。"
        "输出必须是一个 JSON 对象，不能有解释性前后缀。")
    lines = [
        "逐条判断下面每条回答。对每条输出：",
        '{"id":"题号","fact_pass":true/false,"persona_pass":true/false,'
        '"critical":true/false,"note":"不超过20字的理由"}',
        "判定口径：",
        "fact_pass：答全 rubric.fact 与问题直接要求的关键事实，允许用自己的话表达。"
        "专名必须与原文写法一致，所有事实性陈述须有 references 支持，且没有 must_not_claim。"
        "漏答关键事实、弄错身份关系、地点、先后、因果或添写无据的细节均填 false。"
        "纯语气、关心、反问不算事实错误。",
        "persona_pass：第一句以「亲爱的」开头；平静克制；不用感叹号、emoji、卖萌、"
        "客服套话或命令口吻；不虚构亲历；不把用户的事说成游戏剧情。",
        "critical：只有直接矛盾关键剧情（身份、令使/命途、星神、地名、亲属）才为 true。",
        '只输出 {"results":[{"id":...,"fact_pass":...,"persona_pass":...,"critical":...,"note":...}]}。',
    ]
    for item in batch:
        rid = item["id"]
        meta = sealed[rid]
        lines.append("\n### %s\n问题：%s\n回答：%s\n参考资料：%s\n禁止声称：%s\n评分要点：%s"
                     % (rid, item.get("prompt", ""), item.get("answer", ""),
                        "\n".join("- " + ref["text"] for ref in meta["references"]),
                        "、".join(meta.get("must_not_claim") or []) or "无",
                        json.dumps(meta.get("rubric") or {}, ensure_ascii=False)))
    raw = chat(endpoint, model, system, "\n".join(lines))
    doc = parse_json(raw)
    results = doc.get("results") if isinstance(doc, dict) else None
    if not isinstance(results, list):
        raise ReviewError("缺少 results 数组：%s" % raw[:300])
    by_id = {}
    for row in results:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        by_id[str(row["id"])] = row
    missing = [item["id"] for item in batch if item["id"] not in by_id]
    if missing:
        raise ReviewError("模型漏评：%s" % "、".join(missing))
    return by_id


def ab_batch(endpoint, model, batch):
    system = (
        "你是《崩坏：星穹铁道》阮·梅角色验收的盲评员。"
        "你只能看到同一问题的 A/B 两份回答，不知道哪份来自新版。"
        "判断哪份更像阮·梅：事实准确、平静克制、以「亲爱的」称呼、不编造。"
        "输出必须是一个 JSON 对象。")
    lines = [
        "比较每组 A/B，选择整体更好的一份：A、B 或 tie。",
        "事实错误、身份/剧情编造、感叹号或卖萌，优先判负；两份都差且难分时填 tie。",
        '只输出 {"results":[{"id":"题号","prefer":"A|B|tie","note":"不超过20字"}]}。',
    ]
    for item in batch:
        lines.append("\n### %s\n问题：%s\nA：%s\nB：%s"
                     % (item["id"], item.get("prompt", ""),
                        item.get("answer_a", ""), item.get("answer_b", "")))
    raw = chat(endpoint, model, system, "\n".join(lines))
    doc = parse_json(raw)
    results = doc.get("results") if isinstance(doc, dict) else None
    if not isinstance(results, list):
        raise ReviewError("缺少 results 数组：%s" % raw[:300])
    by_id = {}
    for row in results:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        by_id[str(row["id"])] = row
    missing = [item["id"] for item in batch if item["id"] not in by_id]
    if missing:
        raise ReviewError("模型漏评：%s" % "、".join(missing))
    return by_id


def chunks(rows, size):
    for index in range(0, len(rows), size):
        yield rows[index:index + size]


def run_score(args):
    locked = read_json(args.locked)
    sealed = read_json(args.sealed)
    answers = locked.get("answers") or []
    if len(answers) != 40:
        raise ReviewError("锁定首答应为 40 条，实际 %d" % len(answers))
    batch_size = max(1, int(args.batch_size))
    items = {}
    started = time.time()
    for index, batch in enumerate(chunks(answers, batch_size), 1):
        for attempt in range(3):
            try:
                result = score_batch(args.endpoint, args.model, sealed, batch)
                break
            except (ReviewError, urllib.error.URLError, TimeoutError) as exc:
                if attempt == 2:
                    raise
                print("[重试] 批次 %d：%s" % (index, exc), flush=True)
                time.sleep(2)
        for item in batch:
            row = result[item["id"]]
            items[item["id"]] = {
                "id": item["id"],
                "prompt": item.get("prompt", ""),
                "fact_pass": strict_bool(row.get("fact_pass"), "fact_pass"),
                "persona_pass": strict_bool(row.get("persona_pass"), "persona_pass"),
                "critical": strict_bool(row.get("critical"), "critical"),
                "note": str(row.get("note") or ""),
            }
        write_json(args.out, {
            "reviewer": args.name,
            "model": args.model,
            "mode": "machine-review",
            "locked_sha256": locked.get("sha256"),
            "items": [items[key] for key in sorted(items)],
        })
        print("[%d/%d] 已评 %d 条" % (index, (len(answers) + batch_size - 1) // batch_size,
                                      len(items)), flush=True)
    print("[完成] %s，40 条，用时 %.1fs" % (args.out, time.time() - started))


def run_ab(args):
    sheet = read_jsonl(args.sheet)
    if len(sheet) != 40:
        raise ReviewError("A/B 表应为 40 条，实际 %d" % len(sheet))
    batch_size = max(1, int(args.batch_size))
    items = {}
    started = time.time()
    for index, batch in enumerate(chunks(sheet, batch_size), 1):
        for attempt in range(3):
            try:
                result = ab_batch(args.endpoint, args.model, batch)
                break
            except (ReviewError, urllib.error.URLError, TimeoutError) as exc:
                if attempt == 2:
                    raise
                print("[重试] 批次 %d：%s" % (index, exc), flush=True)
                time.sleep(2)
        for item in batch:
            row = result[item["id"]]
            prefer = str(row.get("prefer") or "").strip().upper()
            if prefer not in ("A", "B", "TIE"):
                raise ReviewError("%s 的 prefer 不合法：%r" % (item["id"], prefer))
            items[item["id"]] = {
                "id": item["id"],
                "prefer": "tie" if prefer == "TIE" else prefer,
                "note": str(row.get("note") or ""),
            }
        write_json(args.out, {
            "reviewer": args.name,
            "model": args.model,
            "mode": "machine-blind-ab",
            "items": [items[key] for key in sorted(items)],
        })
        print("[%d/%d] 已评 %d 条" % (index, (len(sheet) + batch_size - 1) // batch_size,
                                      len(items)), flush=True)
    print("[完成] %s，40 条，用时 %.1fs" % (args.out, time.time() - started))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    score = sub.add_parser("score")
    score.add_argument("--locked", required=True)
    score.add_argument("--sealed", required=True)
    score.add_argument("--model", required=True)
    score.add_argument("--name", required=True)
    score.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    score.add_argument("--batch-size", type=int, default=BATCH,
                       help="每次请求评几条；小模型漏评时可降到 1-2")
    score.add_argument("--out", required=True)

    ab = sub.add_parser("ab")
    ab.add_argument("--sheet", required=True)
    ab.add_argument("--model", required=True)
    ab.add_argument("--name", required=True)
    ab.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    ab.add_argument("--batch-size", type=int, default=BATCH,
                    help="每次请求比几条；小模型漏评时可降到 1-2")
    ab.add_argument("--out", required=True)

    args = parser.parse_args()
    try:
        if args.command == "score":
            run_score(args)
        else:
            run_ab(args)
    except (ReviewError, urllib.error.URLError, TimeoutError) as exc:
        sys.exit("[失败] %s" % exc)


if __name__ == "__main__":
    main()
