"""r147: tone gate for the final-step rewrites, rewrite growth check,
capability-claim narrowing, and lost-antecedent check after cuts/rewrites.

Generic defects only; every sample sentence is written for this test, none
comes from a sealed question or an answer sheet.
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


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


SERVICE = ("你的不满我都听到了。先别急，把你最想解决的问题直接告诉我，"
           "要改什么都行，我就按你说的往下处理。")
JUDGEMENT = "急着下结论的人最容易看错。等你冷静下来，再看看那盆花的叶子。"


class ServiceFlowTest(unittest.TestCase):
    def test_flow_rejected(self):
        self.assertEqual(agent.service_flow_problem("这件事不值得生气。", SERVICE),
                         "客服流程腔")

    def test_judgement_accepted(self):
        self.assertEqual(agent.service_flow_problem("这件事不值得生气。", JUDGEMENT), "")

    def test_single_ask_alone_is_not_flow(self):
        self.assertEqual(agent.service_flow_problem(
            "", "你在想什么，告诉我也无妨。"), "")

    def test_flow_already_in_before_not_blamed_on_rewrite(self):
        self.assertEqual(agent.service_flow_problem(SERVICE, SERVICE), "")

    def test_dialogue_meta(self):
        self.assertEqual(agent.service_flow_problem(
            "茶凉了。", "这次对话里你提到茶，茶凉了就换一壶。"), "元话语")


class SuspiciousTest(unittest.TestCase):
    def test_growth(self):
        self.assertTrue(agent.rewrite_suspicious("今天的光线不错，适合看书。",
                                                 "今天的光线不错，适合看书，也适合"
                                                 "把窗边那些花移到阳光底下晒一晒。"))

    def test_same_length_plain(self):
        self.assertFalse(agent.rewrite_suspicious("今天的光线不错，适合看书。",
                                                  "光线正好，适合看书。"))

    def test_growth_ignored_for_integrity(self):
        self.assertFalse(agent.rewrite_suspicious(
            "她是。", "她是那间温室的主人，也是这些花的照料者。", length_check=False))


class GateTest(unittest.TestCase):
    def test_reviewer_called_only_when_suspicious(self):
        calls = []

        def rewrite(before, after, problem):
            return ""
        rewrite.tone_review = lambda text: calls.append(text) or "助手腔"
        self.assertEqual(quiet(agent.final_rewrite_problem,
                               "光线正好，适合看书。", "光线不错，适合读书。",
                               rewrite), "")
        self.assertEqual(calls, [])
        long_text = "光线不错，适合读书，也适合把窗边的花搬到阳光下面，顺便给它们浇些水。"
        self.assertEqual(quiet(agent.final_rewrite_problem,
                               "光线正好，适合坐在窗边看书。", long_text, rewrite), "助手腔")
        self.assertEqual(calls, [long_text])

    def test_reviewer_failure_does_not_veto(self):
        def rewrite(before, after, problem):
            return ""

        def boom(text):
            raise RuntimeError("net")
        rewrite.tone_review = boom
        self.assertEqual(quiet(agent.final_rewrite_problem, "短。",
                               "这一句明显比原来的那一句要长得多得多。", rewrite), "")

    def test_env_limit_rewrite_with_flow_falls_back_to_cut(self):
        original = "我看不到你窗外的天色。阴天适合待在室内读点东西。"

        def rewrite(before, after, problem):
            return SERVICE
        out = quiet(agent.fix_env_limits, original, rewrite)
        self.assertNotIn("按你说的", out)
        self.assertEqual(out, "阴天适合待在室内读点东西。")

    def test_env_limit_clean_rewrite_adopted(self):
        original = "我看不到你窗外的天色。阴天适合待在室内读点东西。"

        def rewrite(before, after, problem):
            return "阴天适合待在室内，读点东西，比出门有意思。"
        self.assertEqual(quiet(agent.fix_env_limits, original, rewrite),
                         "阴天适合待在室内，读点东西，比出门有意思。")


class EnvLimitNarrowTest(unittest.TestCase):
    def test_dialogue_content_statement_not_env_limit(self):
        for text in ("我这边没有你提到的那些来回。", "我这里没有你刚才说的那段话。"):
            self.assertFalse(agent.has_env_limit(text), text)

    def test_real_env_limits_still_hit(self):
        for text in ("我这边没有超市。", "我看不到你窗外的雨。", "我去不了你那边。",
                     "我下不了楼。", "这会儿人不在你那边。"):
            self.assertTrue(agent.has_env_limit(text), text)

    def test_not_beside_you_in_comfort_not_hit(self):
        self.assertFalse(agent.has_env_limit("我不在你身边，但这件事你做得没错。"))

    def test_prompt_no_forced_advice(self):
        import inspect
        source = inspect.getsource(agent.integrity_rewriter)
        self.assertNotIn("再给一两句具体可用的建议", source)
        self.assertIn("不要请对方补充", source)


class LostAntecedentTest(unittest.TestCase):
    def test_rewrite_replaced_event_with_bare_then(self):
        before = "我没有再回去过。那场雨停了以后我就搬去了北边的小镇。"
        after = "我没有再回去过。后来搬去了北边的小镇。"
        self.assertTrue(agent.lost_antecedent(before, after))

    def test_cut_removed_predecessor(self):
        before = "那年冬天种子全冻坏了。后来我换了一种耐寒的品种。"
        after = "后来我换了一种耐寒的品种。"
        self.assertTrue(agent.lost_antecedent(before, after))
        self.assertEqual(agent.reply_integrity_problem(before, after), "承接悬空")

    def test_intact_sequence_ok(self):
        text = "那年冬天种子全冻坏了。后来我换了一种耐寒的品种。"
        self.assertFalse(agent.lost_antecedent(text, text))
        self.assertFalse(agent.lost_antecedent(
            text, "种子冻坏了。后来我换了一种耐寒的品种。"))

    def test_first_sentence_then_kept(self):
        text = "后来我再没碰过那架琴。"
        self.assertFalse(agent.lost_antecedent(text, text))

    def test_strip_env_limit_does_not_leave_orphan_then(self):
        original = "我看不到你那边的雨。后来呢，你还是出门了吗？"
        # the 「后来」 sentence follows a removed sentence -> keep original
        self.assertEqual(quiet(agent.fix_env_limits, original, None), original)


if __name__ == "__main__":
    unittest.main()
