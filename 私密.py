# -*- coding: utf-8 -*-
"""
私密双向聊天：房间状态 + 相互校验码
流程：
  waiting_guest  主人建好房间，终端显示「主人校验码」（每5分钟刷新）
  waiting_host   访客在页面选时区 -> 看到自己的正常时间 -> 输入主人校验码通过后
                 页面显示「访客校验码」，等主人在终端输入确认
  active         双向校验完成，进入一对一双向聊天（文字 + 文件）
  closed         对话结束
"""

import time
import secrets
import threading

import 时钟


def clean_text(s, n=12):
    s = str(s or "").replace("\r", " ").replace("\n", " ").replace("\t", " ").strip()
    return s[:n] or "访客"


class PrivateRoom(object):
    def __init__(self, host_name, host_tz):
        self.id = secrets.token_hex(3)          # 6 位房间号
        self.secret = secrets.token_bytes(16)   # 校验码密钥
        self.host_name = clean_text(host_name, 12)
        self.host_tz = host_tz if 时钟.valid_tz(host_tz) else "Asia/Shanghai"
        self.host_token = secrets.token_hex(16)

        self.guest_name = None
        self.guest_tz = None
        self.guest_token = None

        self.status = "waiting_guest"
        self.created = time.time()
        self.activated = None
        self.closed_at = None

        self.last_seen = {"host": time.time(), "guest": 0.0}
        self.guest_tries = []   # 访客输错主人码的时间
        self.host_tries = []    # 主人输错访客码的时间

        self.msgs = []
        self.next_id = 1
        self.cond = threading.Condition()

    # ---------- 校验码 ----------
    def host_code(self, ts=None):
        return 时钟.host_code(self.secret, ts)

    def guest_code(self, ts=None):
        return 时钟.guest_code(self.secret, ts)

    def code_left(self):
        return 时钟.code_left()

    def _rate_ok(self, tries):
        now = time.time()
        tries[:] = [t for t in tries if now - t < 300]
        return len(tries) < 12

    # ---------- 状态流转 ----------
    def join(self, code, tz, name):
        """访客通过主人校验码进入，生成访客校验码"""
        with self.cond:
            if self.status != "waiting_guest":
                return False, "这个房间已经有人进入过了"
            if not self._rate_ok(self.guest_tries):
                return False, "输错次数太多，请等几分钟再试"
            self.guest_tries.append(time.time())
            if not 时钟.verify_code(self.secret, "H", code):
                return False, "主人校验码不对（或已过期，让主人看最新的一组）"
            self.guest_token = secrets.token_hex(16)
            self.guest_name = clean_text(name, 12)
            self.guest_tz = tz if 时钟.valid_tz(tz) else "Asia/Shanghai"
            self.last_seen["guest"] = time.time()
            self.status = "waiting_host"
            self.cond.notify_all()
            return True, self.guest_token

    def host_confirm(self, code):
        """主人输入访客校验码，完成双向校验"""
        with self.cond:
            if self.status == "active":
                return True, "已激活"
            if self.status != "waiting_host":
                return False, "还没有访客通过校验"
            if not self._rate_ok(self.host_tries):
                return False, "输错次数太多，请等几分钟再试"
            self.host_tries.append(time.time())
            if not 时钟.verify_code(self.secret, "G", code):
                return False, "访客校验码不对（或已过期，看对方页面最新的一组）"
            self.status = "active"
            self.activated = time.time()
            self.cond.notify_all()
            return True, "双向校验完成"

    def close(self):
        with self.cond:
            if self.status != "closed":
                self.status = "closed"
                self.closed_at = time.time()
            self.cond.notify_all()

    def touch(self, role):
        self.last_seen[role] = time.time()

    def other_online(self, role):
        other = "guest" if role == "host" else "host"
        return (time.time() - self.last_seen.get(other, 0)) < 45

    # ---------- 消息 ----------
    def add_msg(self, msg):
        with self.cond:
            msg["id"] = self.next_id
            self.next_id += 1
            msg["ts"] = time.time()
            self.msgs.append(msg)
            if len(self.msgs) > 500:
                del self.msgs[:100]
            self.cond.notify_all()
            return msg

    def wait_msgs(self, since, timeout):
        deadline = time.time() + timeout
        with self.cond:
            while True:
                if since <= 0:
                    return self.msgs[-200:], self.status
                new = [m for m in self.msgs if m["id"] > since]
                if new or self.status == "closed":
                    return new, self.status
                left = deadline - time.time()
                if left <= 0:
                    return [], self.status
                self.cond.wait(min(left, 0.8))

    # ---------- 给页面用的快照 ----------
    def snapshot(self, role=None):
        now = time.time()
        d = {
            "ok": True,
            "rid": self.id,
            "status": self.status,
            "server_now": now,
            "code_left": self.code_left(),
            "host_name": self.host_name,
            "host_tz": self.host_tz,
            "host_tz_label": 时钟.label(self.host_tz),
            "guest_joined": self.guest_name is not None,
        }
        if self.guest_name:
            d.update({
                "guest_name": self.guest_name,
                "guest_tz": self.guest_tz,
                "guest_tz_label": 时钟.label(self.guest_tz),
            })
        if role == "guest":
            d.update({
                "role": "guest",
                "my_name": self.guest_name,
                "my_tz": self.guest_tz,
                "my_tz_label": 时钟.label(self.guest_tz),
                "other_name": self.host_name,
                "other_tz": self.host_tz,
                "other_tz_label": 时钟.label(self.host_tz),
                "my_code": self.guest_code(now) if self.status in ("waiting_host", "active") else "",
                "other_online": self.other_online("guest"),
            })
        elif role == "host":
            d.update({
                "role": "host",
                "my_name": self.host_name,
                "my_tz": self.host_tz,
                "my_tz_label": 时钟.label(self.host_tz),
                "other_name": self.guest_name or "访客",
                "other_tz": self.guest_tz or self.host_tz,
                "other_tz_label": 时钟.label(self.guest_tz or self.host_tz),
                "my_code": self.host_code(now),
                "other_code": self.guest_code(now) if self.status in ("waiting_host", "active") else "",
                "other_online": self.other_online("host"),
            })
        return d


# ----------------------------------------------------------------------------
# 房间管理
# ----------------------------------------------------------------------------
ROOMS = {}
ROOMS_LOCK = threading.Lock()


def create_room(host_name, host_tz):
    cleanup()
    room = PrivateRoom(host_name, host_tz)
    with ROOMS_LOCK:
        ROOMS[room.id] = room
    return room


def get_room(rid):
    with ROOMS_LOCK:
        return ROOMS.get(str(rid or ""))


def cleanup():
    now = time.time()
    with ROOMS_LOCK:
        dead = []
        for rid, r in ROOMS.items():
            if r.status == "waiting_guest" and now - r.created > 1800:
                dead.append(rid)
            elif r.status == "closed" and now - (r.closed_at or 0) > 600:
                dead.append(rid)
            elif now - r.created > 6 * 3600:
                dead.append(rid)
        for rid in dead:
            ROOMS.pop(rid, None)