"""Reading and starting songs in the QQ Music window (checked on 22.76).

The window is read through UI Automation.  Clicks are messages sent to its own
window, so the user's mouse never moves.  A row shows the title as a link and
the singer as a second link just below it.
"""
import ctypes
import re
import time
from ctypes import wintypes

from music_match import plain

WHEEL, MOVE, DOWN, UP, DOUBLE = 0x20A, 0x200, 0x201, 0x202, 0x203


def walk(control, depth=0):
    yield control
    if depth < 40:
        try:
            children = control.GetChildren()
        except Exception:
            return
        for child in children:
            yield from walk(child, depth + 1)


def rows_from(controls):
    """[{title, artist, liked, y}] top to bottom, from (type, name, left, top) tuples.

    Every row has one 「时长：…」 text, level with the gap between title and singer.
    """
    links = [c for c in controls if c[0] == 'HyperlinkControl' and not c[1].startswith('专辑：')]
    hearts = [c for c in controls if c[0] == 'ButtonControl' and c[1] == '取消喜欢']
    out = []
    for kind, name, left, top in controls:
        if kind != 'TextControl' or not name.startswith('时长：'):
            continue
        titles = [c for c in links if c[2] < left and 2 <= top - c[3] <= 30]
        singers = [c for c in links if c[2] < left and 2 <= c[3] - top <= 30]
        if titles and singers:
            title = min(titles, key=lambda c: c[2])
            singer = min(singers, key=lambda c: abs(c[2] - title[2]))
            artist = re.sub(r'\s*[,/]\s*', '/', singer[1].replace('歌手：', '', 1)).strip()
            out.append({'title': title[1], 'artist': artist, 'liked': any(abs(h[3] - top) <= 20 for h in hearts), 'y': title[3]})
    return sorted(out, key=lambda r: r['y'])


def choose(rows, title, artist=''):
    """The row that is this song, or None.  A wrong singer is never accepted."""
    wanted, names = plain(title), [plain(a) for a in re.split(r'[/、,&]', artist or '') if plain(a)]

    def rank(row):
        got = plain(row['title'])
        if not wanted or wanted not in got or (names and not any(n in plain(row['artist']) for n in names)):
            return None
        exact = row['title'].strip().lower() == title.strip().lower()
        clip = bool(re.search(r'片段|伴奏|DJ|铃声|加速|变速', row['title'])) and not re.search(r'片段|伴奏|DJ|铃声|加速|变速', title)
        return (not exact, got != wanted, clip, row['y'])
    ranked = sorted((rank(r), i) for i, r in enumerate(rows) if rank(r) is not None)
    if not ranked or ranked[0][0][1] and not names:
        return None
    return rows[ranked[0][1]]


class Player:
    def __init__(self, window):
        self.window, self.handle = window, window.NativeWindowHandle
        self.user = ctypes.WinDLL('user32')
        self.user.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t,
                                                  wintypes.UINT, wintypes.UINT, ctypes.c_void_p]

    def controls(self):
        out = []
        for c in walk(self.window):
            try:
                name = (c.Name or '').strip()
                if name:
                    r = c.BoundingRectangle
                    out.append((c.ControlTypeName, name, r.left, r.top))
            except Exception:
                continue
        return out

    def rows(self):
        area = self.window.BoundingRectangle
        return [r for r in rows_from(self.controls()) if area.top + 100 < r['y'] < area.bottom - 190]

    def _mouse(self, x, y, *messages):
        point = wintypes.POINT(x, y)
        self.user.ScreenToClient(wintypes.HWND(self.handle), ctypes.byref(point))
        place = (point.y << 16) | (point.x & 0xffff)
        for message, keys in messages:
            self.user.SendMessageTimeoutW(self.handle, message, keys, place, 2, 2000, None)
            time.sleep(0.05)

    def _blank(self, row):
        """An empty spot of the row, away from links and buttons."""
        area = self.window.BoundingRectangle
        return int(area.left + (area.right - area.left) * 0.62), row['y'] + 20

    def play(self, row):
        self._mouse(*self._blank(row), (MOVE, 0), (MOVE, 0), (DOWN, 1), (UP, 0), (DOUBLE, 1), (UP, 0))

    def open_list(self, label):
        """Open 「喜欢」 or 「最近播放」 in the left column; returns its song count."""
        for kind, name, left, top in self.controls():
            found = re.fullmatch(re.escape(label) + r'·(\d+)', name)
            if found and kind == 'TextControl':
                self._mouse(left + 20, top + 12, (MOVE, 0), (DOWN, 1), (UP, 0))
                time.sleep(2)
                return int(found.group(1))
        return 0

    def read(self, limit=60, seconds=45):
        """Songs of the open list from the top, scrolling as needed."""
        out, seen, still, end = [], set(), 0, time.time() + seconds
        area = self.window.BoundingRectangle
        x, y = (area.left + area.right) // 2 + 150, (area.top + area.bottom) // 2 + 60
        while len(out) < limit and still < 4 and time.time() < end:
            fresh = [r for r in self.rows() if (r['title'], r['artist']) not in seen]
            still = 0 if fresh else still + 1
            for row in fresh:
                seen.add((row['title'], row['artist']))
                out.append({k: row[k] for k in ('title', 'artist', 'liked')})
            # The wheel message carries screen coordinates, unlike the others.
            self.user.SendMessageTimeoutW(self.handle, WHEEL, (-360 & 0xffff) << 16, (y << 16) | (x & 0xffff), 2, 2000, None)
            time.sleep(0.25)
        return out[:limit]

    def search(self, text, focus, type_text, wait=8):
        """Search and return the result rows (typing helpers come from the caller)."""
        box = next((c for c in walk(self.window) if c.ControlTypeName == 'EditControl'), None)
        if box is None or not focus(box):
            return []
        before = [(r['title'], r['artist']) for r in self.rows()]
        type_text(box, text)
        box.SendKeys('{Enter}', waitTime=0.2)
        rows, end = [], time.time() + wait
        while time.time() < end:
            time.sleep(0.5)
            rows = self.rows()
            if rows and [(r['title'], r['artist']) for r in rows] != before:
                time.sleep(0.4)
                return self.rows()
        return rows
