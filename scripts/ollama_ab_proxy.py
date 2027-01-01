# -*- coding: utf-8 -*-
"""把两个 Ollama 模型暴露成同一个 model/endpoint，供 A/B 归因。

验收门禁要求旧/新两侧的 model 与 endpoint 相同、只有权重指纹不同。Ollama
的模型名就是权重名，直接跑会变成「换了模型」。这个小代理固定对外模型名，
按 target 文件把请求转发到当前要评的 Ollama 模型；切换 target 只换权重，
endpoint 与对外 model 名不变。

用法：
    python scripts/ollama_ab_proxy.py --port 11435 \
        --target-file work/persona-20261112/eval/target.txt

target.txt 每行一个 Ollama 模型名；改文件即切换，无需重启代理。
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("[proxy] " + (fmt % args) + "\n")

    def _target(self):
        return Path(self.server.target_file).read_text(encoding="utf-8").strip()

    def _reply(self, status, body, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] == "/healthz":
            self._reply(200, json.dumps(
                {"ok": True, "target": self._target()}).encode("utf-8"))
            return
        self._reply(404, b'{"error":"not found"}')

    def do_POST(self):
        if self.path.split("?")[0] not in ("/api/chat", "/api/generate"):
            self._reply(404, b'{"error":"not found"}')
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._reply(400, b'{"error":"bad json"}')
            return
        target = self._target()
        if not target:
            self._reply(503, b'{"error":"target file is empty"}')
            return
        payload["model"] = target
        payload["stream"] = False
        request = urllib.request.Request(
            self.server.upstream + self.path,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                body = response.read()
                self._reply(response.status, body,
                            response.headers.get("Content-Type", "application/json"))
        except urllib.error.HTTPError as error:
            self._reply(error.code, error.read())
        except urllib.error.URLError as error:
            self._reply(502, json.dumps({"error": str(error.reason)}).encode("utf-8"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=11435)
    parser.add_argument("--upstream", default="http://127.0.0.1:11434")
    parser.add_argument("--target-file", required=True)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.upstream = args.upstream.rstrip("/")
    server.target_file = args.target_file
    print("[proxy] %s -> %s（target: %s）"
          % (args.port, server.upstream, args.target_file), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
