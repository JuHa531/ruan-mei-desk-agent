"""r187: empty-body retry without thinking; stance checks record-only;
draft prompt without the 「态度：」 field."""
import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))
with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
    import model_api  # noqa: E402
    import voice_stage as vs  # noqa: E402
    from model_api import UsageError  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


PROFILE = {"provider": "deepseek", "model": "m", "base_url": "http://x", "api_key": "k"}


class NoThinkRetryTest(unittest.TestCase):
    def setUp(self):
        self._orig = model_api.request_json
        self.bodies = []

        def fake(url, body, headers, timeout):
            self.bodies.append(body)
            return {"choices": [{"message": {"role": "assistant", "content": "正文。"},
                                 "finish_reason": "stop"}], "usage": {}}
        model_api.request_json = fake

    def tearDown(self):
        model_api.request_json = self._orig

    def test_body_disables_thinking_on_flag(self):
        model_api.cloud_chat(PROFILE, {"messages": [{"role": "user", "content": "q"}],
                                       "no_think": True})
        self.assertEqual(self.bodies[-1]["thinking"], {"type": "disabled"})

    def test_body_untouched_without_flag(self):
        model_api.cloud_chat(PROFILE, {"messages": [{"role": "user", "content": "q"}]})
        self.assertNotIn("thinking", self.bodies[-1])

    def test_other_provider_ignores_flag(self):
        prof = dict(PROFILE, provider="openai")
        model_api.cloud_chat(prof, {"messages": [{"role": "user", "content": "q"}],
                                    "no_think": True})
        self.assertNotIn("thinking", self.bodies[-1])


class RecoverEmptyNoThinkTest(unittest.TestCase):
    def test_retry_asks_without_thinking(self):
        seen = []

        def chat(cfg, payload):
            seen.append(payload)
            return {"message": {"role": "assistant", "content": "重答。"}}
        original = {"messages": []}
        resp = quiet(agent.recover_empty_reply, {}, original, [], chat=chat)
        self.assertEqual(resp["message"]["content"], "重答。")
        self.assertTrue(seen[0].get("no_think"))
        self.assertNotIn("no_think", original)  # caller's payload unchanged

    def test_still_empty_falls_back(self):
        def chat(cfg, payload):
            raise UsageError("模型没有返回可显示的正文", {})
        turn = [{"role": "assistant", "content": "首答。"}]
        resp = quiet(agent.recover_empty_reply, {}, {"messages": turn}, turn, chat=chat)
        self.assertEqual(resp["message"]["content"], "首答。")


class StanceRecordOnlyTest(unittest.TestCase):
    CFG = {"model": "m", "max_attempts": 2, "enabled": True}

    def test_unstructured_view_lost_is_noted_once(self):
        calls = []

        def gen(msgs):
            calls.append(1)
            return "报错信息写在末行。"
        draft = "我觉得报错先别慌。先看最后一行的提示。"
        text, info = vs.speak("报错了怎么办", draft, cfg=self.CFG, generate=gen,
                              log=lambda *_: None)
        self.assertEqual(len(calls), 1)
        self.assertEqual(info["used"], "local")
        self.assertIn("stance_lost", info["attempts"][0]["notes"])

    def test_fact_problem_still_retries(self):
        calls = []

        def gen(msgs):
            calls.append(1)
            return "先看第3行。"
        text, info = vs.speak("报错了怎么办", "先看最后一行的提示。", cfg=self.CFG,
                              generate=gen, log=lambda *_: None)
        self.assertEqual(len(calls), 2)
        self.assertEqual(info["used"], "draft")


class DraftPromptR187Test(unittest.TestCase):
    def test_old_structured_draft_still_parses(self):
        parsed = vs.parse_draft("态度：我更愿意先弄清原因。\n内容：先读报错。")
        self.assertTrue(parsed["structured"])
        self.assertEqual(parsed["stance"], "我更愿意先弄清原因。")

    def test_prompt_has_no_stance_field_rule(self):
        self.assertNotIn("态度句", vs.DRAFT_PROMPT)
        self.assertNotIn("第一行写「态度：」", vs.DRAFT_PROMPT)


if __name__ == "__main__":
    unittest.main()


class WidenLoreTest(unittest.TestCase):
    def setUp(self):
        self.r = agent.lore_retrieval
        self.saved = (self.r.retrieve, self.r.merge_own_story)
        pool = [{"id": "a", "text": "甲" * 100}, {"id": "b", "text": "乙" * 100},
                {"id": "c", "text": "丙" * 1500}, {"id": "d", "text": "丁" * 100},
                {"id": "e", "text": "戊" * 100}]
        self.r.retrieve = lambda q, top=3, limit=0: list(pool)
        self.r.merge_own_story = lambda q, cards, top=3, limit=0: cards

    def tearDown(self):
        self.r.retrieve, self.r.merge_own_story = self.saved

    def test_only_new_cards_within_budget(self):
        new = quiet(agent.widen_lore_cards, "q", [{"id": "a"}], ("词",))
        self.assertEqual([c["id"] for c in new], ["b", "d", "e"])

    def test_nothing_new(self):
        seen = [{"id": x} for x in "abcde"]
        self.assertEqual(quiet(agent.widen_lore_cards, "q", seen), [])

    def test_retrieval_error_is_empty(self):
        def boom(*a, **k):
            raise RuntimeError("x")
        self.r.retrieve = boom
        self.assertEqual(quiet(agent.widen_lore_cards, "q", []), [])

    def test_unsure_and_nudge(self):
        self.assertTrue(agent.draft_says_unsure("那段我记不清了。"))
        self.assertFalse(agent.draft_says_unsure("那是第81号。"))
        nudge = agent.widen_redraft_nudge([{"id": "b", "title": "T", "text": "乙文"}])
        self.assertIn("仍然没有，就照旧说记不清", nudge)
        for word in ("资料", "记录", "设定"):
            self.assertNotIn(word, nudge)

    def test_server_widens_once_on_lore_turns(self):
        src = (ROOT / "app" / "agent_server.py").read_text(encoding="utf-8")
        i = src.index("and draft_says_unsure(text)")
        # r188 P4: own-past turns widen too
        self.assertIn("(lore_turn or own_past) and not nudged_widen", src[i - 250:i])
        # r205 P4: a present-habit question is not widened as a past one
        self.assertIn("not draft_checks.present_habit(last_user)", src[i - 250:i])
        self.assertIn("nudged_widen = False", src)


class DraftOwnMemoryGateTest(unittest.TestCase):
    def test_user_family_trouble_gets_no_own_memory(self):
        for q in ("和家里人吵了一架，现在谁也不理谁", "我妈总催我结婚，好烦"):
            self.assertFalse(agent.draft_wants_own_memory(q, "emotional", False))

    def test_practical_request_gets_no_own_memory(self):
        self.assertFalse(agent.draft_wants_own_memory("想从会计转行去做设计，靠谱吗？", "", False))

    def test_questions_about_her_keep_it(self):
        self.assertTrue(agent.draft_wants_own_memory("你母亲以前常做些什么？", "casual", True))
        self.assertTrue(agent.draft_wants_own_memory("你小时候最常和谁待在一起？", "casual", False))
        self.assertTrue(agent.draft_wants_own_memory("天才俱乐部最早是谁发起的？", "lore", False))

    def test_compose_draft_drops_memory_on_comfort_turn(self):
        text = quiet(agent.compose_chat_system, [], "和家里人吵了一架，现在谁也不理谁",
                     lore_cards=[], turn_kind="emotional", draft_mode=True)
        self.assertNotIn("本轮相关亲历记忆", text)
        text = quiet(agent.compose_chat_system, [], "你小时候最常和谁待在一起？",
                     lore_cards=[], turn_kind="casual", draft_mode=True)
        self.assertIn("本轮相关亲历记忆", text)
