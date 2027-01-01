"""Beat-cut videos and the 剪映 project file (2026-12-22)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import beatcut as b
from action_risk import FORBIDDEN, IMPORTANT, assess


def clip(name, seconds, photo=False, size=(1920, 1080)):
    rows = [(i / 4, 5.0 + (i % 7), 120.0) for i in range(int(seconds * 4))]
    return {'path': name, 'photo': photo, 'width': size[0], 'height': size[1], 'fps': 60.0, 'seconds': seconds, 'motion': [] if photo else rows}


def pulse(bpm, seconds=40, offset=0.3):
    out, step = [0.0] * int(seconds * b.FPS), 60 / bpm
    for n in range(int((seconds - offset) / step)):
        i = int((offset + n * step) * b.FPS); out[i] = 5.0
    return out


class Beats(unittest.TestCase):
    def test_tempo_and_position(self):
        for bpm in (75, 100, 128, 160):
            got, beats = b.find_beats(pulse(bpm))
            # Every second beat of a fast song is still on the beat.
            self.assertLess(min(abs(got - bpm), abs(got * 2 - bpm)), 2, bpm); step = 60 / bpm
            off = [abs((t - 0.3) / step - round((t - 0.3) / step)) * step for t in beats[1:-1]]
            self.assertLess(max(off), 0.03, bpm)

    def test_silence_has_no_beat(self):
        with self.assertRaises(ValueError): b.find_beats([0.0] * 3000)


class Cuts(unittest.TestCase):
    music = {'bpm': 120, 'beats': [i / 2 for i in range(120)], 'first': 0, 'seconds': 60.0, 'loud': [1.0] * 3000 + [5.0] * 3000}

    def test_cuts_sit_on_beats_in_the_loud_part(self):
        cuts = b.cut_times(self.music, 20); self.assertGreaterEqual(cuts[0], 28)
        self.assertTrue(all(t in self.music['beats'] for t in cuts)); self.assertAlmostEqual(cuts[-1] - cuts[0], 20, delta=0.6)
        self.assertEqual(b.cut_times(self.music, 10, start=4.1)[0], 4.0)

    def test_every_clip_is_used(self):
        for count in (1, 5, 24):
            clips = [clip('%d.mp4' % i, 3 + i) for i in range(count)]
            shots = b.choose_shots(clips, b.cut_times(self.music, 15, least=count))
            self.assertEqual({s[0]['path'] for s in shots}, {c['path'] for c in clips}, count)
            for c, at, length in shots: self.assertLessEqual(at + length, c['seconds'] + 1e-6)

    def test_too_many_clips_says_so(self):
        with self.assertRaisesRegex(ValueError, '加长'): b.cut_times(self.music, 5, least=60)

    def test_photos_do_not_crowd_out_video(self):
        clips = [clip('a.mp4', 30), clip('b.mp4', 30), clip('p.jpg', 3600, True)]
        shots = b.choose_shots(clips, b.cut_times(self.music, 30)); used = [s[0]['path'] for s in shots]
        self.assertLess(used.count('p.jpg'), used.count('a.mp4')); self.assertFalse(any(x == y for x, y in zip(used, used[1:])))


class Asking(unittest.TestCase):
    ASK = [{'role': 'user', 'content': '帮我剪一个卡点视频'}, {'role': 'assistant', 'content': '素材在哪'}]

    def test_follow_up_keeps_the_tools(self):
        turn = lambda t, h=(): b.is_video_turn(t, [*h, {'role': 'user', 'content': t}])
        self.assertTrue(turn('帮我剪一个卡点视频')); self.assertTrue(turn('素材在 素材 文件夹里，15秒', self.ASK)); self.assertTrue(turn('可以', self.ASK))
        self.assertFalse(turn('可以')); self.assertFalse(turn('晚安', self.ASK)); self.assertFalse(turn('这个视频真有意思'))

    def test_files_he_did_not_name_are_asked_about(self):
        files = [r'C:\w\旅行', r'C:\w\歌.wav']
        self.assertEqual(b.unnamed(files, '帮我剪一个卡点视频', False), files)
        self.assertEqual(b.unnamed(files, '用旅行文件夹，音乐用歌.wav', False), []); self.assertEqual(b.unnamed([r'C:\w\旅行\1.mp4'], '用旅行里的', False), [])
        self.assertEqual(b.unnamed(files, '帮我剪视频', True), [])


class Project(unittest.TestCase):
    def test_draft_is_consistent_and_never_overwrites(self):
        shots = [(clip('a.mp4', 9), 1.0, 0.468), (clip('p.jpg', 3600, True), 0.0, 0.469), (clip('t.mp4', 9, size=(1080, 1920)), 2.0, 0.468)]
        d = b.draft_content(shots, 'm.wav', 3.0, 60, (1920, 1080, 60))
        video, sound = (t['segments'] for t in d['tracks']); at = 0
        ids = {x['id'] for rows in d['materials'].values() for x in rows}
        for s in video:
            self.assertEqual(s['target_timerange']['start'], at); at += s['target_timerange']['duration']
            self.assertEqual(s['source_timerange']['duration'], s['target_timerange']['duration']); self.assertEqual(s['volume'], 0.0)
        self.assertEqual((d['duration'], sound[0]['target_timerange']['duration']), (at, at))
        for s in video + sound: self.assertTrue({s['material_id'], *s['extra_material_refs']} <= ids)
        self.assertEqual(video[2]['clip']['scale']['x'], 1.0)
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual([b.write_draft(d, '日常/卡点', 'none.mp4', root) for _ in range(2)], ['日常 卡点', '日常 卡点 (2)'])
            self.assertEqual(json.loads(Path(root, '日常 卡点 (2)', 'draft_meta_info.json').read_text(encoding='utf-8'))['draft_name'], '日常 卡点 (2)')
            with self.assertRaises(ValueError): b.write_draft(d, 'x', 'none.mp4', root + '/missing')

    def test_bad_input(self):
        for args in ((['none.mp4'], __file__), ([], 'x.mflac'), ([], 'missing.mp3')):
            with self.assertRaises(ValueError): b.make(args[0], args[1], 'n', 'p.mp4')

    def test_permission(self):
        self.assertEqual(assess('beat_video', {'materials': ['a'], 'music': 'b.mp3'}, '.', lambda c: True)[0], IMPORTANT)
        self.assertEqual(assess('beat_video', {'materials': ['密码.txt'], 'music': 'b.mp3'}, '.', lambda c: True)[0], FORBIDDEN)

    def test_real_files_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            make = lambda *a: subprocess.run([b.FFMPEG, '-v', 'error', '-y', *a], check=True)
            make('-f', 'lavfi', '-i', 'aevalsrc=0.8*sin(2*PI*60*t)*exp(-18*mod(t\\,0.5)):s=22050:d=12', tmp + '/m.wav')
            for i in range(2): make('-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=30', '-t', '4', '-pix_fmt', 'yuv420p', tmp + '/%d.mp4' % i)
            Path(tmp, 'd').mkdir()
            r = b.make([tmp + '/0.mp4', tmp + '/1.mp4'], tmp + '/m.wav', '测试', tmp + '/out/p.mp4', 6, drafts=tmp + '/d')
            self.assertEqual(r['clips'], 2); self.assertAlmostEqual(r['bpm'], 120, delta=2)
            self.assertAlmostEqual(b.probe(tmp + '/out/p.mp4')['seconds'], r['seconds'], delta=0.1); self.assertTrue(Path(tmp, 'd', '测试', 'draft_cover.jpg').exists())


if __name__ == '__main__':
    unittest.main()
