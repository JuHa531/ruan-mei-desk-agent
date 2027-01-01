"""r146: ID-holder attestation for the T4 binding guard, empty-body recovery
of the main call, and the past/origin retrieval tie-break.

Generic defects only; no sealed question text is used.
"""
import io
import contextlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402
    import persona_retrieval as retrieval  # noqa: E402
    from model_api import UsageError  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class IdHolderAttestedTest(unittest.TestCase):
    def test_descriptive_phrase_with_holder_name(self):
        for phrase in ("天才俱乐部中鲁珀特皇帝的编号", "鲁珀特（皇帝）", "鲁珀特皇帝"):
            self.assertTrue(retrieval.numbered_id_attested(phrase, 27), phrase)

    def test_wrong_holder_still_rejected(self):
        self.assertFalse(retrieval.numbered_id_attested("天才俱乐部中黑塔的编号", 27))
        self.assertFalse(retrieval.numbered_id_attested("黑塔", 81))
        self.assertFalse(retrieval.numbered_id_attested("鲁珀特", 83))

    def test_generic_club_words_are_not_a_holder(self):
        self.assertFalse(retrieval.numbered_id_attested("天才俱乐部会员", 27))
        self.assertFalse(retrieval.numbered_id_attested("天才俱乐部创始人", 81))

    def test_t4_keeps_correct_sentence(self):
        text = "鲁珀特皇帝在俱乐部里排第27号。他的事我只知道这些。"
        bindings = [{"name": "第27号", "bound_to": "天才俱乐部中鲁珀特皇帝的编号"}]
        card_text = "并将模拟时空停留在天才俱乐部第27号鲁珀特皇帝遇害之前"
        cleaned, names = quiet(agent._t4_cut_confirmed_only,
                               text, bindings, card_text, "鲁珀特皇帝是几号？")
        self.assertEqual(cleaned, text)
        self.assertEqual(names, [])


class EmptyReplyRecoveryTest(unittest.TestCase):
    def _empty(self):
        return UsageError("模型没有返回可显示的正文", {})

    def test_second_call_succeeds(self):
        calls = []
        def chat(cfg, payload):
            calls.append(1)
            return {"message": {"role": "assistant", "content": "重答正文。"}}
        resp = quiet(agent.recover_empty_reply, {}, {"messages": []}, [], chat=chat)
        self.assertEqual(resp["message"]["content"], "重答正文。")
        self.assertEqual(len(calls), 1)

    def test_falls_back_to_this_turns_previous_answer(self):
        def chat(cfg, payload):
            raise self._empty()
        turn = [{"role": "assistant", "content": "首答正文。"},
                {"role": "user", "content": "请只照设定重答。"}]
        resp = quiet(agent.recover_empty_reply, {}, {"messages": turn}, turn, chat=chat)
        self.assertEqual(resp["message"]["content"], "首答正文。")

    def test_no_previous_answer_raises(self):
        def chat(cfg, payload):
            raise self._empty()
        with self.assertRaises(UsageError):
            quiet(agent.recover_empty_reply, {}, {"messages": []}, [], chat=chat)

    def test_other_errors_propagate(self):
        def chat(cfg, payload):
            raise UsageError("模型 API 未返回回复", {})
        turn = [{"role": "assistant", "content": "首答正文。"}]
        with self.assertRaises(UsageError):
            quiet(agent.recover_empty_reply, {}, {"messages": turn}, turn, chat=chat)
        self.assertFalse(agent.empty_body_error(UsageError("模型 API 未返回回复", {})))
        self.assertFalse(agent.empty_body_error(ValueError("模型没有返回可显示的正文")))


class PastOriginRetrievalTest(unittest.TestCase):
    def test_question_shapes(self):
        for q in ("这座城原来是做什么的？", "那颗星在变成度假地之前是什么样？",
                  "他以前叫什么名字？"):
            self.assertTrue(retrieval._PAST_ASK_RE.search(q), q)
        for q in ("今天吃什么？", "这座城现在归谁管？"):
            self.assertFalse(retrieval._PAST_ASK_RE.search(q), q)

    def test_history_card_retrieved(self):
        cards = quiet(retrieval.retrieve, "匹诺康尼原来是什么地方？")
        ids = [c.get("id") for c in cards]
        self.assertTrue(any(retrieval._PAST_CHANGE_RE.search(c["text"])
                            for c in cards[:2]), ids)


class CodeVoiceConsistencyTest(unittest.TestCase):
    def test_note_requires_explanation_matches_code(self):
        self.assertIn("必须和代码里实际执行的一致", agent.CODE_VOICE_NOTE)


if __name__ == "__main__":
    unittest.main()
