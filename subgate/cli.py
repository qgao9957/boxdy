"""命令行入口：``python run.py <命令>``。"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .config import Config
from .store import Store


def _ensure_config(root: Path) -> Store:
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.json"
    if not config_path.exists():
        Config(root).save()
    return Store(root)


def _print_summary(result: dict) -> None:
    summary = result.get("summary") or {}
    print("刷新时间: %s" % result.get("last_refresh", "-"))
    print("节点总数: %d" % summary.get("total", 0))
    if summary.get("by_type"):
        print("协议分布: " + ", ".join("%s=%d" % (k, v) for k, v in summary["by_type"].items()))
    for source in (result.get("sources") or {}).values():
        flag = "OK " if source.get("ok") else "ERR"
        detail = source.get("error") or "%d 个节点" % source.get("count", 0)
        print("  [%s] %-14s %s" % (flag, source.get("remark", ""), detail))


# --------------------------------------------------------------------------- #
# 子命令
# --------------------------------------------------------------------------- #
def cmd_serve(args) -> int:
    store = _ensure_config(Path(args.root))
    cfg = store.config
    if args.panel_port:
        cfg.set("panel.port", args.panel_port)
    if args.sub_port:
        cfg.set("sub.port", args.sub_port)

    from .panel import PanelServer
    from .subserver import SubServer

    try:
        panel = PanelServer(store)
        sub = SubServer(store)
    except OSError as exc:
        print("启动失败：%s（端口可能已被占用）" % exc)
        return 1

    panel.start_thread()
    sub.start_thread()

    if args.refresh_on_start or not (cfg.output_dir / "manifest.json").exists():
        print("首次拉取订阅…")
        try:
            _print_summary(store.refresh())
        except OSError as exc:
            print("刷新失败：%s" % exc)

    interval = int(cfg.get("refresh.interval") or 0)
    if interval > 0 and not args.no_timer:
        def loop():
            while True:
                time.sleep(interval)
                try:
                    print("[自动刷新] %s" % time.strftime("%H:%M:%S"))
                    _print_summary(store.refresh())
                except Exception as exc:  # noqa: BLE001 - 后台线程不允许退出
                    print("[自动刷新] 失败: %s" % exc)

        threading.Thread(target=loop, name="subgate-timer", daemon=True).start()

    print("SubGate %s 已启动" % __version__)
    print("  面板:    http://127.0.0.1:%d" % cfg.panel_port)
    print("  订阅服务: http://127.0.0.1:%d/clash  (singbox / base64 / links)" % cfg.sub_port)
    print("  输出目录: %s" % cfg.output_dir)
    print("  Ctrl+C 退出")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\n正在退出…")
    finally:
        panel.shutdown()
        sub.shutdown()
    return 0


def cmd_refresh(args) -> int:
    store = _ensure_config(Path(args.root))
    _print_summary(store.refresh())
    return 0


def cmd_sources(args) -> int:
    store = _ensure_config(Path(args.root))
    sources = store.sources()
    if not sources:
        print("还没有订阅源，用 `python run.py add <url>` 添加。")
        return 0
    for source in sources:
        print(
            "%s  %-4s %-16s %s"
            % (
                source.get("id"),
                "启用" if source.get("enabled", True) else "停用",
                source.get("remark", ""),
                source.get("url") or "（手动节点）",
            )
        )
    return 0


def cmd_add(args) -> int:
    store = _ensure_config(Path(args.root))
    content = ""
    if args.nodes_file:
        content = Path(args.nodes_file).read_text(encoding="utf-8")
    source = store.add_source(
        url=args.url or "",
        kind=args.type,
        remark=args.remark,
        content=content,
        ua=args.ua,
    )
    print("已添加订阅源 %s（%s）" % (source["id"], source["remark"]))
    if not args.no_refresh:
        _print_summary(store.refresh(only=[source["id"]]))
    return 0


def cmd_remove(args) -> int:
    store = _ensure_config(Path(args.root))
    ok = store.delete_source(args.id)
    print("已删除" if ok else "未找到该订阅源")
    return 0 if ok else 1


def cmd_nodes(args) -> int:
    store = _ensure_config(Path(args.root))
    if not store.nodes:
        path = store.root / "data" / "nodes.json"
        if path.exists():
            import json

            store.nodes = json.loads(path.read_text(encoding="utf-8"))
    nodes = store.nodes
    if args.json:
        import json

        print(json.dumps(nodes, ensure_ascii=False, indent=2))
        return 0
    print("共 %d 个节点" % len(nodes))
    for index, node in enumerate(nodes, 1):
        name = node.get("name") if isinstance(node, dict) else node.display_name
        ntype = node.get("type") if isinstance(node, dict) else node.type
        server = node.get("server") if isinstance(node, dict) else node.server
        port = node.get("port") if isinstance(node, dict) else node.port
        print("%3d. [%-8s] %-28s %s:%s" % (index, ntype, str(name)[:28], server, port))
    return 0


def cmd_links(args) -> int:
    store = _ensure_config(Path(args.root))
    endpoints = store.endpoints(args.host or "127.0.0.1")
    for key in ("clash", "singbox", "base64", "links"):
        print("%-8s %s" % (key, endpoints[key]))
    return 0


# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="subgate", description="SubGate · 多源订阅聚合网关")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent), help="项目目录")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="启动面板（3316）与订阅服务（3317）")
    serve.add_argument("--panel-port", type=int, help="面板端口，默认 3316")
    serve.add_argument("--sub-port", type=int, help="订阅端口，默认 3317")
    serve.add_argument("--refresh-on-start", action="store_true", help="启动时先拉一次订阅")
    serve.add_argument("--no-timer", action="store_true", help="关闭自动刷新")
    serve.set_defaults(func=cmd_serve)

    refresh = sub.add_parser("refresh", help="拉取全部订阅并重新生成 wbdy 文件")
    refresh.set_defaults(func=cmd_refresh)

    sources = sub.add_parser("sources", help="列出订阅源")
    sources.set_defaults(func=cmd_sources)

    add = sub.add_parser("add", help="添加订阅源")
    add.add_argument("url", nargs="?", default="", help="订阅地址")
    add.add_argument("--type", default="auto", choices=["auto", "clash", "singbox", "links"])
    add.add_argument("--remark", default="", help="备注")
    add.add_argument("--ua", default="", help="自定义 UA")
    add.add_argument("--nodes-file", default="", help="从这个文件读入节点链接（可代替 url）")
    add.add_argument("--no-refresh", action="store_true", help="加完不立即刷新")
    add.set_defaults(func=cmd_add)

    remove = sub.add_parser("remove", help="删除订阅源")
    remove.add_argument("id")
    remove.set_defaults(func=cmd_remove)

    nodes = sub.add_parser("nodes", help="列出节点池")
    nodes.add_argument("--json", action="store_true")
    nodes.set_defaults(func=cmd_nodes)

    links = sub.add_parser("links", help="打印对外订阅地址")
    links.add_argument("--host", default="", help="对外域名/IP，默认 127.0.0.1")
    links.set_defaults(func=cmd_links)

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = ["serve"]
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
