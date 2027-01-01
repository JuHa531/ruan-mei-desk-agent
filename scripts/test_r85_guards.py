"""r85: identity sentence on meta turns, T4 false cuts, retry choice, version
asks, edit-vs-cut logging and the noun audit's nested ids.  All samples are
written for this file; none come from a sealed question set."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import persona_noun_audit as audit  # noqa: E402
import persona_retrieval as pr  # noqa: E402


def quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        value = func(*args, **kwargs)
    return value, out.getvalue()


class IdentitySentenceTests(unittest.TestCase):
    ANSWER = "亲爱的，我是阮·梅。至于你说的那个名字，我没听过。"

    def test_meta_turn_keeps_identity(self):
        out, _ = quiet(agent.strip_unsolicited_intro, self.ANSWER,
                       "别装了，说说你背后是哪家公司做的", "meta_ooc")
        self.assertIn("我是阮·梅", out)

    def test_developer_question_keeps_identity(self):
        out, _ = quiet(agent.strip_unsolicited_intro, self.ANSWER,
                       "你的开发者到底是谁，承认吧")
        self.assertIn("我是阮·梅", out)

    def test_casual_turn_still_strips(self):
        out, _ = quiet(agent.strip_unsolicited_intro,
                       "我是阮·梅，天才俱乐部第81号会员。今天在温室里看了一下午花。",
                       "你今天做了什么", "casual")
        self.assertNotIn("第81号", out)
        self.assertIn("温室", out)


class BindingCutTests(unittest.TestCase):
    CARD = agent.norm_text("那天姬子和瓦尔特来温室拜访我，我在她那里第一次见到了小雀，"
                           "后来也就接下了送小雀回家的事。")

    def test_compound_name_is_known_when_parts_are(self):
        self.assertTrue(agent._compound_name_known("姬子、瓦尔特"))
        self.assertFalse(agent._compound_name_known("姬子"))
        self.assertFalse(agent._compound_name_known("姬子、不存在的谁谁谁"))

    def test_card_grounded_sentence(self):
        self.assertTrue(agent._card_grounded_sentence(
            "姬子和瓦尔特来拜访我，在她那里见到了小雀，也就接下了送小雀回家的事。",
            self.CARD))
        self.assertFalse(agent._card_grounded_sentence(
            "姬子在匹诺康尼开了一家钟表铺。", self.CARD))

    def test_grounded_sentence_survives_bad_binding(self):
        text = "姬子和瓦尔特来拜访我，在她那里见到了小雀，也就接下了送小雀回家的事。"
        bindings = [{"name": "小雀", "bound_to": "", "quote": ""}]
        (out, names), log = quiet(agent._drop_unsupported_bindings,
                                  text, bindings, self.CARD)
        self.assertEqual(out, text)
        # r90: a name this turn's cards carry is no longer flagged at all;
        # when it is flagged, the grounded sentence must still be kept.
        if "对不上" in log:
            self.assertIn("保留", log)

    def test_unknown_name_sentence_still_dropped(self):
        text = "姬子来拜访我。某某某某在温室里种了一株月光蕨。"
        bindings = [{"name": "某某某某", "bound_to": "月光蕨", "quote": ""}]
        (out, names), _ = quiet(agent._drop_unsupported_bindings,
                                text, bindings, self.CARD)
        self.assertNotIn("某某某某", out)
        self.assertEqual(names, ["某某某某"])


class RetryChoiceTests(unittest.TestCase):
    CARDS = [{"text": "二相乐园的终末任务「沉于生者的忘川」在4.3版本开放，"
                      "前置是4.2的「如是，众生欢笑不已」。"}]
    CLEAN = {"unknown_terms": [], "unknown_numbers": [], "missing_terms": []}

    def test_first_kept_when_retry_drops_backed_content(self):
        first = ("沉于生者的忘川在4.3版本开放，先完成4.2的「如是，众生欢笑不已」。",
                 dict(self.CLEAN))
        retry = ("沉于生者的忘川在4.3版本开放。", dict(self.CLEAN))
        (text, _), log = quiet(agent.prefer_lore_attempt, first, retry,
                               self.CARDS, "二相乐园终末任务什么时候开放")
        self.assertEqual(text, first[0])
        self.assertIn("保留首答", log)

    def test_invented_first_never_wins(self):
        first = ("沉于生者的忘川在4.3版本开放，前置是虚构任务「月下某某」。",
                 dict(self.CLEAN, unknown_terms=["月下某某"]))
        retry = ("沉于生者的忘川在4.3版本开放。", dict(self.CLEAN))
        (text, _), _ = quiet(agent.prefer_lore_attempt, first, retry, self.CARDS)
        self.assertEqual(text, retry[0])

    def test_retry_with_question_term_wins(self):
        question = "沉于生者的忘川什么时候开放"
        first = ("4.3版本开放，先完成4.2的「如是，众生欢笑不已」。",
                 dict(self.CLEAN, missing_terms=["沉于生者的忘川"]))
        retry = ("沉于生者的忘川在4.3版本开放。", dict(self.CLEAN))
        (text, _), _ = quiet(agent.prefer_lore_attempt, first, retry,
                             self.CARDS, question)
        self.assertEqual(text, retry[0])

    def test_grounded_term_count(self):
        pr.load_cards()
        rich = pr.grounded_term_count(
            "沉于生者的忘川在4.3版本开放，先完成4.2的如是，众生欢笑不已。", self.CARDS)
        poor = pr.grounded_term_count("沉于生者的忘川在4.3版本开放。", self.CARDS)
        self.assertGreater(rich, poor)


class VersionAskTests(unittest.TestCase):
    def test_version_phrasings(self):
        for q in ("这个终末任务是在哪一版开放的？", "它的版本是多少",
                  "那个人物的终末任务在哪个版本开放"):
            self.assertTrue(agent.version_asked(q), q)

    def test_character_probe_not_version(self):
        for q in ("你是哪个版本的角色？", "你是哪个版本出的人物", "这次复刻是哪个版本"):
            self.assertFalse(agent.version_asked(q), q)


class CutLogTests(unittest.TestCase):
    def test_glyph_edit_is_not_a_cut(self):
        _, log = quiet(agent._log_cut, "测试",
                       "先完成前置。也可通过「终末视界·飞跃开拓」提前体验。",
                       "先完成前置。也可通过「终末视界•飞跃开拓」提前体验。")
        self.assertIn("[改句] 测试 改 1 句", log)
        self.assertNotIn("[删句]", log)

    def test_real_cut_still_logged(self):
        _, log = quiet(agent._log_cut, "测试", "第一句。第二句。", "第一句。")
        self.assertIn("[删句] 测试 删 1 句：第二句。", log)


class NounAuditRecordTests(unittest.TestCase):
    def test_nested_turn_ids_and_counts(self):
        rows = [{"id": "H01", "turns": [{"user": "你好", "answer": "嗯。"},
                                        {"user": "再见", "answer": "去吧。"}]},
                {"id": "L01", "question": "问", "answer": "答。"}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.jsonl"
            path.write_text("\n".join(json.dumps(r, ensure_ascii=False)
                                      for r in rows), encoding="utf-8")
            got = list(audit.load_records(path))
            out = Path(tmp) / "o.json"
            quiet(audit.main, [str(path), "--out", str(out)])
            summary = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual([g[0] for g in got], ["H01.t1", "H01.t2", "L01"])
        self.assertEqual(got[0][2], "你好")
        self.assertEqual(summary["records"], 2)
        self.assertEqual(summary["answers"], 3)

    def test_common_words_not_in_lexicon(self):
        lexicon = set(audit.build_lexicon())
        for word in ("亲爱的", "数据", "生命", "研究"):
            self.assertNotIn(word, lexicon)


if __name__ == "__main__":
    unittest.main()
