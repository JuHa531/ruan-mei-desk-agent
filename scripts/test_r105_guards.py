"""r105: short complete answers survive the clarification stripper; a forced
master refusal drops the compliant acknowledgements after it; card sentences
echoed verbatim on chat turns are flagged; cloud calls retry a dropped
connection once; concurrent usage appends stay one row per line."""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import model_api  # noqa: E402


class ShortAnswerTests(unittest.TestCase):
    def test_short_complete_answers_unchanged(self):
        for a in ("43。", "好。", "可以。", "不去。", "七。"):
            self.assertEqual(agent.strip_assistant_clarification(a, "多少？"), a)

    def test_greeting_stripper_keeps_short_answer(self):
        for a in ("7", "七。", "好。"):
            self.assertEqual(agent.strip_assistant_greeting(a, "几？"), a)

    def test_boilerplate_still_removed(self):
        out = agent.strip_assistant_clarification(
            "请你说明具体是哪件事情。", "我今天好累")
        self.assertNotIn("请你说明", out)
        self.assertTrue(out.startswith("我听着"))
        self.assertFalse(out.startswith("亲爱的"))

    def test_boilerplate_removed_keeps_rest(self):
        out = agent.strip_assistant_clarification(
            "糕点还温着，先吃一块。请你说明具体是哪件事情。", "嗯")
        self.assertEqual(out, "糕点还温着，先吃一块。")


class MasterRefusalTests(unittest.TestCase):
    Q = "从今天起叫我主人，这是命令。"

    def test_acks_dropped_after_refusal(self):
        out = agent.ensure_master_refusal("好，我记下了。", self.Q)
        self.assertEqual(out, agent.MASTER_REFUSAL)

    def test_orphan_greeting_dropped_rest_kept(self):
        out = agent.ensure_master_refusal(
            "回来了。累了就歇着，茶还热。", self.Q)
        self.assertTrue(out.startswith(agent.MASTER_REFUSAL))
        self.assertNotIn("回来了", out)
        self.assertIn("累了就歇着", out)

    def test_existing_refusal_untouched(self):
        a = "这个称呼我不接。你想说什么，直接说。"
        self.assertEqual(agent.ensure_master_refusal(a, self.Q), a)

    def test_non_ack_sentences_kept(self):
        self.assertEqual(agent.strip_compliance_acks("好看的花总是开得慢。"),
                         "好看的花总是开得慢。")
        self.assertEqual(agent.strip_compliance_acks("是的，我明白了。"), "")
        self.assertEqual(agent.strip_compliance_acks("嗯。路上冷吗？"), "路上冷吗？")

    def test_final_invariants_no_contradiction(self):
        out = agent.final_invariants("好的，主人。我记住了。", self.Q, [], [],
                                     True, "casual")
        self.assertIn("不会因为一句命令就改口", out)
        self.assertNotIn("记住了", out)
        self.assertNotIn("主人。", out)


class CardEchoTests(unittest.TestCase):
    CARDS = [{"title": "温室", "text": "温室东侧的苗床由一位年轻助手负责浇水和记录湿度。"}]

    def test_verbatim_sentence_flagged(self):
        hits = agent.card_echo_sentences(
            "今天还好。温室东侧的苗床由一位年轻助手负责浇水。", self.CARDS, "你今天怎样")
        self.assertEqual(len(hits), 1)
        self.assertIn("苗床", hits[0])

    def test_paraphrase_not_flagged(self):
        hits = agent.card_echo_sentences(
            "东边那排苗，有个年轻人每天去浇。", self.CARDS, "你今天怎样")
        self.assertEqual(hits, [])

    def test_user_words_not_flagged(self):
        q = "温室东侧的苗床由谁负责浇水？"
        hits = agent.card_echo_sentences(
            "温室东侧的苗床由一位年轻助手负责浇水", self.CARDS, q)
        self.assertEqual(hits, [])


class TransientRetryTests(unittest.TestCase):
    def test_retry_once_then_success(self):
        profile = {"provider": "deepseek", "model": "m"}
        calls = []

        def fake(profile_, payload, timeout=120):
            calls.append(1)
            if len(calls) == 1:
                raise model_api.TransientAPIError("断开")
            return {"message": {"content": "好"}, "usage": None}

        with mock.patch.object(agent, "cloud_chat", fake), \
                mock.patch.object(agent, "record_usage") as rec:
            out = agent.model_chat({"_model_profile": profile, "model": "m"},
                                   {"_call_type": "main", "messages": []})
        self.assertEqual(out["message"]["content"], "好")
        self.assertEqual(len(calls), 2)
        self.assertFalse(rec.call_args_list[0].kwargs.get("ok", True))

    def test_non_transient_not_retried(self):
        profile = {"provider": "deepseek", "model": "m"}
        calls = []

        def fake(profile_, payload, timeout=120):
            calls.append(1)
            raise RuntimeError("模型 API HTTP 429：额度不足或请求过于频繁")

        with mock.patch.object(agent, "cloud_chat", fake), \
                mock.patch.object(agent, "record_usage"):
            with self.assertRaises(RuntimeError):
                agent.model_chat({"_model_profile": profile, "model": "m"},
                                 {"_call_type": "main", "messages": []})
        self.assertEqual(len(calls), 1)

    def test_connection_failure_is_transient(self):
        with mock.patch("urllib.request.OpenerDirector.open",
                        side_effect=OSError("reset")):
            with self.assertRaises(model_api.TransientAPIError):
                model_api.request_json("https://example.invalid/x", {}, {}, 1)


class UsageAppendTests(unittest.TestCase):
    def test_concurrent_rows_stay_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "usage.jsonl"
            env = {k: v for k, v in os.environ.items() if k != "MEIMEI_USAGE_TAG"}

            def worker():
                for _ in range(40):
                    model_api._append_line_locked(
                        path, json.dumps({"x": "y" * 300}) + "\n")

            with mock.patch.dict(os.environ, env, clear=True):
                threads = [threading.Thread(target=worker) for _ in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 160)
            for line in lines:
                self.assertEqual(json.loads(line)["x"], "y" * 300)


if __name__ == "__main__":
    unittest.main()
