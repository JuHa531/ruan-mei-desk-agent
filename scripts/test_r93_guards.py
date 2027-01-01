"""r93: the ID-number check maps an official full name (any name separator)
and 「X的编号/身份」 descriptions back to the short form the corpus pairs
with the number.  Wrong numbers must still be caught.  Samples are written
for this file; none come from a sealed question set."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "app"))

import agent_server as agent  # noqa: E402
import persona_retrieval as retrieval  # noqa: E402


def confirmed(name, bound):
    return bool(agent._confirmed_wrong_bindings(
        [{"name": name, "bound_to": bound}], [name], "", ""))


def supported(name, bound):
    return agent._binding_supported({"name": name, "bound_to": bound}, "", "")


class IdNumberFullNameTests(unittest.TestCase):
    KEEP = [("第1号", "赞达尔•壹•桑原"),
            ("第 1 号", "赞达尔•壹•桑原的编号"),
            ("第1号", "赞达尔·壹·桑原的身份"),
            ("第1号", "赞达尔"),
            ("第83号", "黑塔的编号")]
    CUT = [("第81号", "黑塔"),
           ("第1号", "黑塔"),
           ("第83号", "赞达尔•壹•桑原"),
           ("第81号", "赞达尔•壹•桑原的编号")]

    def test_full_name_and_descriptor_not_cut(self):
        for name, bound in self.KEEP:
            with self.subTest(bound=bound):
                self.assertFalse(confirmed(name, bound))
                self.assertTrue(supported(name, bound))

    def test_wrong_number_still_cut(self):
        for name, bound in self.CUT:
            with self.subTest(name=name, bound=bound):
                self.assertTrue(confirmed(name, bound))
                self.assertFalse(supported(name, bound))

    def test_name_side_full_name(self):
        self.assertFalse(confirmed("赞达尔•壹•桑原", "第1号"))
        self.assertTrue(confirmed("黑塔", "第81号会员"))

    def test_surfaces(self):
        surfaces = retrieval._id_name_surfaces("赞达尔•壹•桑原的编号")
        self.assertIn("赞达尔", surfaces)
        self.assertIn("赞达尔·壹·桑原", surfaces)
        # a one-character head is never used as a surface
        self.assertNotIn("阮", retrieval._id_name_surfaces("阮·梅"))


if __name__ == "__main__":
    unittest.main()
