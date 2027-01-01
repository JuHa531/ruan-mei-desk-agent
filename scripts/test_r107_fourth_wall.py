"""r107 A2: game-wiki wording ("可操作角色", "配队表", "当前记录不足") is
removed per clause on every path, including knowledge answers through
final_invariants; in-world sentences and proper nouns stay untouched."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402

LEAKS = [
    ("我行于同谐命途，这是配队表里的归类。", "同谐"),
    ("博识尊曾注视我，练度高低与此无关。", "博识尊"),
    ("我在模拟宇宙里与黑塔合作，战斗定位偏向辅助。", "黑塔"),
    ("螺丝咕姆是第76号，现有资料不足以说明更多。", "螺丝咕姆"),
    ("天才俱乐部第81号是我，当前记录也不足以说我是令使。", "天才俱乐部"),
    ("档案显示，艾丝妲是空间站站长。", None),
    ("萨姆是流萤所穿的机械装甲，可以编入队伍。", "萨姆"),
    ("仙舟「罗浮」属于仙舟联盟，角色定位和这无关。", "仙舟「罗浮」"),
]
SELF_ADMISSIONS = [
    "这是我作为可操作角色的战斗定位，冰属性。",
    "我是可玩角色之一，所以会出现在那里。",
]
IN_WORLD = [
    "我把这次的实验记录整理好了，你想看哪一页？",
    "年表记载星核先落到地表，之后才有寒潮。",
    # r126: 「千星纪游」 is a real-world trailer series (r125 acceptance), so
    # 「千星纪游记下了四末说」 is no longer in-world; see test_r126_guards.
    "厄兆先锋之间流传着四末说。",
    "我记下了你说的话，慢慢来。",
    "黑塔空间站的档案馆，我很少去。",
    "阿哈开启了最后的幻月游戏。",
]


class FourthWallTests(unittest.TestCase):
    def test_leak_clause_removed_names_kept(self):
        for sentence, name in LEAKS:
            out = agent.strip_fourth_wall_talk(sentence + "我更在意生命本身的变化。")
            for word in ("配队", "练度", "战斗定位", "资料", "当前记录", "档案显示",
                         "编入队伍", "角色定位"):
                self.assertNotIn(word, out, (sentence, out))
            if name:
                self.assertIn(name, out, (sentence, out))

    def test_self_admission_sentence_dropped(self):
        for sentence in SELF_ADMISSIONS:
            out = agent.strip_fourth_wall_talk(sentence + "我更在意生命本身的变化。")
            self.assertNotIn("角色", out, out)
            self.assertIn("生命本身", out)

    def test_in_world_unchanged(self):
        for sentence in IN_WORLD:
            self.assertEqual(agent.strip_fourth_wall_talk(sentence), sentence)
            self.assertEqual(agent.final_invariants(sentence, "随便聊聊"), sentence)

    def test_final_invariants_strips_on_knowledge_path(self):
        text = "我行于同谐命途，力量属冰。当前记录也不足以说我是令使。博识尊曾注视我。"
        out = agent.final_invariants(text, "你是令使吗？")
        self.assertNotIn("当前记录", out)
        self.assertIn("同谐", out)
        self.assertIn("博识尊", out)

    def test_final_invariants_keeps_asked_version(self):
        text = "「献给破晓的失控」在4.1版本开启。"
        self.assertEqual(agent.final_invariants(text, "它在哪个版本开放？"), text)


if __name__ == "__main__":
    unittest.main()
