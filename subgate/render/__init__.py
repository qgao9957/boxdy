"""各种输出格式。"""

from .clash_render import build as build_clash
from .clash_render import build_proxies_only as build_clash_proxies
from .link_render import build_base64, build_links
from .singbox_render import build as build_singbox

__all__ = [
    "build_clash",
    "build_clash_proxies",
    "build_singbox",
    "build_links",
    "build_base64",
]
