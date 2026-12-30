"""拉取远程订阅（纯标准库实现，支持 gzip 与常见 UA）。"""

from __future__ import annotations

import gzip
import urllib.error
import urllib.request

__all__ = ["FetchError", "fetch_text"]

DEFAULT_UA = "clash.meta/1.19.4"


class FetchError(RuntimeError):
    """订阅拉取失败。"""


def fetch_text(url: str, ua: str = "", timeout: int = 15) -> str:
    """获取订阅正文；失败抛 :class:`FetchError`。"""
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        raise FetchError("只支持 http(s) 订阅地址: %s" % url)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": ua or DEFAULT_UA,
            "Accept": "*/*",
            "Accept-Encoding": "identity",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            encoding = (response.headers.get("Content-Encoding") or "").lower()
            charset = response.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as exc:
        raise FetchError("HTTP %s: %s" % (exc.code, url)) from exc
    except urllib.error.URLError as exc:
        raise FetchError("网络错误: %s（%s）" % (exc.reason, url)) from exc
    except (OSError, ValueError) as exc:
        raise FetchError("请求失败: %s（%s）" % (exc, url)) from exc

    if encoding == "gzip":
        try:
            raw = gzip.decompress(raw)
        except OSError as exc:
            raise FetchError("gzip 解压失败: %s" % exc) from exc
    if not raw:
        raise FetchError("订阅内容为空: %s" % url)
    return raw.decode(charset, "ignore")
