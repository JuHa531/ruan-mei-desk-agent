"""Local permission preferences and request-scoped, single-use approvals."""
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import threading
import time
import uuid
from contextlib import contextmanager

from action_risk import NORMAL, assess

CONTEXT = threading.local()
MODES = ('ask', 'auto', 'full')
APPROVAL_TIMEOUT = 600      # seconds; the user chose 10 minutes
SAFEWORD_TRIES = 5
SAFEWORD_MIN = 4
SAFEWORD_LOCK = 600         # seconds, after SAFEWORD_TRIES wrong words in a row


def authorized():
    return bool(getattr(CONTEXT, 'approved', False))


@contextmanager
def approval_scope():
    previous = authorized()
    CONTEXT.approved = True
    try:
        yield
    finally:
        CONTEXT.approved = previous


class PermissionStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.mode = 'auto'
        self.pending = {}
        self.turns = {}
        self.safeword = None        # {'salt', 'hash'}; the word itself is never stored
        self.wrong = 0              # wrong words in a row, wherever they were typed
        self.locked_until = 0       # kept in the file, so a restart does not unlock
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if data.get('mode') in MODES:
                self.mode = data['mode']
            word = data.get('safeword')
            if isinstance(word, dict) and word.get('salt') and word.get('hash'):
                self.safeword = word
                self.wrong = int(data.get('wrong') or 0)
                self.locked_until = float(data.get('locked_until') or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def _write(self):
        data = {'mode': self.mode}
        if self.safeword:
            data['safeword'] = self.safeword
            if self.wrong:
                data['wrong'] = self.wrong
            if self.locked_until:
                data['locked_until'] = self.locked_until
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data), encoding='utf-8')
        os.replace(tmp, self.path)

    def state(self):
        return {'mode': self.mode, 'safeword_set': bool(self.safeword)}

    @staticmethod
    def _digest(word, salt):
        return hashlib.pbkdf2_hmac('sha256', word.strip().encode('utf-8'), bytes.fromhex(salt), 200_000).hex()

    def safeword_ok(self, word):
        return bool(self.safeword and isinstance(word, str) and word.strip() and hmac.compare_digest(
            self._digest(word, self.safeword['salt']), self.safeword['hash']))

    def _check_lock(self):
        # min(): a clock set back must not stretch the lock.
        left = min(self.locked_until - time.time(), SAFEWORD_LOCK)
        if left > 0:
            raise ValueError('安全词连续输错太多次，已锁定，约 %d 分钟后再试' % max(1, math.ceil(left / 60)))

    def _try_word(self, word):
        """Whether the word is right; counts wrong ones and locks. Caller holds the lock."""
        self._check_lock()
        right = self.safeword_ok(word)
        if right and not (self.wrong or self.locked_until):
            return True
        self.wrong = 0 if right else self.wrong + 1
        self.locked_until = 0
        if self.wrong >= SAFEWORD_TRIES:
            self.wrong, self.locked_until = 0, time.time() + SAFEWORD_LOCK
        self._write()
        return right

    def _require_word(self, word, missing, wrong):
        if not isinstance(word, str) or not word.strip():
            self._check_lock()
            raise ValueError(missing)
        if not self._try_word(word):
            self._check_lock()
            raise ValueError('%s，再错 %d 次会锁定 %d 分钟' % (wrong, SAFEWORD_TRIES - self.wrong, SAFEWORD_LOCK // 60))

    def set_safeword(self, new, old=''):
        if not isinstance(new, str) or len(new.strip()) < SAFEWORD_MIN:
            raise ValueError('安全词至少 %d 个字' % SAFEWORD_MIN)
        with self.lock:
            if self.safeword:
                self._require_word(old, '请输入原来的安全词', '原来的安全词不对')
            salt = os.urandom(16).hex()
            self.safeword = {'salt': salt, 'hash': self._digest(new, salt)}
            self._write()
        return self.state()

    def save(self, mode, word=None):
        if mode not in MODES:
            raise ValueError('无效的权限模式')
        with self.lock:
            # MODES runs from strictest to loosest; tightening is always free.
            if self.safeword and MODES.index(mode) > MODES.index(self.mode):
                self._require_word(word, '放宽审批方式需要安全词', '安全词不对')
            self.mode = mode
            self._write()
        return self.state()

    def begin(self, request_id):
        if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', request_id):
            raise ValueError('无效的请求 ID')
        with self.lock:
            if request_id in self.turns:
                raise ValueError('请求已在运行')
            event = self.turns[request_id] = threading.Event()
        return event

    def finish(self, request_id):
        with self.lock:
            self.turns.pop(request_id, None)
            for token, item in list(self.pending.items()):
                if item['request_id'] == request_id:
                    self.pending.pop(token, None)

    def cancel(self, request_id):
        with self.lock:
            event = self.turns.get(request_id)
            if event:
                event.set()

    def decide(self, token, allow, word=None):
        if type(allow) is not bool:
            raise ValueError('批准结果必须为布尔值')
        with self.lock:
            item = self.pending.get(token)
            if item is None or item['event'].is_set():
                raise ValueError('批准请求已失效')
            if allow and item['extreme']:
                try:
                    self._require_word(word, '这个操作需要安全词，请在梅梅主界面批准', '安全词不对')
                except ValueError:
                    if self.locked_until > time.time():
                        item['event'].set()     # stays refused
                    raise
            item['allow'] = allow
            item['event'].set()

    def ask(self, request_id, name, args, emit, cancelled, reason='', extreme=False):
        token = uuid.uuid4().hex
        if extreme and not self.safeword:
            raise RuntimeError('这个操作需要安全词（%s），但你还没有设定。请先点主界面上方的「权限」设定安全词，再让我做一次。' % reason)
        item = dict(request_id=request_id, event=threading.Event(), allow=False,
                    extreme=bool(extreme))
        with self.lock:
            self.pending[token] = item
        try:
            emit(dict(type='approval', token=token, name=name, args=args, reason=reason,
                      extreme=bool(extreme), timeout=APPROVAL_TIMEOUT))
            deadline = time.monotonic() + APPROVAL_TIMEOUT
            while not item['event'].wait(1):
                if cancelled.is_set():
                    raise RuntimeError('任务已停止')
                if time.monotonic() >= deadline:
                    raise RuntimeError('等了 %d 分钟没有收到你的批准，已自动取消，这一步没有执行' % (APPROVAL_TIMEOUT // 60))
                emit({'type': 'heartbeat'})  # Detect a closed client while waiting.
            if cancelled.is_set() or not item['allow']:
                raise RuntimeError('你已拒绝本次操作，任务已停止')
        finally:
            with self.lock:
                self.pending.pop(token, None)


def sensitive(name, args, workdir, high_risk_command):
    return assess(name, args, workdir, high_risk_command)[0] != NORMAL


def tool_limits(text):
    """Only explicit maximum/limit phrasing changes the unbounded default."""
    number = r'(\d+|[一二两三四五六七八九十百]+)'
    def parse(value):
        if value.isdigit():
            return int(value)
        digits = dict(zip('一二两三四五六七八九', [1,2,2,3,4,5,6,7,8,9]))
        total = current = 0
        for char in value:
            if char in '十百':
                total += (current or 1) * (10 if char == '十' else 100)
                current = 0
            else:
                current = digits[char]
        return total + current
    prefix = r'(?:最多|至多|不超过|限定|限制(?:为)?|仅限|只(?:能)?(?:允许)?)\s*(?:调用|使用|执行)?\s*'
    rounds = re.search(prefix + number + r'\s*轮', text)
    calls = re.search(prefix + number + r'\s*(?:次工具(?:调用)?|个工具|次调用)', text)
    return (parse(rounds[1]) if rounds else None, parse(calls[1]) if calls else None)


SETTINGS = PermissionStore(Path(__file__).with_name('permissions.local.json'))
