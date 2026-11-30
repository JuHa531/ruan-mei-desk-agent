"""Small loopback gateway; model processes exist only while recently in use."""
import argparse
import atexit
import ctypes
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
from local_security import LocalRequestHandler
from pet_controller import owned_process_job


def resume_owned_process(process):
    """Resume only the initial thread of our CREATE_SUSPENDED child."""
    from ctypes import wintypes
    class ThreadEntry(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('usage', wintypes.DWORD),
                    ('tid', wintypes.DWORD), ('pid', wintypes.DWORD),
                    ('priority', wintypes.LONG), ('delta', wintypes.LONG), ('flags', wintypes.DWORD)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Thread32First.argtypes = kernel.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
    kernel.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenThread.restype = wintypes.HANDLE
    kernel.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel.ResumeThread.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(4, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = ThreadEntry()
        entry.size = ctypes.sizeof(entry)
        found = kernel.Thread32First(snapshot, ctypes.byref(entry))
        while found:
            if entry.pid == process.pid:
                thread = kernel.OpenThread(2, False, entry.tid)
                if not thread:
                    raise ctypes.WinError(ctypes.get_last_error())
                try:
                    if kernel.ResumeThread(thread) == 0xFFFFFFFF:
                        raise ctypes.WinError(ctypes.get_last_error())
                    return
                finally:
                    kernel.CloseHandle(thread)
            found = kernel.Thread32Next(snapshot, ctypes.byref(entry))
        raise RuntimeError('找不到模型进程的启动线程')
    finally:
        kernel.CloseHandle(snapshot)


class Worker:
    def __init__(self, command, cwd, port, log, idle_seconds=60, startup_seconds=240):
        self.command, self.cwd, self.port, self.log = command, cwd, port, Path(log)
        self.idle_seconds, self.startup_seconds = idle_seconds, startup_seconds
        self.process = None
        self.job = None
        self.lock = threading.Lock()
        self.last_used = time.monotonic()
        self.ready = False
        self.error = None

    def stop_locked(self):
        process, self.process = self.process, None
        self.ready = False
        if self.job:
            kernel = ctypes.WinDLL('kernel32', use_last_error=True)
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            kernel.QueryInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
            kernel.TerminateJobObject(self.job, 0)
            # A venv launcher can exit before its interpreter. Wait for the
            # entire owned job, so DLL and log handles really are released.
            accounting = (ctypes.c_ubyte * 48)()
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if not kernel.QueryInformationJobObject(self.job, 1, accounting, 48, None):
                    break
                if int.from_bytes(bytes(accounting)[40:44], 'little') == 0:
                    break
                time.sleep(.05)
            kernel.CloseHandle(self.job)
            self.job = None
        elif process and process.poll() is None:
            process.terminate()
        if process:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def ensure_locked(self):
        if self.process and self.process.poll() is None and self.ready:
            return
        self.stop_locked()
        # Do not attach to or kill a process owned by somebody else.
        port_deadline = time.monotonic() + 3
        while True:
            with socket.socket() as probe:
                probe.settimeout(3)
                code = probe.connect_ex(('127.0.0.1', self.port))
            if code in (10061, 111):  # WSAECONNREFUSED / ECONNREFUSED
                break
            if time.monotonic() >= port_deadline:
                raise RuntimeError('模型内部端口被其他进程占用')
            time.sleep(.1)
        self.log.parent.mkdir(exist_ok=True)
        with self.log.open('ab') as output:
            self.process = subprocess.Popen(self.command, cwd=self.cwd,
                stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                creationflags=(getattr(subprocess, 'CREATE_NO_WINDOW', 0) | 4) if os.name == 'nt' else 0)
        try:
            if os.name == 'nt':
                self.job = owned_process_job(self.process)
                resume_owned_process(self.process)
            deadline = time.monotonic() + self.startup_seconds
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError('模型启动失败，请检查语音日志')
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{self.port}/healthz', timeout=1) as response:
                        if json.load(response).get('ok'):
                            self.ready, self.error = True, None
                            return
                except (OSError, ValueError):
                    pass
                time.sleep(.25)
            raise RuntimeError('模型加载超时，请稍后重试')
        except Exception:
            self.stop_locked()
            raise

    def forward(self, path, data, content_type):
        with self.lock:
            try:
                self.ensure_locked()
                request = urllib.request.Request(f'http://127.0.0.1:{self.port}'+path,
                    data=data, headers={'Content-Type': content_type})
                try:
                    response = urllib.request.urlopen(request, timeout=900)
                except urllib.error.HTTPError as error:
                    response = error
                with response:
                    return response.status, response.headers.get('Content-Type', 'application/octet-stream'), response.read()
            except Exception as error:
                self.error = str(error)
                raise
            finally:
                self.last_used = time.monotonic()

    def release_idle(self):
        if not self.lock.acquire(blocking=False):
            return False
        try:
            if self.process and time.monotonic() - self.last_used >= self.idle_seconds:
                self.stop_locked()
                return True
            return False
        finally:
            self.lock.release()

    def close(self):
        with self.lock:
            self.stop_locked()


def configured_weights(root):
    try:
        text = (Path(root) / 'GPT_SoVITS/configs/tts_infer.yaml').read_text(encoding='utf-8')
        block = re.search(r'(?m)^custom:\s*\n((?:[ \t]+[^\n]*\n?)*)', text)
        weights = {}
        for key, field in [('gpt', 't2s_weights_path'), ('sovits', 'vits_weights_path')]:
            match = re.search(r'(?m)^\s+'+field+r':\s*(.+)$', block[1] if block else '')
            if match:
                weights[key] = str((Path(root) / match[1].strip().strip('\"\'')).resolve())
        return weights
    except OSError:
        return {}


class Handler(LocalRequestHandler):
    def reply(self, status, content_type, data):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_request(self, data=None):
        path = self.path.partition('?')[0]
        worker = self.server.worker
        if path == '/healthz' and data is None:
            loaded = bool(worker.process and worker.process.poll() is None and worker.ready)
            state = {'ok': True, 'mode': 'on_demand', 'loaded': loaded,
                     'idle_seconds': worker.idle_seconds, 'last_error': worker.error,
                     'weights': configured_weights(self.server.model_root) if self.server.kind == 'tts' else {}}
            self.reply(200, 'application/json', json.dumps(state).encode())
            return
        allowed = {'/tts', '/set_gpt_weights', '/set_sovits_weights', '/openapi.json'} if self.server.kind == 'tts' else {'/asr'}
        if path not in allowed:
            self.reply(404, 'application/json', b'{"error":"not found"}')
            return
        try:
            status, content_type, body = worker.forward(self.path, data, self.headers.get('Content-Type', 'application/json'))
        except Exception as error:
            status, content_type, body = 503, 'application/json', json.dumps({'error': str(error)}).encode()
        self.reply(status, content_type, body)

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        length = int(self.headers.get('Content-Length') or 0)
        self.handle_request(self.rfile.read(length))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--kind', choices=['tts', 'asr'], default='tts')
    parser.add_argument('--python', default='D:/ai/envs/tts/python.exe')
    parser.add_argument('--model-root', default='G:/ai/GPT-SoVITS/GPT-SoVITS-main')
    parser.add_argument('--idle-seconds', type=float, default=float(os.environ.get('RM_VOICE_IDLE_SECONDS', '60')))
    args = parser.parse_args()
    port, child_port = (9880, 9883) if args.kind == 'tts' else (9882, 9884)
    command = [args.python, '-u', str(ROOT / 'voice' / ('gptsovits_local_api.py' if args.kind == 'tts' else 'asr_server.py'))]
    command += ['-a', '127.0.0.1', '-p', str(child_port)] if args.kind == 'tts' else ['--port', str(child_port)]
    worker = Worker(command, args.model_root if args.kind == 'tts' else str(ROOT), child_port,
                    ROOT / 'logs' / (args.kind+'-model-worker.log'), max(1, args.idle_seconds))
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.worker, server.kind, server.model_root = worker, args.kind, args.model_root
    atexit.register(worker.close)
    def reap():
        while True:
            time.sleep(1)
            worker.release_idle()
    threading.Thread(target=reap, daemon=True).start()
    try:
        server.serve_forever()
    finally:
        server.server_close()
        worker.close()


if __name__ == '__main__':
    main()
