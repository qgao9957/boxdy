"""状态与产出物管理：源列表、刷新流水线、wbdy 订阅文件写入。"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime
from pathlib import Path

from . import parsers
from .config import Config
from .fetcher import FetchError, fetch_text
from .merger import merge_nodes, summarize
from .render import (
    build_base64,
    build_clash,
    build_clash_proxies,
    build_links,
    build_singbox,
)

__all__ = ["Store"]

#: wbdy 里的文件名
FILES = {
    "clash": "all_clash.yaml",
    "clash_proxies": "all_clash_proxies.yaml",
    "singbox": "all_singbox.json",
    "links": "all_links.txt",
    "base64": "all_base64.txt",
}

MANIFEST = "manifest.json"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Store:
    """一个进程内共享的数据仓库。"""

    def __init__(self, root=None):
        self.config = Config(root)
        self.root = self.config.root
        self.nodes: list = []
        self.state: dict = {}
        self.load_state()

    # ------------------------------------------------------------------ #
    # 状态文件
    # ------------------------------------------------------------------ #
    @property
    def state_path(self) -> Path:
        return self.config.state_path

    def load_state(self) -> dict:
        path = self.state_path
        if path.exists():
            try:
                self.state = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.state = {}
        if not isinstance(self.state, dict):
            self.state = {}
        self.state.setdefault("source_stats", {})
        return self.state

    def save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(self.state_path, json.dumps(self.state, ensure_ascii=False, indent=2))

    # ------------------------------------------------------------------ #
    # 订阅源
    # ------------------------------------------------------------------ #
    def sources(self) -> list:
        return self.config.sources

    def get_source(self, source_id: str):
        for source in self.sources():
            if source.get("id") == source_id:
                return source
        return None

    def add_source(
        self,
        url: str = "",
        kind: str = "auto",
        remark: str = "",
        content: str = "",
        ua: str = "",
        enabled: bool = True,
    ) -> dict:
        url = (url or "").strip()
        content = (content or "").strip()
        if not url and not content:
            raise ValueError("订阅地址或节点内容不能同时为空")
        if url and not url.lower().startswith(("http://", "https://")):
            raise ValueError("订阅地址必须以 http:// 或 https:// 开头")
        source = {
            "id": uuid.uuid4().hex[:8],
            "remark": (remark or "").strip() or ("手动节点" if content else "订阅源"),
            "url": url,
            "type": kind or "auto",
            "ua": (ua or "").strip(),
            "enabled": bool(enabled),
            "content": content,
            "created_at": _now(),
        }
        self.config.data.setdefault("sources", []).append(source)
        self.config.save()
        return source

    def update_source(self, source_id: str, **fields) -> dict:
        source = self.get_source(source_id)
        if source is None:
            raise KeyError("订阅源不存在: %s" % source_id)
        for key in ("remark", "url", "type", "ua", "enabled", "content"):
            if key in fields and fields[key] is not None:
                source[key] = fields[key]
        self.config.save()
        return source

    def delete_source(self, source_id: str) -> bool:
        sources = self.sources()
        for index, source in enumerate(sources):
            if source.get("id") == source_id:
                sources.pop(index)
                self.config.save()
                return True
        return False

    # ------------------------------------------------------------------ #
    # 刷新流水线
    # ------------------------------------------------------------------ #
    def refresh(self, only=None, write: bool = True) -> dict:
        """拉取全部启用的订阅源，合并后写入 wbdy。"""
        cfg = self.config
        default_ua = str(cfg.get("refresh.ua") or "")
        timeout = int(cfg.get("refresh.timeout") or 15)
        results: dict = {}
        collected: list = []

        for source in self.sources():
            source_id = source.get("id") or uuid.uuid4().hex[:8]
            label = source.get("remark") or source_id
            if only and source_id not in only:
                continue
            stats = {
                "id": source_id,
                "remark": label,
                "url": source.get("url", ""),
                "ok": False,
                "count": 0,
                "error": "",
                "updated_at": _now(),
            }
            if not source.get("enabled", True):
                stats["error"] = "已停用"
                results[source_id] = stats
                continue
            try:
                content = source.get("content") or ""
                if not content:
                    content = fetch_text(source.get("url", ""), source.get("ua") or default_ua, timeout)
                nodes, errors = parsers.parse_content(
                    content, source.get("type") or "auto", source=label
                )
                if nodes:
                    collected.extend(nodes)
                    stats["ok"] = True
                    stats["count"] = len(nodes)
                if errors:
                    stats["error"] = "；".join(str(e) for e in errors[:3])
                elif not nodes:
                    stats["error"] = "没有解析到节点"
            except FetchError as exc:
                stats["error"] = str(exc)
            except (ValueError, OSError) as exc:
                stats["error"] = "处理失败: %s" % exc
            results[source_id] = stats

        merged = merge_nodes(
            collected,
            naming=cfg.data.get("naming") or {},
            limit=int(cfg.get("refresh.max_nodes") or 0),
        )
        summary = summarize(merged)
        render_stats = {}
        if write:
            render_stats = self.write_outputs(merged)
        self.nodes = merged

        self.state["last_refresh"] = _now()
        self.state["summary"] = summary
        self.state["source_stats"] = {
            **self.state.get("source_stats", {}),
            **results,
        }
        self.state["render"] = render_stats
        self.state["files"] = {key: FILES[key] for key in FILES}
        self.save_state()
        self.persist_node_index(merged)
        return {
            "last_refresh": self.state["last_refresh"],
            "summary": summary,
            "sources": results,
            "render": render_stats,
        }

    def write_outputs(self, nodes) -> dict:
        """渲染并写入 wbdy 目录，返回各格式的统计。"""
        cfg = self.config
        out_dir = cfg.output_dir
        out_dir.mkdir(parents=True, exist_ok=True)
        render_stats: dict = {}

        if cfg.get("render.clash.enabled", True):
            clash_cfg = cfg.get("render.clash") or {}
            text, stats = build_clash(nodes, clash_cfg)
            _atomic_write(out_dir / FILES["clash"], text)
            text_only, _ = build_clash_proxies(nodes, clash_cfg)
            _atomic_write(out_dir / FILES["clash_proxies"], text_only)
            render_stats["clash"] = stats

        if cfg.get("render.singbox.enabled", True):
            text, stats = build_singbox(nodes, cfg.get("render.singbox") or {})
            _atomic_write(out_dir / FILES["singbox"], text)
            render_stats["singbox"] = stats

        if cfg.get("render.links.enabled", True):
            text, stats = build_links(nodes)
            _atomic_write(out_dir / FILES["links"], text)
            render_stats["links"] = stats
            b64, b64_stats = build_base64(nodes)
            _atomic_write(out_dir / FILES["base64"], b64)
            render_stats["base64"] = b64_stats

        manifest = {
            "generated_at": _now(),
            "panel_port": cfg.panel_port,
            "sub_port": cfg.sub_port,
            "summary": summarize(nodes),
            "render": render_stats,
            "files": FILES,
            "endpoints": {
                "clash": "/clash",
                "singbox": "/singbox",
                "base64": "/base64",
                "links": "/links",
            },
        }
        _atomic_write(out_dir / MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        return render_stats

    def persist_node_index(self, nodes) -> None:
        """把节点索引（不含密码）写到 data/nodes.json，方便面板重启后查看。"""
        index = [
            {
                "name": node.display_name,
                "type": node.type,
                "server": node.server,
                "port": node.port,
                "source": node.source,
            }
            for node in nodes
        ]
        _atomic_write(
            self.root / "data" / "nodes.json",
            json.dumps(index, ensure_ascii=False, indent=2),
        )

    def load_node_index(self) -> list:
        path = self.root / "data" / "nodes.json"
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return data if isinstance(data, list) else []

    # ------------------------------------------------------------------ #
    # 对外订阅地址
    # ------------------------------------------------------------------ #
    def endpoints(self, host: str = "") -> dict:
        """生成对外订阅地址（端口固定用 ``sub.port``，默认 3317）。"""
        base = str(self.config.get("sub.public_base") or "").strip()
        if not base:
            host = (host or "127.0.0.1").split(":")[0]
            base = "http://%s:%d" % (host, self.config.sub_port)
        base = base.rstrip("/")
        token = str(self.config.get("sub.token") or "").strip()
        suffix = ("?token=%s" % token) if token else ""
        return {
            "base": base,
            "port": self.config.sub_port,
            "panel_port": self.config.panel_port,
            "clash": base + "/clash" + suffix,
            "singbox": base + "/singbox" + suffix,
            "base64": base + "/base64" + suffix,
            "links": base + "/links" + suffix,
            "manifest": base + "/manifest" + suffix,
        }
