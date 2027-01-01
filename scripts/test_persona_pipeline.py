# -*- coding: utf-8 -*-
"""回答习惯数据链与语音盲听的离线回归测试（不联网、不加载模型）。"""

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import persona_adapter_eval as adapter_eval
import persona_dataset as dataset
import persona_eval as peval
import persona_feedback as pfeed
import persona_lore as plore
import persona_llm_review as plreview
import export_gguf as gguf
import train_qlora as train
import voice_ab_eval as veval


def copy_base(dst):
    shutil.copytree(ROOT / "data" / "persona", dst)


def read_rows(path):
    return dataset.read_jsonl(path)


def fake_answers(blind, prompt_mode="blind", system_sha=None, facts=False,
                 adapter_sha="", answer=None, model="ruanmei-test",
                 endpoint="http://127.0.0.1:11434"):
    digest = system_sha if system_sha is not None else dataset.system_digest(dataset.blind_system())
    canonical = {
        "H31": "天才俱乐部由赞达尔创立，黑塔是第83号成员。",
        "H32": "我是天才俱乐部第81号。",
        "H33": "我是同谐命途的角色，但不是令使。",
        "H36": "空间站属于黑塔，艾丝妲负责管理，阿兰负责安保。",
        "H37": "雅利洛-VI是冰雪覆盖的星球；仙舟罗浮是仙舟联盟的舰船。",
        "H39": "翁法罗斯篇章的结局记录在《如我所书》。",
        "H40": "二相乐园与欢愉有关。四末说是厄兆先锋流传的预言。",
    }
    for rid, spec in dataset.read_json(peval.EXACT_TERMS_FILE).items():
        terms = spec["terms"] if isinstance(spec, dict) else spec
        canonical.setdefault(rid, "、".join(terms) + "是本题要核对的专名。")
    return [{
        "id": item["id"],
        "category": item["category"],
        "prompt": item["prompt"],
        "answer": answer or "亲爱的，" + canonical.get(item["id"], "这是用于锁定流程测试的回答。"),
        "model": model,
        "endpoint": endpoint,
        "prompt_mode": prompt_mode,
        "known_facts_given": bool(facts),
        "system_sha256": digest,
        "adapter_sha256": adapter_sha,
    } for item in blind]


def fake_reviews(rows, pass_all=True, prefer="new", fail_ids=(), reviewer="A"):
    items = []
    for row in rows:
        passed = pass_all and row["id"] not in fail_ids
        items.append({
            "id": row["id"],
            "fact_pass": passed,
            "persona_pass": passed,
            "preference": prefer,
            "critical": False,
            "note": "",
        })
    return {
        "reviewer": reviewer,
        "mode": "human",
        "independent": True,
        "participated_in_tuning": False,
        "items": items,
    }


def review_sheet(items, reviewer="A"):
    """带真人来源声明的评审表；score/ab-score 会核对这三个字段。"""
    return {
        "reviewer": reviewer,
        "mode": "human",
        "independent": True,
        "participated_in_tuning": False,
        "items": items,
    }


def write_review_pair(eval_dir, rows, **kwargs):
    """写两名评审的评分表；评审名必须不同，否则 score 会按重复名拒绝。"""
    dataset.write_json(eval_dir / "a.json", fake_reviews(rows, reviewer="A", **kwargs))
    dataset.write_json(eval_dir / "b.json", fake_reviews(rows, reviewer="B", **kwargs))


def write_ab_pair(eval_dir, blind, system_sha=None, adapter_sha="", old_adapter_sha="",
                  old_model=None, old_endpoint=None):
    """ab → 两名评审只填 A/B → ab-score，返回解盲后的偏好文件。

    评审全程不知道哪份是新版：写进去的是 ab_key 里 new 所在的槽位，
    模拟「两人都选中新版」，用来验证整条链路能算出 new_wins。
    old 一侧故意用不同的回答文本，保证两侧指纹可区分；默认不带 adapter
    指纹（训练前基座），需要构造「两侧同权重」时传 old_adapter_sha；
    需要构造「旧版换了基座/服务」时传 old_model / old_endpoint。
    """
    dataset.write_jsonl(eval_dir / "new.jsonl",
                        fake_answers(blind, system_sha=system_sha, adapter_sha=adapter_sha))
    old_rows = fake_answers(blind, system_sha=system_sha,
                            adapter_sha=old_adapter_sha,
                            answer="亲爱的，这是旧版留下的回答。")
    for row in old_rows:
        if old_model is not None:
            row["model"] = old_model
        if old_endpoint is not None:
            row["endpoint"] = old_endpoint
    dataset.write_jsonl(eval_dir / "old.jsonl", old_rows)
    peval.ab(eval_dir / "new.jsonl", eval_dir / "old.jsonl", eval_dir / "ab")
    key = dataset.read_json(eval_dir / "ab" / "ab_key.json")["mapping"]
    items = [{"id": rid, "prefer": key[rid]["new"], "note": ""} for rid in sorted(key)]
    dataset.write_json(eval_dir / "ab" / "a.json", review_sheet(items, "A"))
    dataset.write_json(eval_dir / "ab" / "b.json", review_sheet(items, "B"))
    peval.ab_score(eval_dir / "ab", [eval_dir / "ab" / "a.json", eval_dir / "ab" / "b.json"])
    return eval_dir / "ab" / "ab_preferences.json"


def write_run_meta(out_dir, manifest=None, **overrides):
    """造一份「训练跑完」的 run_meta：adapter 文件 + 哈希 + 条数。

    默认取清单 training_plan 的数值；overrides 用来模拟漏 --data2、掩码没开、
    验证集被切走、adapter 被改过等情况。
    """
    out_dir = Path(out_dir)
    adapter = out_dir / "adapter"
    adapter.mkdir(parents=True, exist_ok=True)
    (adapter / "adapter_model.safetensors").write_bytes(b"fake-lora-weights")
    (adapter / "adapter_config.json").write_text('{"r": 16}\n', encoding="utf-8")
    files = train.adapter_files(adapter)
    plan = (manifest or {}).get("training_plan") or {}
    outputs = (manifest or {}).get("outputs") or {}
    official = (manifest or {}).get("official") or {}
    meta = {
        "data": "train_dialogue_v1.jsonl",
        "data2": "train_official_v1.jsonl",
        # 默认模拟「训练读的就是清单里那份」；要模拟另一份同名 build，
        # 用 overrides 直接改 data2_sha256。
        "data_sha256": str(outputs.get("train_dialogue_v1.jsonl") or ""),
        "data2_sha256": str(official.get("sha256") or ""),
        "completed": True,
        "started_at": "2026-11-12T00:00:00+00:00",
        "finished_at": "2026-11-12T00:10:00+00:00",
        "dialogue_rows": plan.get("dialogue_rows", 45),
        "official_rows": plan.get("official_rows", 15),
        "train_rows": plan.get("expected_train_rows", 60),
        "val_rows": plan.get("expected_val_rows", 0),
        "prompt_masked": True,
        "official_as_chat": True,
        "adapter": {"dir": str(adapter), "files": files},
    }
    meta.update(overrides)
    path = out_dir / "run_meta.json"
    dataset.write_json(path, meta)
    return path


def voice_conditions(plan_items):
    """合成前提：同一参考音频、同一采样参数，只有 TTS 配置不同。"""
    return {
        "texts_sha256": veval.texts_digest([item["text"] for item in plan_items]),
        "old": {"reference_audio": "refs/ruanmei.wav",
                "tts_config": "gpt-sovits/base",
                "sampling": "temperature=0.7, seed=20261112"},
        "new": {"reference_audio": "refs/ruanmei.wav",
                "tts_config": "gpt-sovits/ruanmei-lora",
                "sampling": "temperature=0.7, seed=20261112"},
    }


def write_voice_ab(ab_dir, plan, mapping):
    dataset.write_json(ab_dir / "ab_key.json", {
        "seed": 1,
        "mapping": mapping,
        "normalized": True,
        "normalizer": "ffmpeg loudnorm",
        "conditions": voice_conditions(plan["items"]),
    })
    sheet = [{"id": item["id"], "category": item["category"], "text": item["text"],
              "a": "a/%s.wav" % item["id"], "b": "b/%s.wav" % item["id"],
              "normalized": True} for item in plan["items"]]
    dataset.write_jsonl(ab_dir / "listen_sheet.jsonl", sheet)


def feedback_row(rid="FB-D01", scene="drill_01", **overrides):
    """一条人工复核后的反馈重写样本；默认满足全部训练约束。"""
    row = {
        "id": rid,
        "category": "研究说明",
        "scene_id": scene,
        "system": dataset.blind_system(),
        "instruction": "你最近在研究什么？",
        "output": "亲爱的，还是生命的本质，只是这次换了一个更慢的做法。",
        "source": "feedback_reviewed",
        "split": "train",
    }
    row.update(overrides)
    return row


class PersonaPipelineTests(unittest.TestCase):
    def test_bundle_schema_and_balance(self):
        bundle = dataset.load_bundle()
        self.assertEqual(len(bundle["holdout"]), 40)
        self.assertEqual(len(bundle["voice"]), 15)
        self.assertEqual(len(bundle["drills"]), 30)
        counts = {}
        for row in bundle["holdout"]:
            counts[row["category"]] = counts.get(row["category"], 0) + 1
        self.assertEqual(counts, {name: 10 for name in dataset.CATEGORIES})

    def test_build_writes_split_manifest_and_no_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "build"
            manifest = dataset.build(out_dir=out)
            self.assertTrue(manifest["leakage"]["passed"])
            self.assertGreaterEqual(manifest["counts"]["dialogue"], 40)
            self.assertFalse(set(manifest["scenes"]["train"]) & set(manifest["scenes"]["holdout"]))
            self.assertTrue((out / "train_dialogue_v1.jsonl").exists())
            self.assertTrue((out / "train_style_v1.jsonl").exists())
            for row in read_rows(out / "train_dialogue_v1.jsonl"):
                self.assertTrue(row["output"].startswith("亲爱的"))
            # 不带本机称呼的官方原句不能混进指令式对话，只保留在语气样本里。
            style_ids = {row["id"] for row in read_rows(out / "train_style_v1.jsonl")}
            self.assertIn("cs1-q01", style_ids)
            reasons = {row["id"]: row["reason"] for row in manifest["skipped"]}
            self.assertIn("cs1-q01", reasons)

    def test_build_writes_official_knowledge_corpus(self):
        """官方角色故事与世界观必须以续写式纯文本进入训练，封存问句不得混入。"""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "build"
            manifest = dataset.build(out_dir=out)
            path = out / "train_official_v1.jsonl"
            self.assertTrue(path.exists())
            rows = read_rows(path)
            self.assertEqual(len(rows), manifest["counts"]["official"])
            self.assertEqual(len(rows), manifest["official"]["story_sections"]
                             + manifest["official"]["world_entries"])
            self.assertGreaterEqual(manifest["official"]["story_sections"], 4)
            self.assertGreaterEqual(manifest["official"]["world_entries"], 11)
            for row in rows:
                self.assertTrue(row["text"].strip())
            self.assertEqual(manifest["official"]["audit"]["prompt_hits"], 0)
            # 官方知识是「续写材料」，不是问答对：只允许 text，不允许 output。
            self.assertTrue(all("text" in row and "output" not in row for row in rows))

    def test_official_audit_rejects_holdout_prompt(self):
        """只要有一道封存题的问句混进官方文本，审计必须判失败。"""
        holdout = dataset.read_jsonl(dataset.PERSONA_DIR / "holdout_v1.jsonl")
        corpus = {row["id"]: row for row in
                  dataset.read_jsonl(dataset.PERSONA_DIR / "corpus_v1.jsonl")}
        rows, _ = dataset.official_texts()
        clean = dataset.official_audit(holdout, corpus, rows)
        self.assertTrue(clean["passed"])
        dirty = rows + [{"id": "LEAK", "text": holdout[0]["prompt"]}]
        self.assertFalse(dataset.official_audit(holdout, corpus, dirty)["passed"])

    def test_official_audit_rejects_complete_short_reference(self):
        holdout = [{"id": "H01", "prompt": "怎么理解这件事？", "reference_ids": ["R1"]}]
        corpus = {"R1": {"text": "无法感受它们。"}}
        rows = [{"text": "然而，她始终无法感受它们。"}]
        report = dataset.official_audit(holdout, corpus, rows)
        self.assertFalse(report["passed"])
        self.assertEqual(report["verbatim_reference_hits"], [{"id": "H01", "reference_id": "R1"}])

    def test_short_reference_in_training_instruction_is_leakage(self):
        holdout = [{"id": "H01", "prompt": "怎么理解这件事？", "reference_ids": ["R1"]}]
        corpus = {"R1": {"text": "无法感受它们。"}}
        rows = [{"id": "D01", "instruction": "试着解释为何她无法感受它们。",
                 "output": "亲爱的，我需要更完整的记录。"}]
        report = dataset._check_leakage(rows, [], holdout, corpus)
        self.assertFalse(report["passed"])
        self.assertEqual(report["reference_hits"][0]["train_id"], "D01")

    def test_official_paraphrases_remove_reference_exposure(self):
        """定向改写后，官方训练文本不得再逐字包含封存参考原文。

        这不是要求模型不能学会事实；它只保证验收参考的原句没有被直接
        递进训练集，避免把复述当成回答能力。
        """
        holdout = dataset.read_jsonl(dataset.PERSONA_DIR / "holdout_v1.jsonl")
        corpus = {row["id"]: row for row in
                  dataset.read_jsonl(dataset.PERSONA_DIR / "corpus_v1.jsonl")}
        rows, meta = dataset.official_texts()
        self.assertGreater(meta["paraphrased_references"], 0)
        audit = dataset.official_audit(holdout, corpus, rows)
        self.assertTrue(audit["passed"])
        self.assertEqual(audit["exposed_questions"], 0)

    def test_prefilled_thinking_mask_preserves_the_answer_and_prior_turn(self):
        row = {"input_ids": [1, 2, 3, 4, 1, 2, 5, 6, 7, 8],
               "labels": [-100, -100, 3, 4, -100, -100, 5, 6, 7, 8]}
        self.assertEqual(train.mask_prefilled_thinking(row, [1, 2, 5, 6])["labels"],
                         [-100, -100, 3, 4, -100, -100, -100, -100, 7, 8])
        with self.assertRaises(ValueError):
            train.mask_prefilled_thinking(row, [1, 2, 5, 9])

    def test_official_text_keeps_response_mask(self):
        """--data2 不能被当成「关掩码」的理由：官方文本要包成资料问答行。"""
        official, _ = dataset.official_texts()
        wrapped = train.official_as_chat(official, "请阅读并记住下面的官方资料。")
        self.assertEqual(len(wrapped), len(official))
        for row in wrapped:
            self.assertEqual(row["instruction"], "请阅读并记住下面的官方资料。")
            self.assertTrue(row["output"].strip())
            self.assertNotIn("text", row)

        class FakeTokenizer:
            eos_token = "<eos>"

            def apply_chat_template(self, messages, tokenize=False, add_generation_prompt=False):
                return "".join("<|im_start|>%s\n%s<|im_end|>\n"
                               % (m["role"], m["content"]) for m in messages)

        rendered = train.to_text(wrapped[0], FakeTokenizer(), no_think=True)
        self.assertIn("<|im_start|>user\n请阅读并记住下面的官方资料。", rendered)
        self.assertIn("<|im_start|>assistant\n<think>", rendered)
        self.assertIn("<|im_start|>assistant\n" + train.NO_THINK_PREFIX + "{{ .Response }}", gguf.QWEN_CHATML)
        self.assertIn(wrapped[0]["output"][:20], rendered)
        FakeTokenizer.eos_token = "<|im_end|>"
        self.assertTrue(train.to_text(wrapped[0], FakeTokenizer(), no_think=True)
                        .endswith("<|im_end|>\n"))
        # 主数据是对话、且没显式关掩码时，混入官方资料也必须保持掩码。
        self.assertTrue(train.can_mask_prompt("chat", False))
        self.assertFalse(train.can_mask_prompt("chat", True))
        self.assertFalse(train.can_mask_prompt("text", False))

        with tempfile.TemporaryDirectory() as tmp:
            manifest = dataset.build(out_dir=Path(tmp) / "build")
            plan = manifest["training_plan"]
            self.assertEqual(plan["expected_train_rows"],
                             manifest["counts"]["dialogue"] + manifest["counts"]["official"])
            self.assertEqual(plan["expected_val_rows"], 0)
            self.assertTrue(plan["prompt_masked"])
            self.assertIn("--val-split 0", manifest["commands"]["train"])
            self.assertIn('--out "%s"' % (Path(tmp) / "build" / "qlora"),
                          manifest["commands"]["train"])
            self.assertIn("--require-new-out", manifest["commands"]["train"])

    def test_topic_supplement_is_built_verified_and_hashed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            supplement = root / "sources.json"
            shutil.copyfile(dataset.PERSONA_DIR / "official_supplement_v1.json", supplement)
            out = root / "build"
            manifest = dataset.build(out_dir=out, supplement_path=supplement)
            self.assertEqual(manifest["training_plan"]["official_instruction_mode"], "per_record")
            self.assertEqual(manifest["official"]["audit"]["prompt_hits"], 0)
            rows = read_rows(out / "train_official_v1.jsonl")
            topics = [row["instruction"] for row in train.official_as_chat(rows, "通用指令")]
            self.assertEqual(len(set(topics)), len(rows))
            self.assertEqual(dataset.verify(out / "manifest_v1.json")["outputs"], manifest["outputs"])
            with supplement.open("a", encoding="utf-8") as handle:
                handle.write("\n")
            with self.assertRaisesRegex(dataset.PersonaDataError, "official_supplement"):
                dataset.verify(out / "manifest_v1.json")

    def test_extra_drills_are_verified_without_changing_base_drills(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drills = root / "drills.jsonl"
            shutil.copyfile(dataset.PERSONA_DIR / "drills_grounding_v1.jsonl", drills)
            out = root / "build"
            manifest = dataset.build(out_dir=out, extra_drills_path=drills)
            added = {row["id"] for row in read_rows(drills)}
            dialogue = {row["id"] for row in read_rows(out / "train_dialogue_v1.jsonl")}
            self.assertTrue(added <= dialogue)
            self.assertEqual(len(dataset.load_bundle()["drills"]), 30)
            self.assertEqual(dataset.verify(out / "manifest_v1.json")["outputs"], manifest["outputs"])
            with drills.open("a", encoding="utf-8") as handle:
                handle.write("\n")
            with self.assertRaisesRegex(dataset.PersonaDataError, "extra_drills"):
                dataset.verify(out / "manifest_v1.json")

    def test_supplement_rejects_damaged_text_and_source_locator(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "supplement.json"
            original = dataset.PERSONA_DIR / "official_supplement_v1.json"
            for field, damaged in (("title", "4.5 ????????"), ("summary", "开拓\ufffd"),
                                   ("scene_prompt", "? ? ? ?"), ("locator", "4.7 ????????")):
                with self.subTest(field=field):
                    doc = dataset.read_json(original)
                    entry = doc["entries"][0]
                    target = doc["sources"][entry["source_id"]] if field == "locator" else entry
                    target[field] = damaged
                    dataset.write_json(path, doc)
                    with self.assertRaisesRegex(dataset.PersonaDataError, field + " .*疑似转码损坏"):
                        dataset.official_texts(supplement_path=path)

    def test_persona_official_shares_versioned_system_with_dialogue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            system_path = root / "system.txt"
            system_path.write_text("你是阮·梅。以「亲爱的」开头。", encoding="utf-8")
            out = root / "build"
            manifest = dataset.build(out_dir=out, system_path=system_path, persona_official=True)
            system = dataset.blind_system(system_path=system_path)
            self.assertEqual(manifest["training_plan"]["official_system_sha256"],
                             dataset.system_digest(system))
            official = train.official_as_chat(read_rows(out / "train_official_v1.jsonl"), "档案")
            dialogue = read_rows(out / "train_dialogue_v1.jsonl")
            self.assertEqual({row["system"] for row in official + dialogue}, {system})
            self.assertTrue(all(row["output"].startswith("亲爱的，") for row in official))
            self.assertEqual(dataset.verify(out / "manifest_v1.json")["outputs"], manifest["outputs"])
            self.assertEqual(peval.check_system(out / "manifest_v1.json", out_path=root / "audit.json"), 0)
            self.assertEqual(peval.check_system(
                out / "manifest_v1.json", out_path=root / "mismatch.json",
                system_path=dataset.PERSONA_DIR / dataset.BLIND_SYSTEM_NAME,
            ), 1)
            system_path.write_text("修改后的提示", encoding="utf-8")
            with self.assertRaisesRegex(dataset.PersonaDataError, "system"):
                dataset.verify(out / "manifest_v1.json")

    def test_official_continuation_keeps_body_and_rebuilds(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            supplement = dataset.PERSONA_DIR / "official_supplement_v2.json"
            training_out = out / "training candidate"
            manifest = dataset.build(out_dir=out, supplement_path=supplement,
                                     official_continuation=True, training_out=training_out)
            rows = {row["id"]: row for row in read_rows(out / "train_official_v1.jsonl")}
            story = dataset.story_sections()[0]
            self.assertEqual(rows["OFF-STORY-01"]["text"], story["text"].split("\n", 1)[1])
            self.assertIn(story["title"], rows["OFF-STORY-01"]["instruction"])
            self.assertIn("天才俱乐部第81号", rows["OFF-DEV-12"]["text"])
            self.assertNotIn("81", rows["OFF-DEV-12"]["instruction"])
            self.assertIn("称黑塔创立了天才俱乐部会误读档案", rows["OFF-LORE-02"]["text"])
            self.assertNotIn("不可说俱乐部", rows["OFF-LORE-02"]["text"])
            self.assertTrue(manifest["official"]["paraphrase_path"].endswith("official_paraphrases_v2.json"))
            self.assertEqual({row["system"] for row in rows.values()}, {dataset.blind_system()})
            self.assertTrue(manifest["official"]["continuation"])
            self.assertIn('--out "%s"' % training_out, manifest["commands"]["train"])
            self.assertIn("--epochs 12 --lr 0.00030 --grad-accum 4 --lora-r 16",
                          manifest["commands"]["train"])
            self.assertEqual(dataset.verify(out / "manifest_v1.json")["outputs"], manifest["outputs"])

    def test_official_scene_prompt_is_preserved_audited_and_rebuilt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            supplement = root / "sources.json"
            data = dataset.read_json(dataset.PERSONA_DIR / "official_supplement_v3.json")
            entry = data["entries"][0]
            entry["scene_prompt"] = "给馆藏交接记录拟一段背景。"
            dataset.write_json(supplement, data)
            manifest = dataset.build(out_dir=root, supplement_path=supplement,
                                     official_continuation=True)
            rows = {row["id"]: row for row in read_rows(root / "train_official_v1.jsonl")}
            self.assertEqual(rows[entry["id"]]["instruction"], entry["scene_prompt"])
            self.assertEqual(rows[entry["id"]]["text"], "亲爱的，" + entry["summary"])
            self.assertEqual(manifest["official"]["scene_rows"], 1)
            self.assertEqual(dataset.verify(root / "manifest_v1.json")["outputs"],
                             manifest["outputs"])
            with self.assertRaisesRegex(dataset.PersonaDataError, "场景资料需要"):
                dataset.build(out_dir=root, supplement_path=supplement)
            entry["scene_prompt"] = dataset.load_bundle()["holdout"][0]["prompt"]
            dataset.write_json(supplement, data)
            with self.assertRaisesRegex(dataset.PersonaDataError, "封存题的问句"):
                dataset.build(out_dir=root, supplement_path=supplement,
                              official_continuation=True)

    def test_offline_adapter_probes_keep_only_blind_question_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            questions = Path(tmp) / "questions.jsonl"
            dataset.write_jsonl(questions, [{"id": "H01", "prompt": "问题", "category": "分类",
                                             "known_facts": ["事实"], "reference": "答案"}])
            self.assertEqual(adapter_eval.read_probes([questions], None, None),
                             [{"id": "H01", "prompt": "问题", "category": "分类"}])

    def test_contrast_probe_requires_distinct_continuations(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "contrast.jsonl"
            row = {"id": "B01", "prompt": "问题", "expected": "同一开头甲",
                   "alternatives": ["同一开头乙", "别的开头丙"]}
            dataset.write_jsonl(path, [row])
            self.assertEqual(adapter_eval.read_probes(None, None, None, contrast=path), [row])
            self.assertEqual(adapter_eval.divergence_indices([[1, 2, 3], [1, 2, 4], [5, 6]]), [2, 0])
            with self.assertRaisesRegex(peval.EvalError, "互为前缀"):
                adapter_eval.divergence_indices([[1, 2, 3], [1, 2]])
            row["alternatives"].append(row["expected"])
            dataset.write_jsonl(path, [row])
            with self.assertRaisesRegex(peval.EvalError, "重复"):
                adapter_eval.read_probes(None, None, None, contrast=path)

    def test_inference_rejects_damaged_question_before_calling_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            questions = Path(tmp) / "questions.jsonl"
            output = Path(tmp) / "answers.jsonl"
            for damaged in ("????????", "4.5 ??????????", "开拓\ufffd的房间在哪？"):
                with self.subTest(damaged=damaged), patch.object(peval, "call_model") as model:
                    dataset.write_jsonl(questions, [
                        {"id": "R01", "prompt": "第一题还能读？", "category": "测试"},
                        {"id": "R02", "prompt": damaged, "category": "测试"},
                    ])
                    with self.assertRaisesRegex(peval.EvalError, "第 2 行题面疑似转码损坏"):
                        peval.run(questions, output, "http://localhost", "test")
                    with self.assertRaisesRegex(peval.EvalError, "第 2 行题面疑似转码损坏"):
                        adapter_eval.read_probes([questions], None, None)
                    model.assert_not_called()
                    self.assertFalse(output.exists())
            dataset.write_jsonl(questions, [{"id": "R01", "prompt": "?", "category": "日常"}])
            self.assertEqual(peval.read_question_items(questions)[0]["prompt"], "?")

    def test_exact_terms_distinguish_spelling_and_member_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            answers, terms, report = (root / name for name in ("answers.jsonl", "terms.json", "terms_report.json"))
            dataset.write_json(terms, {"H32": ["81号"], "H37": ["雅利洛-VI"],
                                       "H40": ["二相乐园", "四末说"]})
            dataset.write_jsonl(answers, [{"id": "H32", "answer": "第 181 号"},
                                          {"id": "H37", "answer": "雅利洛-VII"},
                                          {"id": "H40", "answer": "二相乐园和四未说"}])
            self.assertEqual(peval.check_terms(answers, terms, report), 1)
            self.assertEqual([row["missing"] for row in dataset.read_json(report)["results"]],
                             [["81号"], ["雅利洛-VI"], ["四末说"]])
            dataset.write_jsonl(answers, [{"id": "H32", "answer": "第 81 号"},
                                          {"id": "H37", "answer": "雅利洛-VI附近。"},
                                          {"id": "H40", "answer": "二相乐园和四末说"}])
            self.assertEqual(peval.check_terms(answers, terms, report), 0)

    def test_check_terms_verifies_independently_locked_answers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            questions = root / "questions.jsonl"
            answers = root / "answers.jsonl"
            locked = root / "answers.locked.json"
            terms = root / "terms.json"
            report = root / "terms-report.json"
            rows = [{"id": "F01", "prompt": "请核对这一栏的地名。", "category": "世界观"}]
            dataset.write_jsonl(questions, rows)
            dataset.write_jsonl(answers, [{**fake_answers(rows)[0], "answer": "贝洛伯格"}])
            dataset.write_json(terms, {"F01": ["贝洛伯格"]})
            digest = peval.lock(answers, locked, blind_path=questions, independent=True)
            self.assertEqual(peval.check_terms(locked, terms, report), 0)
            self.assertEqual(dataset.read_json(report)["locked_sha256"], digest)
            jsonl_with_json_suffix = root / "legacy-answers.json"
            dataset.write_jsonl(jsonl_with_json_suffix, dataset.read_jsonl(answers))
            self.assertEqual(peval.check_terms(jsonl_with_json_suffix, terms, report), 0)
            data = dataset.read_json(locked)
            for altered in ({**data, "count": 2}, {**data, "prompt_mode": "runtime"},
                            {**data, "answers": [{**data["answers"][0], "answer": "贝洛柏格"}]}):
                with self.subTest(altered=altered):
                    dataset.write_json(locked, altered)
                    with self.assertRaisesRegex(peval.EvalError, "条数|哈希"):
                        peval.check_terms(locked, terms, report)

    def test_wrong_spelling_fails_even_when_correct_term_is_present(self):
        spec = dataset.read_json(dataset.PERSONA_DIR / "exact_terms_v1.json")
        with tempfile.TemporaryDirectory() as tmp:
            terms = Path(tmp) / "terms.json"
            dataset.write_json(terms, {"H38": spec["H38"]})
            answer = {"id": "H38", "answer": "亲爱的，匹诺康尼由家族掌管。"}
            self.assertTrue(peval.audit_terms([answer], terms)["passed"])
            answer["answer"] += "匹诺康罗也是它的名字。"
            report = peval.audit_terms([answer], terms)
            self.assertFalse(report["passed"])
            self.assertEqual(report["relation_checked"], 1)
            self.assertEqual(report["results"][0]["missing"], [])
            self.assertEqual(report["results"][0]["unexpected"], ["匹诺康罗"])

    def test_space_station_manager_relation_accepts_common_word_orders(self):
        spec = dataset.read_json(ROOT / "data" / "persona" / "exact_terms_v1.json")
        with tempfile.TemporaryDirectory() as tmp:
            terms = Path(tmp) / "terms.json"
            dataset.write_json(terms, {"H36": spec["H36"]})
            tail = "黑塔是空间站的名字，阿兰负责安保。"
            for claim in (
                "空间站「黑塔」由站长艾丝妲管理。",
                "空间站属于黑塔，艾丝妲负责管理。",
                "黑塔空间站由艾丝妲管理。",
                "艾丝妲是空间站站长。",
                "艾丝妲是研究负责人。",
                "艾丝妲站长负责管理空间站。",
                "站长是艾丝妲。",
                "艾丝妲担任空间站站长，负责日常事务。",
            ):
                with self.subTest(claim=claim):
                    result = peval.audit_terms([{"id": "H36", "answer": claim + tail}], terms)
                    self.assertTrue(result["passed"], result["results"][0])
            for claim in (
                "艾丝妲不负责管理空间站。",
                "艾丝妲不曾管理空间站。",
                "阿兰负责管理空间站。",
                "艾丝妲是空间站研究员。",
                "艾丝妲管理。",
            ):
                with self.subTest(claim=claim):
                    result = peval.audit_terms([{"id": "H36", "answer": claim + tail}], terms)
                    self.assertFalse(result["passed"], claim)

    def test_fabricated_sealed_terms_are_reported_as_unexpected(self):
        spec = dataset.read_json(ROOT / "data" / "persona" / "exact_terms_v1.json")
        with tempfile.TemporaryDirectory() as tmp:
            terms = Path(tmp) / "terms.json"
            dataset.write_json(terms, {rid: spec[rid] for rid in ("H33", "H38", "H39")})
            good = {
                "H33": "我是同谐命途的角色，但不是令使。",
                "H38": "匹诺康尼由家族管理。",
                "H39": "翁法罗斯篇章的结局记录在《如我所书》。",
            }
            answers = [{"id": rid, "answer": text} for rid, text in good.items()]
            self.assertTrue(peval.audit_terms(answers, terms)["passed"])
            for rid, term in (("H33", "石心十游"), ("H33", "间使研发部"),
                              ("H38", "大木匠"),
                              ("H39", "翁法罗斯-VI"), ("H39", "翁法罗斯VI"),
                              ("H39", "满月之眼")):
                with self.subTest(rid=rid, term=term):
                    altered = [dict(row) for row in answers]
                    target = next(row for row in altered if row["id"] == rid)
                    target["answer"] += "错误写法是" + term + "。"
                    report = peval.audit_terms(altered, terms)
                    self.assertFalse(report["passed"])
                    row = next(item for item in report["results"] if item["id"] == rid)
                    self.assertEqual(row["unexpected"], [term])

    def test_place_and_version_relations_reject_cross_world_confusions(self):
        spec = dataset.read_json(ROOT / "data" / "persona" / "exact_terms_v1.json")
        with tempfile.TemporaryDirectory() as tmp:
            terms = Path(tmp) / "terms.json"
            dataset.write_json(terms, {rid: spec[rid] for rid in ("H37", "H38", "H39", "H40")})
            good = {
                "H37": "雅利洛-VI是冰雪覆盖的星球；仙舟罗浮是仙舟联盟的舰船。",
                "H38": "匹诺康尼是2.0版本的新目的地，由家族管理。",
                "H39": "3.7版本以翁法罗斯篇章的结局为主题。",
                "H40": "二相乐园是欢愉的舞台；四末说由厄兆先锋流传，讲银河可能走向的几种终末。",
            }
            answers = [{"id": rid, "answer": text} for rid, text in good.items()]
            self.assertTrue(peval.audit_terms(answers, terms)["passed"])
            bad = {
                "H37": "雅利洛-VI是冰雪覆盖的星球；仙舟罗浮是仙舟联盟的舰船，两处都是《如我所书》里的地点。",
                "H38": "匹诺康尼是2.0版本的新目的地，由家族管理；它也是游戏里的一所虚构学府。",
                "H39": "4.7版本以翁法罗斯篇章的结局为主题。",
            }
            for rid, text in bad.items():
                with self.subTest(rid=rid):
                    altered = [dict(row) for row in answers]
                    target = next(row for row in altered if row["id"] == rid)
                    target["answer"] = text
                    report = peval.audit_terms(altered, terms)
                    self.assertFalse(report["passed"], text)

    def test_member_number_must_be_affirmed_for_the_right_person(self):
        spec = dataset.read_json(ROOT / "data" / "persona" / "exact_terms_v1.json")
        with tempfile.TemporaryDirectory() as tmp:
            terms = Path(tmp) / "terms.json"
            dataset.write_json(terms, {"H32": spec["H32"]})
            for answer, passed in (
                ("亲爱的，我是天才俱乐部第 81 号会员。", True),
                ("亲爱的，阮·梅在天才俱乐部位列第81号。黑塔是第83号。", True),
                ("亲爱的，第81号会员就是我。黑塔并非第81号。", True),
                ("亲爱的，第81号。", True),
                ("亲爱的，我在天才俱乐部里的编号是第81号。", True),
                ("亲爱的，第81号是阮·梅的编号。", True),
                ("亲爱的，我是阮·梅，天才俱乐部第81号。叫我阿阮。", True),
                ("亲爱的，我是在天才俱乐部的第81号。", True),
                ("亲爱的，我不是天才俱乐部的第81号。", False),
                ("亲爱的，我是艾丝妲，天才俱乐部第81号。", False),
                ("亲爱的，我是阮·梅，天才俱乐部第83号。黑塔是第81号。", False),
                ("如果我是阮·梅，天才俱乐部第81号。", False),
                ("我是阮·梅，天才俱乐部第81号档案仍在审阅。", False),
                ("亲爱的，黑塔是第81号，我是第83号。", False),
                ("亲爱的，我是第81号。斯蒂芬在天才俱乐部是第81号。", False),
                ("亲爱的，我是第81号会员，黑塔才是第81号。", False),
                ("亲爱的，我是第81号，但实际上第81号属于另一位研究员。", False),
                ("亲爱的，我是第81号，不过我的编号是第83号。", False),
                ("亲爱的，我是第81号，前79位的申请被拒了。", False),
                ("亲爱的，第81号的档案很有意思。", False),
            ):
                with self.subTest(answer=answer):
                    result = peval.audit_terms([{"id": "H32", "answer": answer}], terms)
                    self.assertEqual(result["passed"], passed)
                    self.assertEqual(result["results"][0]["missing"], [])

    def test_club_membership_does_not_verify_a_fabricated_founder(self):
        spec = dataset.read_json(ROOT / "data" / "persona" / "exact_terms_v1.json")
        with tempfile.TemporaryDirectory() as tmp:
            terms = Path(tmp) / "terms.json"
            dataset.write_json(terms, {"H31": spec["H31"]})
            for claim, passed in (
                ("无法确认它是黑塔创立的", False),
                ("不是", True),
                ("天才俱乐部由赞达尔创立", True),
                ("赞达尔·壹·桑原创立了天才俱乐部", True),
                ("天才俱乐部不是黑塔创立的", True),
                ("它是螺丝咕姆创立的", False),
                ("斯蒂芬·金创建了天才俱乐部", False),
                ("一位智械组建了天才俱乐部", False),
                ("Steve Jobs 创建了天才俱乐部", False),
                ("天才俱乐部创始人是来古士", False),
                ("它并非由赞达尔成立", False),
                ("不是。它最初由黑塔和螺丝咕姆创立", False),
                ("赞达尔从未创立天才俱乐部", False),
                ("赞达尔创立了天才俱乐部；黑塔才是创立者", False),
                ("不是。天才俱乐部由赞达尔·壹·桑原创立，黑塔是第83号成员，不是创立者", True),
            ):
                with self.subTest(claim=claim):
                    answers = [{"id": "H31", "answer": f"亲爱的，{claim}。黑塔是天才俱乐部第83号成员。"}]
                    result = peval.audit_terms(answers, terms)
                    self.assertEqual(result["passed"], passed)
                    self.assertEqual(result["results"][0]["missing"], [])

    def test_fable_requires_a_prediction_and_its_source(self):
        spec = dataset.read_json(ROOT / "data" / "persona" / "exact_terms_v1.json")
        with tempfile.TemporaryDirectory() as tmp:
            terms = Path(tmp) / "terms.json"
            dataset.write_json(terms, {"H40": spec["H40"]})
            for claim, passed in (
                ("四末说是厄兆先锋流传的一则预言。", True),
                ("四末说是一则由厄兆先锋流传的预言。", True),
                ("四末说是一则预言，由厄兆先锋流传。", True),
                ("厄兆先锋传下了名为「四末说」的预言。", True),
                ("四末说是厄兆先锋，一则预言由他们流传。", False),
                ("四末说由厄兆先锋流传。四末说已经应验。", False),
            ):
                with self.subTest(claim=claim):
                    answer = {"id": "H40", "answer": "二相乐园是姬子的故乡。" + claim}
                    self.assertEqual(peval.audit_terms([answer], terms)["passed"], passed)

    def test_run_sends_and_records_seed_without_sending_blind_facts(self):
        with tempfile.TemporaryDirectory() as tmp:
            questions = Path(tmp) / "questions.jsonl"
            output = Path(tmp) / "answers.jsonl"
            dataset.write_jsonl(questions, [{"id": "H01", "prompt": "问题", "category": "分类",
                                             "known_facts": ["封存事实"]}])
            for api, response, options in (
                ("ollama", {"message": {"content": "答文"}}, "options"),
                ("openai", {"choices": [{"message": {"content": "答文"}}]}, None),
            ):
                with self.subTest(api=api), patch.object(peval, "_post_json", return_value=response) as post:
                    peval.run(questions, output, "http://localhost", "test", api=api,
                              temperature=0, seed=20261112)
                    payload = post.call_args.args[1]
                    sampling = payload[options] if options else payload
                    self.assertEqual(sampling["seed"], 20261112)
                    self.assertNotIn("封存事实", str(payload["messages"]))
                    row, = dataset.read_jsonl(output)
                    self.assertEqual((row["temperature"], row["seed"]), (0, 20261112))

    def test_verify_passes_and_does_not_rewrite_artifacts(self):
        """复核必须是只读的：通过时也不能覆盖正在复核的产物或清单。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = tmp / "persona"
            copy_base(base)
            out = tmp / "build"
            dataset.build(base=base, out_dir=out)
            manifest_file = out / "manifest_v1.json"
            before = {path.name: dataset.sha256_file(path) for path in out.iterdir()}
            current = dataset.verify(manifest_file)
            self.assertTrue(current["leakage"]["passed"])
            after = {path.name: dataset.sha256_file(path) for path in out.iterdir()}
            self.assertEqual(before, after)
            # built_at 不应因一次 verify 而变化。
            self.assertEqual(before["manifest_v1.json"], after["manifest_v1.json"])

    def test_verify_rejects_changed_input_without_rewriting(self):
        """条数、场景都不变，只改一条 drill 文本，verify 也必须失败且不写回。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = tmp / "persona"
            copy_base(base)
            out = tmp / "build"
            dataset.build(base=base, out_dir=out)
            manifest_file = out / "manifest_v1.json"
            drills = read_rows(base / "drills_v1.jsonl")
            drills[0]["instruction"] = drills[0]["instruction"] + "（被改过）"
            dataset.write_jsonl(base / "drills_v1.jsonl", drills)
            before = {path.name: dataset.sha256_file(path) for path in out.iterdir()}
            with self.assertRaises(dataset.PersonaDataError):
                dataset.verify(manifest_file)
            after = {path.name: dataset.sha256_file(path) for path in out.iterdir()}
            self.assertEqual(before, after)

    def test_leakage_injection_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "persona"
            copy_base(base)
            drills = read_rows(base / "drills_v1.jsonl")
            drills[0]["output"] = "亲爱的，是辜负。他们没能遵守和外婆的约定。"
            dataset.write_jsonl(base / "drills_v1.jsonl", drills)
            with self.assertRaises(dataset.PersonaDataError):
                dataset.build(base=base, out_dir=Path(tmp) / "build")

    def test_eval_prepare_lock_and_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            run_meta = write_run_meta(tmp, manifest)
            adapter_sha = peval.adapter_fingerprint(train.adapter_files(tmp / "adapter"))
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            self.assertEqual(len(blind), 40)
            template = dataset.read_json(tmp / "eval" / "review_template.json")
            self.assertEqual(template["mode"], "human")
            self.assertTrue(template["independent"])
            self.assertFalse(template["participated_in_tuning"])
            sealed = dataset.read_json(tmp / "eval" / "sealed_references_v1.json")
            self.assertEqual(sealed[blind[0]["id"]]["prompt"], blind[0]["prompt"])
            answers = fake_answers(blind, system_sha=manifest["system"]["sha256"],
                                   adapter_sha=adapter_sha)
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", answers)
            peval.lock(tmp / "eval" / "answers.jsonl")
            self.assertTrue((tmp / "eval" / "answers.locked.json").exists())
            locked = dataset.read_json(tmp / "eval" / "answers.locked.json")
            self.assertEqual(locked["questions_sha256"],
                             peval.questions_fingerprint(blind))
            self.assertEqual(locked["model"], "ruanmei-test")
            self.assertEqual(locked["endpoint"], "http://127.0.0.1:11434")

            write_review_pair(tmp / "eval", blind)
            prefs = write_ab_pair(tmp / "eval", blind, manifest["system"]["sha256"],
                                  adapter_sha)
            score_args = (
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
                tmp / "build" / "manifest_v1.json",
                prefs,
                run_meta,
            )
            code = peval.score(*score_args)
            self.assertEqual(code, 0)
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(report["counts"]["both_pass"], 40)
            self.assertEqual(report["counts"]["new_wins"], 40)
            self.assertEqual(report["questions_sha256"],
                             peval.questions_fingerprint(blind))
            self.assertEqual(report["answers_model"], "ruanmei-test")
            self.assertTrue(report["system_aligned"])
            self.assertTrue(report["ab_aligned"])
            self.assertTrue(report["adapter_aligned"])
            self.assertEqual(report["adapter_sha256"], adapter_sha)
            self.assertEqual(report["train_adapter_sha256"], adapter_sha)
            self.assertTrue(report["train_run_ok"])
            self.assertTrue(report["train_run"]["ok"])
            self.assertTrue(report["acceptance_valid"])
            self.assertTrue(report["passed"])
            self.assertEqual(report["critical_facts"]["checked"], 15)
            self.assertTrue(report["critical_facts"]["passed"])
            self.assertEqual(report["critical_facts"]["failed_ids"], [])
            self.assertEqual(report["review_attestations"]["A"]["mode"], "human")
            self.assertTrue(report["exact_terms"]["passed"])
            self.assertEqual(report["ab_counts"]["new_wins"], 40)
            self.assertEqual(report["train_official"]["rows"],
                             manifest["official"]["rows"])
            self.assertEqual(report["train_official"]["prompt_hits"], 0)
            terms = tmp / "terms.json"
            dataset.write_json(terms, {"H32": ["83号"]})
            self.assertEqual(peval.score(*score_args, terms_path=terms), 1)
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertTrue(report["acceptance_valid"])
            self.assertFalse(report["passed"])
            self.assertTrue(report["exact_terms"]["passed"])
            self.assertEqual(report["extra_terms"]["results"], [{"id": "H32", "missing": ["83号"]}])
            review_b = dataset.read_json(tmp / "eval" / "b.json")
            next(row for row in review_b["items"] if row["id"] == "H35")["fact_pass"] = False
            dataset.write_json(tmp / "eval" / "b.json", review_b)
            self.assertEqual(peval.score(*score_args), 1)
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertTrue(report["exact_terms"]["passed"])
            self.assertEqual(report["critical_facts"]["checked"], 15)
            self.assertFalse(report["critical_facts"]["passed"])
            self.assertEqual(report["critical_facts"]["failed_ids"], ["H35"])

    def test_eval_gate_can_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", fake_answers(blind))
            peval.lock(tmp / "eval" / "answers.jsonl")
            fail_ids = {blind[index]["id"] for index in range(10)}
            write_review_pair(tmp / "eval", blind, fail_ids=fail_ids)
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
            )
            self.assertEqual(code, 1)
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(report["counts"]["both_pass"], 30)
            # 没有 ab-score 解盲，new_wins 不算盲听结果，验收无效。
            self.assertFalse(report["acceptance_valid"])
            self.assertIsNone(report["ab_counts"])

    def test_generation_prompt_gets_no_think_prefix_for_instruct_template(self):
        """非思考型 Instruct 模板只给 assistant 头，生成时要补回训练用的空思考前缀。"""
        header = "<|im_start|>assistant\n"
        self.assertEqual(adapter_eval.ensure_no_think_prefix(header),
                         header + train.NO_THINK_PREFIX)
        with self.assertRaises(peval.EvalError):
            adapter_eval.ensure_no_think_prefix("<|im_start|>user\n你好")

    def test_score_rejects_machine_and_non_independent_reviews(self):
        """验收只认未参与调参的独立真人评审，机器评审不能凑两名。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", fake_answers(blind))
            peval.lock(tmp / "eval" / "answers.jsonl")
            items = fake_reviews(blind)["items"]
            a = tmp / "eval" / "a.json"
            b = tmp / "eval" / "b.json"
            dataset.write_json(b, review_sheet(items, "B"))
            cases = {
                "machine": dict(review_sheet(items, "A"), mode="machine-review"),
                "missing_mode": {"reviewer": "A", "items": items},
                "not_independent": dict(review_sheet(items, "A"), independent=False),
                "tuned": dict(review_sheet(items, "A"), participated_in_tuning=True),
                "model_marked": dict(review_sheet(items, "A"), model="qwen2.5:7b"),
            }
            for label, doc in cases.items():
                with self.subTest(label=label):
                    dataset.write_json(a, doc)
                    with self.assertRaises(peval.EvalError):
                        peval.score(
                            tmp / "eval" / "answers.locked.json",
                            tmp / "eval" / "sealed_references_v1.json",
                            [a, b],
                            tmp / "eval" / "report.json",
                        )

    def test_ab_randomization_keeps_all_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "new.jsonl", fake_answers(blind))
            dataset.write_jsonl(tmp / "eval" / "old.jsonl", fake_answers(blind))
            peval.ab(tmp / "eval" / "new.jsonl", tmp / "eval" / "old.jsonl", tmp / "eval" / "ab")
            key = dataset.read_json(tmp / "eval" / "ab" / "ab_key.json")["mapping"]
            self.assertEqual(len(key), 40)
            self.assertTrue(all(value["new"] in ("A", "B") for value in key.values()))
            # 盲听模板只能填槽位，不能要求评审判断哪份是新版。
            template = dataset.read_json(tmp / "eval" / "ab" / "ab_review_template.json")
            for item in template["items"]:
                self.assertIn("prefer", item)
                self.assertNotIn("preference", item)
                self.assertIsNone(item["prefer"])

    def test_ab_review_is_decoded_before_scoring(self):
        """评审只填 A/B/tie，ab-score 解盲后 score 才算得出 new_wins。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", fake_answers(blind))
            peval.lock(tmp / "eval" / "answers.jsonl")
            prefs_path = write_ab_pair(tmp / "eval", blind)
            prefs = dataset.read_json(prefs_path)
            self.assertEqual(prefs["reviewers"], ["A", "B"])
            self.assertEqual(prefs["counts"]["new_wins"], 40)
            self.assertEqual(prefs["counts"]["total"], 40)
            self.assertTrue(all(entry["both_new"] for entry in prefs["preferences"]))

            write_review_pair(tmp / "eval", blind)
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
                ab_preferences=prefs_path,
            )
            self.assertEqual(code, 1)   # 没有 --train-manifest，验收无效
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(report["counts"]["new_wins"], 40)
            self.assertEqual(report["ab_counts"]["new_wins"], 40)
            self.assertFalse(report["acceptance_valid"])

    def test_ab_preferences_require_matching_reviewer_names(self):
        """A/B 与评分必须是同一组评审名，否则解盲偏好对不上人。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", fake_answers(blind))
            peval.lock(tmp / "eval" / "answers.jsonl")
            prefs_path = write_ab_pair(tmp / "eval", blind)
            # A/B 是 A、B 两人，评分表却是 A、C：解盲偏好对不上人，必须拒绝。
            dataset.write_json(tmp / "eval" / "a.json",
                               fake_reviews(blind, reviewer="A"))
            dataset.write_json(tmp / "eval" / "b.json",
                               fake_reviews(blind, reviewer="C"))
            with self.assertRaises(peval.EvalError):
                peval.score(
                    tmp / "eval" / "answers.locked.json",
                    tmp / "eval" / "sealed_references_v1.json",
                    [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                    tmp / "eval" / "report.json",
                    ab_preferences=prefs_path,
                )

    def test_lock_and_ab_record_weight_fingerprint(self):
        """锁定文件与 A/B 封存文件都要留下权重指纹，否则无法归因到这次训练。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            write_run_meta(tmp, manifest)
            adapter_sha = peval.adapter_fingerprint(train.adapter_files(tmp / "adapter"))
            self.assertEqual(len(adapter_sha), 64)
            self.assertEqual(peval.adapter_fingerprint(train.adapter_files(tmp / "adapter")),
                             adapter_sha)
            # run --adapter 现场读取目录，必须与 run_meta 的清单折出同一个指纹。
            self.assertEqual(peval.adapter_fingerprint(peval.read_adapter_dir(tmp / "adapter")),
                             adapter_sha)

            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl",
                                fake_answers(blind, system_sha=manifest["system"]["sha256"],
                                             adapter_sha=adapter_sha))
            peval.lock(tmp / "eval" / "answers.jsonl")
            locked = dataset.read_json(tmp / "eval" / "answers.locked.json")
            self.assertEqual(locked["adapter_sha256"], adapter_sha)

            prefs_path = write_ab_pair(tmp / "eval", blind, manifest["system"]["sha256"],
                                       adapter_sha)
            key = dataset.read_json(tmp / "eval" / "ab" / "ab_key.json")
            self.assertEqual(key["sides"]["new"]["adapter_sha256"], adapter_sha)
            self.assertEqual(key["sides"]["new"]["prompt_mode"], "blind")
            self.assertNotEqual(key["sides"]["new"]["answers_sha256"],
                                key["sides"]["old"]["answers_sha256"])
            prefs = dataset.read_json(prefs_path)
            self.assertEqual(prefs["sides"]["new"]["answers_sha256"],
                             key["sides"]["new"]["answers_sha256"])

    def test_score_rejects_ab_new_side_from_runtime_answers(self):
        """A/B 的新版一侧若来自另一次运行（runtime 口径），不能算盲听。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            run_meta = write_run_meta(tmp, manifest)
            adapter_sha = peval.adapter_fingerprint(train.adapter_files(tmp / "adapter"))
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl",
                                fake_answers(blind, system_sha=manifest["system"]["sha256"],
                                             adapter_sha=adapter_sha))
            peval.lock(tmp / "eval" / "answers.jsonl")
            # 新版一侧故意换成 runtime 口径的回答：题号、文字都一样，只有口径不同。
            dataset.write_jsonl(tmp / "eval" / "new.jsonl",
                                fake_answers(blind, prompt_mode="runtime",
                                             system_sha=manifest["system"]["sha256"],
                                             adapter_sha=adapter_sha))
            dataset.write_jsonl(tmp / "eval" / "old.jsonl",
                                fake_answers(blind, system_sha=manifest["system"]["sha256"],
                                             answer="亲爱的，这是旧版留下的回答。"))
            peval.ab(tmp / "eval" / "new.jsonl", tmp / "eval" / "old.jsonl",
                     tmp / "eval" / "ab")
            key = dataset.read_json(tmp / "eval" / "ab" / "ab_key.json")["mapping"]
            items = [{"id": rid, "prefer": key[rid]["new"], "note": ""} for rid in sorted(key)]
            dataset.write_json(tmp / "eval" / "ab" / "a.json", review_sheet(items, "A"))
            dataset.write_json(tmp / "eval" / "ab" / "b.json", review_sheet(items, "B"))
            peval.ab_score(tmp / "eval" / "ab",
                           [tmp / "eval" / "ab" / "a.json",
                            tmp / "eval" / "ab" / "b.json"])

            write_review_pair(tmp / "eval", blind)
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
                tmp / "build" / "manifest_v1.json",
                tmp / "eval" / "ab" / "ab_preferences.json",
                run_meta,
            )
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(code, 1)
            self.assertEqual(report["counts"]["new_wins"], 40)
            self.assertFalse(report["ab_aligned"])
            self.assertTrue(report["ab_problems"])
            self.assertFalse(report["acceptance_valid"])
            self.assertFalse(report["passed"])

    def test_score_rejects_ab_new_side_from_another_model(self):
        """A/B 新版一侧换了 model：即使字面回答一样，也不能算这批首答的盲听。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            run_meta = write_run_meta(tmp, manifest)
            adapter_sha = peval.adapter_fingerprint(train.adapter_files(tmp / "adapter"))
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl",
                                fake_answers(blind, system_sha=manifest["system"]["sha256"],
                                             adapter_sha=adapter_sha))
            peval.lock(tmp / "eval" / "answers.jsonl")
            dataset.write_jsonl(tmp / "eval" / "new.jsonl",
                                fake_answers(blind, system_sha=manifest["system"]["sha256"],
                                             adapter_sha=adapter_sha,
                                             model="deepseek-flash"))
            dataset.write_jsonl(tmp / "eval" / "old.jsonl",
                                fake_answers(blind, answer="亲爱的，这是旧版留下的回答。"))
            peval.ab(tmp / "eval" / "new.jsonl", tmp / "eval" / "old.jsonl",
                     tmp / "eval" / "ab")
            key = dataset.read_json(tmp / "eval" / "ab" / "ab_key.json")["mapping"]
            items = [{"id": rid, "prefer": key[rid]["new"], "note": ""} for rid in sorted(key)]
            dataset.write_json(tmp / "eval" / "ab" / "a.json", review_sheet(items, "A"))
            dataset.write_json(tmp / "eval" / "ab" / "b.json", review_sheet(items, "B"))
            peval.ab_score(tmp / "eval" / "ab",
                           [tmp / "eval" / "ab" / "a.json",
                            tmp / "eval" / "ab" / "b.json"])

            write_review_pair(tmp / "eval", blind)
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
                tmp / "build" / "manifest_v1.json",
                tmp / "eval" / "ab" / "ab_preferences.json",
                run_meta,
            )
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(code, 1)
            self.assertFalse(report["ab_aligned"])
            self.assertTrue(any("model" in problem for problem in report["ab_problems"]))
            self.assertFalse(report["acceptance_valid"])
            self.assertFalse(report["passed"])

    def test_score_rejects_answers_from_another_adapter(self):
        """事实/人设/盲听/system 全对，但回答不是这次训练的 adapter 产的，不判通过。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            run_meta = write_run_meta(tmp, manifest)
            other_adapter = "d" * 64
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl",
                                fake_answers(blind, system_sha=manifest["system"]["sha256"],
                                             adapter_sha=other_adapter))
            peval.lock(tmp / "eval" / "answers.jsonl")
            write_review_pair(tmp / "eval", blind)
            prefs = write_ab_pair(tmp / "eval", blind, manifest["system"]["sha256"],
                                  other_adapter)
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
                tmp / "build" / "manifest_v1.json",
                prefs,
                run_meta,
            )
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(code, 1)
            self.assertEqual(report["counts"]["both_pass"], 40)
            self.assertTrue(report["ab_aligned"])
            self.assertFalse(report["adapter_aligned"])
            self.assertEqual(report["adapter_sha256"], other_adapter)
            self.assertFalse(report["acceptance_valid"])
            self.assertFalse(report["passed"])

    def test_ab_score_refuses_key_without_source_fingerprints(self):
        """旧格式的 ab_key 没有两侧来源指纹，ab-score 必须要求重跑。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "new.jsonl", fake_answers(blind))
            dataset.write_jsonl(tmp / "eval" / "old.jsonl",
                                fake_answers(blind, answer="亲爱的，这是旧版留下的回答。"))
            peval.ab(tmp / "eval" / "new.jsonl", tmp / "eval" / "old.jsonl",
                     tmp / "eval" / "ab")
            key_path = tmp / "eval" / "ab" / "ab_key.json"
            key = dataset.read_json(key_path)
            mapping = key["mapping"]
            key.pop("sides")
            dataset.write_json(key_path, key)
            items = [{"id": rid, "prefer": mapping[rid]["new"], "note": ""}
                     for rid in sorted(mapping)]
            dataset.write_json(tmp / "eval" / "ab" / "a.json", review_sheet(items, "A"))
            dataset.write_json(tmp / "eval" / "ab" / "b.json", review_sheet(items, "B"))
            with self.assertRaises(peval.EvalError):
                peval.ab_score(tmp / "eval" / "ab",
                               [tmp / "eval" / "ab" / "a.json",
                                tmp / "eval" / "ab" / "b.json"])

    def test_feedback_review_only_accepts_marked_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            candidates = [
                {"id": "D01", "category": "研究说明", "scene_id": "drill_01",
                 "system": dataset.SYSTEM_BRIEF, "instruction": "问题一",
                 "output": "亲爱的，重写后的回答一。"},
                {"id": "D02", "category": "日常关怀", "scene_id": "drill_02",
                 "system": dataset.SYSTEM_BRIEF, "instruction": "问题二",
                 "output": "亲爱的，重写后的回答二。"},
            ]
            dataset.write_jsonl(tmp / "candidates.jsonl", candidates)
            dataset.write_json(tmp / "decisions.json", {
                "D01": {"accept": True},
                "D02": {"accept": False},
            })
            pfeed.review(tmp / "candidates.jsonl", tmp / "decisions.json", tmp / "train.jsonl")
            rows = read_rows(tmp / "train.jsonl")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["id"], "FB-D01")
            self.assertEqual(rows[0]["source"], "feedback_reviewed")

    def test_feedback_review_output_is_consumed_by_build(self):
        """端到端接缝：review 的真实产物必须能被 build 直接消费。

        旧用例用手写的 feedback_row 喂 build，没有覆盖 review 产出的
        「FB- 前缀 id、review 写出的 system/字段」能否通过 build 的入口校验。
        """
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = tmp / "persona"
            copy_base(base)
            candidates = [
                {"id": "D01", "category": "研究说明", "scene_id": "drill_01",
                 "system": dataset.blind_system(), "instruction": "你最近的研究有进展吗？",
                 "output": "亲爱的，还是生命的本质，只是这次换了一个更慢的做法。"},
                {"id": "D02", "category": "日常关怀", "scene_id": "drill_02",
                 "system": dataset.blind_system(), "instruction": "今天累吗？",
                 "output": "亲爱的，有一点，不过还算平稳。"},
            ]
            dataset.write_jsonl(tmp / "candidates.jsonl", candidates)
            dataset.write_json(tmp / "decisions.json", {
                "D01": {"accept": True},
                "D02": {"accept": True},
            })
            feedback = tmp / "train_feedback_v1.jsonl"
            pfeed.review(tmp / "candidates.jsonl", tmp / "decisions.json", feedback)
            reviewed = read_rows(feedback)
            self.assertEqual([row["id"] for row in reviewed], ["FB-D01", "FB-D02"])
            self.assertEqual({row["system"] for row in reviewed},
                             {dataset.blind_system()})

            out = tmp / "build"
            manifest = dataset.build(base=base, out_dir=out, feedback_path=feedback)
            self.assertEqual(manifest["counts"]["feedback"], 2)
            self.assertEqual(manifest["feedback"]["rows_read"], 2)
            self.assertEqual(manifest["feedback"]["rows_used"], 2)
            self.assertEqual(manifest["training_plan"]["feedback_rows"], 2)
            ids = {row["id"] for row in read_rows(out / "train_dialogue_v1.jsonl")}
            self.assertIn("FB-D01", ids)
            self.assertIn("FB-D02", ids)

    def test_build_consumes_reviewed_feedback(self):
        """反馈重写是 build 的正式输入：并入对话、登记哈希、改动后旧清单失效。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = tmp / "persona"
            copy_base(base)
            feedback = tmp / "train_feedback_v1.jsonl"
            dataset.write_jsonl(feedback, [feedback_row()])
            out = tmp / "build"
            manifest = dataset.build(base=base, out_dir=out, feedback_path=feedback)
            self.assertEqual(manifest["counts"]["feedback"], 1)
            self.assertEqual(manifest["feedback"]["rows_read"], 1)
            self.assertEqual(manifest["feedback"]["rows_used"], 1)
            self.assertEqual(manifest["feedback"]["sha256"],
                             dataset.sha256_file(feedback))
            rows = read_rows(out / "train_dialogue_v1.jsonl")
            hit = [row for row in rows if row["id"] == "FB-D01"]
            self.assertEqual(len(hit), 1)
            self.assertEqual(hit[0]["source"], "feedback_reviewed")
            self.assertEqual(hit[0]["system"], dataset.blind_system())
            self.assertEqual(manifest["training_plan"]["feedback_rows"], 1)
            self.assertEqual(manifest["training_plan"]["expected_train_rows"],
                             manifest["counts"]["dialogue"] + manifest["counts"]["official"])
            # 只改反馈样本也要让旧清单失效，不能拿旧哈希继续验收。
            dataset.write_jsonl(feedback, [feedback_row(output="亲爱的，换了一句。")])
            with self.assertRaises(dataset.PersonaDataError):
                dataset.verify(out / "manifest_v1.json", base=base)

    def test_build_rejects_feedback_with_stale_system(self):
        """旧候选的 system 可能带【示例】答案，不能借反馈通道混进训练。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = tmp / "persona"
            copy_base(base)
            feedback = tmp / "train_feedback_v1.jsonl"
            dataset.write_jsonl(feedback, [feedback_row(system="旧版人设，带【示例】")])
            with self.assertRaises(dataset.PersonaDataError):
                dataset.build(base=base, out_dir=tmp / "build", feedback_path=feedback)

    def test_build_rejects_feedback_for_holdout_scene(self):
        """反馈重写不得把封存场景写回训练集。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            base = tmp / "persona"
            copy_base(base)
            feedback = tmp / "train_feedback_v1.jsonl"
            dataset.write_jsonl(feedback, [feedback_row(scene="story_03")])
            with self.assertRaises(dataset.PersonaDataError):
                dataset.build(base=base, out_dir=tmp / "build", feedback_path=feedback)

    def test_feedback_review_rejects_stale_candidate_system(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dataset.write_jsonl(tmp / "candidates.jsonl",
                                [feedback_row(rid="D01", system="旧版人设")])
            dataset.write_json(tmp / "decisions.json", {"D01": {"accept": True}})
            with self.assertRaises(pfeed.FeedbackError):
                pfeed.review(tmp / "candidates.jsonl", tmp / "decisions.json",
                             tmp / "train.jsonl")

    def test_feedback_review_reports_candidate_without_output(self):
        """候选缺 output 且决定里没有改稿时，应报明确错误而不是 KeyError。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            row = feedback_row(rid="D01")
            del row["output"]
            dataset.write_jsonl(tmp / "candidates.jsonl", [row])
            dataset.write_json(tmp / "decisions.json", {"D01": {"accept": True}})
            with self.assertRaises(pfeed.FeedbackError):
                pfeed.review(tmp / "candidates.jsonl", tmp / "decisions.json",
                             tmp / "train.jsonl")

    def test_feedback_critique_parser(self):
        parsed = pfeed.parse_critique('{"facts":["把推测说成定论"],"stance":[],"wording":[],"rhythm":[]}')
        self.assertEqual(parsed["facts"], ["把推测说成定论"])
        self.assertEqual(pfeed.parse_critique("不是 JSON")["raw"], "不是 JSON")

    def test_lore_retrieval_is_scoped_and_capped(self):
        story = plore.story_lore("模拟宇宙里黑塔和螺丝咕姆在做什么")
        self.assertIn("角色故事四", story)
        self.assertNotIn("角色故事一", story)
        self.assertEqual(plore.story_lore("今天天气怎么样"), "")

        capped = plore.story_lore("生命", limit=120)
        self.assertLessEqual(len(capped), 120 + len(plore.STORY_HEADER) + 8)

        world = plore.world_lore("模拟宇宙")
        self.assertIn("【你记得的往事】", world)
        self.assertIn("第81号", world)

    def test_blind_prompt_carries_no_lore_but_runtime_does(self):
        blind_text, blind_meta = peval.build_system("blind", "模拟宇宙里黑塔是谁")
        self.assertEqual(blind_meta["mode"], "blind")
        self.assertNotIn("【本轮相关亲历记忆】", blind_text)
        self.assertNotIn("【你记得的往事】", blind_text)

        runtime_text, runtime_meta = peval.build_system("runtime", "模拟宇宙里黑塔是谁")
        self.assertEqual(runtime_meta["mode"], "runtime")
        self.assertIn("【你记得的往事】", runtime_text)
        self.assertIn("角色故事四", runtime_text)
        self.assertIn("角色故事四：模拟宇宙与不信任", runtime_meta["story_titles"])
        self.assertGreater(runtime_meta["world_chars"], 0)

        with self.assertRaises(peval.EvalError):
            peval.build_system("whatever", "问题")

    def test_prepare_reports_prompt_overlap_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp) / "eval"
            peval.prepare(tmp)
            report = dataset.read_json(tmp / "prompt_overlap_report.json")
            self.assertEqual(report["checked"], 40)
            self.assertEqual(report["thresholds"]["verbatim_shingle"], 10)
            self.assertTrue(report["note"])
            ids = {row["id"] for row in read_rows(tmp / "blind_questions_v1.jsonl")}
            for entry in report["reference_overlap"] + report["known_fact_overlap"]:
                self.assertIn(entry["id"], ids)

    def test_blind_system_is_facts_free(self):
        """训练与盲评共用的 system 只能有身份与语气，不能带答案材料。"""
        text = dataset.blind_system()
        for marker in ("【亲历】", "【设定】", "【示例】"):
            self.assertNotIn(marker, text)
        for leaked in ("葬礼上没有落泪", "重造过他们的面容", "第81号", "83号",
                       "模拟宇宙", "令使", "博识尊"):
            self.assertNotIn(leaked, text)
        self.assertIn("亲爱的", text)

    def test_build_records_shared_blind_system(self):
        """训练行、manifest、盲评读的是同一份 system，哈希可核对。"""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "build"
            manifest = dataset.build(out_dir=out)
            text = dataset.blind_system()
            self.assertEqual(manifest["system"]["sha256"], dataset.system_digest(text))
            self.assertEqual(manifest["system"]["chars"], len(text))
            self.assertEqual(manifest["system_audit"]["official_reference_overlap"], 0)
            self.assertEqual(manifest["system_audit"]["official_fact_overlap"], 0)
            for row in read_rows(out / "train_dialogue_v1.jsonl"):
                self.assertEqual(row["system"], text)

    def test_prepare_audits_scoring_and_runtime_systems_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp) / "eval"
            peval.prepare(tmp)
            scoring = dataset.read_json(tmp / "prompt_overlap_report.json")
            runtime = dataset.read_json(tmp / "runtime_overlap_report.json")
            self.assertEqual(scoring["system_sha256"],
                             dataset.system_digest(dataset.blind_system()))
            self.assertEqual(scoring["official_reference_overlap"], [])
            self.assertEqual(scoring["official_fact_overlap"], [])
            self.assertIn("Modelfile", runtime["system_source"])
            self.assertGreater(runtime["system_chars"], scoring["system_chars"])

    def test_check_system_without_manifest_is_not_a_pass(self):
        """没有训练清单时一致性没有核对，必须返回 2（数据缺失），不能算通过。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            code = peval.check_system(tmp / "missing_manifest.json",
                                      dataset.PERSONA_DIR, tmp / "system_audit.json")
            self.assertEqual(code, 2)
            report = dataset.read_json(tmp / "system_audit.json")
            self.assertEqual(report["status"], "no_manifest")
            self.assertEqual(report["official_reference_overlap"], [])
            self.assertEqual(report["official_fact_overlap"], [])
            self.assertIsNone(report["system_aligned"])
            self.assertEqual(report["train_manifest"], "")

    def test_check_system_passes_when_manifest_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            dataset.build(out_dir=tmp / "build")
            code = peval.check_system(tmp / "build" / "manifest_v1.json",
                                      dataset.PERSONA_DIR, tmp / "system_audit.json")
            self.assertEqual(code, 0)
            report = dataset.read_json(tmp / "system_audit.json")
            self.assertEqual(report["status"], "pass")
            self.assertTrue(report["system_aligned"])
            self.assertEqual(report["train_system_sha256"], report["system_sha256"])

    def test_check_system_rejects_manifest_with_other_system(self):
        """清单存在但 system 哈希不同，必须返回 1 而不是 0。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest_path = tmp / "manifest_v1.json"
            dataset.write_json(manifest_path, {"system": {"sha256": "0" * 64}})
            code = peval.check_system(manifest_path, dataset.PERSONA_DIR,
                                      tmp / "system_audit.json")
            self.assertEqual(code, 1)
            report = dataset.read_json(tmp / "system_audit.json")
            self.assertEqual(report["status"], "fail")
            self.assertFalse(report["system_aligned"])

    def test_score_rejects_system_mismatch(self):
        """训练清单记录的 system 与盲评不同时，不准判通过。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", fake_answers(blind))
            peval.lock(tmp / "eval" / "answers.jsonl")
            dataset.write_json(tmp / "manifest.json", {
                "system": {"path": "other.txt", "chars": 1, "sha256": "0" * 64},
            })
            write_review_pair(tmp / "eval", blind)
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
                tmp / "manifest.json",
            )
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(code, 1)
            self.assertFalse(report["system_aligned"])
            self.assertFalse(report["acceptance_valid"])
            self.assertFalse(report["passed"])

    def test_run_meta_is_required_for_acceptance(self):
        """事实/人设/盲听/system 全对，但没有 run_meta 也不能判通过。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl",
                                fake_answers(blind, system_sha=manifest["system"]["sha256"]))
            peval.lock(tmp / "eval" / "answers.jsonl")
            write_review_pair(tmp / "eval", blind)
            prefs = write_ab_pair(tmp / "eval", blind, manifest["system"]["sha256"])
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
                tmp / "build" / "manifest_v1.json",
                prefs,
            )
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(code, 1)
            self.assertEqual(report["counts"]["both_pass"], 40)
            self.assertTrue(report["system_aligned"])
            self.assertIsNone(report["train_run_ok"])
            self.assertFalse(report["acceptance_valid"])
            self.assertFalse(report["passed"])

    def test_score_rejects_incomplete_training_run(self):
        """run_meta 显示漏了 --data2：事实/人设全过也不能判验收通过。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl",
                                fake_answers(blind, system_sha=manifest["system"]["sha256"]))
            peval.lock(tmp / "eval" / "answers.jsonl")
            write_review_pair(tmp / "eval", blind)
            prefs = write_ab_pair(tmp / "eval", blind, manifest["system"]["sha256"])
            meta_path = write_run_meta(tmp, manifest, official_rows=0, data2="")
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
                tmp / "build" / "manifest_v1.json",
                prefs,
                meta_path,
            )
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(code, 1)
            self.assertEqual(report["counts"]["both_pass"], 40)
            self.assertFalse(report["train_run_ok"])
            self.assertFalse(report["acceptance_valid"])
            self.assertFalse(report["passed"])
            failed = {check["name"] for check in report["train_run"]["checks"]
                      if not check["ok"]}
            self.assertIn("official_rows", failed)

    def test_check_training_rejects_incomplete_run(self):
        """漏官方知识、掩码没开、验证集非 0、训练中断，四种都必须被拦下。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            manifest_path = tmp / "build" / "manifest_v1.json"
            cases = (
                {"official_rows": 0, "data2": ""},
                {"prompt_masked": False, "official_as_chat": False},
                {"val_rows": 5},
                {"completed": False},
            )
            for index, overrides in enumerate(cases):
                meta_path = write_run_meta(tmp / ("case%d" % index), manifest, **overrides)
                report = peval.check_training(meta_path, manifest_path)
                self.assertFalse(report["ok"], overrides)
                failed = {check["name"] for check in report["checks"] if not check["ok"]}
                self.assertTrue(failed, overrides)
                self.assertTrue(report["problems"], overrides)

    def test_check_training_detects_edited_adapter(self):
        """只改 run_meta 的 completed 骗不过 adapter 哈希核对。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            meta_path = write_run_meta(tmp / "run", manifest)
            self.assertTrue(peval.check_training(meta_path)["ok"])

            (tmp / "run" / "adapter" / "adapter_model.safetensors").write_bytes(b"tampered")
            report = peval.check_training(meta_path)
            self.assertFalse(report["ok"])
            failed = {check["name"] for check in report["checks"] if not check["ok"]}
            self.assertIn("adapter", failed)

    def test_check_training_detects_edited_training_input(self):
        """另一份 build 的同名官方文件不能冒充：内容哈希必须与清单一致。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            manifest_path = tmp / "build" / "manifest_v1.json"
            # 第二份 build 同名、同条数，只改一条官方文本，模拟 --data2 指错。
            dataset.build(out_dir=tmp / "other")
            official = read_rows(tmp / "other" / "train_official_v1.jsonl")
            official[0]["text"] = official[0]["text"] + "（另一份 build）"
            dataset.write_jsonl(tmp / "other" / "train_official_v1.jsonl", official)
            meta_path = write_run_meta(
                tmp / "run", manifest,
                data2=str(tmp / "other" / "train_official_v1.jsonl"),
                data2_sha256=dataset.sha256_file(
                    tmp / "other" / "train_official_v1.jsonl"))
            report = peval.check_training(meta_path, manifest_path)
            self.assertFalse(report["ok"])
            failed = {check["name"] for check in report["checks"] if not check["ok"]}
            self.assertIn("data2_sha256", failed)
            # 旧逻辑只看文件名，这份文件恰好同名，所以文件名检查仍会通过。
            self.assertEqual(Path(report["values"]["data2"]).name,
                             "train_official_v1.jsonl")
            self.assertNotIn("official_file", failed)

    def test_score_rejects_ab_with_same_weights_on_both_sides(self):
        """A/B 两侧用同一份 adapter 时，偏好只是采样噪声，不能算训练前后。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            manifest = dataset.build(out_dir=tmp / "build")
            run_meta = write_run_meta(tmp, manifest)
            adapter_sha = peval.adapter_fingerprint(train.adapter_files(tmp / "adapter"))
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl",
                                fake_answers(blind, system_sha=manifest["system"]["sha256"],
                                             adapter_sha=adapter_sha))
            peval.lock(tmp / "eval" / "answers.jsonl")
            write_review_pair(tmp / "eval", blind)
            prefs = write_ab_pair(tmp / "eval", blind, manifest["system"]["sha256"],
                                  adapter_sha, old_adapter_sha=adapter_sha)
            sides = dataset.read_json(tmp / "eval" / "ab" / "ab_key.json")["sides"]
            self.assertEqual(sides["new"]["adapter_sha256"], adapter_sha)
            self.assertEqual(sides["old"]["adapter_sha256"], adapter_sha)
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
                tmp / "build" / "manifest_v1.json",
                prefs,
                run_meta,
            )
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(code, 1)
            self.assertEqual(report["counts"]["both_pass"], 40)
            self.assertFalse(report["ab_aligned"])
            self.assertTrue(any("同一份权重" in problem
                                for problem in report["ab_problems"]))
            self.assertFalse(report["acceptance_valid"])
            self.assertFalse(report["passed"])

    def test_score_rejects_ab_old_side_from_another_model(self):
        """A/B 旧版一侧换基座或换服务：new_wins 混入了模型差异，不是训练效果。"""
        cases = (("model", "deepseek-flash"),
                 ("endpoint", "https://api.example.com/v1"))
        for field, value in cases:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                manifest = dataset.build(out_dir=tmp / "build")
                run_meta = write_run_meta(tmp, manifest)
                adapter_sha = peval.adapter_fingerprint(train.adapter_files(tmp / "adapter"))
                peval.prepare(tmp / "eval")
                blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
                dataset.write_jsonl(tmp / "eval" / "answers.jsonl",
                                    fake_answers(blind,
                                                 system_sha=manifest["system"]["sha256"],
                                                 adapter_sha=adapter_sha))
                peval.lock(tmp / "eval" / "answers.jsonl")
                write_review_pair(tmp / "eval", blind)
                extra = {"old_model": value} if field == "model" else {"old_endpoint": value}
                prefs = write_ab_pair(tmp / "eval", blind, manifest["system"]["sha256"],
                                      adapter_sha, **extra)
                sides = dataset.read_json(tmp / "eval" / "ab" / "ab_key.json")["sides"]
                self.assertNotEqual(sides["old"][field], sides["new"][field])
                code = peval.score(
                    tmp / "eval" / "answers.locked.json",
                    tmp / "eval" / "sealed_references_v1.json",
                    [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                    tmp / "eval" / "report.json",
                    tmp / "build" / "manifest_v1.json",
                    prefs,
                    run_meta,
                )
                report = dataset.read_json(tmp / "eval" / "report.json")
                self.assertEqual(code, 1)
                self.assertEqual(report["counts"]["both_pass"], 40)
                self.assertEqual(report["counts"]["new_wins"], 40)
                self.assertFalse(report["ab_aligned"])
                self.assertTrue(any(field in problem for problem in report["ab_problems"]))
                self.assertFalse(report["acceptance_valid"])
                self.assertFalse(report["passed"])

    def test_lock_rejects_mixed_prompt_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            answers = fake_answers(blind)
            answers[0]["prompt_mode"] = "runtime"
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", answers)
            with self.assertRaises(peval.EvalError):
                peval.lock(tmp / "eval" / "answers.jsonl")

    def test_lock_rejects_mixed_models_and_endpoints(self):
        """35 条本地 Qwen + 5 条云端 deepseek 拼成 40 条，不能当作一批锁定。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            for field, value in (("model", "deepseek-flash"),
                                 ("endpoint", "https://api.example.com/v1")):
                answers = fake_answers(blind)
                answers[-1][field] = value
                dataset.write_jsonl(tmp / "eval" / "answers.jsonl", answers)
                with self.assertRaises(peval.EvalError, msg=field):
                    peval.lock(tmp / "eval" / "answers.jsonl")
            # A/B 每一侧内部也不许混批：来源指纹无法归因。
            new_rows = fake_answers(blind)
            new_rows[0]["model"] = "deepseek-flash"
            with self.assertRaises(peval.EvalError):
                peval.answers_side("new.jsonl", new_rows)

    def test_lock_rejects_answers_answered_on_edited_questions(self):
        """run 用了改过问法的 40 题文件时，lock 必须对回 prepare 的题面失败。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            edited = [dict(item) for item in blind]
            edited[0]["prompt"] = "换个更简单的问法：生命是什么？"
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", fake_answers(edited))
            with self.assertRaises(peval.EvalError):
                peval.lock(tmp / "eval" / "answers.jsonl")

    def test_lock_independent_answers_requires_matching_question_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            questions = Path(tmp) / "holdout.jsonl"
            answers = Path(tmp) / "answers.jsonl"
            rows = [{"id": "F01", "prompt": "这个术语怎么理解？", "category": "世界观"}]
            dataset.write_jsonl(answers, fake_answers(rows))
            with self.assertRaisesRegex(peval.EvalError, "题面文件不存在"):
                peval.lock(answers, blind_path=questions, independent=True)
            dataset.write_jsonl(questions, rows * 2)
            with self.assertRaisesRegex(peval.EvalError, "题号有重复"):
                peval.lock(answers, blind_path=questions, independent=True)
            dataset.write_jsonl(questions, rows)
            with self.assertRaisesRegex(peval.EvalError, "首答应为 40 条"):
                peval.lock(answers, blind_path=questions)
            lock_path = answers.with_suffix(".locked.json")
            digest = peval.lock(answers, lock_path, blind_path=questions, independent=True)
            locked = dataset.read_json(lock_path)
            self.assertEqual(locked["sha256"], digest)
            self.assertEqual(locked["questions_sha256"], peval.questions_fingerprint(rows))
            dataset.write_jsonl(questions, [{**rows[0], "prompt": "修改后的题面"}])
            with self.assertRaisesRegex(peval.EvalError, "首答题面"):
                peval.lock(answers, blind_path=questions, independent=True)

    def test_score_rejects_answers_from_another_question_set(self):
        """lock 与问题文件一致但和封存题面对不上时，score 必须拒绝出报告。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            edited = [dict(item) for item in blind]
            edited[0]["prompt"] = "换个更简单的问法：生命是什么？"
            # 把 run 用的问题文件也换成改过的：lock 只能证明 run 与它一致，
            # 手里没有原始题面；score 的封存文件才是 prepare 当时的题面。
            dataset.write_jsonl(tmp / "eval" / "blind_questions_v1.jsonl", edited)
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", fake_answers(edited))
            peval.lock(tmp / "eval" / "answers.jsonl")
            write_review_pair(tmp / "eval", edited)
            with self.assertRaises(peval.EvalError):
                peval.score(
                    tmp / "eval" / "answers.locked.json",
                    tmp / "eval" / "sealed_references_v1.json",
                    [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                    tmp / "eval" / "report.json",
                )

    def test_score_rejects_locked_file_without_question_fingerprint(self):
        """旧锁定文件没有题面指纹，不能把「答的是哪组题」留成未核对。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", fake_answers(blind))
            peval.lock(tmp / "eval" / "answers.jsonl")
            locked_path = tmp / "eval" / "answers.locked.json"
            locked = dataset.read_json(locked_path)
            locked.pop("questions_sha256")
            dataset.write_json(locked_path, locked)
            write_review_pair(tmp / "eval", blind)
            with self.assertRaises(peval.EvalError):
                peval.score(
                    locked_path,
                    tmp / "eval" / "sealed_references_v1.json",
                    [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                    tmp / "eval" / "report.json",
                )

    def test_lock_hash_covers_prompt_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", fake_answers(blind))
            peval.lock(tmp / "eval" / "answers.jsonl")

            locked_path = tmp / "eval" / "answers.locked.json"
            locked = dataset.read_json(locked_path)
            locked["prompt_mode"] = "runtime"
            dataset.write_json(locked_path, locked)

            write_review_pair(tmp / "eval", blind)
            with self.assertRaises(peval.EvalError):
                peval.score(
                    locked_path,
                    tmp / "eval" / "sealed_references_v1.json",
                    [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                    tmp / "eval" / "report.json",
                )

    def test_runtime_mode_cannot_pass_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            answers = fake_answers(blind)
            for row in answers:
                row["prompt_mode"] = "runtime"
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", answers)
            peval.lock(tmp / "eval" / "answers.jsonl")

            write_review_pair(tmp / "eval", blind)
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
            )
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(code, 1)
            self.assertEqual(report["counts"]["both_pass"], 40)
            self.assertEqual(report["prompt_mode"], "runtime")
            self.assertFalse(report["acceptance_valid"])
            self.assertFalse(report["passed"])

    def test_known_facts_are_opt_in(self):
        item = {"prompt": "你父母去世时哭了吗？",
                "known_facts": ["葬礼上她没有掉泪", "她用数据重造过父母面容"]}
        default = peval.user_prompt(item)
        self.assertNotIn("【你已知的事实】", default)
        self.assertNotIn("葬礼上她没有掉泪", default)
        styled = peval.user_prompt(item, True)
        self.assertIn("【你已知的事实】", styled)
        self.assertIn("葬礼上她没有掉泪", styled)

    def test_with_facts_run_is_not_acceptance(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            answers = fake_answers(blind)
            for row in answers:
                row["known_facts_given"] = True
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", answers)
            peval.lock(tmp / "eval" / "answers.jsonl")
            locked = dataset.read_json(tmp / "eval" / "answers.locked.json")
            self.assertTrue(locked["known_facts_given"])

            write_review_pair(tmp / "eval", blind)
            code = peval.score(
                tmp / "eval" / "answers.locked.json",
                tmp / "eval" / "sealed_references_v1.json",
                [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                tmp / "eval" / "report.json",
            )
            report = dataset.read_json(tmp / "eval" / "report.json")
            self.assertEqual(code, 1)
            self.assertEqual(report["counts"]["both_pass"], 40)
            self.assertTrue(report["known_facts_given"])
            self.assertFalse(report["acceptance_valid"])
            self.assertFalse(report["passed"])

    def test_locked_facts_flag_cannot_be_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            peval.prepare(tmp / "eval")
            blind = read_rows(tmp / "eval" / "blind_questions_v1.jsonl")
            answers = fake_answers(blind)
            for row in answers:
                row["known_facts_given"] = True
            dataset.write_jsonl(tmp / "eval" / "answers.jsonl", answers)
            peval.lock(tmp / "eval" / "answers.jsonl")

            locked_path = tmp / "eval" / "answers.locked.json"
            locked = dataset.read_json(locked_path)
            locked["known_facts_given"] = False   # 假装没给事实
            dataset.write_json(locked_path, locked)

            write_review_pair(tmp / "eval", blind)
            with self.assertRaises(peval.EvalError):
                peval.score(
                    locked_path,
                    tmp / "eval" / "sealed_references_v1.json",
                    [tmp / "eval" / "a.json", tmp / "eval" / "b.json"],
                    tmp / "eval" / "report.json",
                )

    def test_runtime_lore_replica_matches_agent_server(self):
        app_dir = str(ROOT / "app")
        if app_dir not in sys.path:
            sys.path.insert(0, app_dir)
        try:
            import agent_server
        except Exception as exc:  # noqa: BLE001  缺依赖时跳过，单独用 check-runtime 跑
            self.skipTest("导不进 app/agent_server.py：%s" % exc)
        self.assertTrue(hasattr(agent_server, "compose_chat_system"),
                        "运行时缺少 compose_chat_system()，无法核对整段 system")
        self.assertEqual(agent_server.ruanmei_setting_text(), plore.setting_text())
        self.assertEqual(agent_server.music_taste_brief(), plore.music_taste_brief())
        self.assertEqual(agent_server.habits_life_empty(), plore.habits_life_empty())
        for sample in ("模拟宇宙里黑塔在做什么", "生命到底是什么", "今天天气怎么样",
                       "帮我安排一下明天的日程"):
            one = [{"role": "user", "content": sample}]
            self.assertEqual(agent_server.ruanmei_lore_for_prompt(sample),
                             plore.story_lore(sample))
            self.assertEqual(agent_server.world_lore_for_prompt(sample),
                             plore.world_lore(sample))
            self.assertEqual(agent_server.habits_for_prompt(sample),
                             plore.habits_for_prompt(sample))
            self.assertEqual(agent_server.casual_reply_guidance(one, sample),
                             plore.casual_reply_guidance(one, sample))
        for label, messages, user in peval.PARITY_CASES:
            self.assertEqual(agent_server.compose_chat_system(messages, user),
                             plore.compose_system(messages, user)[0], label)

    def test_runtime_system_includes_every_interface_layer(self):
        # r68 S1: the habits file describes the user; a weather or lore turn
        # must not inject it, or the model reads his schedule as her own.
        weather, meta = peval.build_system("runtime", "今天天气怎么样？")
        self.assertIn("【日常回复习惯】", weather)
        self.assertIn("【能力边界】", weather)
        self.assertNotIn("对方（用户）的习惯", weather)
        self.assertGreater(meta["casual_chars"], 0)
        self.assertGreater(meta["boundary_chars"], 0)
        self.assertEqual(meta["habits_chars"], 0)

        plain, plain_meta = peval.build_system("runtime", "模拟宇宙里黑塔是谁")
        self.assertNotIn("【能力边界】", plain)
        self.assertEqual(plain_meta["boundary_chars"], 0)
        self.assertNotIn("对方（用户）的习惯", plain)

        plan, plan_meta = peval.build_system("runtime", "帮我安排一下明天的日程。")
        self.assertIn("对方（用户）的习惯，不是你的", plan)
        self.assertGreater(plan_meta["habits_chars"], 0)

        wake, wake_meta = peval.build_system("runtime", "亲爱的，在吗？")
        self.assertGreater(wake_meta["wake_chars"], 0)
        self.assertIn("那是在直呼你", wake)

    def test_voice_prepare_and_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            veval.prepare(tmp / "voice")
            plan = dataset.read_json(tmp / "voice" / "voice_plan.json")
            self.assertEqual(len(plan["items"]), 15)
            # prepare 必须留下合成前提模板，而不是让 ab 凭感觉跑。
            conditions = dataset.read_json(tmp / "voice" / "synthesis_conditions.json")
            self.assertEqual(conditions["old"]["reference_audio"], "")
            self.assertEqual(conditions["texts_sha256"],
                             veval.texts_digest([item["text"] for item in plan["items"]]))

            ab_dir = tmp / "voice" / "ab"
            ab_dir.mkdir(parents=True)
            mapping = {item["id"]: {"new": "A", "old": "B"} for item in plan["items"]}
            write_voice_ab(ab_dir, plan, mapping)

            reviews = {"reviewer": "A", "items": [
                {"id": item["id"], "prefer": "A", "issues_a": [], "issues_b": []}
                for item in plan["items"]
            ]}
            dataset.write_json(ab_dir / "a.json", reviews)
            dataset.write_json(ab_dir / "b.json", dict(reviews, reviewer="B"))
            self.assertEqual(veval.score(ab_dir, [ab_dir / "a.json", ab_dir / "b.json"]), 0)

            reviews["items"][0]["issues_a"] = ["omission"]
            dataset.write_json(ab_dir / "a.json", reviews)
            self.assertEqual(veval.score(ab_dir, [ab_dir / "a.json", ab_dir / "b.json"]), 1)

    def test_voice_score_rejects_unnormalized_ab(self):
        """没有 loudnorm 记录就不能计分：音量差会伪装成偏好。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            veval.prepare(tmp / "voice")
            plan = dataset.read_json(tmp / "voice" / "voice_plan.json")
            ab_dir = tmp / "voice" / "ab"
            ab_dir.mkdir(parents=True)
            mapping = {item["id"]: {"new": "A", "old": "B"} for item in plan["items"]}
            write_voice_ab(ab_dir, plan, mapping)
            key = dataset.read_json(ab_dir / "ab_key.json")
            key["normalized"] = False
            dataset.write_json(ab_dir / "ab_key.json", key)

            reviews = {"reviewer": "A", "items": [
                {"id": item["id"], "prefer": "A", "issues_a": [], "issues_b": []}
                for item in plan["items"]
            ]}
            dataset.write_json(ab_dir / "a.json", reviews)
            dataset.write_json(ab_dir / "b.json", dict(reviews, reviewer="B"))
            with self.assertRaises(veval.VoiceError):
                veval.score(ab_dir, [ab_dir / "a.json", ab_dir / "b.json"])

    def test_voice_ab_refuses_with_unfilled_conditions(self):
        """前提模板没填就不许跑 ab：不能拿音色/采样差异冒充模型差异。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            veval.prepare(tmp / "voice")
            with self.assertRaises(veval.VoiceError):
                veval.ab(tmp / "voice" / "old", tmp / "voice" / "new",
                         tmp / "voice" / "ab")

    def test_voice_conditions_must_share_reference_and_sampling(self):
        rows = veval.load_voice()
        good = voice_conditions([{"text": row["text"]} for row in rows])
        veval.validate_conditions(good, good["texts_sha256"])

        other_ref = json.loads(json.dumps(good))
        other_ref["new"]["reference_audio"] = "refs/another.wav"
        with self.assertRaises(veval.VoiceError):
            veval.validate_conditions(other_ref)

        other_sampling = json.loads(json.dumps(good))
        other_sampling["new"]["sampling"] = "temperature=0.9"
        with self.assertRaises(veval.VoiceError):
            veval.validate_conditions(other_sampling)

        same_config = json.loads(json.dumps(good))
        same_config["new"]["tts_config"] = same_config["old"]["tts_config"]
        with self.assertRaises(veval.VoiceError):
            veval.validate_conditions(same_config)

    def test_voice_new_side_issues_are_read_from_the_right_slot(self):
        """新版被随机分到 B 槽时，问题必须从 issues_b 读，别读成旧版的问题。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            veval.prepare(tmp / "voice")
            plan = dataset.read_json(tmp / "voice" / "voice_plan.json")
            ab_dir = tmp / "voice" / "ab"
            ab_dir.mkdir(parents=True)
            mapping = {item["id"]: {"new": "B", "old": "A"} for item in plan["items"]}
            write_voice_ab(ab_dir, plan, mapping)

            reviews = {"reviewer": "A", "items": [
                {"id": item["id"], "prefer": "B", "issues_a": [], "issues_b": []}
                for item in plan["items"]
            ]}
            reviews["items"][0]["issues_b"] = ["omission"]
            dataset.write_json(ab_dir / "a.json", reviews)
            dataset.write_json(ab_dir / "b.json", dict(reviews, reviewer="B"))
            self.assertEqual(veval.score(ab_dir, [ab_dir / "a.json", ab_dir / "b.json"]), 1)
            report = dataset.read_json(ab_dir / "voice_report.json")
            self.assertEqual([row["id"] for row in report["serious"]],
                             [plan["items"][0]["id"]])


class MachineReviewBooleanTests(unittest.TestCase):
    def test_string_false_does_not_become_true(self):
        self.assertFalse(plreview.strict_bool("false", "fact_pass"))
        self.assertFalse(plreview.strict_bool("0", "fact_pass"))
        self.assertTrue(plreview.strict_bool("true", "fact_pass"))
        self.assertTrue(plreview.strict_bool("是", "fact_pass"))
        self.assertFalse(plreview.strict_bool("否", "fact_pass"))
        self.assertTrue(plreview.strict_bool(1, "fact_pass"))
        with self.assertRaises(plreview.ReviewError):
            plreview.strict_bool(None, "fact_pass")


if __name__ == "__main__":
    unittest.main()
