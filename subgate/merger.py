"""节点合并：判重、命名、限额、统计。"""

from __future__ import annotations

__all__ = ["merge_nodes", "summarize"]


def merge_nodes(nodes, naming: dict | None = None, limit: int = 0):
    """把来自多个来源的节点合并成一个池。

    * 按 ``(协议, 服务器, 端口, 凭据)`` 判重（可用 ``dedupe=false`` 关闭）
    * 支持 ``prefix`` / ``suffix`` / ``template`` 改名，模板变量：
      ``{index} {name} {type} {server} {port} {source}``
    * 重名自动追加 ``-2``、``-3``……
    """
    naming = naming or {}
    dedupe = bool(naming.get("dedupe", True))
    prefix = str(naming.get("prefix") or "")
    suffix = str(naming.get("suffix") or "")
    template = str(naming.get("template") or "")

    merged = []
    seen = set()
    used_names = set()

    for index, node in enumerate(nodes, 1):
        if dedupe:
            fingerprint = node.fingerprint()
            if fingerprint in seen:
                continue
            seen.add(fingerprint)

        base = node.display_name
        if template:
            try:
                base = template.format(
                    index=index,
                    name=base,
                    type=node.type,
                    server=node.server,
                    port=node.port,
                    source=node.source or "",
                )
            except (KeyError, IndexError, ValueError):
                base = node.display_name
        candidate = "%s%s%s" % (prefix, base, suffix) if (prefix or suffix) else base
        final = candidate
        counter = 2
        while final in used_names:
            final = "%s-%d" % (candidate, counter)
            counter += 1
        used_names.add(final)
        node.name = final
        merged.append(node)
        if limit and len(merged) >= limit:
            break
    return merged


def summarize(nodes) -> dict:
    """统计节点数量。"""
    by_type: dict = {}
    by_source: dict = {}
    for node in nodes:
        by_type[node.type] = by_type.get(node.type, 0) + 1
        key = node.source or "未标注"
        by_source[key] = by_source.get(key, 0) + 1
    return {
        "total": len(nodes),
        "by_type": dict(sorted(by_type.items(), key=lambda kv: (-kv[1], kv[0]))),
        "by_source": by_source,
    }
