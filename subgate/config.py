"""配置读写：``config.json``（默认端口 3316 / 3317）。"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

__all__ = ["DEFAULT_CONFIG", "Config", "project_root", "deep_merge"]

#: 面板默认端口
DEFAULT_PANEL_PORT = 3316
#: 对外订阅默认端口
DEFAULT_SUB_PORT = 3317

DEFAULT_CONFIG = {
    "panel": {
        "host": "0.0.0.0",
        "port": DEFAULT_PANEL_PORT,
        "username": "",
        "password": "",
        "title": "SubGate",
    },
    "sub": {
        "host": "0.0.0.0",
        "port": DEFAULT_SUB_PORT,
        # 订阅文件输出目录，相对项目根目录：dy/wbdy
        "output_dir": "wbdy",
        "token": "",
        "public_base": "",
        "update_interval": 6,
        "userinfo": "",
    },
    "refresh": {
        "interval": 900,
        "timeout": 15,
        "ua": "clash.meta/1.19.4",
        "max_nodes": 0,
    },
    "naming": {"prefix": "", "suffix": "", "template": "", "dedupe": True},
    "render": {
        "clash": {
            "enabled": True,
            "full_config": True,
            "include_naive": False,
            "mixed_port": 7890,
            "allow_lan": True,
            "select_group": "🚀 节点选择",
            "auto_group": "♻️ 自动选择",
            "test_url": "https://www.gstatic.com/generate_204",
            "test_interval": 300,
            "rules": [],
        },
        "singbox": {"enabled": True, "full_config": True},
        "links": {"enabled": True},
    },
    "sources": [],
}


def project_root() -> Path:
    """项目根目录（本包所在目录的上一级，即 ``dy``）。"""
    return Path(__file__).resolve().parent.parent


def deep_merge(base: dict, override: dict) -> dict:
    """把 override 合并进 base 的副本（dict 递归，其余覆盖）。"""
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


class Config:
    """项目配置对象，支持点号读取。"""

    def __init__(self, root=None, filename: str = "config.json"):
        self.root = Path(root) if root else project_root()
        self.path = self.root / filename
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    # ---- 读写 ---------------------------------------------------------- #
    def load(self) -> dict:
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
            if isinstance(raw, dict):
                self.data = deep_merge(DEFAULT_CONFIG, raw)
        return self.data

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    # ---- 取值 ---------------------------------------------------------- #
    def get(self, dotted: str, default=None):
        node = self.data
        for key in dotted.split("."):
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    def set(self, dotted: str, value) -> None:
        keys = dotted.split(".")
        node = self.data
        for key in keys[:-1]:
            node = node.setdefault(key, {})
        node[keys[-1]] = value

    # ---- 常用路径 ------------------------------------------------------ #
    @property
    def output_dir(self) -> Path:
        return self.root / str(self.get("sub.output_dir", "wbdy"))

    @property
    def state_path(self) -> Path:
        return self.root / "data" / "state.json"

    @property
    def panel_port(self) -> int:
        return int(self.get("panel.port", DEFAULT_PANEL_PORT))

    @property
    def sub_port(self) -> int:
        return int(self.get("sub.port", DEFAULT_SUB_PORT))

    @property
    def sources(self) -> list:
        raw = self.data.get("sources")
        return raw if isinstance(raw, list) else []
