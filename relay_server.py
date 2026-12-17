#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多节点搜索 · 中继服务端（serv00 / 任何公网机器都能跑）

    每台电脑打开内网穿透后，把「节点编码 + 穿透网址 + 昵称」自动 POST 到这里；
    别的电脑只要填了中继地址，打开搜索引擎就能拉到全部节点，不用互相粘贴网址。
    编码是主键：穿透网址每次重开都会变，但编码不变，所以重新登记就是更新地址。

接口（全部返回 JSON）：
    GET  /                     服务信息 + 已登记节点数
    GET  /nodes?max_age=秒     节点清单（默认只看最近 3600 秒更新过的）
    GET  /search?q=关键词      中继代为并发查询各节点并汇总（可选，客户端也可以自己连）
    POST /register             登记 / 更新节点 {"code","url","name"}
    POST /unregister           下线 {"code"} 或 {"url"}

数据存在 relay_nodes.json（--data 可改）；只用 Python 标准库，Python 3.8+ 可跑。
启动：python3 relay_server.py --port 端口 [--token 口令]
"""

import argparse
import hmac
import json
import os
import random
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SERVICE = "portable-terminal-relay"
VERSION = 1
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"   # 和客户端一致：去掉 0/O/1/I/L
CODE_LEN = 6
CODE_RE = re.compile(r"^[A-Z0-9]{4,12}$")
MAX_BODY = 16 * 1024
MAX_NODES = 500
MAX_NAME = 40
MAX_RESULTS = 60
SEARCH_TIMEOUT = 4.0
DEFAULT_MAX_AGE = 3600

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE, "relay_nodes.json")


def norm_url(text):
    """只留 scheme://host[:port][/path]，去掉查询串和末尾斜杠"""
    s = str(text or "").strip().strip('"').strip("'")
    if not s:
        return ""
    if "://" not in s:
        host = s.split("/", 1)[0].lower()
        local = host.startswith(("127.0.0.1", "localhost", "[::1]", "192.168.", "10."))
        s = ("http://" if local else "https://") + s
    try:
        p = urllib.parse.urlparse(s)
    except ValueError:
        return ""
    if p.scheme not in ("http", "https") or not p.netloc:
        return ""
    if len(s) > 300:
        return ""
    path = p.path.rstrip("/")
    if path.endswith("/_search"):
        path = path[:-len("/_search")]
    return "%s://%s%s" % (p.scheme, p.netloc.lower(), path)


def clean_code(raw):
    code = str(raw or "").strip().upper()
    return code if CODE_RE.match(code) else ""


def clean_name(raw, fallback=""):
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(raw or "")).strip()
    return s[:MAX_NAME] or fallback


def gen_code(taken):
    rnd = random.SystemRandom()
    for _ in range(200):
        code = "".join(rnd.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
        if code not in taken:
            return code
    raise RuntimeError("节点太多了，分配不出新编码")


# ----------------------------------------------------------------------------
# 节点表
# ----------------------------------------------------------------------------
class Store(object):
    """节点表：code -> {code, url, name, updated, added}"""

    def __init__(self, path=DATA_FILE):
        self.path = path
        self.lock = threading.Lock()
        self.nodes = {}
        self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return
        raw = data.get("nodes") if isinstance(data, dict) else data
        if not isinstance(raw, list):
            return
        for item in raw:
            if not isinstance(item, dict):
                continue
            code = clean_code(item.get("code"))
            url = norm_url(item.get("url"))
            if not code or not url:
                continue
            self.nodes[code] = {
                "code": code,
                "url": url,
                "name": clean_name(item.get("name"), code),
                "added": float(item.get("added") or time.time()),
                "updated": float(item.get("updated") or time.time()),
            }

    def _save(self):
        tmp = self.path + ".tmp"
        data = {"service": SERVICE, "version": VERSION, "saved": time.time(),
                "nodes": sorted(self.nodes.values(), key=lambda n: n["code"])}
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log("存盘失败：%s" % e)

    def upsert(self, payload):
        """登记一个节点 -> (ok, 条目 或 错误文字)
        有编码就按编码更新（穿透网址变了也认同一台机器）；没编码就分配一个。
        """
        url = norm_url(payload.get("url"))
        if not url:
            return False, "网址不对，要 http:// 或 https:// 开头的完整地址"
        code = clean_code(payload.get("code"))
        name = clean_name(payload.get("name"))
        with self.lock:
            if not code:
                # 没带编码：同一个穿透网址以前登记过就沿用它的编码（隧道重开不会变成新机器）
                for other, item in self.nodes.items():
                    if item["url"] == url:
                        code = other
                        break
            # 同一个穿透网址挂在别的编码下（机器丢了编码）→ 挪到这条上，不留僵尸
            for other, item in list(self.nodes.items()):
                if item["url"] == url and other != code:
                    self.nodes.pop(other, None)
            if code and code in self.nodes:
                item = self.nodes[code]
                item["url"] = url
                item["name"] = name or item["name"]
                item["updated"] = time.time()
            elif code:
                if len(self.nodes) >= MAX_NODES:
                    return False, "节点表满了（%d 个）" % MAX_NODES
                self.nodes[code] = {"code": code, "url": url, "name": name or code,
                                    "added": time.time(), "updated": time.time()}
            else:
                if len(self.nodes) >= MAX_NODES:
                    return False, "节点表满了（%d 个）" % MAX_NODES
                code = gen_code(self.nodes)
                self.nodes[code] = {"code": code, "url": url, "name": name or code,
                                    "added": time.time(), "updated": time.time()}
            entry = dict(self.nodes[code])
            self._save()
        return True, entry

    def drop(self, payload):
        code = clean_code(payload.get("code"))
        url = norm_url(payload.get("url"))
        with self.lock:
            hit = None
            if code and code in self.nodes:
                hit = code
            elif url:
                for c, item in self.nodes.items():
                    if item["url"] == url:
                        hit = c
                        break
            if not hit:
                return False, "没有这个节点"
            self.nodes.pop(hit, None)
            self._save()
        return True, "已下线 %s" % hit

    def list(self, max_age=DEFAULT_MAX_AGE):
        now = time.time()
        out = []
        with self.lock:
            for item in self.nodes.values():
                age = now - float(item.get("updated") or 0)
                if max_age and max_age > 0 and age > max_age:
                    continue
                out.append(dict(item, age=int(age)))
        out.sort(key=lambda n: (-float(n.get("updated") or 0), n["code"]))
        return out


# ----------------------------------------------------------------------------
# 中继代为查询（可选）
# ----------------------------------------------------------------------------
def _ssl_contexts():
    ctx = ssl.create_default_context()
    raw = ssl._create_unverified_context()
    return ctx, raw


def _get_json(url, timeout):
    req = urllib.request.Request(url, headers={
        "User-Agent": "PortableTerminal-Relay/%d" % VERSION,
        "Accept": "application/json",
    })
    ctx, raw_ctx = _ssl_contexts()
    try:
        resp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
    except ssl.SSLError:
        # serv00 上系统 CA 不全时退回不校验（只读公开的节点清单，不传任何凭证）
        resp = urllib.request.urlopen(req, timeout=timeout, context=raw_ctx)
    with resp:
        body = resp.read(512 * 1024 + 1)
    if len(body) > 512 * 1024:
        raise ValueError("响应过大")
    data = json.loads(body.decode("utf-8", "replace"))
    if not isinstance(data, dict) or data.get("service") != "portable-terminal-search":
        raise ValueError("不是搜索节点")
    return data


def _entry(raw, node):
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    tags = raw.get("tags") if isinstance(raw.get("tags"), list) else []
    try:
        added = float(raw.get("added") or 0)
        score = float(raw.get("score") or 0)
    except (TypeError, ValueError):
        added, score = 0.0, 0.0
    return {
        "id": str(raw.get("id") or name), "name": name,
        "emoji": str(raw.get("emoji") or "📦"), "desc": str(raw.get("desc") or ""),
        "tags": [str(t) for t in tags][:12], "kind": str(raw.get("kind") or ""),
        "source": str(raw.get("source") or "远程"), "version": str(raw.get("version") or "1.0"),
        "author": str(raw.get("author") or "未知"), "added": added,
        "has_backend": bool(raw.get("has_backend")), "score": score,
        "_node": {"code": node["code"], "url": node["url"], "name": node["name"]},
    }


def fanout(nodes, query, timeout=SEARCH_TIMEOUT):
    """并发查各节点 -> (合并结果, 每节点状态)"""
    results = []
    statuses = [None] * len(nodes)
    lock = threading.Lock()

    def work(i, node):
        t0 = time.time()
        try:
            qs = urllib.parse.urlencode({"q": query})
            data = _get_json(node["url"].rstrip("/") + "/_search?" + qs, timeout)
            items = data.get("results") if isinstance(data.get("results"), list) else []
            got = [e for e in (_entry(r, node) for r in items) if e]
            with lock:
                results.extend(got)
            return {"ok": True, "code": node["code"], "name": node["name"],
                    "count": len(got), "ms": int((time.time() - t0) * 1000), "error": ""}
        except Exception as e:
            return {"ok": False, "code": node["code"], "name": node["name"], "count": 0,
                    "ms": int((time.time() - t0) * 1000), "error": friendly(e)}

    if not nodes:
        return [], []
    with ThreadPoolExecutor(max_workers=min(8, len(nodes))) as pool:
        futures = [pool.submit(work, i, n) for i, n in enumerate(nodes)]
        for i, fut in enumerate(futures):
            try:
                statuses[i] = fut.result(timeout=timeout + 0.5)
            except Exception:
                statuses[i] = {"ok": False, "code": nodes[i]["code"], "name": nodes[i]["name"],
                               "count": 0, "ms": 0, "error": "超时"}
    for i, st in enumerate(statuses):
        if st is None:
            statuses[i] = {"ok": False, "code": nodes[i]["code"], "name": nodes[i]["name"],
                           "count": 0, "ms": 0, "error": "超时"}
    results.sort(key=lambda x: (-float(x.get("score") or 0), -float(x.get("added") or 0), x["name"]))
    return results[:MAX_RESULTS], statuses


def friendly(e):
    if isinstance(e, urllib.error.HTTPError):
        return "HTTP %d" % e.code
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "超时"
    if isinstance(e, urllib.error.URLError):
        txt = str(e.reason)
        if "timed out" in txt.lower():
            return "超时"
        return "连不上（%s）" % txt[:40]
    txt = str(e)
    if "timed out" in txt.lower():
        return "超时"
    return txt[:60] or e.__class__.__name__


# ----------------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------------
def log(msg):
    sys.stdout.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    sys.stdout.flush()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PortableRelay/%d" % VERSION

    def log_message(self, fmt, *args):
        if not self.relay.quiet:
            log("%s %s" % (self.address_string(), fmt % args))

    @property
    def relay(self):
        return self.server.relay

    def _send(self, code, obj, head=False):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Relay-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()
        if head or getattr(self, "_no_body", False):
            return
        try:
            self.wfile.write(raw)
        except OSError:
            pass

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None, "长度不对"
        if n <= 0:
            return None, "没有内容"
        if n > MAX_BODY:
            return None, "内容太大"
        raw = self.rfile.read(n)
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return None, "不是 JSON"
        if not isinstance(data, dict):
            return None, "要一个 JSON 对象"
        return data, ""

    def _token_ok(self, data=None):
        want = self.relay.token
        if not want:
            return True
        got = self.headers.get("X-Relay-Token") or ""
        if not got:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            got = (qs.get("token") or [""])[0]
        if not got and isinstance(data, dict):
            got = str(data.get("token") or "")
        return hmac.compare_digest(str(got), want)

    def do_OPTIONS(self):
        self._send(204, {})

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query)
        if path == "/":
            nodes = self.relay.store.list(0)
            return self._send(200, {
                "ok": True, "service": SERVICE, "version": VERSION, "time": time.time(),
                "nodes": len(nodes), "token_required": bool(self.relay.token),
                "usage": {"nodes": "/nodes?max_age=3600", "search": "/search?q=关键词",
                          "register": "POST /register {code,url,name}"},
            })
        if path == "/nodes":
            try:
                max_age = int((qs.get("max_age") or [DEFAULT_MAX_AGE])[0])
            except ValueError:
                max_age = DEFAULT_MAX_AGE
            nodes = self.relay.store.list(max_age)
            return self._send(200, {"ok": True, "service": SERVICE, "version": VERSION,
                                    "time": time.time(), "max_age": max_age,
                                    "count": len(nodes), "nodes": nodes})
        if path == "/search":
            q = re.sub(r"[\x00-\x1f\x7f]", " ", (qs.get("q") or [""])[0])[:100].strip()
            if not q:
                return self._send(400, {"ok": False, "error": "要带 q 关键词"})
            nodes = self.relay.store.list(0)
            results, statuses = fanout(nodes, q)
            return self._send(200, {"ok": True, "service": SERVICE, "query": q,
                                    "count": len(results), "results": results,
                                    "nodes": statuses})
        return self._send(404, {"ok": False, "error": "没有这个接口"})

    def do_HEAD(self):
        self._no_body = True
        return self.do_GET()

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        data, err = self._body()
        if data is None:
            return self._send(400, {"ok": False, "error": err})
        if not self._token_ok(data):
            return self._send(403, {"ok": False, "error": "口令不对（X-Relay-Token）"})
        if path == "/register":
            ok, res = self.relay.store.upsert(data)
            if not ok:
                return self._send(400, {"ok": False, "error": res})
            if not self.relay.quiet:
                log("登记 %s %s %s" % (res["code"], res["name"], res["url"]))
            return self._send(200, {"ok": True, "service": SERVICE, "node": res,
                                    "code": res["code"], "url": res["url"], "name": res["name"]})
        if path == "/unregister":
            ok, msg = self.relay.store.drop(data)
            body = {"ok": ok}
            body["message" if ok else "error"] = msg
            return self._send(200 if ok else 404, body)
        return self._send(404, {"ok": False, "error": "没有这个接口"})


class Relay(object):
    def __init__(self, data_path=DATA_FILE, token="", quiet=False):
        self.store = Store(data_path)
        self.token = str(token or "")
        self.quiet = quiet
        self.httpd = None
        self.thread = None

    def start(self, host="0.0.0.0", port=8766):
        if self.httpd:
            return self.port
        self.httpd = ThreadingHTTPServer((host, port), Handler)
        self.httpd.daemon_threads = True
        self.httpd.relay = self
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self.port

    def stop(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
        self.httpd = None

    def url(self, host="127.0.0.1"):
        return "http://%s:%d" % (host, self.port)


def main():
    ap = argparse.ArgumentParser(description="便携终端系统 · 多节点搜索中继")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 8766),
                    help="监听端口（serv00 用 devil port list 看到的那个）")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--data", default=DATA_FILE, help="节点表文件")
    ap.add_argument("--token", default=os.environ.get("RELAY_TOKEN") or "",
                    help="登记口令（可空；设了以后客户端要填一样的）")
    args = ap.parse_args()

    relay = Relay(data_path=args.data, token=args.token)
    port = relay.start(args.host, args.port)
    log("中继已启动 %s:%d  数据 %s  已有节点 %d 个%s" % (
        args.host, port, args.data, len(relay.store.list(0)),
        "  需要口令" if relay.token else ""))
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    relay.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
