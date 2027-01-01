"""Lab reports and the web budget (2026-12-22)."""
import io
import json
import math
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import agent_server as agent
import lab_report as lab
import web_lookup
from action_risk import IMPORTANT, NORMAL, assess

BODY = '## 一、实验目的\n\n测电阻。\n\n## 二、数据\n\n| 次数 | $U$/V |\n|---|---|\n| 1 | %s |\n\n$$R=\\frac{U}{I}$$\n\n' + '说明文字。' * 20


class Arithmetic(unittest.TestCase):
    def test_stats_fit_eval(self):
        text = lab.calculate({'action': 'stats', 'values': [1, 2, 3, 4], 'b': 0.3})
        self.assertIn('平均值 = 2.5', text); self.assertIn('1.29099', text); self.assertIn('0.173205', text)
        self.assertIn('斜率 k = 2\n截距 b = 1', lab.calculate({'action': 'fit', 'x': [1, 2, 3], 'y': [3, 5, 7]}))
        self.assertAlmostEqual(lab.evaluate('4*pi^2*L/T**2', {'L': 1, 'T': 2}), math.pi ** 2)

    def test_eval_is_only_arithmetic(self):
        for bad in ('__import__("os")', 'x.y', '1/0', '9**999', 'open("a")', 'unknown+1'):
            with self.assertRaises(ValueError): lab.evaluate(bad, {'x': 1})


class Invented(unittest.TestCase):
    def test_only_given_or_calculated_numbers_pass(self):
        content = '| 次 | d |\n| 1 | 0.701 |\n| 2 | 0.755 |\n| 均值 | 0.70 |\n| 12 | 5 |'
        self.assertEqual(lab.unsupported_numbers(content, '0.701 0.699 平均值 = 0.7'), ['0.755'])
        self.assertEqual(lab.unsupported_numbers('| 50.51 |', '1/0.0198 = 50.5051'), [])


class Report(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.web = web_lookup.Lookup(str(Path(self.tmp.name) / 'use.json')); self.web.seen = {'https://a.cn/1': '讲义'}
        p = patch.object(agent, 'WEB', self.web); p.start(); self.addCleanup(p.stop)

    def make(self, state, value='1.23', evidence='1.23'):
        return agent.report_tool('make_report', {'path': '报告', 'title': '伏安法', 'content': BODY % value, 'sources': ['https://a.cn/1', 'https://made.up/x']},
                                 self.tmp.name, {}, '', evidence, state)

    def test_word_file(self):
        from docx import Document
        answer = self.make({}); self.assertIn('没查到过', answer); self.assertIn('姓名', answer)
        doc = Document(str(Path(self.tmp.name) / '报告.docx')); xml = doc.element.xml; text = '\n'.join(p.text for p in doc.paragraphs)
        self.assertIn('m:oMath', xml); self.assertIn('m:f>', xml); self.assertIn('讲义', text); self.assertNotIn('made.up', text)

    def test_invented_reading_is_sent_back_then_marked(self):
        state = {}
        self.assertIn('9.87', self.make(state, '9.87')); self.assertFalse((Path(self.tmp.name) / '报告.docx').exists())
        self.assertIn('标黄', self.make(state, '9.87'))

    def test_unknown_formula_is_marked_not_lost(self):
        self.assertIn('m:d>', lab.omml(r'\left(\frac{a}{b}\right)^2'))
        with self.assertRaises(ValueError): lab.omml(r'\begin{matrix}')

    def test_which_messages(self):
        ask = [{'role': 'user', 'content': '帮我写份杨氏模量的实验报告'}, {'role': 'assistant', 'content': '数据呢'}]
        self.assertTrue(lab.is_report_turn(ask[0]['content'], ask[:1]))
        self.assertTrue(lab.is_report_turn('数据是 1.2 1.3', ask + [{'role': 'user', 'content': '数据是 1.2 1.3'}]))
        for t in ('实验报告写完了', '下午要写实验报告', '你做过什么实验'): self.assertFalse(lab.is_report_turn(t, []), t)

    def test_overwriting_a_report_asks(self):
        level = lambda: assess('make_report', {'path': '报告'}, self.tmp.name, lambda c: True)[0]
        self.assertEqual(level(), NORMAL); self.make({}); self.assertEqual(level(), IMPORTANT)


class Budget(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / 'use.json'; self.web = web_lookup.Lookup(str(self.file))

    def reply(self, body): return patch.object(web_lookup.urllib.request, 'urlopen', return_value=io.BytesIO(json.dumps(body).encode()))

    def test_counts_only_useful_calls_and_stops_at_the_limit(self):
        with self.reply({'results': []}): self.web.search('k', '甲')
        self.assertEqual(self.web.used()[2]['calls'], 0)
        with self.reply({'results': [{'url': 'https://a.cn', 'title': 't', 'summary': 's'}]}): self.assertIn('只当资料', self.web.search('k', '甲'))
        self.assertEqual(self.web.used()[2], {'calls': 1, 'yuan': 0.005})
        month = self.web.used()[1]; self.file.write_text(json.dumps({month: {'calls': 400, 'yuan': 2.0}}))
        with patch.object(web_lookup.urllib.request, 'urlopen') as net, self.assertRaisesRegex(ValueError, '上限'): self.web.search('k', '甲')
        net.assert_not_called()

    def test_broken_counter_means_no_search(self):
        self.file.write_text('{坏')
        with self.assertRaises(ValueError): self.web.search('k', '甲')

    def test_only_found_or_given_pages_open(self):
        with self.assertRaises(ValueError): self.web.read('k', 'https://evil.example/?q=secret')
        with self.reply({'title': 'T', 'content': '正文'}): self.assertIn('正文', self.web.read('k', 'https://b.cn', '看看 https://b.cn'))

    def test_key_never_appears_in_errors(self):
        with patch.object(web_lookup.urllib.request, 'urlopen', side_effect=urllib.error.HTTPError('u', 402, 'x', {}, None)):
            with self.assertRaisesRegex(ValueError, '余额不足') as e: self.web.search('secret-key', '甲')
        self.assertNotIn('secret-key', str(e.exception))


if __name__ == '__main__':
    unittest.main()
