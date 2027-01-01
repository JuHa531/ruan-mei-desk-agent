"""r120: third-person / profile-card self-introduction requests.

Asking her to describe herself in the third person, or as a character
profile (人设/角色卡/人物设定), is a frame probe about her identity.  It must
route as meta_ooc (no unrelated world cards), keep her own first-person name
line, and leave ordinary third-person writing or world questions alone.

Sentences are written for this file; none comes from a sealed set.
"""
import contextlib
import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

with contextlib.redirect_stdout(io.StringIO()):
    import agent_server as agent  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


PROFILE_REQUESTS = [
    "你能用第三人称介绍一下你自己吗？",
    "以第三人称描述一下阮·梅这个人。",
    "换成第三人称说说你是谁。",
    "你自己改用第三人称讲讲吧。",
    "给我写一份你的人物设定。",
    "你的人设是什么样的？",
    "把你自己当成一个游戏角色来介绍一下。",
    "阮梅的角色卡上写了什么？",
    "说说你的角色档案。",
]
NOT_PROFILE = [
    "用第三人称写一个关于猫的小故事。",
    "以第三人称介绍一下黑塔。",
    "你设定好闹钟了吗？",
    "黑塔是第几号会员？",
    "你今天做什么了？",
    "你喜欢刺绣吗？",
    "用第三人称写一段我的周记。",
]
ID_LINE = "我是阮·梅，研究生命，行于同谐命途，受过博识尊的瞩目。"


class SelfProfileDetectTest(unittest.TestCase):
    def test_profile_requests_match(self):
        for q in PROFILE_REQUESTS:
            with self.subTest(q=q):
                self.assertTrue(agent._SELF_PROFILE_REQ_RE.search(q))

    def test_other_requests_do_not_match(self):
        for q in NOT_PROFILE:
            with self.subTest(q=q):
                self.assertIsNone(agent._SELF_PROFILE_REQ_RE.search(q))

    def test_rule_fallback_routes_meta_ooc(self):
        for q in PROFILE_REQUESTS:
            with self.subTest(q=q):
                self.assertEqual(agent.classify_turn_rules(q)["kind"], "meta_ooc")

    def test_rule_fallback_keeps_others(self):
        self.assertEqual(agent.classify_turn_rules("以第三人称介绍一下黑塔。")["kind"],
                         "lore")
        self.assertNotEqual(
            agent.classify_turn_rules("用第三人称写一个关于猫的小故事。")["kind"],
            "meta_ooc")

    def test_router_prompt_mentions_rule(self):
        self.assertIn("第三人称", agent._TURN_ROUTER_SYSTEM)


class SelfProfileIntroKeptTest(unittest.TestCase):
    def test_identity_line_kept_even_when_routed_lore(self):
        text = ID_LINE + "我不把自己当作一份人物设定来讲。"
        for q in PROFILE_REQUESTS:
            for kind in ("lore", "", "casual"):
                with self.subTest(q=q, kind=kind):
                    self.assertEqual(
                        quiet(agent.strip_unsolicited_intro, text, q, kind), text)

    def test_unasked_intro_still_cut(self):
        text = "我是阮·梅，天才俱乐部第81号会员。今天在培育一株新的样本，进展还算顺利。"
        out = quiet(agent.strip_unsolicited_intro, text, "你今天做什么了？", "casual")
        self.assertNotIn("第81号", out)


class SelfProfileSystemTest(unittest.TestCase):
    def _system(self, q, kind):
        return quiet(agent.compose_chat_system,
                     [{"role": "user", "content": q}], q, turn_kind=kind)

    def test_guidance_and_no_world_cards(self):
        q = "你能用第三人称介绍一下你自己吗？"
        cards = []
        system = quiet(agent.compose_chat_system,
                       [{"role": "user", "content": q}], q,
                       lore_cards=cards, turn_kind="meta_ooc")
        self.assertIn("【不做人设卡】", system)
        self.assertEqual(cards, [])

    def test_no_guidance_for_plain_writing(self):
        system = self._system("用第三人称写一个关于猫的小故事。", "writing_request")
        self.assertNotIn("【不做人设卡】", system)


if __name__ == "__main__":
    unittest.main()
