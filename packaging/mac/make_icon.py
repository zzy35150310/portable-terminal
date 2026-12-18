#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 macOS 应用图标 AppIcon.icns（只用标准库 + 系统自带的 sips / iconutil）。

用法：python3 make_icon.py 输出.icns
图案：蓝色圆角方块 + 白色终端窗口 + 三个小圆点 + 蓝色 >_ 提示符。
"""
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

SIZE = 1024


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def sdf_round_rect(x, y, cx, cy, hw, hh, r):
    dx = abs(x - cx) - hw + r
    dy = abs(y - cy) - hh + r
    return min(max(dx, dy), 0.0) + math.hypot(max(dx, 0.0), max(dy, 0.0)) - r


def sdf_segment(x, y, x1, y1, x2, y2):
    vx, vy = x2 - x1, y2 - y1
    wx, wy = x - x1, y - y1
    l2 = vx * vx + vy * vy
    t = clamp((wx * vx + wy * vy) / l2) if l2 else 0.0
    return math.hypot(x - (x1 + t * vx), y - (y1 + t * vy))


def sdf_circle(x, y, cx, cy, r):
    return math.hypot(x - cx, y - cy) - r


def blend(dst, rgb, a):
    if a <= 0:
        return dst
    dr, dg, db, da = dst
    r, g, b = rgb
    na = a + da * (1.0 - a)
    if na <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    nr = (r * a + dr * da * (1.0 - a)) / na
    ng = (g * a + dg * da * (1.0 - a)) / na
    nb = (b * a + db * da * (1.0 - a)) / na
    return (nr, ng, nb, na)


def coverage(d, aa=1.2):
    return clamp(0.5 - d / aa)


def render_master():
    rows = []
    # 预计算固定图形，逐像素合成
    for py in range(SIZE):
        y = py + 0.5
        row = bytearray([0])
        for px in range(SIZE):
            x = px + 0.5
            # 圆角方块底
            a = coverage(sdf_round_rect(x, y, 512, 512, 412, 412, 190))
            if a <= 0:
                row += b"\x00\x00\x00\x00"
                continue
            t = clamp(((x - 100) * 0.35 + (y - 100) * 0.65) / 824.0)
            r0 = 95 + (40 - 95) * t
            g0 = 158 + (88 - 158) * t
            b0 = 255 + (216 - 255) * t
            col = (r0, g0, b0, 1.0)
            # 终端窗口阴影
            sh = coverage(sdf_round_rect(x, y, 512, 530, 286, 270, 78), 18.0)
            col = blend(col, (18, 48, 130), 0.22 * sh)
            # 白色终端窗口
            w = coverage(sdf_round_rect(x, y, 512, 512, 282, 264, 76))
            col = blend(col, (255, 255, 255), w)
            # 三个窗口圆点
            for cx, rgb in ((300, (255, 107, 107)), (356, (255, 196, 84)), (412, (51, 214, 159))):
                d = sdf_circle(x, y, cx, 328, 17)
                col = blend(col, rgb, coverage(d))
            # > 提示符（两段粗线，圆头圆角）
            blue = (47, 102, 216)
            for seg in ((326, 446, 446, 548), (446, 548, 326, 650)):
                d = sdf_segment(x, y, *seg) - 25
                col = blend(col, blue, coverage(d, 1.6))
            # 光标横线
            d = sdf_segment(x, y, 500, 650, 668, 650) - 25
            col = blend(col, (79, 140, 255), coverage(d, 1.6))
            rr, gg, bb, aa = col
            row += bytes((int(round(rr)), int(round(gg)), int(round(bb)), int(round(aa * 255))))
        rows.append(bytes(row))

    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "AppIcon.icns")
    tmp = tempfile.mkdtemp(prefix="pt-icon-")
    try:
        master = os.path.join(tmp, "icon_1024.png")
        with open(master, "wb") as f:
            f.write(render_master())
        iconset = os.path.join(tmp, "AppIcon.iconset")
        os.makedirs(iconset)
        specs = [
            ("icon_16x16.png", 16), ("icon_16x16@2x.png", 32),
            ("icon_32x32.png", 32), ("icon_32x32@2x.png", 64),
            ("icon_128x128.png", 128), ("icon_128x128@2x.png", 256),
            ("icon_256x256.png", 256), ("icon_256x256@2x.png", 512),
            ("icon_512x512.png", 512),
        ]
        for name, size in specs:
            subprocess.run(["sips", "-z", str(size), str(size), master, "--out", os.path.join(iconset, name)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.copyfile(master, os.path.join(iconset, "icon_512x512@2x.png"))
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        subprocess.run(["iconutil", "-c", "icns", iconset, "-o", out], check=True)
        print("ICON", out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
