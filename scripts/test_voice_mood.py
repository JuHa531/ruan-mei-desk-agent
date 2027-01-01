"""柔化高频与按语气微调音调：判断规则、开关和失败回退。"""
import io
import math
import struct
import sys
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'voice'))
import mood_pitch_client as client
import tts_server as tts
from mood_pitch import mood_pitch


def tone():
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setparams((1, 2, 32000, 0, 'NONE', ''))
        w.writeframes(b''.join(struct.pack('<h', int(6000 * math.sin(i * .04) + 3000 * math.sin(i * 1.2)))
                               for i in range(32000)))
    return out.getvalue()


class VoiceMood(unittest.TestCase):
    def test_rules(self):
        for text, mood in [('又熬夜了？', '打趣'), ('抱歉，是我疏忽了。', '道歉'), ('出门记得带伞。', '关心'),
                           ('我在这里，陪你坐一会儿。', '安抚'), ('那盆兰花没救回来，有些可惜。', '低落'),
                           ('今天很顺利，我也很高兴。', '开心'), ('模拟宇宙是黑塔邀请我开发的。', '平静'),
                           ('考题提前拿到手是作弊，我陪你把题理清楚。', '平静'), ('外壳趁热用湿布擦。', '平静'),
                           ('小时候有没有偷吃过原料，我没有印象。', '平静'), ('', '平静')]:
            self.assertEqual(mood_pitch(text)[0], mood, text)
            self.assertLessEqual(abs(mood_pitch(text)[1]), .6)

    def test_off_or_missing_python_keeps_audio(self):
        data = tone()
        for settings in ({}, {'enabled': False, 'python': sys.executable}, {'enabled': True, 'python': 'missing.exe'}):
            self.assertEqual(client.apply_mood_pitch(settings, data, '又熬夜了？')[0], data)

    def test_broken_worker_keeps_audio(self):
        # 测试用的解释器没有 librosa，进程会立即退出；坏数据同样必须回退。
        self.assertEqual(client.apply_mood_pitch({'enabled': True, 'python': sys.executable}, b'bad', '又熬夜了？')[0], b'bad')

    def test_soften_keeps_length_and_can_be_disabled(self):
        data = tone()
        cfg = {'ffmpeg': 'H:/ai/ffmpeg/ffmpeg-9.0.2-essentials_build/bin/ffmpeg.exe'}
        self.assertEqual(tts.soften_highs(cfg, {'high_soften_db': 0}, data, '你好'), data)
        self.assertEqual(tts.soften_highs(cfg, {'high_soften_db': 3.5}, data, 'Hello'), data)
        if not tts.ffmpeg_exe(cfg):
            self.skipTest('ffmpeg missing')
        out = tts.soften_highs(cfg, {'high_soften_db': 3.5}, data, '你好')
        self.assertNotEqual(out, data)
        self.assertEqual(tts.wav_duration(out), tts.wav_duration(data))


if __name__ == '__main__':
    unittest.main()
