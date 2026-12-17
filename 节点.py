#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多节点联网搜索 · 节点编码 / 节点清单 / 远程查询
  · 每台电脑首次启动自动分配一个 6 位节点编码（存在 配置.json 的 node_code）
  · 节点清单存在 配置.json 的 search_nodes：[{code, url, name, added}]
  · 分享串格式：编码@网址（例如 K7M2QX@https://xxxx.trycloudflare.com）
  · 节点远程接口（由 服务器.py 提供）：
        GET 网址/_search             → 节点信息（探活）
        GET 网址/_search?q=关键词     → 搜索该节点的索引
只用 Python 标准库。
"""

import json
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

SERVICE = "portable-terminal-search"
RELAY_SERVICE = "portable-terminal-relay"
VERSION = 1
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"   # 去掉了 0/O/1/I/L，念出来不会混
CODE_LEN = 6
DEFAULT_TIMEOUT = 3.0
MAX_RESPONSE = 512 * 1024
CODE_RE = re.compile(r"^[A-Z0-9]{4,12}$")
RELAY_TIMEOUT = 3.0
RELAY_SYNC_EVERY = 20.0     # 同一个中继最多 20 秒拉一次清单，别每敲一个关键词都拉


def _app():
    import 服务器 as APP
    return APP


# ----------------------------------------------------------------------------
# 节点编码
# ----------------------------------------------------------------------------
def gen_code():
    import random
    rnd = random.SystemRandom()
    return "".join(rnd.choice(CODE_ALPHABET) for _ in range(CODE_LEN))


def ensure_code():
    """取本机节点编码；没有或格式不对就生成一个写进 配置.json"""
    app = _app()
    raw = str(app.CONFIG.get("node_code") or "").strip()
    code = raw.upper()
    if not CODE_RE.match(code):
        code = gen_code()
        app.save_config(node_code=code)
    elif raw != code:
        app.save_config(node_code=code)
    return code


def _fallback_code(url):
    """只有网址、节点又还没探到时，用网址算一个稳定的临时编码"""
    return "N%05X" % (zlib.crc32(url.encode("utf-8")) & 0xFFFFF)


# ----------------------------------------------------------------------------
# 地址 / 分享串解析
# ----------------------------------------------------------------------------
def normalize_url(text):
    s = str(text or "").strip().strip('"').strip("'")
    if not s:
        return ""
    if "://" not in s:
        host = s.split("/", 1)[0].lower()
        local = host.startswith(("127.0.0.1", "localhost", "[::1]", "192.168.", "10."))
        s = ("http://" if local else "https://") + s
    try:
        p = urllib.parse.urlparse(s)
    except Exception:
        return ""
    if p.scheme not in ("http", "https") or not p.netloc:
        return ""
    path = p.path.rstrip("/")
    if path.endswith("/_search"):
        path = path[:-len("/_search")]
    return "%s://%s%s" % (p.scheme, p.netloc, path)


def parse_share(text):
    """解析用户输入 -> (编码或None, 网址或None)
    支持：编码@网址 / '编码 网址' / '编码|网址' / 单纯网址 / 单纯编码
    """
    s = str(text or "").strip().strip('"').strip("'")
    if not s:
        return None, None
    m = re.match(r"^([A-Za-z0-9]{4,12})\s*[@|,\s]\s*(\S.*)$", s)
    if m:
        rest = m.group(2).strip()
        if "://" in rest or "." in rest.split("/", 1)[0] or ":" in rest.split("/", 1)[0]:
            url = normalize_url(rest)
            if url:
                return m.group(1).upper(), url
    if "://" in s or ("." in s.split("/", 1)[0] and " " not in s):
        url = normalize_url(s)
        if url:
            return None, url
    up = s.upper()
    if CODE_RE.match(up):
        return up, None
    return None, None


# ----------------------------------------------------------------------------
# 远程查询
# ----------------------------------------------------------------------------
def _friendly_error(e):
    if isinstance(e, urllib.error.HTTPError):
        return "HTTP %d" % e.code
    if isinstance(e, (socket.timeout, TimeoutError)):
        return "超时"
    if isinstance(e, urllib.error.URLError):
        r = e.reason
        if isinstance(r, (socket.timeout, TimeoutError)):
            return "超时"
        txt = str(r)
        if "timed out" in txt.lower():
            return "超时"
        if "refused" in txt.lower():
            return "连不上"
        return "连不上（%s）" % txt[:40]
    txt = str(e)
    if "timed out" in txt.lower():
        return "超时"
    return txt[:60] or e.__class__.__name__


def _http_json(url, timeout):
    req = urllib.request.Request(url, headers={
        "User-Agent": "PortableTerminal-Node/2.0",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("节点响应过大")
    data = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(data, dict) or data.get("service") != SERVICE:
        raise ValueError("这个网址不是搜索节点")
    return data


def node_info(url, timeout=DEFAULT_TIMEOUT):
    """探活：GET 网址/_search，返回节点信息 dict；失败抛异常"""
    return _http_json(normalize_url(url).rstrip("/") + "/_search", timeout)


def check_self(url, timeout=DEFAULT_TIMEOUT):
    """自检：返回 (ok, 说明)"""
    try:
        info = node_info(url, timeout)
        return True, "节点 %s 在线，索引 %s 个" % (info.get("code") or "?", info.get("count", "?"))
    except Exception as e:
        return False, _friendly_error(e)


def _clean_entry(raw, node):
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    try:
        added = float(raw.get("added") or 0)
    except (TypeError, ValueError):
        added = 0.0
    try:
        score = float(raw.get("score") or 0)
    except (TypeError, ValueError):
        score = 0.0
    tags = raw.get("tags") if isinstance(raw.get("tags"), list) else []
    return {
        "id": str(raw.get("id") or name),
        "name": name,
        "emoji": str(raw.get("emoji") or "📦"),
        "desc": str(raw.get("desc") or ""),
        "tags": [str(t) for t in tags][:12],
        "kind": str(raw.get("kind") or ""),
        "source": str(raw.get("source") or "远程"),
        "version": str(raw.get("version") or "1.0"),
        "author": str(raw.get("author") or "未知"),
        "added": added,
        "has_backend": bool(raw.get("has_backend")),
        "_score": score,
        "_node": {
            "code": str(node.get("code") or ""),
            "url": str(node.get("url") or ""),
            "name": str(node.get("name") or ""),
        },
    }


def fetch_results(url, query, timeout=DEFAULT_TIMEOUT):
    """搜索一个节点 -> (条目列表(已带 _node), 节点信息)"""
    qs = urllib.parse.urlencode({"q": query})
    data = _http_json(normalize_url(url).rstrip("/") + "/_search?" + qs, timeout)
    items = data.get("results") if isinstance(data.get("results"), list) else []
    node = {
        "code": str(data.get("code") or "").upper(),
        "url": normalize_url(url),
        "name": str(data.get("name") or ""),
    }
    entries = []
    for raw in items:
        e = _clean_entry(raw, node)
        if e:
            entries.append(e)
    return entries, data


def _run_parallel(nodes, work, timeout):
    """并发跑 work(i, node)，整体最多等 timeout+0.4 秒；超时的节点记为失败跳过"""
    statuses = [None] * len(nodes)
    lock = threading.Lock()
    threads = []

    def runner(i, node):
        try:
            st = work(i, node)
        except Exception as e:
            st = {"ok": False, "code": node.get("code", ""), "name": node.get("name") or node.get("code", ""),
                  "count": 0, "error": _friendly_error(e)}
        if st is not None and statuses[i] is None:
            statuses[i] = st

    for i, node in enumerate(nodes):
        t = threading.Thread(target=runner, args=(i, node), daemon=True)
        t.start()
        threads.append(t)
    deadline = time.time() + timeout + 0.4
    for t in threads:
        t.join(max(0.0, deadline - time.time()))
    for i, node in enumerate(nodes):
        if statuses[i] is None:
            statuses[i] = {"ok": False, "code": node.get("code", ""), "name": node.get("name") or node.get("code", ""),
                           "count": 0, "error": "超时"}
    return statuses


def query_nodes(nodes, query, timeout=DEFAULT_TIMEOUT):
    """并发查多个节点，汇总结果。返回 (合并后的条目列表, 每个节点的状态列表)
    连不上 / 超时的节点记 ok=False，不抛异常、不拖住其它节点。
    """
    nodes = [n for n in (nodes or []) if isinstance(n, dict) and n.get("url")]
    collected = []
    lock = threading.Lock()

    def work(i, node):
        t0 = time.time()
        try:
            entries, info = fetch_results(node["url"], query, timeout)
            code = str(info.get("code") or node.get("code") or "").upper()
            name = str(info.get("name") or node.get("name") or code)
            merged = dict(node, code=code, name=name)
            fixed = []
            for e in entries:
                c = dict(e)
                c["_node"] = {"code": code, "url": node["url"], "name": name}
                fixed.append(c)
            with lock:
                collected.extend(fixed)
            return {"ok": True, "code": code, "name": name, "count": len(fixed),
                    "ms": int((time.time() - t0) * 1000), "error": ""}
        except Exception as e:
            return {"ok": False, "code": node.get("code", ""), "name": node.get("name") or node.get("code", ""),
                    "count": 0, "ms": int((time.time() - t0) * 1000), "error": _friendly_error(e)}

    statuses = _run_parallel(nodes, work, timeout)
    collected.sort(key=lambda x: (-float(x.get("_score") or 0), -float(x.get("added") or 0), str(x.get("name") or "")))
    return collected, statuses


def test_nodes(nodes, timeout=DEFAULT_TIMEOUT):
    """并发探活所有节点，返回状态列表"""
    nodes = [n for n in (nodes or []) if isinstance(n, dict) and n.get("url")]

    def work(i, node):
        t0 = time.time()
        try:
            info = node_info(node["url"], timeout)
            return {"ok": True,
                    "code": str(info.get("code") or node.get("code") or "").upper(),
                    "name": str(info.get("name") or node.get("name") or ""),
                    "count": int(info.get("count") or 0),
                    "ms": int((time.time() - t0) * 1000), "error": ""}
        except Exception as e:
            return {"ok": False, "code": node.get("code", ""), "name": node.get("name") or node.get("code", ""),
                    "count": 0, "ms": int((time.time() - t0) * 1000), "error": _friendly_error(e)}

    return _run_parallel(nodes, work, timeout)


# ----------------------------------------------------------------------------
# 节点清单（存在 配置.json 的 search_nodes）
# ----------------------------------------------------------------------------
def list_nodes():
    app = _app()
    raw = app.CONFIG.get("search_nodes")
    out = []
    seen = set()
    if isinstance(raw, list):
        for n in raw:
            if not isinstance(n, dict):
                continue
            url = normalize_url(n.get("url"))
            if not url:
                continue
            code = str(n.get("code") or "").strip().upper()
            if not CODE_RE.match(code):
                code = _fallback_code(url)
            if code in seen or url in seen:
                continue
            seen.add(code)
            seen.add(url)
            try:
                added = float(n.get("added") or 0)
            except (TypeError, ValueError):
                added = 0.0
            out.append({"code": code, "url": url, "name": str(n.get("name") or ""), "added": added,
                        "from": str(n.get("from") or "")})
    return out


def _save_nodes(nodes):
    app = _app()
    app.save_config(search_nodes=nodes)
    return nodes


def add_node(text, timeout=DEFAULT_TIMEOUT):
    """添加 / 更新一个节点。返回 (ok, node或None, 提示文字)
    支持：编码@网址（直接存；顺便探活拿名字）、网址（先探活，自动认出编码）、已保存的纯编码
    """
    code, url = parse_share(text)
    if not code and not url:
        return False, None, "看不懂这个地址，格式：编码@网址（例如 K7M2QX@https://xxx.trycloudflare.com）或一个网址"
    nodes = list_nodes()
    if not url:
        for n in nodes:
            if n["code"] == code:
                return True, n, "节点 %s 已在清单里：%s" % (n["code"], n["url"])
        return False, None, "清单里没有编码 %s，请粘贴「编码@网址」或完整网址" % code

    info = None
    try:
        info = node_info(url, timeout)
    except Exception as e:
        if not code:
            return False, None, "连不上这个节点（%s）；网址没错的话，可以写成「编码@网址」先存起来" % _friendly_error(e)

    real_code = str((info or {}).get("code") or code or "").strip().upper()
    if not CODE_RE.match(real_code):
        real_code = _fallback_code(url)
    name = str((info or {}).get("name") or "").strip()
    if not name:
        for n in nodes:
            if n["code"] == real_code or n["url"] == url:
                name = n.get("name") or ""
                break
    name = name or real_code

    kept = [n for n in nodes if n["code"] != real_code and n["url"] != url]
    entry = {"code": real_code, "url": url, "name": name, "added": time.time()}
    kept.append(entry)
    _save_nodes(kept)
    if info is None:
        return True, entry, "已保存节点 %s（%s），但现在连不上，搜索时会自动跳过" % (real_code, url)
    return True, entry, "已添加节点 %s（%s）→ %s" % (real_code, name, url)


def remove_node(key):
    """按编码或清单编号（从 1 开始）删节点。返回 (ok, 提示文字)"""
    nodes = list_nodes()
    k = str(key or "").strip()
    if not k:
        return False, "没填要删的编号或编码"
    target = None
    if k.isdigit():
        i = int(k)
        if 1 <= i <= len(nodes):
            target = nodes[i - 1]
    if target is None:
        for n in nodes:
            if n["code"] == k.upper() or n["url"] == normalize_url(k):
                target = n
                break
    if target is None:
        return False, "清单里没有找到：%s" % k
    _save_nodes([n for n in nodes if n is not target])
    return True, "已删除节点 %s（%s）" % (target["code"], target["url"])


# ----------------------------------------------------------------------------
# 中继服务器（serv00）：自动登记本机网址 + 拉取全网节点清单
# ----------------------------------------------------------------------------
_relay_cache = {"at": 0.0, "ok": False, "msg": "还没同步过", "count": 0}


def relay_url():
    app = _app()
    return normalize_url(app.CONFIG.get("relay_url"))


def _relay_call(method, path, payload=None, timeout=RELAY_TIMEOUT):
    """调中继接口 -> dict。地址/口令都从 配置.json 取"""
    base = relay_url()
    if not base:
        raise ValueError("还没设置中继地址")
    headers = {"User-Agent": "PortableTerminal-Node/2.0", "Accept": "application/json"}
    token = str(_app().CONFIG.get("relay_token") or "").strip()
    if token:
        headers["X-Relay-Token"] = token
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(base.rstrip("/") + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("中继响应过大")
    got = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(got, dict) or got.get("service") != RELAY_SERVICE:
        raise ValueError("这个地址不是中继服务器")
    if not got.get("ok"):
        raise ValueError(str(got.get("error") or "中继返回失败"))
    return got


def relay_register(url=None, timeout=RELAY_TIMEOUT):
    """把本机的穿透网址登记到中继。返回 (ok, 提示文字)
    编码是主键：隧道重开、网址变了再登记一次就是更新地址。
    """
    if not relay_url():
        return False, "还没设置中继地址（搜索页输 /relay 网址）"
    url = normalize_url(url) if url else ""
    if not url:
        return False, "没有穿透网址可登记"
    code = ensure_code()
    name = str(_app().CONFIG.get("nickname") or "主人")
    try:
        got = _relay_call("POST", "/register", {"code": code, "url": url, "name": name}, timeout)
    except Exception as e:
        return False, "中继没登记上（%s）" % _friendly_error(e)
    real = str(got.get("code") or code).strip().upper()
    if real != code and CODE_RE.match(real):
        _app().save_config(node_code=real)
    return True, "已登记到中继，节点编码 %s" % real


def relay_nodes(max_age=0, timeout=RELAY_TIMEOUT):
    """从中继拉节点清单 -> [{code,url,name,updated}]"""
    got = _relay_call("GET", "/nodes?max_age=%d" % int(max_age or 0), timeout=timeout)
    out = []
    for n in got.get("nodes") or []:
        if not isinstance(n, dict):
            continue
        url = normalize_url(n.get("url"))
        code = str(n.get("code") or "").strip().upper()
        if not url or not CODE_RE.match(code):
            continue
        out.append({"code": code, "url": url,
                    "name": str(n.get("name") or code),
                    "updated": float(n.get("updated") or 0)})
    return out


def relay_search(query, timeout=RELAY_TIMEOUT + 2.0):
    """让中继代为并发查所有节点 -> (条目列表, 节点状态列表)
    客户端连不上节点网址（但能连中继）时用这条路。
    """
    qs = urllib.parse.urlencode({"q": query})
    got = _relay_call("GET", "/search?" + qs, timeout=timeout)
    entries = []
    for raw in got.get("results") or []:
        node = raw.get("_node") if isinstance(raw.get("_node"), dict) else {}
        e = _clean_entry(raw, node)
        if e:
            entries.append(e)
    statuses = []
    for st in got.get("nodes") or []:
        if not isinstance(st, dict):
            continue
        statuses.append({"ok": bool(st.get("ok")), "code": str(st.get("code") or ""),
                         "name": str(st.get("name") or ""), "count": int(st.get("count") or 0),
                         "ms": int(st.get("ms") or 0), "error": str(st.get("error") or "")})
    return entries, statuses


def sync_relay(force=False, timeout=RELAY_TIMEOUT):
    """拉中继清单并合并进 配置.json 的 search_nodes（标 from=relay，本机/手填的不动）。
    返回 (ok, 说明, 同步到的节点数)。没配中继就什么都不做，不联网。
    """
    base = relay_url()
    if not base:
        return False, "没设置中继", 0
    now = time.time()
    if not force and now - _relay_cache["at"] < RELAY_SYNC_EVERY:
        return _relay_cache["ok"], _relay_cache["msg"], _relay_cache["count"]
    try:
        remote = relay_nodes(timeout=timeout)
    except Exception as e:
        msg = "中继没连上（%s）" % _friendly_error(e)
        _relay_cache.update({"at": now, "ok": False, "msg": msg, "count": 0})
        return False, msg, 0

    mine = ensure_code()
    kept = [n for n in list_nodes() if n.get("from") != "relay"]
    seen = set()
    for n in kept:
        seen.add(n["code"])
        seen.add(n["url"])
    added = 0
    for n in remote:
        if n["code"] == mine or n["code"] in seen or n["url"] in seen:
            continue
        seen.add(n["code"])
        seen.add(n["url"])
        kept.append({"code": n["code"], "url": n["url"], "name": n["name"],
                     "added": n["updated"] or now, "from": "relay"})
        added += 1
    _save_nodes(kept)
    msg = "中继上 %d 个节点，同步到 %d 个" % (len(remote), added)
    _relay_cache.update({"at": now, "ok": True, "msg": msg, "count": added})
    return True, msg, added


def relay_status():
    """给界面显示的一行状态"""
    base = relay_url()
    if not base:
        return "中继未设置（/relay 网址 可填）"
    if not _relay_cache["at"]:
        return "中继 %s（还没同步）" % base
    return "中继 %s · %s" % (base, _relay_cache["msg"])

