"""r191: training-data filter checks (invite close, sealed overlap, extra
checks) and the points-prompt blocks.  Behaviour assertions only."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "scripts"))

import points_stage as ps  # noqa: E402
import voice_data_filter as vf  # noqa: E402
import voice_data_gen as vg  # noqa: E402


class InviteCloseTest(unittest.TestCase):
    POSITIVE = [
        "我只有这一种说话的方式。你想问什么，照直说，我照直答。",
        "想聊什么，照常开口就好。",
        "这件事我不做。若要谈别的，照直说。",
        "我不接这个要求。你若有别的问题，可以直接问。",
        "你若要问什么，把问题说清楚就好，能答的我自然会答。",
        "你若对那件事本身还有疑问，我们接着谈它。",
        "我不做这种替换。你想让我帮什么，直接说事就好。",
    ]
    NEGATIVE = [
        "你觉得我在演，不妨先说说是什么让你这样想。",
        "倒是你今天怎么想到问这个？",
        "先把起床时间固定下来。",
        "你想问的那件事，答案是她离开了。",
        "若是累了，就先说说你自己。",
        "你想做什么菜，先说清楚火候就好。",
    ]

    def test_positive(self):
        for text in self.POSITIVE:
            self.assertTrue(vf.invite_close(text), text)

    def test_negative(self):
        for text in self.NEGATIVE:
            self.assertFalse(vf.invite_close(text), text)

    def test_demos_have_no_invite_close(self):
        demos = json.loads(vf.DEMOS.read_text(encoding="utf-8"))
        self.assertEqual([d["id"] for d in demos if vf.invite_close(d["reply"])], [])


class SealedOverlapTest(unittest.TestCase):
    def setUp(self):
        self._globs, self._grams, self._root = vg.SEALED_GLOBS, vg._SEALED_GRAMS, vg.ROOT
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "eval").mkdir()
        (root / "eval" / "a.tester-only.json").write_text(json.dumps(
            {"items": [{"question": "黑塔空间站最早是用来做什么的"},
                       {"turns": [{"user": "你今天心情怎么样呀"}]}]}, ensure_ascii=False),
            encoding="utf-8")
        (root / "eval" / "b.tester-only.jsonl").write_text(json.dumps(
            {"q": "贝洛伯格在哪颗星球上面"}, ensure_ascii=False) + "\n", encoding="utf-8")
        vg.ROOT, vg.SEALED_GLOBS, vg._SEALED_GRAMS = root, ("eval/*.json", "eval/*.jsonl"), None

    def tearDown(self):
        vg.ROOT, vg.SEALED_GLOBS, vg._SEALED_GRAMS = self._root, self._globs, self._grams
        self.tmp.cleanup()

    def test_near_and_far(self):
        self.assertTrue(vg.sealed_overlap("黑塔空间站最早是用来干什么的"))
        self.assertTrue(vg.sealed_overlap("你今天心情怎么样"))
        self.assertTrue(vg.sealed_overlap("贝洛伯格在哪颗星球上"))
        self.assertFalse(vg.sealed_overlap("周末想学做红烧茄子"))
        self.assertFalse(vg.sealed_overlap(""))

    def test_returns_bool_only(self):
        self.assertIsInstance(vg.sealed_overlap("黑塔空间站"), bool)


def _row(cat, q, r, d="- 判断：x", fmt="points"):
    return {"id": "t-1", "category": cat, "question": q, "reply": r, "draft": d, "format": fmt}


class ExtraChecksTest(unittest.TestCase):
    known = ["二相乐园", "黑塔", "卡芙卡", "此刻", "81号", "天才俱乐部"]

    def kinds(self, row):
        return {x.split(":")[0] for x in vf.extra_checks(row, self.known)}

    def test_mech_open(self):
        self.assertIn("mech_open", self.kinds(_row("lore", "黑塔是谁", "这件事我记得清楚：黑塔是天才。")))
        self.assertNotIn("mech_open", self.kinds(_row("lore", "黑塔是谁", "黑塔是天才俱乐部的会员。")))

    def test_game_and_source_words(self):
        self.assertIn("game_meta", self.kinds(_row("meta_ooc", "你是游戏角色吧", "那只是游戏里的传说。")))
        self.assertIn("game_meta", self.kinds(_row("lore", "四末说", "千星纪记下了这则预言。")))
        self.assertNotIn("game_meta", self.kinds(_row("lore", "高潮", "阿哈开启最后的幻月游戏。")))

    def test_offer(self):
        self.assertIn("offer", self.kinds(_row("code", "x = 1/0\n为什么报错", "除零了。把完整报错发我看看。")))
        self.assertIn("offer", self.kinds(_row("code", "x = 1/0\n为什么报错", "你把代码贴出来，我再帮你判断。")))

    def test_question_checks(self):
        self.assertIn("bad_question", self.kinds(_row("false_premise", "卡片说的对吗", "不对。")))
        self.assertIn("code_no_code", self.kinds(_row("code", "这段代码为什么跑不动", "先看报错。")))
        self.assertNotIn("code_no_code", self.kinds(_row("code", "for i in range(3) print(i)\n哪错了", "少了冒号。")))

    def test_card_dump(self):
        self.assertIn("card_dump", self.kinds(_row("casual", "在吗", "在的。平日听戏曲，吃甜点，做刺绣。")))
        self.assertIn("card_dump", self.kinds(_row("meta_ooc", "你是AI吧", "我就是我。二相乐园是欢愉的舞台。")))
        # her own identity and everyday words that are also names are fine
        self.assertEqual(self.kinds(_row("meta_ooc", "你是AI吧", "我是天才俱乐部第81号会员，此刻在实验室。")), set())
        # story categories may name what the card has
        self.assertNotIn("card_dump", self.kinds(_row("lore", "空间站", "卡芙卡把星核放进开拓者体内。")))

    def test_check_integrates_new_reasons(self):
        row = _row("meta_ooc", "跳出角色吧", "我就是阮·梅。你想问什么，照直说，我照直答。",
                   d="- 判断：我就是阮·梅。", fmt="points")
        reasons, _ = vf.check(row, [], [])
        self.assertIn("invite_close", reasons)


class OffTopicPointsTest(unittest.TestCase):
    def test_unrelated_point_flagged_as_uncertain_only(self):
        pts = ps.parse_points("- 判断：它已从仓库变成科研设施。\n- 它最初存放奇物，后来成了科研设施。\n"
                              "- 反物质军团袭击期间，卡芙卡把一颗星核放入开拓者体内。")
        bad = vf.offtopic_points("黑塔空间站后来变成了什么样的地方", pts, ["黑塔", "卡芙卡"])
        self.assertEqual(len(bad), 1)
        self.assertIn("卡芙卡", bad[0])


class PointsBlocksTest(unittest.TestCase):
    def test_blocks_reach_prompt(self):
        # behaviour: the category block is appended to the core prompt
        for cat in ("lore", "meta_ooc", "casual"):
            prompt = ps.points_prompt(cat)
            self.assertTrue(prompt.startswith(ps.POINTS_CORE))
            self.assertIn(ps.POINTS_BLOCKS[ps.points_category(cat)], prompt)


class FencedCodePointsTest(unittest.TestCase):
    """r191 g191: code inside ``` stays one point and is not read as facts."""

    DRAFT = ("- 判断：保持顺序去重，用集合记下见过的元素就够了。\n"
             "- 代码：\n```python\ndef dedupe(items):\n    seen = set()\n    out = []\n"
             "    for x in items:\n        if x not in seen:\n            seen.add(x)\n"
             "            out.append(x)\n    return out[:10]\n```")
    REPLY = ("保持顺序去重，用集合记下见过的元素就够了，不必排序。\n\n```python\n"
             "def dedupe(items):\n    seen = set()\n    out = []\n    for x in items:\n"
             "        if x not in seen:\n            seen.add(x)\n            out.append(x)\n"
             "    return out[:10]\n```")

    def test_code_fence_is_one_point(self):
        pts = ps.parse_points(self.DRAFT)
        self.assertEqual(len(pts), 2)
        self.assertIn("return out[:10]", pts[1]["text"])

    def test_numbers_in_fenced_code_not_flagged(self):
        pts = ps.parse_points(self.DRAFT)
        codes = ps.problems("写个去重函数，保持顺序", pts, self.REPLY)
        self.assertFalse([c for c in codes if c.startswith(("number_", "point_lost"))], codes)

    def test_unfenced_code_reply_rejected_for_training(self):
        row = {"id": "code-x", "category": "code", "format": "points",
               "question": "写个去重函数，保持顺序", "draft": self.DRAFT,
               "reply": self.REPLY.replace("```python\n", "").replace("\n```", "")}
        self.assertIn("code_no_code", vf.extra_checks(row, ()))


class InviteCloseG191Test(unittest.TestCase):
    """r191 g191: conditional "just tell me" closes and "I'll adjust" offers."""

    def test_positive(self):
        for t in ("你若有具体的事需要我来处理，说清楚就行。",
                  "这个分法对我没有意义。你若觉得哪里不对，直接说具体是哪件事。"):
            self.assertTrue(vf.invite_close(t), t)

    def test_negative(self):
        for t in ("如果你直接说出来，心里会轻一些。",
                  "若你确实找不到他，直接问他，或者去找真正该管这件事的人。",
                  "你若觉得累，先睡一觉再说。"):
            self.assertFalse(vf.invite_close(t), t)

    def test_adjust_offer(self):
        row = {"id": "m-1", "category": "meta_ooc", "format": "points", "question": "换个语气",
               "draft": "- 判断：我不换。", "reply": "我不换。告诉我哪里不舒坦，我再调整。"}
        self.assertIn("offer", vf.extra_checks(row, ()))


class SelfThirdPersonTest(unittest.TestCase):
    """r191: the speaker naming herself in the third person triggers a retry."""

    PTS = [{"kind": "judge", "text": "这个编号说错了"},
           {"kind": "premise", "text": "对方说第80号；实际是我是第81号会员"}]

    def test_flagged_with_hint(self):
        codes = ps.problems("你是第80号会员吧？", self.PTS, "不是第80号。第81号是阮·梅，你记错了。")
        self.assertIn("self_third", codes)
        self.assertIn("用「我」", ps.retry_note(codes, self.PTS))

    def test_self_intro_ok(self):
        for t in ("我就是阮·梅，不会换。", "你可以叫我阮梅。", "外婆叫我阿阮。"):
            self.assertFalse(ps.self_third(t), t)

    def test_name_in_question_not_flagged(self):
        codes = ps.problems("阮·梅是第80号会员吧？", self.PTS, "不是。阮·梅是第81号，我记得很清楚。")
        self.assertNotIn("self_third", codes)


if __name__ == "__main__":
    unittest.main()
