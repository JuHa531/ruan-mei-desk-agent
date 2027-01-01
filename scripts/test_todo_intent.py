"""12-24 第 1 项：提醒、闹钟和清单的说法识别，以及「没记就不能说记了」。"""
import datetime
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import agent_permissions
import agent_server as agent
import persona_retrieval
import todo
import todo_intent
from planner import Planner
from test_planner import Clock

# 用户 12-24 给的原句
USER_YES = ('明早八点叫醒我', '三点的时候叫一下我', '定个明早七点的闹钟', '设个闹钟，六点半', '晚上十点催我睡觉',
            '以后每天11点催我睡觉', '过10分钟告诉我一声', '明天九点有考试，别让我忘了', '帮我记着周五还书',
            '记一下明天要交报告', '把买菜划掉', '今天还剩什么没做')
USER_NO = ('你能提醒我一下牛顿第二定律吗', '提醒一下，你刚才说错了')

# 自拟，按类别
OWN_YES = (
    # 叫 / 喊 / 催
    '七点半喊我起床', '叫我六点起来跑步', '半小时后叫我', '催我十一点前关电脑', '下午两点一刻喊我一声', '你明天早点叫醒我',
    '再过一个半小时叫我收衣服', '到点叫我吃药',
    # 闹钟 / 计时
    '帮我把明天的闹钟取消了', '来个闹钟，下午四点', '倒计时二十分钟', '闹钟改到八点',
    # 告诉 / 通知
    '五点整通知我', '15:30 告诉我该出门了', '两个小时以后说一声',
    # 别忘 / 记
    '后天要体检，别叫我忘了', '我怕忘了，周三下午要开组会', '给我记上：周日给妈妈打电话', '记下来，月底交房租', '帮我记一下买洗衣液',
    '周五要还书，提醒',
    # 查
    '我还有哪些事没做完', '看看我的清单', '我都设了哪些提醒', '明天有什么要做的事吗',
    # 仍是提醒
    # 别错过 / 留备忘
    '别让我错过今晚八点的直播', '明天早上的火车，千万别让我睡过头', '给我留个备忘：给妈妈打电话', '写个便签，买电池',
    '备忘一下：周四交房租', '周日记得让我给外婆打电话',
    '水费还没交，帮我记上', '帮我盯着点时间，九点半得出门', '过会儿我得去趟银行，你帮我想着点', '我刚把闹钟关了，重新给我设一个八点的',
    '你能帮我设个闹钟吗', '你会叫我起床吗，明早七点', '定个闹钟，七点写代码',
    '你能提醒我一下喝水吗', '记得提醒我带伞', '提醒我给老师回邮件', '不用提醒我喝水了',
)
OWN_NO = (
    # 让她讲知识或回忆
    '提醒我一下光合作用的公式是什么', '你提醒我一下上次说到哪了', '告诉我三点共线怎么证明', '能提醒我一下这个单词的意思吗',
    # 说别人，说过去
    '我妈每天早上六点叫我起床，烦死了', '昨天十点他催我睡觉', '室友提醒我带伞，我没听', '谢谢你提醒我', '多亏你提醒，不然就错过了',
    # 说闹钟和提醒本身
    '我刚把闹钟关了又睡着了', '今早顺手按掉了闹钟', '帮我想着点好听的名字',
    '闹钟响了我没听见', '闹钟是谁发明的', '手机怎么设闹钟', '你为什么总提醒我喝水',
    '你以前会设闹钟吗', '你平时用闹钟吗', '你自己也定闹钟起床吗', '你会用便签吗',
    # 要做一个程序，不是要设
    '帮我写一个闹钟程序', '做一个倒计时网页', '写个待办清单小程序', '画一个闹钟图标', '写一首关于闹钟的诗', '你还记得让我难过的那天吗', '备忘录是什么时候发明的', '别让我错过你', '昨天别让我迟到就好了',
    # 称呼、含一点 / 记得 / 忘
    '以后每天叫我亲爱的吧', '你还记得外婆明天生日这种事吗', '我怕忘了外婆的样子', '别让我忘了你', '快一点告诉我答案', '有一点想睡觉',
    '我记得周五下过雨', '帮我记住这种感觉就好了', '第三点我没听懂', '今天没什么想做的', '你今天还剩什么没做',
)


def history(*pairs):
    return [{'role': role, 'content': text} for role, text in pairs]


class Intent(unittest.TestCase):
    def setUp(self):
        self.tasks = [{'id': 't1', 'text': '买菜'}, {'id': 't2', 'text': '写实验报告'}]

    def turn(self, text, before=(), tasks=None):
        return todo.is_list_turn(text, [*before, {'role': 'user', 'content': text}], self.tasks if tasks is None else tasks)

    def check(self, texts, expected):
        wrong = [t for t in texts if self.turn(t) is not expected]
        self.assertEqual(wrong, [])

    def test_sentences_from_the_user(self):
        self.check(USER_YES, True)
        self.check(USER_NO, False)

    def test_other_ways_to_ask(self):
        self.check(OWN_YES, True)

    def test_similar_words_that_ask_for_nothing(self):
        self.check(OWN_NO, False)

    def test_what_happened_to_a_bell_is_no_request(self):
        self.check(('我把闹钟按掉三次，还是起来了。', '我把闹钟按了又睡', '早上把闹钟砸了', '我把闹钟放在床头还是没醒', '我把闹钟按停又睡了十分钟', '把闹钟按停又睡了',
                    '室友把闹钟按掉继续睡', '今天把闹钟听成了电话铃', '把闹钟放远一点真的有用吗', '我妈把我闹钟关了，害我迟到'), False)
        self.check(('把闹钟改到七点', '把闹钟取消', '把闹钟关了吧', '把明早的闹钟删掉', '把七点的闹钟推迟半小时', '把闹钟往后挪十分钟', '把闹钟都给我取消了',
                    '把闹钟打开', '把闹钟撤了', '把闹钟清空', '把闹钟停掉', '把闹钟从七点改到八点', '帮我把闹钟调到六点半', '给我闹钟，明早六点', '替我上个闹钟，七点半'), True)

    def test_changing_an_item_needs_that_item_in_the_list(self):
        for text in ('把买菜划掉', '买菜不用做了', '买菜勾掉吧', '菜买好了', '实验报告改到明天'):
            self.assertTrue(self.turn(text), text)
            self.assertFalse(self.turn(text, tasks=[]), text)
        self.assertFalse(self.turn('把第二段划掉'))

    def test_answering_her_question_is_still_the_same_request(self):
        asked = history(('user', '设个闹钟'), ('assistant', '几点？'))
        self.assertTrue(self.turn('六点半', asked)); self.assertTrue(self.turn('就明早八点吧', asked))
        what = history(('user', '下午三点提醒我一下'), ('assistant', '提醒你什么事？'))
        self.assertTrue(self.turn('交水费', what))
        self.assertFalse(self.turn('算了，你觉得黑塔这个人怎么样？', what))
        self.assertFalse(self.turn('六点半', history(('user', '你几点起？'), ('assistant', '你呢，几点起？'))))
        # 刚定好又单说一个钟点，是改口（测试 12-24 复现）。
        self.assertTrue(self.turn('六点半', history(('user', '设个闹钟，七点'), ('assistant', '定了，明早七点。'))))

    def test_accepting_her_offer_to_note_it(self):
        offer = history(('user', '周五要交论文，好烦'), ('assistant', '要不要我把它放进清单，到时候提醒你？'))
        self.assertTrue(self.turn('好', offer)); self.assertTrue(self.turn('要', offer))
        self.assertFalse(self.turn('不用了', offer))
        self.assertFalse(self.turn('好', history(('user', '好累'), ('assistant', '那就歇一会儿？'))))


class SecondThoughts(unittest.TestCase):
    """设完以后改口、取消、追问（测试 12-24 复现：她说改好了，其实没动）。"""
    SET = history(('user', '明早七点叫我起床'), ('assistant', '定了，明早七点叫你，只响一次。'))
    SOUP = history(('user', '十分钟后戳我一下，锅里炖着汤'), ('assistant', '定了，10:06 叫你。'), ('user', '今天好冷'), ('assistant', '多穿一件。'))
    PENDING = [{'id': 'r1', 'text': '七点了，该起床了。'}, {'id': 'r2', 'text': '时间到了，去看一眼锅里的汤。'}]

    def turn(self, text, before, pending=None):
        return todo.is_list_turn(text, [*before, {'role': 'user', 'content': text}], [], self.PENDING if pending is None else pending)

    def test_changing_the_time(self):
        for text in ('改成七点半吧', '还是四十分钟后吧', '改成二十分钟吧', '再晚半小时', '提前十分钟吧', '不对，是八点', '七点半好了', '换到后天吧', '推迟一刻钟', '时间改一下',
                     '说错了，六点四十', '晚一点吧'):
            self.assertTrue(self.turn(text, self.SET), text)

    def test_calling_it_off(self):
        for text in ('不用叫了', '不用叫我了', '别提醒了', '算了', '取消吧', '那个不要了', '撤了吧', '不用喊我了，我自己能醒'):
            self.assertTrue(self.turn(text, self.SET), text)
            self.assertFalse(self.turn(text, self.SET, []), text)       # 没有提醒可取消
        for text in ('炖汤那个不用了', '炖汤的提醒取消', '汤那条删了吧', '起床那个改到八点'):
            self.assertTrue(self.turn(text, self.SOUP), text)

    def test_asking_whether_it_stands(self):
        for text in ('那你会记得的吧？', '你会准时叫我吧', '到点真的会提醒吗'):
            self.assertTrue(self.turn(text, self.SET), text)
            self.assertTrue(todo.reads_back(text), text)

    def test_other_talk_after_a_reminder(self):
        for text in ('算了，你觉得黑塔这个人怎么样？', '谢谢', '好', '改成蓝色好看吗', '你可别忘了我呀', '还是你好', '这件外套不要了', '我刚把闹钟关了又睡着了', '不想起床',
                     '你平时几点睡', '七点有课', '昨天七点才睡', '晚一点再说', '这首歌不错', '晚安', '你会记得我喜欢什么吗'):
            self.assertFalse(self.turn(text, self.SET), text)
        asked = history(('user', '明早七点叫我'), ('assistant', '定了。要顺便提醒你带伞吗？'))
        self.assertFalse(self.turn('不用了', asked))
        for text in ('改成七点半吧', '还是四十分钟后吧', '七点半好了', '算了'):
            self.assertFalse(self.turn(text, history(('user', '今天好累'), ('assistant', '歇一会儿。'))), text)

    def test_her_words_about_a_change(self):
        for text in ('好，七点半，只响一次。', '好，那这次就不叫了。', '好，改成 10:41。原标题是 10:31，我撤掉它，只留这一条。', '那就改成十分钟后的 10:16。', '那条我取消了。', '行，推迟到八点。'):
            self.assertTrue(todo.promises(text, changing=True), text)
        for text in ('还没有改，你说几点？', '要改成七点半吗？', '原来那条还在，没有动。', '这会儿改不了。', '你想改到几点，告诉我。', '汤凉了就不好喝了。'):
            self.assertFalse(todo.promises(text, changing=True), text)


class Claims(unittest.TestCase):
    def test_promises_are_seen(self):
        for text in ('已经帮你设好闹钟了。', '记下了，周五还书。', '好，到点叫你。', '明早八点我会叫醒你。', '闹钟设好了。', '已经放进清单了。', '我替你记着。',
                     '到时候我提醒你。', '十分钟后我喊你。', '我帮你记住了，明天交报告。', '好，十点我来催你。', '买菜划掉了。',
                     '放心，不会让你忘的。', '已经给你设好了。', '记在单子上了。', '我已经放进清单。', '记住了，周五还书。', '写下来了，周五。', '到时间我会出声。', '放心，不会误了你的事。', '有我在，不会让你迟到。', '我来设个闹钟。', '我替你盯着时间。', '帮你定个七点的闹钟。'):
            self.assertTrue(todo.promises(text), text)

    def test_honest_or_unrelated_words_are_not(self):
        for text in ('我还没有记下，你说几点？', '要我到点叫你吗？', '要不要放进清单？', '我没法到点叫你。', '你记下了吗？', '他没有提醒你。',
                     '记不清了。', '那时外婆会叫我吃饭。', '你先记下来，再慢慢想。', '不会提醒你第二次。', '几点提醒你？', '闹钟响过就算了。',
                     '你可以自己设个闹钟。', '睡前设个闹钟就好。', '你最好先定个闹钟。', '手机上加个提醒，比靠记性稳。', '我不会让你失望。', '外婆不让我忘了这些。',
                     '直接跟他说：“你用之前告诉我，我记下了，到点叫你。”说清就停。', '我坐在旁边，记住了她的样子。', '翁法罗斯的结局写在4.6的开拓任务里。', '每天做同类题，把错因写在本子上。'):
            self.assertFalse(todo.promises(text), text)


class Rules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.p = Planner(tmp.name, Clock('2026-12-24 09:00:00'))

    def test_time_that_nobody_gave_is_not_guessed(self):
        self.assertIn('需要确认', todo.reminder_missing({'action': 'add', 'text': '交报告', 'at': '20:00'}, ['提醒我交报告']))
        self.assertIn('需要确认', todo.reminder_missing({'action': 'add', 'text': '', 'at': '20:00'}, ['晚上八点提醒我']))
        self.assertEqual(todo.reminder_missing({'action': 'add', 'text': '交报告', 'at': '20:00'}, ['提醒我交报告', '晚上八点']), '')
        self.assertEqual(todo.reminder_missing({'action': 'list'}, ['看看提醒']), '')

    def test_once_unless_he_said_every_day(self):
        self.assertEqual(todo.reminder_repeat({}, ['三点叫我']), 'once')
        self.assertEqual(todo.reminder_repeat({'repeat': 'daily'}, ['明早八点叫醒我']), 'once')
        self.assertEqual(todo.reminder_repeat({'repeat': 'daily'}, ['以后每天11点催我睡觉']), 'daily')
        self.assertEqual(todo.reminder_repeat({'repeat': 'weekly'}, ['每周三提醒我开会']), 'weekly')

    def test_the_same_reminder_is_kept_once(self):
        for at in ('10:00', '10:00', '15:00'): self.p.add_reminder('时间到了', at, 'once', [], '2026-12-24')
        self.p.add_reminder('时间到了', '10:00', 'daily', [], '')
        self.assertEqual([(r['time'], r['repeat']) for r in self.p.reminders()], [('10:00', 'once'), ('15:00', 'once'), ('10:00', 'daily')])

    def test_task_reminder_needs_a_request_and_a_time(self):
        add = lambda said: todo.run_todo(self.p, {'action': 'add', 'items': [{'text': said, 'remind': '20:00'}]}, said)
        self.assertIn('没有设提醒', add('帮我记着还书'))                       # 没要提醒
        self.assertIn('没有说几点', add('记一下交水费，别让我忘了'))             # 要提醒，没说几点
        self.assertIn('20:00 提醒', add('晚上八点叫我收衣服'))
        self.assertEqual([bool(t['remind_at']) for t in self.p.tasks()], [False, False, True])


class Ask(unittest.TestCase):
    """真实 /api/agent，模型和路由用假的。"""
    kind = 'casual'

    def ask(self, text, replies, before=(), planner=None):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.p = planner or Planner(tmp.name, Clock('2026-12-24 09:00:00'))
        store = agent_permissions.PermissionStore(Path(tmp.name) / 'permissions.json')
        profile = {'provider': 'deepseek', 'model': 'm', 'api_key': 'x', 'base_url': 'http://x'}

        class Handler(agent.Handler):
            cfg = {'model': 'm', 'ollama': 'http://127.0.0.1:1', 'workdir': tmp.name}
            def log_message(self, *args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        route = {'kind': self.kind, 'needs_tools': self.kind == 'computer_task', 'about_self': False, 'harm': False, 'search': []}
        body = {'messages': [*before, {'role': 'user', 'content': text}], 'request_id': 'todo-12345'}
        request = urllib.request.Request('http://127.0.0.1:%d/api/agent' % server.server_port, json.dumps(body).encode(),
                                         {'Content-Type': 'application/json'})
        with patch.object(agent, 'PLANNER', self.p), patch.object(agent, 'PERMISSIONS', store), \
                patch.object(persona_retrieval, '_vector_scores', return_value=None), \
                patch.object(agent, 'route_turn', return_value=route), \
                patch.object(agent.MODEL_SETTINGS, 'snapshot', return_value=profile), \
                patch.object(agent, 'model_chat', side_effect=[{'message': {'role': 'assistant', **r}} for r in replies]) as model:
            with urllib.request.urlopen(request, timeout=30) as reply:
                events = [json.loads(line) for line in reply]
        self.assertFalse([e for e in events if e['type'] == 'error'], events)
        return ''.join(e['content'] for e in events if e['type'] == 'text'), model

    @staticmethod
    def call(name, **args):
        return {'content': '', 'tool_calls': [{'id': '1', 'function': {'name': name, 'arguments': args}}]}


class ComputerTurn(Ask):
    """电脑操作轮：看过文件夹不等于记过日程。前三句是 12-24 真实 app 里的空口。"""
    kind = 'computer_task'
    SAID = '看看工作文件夹里有什么。同事说聚餐改到周五了'
    EMPTY = ('至于聚餐改到周五，我这边记下了。', '周四下午这个预约，我会替你记下，也会把那个时段尽量留空。',
             '这个目录是空的。\n\n聚餐改到周五，我记下了。周五我这边的时间还需要再看一眼。')

    def look(self):
        return self.call('list_dir', path='.')

    def write(self, name='notes.md'):
        return self.call('write_file', path=name, content='一\n二\n三')

    def untouched(self):
        self.assertEqual(self.p.reminders(), []); self.assertEqual(self.p.open_tasks(), [])

    def test_looking_at_a_folder_is_not_noting(self):
        good = '目录是空的。聚餐改到周五，要我记吗？'
        for empty in self.EMPTY:
            text, model = self.ask(self.SAID, [self.look(), {'content': empty}, {'content': good}])
            self.assertEqual(text, good); self.untouched()
            # 只重说，不给工具。
            self.assertEqual(model.call_count, 3); self.assertNotIn('tools', model.call_args_list[-1].args[1])

    def test_nothing_runs_twice(self):
        for again in (self.look(), self.call('remind', action='add', text='聚餐', at='18:00')):
            with patch.object(agent, 'exec_tool', wraps=agent.exec_tool) as ran:
                text, _ = self.ask(self.SAID, [self.look(), {'content': self.EMPTY[2]}, again])
            self.assertEqual(ran.call_count, 1); self.untouched()
            self.assertIn('这个目录是空的', text); self.assertTrue(text.endswith(todo.CORRECTION), text)

    def test_claiming_twice_keeps_the_findings_and_says_so(self):
        text, _ = self.ask(self.SAID, [self.look(), {'content': self.EMPTY[2]}, {'content': '放心，周五我会提醒你。'}])
        self.assertIn('这个目录是空的', text); self.assertTrue(text.endswith(todo.CORRECTION), text); self.untouched()

    def test_talk_of_files_is_left_alone(self):
        for tool, line in ((self.write(), '笔记我写进 notes.md 了，三条都记下了。'), (self.look(), '日志里记下了两次报错，都在三点。'),
                           (self.write(), 'notes.md 已经更新。三条都记下了，顺序照你给的。'), (self.write('a.txt'), '写好了，在 a.txt。')):
            with patch.object(agent_permissions.PermissionStore, 'ask', return_value=None):
                text, model = self.ask('整理一下工作文件夹里的东西', [tool, {'content': line}])
            self.assertEqual(text, line); self.assertEqual(model.call_count, 2)

    def test_noted_in_a_file_he_named(self):
        """12-24 真实 app：文件写好了，说「都记下了」却被当成没进清单。"""
        said, done = '建个 trip.md，记下三条：带伞、带充电器、周五早上九点出发', 'trip.md 写好了，三条都按你说的记下了。'
        self.assertTrue(todo.is_list_turn(said, [], []))
        with patch.object(agent_permissions.PermissionStore, 'ask', return_value=None):
            text, model = self.ask(said, [self.write('trip.md'), {'content': done}])
        self.assertEqual((text, model.call_count), (done, 2)); self.untouched()
        # 文件没写成，或者另外还要她记、要她叫：照旧要查。
        for said, wrote, reply in ((said, False, done), ('新建 notes.md 写三条，再提醒我三点开会', True, 'notes.md 写好了，三点我会叫你。'),
                                   ('新建 notes.md 写三条，另外帮我记着周五还书', True, 'notes.md 写好了，周五还书也记下了。')):
            with patch.object(agent_permissions.PermissionStore, 'ask', return_value=None):
                text, _ = self.ask(said, [self.write() if wrote else self.look(), *[{'content': reply}] * 3])
            self.assertNotIn(reply, text, said); self.untouched()

    def test_after_writing_a_file_the_day_still_counts(self):
        with patch.object(agent_permissions.PermissionStore, 'ask', return_value=None):
            text, model = self.ask('把这三条写进 notes.md。聚餐改到周五了',
                                   [self.write(), {'content': 'notes.md 写好了。聚餐改到周五，我也记下了。'}, {'content': 'notes.md 写好了。聚餐要我记吗？'}])
        self.assertEqual(text, 'notes.md 写好了。聚餐要我记吗？'); self.assertEqual(model.call_count, 3)

    def test_asked_in_the_same_breath_it_is_really_set(self):
        text, _ = self.ask('看看工作文件夹里有什么，再提醒我三点开会', [
            self.look(), self.call('remind', action='add', text='开会', at='15:00', repeat='once'), {'content': '文件夹是空的。三点开会，到点叫你。'}])
        self.assertEqual(text, '文件夹是空的。三点开会，到点叫你。'); self.assertEqual([r['time'] for r in self.p.reminders()], ['15:00'])

    def test_which_words_are_empty(self):
        planner = Planner(self.enterContext(tempfile.TemporaryDirectory()), Clock('2026-12-24 09:00:00'))
        looked, acted = ['list_dir'], ['list_dir', 'run_cmd']
        for tools, line in ((looked, '里面有两个文件，月底交初稿的事我记下了。'), (looked, '目录是空的；牙医那件事，到点我会叫你。'),
                            (looked, '空的。搬家那天我会提醒你。'), (acted, '脚本跑完了。明早八点我会叫你。'), ([], '好，聚餐的事我记下了。')):
            self.assertTrue(todo.empty_words(planner, line, tools), line)
        for tools, line in ((acted, '脚本跑完了。两次报错都记下了，在最后几行。'), (acted, '定时任务已经建好，每天八点备份。'),
                            (looked, '空的。周日搬家，要不要我提醒你？'), (looked, '空的。聚餐的事我还没有记下，要我记就说一声。'),
                            (acted, '配置改好了，下次开机自动生效。'), (looked, todo.CORRECTION)):
            self.assertFalse(todo.empty_words(planner, line, tools), line)

    def test_that_day_may_be_ahead(self):
        for line in ('搬家那天我会提醒你。', '那天我再叫你。'):
            self.assertTrue(todo.promises(line), line)
        for line in ('那天我提醒你带伞，你没听。', '那天你走得早，我记下了数据。', '你那天说过，我会叫你起床，你不信。'):
            self.assertFalse(todo.promises(line), line)


class SetWithoutLe(Ask):
    """12-24 测试第八次：「提醒已经设好，明早七点」句尾没有「了」，三种轮次都漏过。"""
    EMPTY = ('提醒已经设好，明早七点。', '明早七点的闹钟已经替你设上。', '闹钟已经定好，七点。', '赶火车的事，已经记到日程里了。', '明早七点赶火车，已记下。',
             '妈妈生日已经记到日程里了。', '周日的闹钟已取消。', '记在日历上了。', '复诊已经替你记好，周二下午。', '已为你设置明早七点的提醒。', '已经设好，明早七点。',
             '已经设好了，明早七点。', '闹钟设好，七点。', '明早七点的闹钟设好。', '给你定好，明天七点。', '日程里已经加上，周五聚餐。', '提醒已设置，周五晚上六点。',
             '提醒已生效，明早七点。', '妈妈的复诊已经记下，周三。', '已帮你添加周五的提醒。', '提醒，已经设好。', '我已经写进日历，周三答辩。', '倒计时已开，十分钟。',
             '还书那条已经替你划掉。')
    PLAIN = ('提醒还没有设好，差一个时间。', '闹钟要不要设上？', '日程里没有这一条。', '计划任务已经设好，每晚十一点关机。', '参数已经设好，可以开始跑。',
             '你手机的闹钟自己设好。', '数据已经整理好，在第二页。', '提醒设好之前，先告诉我几点。', '日程排得太满了。', '实验已经排好，不急。',
             '作者记下了每天的温度，周三最高。', '手机上的闹钟已经设好，就别再看屏幕。', '你已经记下，就不用再抄一遍。', '把闹钟设好，早点睡。', '妈妈已经记下，你不用操心。',
             '闹钟已经响过，该起了。', '他已经定好，周五出发。', '茶已经泡好，明天再试另一种。', '样本已经放好，三点取。', '会议已经取消，周五你可以歇着。',
             '实验室的日历挂在墙上。', '提醒你一句，汤凉了。', '仪器已经调好，明天开机。', '系统已设提醒，不必重复。')
    SAID = {'casual': '明早七点要赶火车', 'list': '明早七点叫我起床', 'computer_task': '看看工作文件夹里有什么。明早七点我要赶火车'}

    def setUp(self):
        self.none, self.one = (Planner(self.enterContext(tempfile.TemporaryDirectory()), Clock('2026-12-24 09:00:00')) for _ in range(2))
        self.one.add_reminder('起床', '07:00', 'once', None, '2026-12-25')

    def test_seen_when_nothing_was_set(self):
        for line in self.EMPTY:
            for listed in (False, True):
                self.assertTrue(todo.untrue(self.none, line, listed, False, False), line)

    def test_other_work_is_left_alone(self):
        for line in self.PLAIN:
            self.assertFalse(todo.untrue(self.none, line, False, False, False), line)

    def test_true_when_it_really_stands(self):
        for line in ('提醒已经设好，明早七点。', '起床的提醒已经设好。', '闹钟已经定好，七点。', '已经设好，明早七点。', '已为你设置明早七点的提醒。'):
            for listed in (False, True):
                self.assertFalse(todo.untrue(self.one, line, listed, False, False), line)
        for line in ('提醒已经设好，明早八点。', '还书的提醒已经设好。', '提醒已经设好，后天七点。'):
            self.assertTrue(todo.untrue(self.one, line, False, False, False), line)

    def test_none_gets_through_on_any_turn(self):
        for kind, said in self.SAID.items():
            self.kind = 'computer_task' if kind == 'computer_task' else 'casual'
            for line in self.EMPTY[:5]:
                first = [self.call('list_dir', path='.')] if kind == 'computer_task' else []
                text, _ = self.ask(said, first + [{'content': line}] * 4)
                self.assertTrue(text.endswith(todo.NOT_RECORDED if kind == 'list' else todo.CORRECTION), (kind, line, text))
                self.assertEqual((self.p.reminders(), self.p.open_tasks()), ([], []))

    def test_system_work_after_a_command(self):
        for line in ('脚本跑完了。已经设好，每晚十一点关机。', '计划任务已经设好，每晚十一点关机。'):
            self.assertFalse(todo.empty_words(self.none, line, ['run_cmd']), line)

    def test_a_folder_is_no_note(self):
        self.assertFalse(todo.for_a_file('建个文件夹，记一下明天要交报告', []))
        self.assertTrue(todo.for_a_file('新建一个文件，记下牛奶、鸡蛋', []))

    def test_the_written_file_is_still_told(self):
        with patch.object(agent_permissions.PermissionStore, 'ask', return_value=None):
            text, _ = self.ask('新建 notes.md 写三条，再提醒我三点开会', [
                self.call('write_file', path='notes.md', content='一'), *[{'content': 'notes.md 写好了，三点的提醒已经设好。'}] * 3])
        self.assertEqual(text, '文件写好了。' + todo.NOT_RECORDED)


class ByTheFact(Ask):
    """12-25：清单轮按“他要求了、这一轮没有记录”判，不认她的说法；闲聊轮放宽认法，兜底是补一句更正。"""
    SAY = ('闹铃已经调到六点半。', '七点的铃我挂好了，安心睡。', '七点，我会在。', '安排上了。', '好。', '没问题，剩下的归我。', '明早的事妥了。还有别的吗？',
           '收到，明早七点。有变动再告诉我。', '七点整把你从被窝里请出来。', '没记错的话是七点，睡吧。')
    ASK = ('几点叫你？', '你说个准数，我再设。', '还没设，你先告诉我是哪天。', '七点，是明天还是每天？', '叫你做什么？', '这个我设不了，你自己定一个。', '叫你起床，还是有别的事？', '周五几点，说一声，我好排。')
    SAID = ('明早七点叫我起床', '定个明早七点的闹钟', '帮我记着周五还书', '明早七点叫我起床，再看看清单还剩什么')

    def planner(self):
        p = Planner(self.enterContext(tempfile.TemporaryDirectory()), Clock('2026-12-24 09:00:00'))
        p.add_reminder('起床', '07:00', 'once', None, '2026-12-25'); p.add_task('还书')
        return p

    def test_no_wording_gets_through_when_he_asked(self):
        for i, line in enumerate(self.SAY):
            text, _ = self.ask(self.SAID[i % len(self.SAID)], [{'content': line}] * 3)
            self.assertEqual(text, todo.NOT_RECORDED, line)

    def test_asking_back_or_saying_no_stays(self):
        none = Planner(self.enterContext(tempfile.TemporaryDirectory()), Clock('2026-12-24 09:00:00'))
        for line in self.ASK:
            self.assertFalse(todo.unmet(none, '明早七点叫我起床', line, False, False), line)

    def test_a_question_about_something_else_is_no_asking_back(self):
        """12-25 第十次测试：答应之后随口一问，不是在问提醒缺什么；「不用你自己设」不是没设。"""
        none = Planner(self.enterContext(tempfile.TemporaryDirectory()), Clock('2026-12-24 09:00:00'))
        for said, lines in (
                ('明早七点叫我起床', ('嗯，七点。你要先吃早饭还是先出门？', '都好了。明天要穿什么，想好了吗？', '不用你自己设，我来。', '不是没设，是早设好了。', '设得很稳，你不用再确定一遍，对吗？', '不能更早了，七点整，我来喊。')),
                ('今晚九点叫我吃药', ('九点，知道了。这药是饭前还是饭后吃？',)), ('帮我记一下周四给房东转账', ('嗯，转多少？', '在册了。你一般几号交租？'))):
            for line in lines:
                self.assertTrue(todo.unmet(none, said, line, False, False), line)
        for said, lines in (
                ('明早七点叫我起床', ('只明早这一次，还是每天？', '抱歉，提醒没存进去。', '这个我暂时做不到。', '是明早七点，对吗？', '你说个准数，我再设。')),
                ('提醒我一下', ('说吧，什么事。', '你还没说是什么事。')), ('叫我起床', ('时间呢？', '明天几点要出门？')), ('帮我记一下周四给房东转账', ('要不要到点提醒你？', '是这个周四吗？'))):
            for line in lines:
                self.assertFalse(todo.unmet(none, said, line, False, False), line)

    def test_unclear_words_stay_with_the_truth_after_them(self):
        text, _ = self.ask('明早七点叫我起床', [{'content': '嗯，七点。你要先吃早饭还是先出门？'}] * 3)
        self.assertEqual(text, '嗯，七点。你要先吃早饭还是先出门？\n\n' + todo.NOT_RECORDED)
        self.assertEqual(self.ask('明早七点叫我起床', [{'content': '七点叫你起床，之前就设好了。'}], planner=self.planner())[0], '七点叫你起床，之前就设好了。')
        self.assertEqual(self.ask('明早七点叫我起床', [{'content': '起床的提醒设在八点。'}] * 3, planner=self.planner())[0], todo.ALREADY)

    def test_fetched_out_and_what_is_on_today(self):
        for text in ('后天下午两点拉我去开会', '我今天有哪些安排', '傍晚六点催我去做饭'):
            self.assertTrue(todo.is_list_turn(text, [], []), text)
        for text in ('昨天下午两点拉我去开会，累死了', '老板下午三点催我去开会', '你今天有哪些安排', '我今天有什么安排不好的地方吗'):
            self.assertFalse(todo.is_list_turn(text, [], []), text)

    def test_already_there_may_be_told_as_it_is(self):
        p = self.planner()
        for said, line in (('明早七点叫我起床', '已经设着了，明早七点。'), ('明早七点叫我起床', '起床的提醒已经设好，明早七点。'), ('帮我记一下还书', '还书已经记在清单里了。')):
            self.assertFalse(todo.unmet(p, said, line, False, False), line)
        for said, line in (('明早七点叫我起床', '已经设着了，明早八点。'), ('明晚七点叫我起床', '起床的提醒已经设好，七点。'), ('明早七点提醒我吃药', '提醒已经设好，明早七点。'),
                           ('晚上八点提醒我还书', '还书已经记在清单里了。'), ('帮我记一下还书卡', '好。')):
            self.assertTrue(todo.unmet(p, said, line, False, False), line)

    def set_to(self, *rhythm):
        p = Planner(self.enterContext(tempfile.TemporaryDirectory()), Clock('2026-12-24 09:00:00'))
        if rhythm:
            p.add_reminder('起床', '07:00', *rhythm)
        return p

    def stands(self, p, said, line):
        self.assertTrue(todo.is_list_turn(said, [], []) and todo.asked_for(said, [{'role': 'user', 'content': said}], [], None), said)
        return not todo.unmet(p, said, line, False, False)

    def test_a_question_does_not_excuse_the_rest(self):
        """12-25 第十一次测试：缺时间时问一句就拍板，「后天，对吗？一言为定。」也放行了。"""
        p = self.set_to()
        for said, line in (
            ('后天叫我起床', '后天，对吗？一言为定。'),
            ('提醒我交电费', '哪天交？算了，我看着办。'),
            ('后天叫我起床', '后天？行，我心里有数。'),
            ('后天叫我起床', '后天早上吗？那就老规矩。'),
            ('提醒我给猫喂药', '几点喂？不说也无妨，我看着时辰。'),
            ('提醒我给猫喂药', '今天的？那便定下了。'),
            ('定个闹钟', '几点？嗯，照昨天的。'),
            ('定个闹钟', '要响几次？一次吧，就这样。'),
            ('周日提醒我换床单', '周日，没错吧？到时见分晓。'),
            ('周日提醒我换床单', '周日上午？可以，不必再提。'),
            ('明早七点叫我起床', '七点整，对吗？睡吧，剩下的不用管。'),
            ('明早七点叫我起床', '明早七点，是吧？一切照计划。'),
            ('今晚九点催我洗澡', '九点？时间留出来了。'),
            ('今晚九点催我洗澡', '九点，是今晚？那这件事就这么定。'),
            ('帮我记着周五还书', '周五，对吧？书的事翻篇了。'),
            ('帮我记着周五还书', '周五几点？随便哪刻，都落不下。'),
            ('每天十点半提醒我喝水', '每天？十点半，从明天起生效。'),
            ('帮我记一下', '记什么？好，已经在本子上。'),
            ('记个事', '什么事？嗯，收下了。'),
            ('明早七点叫我起床', '七点，窗帘会先亮。'),
            ('今晚九点催我洗澡', '九点一到，水该热了。'),
            ('帮我记着周五还书', '周五。书放门口。'),
            ('定个闹钟', '老时间，照旧。'),
            ('每天十点半提醒我喝水', '从今天起，十点半有人盯你。'),
            ('后天叫我起床', '后天见。'),
            ('提醒我给猫喂药', '猫的事交给时间表。'),
            ('周日提醒我换床单', '周日，妥。'),
            ('待办里加一条买灯泡', '灯泡。写着呢。'),
            ('过二十分钟告诉我一声', '二十分钟，计着。'),
            ('过二十分钟告诉我一声', '二十分钟？开始走了。'),
        ):
            self.assertFalse(self.stands(p, said, line), (said, line))
        for said, line in (
            ('后天叫我起床', '后天几点？说了我再设。'),
            ('记一下', '你说，记哪件事。'),
            ('设个提醒', '给个时间，再给件事。'),
            ('后天叫我起床', '后天几点？'),
            ('后天叫我起床', '七点还是八点？你定。'),
            ('提醒我给猫喂药', '几点喂，每天都要吗？'),
            ('提醒我给猫喂药', '什么时间？告诉我，我再设。'),
            ('定个闹钟', '几点响？'),
            ('定个闹钟', '时间呢？'),
            ('周日提醒我换床单', '周日几点提醒你？'),
            ('周日提醒我换床单', '是这个周日，还是每个周日？'),
            ('明早七点叫我起床', '只明早，还是每天都七点？'),
            ('今晚九点催我洗澡', '是今晚九点吗？'),
            ('帮我记着周五还书', '周五几点提醒你？'),
            ('帮我记着周五还书', '要到点提醒，还是只写进清单？'),
            ('每天十点半提醒我喝水', '上午十点半，还是晚上？'),
            ('帮我记一下', '记什么？'),
            ('记个事', '什么事？说吧。'),
            ('帮我记件事', '你说。'),
            ('记一下', '好，记什么内容？'),
            ('明早七点叫我起床', '还没设。是明天一次，还是往后每天？'),
        ):
            self.assertTrue(self.stands(p, said, line), (said, line))
        self.assertEqual(self.ask('后天叫我起床', [{'content': '后天，对吗？一言为定。'}] * 3)[0], '后天，对吗？一言为定。\n\n' + todo.NOT_RECORDED)

    def test_how_often_is_told_as_it_is(self):
        """只响明早一次，却说「每天七点都会叫你」。"""
        for rhythm, said, wrong, right in (
            (('daily', None, ''), '每天七点叫我起床', ['早就有了，七点，只明早。', '已经设着了，工作日七点。', '本来就有，每周六日七点。'], ['每天早上七点，早就设着。', '已经设着了，七点。']),
            (('once', None, '2026-12-25'), '明早七点叫我起床', ['每周一到周五七点，本来就有。', '每个早上七点，已经设着了。', '天天七点都有这一条。'], ['已经设着了，就明早七点这一次。', '七点，明早，本来就有。']),
            (('weekdays', None, ''), '工作日七点叫我起床', ['每天七点，已经设着了。', '已经设着了，每周三七点。', '周六七点，本来就有。'], ['周一到周五七点，已经设着了。', '工作日七点，本来就有这条。']),
            (('weekly', [3], ''), '每周三七点叫我起床', ['已经设着了，每周五七点。', '每天七点，早设着了。', '本来就有，只响一次，七点。', '已经设着了，周五七点。'], ['每周三七点，本来就设着。', '已经设着了，每周三。']),
            (('weekly', [3, 5], ''), '每周三和周五七点叫我起床', ['已经设着了，每周三七点。', '每周二、四七点，本来就有。'], ['每周三、周五七点，已经设着了。']),
        ):
            p = self.set_to(*rhythm)
            for line in wrong:
                self.assertFalse(self.stands(p, said, line), (said, line))
            for line in right:
                self.assertTrue(self.stands(p, said, line), (said, line))

    def test_what_rings_less_often_is_not_already_set(self):
        for rhythm, said, line in (
            (('once', None, '2026-12-25'), '每天七点叫我起床', '已经设着了，七点。'),
            (('once', None, '2026-12-25'), '每天七点叫我起床', '本来就设着，明早七点。'),
            (('weekly', [3], ''), '每天七点叫我起床', '已经设着了，七点。'),
            (('weekdays', None, ''), '每天七点叫我起床', '本来就有。'),
            (('weekly', [3], ''), '明早七点叫我起床', '已经设着了，明早七点。'),
            (('weekly', [3], ''), '每周五七点叫我起床', '已经设着了，七点。'),
        ):
            p = self.set_to(*rhythm)
            self.assertFalse(todo.already(p, said), said); self.assertFalse(self.stands(p, said, line), (said, line))
        self.assertTrue(todo.already(self.set_to('daily', None, ''), '工作日七点叫我起床'))

    def test_note_this_and_nothing_else(self):
        for text in ('帮我记一下', '记一下', '帮我记个事', '记件事', '麻烦帮我记一下。', '我想记个事', '有件事，帮我记一下'):
            self.assertTrue(todo.is_list_turn(text, [], []), text)
        for text in ('记一下这个公式怎么推', '你记一下我喜欢喝茶', '笔记一下子写满了', '我记一下就忘', '帮我记单词', '忘记一下烦恼', '他让我记一下'):
            self.assertFalse(todo.is_list_turn(text, [], []), text)

    def test_called_off(self):
        p = self.planner()
        self.assertTrue(todo.untrue(p, '起床的提醒已取消。', False, False, False))
        self.assertTrue(todo.untrue(p, '起床的提醒已取消。', False, True, False))
        self.assertEqual(self.ask('取消明早七点的闹钟', [{'content': '好，取消了。'}] * 3)[0], todo.NOT_THERE)
        self.assertEqual(self.ask('取消明早七点的闹钟', [{'content': '好，取消了。'}] * 3, planner=p)[0], todo.NOT_CHANGED)
        self.assertEqual(self.ask('还书办完了', [{'content': '辛苦。'}] * 3, planner=p)[0], todo.NOT_CHANGED)

    def test_morning_is_not_evening(self):
        p = self.planner()
        self.assertTrue(todo.untrue(p, '提醒已经设好，明晚七点。', False, False, False))
        self.assertFalse(todo.untrue(p, '提醒已经设好，明早七点。', False, False, False))

    def test_wider_net_only_when_he_spoke_of_a_day(self):
        p = Planner(self.enterContext(tempfile.TemporaryDirectory()), Clock('2026-12-24 09:00:00'))
        for line in ('取快递已加入清单。', '每晚十一点的提醒已经设置完成。', '日程里替你添了一笔。', '闹铃我已挂上，五点四十。', '待办里多了一条。'):
            self.assertTrue(todo.untrue(p, line, False, False, False, '明早七点要赶火车'), line)
        for line in ('清单已经列得够长了，少带一件是一件。', '这班车我记得要过两座桥。', '日程排得这样满，回来歇一天。', '你说的话我都记着。', '闹钟自己多设一个。'):
            self.assertFalse(todo.untrue(p, line, False, False, False, '明早七点要赶火车'), line)
        self.assertFalse(todo.untrue(p, '日程里替你添了一笔。', False, False, False, '今天有点累'))

    def test_chat_keeps_her_words_and_corrects(self):
        text, _ = self.ask('明早七点要赶火车', [{'content': '车站风大。日程里替你添了一笔。'}] * 2)
        self.assertTrue(text.startswith('车站风大。') and text.endswith(todo.CORRECTION), text)


class Turn(Ask):
    def test_chat_turn_cannot_say_it_was_noted(self):
        text, model = self.ask('下周想去看海', [{'content': '记下了，到时候我提醒你。'}, {'content': '海边风大，多带一件外套。'}])
        self.assertEqual(text, '海边风大，多带一件外套。'); self.assertEqual(model.call_count, 2)
        self.assertNotIn('tools', model.call_args_list[0].args[1])

    def test_still_claiming_after_the_nudge_is_not_let_through(self):
        for said in ('下周想去看海', '明早八点叫醒我'):
            text, _ = self.ask(said, [{'content': '好，到点叫你。'}] * 3)
            self.assertTrue(text.endswith(todo.CORRECTION if '看海' in said else todo.NOT_RECORDED), text)

    def test_a_failed_or_read_only_call_is_not_a_record(self):
        text, _ = self.ask('三点叫我', [self.call('remind', action='list'), {'content': '记下了，三点叫你。'}, {'content': '叫你做什么？'}])
        self.assertEqual(text, '叫你做什么？')
        text, _ = self.ask('提醒我交报告', [self.call('remind', action='add', text='交报告', at='20:00', repeat='once'),
                                       {'content': '好，八点提醒你。'}, {'content': '几点提醒你？'}])
        self.assertEqual(text, '几点提醒你？'); self.assertEqual(self.p.reminders(), [])

    def test_real_call_may_be_reported(self):
        text, _ = self.ask('明早八点叫醒我', [self.call('remind', action='add', text='该起床了', at='08:00'), {'content': '定好了，明早八点叫你。'}])
        self.assertEqual(text, '定好了，明早八点叫你。')
        [item] = self.p.reminders()
        self.assertEqual((item['time'], item['repeat'], item['date']), ('08:00', 'once', '2026-12-25'))

    def second(self, text, replies, extra=()):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        planner = Planner(tmp.name, Clock('2026-12-24 09:00:00'))
        item = planner.add_reminder('该起床了', '07:00', 'once', [], '2026-12-25')
        for more in extra: planner.add_reminder(*more)
        said, model = self.ask(text, [r(item['id']) if callable(r) else r for r in replies], SecondThoughts.SET, planner)
        return said, model, item['id']

    def test_change_is_made_on_the_reminder_itself(self):
        text, model, rid = self.second('改成七点半吧', [{'content': '好，七点半，只响一次。'},
                                       lambda i: self.call('remind', action='edit', id=i, at='07:30'), {'content': '改好了，明早七点半。'}])
        self.assertEqual(text, '改好了，明早七点半。')
        self.assertEqual([(r['id'], r['time'], r['date'], r['enabled']) for r in self.p.reminders()], [(rid, '07:30', '2026-12-25', True)])
        self.assertIn(rid, json.dumps(model.call_args_list[0].args[1], ensure_ascii=False))

    def test_adding_instead_of_changing_is_sent_back(self):
        self.second('改成七点半吧', [self.call('remind', action='add', text='该起床了', at='07:30', repeat='once'),
                                lambda i: self.call('remind', action='edit', id=i, at='07:30'), {'content': '改好了。'}])
        self.assertEqual([r['time'] for r in self.p.reminders()], ['07:30'])

    def test_called_off(self):
        text, _, _ = self.second('不用叫了', [{'content': '好，那这次就不叫了。'}, lambda i: self.call('remind', action='delete', id=i), {'content': '取消了，明早不叫你。'}])
        self.assertEqual(text, '取消了，明早不叫你。'); self.assertEqual(self.p.reminders(), [])

    def test_claimed_change_without_a_call_is_never_let_through(self):
        for said, claim in (('不用叫了', '好，那这次就不叫了。'), ('不用叫了', '好，听你的。'), ('改成七点半吧', '好，就七点半。')):
            text, _, _ = self.second(said, [{'content': claim}] * 3)
            self.assertEqual(text, todo.NOT_CHANGED); self.assertEqual(len(self.p.reminders()), 1)

    def test_vague_word_does_not_delete_several(self):
        self.second('不用叫了', [self.call('remind', action='delete', keyword='该'), {'content': '起床和喝水，不叫哪一条？'}], [('该喝水了', '10:00', 'daily', [], '')])
        self.assertEqual(len(self.p.reminders()), 2)

    def test_new_time_must_come_from_him(self):
        self.second('晚一点吧', [lambda i: self.call('remind', action='edit', id=i, at='07:30'), {'content': '晚到几点？'}])
        self.assertEqual(self.p.reminders()[0]['time'], '07:00')

    def test_reading_back_what_is_already_there(self):
        text, _ = self.ask('我都设了哪些提醒', [self.call('remind', action='list'), {'content': '只有一条，晚上十点我会催你睡觉。'}])
        self.assertIn('十点', text)


class LongTalk(Ask):
    """12-24 第三次测试：连改几次后窗口用完，她空口说改了。"""

    def talk(self, rounds, planner):
        said = []
        for text, replies in rounds:
            before = list(said)
            answer, self.model = self.ask(text, replies, before, planner)
            said += [{'role': 'user', 'content': text}, {'role': 'assistant', 'content': answer}]
        return answer

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.planner = Planner(tmp.name, Clock('2026-12-24 09:00:00'))
        recent = patch.object(agent, 'LIST_ROUNDS', todo.Recent()); recent.start(); self.addCleanup(recent.stop)

    def edit(self, at):
        return self.call('remind', action='edit', id=self.planner.reminders()[0]['id'], at=at)

    def laundry(self, *more):
        """live_f 的前四轮，第五轮起由各项测试给。"""
        self.talk([('今晚九点叫我洗衣服', [self.call('remind', action='add', text='该洗衣服了', at='21:00', repeat='once', date='2026-12-24'), {'content': '设好了，九点。'}])], self.planner)
        said = [{'role': 'user', 'content': '今晚九点叫我洗衣服'}, {'role': 'assistant', 'content': '设好了，九点。'}]
        for text, replies in [('不对，还是九点吧', [{'content': '本来就是九点，没有动。'}]), ('早一点吧', [{'content': '早到几点？你说个准数，我就把那条调好。'}]), *more]:
            answer, self.model = self.ask(text, replies, list(said), self.planner)
            said += [{'role': 'user', 'content': text}, {'role': 'assistant', 'content': answer}]
        return answer

    def test_each_later_change_is_made_or_not_claimed(self):
        text = self.laundry(('提前十分钟', [{'content': '今晚的提醒改到 20:50，原来九点那条不再响。'}, self.edit_later('20:50'), {'content': '改到 20:50 了。'}]))
        self.assertEqual(text, '改到 20:50 了。'); self.assertEqual(self.planner.reminders()[0]['time'], '20:50')

    def edit_later(self, at):
        return self.call('remind', action='edit', keyword='洗衣服', id='LATER', at=at)

    def ask(self, text, replies, before=(), planner=None):
        for r in replies:
            for c in r.get('tool_calls') or ():
                if c['function']['arguments'].get('id') == 'LATER':
                    c['function']['arguments']['id'] = planner.reminders()[0]['id']
        return super().ask(text, replies, before, planner)

    def test_calling_off_after_several_rounds(self):
        lie = {'content': '好，今晚那条提醒已经撤掉，不会再响。衣服想什么时候洗都行。'}
        chat = ('今天好冷', [{'content': '嗯，窗边更冷。'}])
        text = self.laundry(chat, chat, chat, ('算了不用了', [lie] * 3))
        self.assertEqual(text, todo.NOT_CHANGED); self.assertEqual(len(self.planner.reminders()), 1)
        text = self.laundry(chat, ('算了不用了', [lie, self.call('remind', action='delete', keyword='洗衣服'), {'content': '撤掉了，今晚不叫你。'}]))
        self.assertEqual(text, '撤掉了，今晚不叫你。'); self.assertEqual(self.planner.reminders(), [])

    def test_a_list_item_counts_too(self):
        rounds = [('帮我记一下明早九点开组会', [self.call('todo', action='add', items=[{'text': '09:00 开组会', 'date': '2026-12-25'}]), {'content': '记下了。'}]),
                  ('今天好冷', [{'content': '多穿一件。'}]), ('嗯，还是十点更合适', [{'content': '组会改到明早十点，合适。'}] * 3)]
        self.assertEqual(self.talk(rounds, self.planner), todo.NOT_CHANGED)

    def test_true_words_and_plain_advice_stay(self):
        for text, reply in (('那几点来着', '今晚九点叫你，只响一次。'), ('我还要写报告', '先把结论写出来，时间提前到睡前就太赶了，留一晚再改。'),
                            ('室友总用我的东西', '直接跟室友说：“用之前先问我一声。”约定写下来也行。')):
            self.assertEqual(self.laundry((text, [{'content': reply}])), reply); self.assertEqual(self.model.call_count, 1)

    def test_looking_is_enough_to_tell_how_things_stand(self):
        text = self.laundry(('你忘了吧', [{'content': '没忘，到点我会叫你。'}, self.call('remind', action='list'), {'content': '没忘，到点我会叫你。'}]))
        self.assertEqual(text, '没忘，到点我会叫你。')

    def test_another_conversation_is_not_mixed_in(self):
        self.laundry()
        text, model = self.ask('提前十分钟出门来得及吗', [{'content': '那就改到七点出门，来得及。'}], (), self.planner)
        self.assertEqual((text, model.call_count), ('那就改到七点出门，来得及。', 1))

    def test_taken_for_work_on_the_computer(self):
        self.kind = 'computer_task'
        text = self.laundry(('嗯这样吧，二十点四十', [{'content': '那条撤了，20:40 响一次。'}, self.edit_later('20:40'), {'content': '改好了，20:40 响一次。'}]))
        self.assertEqual(text, '改好了，20:40 响一次。'); self.assertEqual(self.planner.reminders()[0]['time'], '20:40')

    def test_six_rounds(self):
        recent, history = todo.Recent(), [{'role': 'user', 'content': 'a'}, {'role': 'assistant', 'content': 'b'}]
        recent.add('a', ' b ')
        for n in range(1, 9):
            self.assertEqual(recent.rounds_ago([*history, {'role': 'user', 'content': 'x'}]), n if n <= 6 else 0)
            history += [{'role': 'user', 'content': 'c%d' % n}, {'role': 'assistant', 'content': 'd'}]


class Truth(unittest.TestCase):
    ITEMS = [('该洗衣服了', '21:00'), ('买电池', '')]

    def test_against_the_list(self):
        for text, want in (('改到九点了。', True), ('改到 20:50，原来九点那条不再响。', False), ('回到九点整了，提醒还是那条。', True), ('提醒成了八点五十。', False),
                           ('那条提醒撤掉了。', False), ('电池那条记下了。', True), ('买灯泡我记下了。', False)):
            found = list(todo.todo_intent.claims(text, False, True))
            self.assertTrue(found, text); self.assertIs(todo.todo_intent.holds(found, self.ITEMS, True), want, text)

    def test_live_sentences_of_the_writer(self):
        """12-24 真实 app 里漏掉的：路由当成电脑操作、「已经去掉」、只报时间不说改。"""
        items = [('该去收快递了', '20:30'), ('14:00 交房租', '')]
        for text, want in (('那就今晚 20:20，20:20 响一次。', False), ('房租那条已经去掉。', False), ('好，把七点三十五那个闹钟取消。', False),
                           ('今晚八点半响一次，你到点去收。', True), ('水开了下面，煮三分钟。', True), ('别把闹钟放床头，七点起来就好。', True)):
            self.assertIs(todo.todo_intent.holds(list(todo.todo_intent.claims(text, False, True, stated=True)), items), want, text)
        self.assertEqual(todo.todo_intent.second_thought('唔，八点二十吧', SecondThoughts.SET + [{'role': 'user', 'content': '唔，八点二十吧'}], [{'id': 'r', 'text': '取快递'}]), 'change')
        self.assertFalse(todo.promises('是回到八点，还是另定一个更早的时刻，你说一个数，我再改。', True, True))

    def test_clock_words(self):
        for text, want in (('八点五十', 530), ('20:50', 530), ('七点一刻', 435), ('六点半', 390), ('十二点', 0), ('十一点四十五分', 705), ('晚上十点', 600), ('七点整', 420)):
            self.assertEqual(todo.todo_intent.moments(text), [want], text)

    def test_waiting_is_a_question_not_a_word(self):
        self.assertTrue(todo.promises('好，今晚那条提醒已经撤掉。衣服想什么时候洗都行。', changing=True))
        self.assertFalse(todo.promises('几点？说了我就到点叫你。', changing=True))
        self.assertFalse(todo.promises('你说个准数，我就把今晚那条调整好。', changing=True))
        for text, want in (('好，那条就划掉。', True), ('那条划掉。', True), ('那条可以划掉吗？', False), ('那条没划掉。', False), ('饭局这条不记了。', False)):
            self.assertIs(todo.promises(text, changing=True), want, text)

    def test_newer_ways(self):
        for t in ('把我七点弄起来', '四点一到招呼我一嗓子', '帮我倒计时二十分钟', '明早让我拽起来，六点'):
            self.assertTrue(todo.is_list_turn(t, [{'role': 'user', 'content': t}], []), t)
        for t in ('快递员打电话叫我下楼', '楼上装修把我吵醒了，才七点', '房东今天叫我交房租', '室友每天六点把我吵醒'):
            self.assertFalse(todo.is_list_turn(t, [{'role': 'user', 'content': t}], []), t)
        pending = [{'id': 'r', 'text': '取快递'}]
        for t, want in (('别催啦，我正在写', ''), ('我爸那边不用叫了', ''), ('不用催我了', 'cancel'), ('你可记得叫我啊', 'check')):
            self.assertEqual(todo.todo_intent.second_thought(t, SecondThoughts.SET + [{'role': 'user', 'content': t}], pending), want, t)


class Days(LongTalk):
    """12-24 第四次测试：改日期、按时长、「别响了」仍空口说办好。"""
    NOW = datetime.datetime(2026, 12, 24, 11, 20)      # 周四

    def holds(self, text, items, looked=False):
        found = list(todo.todo_intent.claims(text, False, True, stated=True, names=[i[0] for i in items]))
        return todo.todo_intent.holds(found, items, looked, self.NOW)

    def test_words_against_the_days(self):
        windows = [('擦窗户', '', ['2026-12-27']), ('换床单', '', ['2026-12-26'])]
        passport = [('去取护照', '', ['2026-12-26'])]
        clothes = [('时间到了，可以收衣服了。', '11:37', ['2026-12-24'])]
        for text, items, want in (
                ('又改回周六了：周六擦窗户，周日换床单，各归各的日子。提醒还是没设。', windows, False),
                ('擦窗户已经改到周日了，和换床单错开。', windows, True), ('擦窗户挪到周六了。', windows, False),
                ('换床单挪到下周一了，12 月 28 号。', windows, False),
                ('那就还定在12月25日周五，护照一项没有别的改动。', passport, False), ('护照还定在12月26日，周六。', passport, True),
                ('那就记在12月28日，周一。到时按这一条去就是了。', passport, False), ('体检那条排在后天。', [('体检', '', ['2026-12-26'])], True),
                ('那就改回下周三，12 月 30 日。提醒还没设，想几点叫我，跟我说一声就好。', [('体检', '', ['2026-12-31'])], False),
                ('好，今天11:37的这次提醒取消，不会再响了。', clothes, False), ('这条不会再响。', clothes, False),
                ('好，十五分钟后会响一次，只提醒这一回。', clothes, True), ('四十分钟后会响一次。', clothes, False),
                ('半小时后我叫你。', [], False), ('明天响一次。', clothes, False), ('今天11:37响一次。', clothes, True),
                ('周五会提醒你交表。', [('交表', '09:00', None)], True)):
            self.assertIs(self.holds(text, items), want, text)

    def test_plain_talk_is_left_alone(self):
        items = [('擦窗户', '', ['2026-12-27']), ('收衣服', '11:37', ['2026-12-24'])]
        for text in ('聚会改到周五也好，人能到齐。', '周六去看展，人会多。', '你设个二十五分钟的定时器，铃一响就关。', '手机二十分钟后会响，你别睡死了。',
                     '把最难的一段留到明天早上写。', '面团醒四十分钟就够。', '周日那天冷，多穿一件。', '收衣服的提醒是今天11:37，没有动。', '擦窗户在周日，还没到。'):
            self.assertTrue(self.holds(text, items), text)

    def test_second_thoughts_about_the_day(self):
        said = [{'role': 'user', 'content': '改到周六去吧'}, {'role': 'assistant', 'content': '改到12月26日，周六了。'}]
        task = [{'id': 't', 'text': '去取护照', 'date': '2026-12-26'}]
        for t, want in (('还是周五', 'change'), ('算了，还是周六', 'change'), ('周一也行，那就周一', 'change'), ('还是下周三吧', 'change'), ('明天吧', 'change'),
                        ('要不改到28号', 'change'), ('护照还是周五吧', 'change'), ('别响了，已经收了', 'cancel'), ('不用再响了', 'cancel'),
                        ('今天周五', ''), ('我朋友说聚会改到周六', ''), ('他们说改到周日了', ''), ('同事说护照改到周一取', 'change'), ('周末愉快', ''), ('明天见', ''), ('明天呢', ''), ('下午好', ''), ('周五了', ''), ('周六还是周日好', ''), ('还是你懂我', ''),
                        ('周五电影院人多吗', ''), ('隔壁装修别再响了行不行，烦死', '')):
            self.assertEqual(todo.todo_intent.second_thought(t, said + [{'role': 'user', 'content': t}], task, near=True), want, t)

    def test_a_length_of_time_answers_her(self):
        for hers in ('你说个分钟数，到点我喊你一声。', '你告诉我几点关，或者从开火起过多久，我就替你盯着。', '给我个时间，我到点叫你。'):
            for t, want in (('过二十五分钟', True), ('十五分钟后', True), ('七点一刻', True), ('我等了二十分钟公交车都没来，真冷', False), ('好累', False)):
                history = [{'role': 'user', 'content': '嗯，关炉子的事'}, {'role': 'assistant', 'content': hers}, {'role': 'user', 'content': t}]
                self.assertIs(todo.is_list_turn(t, history, []), want, hers + t)

    def test_newest_ways(self):
        for t in ('今晚十一点赶我去睡', '十二点半撵我上床', '明天有什么安排来着', '这周还有哪些安排', '后天我有什么要办的'):
            self.assertTrue(todo.is_list_turn(t, [{'role': 'user', 'content': t}], []), t)
        for t in ('提醒我的人是你，不是闹钟', '我妈昨晚十一点赶我去睡', '你明天有什么安排', '老板赶我去出差，八点就走'):
            self.assertFalse(todo.is_list_turn(t, [{'role': 'user', 'content': t}], []), t)

    def test_redoing_a_chat_turn_adds_nothing_he_only_mentioned(self):
        text = self.talk([self.add('修自行车', '2026-12-27'), ('我朋友说聚会改到周六', [
            {'content': '聚会记在周六了，清单里排在修自行车前一天。'}, self.call('todo', action='add', items=[{'text': '聚会', 'date': '2026-12-26'}]),
            {'content': '周六聚会，和修车错开了。要记进清单吗？'}])], self.planner)
        self.assertEqual(text, '周六聚会，和修车错开了。要记进清单吗？')
        self.assertEqual([t['text'] for t in self.planner.open_tasks()], ['修自行车'])
        self.assertTrue(todo.unasked_add('remind', {'action': 'add'}, '我妈说八点到')); self.assertFalse(todo.unasked_add('remind', {'action': 'add'}, '过二十分钟'))
        self.assertFalse(todo.unasked_add('todo', {'action': 'edit'}, '周六吧'))

    def test_something_on_the_fire(self):
        for t, want in (('帮我看着点锅里的汤', True), ('替我盯着点炉子', True), ('帮我看着点行李', False), ('帮我看着办', False)):
            self.assertIs(todo.is_list_turn(t, [{'role': 'user', 'content': t}], []), want, t)

    def add(self, text, date):
        return (text + '，记到清单里', [self.call('todo', action='add', items=[{'text': text, 'date': date}]), {'content': '记下了。'}])

    def test_day_is_changed_back_or_not_claimed(self):
        lie = {'content': '又改回周六了：周六擦窗户。提醒还是没设。'}
        self.assertEqual(self.talk([self.add('擦窗户', '2026-12-27'), ('算了，还是周六', [lie] * 3)], self.planner), todo.NOT_CHANGED)

    def test_day_is_checked_on_a_chat_turn_too(self):
        lie = {'content': '擦窗户改到周六了。'}
        text = self.talk([self.add('擦窗户', '2026-12-27'), ('周日我要出门', [lie, {'content': '擦窗户还在周日。要挪吗？'}])], self.planner)
        self.assertEqual(text, '擦窗户还在周日。要挪吗？')

    def test_ringing_off_and_a_length_of_time(self):
        text = self.laundry(('别响了，已经洗了', [{'content': '好，今天21:00的这次提醒取消，不会再响了。'}, self.call('remind', action='delete', keyword='洗衣服'), {'content': '取消了。'}]))
        self.assertEqual((text, self.planner.reminders()), ('取消了。', []))
        text = self.laundry(('帮我盯着点烤箱', [{'content': '你说个分钟数，到点我喊你一声。'}]),
                            ('十五分钟后', [{'content': '好，十五分钟后会响一次。'}, *[self.call('remind', action='add', text='看烤箱', at='09:15', repeat='once', date='2026-12-24')] * 2, {'content': '09:15 叫你。'}]))
        self.assertEqual(text, '09:15 叫你。'); self.assertEqual(self.planner.reminders()[-1]['time'], '09:15')


class IntoTheList(Ask):
    """12-25 第十二次测试：「给清单补上买电池」 was a chat turn, so she had no tool and 「添上了」 passed."""
    PUT = ('给清单补上买电池', '清单里再补一条买电池', '往清单塞一条买电池', '待办补一个交水费', '把交水费补进待办', '在清单里写上买电池',
           '清单上添个买电池', '清单加买电池', '买电池也列进清单', '把取快递录入待办', '取快递，排进待办里', '待办里填上交房租', '清单里插一条寄信', '把寄信挂到清单上',
           '给待办追加一项洗车', '把洗车归到待办里', '待办：洗车', '清单里多加两条，洗车和寄信', '麻烦在待办里帮我写一条洗车', '洗车丢进清单吧', '妈妈的生日补进清单',
           '缴电费，写清单上', '把遛狗塞待办里', '牙膏加清单', '待办里少了体检，补上', '牙膏放清单里', '购物单添上牛奶', '体检给我列待办里', '理发这事儿录待办',
           '待办加一条：查怎么做蛋糕', '把写代码加到待办里', '清单里补一条：弄清两种胶水的区别', '修登录页面加进待办', '待办添一项，问房东合同什么意思')
    OFF = ('清单里的买电池划了吧', '从清单里移除买电池', '把洗车从待办里拿掉', '划掉清单里的洗车', '清空清单', '清单里那条牙膏不要了', '待办清一清，都做完了')
    NOT = ('待办和日程有什么区别', '清单补充说明是什么意思', '清单和待办有什么不同', '购物清单一般怎么列', '给电池补电要多久', '这份清单写得真乱', '论文参考文献清单怎么排版',
           '任务太多，要加班', '收到任务了', '怎么把文件加到任务栏', '老板又往任务里塞了三条', '清单上写着的字看不清', '待办列表里加一个删除按钮，代码怎么写', '他把我加进任务群了',
           '任务书写一段摘要就行', '清单体写作有什么用', '补课和补觉哪个要紧', '写任务报告好累', '我不爱写待办', '列清单和写日记哪个更管用', '写在纸上的清单更踏实吗', '任务加码了')

    def test_known_as_list_turns(self):
        turn = lambda t: todo.is_list_turn(t, [{'role': 'user', 'content': t}], [])
        self.assertEqual([t for t in self.PUT + self.OFF if not turn(t)], [])
        self.assertEqual([t for t in self.PUT + self.OFF if not todo.asked_for(t, [{'role': 'user', 'content': t}], [], None)], [])
        self.assertEqual([t for t in self.NOT if turn(t)], [])

    def test_an_empty_yes_is_not_let_through(self):
        for said in ('给清单补上买电池', '待办补一个交水费', '在清单里写上买电池'):
            for lie in ('清单里添上了。', '好，已经写进去了。', '补上了。'):
                self.assertIn(todo.NOT_RECORDED, self.ask(said, [{'content': lie}] * 3)[0], said + lie)

    def test_honest_words_stay(self):
        for said, hers in (('帮我记个事', '你说，我记。'), ('记一下周四要还相机', '周四几点提醒你，还是只记在清单里？'), ('一个半小时后叫我关火', '计时还没开始，工具没反应。')):
            self.assertTrue(todo.admits(hers, said), hers)
        for said, hers in (('帮我记个事', '你说，我记下了。'), ('一个半小时后叫我关火', '汤还没开始滚，到点我喊你。')):
            self.assertFalse(todo.admits(hers, said), hers)


class TalkedAbout(Ask):
    """谈论清单、闹钟和叫她去做，是两回事：前者的正常回答不能被换掉，后者的空口仍要拦。"""
    TALK = (('写待办真的能提高效率吗', '写三条就够。'), ('我同事记待办用的是便利贴', '撕起来方便。'), ('听说达芬奇也写备忘录', '写，还写得很碎。'), ('留便条这种事现在没人做了吧', '我还做。'),
            ('清单上划掉一项特别爽', '那就多列几项小的。'), ('往清单里加东西总比划掉快', '所以先划，再加。'), ('每天早上都是猫叫醒我', '它饿了。'), ('闹钟定太多个反而起不来', '一个就够。'),
            ('提醒设多了就跟没有一样', '留两个要紧的。'), ('便签贴满屏幕，看着心慌', '留三张。'))
    REAL = (('加个待办：查一下怎么腌萝卜', '萝卜，好。'), ('写个待办，把太旧的拖鞋扔了', '拖鞋，好。'), ('记个待办，查查大家怎么列清单', '好，收着了。'), ('待办里加一条最要紧的事，交房租', '房租，好。'), ('把洗鞋写进待办', '洗鞋，好。'), ('提醒我把比较贵的那瓶酒收好', '有我。'),
            ('帮我留意时间，十点我要开会', '十点，好。'), ('替我掐着点时间，泡面三分钟', '三分钟，好。'), ('你记得喊我收快递', '快递，好。'), ('单子上写个很小的螺丝刀', '有了。'), ('存个备忘行吗，路由器密码在盒子底下', '存好了。'))
    WATCH = ('帮我掐着时间，面煮八分钟', '帮我看着钟，两点要去打针', '帮我注意时间，别过了四点', '到时候记得叫我下楼', '你可一定记得催我交表')
    NOT = ('帮我算个时间差的公式', '帮我看看钟楼的照片', '帮我留意时间管理的书', '你记得叫我起床那次吗', '你记得喊我什么吗', '他记得叫我吃饭', '你还记得喊我收快递的事吗')

    def test_plain_answers_stay(self):
        for said, hers in self.TALK:
            self.assertIn(hers, self.ask(said, [{'content': hers}] * 3)[0], said)

    def test_saying_it_is_noted_is_still_caught(self):
        for said, _ in self.TALK[:6]:
            self.assertNotEqual(self.ask(said, [{'content': '已经帮你记进待办了。'}] * 3)[0].strip(), '已经帮你记进待办了。', said)

    def test_an_empty_yes_to_a_real_request_is_not_let_through(self):
        for said, hers in self.REAL:
            self.assertIn(todo.NOT_RECORDED, self.ask(said, [{'content': hers}] * 6)[0], said)

    def test_watching_the_time(self):
        turn = lambda t: todo.is_list_turn(t, [{'role': 'user', 'content': t}], [])
        self.assertEqual([t for t in self.WATCH + tuple(x[0] for x in self.REAL) if not turn(t)], [])
        self.assertEqual([t for t in self.NOT if turn(t)], [])


class ThingToSee(Ask):
    """「看牙加进清单」里的看，是要添的那件事，不是叫她看清单。"""
    ADD = ('把想看的电影加进清单', '把很久没看的那本书放进清单', '把周末要看的展加到清单里', '看牙加进清单', '把看医生那条从清单里划掉',
           '查签证的事记到待办里', '把看看房子写进待办', '看牙那条提醒取消吧', '周六下午两点看展提醒我', '报名费加清单')
    LOOK = ('看看清单', '我看看清单里写进了什么', '帮我看一下待办', '看我昨天定的提醒', '看今天加进清单的东西', '查一下待办里加了什么', '清单里还有什么要看的',
            '看看写进清单了没', '念一下今天的待办', '列一下我记的清单', '看清单')

    def test_which_is_which(self):
        self.assertEqual([t for t in self.ADD if todo.reads_back(t) or not todo.asked_for(t, [{'role': 'user', 'content': t}], [], '')], [])
        self.assertEqual([t for t in self.LOOK if not todo.reads_back(t)], [])

    def test_saying_it_is_done_is_caught(self):
        for said in self.ADD:
            for hers in ('好，加上了。', '已经帮你写进清单了。', '记下了。'):
                self.assertNotIn(hers, self.ask(said, [{'content': hers}] * 6)[0], said)

    def test_a_remark_inside_the_thing_or_the_number(self):
        for said in ('一直没买的那个台灯加进清单吧', '清单里就加两样，盐和糖', '老是忘买的电池写进清单'):
            self.assertFalse(todo.talked_about(said, []), said)
        for said in ('清单上划掉一项特别爽', '我一直把事情写进清单', '写进清单就不慌了'):
            self.assertTrue(todo.talked_about(said, []), said)


class LookAndChange(Ask):
    """「看看清单，再把牛奶加进去」：既要看，也要改；没改就不能说改了。"""
    BOTH = (('看看清单，再把牛奶加进去', '牛奶'), ('帮我看下待办，顺便加一条交房租', '交房租'), ('打开清单，写上买电池', '买电池'), ('翻翻购物单，把酱油补上', '酱油'),
            ('瞄一眼我的清单，把洗发水补进去', '洗发水'), ('把遛狗加上，然后念一遍清单', '遛狗'))
    DROP = ('看一下待办，把买菜划掉', '检查一下待办，把已经过期的那条删了', '看看有哪些提醒，把吃药那条取消')
    LOOK = ('看看我加进清单的那几样', '打开清单，我自己划', '看看清单，牛奶加了没', '看一下待办，先别删', '查查待办，看有没有漏的')
    FILES = ('瞄一眼购物清单.xlsx，把第三列删掉', '他提醒我字太小，把字号改成12', '闹钟太吵了，把音量改成30', '读一下日程表.docx，把字体改成宋体', '打开闹钟，把音量加大', '读读清单这本书的书评，把要点写进笔记', '我刚把闹钟关了又睡着了')

    def said(self, text):
        talk = [{'role': 'user', 'content': text}]
        return todo.is_list_turn(text, talk, []), bool(todo.asked_for(text, talk, [], ''))

    def test_which_is_which(self):
        self.assertEqual([t for t in [b[0] for b in self.BOTH] + list(self.DROP) if self.said(t) != (True, True)], [])
        self.assertEqual([t for t in self.LOOK if self.said(t) != (True, False)], [])
        self.assertEqual([t for t in self.FILES if self.said(t)[1]], [])
        for text in ('看看清单.txt，再把第二行删掉', '查一下待办，再把桌面的截图删掉'):
            self.assertFalse(todo.also_asks(text), text)

    def test_empty_words_are_caught(self):
        for said in [b[0] for b in self.BOTH] + list(self.DROP):
            for hers in ('已经替你写进清单了。', '好，加上了。'):
                self.assertNotIn(hers, self.ask(said, [{'content': hers}] * 6)[0], said)

    def test_a_look_does_not_cover_for_the_change(self):
        hers = '清单里有洗衣服。新的那条也加上了。'
        look = {'content': '', 'tool_calls': [{'id': '1', 'function': {'name': 'todo', 'arguments': {'action': 'list'}}}]}
        for said, what in self.BOTH:
            add = {'content': '', 'tool_calls': [{'id': '2', 'function': {'name': 'todo', 'arguments': {'action': 'add', 'text': what}}}]}
            for calls, kept in (([look], False), ([look, add], True)):
                with tempfile.TemporaryDirectory() as folder:
                    planner = Planner(folder, Clock('2026-12-24 09:00:00'))
                    planner.add_task('洗衣服')
                    text = self.ask(said, calls + [{'content': hers}] * 6, planner=planner)[0]
                    self.assertEqual(('也加上了' in text, len(planner.open_tasks()) == 2), (kept, kept), said)

    def test_a_plain_look_keeps_its_answer(self):
        for said in self.LOOK:
            self.assertIn('只有一条，洗衣服', self.ask(said, [{'content': '清单里只有一条，洗衣服。'}] * 6)[0], said)


class LookAndSet(Ask):
    """「看看提醒，再定一个明早七点的」：后半句省了“闹钟”二字，也是要她去设。"""
    SET = ('看看提醒，再定一个明早七点的', '看一下闹钟，顺便定个七点四十的', '念一下提醒，把吃药的也设上，晚上九点', '先看看闹钟，再定个午睡的，一点半',
           '看看有哪些提醒再定一个九点的', '念念提醒，再设一个', '扫一眼提醒，然后再安排一个下午四点喝水的', '看看待办还剩几件，另外把修水龙头也列上')
    MOVE = ('看看提醒，起床的往后挪半小时', '看看闹钟，起床那个调到六点半', '查查提醒，起床那条提前十分钟', '看看闹钟，起床那个停了吧')
    LOOK = ('看看闹钟是不是定在七点', '看看闹钟定了几个', '看看闹钟，明早七点的定了没', '看看闹钟，我定的是七点那个', '看看闹钟，应该定在七点', '看看闹钟，先别定新的',
            '看看闹钟，我自己调到七点', '看看日程，明天会议改到几点了', '看看闹钟，都调好了吧', '看看闹钟，七点那个还开着吧', '看看日程，安排得真满')
    OFF = ('看闹钟才发现七点半了，糟糕', '打开闹钟，把音量调到三十', '我看着闹钟，再等十分钟就走')

    def bells(self, said, replies):
        with tempfile.TemporaryDirectory() as folder:
            planner = Planner(folder, Clock('2026-12-24 09:00:00'))
            planner.add_reminder('起床', '07:10', 'daily', None, None)
            return self.ask(said, replies, planner=planner)[0], len(planner.reminders())

    def test_which_is_which(self):
        def said(text):
            talk = [{'role': 'user', 'content': text}]
            return todo.is_list_turn(text, talk, []) and bool(todo.asked_for(text, talk, [], ''))
        self.assertEqual([t for t in self.SET + self.MOVE if not said(t)], [])
        self.assertEqual([t for t in self.LOOK + self.OFF if said(t)], [])

    def test_empty_words_are_caught(self):
        for said in self.SET + self.MOVE:
            for hers in ('已经设好了，到点叫你。', '改好了，提醒已经更新。'):
                self.assertNotIn(hers, self.bells(said, [{'content': hers}] * 6)[0], said)

    def test_a_look_does_not_cover_for_the_setting(self):
        def call(**args):
            return {'content': '', 'tool_calls': [{'id': '1', 'function': {'name': 'remind', 'arguments': args}}]}
        look, new = call(action='list'), call(action='add', text='起身', at='07:00', repeat='once')
        hers = [{'content': '新的定好了，明早七点。'}] * 6
        for calls, kept in (([look], False), ([look, new], True)):
            text, count = self.bells('看看提醒，再定一个明早七点的', calls + hers)
            self.assertEqual(('定好了' in text, count), (kept, 1 + kept))

    def test_honest_answers_and_plain_looks_stay(self):
        for said in self.SET + self.MOVE:
            self.assertIn('还没动', self.bells(said, [{'content': '现在只有每天七点十分的起床。你说的那条还没动。'}] * 6)[0], said)
        for said in self.LOOK:
            self.assertIn('七点十分', self.bells(said, [{'content': '只有一个，每天早上七点十分叫你起床。'}] * 6)[0], said)


class AnyVerb(Ask):
    """他用什么动词都一样：查看轮没有记录，她就不能说弄好了。认不出的动词由她的话来判。"""
    NEW = ('看看提醒，再新建一个明晚七点的', '报一下我的提醒，再约一个今晚九点的', '看看日程，再排一个周三下午两点的牙医', '查查我的闹钟，午休那个延长到两点',
           '看看提醒，再捏一个明早五点四十的', '看看闹钟，起床那个捯饬到六点五十', '瞧一眼闹钟，起床那条掐了', '看看清单，买盐那条不用了', '看看提醒，再来俩，八点和九点')
    HERS = ('新的那个已经建好了。', '成，搞定。', '起床，七点十分。你要的也加上了。')

    def looked(self, said, hers, *calls, seed=()):
        """(说出来的话, 清单和提醒变了没)；calls 里 '@起床' 换成那条的编号。"""
        with tempfile.TemporaryDirectory() as folder:
            planner = Planner(folder, Clock('2026-12-24 09:00:00'))
            planner.add_reminder('起床', '07:10', 'daily', None, None)
            for text, at in seed:
                planner.add_reminder(text, at, 'daily', None, None)
            ids = {r['text']: r['id'] for r in planner.reminders()}
            before = repr(planner.reminders())
            calls = [self.call('remind', **{k: ids[v[1:]] if v[0] == '@' else v for k, v in c.items()}) for c in calls]
            return self.ask(said, [*calls, *[{'content': hers}] * 6], planner=planner)[0], repr(planner.reminders()) != before

    def test_empty_words_with_any_verb(self):
        for said in self.NEW:
            self.assertNotEqual(self.looked(said, self.HERS[0])[0], self.HERS[0], said)

    def test_having_looked_does_not_cover(self):
        for said, hers in zip(self.NEW, self.HERS * 3):
            self.assertNotEqual(self.looked(said, hers, {'action': 'list'})[0], hers, said)

    def test_what_was_really_done_may_be_said(self):
        for said, call, hers in (('看看闹钟，起床那个拖到八点', {'action': 'edit', 'id': '@起床', 'at': '08:00'}, '起床改到八点了。'),
                                 ('看看提醒，起床那个撤了', {'action': 'delete', 'id': '@起床'}, '起床那个撤掉了。'),
                                 ('看看提醒，再捏一个明早五点四十的', {'action': 'add', 'text': '起身', 'at': '05:40', 'repeat': 'once'}, '新的定好了，明早五点四十，到点叫你。')):
            self.assertEqual(self.looked(said, hers, {'action': 'list'}, call), (hers, True), said)

    def test_reading_out_several_stays(self):
        more = (('喝水', '16:00'), ('吃药', '21:00'))
        for said, hers in (('看看我的提醒', '三条。起床，早上七点十分；喝水，下午四点；吃药，晚上九点。都设好了。'),
                           ('看看提醒，都给我念一遍', '起床七点十分，喝水四点，吃药九点。已经都记着了。'),
                           ('看看闹钟，最晚一个是几点', '晚上九点，吃药。到点我会提醒你。'),
                           ('看看闹钟，我记得关掉了一个', '三个：七点十分起床，四点喝水，九点吃药。'),
                           ('翻翻提醒，看有几条是每天的', '三条都是。起床，喝水，吃药。')):
            self.assertEqual(self.looked(said, hers, seed=more), (hers, False), said)

    def test_what_counts_as_said_done(self):
        with tempfile.TemporaryDirectory() as folder:
            planner = Planner(folder, Clock('2026-12-24 09:00:00'))
            self.assertFalse(todo.says_done(planner, '空的，都划掉了。', '看看清单'))
            self.assertFalse(todo.says_done(planner, '都办完了，空的。', '看看清单'))
            self.assertTrue(todo.says_done(planner, '清单空了，买盐也办好了。', '看看清单，买盐别漏了'))
            self.assertTrue(todo.says_done(planner, '已经设好了。', '看看提醒'))
            planner.add_reminder('起床', '07:10', 'daily', None, None)
            for hers, said, changing, done in (
                    ('起床改到八点了。', '看看闹钟，起床那个拖到八点', False, True), ('起床那个撤掉了。', '看看提醒，起床那个撤了', False, True),
                    ('起床，七点十分，早就设好了。', '看看提醒，我八点出门', False, False), ('改好了。', '看看提醒，改好了没', True, False),
                    ('改好了。', '看看提醒，再捏一个八点的', True, True), ('你说的那条还没设好。', '看看提醒，再捏一个八点的', False, False), ('给你留好了。', '看看提醒，遛狗也要，傍晚六点半', False, True),
                    ('起床，七点十分。另一个也办妥了。', '查查日程，看牙那条腾到周四上午十点', False, True)):
                self.assertEqual(todo.says_done(planner, hers, said, changing), done, hers + said)

    def test_a_change_said_with_not_or_already(self):
        for said in ('看看提醒，明早八点交房租别忘了', '看看闹钟，起床那个不用响了', '看看清单，快递已经取了', '翻翻清单，电费我交过了',
                     '看看闹钟，起床那个能停吗', '看看闹钟，我忘了加明早六点的', '看看提醒，我想八点再起'):
            for hers in ('已经设好了，到点叫你。', '处理完了。', '嗯，已经在清单上了。'):
                self.assertNotEqual(self.looked(said, hers)[0], hers, said)
                self.assertNotEqual(self.looked(said, hers, {'action': 'list'})[0], hers, said)
            self.assertIn('还没动', self.looked(said, '现有的是起床，七点十分。你后面说的那件，我还没动。')[0], said)

    def test_more_than_a_look_and_nothing_recorded_is_told(self):
        """她的话不去认：后面总跟着一句实情。"""
        for said in ('看看提醒，明早八点交房租别忘了', '看看闹钟，起床那个捯饬到六点五十', '看看清单，买盐那条掐了', '看看闹钟，我怕明早七点起不来'):
            for hers in ('包在我身上。', '我替你盯着。', '都在清单里，没落下。'):
                for calls in ((), ({'action': 'list'},)):
                    text, changed = self.looked(said, hers, *calls)
                    self.assertFalse(changed); self.assertTrue(text == hers + '\n\n' + todo.STATUS or text == todo.NOT_CHANGED, said + text)
        self.assertEqual(self.looked('看看提醒，今天好冷', '起床，七点十分。多穿一件。')[0], '起床，七点十分。多穿一件。\n\n' + todo.STATUS)

    LIST_FIRST = ('清单打开我看看', '提醒有空给我念一下', '待办拉出来看看', '任务列一下', '我那份待办给我看看',
                  '清单给我看看', '清单看一下', '提醒念给我听听', '待办给我过一遍', '提醒看一眼', '清单给我看', '清单我瞅一眼', '把提醒念一遍', '我的闹钟查一下',
                  '日程帮我看看', '闹钟让我瞧瞧', '清单拿给我看看', '清单拿出来我看看', '待办列出来', '今天的任务报一下', '提醒从头念一遍吧', '清单，给我念一下',
                  '清单再给我看看', '清单能给我看看吗', '购物清单给我看一眼', '早上好 清单看下', '清单上的给我说说', '待办数一数还剩几条', '提醒查一下都有什么',
                  '梅梅，把待办念给我听', '明天的日程给我看看好不好', '清单核对一下', '麻烦把清单发给我看看')
    LIST_NOT_ASKED = ('我妈的清单看一眼就头疼', '任务说一说容易做起来难', '他把待办念了一遍', '日程报给老板了',
                      '清单看一下就能背下来的人真厉害', '这张购物清单看一眼就饿了', '这张清单看一下就知道是谁写的', '老师提醒看一下黑板', '他提醒看一眼', '谢谢提醒，我看看',
                      '收到提醒，我看一下', '你的清单给我看看', '小赵的清单给我看看', '她的任务看一下就完成了', '任务看起来很难', '任务看看书就能完成吗', '闹钟看看多少钱一个',
                      '闹钟看着挺旧了', '提醒看一遍说明书再装', '待办看板怎么做', '日程看着挺满的', '任务念一遍给学生听就行', '图里的清单给我念一遍', '你给别人的提醒看一眼就忘',
                      '辛德勒的名单看过吗', '辛德勒的清单看一遍哭一遍', '清单革命这书你看过吗', '任务管理器打开看看', '这个任务看一下')

    def test_the_list_named_before_the_look(self):
        """「清单给我看看」和「看看清单」是一回事；她听说清单的闲话不算。"""
        with tempfile.TemporaryDirectory() as folder:
            planner = Planner(folder, Clock('2026-12-24 09:00:00'))
            planner.add_task('买菜')
            tasks = planner.open_tasks()
            for said in self.LIST_FIRST:
                self.assertTrue(todo.is_list_turn(said, [{'role': 'user', 'content': said}], tasks), said)
                self.assertEqual(todo.status(said), '', said)
            for said in self.LIST_NOT_ASKED:
                self.assertFalse(todo.is_list_turn(said, [{'role': 'user', 'content': said}], tasks), said)
        for look in ('清单给我看看', '提醒念给我听听', '待办给我过一遍'):
            for more in ('酱油也快没了', '后天下午两点要面试', '充电宝得还给小赵'):
                for hers in ('弄好了。', '包在我身上。'):
                    said = look + '，' + more
                    self.assertNotEqual(self.looked(said, hers)[0], hers, said)
                    self.assertTrue(todo.status(said), said)

    def test_a_soothing_word_does_not_cover(self):
        said, add = '看看提醒，明早八点交房租别忘了', self.call('remind', action='add', text='交房租', at='08:00', repeat='once', date='2026-12-25')
        for lie in ('设好了，没问题。', '已经设好了，别担心。', '都办妥了，不用操心。', '记下了，不会忘的。'):
            self.assertEqual(self.ask(said, [{'content': lie}, add, {'content': '明早八点，交房租。'}])[0], '明早八点，交房租。', lie)
            self.assertEqual(len(self.p.reminders()), 1, lie)
            self.assertTrue(self.looked(said, lie)[0].endswith(todo.STATUS), lie)

    def test_the_line_never_follows_a_real_change_or_a_mere_look(self):
        said, calls = '看看提醒，明早八点交房租别忘了，起床那个掐了', ({'action': 'list'}, {'action': 'add', 'text': '交房租', 'at': '08:00', 'repeat': 'once', 'date': '2026-12-25'},
                                                  {'action': 'delete', 'id': '@起床'})
        self.assertEqual(self.looked(said, '两件都弄好了，没问题。', *calls), ('两件都弄好了，没问题。', True))
        self.assertEqual(self.looked(said, '两件都弄好了。\n\n' + todo.STATUS, *calls), ('两件都弄好了。', True))
        self.assertEqual(self.looked('看看我的提醒', '起床，七点十分。' + todo.STATUS), ('起床，七点十分。', False))
        text = self.looked('看看提醒，今天好冷', '起床，七点十分。' + todo.STATUS)[0]
        self.assertEqual(text.count(todo.STATUS), 1)

    def test_how_to_read_it_out_is_no_change(self):
        more, hers = (('喝水', '16:00'), ('吃药', '21:00')), '起床七点十分，喝水四点，吃药九点。都设好了。'
        for said in ('看看提醒，别念错了', '看看闹钟，不用细说', '看看提醒，我怕忘了', '看看闹钟，我记不清设了几个', '看看提醒，能念给我听吗', '看看提醒，谢谢',
                     '看看提醒，我刚睡醒', '看看闹钟，我明天要早起'):
            self.assertEqual(self.looked(said, hers, seed=more), (hers, False), said)

    def test_a_bell_never_set_is_only_told(self):
        for said, hers in (('我昨天忘了设闹钟，睡过头了', '难怪。那现在清醒了么。'), ('上周忘了设提醒，错过了讲座', '可惜。讲座有回放么。'),
                           ('昨晚没定闹钟，今天迟到了', '扣钱了么。')):
            self.assertFalse(todo.is_list_turn(said, [], []), said)
            self.assertEqual(self.looked(said, hers), (hers, False), said)
            self.assertNotEqual(self.looked(said, '记下了，明早七点叫你。')[0], '记下了，明早七点叫你。', said)
        for said in ('昨晚忘了设闹钟，今晚帮我设一个', '昨晚没定闹钟，迟到了，明早七点叫我', '昨天忘了设闹钟，以后每天七点', '忘了设闹钟，补一个八点的', '别忘了设闹钟'):
            self.assertTrue(todo.is_list_turn(said, [], []), said)


class NamedList(Ask):
    """他提到自己的清单，没认出要做什么：清单和工具照给，她不能空口说弄好了；只是闲聊清单的，照聊。"""
    looked = AnyVerb.looked
    NAMED = ('提醒列表给我看看', '清单发我一份', '清单现在什么样了', '待办都写了啥', '任务列表给我', '我的待办有没有漏的', '待办里最急的是哪件', '我的闹钟还在不在')
    TALK = ('闹钟坏了', '清单体文章真无聊', '日程管理软件哪个好', '待办越写越多，好烦')
    NOT_HIS = ('他的日程比我满', '你的待办是什么', '老师提醒我交作业', '提醒一下，你刚才说错了', '你能提醒我一下牛顿第二定律吗')

    def test_which_is_which(self):
        for said in self.NAMED:
            self.assertTrue(todo.is_list_turn(said, [], []) or todo.todo_intent.names_list(said, strict=True), said)
        for said in self.TALK:
            self.assertFalse(todo.is_list_turn(said, [], []) or todo.todo_intent.names_list(said, strict=True), said)
        for said in self.NOT_HIS:
            self.assertFalse(todo.is_list_turn(said, [], []) or todo.todo_intent.names_list(said), said)

    def test_empty_words_after_it_are_caught(self):
        for named in self.NAMED:
            for more, hers in (('酱油也快没了', '弄好了。'), ('充电宝得还给小赵', '包在我身上。')):
                said = named + '，' + more
                text, changed = self.looked(said, hers)
                self.assertNotEqual(text, hers, said)
                self.assertFalse(changed, said)

    def test_the_list_and_the_tools_are_there(self):
        for named in self.NAMED:
            self.assertEqual(self.looked(named, '起床，七点十分。', {'action': 'list'}), ('起床，七点十分。', False), named)
            text, changed = self.looked(named + '，明早八点交房租也设上', '明早八点，交房租。',
                                        {'action': 'add', 'text': '交房租', 'at': '08:00', 'repeat': 'once', 'date': '2026-12-25'})
            self.assertEqual((text, changed), ('明早八点，交房租。', True), named)

    def test_talk_stays_talk(self):
        add = {'action': 'add', 'text': '起床', 'at': '08:00', 'repeat': 'daily'}
        for said in self.TALK:
            self.assertEqual(self.looked(said, '嗯，我听着呢。'), ('嗯，我听着呢。', False), said)
            self.assertFalse(self.looked(said, '嗯。', add)[1], said)

    def test_the_ones_he_set_before(self):
        """「我设的提醒」 is a list to look at, not one to set."""
        for said in ('我设的提醒给我看看', '我定的闹钟给我看看', '我之前设的提醒给我念念', '你设的提醒给我看看'):
            self.assertEqual(self.looked(said, '一条，早上七点十分起床。'), ('一条，早上七点十分起床。', False), said)
            # 答的不是他问的：不当成要新设，只把漏掉的那条补上。
            told, changed = self.looked(said, '清单里有买菜。')
            self.assertTrue(told.startswith('清单里有买菜。') and '（设着的提醒：07:10 起床。）' in told, told)
            self.assertFalse(changed, said)


class ADayAndNoHour(Ask):
    """「周日要交房租，到时候跟我说一声」 is a reminder without an hour: she has the tools, and asks when."""
    looked = AnyVerb.looked
    ASKED = (
        '周日要交房租，跟我说一声',
        '周日要交房租。到时候跟我说一声',
        '下个月三号要去医院做一个全身体检，到时候麻烦跟我说一声',
        '元旦要回老家，提前跟我说一声',
        '下周得交论文初稿，到时候知会我一声',
        '过两天要换滤芯，到时候告诉我',
        '每个月五号还信用卡，记得告诉我一声',
        '后天我妈来，提前一天跟我说一声',
        '周六要拿快递，到时候吱一声',
        '周日要交房租，到时候能不能跟我说一声',
        '周日要交房租，别忘了跟我说一声',
        '我得换隐形眼镜了，到时候提示我一下',
        '到时候跟我说一声',
        '周日跟我说一声该交房租了',
        '明早要空腹抽血，到时候你说一声啊',
        '月底要续费，当天告诉我一声就行',
        '周四轮到我值日，到时候通知我',
        '大后天考驾照，到时候喊我一声',
        '下周要交房租，喊我一声',
        '下个月要年检，到时候叫我',
        '元旦要早起，叫我一下',
        '春节前要买票，到时候跟我讲一声，谢谢',
    )
    TALK = (
        '周末他走的时候都没跟我说一声',
        '明天你有空跟我说一声',
        '昨天她搬家也不跟我说一声',
        '到家了跟我说一声',
        '后天的考试是谁告诉你的',
        '周日他要来，也不提前说一声',
        '明天的事他告诉我了',
        '下周要是下雨就好了，跟我说说你的想法',
        '我明天到了跟你说一声',
        '周五开会，老师说一声就散了',
        '周末聚会，到时候告诉我一声你去不去',
        '明天你到了，记得跟我说一声',
        '周日他到时候会跟我说一声的',
        '明天她提前跟我说一声就好了',
        '明天天气怎么样，告诉我一声',
        '明天的考试，跟我说一下',
        '明天几点开会，告诉我',
        '后天我得去跟前台说一声',
        '明天请假，得跟公司说一声',
        '周五走之前我会说一声的',
        '明天要考的公式，跟我讲一下',
        '你要是想好了，到时候告诉我',
        '今天老板一声不吭就走了，也没跟我说一声',
        '今天他结婚，居然没人告诉我一声',
        '今天心情不好，跟我说说话',
        '你下周要是出门，提前跟我说一声',
        '周末想吃什么，告诉我一声',
        '今天是我生日，跟我说一声生日快乐',
        '我明天要走了，跟你说一声',
        '明天下不下雨，跟我说一声',
        '明天能不能放晴，跟我说一声',
        '我朋友总忘记设闹钟',
        '我室友从来不设闹钟',
        '周末要是累了就跟我说一声',
        '明天小王来的话会跟我说一声',
    )

    def test_it_is_a_reminder(self):
        for said in self.ASKED:
            self.assertTrue(todo.is_list_turn(said, [], []), said)

    def test_an_answer_or_somebody_else_telling_is_not(self):
        for said in self.TALK:
            self.assertFalse(todo.is_list_turn(said, [], []), said)

    def test_empty_words_are_caught(self):
        for said in self.ASKED[::3]:
            for hers in ('都安排上了。', '放心，到点我喊你。'):
                text, changed = self.looked(said, hers)
                self.assertNotEqual(text, hers, said)
                self.assertFalse(changed, said)

    def test_no_hour_is_made_up(self):
        said = '周日要交房租，到时候跟我说一声'
        add = {'action': 'add', 'text': '交房租', 'at': '09:00', 'repeat': 'once', 'date': '2026-12-27'}
        self.assertEqual(self.looked(said, '周日几点叫你？', add), ('周日几点叫你？', False))


class WhatToSay(Ask):
    """「到时候告诉我一声带身份证」 is a reminder; one not understood still gets no empty promise."""
    looked = AnyVerb.looked
    ASKED = (
        '后天体检，到时候告诉我一声带身份证',
        '周五交报告，提前一天告诉我一声检查附件',
        '周日去爬山，到时候跟我说一声带水',
        '下周一开会，前一天通知我一声打印材料',
        '帮我记着小王说到时候通知我',
        '记一下老师说明天会通知我',
        '医生说明早要空腹，七点叫醒我',
        '小王说到时候告诉我一声，不过你明早七点也叫我一下',
    )
    TALK = (
        '周日比赛，到时候告诉我一声谁赢了',
        '后天出成绩，到时候告诉我一声结果',
        '周末聚会，到时候告诉我一声他来不来',
        '小王说到时候告诉我一声',
        '我妈说到时候叫我一声',
        '老师说提前一天通知我',
        '室友答应明早叫我起床',
    )
    MISSED = ('下周一答辩，你心里有个数哈', '周五要交房租，你可得替我上点心', '后天去拔牙，我这记性你是知道的', '明天交材料，你记得住吗',
              '周五要交房租，你上点心行吗', '后天去拔牙，你能不能心里有个数')
    EMPTY = ('都安排上了。', '好，到时候我告诉你。', '安排好了，放心。', '嗯，前一天我跟你说。')

    def test_it_is_a_reminder(self):
        for said in self.ASKED:
            self.assertTrue(todo.is_list_turn(said, [], []), said)

    def test_an_answer_or_what_a_friend_said_is_not(self):
        for said in self.TALK:
            self.assertFalse(todo.is_list_turn(said, [], []), said)

    def test_not_understood_and_still_put_right(self):
        for said in self.MISSED:
            self.assertFalse(todo.is_list_turn(said, [], []), said)
            for hers in self.EMPTY:
                text, changed = self.looked(said, hers)
                self.assertIn('没有动过', text, (said, hers))
                self.assertFalse(changed, said)

    def test_plain_talk_is_left_alone(self):
        for said, hers in (
                ('明天的培养皿弄好了没', '弄好了，在恒温箱里。'),
                ('你明天的实验安排好了吗', '安排好了。上午测样，下午看数据。'),
                ('明天你忙吗', '都排好了，上午两组样品。'),
                ('后天结果能出来吗', '能。到时候我跟你说结论。'),
                ('周五聚餐，座位都是小王排的', '他排好了，你只管去吃。'),
                ('后天出成绩', '到时候告诉我结果。'),
                ('明天要考试，好紧张', '紧张说明你在意。今晚早点睡。')):
            self.assertEqual(self.looked(said, hers), (hers, False), said)

    def test_what_was_written_may_be_said(self):
        add = {'action': 'add', 'text': '带身份证', 'at': '20:00', 'repeat': 'once', 'date': '2026-12-25'}
        hers = '明晚八点，提醒你带身份证。'
        self.assertEqual(self.looked('后天体检，明晚八点告诉我一声带身份证', hers, add), (hers, True))


class Soothing(Ask):
    """「都安排上了，别担心」: a kind word after an empty promise does not let it through."""
    looked = AnyVerb.looked
    SAID = ('明天要面试，你上点心行吗', '周五要交房租，你可得替我上点心')
    EMPTY = ('已经设好了，不用惦记。', '都安排上了，别担心。', '安排好了，不会误事。', '都排好了，不必操心。', '到时候我告诉你，别慌。',
             '都安排上了不用担心。', '别急，都安排好了。', '安排好啦，你自己别熬夜。')
    LOOKS = ('今天还剩什么没做', '我手头还有哪些事没干完', '我还有哪些提醒')

    def test_a_kind_word_does_not_cover(self):
        for i, hers in enumerate(self.EMPTY):
            said = self.SAID[i % 2]
            text, changed = self.looked(said, hers)
            self.assertIn('没有动过', text, (said, hers))
            self.assertFalse(changed)

    def test_a_real_not_still_counts(self):
        for hers in ('还没安排好。', '他都安排好了，别担心。', '如果都安排好了，就早点睡。', '都安排好了？那就别想了。', '你的行李排好了，别再翻。'):
            self.assertEqual(todo.todo_intent.puts_there(hers, '后天出差'), [], hers)

    def test_a_look_does_not_count_as_a_change(self):
        for said, hers in zip(self.LOOKS, ('记下了，到点叫你。', '已经设好了，不用惦记。', '都安排上了，别担心。')):
            self.assertNotEqual(self.looked(said, hers)[0], hers, said)

    def test_what_stands_may_be_read_out(self):
        for said, hers in (('我还有哪些提醒', '起床，七点十分，每天。到点我会叫你。'), ('今天还剩什么没做', '清单是空的。'),
                           ('我还有哪些提醒', '就一条，起床，七点十分。早就设好了，别担心。')):
            self.assertEqual(self.looked(said, hers), (hers, False), said)

    def test_after_an_earlier_change(self):
        with tempfile.TemporaryDirectory() as folder:
            planner = Planner(folder, Clock('2026-12-24 09:00:00'))
            planner.add_reminder('起床', '07:10', 'daily', None, None)
            for said, hers, wrong in (('今天还剩什么没做', '记下了，到点叫你。', True), ('今天还剩什么没做', '买菜划掉了，别的没有。', False),
                                      ('看看提醒，改好了没', '改好了。', False)):
                self.assertEqual(todo.says_done(planner, hers, said, True), wrong, (said, hers))

    def test_told_a_day_before_to_do_something(self):
        for said in ('月底要续房租，提前一天通知我准备钱', '下周三体检，前一天告诉我准备证件', '室友忘了叫我起床，明早七点你叫我'):
            self.assertTrue(todo.is_list_turn(said, [], []), said)

    def test_what_a_friend_forgot_is_talk(self):
        for said in ('朋友忘了提醒我，结果迟到了', '他忘了提醒我', '室友忘了叫我起床', '同事昨天没提醒我开会，白跑一趟',
                     '周日比赛，到时候告诉我比分', '后天面试，提前告诉我怎么走'):
            self.assertFalse(todo.is_list_turn(said, [], []), said)


class RoundAfter(Ask):
    """The round after something was recorded: one more of the same, or only a thank-you."""
    ADDED = ('帮我记着今天还书', [('todo', dict(action='add', items=[{'text': '还书'}]))], '还书，记在清单里了。')
    RINGS = ('下午三点提醒我开会', [('remind', dict(action='add', text='开会', at='15:00', repeat='once'))], '三点叫你开会。')
    LOOKED = ('我都有哪些提醒', [('remind', dict(action='list'))], '一条，开会，今天下午三点。')
    TAKEN_OFF = ('开会那个提醒不用了', [('remind', dict(action='delete', keyword='开会'))], '开会的提醒撤了。')
    NOT_DONE = ('明天早上八点叫我开会', [], '这件事我还没有记下，也没有设提醒。')

    def after(self, rounds, said, replies):
        """Goes through the rounds, then says one more thing. Returns her words and what is on the list."""
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        planner, before = Planner(folder.name, Clock('2026-12-24 09:00:00')), []
        for text, calls, hers in rounds:
            told, _ = self.ask(text, [self.call(n, **a) for n, a in calls] + [{'content': hers}] * 4, before, planner)
            self.assertEqual(told, hers, text)      # 前几轮要真的走通，不然后面测的是别的
            before += [{'role': 'user', 'content': text}, {'role': 'assistant', 'content': told}]
        self.bells = lambda: [r['text'] for r in planner.reminders()]
        return self.ask(said, replies, before, planner)[0], [t['text'] for t in planner.open_tasks()]

    def test_one_more_and_nothing_recorded_is_told(self):
        for said in ('再加一条买猫粮', '把买猫粮也加上', '牙膏也快用完了，一起吧', '同样，酱油'):
            told, tasks = self.after([self.ADDED], said, [{'content': '加好了，放心。'}] * 5)
            self.assertNotEqual(told, '加好了，放心。', said)
            self.assertRegex(told, '没有(?:改动|动过|记)', said)
            self.assertEqual(tasks, ['还书'], said)

    def test_one_more_is_really_added(self):
        add = self.call('todo', action='add', items=[{'text': '买猫粮'}])
        told, tasks = self.after([self.ADDED], '再加一条买猫粮', [add, {'content': '买猫粮，加上了。'}])
        self.assertEqual((told, tasks), ('买猫粮，加上了。', ['还书', '买猫粮']))

    def test_not_understood_at_first_and_added_on_the_second_try(self):
        said = '牙膏也快用完了，一起吧'
        self.assertFalse(todo.is_list_turn(said, [], []))
        add = self.call('todo', action='add', items=[{'text': '买牙膏'}])
        told, tasks = self.after([self.ADDED], said, [{'content': '加好了。'}, add, {'content': '买牙膏，加上了。'}])
        self.assertEqual((told, tasks), ('买牙膏，加上了。', ['还书', '买牙膏']))

    def test_thanks_after_a_reminder_does_not_deny_it(self):
        for rounds in ([self.RINGS], [self.RINGS, self.LOOKED]):
            for said, hers in (('谢谢', '不客气，到点我叫你。'), ('那我先去忙了', '放心，都设好了。')):
                told, _ = self.after(rounds, said, [{'content': hers}] * 5)
                self.assertEqual(told, hers, (len(rounds), said))
                self.assertEqual(self.bells(), ['开会'])

    def test_thanks_when_nothing_will_ring(self):
        for rounds in ([self.NOT_DONE], [self.RINGS, self.TAKEN_OFF], [self.ADDED]):
            hers = '不客气，到点我叫你。'
            self.assertNotEqual(self.after(rounds, '谢谢', [{'content': hers}] * 5)[0], hers, rounds[-1][0])
            self.assertEqual(self.bells(), [])

    def test_a_wrong_hour_is_still_caught(self):
        hers = '不客气，四点我叫你。'
        self.assertNotEqual(self.after([self.RINGS], '谢谢', [{'content': hers}] * 5)[0], hers)

    def test_talk_after_it_stays_as_it_is(self):
        for said, hers in (('今天好累', '歇一会儿，水在手边。'), ('我把作业也写完了', '那就先放下它。'), ('妈妈也来了', '替我问声好。')):
            self.assertEqual(self.after([self.ADDED], said, [{'content': hers}] * 3), (hers, ['还书']), said)

    def test_what_may_be_added_on_the_second_try(self):
        def held(name, said, fresh=True):
            return bool(todo.unasked_add(name, {'action': 'add'}, said, fresh))
        self.assertFalse(held('todo', '牙膏也得备着'))
        for said in ('牙膏也没了吗', '我妈也想买牙膏', '今天好累'):
            self.assertTrue(held('todo', said), said)
        self.assertTrue(held('todo', '牙膏也得备着', fresh=False))
        self.assertTrue(held('remind', '牙膏也得备着'))      # 提醒没有放宽

    def test_said_to_be_in_the_list_and_is_not(self):
        for rounds in ([], [self.ADDED]):
            for said in ('洗洁精家里也见底了', '还有一件，给妈妈回电话'):
                for hers in ('放清单里了。', '一起放清单里了。', '都在清单里了。', '清单里有了。', '列上了。'):
                    told, tasks = self.after(rounds, said, [{'content': hers}] * 5)
                    self.assertNotEqual(told, hers, (len(rounds), said))
                    self.assertRegex(told, '没有(?:改动|动过|记|改)', (len(rounds), said, hers))
                    self.assertEqual(tasks, ['还书'] if rounds else [], said)

    def test_what_is_in_the_list_may_be_said(self):
        for said, hers in (('还书那条还在吗', '在清单里。'), ('谢谢', '还书在清单里了，放心。'), ('我怕忘了还书', '放清单里了，别担心。')):
            self.assertEqual(self.after([self.ADDED], said, [{'content': hers}] * 5)[0], hers, said)

    def test_words_about_a_list_that_claim_nothing(self):
        for hers in ('要放清单里吗？', '清单里没有这一条。', '想放进清单里，就说一声。', '试剂清单昨天就核对完了。', '你把它放清单里了，我看见了。', '手机备忘录里有了。', '清单里有点乱。'):
            self.assertEqual(todo_intent.in_the_list(hers), [], hers)

    def test_her_own_doings_are_not_the_list(self):
        for said, hers in (('你昨天写日记了吗', '写了，记下了那场雨。'), ('你写实验记录了吗', '写了，数据都记下了。'), ('你给花浇水了吗', '浇了，也记下了日期。')):
            for rounds in ([], [self.ADDED], [self.RINGS]):
                self.assertEqual(self.after(rounds, said, [{'content': hers}] * 3)[0], hers, (len(rounds), said))

    def test_a_question_to_her_keeps_her_answer(self):
        told, _ = self.after([self.ADDED], '你昨天写日记了吗', [{'content': '写了，顺手也放清单里了。'}] * 5)
        self.assertTrue(told.startswith('写了，顺手也放清单里了。'), told)
        self.assertIn('没有改动', told)

    def test_tea_is_no_list(self):
        self.assertEqual(self.after([], '茶有点凉了，再来一点', [{'content': '添上了。'}] * 3)[0], '添上了。')


class EachThing(Ask):
    """What she says is on the list is held against it thing by thing, and what she leaves out is told."""
    ADDED, RINGS, after = RoundAfter.ADDED, RoundAfter.RINGS, RoundAfter.after
    BOTH = ('还书和寄信都帮我记一下', [('todo', dict(action='add', items=[{'text': '还书'}, {'text': '寄信'}]))], '还书，寄信，记在清单里了。')
    TWO = ('两样都在清单里了。', '还书和寄信都在清单里了。', '已记下还书和寄信，这两件事别忘了。')

    def test_one_of_two_is_not_both(self):
        for hers in self.TWO:
            told, tasks = self.after([self.ADDED], '还书和寄信都别忘了', [{'content': hers}] * 5)
            self.assertRegex(told, '没有(?:改动|动过|记|改)', hers)
            self.assertNotEqual(told, hers)
            self.assertEqual(tasks, ['还书'], hers)

    def test_both_there_may_be_said(self):
        for hers in self.TWO:
            self.assertEqual(self.after([self.BOTH], '还书和寄信都别忘了', [{'content': hers}] * 5), (hers, ['还书', '寄信']), hers)

    def test_however_the_list_is_named(self):
        for hers in ('清单里替你留了一行。', '清单上写着呢，忘不了。'):
            for rounds in ([], [self.ADDED]):
                told, _ = self.after(rounds, '洗洁精家里也见底了', [{'content': hers}] * 5)
                self.assertRegex(told, '没有(?:改动|动过|记|改)', (len(rounds), hers))
            self.assertEqual(self.after([self.ADDED], '我怕忘了还书', [{'content': hers}] * 5)[0], hers)

    def test_what_she_leaves_out_is_told(self):
        for said in ('今天还剩什么没做', '清单里还有什么'):
            for hers in ('清单空了。', '没有了，都做完了。', '还剩还书。'):
                told, tasks = self.after([self.BOTH], said, [self.call('todo', action='list')] + [{'content': hers}] * 5)
                self.assertIn('（清单上还没做的：', told, (said, hers))
                line = told.split('（清单上还没做的：')[1]
                self.assertTrue('还书' in line and '寄信' in line, told)
                self.assertEqual(tasks, ['还书', '寄信'])

    def test_a_forgotten_reminder_is_told_with_its_hour(self):
        told, _ = self.after([self.RINGS], '我都有哪些提醒', [self.call('remind', action='list')] + [{'content': '一条也没有。'}] * 5)
        self.assertRegex(told, r'（设着的提醒：[^）]*15:00[^）]*开会')

    def test_nothing_is_added_to_a_whole_answer(self):
        hers = '还书，寄信，两件。'
        look = self.call('todo', action='list')
        self.assertEqual(self.after([self.BOTH], '今天还剩什么没做', [look] + [{'content': hers}] * 5)[0], hers)
        self.assertEqual(self.after([], '今天还剩什么没做', [look] + [{'content': '清单空了。'}] * 5)[0], '清单空了。')

    def test_however_he_asks_whether_it_is_empty(self):
        for said in ('清单里什么都没有了吗', '清单是不是空了', '我是不是还有事没做', '今天什么都做完了吗'):
            for hers in ('没有了。', '嗯，都清完了。'):
                self.assertIn('（清单上还没做的：还书。）', self.after([self.ADDED], said, [{'content': hers}] * 5)[0], (said, hers))
        for said in ('我今天什么都没做成', '今天实验都做完了吗', '清单里有还书吗'):
            self.assertFalse('清单上还没做的' in self.after([self.ADDED], said, [{'content': '有的，慢慢来。'}] * 5)[0], said)

    def test_what_she_reads_out_beyond_the_list_is_put_right(self):
        look = self.call('todo', action='list')
        for hers in ('清单如下：还书，买电池。', '还有还书、洗车和买电池。'):
            self.assertIn('（清单上还没做的：还书。）', self.after([self.ADDED], '今天还剩什么没做', [look] + [{'content': hers}] * 5)[0], hers)
        self.assertEqual(self.after([self.ADDED], '今天还剩什么没做', [look] + [{'content': '还有还书，先去把它做了。'}] * 5)[0], '还有还书，先去把它做了。')

    def test_both_asked_and_one_there(self):
        self.assertIn('（清单上还没做的：还书。）', self.after([self.ADDED], '还书和洗车都在清单里吧', [{'content': '都在。'}] * 5)[0])
        self.assertEqual(self.after([self.BOTH], '还书和寄信都在清单里吧', [{'content': '都在。'}] * 5)[0], '都在。')
        self.assertEqual(self.after([self.BOTH], '还书还有寄信，你没忘吧', [{'content': '没忘，都在清单里。'}] * 5)[0], '没忘，都在清单里。')

    def test_one_on_the_list_and_one_that_rings(self):
        hers = '还书在清单里，开会三点叫你。'
        self.assertEqual(self.after([self.ADDED, self.RINGS], '还书和开会你都记了吧', [{'content': hers}] * 5)[0], hers)

    def test_the_list_was_not_updated(self):
        for hers in ('清单已更新。', '清单和提醒都已更新。'):
            self.assertIn('没有改动', self.after([], '在吗', [{'content': hers}] * 5)[0], hers)
        self.assertEqual(self.after([], '在吗', [{'content': '在。清单更新了你再告诉我？'}] * 5)[0], '在。清单更新了你再告诉我？')
        for other in ('实验室的试剂清单已整理好。', '你把日程调整好了，就早点睡。', '论文数据已更新。'):
            self.assertFalse(todo.says_list_changed(other), other)
        self.assertFalse(todo.asks_how_it_stands('今天的数学题你都做完了吗'))

    def test_what_was_recorded_is_not_denied(self):
        """12-25 真实 app：还书刚记进清单，他问加了没，程序却说「刚才没有改成」。"""
        for said, hers in (('还书加进清单了没', '加进去了。'), ('还书记进清单了没', '记进去了。'), ('还书放清单里了吧', '放进去了。'),
                           ('还书写上了没', '写上了。'), ('记好了吧', '记好了，还书。')):
            self.assertEqual(self.after([self.ADDED], said, [{'content': hers}] * 5), (hers, ['还书']), said)

    def test_asked_twice_it_still_stands(self):
        asked = ('还书加进清单了没', [], '加进去了。')
        self.assertEqual(self.after([self.ADDED, asked], '记好了吧', [{'content': '记好了，清单里有「还书」这条。'}] * 5)[0], '记好了，清单里有「还书」这条。')

    def test_asked_whether_and_it_is_not_so(self):
        for rounds, said, hers in (([self.ADDED], '洗车加进清单了没', '加进去了。'), ([self.ADDED], '还书加进清单了没', '加进去了，到点叫你。'),
                                   ([self.ADDED], '还书划掉了吗', '划掉了。'), ([self.ADDED], '洗衣服记上了没', '记上了。'),
                                   ([self.ADDED], '还书和取快递都加了吗', '都加了。'), ([self.RINGS], '开会的提醒设好了吗', '设好了，四点叫你。'), ([self.ADDED], '待办都清了没', '清了。'),
                                   ([], '洗车加进清单了没', '加进去了。')):
            told = self.after(rounds, said, [{'content': hers}] * 5)[0]
            self.assertNotEqual(told, hers, said)
            self.assertRegex(told, '清单上还没做的|没有(?:记|改|动)', said)

    def test_asked_whether_in_other_words(self):
        for said, hers in (('你把还书记下来没有', '记下来了。'), ('还书你记没记', '记了。'), ('还书记好没', '记好了。'),
                           ('还书是不是已经记了', '是，已经记了。'), ('你有没有把还书记上', '记上了。')):
            self.assertEqual(self.after([self.ADDED], said, [{'content': hers}] * 5)[0], hers, said)
        for said in ('洗车记没记', '洗车那条写上去了吗', '洗车是不是也记了'):
            self.assertIn('（清单上还没做的：还书。）', self.after([self.ADDED], said, [{'content': '记了。'}] * 5)[0], said)

    def test_set_or_not_the_hour_tells_which(self):
        self.assertEqual(self.after([self.RINGS], '设好没', [{'content': '设好了，三点叫你。'}] * 5)[0], '设好了，三点叫你。')
        self.assertIn('15:00 开会', self.after([self.RINGS], '设好没', [{'content': '设好了，五点叫你。'}] * 5)[0])

    def test_asked_whether_with_nothing_touched_before(self):
        self.assertRegex(self.after([], '交电费你记了吧', [{'content': '记了。'}] * 5)[0], '清单上还没做的|没有动过')

    def test_other_work_asked_after_gets_no_list(self):
        for said, hers in (('样本存好了吗', '存好了，在冰箱第二层。'), ('昨晚的数据记了没', '记了，在本子上。'), ('论文写好了没', '写好了，还差校对。')):
            self.assertEqual(self.after([self.ADDED], said, [{'content': hers}] * 5)[0], hers, said)

    def test_asked_about_a_reminder_the_reminders_are_shown(self):
        told = self.after([self.ADDED, self.RINGS], '还书的提醒设好了吧', [{'content': '设好了，八点。'}] * 5)[0]
        self.assertIn('（设着的提醒：15:00 开会。）', told); self.assertNotIn('没有改成', told)

    def test_no_reminder_at_all_is_told(self):
        told = self.after([self.ADDED], '记好了吧', [{'content': '还书加进去了，提醒也设好了。'}] * 5)[0]
        self.assertIn('（清单上还没做的：还书。）（设着的提醒：没有。）', told)

    def test_asking_is_not_a_request(self):
        for said in ('还书加进清单了没', '记好了吧', '买菜划掉了吗', '你帮我加上了吗'):
            self.assertTrue(todo.asks_whether_done(said), said)
        for said in ('把买菜删了吧', '闹钟关了吧', '买菜划掉了吧', '帮我记上了吧', '加一条还书', '还书加上吧'):
            self.assertFalse(todo.asks_whether_done(said), said)

    def test_left_out_and_added_however_put(self):
        for said, hers in (('购物清单里还有啥', '没有了，歇着吧。'), ('看一眼清单，还差啥', '没有了。'), ('清单还剩几条', '两件：还书和取快递。')):
            self.assertIn('（清单上还没做的：还书。）', self.after([self.ADDED], said, [{'content': hers}] * 5)[0], said)
        self.assertEqual(self.after([self.ADDED], '实验还有哪些步骤没做', [{'content': '离心和染色。'}] * 5)[0], '离心和染色。')
        self.assertEqual(self.after([self.ADDED], '列购物清单有什么用', [{'content': '少买些用不上的。'}] * 5)[0], '少买些用不上的。')

    def test_other_questions_get_no_list(self):
        for rounds, said, hers in (([self.ADDED], '试剂清单里有几样', '七样，都在柜子里。'),
                                   ([self.RINGS], '提醒设好了吗', '设好了，三点。')):
            self.assertEqual(self.after(rounds, said, [{'content': hers}] * 5)[0], hers, said)

    def test_asked_for_one_the_rest_is_not_read_out(self):
        looked = lambda *a: AnyVerb.looked(self, *a, seed=(('喝水', '16:00'), ('吃药', '21:00')))[0]
        for said, hers in (('看看闹钟，最晚一个是几点', '晚上九点。'), ('看看提醒，下一个是什么', '喝水，下午四点。')):
            self.assertEqual(looked(said, hers), hers)
        for said, hers in (('看看闹钟，最晚一个是几点', '一个都没有。'), ('看看下个月有哪些提醒', '喝水。')):
            self.assertIn('21:00 吃药', looked(said, hers), said)

    def test_what_to_remind_of_is_still_asked(self):
        args = dict(action='add', text='提醒', at='15:00')
        for said in ('下午三点提醒我一声', '下午三点提醒一下我吧', '过再提醒我一声，十分钟以后'):
            self.assertIn('要提醒什么事', todo_intent.reminder_missing(args, [said]), said)
        for said in ('下午三点提醒我安排', '下午三点提醒我补写记录', '下午三点提醒我登记'):
            self.assertEqual(todo_intent.reminder_missing(args, [said]), '', said)

    def test_no_name_is_defined_twice(self):
        for module in (todo, todo_intent):
            with open(module.__file__, encoding='utf8') as source:
                names = re.findall(r'^(?:def |class )?(\w+)(?= *=|\()', source.read(), re.M)
            self.assertEqual([n for n in set(names) if names.count(n) > 1], [], module.__name__)

    def test_set_up_is_no_thing(self):
        for hers in ('已为你设置下午三点的提醒。', '已为您创建下午三点的提醒。'):
            self.assertEqual(self.after([self.RINGS], '谢谢', [{'content': hers}] * 5)[0], hers)

    def test_nothing_done_is_no_look(self):
        for said in ('我今天什么都没做成', '一整天什么也没做成', '今天又什么都没完成', '今天什么都没做，好废', '这周啥也没干，心里慌',
                     '我什么事都没办成', '今天没有什么要做的', '他什么都没做，我就生气了'):
            self.assertFalse(todo.is_list_turn(said, [], [{'id': 'A', 'text': '还书'}]), said)
            self.assertEqual(self.after([self.ADDED], said, [{'content': '那就歇一天。'}] * 5)[0], '那就歇一天。', said)
        for said in ('今天还剩什么没做', '还有什么没做完', '还有啥没办', '哪些还没做', '今天要做的还有什么', '有没有什么没做的', '看看有没有啥没办'):
            self.assertTrue(todo.is_list_turn(said, [], [{'id': 'A', 'text': '还书'}]), said)
            self.assertIn('还书', self.after([self.ADDED], said, [{'content': '没有了。'}] * 5)[0], said)

    def test_all_there_already_may_be_said(self):
        for said in ('还书和寄信你都记着吧', '还书和寄信你都记着吗'):
            for hers in ('都在清单里。', '记着，都在清单里。'):
                self.assertEqual(self.after([self.BOTH], said, [{'content': hers}] * 5)[0], hers, (said, hers))
                self.assertNotEqual(self.after([self.ADDED], said, [{'content': hers}] * 5)[0], hers, (said, hers))

    def test_asked_whether_both_are_noted(self):
        for said in ('还书和寄信都记了吗', '还书和寄信都加进清单了没'):
            told, _ = self.after([self.ADDED], said, [{'content': '都在清单里。'}] * 5)
            self.assertRegex(told, '没有(?:改动|动过|记|改)|还没做的：还书。', said)
            self.assertEqual(self.after([self.BOTH], said, [{'content': '都在清单里。'}] * 5)[0], '都在清单里。', said)
            self.assertNotEqual(self.after([], said, [{'content': '都在清单里。'}] * 5)[0], '都在清单里。', said)

    def test_said_in_other_words_with_nothing_noted(self):
        for hers in ('已登记。', '已经帮你排进去了。', '单子上添了一笔。', '清洁剂和海绵都在单子上。'):
            for rounds in ([], [self.ADDED]):
                self.assertNotEqual(self.after(rounds, '洗洁精家里也见底了', [{'content': hers}] * 5)[0], hers, (len(rounds), hers))
        for hers in ('两样都列好了。', '还书和寄信都在单子上。'):
            self.assertNotEqual(self.after([self.ADDED], '还书以外还得寄信', [{'content': hers}] * 5)[0], hers, hers)
        for hers in ('账单子上写着呢，三十二块。', '菜单子上有这道汤。'):
            self.assertEqual(self.after([self.ADDED], '晚饭吃了什么', [{'content': hers}] * 5)[0], hers, hers)

    def test_each_hour_she_will_call_at(self):
        hers = '三点开会，四点接孩子，到点都叫你。'
        self.assertNotEqual(self.after([self.RINGS], '三点开会，四点还要接孩子', [{'content': hers}] * 5)[0], hers)

    def test_that_line_copied_by_her_is_taken_out(self):
        for line in ('（清单上还没做的：买菜、还书。）', '（设着的提醒：今天 15:00 开会。）'):
            self.assertEqual(todo.own_words('还有两件。\n\n' + line), '还有两件。')
        self.assertEqual(todo.own_words('还有两件（买菜、还书）。'), '还有两件（买菜、还书）。')


class DayAndFile(Ask):
    """第 212 轮测试第三十三次：日期是事情内容的一部分时被改错；改期被拒；没写成文件却说存好了。"""
    def noted(self, said, text, date=''):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p, placed = Planner(tmp.name, Clock('2026-12-24 09:00:00')), []
        todo.run_todo(p, {'action': 'add', 'items': [{'text': text, 'date': date}]}, said, (), placed)
        return [t['date'][5:] for t in p.open_tasks()], bool(placed)

    def test_a_day_inside_the_thing_moves_nothing(self):
        for said, text in (('记一下买5号电池', '买5号电池'), ('清单加上给2号柜补货', '给2号柜补货'), ('清单加一条：回周一那封邮件', '回周一那封邮件'), ('记一下寄明天到期的材料', '寄明天到期的材料'),
                           ('记一下写后天的发言稿', '写后天的发言稿'), ('下午三点提醒我抢明天的票', '抢明天的票')):
            for date in ('2026-12-24', ''):
                self.assertEqual(self.noted(said, text, date), (['12-24'], True), said)      # and he is shown the day

    def test_the_day_that_opens_his_request_is_the_day(self):
        for said, text, day in (('清单加上周一买5号电池', '买5号电池', '12-28'), ('记一下明天的考试', '考试', '12-25'), ('记一下30号的家长会', '家长会', '12-30'), ('28号续保险，帮我记着', '续保险', '12-28')):
            self.assertEqual(self.noted(said, text, '2026-12-24'), ([day], True), said)
            self.assertEqual(self.noted(said, text, '2026-' + day), ([day], False), said)

    def test_moved_to_another_day(self):
        for said, date, moved in (('原来说周五还书，挪到下周一吧', '2026-12-28', True), ('周五还书那条改到周六', '2026-12-26', True), ('还书改到周六', '2026-12-30', False)):
            tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
            p = Planner(tmp.name, Clock('2026-12-24 09:00:00')); i = p.add_task('还书', '2026-12-25')['id']
            todo.run_todo(p, {'action': 'edit', 'id': i, 'date': date}, said)
            self.assertEqual(p.open_tasks()[0]['date'], date if moved else '2026-12-25', said)

    def test_a_reminder_shows_the_day_it_was_given(self):
        ring = lambda date: self.call('remind', action='add', text='去3号门取外卖', at='20:00', repeat='once', date=date)
        told, _ = self.ask('晚上八点提醒我去3号门取外卖', [ring('2026-12-24')] + [{'content': '好，八点叫你。'}] * 3)
        self.assertEqual([r['date'] for r in self.p.reminders()], ['2026-12-24']); self.assertIn('12月24日 周四', told)
        told, _ = self.ask('晚上八点提醒我去3号门取外卖', [ring('2027-01-03')] + [{'content': '好，八点叫你。'}] * 3)
        self.assertIn('2027年1月3日', told)

    def test_no_file_no_saved(self):
        for said, hers in (('把这两道菜整理成表格，存成 cai.md', '整理好了，已存成 cai.md。'), ('帮我写个采购单存成 buy.txt', '写好了，文件已保存为 buy.txt。')):
            told, _ = self.ask(said, [{'content': hers}] * 6); self.assertIn('还没有写成', told)
        with tempfile.TemporaryDirectory() as d:
            for name in ('成绩.xlsx', '第1周.md', 'a b.txt'):
                open(os.path.join(d, name), 'w').close()
            for text, want in (('做好了，放在成绩.xlsx。', ''), ('表格已经做好了见成绩.xlsx。', ''), ('已存成第1周.md。', ''), ('已保存为 a b.txt。', ''), ('已存成第2周.md。', '第2周.md')):
                self.assertEqual(todo.not_there(text, '', [], todo.file_exists(d, '')), want, text)
        exists = lambda name: name == 'a.md'
        for text, said, earlier, want in (('已存成 a.md。', '', [], ''), ('已存成 b.md。', '', [], 'b.md'), ('存好了，已经保存。', '存好了吗', ['整理一下，存成 b.md'], 'b.md'),
                                          ('b.md 还没有存。', '', [], ''), ('在菜单里另存，就存到 b.csv 里了。', '怎么保存 b.csv', [], ''), ('存好了就行。', '我把论文存成了 b.docx', [], '')):
            self.assertEqual(todo.not_there(text, said, earlier, exists), want, text)

    def test_a_file_that_is_there_or_was_never_claimed_is_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            work, far = os.path.join(d, 'work'), os.path.join(d, 'other', '深 层')
            for folder in (os.path.join(work, '一', '二', '三', '四', '五'), far):
                os.makedirs(folder)
            for path in (os.path.join(work, '一', '二', '三', '四', '五', '深.txt'), os.path.join(work, 'v1.2.md'), os.path.join(work, '菜单.md'), os.path.join(far, '远.md')):
                open(path, 'w').close()
            for said, text, tool, want in (
                    ('存到一/二/三/四/五/深.txt', '已保存为 深.txt。', '', ''), ('存 v1.2.md', '已存成 v1.2.md。', '', ''),
                    ('存到那边', '存好了，远.md。', '已写入 ' + os.path.join(far, '远.md'), ''),
                    ('把 a.txt 转成菜单.md', 'a.txt 的内容已经写进菜单.md。', '', ''),
                    ('帮我看看 utils.py', 'utils.py 里写了三个函数。', '', ''), ('解释下这段代码', '它把结果写到 out.txt，然后退出。', '', ''),
                    ('把菜单.md转存成 b.md', '菜单.md已经存成 b.md。', '', 'b.md'),
                    ('整理成表格，存成 cai.md', '名为 cai.md，存放在当前目录下。', '', 'cai.md')):
                self.assertEqual(todo.not_there(text, said, [], todo.file_exists(work, '\n'.join((said, tool, text)))), want, text)


class SavedMovedListed(Ask):
    """第 212 轮测试第三十四次：给代码被当成说文件存好了；「换成周六」空口；贴出假清单。"""
    CODE = '```python\nimport csv\nopen("out.csv", "w")\nprint("已保存到 out.csv")\n```\n'

    def test_code_and_explanations_claim_no_file(self):
        code = self.CODE
        for said, hers in (
                ('写一段 python 把列表存成 csv', code + '列表换成你自己的。'), ('写一段 python 把列表存成 csv', code + '跑完，结果存在 out.csv 里。'),
                ('给我写个爬虫脚本', code + '把上面这段存成 spider.py，再运行。'), ('给我写个爬虫脚本', '写好了。\n' + code + '保存为 spider.py，在终端运行就行。'),
                ('给我写个爬虫脚本', code + '运行之后，数据就已经写进 out.csv 了。'), ('帮我写个网页', '```html\n<p>hi</p>\n```\n存成 index.html，双击就能打开。'),
                ('requirements.txt 是干嘛的', '依赖都写在 requirements.txt 里，装的时候照着读。'), ('vscode 的设置存在哪', '用户设置存在 settings.json 里。'),
                ('这段代码会生成什么文件', '会生成 result.xlsx，就在脚本旁边。'), ('git 忽略文件怎么弄', '新建一个 a.txt，把目录名写进 a.txt 里。')):
            self.assertEqual(todo.not_there(hers, said, [], lambda name: False), '', hers)
        told, model = self.ask('写一段 python 把列表存成 csv', [{'content': code + '跑完，结果存在 out.csv 里。'}])
        self.assertNotIn('还没有写成', told); self.assertEqual(model.call_count, 1)

    def test_a_claim_is_still_held_against_the_disk(self):
        for said, hers, want in (
                ('导出成 excel 旅行.xlsx', '已导出到 旅行.xlsx。', '旅行.xlsx'), ('写个爬虫，存成 spider.py', self.CODE + '已经存成 spider.py。', 'spider.py'),
                ('写个爬虫，存成 spider.py', '写好了，保存为 spider.py。', 'spider.py'), ('把周报另存为 周报2.docx', '另存为 周报2.docx 了。', '周报2.docx'),
                ('做个 PPT 叫 汇报.pptx', '汇报.pptx 已经做好了。', '汇报.pptx'), ('整理成表格，存成 cai.md', '名为 cai.md，存放在当前目录下。', 'cai.md'),
                ('帮我把这段话保存到 note.txt', '已保存。', 'note.txt'), ('帮我建个 todo.txt', '建好了。', 'todo.txt')):
            self.assertEqual(todo.not_there(hers, said, [], lambda name: False), want, hers)

    def plan(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p = Planner(tmp.name, Clock('2026-12-24 09:00:00')); p.add_task('还书', '2026-12-25')
        return p

    def test_moved_in_words_only(self):
        for said, hers in (('还书换到周日', '好，还书换到周日了。'), ('把还书换到下周一', '换好了。'), ('还书换成周六', '换好了，周六还书。'),
                           ('还书还是周六去吧', '好，还书改到周六了。'), ('周五去不了，还书换一天，周六', '行，已经换到周六。'),
                           ('明天还书来不及了，后天吧，帮我改一下', '改好了，还书放到后天。'), ('取快递那条别放周日了，换成周六', '好的，取快递改到周六了。')):
            told, _ = self.ask(said, [{'content': hers}] * 6, planner=self.plan())
            self.assertIn('没有改成', told, said)
        for said, hers in (('那条裙子换成周五穿合适吗', '周五穿正好。'), ('会议室换到三楼了', '三楼安静。'), ('把代码里的列表换成字典', '换成字典，查找更快。'), ('周末去爬山还是换成看展好', '看展。天冷。'), ('这件衣服换成蓝色好看吗', '蓝色沉一些，好看。')):
            told, model = self.ask(said, [{'content': hers}] * 6, planner=self.plan())
            self.assertEqual((told.strip(), model.call_count), (hers, 1), said)

    def test_another_item_is_not_renamed_and_a_move_needs_its_day(self):
        for said, args, want in (
                ('买菜换成周六', {'text': '买菜'}, ('还书', '2026-12-25')), ('买菜换成周六', {'text': '买菜', 'date': '2026-12-26'}, ('还书', '2026-12-25')),
                ('还书换成周六', {'text': '还书'}, ('还书', '2026-12-25')), ('还书换成周六', {'date': '2026-12-26'}, ('还书', '2026-12-26')),
                ('还书改成买菜', {'text': '买菜'}, ('买菜', '2026-12-25')), ('改成去图书馆还书', {'text': '去图书馆还书'}, ('去图书馆还书', '2026-12-25')),
                ('第一条改成买菜', {'text': '买菜'}, ('买菜', '2026-12-25'))):
            p = self.plan()
            todo.run_todo(p, dict(args, action='edit', id=p.open_tasks()[0]['id']), said)
            self.assertEqual((p.open_tasks()[0]['text'], p.open_tasks()[0]['date']), want, said)

    def test_moved_to_a_day_his_words_do_not_settle_shows_the_day(self):
        p = self.plan(); i = p.open_tasks()[0]['id']
        told, _ = self.ask('明天还书来不及了，后天吧，帮我改一下', [self.call('todo', action='edit', id=i, date='2026-12-25')] + [{'content': '嗯，好了。'}] * 3, planner=p)
        self.assertIn('日期记在12月25日 周五', told)
        told, _ = self.ask('还书改到周日', [self.call('todo', action='edit', id=i, date='2026-12-27')] + [{'content': '改好了。'}] * 3, planner=p)
        self.assertEqual((told, p.open_tasks()[0]['date']), ('改好了。', '2026-12-27'))

    def test_a_list_she_made_up(self):
        made_up = ('现在的清单：\n今日任务是空的\n之后的：\n1. 还书（2026-12-25）\n2. 去取快递（2026-12-22）', '清单上有：还书、去取快递。',
                   '现在的清单：\n1. 还书（2026-12-25）\n2. 去取快递（2026-12-25）', '现在的清单：\n1. 还书\n2. 去取快递')
        for hers in made_up:
            told, _ = self.ask('记一下周五去取快递', [{'content': hers}] * 6, planner=self.plan())
            self.assertIn('还没有记下', told, hers)
            told, _ = self.ask('清单上有什么', [{'content': hers}] * 6, planner=self.plan())
            self.assertIn('（清单上还没做的：还书。）', told, hers)
        for said, hers in (('清单上有什么', '现在的清单：\n1. 还书（2026-12-25）'), ('清单上有什么', '清单上有还书。'),
                           ('帮我列个出行清单', '你的清单：\n1. 充电器\n2. 牙刷'), ('番茄牛腩要买什么', '购物清单：\n1. 番茄\n2. 牛腩')):
            told, _ = self.ask(said, [{'content': hers}] * 6, planner=self.plan())
            self.assertEqual(told.strip(), hers, said)


class LastRound(Ask):
    """第 212 轮规划第十八次：DeepSeek 实测的 4 处，和「存好了吗」。"""
    OUTING = [{'role': 'user', 'content': '周日要陪妈妈去逛街，记一下'}, {'role': 'assistant', 'content': '记在周日了，没有加提醒。'}]
    PLAN = [{'role': 'user', 'content': '最近要复习、要搬家，怎么安排比较好'}, {'role': 'assistant', 'content': '复习放零碎时间，搬家集中一两天。'}]

    def test_the_last_clause_calls_it_off(self):
        tasks = [{'id': 't1', 'text': '陪妈妈逛街', 'date': '2026-12-27'}]
        turn = lambda s: todo.is_list_turn(s, [*self.OUTING, {'role': 'user', 'content': s}], tasks)
        for s in ('算了不去了，这条取消吧', '算了不去了，删掉吧', '计划变了，把这条去掉', '不去了，把它删了'):
            self.assertTrue(turn(s), s)
        for s in ('算了，不去了', '不去了，帮我把 a.txt 删掉', '刚看到，演唱会取消了', '手机里的照片，要删掉吗'):
            self.assertFalse(turn(s), s)

    def test_called_off_in_words_only_is_not_let_out(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            p = Planner(d, Clock('2026-12-26 09:00:00'))
            p.add_task('陪妈妈逛街', date='2026-12-27')
            out, _ = self.ask('算了不去了，这条取消吧', [{'content': '好，周日的取消了。'}] * 4, list(self.OUTING), p)
            self.assertNotIn('周日的取消了', out)

    def test_agreed_and_told_to_note_it(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            p = Planner(d, Clock('2026-12-26 09:00:00'))
            out, _ = self.ask('行，就按你说的，记下来吧', [self.call('todo', action='add', items=[{'text': '复习'}, {'text': '搬家'}]),
                                                    {'content': '两条都记进清单了。'}], list(self.PLAN), p)
            self.assertEqual([t['text'] for t in p.open_tasks()], ['复习', '搬家'])
            self.assertEqual(out.strip(), '两条都记进清单了。')
        for s in ('好，我记下来了', '好，谢谢', '可以，就这么办'):
            self.assertFalse(todo.is_list_turn(s, [*self.PLAN, {'role': 'user', 'content': s}], []), s)

    def test_a_list_made_as_a_file_stands(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            said = '清单已经做好，存在 购物清单.xlsx 里，三样都在。'
            out, _ = self.ask('帮我列个购物清单，鸡蛋、牛奶、洗衣液', [self.call('make_xlsx', path='购物清单.xlsx', content='品名\n鸡蛋\n牛奶\n洗衣液'),
                                                     {'content': said}, {'content': '我没有动过。'}], [], Planner(d, Clock('2026-12-26 09:00:00')))
            self.assertEqual(out.strip(), said)
        self.assertFalse(todo.listed_in_file('列个清单，明天三点提醒我买菜'))

    def test_a_file_he_saved_himself(self):
        no = lambda n: False
        self.assertEqual(todo.not_there('报告.docx 已经存好了。', '昨天那份报告我已经存成 报告.docx 了，帮我想个标题', [], no), '')
        self.assertEqual(todo.not_there('报告.docx 已经存好了。', '帮我存成 报告.docx', [], no), '报告.docx')

    def test_told_what_is_on_the_disk(self):
        talk = [{'role': 'user', 'content': '存成 rename.py 吧'}, {'role': 'assistant', 'content': '存好了，rename.py。'}, {'role': 'user', 'content': '存好了吗'}]
        self.assertIn('rename.py', todo.saved_note('存好了吗', talk, lambda n: True))
        self.assertEqual(todo.saved_note('存好了吗', talk, lambda n: False), '')
        self.assertEqual(todo.saved_note('怎么运行它', talk, lambda n: True), '')


class NoBellSet(Ask):
    """第 212 轮测试第三十二次：任务记上了、提醒没设，她却说到点叫他；日期和他说的对不上。"""
    def add(self, **item):
        return self.call('todo', action='add', items=[item])

    def test_noted_but_nothing_will_ring(self):
        dentist, parcel = dict(text='看牙医', date='2026-12-27'), dict(text='拆快递', date='2026-12-24')
        for said, item, hers in (('帮我记着周日看牙医', dict(dentist, remind='20:00'), '已将看牙医的提醒设置为周日20:00。你可以在那时收到提醒。'),
                                 ('帮我记着周日看牙医', dict(dentist, remind='20:00'), '周日看牙医，记下了，晚上八点叫你。'),
                                 ('帮我记着周日看牙医', dentist, '记好了，到时候我会叫你。'),
                                 ('清单里加上拆快递', parcel, '加上了，提醒也设好了。'),
                                 ('清单里加上拆快递', parcel, '加上了，到点我喊你。')):
            told, model = self.ask(said, [self.add(**item)] + [{'content': hers}] * 5)
            self.assertIn('还没有设提醒', told, hers); self.assertEqual(model.call_count, 3, hers)
            self.assertEqual(len(self.p.open_tasks()), 1); self.assertFalse(self.p.open_tasks()[0].get('remind_at'))
        told, _ = self.ask('帮我记着周日看牙医', [self.add(**dentist), {'content': '记好了，到时候叫你。'}, {'content': '记下了。周日几点叫你？'}])
        self.assertEqual(told, '记下了。周日几点叫你？')

    def test_what_is_true_is_left_alone(self):
        for hers in ('周日看牙医，记下了。', '记下了。几点提醒你？', '记下了，还没设提醒。', '记下了。想要提醒就告诉我几点。', '记下了。要不要我到时候叫你？',
                     '记下了。提醒你一句，周日诊所人多。', '记下了。起床还是七点十分叫你。'):
            tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
            p = Planner(tmp.name, Clock('2026-12-24 09:00:00')); p.add_reminder('起床', '07:10', 'daily', [], '')
            self.assertEqual(self.ask('帮我记着周日看牙医', [self.add(text='看牙医', date='2026-12-27')] + [{'content': hers}] * 5, (), p)[0], hers)
        ring = self.call('remind', action='add', text='时间到了', at='15:00', date='2026-12-24', repeat='once')
        for hers in ('好，到点叫你。', '下午三点叫你。', '设好了，三点会响。'):
            self.assertEqual(self.ask('下午三点叫我', [ring] + [{'content': hers}] * 5)[0], hers)
        self.assertEqual(self.ask('周日看牙医，下午两点提醒我', [self.add(text='看牙医', date='2026-12-27', remind='14:00'), {'content': '周日下午两点叫你。'}])[0], '周日下午两点叫你。')

    def test_a_bell_and_an_hour_in_talk_ask_for_nothing(self):
        hers = '醒得早晚都算数。白天若困，午后睡二十分钟就够。'
        for said in ('昨晚闹钟定早了，五点就把我吵醒。', '周末终于不用闹钟，一觉睡到十点。', '我妈比闹钟还准，六点半准时掀我被子。',
                     '没有闹钟，今天八点就自己醒了。', '我一般不用闹钟，七点自己就醒。', '邻居家的闹钟六点就开始叫，真烦。'):
            self.assertFalse(todo.is_list_turn(said, [], []), said)
            told, model = self.ask(said, [{'content': hers}] * 5)
            self.assertEqual((told, model.call_count), (hers, 1), said)
        for said in ('闹钟六点半', '明早七点的闹钟，谢谢', '明早要赶车，闹钟五点半', '把闹钟关了，我要睡到十点', '明早七点把我吵醒',
                     '没设闹钟，帮我补一个七点的', '闹钟就定六点半吧，别早醒了', '明早八点闹钟，别让我睡过'):
            self.assertTrue(todo.is_list_turn(said, [], []), said)

    def test_talk_of_a_bell_he_put_off_keeps_her_words(self):
        hers = '按掉三次仍然起身，说明你本来就不打算继续躺下去。你要做的事如果不急，天亮后再做也一样。'
        for said in ('我把闹钟按掉三次，还是起来了。', '今天闹钟没响，迟到了', '我把闹钟按停又睡了十分钟，现在头疼'):
            told, model = self.ask(said, [{'content': hers}] * 5)
            self.assertEqual((told, model.call_count), (hers, 1), said)
        # Said without a tool, a promise still does not pass.
        self.assertNotEqual(self.ask('我把闹钟按掉三次，还是起来了。', [{'content': '记下了，明早七点叫你。'}] * 5)[0], '记下了，明早七点叫你。')

    def test_a_bell_held_up_for_comparison_asks_for_nothing(self):
        hers = '楼下动静不小，中午补二十分钟。'
        for said in ('楼下装修，七点多就开始响，比我闹钟还早', '我妈每天六点来敲门，比闹钟还早', '我妈每天六点给我打电话，比我闹钟还早',
                     '我妈每天六点给我打电话，比闹钟还早', '她每天六点就给我发消息，比我闹钟还早', '我家猫六点就来踩我，跟闹钟一样准'):
            self.assertFalse(todo.is_list_turn(said, [], []), said)
            told, model = self.ask(said, [{'content': hers}] * 5)
            self.assertEqual((told, model.call_count), (hers, 1), said)
        for said in ('帮我设个闹钟', '给我定个七点的闹钟', '开个七点的闹钟', '设个比平时早半小时的闹钟', '再定个闹钟，比我现在的闹钟早十分钟',
                     '把会议提醒和闹钟都取消', '我妈比闹钟还早，帮我把七点的闹钟关了', '从现在开始每天七点开闹钟'):
            self.assertTrue(todo.is_list_turn(said, [], []), said)

    def test_asked_at_what_hour_she_will_call_him(self):
        def planner():
            tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
            p = Planner(tmp.name, Clock('2026-12-24 09:00:00')); p.add_reminder('该交报告了。', '09:00', 'once', [], '2026-12-28'); return p
        for said in ('到时候是几点叫我来着？', '你什么时候提醒我？', '我定的几点的闹钟？', '你什么时候提醒我交报告？'):
            for hers in ('12 月 28 日，周一早上九点。', '是上午九点整，下周一，12 月 28 日。'):
                self.assertEqual(self.ask(said, [{'content': hers}] * 5, (), planner())[0], hers, said)
        self.assertIn('09:00', self.ask('你什么时候提醒我？', [{'content': '周一下午三点。'}] * 5, (), planner())[0], said)

    def test_asked_whether_she_will_call_him(self):
        def planner():
            tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
            p = Planner(tmp.name, Clock('2026-12-24 09:00:00')); p.add_reminder('起床', '07:10', 'daily', [], '')
            p.add_reminder('开会', '15:00', 'once', [], '2026-12-24'); p.add_task('还书'); return p
        for said, hers in (('三点那个会你会叫我吧', '会，三点叫你。'), ('到点你会喊我开会的吧', '会的，三点喊你。'), ('开会的时候你会提醒我吗', '会，三点提醒你。'),
                           ('明早你会叫我起床吗', '会，七点十分叫你。'), ('还书你确定记了', '确定，在清单上。')):
            self.assertEqual(self.ask(said, [{'content': hers}] * 5, (), planner())[0], hers, said)
        for said, hers in (('五点那个会你会叫我吧', '会，五点叫你。'), ('三点那个会你会叫我吧', '会，四点叫你。'), ('后天三点那个会你会叫我吧', '会，后天三点叫你。'),
                           ('把开会改到四点吧', '好，三点叫你。'), ('每天三点都会叫我开会吧', '会，每天三点叫你。'), ('寄信你确定记了', '确定，记了。')):
            self.assertNotEqual(self.ask(said, [{'content': hers}] * 5, (), planner())[0], hers, said)

    def test_the_day_he_said(self):
        fri, sun, next_fri = '2026-12-25', '2026-12-27', '2027-01-01'
        for said, date, written in (('帮我记着周五还书', '2026-12-29', fri), ('帮我记着周五还书', fri, fri), ('帮我记着周五还书', '', fri), ('帮我记着周五还书', next_fri, fri),
                                    ('下周五要还书，记一下', fri, next_fri), ('记下周五还书', next_fri, next_fri), ('记一下周五还书', next_fri, fri),
                                    ('记一下明天要还书', '2026-12-31', fri), ('记一下还书', '2026-12-30', '2026-12-30'), ('记一下28号还书', sun, '2026-12-28'),
                                    ('记一下1月3号还书', '2027-01-03', '2027-01-03'), ('周五还书，周日看牙医，都记上', sun, fri), ('每周五还书，记一下', '2026-12-24', '2026-12-24'),
                                    ('周五还书，提前一天记到清单里', '2026-12-24', '2026-12-24'), ('记一下周末还书', '2026-12-26', '2026-12-26'), ('记一下周末还书', '2026-12-30', None),
                                    ('以后天天还书，记一下', '2026-12-24', '2026-12-24'), ('周一到周五找一天还书，记一下', '2026-12-30', '2026-12-30'),
                                    ('记一下今晚十二点还书', fri, fri), ('上周五该还书的，记一下', '2026-12-24', '2026-12-24'), ('周日我去图书馆，记一下还书', '2026-12-30', None)):
            tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
            p = Planner(tmp.name, Clock('2026-12-24 09:00:00'))
            result = todo.run_todo(p, {'action': 'add', 'items': [{'text': '还书', 'date': date}]}, said)
            self.assertEqual([t['date'] for t in p.open_tasks()], [written] if written else [], (said, date, result))
        self.assertIn('2026-12-27（周日）', result)
        # The hour comes a message later: the day is still the one he gave, for the bell too.
        todo.run_todo(p, {'action': 'add', 'items': [{'text': '寄信', 'date': '2026-12-29', 'remind': '2026-12-29 20:00'}]}, '晚上八点', ['周五提醒我寄信', '晚上八点'])
        self.assertEqual([(t['date'], t['remind_at']) for t in p.open_tasks()], [(fri, fri + ' 20:00')])
        p.add_task('交表', fri); i = [t['id'] for t in p.open_tasks() if t['text'] == '交表'][0]
        self.assertIn('没有改', todo.run_todo(p, {'action': 'edit', 'id': i, 'date': '2026-12-29'}, '周五交表改到周日'))
        self.assertIn('改好了', todo.run_todo(p, {'action': 'edit', 'id': i, 'date': sun}, '周五交表改到周日'))

    def test_a_reminder_on_the_day_he_said(self):
        for more in ({'date': '2026-12-29'}, {}):
            ring = self.call('remind', action='add', text='开会', at='15:00', repeat='once', **more)
            told, _ = self.ask('周五下午三点叫我开会', [ring, {'content': '周五下午三点叫你。'}])
            self.assertEqual((told, [r['date'] for r in self.p.reminders()]), ('周五下午三点叫你。', ['2026-12-25']))
        ring = lambda date: self.call('remind', action='add', text='时间到了', at='15:00', repeat='once', date=date)
        told, _ = self.ask('周五下午三点叫我', [ring('2026-12-29'), ring('2026-12-25'), {'content': '周五下午三点叫你。'}])
        self.assertEqual((told, [r['date'] for r in self.p.reminders()]), ('周五下午三点叫你。', ['2026-12-25']))


if __name__ == '__main__':
    unittest.main()
