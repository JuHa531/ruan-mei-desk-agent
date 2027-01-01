"""What the user's recent songs have in common, and similar songs to play.

User decisions (2026-12-22): QQ Music only; look at what is played often
lately; similar means genre and mood first, the same artist is fine; play the
result directly.  Song facts and similar songs come from QQ Music's own web
service, so every suggested song exists there.  Only song names are sent.
"""
import datetime
import json
import os
import re
import threading
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HEADERS = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://y.qq.com/', 'Content-Type': 'application/json'}
HALF_LIFE_DAYS = 30
SEEDS = 6
STAMP = '%Y-%m-%d %H:%M'
# Karaoke tracks, clips and speed edits are not songs to recommend.
_NOT_A_SONG_RE = re.compile(r'伴奏|片段|铃声|demo|钢琴版|纯音乐版|DJ|加速|变速|0\.\d+x|1\.\d+x|翻唱|原唱|reverb|slowed', re.I)

WANTS_RE = re.compile(
    r'(?:放|来|找|换|听|推荐)[^。！？\n]{0,8}(?:类似|相似|差不多|同类型|同风格)的?|(?:类似|相似|差不多|同类型|同风格|这种风格|这类|这种感觉|一样风格|像这首)[^。！？\n]{0,10}(?:歌|曲|音乐)|(?:歌|曲|音乐)[^。！？\n]{0,8}(?:类似|相似)'
    r'|推荐[^。！？\n]{0,10}(?:歌|曲|音乐)|(?:歌|曲|音乐)[^。！？\n]{0,6}推荐|(?:按|照|根据)[^。！？\n]{0,8}(?:口味|喜好|爱听)[^。！？\n]{0,8}(?:放|播|来|找)'
    r'|(?:爱听|口味|听歌喜好)[^。！？\n]{0,12}(?:放|播|来|找)|分析[^。！？\n]{0,12}(?:听的?歌|音乐|歌)|换一?首推荐|下一首推荐')
FEEDBACK_RE = re.compile(r'(?:这首|这歌|刚才那首|刚刚那首|现在这首)[^。！？\n]{0,8}(?:喜欢|好听|难听|不好听|讨厌|别再放|不想听)|(?:不|挺|很|好)?喜欢(?:这首|这歌|刚才那首|现在这首)|别再(?:放|推荐)(?:这首|这歌|他的歌|她的歌)')


def is_music_turn(text):
    text = str(text or '')
    if re.search(r'视频|电影|剪辑|卡点|配乐', text):
        return False
    return bool(WANTS_RE.search(text) or FEEDBACK_RE.search(text))


def plain(text):
    """Title or artist without version notes, for comparing."""
    return re.sub(r'[\W_]+', '', re.sub(r'[(（\[【《].*?[)）\]】》]', '', str(text or ''))).lower()


def song_key(title, artist):
    first = re.split(r'[/、,&]', str(artist or ''))[0]
    return plain(title) + '|' + plain(first)


def together(work, rows):
    """work(row) for all rows at once; a failed lookup gives None."""
    def safe(row):
        try:
            return work(row)
        except (OSError, ValueError, KeyError, TypeError):
            return None
    with ThreadPoolExecutor(8) as pool:
        return list(pool.map(safe, rows))


class Service:
    """QQ Music's public web service, with answers kept on disk."""

    def __init__(self, cache_file):
        self.cache_file = cache_file
        self.lock = threading.RLock()
        self.cache = None

    def _open(self, url, body=None):
        request = urllib.request.Request(url, data=json.dumps(body).encode('utf-8') if body else None, headers=HEADERS)
        with urllib.request.urlopen(request, timeout=12) as reply:
            return json.loads(reply.read().decode('utf-8', 'replace'))

    def _cached(self, key, load, days=30):
        with self.lock:
            if self.cache is None:
                try:
                    with open(self.cache_file, 'r', encoding='utf-8') as handle:
                        self.cache = json.load(handle)
                except (OSError, ValueError):
                    self.cache = {}
            row = self.cache.get(key)
        today = datetime.date.today()
        if row and (today - datetime.date.fromisoformat(row['day'])).days < days:
            return row['value']
        value = load()
        with self.lock:
            self.cache[key] = {'day': today.isoformat(), 'value': value}
            tmp = self.cache_file + '.tmp'
            os.makedirs(os.path.dirname(self.cache_file), exist_ok=True)
            with open(tmp, 'w', encoding='utf-8') as handle:
                json.dump(self.cache, handle, ensure_ascii=False)
            os.replace(tmp, self.cache_file)
        return value

    def _module(self, module, method, **param):
        reply = self._open('https://u.y.qq.com/cgi-bin/musicu.fcg',
                           {'comm': {'ct': 24, 'cv': 0}, 'a': {'module': module, 'method': method, 'param': param}})
        return (reply.get('a') or {}).get('data') or {}

    def find(self, title, artist=''):
        """The song itself: {id, mid, title, artist}, or None when unsure."""
        def load():
            name = re.sub(r'[(（].*?[)）]', '', title).strip() or title
            for singer in [s for s in re.split(r'[/、]', artist or '') if s.strip()] or ['']:
                query = urllib.parse.quote(('%s %s' % (singer, name)).strip())
                found = self._open('https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg?format=json&key=' + query)
                for item in (((found.get('data') or {}).get('song') or {}).get('itemlist') or []):
                    if plain(item.get('name')) == plain(name) and (not singer or plain(singer) in plain(item.get('singer'))):
                        return {'id': int(item['id']), 'mid': item['mid'], 'title': item['name'], 'artist': item['singer']}
            if re.search(r'[(（]', title):       # a live or cover version: the original has the same mood
                found = self._open('https://c.y.qq.com/splcloud/fcgi-bin/smartbox_new.fcg?format=json&key=' + urllib.parse.quote(name))
                for item in (((found.get('data') or {}).get('song') or {}).get('itemlist') or []):
                    if plain(item.get('name')) == plain(name):
                        return {'id': int(item['id']), 'mid': item['mid'], 'title': item['name'], 'artist': item['singer']}
            return None
        return self._cached('find:' + song_key(title, artist), load)

    def facts(self, song):
        def load():
            data = self._module('music.pf_song_detail_svr', 'get_song_detail_yqq', song_mid=song['mid'], song_id=song['id'])
            info, track = data.get('info') or {}, data.get('track_info') or {}
            first = lambda key: next((c.get('value') for c in (info.get(key) or {}).get('content') or [] if c.get('value')), '')
            return {'genre': first('genre'), 'language': first('lan'), 'year': str(first('pub_time'))[:4],
                    'intro': ' '.join(str(first('intro')).split())[:120], 'bpm': int(track.get('bpm') or 0), 'seconds': int(track.get('interval') or 0)}
        return self._cached('facts:%d' % song['id'], load, 180)

    def similar(self, song):
        def load():
            rows = self._module('music.recommend.TrackRelationServer', 'GetSimilarSongs', songid=song['id']).get('vecSong') or []
            return [{'id': t['id'], 'mid': t['mid'], 'title': t['name'], 'artist': '/'.join(s['name'] for s in t.get('singer') or []),
                     'bpm': int(t.get('bpm') or 0), 'seconds': int(t.get('interval') or 0)}
                    for t in (row.get('track') or {} for row in rows) if t.get('id') and t.get('name')]
        return self._cached('similar:%d' % song['id'], load, 14)


def weight(track, now):
    """Recent and finished plays count most; skipped songs count little."""
    try:
        age = max(0, (now - datetime.datetime.strptime(str(track.get('last')), STAMP)).days)
    except ValueError:
        age = 90
    plays, skipped = int(track.get('plays') or 1), int(track.get('skipped') or 0)
    value = max(0.1, plays - skipped) * 0.5 ** (age / HALF_LIFE_DAYS)
    return value * (2 if track.get('liked') else 1)


def favourites(data, now, limit=24):
    """Songs merged over versions, best first: the record of plays, QQ Music's
    own 「最近播放」 (newest first, so earlier counts more) and 「喜欢」."""
    merged = {}
    refused = {song_key(t.get('title'), t.get('artist')) for t in data.get('tracks') or [] if t.get('disliked')}
    # What she played as a suggestion says nothing about taste until he likes it.
    refused |= {o.get('key') for o in data.get('offered') or []} - {
        song_key(t.get('title'), t.get('artist')) for t in data.get('tracks') or [] if t.get('liked')}
    lists = data.get('lists') or {}
    listed = [(row, 1.5 * 0.97 ** i * (1.5 if row.get('liked') else 1)) for i, row in enumerate(lists.get('recent') or [])]
    listed += [(row, 0.5 * 0.98 ** i) for i, row in enumerate(lists.get('liked') or [])]
    for row, value in listed:
        key = song_key(row.get('title'), row.get('artist'))
        if key.strip('|') and key not in refused:
            item = merged.setdefault(key, {'title': row['title'], 'artist': row.get('artist') or '', 'score': 0.0, 'plays': 0})
            item['score'] += value
    for track in data.get('tracks') or []:
        key = song_key(track.get('title'), track.get('artist'))
        if not key.strip('|') or key in refused:
            continue
        row = merged.setdefault(key, {'title': track['title'], 'artist': track.get('artist') or '', 'score': 0.0, 'plays': 0})
        row['score'] += weight(track, now)
        row['plays'] += int(track.get('plays') or 1)
        if _NOT_A_SONG_RE.search(row['title']):
            row['title'] = track['title']
    return sorted(merged.values(), key=lambda r: -r['score'])[:limit]


def _shares(rows, key):
    total, out = sum(r['score'] for r in rows if r.get(key)), {}
    for row in rows:
        if row.get(key):
            out[row[key]] = out.get(row[key], 0) + row['score'] / total
    return sorted(out.items(), key=lambda kv: -kv[1])


def pace(bpm):
    return '' if not bpm else '慢' if bpm < 76 else '中速' if bpm < 110 else '快'


def analyse(service, data, now=None):
    """{'songs': [...with facts], 'genre'/'language'/'pace'/'artist': [(name, share)]}"""
    rows = favourites(data, now or datetime.datetime.now())
    def known_as(row):
        song = service.find(row['title'], row['artist'])
        facts = service.facts(song) if song else {}
        return song and {**row, **facts, 'song': song, 'pace': pace(facts['bpm'])}
    known = [row for row in together(known_as, rows) if row]
    lists = data.get('lists') or {}
    result = {'songs': known, 'counted': len(rows), 'plays': sum(r['plays'] for r in rows),
              'recent': len(lists.get('recent') or []), 'liked': len(lists.get('liked') or [])}
    for key in ('genre', 'language', 'pace'):
        result[key] = _shares(known, key)
    result['artist'] = _shares([dict(r, artist=re.split(r'[/、]', r['artist'])[0]) for r in rows], 'artist')
    return result


def recommend(service, data, now=None, like=None, limit=6):
    """Similar songs, best first, each with the reason it was picked.

    `like` = (title, artist) asks for songs like that one; otherwise the seeds
    are the songs played most lately.
    """
    now = now or datetime.datetime.now()
    if like:
        song = service.find(*like)
        if not song:
            raise ValueError('在 QQ音乐 里没找到《%s》' % like[0])
        seeds = [{'title': song['title'], 'score': 1.0, 'song': song, **service.facts(song)}]
    else:
        seeds = analyse(service, data, now)['songs'][:SEEDS]
        if not seeds:
            raise ValueError('听歌记录里还没有能在 QQ音乐 找到的歌')
    tracks = data.get('tracks') or []
    lists = data.get('lists') or {}
    known = tracks + (lists.get('recent') or []) + (lists.get('liked') or [])
    heard = {song_key(t.get('title'), t.get('artist')) for t in known} | {song_key(*like) if like else ''}
    refused = {plain(a) for a in data.get('disliked_artists') or []}
    offered = {o.get('key'): o.get('at', '') for o in data.get('offered') or []}
    lately = (now - datetime.timedelta(days=7)).strftime(STAMP)
    top = max(s['score'] for s in seeds)
    found = {}
    for seed, rows in zip(seeds, together(lambda seed: service.similar(seed['song']), seeds)):
        for rank, row in enumerate(rows or []):
            key = song_key(row['title'], row['artist'])
            if key in heard or _NOT_A_SONG_RE.search(row['title']) or row['artist'].count('/') > 2 or any(plain(a) in refused for a in row['artist'].split('/')):
                continue
            item = found.setdefault(key, {**row, 'key': key, 'score': 0.0, 'from': []})
            item['score'] += (seed['score'] / top) ** 0.5 * (1 - rank / 40)
            item['from'].append(seed)
    ranked = sorted(found.values(), key=lambda r: -r['score'])[:18]
    for item, facts in zip(ranked, together(service.facts, ranked)):
        facts = facts or {'genre': '', 'language': '', 'bpm': 0}
        seed = item['from'][0]
        item['genre'], item['language'], item['pace'] = facts['genre'], facts['language'], pace(facts['bpm'] or item['bpm'])
        same = [text for key, text in (('genre', facts['genre']), ('language', facts['language']), ('pace', item['pace'] and item['pace'] + '节奏'))
                if text and item.get(key) == (seed.get(key) or pace(seed.get('bpm')))]
        item['score'] += 0.3 * len(same)
        if offered.get(item['key'], '') > lately:
            item['score'] -= 2                  # suggested this week already
        item['reason'] = '和《%s》相似%s' % (seed['title'], '，同样是' + '、'.join(same) if same else '')
    ranked.sort(key=lambda r: -r['score'])
    out, singers = [], {}
    for item in ranked:
        singer = plain(item['artist'].split('/')[0])
        if singers.get(singer, 0) < 2:          # keep some variety
            singers[singer] = singers.get(singer, 0) + 1
            out.append(item)
    return out[:limit]


def describe(result):
    """The analysis as facts for the reply."""
    if not result['songs']:
        return '听歌记录里还没有能在 QQ音乐 查到资料的歌，暂时分析不了。'
    percent = lambda rows: '、'.join('%s %d%%' % (name, round(share * 100)) for name, share in rows[:4])
    lines = ['依据：QQ音乐最近播放的前 %d 首、喜欢列表前 %d 首，加上自己记的播放；取其中权重最高的 %d 首分析（越近、越常听占比越大）：'
             % (result['recent'], result['liked'], result['counted'])]
    for label, key in (('曲风', 'genre'), ('语种', 'language'), ('节奏', 'pace'), ('歌手', 'artist')):
        if result[key]:
            lines.append('%s：%s' % (label, percent(result[key])))
    lines.append('每首的资料：')
    for row in result['songs'][:12]:
        lines.append('- 《%s》%s｜%s' % (row['title'], row['artist'], '，'.join(x for x in (
            row['genre'], row['language'], row['pace'] and row['pace'] + '节奏', row['year'], row['intro']) if x)))
    if result['recent'] < 20:
        lines.append('记录还少，结论只能算初步印象，多听几天会更准。')
    return '\n'.join(lines)
