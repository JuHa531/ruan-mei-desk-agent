"""The small always-on-top reminder window in the bottom-right corner.

agent_server starts it when an alert opens; it asks the server what is open,
and leaves once everything has been answered.  It is a plain Win32 layered
window: Tk activates the first window it creates, which takes the keyboard
away from whatever the user is typing in, and it cannot draw smooth corners.
"""
import ctypes
import datetime
import json
import math
import os
import sys
import urllib.error
import urllib.request
from ctypes import wintypes

INK, MUTED, GOLD, MINT, DEEP, WARN = '#eef7f2', '#9dbbb1', '#e8cf97', '#8ee8d0', '#0c211b', '#f0b29a'
TOP, BOTTOM = (31, 66, 57), (13, 33, 28)        # the card's soft top-to-bottom wash
WIDTH, PAD, EDGE, CORNER, SHOWN = 372, 22, 26, 20, 3        # EDGE is room for the shadow
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', 'app-icon.png')
FONTS = os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts')
SERIF = ('NotoSerifSC-VF.ttf', 'NotoSerifSC-Bold.otf', 'STZHONGS.TTF', 'msyhbd.ttc')
SANS, SANS_BOLD = ('msyh.ttc', 'simsun.ttc'), ('msyhbd.ttc', 'msyh.ttc', 'simsun.ttc')
MUTEX = 'Local\\MeiMeiReminder%d'


def running(port):
    """Is a popup for this server already on screen?"""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenMutexW.restype = ctypes.c_void_p
    handle = kernel.OpenMutexW(0x00100000, False, MUTEX % port)
    if handle:
        kernel.CloseHandle(ctypes.c_void_p(handle))
    return bool(handle)


def when_text(alert, today=None):
    day, clock = alert['due'].split(' ')
    today = today or datetime.date.today()
    names = {today.isoformat(): '今天', (today - datetime.timedelta(days=1)).isoformat(): '昨天'}
    return '%s %s' % (names.get(day, day[5:].replace('-', '月') + '日'), clock)


def load_font(names, size, bold=False):
    from PIL import ImageFont
    for name in names:
        try:
            font = ImageFont.truetype(os.path.join(FONTS, name), size)
        except OSError:
            continue
        if bold and '-VF' in name:
            font.set_variation_by_axes([700])
        return font
    return ImageFont.load_default(size)


class Card:
    """Draws the alerts; `buttons` holds [(box, action, minutes, alert)] in image pixels."""

    def __init__(self, scale):
        self.scale = scale
        self.f_text, self.f_name = load_font(SERIF, self.px(18), True), load_font(SERIF, self.px(14), True)
        self.f_small, self.f_button = load_font(SANS, self.px(12)), load_font(SANS_BOLD, self.px(13))
        self.face = self.portrait(self.px(38))

    def px(self, value):
        return int(value * self.scale)

    def mask(self, width, height, radius):
        from PIL import Image, ImageDraw
        big = Image.new('L', (width * 4, height * 4), 0)
        ImageDraw.Draw(big).rounded_rectangle((0, 0, width * 4 - 1, height * 4 - 1), radius * 4, fill=255)
        return big.resize((width, height), Image.LANCZOS)

    def portrait(self, size):
        from PIL import Image
        try:
            face = Image.open(ICON).convert('RGBA')
        except OSError:
            return None                         # the picture is decoration only
        edge = face.width // 9                  # the icon's own rounded frame
        face = face.crop((edge, edge, face.width - edge, face.height - edge)).resize((size, size), Image.LANCZOS)
        face.putalpha(self.mask(size, size, size // 2))
        return face

    def blossom(self, size):
        """The five-petal mark of the main window, as a faint watermark."""
        from PIL import Image, ImageDraw
        big = Image.new('L', (size * 4, size * 4), 0)
        pen, mid, petal = ImageDraw.Draw(big), size * 2, size * 0.62
        for k in range(5):
            angle = math.radians(72 * k - 78)
            x, y = mid + math.cos(angle) * size * 1.12, mid + math.sin(angle) * size * 1.12
            pen.ellipse((x - petal, y - petal, x + petal, y + petal), fill=24)
        pen.ellipse((mid - size * .3, mid - size * .3, mid + size * .3, mid + size * .3), fill=24)
        mark = Image.new('RGBA', (size, size), MINT)
        mark.putalpha(big.resize((size, size), Image.LANCZOS))
        return mark

    def wrap(self, text, width, limit):
        lines = ['']
        for char in text:
            if lines[-1] and self.f_text.getlength(lines[-1] + char) > width:
                lines.append('')
            lines[-1] += char
        return lines if len(lines) <= limit else lines[:limit - 1] + [lines[limit - 1][:-1] + '…']

    def pill(self, x, y, label, action, alert, minutes=0, primary=False):
        px, height = self.px, self.px(34)
        width = int(self.f_button.getlength(label)) + px(32 if primary else 22)
        box = (x, y, x + width, y + height)
        hot = len(self.buttons) == self.hover
        self.buttons.append((box, action, minutes, alert))
        fill = ('#b4f5e4' if hot else MINT) if primary else (255, 255, 255, 50 if hot else 22)
        self.todo.append(('pill', box, fill))
        self.todo.append(('text', (x + width // 2, y + height // 2), label, self.f_button, DEEP if primary else INK, 'mm'))
        return x + width + px(8)

    def say(self, x, y, text, font, colour, anchor='la'):
        self.todo.append(('text', (x, y), text, font, colour, anchor))

    def block(self, alert, left, y):
        px, task = self.px, alert['kind'] == 'task'
        for line in self.wrap(alert['text'], px(WIDTH - 2 * PAD), self.lines):
            self.say(left, y, line, self.f_text, INK)
            y += px(27)
        y += px(3)
        when = when_text(alert)
        self.say(left, y, '原定%s，那时我没开着' % when if alert['missed'] else when, self.f_small, GOLD)
        y += px(29)
        x = self.pill(left, y, '完成' if task else '知道了', 'done' if task else 'dismiss', alert, primary=True)
        if task and alert['missed']:
            self.pill(x, y, '知道了，先留着', 'dismiss', alert)
        y += px(46)
        self.say(left, y + px(17), '稍后提醒', self.f_small, MUTED, 'lm')
        x = left + int(self.f_small.getlength('稍后提醒')) + px(12)
        for minutes, label in ((10, '10 分钟'), (30, '30 分钟'), (60, '1 小时')):
            x = self.pill(x, y, label, 'snooze', alert, minutes)
        return y + px(34)

    def draw(self, alerts, hover=-1, error=''):
        from PIL import Image, ImageDraw, ImageFilter
        self.buttons, self.todo, self.hover = [], [], hover
        self.lines = 4 if len(alerts) == 1 else 2      # several must still fit on the screen
        px, edge = self.px, self.px(EDGE)
        left = edge + px(PAD)
        name = left + px(50)
        self.say(name, edge + px(19), '阮·梅', self.f_name, INK)
        self.say(name, edge + px(41), '你不在的时候，错过了这些' if all(a['missed'] for a in alerts) else '到时间了', self.f_small, MUTED)
        y = edge + px(76)
        for number, alert in enumerate(alerts[:SHOWN]):
            if number:
                self.todo.append(('pill', (left, y + px(18), left + px(WIDTH - 2 * PAD), y + px(18) + max(1, px(1))), (255, 255, 255, 28)))
                y += px(36)
            y = self.block(alert, left, y)
        more = '还有 %d 条，处理完上面的就会显示' % (len(alerts) - SHOWN) if len(alerts) > SHOWN else ''
        for line, colour in ((more, MUTED), (error, WARN)):
            if line:
                self.say(left, y + px(14), line, self.f_small, colour)
                y += px(30)
        width, height = px(WIDTH), y + px(22) - edge
        wash = Image.new('RGB', (1, height))
        for row in range(height):
            wash.putpixel((0, row), tuple(round(a + (b - a) * row / height) for a, b in zip(TOP, BOTTOM)))
        card = wash.resize((width, height)).convert('RGBA')
        card.alpha_composite(self.blossom(px(118)), (width - px(92), 0), (0, px(24)))
        shape = self.mask(width, height, px(CORNER))
        card.putalpha(shape)
        image = Image.new('RGBA', (width + 2 * edge, height + 2 * edge), (0, 0, 0, 0))
        shadow = Image.new('L', image.size, 0)
        shadow.paste(shape.point(lambda v: v * 110 // 255), (edge, edge + px(6)))
        image.putalpha(shadow.filter(ImageFilter.GaussianBlur(px(9))))
        image.alpha_composite(card, (edge, edge))
        if self.face:
            image.alpha_composite(self.face, (left, edge + px(18)))
        for kind, box, *rest in self.todo:
            if kind == 'pill':
                w, h = box[2] - box[0], box[3] - box[1]
                shape = self.mask(w, h, h // 2)
                piece = Image.new('RGBA', (w, h), rest[0])
                if not isinstance(rest[0], str):
                    shape = shape.point(lambda v, a=rest[0][3]: v * a // 255)
                piece.putalpha(shape)
                image.alpha_composite(piece, box[:2])
        pen = ImageDraw.Draw(image)
        for kind, at, *rest in self.todo:
            if kind == 'text':
                pen.text(at, rest[0], font=rest[1], fill=rest[2], anchor=rest[3])
        return image


class Client:
    """What is open on the server, and the answers sent back."""

    def __init__(self, port):
        self.url = 'http://127.0.0.1:%d/api/alerts' % port
        self.alerts, self.error, self.lost = None, '', 0

    def call(self, body=None):
        data = json.dumps(body).encode('utf-8') if body else None
        request = urllib.request.Request(self.url, data=data, headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=5) as reply:
            return json.loads(reply.read())['alerts']

    def refresh(self):
        try:
            self.alerts, self.lost = self.call(), 0
        except (OSError, ValueError, KeyError):
            self.lost += 1
            if self.lost > 40:                  # about a minute: the program was closed
                self.alerts = []

    def answer(self, alert, action, minutes):
        self.error = ''
        try:
            self.alerts = self.call({'id': alert['id'], 'action': action, 'minutes': minutes})
        except urllib.error.HTTPError:
            self.refresh()                      # answered elsewhere; show what is left
        except OSError:
            self.error = '没能连上梅梅，这条还没有处理，请再点一次'


PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)


class WndClass(ctypes.Structure):
    _fields_ = [('style', wintypes.UINT), ('proc', PROC), ('extra', ctypes.c_int), ('wnd_extra', ctypes.c_int),
                ('instance', wintypes.HANDLE), ('icon', wintypes.HANDLE), ('cursor', wintypes.HANDLE),
                ('brush', wintypes.HANDLE), ('menu', wintypes.LPCWSTR), ('name', wintypes.LPCWSTR)]


class BitmapInfo(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('width', wintypes.LONG), ('height', wintypes.LONG), ('planes', wintypes.WORD),
                ('bits', wintypes.WORD), ('rest', wintypes.DWORD * 6)]


def native():
    user, gdi, kernel = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32'), ctypes.WinDLL('kernel32')
    H, I, U, P = wintypes.HANDLE, ctypes.c_int, wintypes.UINT, ctypes.c_void_p
    for lib, name, result, args in (
            (user, 'DefWindowProcW', ctypes.c_ssize_t, [H, U, ctypes.c_size_t, ctypes.c_ssize_t]),
            (user, 'CreateWindowExW', H, [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, I, I, I, I, H, H, H, P]),
            (user, 'LoadCursorW', H, [H, P]), (user, 'SetCursor', H, [H]), (user, 'GetDC', H, [H]), (user, 'ReleaseDC', I, [H, H]),
            (user, 'ShowWindow', I, [H, I]), (user, 'DestroyWindow', I, [H]), (user, 'SetTimer', P, [H, P, U, P]),
            (user, 'SetWindowPos', I, [H, H, I, I, I, I, U]), (user, 'TrackMouseEvent', I, [P]),
            (user, 'UpdateLayeredWindow', I, [H, H, P, P, H, P, wintypes.DWORD, P, wintypes.DWORD]),
            (user, 'GetMessageW', I, [P, H, U, U]), (user, 'DispatchMessageW', ctypes.c_ssize_t, [P]),
            (gdi, 'CreateCompatibleDC', H, [H]), (gdi, 'CreateDIBSection', H, [H, P, U, P, H, wintypes.DWORD]),
            (gdi, 'SelectObject', H, [H, H]), (gdi, 'DeleteObject', I, [H]), (gdi, 'DeleteDC', I, [H]),
            (kernel, 'GetModuleHandleW', H, [wintypes.LPCWSTR])):
        function = getattr(lib, name)
        function.restype, function.argtypes = result, args
    return user, gdi, kernel


class Window:
    def __init__(self, client):
        self.client = client
        self.user, self.gdi, kernel = native()
        self.card = Card(self.user.GetDpiForSystem() / 96)
        self.shown, self.hover, self.visible = None, -1, False
        self.arrow, self.hand = self.user.LoadCursorW(None, 32512), self.user.LoadCursorW(None, 32649)
        self._proc = PROC(self.message)         # keep a reference: Windows calls it
        kind = WndClass(proc=self._proc, instance=kernel.GetModuleHandleW(None), name='MeiMeiReminder')
        self.user.RegisterClassW(ctypes.byref(kind))
        # LAYERED, TOPMOST, TOOLWINDOW (not in the taskbar), NOACTIVATE
        self.handle = self.user.CreateWindowExW(0x80000 | 0x8 | 0x80 | 0x8000000, kind.name, '梅梅提醒', 0x80000000,
                                                0, 0, 1, 1, None, None, kind.instance, None)
        self.update()
        self.user.SetTimer(self.handle, 1, 1500, None)

    def update(self):
        self.client.refresh()
        self.paint()
        # Another topmost window may have covered it since.
        self.user.SetWindowPos(self.handle, -1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)

    def paint(self):
        alerts, now = self.client.alerts, (self.client.alerts, self.hover, self.client.error)
        if now == self.shown or alerts is None:
            return
        self.shown = now
        if not alerts:
            self.user.DestroyWindow(self.handle)
            return
        image = self.card.draw(alerts, self.hover, self.client.error)
        self.put(image)
        if not self.visible:
            self.visible = True
            self.user.ShowWindow(self.handle, 4)        # SHOWNOACTIVATE

    def put(self, image):
        from PIL import Image, ImageChops
        red, green, blue, alpha = image.split()
        red, green, blue = (ImageChops.multiply(c, alpha) for c in (red, green, blue))
        data = Image.merge('RGBA', (blue, green, red, alpha)).tobytes()
        width, height = image.size
        area = wintypes.RECT()
        self.user.SystemParametersInfoW(48, 0, ctypes.byref(area), 0)       # the desktop without the taskbar
        gap = self.card.px(EDGE - 16)
        at = wintypes.POINT(area.right - width + gap, area.bottom - height + gap)
        info, bits = BitmapInfo(40, width, -height, 1, 32), ctypes.c_void_p()
        screen = self.user.GetDC(None)
        memory = self.gdi.CreateCompatibleDC(screen)
        bitmap = self.gdi.CreateDIBSection(memory, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        ctypes.memmove(bits, data, len(data))
        old = self.gdi.SelectObject(memory, bitmap)
        blend = (ctypes.c_ubyte * 4)(0, 0, 255, 1)
        self.user.UpdateLayeredWindow(self.handle, screen, ctypes.byref(at), ctypes.byref(wintypes.SIZE(width, height)), memory,
                                      ctypes.byref(wintypes.POINT()), 0, blend, 2)
        self.gdi.SelectObject(memory, old)
        self.gdi.DeleteObject(bitmap)
        self.gdi.DeleteDC(memory)
        self.user.ReleaseDC(None, screen)

    def button_at(self, position):
        x, y = ctypes.c_short(position & 0xffff).value, ctypes.c_short(position >> 16 & 0xffff).value
        return next((i for i, (box, *_) in enumerate(self.card.buttons) if box[0] <= x < box[2] and box[1] <= y < box[3]), -1)

    def message(self, handle, message, w, l):
        if message == 0x113:                    # WM_TIMER
            self.update()
        elif message == 0x21:                   # WM_MOUSEACTIVATE: click without taking the keyboard
            return 3
        elif message == 0x200:                  # WM_MOUSEMOVE
            self.hover = self.button_at(l)
            self.user.SetCursor(self.hand if self.hover >= 0 else self.arrow)
            leave = (ctypes.c_size_t * 3)(24 | 2 << 32, handle, 0)
            self.user.TrackMouseEvent(leave)
            self.paint()
        elif message == 0x2A3:                  # WM_MOUSELEAVE
            self.hover = -1
            self.paint()
        elif message == 0x202:                  # WM_LBUTTONUP
            index = self.button_at(l)
            if index >= 0:
                _, action, minutes, alert = self.card.buttons[index]
                self.client.answer(alert, action, minutes)
                self.hover = -1
                self.paint()
        elif message == 0x2:                    # WM_DESTROY
            self.user.PostQuitMessage(0)
        else:
            return self.user.DefWindowProcW(handle, message, w, l)
        return 0

    def run(self):
        message = wintypes.MSG()
        while self.user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self.user.DispatchMessageW(ctypes.byref(message))


def main(port):
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CreateMutexW(None, False, MUTEX % port)
    if ctypes.get_last_error() == 183:          # another one is on screen
        return
    Window(Client(port)).run()


if __name__ == '__main__':
    main(int(sys.argv[1]))
