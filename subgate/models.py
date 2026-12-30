"""节点模型与协议能力表。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

#: 各协议在内核里的能力，决定渲染时是否输出该节点
CLASH_SUPPORT = {"ss", "ssr", "vmess", "vless", "trojan", "hysteria2", "tuic", "http", "socks5", "snell"}
SINGBOX_SUPPORT = {"ss", "vmess", "vless", "trojan", "hysteria", "hysteria2", "tuic", "naive", "http", "socks5"}
LINK_SUPPORT = {"ss", "ssr", "vmess", "vless", "trojan", "hysteria", "hysteria2", "tuic", "naive", "http", "socks5"}

#: 各种协议里用于判重的凭据字段
_CRED_FIELDS = {
    "ss": ("cipher", "password"),
    "ssr": ("cipher", "password", "protocol", "obfs"),
    "vmess": ("uuid",),
    "vless": ("uuid", "flow"),
    "trojan": ("password",),
    "hysteria": ("auth",),
    "hysteria2": ("password",),
    "tuic": ("uuid", "password"),
    "naive": ("username", "password"),
    "http": ("username", "password"),
    "socks5": ("username", "password"),
    "snell": ("psk",),
}


@dataclass
class Node:
    """一个归一化后的代理节点。"""

    type: str
    name: str
    server: str
    port: int
    params: dict = field(default_factory=dict)
    source: str = ""

    # ---- 基础属性 ------------------------------------------------------ #
    @property
    def endpoint(self) -> str:
        host = self.server
        if ":" in host and not host.startswith("["):
            host = "[%s]" % host
        return "%s:%s" % (host, self.port)

    @property
    def display_name(self) -> str:
        return self.name or "%s-%s" % (self.type, self.endpoint)

    def credential(self) -> tuple:
        return tuple(str(self.params.get(k, "")) for k in _CRED_FIELDS.get(self.type, ()))

    def fingerprint(self) -> tuple:
        """判重指纹：同协议 + 同服务器端口 + 同凭据即视为同一节点。"""
        return (self.type, self.server.lower().strip(), int(self.port)) + self.credential()

    # ---- 序列化 -------------------------------------------------------- #
    def as_dict(self) -> dict:
        return {
            "name": self.display_name,
            "type": self.type,
            "server": self.server,
            "port": self.port,
            "source": self.source,
            "endpoint": self.endpoint,
            "params": self.params,
        }

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), ensure_ascii=False)

    def __str__(self) -> str:  # pragma: no cover - 仅调试用
        return "<Node %s %s %s>" % (self.display_name, self.type, self.endpoint)


def mask_secret(value: str, keep: int = 4) -> str:
    """打码敏感字段，面板展示用。"""
    if not value:
        return ""
    value = str(value)
    if len(value) <= keep * 2:
        return value[:2] + "*" * 4
    return "%s****%s" % (value[:keep], value[-2:])
