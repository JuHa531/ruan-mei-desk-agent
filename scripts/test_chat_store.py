"""12-24 第 2 项：聊天记录存成本地文件，不丢、不覆盖、可恢复。"""
import json
import os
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
import chat_store
from chat_store import ChatStore

A = 'aaaaaaaa-0000-4000-8000-000000000001'
B = 'bbbbbbbb-0000-4000-8000-000000000002'


def chat(session_id, *texts, **more):
    items = [{'role': 'assistant' if i % 2 else 'user', 'text': t, **({'done': True, 'tools': []} if i % 2 else {})} for i, t in enumerate(texts)]
    return {'id': session_id, 'title': texts[0][:18] if texts else '', 'items': items, **more}


class Store(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name, '聊天记录'); self.s = ChatStore(self.folder)

    def all(self, store=None):
        return {x['session']['id']: x['session'] for x in (store or ChatStore(self.folder)).load()['sessions']}

    def test_survives_a_restart_with_order_and_odd_text(self):
        # 标题按 18 个字符截断，会把表情切成半个
        first, second = chat(A, '看图', '好', extra={'n': 1.5}), chat(B, '半个\ud83d', '嗯\u2028')
        first['items'][0]['images'] = ['attachments/a.jpg']
        self.s.save(first); self.s.save(second)
        self.assertEqual(self.all(), {A: first, B: second})
        self.assertEqual([x['session']['id'] for x in ChatStore(self.folder).load()['sessions']], [B, A])

    def test_previous_version_is_kept(self):
        self.s.save(chat(A, '一')); self.s.save(chat(A, '一', '二'), 1)
        self.assertEqual(json.loads((self.folder / (A + '.json.bak')).read_text('utf-8'))['session'], chat(A, '一'))

    def test_damaged_file_is_renamed_and_the_backup_used(self):
        self.s.save(chat(A, '一')); self.s.save(chat(A, '一', '二'), 1)
        main = self.folder / (A + '.json'); main.write_bytes(b'{"rev":2,"sess')
        store = ChatStore(self.folder); got = store.load()
        self.assertEqual(got['sessions'][0]['session'], chat(A, '一')); self.assertTrue(got['damaged'][0]['restored'])
        [aside] = self.folder.glob('*损坏*'); self.assertEqual(aside.read_bytes(), b'{"rev":2,"sess')
        # 页面手里的较新内容照样能存回去
        self.assertEqual(store.save(chat(A, '一', '二', '三'), 2)['state'], 'saved')
        self.assertEqual(self.all()[A], chat(A, '一', '二', '三')); self.assertTrue(aside.exists())
        self.assertEqual(store.load()['damaged'], [])

    def test_damaged_file_without_a_backup_is_not_overwritten(self):
        self.s.save(chat(A, '一')); (self.folder / (A + '.json')).write_bytes(b'\x00' * 40)
        self.s.save(chat(A, '新的'), 1)
        [aside] = self.folder.glob('*损坏*'); self.assertEqual(aside.read_bytes(), b'\x00' * 40)
        self.assertEqual(self.all()[A], chat(A, '新的'))

    def test_interrupted_write_leaves_the_old_file(self):
        self.s.save(chat(A, '一'))
        for name in ('fsync', 'replace'):
            with patch.object(chat_store.os, name, side_effect=OSError('disk full')), self.assertRaises(OSError):
                self.s.save(chat(A, '一', '二'), 1)
            self.assertEqual(self.all()[A], chat(A, '一'))
        (self.folder / (B + '.json.12345678.tmp')).write_bytes(b'{"half')
        self.assertEqual(list(self.all()), [A]); self.assertEqual(list(self.folder.glob('*损坏*')), [])

    def test_locked_file_is_not_called_damaged(self):
        self.s.save(chat(A, '一')); self.s.save(chat(B, '二'))
        real = open
        def locked(path, *args, **kw):
            if A in str(path): raise PermissionError('in use')
            return real(path, *args, **kw)
        with patch('builtins.open', locked):
            got = self.s.load()
        self.assertEqual((got['unreadable'], [x['session']['id'] for x in got['sessions']]), (1, [B]))
        self.assertEqual(self.all()[A], chat(A, '一'))

    def test_two_windows_keep_both(self):
        self.s.save(chat(A, '一', '二'))
        self.assertEqual(self.s.save(chat(A, '一', '二', '甲', '乙'), 1)['rev'], 2)
        answer = self.s.save(chat(A, '一', '二', '丙', '丁'), 1)          # 另一个窗口还停在第 1 版
        self.assertEqual(answer['state'], 'copied'); self.assertEqual(answer['other']['session'], chat(A, '一', '二', '甲', '乙'))
        got = self.all(); self.assertEqual(got[A], chat(A, '一', '二', '甲', '乙'))
        self.assertEqual(got[answer['id']]['items'], chat(A, '一', '二', '丙', '丁')['items'])
        # 落后但只是少了几句的窗口，不会把后面的抹掉
        self.assertEqual(self.s.save(chat(A, '一', '二'), 1)['state'], 'contained'); self.assertEqual(self.all()[A], got[A])

    def test_moving_old_sessions_twice_changes_nothing(self):
        self.s.save(chat(A, '一', '甲')); old = [chat(A, '一', '乙'), chat(B, '二')]
        for _ in range(2):
            states = [self.s.save(s, migrate=True)['state'] for s in old]
            self.assertEqual(len(self.all()), 3)
        self.assertEqual(states, ['copied', 'same'])

    def test_old_unfinished_answer_does_not_replace_the_finished_one(self):
        done = chat(A, '问', '答完了'); self.s.save(done)
        half = json.loads(json.dumps(done)); half['items'][1].update(text='', done=False)
        self.assertEqual(self.s.save(half, migrate=True)['state'], 'contained'); self.assertEqual(self.all(), {A: done})

    def test_deleted_stays_deleted_but_new_talk_is_not_lost(self):
        self.s.save(chat(A, '一')); self.s.save(chat(A, '一', '二'), 1); self.s.save(chat(B, '三')); self.s.delete(A)
        self.assertEqual(list(self.all()), [B]); self.assertEqual(list(self.folder.glob(A + '*')), [])
        self.assertEqual(ChatStore(self.folder).save(chat(A, '一'), migrate=True)['state'], 'deleted'); self.assertEqual(list(self.all()), [B])
        answer = self.s.save(chat(A, '一', '二', '还在说'), 2)            # 另一个窗口里接着聊
        self.assertNotEqual(answer['id'], A); self.assertIn(answer['id'], self.all())

    def test_strange_ids_stay_inside_the_folder(self):
        for name in ('../../x', 'CON', 'a/b', '旧会话', 'A' * 300):
            self.s.save(chat(name, name))
        self.assertEqual(len(self.all()), 5); self.assertEqual([p.name for p in self.folder.parent.iterdir()], ['聊天记录'])
        for bad in (None, {}, {'id': '', 'items': []}, {'id': A, 'items': 'x'}):
            with self.assertRaises(ValueError): self.s.save(bad)

    def test_many_writers(self):
        threads = [threading.Thread(target=lambda i=i: self.s.save(chat('session-%04d' % i, str(i)))) for i in range(20)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(len(self.all()), 20)


class Server(unittest.TestCase):
    def setUp(self):
        import agent_server as agent
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.store = ChatStore(Path(tmp.name, 'c'))
        change = patch.object(agent, 'CHATS', self.store); change.start(); self.addCleanup(change.stop)
        class Handler(agent.Handler):
            def log_message(self, *args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler); self.base = 'http://127.0.0.1:%d' % server.server_port
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)

    def call(self, path, body=None, **headers):
        request = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(), {'Content-Type': 'application/json', **headers})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply: return reply.status, json.load(reply)
        except urllib.error.HTTPError as error:
            with error: return error.code, error.read()

    def test_save_load_delete(self):
        big = chat(A, '长' * 2_500_000)                                   # 超过普通请求的 4MB
        self.assertEqual(self.call('/api/chats/save', {'session': big})[1]['state'], 'saved')
        self.assertEqual(self.call('/api/chats')[1]['sessions'][0]['session'], big)
        self.assertEqual(self.call('/api/chats/delete', {'id': A})[0], 200); self.assertEqual(self.call('/api/chats')[1]['sessions'], [])

    def test_failures_are_reported(self):
        self.assertEqual(self.call('/api/chats/save', {'session': 1})[0], 400)
        with patch.object(self.store, 'save', side_effect=OSError('disk full')):
            code, body = self.call('/api/chats/save', {'session': chat(A, 'x')})
        self.assertEqual(code, 500); self.assertIn('disk full', json.loads(body)['error'])

    def test_other_web_pages_cannot_read_it(self):
        self.assertEqual(self.call('/api/chats', Origin='https://evil.example')[0], 403)


if __name__ == '__main__':
    unittest.main()
