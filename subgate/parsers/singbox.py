"""解析 sing-box（bingbox）JSON 配置，抽取 ``outbounds`` 里的节点。

``type: "http2"`` 与 ``type: "naive"`` 一样按 naive 处理（http2 是 naive 的别名，
等价于 naive+https）。
"""

from __future__ import annotations

import json

from ..models import Node
from .links import normalize_type

__all__ = ["parse_singbox", "singbox_outbound_to_node"]

_SKIP_TYPES = {
    "direct",
    "block",
    "dns",
    "selector",
    "urltest",
    "tor",
    "ssh",
    "wireguard",
    "anytls",
    "shadowsocksr",
    "socks-http",
}


def _tls_params(tls, params: dict) -> None:
    if not isinstance(tls, dict):
        return
    params["tls"] = bool(tls.get("enabled"))
    if tls.get("server_name"):
        params["sni"] = str(tls["server_name"])
    if tls.get("insecure"):
        params["skip_cert_verify"] = True
    alpn = tls.get("alpn")
    if isinstance(alpn, list) and alpn:
        params["alpn"] = [str(a) for a in alpn]
    utls = tls.get("utls") or {}
    if isinstance(utls, dict) and utls.get("fingerprint"):
        params["fingerprint"] = str(utls["fingerprint"])
    reality = tls.get("reality") or {}
    if isinstance(reality, dict) and reality.get("public_key"):
        params["reality_pk"] = str(reality["public_key"])
        params["reality_sid"] = str(reality.get("short_id") or "")


def _transport_params(transport, params: dict) -> None:
    if not isinstance(transport, dict):
        return
    ttype = str(transport.get("type") or "tcp").lower()
    params["network"] = ttype
    if ttype in ("ws", "httpupgrade"):
        params["ws_path"] = str(transport.get("path") or "/")
        headers = transport.get("headers") or {}
        if isinstance(headers, dict):
            host = headers.get("Host") or headers.get("host")
            if isinstance(host, list) and host:
                host = host[0]
            if host:
                params["ws_host"] = str(host)
    elif ttype == "grpc":
        params["grpc_service"] = str(transport.get("service_name") or "")
    elif ttype == "http":
        params["ws_path"] = str(transport.get("path") or "/")
        host = transport.get("host")
        if isinstance(host, list) and host:
            params["ws_host"] = str(host[0])
        elif host:
            params["ws_host"] = str(host)


def _plugin_opts_from_string(raw: str) -> dict:
    """sing-box 的 plugin_opts 形如 ``obfs=http;obfs-host=x``，转成 Clash 的 dict。"""
    opts = {}
    for chunk in str(raw).split(";"):
        if not chunk:
            continue
        if "=" in chunk:
            k, v = chunk.split("=", 1)
            opts[k.strip()] = v.strip()
        else:
            opts[chunk.strip()] = True
    return opts


def singbox_outbound_to_node(outbound: dict):
    """把 sing-box 的一个 outbound 转换成 :class:`Node`。"""
    if not isinstance(outbound, dict):
        return None
    raw_type = str(outbound.get("type") or "").strip()
    if not raw_type:
        return None
    stype = normalize_type(raw_type)
    if raw_type.lower() in _SKIP_TYPES or stype in _SKIP_TYPES:
        return None
    server = str(outbound.get("server") or "").strip()
    port = outbound.get("server_port") or outbound.get("port") or 0
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None
    if not server or not port:
        return None
    name = str(outbound.get("tag") or "").strip()
    params: dict = {}

    if stype == "ss":
        params["cipher"] = str(outbound.get("method") or "")
        params["password"] = str(outbound.get("password") or "")
        plugin = str(outbound.get("plugin") or "")
        if plugin:
            params["plugin"] = plugin
            opts = _plugin_opts_from_string(outbound.get("plugin_opts") or "")
            if opts:
                params["plugin_opts"] = opts

    elif stype in ("vmess", "vless"):
        params["uuid"] = str(outbound.get("uuid") or "")
        params["alter_id"] = int(outbound.get("alter_id") or 0)
        params["cipher"] = str(outbound.get("security") or "auto")
        params["flow"] = str(outbound.get("flow") or "")
        _tls_params(outbound.get("tls"), params)
        _transport_params(outbound.get("transport"), params)

    elif stype == "trojan":
        params["password"] = str(outbound.get("password") or "")
        params["tls"] = True
        _tls_params(outbound.get("tls"), params)
        params["tls"] = True
        _transport_params(outbound.get("transport"), params)

    elif stype == "hysteria2":
        params["password"] = str(outbound.get("password") or "")
        obfs = outbound.get("obfs") or {}
        if isinstance(obfs, dict):
            params["obfs"] = str(obfs.get("type") or "")
            params["obfs_password"] = str(obfs.get("password") or "")
        params["up"] = int(outbound.get("up_mbps") or 0)
        params["down"] = int(outbound.get("down_mbps") or 0)
        _tls_params(outbound.get("tls"), params)

    elif stype == "hysteria":
        params["auth"] = str(outbound.get("auth_str") or outbound.get("auth") or "")
        params["up"] = int(outbound.get("up_mbps") or 0)
        params["down"] = int(outbound.get("down_mbps") or 0)
        obfs = outbound.get("obfs") or ""
        params["obfs"] = str(obfs) if isinstance(obfs, str) else ""
        _tls_params(outbound.get("tls"), params)

    elif stype == "tuic":
        params["uuid"] = str(outbound.get("uuid") or "")
        params["password"] = str(outbound.get("password") or "")
        params["congestion_control"] = str(outbound.get("congestion_control") or "bbr")
        params["udp_relay_mode"] = str(outbound.get("udp_relay_mode") or "native")
        _tls_params(outbound.get("tls"), params)

    elif stype == "naive":
        params["username"] = str(outbound.get("username") or "")
        params["password"] = str(outbound.get("password") or "")
        params["tls"] = True
        params["quic"] = bool(outbound.get("quic"))
        _tls_params(outbound.get("tls"), params)
        params["tls"] = True

    elif stype == "http":
        params["username"] = str(outbound.get("username") or "")
        params["password"] = str(outbound.get("password") or "")
        _tls_params(outbound.get("tls"), params)

    elif stype == "socks5":
        params["username"] = str(outbound.get("username") or "")
        params["password"] = str(outbound.get("password") or "")

    else:
        return None

    return Node(stype, name, server, port, params)


def parse_singbox(text: str, source: str = ""):
    """解析 sing-box 配置文本，返回 (nodes, errors)。"""
    nodes = []
    errors = []
    try:
        doc = json.loads(text)
    except ValueError as exc:
        return nodes, ["sing-box JSON 解析失败: %s" % exc]

    outbounds = []
    if isinstance(doc, dict):
        raw = doc.get("outbounds")
        if isinstance(raw, list):
            outbounds = raw
    elif isinstance(doc, list):
        outbounds = doc

    for item in outbounds:
        try:
            node = singbox_outbound_to_node(item)
        except (TypeError, ValueError, KeyError) as exc:
            errors.append(("sing-box outbound 解析失败", str(exc)))
            continue
        if node is not None:
            node.source = source
            nodes.append(node)
    return nodes, errors
