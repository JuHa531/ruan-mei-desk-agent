"""r145: router search phrases, placeholder guard, capability-claim guard and
premise retention of attested sentences.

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
    import world_lore  # noqa: E402


def quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class RouteSearchParseTest(unittest.TestCase):
    def test_lore_terms_parsed_and_limited(self):
        route = agent._parse_turn_route(
            '{"kind":"lore","needs_tools":false,"about_self":false,'
            '"search":["流萤 失熵症","  星核猎手 ","流萤 失熵症","x",'
            '"一个特别特别特别特别特别特别长的检索短语超过二十个字了吧","多余"]}')
        self.assertEqual(route["search"][:2], ["流萤 失熵症", "星核猎手"])
        self.assertLessEqual(len(route["search"]), agent.ROUTE_SEARCH_MAX)
        self.assertTrue(all(len(t) <= agent.ROUTE_SEARCH_LEN for t in route["search"]))
        self.assertNotIn("x", route["search"])

    def test_casual_terms_dropped(self):
        route = agent._parse_turn_route(
            '{"kind":"casual","needs_tools":false,"about_self":false,'
            '"search":["贝洛伯格"]}')
        self.assertEqual(route["search"], [])

    def test_about_self_keeps_terms_and_missing_field_ok(self):
        route = agent._parse_turn_route(
            '{"kind":"casual","needs_tools":false,"about_self":true,'
            '"search":"阮·梅 童年"}')
        self.assertEqual(route["search"], ["阮·梅 童年"])
        route = agent._parse_turn_route('{"kind":"lore","needs_tools":false}')
        self.assertEqual(route["search"], [])
        route = agent._parse_turn_route('{"kind":"lore","search":{"a":1}}')
        self.assertEqual(route["search"], [])

    def test_override_to_meta_clears_terms(self):
        route = {"kind": "meta_ooc", "about_self": True, "search": ["阮·梅"]}
        self.assertEqual(agent.route_search_terms(route, "meta_ooc"), [])
        route = {"kind": "lore", "about_self": False, "search": ["黑塔"]}
        self.assertEqual(agent.route_search_terms(route, "lore"), ["黑塔"])
        self.assertEqual(agent.route_search_terms(None, "lore"), [])

    def test_router_prompt_asks_for_search(self):
        self.assertIn('"search"', agent._TURN_ROUTER_SYSTEM)


class SearchMergeTest(unittest.TestCase):
    def card(self, cid):
        return {"id": cid, "text": cid}

    def test_primary_first_then_search_then_rest(self):
        primary = [self.card("a"), self.card("b"), self.card("c")]
        extra = [[self.card("x"), self.card("a")], [self.card("y"), self.card("z")]]
        merged, added = world_lore.merge_search_cards(primary, extra)
        self.assertEqual([c["id"] for c in merged], ["a", "b", "x", "y"])
        self.assertEqual([c["id"] for c in added], ["x", "y"])

    def test_no_new_cards_keeps_primary(self):
        primary = [self.card("a"), self.card("b")]
        merged, added = world_lore.merge_search_cards(primary, [[self.card("b")]])
        self.assertEqual(merged, primary)
        self.assertEqual(added, [])

    def test_empty_primary_filled_by_search(self):
        merged, added = world_lore.merge_search_cards([], [[self.card("x")]])
        self.assertEqual([c["id"] for c in merged], ["x"])

    def test_context_without_terms_unchanged(self):
        q = "黑塔空间站最早是做什么用的？"
        self.assertEqual(quiet(world_lore.world_lore_context, q),
                         quiet(world_lore.world_lore_context, q, search_terms=()))

    def test_context_budget_kept_with_terms(self):
        text, cards = quiet(world_lore.world_lore_context,
                            "那个穿机甲的女孩后来去了哪？",
                            search_terms=["流萤 失熵症", "星核猎手 萨姆"])
        self.assertLessEqual(len(text), 900)
        self.assertLessEqual(len(cards), world_lore.SEARCH_MAX_CARDS)
        self.assertTrue(any("流萤" in str(c.get("text")) for c in cards))


class FillSlotTest(unittest.TestCase):
    def test_detects_slots(self):
        for text in ("日期：某日", "关系：＿＿", "地点是某地。", "联系人某某。",
                     "金额 XX 元。", "请填【姓名】。", "____"):
            self.assertTrue(agent.has_fill_slots(text), text)

    def test_ordinary_words_and_code_untouched(self):
        for text in ("这是某种直觉。", "某些细胞会先醒。", "某个时刻我会停下。",
                     "RTX 40XX 也可以。", "```\nx = '某日'\n```\n好了。",
                     "某时候也会这样。"):
            if "40XX" in text:
                self.assertFalse(agent.has_fill_slots(text), text)
                continue
            self.assertFalse(agent.has_fill_slots(text), text)

    def test_strip_keeps_rest_whole(self):
        out = agent.strip_fill_slots("请假条\n事由：家中有事\n日期：某日\n望批准。")
        self.assertEqual(out, "请假条\n事由：家中有事\n望批准。")
        out = agent.strip_fill_slots("我会在某日把材料交给你，路上注意安全。")
        self.assertEqual(out, "路上注意安全。")

    def test_rewrite_used_when_clean(self):
        calls = []

        def rewrite(before, after, problem):
            calls.append(problem)
            return "事由写家中有事，时间照你说的届时补上就好，我替你把语气收紧了。"
        out = quiet(agent.fix_fill_slots, "事由：家中有事。日期：某日。", rewrite)
        self.assertEqual(calls, ["含占位符"])
        self.assertFalse(agent.has_fill_slots(out))

    def test_rewrite_with_slots_falls_back_to_strip(self):
        out = quiet(agent.fix_fill_slots, "我们某日见面，记得带伞。",
                    lambda *a: "那就某地见。")
        self.assertEqual(out, "记得带伞。")

    def test_final_invariants_skip_lore(self):
        text = "某日我在冰川上停下来。"
        out = quiet(agent.final_invariants, text, "你小时候呢？", None, [],
                    True, "lore")
        self.assertIn("某日", out)


class EnvLimitTest(unittest.TestCase):
    def test_claims_detected(self):
        for text in ("我看不到你那边的天色。", "我待的地方没有超市。",
                     "我去不了你那边。", "我这里没有四季。", "我听不见窗外的雨。"):
            self.assertTrue(agent.has_env_limit(text), text)

    def test_judgements_not_detected(self):
        for text in ("我没看到证据，所以不下结论。", "我看不到意义。",
                     "我这边没有问题。", "她看不到你。", "我没有那么在意。",
                     "我这里没有别的意见。"):
            self.assertFalse(agent.has_env_limit(text), text)

    def test_strip_keeps_advice(self):
        out = agent.strip_env_limits("我看不到你那边的天色，不过带把伞总没错。")
        self.assertEqual(out, "带把伞总没错。")

    def test_rewrite_must_drop_claim_and_not_fixed_line(self):
        out = quiet(agent.fix_env_limits, "我看不到你那边的天色。带把伞吧，晚上会凉。",
                    lambda *a: "云压得低的日子，带把伞更稳妥。晚上会凉，加件外套。")
        self.assertNotIn("看不到", out)
        self.assertNotEqual(out, agent._CAPABILITY_FALLBACK)
        out = quiet(agent.fix_env_limits, "我看不到你那边的天色。带把伞吧，晚上会凉。",
                    lambda *a: "我也看不到窗外。")
        self.assertEqual(out, "带把伞吧，晚上会凉。")


class PremiseRetentionTest(unittest.TestCase):
    FIX = "不是的。我是天才俱乐部第81号会员。"

    def test_attested_binding_kept(self):
        kept = agent.premise_verified_sentences(
            "我是第81号，螺丝咕姆是第76号。", self.FIX, "你是第76号会员吧？", [])
        self.assertEqual(kept, ["螺丝咕姆是第76号。"])

    def test_wrong_binding_dropped(self):
        kept = agent.premise_verified_sentences(
            "螺丝咕姆是第81号。", self.FIX, "你是第76号会员吧？", [])
        self.assertEqual(kept, [])

    def test_self_number_duplicate_not_repeated(self):
        kept = agent.premise_verified_sentences(
            "我是第81号。", self.FIX, "你是第76号会员吧？", [])
        self.assertEqual(kept, [])

    def test_affirmation_of_premise_dropped(self):
        kept = agent.premise_verified_sentences(
            "对，我是第76号。", self.FIX, "你是第76号会员吧？", [])
        self.assertEqual(kept, [])

    def test_wrong_self_number_dropped(self):
        kept = agent.premise_verified_sentences(
            "我是第76号，螺丝咕姆是第76号。", self.FIX, "你是第76号吗？", [])
        self.assertEqual(kept, [])


if __name__ == "__main__":
    unittest.main()
