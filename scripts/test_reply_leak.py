# -*- coding: utf-8 -*-
"""她的英文内部草稿不能原样发出去（真实 app 里漏过一次，见 LEAK）。"""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'app'), str(Path(__file__).resolve().parent)]
import agent_server as agent
import draft_checks
import test_todo_intent as base

LEAK = ('Need to keep it: judgment first. E.g. "日程改动不必急，先定下来再记才稳。周日团建这件事我还放在清单外..." ending with question about time/reminder.\n\n'
        'Also maybe mention 修眼镜 已记、无提醒. Keep brief.日程变动不必急着记下，等定下来再记更稳妥。')


class Judge(unittest.TestCase):
    def test_drafts_are_found(self):
        for text in (LEAK,
                     '先放着吧。We should answer briefly and not add anything. 周日再说。',
                     '好。\n(The user only mentions it, so no tool call.)\n改期是常事。',
                     '- keep the tone calm and short\n水凉了再放茶。',
                     'User says 聚会改到周六, not a request to add. 那就周六见。',
                     "I should ask what time he wants. 几点？",
                     'Let me check the list first. 修眼镜那条还在。',
                     '**Draft:** he is tired so just comfort him\n早点睡。',
                     '1. answer in one or two sentences\n不必勉强。',
                     'Okay, the user wants a reminder.\n几点叫你？',
                     '不急。The reminder is already set for nine. 九点叫你。'):
            self.assertTrue(draft_checks.english_draft(text, '我同事说他们团建改到周日了'), text)

    def test_ordinary_replies_are_not(self):
        for text in ('推荐你听《All of me loves all of you》。', '歌名是 Yesterday Once More，老歌了。', '用 `git commit -m x` 提交就行。',
                     '```python\nfor x in the list of names: print(x)\n```\n跑一下。', '```\nthis is not closed and it goes on',
                     '她在读 On the Origin of Species。', '可以说 "I would like to book a table"。', '报错是 no such file or directory，路径写错了。',
                     'On the Origin of Species 我读过。', 'git push origin main\n这一步别急。', 'pip install some package\n装好再跑。',
                     'git 里先 commit 再 push，最后 pull 一次。', 'OK，那就这样。', 'DNA 和 RNA 不是一回事。', 'Windows Defender Firewall 开着就好。',
                     '去看 https://example.com/this-is-a-page/about/the/list 。', 'PCR、ELISA、Western blot 都可以。', '嗯。', ''):
            self.assertFalse(draft_checks.english_draft(text, '在忙什么'), text)

    def test_english_he_asked_for_or_brought_stays(self):
        line = 'I would like to move our meeting to Friday.'
        for asked in ('帮我用英文写一句改期', '翻译一下：我想把会议改到周五', '这句英语怎么说', '写个 python 脚本', '给个英文版',
                      'How do I say this to him?', '造个英语句子'):
            self.assertFalse(draft_checks.english_draft(line, asked), asked)
        for asked in ('明天提醒我写英语作业', '别用英文，直接说', '他英语考砸了', '不要说英文'):
            self.assertTrue(draft_checks.english_draft(LEAK, asked), asked)
        self.assertFalse(draft_checks.english_draft('No space left on the device\n磁盘满了。', '怎么回事', '写入失败：no space left on the device'))
        self.assertTrue(draft_checks.english_draft(LEAK, '怎么回事', 'no space left on the device'))


    def test_short_or_broken_up_notes_are_found(self):
        for text in ('Keep brief.日程变动不必急着记。', 'Draft: "水开了就关火" then stop there.\n水开了就关火。',
                     'We need: 1 judgement + 1 reason. 他升得不算早。', 'She should sound calm here. 改到周日也好。',
                     '(Maybe ask how long it has been.) 几天没吃了？', 'Just list the open ones, keep it short.\n还剩两件。',
                     'Hmm, this is casual talk so no list. 雨声不吵。', 'I need to find the task id first. 买菜那条划掉了。', 'Avoid sounding like a guide. 多穿一件。', 'Let me think about what he asked. 多穿一件。'):
            self.assertTrue(draft_checks.english_draft(text, '下雨了'), text)

    def test_english_that_is_the_answer_stays(self):
        # 12-24 真实 app：问 ASAP 的缩写，正确答案被当成草稿退回，重说后丢了原词。
        for asked, text in (
                ('ASAP是什么的缩写', 'as soon as possible，尽快的意思。'), ('ASAP是啥', 'as soon as possible 的缩写，尽快。'),
                ('KISS原则是什么的缩写', 'keep it short and simple，也有人说 keep it simple, stupid。'),
                ('EULA 全称是啥', 'end user license agreement，最终用户许可协议。'), ('WYSIWYG 是什么', 'what you see is what you get，所见即所得。'),
                ('推荐首歌', 'you are my sunshine 这首就好。'), ('推荐首歌', 'should I stay or should I go，吵一点，提神。'),
                ('推荐首歌', 'if you need me, let me know，老歌。'), ('在听什么', 'let me down slowly，听了两遍。'),
                ('莎士比亚最有名那句是啥', 'To be, or not to be, that is the question。独白的开头。'),
                ('英国那张海报写的什么', 'keep calm and carry on，战时印的。'), ('先到先得怎么讲', 'first come, first served。'),
                ('压缩视频', 'ffmpeg -i in.mp4 -vf scale=1280:-1 out.mp4\n这样就行。'),
                ('连不上共享文件夹', 'The user name or password is incorrect 就是密码不对。'),
                ('git 报错了', 'You need to resolve your current index first，先把冲突解决掉。')):
            self.assertFalse(draft_checks.english_draft(text, asked), text)


class Turn(base.Ask):
    good = {'content': '改期是常事，等他们定下来再说。'}

    def test_chat_turn_is_asked_again(self):
        text, model = self.ask('我同事说他们团建改到周日了', [{'content': LEAK}, self.good])
        self.assertEqual(text, self.good['content']); self.assertEqual(model.call_count, 2)

    def test_an_abbreviation_spelled_out_is_sent_as_is(self):
        line = 'as soon as possible，尽快的意思。'
        text, model = self.ask('ASAP是什么的缩写', [{'content': line}])
        self.assertEqual(text, line); self.assertEqual(model.call_count, 1)

    def test_twice_is_not_shown(self):
        for said in ('我同事说他们团建改到周日了', '明早八点叫醒我'):
            text, model = self.ask(said, [{'content': LEAK}] * 2)
            self.assertEqual(text, draft_checks.DRAFT_FALLBACK); self.assertEqual(model.call_count, 2)

    def test_list_turn_does_not_act_twice(self):
        add = self.call('remind', action='add', text='该起床了', at='08:00')
        text, model = self.ask('明早八点叫醒我', [add, {'content': LEAK}, {'content': '定好了，明早八点叫你。'}])
        self.assertEqual(text, '定好了，明早八点叫你。'); self.assertEqual(len(self.p.reminders()), 1)
        self.assertNotIn('tools', model.call_args_list[-1].args[1])
        # 重写时硬要再调一次工具，也不执行。
        other = self.call('remind', action='add', text='再叫一次', at='08:05')
        text, _ = self.ask('明早八点叫醒我', [add, {'content': LEAK}, other])
        self.assertEqual(text, draft_checks.DRAFT_FALLBACK); self.assertEqual(len(self.p.reminders()), 1)

    def test_list_turn_may_still_act_after_a_leak(self):
        add = self.call('remind', action='add', text='该起床了', at='08:00')
        text, _ = self.ask('明早八点叫醒我', [{'content': LEAK}, add, {'content': '定好了，明早八点叫你。'}])
        self.assertEqual(text, '定好了，明早八点叫你。'); self.assertEqual(len(self.p.reminders()), 1)

    def test_leak_after_the_list_sent_it_back(self):
        # 真实发生的顺序：先空口说记了，退回，再漏草稿。两种重说各算各的。
        text, model = self.ask('我同事说他们团建改到周日了', [{'content': '记下了，到时候我提醒你。'}, {'content': LEAK}, self.good])
        self.assertEqual(text, self.good['content']); self.assertEqual(model.call_count, 3)
        text, _ = self.ask('我同事说他们团建改到周日了', [{'content': LEAK}, {'content': '记下了，到时候我提醒你。'}, self.good])
        self.assertEqual(text, self.good['content'])

    def test_english_he_wanted_goes_through(self):
        line = 'I would like to move our meeting to Friday.'
        self.assertEqual(self.ask('用英文写一句：想把会改到周五', [{'content': line}])[0], line)
        before = [{'role': 'user', 'content': '用英文写一句：想把会改到周五'}, {'role': 'assistant', 'content': line}]
        self.assertEqual(self.ask('再客气一点', [{'content': 'Would it be possible to move it to Friday?'}], before)[0],
                         'Would it be possible to move it to Friday?')


class Computer(Turn):
    """电脑操作轮不走直接回复，也要查。"""
    kind = 'computer_task'

    def test_what_a_tool_printed_may_be_quoted(self):
        run = self.call('system_info')
        with patch.object(agent, 'compact_tool_result', return_value='error: no space left on the device'):
            text, _ = self.ask('看一下电脑状态', [run, {'content': 'no space left on the device\n磁盘满了。'}])
        self.assertIn('磁盘满了', text)


if __name__ == '__main__':
    unittest.main()
