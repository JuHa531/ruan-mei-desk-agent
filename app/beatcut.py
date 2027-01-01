"""Beat-synced videos: find the beats, choose the shots, and write both a
preview file and a 剪映 project whose every cut can still be changed.

User decisions (2026-12-22): everyday beat-cut videos; the result must be
editable in 剪映; material the user gives must be used, all of it.  Existing
剪映 projects are never opened or changed: each run makes a new folder.
"""
import array
import json
import math
import os
import re
import shutil
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from office_tools import FFMPEG, FFPROBE, run_hidden

VIDEO = ('.mp4', '.mov', '.mkv', '.avi', '.webm', '.m4v', '.flv')
PHOTO = ('.jpg', '.jpeg', '.png', '.webp', '.bmp')
LOCKED = ('.mflac', '.mgg', '.qmc0', '.qmc3', '.qmcflac', '.qmcogg', '.ncm', '.kgm', '.mmp4', '.tkm')
RATE, HOP = 11025, 110                          # 100 envelope values a second
FPS = RATE / HOP
US = 1_000_000
DRAFTS = os.path.join(os.environ.get('LOCALAPPDATA', ''), 'JianyingPro', 'User Data', 'Projects', 'com.lveditor.draft')

REQUEST_RE = re.compile(r'卡点|踩点|(?:剪|做|弄|生成|出)[^。！？\n]{0,10}(?:视频|短片|vlog|混剪)|(?:视频|素材)[^。！？\n]{0,10}(?:剪|混剪|做成)', re.I)
FOLLOW_RE = re.compile(r'素材|音乐|歌|视频|图片|文件|秒|分钟|剪|节奏|快|慢|开头|结尾|名字|叫|可以|好|行|对|就用|用|重新|[a-z]:[\\/]|\.\w{3,4}\b', re.I)


def is_video_turn(text, history):
    text = str(text or '')
    if REQUEST_RE.search(text):
        return True
    earlier = [str(m.get('content') or '') for m in (history or []) if isinstance(m, dict) and m.get('role') == 'user'][:-1][-3:]
    return bool(FOLLOW_RE.search(text) and any(REQUEST_RE.search(t) for t in earlier))


def unnamed(paths, said, agreed):
    """Files the user neither named nor agreed to; those must be asked about."""
    if agreed:
        return []
    said = said.replace('\\', '/').lower()
    known = lambda p: any(len(part) > 1 and part.lower() in said for part in
                          [os.path.basename(p), os.path.splitext(os.path.basename(p))[0], os.path.basename(os.path.dirname(p))])
    return [p for p in paths if not known(os.path.normpath(str(p)))]


TURN_NOTE = '''

【剪视频】卡点、混剪用 beat_video，只剪一段、拼接、变速、去声音这类单步操作用 edit_video。
素材和音乐都必须是他电脑上真实存在的文件：他给了素材就全部用上，不能漏。
他没说用哪些素材或哪首音乐，可以用 search_files 找，但找到后先列给他确认，他点头了再剪；不能自己编路径。做完说清：预览在哪、剪映工程叫什么、用了几段素材、节奏多快、哪里可能要他自己调。'''
TOOL = {'type': 'function', 'function': {
    'name': 'beat_video',
    'description': '按音乐节拍把素材剪成卡点视频：生成一个预览 mp4，和一个能在剪映里继续修改的工程。给的素材会全部用上。',
    'parameters': {'type': 'object', 'properties': {
        'materials': {'type': 'array', 'items': {'type': 'string'}, 'description': '视频或图片的路径，也可以是放素材的文件夹'},
        'music': {'type': 'string', 'description': '音乐文件路径'},
        'name': {'type': 'string', 'description': '作品名，也用作剪映工程名'},
        'seconds': {'type': 'number', 'description': '成片大约多少秒，不说就 30'},
        'music_start': {'type': 'number', 'description': '从音乐第几秒开始，不说就自动选最有劲的一段'}},
        'required': ['materials', 'music', 'name']}}}


# --- music -----------------------------------------------------------------
def envelopes(path):
    """(low, high) loudness, 100 values a second."""
    graph = ('[0:a:0]aresample=%d,aformat=channel_layouts=mono,asplit[a][b];[a]lowpass=f=150[l];[b]highpass=f=1500[h];[l][h]amerge=inputs=2[o]' % RATE)
    done = run_hidden([FFMPEG, '-v', 'error', '-i', path, '-filter_complex', graph, '-map', '[o]', '-f', 's16le', '-'],
                      capture_output=True, timeout=300)
    samples = array.array('h')
    samples.frombytes(done.stdout[:len(done.stdout) // 4 * 4])
    if len(samples) < RATE * 2 * 5:
        raise ValueError('这个音乐文件读不出来，或者不到 5 秒')
    low, high = samples[0::2], samples[1::2]
    count = len(low) // HOP
    loud = lambda band: [sum(map(abs, band[i * HOP:(i + 1) * HOP])) / HOP for i in range(count)]
    return loud(low), loud(high)


def onset_strength(bands):
    """How sharply the sound rises, with the slow changes removed."""
    count = len(bands[0])
    rise = [0.0] * count
    for band in bands:
        level = [math.log(v + 30) for v in band]
        for i in range(2, count):
            rise[i] += max(0.0, level[i] - level[i - 2])
    window, total, out = 80, 0.0, []
    prefix = [0.0]
    for v in rise:
        total += v
        prefix.append(total)
    for i, v in enumerate(rise):
        a, b = max(0, i - window), min(count, i + window)
        out.append(max(0.0, v - (prefix[b] - prefix[a]) / (b - a)))
    spread = math.sqrt(sum(v * v for v in out) / count) or 1.0
    return [v / spread for v in out]


def find_beats(strength):
    """(beats a minute, [beat times in seconds]) by dynamic programming."""
    count = len(strength)
    best, period = -1.0, 50
    for lag in range(int(FPS * 60 / 190), int(FPS * 60 / 60) + 1):
        score = sum(strength[i] * strength[i + lag] for i in range(0, count - lag)) / (count - lag)
        # Doubling must also fit: a lag that is only half a beat misses there.
        if count > 3 * lag:
            score += 0.5 * sum(strength[i] * strength[i + 2 * lag] for i in range(0, count - 2 * lag)) / (count - 2 * lag)
        score *= math.exp(-0.5 * (math.log2(lag / (FPS * 60 / 118)) / 0.9) ** 2)
        if score > best:
            best, period = score, lag
    total, back = strength[:], [-1] * count
    steps = [(d, -100 * math.log(d / period) ** 2 / 4) for d in range(period // 2, period * 2)]
    for i in range(period // 2, count):
        gain, where = 0.0, -1
        for d, cost in steps:
            if d > i:
                break
            value = total[i - d] + cost
            if value > gain:
                gain, where = value, i - d
        total[i] += gain
        back[i] = where
    at = max(range(max(0, count - 2 * period), count), key=lambda i: total[i])
    beats = []
    while at >= 0:
        beats.append(at / FPS)
        at = back[at]
    beats.reverse()
    if len(beats) < 8:
        raise ValueError('这段音乐找不到清楚的节拍')
    middle = sorted(b - a for a, b in zip(beats, beats[1:]))[len(beats) // 2]
    return 60 / middle, beats


def study_music(path):
    low, high = envelopes(path)
    bpm, beats = find_beats(onset_strength((low, high)))
    loud = [math.log(a + b + 1) for a, b in zip(low, high)]
    # The first beat of a bar usually has the most bass.
    bass = [max(low[int(t * FPS):int(t * FPS) + 12] or [0]) for t in beats]
    first = max(range(4), key=lambda k: sum(bass[k::4]) / max(1, len(bass[k::4])))
    return {'bpm': bpm, 'beats': beats, 'first': first, 'loud': loud, 'seconds': len(low) / FPS}


def cut_times(music, seconds, start=None, least=1):
    """Cut moments (seconds in the music), denser where it is louder.

    Every shot runs a whole number of beats.  `least` shots are needed so that
    all material fits; the cuts get shorter before anything is left out.
    """
    beats, loud = music['beats'], music['loud']
    level = lambda a, b: sum(loud[int(a * FPS):max(int(a * FPS) + 1, int(b * FPS))]) / max(1, int(b * FPS) - int(a * FPS))
    bars = list(range(music['first'], len(beats), 4))
    seconds = min(seconds, music['seconds'])
    if start is None:
        fits = [i for i in bars if beats[i] + seconds <= music['seconds']] or bars[:1]
        begin = max(fits, key=lambda i: level(beats[i], beats[i] + seconds))
    else:
        begin = min(range(len(beats)), key=lambda i: abs(beats[i] - start))
    beat = 60 / music['bpm']
    inside = [i for i in range(begin, len(beats)) if beats[i] <= beats[begin] + seconds + beat / 2]
    middle = sorted(level(beats[i], beats[min(i + 4, len(beats) - 1)]) for i in inside[::4])
    middle = middle[len(middle) // 2]
    beats_for = lambda target: min((1, 2, 4, 8), key=lambda n: abs(math.log(n * beat / target)))
    for quick, calm in ((0.95, 1.9), (0.7, 1.2), (0.5, 0.7), (0.35, 0.35)):
        cuts, i = [], 0
        while i < len(inside) - 1:
            cuts.append(beats[inside[i]])
            here = level(beats[inside[i]], beats[inside[min(i + 4, len(inside) - 1)]])
            i += beats_for(quick if here >= middle else calm)
        cuts.append(beats[inside[-1]])
        if len(cuts) - 1 >= least:
            return cuts
    raise ValueError('素材有 %d 个，这个时长最多放得下 %d 个；把成片加长一点再试' % (least, len(cuts) - 1))


# --- shots -----------------------------------------------------------------
def probe(path):
    done = run_hidden([FFPROBE, '-v', 'error', '-show_entries', 'stream=codec_type,width,height,avg_frame_rate:stream_side_data=rotation:format=duration',
                       '-of', 'json', path], capture_output=True, timeout=60)
    data = json.loads(done.stdout or b'{}')
    stream = next((s for s in data.get('streams') or [] if s.get('codec_type') == 'video'), None)
    if not stream or not stream.get('width'):
        raise ValueError('读不了这个素材：%s' % os.path.basename(path))
    width, height = stream['width'], stream['height']
    if any(abs(int(float(d.get('rotation') or 0))) % 180 == 90 for d in stream.get('side_data_list') or []):
        width, height = height, width
    top, bottom = (stream.get('avg_frame_rate') or '0/1').split('/')
    photo = path.lower().endswith(PHOTO)
    return {'path': path, 'photo': photo, 'width': width, 'height': height, 'fps': float(top) / (float(bottom) or 1),
            'seconds': 3600.0 if photo else float((data.get('format') or {}).get('duration') or 0)}


def motion(clip):
    """[(time, movement, brightness)], four a second."""
    if clip['photo']:
        return []
    quick = ['-skip_frame', 'nokey'] if clip['seconds'] > 240 else []
    done = run_hidden([FFMPEG, '-v', 'error'] + quick + ['-i', clip['path'], '-an', '-vf',
                       'fps=4,scale=160:-2,signalstats,metadata=print:file=-', '-f', 'null', '-'], capture_output=True, timeout=600)
    rows, at, light = [], 0.0, 0.0
    for line in done.stdout.decode('utf-8', 'replace').split('\n'):
        if 'pts_time:' in line:
            at = float(line.split('pts_time:')[1].split()[0])
        elif 'signalstats.YAVG=' in line:
            light = float(line.split('=')[1])
        elif 'signalstats.YDIF=' in line:
            rows.append((at, float(line.split('=')[1]), light))
    return rows


def pick(clip, length, taken):
    """Start of the best unused stretch: lively, not black, no hidden cut."""
    if clip['photo']:
        return 0.0
    room = clip['seconds'] - length
    if room < 0:
        return None
    rows = clip['motion']
    usual = sorted(m for _, m, _ in rows)
    high = usual[int(len(usual) * .85)] if usual else 1.0
    best, where = None, None
    edge = min(0.3, room / 2)
    step = max(0.25, room / 400)
    for n in range(int((room - 2 * edge) / step) + 1):
        a = edge + n * step
        if any(a < q and p < a + length for p, q in taken):
            continue
        inside = [r for r in rows if a <= r[0] < a + length] or [(a, 0.0, 128.0)]
        score = sum(min(m, high) for _, m, _ in inside) / len(inside) / (high or 1)
        score -= 2 * (min(l for _, _, l in inside) < 26)
        score -= 1.5 * any(m > max(25, 4 * high) for t, m, _ in inside if t > a + 0.2)     # a cut inside the shot
        if best is None or score > best:
            best, where = score, a
    return where


def choose_shots(clips, cuts):
    """[(clip, source start, length)]: every clip at least once, in turn."""
    lengths = [b - a for a, b in zip(cuts, cuts[1:])]
    shots, taken = [None] * len(lengths), {id(c): [] for c in clips}
    # Short clips only fit in short slots, so they choose first.
    free = list(range(len(lengths)))
    for order, clip in sorted(enumerate(clips), key=lambda oc: oc[1]['seconds']):
        wish = order * len(lengths) / len(clips)
        for slot in sorted(free, key=lambda s: abs(s - wish)):
            at = pick(clip, lengths[slot], taken[id(clip)])
            if at is not None:
                shots[slot] = (clip, at, lengths[slot])
                taken[id(clip)].append((at, at + lengths[slot]))
                free.remove(slot)
                break
        else:
            raise ValueError('素材「%s」只有 %.1f 秒，比一拍还短，放不进去' % (os.path.basename(clip['path']), clip['seconds']))
    turn = 0
    for slot in free:
        beside = {id(shots[s][0]) for s in (slot - 1, slot + 1) if 0 <= s < len(shots) and shots[s]}
        options = [clips[(turn + k) % len(clips)] for k in range(len(clips))]
        options.sort(key=lambda c: (id(c) in beside, len(taken[id(c)]) / (2 if c['photo'] else min(c['seconds'], 60))))
        for reuse in (False, True):             # repeat a stretch only when nothing is left
            for clip in options:
                at = pick(clip, lengths[slot], [] if reuse else taken[id(clip)])
                if at is not None:
                    break
            if at is not None:
                break
        else:
            raise ValueError('素材太短，凑不够这么长的视频')
        shots[slot] = (clip, at, lengths[slot])
        taken[id(clip)].append((at, at + lengths[slot]))
        turn += 1
    # One clip's shots run in the order they were filmed.
    for clip in clips:
        slots = [i for i, s in enumerate(shots) if s[0] is clip]
        if len({round(lengths[i], 2) for i in slots}) == 1:
            for i, at in zip(slots, sorted(shots[i][1] for i in slots)):
                shots[i] = (clip, at, lengths[i])
    return shots


def canvas(clips):
    tall = sum(c['height'] > c['width'] for c in clips) * 2 > len(clips)
    moving = [c for c in clips if not c['photo']]
    fps = 60 if moving and sum(c['fps'] >= 50 for c in moving) * 2 > len(moving) else 30
    return (1080, 1920, fps) if tall else (1920, 1080, fps)


def fill_scale(clip, width, height):
    """剪映 fits a clip inside the canvas; enlarge it to fill when little is lost."""
    ratio = (clip['width'] / clip['height']) / (width / height)
    grow = max(ratio, 1 / ratio)
    return grow if grow <= 1.4 else 1.0


# --- output ----------------------------------------------------------------
def render(shots, music_path, music_start, size, target):
    width, height, fps = size
    total = sum(s[2] for s in shots)
    folder = tempfile.mkdtemp()

    def part(job):
        number, (clip, at, _), frames = job
        out = os.path.join(folder, '%04d.mp4' % number)
        grow = fill_scale(clip, width, height)
        fit = ('scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d' if grow > 1 else
               'scale=%d:%d:force_original_aspect_ratio=decrease,pad=%d:%d:(ow-iw)/2:(oh-ih)/2') % (width, height, width, height)
        source = ['-loop', '1', '-i', clip['path']] if clip['photo'] else ['-ss', '%.3f' % at, '-i', clip['path']]
        done = run_hidden([FFMPEG, '-v', 'error', '-y'] + source + ['-an', '-vf', fit + ',setsar=1,fps=%d,tpad=stop_mode=clone:stop_duration=1' % fps,
                           '-frames:v', str(frames), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                           '-g', str(fps * 2), out], capture_output=True, timeout=600)
        if done.returncode or not os.path.isfile(out):
            raise ValueError('这一段没剪出来：%s %s' % (os.path.basename(clip['path']), done.stderr.decode('utf-8', 'replace')[-160:]))
        return out
    try:
        # Whole frames from running totals, so rounding never drifts off the beat.
        jobs, passed, used = [], 0.0, 0
        for number, shot in enumerate(shots):
            passed += shot[2]
            frames = max(1, round(passed * fps) - used)
            used += frames
            jobs.append((number, shot, frames))
        with ThreadPoolExecutor(3) as pool:
            parts = list(pool.map(part, jobs))
        listing = os.path.join(folder, 'list.txt')
        with open(listing, 'w', encoding='utf-8') as handle:
            handle.writelines("file '%s'\n" % p.replace('\\', '/') for p in parts)
        done = run_hidden([FFMPEG, '-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', listing, '-ss', '%.3f' % music_start, '-i', music_path,
                           '-map', '0:v', '-map', '1:a:0', '-c:v', 'copy', '-af', 'afade=t=out:st=%.3f:d=1' % max(0, total - 1), '-c:a', 'aac', '-b:a', '192k',
                           '-t', '%.3f' % total, '-movflags', '+faststart', target], capture_output=True, timeout=600)
        if done.returncode or not os.path.isfile(target):
            raise ValueError('预览没有生成：%s' % done.stderr.decode('utf-8', 'replace')[-200:])
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _new_id():
    return str(uuid.uuid4()).upper()


_MATERIALS = ('ai_translates audio_balances audio_effects audio_fades audio_track_indexes audios beats canvases chromas color_curves digital_humans '
              'drafts effects flowers green_screens handwrites hsl images log_color_wheels loudnesses manual_deformations masks common_mask '
              'material_animations material_colors multi_language_refs placeholders plugin_effects primary_color_wheels realtime_denoises shapes '
              'smart_crops smart_relights sound_channel_mappings speeds stickers tail_leaders text_templates texts time_marks transitions '
              'video_effects video_trackings videos vocal_beautifys vocal_separations').split()


def draft_content(shots, music_path, music_start, music_seconds, size):
    """The project file: plain JSON, times in microseconds."""
    width, height, fps = size
    materials = {k: [] for k in _MATERIALS}
    media = {}

    def speed():
        item = {'curve_speed': None, 'id': _new_id(), 'mode': 0, 'speed': 1.0, 'type': 'speed'}
        materials['speeds'].append(item)
        return item['id']

    def segment(material, source, target, refs, volume, clip, order):
        return {'enable_adjust': True, 'enable_color_correct_adjust': False, 'enable_color_curves': True, 'enable_color_match_adjust': False,
                'enable_color_wheels': True, 'enable_lut': True, 'enable_smart_color_adjust': False, 'last_nonzero_volume': 1.0, 'reverse': False,
                'track_attribute': 0, 'track_render_index': 0, 'visible': True, 'id': _new_id(), 'material_id': material,
                'source_timerange': source, 'target_timerange': target, 'speed': 1.0, 'volume': volume, 'extra_material_refs': refs,
                'is_tone_modify': False, 'common_keyframes': [], 'keyframe_refs': [], 'render_index': order,
                'clip': clip, 'hdr_settings': {'intensity': 1.0, 'mode': 1, 'nits': 1000} if clip else None,
                **({'uniform_scale': {'on': True, 'value': 1.0}} if clip else {})}
    video, passed, used = [], 0.0, 0
    for clip, at, length in shots:
        if clip['path'] not in media:
            media[clip['path']] = _new_id()
            materials['videos'].append({
                'audio_fade': None, 'category_id': '', 'category_name': 'local', 'check_flag': 63487, 'crop_ratio': 'free', 'crop_scale': 1.0,
                'crop': {'%s_%s_%s' % (v, h, a): float((h == 'right') if a == 'x' else (v == 'lower')) for v in ('upper', 'lower') for h in ('left', 'right') for a in 'xy'},
                'duration': 10800 * US if clip['photo'] else int(clip['seconds'] * US), 'height': clip['height'], 'width': clip['width'],
                'id': media[clip['path']], 'material_id': media[clip['path']], 'local_material_id': '', 'material_name': os.path.basename(clip['path']),
                'media_path': '', 'path': clip['path'].replace('\\', '/'), 'type': 'photo' if clip['photo'] else 'video', 'has_audio': not clip['photo']})
        passed += length
        end = round(round(passed * fps) * US / fps)     # on a frame, like the preview
        grow = fill_scale(clip, width, height)
        look = {'alpha': 1.0, 'flip': {'horizontal': False, 'vertical': False}, 'rotation': 0.0, 'scale': {'x': grow, 'y': grow}, 'transform': {'x': 0.0, 'y': 0.0}}
        # The clips' own sound is only turned down, so it can be brought back.
        video.append(segment(media[clip['path']], {'start': int(at * US), 'duration': end - used}, {'start': used, 'duration': end - used}, [speed()], 0.0, look, 0))
        used = end
    song = _new_id()
    materials['audios'].append({'app_id': 0, 'category_id': '', 'category_name': 'local', 'check_flag': 3, 'copyright_limit_type': 'none',
                                'duration': int(music_seconds * US), 'effect_id': '', 'formula_id': '', 'id': song, 'local_material_id': song, 'music_id': song,
                                'name': os.path.basename(music_path), 'path': music_path.replace('\\', '/'), 'source_platform': 0, 'type': 'extract_music', 'wave_points': []})
    fade = {'fade_in_duration': 0, 'fade_out_duration': US, 'fade_type': 0, 'id': _new_id(), 'type': 'audio_fade'}
    materials['audio_fades'].append(fade)
    sound = segment(song, {'start': int(music_start * US), 'duration': min(used, int((music_seconds - music_start) * US))},
                    {'start': 0, 'duration': min(used, int((music_seconds - music_start) * US))}, [speed(), fade['id']], 1.0, None, 0)
    track = lambda kind, rows: {'attribute': 0, 'flag': 0, 'id': _new_id(), 'is_default_name': True, 'name': '', 'segments': rows, 'type': kind}
    platform = {'app_id': 3704, 'app_source': 'lv', 'app_version': '5.9.0', 'os': 'windows'}
    return {
        'canvas_config': {'height': height, 'ratio': 'original', 'width': width}, 'color_space': 0, 'cover': None, 'create_time': 0,
        'config': {'adjust_max_index': 1, 'attachment_info': [], 'combination_max_index': 1, 'export_range': None, 'extract_audio_last_index': 1,
                   'lyrics_recognition_id': '', 'lyrics_sync': True, 'lyrics_taskinfo': [], 'maintrack_adsorb': True, 'material_save_mode': 0,
                   'multi_language_current': 'none', 'multi_language_list': [], 'multi_language_main': 'none', 'multi_language_mode': 'none',
                   'original_sound_last_index': 1, 'record_audio_last_index': 1, 'sticker_max_index': 1, 'subtitle_keywords_config': None,
                   'subtitle_recognition_id': '', 'subtitle_sync': True, 'subtitle_taskinfo': [], 'system_font_list': [], 'video_mute': False,
                   'zoom_info_params': None},
        'duration': used, 'extra_info': None, 'fps': float(fps), 'free_render_index_mode_on': False, 'group_container': None, 'id': _new_id(),
        'keyframe_graph_list': [], 'keyframes': {k: [] for k in ('adjusts', 'audios', 'effects', 'filters', 'handwrites', 'stickers', 'texts', 'videos')},
        'last_modified_platform': platform, 'platform': dict(platform), 'materials': materials, 'mutable_config': None, 'name': '',
        'new_version': '110.0.0', 'relationships': [], 'render_index_track_mode_on': False, 'retouch_cover': None, 'source': 'default',
        'static_cover_image_path': '', 'time_marks': None, 'tracks': [track('video', video), track('audio', [sound])], 'update_time': 0, 'version': 360000}


def write_draft(content, name, preview, root=None):
    """Create a new project folder; returns its name."""
    root = root or DRAFTS
    if not os.path.isdir(root):
        raise ValueError('没找到剪映的草稿文件夹，剪映装好并打开过一次才会有')
    safe = re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', name).strip(' .')[:40] or '卡点视频'
    folder, number = safe, 2
    while os.path.exists(os.path.join(root, folder)):
        folder, number = '%s (%d)' % (safe, number), number + 1
    path = os.path.join(root, folder)
    os.makedirs(path)
    now = int(time.time() * US)
    meta = {'cloud_package_completed_time': '', 'draft_cloud_capcut_purchase_info': '', 'draft_cloud_last_action_download': False,
            'draft_cloud_materials': [], 'draft_cloud_purchase_info': '', 'draft_cloud_template_id': '', 'draft_cloud_tutorial_info': '',
            'draft_cloud_videocut_purchase_info': '', 'draft_cover': 'draft_cover.jpg', 'draft_deeplink_url': '', 'draft_enterprise_info': {},
            'draft_fold_path': path.replace('\\', '/'), 'draft_id': _new_id(), 'draft_is_ai_shorts': False, 'draft_is_article_video_draft': False,
            'draft_is_from_deeplink': 'false', 'draft_is_invisible': False, 'draft_materials': [{'type': t, 'value': []} for t in (0, 1, 2, 3, 6, 7, 8)],
            'draft_materials_copied_info': [], 'draft_name': folder, 'draft_new_version': '', 'draft_removable_storage_device': '',
            'draft_root_path': root.replace('\\', '/'), 'draft_segment_extra_info': [], 'draft_timeline_materials_size_': 0, 'draft_type': '',
            'tm_draft_cloud_completed': '', 'tm_draft_cloud_modified': 0, 'tm_draft_create': now, 'tm_draft_modified': now, 'tm_draft_removed': 0,
            'tm_duration': content['duration']}
    for file, data in (('draft_content.json', content), ('draft_meta_info.json', meta)):
        with open(os.path.join(path, file), 'w', encoding='utf-8') as handle:
            json.dump(data, handle, ensure_ascii=False, indent=4)
    run_hidden([FFMPEG, '-v', 'error', '-y', '-ss', '0.2', '-i', preview, '-frames:v', '1', '-vf', 'scale=640:-2', os.path.join(path, 'draft_cover.jpg')],
               capture_output=True, timeout=60)
    return folder


def gather(paths):
    """Files from paths and folders, in order; says what cannot be used."""
    out = []
    for path in paths:
        if os.path.isdir(path):
            found = sorted(os.path.join(path, f) for f in os.listdir(path) if f.lower().endswith(VIDEO + PHOTO))
            if not found:
                raise ValueError('这个文件夹里没有视频或图片：%s' % path)
            out += found
        elif not os.path.isfile(path):
            raise ValueError('找不到素材：%s' % path)
        elif not path.lower().endswith(VIDEO + PHOTO):
            raise ValueError('这个文件不是视频或图片：%s' % os.path.basename(path))
        else:
            out.append(path)
    out = list(dict.fromkeys(os.path.abspath(p) for p in out))
    if not out:
        raise ValueError('没有给素材')
    if len(out) > 80:
        raise ValueError('素材有 %d 个，一次最多 80 个' % len(out))
    return out


def make(materials, music_path, name, preview, seconds=30, music_start=None, drafts=None):
    if not FFMPEG or not FFPROBE:
        raise ValueError('找不到 ffmpeg，剪不了')
    if music_path.lower().endswith(LOCKED):
        raise ValueError('这是播放器加密的音乐文件，别的软件读不了，请换成 mp3、wav、flac 或 m4a')
    if not os.path.isfile(music_path):
        raise ValueError('找不到音乐文件：%s' % music_path)
    seconds = min(180.0, max(5.0, float(seconds or 30)))
    files = gather(materials)
    with ThreadPoolExecutor(3) as pool:
        clips = list(pool.map(probe, files))
        for clip, rows in zip(clips, pool.map(motion, clips)):
            clip['motion'] = rows
    music = study_music(music_path)
    cuts = cut_times(music, seconds, None if music_start is None else float(music_start), len(clips))
    shots = choose_shots(clips, cuts)
    size = canvas(clips)
    os.makedirs(os.path.dirname(preview) or '.', exist_ok=True)
    render(shots, music_path, cuts[0], size, preview)
    content = draft_content(shots, os.path.abspath(music_path), cuts[0], music['seconds'], size)
    folder = write_draft(content, name, preview, drafts)
    return {'draft': folder, 'preview': preview, 'shots': len(shots), 'clips': len(clips), 'bpm': music['bpm'], 'seconds': cuts[-1] - cuts[0],
            'music_from': cuts[0], 'size': size, 'padded': sum(fill_scale(c, size[0], size[1]) == 1.0 and abs(c['width'] / c['height'] - size[0] / size[1]) > .02 for c in clips)}
