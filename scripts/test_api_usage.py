"""No paid API calls: usage capture, the local usage log and the summary script."""
import datetime
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
sys.path.insert(0, str(ROOT / 'scripts'))
import model_api as api
import agent_server as agent
import api_usage_report as report

DEEPSEEK_USAGE = {'prompt_tokens': 1200, 'completion_tokens': 300, 'total_tokens': 1500,
                  'prompt_cache_hit_tokens': 1000, 'prompt_cache_miss_tokens': 200,
                  'completion_tokens_details': {'reasoning_tokens': 120}}
PROFILE = {'provider': 'deepseek', 'base_url': 'https://example.com/v1',
           'model': 'deepseek-chat', 'api_key': 'sk-test-secret-not-real'}


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log = Path(self.temp.name) / 'api_usage.jsonl'
        env = patch.dict(os.environ, {'MEIMEI_USAGE_LOG': str(self.log)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('MEIMEI_USAGE_TAG', None)

    def rows(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding='utf-8').splitlines()]

    def test_normalize_deepseek_openai_claude(self):
        u = api.normalize_usage(DEEPSEEK_USAGE)
        self.assertEqual((u['input'], u['cache_hit'], u['cache_miss'], u['output'], u['reasoning'], u['total']),
                         (1200, 1000, 200, 300, 120, 1500))
        o = api.normalize_usage({'prompt_tokens': 50, 'completion_tokens': 5,
                                 'prompt_tokens_details': {'cached_tokens': 20}})
        self.assertEqual((o['cache_hit'], o['cache_miss'], o['total']), (20, 30, 55))
        c = api.normalize_usage({'input_tokens': 10, 'cache_read_input_tokens': 90, 'output_tokens': 7})
        self.assertEqual((c['input'], c['cache_hit'], c['cache_miss'], c['output']), (100, 90, 10, 7))
        self.assertIsNone(api.normalize_usage(None))

    def test_cloud_chat_returns_usage_and_error_keeps_it(self):
        raw = {'choices': [{'message': {'role': 'assistant', 'content': '嗯。'}, 'finish_reason': 'stop'}],
               'usage': DEEPSEEK_USAGE}
        with patch.object(api, 'request_json', return_value=raw):
            got = api.cloud_chat(PROFILE, {'messages': [{'role': 'user', 'content': 'hi'}]})
        self.assertEqual(got['usage']['reasoning'], 120)
        cut = {'choices': [{'message': {'role': 'assistant', 'content': '半'}, 'finish_reason': 'length'}],
               'usage': DEEPSEEK_USAGE}
        with patch.object(api, 'request_json', return_value=cut):
            with self.assertRaises(api.UsageError) as ctx:
                api.cloud_chat(PROFILE, {'messages': []})
        self.assertEqual(ctx.exception.usage['total'], 1500)

    def test_model_chat_logs_counts_only_with_call_type(self):
        cfg = {'_model_profile': dict(PROFILE)}
        raw = {'choices': [{'message': {'role': 'assistant', 'content': '花开有时。'}, 'finish_reason': 'stop'}],
               'usage': DEEPSEEK_USAGE}
        secret_text = '我的银行卡密码是 778899'
        with patch.object(api, 'request_json', return_value=raw) as send, \
                patch.dict(os.environ, {'MEIMEI_USAGE_TAG': 'r77 smoke'}):
            agent.model_chat(cfg, {'_call_type': 'review', 'model': 'x',
                                   'messages': [{'role': 'user', 'content': secret_text}]})
        self.assertNotIn('_call_type', json.dumps(send.call_args.args[1]))
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row['call_type'], row['model'], row['tag'], row['ok']),
                         ('review', 'deepseek-chat', 'r77_smoke', True))
        self.assertEqual((row['input'], row['cache_hit'], row['output'], row['reasoning']),
                         (1200, 1000, 300, 120))
        text = self.log.read_text(encoding='utf-8')
        self.assertNotIn('sk-test', text)
        self.assertNotIn('778899', text)
        self.assertNotIn('花开', text)

    def test_model_chat_failures_and_unknown_type(self):
        cfg = {'_model_profile': dict(PROFILE)}
        cut = {'choices': [{'message': {'role': 'assistant', 'content': '半'}, 'finish_reason': 'length'}],
               'usage': DEEPSEEK_USAGE}
        with patch.object(api, 'request_json', return_value=cut), self.assertRaises(RuntimeError):
            agent.model_chat(cfg, {'_call_type': 'main', 'messages': []})
        with patch.object(api, 'request_json', side_effect=RuntimeError('net')), self.assertRaises(RuntimeError):
            agent.model_chat(cfg, {'_call_type': 'bogus', 'messages': []})
        a, b = self.rows()
        self.assertEqual((a['call_type'], a['ok'], a['total']), ('main', False, 1500))
        self.assertEqual((b['call_type'], b['ok'], b['usage_reported']), ('other', False, False))

    def test_local_model_is_not_logged(self):
        cfg = {'_model_profile': {'provider': 'local', 'model': 'meimei'}, 'ollama': 'http://127.0.0.1:1',
               'model': 'meimei'}
        with patch.object(agent, 'ollama_chat', return_value={'message': {'content': 'ok'}}) as local:
            agent.model_chat(cfg, {'_call_type': 'main', 'messages': []})
        self.assertNotIn('_call_type', local.call_args.args[1])
        self.assertEqual(self.rows(), [])

    def test_all_cloud_call_sites_are_labelled(self):
        source = (ROOT / 'app' / 'agent_server.py').read_text(encoding='utf-8')
        calls = source.count('= model_chat(')
        labelled = sum(source.count('"_call_type": "%s"' % t) for t in api.USAGE_CALL_TYPES)
        self.assertEqual(calls, labelled)
        for kind in ('route', 'main', 'review', 'rewrite'):
            self.assertIn('"_call_type": "%s"' % kind, source)

    def test_report_filters_and_shares(self):
        tz = datetime.timezone(datetime.timedelta(hours=8))
        base = datetime.datetime(2026, 12, 4, 10, 0, tzinfo=tz)
        plan = [('main', 0, 'r77', 1000), ('review', 5, 'r77', 500), ('route', 10, 'r77', 300),
                ('rewrite', 15, 'r77', 200), ('main', 120, 'r78', 4000)]
        for kind, minutes, tag, total in plan:
            with patch.dict(os.environ, {'MEIMEI_USAGE_TAG': tag}):
                api.record_usage(kind, 'deepseek', 'deepseek-chat',
                                 {'input': total - 100, 'cache_hit': 0, 'cache_miss': total - 100,
                                  'output': 100, 'reasoning': 0, 'total': total},
                                 path=self.log, now=base + datetime.timedelta(minutes=minutes))
        rows = report.load_rows(self.log)
        s = report.summarise(report.select(rows, tag='r77'))
        self.assertEqual((s['total']['calls'], s['total']['total']), (4, 2000))
        self.assertAlmostEqual(s['by_type']['main']['token_share'], 0.5)
        self.assertAlmostEqual(s['by_type']['review']['call_share'], 0.25)
        window = report.select(rows, since=base + datetime.timedelta(minutes=5),
                               until=base + datetime.timedelta(minutes=15))
        self.assertEqual([r['call_type'] for r in window], ['review', 'route'])
        self.assertEqual(len(report.load_rows(self.log, skip=4)), 1)
        self.assertIn('main', report.format_report(s))
        self.assertEqual(report.summarise([])['total']['calls'], 0)


if __name__ == '__main__':
    unittest.main()
