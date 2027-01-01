"""说话层对照：同一批练习题，分别用「未训练的基座」和「训练后的模型」说话
（2026-12-15 第五节第 3、5 条）。

练习题来自 DeepSeek 生成样本里留出的 holdout（不进训练集，也不取自封存题），
每条有 question / draft / card_block / history，走和 app 完全相同的
voice_stage.speak()（同一提示格式、同一通用检查、同样的重说与回退）。

  python scripts/voice_stage_compare.py --set work/voice-data/pilot200/holdout.jsonl \
      --models ruanmei-voice:base ruanmei-voice:v1 --out test-logs/voice-compare-v1

输出：每个模型一份 answers-<model>.jsonl、summary.json（首次通过率、最终用本地
回复的比例、平均/分位耗时、训练集风格规则违规率、「亲爱的」开头比例），以及
blind_ab.txt（两模型回复随机 A/B 排列，供人工或测试角色盲评口吻）+ blind_key.json。
GPU 只有 8GB：运行前先停掉语音服务和其他评测。
"""
import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

import voice_stage as vs  # noqa: E402
import voice_data_filter as vf  # noqa: E402
import points_stage as ps  # noqa: E402


def run_model(model, items, base, known, demos, out_dir):
    cfg = dict(vs.load_config(), model=model)
    rows = []
    path = out_dir / ("answers-%s.jsonl" % model.replace(":", "_").replace("/", "_"))
    with path.open("w", encoding="utf-8") as fh:
        for it in items:
            # history is already a rendered block in the sample rows
            card = it.get("card_block") or ""
            points = it.get("format") == "points"  # r190: points rows
            pts = ps.parse_points(it["draft"]) if points else None
            msgs = (ps.build_messages(it["question"], pts, card, it.get("history") or "")
                    if points else
                    vs.build_messages(it["question"], it["draft"], card, it.get("history") or ""))
            attempts, reply, used = [], "", "draft"
            for i in range(int(cfg.get("max_attempts", 2))):
                t = time.time()
                try:
                    reply = vs.clean_output(vs.ollama_generate(base, model, msgs, cfg))
                    err = ""
                except Exception as exc:  # noqa: BLE001
                    reply, err = "", str(exc)[:100]
                sec = round(time.time() - t, 2)
                codes = ["error"] if err else (
                    ps.problems(it["question"], pts, reply, card, known) if points
                    else vs.problems(it["question"], it["draft"], reply, card, known))
                attempts.append({"seconds": sec, "problems": codes})
                if not codes:
                    used = "local"
                    break
                if err:
                    break
                msgs = msgs + [{"role": "assistant", "content": reply},
                               {"role": "user", "content": ps.retry_note(codes, pts)
                                if points else vs.retry_note(codes)}]
            style, _ = (vf.check(dict(it, reply=reply), known, demos) if reply else (["empty"], []))
            row = {"id": it["id"], "category": it["category"], "reply": reply, "used": used,
                   "attempts": attempts, "style": [s for s in style]}
            rows.append(row)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    secs = [a["seconds"] for r in rows for a in r["attempts"]]
    n = max(1, len(rows))
    summ = {
        "model": model, "items": len(rows),
        "first_pass": round(sum(not r["attempts"][0]["problems"] for r in rows) / n, 3),
        "local_used": round(sum(str(r["used"]).startswith("local") for r in rows) / n, 3),
        "style_clean": round(sum(not r["style"] for r in rows) / n, 3),
        "dear_open": round(sum(r["reply"].startswith("亲爱的") for r in rows) / n, 3),
        "sec_mean": round(statistics.mean(secs), 2) if secs else None,
        "sec_p90": round(sorted(secs)[int(0.9 * (len(secs) - 1))], 2) if secs else None,
        "turn_sec_mean": round(statistics.mean(sum(a["seconds"] for a in r["attempts"]) for r in rows), 2),
        "avg_len": round(statistics.mean(len(r["reply"]) for r in rows), 1),
    }
    return rows, summ


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", required=True)
    # two or more models; the blind A/B file pairs the last two
    ap.add_argument("--models", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ollama", default="http://127.0.0.1:11434")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()
    items = [json.loads(x) for x in Path(args.set).read_text(encoding="utf-8").splitlines() if x.strip()]
    if args.limit:
        items = items[:args.limit]
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    known, demos = vf._known(), vf._demo_replies()
    results, summaries = {}, []
    for model in args.models:
        rows, summ = run_model(model, items, args.ollama, known, demos, out_dir)
        results[model] = rows  # by position: ids repeat across runs (r170)
        summaries.append(summ)
        print(json.dumps(summ, ensure_ascii=False), flush=True)
    rng = random.Random(args.seed)
    key, lines = {}, []
    for n, it in enumerate(items):
        pair = list(args.models[-2:])
        rng.shuffle(pair)
        uid = "%04d:%s" % (n + 1, it["id"])
        key[uid] = {"A": pair[0], "B": pair[1]}
        lines.append("%s [%s]\n问：%s\n稿：%s\nA：%s\nB：%s\n" % (
            uid, it["category"], it["question"][:120],
            it["draft"][:160].replace("\n", " "),
            results[pair[0]][n]["reply"][:300].replace("\n", " "),
            results[pair[1]][n]["reply"][:300].replace("\n", " ")))
    (out_dir / "blind_ab.txt").write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "blind_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summaries, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
