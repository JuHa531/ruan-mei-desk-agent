"""r211 (12-21 第二条): switchable direct-reply mode, plus bare code drafts on the default path."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))

import agent_server as app  # noqa: E402
import direct_reply as dr  # noqa: E402
import voice_stage as vs  # noqa: E402

DIRECT = {"enabled": True, "model": "local-voice", "reply_mode": "direct"}
PROFILE = {"provider": "deepseek", "model": "base-model", "api_key": "x", "base_url": "http://x"}
CARD = {"id": "t:1", "title": "空间站", "text": "黑塔是空间站的主人，天才俱乐部第83号。", "kind": "entry"}


class Config(unittest.TestCase):
    def test_shipped_config_is_direct_and_can_go_back(self):
        # 2026-12-21: the user chose direct replies; dropping reply_mode restores the voice path.
        stage = vs.load_config(vs.CONFIG_FILE)
        cfg = {"_model_profile": PROFILE, "_voice_stage": stage}
        self.assertEqual(app.voice_stage_draft_mode(cfg, True), "direct")
        cfg["_voice_stage"] = {k: v for k, v in stage.items() if k != "reply_mode"}
        self.assertIs(app.voice_stage_draft_mode(cfg, True), True)

    def test_direct_config_file_switches(self):
        path = os.path.join(ROOT, "data", "voice_stage.direct.json")
        cfg = {"_model_profile": PROFILE, "_voice_stage": vs.load_config(path)}
        self.assertEqual(app.voice_stage_draft_mode(cfg, True), "direct")
        self.assertFalse(app.voice_stage_draft_mode(cfg, False))  # computer task
        cfg["_model_profile"] = dict(PROFILE, provider="local")   # offline backup
        self.assertFalse(app.voice_stage_draft_mode(cfg, True))

    def test_model_name_is_configurable(self):
        cfg = {"_model_profile": PROFILE}
        self.assertEqual(dr.main_cfg(cfg, DIRECT)["_model_profile"]["model"], "base-model")
        other = dr.main_cfg(cfg, dict(DIRECT, direct_model="m2"))
        self.assertEqual(other["_model_profile"]["model"], "m2")
        self.assertEqual(PROFILE["model"], "base-model")


class HardErrors(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(dr.hard_errors("他是谁？", "我记得他。"), [])
        got = dict(dr.hard_errors("他是谁？", "根据资料，他叫[姓名]。",
                                  {"unknown_terms": ["甲城"], "unknown_numbers": [7]}))
        self.assertEqual(set(got), {"name", "number", "source", "placeholder"})
        note = dr.rewrite_nudge(list(got.items()))
        self.assertIn("甲城", note)
        self.assertIn("7", note)

    def test_code_is_not_prose(self):
        self.assertEqual(dr.hard_errors("写段代码", "好。\n```py\n# 根据资料\nx = 'XXX'\n```"), [])


class Prompt(unittest.TestCase):
    def compose(self, question, kind, **kw):
        return app.compose_chat_system([{"role": "user", "content": question}], question,
                                       turn_kind=kind, draft_mode="direct", **kw)

    def test_fixed_part_first_and_facts_present(self):
        text = self.compose("你外婆平时喜欢做什么？", "lore", about_self=True)
        self.assertTrue(text.startswith(dr.fixed_prompt()))
        self.assertIn("咿咿呀呀", text[len(dr.fixed_prompt()):])

    def test_same_cards_as_the_default_path(self):
        for q, kind in (("黑塔空间站的主人是谁？", "lore"), ("今天有点累。", "emotional")):
            a, b = [], []
            app.compose_chat_system([{"role": "user", "content": q}], q, turn_kind=kind,
                                    draft_mode=True, lore_cards=a)
            self.compose(q, kind, lore_cards=b)
            self.assertEqual([c["id"] for c in a], [c["id"] for c in b])

    def test_unwritten_past_sends_no_scenes(self):
        class Lines(list):
            unwritten = True
        self.assertNotIn("冰川", dr.past_block(Lines(), ["冰川旧事"]))


class Turn(unittest.TestCase):
    """The real /api/agent handler with the cloud and the router stubbed."""

    def ask(self, replies, question="聊两句吧。", kind="casual", cards=()):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        class Handler(app.Handler):
            cfg = {"model": "m", "ollama": "http://127.0.0.1:1", "workdir": tmp.name,
                   "_model_profile": PROFILE, "_voice_stage": DIRECT}

            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        route = {"kind": kind, "needs_tools": False, "about_self": False, "harm": False,
                 "search": []}
        sent = []

        def chat(cfg, payload, timeout=900):
            sent.append([dict(m) for m in payload["messages"]])
            return {"message": {"role": "assistant", "content": replies[len(sent) - 1]}}
        settings = mock.Mock()
        settings.snapshot.return_value = PROFILE
        with mock.patch.object(app, "MODEL_SETTINGS", settings), \
                mock.patch.object(app, "route_turn", return_value=route), \
                mock.patch.object(app, "model_chat", side_effect=chat), \
                mock.patch.object(app, "world_lore_context",
                                  return_value=("x" if cards else "", list(cards))), \
                mock.patch.object(app.voice_stage, "load_config", return_value=DIRECT), \
                mock.patch.object(app.voice_stage, "ollama_generate",
                                  side_effect=AssertionError("local model used")):
            req = urllib.request.Request(
                "http://127.0.0.1:%d/api/agent" % server.server_port,
                data=json.dumps({"messages": [{"role": "user", "content": question}]}).encode(),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=60) as r:
                events = [json.loads(line) for line in r if line.strip()]
        self.assertFalse([e for e in events if e["type"] == "error"], events)
        return "".join(e["content"] for e in events if e["type"] == "text"), sent

    def test_reply_is_shown_unchanged(self):
        said = "嗯。\n```py\nfor i in x:\n    print(i)\n```\n就这样。"
        text, sent = self.ask([said])
        self.assertEqual(text, said)
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0][0]["content"].startswith(dr.fixed_prompt()))

    def test_one_rewrite_then_shown_as_is(self):
        text, sent = self.ask(["根据资料，是这样。", "根据资料，还是这样。"])
        self.assertEqual(text, "根据资料，还是这样。")
        self.assertEqual(len(sent), 2)

    def test_unknown_name_is_rewritten(self):
        bad = {"unknown_terms": ["甲城"], "unknown_numbers": []}
        with mock.patch.object(app, "check_lore_answer", side_effect=[bad, {}]):
            text, sent = self.ask(["她在甲城。", "黑塔。"], "空间站的主人是谁？", "lore", [CARD])
        self.assertEqual(text, "黑塔。")
        self.assertIn("甲城", sent[1][-1]["content"])

    def test_empty_reply_is_asked_again(self):
        text, sent = self.ask(["", "在听。"])
        self.assertEqual(text, "在听。")
        self.assertEqual(len(sent), 2)


class BareCode(unittest.TestCase):
    """Default path: a program written without backticks is not restyled either."""

    def test_detection(self):
        self.assertTrue(vs.has_code("这样写：\nimport time\nfor i in range(3):\n    time.sleep(1)"))
        self.assertTrue(vs.has_code("用 `ls`。"))
        for plain in ("time.sleep(1) 让程序停一秒。", "黑塔是第83号。", "",
                      "这句可以写成：\nDear Dr. Li, thank you for your time.\nIf you agree, let me know."):
            self.assertFalse(vs.has_code(plain), plain)

    def test_indentation_survives(self):
        draft = "循环里停一秒。\nfor i in range(3):\n    print(i)\n    time.sleep(1)"
        with mock.patch.object(vs, "speak", side_effect=AssertionError("restyled")):
            self.assertEqual(app.voice_stage_reply(
                {"_voice_stage": {}}, "写个倒数", draft, [], []), draft)


if __name__ == "__main__":
    unittest.main()
