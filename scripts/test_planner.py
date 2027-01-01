"""Tasks and reminders (user decisions of 2026-12-22)."""
import datetime
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import agent_permissions
import agent_server as agent
import reminder_popup
import todo
from planner import Planner


class Clock:
    def __init__(self, text): self.set(text)
    def set(self, text): self.value = datetime.datetime.strptime(text, '%Y-%m-%d %H:%M:%S')
    def go(self, **delta): self.value += datetime.timedelta(**delta)
    def __call__(self): return self.value


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.clock = Clock('2026-12-22 09:00:00')           # a Tuesday
        self.p = Planner(self.tmp.name, self.clock)

    def texts(self, alerts): return [a['text'] for a in alerts]


class Tasks(Base):
    def test_tick_edit_delete_and_survive_restart(self):
        a = self.p.add_task('交报告'); self.p.add_task('买牛奶')
        self.p.change_task(a['id'], done=True)
        again = Planner(self.tmp.name, self.clock)
        self.assertEqual([(t['text'], t['done']) for t in again.view()['today']], [('买牛奶', False), ('交报告', True)])
        again.change_task(a['id'], done=False, text='交实验报告'); again.delete_task(again.tasks()[1]['id'])
        self.assertEqual([t['text'] for t in self.p.open_tasks()], ['交实验报告'])

    def test_unfinished_stays_finished_leaves(self):
        self.p.add_task('没做完'); b = self.p.add_task('做完的'); self.p.change_task(b['id'], done=True)
        self.p.add_task('明天的', '2026-12-23')
        self.assertEqual([t['text'] for t in self.p.view()['later']], ['明天的'])
        self.clock.go(days=1)
        self.assertEqual([(t['text'], t['left_from']) for t in self.p.view()['today']], [('没做完', '2026-12-22'), ('明天的', '')])

    def test_bad_input_changes_nothing(self):
        self.p.add_task('交报告')
        for call in (lambda: self.p.add_task(' '), lambda: self.p.add_task('交报告'), lambda: self.p.add_task('x', remind='8:00'),
                     lambda: self.p.add_task('x', remind='晚上'), lambda: self.p.add_task('x', '下周'), lambda: self.p.delete_task('t0')):
            with self.assertRaises(ValueError): call()
        self.assertEqual(len(self.p.tasks()), 1)

    def test_unreadable_file_is_kept(self):
        Path(self.p.task_file).write_text('{坏', encoding='utf-8')
        self.p.add_task('新的')
        self.assertEqual(Path(self.p.task_file + '.损坏').read_text(encoding='utf-8'), '{坏')


class Reminders(Base):
    def ring(self, until, step=5):
        """Run the clock like the server loop; returns [(time, text, missed)]."""
        out, end = [], datetime.datetime.strptime(until, '%Y-%m-%d %H:%M:%S')
        while self.clock.value < end:
            self.clock.go(seconds=step)
            out += [(self.clock.value.strftime('%d %H:%M'), a['text'], a['missed']) for a in self.p.tick()]
        return out

    def test_every_repeat_rings_on_time_and_once(self):
        self.p.add_reminder('天天', '10:00', 'daily', [], ''); self.p.add_reminder('工作日', '10:01', 'weekdays', [], '')
        self.p.add_reminder('周四', '10:02', 'weekly', [4], ''); self.p.add_reminder('一次', '10:03', 'once', [], '')
        self.p.add_task('任务', remind='10:04')
        got = self.ring('2026-12-28 11:00:00', 20)
        self.assertFalse([g for g in got if g[2]])
        days = lambda text: [g[0] for g in got if g[1] == text]
        self.assertEqual(days('天天'), ['%d 10:00' % d for d in range(22, 29)])
        self.assertEqual(days('工作日'), ['%d 10:01' % d for d in (22, 23, 24, 25, 28)])
        self.assertEqual((days('周四'), days('一次'), days('任务')), (['24 10:02'], ['22 10:03'], ['22 10:04']))

    def test_missed_while_off_is_reported_once(self):
        self.p.add_reminder('天天', '10:00', 'daily', [], ''); self.p.add_task('任务', remind='11:00')
        self.clock.go(days=3)
        late = Planner(self.tmp.name, self.clock)
        self.assertEqual([(a['text'], a['missed'], a['voice'], a['due']) for a in late.tick()],
                         [('任务', True, False, '2026-12-22 11:00'), ('天天', True, False, '2026-12-24 10:00')])
        self.assertEqual(late.tick(), []); self.assertEqual(len(late.open_alerts()), 2)

    def test_adding_after_the_time_is_not_a_miss(self):
        self.p.add_reminder('早起', '07:00', 'daily', [], '')
        self.assertEqual(self.p.tick(), [])
        self.assertEqual(self.p.add_reminder('一次', '07:00', 'once', [], '')['date'], '2026-12-23')
        with self.assertRaises(ValueError): self.p.add_reminder('x', '07:00', 'once', [], '2026-12-22')

    def test_snooze_rings_again_then_done_stops_it(self):
        t = self.p.add_task('任务', remind='10:00'); self.ring('2026-12-22 10:00:30')
        self.p.answer(self.p.open_alerts()[0]['id'], 'snooze', 10)
        self.assertEqual(self.p.open_alerts(), [])
        self.assertEqual([g[0] for g in self.ring('2026-12-22 11:00:00')], ['22 10:11'])
        self.p.answer(self.p.open_alerts()[0]['id'], 'snooze', 30)
        self.p.change_task(t['id'], done=True)
        self.assertEqual(self.ring('2026-12-22 13:00:00'), [])
        with self.assertRaises(ValueError): self.p.answer('a0', 'done')

    def test_snoozed_past_a_shutdown_is_reported(self):
        self.p.add_task('任务', remind='10:00'); self.ring('2026-12-22 10:00:30')
        self.p.answer(self.p.open_alerts()[0]['id'], 'snooze', 10); self.clock.go(hours=5)
        self.assertEqual([a['missed'] for a in self.p.tick()], [True])

    def test_popup_answers(self):
        self.p.add_task('任务', remind='10:00'); self.p.add_reminder('喝水', '10:00', 'daily', [], ''); self.ring('2026-12-22 10:00:30')
        task, water = self.p.open_alerts()
        with self.assertRaises(ValueError): self.p.answer(water['id'], 'done')
        with self.assertRaises(ValueError): self.p.answer(water['id'], 'snooze', 7)
        self.p.answer(task['id'], 'done'); self.p.answer(water['id'], 'dismiss')
        self.assertEqual(self.p.open_alerts(), []); self.assertTrue(self.p.tasks()[0]['done'])

    def test_changing_the_task_changes_its_reminder(self):
        t = self.p.add_task('旧名', remind='10:00')
        self.p.change_task(t['id'], text='新名', remind='10:30')
        self.assertEqual([g[:2] for g in self.ring('2026-12-22 11:00:00')], [('22 10:30', '新名')])
        self.p.change_task(t['id'], text='再改'); self.assertEqual(self.texts(self.p.open_alerts()), ['再改'])
        u = self.p.add_task('要删', remind='12:00'); self.p.delete_task(u['id'])
        v = self.p.add_task('取消提醒', remind='12:00'); self.p.change_task(v['id'], remind='')
        self.assertEqual(self.ring('2026-12-22 12:30:00'), [])

    def test_unticking_does_not_ring_an_old_reminder(self):
        t = self.p.add_task('任务', remind='10:00'); self.p.change_task(t['id'], done=True)
        self.clock.go(hours=3); self.p.change_task(t['id'], done=False)
        self.assertEqual(self.p.tick(), [])

    def test_paused_reminder_is_silent_and_resuming_is_not_a_miss(self):
        r = self.p.add_reminder('喝水', '10:00', 'daily', [], ''); self.p.toggle_reminder(r['id'])
        self.assertEqual(self.ring('2026-12-22 12:00:00', 20), [])
        self.p.toggle_reminder(r['id']); self.assertEqual(self.p.tick(), [])

    def test_speech_is_asked_for_ahead(self):
        self.p.add_task('任务', remind='09:02'); self.p.add_reminder('喝水', '09:30', 'daily', [], '')
        self.assertEqual(self.p.upcoming(150), ['任务'])


class Conversation(Base):
    PLAN = [{'role': 'user', 'content': '帮我安排今天的时间，下午要写报告'}, {'role': 'assistant', 'content': '14:00 写报告。这样行不行？'}]

    def turn(self, text, history=()):
        return todo.is_list_turn(text, [*history, {'role': 'user', 'content': text}], self.p.open_tasks())

    def test_which_messages_touch_the_list(self):
        self.p.add_task('交实验报告')
        for text in ('把买牛奶加到今天的任务里', '下午三点提醒我开会', '每天晚上11点叫我睡觉', '我今天还有哪些任务', '实验报告写完了', '取消喝水的提醒', '清单里删掉牛奶'):
            self.assertTrue(self.turn(text), text)
        for text in ('可以', '今天天气真好', '你完成过什么实验', '帮我写一份购物清单', '谢谢你提醒', '晚安'):
            self.assertFalse(self.turn(text), text)

    def test_agreeing_to_a_plan(self):
        for text in ('帮我安排今天的时间，先看看我的习惯', '帮我规划一下明天', '今天下午帮我安排一下'):
            self.assertTrue(todo.is_plan_request(text), text)
        for text in ('你今天有什么安排', '做一份规划表 excel', '怎么安排时间比较好'):
            self.assertFalse(todo.is_plan_request(text), text)
        for text in ('可以', '好的，就这样', '行，第一条八点提醒我'):
            self.assertTrue(self.turn(text, self.PLAN), text)
        for text in ('不行，太早了', '先不放', '为什么是两点'):
            self.assertFalse(self.turn(text, self.PLAN), text)

    def test_the_two_user_rules_are_enforced(self):
        self.assertIn('还没加', todo.run_todo(self.p, {'action': 'add', 'items': [{'text': 'x'}]}, '帮我安排今天的时间'))
        self.assertEqual(self.p.tasks(), [])
        self.assertIn('没有设提醒', todo.run_todo(self.p, {'action': 'add', 'items': [{'text': '写报告', 'remind': '14:00'}]}, '可以', ['可以']))
        self.assertIn('没有要求', todo.run_todo(self.p, {'action': 'edit', 'id': self.p.tasks()[0]['id'], 'remind': '14:00'}, '改一下'))
        self.assertIn('14:00 提醒', todo.run_todo(self.p, {'action': 'add', 'items': [{'text': '14:00 开会', 'remind': '14:00'}]}, '开会那条提醒我'))

    def test_tool_edits(self):
        todo.run_todo(self.p, {'action': 'add', 'text': '写报告', 'remind': '14:00'}, '提醒我')
        i = self.p.tasks()[0]['id']
        todo.run_todo(self.p, {'action': 'edit', 'id': '[%s]' % i, 'text': '写周报', 'remind': 'none'}, '取消提醒')
        self.assertEqual((self.p.tasks()[0]['text'], self.p.tasks()[0]['remind_at']), ('写周报', ''))
        self.assertIn('已完成', todo.run_todo(self.p, {'action': 'done', 'id': i}, '周报写完了'))
        self.assertIn('[工具出错]', todo.run_todo(self.p, {'action': 'done', 'id': 't0'}))


class Server(Base):
    def setUp(self):
        super().setUp()
        for target, value in (('PLANNER', self.p), ('PERMISSIONS', agent_permissions.PermissionStore(Path(self.tmp.name) / 'perm.json'))):
            p = patch.object(agent, target, value); p.start(); self.addCleanup(p.stop)
        root = self.tmp.name

        class Handler(agent.Handler):
            cfg = {'model': 'test', 'ollama': 'http://unused', 'workdir': root}
            def log_message(self, *args): pass
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close); self.addCleanup(self.server.shutdown)

    def http(self, path, body=None):
        request = urllib.request.Request('http://127.0.0.1:%d%s' % (self.server.server_port, path),
                                         data=json.dumps(body).encode() if body else None, headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=20) as r: return r.status, r.read().decode()
        except urllib.error.HTTPError as e: return e.code, e.read().decode()

    def chat(self, messages, replies, route=None):
        with patch.object(agent, 'model_chat', side_effect=replies) as model, patch.object(agent, 'route_turn', return_value=route):
            code, body = self.http('/api/agent', {'messages': messages, 'request_id': 'plan-12345'})
        return model, [json.loads(line) for line in body.splitlines()]

    def test_api(self):
        code, body = self.http('/api/tasks', {'action': 'add', 'text': '交报告', 'remind': '2026-12-22T09:30'})
        task = json.loads(body)['today'][0]; self.assertEqual((code, task['remind_at']), (200, '2026-12-22 09:30'))
        self.assertEqual(self.http('/api/tasks', {'action': 'add', 'text': ''})[0], 400)
        self.clock.set('2026-12-22 09:30:05'); self.p.tick()
        alert = json.loads(self.http('/api/alerts')[1])['alerts'][0]
        self.assertEqual(json.loads(self.http('/api/alerts', {'id': alert['id'], 'action': 'done'})[1]), {'alerts': []})
        self.assertTrue(json.loads(self.http('/api/tasks')[1])['today'][0]['done'])
        self.assertEqual(self.http('/api/alerts', {'id': alert['id'], 'action': 'done'})[0], 400)

    def test_a_chat_label_does_not_swallow_a_reminder_and_false_claims_are_sent_back(self):
        call = {'message': {'tool_calls': [{'id': '1', 'function': {'name': 'todo', 'arguments': {
            'action': 'add', 'items': [{'text': '开会', 'remind': '15:00'}]}}}]}}
        casual = {'kind': 'casual', 'needs_tools': False, 'about_self': False, 'harm': False, 'search': []}
        model, events = self.chat([{'role': 'user', 'content': '下午三点提醒我开会'}],
                                  [{'message': {'content': '已经帮你设好了。'}}, call, {'message': {'content': '三点，我会叫你。'}}], casual)
        self.assertEqual(self.p.tasks()[0]['remind_at'], '2026-12-22 15:00')
        self.assertFalse([e for e in events if e['type'] == 'error'], events)
        first = model.call_args_list[0].args[1]
        self.assertIn('todo', [t['function']['name'] for t in first['tools']]); self.assertIn('2026-12-22 09:00 周二', first['messages'][0]['content'])

    def test_planning_shows_first_without_tools(self):
        model, _ = self.chat([{'role': 'user', 'content': '帮我安排今天的时间，下午写报告'}], [{'message': {'content': '14:00 写报告。这样放进清单行不行？'}}] * 4,
                             {'kind': 'computer_task', 'needs_tools': True, 'about_self': False, 'harm': False, 'search': []})
        first = model.call_args_list[0].args[1]
        self.assertNotIn('tools', first); self.assertIn('不能说已经放进去', first['messages'][0]['content'])
        self.assertEqual(self.p.tasks(), [])

    def test_loop_step_speaks_on_time_ones_and_only_shows_missed_ones(self):
        self.p.add_task('准时', remind='09:30'); self.p.add_task('错过', remind='09:10')
        self.clock.set('2026-12-22 09:30:02')
        with patch.object(agent, 'show_popup') as popup, patch.object(agent, 'remember_fired'), \
                patch.object(agent, 'synthesize', return_value=b'wav') as make, patch.object(agent, 'play_wav', return_value=(True, '')) as play:
            agent.reminder_step(1); agent._speech_player.submit(int).result(10)
        self.assertEqual([c.args[0] for c in make.call_args_list], ['提醒你：准时'])
        play.assert_called_once_with(b'wav'); popup.assert_called_once()


class Popup(unittest.TestCase):
    ALERT = {'id': 'a1', 'kind': 'task', 'text': '交报告', 'missed': False, 'due': '2026-12-22 10:00'}

    def test_buttons_match_the_kind_of_alert(self):
        card = reminder_popup.Card(1)
        for change, expected in (({}, ['done']), ({'missed': True}, ['done', 'dismiss']), ({'kind': 'reminder'}, ['dismiss'])):
            image = card.draw([dict(self.ALERT, **change)])
            self.assertEqual([(a, m) for _, a, m, _ in card.buttons], [(a, 0) for a in expected] + [('snooze', m) for m in (10, 30, 60)])
            for box, *_ in card.buttons:
                self.assertTrue(0 < box[0] < box[2] < image.width - 26 and 0 < box[1] < box[3] < image.height - 26, box)

    def test_long_text_and_many_alerts_fit(self):
        card = reminder_popup.Card(1.5)
        image = card.draw([dict(self.ALERT, text='很长的任务' * 60)] * 6, error='出错')
        self.assertEqual(len(card.buttons), 4 * reminder_popup.SHOWN); self.assertLess(image.height, 1380)

    def test_server_away_keeps_then_gives_up(self):
        client = reminder_popup.Client(1); client.alerts = [self.ALERT]
        with patch.object(client, 'call', side_effect=OSError):
            client.answer(self.ALERT, 'done', 0); self.assertTrue(client.error); self.assertEqual(client.alerts, [self.ALERT])
            for _ in range(41): client.refresh()
        self.assertEqual(client.alerts, [])


if __name__ == '__main__':
    unittest.main()
