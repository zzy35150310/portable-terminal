#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Windows 兼容测试（在 Mac 上模拟 msvcrt 键码，不需要真的 Windows）
运行：python3 -m unittest discover -s tests -v
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import urllib.request
from unittest import mock

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import relay_server              # noqa: E402
import 主程序                     # noqa: E402
import 服务器 as APP              # noqa: E402


class FakeMsvcrt(object):
    """模拟 Windows 的 msvcrt：getwch 从队列里拿字符，kbhit 看还剩多少"""

    def __init__(self, keys=()):
        self.keys = list(keys)

    def getwch(self):
        return self.keys.pop(0)

    def kbhit(self):
        return bool(self.keys)


class DecodeWindowsKeyTests(unittest.TestCase):
    def test_arrow_keys(self):
        self.assertEqual(主程序.decode_windows_key("\xe0", "H"), "up")
        self.assertEqual(主程序.decode_windows_key("\xe0", "P"), "down")
        self.assertEqual(主程序.decode_windows_key("\xe0", "K"), "left")
        self.assertEqual(主程序.decode_windows_key("\xe0", "M"), "right")
        self.assertEqual(主程序.decode_windows_key("\x00", "H"), "up")
        self.assertEqual(主程序.decode_windows_key("\x00", "P"), "down")
        self.assertEqual(主程序.decode_windows_key("\xe0", "G"), "other")

    def test_bytes_from_getch(self):
        self.assertEqual(主程序.decode_windows_key(b"\xe0", b"H"), "up")
        self.assertEqual(主程序.decode_windows_key(b"\x00", b"P"), "down")
        self.assertEqual(主程序.decode_windows_key(b"3"), "3")
        self.assertEqual(主程序.decode_windows_key(b"\r"), "enter")

    def test_enter_esc_digits_and_chars(self):
        self.assertEqual(主程序.decode_windows_key("\r"), "enter")
        self.assertEqual(主程序.decode_windows_key("\n"), "enter")
        self.assertEqual(主程序.decode_windows_key("\x1b"), "esc")
        self.assertEqual(主程序.decode_windows_key("3"), "3")
        self.assertEqual(主程序.decode_windows_key("q"), "q")
        self.assertEqual(主程序.decode_windows_key("中"), "中")

    def test_ctrl_c_and_ctrl_d(self):
        with self.assertRaises(KeyboardInterrupt):
            主程序.decode_windows_key("\x03")
        with self.assertRaises(EOFError):
            主程序.decode_windows_key("\x04")

    def test_prefix_without_second_is_other(self):
        self.assertEqual(主程序.decode_windows_key("\xe0"), "other")


class ReadKeyDispatchTests(unittest.TestCase):
    def test_read_key_uses_msvcrt_when_present(self):
        for keys, want in ((["\xe0", "H"], "up"), (["\x00", "P"], "down"),
                           (["\xe0", "K"], "left"), (["\xe0", "M"], "right"),
                           (["\r"], "enter"), (["\x1b"], "esc"), (["2"], "2")):
            with mock.patch.object(主程序, "msvcrt", FakeMsvcrt(keys)):
                self.assertEqual(主程序._read_key(), want)

    def test_win_poll_chars_swallows_arrows_and_reads_text(self):
        fake = FakeMsvcrt(["\xe0", "H", "a", "\x00", "P", "b"])
        with mock.patch.object(主程序, "msvcrt", fake):
            self.assertEqual("".join(主程序._win_poll_chars(0.05)), "ab")

    def test_win_poll_chars_returns_empty_when_no_input(self):
        with mock.patch.object(主程序, "msvcrt", FakeMsvcrt([])):
            t0 = time.time()
            self.assertEqual(主程序._win_poll_chars(0.03), [])
            self.assertLess(time.time() - t0, 0.5)

    def test_import_and_read_key_without_termios_in_subprocess(self):
        """模拟 Windows：拦掉 termios/tty 的 import，主程序还能导入并读方向键"""
        script = textwrap.dedent("""
            import sys
            class Block:
                def find_spec(self, name, path=None, target=None):
                    if name in ("termios", "tty"):
                        raise ImportError("blocked " + name)
                    return None
            sys.meta_path.insert(0, Block())
            sys.path.insert(0, %r)
            import 主程序
            assert 主程序.termios is None and 主程序.tty is None
            class FakeM:
                def __init__(self, keys):
                    self.keys = list(keys)
                def getwch(self):
                    return self.keys.pop(0)
                def kbhit(self):
                    return bool(self.keys)
            out = []
            for keys in (["\\xe0", "H"], ["\\xe0", "P"], ["\\xe0", "K"], ["\\xe0", "M"], ["\\x1b"], ["\\r"]):
                主程序.msvcrt = FakeM(keys)
                out.append(主程序._read_key())
            主程序.msvcrt = FakeM(["\\xe0", "H", "a", "\\x00", "P", "b"])
            out.append("".join(主程序._win_poll_chars(0.05)))
            print(" ".join(out))
        """) % BASE
        r = subprocess.run([sys.executable, "-c", script], cwd=BASE,
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1], "up down left right esc enter ab")


class CopyClipTests(unittest.TestCase):
    def test_windows_uses_clip_with_utf16(self):
        calls = []

        def fake_run(cmd, **kw):
            calls.append((cmd, kw.get("input")))
            return subprocess.CompletedProcess(cmd, 0)

        with mock.patch.object(APP.sys, "platform", "win32"), \
                mock.patch.object(APP.subprocess, "run", side_effect=fake_run):
            self.assertTrue(APP.copy_clip("你好世界"))
        self.assertEqual(calls[0][0], ["clip"])
        self.assertTrue(calls[0][1].startswith(b"\xff\xfe"))
        self.assertEqual(calls[0][1][2:].decode("utf-16-le"), "你好世界")

    def test_windows_falls_back_to_powershell(self):
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 1 if cmd[0] == "clip" else 0)

        with mock.patch.object(APP.sys, "platform", "win32"), \
                mock.patch.object(APP.subprocess, "run", side_effect=fake_run):
            self.assertTrue(APP.copy_clip("abc"))
        self.assertEqual(calls[0][0], "clip")
        self.assertEqual(calls[1][0], "powershell")
        self.assertIn("-EncodedCommand", calls[1])

    def test_posix_uses_pbcopy_like_before(self):
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0)

        with mock.patch.object(APP.sys, "platform", "darwin"), \
                mock.patch.object(APP.shutil, "which", side_effect=lambda n: "/usr/bin/" + n if n == "pbcopy" else None), \
                mock.patch.object(APP.subprocess, "run", side_effect=fake_run):
            self.assertTrue(APP.copy_clip("hello"))
        self.assertEqual(calls[0], ["/usr/bin/pbcopy"])

    def test_no_clipboard_tool_returns_false(self):
        with mock.patch.object(APP.sys, "platform", "linux"), \
                mock.patch.object(APP.shutil, "which", return_value=None):
            self.assertFalse(APP.copy_clip("hello"))


class LauncherAndRelayTests(unittest.TestCase):
    def test_windows_bat_launcher(self):
        path = os.path.join(BASE, "启动.bat")
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as f:
            raw = f.read()
        self.assertIn(b"\r\n", raw, "bat 要用 CRLF 换行")
        text = raw.decode("utf-8")
        self.assertIn("chcp 65001", text)
        self.assertIn("主程序.py", text)
        self.assertIn("where py", text)
        self.assertIn("where python", text)
        self.assertIn("PYTHONUTF8=1", text)
        self.assertTrue(os.path.isfile(os.path.join(BASE, "启动.command")))

    def test_relay_server_runs_via_cli_port_arg(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        with tempfile.TemporaryDirectory(prefix="pt-win-relay-") as tmp:
            data = os.path.join(tmp, "nodes.json")
            proc = subprocess.Popen(
                [sys.executable, "relay_server.py", "--host", "127.0.0.1", "--port", str(port), "--data", data],
                cwd=BASE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                body = None
                for _ in range(40):
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=1) as r:
                            body = json.loads(r.read().decode("utf-8"))
                        break
                    except Exception:
                        time.sleep(0.1)
                self.assertIsNotNone(body, "relay_server.py 用 --port 没起来")
                self.assertEqual(body["service"], relay_server.SERVICE)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
                proc.stdout.close()

    def test_relay_server_has_no_posix_only_imports(self):
        with open(os.path.join(BASE, "relay_server.py"), encoding="utf-8") as f:
            src = f.read()
        for bad in ("import fcntl", "import pwd", "import termios", "os.fork", "pbcopy"):
            self.assertNotIn(bad, src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
