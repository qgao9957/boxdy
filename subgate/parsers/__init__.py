"""解析入口：按内容自动识别 Clash / sing-box / 节点链接。"""

from __future__ import annotations

import re

from .clash import parse_clash
from .links import normalize_type, node_to_link, parse_link, parse_links
from .singbox import parse_singbox

__all__ = [
    "parse_content",
    "detect_kind",
    "parse_clash",
    "parse_singbox",
    "parse_link",
    "parse_links",
    "node_to_link",
    "normalize_type",
]

_SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*)://", re.MULTILINE)


def detect_kind(text: str) -> str:
    """猜测内容类型：``clash`` / ``singbox`` / ``links``。"""
    stripped = (text or "").strip()
    if not stripped:
        return "links"
    if stripped[0] in "{[":
        return "singbox"
    lowered = stripped[:4096]
    if re.search(r"^(proxies|proxy-groups|proxy-providers|rules|mixed-port)\s*:", lowered, re.MULTILINE):
        return "clash"
    if _SCHEME_RE.search(stripped[:2048]):
        return "links"
    return "links"


def parse_content(text: str, kind: str = "auto", source: str = ""):
    """解析任意订阅内容，返回 (nodes, errors)。

    ``kind`` 可以是 ``auto`` / ``clash`` / ``singbox`` / ``links``。
    auto 模式下按内容猜测，猜错会依次回退到其它解析器。
    """
    text = (text or "").replace("\ufeff", "")
    if not text.strip():
        return [], []

    order = [detect_kind(text)] if kind in ("", "auto", None) else [kind]
    for fallback in ("clash", "singbox", "links"):
        if fallback not in order:
            order.append(fallback)

    all_errors = []
    for candidate in order:
        try:
            if candidate == "clash":
                nodes, errors = parse_clash(text, source)
            elif candidate == "singbox":
                nodes, errors = parse_singbox(text, source)
            else:
                nodes, errors = parse_links(text, source)
        except Exception as exc:  # noqa: BLE001 - 解析器内部异常一律降级
            all_errors.append("%s 解析异常: %s" % (candidate, exc))
            continue
        if nodes:
            return nodes, errors
        all_errors.extend(["%s: %s" % (candidate, e) for e in (errors or [])][:5])
    return [], all_errors[:20]
