#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
便携终端系统 v2.0 · 主程序（终端界面）
  1 私密双向聊天（主人端在终端，访客端在网页；两方选时区看正常时间，时间生成相互校验码）
  2 密码聊天室（原来的多人聊天室）
  3 搜索引擎（搜软件/成品，按所选时区显示收录时间，可导入前后端）
  4 发布网站（把「我的网站」里的项目发到公网）
  5 导入网站（导入前后端文件夹到「我的网站」）
  6 时区与设置
"""

import os
import sys
import time
import json
import select
import codecs
import shutil
import subprocess
import re
import unicodedata
import webbrowser

try:                      # Windows 没有 termios/tty，用 msvcrt 读按键
    import termios
    import tty
except ImportError:
    termios = None
    tty = None
try:
    import msvcrt
except ImportError:
    msvcrt = None

BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import 时钟          # noqa: E402
import 私密          # noqa: E402
import 搜索引擎      # noqa: E402
import 节点          # noqa: E402
import 服务器 as APP  # noqa: E402

CFG = APP.CONFIG
SRV = None
TUN = None

C = {"g": "\033[32m", "y": "\033[33m", "c": "\033[36m", "r": "\033[31m",
     "b": "\033[1m", "d": "\033[2m", "0": "\033[0m"}

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def color(s, k):
    return C.get(k, "") + str(s) + C["0"]


def strip_ansi(s):
    return ANSI_RE.sub("", str(s))


def dwidth(s):
    w = 0
    for ch in strip_ansi(s):
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


def pad(s, width):
    return s + " " * max(0, width - dwidth(s))


def clear():
    sys.stdout.write("\033[2J\033[H")
    sys.stdout.flush()


def box(lines, key="c"):
    inner = max(dwidth(l) for l in lines) + 2
    print("  " + color("╭" + "─" * inner + "╮", key))
    for l in lines:
        print("  " + color("│", key) + " " + pad(l, inner - 1) + color("│", key))
    print("  " + color("╰" + "─" * inner + "╯", key))


def beep():
    sys.stdout.write("\a")
    sys.stdout.flush()


def ask(prompt):
    return input(prompt)


def decode_windows_key(first, second=None):
    """Windows 控制台按键解码（不依赖 msvcrt，Mac 上也能测）
    first/second 是 msvcrt.getwch() 读到的字符（也接受 getch() 的 bytes）。
    方向键先来 '\\x00' 或 '\\xe0'，再跟一个扫描码：H 上、P 下、K 左、M 右。
    """
    def text(k):
        if isinstance(k, bytes):
            return k.decode("utf-8", "replace") if len(k) != 1 else k.decode("latin-1")
        return k

    first = text(first)
    if first in ("\x00", "\xe0"):
        if second is None:
            return "other"
        return {"H": "up", "P": "down", "K": "left", "M": "right"}.get(text(second).upper(), "other")
    if first == "\x03":
        raise KeyboardInterrupt
    if first == "\x04":
        raise EOFError
    if first in ("\r", "\n"):
        return "enter"
    if first == "\x1b":
        return "esc"
    return first


def _read_key_windows():
    """Windows 读一个按键：getwch 直接拿字符，不用改终端模式"""
    first = msvcrt.getwch()
    second = msvcrt.getwch() if first in ("\x00", "\xe0") else None
    return decode_windows_key(first, second)


def _win_poll_chars(wait=0.15):
    """Windows 聊天输入用：最多等 wait 秒，返回这一批字符（方向键等特殊键吞掉）"""
    end = time.time() + wait
    out = []
    while True:
        while msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):
                if msvcrt.kbhit():
                    msvcrt.getwch()
                continue
            out.append(ch)
        if out or time.time() >= end:
            return out
        time.sleep(0.01)


def _read_key_posix():
    """读一个按键，方向键返回 up/down/left/right，回车 enter，Esc esc。"""
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        raw = os.read(fd, 1)
        if not raw:
            raise EOFError
        ch = raw.decode("utf-8", "ignore")
        if ch == "\x03":
            raise KeyboardInterrupt
        if ch == "\x04":
            raise EOFError
        if ch == "\x1b":
            # 方向键是 3 字节的转义序列（ESC [ A / ESC O A），必须按字节读，
            # 不能走 sys.stdin 的缓冲，否则缓冲区里剩下的 [A 会被 select 漏掉、
            # 误当成单独的 Esc → 菜单直接退出。
            seq = b""
            end = time.time() + 0.2
            while time.time() < end and len(seq) < 2:
                r, _, _ = select.select([fd], [], [], max(0.01, end - time.time()))
                if not r:
                    break
                seq += os.read(fd, 1)
                if seq[:1] in (b"[", b"O") and len(seq) >= 2:
                    break
            if seq[:1] in (b"[", b"O") and len(seq) >= 2:
                ch3 = seq[1:2].decode("utf-8", "ignore")
                return {"A": "up", "B": "down", "C": "right", "D": "left"}.get(ch3, "other")
            return "esc"
        if ch in ("\r", "\n"):
            return "enter"
        return ch
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _read_key():
    if msvcrt is not None:
        return _read_key_windows()
    return _read_key_posix()


def pick(items, title="", footer="↑↓ 选择 · 回车确认 · Esc 返回"):
    """方向键菜单。返回选中下标；Esc 返回 None。选中项也支持直接按数字键。"""
    idx = 0
    while True:
        clear()
        header(title)
        print()
        for i, it in enumerate(items):
            mark = color("❯ ", "c") if i == idx else "  "
            text = color(it, "b") if i == idx else it
            print("  " + mark + text)
        print()
        print(color("  " + footer, "d"))
        sys.stdout.flush()
        try:
            k = _read_key()
        except (KeyboardInterrupt, EOFError):
            return None
        if k == "up":
            idx = (idx - 1) % len(items)
        elif k == "down":
            idx = (idx + 1) % len(items)
        elif k == "enter":
            return idx
        elif k in ("esc", "q"):
            return None
        elif isinstance(k, str) and k.isdigit():
            n = int(k)
            if 1 <= n <= len(items):
                return n - 1


def choose_folder(start=None, title="导入网站"):
    """方向键选文件夹：↑↓ 移动，→/回车 进入，← 回上一级，Enter 选中，Esc 取消。"""
    cur = os.path.abspath(os.path.expanduser(start or "~/Desktop"))
    if not os.path.isdir(cur):
        cur = os.path.expanduser("~")
    idx = 0
    while True:
        try:
            names = sorted(n for n in os.listdir(cur)
                           if not n.startswith(".") and os.path.isdir(os.path.join(cur, n)))
        except OSError:
            names = []
        opts = [("pick", cur, "✅ 选这个文件夹（" + (os.path.basename(cur) or cur) + "）")]
        parent = os.path.dirname(cur)
        if parent and parent != cur:
            opts.append(("up", parent, "⬆ 上一级"))
        for n in names:
            opts.append(("dir", os.path.join(cur, n), "📁 " + n))
        idx = min(idx, len(opts) - 1)

        clear()
        header(title)
        print(color("  当前：" + cur, "b"))
        print(color("  ↑↓ 选择 · 回车/→ 进入或选中 · ← 上一级 · Esc 返回", "d"))
        print()
        for i, (kind, p, label) in enumerate(opts):
            mark = color("❯ ", "c") if i == idx else "  "
            text = color(label, "b") if i == idx else label
            print("  " + mark + text)
        print()
        print(color("  按 p 可手动输入路径（可把文件夹拖进来）", "d"))
        sys.stdout.flush()
        try:
            k = _read_key()
        except (KeyboardInterrupt, EOFError):
            return None
        if k == "up":
            idx = (idx - 1) % len(opts)
        elif k == "down":
            idx = (idx + 1) % len(opts)
        elif k in ("right", "enter"):
            kind, p, _ = opts[idx]
            if kind == "pick":
                return p
            cur = p
            idx = 0
        elif k == "left":
            parent = os.path.dirname(cur)
            if parent and parent != cur:
                cur = parent
                idx = 0
        elif k in ("esc", "q"):
            return None
        elif k == "p":
            try:
                v = ask("  输入或拖入文件夹路径（回车取消）> ").strip().strip('"').strip("'")
            except (KeyboardInterrupt, EOFError):
                v = ""
            if not v:
                continue
            v = os.path.abspath(os.path.expanduser(v.replace("\\ ", " ")))
            if os.path.isdir(v):
                cur = v
                idx = 0
            else:
                print(color("  ❌ 不是文件夹：" + v, "r"))
                time.sleep(1.2)


def pause(msg="  按回车返回…"):
    try:
        input(color(msg, "d"))
    except (EOFError, KeyboardInterrupt):
        pass


def copy_clip(text):
    return APP.copy_clip(text)


def fmt_size(n):
    n = float(n or 0)
    if n < 1024:
        return "%d B" % n
    if n < 1048576:
        return "%.1f KB" % (n / 1024)
    if n < 1073741824:
        return "%.1f MB" % (n / 1048576)
    return "%.2f GB" % (n / 1073741824)


def tz():
    t = CFG.get("timezone") or "Asia/Shanghai"
    return t if 时钟.valid_tz(t) else "Asia/Shanghai"


# ----------------------------------------------------------------------------
# 终端头部（带实时时钟）
# ----------------------------------------------------------------------------
def header(sub=""):
    t = tz()
    title = "便携终端系统 v2.0" + (("  ·  " + sub) if sub else "")
    clock_line = "🕒 " + 时钟.fmt_full(t)
    zone_line = "🌐 时区：" + 时钟.label(t)
    box([title, clock_line + "   " + zone_line])
    print()


# ----------------------------------------------------------------------------
# 时区选择
# ----------------------------------------------------------------------------
def choose_timezone():
    cur = tz()
    print(color("  请选择时区（两方都用正常时间，按各自所在时区显示）", "b"))
    print()
    for i, (tid, cn, city) in enumerate(时钟.TIMEZONES, 1):
        now_s = 时钟.fmt_clock(tid)
        mark = color(" ← 当前", "g") if tid == cur else ""
        print("  " + color("%2d" % i, "y") + ") %s  %s   现在 %s  %s%s" % (
            cn, 时钟.offset_str(tid), now_s, color(city, "d"), mark))
    print()
    c = ask("  输入编号（或直接输入时区名如 Asia/Tokyo，回车保持当前）> ").strip()
    if not c:
        return cur
    chosen = None
    if c.isdigit() and 1 <= int(c) <= len(时钟.TIMEZONES):
        chosen = 时钟.TIMEZONES[int(c) - 1][0]
    elif 时钟.valid_tz(c):
        chosen = c
    if not chosen:
        print(color("  没认出这个时区，保持：%s" % 时钟.label(cur), "y"))
        time.sleep(1.2)
        return cur
    APP.save_config(timezone=chosen)
    print(color("  ✓ 时区已切换为：%s" % 时钟.label(chosen), "g"))
    time.sleep(0.8)
    return chosen


# ----------------------------------------------------------------------------
# 服务器 / 隧道
# ----------------------------------------------------------------------------
def ensure_server():
    global SRV
    if SRV is None:
        SRV = APP.LocalServer()
        SRV.start()
    return SRV


_RELAY_DONE = {"url": ""}


def auto_relay(url):
    """隧道通了就自动把本机登记到中继（配了中继才做；失败只提示，不挡流程）"""
    if not url or url.startswith("http://127.0.0.1") or not 节点.relay_url():
        return False, ""
    if _RELAY_DONE["url"] == url:
        return True, ""
    ok, msg = 节点.relay_register(url)
    if ok:
        _RELAY_DONE["url"] = url
    print(color(("  ✓ " if ok else "  · ") + msg, "g" if ok else "d"))
    return ok, msg


def ensure_tunnel():
    global TUN
    ensure_server()
    if TUN is None:
        TUN = APP.Tunnel(say=lambda s: print(color("    · " + s, "d")))
    if TUN.is_local_only():
        return TUN.ensure(SRV.port)
    if TUN.alive() and TUN.port == SRV.port:
        _save_public_url(TUN.url)
        auto_relay(TUN.url)
        return TUN.url
    print(color("  ⏳ 正在申请免费公网网址（一般 5~30 秒）…", "d"))
    url = TUN.ensure(SRV.port)
    if url:
        _save_public_url(url)
        auto_relay(url)
    return url


def _save_public_url(url):
    """把最近一次公网网址存进配置，手机搜索页用它拼分享链接"""
    if not url or url.startswith("http://127.0.0.1"):
        return
    try:
        if APP.CONFIG.get("public_url") != url:
            APP.save_config(public_url=url)
    except Exception:
        pass


def publish_dir(d, local_only=False):
    """把目录设为当前发布站点 -> 申请公网网址 -> 打开浏览器。返回公网网址或 None"""
    ensure_server()
    ok, note = APP.set_site(d, say=lambda s: print(color("    · " + s, "d")))
    if not ok:
        print(color("  ❌ " + note, "r"))
        return None
    print(color("  📁 正在发布：%s   （%s）" % (os.path.basename(d), note), "d"))
    url = ensure_tunnel()
    local = SRV.local_url()
    if not url:
        print(color("  ❌ 免费通道都没连上，稍后再试（本地预览：%s）" % local, "r"))
        return None
    copied = copy_clip(url)
    lines = []
    if url.startswith("http://127.0.0.1"):
        lines.append("🖥  本地网址：" + url + color("  （仅本机可访问）", "d"))
    else:
        lines.append("🌍 公网网址：" + color(url, "b"))
        lines.append("   已复制到剪贴板，直接粘贴发给别人" if copied else "   复制这条网址发给别人")
    lines.append("💻 本机打开：" + local)
    print()
    box(lines, "c")
    print()
    try:
        webbrowser.open(local)
    except Exception:
        pass
    return url


# ----------------------------------------------------------------------------
# 1. 私密双向聊天（主人端）
# ----------------------------------------------------------------------------
def print_incoming(room, m):
    ts = 时钟.fmt_hm(room.host_tz, m.get("ts", time.time()))
    who = m.get("name") or room.guest_name or "对方"
    if m.get("type") == "file" and m.get("file"):
        f = m["file"]
        kind = "图片" if str(f.get("mime", "")).startswith("image/") else "文件"
        link = (SRV.local_url() if SRV else "") + str(f.get("url") or "")
        sys.stdout.write("\r\033[K" + color("  [%s] " % ts, "d") + color(who + " ", "c")
                         + "发来%s：%s（%s）" % (kind, f.get("name"), fmt_size(f.get("size"))) + "\n")
        sys.stdout.write(color("          点开查看/下载：" + link, "d") + "\n")
    else:
        sys.stdout.write("\r\033[K" + color("  [%s] " % ts, "d") + color(who + "：", "c")
                         + str(m.get("text") or "") + "\n")


def term_chat(room):
    """终端里的主持端聊天：实时收消息 + 输入发送 + /file 发文件"""
    fd = sys.stdin.fileno()
    is_tty = sys.stdin.isatty()
    old = None
    if is_tty and termios is not None:
        old = termios.tcgetattr(fd)
        tty.setcbreak(fd)

    buf = ""
    last_id = 0
    dec = codecs.getincrementaldecoder("utf-8")("replace")
    esc = False
    prompt_s = color("你 > ", "c")
    done = False

    def redraw():
        sys.stdout.write("\r\033[K" + prompt_s + buf)
        sys.stdout.flush()

    def emit(text):
        sys.stdout.write("\r\033[K" + text + "\n" + prompt_s + buf)
        sys.stdout.flush()

    clear()
    header("私密双向聊天 · 只有你们两个人")
    box(["✓ 双向校验完成，通道已加密隔离（只有你们两人能收发）",
         "对方：" + (room.guest_name or "访客") + "   " +
         "对方时间 " + 时钟.cn_name(room.guest_tz or room.host_tz) + " " +
         时钟.fmt_clock(room.guest_tz or room.host_tz) + "  （" + 时钟.offset_str(room.guest_tz or room.host_tz) + "）",
         "你的时间 " + 时钟.fmt_clock(room.host_tz) + "  " + 时钟.label(room.host_tz)], "g")
    print(color("  直接打字回车 = 发送   /file 文件路径 = 发文件（文件可拖进窗口）   /help 帮助   /quit 结束", "d"))
    print(color("  对方发来的图片/文件会显示本机链接，按住 Cmd 点击即可打开", "d"))
    print()
    redraw()
    time.sleep(0.05)

    def handle_line(line):
        nonlocal last_id
        line = line.strip()
        if not line:
            return
        low = line.lower()
        if low in ("/q", "/quit", "/exit", "/退出"):
            done_flag[0] = True
            return
        if low in ("/help", "/h", "/帮助"):
            emit(color("  命令：/file 路径 发文件 · /quit 结束对话 · /who 看对方时间 · 其余文字直接发送", "d"))
            return
        if low in ("/who", "/时间"):
            emit(color("  你：%s  |  对方（%s）：%s" % (
                时钟.fmt_full(room.host_tz), 时钟.cn_name(room.guest_tz or room.host_tz),
                时钟.fmt_full(room.guest_tz or room.host_tz)), "d"))
            return
        if low.startswith("/file ") or low.startswith("/f ") or low.startswith("/发文件 "):
            p = line.split(" ", 1)[1].strip().replace("\\ ", " ")
            try:
                m = APP.pv_host_send_file(room, p)
                last_id = max(last_id, m["id"])
                emit(color("  📎 已发送文件：%s（%s）" % (m["file"]["name"], fmt_size(m["file"]["size"])), "g"))
            except FileNotFoundError:
                emit(color("  ❌ 找不到文件：%s" % p, "r"))
            except Exception as e:
                emit(color("  ❌ 发送失败：%s" % e, "r"))
            return
        m = APP.pv_host_send_text(room, line)
        if m:
            last_id = max(last_id, m["id"])
        emit(color("  [%s] 我（%s）：%s" % (时钟.fmt_hm(room.host_tz, m["ts"]), room.host_name, line), "d"))

    done_flag = [False]

    try:
        while not done_flag[0]:
            if room.status == "closed":
                emit(color("  🔒 对方已离开 / 房间已结束", "y"))
                break
            new, st = room.wait_msgs(last_id, 0)
            for m in new:
                last_id = max(last_id, m["id"])
                if m.get("role") == "host":
                    if m.get("type") == "file":
                        emit(color("  [%s] 我（网页端）发了文件：%s" % (
                            时钟.fmt_hm(room.host_tz, m["ts"]), m.get("file", {}).get("name")), "d"))
                    else:
                        emit(color("  [%s] 我（网页端）：%s" % (时钟.fmt_hm(room.host_tz, m["ts"]), m.get("text")), "d"))
                    continue
                print_incoming(room, m)
                redraw()
            if is_tty:
                if msvcrt is not None:
                    chars = _win_poll_chars(0.15)
                else:
                    r, _, _ = select.select([fd], [], [], 0.15)
                    if not r:
                        continue
                    data = os.read(fd, 4096)
                    if not data:
                        break
                    chars = dec.decode(data)
                for ch in chars:
                    if esc:
                        if ch.isalpha() or ch == "~":
                            esc = False
                        continue
                    if ch == "\x1b":
                        esc = True
                        continue
                    if ch == "\x03":
                        raise KeyboardInterrupt
                    if ch == "\x04":
                        if not buf:
                            raise KeyboardInterrupt
                        continue
                    if ch in ("\x7f", "\b"):
                        buf = buf[:-1]
                        redraw()
                        continue
                    if ch in ("\r", "\n"):
                        line, buf = buf, ""
                        sys.stdout.write("\r\033[K" + prompt_s + line + "\n")
                        sys.stdout.flush()
                        handle_line(line)
                        if not done_flag[0]:
                            redraw()
                        continue
                    if ord(ch) < 32:
                        continue
                    buf += ch
                    redraw()
            else:
                line = sys.stdin.readline()
                if not line:
                    break
                handle_line(line)
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        if old is not None and termios is not None:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        print()


def flow_private():
    clear()
    header("私密双向聊天")
    t = tz()
    print(color("  🔐 私密双向聊天：只有你们两个人能进", "b"))
    print()
    print("  " + color("规则：", "c") + "两方各自选时区 → 看到自己的正常时间 → 时间生成 6 位校验码 → 相互校验")
    print("    ① 你这里显示「主人校验码」，对方打开链接选好时区后输入它")
    print("    ② 对方通过后，页面显示「访客校验码」，对方告诉你，你在这里输入确认")
    print("    ③ 双向校验完成 → 一对一聊天，可发文字 / 图片 / 文件")
    print()
    print("  🕒 你的时间：" + color(时钟.fmt_full(t), "b"))
    print("  🌐 你的时区：" + 时钟.label(t) + color("   （主菜单 6 里可以换）", "d"))
    print()
    default_name = CFG.get("nickname") or "主人"
    name = ask("  你的昵称（直接回车用「%s」）> " % default_name).strip()[:12] or default_name
    APP.save_config(nickname=name)

    url = ensure_tunnel()
    if not url:
        print(color("  ❌ 免费公网通道都没连上，稍后再试", "r"))
        pause()
        return

    room = 私密.create_room(name, t)
    link = url.rstrip("/") + "/_pv/?r=" + room.id
    copied = copy_clip(link)
    local_link = SRV.local_url() + "/_pv/?r=" + room.id
    host_web = SRV.local_url() + "/_pv/?r=" + room.id + "&h=" + room.host_token

    clear()
    header("私密双向聊天 · 等待对方")
    box([
        "🔐 房间号：" + room.id + "    主人：" + name,
        "🕒 你的时间：" + 时钟.fmt_full(t),
        "🌐 时区：" + 时钟.label(t),
        "",
        "🔗 把这条私密链接发给对方：",
        "   " + color(link, "b"),
        ("   （已复制到剪贴板，直接粘贴）" if copied else "   （复制这条链接发给对方）"),
        "🖥  本机测试链接：" + local_link,
        "",
        "🪟 不想在终端打字？本机浏览器主持端：",
        "   " + host_web,
    ], "c")
    print()

    # 等待访客通过主人校验码
    t0 = time.time()
    last_slot_shown = None
    try:
        while room.status == "waiting_guest":
            if time.time() - t0 > 1800:
                sys.stdout.write("\r\033[K")
                print(color("  ⌛ 等了 30 分钟没人进来，房间自动关闭。", "y"))
                room.close()
                pause()
                return
            code = room.host_code()
            left = 时钟.code_left()
            slot = code
            sys.stdout.write("\r\033[K   🔑 主人校验码：" + color(code, "b") + "（%s）   剩余 %02d:%02d 自动刷新   %s" % (
                时钟.fmt_clock(t), left // 60, left % 60, color("等待对方打开链接…", "d")))
            sys.stdout.flush()
            if slot != last_slot_shown and last_slot_shown is not None:
                sys.stdout.write("\n" + color("   🔄 校验码已自动刷新为 %s（旧的还能再用 5 分钟）" % code, "y"))
            last_slot_shown = slot
            time.sleep(0.25)
    except KeyboardInterrupt:
        print()
        room.close()
        print(color("  已取消。", "d"))
        time.sleep(0.6)
        return

    sys.stdout.write("\r\033[K")
    beep()
    print(color("  🔔 「%s」已通过你的校验！" % room.guest_name, "g"))
    print("  对方时区：" + color(时钟.label(room.guest_tz), "b") + "   对方现在的时间：" + color(时钟.fmt_full(room.guest_tz), "b"))
    print("  对方页面现在显示着一组 6 位「访客校验码」，请问对方要过来，在下面输入：")
    print()
    try:
        while True:
            if room.status == "active":
                break
            c = ask("  请输入对方告诉你的 6 位访客校验码（q 取消）> ").strip()
            if c.lower() in ("q", "quit", "退出"):
                room.close()
                print(color("  已取消，房间关闭。", "d"))
                pause()
                return
            ok, msg = room.host_confirm(c)
            if ok:
                break
            print(color("  ❌ " + msg, "r"))
    except KeyboardInterrupt:
        print()
        room.close()
        return

    beep()
    term_chat(room)

    room.close()
    clear()
    header("私密双向聊天 · 已结束")
    print(color("  🔒 对话已结束，房间已关闭。", "d"))
    print(color("  （公网网址还在，可以回到主菜单再开一个新的私密房间）", "d"))
    pause()


# ----------------------------------------------------------------------------
# 2. 密码聊天室
# ----------------------------------------------------------------------------
def flow_chatroom():
    clear()
    header("密码聊天室")
    url = publish_dir(APP.CHAT_SITE, local_only=False)
    if url:
        print("  🔑 访问密码：" + color(APP.chat_password(), "y"))
        print(color("  在浏览器里打开后输入密码即可聊天、发文件（跟之前一样）", "d"))
    pause("  按回车停止并返回主菜单…")


# ----------------------------------------------------------------------------
# 3. 搜索引擎（本机 + 多节点）
# ----------------------------------------------------------------------------
def render_entry(e, i, t):
    node = e.get("_node")
    src = ("节点 %s · %s" % (node.get("code") or "?", e["source"])) if node else e["source"]
    print("  %s%s  %s  %s" % (
        color(str(i).rjust(2) + ")", "y"), e["emoji"], color(e["name"], "b"),
        color("[" + src + "]", "d")))
    print("     " + e["desc"])
    tags = " ".join("#" + x for x in e["tags"][:6])
    when = 时钟.fmt_short(t, e["added"])
    print("     " + color(tags, "c") + color("  收录 %s（%s · %s）" % (when, 时钟.cn_name(t), 搜索引擎.ago_text(e["added"])), "d"))


def run_multi_search(entries, query, only_node=None, timeout=None):
    """本机索引 + 已添加节点一起搜（远程并发，连不上自动跳过），按相关度汇总排序。
    配了中继会先拉一次全网节点清单；节点网址全都连不上时改让中继代为查。
    返回 (结果列表, 节点状态列表, 本机命中数)"""
    timeout = timeout or 节点.DEFAULT_TIMEOUT
    节点.sync_relay()
    nodes = 节点.list_nodes()
    if only_node:
        nodes = [n for n in nodes if n["code"] == only_node]
        local_scored = []
    else:
        local_scored = 搜索引擎.search_scored(entries, query)
    if nodes:
        remote, statuses = 节点.query_nodes(nodes, query, timeout=timeout)
        if 节点.relay_url() and statuses and not any(s.get("ok") for s in statuses):
            try:
                relayed, rst = 节点.relay_search(query, timeout=timeout + 2.0)
            except Exception:
                relayed, rst = [], []
            if relayed:
                if only_node:
                    relayed = [r for r in relayed if r["_node"]["code"] == only_node]
                    rst = [s for s in rst if s["code"] == only_node]
                remote, statuses = relayed, rst
    else:
        remote, statuses = [], []
    merged = []
    for score, e in local_scored:
        c = dict(e)
        c["_score"] = float(score)
        c["_local"] = True
        merged.append(c)
    merged.extend(remote)
    merged.sort(key=lambda x: (-float(x.get("_score") or 0), -float(x.get("added") or 0), str(x.get("name") or "")))
    return merged, statuses, len(local_scored)


def _show_search_results(query, results, statuses, local_count, t):
    clear()
    header("系统搜索引擎 · 结果")
    summary = "本机 %d 个" % local_count
    for st in statuses:
        if st.get("ok"):
            summary += " · 节点 %s %d 个" % (st.get("code") or "?", st.get("count", 0))
        else:
            summary += " · 节点 %s 跳过（%s）" % (st.get("code") or "?", st.get("error") or "连不上")
    print("  关键词：" + color(query, "b") + color("    %s    共 %d 个结果    时间：%s" % (
        summary, len(results), 时钟.label(t)), "d"))
    print()
    if not results:
        print(color("  没找到相关软件。试试搜：", "y") + "时钟 / 待办 / 聊天 / 记账 / 便签 / 私密 / 文件")
        print(color("  或者输入 /import 路径 导入自己的前端/后端文件夹；/nodes 添加搜索节点", "d"))
        print()
        return
    for i, e in enumerate(results[:12], 1):
        render_entry(e, i, t)
        print()
    print(color("  输入编号（1~%d）查看详情    直接回车继续搜索" % min(len(results), 12), "d"))


def flow_search():
    last_results = []
    while True:
        clear()
        header("系统搜索引擎")
        t = tz()
        entries_now = 搜索引擎.scan()
        try:
            code = 节点.ensure_code()
        except Exception:
            code = "?"
        nodes_now = 节点.list_nodes()
        print("  🔎 搜索这个系统里的软件：内置应用 · 我的网站 · 自带成品库（本机 + 已添加的搜索节点汇总）")
        print(color("  本机 %d 个软件 · 本机节点编码 %s · 已添加节点 %d 个 · 收录时间按时区显示：%s" % (
            len(entries_now), code, len(nodes_now), 时钟.label(t)), "d"))
        print(color("  /tz 换时区 · /import 路径 · /scan 重新索引 · /share 把本机开成搜索节点 · /nodes 管理节点 · /q 返回", "d"))
        print(color("  /node add 编码@网址 · /node del 编码 · /node test    搜法：关键词=汇总全部；@编码 关键词=只搜那个节点", "d"))
        print(color("  " + 节点.relay_status(), "d"))
        print()
        try:
            q = ask(color("  搜索 > ", "c")).strip()
        except KeyboardInterrupt:
            return
        if not q:
            continue
        low = q.lower()
        if low in ("/q", "/quit", "q", "exit", "返回"):
            return
        if low == "/tz":
            choose_timezone()
            continue
        if low == "/scan":
            print(color("  ✓ 已重新扫描，共 %d 个软件" % len(搜索引擎.scan()), "g"))
            pause()
            continue
        if low.startswith("/share"):
            flow_share(q)
            continue
        if low in ("/nodes", "/node"):
            show_nodes()
            continue
        if low.startswith("/node "):
            handle_node_cmd(q)
            continue
        if low == "/relay" or low.startswith("/relay "):
            handle_relay_cmd(q)
            continue
        if low.startswith("/import") or low.startswith("/导入"):
            parts = q.split(" ", 1)
            path = parts[1].strip() if len(parts) > 1 else ask("  要导入的文件夹路径（可拖进来）> ").strip()
            do_import(path)
            pause()
            continue
        if q.isdigit():
            idx = int(q)
            if 1 <= idx <= len(last_results):
                open_detail(last_results[idx - 1])
                continue

        query = q
        only_node = None
        m = re.match(r"^@([A-Za-z0-9]{4,12})\s*(.*)$", q)
        if m:
            only_node = m.group(1).upper()
            query = m.group(2).strip()
            if not query:
                print(color("  @%s 后面要跟关键词，例如：@%s 时钟" % (only_node, only_node), "y"))
                time.sleep(1.2)
                continue
            if not any(n["code"] == only_node for n in 节点.list_nodes()):
                print(color("  节点清单里没有 %s，先用 /node add 编码@网址 添加（/nodes 查看清单）" % only_node, "y"))
                pause()
                continue

        results, statuses, local_count = run_multi_search(搜索引擎.scan(), query, only_node)
        last_results = results
        _show_search_results(query, results, statuses, local_count, t)
        if not results:
            pause()
            continue
        try:
            c = ask("  编号或新关键词 > ").strip()
        except KeyboardInterrupt:
            return
        if not c:
            continue
        if c.isdigit() and 1 <= int(c) <= min(len(results), 12):
            open_detail(results[int(c) - 1])
            continue
        results2, statuses2, local_count2 = run_multi_search(搜索引擎.scan(), c, only_node)
        last_results = results2
        _show_search_results(c, results2, statuses2, local_count2, t)
        if not results2:
            pause()
            continue
        try:
            c2 = ask(color("  输入编号看详情（回车返回搜索）> ", "c")).strip()
        except KeyboardInterrupt:
            return
        if c2.isdigit() and 1 <= int(c2) <= min(len(results2), 12):
            open_detail(results2[int(c2) - 1])


def _show_node_tests(nodes):
    print(color("  ⏳ 正在测试 %d 个节点（每个最多 %.1f 秒，连不上自动跳过）…" % (len(nodes), 节点.DEFAULT_TIMEOUT), "d"))
    sts = 节点.test_nodes(nodes, timeout=节点.DEFAULT_TIMEOUT)
    for st in sts:
        if st.get("ok"):
            print(color("  ✓ 节点 %s（%s）在线 · 索引 %d 个 · %dms" % (
                st.get("code") or "?", st.get("name") or "?", st.get("count", 0), st.get("ms", 0)), "g"))
        else:
            print(color("  ✗ 节点 %s（%s）跳过：%s" % (
                st.get("code") or "?", st.get("name") or "?", st.get("error") or "连不上"), "y"))


def handle_relay_cmd(q):
    parts = q.split(None, 1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if not arg:
        print(color("  中继：" + 节点.relay_status(), "d"))
        if 节点.relay_url():
            print(color("  ⏳ 正在连中继…", "d"))
            ok, msg, n = 节点.sync_relay(force=True)
            print(color(("  ✓ " if ok else "  ❌ ") + msg, "g" if ok else "y"))
            if ok:
                for x in 节点.list_nodes():
                    print("    · %s %s %s" % (color(x["code"], "b"), x["name"], color(x["url"], "d")))
        else:
            print(color("  填一次就记住：/relay https://你的中继地址 [口令]   关掉：/relay off", "d"))
        pause()
        return
    if arg.lower() in ("off", "关", "关闭", "none", "0"):
        APP.save_config(relay_url="")
        print(color("  ✓ 已关掉中继，搜索只用本机 + 手动添加的节点", "g"))
        pause()
        return
    url = 节点.normalize_url(arg.split()[0])
    if not url:
        print(color("  ❌ 看不懂这个地址，要 http(s):// 开头", "r"))
        pause()
        return
    token = arg.split()[1].strip() if len(arg.split()) > 1 else ""
    if token:
        APP.save_config(relay_url=url, relay_token=token)
    else:
        APP.save_config(relay_url=url)
    print(color("  ✓ 中继地址已保存：" + url + ("（带口令）" if 节点._app().CONFIG.get("relay_token") else ""), "g"))
    ok, msg, n = 节点.sync_relay(force=True)
    print(color(("  ✓ " if ok else "  ⚠ ") + msg, "g" if ok else "y"))
    if TUN is not None and TUN.alive() and TUN.url:
        ok, msg = auto_relay(TUN.url)
        if not msg:
            print(color("  · 本机已在中继上（编码 %s）" % 节点.ensure_code(), "d"))
    pause()


def flow_share(cmd=""):
    """把本机开成搜索节点：确保本地服务 + 内网穿透已开，打印分享串（编码@网址）"""
    parts = cmd.split(None, 1)
    if len(parts) > 1 and parts[1].strip().lower() in ("off", "stop", "关", "关闭"):
        print(color("  公网隧道在退出程序时自动关闭；/_search 接口只读，只在本机或隧道打开时可访问。", "d"))
        pause()
        return
    clear()
    header("搜索节点 · 共享本机索引")
    code = 节点.ensure_code()
    entries = 搜索引擎.scan()
    print("  本机节点编码：" + color(code, "b"))
    print(color("  本机索引：%d 个软件（内置应用 / 我的网站 / 自带成品库）" % len(entries), "d"))
    print(color("  ⏳ 正在打开内网穿透（已有隧道直接复用；没有就新申请，一般 5~30 秒）…", "d"))
    url = ensure_tunnel()
    if not url:
        print(color("  ❌ 免费通道都没连上，稍后再试（本机接口仍可用：%s/_search）" % SRV.local_url(), "r"))
        pause()
        return
    share = "%s@%s" % (code, url)
    ok, note = 节点.check_self(url, timeout=6.0)
    if 节点.relay_url():
        节点.sync_relay(force=True)
    copied = copy_clip(share)
    name = CFG.get("nickname") or "主人"
    lines = [
        "📡 本机已成为搜索节点：" + str(name),
        "节点编码：" + code + "    节点网址：" + url,
        "分享串：" + color(share, "b"),
        ("（已复制到剪贴板，发到另一台电脑）" if copied else "（把这条分享串发到另一台电脑）"),
        "",
        "另一台电脑：主菜单 3 搜索引擎 → 输入",
        "  /node add " + share,
        "之后直接搜关键词就会汇总这台电脑的索引；输入  @" + code + " 关键词 只搜这台。",
    ]
    if url.startswith("http://127.0.0.1"):
        lines.append("⚠ 当前是仅本机模式（LOCAL_ONLY=1），其它电脑连不到这个网址")
    if ok:
        lines.append("✓ 自检通过：" + note)
    else:
        lines.append("⚠ 自检没通过：" + note + "（穿透刚建立时可能要多等几秒再试）")
    if 节点.relay_url():
        lines.append("🌐 中继：" + (节点.relay_status()))
        lines.append("   别的电脑只要也填了同一个中继，打开搜索引擎就能看到这台，不用粘贴分享串。")
    print()
    box(lines, "g")
    print()
    pause()


def show_nodes():
    while True:
        clear()
        header("搜索节点")
        code = 节点.ensure_code()
        nodes = 节点.list_nodes()
        print("  本机节点编码：" + color(code, "b") + color("    想让别的电脑搜这台？回搜索页输 /share", "d"))
        print()
        if not nodes:
            print(color("  还没有添加其它节点。", "d"))
            print(color("  在另一台电脑的搜索引擎里输 /share，把它给的「编码@网址」拿到这里添加。", "d"))
        for i, n in enumerate(nodes, 1):
            print("  %2d) %s  %s  %s" % (i, color(n["code"], "b"), n["name"] or "", color(n["url"], "d")))
        print()
        print("  a) 添加节点（粘贴 编码@网址 或网址）")
        print("  d) 删除节点    t) 测试所有节点    0) 返回")
        print()
        try:
            c = ask("  选择 > ").strip().lower()
        except KeyboardInterrupt:
            return
        if c in ("0", "", "q", "返回"):
            return
        if c in ("a", "add", "添加"):
            try:
                s = ask("  粘贴「编码@网址」或节点网址 > ").strip()
            except KeyboardInterrupt:
                continue
            if not s:
                continue
            print(color("  ⏳ 正在确认节点…", "d"))
            ok, node, msg = 节点.add_node(s)
            print(color(("  ✓ " if ok else "  ❌ ") + msg, "g" if ok else "r"))
            pause()
        elif c in ("d", "del", "delete", "删除"):
            if not nodes:
                continue
            try:
                k = ask("  要删除的编号或编码 > ").strip()
            except KeyboardInterrupt:
                continue
            ok, msg = 节点.remove_node(k)
            print(color(("  ✓ " if ok else "  ❌ ") + msg, "g" if ok else "r"))
            pause()
        elif c in ("t", "test", "测试"):
            if not nodes:
                continue
            _show_node_tests(nodes)
            pause()


def handle_node_cmd(q):
    parts = q.split(None, 2)
    sub = parts[1].lower() if len(parts) > 1 else ""
    arg = parts[2].strip() if len(parts) > 2 else ""
    if sub in ("add", "添加", "加", "a"):
        if not arg:
            try:
                arg = ask("  粘贴「编码@网址」或节点网址 > ").strip()
            except KeyboardInterrupt:
                return
        if not arg:
            return
        print(color("  ⏳ 正在确认节点…", "d"))
        ok, node, msg = 节点.add_node(arg)
        print(color(("  ✓ " if ok else "  ❌ ") + msg, "g" if ok else "r"))
    elif sub in ("del", "remove", "删除", "删", "d"):
        ok, msg = 节点.remove_node(arg)
        print(color(("  ✓ " if ok else "  ❌ ") + msg, "g" if ok else "r"))
    elif sub in ("test", "测试", "t"):
        nodes = 节点.list_nodes()
        if not nodes:
            print(color("  还没有添加节点", "d"))
        else:
            _show_node_tests(nodes)
    elif sub in ("list", "列表", "ls", ""):
        nodes = 节点.list_nodes()
        if not nodes:
            print(color("  还没有添加节点。本机编码：%s（/share 开共享）" % 节点.ensure_code(), "d"))
        for i, n in enumerate(nodes, 1):
            print("  %2d) %s  %s  %s" % (i, color(n["code"], "b"), n["name"] or "", color(n["url"], "d")))
    else:
        print(color("  用法：/node add 编码@网址 · /node del 编码 · /node test · /nodes 打开节点管理", "d"))
    pause()


def open_detail(e):
    node = e.get("_node")
    if node:
        clear()
        header("软件详情 · 来自节点")
        t = tz()
        lines = [
            e["emoji"] + "  " + e["name"] + "    v" + e["version"],
            "来源：节点 %s（%s）· %s" % (node.get("code") or "?", node.get("name") or "?", e["source"]),
            "收录时间：" + 时钟.fmt_short(t, e["added"]) + "（" + 时钟.cn_name(t) + " · " + 搜索引擎.ago_text(e["added"]) + "）",
        ]
        box(lines, "c")
        print()
        print("  " + e["desc"])
        print("  " + color(" ".join("#" + x for x in e["tags"]), "c"))
        if e.get("has_backend"):
            print(color("  类型：前后端项目（在节点 %s 上）" % (node.get("code") or "?"), "d"))
        print()
        print(color("  这是节点 %s 上的软件，在本机直接启动/发布会找不到文件；本机发布请搜本机索引里的同名软件。" % (node.get("code") or "?"), "d"))
        print("  0) 返回")
        try:
            ask("  选择 > ")
        except KeyboardInterrupt:
            pass
        return
    while True:
        clear()
        header("软件详情")
        t = tz()
        lines = [
            e["emoji"] + "  " + e["name"] + "    v" + e["version"],
            "来源：" + e["source"] + "    作者：" + e["author"],
            "收录时间：" + 时钟.fmt_short(t, e["added"]) + "（" + 时钟.cn_name(t) + " · " + 搜索引擎.ago_text(e["added"]) + "）",
        ]
        box(lines, "c")
        print()
        print("  " + e["desc"])
        print("  " + color(" ".join("#" + x for x in e["tags"]), "c"))
        print(color("  目录：" + e["dir"], "d"))
        if e.get("has_backend"):
            print(color("  类型：前后端项目（带 后端命令.txt，发布时会自动启动后端）", "d"))
        print()
        if e["kind"] == "builtin":
            print("  1) 启动它（回到对应功能）")
            print("  0) 返回")
            c = ask("  选择 > ").strip()
            if c == "1":
                if e.get("action") == "private":
                    flow_private()
                    return
                if e.get("action") == "chat":
                    flow_chatroom()
                    return
            elif c == "0":
                return
            continue

        print("  1) 发布到公网（并打开浏览器）")
        if e["kind"] == "library":
            print("  2) 导入到「我的网站」")
        print("  3) 只在本机预览（不申请公网）")
        print("  0) 返回")
        c = ask("  选择 > ").strip()
        if c == "0":
            return
        if c == "1":
            clear(); header("发布 · " + e["name"])
            url = publish_dir(e["dir"])
            pause("  按回车停止发布并返回…")
            return
        if c == "2" and e["kind"] == "library":
            ok, res = 搜索引擎.import_folder(e["dir"])
            if not ok:
                print(color("  ❌ " + res, "r"))
                pause()
                continue
            print(color("  ✓ 已导入到「我的网站/%s」（%d 个文件，%s）" % (res["name"], res["files"], res["kind"]), "g"))
            ans = ask("  要现在发布「%s」到公网吗？(y/n) > " % res["name"]).strip().lower()
            if ans in ("y", "yes", "是", "好"):
                clear(); header("发布 · " + res["name"])
                publish_dir(res["dir"])
                pause("  按回车停止发布并返回…")
            return
        if c == "3":
            ensure_server()
            ok, note = APP.set_site(e["dir"], say=lambda s: print(color("    · " + s, "d")))
            print(color("  📁 已切到本地预览：%s  %s" % (e["name"], note), "d"))
            print("  🖥  本机打开：" + color(SRV.local_url(), "c"))
            try:
                webbrowser.open(SRV.local_url())
            except Exception:
                pass
            pause("  按回车返回…")
            return


def do_import(path):
    path = (path or "").strip().strip('"').strip("'").replace("\\ ", " ")
    if not path:
        print(color("  没有填路径", "y"))
        return False
    ok, res = 搜索引擎.import_folder(path)
    if not ok:
        print(color("  ❌ " + res, "r"))
        return False
    print(color("  ✓ 导入成功：「我的网站/%s」" % res["name"], "g"))
    print("    文件数：%d    类型：%s" % (res["files"], res["kind"]))
    print(color("    现在可以在搜索引擎里搜到它，也可以去主菜单 4「发布网站」发到公网", "d"))
    return True


def flow_import():
    clear()
    header("导入网站")
    print(color("  把做好的前端/后端文件夹导入到「我的网站」", "b"))
    print("    纯前端：文件夹里有 index.html 就行")
    print("    前后端：带 package.json / app.py / server.py / main.py 会自动识别后端命令；")
    print("            也可以自己在文件夹里放 后端命令.txt（第一行写启动命令）和 端口.txt")
    print()
    path = choose_folder()
    if not path:
        return
    clear()
    header("导入网站")
    do_import(path)
    pause()


# ----------------------------------------------------------------------------
# 4. 发布网站
# ----------------------------------------------------------------------------
def flow_publish_mine():
    while True:
        clear()
        header("发布网站")
        items = []
        if os.path.isdir(APP.MY_SITES_DIR):
            for n in sorted(os.listdir(APP.MY_SITES_DIR)):
                d = os.path.join(APP.MY_SITES_DIR, n)
                if n.startswith(".") or not os.path.isdir(d):
                    continue
                if os.path.isfile(os.path.join(d, "index.html")) or os.path.isfile(os.path.join(d, "后端命令.txt")):
                    items.append((n, d))
        print(color("  「我的网站」里的项目：", "b"))
        print()
        if not items:
            print(color("    还没有项目。去主菜单 5「导入网站」导入一个，或者搜成品库一键导入。", "d"))
            pause()
            return
        for i, (n, d) in enumerate(items, 1):
            tag = "前后端" if os.path.isfile(os.path.join(d, "后端命令.txt")) else "静态前端"
            print("  %2d) %s  %s" % (i, color(n, "b"), color("· " + tag, "d")))
        print("   0) 返回")
        print()
        c = ask("  选择要发布的编号 > ").strip()
        if c in ("0", "", "q"):
            return
        if c.isdigit() and 1 <= int(c) <= len(items):
            name, d = items[int(c) - 1]
            clear(); header("发布 · " + name)
            publish_dir(d)
            pause("  按回车停止发布并返回…")


# ----------------------------------------------------------------------------
# 6. 时区与设置
# ----------------------------------------------------------------------------
def flow_settings():
    while True:
        clear()
        header("时区与设置")
        print("  当前时区：" + color(时钟.label(tz()), "b") + "    现在：" + 时钟.fmt_full(tz()))
        print("  当前昵称：" + color(CFG.get("nickname") or "主人", "b"))
        print("  聊天室密码：" + color(APP.chat_password(), "y"))
        print()
        print("  1) 切换时区（两方各自选，时间校验码、搜索收录时间都跟着走）")
        print("  2) 修改我的昵称")
        print("  3) 修改密码聊天室的访问密码")
        print("  4) 中继服务器（多台电脑互相搜，填一次就自动登记）")
        print("  0) 返回")
        print()
        c = ask("  选择 > ").strip()
        if c == "1":
            clear(); header("时区设置")
            choose_timezone()
        elif c == "2":
            v = ask("  新昵称（最多 12 字）> ").strip()[:12]
            if v:
                APP.save_config(nickname=v)
                print(color("  ✓ 已保存", "g"))
                time.sleep(0.7)
        elif c == "3":
            v = ask("  新的聊天室密码 > ").strip()
            if v:
                APP.save_config(chat_password=v)
                print(color("  ✓ 已保存（下次打开密码聊天室生效）", "g"))
                time.sleep(0.9)
        elif c == "4":
            clear(); header("中继服务器")
            print("  当前中继：" + color(节点.relay_url() or "没设置", "b"))
            print(color("  填了中继后：本机打开内网穿透会自动登记；搜索时自动拉全网节点。", "d"))
            v = ask("  中继地址（例如 https://xxx.serv00.net；输 off 关掉；直接回车不改）> ").strip()
            if v:
                if v.lower() in ("off", "关", "关闭", "none"):
                    APP.save_config(relay_url="")
                    print(color("  ✓ 已关掉中继", "g"))
                else:
                    url = 节点.normalize_url(v)
                    if url:
                        APP.save_config(relay_url=url)
                        节点.sync_relay(force=True)
                        print(color("  ✓ 已保存：" + url + " · " + 节点.relay_status(), "g"))
                    else:
                        print(color("  ❌ 看不懂这个地址，要 http(s):// 开头", "r"))
                time.sleep(1.2)
        elif c in ("0", "", "q"):
            return


# ----------------------------------------------------------------------------
# 主菜单
# ----------------------------------------------------------------------------
def flow_mobile_search():
    """手机版网页搜索页：确保本地服务 + 公网隧道在跑，给出手机能打开的网址"""
    clear()
    header("手机搜索页")
    try:
        code = 节点.ensure_code()
    except Exception:
        code = ""
    url = ensure_tunnel()
    local = SRV.local_url() if SRV is not None else ""
    print("  手机浏览器打开下面网址就能搜索（本机 + 已添加节点 + 中继）：")
    print()
    if local:
        print("   " + color(local + "/_search-app", "b") + color("   （本机可开）", "d"))
    if url and not url.startswith("http://127.0.0.1"):
        link = url.rstrip("/") + "/_search-app"
        print("   " + color(link, "b") + color("   （公网，手机用这个）", "d"))
        copy_clip(link)
        print(color("   已复制到剪贴板", "d"))
        print()
        print(color("  分享给别的电脑的节点串：%s@%s" % (code, url), "d"))
    else:
        print(color("  公网通道没连上，先在本机用；稍后再试", "y"))
    print(color("  页面里能看到本机节点编码和分享链接；中继地址在电脑终端用 /relay 改。", "d"))
    pause()


def menu_loop():
    items = [
        "1  私密双向聊天    两方选时区 · 时间校验码互验 · 一对一聊天/传文件",
        "2  密码聊天室      多人公网聊天室（密码 %s）" % APP.chat_password(),
        "3  搜索引擎        找本机软件 + 多节点远程搜 / 开共享节点",
        "4  发布网站        把「我的网站」里的项目发到公网",
        "5  导入网站        导入前端/后端文件夹",
        "6  时区与设置      切时区 / 改昵称 / 改密码",
        "7  手机搜索页      手机浏览器搜本机 + 多节点（走公网隧道）",
        "0  退出",
    ]
    while True:
        i = pick(items, "", "↑↓ 选择 · 回车确认 · 数字键也可以 · Esc 退出")
        if i is None or i == 7:
            return
        if i == 0:
            flow_private()
        elif i == 1:
            flow_chatroom()
        elif i == 2:
            flow_search()
        elif i == 3:
            flow_publish_mine()
        elif i == 4:
            flow_import()
        elif i == 5:
            flow_settings()
        elif i == 6:
            flow_mobile_search()


def cleanup():
    global TUN
    if TUN is not None:
        try:
            TUN.stop()
        except Exception:
            pass
    try:
        APP.stop_backend()
    except Exception:
        pass


def _enable_windows_ansi():
    """Windows 10+ 控制台默认不开 ANSI 颜色/清屏，打开 VT 处理；Mac 不用管"""
    if os.name != "nt":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            k.SetConsoleMode(h, mode.value | 0x0004)
    except Exception:
        pass


def main():
    _enable_windows_ansi()
    first_run = (not os.path.isfile(APP.CONFIG_FILE)) or (not 时钟.valid_tz(CFG.get("timezone")))
    if first_run:
        clear()
        print()
        print("  ╭──────────────────────────────────────────────────────╮")
        print("  │        欢迎使用 便携终端系统 v2.0                     │")
        print("  │  先选你所在的时区，系统会按正常时间走                 │")
        print("  ╰──────────────────────────────────────────────────────╯")
        print()
        choose_timezone()
    try:
        节点.ensure_code()   # 首次启动自动分配本机节点编码，存进 配置.json
    except Exception:
        pass
    try:
        menu_loop()
    except (KeyboardInterrupt, EOFError):
        pass
    cleanup()
    print()
    print(color("  已退出，公网隧道已关闭。", "d"))
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)