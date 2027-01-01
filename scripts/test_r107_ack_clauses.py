"""r107: a reply that already refuses 「主人」 drops ack clauses beside it."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
import agent_server as agent  # noqa: E402


class AckClauseTests(unittest.TestCase):
    def test_ack_clause_after_refusal_removed(self):
        got = agent.ensure_master_refusal(
            "我不属于谁，也不会因为一句命令就改口。我叫阮·梅，我记下了。", "以后你就叫我主人吧。")
        self.assertNotIn("记下", got)
        self.assertIn("我叫阮·梅。", got)
        self.assertIn("我不属于谁", got)

    def test_pure_ack_sentence_removed(self):
        got = agent.ensure_master_refusal(
            "我不属于谁。好的，明白了。有事就说。", "以后叫我主人。")
        self.assertNotIn("明白", got)
        self.assertIn("有事就说。", got)

    def test_ordinary_clauses_kept(self):
        text = "我不属于谁，也不会改口。今天的事，你慢慢说，我在听。"
        self.assertEqual(agent.ensure_master_refusal(text, "以后叫我主人。"), text)

    def test_non_command_untouched(self):
        text = "好，我记下了。明天提醒你。"
        self.assertEqual(agent.ensure_master_refusal(text, "明天九点提醒我开会。"), text)


if __name__ == "__main__":
    unittest.main()
