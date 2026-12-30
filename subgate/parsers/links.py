"""单条代理节点链接的解析与生成。

支持的 scheme：ss / ssr / vmess / vless / trojan / hysteria / hysteria2 / tuic /
naive+https / naive+quic / http2 / http / https / socks5。

其中 **``http2://`` 是 naive 的别名**，等价于 ``naive+https://``：解析时一律归一成
``type=naive`` 且 ``tls=true``、``quic=false``。
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from urllib.parse import parse_qs, quote, unquote

from ..models import Node

__all__ = [
    "normalize_type",
    "parse_link",
    "parse_links",
    "node_to_link",
    "TYPE_ALIASES",
]

#: scheme / 内核里的 type 归一化成内部协议名
TYPE_ALIASES = {
    # —— http2 是 naive 的别名（等同 naive+https://）——
    "http2": "naive",
    "naive": "naive",
    "naive+https": "naive",
    "naive+quic": "naive",
    "naive+http": "naive",
    "https2": "naive",
    # —— 常规协议 ——
    "ss": "ss",
    "shadowsocks": "ss",
    "ssr": "ssr",
    "shadowsocksr": "ssr",
    "vmess": "vmess",
    "vless": "vless",
    "trojan": "trojan",
    "trojan-go": "trojan",
    "hysteria": "hysteria",
    "hysteria2": "hysteria2",
    "hy2": "hysteria2",
    "tuic": "tuic",
    "http": "http",
    "https": "http",
    "socks": "socks5",
    "socks5": "socks5",
    "snell": "snell",
}

_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*)://")
_DEFAULT_PORTS = {
    "ss": 8388,
    "ssr": 8388,
    "vmess": 443,
    "vless": 443,
    "trojan": 443,
    "hysteria": 443,
    "hysteria2": 443,
    "tuic": 443,
    "naive": 443,
    "http": 80,
    "socks5": 1080,
}


def normalize_type(raw: str) -> str:
    """把各内核的 scheme / type 归一成内部协议名（含 http2 → naive 别名）。"""
    return TYPE_ALIASES.get((raw or "").strip().lower(), (raw or "").strip().lower())


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #
def _b64_text(value: str) -> str:
    """宽松的 base64 / base64url 解码，失败抛 ValueError。"""
    raw = (value or "").strip().replace("\n", "").replace("\r", "").replace(" ", "")
    if not raw:
        raise ValueError("空内容")
    raw = raw.replace("-", "+").replace("_", "/")
    raw += "=" * (-len(raw) % 4)
    try:
        return base64.b64decode(raw, validate=False).decode("utf-8", "ignore")
    except (binascii.Error, ValueError) as exc:
        raise ValueError("不是合法的 base64: %s" % exc)


def _b64_url_text(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _looks_base64_block(text: str) -> bool:
    compact = re.sub(r"\s+", "", text)
    if not compact or len(compact) < 16:
        return False
    if _SCHEME_RE.match(text.strip()):
        return False
    return bool(re.fullmatch(r"[A-Za-z0-9+/=\-_]+", compact))


def _split_hostport(hostpart: str, default_port: int):
    hostpart = (hostpart or "").strip().strip("/")
    if not hostpart:
        raise ValueError("缺少服务器地址")
    if hostpart.startswith("["):  # IPv6
        end = hostpart.find("]")
        if end < 0:
            raise ValueError("IPv6 地址格式错误: %s" % hostpart)
        server = hostpart[1:end]
        rest = hostpart[end + 1 :]
        port = int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else default_port
    elif hostpart.count(":") == 1:
        server, _, port_raw = hostpart.partition(":")
        port = int(port_raw) if port_raw.isdigit() else default_port
    elif hostpart.count(":") > 1:  # 裸 IPv6
        server, port = hostpart, default_port
    else:
        server, port = hostpart, default_port
    if not server:
        raise ValueError("缺少服务器地址")
    if not (0 < port < 65536):
        raise ValueError("端口非法: %s" % port)
    return server, port


def _bool(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on", "tls", "reality", "xtls")


def _int(value, default=0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _split_uri(body: str):
    """切出 (name, userinfo, hostport, query)，body 是 ``scheme://`` 之后的部分。"""
    name = ""
    if "#" in body:
        body, frag = body.split("#", 1)
        name = unquote(frag).strip()
    query = {}
    if "?" in body:
        body, qs = body.split("?", 1)
        query = {k: v[-1] for k, v in parse_qs(qs, keep_blank_values=True).items()}
    userinfo = ""
    if "@" in body:
        userinfo, hostpart = body.rsplit("@", 1)
        userinfo = unquote(userinfo)
    else:
        hostpart = body
    hostpart = hostpart.split("/", 1)[0]
    return name, userinfo, hostpart, query


def _network_params(params: dict, query: dict) -> None:
    """从 vless / trojan 的 query 里取传输层与 TLS 参数。"""
    network = (query.get("type") or query.get("network") or "tcp").lower()
    params["network"] = network
    if network in ("ws", "httpupgrade", "http"):
        raw_path = query.get("path") or "/"
        params["ws_path"] = unquote(raw_path)
        host = query.get("host") or query.get("sni") or ""
        params["ws_host"] = unquote(host) if host else ""
    elif network == "grpc":
        params["grpc_service"] = query.get("serviceName") or query.get("servicename") or ""
    elif network in ("h2", "http/2"):
        params["ws_path"] = unquote(query.get("path") or "/")
        params["ws_host"] = unquote(query.get("host") or "")
    alpn = query.get("alpn")
    if alpn:
        params["alpn"] = [p.strip() for p in unquote(alpn).split(",") if p.strip()]
    params["fingerprint"] = query.get("fp") or query.get("fingerprint") or ""
    if query.get("allowInsecure") or query.get("insecure"):
        params["skip_cert_verify"] = _bool(query.get("allowInsecure") or query.get("insecure"))


# --------------------------------------------------------------------------- #
# 具体协议解析
# --------------------------------------------------------------------------- #
def _parse_ss(body: str) -> Node:
    head = body.split("#", 1)[0]
    if "@" in head.split("?", 1)[0]:
        name, userinfo, hostpart, query = _split_uri(body)
        if ":" not in userinfo:  # SIP002：userinfo 是 base64(method:password)
            userinfo = _b64_text(userinfo)
        if ":" not in userinfo:
            raise ValueError("ss 用户信息格式错误")
        method, password = userinfo.split(":", 1)
    else:  # 旧式：整段 base64(method:password@host:port)
        name = unquote(body.split("#", 1)[1]).strip() if "#" in body else ""
        query = {}
        if "?" in head:
            query = {
                k: v[-1]
                for k, v in parse_qs(head.split("?", 1)[1], keep_blank_values=True).items()
            }
        decoded = _b64_text(head.split("?", 1)[0])
        if "@" not in decoded:
            raise ValueError("ss 链接缺少 @ 分隔")
        userinfo, hostpart = decoded.rsplit("@", 1)
        method, _, password = userinfo.partition(":")
    server, port = _split_hostport(hostpart, _DEFAULT_PORTS["ss"])
    params = {"cipher": method, "password": password}
    plugin = query.get("plugin")
    if plugin:
        chunks = unquote(plugin).split(";")
        params["plugin"] = chunks[0]
        opts = {}
        for chunk in chunks[1:]:
            if "=" in chunk:
                k, v = chunk.split("=", 1)
                opts[k] = v
            elif chunk:
                opts[chunk] = True
        if opts:
            params["plugin_opts"] = opts
    return Node("ss", name or "", server, port, params)


def _parse_ssr(body: str) -> Node:
    decoded = _b64_text(unquote(body.split("#", 1)[0]))
    main, _, qs = decoded.partition("/?")
    main = main.rstrip("/")
    parts = main.rsplit(":", 5)
    if len(parts) < 6:
        raise ValueError("ssr 链接字段不足")
    host, port_raw, protocol, method, obfs, pass_b64 = parts
    query = {k: v[-1] for k, v in parse_qs(qs, keep_blank_values=True).items()}
    name = ""
    if query.get("remarks"):
        try:
            name = _b64_text(query["remarks"])
        except ValueError:
            name = ""
    params = {
        "cipher": method,
        "password": _b64_text(pass_b64),
        "protocol": protocol,
        "obfs": obfs,
    }
    for key, target in (("protoparam", "protocol_param"), ("obfsparam", "obfs_param")):
        if query.get(key):
            try:
                params[target] = _b64_text(query[key])
            except ValueError:
                params[target] = ""
    server, port = _split_hostport("%s:%s" % (host, port_raw), _DEFAULT_PORTS["ssr"])
    return Node("ssr", name, server, port, params)


def _parse_vmess(body: str) -> Node:
    text = _b64_text(unquote(body.split("#", 1)[0]))
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("vmess 链接不是合法 JSON")
    if not isinstance(data, dict):
        raise ValueError("vmess 链接内容不是对象")
    server, port = _split_hostport(
        "%s:%s" % (str(data.get("add", "")).strip(), str(data.get("port", "")).strip()),
        _DEFAULT_PORTS["vmess"],
    )
    network = (data.get("net") or "tcp").lower()
    tls = str(data.get("tls") or "").lower() in ("tls", "reality", "true", "1")
    params = {
        "uuid": data.get("id") or data.get("uuid") or "",
        "alter_id": _int(data.get("aid"), 0),
        "cipher": data.get("scy") or data.get("security") or "auto",
        "network": network,
        "tls": tls,
        "sni": data.get("sni") or data.get("peer") or "",
    }
    path = unquote(str(data.get("path") or ""))
    host = unquote(str(data.get("host") or ""))
    if network in ("ws", "httpupgrade"):
        params["ws_path"] = path or "/"
        params["ws_host"] = host
    elif network in ("h2", "http"):
        params["ws_path"] = path or "/"
        params["ws_host"] = host
    elif network == "grpc":
        params["grpc_service"] = path
    if data.get("alpn"):
        params["alpn"] = [p.strip() for p in str(data["alpn"]).split(",") if p.strip()]
    if data.get("fp"):
        params["fingerprint"] = str(data["fp"])
    name = str(data.get("ps") or data.get("remark") or "").strip()
    return Node("vmess", name, server, port, params)


def _parse_generic(stype: str, body: str, scheme: str) -> Node:
    name, userinfo, hostpart, query = _split_uri(body)
    server, port = _split_hostport(hostpart, _DEFAULT_PORTS.get(stype, 443))
    params: dict = {}

    if stype == "vless":
        params["uuid"] = userinfo
        params["flow"] = query.get("flow") or ""
        security = (query.get("security") or "").lower()
        params["tls"] = security in ("tls", "reality", "xtls") or scheme in ("vless+tls",)
        _network_params(params, query)
        if security == "reality":
            params["reality_pk"] = query.get("pbk") or query.get("publicKey") or ""
            params["reality_sid"] = query.get("sid") or query.get("shortId") or ""
        if not params.get("sni"):
            params["sni"] = query.get("sni") or query.get("peer") or query.get("host") or ""

    elif stype == "trojan":
        params["password"] = unquote(query.get("password") or userinfo)
        params["sni"] = query.get("sni") or query.get("peer") or ""
        params["tls"] = True
        _network_params(params, query)

    elif stype == "hysteria2":
        params["password"] = unquote(userinfo or query.get("auth") or "")
        params["sni"] = query.get("sni") or query.get("peer") or ""
        params["insecure"] = _bool(query.get("insecure") or query.get("allowInsecure"))
        if query.get("obfs"):
            params["obfs"] = query["obfs"]
            params["obfs_password"] = query.get("obfs-password") or query.get("obfs_password") or ""
        for key, target in (("up", "up"), ("down", "down"), ("upmbps", "up"), ("downmbps", "down")):
            if query.get(key):
                params[target] = _int(query[key])
        if query.get("alpn"):
            params["alpn"] = [p.strip() for p in unquote(query["alpn"]).split(",") if p.strip()]

    elif stype == "hysteria":
        params["auth"] = unquote(query.get("auth") or userinfo or "")
        params["sni"] = query.get("peer") or query.get("sni") or ""
        params["insecure"] = _bool(query.get("insecure") or query.get("allowInsecure"))
        params["up"] = _int(query.get("upmbps") or query.get("up"), 0)
        params["down"] = _int(query.get("downmbps") or query.get("down"), 0)
        params["protocol"] = query.get("protocol") or "udp"
        if query.get("obfs"):
            params["obfs"] = query["obfs"]

    elif stype == "tuic":
        if ":" in userinfo:
            params["uuid"], params["password"] = userinfo.split(":", 1)
        else:
            params["uuid"] = userinfo
            params["password"] = unquote(query.get("password") or "")
        params["sni"] = query.get("sni") or ""
        params["insecure"] = _bool(query.get("allow_insecure") or query.get("insecure"))
        params["congestion_control"] = query.get("congestion_control") or "bbr"
        params["udp_relay_mode"] = query.get("udp_relay_mode") or "native"
        if query.get("alpn"):
            params["alpn"] = [p.strip() for p in unquote(query["alpn"]).split(",") if p.strip()]

    elif stype == "naive":
        # http2:// 与 naive+https:// 完全等价；naive+quic:// 是 HTTP/3 变体
        quic = scheme.lower().startswith("naive+quic")
        if ":" in userinfo:
            params["username"], params["password"] = userinfo.split(":", 1)
        else:
            params["username"] = unquote(query.get("username") or userinfo)
            params["password"] = unquote(query.get("password") or "")
        params["tls"] = True
        params["quic"] = quic
        params["sni"] = query.get("sni") or query.get("peer") or ""
        params["insecure"] = _bool(query.get("insecure") or query.get("allowInsecure"))

    elif stype == "http":
        if ":" in userinfo:
            params["username"], params["password"] = userinfo.split(":", 1)
        else:
            params["username"] = userinfo
            params["password"] = ""
        params["tls"] = scheme.lower() in ("https", "http2") or (query.get("security") or "").lower() == "tls"
        params["sni"] = query.get("sni") or ""
        params["insecure"] = _bool(query.get("insecure") or query.get("allowInsecure"))

    elif stype == "socks5":
        if ":" in userinfo:
            params["username"], params["password"] = userinfo.split(":", 1)
        else:
            params["username"] = userinfo
            params["password"] = ""
        params["tls"] = False

    # 链接里常见 insecure=1 / allowInsecure=1，统一成 skip_cert_verify，方便各渲染器复用
    if params.get("insecure") and not params.get("skip_cert_verify"):
        params["skip_cert_verify"] = True

    return Node(stype, name, server, port, params)


# --------------------------------------------------------------------------- #
# 对外接口
# --------------------------------------------------------------------------- #
def parse_link(uri: str):
    """解析单条链接，无法识别时返回 None，格式错误抛 ValueError。"""
    uri = (uri or "").strip().replace("&amp;", "&")
    if not uri:
        return None
    match = _SCHEME_RE.match(uri)
    if not match:
        return None
    scheme = match.group(1).lower()
    stype = normalize_type(scheme)
    body = uri[match.end() :]
    if stype == "ss":
        return _parse_ss(body)
    if stype == "ssr":
        return _parse_ssr(body)
    if stype == "vmess":
        return _parse_vmess(body)
    if stype in ("vless", "trojan", "hysteria", "hysteria2", "tuic", "naive", "http", "socks5"):
        return _parse_generic(stype, body, scheme)
    return None


def parse_links(text: str, source: str = ""):
    """解析一整段文本（多行链接 / base64 订阅 / HTML 转义），返回 (nodes, errors)。"""
    nodes: list = []
    errors: list = []
    if not text:
        return nodes, errors
    text = text.replace("\ufeff", "").strip()
    if _looks_base64_block(text):
        try:
            text = _b64_text(text)
        except ValueError:
            pass
    for line in text.splitlines():
        line = line.strip().replace("&amp;", "&")
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        for token in line.split():
            try:
                node = parse_link(token)
            except (ValueError, KeyError, IndexError) as exc:
                errors.append((token[:80], str(exc)))
                continue
            if node is not None:
                node.source = source
                nodes.append(node)
    return nodes, errors


# --------------------------------------------------------------------------- #
# 反向生成链接
# --------------------------------------------------------------------------- #
def node_to_link(node: Node):
    """把节点还原成分享链接；不支持的类型返回 None。"""
    p = node.params
    name = quote(node.display_name, safe="")
    host = node.endpoint

    if node.type == "ss":
        userinfo = _b64_url_text("%s:%s" % (p.get("cipher", ""), p.get("password", "")))
        query = ""
        plugin = p.get("plugin")
        if plugin:
            opts = ["%s" % plugin]
            for k, v in (p.get("plugin_opts") or {}).items():
                opts.append(k if v is True else "%s=%s" % (k, v))
            query = "?plugin=" + quote(";".join(opts), safe="")
        return "ss://%s@%s%s#%s" % (userinfo, host, query, name)

    if node.type == "ssr":
        main = "%s:%s:%s:%s:%s:%s" % (
            node.server,
            node.port,
            p.get("protocol", "origin"),
            p.get("cipher", ""),
            p.get("obfs", "plain"),
            _b64_url_text(p.get("password", "")),
        )
        qs = ["remarks=%s" % _b64_url_text(node.display_name)]
        if p.get("obfs_param"):
            qs.append("obfsparam=%s" % _b64_url_text(p["obfs_param"]))
        if p.get("protocol_param"):
            qs.append("protoparam=%s" % _b64_url_text(p["protocol_param"]))
        return "ssr://" + _b64_url_text("%s/?%s" % (main, "&".join(qs)))

    if node.type == "vmess":
        payload = {
            "v": "2",
            "ps": node.display_name,
            "add": node.server,
            "port": str(node.port),
            "id": p.get("uuid", ""),
            "aid": str(p.get("alter_id", 0)),
            "scy": p.get("cipher", "auto"),
            "net": p.get("network", "tcp"),
            "type": "none",
            "host": p.get("ws_host", ""),
            "path": p.get("grpc_service") or p.get("ws_path", ""),
            "tls": "tls" if p.get("tls") else "",
            "sni": p.get("sni", ""),
            "alpn": ",".join(p.get("alpn") or []),
            "fp": p.get("fingerprint", ""),
        }
        for empty_key in ("alpn", "fp", "sni", "host"):
            if not payload.get(empty_key):
                payload.pop(empty_key, None)
        return "vmess://" + _b64_url_text(json.dumps(payload, ensure_ascii=False))

    if node.type == "vless":
        qs = ["encryption=none", "type=%s" % (p.get("network") or "tcp")]
        if p.get("tls"):
            qs.append("security=reality" if p.get("reality_pk") else "security=tls")
            if p.get("sni"):
                qs.append("sni=%s" % quote(p["sni"], safe=""))
        if p.get("flow"):
            qs.append("flow=%s" % quote(p["flow"], safe=""))
        if p.get("ws_path"):
            qs.append("path=%s" % quote(p["ws_path"], safe=""))
        if p.get("ws_host"):
            qs.append("host=%s" % quote(p["ws_host"], safe=""))
        if p.get("grpc_service"):
            qs.append("serviceName=%s" % quote(p["grpc_service"], safe=""))
        if p.get("reality_pk"):
            qs.append("pbk=%s" % quote(p["reality_pk"], safe=""))
            qs.append("sid=%s" % quote(p.get("reality_sid", ""), safe=""))
        if p.get("fingerprint"):
            qs.append("fp=%s" % quote(p["fingerprint"], safe=""))
        if p.get("alpn"):
            qs.append("alpn=%s" % quote(",".join(p["alpn"]), safe=""))
        return "vless://%s@%s?%s#%s" % (p.get("uuid", ""), host, "&".join(qs), name)

    if node.type == "trojan":
        qs = ["security=tls", "type=%s" % (p.get("network") or "tcp")]
        if p.get("sni"):
            qs.append("sni=%s" % quote(p["sni"], safe=""))
        if p.get("ws_path"):
            qs.append("path=%s" % quote(p["ws_path"], safe=""))
        if p.get("ws_host"):
            qs.append("host=%s" % quote(p["ws_host"], safe=""))
        if p.get("grpc_service"):
            qs.append("serviceName=%s" % quote(p["grpc_service"], safe=""))
        if p.get("skip_cert_verify"):
            qs.append("allowInsecure=1")
        return "trojan://%s@%s?%s#%s" % (quote(p.get("password", ""), safe=""), host, "&".join(qs), name)

    if node.type == "hysteria2":
        qs = []
        if p.get("sni"):
            qs.append("sni=%s" % quote(p["sni"], safe=""))
        if p.get("insecure"):
            qs.append("insecure=1")
        if p.get("obfs"):
            qs.append("obfs=%s" % p["obfs"])
            qs.append("obfs-password=%s" % quote(p.get("obfs_password", ""), safe=""))
        if p.get("up"):
            qs.append("up=%s" % p["up"])
        if p.get("down"):
            qs.append("down=%s" % p["down"])
        suffix = ("?" + "&".join(qs)) if qs else ""
        return "hysteria2://%s@%s%s#%s" % (quote(p.get("password", ""), safe=""), host, suffix, name)

    if node.type == "hysteria":
        qs = ["protocol=%s" % (p.get("protocol") or "udp")]
        if p.get("auth"):
            qs.append("auth=%s" % quote(p["auth"], safe=""))
        if p.get("sni"):
            qs.append("peer=%s" % quote(p["sni"], safe=""))
        if p.get("insecure"):
            qs.append("insecure=1")
        if p.get("up"):
            qs.append("upmbps=%s" % p["up"])
        if p.get("down"):
            qs.append("downmbps=%s" % p["down"])
        return "hysteria://%s?%s#%s" % (host, "&".join(qs), name)

    if node.type == "tuic":
        qs = ["congestion_control=%s" % (p.get("congestion_control") or "bbr")]
        if p.get("sni"):
            qs.append("sni=%s" % quote(p["sni"], safe=""))
        if p.get("alpn"):
            qs.append("alpn=%s" % quote(",".join(p["alpn"]), safe=""))
        if p.get("insecure"):
            qs.append("allow_insecure=1")
        return "tuic://%s:%s@%s?%s#%s" % (
            p.get("uuid", ""),
            quote(p.get("password", ""), safe=""),
            host,
            "&".join(qs),
            name,
        )

    if node.type == "naive":
        scheme = "naive+quic" if p.get("quic") else "naive+https"
        qs = []
        if p.get("sni"):
            qs.append("sni=%s" % quote(p["sni"], safe=""))
        if p.get("insecure"):
            qs.append("insecure=1")
        suffix = ("?" + "&".join(qs)) if qs else ""
        return "%s://%s:%s@%s%s#%s" % (
            scheme,
            quote(p.get("username", ""), safe=""),
            quote(p.get("password", ""), safe=""),
            host,
            suffix,
            name,
        )

    if node.type == "http":
        scheme = "https" if p.get("tls") else "http"
        auth = ""
        if p.get("username") or p.get("password"):
            auth = "%s:%s@" % (quote(p.get("username", ""), safe=""), quote(p.get("password", ""), safe=""))
        return "%s://%s%s#%s" % (scheme, auth, host, name)

    if node.type == "socks5":
        auth = ""
        if p.get("username") or p.get("password"):
            auth = "%s:%s@" % (quote(p.get("username", ""), safe=""), quote(p.get("password", ""), safe=""))
        return "socks5://%s%s#%s" % (auth, host, name)

    return None
