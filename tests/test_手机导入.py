#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
手机版「快速导入网站」的自动化测试
运行：python3 -m unittest discover -s tests -v
"""

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import 节点                     # noqa: E402
import 搜索引擎                 # noqa: E402
import 服务器 as APP            # noqa: E402


def make_zip(entries):
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            if name.endswith("/"):
                z.writestr(zipfile.ZipInfo(name), b"")
            else:
                z.writestr(name, data)
    return bio.getvalue()


def multipart(filename, data, field="file"):
    boundary = "----pttestboundary123"
    body = (
        ("--%s\r\n" % boundary).encode()
        + ('Content-Disposition: form-data; name="%s"; filename="%s"\r\n' % (field, filename)).encode("utf-8")
        + b"Content-Type: application/octet-stream\r\n\r\n"
        + data
        + ("\r\n--%s--\r\n" % boundary).encode()
    )
    return "multipart/form-data; boundary=%s" % boundary, body


def post(url, body, ctype, timeout=8):
    req = urllib.request.Request(url, data=body, headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.getcode(), json.loads(raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace") or "{}"
        e.close()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw}


class MobileImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pt-import-test-")
        self._orig_cfg_file = APP.CONFIG_FILE
        self._orig_cfg = dict(APP.CONFIG)
        self._orig_mine = APP.MY_SITES_DIR
        self._orig_sa_mine = 搜索引擎.MY_DIR
        self._orig_limits = (APP.MAX_IMPORT_SIZE, APP.MAX_IMPORT_UNCOMPRESSED, APP.MAX_IMPORT_FILES)
        APP.CONFIG_FILE = os.path.join(self.tmp, "配置.json")
        APP.CONFIG.clear()
        APP.CONFIG.update(dict(APP.DEFAULT_CONFIG))
        APP.CONFIG.update({"node_code": "IMPT01", "nickname": "测试机"})
        self.sites = os.path.join(self.tmp, "我的网站")
        os.makedirs(self.sites)
        APP.MY_SITES_DIR = self.sites
        搜索引擎.MY_DIR = self.sites
        self._servers = []

    def tearDown(self):
        APP.MAX_IMPORT_SIZE, APP.MAX_IMPORT_UNCOMPRESSED, APP.MAX_IMPORT_FILES = self._orig_limits
        for s in self._servers:
            try:
                s.shutdown()
                s.server_close()
            except Exception:
                pass
        APP.CONFIG_FILE = self._orig_cfg_file
        APP.CONFIG.clear()
        APP.CONFIG.update(self._orig_cfg)
        APP.MY_SITES_DIR = self._orig_mine
        搜索引擎.MY_DIR = self._orig_sa_mine
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self):
        srv = APP.LocalServer()
        port = srv.start(port_start=0)
        self._servers.append(srv.httpd)
        return "http://127.0.0.1:%d" % port

    def upload(self, base, filename, data):
        ctype, body = multipart(filename, data)
        return post(base + "/_search-app/api/import", body, ctype)

    def test_html_upload_imports_and_searchable(self):
        base = self.start()
        html = "<!doctype html><meta charset='utf-8'><title>小猫网站</title><body><h1>hello kitty</h1></body>".encode("utf-8")
        code, d = self.upload(base, "小猫网站.html", html)
        self.assertEqual(code, 200, d)
        self.assertTrue(d["ok"])
        self.assertEqual(d["name"], "小猫网站")
        self.assertEqual(d["kind"], "html")
        self.assertTrue(d["url"].startswith("/_site/"))
        self.assertTrue(os.path.isfile(os.path.join(self.sites, "小猫网站", "index.html")))
        info = json.load(open(os.path.join(self.sites, "小猫网站", "应用信息.json"), encoding="utf-8"))
        self.assertEqual(info["name"], "小猫网站")
        self.assertIn("tags", info)
        # 打开链接能取到页面
        with urllib.request.urlopen(base + d["url"], timeout=5) as r:
            page = r.read().decode("utf-8")
        self.assertIn("hello kitty", page)
        # 马上能在搜索结果里搜到，并带打开链接
        with urllib.request.urlopen(base + "/_search-app/api/search?" + urllib.parse.urlencode({"q": "小猫网站"}), timeout=5) as r:
            res = json.loads(r.read().decode("utf-8"))
        hit = [x for x in res["results"] if x["name"] == "小猫网站"]
        self.assertEqual(len(hit), 1, res)
        self.assertTrue(hit[0]["local"])
        self.assertEqual(hit[0]["open"], d["url"])

    def test_zip_upload_unwraps_folder_and_renames(self):
        base = self.start()
        z = make_zip({
            "我的游戏/index.html": "<h1>game</h1>",
            "我的游戏/style.css": "body{}",
            "我的游戏/js/main.js": "console.log(1)",
            "__MACOSX/._index.html": "junk",
        })
        code, d = self.upload(base, "我的游戏.zip", z)
        self.assertEqual(code, 200, d)
        self.assertEqual(d["name"], "我的游戏")
        self.assertEqual(d["kind"], "zip")
        self.assertTrue(os.path.isfile(os.path.join(self.sites, "我的游戏", "index.html")))
        self.assertTrue(os.path.isfile(os.path.join(self.sites, "我的游戏", "js", "main.js")))
        # 重名自动加后缀
        code, d2 = self.upload(base, "我的游戏.zip", z)
        self.assertEqual(code, 200, d2)
        self.assertEqual(d2["name"], "我的游戏-2")
        self.assertTrue(os.path.isdir(os.path.join(self.sites, "我的游戏-2")))

    def test_zip_without_index_uses_first_html(self):
        base = self.start()
        z = make_zip({"site/start.html": "<h1>入口</h1>"})
        code, d = self.upload(base, "入口站.zip", z)
        self.assertEqual(code, 200, d)
        idx = os.path.join(self.sites, "入口站", "index.html")
        self.assertTrue(os.path.isfile(idx))
        with open(idx, encoding="utf-8") as f:
            self.assertIn("入口", f.read())

    def test_zip_slip_rejected(self):
        base = self.start()
        z = make_zip({"../evil.txt": "pwn", "index.html": "<h1>x</h1>"})
        code, d = self.upload(base, "坏包.zip", z)
        self.assertEqual(code, 400)
        self.assertFalse(d["ok"])
        self.assertIn("路径", d["error"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "evil.txt")))
        self.assertFalse(os.path.isdir(os.path.join(self.sites, "坏包")))

    def test_zip_with_absolute_path_and_symlink_rejected(self):
        base = self.start()
        z = make_zip({"/etc/passwd": "x", "index.html": "<h1>x</h1>"})
        code, d = self.upload(base, "绝对路径.zip", z)
        self.assertEqual(code, 400)
        # 符号链接
        bio = io.BytesIO()
        with zipfile.ZipFile(bio, "w") as zf:
            zi = zipfile.ZipInfo("link")
            zi.external_attr = (0o120777 << 16)
            zf.writestr(zi, "/etc/passwd")
            zf.writestr("index.html", "<h1>x</h1>")
        code, d = self.upload(base, "链接.zip", bio.getvalue())
        self.assertEqual(code, 400)
        self.assertIn("链接", d["error"])

    def test_bad_zip_and_wrong_ext_and_empty(self):
        base = self.start()
        code, d = self.upload(base, "坏.zip", b"not a zip at all")
        self.assertEqual(code, 400)
        self.assertIn("压缩包", d["error"])
        code, d = self.upload(base, "程序.exe", b"MZ")
        self.assertEqual(code, 400)
        self.assertIn("只支持", d["error"])
        code, d = self.upload(base, "空.html", b"")
        self.assertEqual(code, 400)
        # zip 里没有网页
        code, d = self.upload(base, "没网页.zip", make_zip({"readme.txt": "hi"}))
        self.assertEqual(code, 400)
        self.assertIn("网页", d["error"])

    def test_size_limits_and_zip_bomb(self):
        base = self.start()
        # 把上传限制临时调小来测
        APP.MAX_IMPORT_SIZE = 1024
        code, d = self.upload(base, "大.html", b"x" * 2048)
        self.assertEqual(code, 400)
        self.assertIn("太大", d["error"])
        APP.MAX_IMPORT_SIZE = 50 * 1024 * 1024
        # 压缩炸弹：解压后超过上限
        APP.MAX_IMPORT_UNCOMPRESSED = 1024
        z = make_zip({"index.html": "x" * 5000})
        code, d = self.upload(base, "炸弹.zip", z)
        self.assertEqual(code, 400)
        self.assertIn("解压后太大", d["error"])
        # 文件数太多
        APP.MAX_IMPORT_UNCOMPRESSED = 120 * 1024 * 1024
        APP.MAX_IMPORT_FILES = 5
        z = make_zip({"index.html": "<h1>x</h1>", **{"f%d.txt" % i: "a" for i in range(10)}})
        code, d = self.upload(base, "太多.zip", z)
        self.assertEqual(code, 400)
        self.assertIn("太多", d["error"])

    def test_raw_upload_with_query_filename(self):
        base = self.start()
        body = b"<!doctype html><h1>raw</h1>"
        url = base + "/_search-app/api/import?filename=" + urllib.parse.quote("原始上传.html")
        code, d = post(url, body, "application/octet-stream")
        self.assertEqual(code, 200, d)
        self.assertEqual(d["name"], "原始上传")
        self.assertTrue(os.path.isfile(os.path.join(self.sites, "原始上传", "index.html")))

    def test_request_too_large_returns_413(self):
        base = self.start()
        ctype, body = multipart("x.html", b"<h1>x</h1>")
        # 伪造一个超大 Content-Length（服务端只看头就拒绝）
        req = urllib.request.Request(base + "/_search-app/api/import", data=body,
                                     headers={"Content-Type": ctype, "Content-Length": str(60 * 1024 * 1024)})
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("应该返回 413")
        except Exception as e:
            self.assertIn("413", str(e))

    def test_library_site_preview_route(self):
        base = self.start()
        # 成品库里已有的站点可以通过 /_lib/<名字>/ 打开
        lib_dir = os.path.join(BASE, "资源库", "成品")
        names = [n for n in os.listdir(lib_dir) if os.path.isfile(os.path.join(lib_dir, n, "index.html"))]
        if not names:
            self.skipTest("成品库为空")
        name = names[0]
        with urllib.request.urlopen(base + "/_lib/" + urllib.parse.quote(name) + "/", timeout=5) as r:
            self.assertEqual(r.getcode(), 200)
            self.assertIn("<html", r.read().decode("utf-8", "replace").lower())
        # 路径穿越
        req = urllib.request.Request(base + "/_lib/" + urllib.parse.quote("../服务器.py", safe=""))
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("应该 404")
        except urllib.error.HTTPError as e:
            self.assertIn(e.code, (400, 403, 404))


if __name__ == "__main__":
    unittest.main()
