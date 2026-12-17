# -*- coding: utf-8 -*-
"""
时钟系统：时区选择、正常时间显示、基于时间的 6 位校验码
校验码每 5 分钟自动刷新，验证时接受「当前时段」和「上一个时段」（最多 10 分钟宽限）
"""

import time
import hmac
import hashlib
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

SLOT = 300  # 校验码时段长度（秒）

# (IANA 时区, 中文名, 代表城市)
TIMEZONES = [
    ("Asia/Shanghai",      "北京时间",   "北京 / 上海 / 济南"),
    ("Asia/Hong_Kong",     "香港时间",   "香港"),
    ("Asia/Taipei",        "台北时间",   "台北"),
    ("Asia/Tokyo",         "日本时间",   "东京"),
    ("Asia/Seoul",         "韩国时间",   "首尔"),
    ("Asia/Singapore",     "新加坡时间", "新加坡"),
    ("Asia/Bangkok",       "泰国时间",   "曼谷"),
    ("Asia/Kolkata",       "印度时间",   "新德里"),
    ("Asia/Dubai",         "迪拜时间",   "迪拜"),
    ("Europe/Moscow",      "莫斯科时间", "莫斯科"),
    ("Europe/Berlin",      "德国时间",   "柏林"),
    ("Europe/Paris",       "法国时间",   "巴黎"),
    ("Europe/London",      "英国时间",   "伦敦"),
    ("America/New_York",   "纽约时间",   "纽约 / 华盛顿"),
    ("America/Chicago",    "芝加哥时间", "芝加哥"),
    ("America/Los_Angeles", "洛杉矶时间", "洛杉矶 / 旧金山"),
    ("America/Sao_Paulo",  "圣保罗时间", "圣保罗"),
    ("Australia/Sydney",   "悉尼时间",   "悉尼 / 堪培拉"),
    ("Pacific/Auckland",   "奥克兰时间", "奥克兰 / 惠灵顿"),
    ("UTC",                "世界标准时间", "UTC"),
]

TZ_IDS = [t[0] for t in TIMEZONES]
_WEEK = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

_FALLBACK_OFFSET = {
    "Asia/Shanghai": 8, "Asia/Hong_Kong": 8, "Asia/Taipei": 8, "Asia/Tokyo": 9,
    "Asia/Seoul": 9, "Asia/Singapore": 8, "Asia/Bangkok": 7, "Asia/Kolkata": 5.5,
    "Asia/Dubai": 4, "Europe/Moscow": 3, "Europe/Berlin": 1, "Europe/Paris": 1,
    "Europe/London": 0, "America/New_York": -5, "America/Chicago": -6,
    "America/Los_Angeles": -8, "America/Sao_Paulo": -3, "Australia/Sydney": 10,
    "Pacific/Auckland": 12, "UTC": 0,
}


def tz_of(name):
    """拿到 tzinfo；非法/未知时退回 UTC"""
    if ZoneInfo is None:
        return timezone.utc
    try:
        return ZoneInfo(name or "UTC")
    except Exception:
        return timezone.utc


def valid_tz(name):
    return bool(name) and (name in TZ_IDS or _zone_loads(name))


def _zone_loads(name):
    if ZoneInfo is None:
        return False
    try:
        ZoneInfo(name)
        return True
    except Exception:
        return False


def now(name="Asia/Shanghai"):
    return datetime.fromtimestamp(time.time(), tz_of(name))


def now_ts_in(name, ts=None):
    return datetime.fromtimestamp(time.time() if ts is None else ts, tz_of(name))


def label(name):
    """'北京时间 (UTC+8)'"""
    for tid, cn, city in TIMEZONES:
        if tid == name:
            return "%s (%s)" % (cn, offset_str(name))
    return "%s (%s)" % (name, offset_str(name))


def cn_name(name):
    for tid, cn, city in TIMEZONES:
        if tid == name:
            return cn
    return name


def offset_str(name, ts=None):
    dt = now_ts_in(name, ts)
    off = dt.utcoffset() or timezone.utc.utcoffset(dt)
    total = int(off.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    h, m = total // 3600, (total % 3600) // 60
    return "UTC%s%d" % (sign, h) if m == 0 else "UTC%s%d:%02d" % (sign, h, m)


def fmt_time(name, ts=None):
    """2026-12-16 22:05:33"""
    return now_ts_in(name, ts).strftime("%Y-%m-%d %H:%M:%S")


def fmt_clock(name, ts=None):
    """22:05:33"""
    return now_ts_in(name, ts).strftime("%H:%M:%S")


def fmt_full(name, ts=None):
    """2026-12-16 22:05:33 星期三"""
    d = now_ts_in(name, ts)
    return "%s %s" % (d.strftime("%Y-%m-%d %H:%M:%S"), _WEEK[d.weekday()])


def fmt_short(name, ts=None):
    """12-16 22:05"""
    return now_ts_in(name, ts).strftime("%m-%d %H:%M")


def fmt_hm(name, ts=None):
    """22:05"""
    return now_ts_in(name, ts).strftime("%H:%M")


# ----------------------------------------------------------------------------
# 时间校验码
# ----------------------------------------------------------------------------
def slot_of(ts=None):
    return int((time.time() if ts is None else ts) // SLOT)


def code_left(ts=None):
    """当前时段还剩多少秒"""
    t = time.time() if ts is None else ts
    return int(SLOT - (int(t) % SLOT))


def make_code(secret, role, slot):
    """secret: bytes；role: 'H'(主人码) / 'G'(访客码)；slot: 时段号 -> 6 位数字"""
    key = secret if isinstance(secret, (bytes, bytearray)) else str(secret).encode("utf-8")
    msg = ("%s:%d" % (role, slot)).encode("ascii")
    digest = hmac.new(key, msg, hashlib.sha256).digest()
    return "%06d" % (int.from_bytes(digest[:4], "big") % 1000000)


def host_code(secret, ts=None):
    return make_code(secret, "H", slot_of(ts))


def guest_code(secret, ts=None):
    return make_code(secret, "G", slot_of(ts))


def verify_code(secret, role, code, ts=None):
    """校验 6 位码：接受当前时段与上一时段"""
    s = str(code or "").strip().replace(" ", "")
    if len(s) != 6 or not s.isdigit():
        return False
    cur = slot_of(ts)
    for slot in (cur, cur - 1):
        if hmac.compare_digest(s, make_code(secret, role, slot)):
            return True
    return False