# -*- coding: utf-8 -*-
"""
终端系统的搜索引擎：
  · 搜索系统里的软件（内置应用 / 我的网站 / 成品库）
  · 收录时间按时区显示（和时钟系统共用时区）
  · 导入前后端文件夹（自动识别静态站 / Node / Python 后端）
"""

import os
import sys
import re
import json
import time
import shutil
import shlex

import 时钟

BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(BASE, "应用")
MY_DIR = os.path.join(BASE, "我的网站")
LIB_DIR = os.path.join(BASE, "资源库", "成品")
INFO_FILE = "应用信息.json"
IMPORT_FILE = ".导入信息.json"

IGNORE_COPY = shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".DS_Store", ".venv", "venv")


# ----------------------------------------------------------------------------
# 扫描系统里的软件
# ----------------------------------------------------------------------------
def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except Exception:
        return time.time()


def _builtin_apps():
    return [
        {
            "id": "builtin:private", "name": "私密双向聊天", "emoji": "🔐",
            "desc": "一对一私密对话：两方各自选时区、看正常时间，用时间生成 6 位校验码相互验证，支持文字和文件互传",
            "tags": ["聊天", "私密", "一对一", "校验码", "时区", "时钟", "文件传输", "内置"],
            "dir": os.path.join(APP_DIR, "私密聊天"), "kind": "builtin", "action": "private",
            "source": "内置", "version": "2.0", "author": "系统内置",
            "added": _mtime(os.path.join(APP_DIR, "私密聊天", "index.html")),
        },
        {
            "id": "builtin:chat", "name": "密码聊天室", "emoji": "💬",
            "desc": "多人公屏聊天室：输入访问密码进入，可发文字、图片、任意文件（单个最大 300MB），公网可访问",
            "tags": ["聊天", "多人", "群聊", "文件传输", "密码", "内置"],
            "dir": os.path.join(APP_DIR, "密码聊天室"), "kind": "builtin", "action": "chat",
            "source": "内置", "version": "1.0", "author": "系统内置",
            "added": _mtime(os.path.join(APP_DIR, "密码聊天室", "index.html")),
        },
    ]


def _site_entry(d, kind, source):
    info = _read_json(os.path.join(d, INFO_FILE))
    imp = _read_json(os.path.join(d, IMPORT_FILE))
    name = str(info.get("name") or os.path.basename(d))
    has_backend = os.path.isfile(os.path.join(d, "后端命令.txt"))
    tags = info.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    tags = [str(t) for t in tags]
    if has_backend and "后端" not in tags:
        tags.append("后端")
    if kind == "library" and "成品库" not in tags:
        tags.append("成品库")
    return {
        "id": "%s:%s" % (kind, os.path.basename(d)),
        "name": name,
        "emoji": str(info.get("emoji") or ("🌐" if kind == "mine" else "🧩")),
        "desc": str(info.get("desc") or ("导入的网站项目" if kind == "mine" else "现成的网页小工具")),
        "tags": tags,
        "dir": d, "kind": kind, "action": "site", "source": source,
        "version": str(info.get("version") or "1.0"),
        "author": str(info.get("author") or ("我" if kind == "mine" else "自带成品库")),
        "added": float(imp.get("added") or info.get("added") or _mtime(os.path.join(d, "index.html"))),
        "has_backend": has_backend,
    }


def scan():
    """扫描 内置应用 + 成品库 + 我的网站"""
    entries = _builtin_apps()
    if os.path.isdir(LIB_DIR):
        for n in sorted(os.listdir(LIB_DIR)):
            d = os.path.join(LIB_DIR, n)
            if n.startswith(".") or not os.path.isdir(d):
                continue
            if os.path.isfile(os.path.join(d, "index.html")):
                entries.append(_site_entry(d, "library", "自带成品库"))
    if os.path.isdir(MY_DIR):
        for n in sorted(os.listdir(MY_DIR)):
            d = os.path.join(MY_DIR, n)
            if n.startswith(".") or not os.path.isdir(d):
                continue
            if os.path.isfile(os.path.join(d, "index.html")) or os.path.isfile(os.path.join(d, "后端命令.txt")):
                entries.append(_site_entry(d, "mine", "我的网站"))
    return entries


def find_by_id(entries, eid):
    for e in entries:
        if e["id"] == eid:
            return e
    return None


# ----------------------------------------------------------------------------
# 搜索
# ----------------------------------------------------------------------------
def search_scored(entries, query):
    """空格分词（#标签 可只匹配标签），返回 [(相关度分, 条目)]，按相关度 + 收录时间排序"""
    q = (query or "").strip().lower()
    if not q:
        return []
    tokens = [t for t in re.split(r"[\s\u3000]+", q) if t]
    scored = []
    for e in entries:
        name = e["name"].lower()
        desc = e["desc"].lower()
        tags = " ".join(e["tags"]).lower()
        source = e["source"].lower()
        score = 0
        ok = True
        for tok in tokens:
            only_tag = tok.startswith("#")
            t = tok[1:] if only_tag else tok
            if not t:
                continue
            s = 0
            if t in name:
                s += 18 if name == t else 12
            if t in tags:
                s += 8
            if not only_tag:
                if t in desc:
                    s += 5
                if t in source:
                    s += 3
                if t in e["kind"]:
                    s += 1
            if s == 0:
                ok = False
                break
            score += s
        if ok and score > 0:
            scored.append((score, e["added"], e))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [(score, e) for score, _, e in scored]


def search(entries, query):
    """空格分词（#标签 可只匹配标签），按相关度 + 收录时间排序"""
    return [e for _, e in search_scored(entries, query)]


# ----------------------------------------------------------------------------
# 导入前后端文件夹
# ----------------------------------------------------------------------------
def _guess_port(path):
    """从后端源码里猜监听端口：port = 8765 / .listen(3000) / 127.0.0.1:8080"""
    try:
        txt = open(path, encoding="utf-8", errors="ignore").read(200000)
    except Exception:
        return None
    for pat in (r"port\s*[:=]\s*(\d{4,5})", r"\.listen\(\s*(\d{4,5})", r"127\.0\.0\.1:(\d{4,5})",
                r"localhost:(\d{4,5})", r"PORT\s*=\s*(\d{4,5})",
                r"""\(\s*['"](?:127\.0\.0\.1|0\.0\.0\.0|localhost|)['"]\s*,\s*(\d{4,5})""",
                r"""bind\(\s*\(?\s*['"][^'"]*['"]\s*,\s*(\d{4,5})"""):
        m = re.search(pat, txt, re.I)
        if m:
            p = int(m.group(1))
            if 1024 <= p <= 65535:
                return p
    return None


def detect_backend(src):
    """自动识别常见后端入口 -> (cmd, port) 或 None"""
    pkg = os.path.join(src, "package.json")
    if os.path.isfile(pkg):
        data = _read_json(pkg)
        scripts = data.get("scripts") or {}
        port = None
        if isinstance(scripts, dict):
            if scripts.get("start"):
                port = _guess_port(os.path.join(src, str(data.get("main") or "index.js"))) or _guess_port(os.path.join(src, "server.js")) or 3000
                return "npm start", port
            if scripts.get("dev"):
                return "npm run dev", _guess_port(os.path.join(src, "server.js")) or 3000
        if data.get("main"):
            mf = str(data.get("main"))
            return "node %s" % mf, _guess_port(os.path.join(src, mf)) or 3000
    for py in ("app.py", "server.py", "main.py", "run.py"):
        fp = os.path.join(src, py)
        if os.path.isfile(fp):
            return "python3 %s" % py, _guess_port(fp) or 8000
    if not os.path.isfile(os.path.join(src, "index.html")) and os.path.isfile(os.path.join(src, "index.js")):
        return "node index.js", _guess_port(os.path.join(src, "index.js")) or 3000
    return None


def _safe_dirname(name):
    s = re.sub(r"[^\w\u4e00-\u9fa5.\-]+", "_", str(name or "").strip()).strip("._-")
    return s or "导入站点"


def import_folder(src, dest_root=None, display_name=None):
    """
    把前后端文件夹导入到 我的网站/<名字>
    返回 (ok, 信息dict 或 错误文字)
    """
    src = os.path.abspath(os.path.expanduser(str(src or "").strip().strip('"').strip("'")))
    if not src or not os.path.isdir(src):
        return False, "找不到文件夹：%s" % (src or "(空)")

    has_index = os.path.isfile(os.path.join(src, "index.html"))
    has_bf = os.path.isfile(os.path.join(src, "后端命令.txt"))
    detected = detect_backend(src)
    if not (has_index or has_bf or detected):
        return False, "这个文件夹里没有 index.html，也没发现后端入口（package.json / app.py / server.py / index.js），不是网站项目"

    root = dest_root or MY_DIR
    if not os.path.isdir(root):
        os.makedirs(root)
    base = _safe_dirname(display_name or os.path.basename(src))
    name = base
    i = 2
    while os.path.exists(os.path.join(root, name)):
        # 已经导入过同名且内容一致？直接覆盖提示
        name = "%s-%d" % (base, i)
        i += 1
    dest = os.path.join(root, name)

    shutil.copytree(src, dest, ignore=IGNORE_COPY)

    notes = []
    if has_index:
        notes.append("前端页面 index.html")
    if not os.path.isfile(os.path.join(dest, "后端命令.txt")) and detected:
        cmd, port = detected
        with open(os.path.join(dest, "后端命令.txt"), "w", encoding="utf-8") as f:
            f.write(cmd + "\n")
        with open(os.path.join(dest, "端口.txt"), "w", encoding="utf-8") as f:
            f.write(str(port) + "\n")
        notes.append("自动识别后端：%s（端口 %d）" % (cmd, port))
    elif os.path.isfile(os.path.join(dest, "后端命令.txt")):
        try:
            with open(os.path.join(dest, "后端命令.txt"), "r", encoding="utf-8") as f:
                cmd = f.read().splitlines()[0].strip()
            notes.append("后端命令：%s" % cmd)
        except Exception:
            notes.append("带后端命令")
    if not notes:
        notes.append("站点文件")

    now = time.time()
    with open(os.path.join(dest, IMPORT_FILE), "w", encoding="utf-8") as f:
        json.dump({"added": now, "from": src}, f, ensure_ascii=False, indent=2)
    info_path = os.path.join(dest, INFO_FILE)
    if not os.path.isfile(info_path):
        with open(info_path, "w", encoding="utf-8") as f:
            json.dump({"name": name, "emoji": "🌐", "desc": "导入的网站项目（%s）" % notes[0],
                       "tags": ["导入"], "version": "1.0", "author": "我"}, f, ensure_ascii=False, indent=2)

    # 统计文件数
    count = 0
    for _, _, files in os.walk(dest):
        count += len(files)
    return True, {"name": name, "dir": dest, "kind": " + ".join(notes),
                  "files": count, "added": now, "id": "mine:" + name}


# ----------------------------------------------------------------------------
# 时区显示辅助
# ----------------------------------------------------------------------------
def fmt_added(tz, ts):
    return 时钟.fmt_short(tz, ts)


def ago_text(ts):
    d = max(0, int(time.time() - ts))
    if d < 60:
        return "刚刚"
    if d < 3600:
        return "%d 分钟前" % (d // 60)
    if d < 86400:
        return "%d 小时前" % (d // 3600)
    return "%d 天前" % (d // 86400)