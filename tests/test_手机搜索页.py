#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
手机版网页搜索页（/_search-app）的自动化测试
运行：python3 -m unittest discover -s tests -v
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import 节点                     # noqa: E402
import 服务器 as APP            # noqa: E402


def get_text(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.getcode(), r.headers.get("Content-Type", ""), r.read().decode("utf-8")


def get_json(url, timeout=8):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.getcode(), json.loads(r.read().decode("utf-8"))


class _StubNode(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path not in ("/_search", "/_search/"):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        qs = urllib.parse.parse_qs(parsed.query)
        q = (qs.get("q") or [""])[0]
        if not q:
            data = {"ok": True, "service": 节点.SERVICE, "code": "STUB01", "name": "远端测试节点", "count": 1}
        else:
            data = {"ok": True, "service": 节点.SERVICE, "code": "STUB01", "name": "远端测试节点",
                    "query": q, "count": 1,
                    "results": [{"id": "stub:clock", "name": "远端的时钟工具", "emoji": "⏰",
                                 "desc": "来自另一个节点的时钟软件", "tags": ["时钟"], "kind": "tool",
                                 "source": "成品库", "score": 5.0}]}
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except OSError:
            pass


class MobileSearchPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pt-mobile-test-")
        self._orig_cfg_file = APP.CONFIG_FILE
        self._orig_cfg = dict(APP.CONFIG)
        APP.CONFIG_FILE = os.path.join(self.tmp, "配置.json")
        APP.CONFIG.clear()
        APP.CONFIG.update(dict(APP.DEFAULT_CONFIG))
        APP.CONFIG.update({"node_code": "TEST01", "nickname": "测试机"})
        self._servers = []

    def tearDown(self):
        for s in self._servers:
            try:
                s.shutdown()
                s.server_close()
            except Exception:
                pass
        APP.CONFIG_FILE = self._orig_cfg_file
        APP.CONFIG.clear()
        APP.CONFIG.update(self._orig_cfg)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start_real_server(self):
        srv = APP.LocalServer()
        port = srv.start(port_start=0)
        self._servers.append(srv.httpd)
        return srv, "http://127.0.0.1:%d" % port

    def start_stub(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _StubNode)
        httpd.daemon_threads = True
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self._servers.append(httpd)
        return "http://127.0.0.1:%d" % httpd.server_address[1]

    def test_page_served_and_self_contained(self):
        srv, base = self.start_real_server()
        code, ctype, html = get_text(base + "/_search-app")
        self.assertEqual(code, 200)
        self.assertIn("text/html", ctype)
        self.assertIn('name="viewport"', html)
        self.assertIn("/_search-app/api/search", html)
        self.assertIn("/_search-app/api/info", html)
        self.assertIn("手机搜索", html)
        # 单文件内嵌，没有外部 CDN / 外链脚本
        self.assertNotIn('src="http', html)
        self.assertNotIn("cdn.", html)
        self.assertNotIn("<script src", html)

    def test_info_shows_code_share_and_relay(self):
        srv, base = self.start_real_server()
        code, info = get_json(base + "/_search-app/api/info")
        self.assertEqual(code, 200)
        self.assertTrue(info["ok"])
        self.assertEqual(info["code"], "TEST01")
        self.assertTrue(info["local"])
        # 本机打开时，没有 public_url 就没有分享链接
        self.assertEqual(info["share"], "")
        self.assertIn("relay_url", info)
        self.assertIn("local_count", info)
        self.assertGreater(info["local_count"], 0)

        APP.CONFIG["public_url"] = "https://demo.trycloudflare.com"
        code, info = get_json(base + "/_search-app/api/info")
        self.assertEqual(info["share"], "TEST01@https://demo.trycloudflare.com")

    def test_local_search_returns_json(self):
        srv, base = self.start_real_server()
        code, data = get_json(base + "/_search-app/api/search?" + urllib.parse.urlencode({"q": "时钟"}))
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["query"], "时钟")
        names = [r["name"] for r in data["results"]]
        self.assertIn("世界时钟", names)
        for r in data["results"]:
            self.assertIn("local", r)
            self.assertIn("name", r)
            self.assertIn("desc", r)
            self.assertIn("tags", r)
            self.assertIn("source", r)
            self.assertNotIn("dir", r)
        raw = json.dumps(data, ensure_ascii=False)
        self.assertNotIn(BASE, raw)
        self.assertNotIn("/Users/", raw)

    def test_empty_query_and_plain_remote(self):
        srv, base = self.start_real_server()
        code, data = get_json(base + "/_search-app/api/search?q=")
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["results"], [])
        # 没有中继、没有节点时，只搜本机也能正常返回
        code, data = get_json(base + "/_search-app/api/search?" + urllib.parse.urlencode({"q": "绝对搜不到zzz"}))
        self.assertEqual(code, 200)
        self.assertEqual(data["results"], [])

    def test_aggregates_remote_node_results(self):
        stub = self.start_stub()
        APP.CONFIG["search_nodes"] = [{"code": "STUB01", "url": stub, "name": "远端测试节点", "added": time.time()}]
        srv, base = self.start_real_server()
        code, data = get_json(base + "/_search-app/api/search?" + urllib.parse.urlencode({"q": "时钟"}))
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        remote = [r for r in data["results"] if not r["local"]]
        self.assertEqual(len(remote), 1)
        self.assertEqual(remote[0]["name"], "远端的时钟工具")
        self.assertEqual(remote[0]["node"]["code"], "STUB01")
        # 节点状态里能看到这个节点在线
        st = [s for s in data["statuses"] if s["code"] == "STUB01"]
        self.assertTrue(st and st[0]["ok"])
        # 本机结果也在
        self.assertIn("世界时钟", [r["name"] for r in data["results"] if r["local"]])

    def test_old_routes_untouched(self):
        srv, base = self.start_real_server()
        # 老的 /_search 接口照样工作
        code, data = get_json(base + "/_search?" + urllib.parse.urlencode({"q": "时钟"}))
        self.assertEqual(code, 200)
        self.assertEqual(data["service"], 节点.SERVICE)
        # 密码聊天室首页仍在，且带上了手机搜索入口链接
        code, _, html = get_text(base + "/")
        self.assertEqual(code, 200)
        self.assertIn("密码聊天室", html)
        self.assertIn("/_search-app", html)
        # 解密聊天页面照样能打开
        code, _, html = get_text(base + "/_pv/")
        self.assertEqual(code, 200)
        self.assertIn("<html", html.lower())


if __name__ == "__main__":
    unittest.main()
