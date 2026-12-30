"""把节点池渲染成明文链接 / base64 订阅（通用客户端）。"""

from __future__ import annotations

import base64

from ..models import LINK_SUPPORT
from ..parsers.links import node_to_link

__all__ = ["build_links", "build_base64"]


def build_links(nodes, cfg: dict | None = None):
    """返回 (明文链接文本, 统计)。"""
    lines = []
    skipped: dict = {}
    for node in nodes:
        if node.type not in LINK_SUPPORT:
            skipped[node.type] = skipped.get(node.type, 0) + 1
            continue
        link = node_to_link(node)
        if not link:
            skipped[node.type] = skipped.get(node.type, 0) + 1
            continue
        lines.append(link)
    stats = {"rendered": len(lines), "skipped": skipped}
    return ("\n".join(lines) + "\n") if lines else "", stats


def build_base64(nodes, cfg: dict | None = None):
    """返回 (base64 订阅文本, 统计)。"""
    text, stats = build_links(nodes, cfg)
    if not text:
        return "", stats
    return base64.b64encode(text.encode("utf-8")).decode("ascii"), stats
