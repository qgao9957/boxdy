"""把节点池渲染成 Clash / mihomo 订阅。

默认输出一份可以直接导入的完整配置；同时产出 ``proxies`` 单文件，方便在
Clash Verge 里当 proxy-provider 用。
"""

from __future__ import annotations

from datetime import datetime

from .. import yamlmini
from ..models import CLASH_SUPPORT, Node

__all__ = ["to_clash_proxy", "build", "build_proxies_only", "DEFAULT_RULES"]

DEFAULT_RULES = [
    "GEOIP,LAN,DIRECT,no-resolve",
    "GEOIP,CN,DIRECT",
    "MATCH,{select}",
]


def _network_block(node: Node):
    """生成 Clash 的传输层字段。"""
    params = node.params
    network = str(params.get("network") or "tcp").lower()
    if network in ("ws", "httpupgrade"):
        opts = {"path": params.get("ws_path") or "/"}
        host = params.get("ws_host")
        if host:
            opts["headers"] = {"Host": host}
        return {"network": "ws", "ws-opts": opts}
    if network == "grpc":
        return {"network": "grpc", "grpc-opts": {"grpc-service-name": params.get("grpc_service") or ""}}
    if network in ("h2", "http"):
        opts = {"path": params.get("ws_path") or "/"}
        host = params.get("ws_host")
        if host:
            opts["host"] = [host]
        return {"network": "h2", "h2-opts": opts}
    return {}


def to_clash_proxy(node: Node, include_naive: bool = False):
    """单个节点 → Clash ``proxies`` 条目；不支持的类型返回 None。

    ``naive``（含 http2:// 别名）默认不输出，因为原版 Clash 内核不接受该类型；
    打开 ``include_naive`` 后按 mihomo 的 naive 写法输出。
    """
    supported = set(CLASH_SUPPORT)
    if include_naive:
        supported.add("naive")
    if node.type not in supported:
        return None
    params = node.params
    proxy = {
        "name": node.display_name,
        "type": node.type,
        "server": node.server,
        "port": node.port,
    }

    if node.type == "ss":
        proxy["cipher"] = params.get("cipher") or "aes-128-gcm"
        proxy["password"] = params.get("password", "")
        proxy["udp"] = True
        if params.get("plugin"):
            proxy["plugin"] = params["plugin"]
            opts = params.get("plugin_opts") or {}
            if opts:
                proxy["plugin-opts"] = opts

    elif node.type == "ssr":
        proxy.update(
            {
                "cipher": params.get("cipher") or "aes-256-cfb",
                "password": params.get("password", ""),
                "protocol": params.get("protocol") or "origin",
                "obfs": params.get("obfs") or "plain",
            }
        )
        if params.get("protocol_param"):
            proxy["protocol-param"] = params["protocol_param"]
        if params.get("obfs_param"):
            proxy["obfs-param"] = params["obfs_param"]

    elif node.type in ("vmess", "vless"):
        proxy["uuid"] = params.get("uuid", "")
        proxy["udp"] = True
        if node.type == "vmess":
            proxy["alterId"] = int(params.get("alter_id") or 0)
            proxy["cipher"] = params.get("cipher") or "auto"
        else:
            if params.get("flow"):
                proxy["flow"] = params["flow"]
        if params.get("tls"):
            proxy["tls"] = True
            if params.get("sni"):
                proxy["servername"] = params["sni"]
        if params.get("skip_cert_verify"):
            proxy["skip-cert-verify"] = True
        if params.get("alpn"):
            proxy["alpn"] = params["alpn"]
        if params.get("reality_pk"):
            proxy["reality-opts"] = {
                "public-key": params["reality_pk"],
                "short-id": params.get("reality_sid", ""),
            }
        if params.get("fingerprint"):
            proxy["client-fingerprint"] = params["fingerprint"]
        proxy.update(_network_block(node))

    elif node.type == "trojan":
        proxy["password"] = params.get("password", "")
        proxy["udp"] = True
        if params.get("sni"):
            proxy["sni"] = params["sni"]
        if params.get("skip_cert_verify"):
            proxy["skip-cert-verify"] = True
        if params.get("alpn"):
            proxy["alpn"] = params["alpn"]
        proxy.update(_network_block(node))

    elif node.type == "hysteria2":
        proxy["password"] = params.get("password", "")
        if params.get("sni"):
            proxy["sni"] = params["sni"]
        if params.get("obfs"):
            proxy["obfs"] = params["obfs"]
            if params.get("obfs_password"):
                proxy["obfs-password"] = params["obfs_password"]
        if params.get("up"):
            proxy["up"] = params["up"]
        if params.get("down"):
            proxy["down"] = params["down"]
        if params.get("skip_cert_verify"):
            proxy["skip-cert-verify"] = True

    elif node.type == "tuic":
        proxy["uuid"] = params.get("uuid", "")
        proxy["password"] = params.get("password", "")
        if params.get("sni"):
            proxy["sni"] = params["sni"]
        if params.get("alpn"):
            proxy["alpn"] = params["alpn"]
        proxy["congestion-controller"] = params.get("congestion_control") or "bbr"
        proxy["udp-relay-mode"] = params.get("udp_relay_mode") or "native"
        if params.get("skip_cert_verify"):
            proxy["skip-cert-verify"] = True

    elif node.type == "http":
        if params.get("username"):
            proxy["username"] = params["username"]
            proxy["password"] = params.get("password", "")
        if params.get("tls"):
            proxy["tls"] = True
        if params.get("sni"):
            proxy["sni"] = params["sni"]
        if params.get("skip_cert_verify"):
            proxy["skip-cert-verify"] = True

    elif node.type == "socks5":
        if params.get("username"):
            proxy["username"] = params["username"]
            proxy["password"] = params.get("password", "")
        proxy["udp"] = True

    elif node.type == "snell":
        proxy["psk"] = params.get("psk", "")
        if params.get("version"):
            proxy["version"] = params["version"]

    elif node.type == "naive":
        proxy["type"] = "naive"
        proxy["username"] = params.get("username", "")
        proxy["password"] = params.get("password", "")
        if params.get("sni"):
            proxy["sni"] = params["sni"]
        if params.get("skip_cert_verify"):
            proxy["skip-cert-verify"] = True
        if params.get("quic"):
            proxy["quic"] = True

    else:  # 兜底：类型已知但字段不全时也不输出
        return None
    return proxy


def _build_groups(names, cfg: dict) -> list:
    select_name = cfg.get("select_group") or "🚀 节点选择"
    auto_name = cfg.get("auto_group") or "♻️ 自动选择"
    test_url = cfg.get("test_url") or "https://www.gstatic.com/generate_204"
    interval = int(cfg.get("test_interval") or 300)
    if not names:
        return [{"name": select_name, "type": "select", "proxies": ["DIRECT"]}]
    return [
        {"name": select_name, "type": "select", "proxies": [auto_name, "DIRECT"] + names},
        {
            "name": auto_name,
            "type": "url-test",
            "url": test_url,
            "interval": interval,
            "tolerance": 50,
            "proxies": names,
        },
    ]


def _header(stats: dict, extra: str = "") -> str:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# SubGate 聚合订阅 · clash / mihomo",
        "# 生成时间: %s" % stamp,
        "# 节点: %d 个（协议: %s）" % (
            stats.get("rendered", 0),
            ", ".join("%s×%d" % (k, v) for k, v in stats.get("by_type", {}).items()) or "无",
        ),
    ]
    if stats.get("skipped"):
        detail = ", ".join("%s×%d" % (k, v) for k, v in stats["skipped"].items())
        lines.append("# 已跳过 Clash 不支持的节点: %s" % detail)
    if extra:
        lines.append("# %s" % extra)
    return "\n".join(lines)


def build(nodes, cfg: dict | None = None):
    """返回 (yaml 文本, 统计)。"""
    cfg = cfg or {}
    include_naive = bool(cfg.get("include_naive", False))
    proxies = []
    skipped: dict = {}
    for node in nodes:
        candidate = node
        if node.type == "naive" and not include_naive:
            skipped["naive"] = skipped.get("naive", 0) + 1
            continue
        proxy = to_clash_proxy(candidate, include_naive)
        if proxy is None:
            skipped[node.type] = skipped.get(node.type, 0) + 1
            continue
        proxies.append(proxy)

    names = [p["name"] for p in proxies]
    select_name = cfg.get("select_group") or "🚀 节点选择"
    rules = cfg.get("rules") or DEFAULT_RULES
    rules = [str(rule).replace("{select}", select_name) for rule in rules]

    stats = {"rendered": len(proxies), "skipped": skipped}
    by_type: dict = {}
    for proxy in proxies:
        by_type[proxy["type"]] = by_type.get(proxy["type"], 0) + 1
    stats["by_type"] = by_type

    if cfg.get("full_config", True):
        document = {
            "mixed-port": int(cfg.get("mixed_port") or 7890),
            "allow-lan": bool(cfg.get("allow_lan", True)),
            "mode": "rule",
            "log-level": "info",
            "ipv6": False,
            "proxies": proxies,
            "proxy-groups": _build_groups(names, cfg),
            "rules": rules,
        }
    else:
        document = {"proxies": proxies}

    return yamlmini.dumps(document, header=_header(stats)), stats


def build_proxies_only(nodes, cfg: dict | None = None):
    """只输出 ``proxies`` 部分，供 proxy-provider 使用。"""
    return build(nodes, dict(cfg or {}, full_config=False))
