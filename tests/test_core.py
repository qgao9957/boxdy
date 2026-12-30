"""SubGate 核心功能测试（只用标准库 unittest）。

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import base64
import json
import os
import socket
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from subgate import yamlmini  # noqa: E402
from subgate.models import Node  # noqa: E402
from subgate.merger import merge_nodes  # noqa: E402
from subgate.parsers import detect_kind, parse_content  # noqa: E402
from subgate.parsers.links import node_to_link, parse_link, parse_links  # noqa: E402
from subgate.render import build_base64, build_clash, build_links, build_singbox  # noqa: E402
from subgate.store import Store  # noqa: E402


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


HTTP2_LINK = "http2://user:pwd@naive.example.com:443#Naive-H2"
NAIVE_QUIC_LINK = "naive+quic://user:pwd@naive.example.com:8443?sni=naive.example.com#Naive-H3"


class TestHttp2Alias(unittest.TestCase):
    """http2:// 必须被当作 naive 的别名（等同 naive+https://）。"""

    def test_link_http2_is_naive_https(self):
        node = parse_link(HTTP2_LINK)
        self.assertEqual(node.type, "naive")
        self.assertEqual(node.server, "naive.example.com")
        self.assertEqual(node.port, 443)
        self.assertEqual(node.params["username"], "user")
        self.assertEqual(node.params["password"], "pwd")
        self.assertTrue(node.params["tls"])
        self.assertFalse(node.params["quic"])

    def test_naive_quic(self):
        node = parse_link(NAIVE_QUIC_LINK)
        self.assertEqual(node.type, "naive")
        self.assertTrue(node.params["quic"])
        self.assertEqual(node.params["sni"], "naive.example.com")

    def test_naive_https_link(self):
        node = parse_link("naive+https://u:p@n.example.com:443#x")
        self.assertEqual(node.type, "naive")

    def test_clash_type_http2(self):
        text = """
        proxies:
          - {name: "N1", type: http2, server: n.example.com, port: 443, username: u, password: p}
        """
        nodes, _ = parse_content(text, "clash")
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0].type, "naive")
        self.assertTrue(nodes[0].params["tls"])

    def test_singbox_type_http2(self):
        payload = {
            "outbounds": [
                {
                    "type": "http2",
                    "tag": "N1",
                    "server": "n.example.com",
                    "server_port": 443,
                    "username": "u",
                    "password": "p",
                }
            ]
        }
        nodes, _ = parse_content(json.dumps(payload), "singbox")
        self.assertEqual(len(nodes), 1)
        self.assertEqual(nodes[0].type, "naive")

    def test_http2_roundtrip_link(self):
        node = parse_link(HTTP2_LINK)
        link = node_to_link(node)
        self.assertTrue(link.startswith("naive+https://"))
        self.assertEqual(parse_link(link).type, "naive")


class TestLinkParsers(unittest.TestCase):
    def test_ss_sip002(self):
        userinfo = base64.b64encode(b"aes-128-gcm:secret").decode().rstrip("=")
        node = parse_link("ss://%s@1.2.3.4:8388#A" % userinfo)
        self.assertEqual((node.type, node.server, node.port), ("ss", "1.2.3.4", 8388))
        self.assertEqual(node.params["cipher"], "aes-128-gcm")
        self.assertEqual(node.params["password"], "secret")

    def test_ss_legacy(self):
        payload = base64.b64encode(b"chacha20-ietf-poly1305:pw@5.6.7.8:8389").decode().rstrip("=")
        node = parse_link("ss://%s" % payload)
        self.assertEqual(node.server, "5.6.7.8")
        self.assertEqual(node.port, 8389)
        self.assertEqual(node.params["password"], "pw")

    def test_vmess(self):
        payload = {
            "v": "2",
            "ps": "VM",
            "add": "v.example.com",
            "port": "443",
            "id": "11111111-2222-3333-4444-555555555555",
            "aid": "0",
            "net": "ws",
            "path": "/ws",
            "host": "v.example.com",
            "tls": "tls",
        }
        node = parse_link("vmess://" + base64.b64encode(json.dumps(payload).encode()).decode())
        self.assertEqual(node.type, "vmess")
        self.assertEqual(node.params["ws_path"], "/ws")
        self.assertTrue(node.params["tls"])
        self.assertEqual(node.params["uuid"], "11111111-2222-3333-4444-555555555555")

    def test_vless_reality_grpc(self):
        node = parse_link(
            "vless://uuid-1@1.1.1.1:443?encryption=none&security=reality&sni=a.com"
            "&pbk=PUBKEY&sid=abcd&type=grpc&serviceName=gs#VL"
        )
        self.assertEqual(node.params["reality_pk"], "PUBKEY")
        self.assertEqual(node.params["grpc_service"], "gs")
        self.assertTrue(node.params["tls"])

    def test_trojan(self):
        node = parse_link("trojan://pass@t.example.com:443?sni=t.example.com&type=ws&path=%2Fws#T")
        self.assertEqual(node.params["password"], "pass")
        self.assertEqual(node.params["ws_path"], "/ws")

    def test_hysteria2(self):
        node = parse_link(
            "hysteria2://p%40ss@h.example.com:8443?sni=h.example.com&insecure=1"
            "&obfs=salamander&obfs-password=key#H2"
        )
        self.assertEqual(node.params["password"], "p@ss")
        self.assertTrue(node.params["insecure"])
        self.assertEqual(node.params["obfs"], "salamander")

    def test_tuic(self):
        node = parse_link("tuic://uuid-9:pwd@tu.example.com:443?congestion_control=bbr&alpn=h3#TU")
        self.assertEqual(node.params["uuid"], "uuid-9")
        self.assertEqual(node.params["alpn"], ["h3"])

    def test_mixed_block_with_base64(self):
        text = "\n".join([
            HTTP2_LINK,
            "trojan://p@t.example.com:443#T",
            "",
            "# 注释行",
        ])
        nodes, errors = parse_links(text)
        self.assertEqual([n.type for n in nodes], ["naive", "trojan"])
        self.assertFalse(errors)

    def test_whole_base64_subscription(self):
        raw = "trojan://p@t.example.com:443#T\nss://%s@1.2.3.4:8388#S" % (
            base64.b64encode(b"aes-128-gcm:x").decode().rstrip("=")
        )
        nodes, _ = parse_links(base64.b64encode(raw.encode()).decode())
        self.assertEqual(len(nodes), 2)

    def test_ipv6(self):
        node = parse_link("trojan://p@[2001:db8::1]:443#V6")
        self.assertEqual(node.server, "2001:db8::1")
        self.assertEqual(node.port, 443)


class TestYamlMini(unittest.TestCase):
    def test_block_and_flow(self):
        text = """
        # 注释
        port: 7890
        allow-lan: true
        name: "带 # 井号的字符串"
        empty:
        flows:
          - {a: 1, b: [x, y], c: "z"}
        nested:
          key: v
          list:
            - one
            - two
        block: |
          line1
          line2
        """
        data = yamlmini.loads(text)
        self.assertEqual(data["port"], 7890)
        self.assertTrue(data["allow-lan"])
        self.assertEqual(data["name"], "带 # 井号的字符串")
        self.assertIsNone(data["empty"])
        self.assertEqual(data["flows"][0]["b"], ["x", "y"])
        self.assertEqual(data["nested"]["list"], ["one", "two"])
        self.assertEqual(data["block"], "line1\nline2")

    def test_roundtrip(self):
        document = {
            "proxies": [
                {"name": "A", "type": "ss", "port": 443, "udp": True, "opts": {"path": "/ws"}},
                {"name": "B", "type": "trojan", "alpn": ["h2"]},
            ],
            "rules": ["MATCH,PROXY"],
            "empty": {},
        }
        text = yamlmini.dumps(document)
        self.assertEqual(yamlmini.loads(text), document)


class TestClashAndSingbox(unittest.TestCase):
    CLASH = """
    mixed-port: 7890
    proxies:
      - name: "HK-01"
        type: trojan
        server: hk.example.com
        port: 443
        password: "your-password"
        sni: hk.example.com
        udp: true
        ws-opts:
          path: /ws
          headers:
            Host: hk.example.com
      - {name: "Naive-1", type: http2, server: naive.example.com, port: 443, username: u, password: p}
      - name: "SS-1"
        type: ss
        server: 1.2.3.4
        port: 8388
        cipher: aes-128-gcm
        password: p
    proxy-groups:
      - name: PROXY
        type: select
        proxies: [HK-01, Naive-1]
    rules:
      - MATCH,PROXY
    """

    SINGBOX = {
        "outbounds": [
            {
                "type": "naive",
                "tag": "NG",
                "server": "n.example.com",
                "server_port": 443,
                "username": "u",
                "password": "p",
                "tls": {"enabled": True, "server_name": "n.example.com"},
            },
            {
                "type": "vless",
                "tag": "VL",
                "server": "1.1.1.1",
                "server_port": 443,
                "uuid": "uuid-1",
                "tls": {"enabled": True, "server_name": "a.com"},
                "transport": {"type": "ws", "path": "/ws", "headers": {"Host": "a.com"}},
            },
            {
                "type": "hysteria2",
                "tag": "H2",
                "server": "h.example.com",
                "server_port": 8443,
                "password": "pw",
                "tls": {"enabled": True, "server_name": "h.example.com"},
            },
            {"type": "selector", "tag": "sel", "outbounds": ["NG"]},
            {"type": "direct", "tag": "direct"},
        ]
    }

    def test_detect(self):
        self.assertEqual(detect_kind(self.CLASH), "clash")
        self.assertEqual(detect_kind(json.dumps(self.SINGBOX)), "singbox")
        self.assertEqual(detect_kind(HTTP2_LINK), "links")

    def test_clash_nodes(self):
        nodes, errors = parse_content(self.CLASH, "auto")
        self.assertEqual(len(nodes), 3)
        self.assertEqual([n.type for n in nodes], ["trojan", "naive", "ss"])
        self.assertEqual(nodes[0].params["ws_path"], "/ws")
        self.assertEqual(nodes[0].params["ws_host"], "hk.example.com")

    def test_singbox_nodes(self):
        nodes, _ = parse_content(json.dumps(self.SINGBOX), "auto")
        self.assertEqual([n.type for n in nodes], ["naive", "vless", "hysteria2"])
        self.assertEqual(nodes[1].params["ws_host"], "a.com")
        self.assertEqual(nodes[2].params["password"], "pw")


class TestMerge(unittest.TestCase):
    def test_dedupe_and_rename(self):
        a = Node("trojan", "T", "t.example.com", 443, {"password": "p"}, source="A")
        b = Node("trojan", "T", "t.example.com", 443, {"password": "p"}, source="B")
        c = Node("trojan", "T", "t.example.com", 443, {"password": "other"}, source="B")
        merged = merge_nodes([a, b, c])
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged[0].name, "T")
        self.assertEqual(merged[1].name, "T-2")

    def test_template(self):
        node = Node("ss", "N", "1.2.3.4", 8388, {"cipher": "aes-128-gcm", "password": "p"}, source="机场A")
        merged = merge_nodes([node], {"template": "{source}-{index:02d}-{type}"})
        self.assertEqual(merged[0].name, "机场A-01-ss")


class TestRender(unittest.TestCase):
    def setUp(self):
        self.nodes = [
            Node("naive", "N-http2", "n.example.com", 443, {"username": "u", "password": "p", "tls": True}),
            Node("trojan", "T", "t.example.com", 443, {"password": "p", "sni": "t.example.com", "tls": True}),
            Node("ss", "S", "1.2.3.4", 8388, {"cipher": "aes-128-gcm", "password": "p"}),
            Node("vless", "V", "v.example.com", 443, {"uuid": "id", "tls": True, "network": "ws", "ws_path": "/ws"}),
        ]

    def test_clash_skips_naive_by_default(self):
        text, stats = build_clash(self.nodes, {})
        data = yamlmini.loads(text)
        types = [p["type"] for p in data["proxies"]]
        self.assertNotIn("naive", types)
        self.assertEqual(stats["skipped"]["naive"], 1)
        self.assertIn("proxy-groups", data)

    def test_clash_include_naive(self):
        text, _ = build_clash(self.nodes, {"include_naive": True})
        data = yamlmini.loads(text)
        self.assertIn("naive", [p["type"] for p in data["proxies"]])

    def test_clash_proxies_only(self):
        text, _ = build_clash(self.nodes, {"full_config": False})
        data = yamlmini.loads(text)
        self.assertEqual(list(data.keys()), ["proxies"])

    def test_singbox_render(self):
        text, stats = build_singbox(self.nodes, {})
        data = json.loads(text)
        types = [o["type"] for o in data["outbounds"]]
        self.assertIn("naive", types)
        self.assertIn("selector", types)
        self.assertIn("urltest", types)
        self.assertEqual(stats["rendered"], 4)

    def test_links_render(self):
        text, stats = build_links(self.nodes)
        lines = [line for line in text.splitlines() if line]
        self.assertEqual(len(lines), 4)
        self.assertTrue(any(line.startswith("naive+https://") for line in lines))
        b64_text, _ = build_base64(self.nodes)
        decoded = base64.b64decode(b64_text).decode()
        self.assertIn("trojan://", decoded)

    def test_link_roundtrip(self):
        for node in self.nodes:
            link = node_to_link(node)
            again = parse_link(link)
            self.assertEqual(again.type, node.type)
            self.assertEqual(again.server, node.server)
            self.assertEqual(again.port, node.port)


def _free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class TestEndToEnd(unittest.TestCase):
    """跑一遍完整流水线：手动源 → 合并 → wbdy 文件 → 3317 订阅接口。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="subgate-"))
        self.store = Store(self.tmp)
        content = "\n".join([
            HTTP2_LINK,
            "trojan://p@t.example.com:443?sni=t.example.com#T",
            "hysteria2://pw@h.example.com:8443#H2",
            "vless://id@v.example.com:443?security=tls&type=ws&path=/ws#V",
        ])
        self.store.add_source(remark="手动节点", kind="links", content=content)

    def test_refresh_writes_wbdy(self):
        result = self.store.refresh()
        self.assertEqual(result["summary"]["total"], 4)
        out = self.store.config.output_dir
        self.assertTrue((out / "all_clash.yaml").exists())
        self.assertTrue((out / "all_singbox.json").exists())
        self.assertTrue((out / "all_base64.txt").exists())
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["sub_port"], 3317)
        self.assertEqual(manifest["panel_port"], 3316)
        clash = yamlmini.loads((out / "all_clash.yaml").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(clash["proxies"]), 3)
        singbox = json.loads((out / "all_singbox.json").read_text(encoding="utf-8"))
        self.assertIn("naive", [o["type"] for o in singbox["outbounds"]])

    def test_sub_server_serves_files(self):
        self.store.refresh()
        self.store.config.set("sub.host", "127.0.0.1")
        port = _free_port()
        self.store.config.set("sub.port", port)
        from subgate.subserver import SubServer

        server = SubServer(self.store)
        server.start_thread()
        try:
            base = "http://127.0.0.1:%d" % port
            for path, needle in (
                ("/clash", b"proxies:"),
                ("/singbox", b"outbounds"),
                ("/base64", b""),
                ("/links", b"trojan://"),
                ("/manifest", b"sub_port"),
            ):
                with urllib.request.urlopen(base + path, timeout=5) as response:
                    body = response.read()
                self.assertEqual(response.status, 200)
                if needle:
                    self.assertIn(needle, body)
            with urllib.request.urlopen(base + "/", timeout=5) as response:
                self.assertIn("SubGate", response.read().decode())
        finally:
            server.shutdown()

    def test_panel_api(self):
        self.store.refresh()
        from subgate.panel import PanelServer

        self.store.config.set("panel.host", "127.0.0.1")
        port = _free_port()
        self.store.config.set("panel.port", port)
        server = PanelServer(self.store)
        server.start_thread()
        try:
            base = "http://127.0.0.1:%d" % port
            with urllib.request.urlopen(base + "/api/status", timeout=5) as response:
                status = json.loads(response.read().decode())
            self.assertEqual(status["ports"]["panel"], port)
            self.assertEqual(status["ports"]["sub"], 3317)
            self.assertEqual(status["summary"]["total"], 4)
            self.assertIn("clash", status["endpoints"])
            with urllib.request.urlopen(base + "/api/nodes", timeout=5) as response:
                nodes = json.loads(response.read().decode())
            self.assertEqual(len(nodes), 4)
            with urllib.request.urlopen(base + "/", timeout=5) as response:
                self.assertIn("SubGate", response.read().decode())
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
