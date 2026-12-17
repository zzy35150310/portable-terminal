#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多节点联网搜索的自动化测试（只用标准库 unittest）
运行：python3 -m unittest discover -s tests -v
"""

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import 节点                     # noqa: E402
import 搜索引擎                 # noqa: E402
import 服务器 as APP            # noqa: E402
import 主程序                   # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def get_json(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.getcode(), json.loads(r.read().decode("utf-8"))


class _StubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        cfg = self.server.stub_cfg
        if cfg.get("delay"):
            time.sleep(cfg["delay"])
        parsed = urllib.parse.urlparse(self.path)
        raw_path = parsed.path
        if raw_path not in ("/_search", "/_search/"):
            body = b"not found"
            self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        qs = urllib.parse.parse_qs(parsed.query)
        q = (qs.get("q") or [""])[0]
        service = cfg.get("service", 节点.SERVICE)
        if not q:
            data = {"ok": True, "service": service, "code": cfg.get("code", "STUB01"),
                    "name": cfg.get("name", "测试节点"), "count": len(cfg.get("results", []))}
        else:
            items = []
            for r in cfg.get("results", []):
                if q in r.get("name", "") or q in r.get("desc", ""):
                    items.append(dict(r, score=r.get("score", 10)))
            data = {"ok": True, "service": service, "code": cfg.get("code", "STUB01"),
                    "name": cfg.get("name", "测试节点"), "query": q,
                    "count": len(items), "results": items}
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except OSError:
            pass


class NodeTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pt-node-test-")
        self._orig_cfg_file = APP.CONFIG_FILE
        self._orig_cfg = dict(APP.CONFIG)
        APP.CONFIG_FILE = os.path.join(self.tmp, "配置.json")
        APP.CONFIG.clear()
        APP.CONFIG.update(dict(APP.DEFAULT_CONFIG))
        self._servers = []
        self._procs = []

    def tearDown(self):
        for p in self._procs:
            try:
                p.kill()
                p.wait(timeout=3)
            except Exception:
                pass
            for stream in (p.stdout, p.stderr):
                try:
                    if stream:
                        stream.close()
                except Exception:
                    pass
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

    def start_stub(self, **cfg):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)
        httpd.daemon_threads = True
        httpd.stub_cfg = cfg
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        self._servers.append(httpd)
        return "http://127.0.0.1:%d" % httpd.server_address[1]


class CodeAndParsingTests(NodeTestBase):
    def test_code_generated_once_and_saved_to_config(self):
        self.assertNotIn("node_code", APP.CONFIG)
        code = 节点.ensure_code()
        self.assertEqual(len(code), 6)
        self.assertRegex(code, r"^[2-9A-HJKMNP-Z]{6}$")
        with open(APP.CONFIG_FILE, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["node_code"], code)
        self.assertEqual(节点.ensure_code(), code)

    def test_existing_code_is_kept(self):
        APP.CONFIG["node_code"] = "ab12cd"
        self.assertEqual(节点.ensure_code(), "AB12CD")
        self.assertEqual(APP.CONFIG["node_code"], "AB12CD")

    def test_parse_share_variants(self):
        self.assertEqual(节点.parse_share("K7M2QX@https://a-b.trycloudflare.com"),
                         ("K7M2QX", "https://a-b.trycloudflare.com"))
        self.assertEqual(节点.parse_share("k7m2qx https://a.example.com/"),
                         ("K7M2QX", "https://a.example.com"))
        self.assertEqual(节点.parse_share("https://a-b.trycloudflare.com/"),
                         (None, "https://a-b.trycloudflare.com"))
        self.assertEqual(节点.parse_share("http://127.0.0.1:8765/_search"),
                         (None, "http://127.0.0.1:8765"))
        self.assertEqual(节点.parse_share("a-b.trycloudflare.com"),
                         (None, "https://a-b.trycloudflare.com"))
        self.assertEqual(节点.parse_share("K7M2QX"), ("K7M2QX", None))
        self.assertEqual(节点.parse_share(""), (None, None))
        self.assertEqual(节点.parse_share("随便写的一串"), (None, None))


class LocalSearchApiTests(NodeTestBase):
    def test_search_endpoint_info_and_query(self):
        APP.CONFIG.update({"node_code": "NODE01", "nickname": "测试机"})
        srv, base = self.start_real_server()

        code, info = get_json(base + "/_search")
        self.assertEqual(code, 200)
        self.assertEqual(info["service"], 节点.SERVICE)
        self.assertTrue(info["ok"])
        self.assertEqual(info["code"], "NODE01")
        self.assertEqual(info["name"], "测试机")
        self.assertGreater(info["count"], 0)

        code, data = get_json(base + "/_search?" + urllib.parse.urlencode({"q": "时钟"}))
        self.assertEqual(code, 200)
        self.assertEqual(data["code"], "NODE01")
        names = [r["name"] for r in data["results"]]
        self.assertIn("世界时钟", names)
        self.assertIn("番茄时钟", names)
        for r in data["results"]:
            self.assertNotIn("dir", r)
            self.assertIn("score", r)
            self.assertIn("source", r)
        with urllib.request.urlopen(base + "/_search?" + urllib.parse.urlencode({"q": "时钟"})) as r:
            raw = r.read().decode("utf-8")
        self.assertNotIn(BASE, raw)
        self.assertNotIn("/Users/", raw)

        code, empty = get_json(base + "/_search?" + urllib.parse.urlencode({"q": "绝对搜不到的词zzz"}))
        self.assertEqual(code, 200)
        self.assertEqual(empty["results"], [])
        self.assertEqual(empty["count"], 0)

    def test_head_request_and_long_control_query(self):
        srv, base = self.start_real_server()
        req = urllib.request.Request(base + "/_search", method="HEAD")
        with urllib.request.urlopen(req, timeout=3) as r:
            self.assertEqual(r.getcode(), 200)
            self.assertEqual(r.read(), b"")
        q = urllib.parse.urlencode({"q": "时钟\x00\n" + "a" * 500})
        code, data = get_json(base + "/_search?" + q)
        self.assertEqual(code, 200)
        self.assertLessEqual(len(data["query"]), 100)


class RegistryTests(NodeTestBase):
    def test_add_by_url_probes_code_and_name(self):
        APP.CONFIG.update({"node_code": "PROBE1", "nickname": "被搜的电脑"})
        srv, base = self.start_real_server()

        ok, node, msg = 节点.add_node(base)
        self.assertTrue(ok, msg)
        self.assertEqual(node["code"], "PROBE1")
        self.assertEqual(node["name"], "被搜的电脑")
        self.assertEqual(node["url"], base)
        nodes = 节点.list_nodes()
        self.assertEqual(len(nodes), 1)

        # 同一个节点用分享串再添加一次 -> 覆盖，不会重复
        APP.save_config(nickname="改过名")
        ok, node, msg = 节点.add_node("PROBE1@" + base)
        self.assertTrue(ok, msg)
        self.assertEqual(node["name"], "改过名")
        self.assertEqual(len(节点.list_nodes()), 1)

        # 纯编码能查到已保存节点
        ok, node, msg = 节点.add_node("probe1")
        self.assertTrue(ok, msg)
        self.assertEqual(node["code"], "PROBE1")

        ok, msg = 节点.remove_node("1")
        self.assertTrue(ok, msg)
        self.assertEqual(节点.list_nodes(), [])

    def test_add_offline_node(self):
        dead = "http://127.0.0.1:%d" % free_port()
        t0 = time.time()
        ok, node, msg = 节点.add_node(dead, timeout=0.6)
        self.assertFalse(ok)
        self.assertLess(time.time() - t0, 2.0)
        self.assertEqual(节点.list_nodes(), [])

        ok, node, msg = 节点.add_node("DEAD01@" + dead, timeout=0.5)
        self.assertTrue(ok, msg)
        self.assertEqual(node["code"], "DEAD01")
        self.assertEqual(len(节点.list_nodes()), 1)

        ok, node, msg = 节点.add_node("这不是地址")
        self.assertFalse(ok)
        self.assertIsNone(node)
        ok, msg = 节点.remove_node("NOPE99")
        self.assertFalse(ok)


class MultiNodeTests(NodeTestBase):
    def test_query_multiple_nodes_aggregates_and_skips_bad_ones(self):
        url_a = self.start_stub(code="AAA222", name="节点A", results=[
            {"id": "library:a1", "name": "时钟工坊", "emoji": "🕐", "desc": "A 节点的时钟",
             "tags": ["时钟"], "kind": "library", "source": "自带成品库", "added": 100.0, "score": 20},
            {"id": "library:a2", "name": "桌面时钟", "emoji": "🕑", "desc": "A 节点第二个",
             "tags": ["时钟"], "kind": "library", "source": "自带成品库", "added": 90.0, "score": 12},
        ])
        url_b = self.start_stub(code="BBB333", name="节点B", results=[
            {"id": "mine:b1", "name": "极简时钟", "emoji": "🕒", "desc": "B 节点的时钟",
             "tags": ["时钟"], "kind": "mine", "source": "我的网站", "added": 95.0, "score": 15},
        ])
        url_bad = self.start_stub(code="BAD444", name="假节点", service="something-else")
        dead = "http://127.0.0.1:%d" % free_port()
        slow = self.start_stub(code="SLOW55", name="慢节点", delay=3.0, results=[])

        nodes = [
            {"code": "AAA222", "url": url_a, "name": "节点A"},
            {"code": "BBB333", "url": url_b, "name": "节点B"},
            {"code": "BAD444", "url": url_bad, "name": "假节点"},
            {"code": "DEAD00", "url": dead, "name": "关机的节点"},
            {"code": "SLOW55", "url": slow, "name": "慢节点"},
        ]
        t0 = time.time()
        results, statuses = 节点.query_nodes(nodes, "时钟", timeout=0.8)
        elapsed = time.time() - t0
        self.assertLess(elapsed, 1.6, "慢节点/坏节点拖住了整体搜索")
        self.assertEqual([r["name"] for r in results], ["时钟工坊", "极简时钟", "桌面时钟"])
        self.assertEqual([r["_node"]["code"] for r in results], ["AAA222", "BBB333", "AAA222"])
        self.assertEqual([s["ok"] for s in statuses], [True, True, False, False, False])
        self.assertIn("不是搜索节点", statuses[2]["error"])
        self.assertEqual(statuses[4]["error"], "超时")
        self.assertEqual(statuses[0]["count"], 2)
        self.assertEqual(statuses[1]["count"], 1)

    def test_merged_search_includes_local_and_remote_sorted(self):
        APP.CONFIG.update({"node_code": "LOCAL1", "nickname": "本机"})
        url_a = self.start_stub(code="AAA222", name="节点A", results=[
            {"id": "library:x", "name": "时钟 Pro", "emoji": "🕐", "desc": "远程的时钟",
             "tags": ["时钟"], "kind": "library", "source": "自带成品库", "added": 50.0, "score": 99},
        ])
        dead = "http://127.0.0.1:%d" % free_port()
        APP.CONFIG["search_nodes"] = [
            {"code": "AAA222", "url": url_a, "name": "节点A", "added": 1},
            {"code": "DEAD00", "url": dead, "name": "离线节点", "added": 2},
        ]
        entries = 搜索引擎.scan()
        results, statuses, local_count = 主程序.run_multi_search(entries, "时钟", timeout=0.6)
        self.assertGreaterEqual(local_count, 2)
        names = [r["name"] for r in results]
        self.assertIn("世界时钟", names)
        self.assertIn("时钟 Pro", names)
        self.assertEqual(names[0], "时钟 Pro")          # 远程最高分排最前
        self.assertEqual(statuses[0]["ok"], True)
        self.assertEqual(statuses[1]["ok"], False)
        # 只搜指定节点：不混入本机结果
        only, st2, local2 = 主程序.run_multi_search(entries, "时钟", only_node="AAA222", timeout=0.6)
        self.assertEqual(local2, 0)
        self.assertEqual([r["name"] for r in only], ["时钟 Pro"])
        self.assertEqual(len(st2), 1)

    def test_output_rendering_marks_node_and_skipped(self):
        results = [{
            "id": "library:x", "name": "时钟 Pro", "emoji": "🕐", "desc": "远程的时钟",
            "tags": ["时钟"], "kind": "library", "source": "自带成品库", "added": time.time(),
            "score": 50,
            "_node": {"code": "AAA222", "url": "http://x", "name": "节点A"},
        }]
        statuses = [
            {"ok": True, "code": "AAA222", "name": "节点A", "count": 1, "ms": 12, "error": ""},
            {"ok": False, "code": "DEAD00", "name": "离线节点", "count": 0, "ms": 600, "error": "超时"},
        ]
        buf = io.StringIO()
        with redirect_stdout(buf):
            主程序._show_search_results("时钟", results, statuses, 2, "Asia/Shanghai")
        out = 主程序.strip_ansi(buf.getvalue())
        self.assertIn("关键词：时钟", out)
        self.assertIn("本机 2 个", out)
        self.assertIn("节点 AAA222 1 个", out)
        self.assertIn("节点 DEAD00 跳过（超时）", out)
        self.assertIn("[节点 AAA222 · 自带成品库]", out)


class TwoMachinesEndToEndTests(NodeTestBase):
    def test_second_machine_node_is_discovered_and_searchable(self):
        """起一个真正的第二个服务进程（不同编码/昵称），验证：自动识别编码 → 添加 → 远程搜索"""
        code_file = os.path.join(self.tmp, "machine2.json")
        script = (
            "import sys, os, time\n"
            "sys.path.insert(0, %r)\n"
            "import 服务器 as APP\n"
            "APP.CONFIG_FILE = %r\n"
            "APP.CONFIG.update({'node_code': 'MACH22', 'nickname': '二号机'})\n"
            "srv = APP.LocalServer()\n"
            "port = srv.start(port_start=0)\n"
            "print(port, flush=True)\n"
            "time.sleep(60)\n"
        ) % (BASE, code_file)
        proc = subprocess.Popen([sys.executable, "-c", script], cwd=BASE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self._procs.append(proc)
        line = proc.stdout.readline().strip()
        if not line.isdigit():
            self.fail("第二个节点没起来：%s" % proc.stderr.read())
        url = "http://127.0.0.1:%s" % line
        time.sleep(0.2)

        APP.CONFIG.update({"node_code": "LOCAL1", "nickname": "本机"})
        APP.CONFIG["search_nodes"] = []

        # 1) 另一台电脑只拿到网址也能添加：自动认出编码和昵称
        ok, node, msg = 节点.add_node(url)
        self.assertTrue(ok, msg)
        self.assertEqual(node["code"], "MACH22")
        self.assertEqual(node["name"], "二号机")
        self.assertEqual(len(节点.list_nodes()), 1)

        # 2) 本机 + 二号机一起搜，结果里既有本机的也有二号机的
        entries = 搜索引擎.scan()
        results, statuses, local_count = 主程序.run_multi_search(entries, "时钟", timeout=1.5)
        self.assertEqual(statuses[0]["ok"], True)
        self.assertEqual(statuses[0]["code"], "MACH22")
        local_names = {r["name"] for r in results if not r.get("_node")}
        remote = [r for r in results if r.get("_node")]
        remote_names = {r["name"] for r in remote}
        self.assertIn("世界时钟", local_names)
        self.assertEqual(remote_names, local_names)
        self.assertTrue(all(r["_node"]["code"] == "MACH22" and r["_node"]["name"] == "二号机" for r in remote))

        # 3) 只搜二号机（@编码）
        only, st, lc = 主程序.run_multi_search(entries, "时钟", only_node="MACH22", timeout=1.5)
        self.assertEqual(lc, 0)
        self.assertTrue(only and all(r.get("_node") for r in only))
        self.assertEqual([s["code"] for s in st], ["MACH22"])

        # 4) 节点下线后：自动跳过，不报错不卡住
        proc.kill()
        proc.wait(timeout=3)
        t0 = time.time()
        res_after, st_after, local_after = 主程序.run_multi_search(entries, "时钟", timeout=0.8)
        self.assertLess(time.time() - t0, 1.6)
        self.assertEqual(st_after[0]["ok"], False)
        self.assertEqual(local_after, local_count)
        self.assertTrue(all(not r.get("_node") for r in res_after))


if __name__ == "__main__":
    unittest.main(verbosity=2)
