"""把节点池渲染成 sing-box（bingbox）订阅。"""

from __future__ import annotations

import json
from datetime import datetime

from ..models import SINGBOX_SUPPORT, Node

__all__ = ["to_singbox_outbound", "build"]


def _tls_block(node: Node, enabled: bool = True):
    params = node.params
    tls = {"enabled": bool(enabled)}
    if params.get("sni"):
        tls["server_name"] = params["sni"]
    if params.get("alpn"):
        tls["alpn"] = params["alpn"]
    if params.get("skip_cert_verify"):
        tls["insecure"] = True
    if params.get("fingerprint"):
        tls["utls"] = {"enabled": True, "fingerprint": params["fingerprint"]}
    if params.get("reality_pk"):
        tls["reality"] = {
            "enabled": True,
            "public_key": params["reality_pk"],
            "short_id": params.get("reality_sid", ""),
        }
    return tls


def _transport_block(node: Node):
    params = node.params
    network = str(params.get("network") or "tcp").lower()
    if network in ("ws", "httpupgrade"):
        transport = {"type": network, "path": params.get("ws_path") or "/"}
        if params.get("ws_host"):
            transport["headers"] = {"Host": params["ws_host"]}
        return transport
    if network == "grpc":
        return {"type": "grpc", "service_name": params.get("grpc_service") or ""}
    if network in ("h2", "http"):
        transport = {"type": "http", "path": params.get("ws_path") or "/"}
        if params.get("ws_host"):
            transport["host"] = [params["ws_host"]]
        return transport
    return None


def _plugin_string(node: Node):
    """Clash 的 plugin / plugin-opts 转成 sing-box 的 plugin + plugin_opts 字符串。"""
    params = node.params
    plugin = str(params.get("plugin") or "")
    opts = params.get("plugin_opts") or {}
    if not plugin:
        return None, None
    if plugin in ("obfs", "obfs-local", "simple-obfs"):
        parts = ["obfs=%s" % (opts.get("mode") or "http")]
        host = opts.get("host")
        if host:
            parts.append("obfs-host=%s" % host)
        return "obfs-local", ";".join(parts)
    if plugin == "v2ray-plugin":
        parts = ["mode=%s" % (opts.get("mode") or "websocket")]
        if opts.get("host"):
            parts.append("host=%s" % opts["host"])
        if opts.get("path"):
            parts.append("path=%s" % opts["path"])
        if opts.get("tls"):
            parts.append("tls")
        return "v2ray-plugin", ";".join(parts)
    chunks = []
    for key, value in opts.items():
        chunks.append(key if value is True else "%s=%s" % (key, value))
    return plugin, ";".join(chunks)


def to_singbox_outbound(node: Node):
    """单个节点 → sing-box outbound；不支持的类型返回 None。"""
    if node.type not in SINGBOX_SUPPORT:
        return None
    params = node.params
    tag = node.display_name
    outbound = {
        "type": None,
        "tag": tag,
        "server": node.server,
        "server_port": node.port,
    }

    if node.type == "ss":
        outbound["type"] = "shadowsocks"
        outbound["method"] = params.get("cipher") or "aes-128-gcm"
        outbound["password"] = params.get("password", "")
        plugin, plugin_opts = _plugin_string(node)
        if plugin:
            outbound["plugin"] = plugin
            outbound["plugin_opts"] = plugin_opts

    elif node.type in ("vmess", "vless"):
        outbound["type"] = node.type
        outbound["uuid"] = params.get("uuid", "")
        if node.type == "vmess":
            outbound["security"] = params.get("cipher") or "auto"
            outbound["alter_id"] = int(params.get("alter_id") or 0)
        elif params.get("flow"):
            outbound["flow"] = params["flow"]
        if params.get("tls") or params.get("reality_pk"):
            outbound["tls"] = _tls_block(node, True)
        transport = _transport_block(node)
        if transport:
            outbound["transport"] = transport

    elif node.type == "trojan":
        outbound["type"] = "trojan"
        outbound["password"] = params.get("password", "")
        outbound["tls"] = _tls_block(node, True)
        transport = _transport_block(node)
        if transport:
            outbound["transport"] = transport

    elif node.type == "hysteria2":
        outbound["type"] = "hysteria2"
        outbound["password"] = params.get("password", "")
        if params.get("obfs"):
            outbound["obfs"] = {
                "type": params["obfs"],
                "password": params.get("obfs_password", ""),
            }
        if params.get("up"):
            outbound["up_mbps"] = params["up"]
        if params.get("down"):
            outbound["down_mbps"] = params["down"]
        outbound["tls"] = _tls_block(node, True)

    elif node.type == "hysteria":
        outbound["type"] = "hysteria"
        outbound["auth_str"] = params.get("auth", "")
        if params.get("up"):
            outbound["up_mbps"] = params["up"]
        if params.get("down"):
            outbound["down_mbps"] = params["down"]
        if params.get("obfs"):
            outbound["obfs"] = params["obfs"]
        outbound["tls"] = _tls_block(node, True)

    elif node.type == "tuic":
        outbound["type"] = "tuic"
        outbound["uuid"] = params.get("uuid", "")
        outbound["password"] = params.get("password", "")
        outbound["congestion_control"] = params.get("congestion_control") or "bbr"
        outbound["udp_relay_mode"] = params.get("udp_relay_mode") or "native"
        outbound["tls"] = _tls_block(node, True)

    elif node.type == "naive":
        outbound["type"] = "naive"
        outbound["username"] = params.get("username", "")
        outbound["password"] = params.get("password", "")
        outbound["tls"] = _tls_block(node, True)
        if params.get("quic"):
            outbound["quic"] = True

    elif node.type == "http":
        outbound["type"] = "http"
        if params.get("username"):
            outbound["username"] = params["username"]
            outbound["password"] = params.get("password", "")
        if params.get("tls"):
            outbound["tls"] = _tls_block(node, True)

    elif node.type == "socks5":
        outbound["type"] = "socks"
        if params.get("username"):
            outbound["username"] = params["username"]
            outbound["password"] = params.get("password", "")

    else:
        return None

    if outbound.get("type") is None:
        return None
    return outbound


def build(nodes, cfg: dict | None = None):
    """返回 (JSON 文本, 统计)。"""
    cfg = cfg or {}
    select_name = cfg.get("select_group") or "🚀 节点选择"
    auto_name = cfg.get("auto_group") or "♻️ 自动选择"
    test_url = cfg.get("test_url") or "https://www.gstatic.com/generate_204"
    interval = int(cfg.get("test_interval") or 300)

    outbounds = []
    skipped: dict = {}
    by_type: dict = {}
    for node in nodes:
        item = to_singbox_outbound(node)
        if item is None:
            skipped[node.type] = skipped.get(node.type, 0) + 1
            continue
        outbounds.append(item)
        by_type[node.type] = by_type.get(node.type, 0) + 1

    tags = [item["tag"] for item in outbounds]
    stats = {"rendered": len(outbounds), "by_type": by_type, "skipped": skipped}

    if not tags:
        group_outbounds = [
            {"type": "selector", "tag": select_name, "outbounds": ["direct"]},
            {"type": "direct", "tag": "direct"},
            {"type": "block", "tag": "block"},
        ]
    else:
        group_outbounds = [
            {
                "type": "selector",
                "tag": select_name,
                "outbounds": [auto_name] + tags,
                "default": auto_name,
            },
            {
                "type": "urltest",
                "tag": auto_name,
                "outbounds": tags,
                "url": test_url,
                "interval": "%dm" % max(1, interval // 60),
            },
            {"type": "direct", "tag": "direct"},
            {"type": "block", "tag": "block"},
        ]

    if cfg.get("full_config", True):
        document = {
            "log": {"level": "info", "timestamp": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")},
            "outbounds": outbounds + group_outbounds,
            "route": {"rules": [], "final": select_name},
        }
    else:
        document = {"outbounds": outbounds}

    return json.dumps(document, ensure_ascii=False, indent=2), stats
