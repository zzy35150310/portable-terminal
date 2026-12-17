#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
便携终端系统 · 本地服务器 + 免费公网隧道
只用 Python 标准库（3.8+），不需要安装任何东西

  · /_chat/...   多人密码聊天室（密码在 配置.json 里改，默认 35）
  · /_pv/...     私密双向聊天（主人端在终端，访客端在网页，相互时间校验码）
  · 其余路径     发布当前站点（纯前端静态文件；带 后端命令.txt 时自动代理到后端）
"""

import os
import sys
import io
import json
import time
import uuid
import zipfile
import tempfile
import socket
import shutil
import threading
import subprocess
import webbrowser
import urllib.parse
import mimetypes
import re
import http.client

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import 时钟
import 私密
import 搜索引擎
import 节点

if getattr(sys, "frozen", False):
    # PyInstaller 打包后：以 exe 所在目录作可写根目录，首次运行把内置数据拷过去
    BASE = os.path.dirname(sys.executable)
    _mei = getattr(sys, "_MEIPASS", "")
    if _mei and not os.path.isdir(os.path.join(BASE, "应用")):
        import shutil as _sh
        for _n in ("应用", "资源库", "我的网站", "预览图"):
            _s = os.path.join(_mei, _n)
            if os.path.isdir(_s):
                _sh.copytree(_s, os.path.join(BASE, _n))
        for _n in ("README.md", "使用说明.txt"):
            _s = os.path.join(_mei, _n)
            if os.path.isfile(_s):
                _sh.copy2(_s, os.path.join(BASE, _n))
else:
    BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "聊天数据")
FILE_DIR = os.path.join(DATA_DIR, "文件")
PV_FILE_DIR = os.path.join(DATA_DIR, "私密文件")
MSG_FILE = os.path.join(DATA_DIR, "消息.jsonl")
CONFIG_FILE = os.path.join(BASE, "配置.json")

APP_DIR = os.path.join(BASE, "应用")
CHAT_SITE = os.path.join(APP_DIR, "密码聊天室")
PV_SITE = os.path.join(APP_DIR, "私密聊天")
MY_SITES_DIR = os.path.join(BASE, "我的网站")
SEARCH_APP_PAGE = os.path.join(APP_DIR, "手机搜索", "index.html")
LIB_DIR = os.path.join(BASE, "资源库", "成品")

MAX_UPLOAD = 300 * 1024 * 1024      # 单个文件最大 300MB
MAX_TEXT_LEN = 4000
MAX_HISTORY = 800
TOKEN_TTL = 7 * 24 * 3600

DEFAULT_CONFIG = {"timezone": "Asia/Shanghai", "nickname": "主人", "chat_password": "35",
                  "relay_url": "", "relay_token": "", "relay_auto": True}

C = {"g": "\033[32m", "y": "\033[33m", "c": "\033[36m", "r": "\033[31m",
     "b": "\033[1m", "d": "\033[2m", "0": "\033[0m"}


def color(s, k):
    return C.get(k, "") + str(s) + C["0"]


def copy_clip(text):
    """复制文字到系统剪贴板：macOS 用 pbcopy，Windows 用 clip/PowerShell，Linux 试 wl-copy/xclip"""
    data = str(text or "")
    try:
        if sys.platform == "win32":
            # clip 吃 UTF-16（带 BOM）才不乱码；不行再用 PowerShell 的 Set-Clipboard
            r = subprocess.run(["clip"], input=b"\xff\xfe" + data.encode("utf-16-le"), check=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if r.returncode == 0:
                return True
            import base64
            script = base64.b64encode("Set-Clipboard -Value ([Console]::In.ReadToEnd())".encode("utf-16-le")).decode("ascii")
            r = subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", script],
                               input=data.encode("utf-8"), check=False,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return r.returncode == 0
        for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"]):
            exe = shutil.which(cmd[0])
            if not exe:
                continue
            subprocess.run([exe] + cmd[1:], input=data.encode("utf-8"), check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    except Exception:
        pass
    return False


# ----------------------------------------------------------------------------
# 配置
# ----------------------------------------------------------------------------
CONFIG = dict(DEFAULT_CONFIG)


def load_config():
    global CONFIG
    cfg = dict(DEFAULT_CONFIG)
    try:
        if os.path.isfile(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
    except Exception:
        pass
    CONFIG = cfg
    return cfg


def save_config(**kw):
    global CONFIG
    CONFIG.update(kw)
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(CONFIG, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return CONFIG


def chat_password():
    return str(CONFIG.get("chat_password") or "35")


load_config()

for _d in (DATA_DIR, FILE_DIR, PV_FILE_DIR):
    if not os.path.isdir(_d):
        try:
            os.makedirs(_d)
        except Exception:
            pass


# ----------------------------------------------------------------------------
# 当前发布站点状态（可运行时切换）
# ----------------------------------------------------------------------------
SITE_STATE = {"dir": CHAT_SITE, "backend_port": None, "backend_proc": None, "backend_dir": None}
SITE_LOCK = threading.RLock()


def port_open(p, host="127.0.0.1"):
    s = socket.socket()
    s.settimeout(0.6)
    try:
        s.connect((host, int(p)))
        return True
    except OSError:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def read_backend_info(site_dir):
    """读取 后端命令.txt / 端口.txt -> (cmd, port) 或 (None, None)"""
    bf = os.path.join(site_dir, "后端命令.txt")
    if not os.path.isfile(bf):
        return None, None
    try:
        with open(bf, "r", encoding="utf-8") as f:
            lines = [x.strip() for x in f.read().splitlines() if x.strip()]
    except Exception:
        return None, None
    if not lines:
        return None, None
    cmd = lines[0]
    port = 3000
    pf = os.path.join(site_dir, "端口.txt")
    if os.path.isfile(pf):
        try:
            with open(pf, "r", encoding="utf-8") as f:
                port = int(f.read().strip() or "3000")
        except Exception:
            pass
    elif len(lines) > 1 and lines[1].isdigit():
        port = int(lines[1])
    return cmd, port


def set_site(site_dir, say=None, backend_timeout=20):
    """
    切换当前发布的站点目录；若目录内有「后端命令.txt」则启动后端并让服务器反向代理过去。
    返回 (ok, 说明文字)
    """
    say = say or (lambda s: None)
    site_dir = os.path.abspath(site_dir)
    if not os.path.isdir(site_dir):
        return False, "目录不存在：%s" % site_dir

    with SITE_LOCK:
        old_proc = SITE_STATE.get("backend_proc")
        old_dir = SITE_STATE.get("backend_dir")
        cmd, bport = read_backend_info(site_dir)

        # 同一个目录且后端还活着 -> 直接复用
        if old_proc is not None and old_proc.poll() is None and old_dir == site_dir and cmd:
            SITE_STATE["dir"] = site_dir
            if port_open(SITE_STATE.get("backend_port") or 0):
                return True, "继续使用已运行的后端"

        # 停掉旧后端
        if old_proc is not None and old_proc.poll() is None:
            try:
                old_proc.terminate()
            except Exception:
                pass
        SITE_STATE.update({"dir": site_dir, "backend_port": None, "backend_proc": None, "backend_dir": None})

        if not cmd:
            return True, "静态站点（内置服务器直接提供）"

        if port_open(bport):
            return True, "端口 %d 已被别的程序占用，后端没法监听；请改目录里的 端口.txt 换一个端口（先由内置服务器提供页面）" % bport
        say("启动后端：%s" % cmd)
        try:
            proc = subprocess.Popen(cmd, shell=True, cwd=site_dir,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            return True, "后端启动失败（%s），先用内置服务器提供页面" % e

        t0 = time.time()
        while time.time() - t0 < backend_timeout:
            if proc.poll() is not None:
                break
            if port_open(bport):
                SITE_STATE.update({"backend_port": bport, "backend_proc": proc, "backend_dir": site_dir})
                return True, "后端已就绪（端口 %d，已自动反向代理）" % bport
            time.sleep(0.4)
        if proc.poll() is not None:
            return True, "后端启动后马上退出了（命令：%s），先用内置服务器提供页面；可在终端手动跑这条命令看报错" % cmd
        return True, "后端没在 %d 秒内起来，先用内置服务器提供页面" % backend_timeout


def stop_backend():
    with SITE_LOCK:
        proc = SITE_STATE.get("backend_proc")
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        SITE_STATE.update({"backend_port": None, "backend_proc": None, "backend_dir": None})


def current_site():
    with SITE_LOCK:
        return SITE_STATE.get("dir")


# ----------------------------------------------------------------------------
# 多人聊天室存储
# ----------------------------------------------------------------------------
class Store(object):
    def __init__(self):
        self.cond = threading.Condition()
        self.msgs = []
        self.next_id = 1
        self._load()

    def _load(self):
        if not os.path.exists(MSG_FILE):
            return
        try:
            with open(MSG_FILE, "r", encoding="utf-8") as f:
                for raw in f:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        m = json.loads(raw)
                        int(m["id"])
                    except Exception:
                        continue
                    self.msgs.append(m)
                    self.next_id = max(self.next_id, int(m["id"]) + 1)
            if len(self.msgs) > MAX_HISTORY:
                self.msgs = self.msgs[-MAX_HISTORY:]
        except Exception as e:
            print(color("[警告] 历史消息读取失败：%s" % e, "y"))

    def add(self, msg):
        with self.cond:
            msg["id"] = self.next_id
            self.next_id += 1
            msg["ts"] = time.time()
            self.msgs.append(msg)
            if len(self.msgs) > MAX_HISTORY:
                del self.msgs[:200]
            try:
                with open(MSG_FILE, "a", encoding="utf-8") as f:
                    f.write(json.dumps(msg, ensure_ascii=False) + "\n")
            except Exception as e:
                print(color("[警告] 消息写入失败：%s" % e, "y"))
            self.cond.notify_all()
            return msg

    def wait_since(self, since, timeout):
        deadline = time.time() + timeout
        with self.cond:
            while True:
                if since <= 0:
                    return self.msgs[-120:]
                new = [m for m in self.msgs if int(m["id"]) > since]
                if new:
                    return new
                left = deadline - time.time()
                if left <= 0:
                    return []
                self.cond.wait(min(left, 1.0))


STORE = Store()
TOKENS = {}
TOKENS_LOCK = threading.Lock()
LOGIN_TRIES = {}
TRIES_LOCK = threading.Lock()


def touch_token(token, name=None):
    now = time.time()
    with TOKENS_LOCK:
        info = TOKENS.get(token)
        if not info:
            return None
        info["last"] = now
        if name:
            info["name"] = name
        return info


def online_count():
    now = time.time()
    names = set()
    with TOKENS_LOCK:
        for t, info in TOKENS.items():
            if now - info.get("last", 0) < 50:
                names.add(info.get("name") or ("访客" + t[:4]))
    return max(1, len(names))


MIMES = {
    ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
    ".ico": "image/x-icon", ".mp4": "video/mp4", ".mp3": "audio/mpeg", ".pdf": "application/pdf",
    ".woff2": "font/woff2",
}


def guess_mime(path):
    ext = os.path.splitext(path)[1].lower()
    return MIMES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"


def clean_name(v):
    s = str(v or "").strip()
    s = re.sub(r"[\r\n\t]", " ", s)
    s = s[:12].strip()
    return s or "匿名访客"


def safe_filename(name):
    name = os.path.basename(str(name or "file").replace("\\", "/")).strip() or "file"
    name = name[:120]
    return re.sub(r"[^\w\u4e00-\u9fa5.\-()\[\] ]", "_", name) or "file"


def escape_html(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def safe_remove(p):
    try:
        if os.path.exists(p):
            os.remove(p)
    except Exception:
        pass


# ----------------------------------------------------------------------------
# 私密聊天的文件 / 消息辅助（终端主持端也用这些函数）
# ----------------------------------------------------------------------------
def pv_save_upload(read_fn, size, raw_name):
    """把上传流写到 私密文件/ -> (stored, ok, err)"""
    fid = uuid.uuid4().hex[:16]
    fn = safe_filename(raw_name)
    stored = "%s__%s" % (fid, fn)
    dest = os.path.join(PV_FILE_DIR, stored)
    got = 0
    try:
        with open(dest, "wb") as f:
            while got < size:
                part = read_fn(min(262144, size - got))
                if not part:
                    break
                f.write(part)
                got += len(part)
    except Exception:
        safe_remove(dest)
        return None, False, "保存失败"
    if got != size:
        safe_remove(dest)
        return None, False, "上传中断，请重试"
    return stored, True, None


def pv_store_local_file(local_path):
    """主人从终端发文件：复制到 私密文件/ -> (stored, orig_name, size, mime)"""
    local_path = os.path.expanduser(local_path.strip().strip('"').strip("'"))
    if not os.path.isfile(local_path):
        raise FileNotFoundError(local_path)
    orig = os.path.basename(local_path)
    stored = "%s__%s" % (uuid.uuid4().hex[:16], safe_filename(orig))
    dest = os.path.join(PV_FILE_DIR, stored)
    shutil.copyfile(local_path, dest)
    return stored, orig, os.path.getsize(dest), guess_mime(orig)


def pv_file_url(room, stored, role):
    tok = ("h=" + room.host_token) if role == "host" else ("t=" + (room.guest_token or ""))
    return "/_pv/files/%s?r=%s&%s" % (urllib.parse.quote(stored), room.id, tok)


def pv_host_send_text(room, text):
    text = str(text or "").strip()
    if not text:
        return None
    msg = {"type": "text", "role": "host", "name": room.host_name, "text": text[:MAX_TEXT_LEN]}
    return room.add_msg(msg)


def pv_host_send_file(room, local_path):
    stored, orig, size, mime = pv_store_local_file(local_path)
    msg = {"type": "file", "role": "host", "name": room.host_name,
           "file": {"id": stored, "name": orig, "size": size, "mime": mime,
                    "url": pv_file_url(room, stored, "host")}}
    return room.add_msg(msg)


def pv_room_role(room, guest_token, host_token):
    if not room:
        return None
    if host_token and room.host_token and host_token == room.host_token:
        return "host"
    if guest_token and room.guest_token and guest_token == room.guest_token:
        return "guest"
    return None


def pv_guest_send_text(room, text):
    text = str(text or "").strip()
    if not text:
        return None
    msg = {"type": "text", "role": "guest", "name": room.guest_name, "text": text[:MAX_TEXT_LEN]}
    return room.add_msg(msg)


def pv_guest_send_file(room, stored, orig, size, mime):
    msg = {"type": "file", "role": "guest", "name": room.guest_name,
           "file": {"id": stored, "name": orig, "size": size, "mime": mime,
                    "url": pv_file_url(room, stored, "guest")}}
    return room.add_msg(msg)


def pv_orig_name(stored):
    return stored.split("__", 1)[1] if "__" in stored else stored


# ----------------------------------------------------------------------------
# 手机「快速导入网站」：上传 zip / html → 解压到 我的网站/<名字>/
# ----------------------------------------------------------------------------
MAX_IMPORT_SIZE = 50 * 1024 * 1024           # 上传文件最大 50MB
MAX_IMPORT_FILES = 500                        # zip 里最多 500 个文件
MAX_IMPORT_UNCOMPRESSED = 120 * 1024 * 1024   # 解压后总大小上限（防压缩炸弹）
MAX_IMPORT_SINGLE = 40 * 1024 * 1024          # 单个文件解压上限


class _ImportError(Exception):
    pass


def _upload_basename(raw):
    s = str(raw or "").replace("\\", "/").split("/")[-1].strip().strip('"').strip("'")
    s = re.sub(r"[\x00-\x1f\x7f]", "", s)
    return s[:120]


def _unique_site_name(root, base):
    name = base
    i = 2
    while os.path.exists(os.path.join(root, name)):
        name = "%s-%d" % (base, i)
        i += 1
    return name


def _zip_rel_parts(name):
    """zip 内路径 -> 安全的路径分段列表；不安全返回 None"""
    nm = str(name or "").replace("\\", "/")
    if not nm or "\x00" in nm or nm.startswith("/") or re.match(r"^[A-Za-z]:", nm):
        return None
    parts = [p for p in nm.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        return None
    return parts


def _extract_zip_bytes(data, out_dir):
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise _ImportError("这个压缩包打不开（可能损坏了，或者不是 zip 格式）")
    with zf:
        infos = zf.infolist()
        if not infos:
            raise _ImportError("压缩包是空的")
        if len(infos) > MAX_IMPORT_FILES:
            raise _ImportError("压缩包里文件太多啦（最多 %d 个）" % MAX_IMPORT_FILES)
        total = 0
        for i in infos:
            total += max(0, int(i.file_size or 0))
            if int(i.file_size or 0) > MAX_IMPORT_SINGLE:
                raise _ImportError("压缩包里有单个文件超过 40MB，太大了")
            if total > MAX_IMPORT_UNCOMPRESSED:
                raise _ImportError("压缩包解压后太大（超过 120MB），换个小的吧")

        files = []
        for i in infos:
            if i.is_dir():
                continue
            parts = _zip_rel_parts(i.filename)
            if parts is None:
                raise _ImportError("压缩包里含有不安全的路径：%s" % str(i.filename)[:80])
            if not parts:
                continue
            if parts[0] == "__MACOSX" or parts[-1] in (".DS_Store", "Thumbs.db"):
                continue
            mode = (i.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise _ImportError("压缩包里含有符号链接/快捷方式，先删掉再传")
            files.append((i, parts))
        if not files:
            raise _ImportError("压缩包里没有网页文件")

        def is_index(p):
            return len(p) == 1 and p[0].lower() == "index.html"
        if not any(is_index(p) for _, p in files):
            firsts = set(p[0] for _, p in files)
            if len(firsts) == 1:
                only = firsts.pop()
                if all(len(p) > 1 for _, p in files):
                    files = [(i, p[1:]) for i, p in files]

        htmls = [p for _, p in files if p[-1].lower().endswith((".html", ".htm"))]
        if not htmls:
            raise _ImportError("压缩包里没有 index.html 或 .html 网页文件")
        has_index = any(is_index(p) for _, p in files)
        entry_html = min(htmls, key=len) if not has_index else None

        out_real = os.path.realpath(out_dir)
        written = 0
        for i, parts in files:
            full = os.path.join(out_dir, *parts)
            real = os.path.realpath(full)
            if not (real == out_real or real.startswith(out_real + os.sep)):
                raise _ImportError("压缩包里含有不安全的路径：%s" % str(i.filename)[:80])
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with zf.open(i) as src, open(full, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_IMPORT_UNCOMPRESSED:
                        raise _ImportError("压缩包解压后太大（超过 120MB），换个小的吧")
                    dst.write(chunk)
        if entry_html is not None:
            src_path = os.path.join(out_dir, *entry_html)
            dst_path = os.path.join(out_dir, "index.html")
            if os.path.exists(dst_path):
                raise _ImportError("压缩包里有多个入口网页，请把想要的那个改名为 index.html")
            shutil.copyfile(src_path, dst_path)


def _write_site_info(dest_dir, base, ext, had_info=False):
    now = time.time()
    info_path = os.path.join(dest_dir, 搜索引擎.INFO_FILE)
    info = {}
    if had_info:
        try:
            with open(info_path, "r", encoding="utf-8") as f:
                got = json.load(f)
            if isinstance(got, dict):
                info = got
        except Exception:
            info = {}
    name = str(info.get("name") or base).strip() or base
    tags = info.get("tags") if isinstance(info.get("tags"), list) else None
    if not tags:
        tags = ["导入", "手机", "网页"]
    desc = str(info.get("desc") or "").strip()
    if not desc:
        desc = "手机导入的网页" if ext != ".zip" else "手机导入的网站（%s）" % base
    out = {
        "name": name[:60],
        "emoji": str(info.get("emoji") or "🌐")[:8],
        "desc": desc[:200],
        "tags": [str(t) for t in tags][:8],
        "author": str(info.get("author") or "我")[:40],
        "version": str(info.get("version") or "1.0")[:20],
        "added": now,
    }
    with open(info_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    try:
        with open(os.path.join(dest_dir, 搜索引擎.IMPORT_FILE), "w", encoding="utf-8") as f:
            json.dump({"added": now, "from": "手机上传"}, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def import_site_upload(filename, data, dest_root=None):
    """把手机上传的 zip / html 落到 我的网站/<名字>/。返回 (ok, dict 或 中文错误文字)"""
    root = dest_root or MY_SITES_DIR
    fn = _upload_basename(filename)
    if not data:
        return False, "文件是空的，重新选一下"
    if len(data) > MAX_IMPORT_SIZE:
        return False, "文件太大啦（最大 50MB）"
    ext = os.path.splitext(fn)[1].lower()
    if ext not in (".zip", ".html", ".htm"):
        return False, "只支持 .zip 压缩包或 .html 网页文件"
    stem = os.path.splitext(fn)[0]
    if not stem:
        stem = "导入网站"
    base = 搜索引擎._safe_dirname(stem) or "导入网站"
    if not os.path.isdir(root):
        os.makedirs(root, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=".import-", dir=root)
    try:
        if ext == ".zip":
            _extract_zip_bytes(data, tmp)
        else:
            with open(os.path.join(tmp, "index.html"), "wb") as f:
                f.write(data)
        had_info = os.path.isfile(os.path.join(tmp, 搜索引擎.INFO_FILE))
        try:
            with open(os.path.join(tmp, 搜索引擎.INFO_FILE), "r", encoding="utf-8") as f:
                got_info = json.load(f)
            if not isinstance(got_info, dict):
                got_info = {}
        except Exception:
            got_info = {}
        # 显示名字优先用上传文件名（和文件夹同名）
        got_info["name"] = base if not str(got_info.get("name") or "").strip() else str(got_info["name"]).strip()
        # 若 zip 里的信息没有名字，也落成 base
        if not str(got_info.get("name") or "").strip():
            got_info["name"] = base
        with open(os.path.join(tmp, 搜索引擎.INFO_FILE), "w", encoding="utf-8") as f:
            json.dump(got_info, f, ensure_ascii=False, indent=2)
        _write_site_info(tmp, base, ext, had_info=True)
        if not os.path.isfile(os.path.join(tmp, "index.html")):
            raise _ImportError("压缩包里没有 index.html，也没有能当首页的 .html 文件")
        name = _unique_site_name(root, base)
        dest = os.path.join(root, name)
        os.rename(tmp, dest)
        tmp = ""
        count = 0
        for _, _, fs in os.walk(dest):
            count += len(fs)
        return True, {
            "name": name,
            "id": "mine:" + name,
            "url": "/_site/" + urllib.parse.quote(name) + "/",
            "files": count,
            "kind": "zip" if ext == ".zip" else "html",
        }
    except _ImportError as e:
        return False, str(e)
    except Exception as e:
        return False, "导入失败：%s" % e
    finally:
        if tmp and os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)


def parse_multipart_file(content_type, body):
    """从 multipart/form-data 里取第一个带 filename 的文件 -> (filename, data)"""
    m = re.search(r'boundary=(?:"([^"]+)"|([^;]+))', str(content_type or ""), re.I)
    if not m:
        return None, None
    boundary = (m.group(1) or m.group(2) or "").strip()
    if not boundary:
        return None, None
    delim = b"--" + boundary.encode("latin-1", "replace")
    for part in body.split(delim)[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        head, sep, data = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        if data.endswith(b"\r\n"):
            data = data[:-2]
        head_text = head.decode("utf-8", "replace")
        fm = re.search(r'filename="([^"]*)"', head_text)
        if fm:
            return _upload_basename(fm.group(1)), data
        fm2 = re.search(r"filename\*=UTF-8''([^;\s]+)", head_text, re.I)
        if fm2:
            return _upload_basename(urllib.parse.unquote(fm2.group(1))), data
    return None, None


def _open_url_for_entry(e):
    kind = str(e.get("kind") or "")
    eid = str(e.get("id") or "")
    if kind == "mine" and eid.startswith("mine:"):
        return "/_site/" + urllib.parse.quote(eid[len("mine:"):]) + "/"
    if kind == "library" and eid.startswith("library:"):
        return "/_lib/" + urllib.parse.quote(eid[len("library:"):]) + "/"
    return ""


# ----------------------------------------------------------------------------
# HTTP 处理
# ----------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PortableTerminal/2.0"

    def log_message(self, fmt, *args):
        pass

    # ---------- 基础工具 ----------
    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if body and self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _qs(self):
        return urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)

    def _body(self, limit=2 * 1024 * 1024):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            return b""
        n = min(n, limit)
        chunks = []
        got = 0
        while got < n:
            part = self.rfile.read(min(65536, n - got))
            if not part:
                break
            chunks.append(part)
            got += len(part)
        return b"".join(chunks)

    def _json_body(self, limit=2 * 1024 * 1024):
        try:
            return json.loads(self._body(limit).decode("utf-8") or "{}")
        except Exception:
            return {}

    def _send_file(self, full, orig):
        size = os.path.getsize(full)
        ctype = MIMES.get(os.path.splitext(orig)[1].lower()) or mimetypes.guess_type(orig)[0] or "application/octet-stream"
        inline = ctype.startswith(("image/", "video/", "audio/")) or ctype == "application/pdf"
        disp = "inline" if inline else "attachment"

        start, end = 0, size - 1
        code = 200
        m = re.match(r"bytes=(\d*)-(\d*)$", (self.headers.get("Range") or "").strip())
        if m and size > 0:
            if m.group(1):
                start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
            elif m.group(2):
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                return self._send(416, "范围无效", headers={"Content-Range": "bytes */%d" % size})
            code = 206

        length = end - start + 1
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Disposition",
                             "%s; filename*=UTF-8''%s" % (disp, urllib.parse.quote(orig)))
            if code == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.end_headers()
            if self.command == "HEAD":
                return
            with open(full, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    part = f.read(min(262144, left))
                    if not part:
                        break
                    self.wfile.write(part)
                    left -= len(part)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def _proxy(self, method):
        """当前站点有后端时，把非内置接口的请求转发给后端"""
        port = SITE_STATE.get("backend_port")
        if not port:
            return False
        headers = {}
        for k, v in self.headers.items():
            if k.lower() in ("host", "connection", "proxy-connection", "keep-alive",
                             "transfer-encoding", "upgrade", "content-length"):
                continue
            headers[k] = v
        headers["Host"] = "127.0.0.1:%d" % port
        headers["X-Forwarded-For"] = self.client_address[0]
        headers["X-Forwarded-Proto"] = "https"
        headers["X-Forwarded-Host"] = self.headers.get("Host", "")
        body = None
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            body = self._body(limit=MAX_UPLOAD + 1024)
            if body:
                headers["Content-Length"] = str(len(body))
        conn = None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=90)
            conn.request(method, self.path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            self.send_response(resp.status)
            for k, v in resp.getheaders():
                if k.lower() in ("transfer-encoding", "connection", "content-length", "keep-alive"):
                    continue
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if method != "HEAD" and data:
                self.wfile.write(data)
        except Exception as e:
            self._send(502, "后端服务没有响应：%s" % e, "text/plain; charset=utf-8")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        return True

    def _token(self):
        t = self.headers.get("X-Token")
        if not t:
            t = (self._qs().get("t") or [""])[0]
        return t or ""

    def _authed(self):
        t = self._token()
        if not t:
            return False
        with TOKENS_LOCK:
            info = TOKENS.get(t)
            if info and info["exp"] > time.time():
                return True
            TOKENS.pop(t, None)
        return False

    # ---------- 请求入口 ----------
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/_pv" or path == "/_pv/":
            return self.pv_page()
        if path.startswith("/_pv/"):
            return self.handle_pv("GET", path[len("/_pv/"):])
        if path.startswith("/_chat/files/"):
            return self.api_download(path[len("/_chat/files/"):])
        if path.startswith("/_chat/api/"):
            name = path[len("/_chat/api/"):].strip("/")
            if name in ("messages", "history"):
                return self.api_messages()
            if name == "me":
                return self.api_me()
            return self._json(404, {"ok": False, "error": "接口不存在"})
        if path in ("/_search", "/_search/"):
            return self.search_api()
        if path in ("/_search-app", "/_search-app/"):
            return self.search_app_page()
        if path == "/_search-app/api/info":
            return self.search_app_info()
        if path == "/_search-app/api/search":
            return self.search_app_search()
        if path.startswith("/_site/"):
            return self.serve_named_site(MY_SITES_DIR, path[len("/_site/"):])
        if path.startswith("/_lib/"):
            return self.serve_named_site(搜索引擎.LIB_DIR, path[len("/_lib/"):])
        if self._proxy("GET"):
            return
        return self.serve_static(path)

    def do_HEAD(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/_search", "/_search/"):
            return self.search_api()
        if path in ("/_search-app", "/_search-app/"):
            return self.search_app_page()
        if path.startswith("/_site/"):
            return self.serve_named_site(MY_SITES_DIR, path[len("/_site/"):])
        if path.startswith("/_lib/"):
            return self.serve_named_site(搜索引擎.LIB_DIR, path[len("/_lib/"):])
        if not path.startswith("/_pv/") and not path.startswith("/_chat/") and self._proxy("HEAD"):
            return
        return self.serve_static(path)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/_pv/"):
            return self.handle_pv("POST", path[len("/_pv/"):])
        if path == "/_chat/api/login":
            return self.api_login()
        if path == "/_chat/api/send":
            return self.api_send()
        if path == "/_chat/api/upload":
            return self.api_upload()
        if path == "/_search-app/api/import":
            return self.search_app_import()
        if path == "/_chat/api/logout":
            t = self._token()
            with TOKENS_LOCK:
                TOKENS.pop(t, None)
            return self._json(200, {"ok": True})
        if self._proxy("POST"):
            return
        return self._json(404, {"ok": False, "error": "接口不存在"})

    def do_PUT(self):
        if not self._proxy("PUT"):
            self._json(404, {"ok": False})

    def do_PATCH(self):
        if not self._proxy("PATCH"):
            self._json(404, {"ok": False})

    def do_DELETE(self):
        if not self._proxy("DELETE"):
            self._json(404, {"ok": False})

    # ---------- 多节点联网搜索接口 ----------
    def search_api(self):
        """GET /_search            节点信息（探活）
           GET /_search?q=关键词    搜索本机索引（内置应用 / 我的网站 / 自带成品库）
           只读，只返回软件条目信息，不暴露本机目录路径。
        """
        qs = self._qs()
        q = (qs.get("q") or [""])[0]
        q = re.sub(r"[\x00-\x1f\x7f]", " ", q)[:100].strip()
        try:
            code = 节点.ensure_code()
        except Exception:
            code = ""
        info = {
            "ok": True,
            "service": 节点.SERVICE,
            "version": 节点.VERSION,
            "code": code,
            "name": str(CONFIG.get("nickname") or "主人"),
            "time": time.time(),
        }
        if not q:
            try:
                info["count"] = len(搜索引擎.scan())
            except Exception:
                info["count"] = 0
            return self._json(200, info)
        try:
            entries = 搜索引擎.scan()
            scored = 搜索引擎.search_scored(entries, q)[:30]
        except Exception as e:
            return self._json(500, {"ok": False, "service": 节点.SERVICE, "error": "搜索失败：%s" % e})
        out = []
        for score, e in scored:
            out.append({
                "id": str(e.get("id") or ""),
                "name": str(e.get("name") or ""),
                "emoji": str(e.get("emoji") or "📦"),
                "desc": str(e.get("desc") or ""),
                "tags": [str(t) for t in (e.get("tags") or [])],
                "kind": str(e.get("kind") or ""),
                "source": str(e.get("source") or ""),
                "version": str(e.get("version") or "1.0"),
                "author": str(e.get("author") or ""),
                "added": float(e.get("added") or 0),
                "has_backend": bool(e.get("has_backend")),
                "score": float(score),
            })
        info.update({"query": q, "total": len(entries), "count": len(out), "results": out})
        return self._json(200, info)

    # ---------- 手机版网页搜索 ----------
    def search_app_page(self):
        """GET /_search-app  手机友好的搜索页（单文件 HTML/CSS/JS，无外部依赖）"""
        try:
            with open(SEARCH_APP_PAGE, "r", encoding="utf-8") as f:
                html = f.read()
        except Exception as e:
            return self._send(500, "搜索页文件读不到：%s" % e, "text/plain; charset=utf-8")
        return self._send(200, html, "text/html; charset=utf-8")

    def _web_public_origin(self):
        """根据请求 Host 猜当前访问用的网址；返回 (origin, 是否本机)"""
        host = str(self.headers.get("Host") or "").strip()
        if not host:
            return "", True
        low = host.lower().split(":")[0]
        is_local = low in ("127.0.0.1", "localhost", "::1", "[::1]") or low.startswith(("192.168.", "10."))
        fwd = str(self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        if fwd in ("http", "https"):
            scheme = fwd
        else:
            scheme = "http" if is_local else "https"
        return "%s://%s" % (scheme, host), is_local

    def search_app_info(self):
        """GET /_search-app/api/info  节点编码 / 分享链接 / 中继状态（只读）"""
        try:
            code = 节点.ensure_code()
        except Exception:
            code = ""
        origin, is_local = self._web_public_origin()
        saved_public = 节点.normalize_url(CONFIG.get("public_url") or "")
        pub = origin if (origin and not is_local) else saved_public
        share = ("%s@%s" % (code, pub)) if (code and pub) else ""
        out = {
            "ok": True,
            "code": code,
            "name": str(CONFIG.get("nickname") or "主人"),
            "share": share,
            "share_url": pub,
            "local": bool(is_local),
            "relay_url": 节点.relay_url(),
            "relay_state": 节点.relay_status(),
            "nodes": len(节点.list_nodes()),
            "max_import_mb": MAX_IMPORT_SIZE // (1024 * 1024),
        }
        try:
            out["local_count"] = len(搜索引擎.scan())
        except Exception:
            out["local_count"] = 0
        return self._json(200, out)

    def search_app_search(self):
        """GET /_search-app/api/search?q=关键词  本机 + 已配置节点 + 中继汇总搜索"""
        qs = self._qs()
        q = (qs.get("q") or [""])[0]
        q = re.sub(r"[\x00-\x1f\x7f]", " ", q)[:100].strip()
        if not q:
            return self._json(200, {"ok": True, "query": "", "results": [], "count": 0,
                                    "local_count": 0, "statuses": []})
        try:
            entries = 搜索引擎.scan()
            local_scored = 搜索引擎.search_scored(entries, q)
        except Exception as e:
            return self._json(500, {"ok": False, "error": "搜索失败：%s" % e})

        # 配了中继就先拉一次全网节点清单（节点.py 内部有 20 秒节流，失败不影响本机搜索）
        try:
            节点.sync_relay()
        except Exception:
            pass
        try:
            mine = 节点.ensure_code()
        except Exception:
            mine = ""
        nodes = [n for n in 节点.list_nodes() if n.get("code") != mine]
        remote, statuses = [], []
        if nodes:
            try:
                remote, statuses = 节点.query_nodes(nodes, q, timeout=节点.DEFAULT_TIMEOUT)
            except Exception:
                remote, statuses = [], []
            if 节点.relay_url() and statuses and not any(s.get("ok") for s in statuses):
                try:
                    relayed, rst = 节点.relay_search(q, timeout=节点.DEFAULT_TIMEOUT + 2.0)
                except Exception:
                    relayed, rst = [], []
                if relayed:
                    remote, statuses = relayed, rst

        merged = []
        for score, e in local_scored:
            c = dict(e)
            c["_score"] = float(score)
            c["_local"] = True
            merged.append(c)
        merged.extend(remote)
        merged.sort(key=lambda x: (-float(x.get("_score") or 0), -float(x.get("added") or 0), str(x.get("name") or "")))

        out = []
        for e in merged[:50]:
            is_local = bool(e.get("_local"))
            nd = e.get("_node") if isinstance(e.get("_node"), dict) else {}
            out.append({
                "id": str(e.get("id") or ""),
                "name": str(e.get("name") or ""),
                "emoji": str(e.get("emoji") or "📦"),
                "desc": str(e.get("desc") or ""),
                "tags": [str(t) for t in (e.get("tags") or [])][:12],
                "kind": str(e.get("kind") or ""),
                "source": str(e.get("source") or ""),
                "version": str(e.get("version") or "1.0"),
                "author": str(e.get("author") or ""),
                "added": float(e.get("added") or 0),
                "local": is_local,
                "node": {"code": str(nd.get("code") or ""), "name": str(nd.get("name") or "")},
                "open": _open_url_for_entry(e) if is_local else "",
            })
        sts = []
        for st in statuses:
            if isinstance(st, dict):
                sts.append({"ok": bool(st.get("ok")), "code": str(st.get("code") or ""),
                            "name": str(st.get("name") or ""), "count": int(st.get("count") or 0),
                            "error": str(st.get("error") or "")})
        return self._json(200, {
            "ok": True, "query": q, "results": out, "count": len(out),
            "local_count": len(local_scored), "statuses": sts,
            "relay": bool(节点.relay_url()),
        })

    def search_app_import(self):
        """POST /_search-app/api/import  手机上传 zip / html 导入到 我的网站/"""
        ctype = str(self.headers.get("Content-Type") or "")
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        hard_limit = MAX_IMPORT_SIZE + 2 * 1024 * 1024
        if n > hard_limit:
            self.close_connection = True
            return self._json(413, {"ok": False, "error": "文件太大啦，最大 50MB"})
        if n <= 0:
            return self._json(400, {"ok": False, "error": "没有收到文件，重新选一下"})
        data = self._body(hard_limit)
        filename = ""
        if "multipart/form-data" in ctype.lower():
            filename, filedata = parse_multipart_file(ctype, data)
            if filedata is None:
                return self._json(400, {"ok": False, "error": "上传内容里没有找到文件"})
            data = filedata
        else:
            qs = self._qs()
            filename = (qs.get("filename") or [""])[0] or str(self.headers.get("X-Filename") or "")
            filename = urllib.parse.unquote(filename)
        ok, res = import_site_upload(filename, data)
        if not ok:
            return self._json(400, {"ok": False, "error": res})
        out = {"ok": True}
        out.update(res)
        return self._json(200, out)

    def serve_named_site(self, base_root, rest):
        """GET /_site/<名字>/... 和 /_lib/<名字>/...：只读预览 我的网站 / 成品库 里的某个站点"""
        rel = urllib.parse.unquote(rest)
        parts = rel.split("/", 1)
        name = parts[0].strip()
        if not name or name in (".", "..") or "/" in name or chr(92) in name:
            return self._send(404, "找不到这个网站", "text/plain; charset=utf-8")
        root_dir = os.path.join(base_root, name)
        if not os.path.isdir(root_dir):
            return self._send(404, "找不到这个网站：%s" % name, "text/plain; charset=utf-8")
        sub = "/" + (parts[1] if len(parts) > 1 else "")
        return self.serve_static(sub, root_dir)

    # ---------- 多人聊天接口（原功能） ----------
    def api_login(self):
        data = self._json_body()
        pw = str(data.get("password", "")).strip()

        ip = self.client_address[0]
        now = time.time()
        with TRIES_LOCK:
            arr = [t for t in LOGIN_TRIES.get(ip, []) if now - t < 60]
            LOGIN_TRIES[ip] = arr
            if len(arr) >= 20:
                return self._json(429, {"ok": False, "error": "尝试太频繁，等一分钟再来"})
            arr.append(now)

        if pw != chat_password():
            time.sleep(0.35)
            return self._json(403, {"ok": False, "error": "密码不对"})

        token = uuid.uuid4().hex
        with TOKENS_LOCK:
            TOKENS[token] = {"exp": now + TOKEN_TTL, "last": now, "name": ""}
        return self._json(200, {"ok": True, "token": token})

    def api_me(self):
        if not self._authed():
            return self._json(401, {"ok": False, "error": "未登录"})
        return self._json(200, {"ok": True, "online": online_count()})

    def api_messages(self):
        if not self._authed():
            return self._json(401, {"ok": False, "error": "请先登录"})
        qs = self._qs()
        try:
            since = int((qs.get("since") or ["0"])[0])
        except ValueError:
            since = 0
        try:
            wait = float((qs.get("wait") or ["20"])[0])
        except ValueError:
            wait = 20.0
        wait = max(0.0, min(wait, 25.0))
        msgs = STORE.wait_since(since, wait)
        touch_token(self._token())
        self._json(200, {"ok": True, "msgs": msgs, "online": online_count()})

    def api_send(self):
        if not self._authed():
            return self._json(401, {"ok": False, "error": "请先登录"})
        data = self._json_body()
        name = clean_name(data.get("name"))
        touch_token(self._token(), name)

        typ = data.get("type")
        if typ == "file":
            f = data.get("file") or {}
            fid = os.path.basename(str(f.get("id") or ""))
            if not fid or not os.path.isfile(os.path.join(FILE_DIR, fid)):
                return self._json(400, {"ok": False, "error": "文件不存在，请重新上传"})
            msg = {
                "type": "file",
                "name": name,
                "file": {
                    "id": fid,
                    "name": str(f.get("name") or "文件")[:120],
                    "size": int(f.get("size") or 0),
                    "mime": str(f.get("mime") or "application/octet-stream"),
                    "url": "/_chat/files/%s?t=%s" % (urllib.parse.quote(fid), self._token()),
                },
            }
        else:
            text = str(data.get("text") or "").strip()
            if not text:
                return self._json(400, {"ok": False, "error": "内容为空"})
            msg = {"type": "text", "name": name, "text": text[:MAX_TEXT_LEN]}

        return self._json(200, {"ok": True, "msg": STORE.add(msg)})

    def api_upload(self):
        if not self._authed():
            return self._json(401, {"ok": False, "error": "请先登录"})
        qs = self._qs()
        raw_name = (qs.get("name") or ["file"])[0]
        raw_name = os.path.basename(raw_name.replace("\\", "/")).strip() or "file"
        raw_name = raw_name[:120]
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = 0
        if size <= 0:
            return self._json(400, {"ok": False, "error": "空文件"})
        if size > MAX_UPLOAD:
            return self._json(413, {"ok": False, "error": "文件太大（上限 300MB）"})

        fid = uuid.uuid4().hex[:16]
        safe = safe_filename(raw_name)
        dest = os.path.join(FILE_DIR, "%s__%s" % (fid, safe))
        got = 0
        try:
            with open(dest, "wb") as f:
                while got < size:
                    part = self.rfile.read(min(262144, size - got))
                    if not part:
                        break
                    f.write(part)
                    got += len(part)
        except (BrokenPipeError, ConnectionResetError):
            safe_remove(dest)
            return
        except Exception as e:
            safe_remove(dest)
            return self._json(500, {"ok": False, "error": "保存失败：%s" % e})
        if got != size:
            safe_remove(dest)
            return self._json(400, {"ok": False, "error": "上传中断，请重试"})

        mime = mimetypes.guess_type(raw_name)[0] or "application/octet-stream"
        self._json(200, {
            "ok": True,
            "file": {
                "id": os.path.basename(dest), "name": raw_name, "size": got, "mime": mime,
                "url": "/_chat/files/%s?t=%s" % (urllib.parse.quote(os.path.basename(dest)), self._token()),
            },
        })

    def api_download(self, rest):
        if not self._authed():
            return self._send(401, "请先登录后再下载文件", "text/plain; charset=utf-8")
        fid = os.path.basename(urllib.parse.unquote(rest))
        root = os.path.realpath(FILE_DIR)
        full = os.path.realpath(os.path.join(root, fid))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            return self._send(404, "文件不存在或已被删除", "text/plain; charset=utf-8")
        orig = pv_orig_name(fid)
        self._send_file(full, orig)

    # ---------- 私密双向聊天 ----------
    def pv_page(self):
        p = os.path.join(PV_SITE, "index.html")
        if not os.path.isfile(p):
            return self._send(404, "私密聊天页面缺失", "text/plain; charset=utf-8")
        try:
            with open(p, "rb") as f:
                data = f.read()
        except Exception as e:
            return self._send(500, str(e))
        self._send(200, data, "text/html; charset=utf-8")

    def _pv_tokens(self, qs=None, data=None):
        qs = qs or {}
        data = data or {}

        def pick(key):
            v = data.get(key)
            if not v:
                arr = qs.get(key)
                v = arr[0] if isinstance(arr, list) and arr else (arr or "")
            return str(v or "")

        gt = self.headers.get("X-Pv-Guest") or pick("t")
        ht = self.headers.get("X-Pv-Host") or pick("h")
        return gt, ht

    def _pv_auth(self, room, qs=None, data=None):
        gt, ht = self._pv_tokens(qs, data)
        return pv_room_role(room, gt, ht)

    def handle_pv(self, method, rest):
        name = rest.strip("/")

        if method == "GET" and name.startswith("files/"):
            return self.pv_download(rest[len("files/"):])

        if method == "GET" and name == "api/state":
            qs = self._qs()
            room = 私密.get_room((qs.get("r") or [""])[0])
            if not room:
                return self._json(404, {"ok": False, "status": "gone", "error": "房间不存在或已过期"})
            role = self._pv_auth(room, qs=qs)
            if role:
                room.touch(role)
            return self._json(200, room.snapshot(role))

        if method == "GET" and name == "api/messages":
            qs = self._qs()
            room = 私密.get_room((qs.get("r") or [""])[0])
            if not room:
                return self._json(404, {"ok": False, "status": "gone", "error": "房间不存在或已过期"})
            role = self._pv_auth(room, qs=qs)
            if not role:
                return self._json(401, {"ok": False, "error": "未通过校验"})
            room.touch(role)
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            try:
                wait = float((qs.get("wait") or ["20"])[0])
            except ValueError:
                wait = 20.0
            wait = max(0.0, min(wait, 25.0))
            msgs, status = room.wait_msgs(since, wait)
            room.touch(role)
            return self._json(200, {
                "ok": True, "msgs": msgs, "status": status,
                "other_online": room.other_online(role),
                "server_now": time.time(), "code_left": 时钟.code_left(),
            })

        if method == "POST" and name == "api/join":
            data = self._json_body()
            room = 私密.get_room(str(data.get("r") or ""))
            if not room:
                return self._json(404, {"ok": False, "error": "房间不存在或已过期"})
            ok, res = room.join(data.get("code"), data.get("tz"), data.get("name"))
            if not ok:
                return self._json(403, {"ok": False, "error": res})
            return self._json(200, {"ok": True, "token": res, "state": room.snapshot("guest")})

        if method == "POST" and name == "api/host_confirm":
            data = self._json_body()
            room = 私密.get_room(str(data.get("r") or ""))
            if not room:
                return self._json(404, {"ok": False, "error": "房间不存在"})
            role = self._pv_auth(room, data=data)
            if role != "host":
                return self._json(401, {"ok": False, "error": "只有主人可以确认"})
            ok, res = room.host_confirm(data.get("code"))
            if not ok:
                return self._json(403, {"ok": False, "error": res})
            return self._json(200, {"ok": True, "state": room.snapshot("host")})

        if method == "POST" and name == "api/send":
            data = self._json_body()
            room = 私密.get_room(str(data.get("r") or ""))
            if not room:
                return self._json(404, {"ok": False, "error": "房间不存在"})
            role = self._pv_auth(room, data=data)
            if not role:
                return self._json(401, {"ok": False, "error": "未通过校验"})
            room.touch(role)
            if room.status != "active":
                return self._json(403, {"ok": False, "error": "双方还没完成校验"})
            if data.get("type") == "file":
                f = data.get("file") or {}
                stored = os.path.basename(str(f.get("id") or ""))
                root = os.path.realpath(PV_FILE_DIR)
                full = os.path.realpath(os.path.join(root, stored))
                if not stored or not full.startswith(root + os.sep) or not os.path.isfile(full):
                    return self._json(400, {"ok": False, "error": "文件不存在，请重新上传"})
                size = os.path.getsize(full)
                mime = str(f.get("mime") or guess_mime(stored))
                nm = str(f.get("name") or pv_orig_name(stored))[:120]
                if role == "guest":
                    msg = pv_guest_send_file(room, stored, nm, size, mime)
                else:
                    msg = room.add_msg({"type": "file", "role": "host", "name": room.host_name,
                                        "file": {"id": stored, "name": nm, "size": size, "mime": mime,
                                                 "url": pv_file_url(room, stored, "host")}})
                return self._json(200, {"ok": True, "msg": msg})
            text = str(data.get("text") or "").strip()
            if not text:
                return self._json(400, {"ok": False, "error": "内容为空"})
            if role == "guest":
                msg = pv_guest_send_text(room, text)
            else:
                msg = pv_host_send_text(room, text)
            return self._json(200, {"ok": True, "msg": msg})

        if method == "POST" and name == "api/upload":
            qs = self._qs()
            room = 私密.get_room((qs.get("r") or [""])[0])
            if not room:
                return self._json(404, {"ok": False, "error": "房间不存在"})
            role = self._pv_auth(room, qs=qs)
            if role != "guest":
                return self._json(401, {"ok": False, "error": "未通过校验"})
            room.touch("guest")
            raw_name = (qs.get("name") or ["file"])[0]
            try:
                size = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                size = 0
            if size <= 0:
                return self._json(400, {"ok": False, "error": "空文件"})
            if size > MAX_UPLOAD:
                return self._json(413, {"ok": False, "error": "文件太大（上限 300MB）"})
            stored, ok, err = pv_save_upload(self.rfile.read, size, raw_name)
            if not ok:
                return self._json(500, {"ok": False, "error": err})
            safe = pv_orig_name(stored)
            return self._json(200, {"ok": True, "file": {
                "id": stored, "name": safe, "size": size, "mime": guess_mime(safe)}})

        if method == "POST" and name == "api/close":
            data = self._json_body()
            room = 私密.get_room(str(data.get("r") or ""))
            if not room:
                return self._json(404, {"ok": False, "error": "房间不存在"})
            if self._pv_auth(room, data=data) == "host":
                room.close()
            return self._json(200, {"ok": True})

        return self._json(404, {"ok": False, "error": "接口不存在"})

    def pv_download(self, rest):
        qs = self._qs()
        room = 私密.get_room((qs.get("r") or [""])[0])
        if not room:
            return self._send(404, "房间不存在或已过期", "text/plain; charset=utf-8")
        role = self._pv_auth(room, qs=qs)
        if not role:
            return self._send(401, "未通过校验，不能下载", "text/plain; charset=utf-8")
        room.touch(role)
        stored = os.path.basename(urllib.parse.unquote(rest))
        root = os.path.realpath(PV_FILE_DIR)
        full = os.path.realpath(os.path.join(root, stored))
        if not full.startswith(root + os.sep) or not os.path.isfile(full):
            return self._send(404, "文件不存在或已被删除", "text/plain; charset=utf-8")
        self._send_file(full, pv_orig_name(stored))

    # ---------- 静态文件 ----------
    def serve_static(self, path, root_dir=None):
        root_dir = root_dir or current_site()
        rel = urllib.parse.unquote(path).lstrip("/")
        if not rel:
            rel = "index.html"
        root = os.path.realpath(root_dir)
        full = os.path.realpath(os.path.join(root, rel))
        if not (full == root or full.startswith(root + os.sep)):
            return self._send(403, "禁止访问", "text/plain; charset=utf-8")

        if os.path.isdir(full):
            idx = os.path.join(full, "index.html")
            if os.path.isfile(idx):
                full = idx
            else:
                rows = []
                for n in sorted(os.listdir(full)):
                    if n.startswith("."):
                        continue
                    rows.append('<li><a href="%s">%s</a></li>' % (urllib.parse.quote(n), escape_html(n)))
                html = ("<!doctype html><meta charset='utf-8'><title>目录</title>"
                        "<body style='font-family:-apple-system;padding:32px;background:#0d1017;color:#e8ecf4'>"
                        "<h2>%s</h2><ul>%s</ul></body>" % (escape_html(rel), "".join(rows)))
                return self._send(200, html, "text/html; charset=utf-8")

        if not os.path.isfile(full):
            return self._send(404,
                              "<!doctype html><meta charset='utf-8'><body style='font-family:-apple-system;"
                              "padding:40px;background:#0d1017;color:#e8ecf4'><h2>404</h2>"
                              "<p>找不到：%s</p><p><a style='color:#4f8cff' href='/'>返回首页</a></p>"
                              % escape_html(rel),
                              "text/html; charset=utf-8")

        try:
            if os.path.getsize(full) > 80 * 1024 * 1024:
                return self._send(413, "文件过大", "text/plain; charset=utf-8")
            with open(full, "rb") as f:
                data = f.read()
        except Exception as e:
            return self._send(500, "读取失败：%s" % e, "text/plain; charset=utf-8")
        return self._send(200, data, guess_mime(full))


# ----------------------------------------------------------------------------
# 本地服务器
# ----------------------------------------------------------------------------
def pick_port(start=8765):
    for p in range(start, start + 300):
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    return 8765


class LocalServer(object):
    def __init__(self):
        self.httpd = None
        self.port = None
        self.thread = None

    def start(self, port_start=8765):
        if self.httpd:
            return self.port
        port = pick_port(port_start)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self.port

    def local_url(self):
        return "http://127.0.0.1:%d" % self.port


# ----------------------------------------------------------------------------
# 免费公网隧道
# ----------------------------------------------------------------------------
CF_URL = re.compile(r"https://[A-Za-z0-9-]+\.trycloudflare\.com")
LHR_URL = re.compile(r"https://[A-Za-z0-9-]+\.(?:app\.)?(?:lhr\.life|localhost\.run)")


def find_cloudflared():
    p = shutil.which("cloudflared")
    if p:
        return p
    for c in ("/opt/homebrew/bin/cloudflared", "/usr/local/bin/cloudflared",
              "/usr/bin/cloudflared", os.path.expanduser("~/bin/cloudflared")):
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def start_cloudflared(port, say, timeout=25):
    exe = find_cloudflared()
    if not exe:
        return None
    say("正在向 Cloudflare 申请免费公网地址…")
    try:
        proc = subprocess.Popen(
            [exe, "tunnel", "--url", "http://127.0.0.1:%d" % port,
             "--no-autoupdate", "--protocol", "http2"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    except Exception:
        return None

    got = {}

    def reader():
        try:
            for ln in proc.stdout:
                m = CF_URL.search(ln)
                if m and "url" not in got:
                    got["url"] = m.group(0)
        except Exception:
            pass

    threading.Thread(target=reader, daemon=True).start()
    t0 = time.time()
    while time.time() - t0 < timeout:
        if "url" in got:
            return {"url": got["url"], "proc": proc, "kind": "cloudflare"}
        if proc.poll() is not None:
            break
        time.sleep(0.3)
    try:
        proc.kill()
    except Exception:
        pass
    say("Cloudflare 通道被限流，自动切换备用通道…")
    return None


def start_localhost_run(port, say, timeout=45):
    say("正在通过 localhost.run 申请免费公网地址…")
    cmd = ["ssh",
           "-o", "StrictHostKeyChecking=no",
           "-o", "UserKnownHostsFile=/dev/null",
           "-o", "ConnectTimeout=15",
           "-o", "ServerAliveInterval=20",
           "-o", "ServerAliveCountMax=3",
           "-o", "ExitOnForwardFailure=yes",
           "-o", "LogLevel=ERROR",
           "-R", "80:127.0.0.1:%d" % port,
           "nokey@localhost.run"]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, bufsize=1)
    except Exception:
        return None

    got = {}

    def reader():
        try:
            for ln in proc.stdout:
                m = LHR_URL.search(ln)
                if m and "url" not in got:
                    got["url"] = m.group(0)
        except Exception:
            pass

    threading.Thread(target=reader, daemon=True).start()
    t0 = time.time()
    while time.time() - t0 < timeout:
        if "url" in got:
            return {"url": got["url"], "proc": proc, "kind": "localhost.run"}
        if proc.poll() is not None:
            break
        time.sleep(0.3)
    try:
        proc.kill()
    except Exception:
        pass
    return None


class Tunnel(object):
    """公网隧道管家：按需启动、复用、退出时清理"""

    def __init__(self, say=None):
        self.proc = None
        self.url = None
        self.kind = None
        self.port = None
        self.say = say or (lambda s: None)
        self.lock = threading.Lock()

    def alive(self):
        return bool(self.proc is not None and self.proc.poll() is None and self.url)

    def is_local_only(self):
        return os.environ.get("LOCAL_ONLY") == "1"

    def ensure(self, port):
        with self.lock:
            if self.is_local_only():
                self.url = "http://127.0.0.1:%d" % port
                self.kind = "local"
                self.port = port
                return self.url
            if self.alive() and self.port == port:
                return self.url
            self.stop()
            self.url = None
            self.kind = None
            self.port = port
            t = start_cloudflared(port, self.say) or start_localhost_run(port, self.say)
            if t:
                self.proc, self.url, self.kind = t["proc"], t["url"], t["kind"]
                return self.url
            return None

    def stop(self):
        if self.proc is not None:
            try:
                if self.proc.poll() is None:
                    self.proc.kill()
            except Exception:
                pass
        self.proc = None
        self.url = None
        self.kind = None


# ----------------------------------------------------------------------------
# 兼容旧用法：python3 服务器.py <站点目录>  （独立运行）
# ----------------------------------------------------------------------------
def main():
    site = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else CHAT_SITE
    try:
        节点.ensure_code()
    except Exception:
        pass
    srv = LocalServer()
    port = srv.start()
    ok, note = set_site(site, say=lambda s: print("  · " + s))
    print(color("  ✅ 本地服务器已启动  " + srv.local_url(), "g"))
    print(color("  📁 正在发布目录：%s  %s" % (os.path.basename(site), note), "d"))
    tun = Tunnel(say=lambda s: print(color("  · " + s, "d")))
    url = tun.ensure(port)
    if not url:
        print(color("  ❌ 免费通道都没连上", "r"))
        return 1
    copy_clip(url)
    print()
    print("      " + color(url, "c"))
    print(color("  已复制到剪贴板，按 Ctrl+C 停止", "d"))
    try:
        while True:
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    tun.stop()
    stop_backend()
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)