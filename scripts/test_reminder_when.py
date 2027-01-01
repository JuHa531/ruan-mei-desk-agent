"""这一轮真的写入了提醒：她说的日期、钟点要和写入的一致。只用假模型和临时目录。"""
import datetime
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'app'), str(ROOT / 'scripts')]
import todo
from planner import Planner
from test_todo_intent import Ask as _Ask

NOW = datetime.datetime(2026, 12, 24, 9, 0)         # 周四
TODAY, TOMORROW = '2026-12-24', '2026-12-25'


def once(text, hour, date=TODAY):
    return text, hour, 'once', [], date


MEETING, WAKE, WATER = once('开会', '16:00'), once('起床', '07:00', TOMORROW), ('喝水', '15:00', 'daily', [], '')


class Told(unittest.TestCase):
    def told(self, new, words, before=()):
        with tempfile.TemporaryDirectory() as folder:
            planner = Planner(folder, lambda: NOW)
            for item in before:
                planner.add_reminder(*item)
            was = todo.rings(planner)
            for item in new:
                planner.add_reminder(*item)
            return todo.when_told(planner, words, was)

    def check(self, want, cases):
        for new, before, texts in cases:
            for words in texts:
                with self.subTest(words):
                    self.assertEqual(self.told(new, words, before), want)

    def test_another_hour_half_or_day_is_wrong(self):
        self.check('wrong', (
            ([MEETING], (), ('好，五点叫你。', '记下了，下午五点提醒你开会。', '五点的提醒设好了。', '今天17:00我会叫你。', '明天四点叫你。',
                             '早上四点提醒你。', '每天四点叫你。', '五点准时提醒你别忘了带材料。')),
            ([WAKE], (), ('今天七点叫你。', '周六七点叫你。', '明晚七点叫你。', '后天早上七点叫你。')),
            ([WATER], (), ('每天四点叫你喝水。', '每周三三点提醒你。')),
            ([WAKE, once('吃药', '21:00')], (), ('明早七点叫你起床，今晚十点提醒你吃药。',))))

    def test_what_is_right_or_about_something_else_passes(self):
        self.check('', (
            ([MEETING], (), ('四点叫你。', '下午四点提醒你开会。', '16:00 提醒你。', '五点开会，四点提醒你。', '四点提醒你五点的会。', '记下了，到时叫你。',
                             '五点的会，提前一小时，四点叫你。', '设好了。别熬到两点。', '要不要五点再叫你一次？', '周四下午四点提醒你。', '24号四点叫你。',
                             '四点叫你。六点前把材料收好。', '没有设在五点，是四点。')),
            ([WAKE], (), ('明早七点叫你。', '周五七点叫你。', '今晚早点睡，明早七点叫你。')),
            ([WATER], (), ('每天三点叫你喝水。', '以后每天15:00叫你。')),
            ([('开会', '09:30', 'weekly', [1, 3], '')], (), ('每周一、三上午九点半提醒你。', '周一和周三九点半叫你。')),
            ([('打卡', '08:30', 'weekdays', [], '')], (), ('工作日八点半叫你。', '周一到周五八点半叫你。')),
            ([once('关火', '01:00', TOMORROW)], (), ('今晚一点叫你。', '凌晨一点叫你。')),
            ([MEETING], [once('吃药', '17:00')], ('四点提醒你开会，五点提醒你吃药。',)),
            ([], [once('吃药', '17:00')], ('八点叫你。', '今天不冷。'))))         # 这一轮没设

    def test_what_may_be_the_hour_of_the_thing_is_only_followed_by_the_real_one(self):
        self.check('unsure', (([MEETING], (), ('好，五点。', '定在五点了。', '五点开会前叫你。')), ([MEETING], [once('吃药', '17:00')], ('好，五点提醒你。',))))


class Turn(_Ask):
    SAID = '五点开会，四点提醒我'
    LINE = '（实际设的提醒：12月24日 周四 16:00 开会。）'

    def reply(self, *hers, said=SAID, at='16:00'):
        call = self.call('remind', action='add', text='开会', at=at, repeat='once', date=TODAY)
        text, model = self.ask(said, [call] + [{'content': h} for h in hers])
        return text, model.call_count, [r['time'] for r in self.p.reminders()]

    def test_right_words_are_left_alone(self):
        for hers in ('五点开会，四点提醒你。', '记下了，下午四点叫你。', '好，16:00 提醒你开会。', '记下了，到时叫你。'):
            self.assertEqual(self.reply(hers, '不该再问'), (hers, 2, ['16:00']), hers)

    def test_a_wrong_hour_is_said_again(self):
        self.assertEqual(self.reply('记下了，五点叫你。', '记下了，四点叫你。'), ('记下了，四点叫你。', 3, ['16:00']))

    def test_wrong_twice_keeps_her_words_and_adds_what_was_set(self):
        for again in ('记下了，五点叫你。', '嗯，明天四点叫你。'):
            self.assertEqual(self.reply('记下了，五点叫你。', again), (again + '\n\n' + self.LINE, 3, ['16:00']))

    def test_not_sure_is_not_sent_back(self):
        self.assertEqual(self.reply('好，五点。', '不该再问'), ('好，五点。\n\n' + self.LINE, 2, ['16:00']))

    def test_a_reminder_moved(self):
        self.p = planner = Planner(tempfile.mkdtemp(), lambda: NOW)
        planner.add_reminder(*MEETING)
        move = self.call('remind', action='edit', id=planner.reminders()[0]['id'], at='17:00')
        text, model = self.ask('开会那个提醒改到下午五点', [move, {'content': '改好了，四点叫你。'}, {'content': '改好了，五点叫你。'}], planner=planner)
        self.assertEqual((text, planner.reminders()[0]['time']), ('改好了，五点叫你。', '17:00'))


if __name__ == '__main__':
    unittest.main()
