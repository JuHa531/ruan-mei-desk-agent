"""r107 A3/A4: review prompt treats an invented user state (an unprompted
「你回来了」) and a denial of a card fact as defects; the persona prompt no
longer plants a 「回来」 example for 主人 turns."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402


class ReviewPromptTests(unittest.TestCase):
    def test_invented_user_state_defined(self):
        self.assertIn("没说刚到、刚回来", agent.PERSONA_REVIEW_SYSTEM)

    def test_card_fact_denial_is_fact_mismatch(self):
        self.assertIn("否认了证据卡片里明确写着", agent.PERSONA_REVIEW_SYSTEM)

    def test_modelfile_has_no_return_example(self):
        text = (ROOT / "ruanmei.Modelfile").read_text(encoding="utf-8")
        line = [x for x in text.splitlines() if "称呼他自己" in x][0]
        self.assertNotIn("回来", line)

    def test_self_claim_note_has_no_return_example(self):
        source = (ROOT / "app" / "agent_server.py").read_text(encoding="utf-8")
        self.assertNotIn("比如他回来了", source)


if __name__ == "__main__":
    unittest.main()
