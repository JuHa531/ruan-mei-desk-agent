"""「到点你叫我就行」 right after a reminder was set: her true answer stands, a wrong one does not."""
import datetime
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import todo  # noqa: E402
from planner import Planner  # noqa: E402

NOW = datetime.datetime(2026, 12, 26, 12, 5)
PARCEL, WAKE = ('该去取快递了', '16:00', '2026-12-26'), ('该起床了', '07:00', '2026-12-27')


class CountedOnTests(unittest.TestCase):
    def unmet(self, reminder, said, answer):
        with tempfile.TemporaryDirectory() as d:
            p = Planner(d)
            p.now = lambda: NOW
            if reminder:
                p.add_reminder(reminder[0], reminder[1], 'once', [], reminder[2])
            return todo.unmet(p, said, answer, False, True)

    def test_what_is_set_may_be_said(self):
        for r, said, answer in (
                (PARCEL, '那我先睡会儿，四点你叫我。', '下午四点那条提醒已经在，到点会叫醒你，不用再加一条。'),
                (PARCEL, '行，到点你叫我就行。', '今天十六点那条还在，到时会叫你。'),
                (PARCEL, '好，那我先去忙了，四点你记得叫我。', '四点会叫你取快递。'),
                (WAKE, '那我睡了，明早七点你叫我啊。', '好，七点会叫你。')):
            self.assertFalse(self.unmet(r, said, answer), said)

    def test_a_promise_with_nothing_behind_it_is_sent_back(self):
        for r, said, answer in (
                (PARCEL, '行，到点你叫我就行。', '好，五点会叫你。'),
                (None, '行，到点你叫我就行。', '好，到点会叫你。'),
                (None, '那我先睡会儿，四点你叫我。', '好，四点会叫你。'),
                (PARCEL, '那我先睡会儿，五点你叫我。', '好，五点会叫你。'),
                (PARCEL, '四点叫我给妈妈打电话。', '好，四点会叫你给妈妈打电话。'),
                (PARCEL, '改成五点叫我吧。', '改好了，五点会叫你。'),
                (PARCEL, '算了，四点别叫我了。', '好，已经取消了。'),
                (PARCEL, '明天四点你叫我。', '好，明天四点会叫你。')):
            self.assertTrue(self.unmet(r, said, answer), said)

    def test_a_long_run_of_digits_is_read_at_once(self):
        start = time.perf_counter()
        for text in ('1' * 5000 + 'x', '今天1 ' * 2000, '到时候' * 2000):
            self.assertIsNone(todo._COUNTS_ON_RE.search(text))
        self.assertLess(time.perf_counter() - start, 5)


if __name__ == '__main__':
    unittest.main()
