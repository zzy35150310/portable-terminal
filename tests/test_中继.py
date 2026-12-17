#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
中继服务器 + 客户端自动登记 / 自动拉清单 的测试
运行：python3 -m unittest discover -s tests -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import relay_server              # noqa: E402
import 节点                       # noqa: E402
import 搜索引擎                   # noqa: E402
import 服务器 as APP              # noqa: E402
import 主程序                     # noqa: E402


def get_json(url, timeout=5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.getcode(), json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8") or "{}"
        e.close()
        return e.code, json.loads(body)


def post_json(url, payload, token="", timeout=5, raw=None):
    data = raw if raw is not None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    if token:
        req.add_header("X-Relay-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.getcode(), json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8") or "{}"
        e.close()
        return e.code, json.loads(body)


class RelayTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pt-relay-test-")
        self._orig_cfg_file = APP.CONFIG_FILE
        self._orig_cfg = dict(APP.CONFIG)
        APP.CONFIG_FILE = os.path.join(self.tmp, "配置.json")
        APP.CONFIG.clear()
        APP.CONFIG.update(dict(APP.DEFAULT_CONFIG))
        节点._relay_cache.update({"at": 0.0, "ok": False, "msg": "", "count": 0})
        主程序._RELAY_DONE["url"] = ""
        self._servers = []
        self._procs = []
        self.relay = self.start_relay()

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
        self.relay.stop()
        APP.CONFIG_FILE = self._orig_cfg_file
        APP.CONFIG.clear()
        APP.CONFIG.update(self._orig_cfg)
        节点._relay_cache.update({"at": 0.0, "ok": False, "msg": "", "count": 0})
        主程序._RELAY_DONE["url"] = ""
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start_relay(self, token="", data_name="relay_nodes.json"):
        relay = relay_server.Relay(data_path=os.path.join(self.tmp, data_name), token=token, quiet=True)
        port = relay.start("127.0.0.1", 0)
        relay.base = "http://127.0.0.1:%d" % port
        self._servers.append(relay.httpd)
        return relay

    def start_node(self, code="NODE01", nickname="测试机"):
        APP.CONFIG.update({"node_code": code, "nickname": nickname})
        srv = APP.LocalServer()
        port = srv.start(port_start=0)
        self._servers.append(srv.httpd)
        return "http://127.0.0.1:%d" % port

    def start_node_proc(self, code, nickname):
        """真开一个独立进程当「另一台电脑」，编码/昵称才是它自己的"""
        cfg = os.path.join(self.tmp, "machine-%s.json" % code)
        script = (
            "import sys, time\n"
            "sys.path.insert(0, %r)\n"
            "import 服务器 as APP\n"
            "APP.CONFIG_FILE = %r\n"
            "APP.CONFIG.update({'node_code': %r, 'nickname': %r})\n"
            "srv = APP.LocalServer()\n"
            "port = srv.start(port_start=0)\n"
            "print(port, flush=True)\n"
            "time.sleep(60)\n"
        ) % (BASE, cfg, code, nickname)
        proc = subprocess.Popen([sys.executable, "-c", script], cwd=BASE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self._procs.append(proc)
        line = proc.stdout.readline().strip()
        if not line.isdigit():
            self.fail("另一个节点没起来：%s" % proc.stderr.read())
        return "http://127.0.0.1:%s" % line


class RegisterTests(RelayTestBase):
    def test_register_assigns_code_and_same_url_keeps_it(self):
        code, data = post_json(self.relay.base + "/register",
                               {"url": "https://a-b.trycloudflare.com", "name": "电脑A"})
        self.assertEqual(code, 200)
        first = data["code"]
        self.assertRegex(first, r"^[2-9A-HJKMNP-Z]{6}$")
        self.assertEqual(data["name"], "电脑A")

        code, data = post_json(self.relay.base + "/register",
                               {"url": "https://a-b.trycloudflare.com", "name": "电脑A改"})
        self.assertEqual(code, 200)
        self.assertEqual(data["code"], first, "同一个网址又没带编码，应该还给同一个编码")
        self.assertEqual(data["name"], "电脑A改")
        _, listing = get_json(self.relay.base + "/nodes")
        self.assertEqual(listing["count"], 1)

    def test_code_is_stable_when_tunnel_url_changes(self):
        code, data = post_json(self.relay.base + "/register",
                               {"code": "AAA222", "url": "https://one.trycloudflare.com", "name": "一号机"})
        self.assertEqual(code, 200)
        self.assertEqual(data["code"], "AAA222")

        code, data = post_json(self.relay.base + "/register",
                               {"code": "AAA222", "url": "https://two.trycloudflare.com", "name": "一号机"})
        self.assertEqual(code, 200)
        self.assertEqual(data["code"], "AAA222")
        _, listing = get_json(self.relay.base + "/nodes")
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["nodes"][0]["url"], "https://two.trycloudflare.com")

    def test_same_url_under_new_code_does_not_leave_a_zombie(self):
        post_json(self.relay.base + "/register", {"code": "OLD111", "url": "https://x.trycloudflare.com"})
        post_json(self.relay.base + "/register", {"code": "NEW222", "url": "https://x.trycloudflare.com"})
        _, listing = get_json(self.relay.base + "/nodes")
        self.assertEqual([n["code"] for n in listing["nodes"]], ["NEW222"])

    def test_bad_register_is_rejected(self):
        code, data = post_json(self.relay.base + "/register", {"name": "没网址"})
        self.assertEqual(code, 400)
        self.assertFalse(data["ok"])
        code, data = post_json(self.relay.base + "/register", {"url": "ftp://x"})
        self.assertEqual(code, 400)
        code, data = post_json(self.relay.base + "/register", {}, raw=b"not json")
        self.assertEqual(code, 400)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(self.relay.base + "/register", timeout=3)
        self.assertEqual(cm.exception.code, 404)
        cm.exception.close()

    def test_unregister(self):
        post_json(self.relay.base + "/register", {"code": "GONE01", "url": "https://g.trycloudflare.com"})
        code, data = post_json(self.relay.base + "/unregister", {"code": "GONE01"})
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        _, listing = get_json(self.relay.base + "/nodes")
        self.assertEqual(listing["count"], 0)

    def test_nodes_are_persisted_to_json(self):
        post_json(self.relay.base + "/register", {"code": "KEEP01", "url": "https://k.trycloudflare.com", "name": "留存"})
        again = relay_server.Relay(data_path=os.path.join(self.tmp, "relay_nodes.json"))
        self.assertIn("KEEP01", again.store.nodes)
        self.assertEqual(again.store.nodes["KEEP01"]["name"], "留存")


class NodesListTests(RelayTestBase):
    def test_max_age_filters_stale_nodes(self):
        post_json(self.relay.base + "/register", {"code": "OLD111", "url": "https://o.trycloudflare.com"})
        post_json(self.relay.base + "/register", {"code": "NEW222", "url": "https://n.trycloudflare.com"})
        with self.relay.store.lock:
            self.relay.store.nodes["OLD111"]["updated"] = time.time() - 7200

        _, fresh = get_json(self.relay.base + "/nodes?max_age=60")
        self.assertEqual([n["code"] for n in fresh["nodes"]], ["NEW222"])
        _, allnodes = get_json(self.relay.base + "/nodes?max_age=0")
        self.assertEqual(allnodes["count"], 2)

    def test_root_reports_service_and_count(self):
        post_json(self.relay.base + "/register", {"code": "AAA222", "url": "https://a.trycloudflare.com"})
        code, info = get_json(self.relay.base + "/")
        self.assertEqual(code, 200)
        self.assertEqual(info["service"], relay_server.SERVICE)
        self.assertEqual(info["nodes"], 1)


class TokenTests(RelayTestBase):
    def test_token_required_for_register_only(self):
        relay = self.start_relay(token="s3cret", data_name="t.json")
        code, data = post_json(relay.base + "/register", {"url": "https://t.trycloudflare.com"})
        self.assertEqual(code, 403)
        self.assertIn("口令", data["error"])

        code, data = post_json(relay.base + "/register", {"url": "https://t.trycloudflare.com"},
                               token="s3cret")
        self.assertEqual(code, 200)

        code, listing = get_json(relay.base + "/nodes")
        self.assertEqual(code, 200, "读清单不需要口令")
        self.assertEqual(listing["count"], 1)


class RelaySearchTests(RelayTestBase):
    def test_search_fans_out_to_registered_nodes(self):
        node_url = self.start_node(code="NODE01", nickname="有货的电脑")
        post_json(self.relay.base + "/register", {"code": "NODE01", "url": node_url, "name": "有货的电脑"})

        code, data = get_json(self.relay.base + "/search?" + urllib.parse.urlencode({"q": "时钟"}))
        self.assertEqual(code, 200)
        names = [r["name"] for r in data["results"]]
        self.assertIn("世界时钟", names)
        self.assertTrue(all(r["_node"]["code"] == "NODE01" for r in data["results"]))
        self.assertEqual(data["nodes"][0]["ok"], True)
        self.assertNotIn("/Users/", json.dumps(data, ensure_ascii=False))

    def test_search_without_keyword_is_rejected(self):
        code, data = get_json(self.relay.base + "/search")
        self.assertEqual(code, 400)

    def test_dead_node_does_not_block_others(self):
        good = self.start_node(code="GOOD01", nickname="好的")
        post_json(self.relay.base + "/register", {"code": "GOOD01", "url": good})
        post_json(self.relay.base + "/register", {"code": "DEAD01", "url": "http://127.0.0.1:1"})
        t0 = time.time()
        code, data = get_json(self.relay.base + "/search?" + urllib.parse.urlencode({"q": "时钟"}))
        self.assertEqual(code, 200)
        self.assertLess(time.time() - t0, 8)
        self.assertIn("世界时钟", [r["name"] for r in data["results"]])
        bad = [n for n in data["nodes"] if n["code"] == "DEAD01"][0]
        self.assertFalse(bad["ok"])


class ClientTests(RelayTestBase):
    def test_register_then_sync_pulls_other_nodes(self):
        other = self.start_node_proc("OTHER1", "二号机")
        APP.CONFIG.update({"relay_url": self.relay.base, "node_code": "LOCAL1", "nickname": "本机"})

        ok, msg = 节点.relay_register("http://127.0.0.1:9999")
        self.assertTrue(ok, msg)
        self.assertIn("LOCAL1", self.relay.store.nodes)

        # 另一台电脑自己登记（编码 + 穿透网址）
        post_json(self.relay.base + "/register", {"code": "OTHER1", "url": other, "name": "二号机"})

        ok, msg, n = 节点.sync_relay(force=True)
        self.assertTrue(ok, msg)
        self.assertEqual(n, 1)
        codes = [x["code"] for x in 节点.list_nodes()]
        self.assertEqual(codes, ["OTHER1"], "自己不该加进自己的清单")
        self.assertEqual(节点.list_nodes()[0]["from"], "relay")

        results, statuses, local = 主程序.run_multi_search(搜索引擎.scan(), "时钟", timeout=1.5)
        self.assertGreaterEqual(local, 2)
        remote = [r for r in results if r.get("_node")]
        self.assertTrue(remote)
        self.assertTrue(all(r["_node"]["code"] == "OTHER1" for r in remote))
        self.assertEqual(statuses[0]["ok"], True)

        # 中继上删掉 -> 下次同步本地清单也跟着清掉
        post_json(self.relay.base + "/unregister", {"code": "OTHER1"})
        ok, msg, n = 节点.sync_relay(force=True)
        self.assertTrue(ok, msg)
        self.assertEqual(节点.list_nodes(), [])

    def test_manual_nodes_are_not_overwritten_by_relay(self):
        APP.CONFIG.update({"relay_url": self.relay.base, "node_code": "LOCAL1"})
        APP.CONFIG["search_nodes"] = [{"code": "MINE01", "url": "http://127.0.0.1:5", "name": "手填的", "added": 1}]
        post_json(self.relay.base + "/register", {"code": "MINE01", "url": "https://z.trycloudflare.com", "name": "中继的"})
        ok, msg, n = 节点.sync_relay(force=True)
        self.assertTrue(ok, msg)
        self.assertEqual(n, 0)
        node = 节点.list_nodes()[0]
        self.assertEqual(node["name"], "手填的")
        self.assertEqual(node["url"], "http://127.0.0.1:5")

    def test_auto_relay_registers_tunnel_url_once(self):
        APP.CONFIG.update({"relay_url": self.relay.base, "node_code": "LOCAL1", "nickname": "本机"})
        ok, msg = 主程序.auto_relay("http://127.0.0.1:9999")
        self.assertFalse(ok)
        self.assertEqual(msg, "", "本地地址是仅本机模式，不该往中继登记")
        self.assertNotIn("LOCAL1", self.relay.store.nodes)

        ok, msg = 主程序.auto_relay("https://fake.trycloudflare.com")
        self.assertTrue(ok, msg)
        entry = self.relay.store.nodes["LOCAL1"]
        self.assertEqual(entry["url"], "https://fake.trycloudflare.com")
        self.assertEqual(entry["name"], "本机")

        ok, msg = 主程序.auto_relay("https://fake.trycloudflare.com")
        self.assertTrue(ok)
        self.assertEqual(msg, "", "同一个隧道网址不用重复打日志/重复登记")

    def test_sync_without_relay_does_nothing(self):
        t0 = time.time()
        ok, msg, n = 节点.sync_relay(force=True)
        self.assertFalse(ok)
        self.assertEqual(n, 0)
        self.assertEqual(节点.list_nodes(), [])
        self.assertLess(time.time() - t0, 0.5)

    def test_sync_when_relay_is_down_reports_error(self):
        APP.CONFIG["relay_url"] = "http://127.0.0.1:1"
        ok, msg, n = 节点.sync_relay(force=True, timeout=0.6)
        self.assertFalse(ok)
        self.assertIn("中继没连上", msg)
        self.assertEqual(n, 0)

    def test_relay_search_result_shape(self):
        node_url = self.start_node(code="NODE01", nickname="有货的电脑")
        post_json(self.relay.base + "/register", {"code": "NODE01", "url": node_url})
        APP.CONFIG["relay_url"] = self.relay.base
        entries, statuses = 节点.relay_search("时钟")
        self.assertIn("世界时钟", [e["name"] for e in entries])
        self.assertEqual(entries[0]["_node"]["code"], "NODE01")
        self.assertTrue(statuses[0]["ok"])
        self.assertNotIn("dir", entries[0])

    def test_run_multi_search_falls_back_to_relay_when_nodes_unreachable(self):
        APP.CONFIG.update({"relay_url": self.relay.base, "node_code": "LOCAL1"})
        APP.CONFIG["search_nodes"] = [{"code": "DEAD01", "url": "http://127.0.0.1:1", "name": "死节点", "added": 1}]
        fake_entry = {
            "id": "library:x", "name": "时钟 Pro", "emoji": "🕐", "desc": "中继代查到的",
            "tags": ["时钟"], "kind": "library", "source": "自带成品库", "added": 1.0,
            "has_backend": False, "_score": 50.0,
            "_node": {"code": "DEAD01", "url": "http://127.0.0.1:1", "name": "死节点"},
        }
        dead_status = {"ok": False, "code": "DEAD01", "name": "死节点", "count": 0, "ms": 1, "error": "连不上"}
        relay_status = {"ok": True, "code": "DEAD01", "name": "死节点", "count": 1, "ms": 5, "error": ""}
        with mock.patch.object(节点, "query_nodes", return_value=([], [dead_status])), \
                mock.patch.object(节点, "relay_search", return_value=([fake_entry], [relay_status])):
            results, statuses, local = 主程序.run_multi_search(搜索引擎.scan(), "时钟")
        self.assertIn("时钟 Pro", [r["name"] for r in results])
        self.assertTrue(statuses[0]["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
