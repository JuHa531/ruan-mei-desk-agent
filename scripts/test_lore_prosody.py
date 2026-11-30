"""Behavior checks for sourced retrieval, role routing, and breath preservation."""
import array
import io
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
import urllib.request
import wave
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'app'), str(ROOT/'voice')]
import world_lore as lore
import role_prosody as role
import tts_server as tts
import agent_server as agent

def wav(values):
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(array.array('h', values).tobytes())
    return out.getvalue()

class LoreProsody(unittest.TestCase):
    def test_retrieval_bounds_and_relevance(self):
        self.assertEqual(lore.world_lore_for_prompt('帮我打开文件'), '')
        for query in ('世界观', '黑塔创立天才俱乐部吗', '二相乐园愿力', '阮梅是同谐令使吗'):
            result = lore.world_lore_for_prompt(query)
            self.assertTrue(result)
            self.assertLessEqual(len(result), 900)
        club = lore.world_lore_for_prompt('黑塔创立天才俱乐部吗')
        self.assertIn('黑塔是第83号', club)
        self.assertIn('阮·梅在天才俱乐部的成员编号是第81号', club)
        self.assertIn('赞达尔•壹•桑原为天才俱乐部的创始人', club)
        self.assertIn('[来源:club_portrait]', club)
        self.assertNotIn('不可说俱乐部', club)
        self.assertIn('愿力', lore.world_lore_for_prompt('二相乐园'))
        self.assertEqual(lore.world_lore_for_prompt('世界观', 10), '')

    def test_source_integrity_and_setting(self):
        for path in (lore.LORE_FILE, lore.RUNTIME_LORE_FILE):
            data = json.loads(path.read_text(encoding='utf-8'))
            for entry in data['entries']:
                for key in entry['sources']:
                    self.assertTrue(data['sources'][key]['url'].startswith('https://'))
        setting = agent.ruanmei_setting_text()
        self.assertNotIn('天才俱乐部由黑塔创立', setting)
        self.assertIn('不是官方恋爱关系', setting)
        self.assertIn('呼吸', setting)

    def test_supplemental_facts_reach_the_chat_system(self):
        self.assertEqual(lore.world_lore_for_prompt('翡翠和和田玉怎么区分？'), '')
        cases = {
            '流萤为什么会失熵？': ('格拉默', '失熵症', '基因改造'),
            '晖长石号与差分宇宙有什么联系？': ('见证人', '螺丝咕姆', '模拟宇宙'),
            '家族会谈为什么请列车组到场？': ('列车组应邀登上晖长石号', '见证人', '谐乐大典'),
            '翡翠在公司担任什么职务？': ('星际和平公司', '战略投资部', '石心十人'),
            '忘归人和停云的关系是什么？': ('忘归人即停云', '阮·梅救下', '姬子和瓦尔特'),
            '我在列车上该去哪儿找开拓者的房间？': ('派对车厢二楼',),
            '是谁提议让列车前往翁法罗斯？': ('黑天鹅', '姬子', '阿基维利'),
        }
        for prompt, terms in cases.items():
            with self.subTest(prompt=prompt):
                system = agent.compose_chat_system([{'role': 'user', 'content': prompt}],
                                                   prompt, character_memory='')
                self.assertIn('【本轮世界观资料】', system)
                self.assertIn('专名和编号照资料写', system)
                for term in terms:
                    self.assertIn(term, system)

    def test_precise_lore_queries_keep_the_source_scope(self):
        membership = lore.world_lore_for_prompt('你是第几号会员？')
        self.assertIn('阮·梅在天才俱乐部的成员编号是第81号', membership)
        self.assertNotIn('创始人', membership)
        meeting = lore.world_lore_for_prompt('家族为什么挑列车一行来见证？')
        self.assertIn('未说明家族为何选中列车组', meeting)
        self.assertNotIn('差分宇宙', meeting)
        first_invite = lore.world_lore_for_prompt('家族邀请列车组去参加谐乐大典，列车组是什么身份？')
        self.assertIn('以宾客身份前往匹诺康尼', first_invite)
        self.assertNotIn('见证人', first_invite)
        followup = lore.world_lore_for_prompt('谐乐大典中断后，列车组在家族会谈上扮演什么角色？')
        self.assertIn('以见证人身份', followup)
        self.assertNotIn('以宾客身份', followup)
        initial = lore.world_lore_for_prompt('大典开场前的请柬上写了什么？谐乐大典开场前，来的人算什么身份？')
        self.assertIn('以宾客身份', initial)
        self.assertNotIn('列车、星神与星核', initial)
        comparison = lore.world_lore_for_prompt('最初赴谐乐大典与后来登上晖长石号，列车组的身份一样吗？')
        self.assertIn('以宾客身份', comparison)
        self.assertIn('以见证人身份', comparison)
        self.assertNotIn('列车、星神与星核', comparison)
        project = lore.world_lore_for_prompt('晖长石号上主持差分宇宙的是谁？')
        self.assertIn('螺丝咕姆', project)
        self.assertNotIn('家族会谈', project)
        self.assertIn('欢愉游戏为主题', lore.world_lore_for_prompt('差分宇宙的乐园漫记是什么？'))
        route = lore.world_lore_for_prompt('启程之前，是谁提议去翁法罗斯？')
        self.assertIn('黑天鹅建议', route)
        self.assertNotIn('翁法罗斯的版本边界', route)
        rescue = lore.world_lore_for_prompt('停云先遇见姬子，还是先被阮·梅救下？')
        self.assertLess(rescue.index('阮·梅救下停云'), rescue.index('获救之后'))
        room = lore.world_lore_for_prompt('派对车厢里开拓者的房间在哪层？')
        self.assertIn('派对车厢二楼', room)
        self.assertNotIn('列车基金', room)
        fund = lore.world_lore_for_prompt('值日能拿到什么列车基金？')
        self.assertIn('完成值日任务获得列车基金', fund)
        self.assertNotIn('派对车厢二楼', fund)
        epilogue = lore.world_lore_for_prompt('翁法罗斯后来是怎么收场的？')
        self.assertIn('昔涟主动回到过去', epilogue)
        self.assertNotIn('黑天鹅建议', epilogue)

    def test_character_story_stays_relevant_when_words_overlap(self):
        for prompt in ('家族为何请列车组登上晖长石号？', '亲爱的，这场游戏什么时候开始？'):
            with self.subTest(prompt=prompt):
                self.assertEqual(agent.ruanmei_lore_for_prompt(prompt), '')
        self.assertIn('角色故事一', agent.ruanmei_lore_for_prompt('你小时候家里是什么样的？'))

    def test_tone_serious_context_and_quoted_words(self):
        self.assertEqual(role.role_emotion('亲爱的，葬礼之后，不必急着回答。', 'wry'), 'calm')
        self.assertEqual(role.role_emotion('亲爱的，《给你一个奖励》已经放上了。'), 'calm')
        self.assertEqual(role.role_emotion('亲爱的，给你一个奖励。'), 'wry')
        self.assertEqual(role.role_emotion('亲爱的，没有奖励。', 'wry'), 'calm')
        self.assertEqual(role.role_emotion('亲爱的，晚安。'), 'warm')
        self.assertEqual(role.role_emotion('亲爱的，生命的变化值得观察。'), 'calm')
        self.assertEqual(role.role_emotion('custom text', 'custom'), 'custom')

    def test_breath_noise_not_extended(self):
        # Quiet but non-silent, representative of low-energy breath that passed old detector.
        data = wav([6000]*8000 + [80,-80]*1600 + [6000]*8000)
        self.assertGreater(tts.wav_duration(tts.space_speech_pauses(data,'亲爱的，慢慢说。',.12,.7)),tts.wav_duration(data))
        self.assertEqual(tts.space_speech_pauses(data,'亲爱的，慢慢说。',.12,.7,True),data)

    def test_no_punctuation_or_existing_long_gap_not_extended(self):
        data = wav([6000]*8000+[0]*12800+[6000]*8000)
        self.assertEqual(tts.space_speech_pauses(data,'亲爱的，慢慢说。',.12,.7,True),data)
        data = wav([6000]*8000+[0]*3200+[6000]*8000)
        self.assertEqual(tts.space_speech_pauses(data,'模拟宇宙。',.12,.7,True),data)

    def test_address_pause_and_original_samples_preserved(self):
        values=[6000]*8000+[0]*3200+[-7000]*8000+[0]*3200+[4000]*8000
        data=tts.space_speech_pauses(wav(values),'亲爱的，慢慢说。',.12,.7,True)
        with wave.open(io.BytesIO(data)) as w:
            result=array.array('h',w.readframes(w.getnframes()))
        self.assertEqual([v for v in result if v],[v for v in values if v])
        self.assertAlmostEqual(tts.wav_duration(data)-len(values)/16000,.5,places=3)

    def test_early_gap_does_not_consume_address_pause(self):
        intro = [6000]*3200 + [0]*3520 + [-7000]*5120
        tail = [4000]*8000
        data = tts.space_speech_pauses(wav(intro + [0]*2880 + tail),
                                       '亲爱的，慢慢说。', .12, .7, True)
        with wave.open(io.BytesIO(data)) as w:
            result = array.array('h', w.readframes(w.getnframes())).tolist()
        self.assertEqual(result, intro + [0]*11200 + tail)

    def test_bundled_reference_paths_resolve_from_project_root(self):
        cfg=json.loads((ROOT/'voice'/'voices.example.json').read_text(encoding='utf-8'))['voices']['ruanmei']
        refs={cfg['ref_audio_path'],*(e['ref_audio_path'] for e in cfg['emotions'].values())}
        for ref in refs:
            resolved=tts.normalize_ref_path(ref)
            self.assertTrue(Path(resolved).is_absolute(), resolved)
            self.assertTrue(Path(resolved).is_file(), resolved)
        self.assertEqual(tts.normalize_ref_path('D:\\voice\\a.wav'),'D:/voice/a.wav')
        # Relative paths that do not exist in the project keep the old backend-relative meaning.
        self.assertEqual(tts.normalize_ref_path('ref\\only_in_gptsovits.wav'),'ref/only_in_gptsovits.wav')

    def test_http_role_route_uses_guard(self):
        # voices.json is the private local config (not in git); a fresh clone only has the template.
        local=ROOT/'voice'/'voices.json'
        cfg=tts.load_config(str(local if local.exists() else ROOT/'voice'/'voices.example.json'))
        handler=type('TestHandler',(tts.Handler,),{'cfg':cfg})
        server=ThreadingHTTPServer(('127.0.0.1',0),handler)
        worker=threading.Thread(target=server.serve_forever,daemon=True); worker.start()
        original=wav([6000]*8000+[80,-80]*1600+[6000]*8000)
        try:
            with patch.object(tts,'call_backend_retry',return_value=original), patch.object(tts,'wav_quality_issue',return_value=None):
                body=json.dumps({'input':'亲爱的，葬礼之后慢慢说。','voice':'ruanmei','emotion':'wry'}).encode()
                request=urllib.request.Request(f'http://127.0.0.1:{server.server_port}/v1/audio/speech',body,{'Content-Type':'application/json'})
                with urllib.request.urlopen(request) as response:
                    self.assertEqual(response.headers['X-Emotion'],'calm')
                    self.assertEqual(response.read(),original)
        finally:
            server.shutdown(); server.server_close(); worker.join()

if __name__ == '__main__':
    unittest.main()
