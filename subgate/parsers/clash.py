"""解析 Clash / mihomo 的 YAML 配置，抽取其中的节点。"""

from __future__ import annotations

from .. import yamlmini
from ..models import Node
from .links import normalize_type

__all__ = ["parse_clash", "clash_proxy_to_node"]


def _get(data: dict, *keys, default=""):
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return default


def _int(value, default=0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _transport_from_clash(item: dict, params: dict) -> None:
    """把 ws-opts / grpc-opts / h2-opts 统一成 ws_* / grpc_service。"""
    network = str(item.get("network") or "tcp").lower()
    params["network"] = network
    ws = item.get("ws-opts") or {}
    if isinstance(ws, dict):
        if ws.get("path"):
            params["ws_path"] = str(ws["path"])
        headers = ws.get("headers") or {}
        if isinstance(headers, dict):
            host = _get(headers, "Host", "host")
            if host:
                params["ws_host"] = str(host)
    grpc = item.get("grpc-opts") or {}
    if isinstance(grpc, dict) and grpc.get("grpc-service-name"):
        params["grpc_service"] = str(grpc["grpc-service-name"])
    h2 = item.get("h2-opts") or {}
    if isinstance(h2, dict):
        if h2.get("path"):
            params["ws_path"] = str(h2["path"])
        hosts = h2.get("host")
        if isinstance(hosts, list) and hosts:
            params["ws_host"] = str(hosts[0])
        elif hosts:
            params["ws_host"] = str(hosts)
    reality = item.get("reality-opts") or {}
    if isinstance(reality, dict):
        if reality.get("public-key"):
            params["reality_pk"] = str(reality["public-key"])
        if reality.get("short-id"):
            params["reality_sid"] = str(reality["short-id"])


def clash_proxy_to_node(item: dict):
    """把 Clash ``proxies`` 里的一条转换成 :class:`Node`。"""
    if not isinstance(item, dict):
        return None
    raw_type = str(item.get("type") or "").strip()
    if not raw_type:
        return None
    stype = normalize_type(raw_type)
    server = str(item.get("server") or "").strip()
    port = _int(item.get("port"), 0)
    if not server or not port:
        return None
    name = str(item.get("name") or "").strip()
    params: dict = {}

    if stype == "ss":
        params["cipher"] = str(_get(item, "cipher", "method"))
        params["password"] = str(_get(item, "password"))
        if item.get("plugin"):
            params["plugin"] = str(item["plugin"])
            opts = item.get("plugin-opts") or {}
            if isinstance(opts, dict):
                params["plugin_opts"] = {str(k): v for k, v in opts.items()}

    elif stype == "ssr":
        params.update(
            cipher=str(_get(item, "cipher")),
            password=str(_get(item, "password")),
            protocol=str(_get(item, "protocol", default="origin")),
            protocol_param=str(_get(item, "protocol-param")),
            obfs=str(_get(item, "obfs", default="plain")),
            obfs_param=str(_get(item, "obfs-param")),
        )

    elif stype in ("vmess", "vless"):
        params["uuid"] = str(_get(item, "uuid", "password"))
        params["alter_id"] = _int(item.get("alterId"), 0)
        params["cipher"] = str(_get(item, "cipher", default="auto"))
        params["tls"] = bool(item.get("tls"))
        params["sni"] = str(_get(item, "servername", "sni"))
        params["skip_cert_verify"] = bool(item.get("skip-cert-verify"))
        params["flow"] = str(_get(item, "flow"))
        params["fingerprint"] = str(_get(item, "client-fingerprint"))
        alpn = item.get("alpn")
        if isinstance(alpn, list):
            params["alpn"] = [str(a) for a in alpn]
        _transport_from_clash(item, params)

    elif stype == "trojan":
        params["password"] = str(_get(item, "password"))
        params["sni"] = str(_get(item, "sni", "servername"))
        params["skip_cert_verify"] = bool(item.get("skip-cert-verify"))
        params["tls"] = True
        alpn = item.get("alpn")
        if isinstance(alpn, list):
            params["alpn"] = [str(a) for a in alpn]
        _transport_from_clash(item, params)

    elif stype == "hysteria2":
        params["password"] = str(_get(item, "password", "auth"))
        params["sni"] = str(_get(item, "sni"))
        params["skip_cert_verify"] = bool(item.get("skip-cert-verify"))
        params["obfs"] = str(_get(item, "obfs"))
        params["obfs_password"] = str(_get(item, "obfs-password"))
        params["up"] = _int(item.get("up"), 0)
        params["down"] = _int(item.get("down"), 0)

    elif stype == "hysteria":
        params["auth"] = str(_get(item, "auth-str", "auth"))
        params["sni"] = str(_get(item, "sni"))
        params["skip_cert_verify"] = bool(item.get("skip-cert-verify"))
        params["up"] = _int(_get(item, "up", "upmbps"), 0)
        params["down"] = _int(_get(item, "down", "downmbps"), 0)
        params["obfs"] = str(_get(item, "obfs"))

    elif stype == "tuic":
        params["uuid"] = str(_get(item, "uuid"))
        params["password"] = str(_get(item, "password"))
        params["sni"] = str(_get(item, "sni"))
        params["skip_cert_verify"] = bool(item.get("skip-cert-verify"))
        params["congestion_control"] = str(_get(item, "congestion-controller", default="bbr"))
        params["udp_relay_mode"] = str(_get(item, "udp-relay-mode", default="native"))
        alpn = item.get("alpn")
        if isinstance(alpn, list):
            params["alpn"] = [str(a) for a in alpn]

    elif stype == "naive":
        # Clash 侧写成 http2 的节点同样按 naive 处理
        params["username"] = str(_get(item, "username", "user"))
        params["password"] = str(_get(item, "password"))
        params["tls"] = True
        params["quic"] = bool(item.get("quic"))
        params["sni"] = str(_get(item, "sni", "servername"))
        params["skip_cert_verify"] = bool(item.get("skip-cert-verify"))

    elif stype == "http":
        params["username"] = str(_get(item, "username", "user"))
        params["password"] = str(_get(item, "password"))
        params["tls"] = bool(item.get("tls"))
        params["sni"] = str(_get(item, "sni"))
        params["skip_cert_verify"] = bool(item.get("skip-cert-verify"))

    elif stype == "socks5":
        params["username"] = str(_get(item, "username", "user"))
        params["password"] = str(_get(item, "password"))

    elif stype == "snell":
        params["psk"] = str(_get(item, "psk"))
        params["version"] = _int(item.get("version"), 0)

    elif stype in ("wireguard", "ssh", "mieru", "anytls"):
        # 这些类型暂不做统一归一，直接跳过（不影响其它节点）
        return None
    return Node(stype, name, server, port, params)


def parse_clash(text: str, source: str = ""):
    """解析 Clash 配置文本，返回 (nodes, errors)。"""
    nodes = []
    errors = []
    try:
        doc = yamlmini.loads(text)
    except yamlmini.YamlMiniError as exc:
        return nodes, ["Clash YAML 解析失败: %s" % exc]

    proxies = []
    if isinstance(doc, dict):
        raw = doc.get("proxies")
        if isinstance(raw, list):
            proxies.extend(raw)
        providers = doc.get("proxy-providers")
        if isinstance(providers, dict):  # 内联 payload 形式
            for provider in providers.values():
                if isinstance(provider, dict) and isinstance(provider.get("payload"), list):
                    proxies.extend(provider["payload"])
    elif isinstance(doc, list):
        proxies.extend(doc)

    for item in proxies:
        try:
            node = clash_proxy_to_node(item)
        except (KeyError, TypeError, ValueError) as exc:
            errors.append(("clash 节点解析失败", str(exc)))
            continue
        if node is not None:
            node.source = source
            nodes.append(node)
        elif isinstance(item, dict):
            name = str(item.get("name") or "?")
            ptype = str(item.get("type") or "?")
            errors.append(("clash 跳过节点 %s（type=%s）" % (name, ptype), "unsupported"))
    return nodes, errors
