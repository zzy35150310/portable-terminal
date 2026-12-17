#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""霓虹贪吃蛇 · 后端（只用 Python 标准库）

启动：python3 server.py [端口，默认 8900]
接口：
  GET  /                 游戏页面（index.html）
  GET  /api/scores       排行榜（按分数从高到低前 20 条）
  POST /api/scores       提交成绩  {"name": "名字", "score": 120}
"""

import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE, "scores.json")
MAX_SCORES = 200
TOP_SHOWN = 20
LOCK = threading.Lock()
LAST_SUBMIT = {}          # ip -> 上次提交时间（1 秒限频）

NAMES = ["无名氏", "菜鸟", "小蛇", "霓虹猎手", "贪吃鬼", "王者"]


def load_scores():
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
            if isinstance(d, list):
                return d
    except Exception:
        pass
    return []


def save_scores(scores):
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(scores, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATA_FILE)


def clean_name(name):
    name = re.sub(r"[\x00-\x1f<>]", "", str(name or "")).strip()
    return name[:12] or "无名氏"


class Handler(BaseHTTPRequestHandler):
    server_version = "NeonSnake/1.0"

    def log_message(self, fmt, *args):  # 安静一点
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            try:
                with open(os.path.join(BASE, "index.html"), "rb") as f:
                    data = f.read()
                self._send(200, data, "text/html; charset=utf-8")
            except OSError:
                self._send(500, {"ok": False, "error": "index.html 不存在"})
            return
        if path == "/api/scores":
            with LOCK:
                scores = sorted(load_scores(), key=lambda s: (-int(s.get("score", 0)), s.get("t", 0)))
            self._send(200, {"ok": True, "scores": scores[:TOP_SHOWN], "total": len(scores)})
            return
        if path == "/api/health":
            self._send(200, {"ok": True})
            return
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/scores":
            self._send(404, {"ok": False, "error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n <= 0 or n > 4096:
                raise ValueError("size")
            data = json.loads(self.rfile.read(n).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("json")
            score = int(data.get("score", 0))
            # 分数合法性：0~5000，整数
            if score < 0 or score > 5000:
                raise ValueError("score")
            name = clean_name(data.get("name"))
        except Exception:
            self._send(400, {"ok": False, "error": "参数不对"})
            return

        ip = self.client_address[0]
        now = time.time()
        with LOCK:
            if now - LAST_SUBMIT.get(ip, 0) < 0.8:
                self._send(429, {"ok": False, "error": "提交太快，稍等一下"})
                return
            LAST_SUBMIT[ip] = now
            scores = load_scores()
            scores.append({"name": name, "score": score, "t": now})
            scores.sort(key=lambda s: (-int(s.get("score", 0)), s.get("t", 0)))
            scores = scores[:MAX_SCORES]
            save_scores(scores)
            top = scores[:TOP_SHOWN]
            total = len(scores)
        self._send(200, {"ok": True, "scores": top, "total": total})


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8900
    host = "0.0.0.0"
    srv = ThreadingHTTPServer((host, port), Handler)
    print("霓虹贪吃蛇服务器已启动：http://127.0.0.1:%d/" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
