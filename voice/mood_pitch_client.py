"""按语气微调整段音调：判断语气，需要时才启动处理进程；任何失败都返回原始音频。"""
import base64
import json
import os
import queue
import subprocess
import sys
import threading

from mood_pitch import mood_pitch

HERE = os.path.dirname(os.path.abspath(__file__))
TIMEOUT = 15
IDLE_SECONDS = 1800
_lock = threading.Lock()
_process = None
_replies = None
_timer = None


def _stop():
    global _process
    process, _process = _process, None
    if process:
        try:
            process.kill()
            process.wait(5)
            process.stdin.close()
            process.stdout.close()
        except (OSError, subprocess.SubprocessError):
            pass


def _idle_stop(process):
    with _lock:
        if _process is process:
            _stop()


def _start(python):
    global _process, _replies
    logs = os.path.join(os.path.dirname(HERE), 'logs')
    os.makedirs(logs, exist_ok=True)
    with open(os.path.join(logs, 'mood-pitch.log'), 'ab') as log:
        _process = subprocess.Popen([python, '-X', 'utf8', os.path.join(HERE, 'mood_pitch_worker.py')],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                    text=True, encoding='ascii',
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    _replies = queue.Queue()

    def receive(process, replies):
        try:
            for line in process.stdout:
                replies.put(line)
        except (OSError, ValueError):
            pass
        replies.put(None)
    threading.Thread(target=receive, args=(_process, _replies), daemon=True).start()


def apply_mood_pitch(settings, data, text):
    """settings: {"enabled": true, "python": 带 librosa 的解释器}。返回 (音频, 语气)。"""
    global _timer
    python = str(settings.get('python') or '')
    if not settings.get('enabled') or not os.path.isfile(python):
        return data, ''
    mood, shift = mood_pitch(text)
    if not shift:
        return data, mood
    with _lock:
        if _timer:
            _timer.cancel()
        try:
            if _process is None or _process.poll() is not None:
                _stop()
                _start(python)
            _process.stdin.write(json.dumps({'wav': base64.b64encode(data).decode('ascii'), 'shift': shift}) + '\n')
            _process.stdin.flush()
            line = _replies.get(timeout=TIMEOUT)
            if line is None:
                raise RuntimeError('处理进程退出')
            result = json.loads(line)
            if 'wav' not in result:
                raise RuntimeError(result.get('error'))
            out = base64.b64decode(result['wav'])
        except (OSError, ValueError, RuntimeError, queue.Empty) as e:
            sys.stderr.write('[语气音调] 跳过，保留原始音频：%s %s\n' % (type(e).__name__, e))
            _stop()
            return data, mood
        _timer = threading.Timer(IDLE_SECONDS, _idle_stop, (_process,))
        _timer.daemon = True
        _timer.start()
        return out, mood
