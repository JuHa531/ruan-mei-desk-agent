"""Taste analysis, similar songs and exact playback (2026-12-22)."""
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import agent_server as agent
import music_match as m
import qqmusic_ui as ui

NOW = datetime.datetime(2026, 12, 22, 12, 0)


class Fake:
    """Answers like QQ Music without the network."""
    songs = {'甲': dict(genre='Pop', language='国语', bpm=70), '乙': dict(genre='Rock', language='英语', bpm=130)}

    def find(self, title, artist=''):
        return {'id': ord(title[0]), 'mid': 'x', 'title': title, 'artist': artist} if title in self.songs else None

    def facts(self, song):
        row = self.songs.get(song['title'], dict(genre='Pop', language='国语', bpm=72))
        return {**row, 'year': '2020', 'intro': '', 'seconds': 200}

    def similar(self, song):
        names = {'甲': [('新一', '丙'), ('甲', '歌手A'), ('新一 (伴奏)', '丙'), ('新二', '丁'), ('大合唱', 'a/b/c/d'), ('新三', '戊')],
                 '乙': [('摇一', '己')]}[song['title']]
        return [{'id': 9000 + i, 'mid': 'y', 'title': t, 'artist': a, 'bpm': 72, 'seconds': 200} for i, (t, a) in enumerate(names)]


def data(**extra):
    return {'tracks': [{'title': '甲', 'artist': '歌手A', 'plays': 5, 'last': '2026-12-21 10:00'},
                       {'title': '乙', 'artist': '歌手B', 'plays': 5, 'last': '2026-08-01 10:00'}], **extra}


class Taste(unittest.TestCase):
    def test_recent_songs_weigh_more_and_skipped_less(self):
        self.assertEqual([r['title'] for r in m.favourites(data(), NOW)], ['甲', '乙'])
        d = data(); d['tracks'][0]['skipped'] = 5; d['tracks'][1]['last'] = '2026-12-21 10:00'
        self.assertEqual(m.favourites(d, NOW)[0]['title'], '乙')

    def test_lists_from_the_player_are_used(self):
        d = data(lists={'recent': [{'title': '丙歌', 'artist': 'x', 'liked': True}], 'liked': []})
        self.assertIn('丙歌', [r['title'] for r in m.favourites(d, NOW)])

    def test_analysis_adds_up(self):
        a = m.analyse(Fake(), data(), NOW)
        self.assertAlmostEqual(sum(s for _, s in a['genre']), 1); self.assertEqual(a['genre'][0][0], 'Pop'); self.assertIn('初步', m.describe(a))

    def test_suggestions_are_new_songs_with_reasons(self):
        got = m.recommend(Fake(), data(), NOW)
        names = [r['title'] for r in got]
        self.assertEqual(names[:2], ['新一', '新二']); self.assertNotIn('甲', names); self.assertNotIn('新一 (伴奏)', names); self.assertNotIn('大合唱', names)
        self.assertIn('和《甲》相似', got[0]['reason']); self.assertIn('慢节奏', got[0]['reason'])

    def test_dislikes_and_recent_offers(self):
        self.assertNotIn('新一', [r['title'] for r in m.recommend(Fake(), data(disliked_artists=['丙']), NOW)])
        offered = data(offered=[{'key': m.song_key('新一', '丙'), 'at': '2026-12-22 09:00'}])
        self.assertNotEqual(m.recommend(Fake(), offered, NOW)[0]['title'], '新一')
        self.assertEqual({r['title'] for r in m.recommend(Fake(), data(), NOW, like=('乙', ''))}, {'摇一'})
        with self.assertRaises(ValueError): m.recommend(Fake(), data(), NOW, like=('没有', ''))

    def test_which_messages(self):
        for t in ('分析一下我最近听的歌', '那放一首类似的', '按我的口味放一首', '这首不好听', '推荐几首歌'): self.assertTrue(m.is_music_turn(t), t)
        for t in ('播放周杰伦的晴天', '暂停', '你喜欢什么音乐', '剪个视频再推荐配乐', '晚安'): self.assertFalse(m.is_music_turn(t), t)


class Rows(unittest.TestCase):
    def page(self, rows, left=500):
        out = []
        for i, (title, artist, liked) in enumerate(rows):
            y = 600 + 87 * i
            out += [('HyperlinkControl', title, left, y), ('HyperlinkControl', artist, left, y + 32), ('HyperlinkControl', '专辑：x', left + 600, y + 15),
                    ('TextControl', '时长：03:00', left + 850, y + 16), ('ButtonControl', '取消喜欢' if liked else '我喜欢', left + 280, y + 9)]
        return out

    def test_rows_pair_title_singer_and_heart(self):
        rows = ui.rows_from(self.page([('晴天', '歌手：周杰伦', True), ('画沙', '袁咏琳 / 周杰伦', False)]))
        self.assertEqual([(r['title'], r['artist'], r['liked']) for r in rows], [('晴天', '周杰伦', True), ('画沙', '袁咏琳/周杰伦', False)])

    def test_never_a_different_singer_or_medley(self):
        rows = [dict(title=t, artist=a, y=i) for i, (t, a) in enumerate((('小相思&深夜鱼塘', 'Seven'), ('深夜鱼塘 (Live片段)', '花粥'), ('深夜鱼塘', '花粥')))]
        self.assertEqual(ui.choose(rows, '深夜鱼塘', '花粥')['y'], 2)
        self.assertIsNone(ui.choose(rows[:1], '深夜鱼塘', '花粥')); self.assertIsNone(ui.choose(rows[:1], '深夜鱼塘')); self.assertIsNone(ui.choose(rows, '不存在', ''))


class App(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / 'l.json'; self.file.write_text(json.dumps(data(), ensure_ascii=False), encoding='utf-8')
        for name, value in (('LISTEN_FILE', str(self.file)), ('SONGS', Fake()), ('refresh_music_lists', lambda force=False: True)):
            p = patch.object(agent, name, value); p.start(); self.addCleanup(p.stop)

    def test_plays_the_first_that_works_and_reports_failure(self):
        good, bad = '照这句说：已经在 QQ音乐 里放上《x》了', '照这句说：' + agent.MUSIC_LIMITS_TEXT
        with patch.object(agent, 'qqmusic_play', side_effect=[bad, good]) as play:
            self.assertIn('正在放：《新二》', agent.music('similar'))
        self.assertEqual(play.call_count, 2)
        self.assertEqual([o['key'] for o in json.loads(self.file.read_text(encoding='utf-8'))['offered']], [m.song_key('新二', '丁')])
        with patch.object(agent, 'qqmusic_play', return_value=bad): self.assertIn('没放成', agent.music('similar'))
        with patch.object(agent, 'qqmusic_play') as play: agent.music('similar_list')
        play.assert_not_called()

    def test_opinions(self):
        with patch.object(agent, 'music_control', return_value={'COUNT': '0'}): self.assertIn('没有在放', agent.music('like'))
        with patch.object(agent, 'music_control', return_value={'COUNT': '1', 'TITLE': '甲', 'ARTIST': '歌手A'}): agent.music('dislike')
        self.assertTrue(agent._load_listen()['tracks'][0]['disliked'])

    def test_finished_or_skipped(self):
        seen, status = {}, lambda t: {'COUNT': '1', 'STATUS': 'Playing', 'TITLE': t, 'ARTIST': ''}
        for title, ticks in (('丙', 3), ('甲', 13), ('乙', 3), ('丙', 1)):
            for _ in range(ticks): agent._listening_step(seen, dict(status(title), ARTIST={'甲': '歌手A', '乙': '歌手B'}.get(title, '')), 15)
        t = agent._load_listen()['tracks']; self.assertEqual((t[0].get('finished'), t[1].get('skipped')), (1, 1))


if __name__ == '__main__':
    unittest.main()
