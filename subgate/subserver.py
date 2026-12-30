"""对外订阅服务：默认监听 3317，读取 ``wbdy/`` 里的产出物。"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .store import FILES, MANIFEST, Store

__all__ = ["SubServer", "serve_sub", "CONTENT_TYPES"]

CONTENT_TYPES = {
    "clash": "text/yaml; charset=utf-8",
    "clash_proxies": "text/yaml; charset=utf-8",
    "singbox": "application/json; charset=utf-8",
    "links": "text/plain; charset=utf-8",
    "base64": "text/plain; charset=utf-8",
    "manifest": "application/json; charset=utf-8",
}

#: 路径别名 → 产出物 key
ROUTES = {
    "/clash": "clash",
    "/clash.yaml": "clash",
    "/sub/clash": "clash",
    "/mihomo": "clash",
    "/singbox": "singbox",
    "/singbox.json": "singbox",
    "/sub/singbox": "singbox",
    "/bingbox": "singbox",
    "/links": "links",
    "/sub/links": "links",
    "/base64": "base64",
    "/v2ray": "base64",
    "/sub": "base64",
    "/sub/base64": "base64",
    "/manifest": "manifest",
    "/status": "manifest",
}


def _index_html(endpoints: dict, summary: dict) -> str:
    rows = []
    for label, key in (("Clash / mihomo", "clash"), ("sing-box / bingbox", "singbox"),
                       ("Base64（通用客户端）", "base64"), ("明文链接", "links")):
        url = endpoints.get(key, "")
        rows.append(
            '<tr><td>%s</td><td><a href="%s">%s</a></td></tr>' % (label, url, url)
        )
    return """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SubGate 订阅</title>
<style>
body{margin:0;padding:32px;background:#0f1115;color:#e6e8ee;font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
h1{font-size:20px;margin:0 0 6px}
p{color:#9aa3b2}
table{border-collapse:collapse;width:100%%;margin-top:18px;background:#161a22;border-radius:10px;overflow:hidden}
th,td{padding:10px 14px;text-align:left;border-bottom:1px solid #232936;font-size:13px}
th{color:#8b93a3;font-weight:500}
a{color:#5aa9ff;text-decoration:none;word-break:break-all}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;background:#1f2937;color:#9aa3b2;font-size:12px}
</style></head><body>
<h1>SubGate 订阅入口</h1>
<p>节点总数：<b>%(total)s</b> &nbsp;<span class="badge">端口 %(port)s</span></p>
<table><thead><tr><th>客户端</th><th>订阅地址</th></tr></thead><tbody>
%(rows)s
</tbody></table>
<p style="margin-top:18px">这份订阅由 Clash、sing-box 与单条节点链接合并而成，面板端口 %(panel)s。</p>
</body></html>""" % {
        "rows": "\n".join(rows),
        "total": summary.get("total", 0),
        "port": endpoints.get("port", ""),
        "panel": endpoints.get("panel_port", ""),
    }


class _Handler(BaseHTTPRequestHandler):
    server_version = "SubGate"
    protocol_version = "HTTP/1.1"

    store: Store = None  # 由 _make_handler 注入

    # ---- 基础响应 ---------------------------------------------------- #
    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, str(value))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _extra_headers(self) -> dict:
        headers = {"Server": "SubGate"}
        interval = self.store.config.get("sub.update_interval")
        if interval:
            headers["Profile-Update-Interval"] = int(interval)
        userinfo = str(self.store.config.get("sub.userinfo") or "").strip()
        if userinfo:
            headers["Subscription-Userinfo"] = userinfo
        return headers

    def _token_ok(self, query: dict) -> bool:
        token = str(self.store.config.get("sub.token") or "").strip()
        if not token:
            return True
        supplied = (query.get("token") or [""])[0]
        if supplied == token:
            return True
        header = self.headers.get("X-Sub-Token") or ""
        return header == token

    # ---- 路由 -------------------------------------------------------- #
    def do_GET(self):  # noqa: N802 - http.server 约定
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query, keep_blank_values=True)

        if path in ("/", "/index.html"):
            host = self.headers.get("Host") or ""
            endpoints = self.store.endpoints(host)
            summary = (self.store.state.get("summary") or {})
            html = _index_html(endpoints, summary)
            self._send(200, html, "text/html; charset=utf-8", self._extra_headers())
            return

        key = ROUTES.get(path)
        if key is None:
            self._send(404, json.dumps({"error": "not found", "path": path}, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return

        if not self._token_ok(query):
            self._send(403, json.dumps({"error": "token 无效"}, ensure_ascii=False),
                       "application/json; charset=utf-8")
            return

        filename = MANIFEST if key == "manifest" else FILES[key]
        file_path = self.store.config.output_dir / filename
        if not file_path.exists():
            self._send(
                503,
                json.dumps(
                    {
                        "error": "订阅尚未生成",
                        "hint": "请在面板 %d 端口点击「立即刷新」" % self.store.config.panel_port,
                    },
                    ensure_ascii=False,
                ),
                "application/json; charset=utf-8",
            )
            return
        self._send(200, file_path.read_bytes(), CONTENT_TYPES.get(key, "text/plain; charset=utf-8"),
                   self._extra_headers())

    def do_HEAD(self):  # noqa: N802
        self.do_GET()

    def log_message(self, fmt, *args):  # 静音默认日志
        return


def _make_handler(store: Store):
    class Handler(_Handler):
        pass

    Handler.store = store
    return Handler


class SubServer:
    """对外订阅服务的封装，方便和面板一起起线程。"""

    def __init__(self, store: Store):
        self.store = store
        config = store.config
        host = str(config.get("sub.host") or "0.0.0.0")
        port = config.sub_port
        self.httpd = ThreadingHTTPServer((host, port), _make_handler(store))
        self.httpd.daemon_threads = True

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def start_thread(self) -> threading.Thread:
        thread = threading.Thread(target=self.serve_forever, name="subgate-sub", daemon=True)
        thread.start()
        return thread

    def shutdown(self) -> None:
        self.httpd.shutdown()


def serve_sub(store: Store) -> None:
    """阻塞式启动订阅服务。"""
    ServerClass = SubServer
    server = ServerClass(store)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
