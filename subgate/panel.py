"""管理面板：默认监听 3316，提供订阅源管理、刷新、订阅地址和节点预览。"""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from . import __version__
from .store import FILES, MANIFEST, Store

__all__ = ["PanelServer", "serve_panel"]

PAGE = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ · 订阅聚合网关</title>
<style>
:root{--bg:#0e1015;--card:#161a22;--line:#232936;--text:#e6e8ee;--muted:#8b93a3;--accent:#3d8bfd;--ok:#2fbf71;--err:#ef5350}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif}
header{display:flex;justify-content:space-between;align-items:center;padding:18px 28px;border-bottom:1px solid var(--line);position:sticky;top:0;background:rgba(14,16,21,.92);backdrop-filter:blur(8px);z-index:5}
.brand{display:flex;gap:12px;align-items:center}
.logo{width:38px;height:38px;border-radius:10px;background:linear-gradient(135deg,#3d8bfd,#7c4dff);display:grid;place-items:center;font-weight:700;letter-spacing:.5px}
h1{font-size:16px;margin:0}
.brand p{margin:0;color:var(--muted);font-size:12px}
.actions{display:flex;gap:10px;align-items:center}
button{cursor:pointer;border:1px solid var(--line);background:#1d222c;color:var(--text);padding:7px 14px;border-radius:8px;font-size:13px}
button:hover{border-color:#3d8bfd}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}
button.danger{color:#ff8a80;border-color:#3a2326}
button:disabled{opacity:.6;cursor:default}
main{padding:22px 28px 60px;max-width:1180px;margin:0 auto}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin-bottom:20px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.card .k{color:var(--muted);font-size:12px}
.card .v{font-size:22px;font-weight:600;margin-top:4px}
.card .s{color:var(--muted);font-size:12px;margin-top:4px;word-break:break-all}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:18px}
.panel h2{font-size:14px;margin:0 0 12px;display:flex;justify-content:space-between;align-items:center}
.panel h2 small{color:var(--muted);font-weight:400;font-size:12px}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:9px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle}
th{color:var(--muted);font-weight:500}
tr:last-child td{border-bottom:none}
a{color:#6cb2ff;text-decoration:none;word-break:break-all}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;background:#22303f;color:#8fb8e6}
.tag.naive{background:#2b2440;color:#c4a6ff}
.tag.ss,.tag.vmess{background:#1f3326;color:#8fe0a8}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:6px}
.ok{background:var(--ok)}.err{background:var(--err)}.off{background:#55606f}
form.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
form.grid .full{grid-column:1/-1}
input,select,textarea{width:100%;background:#0f1319;border:1px solid var(--line);color:var(--text);border-radius:8px;padding:8px 10px;font:inherit;font-size:13px}
textarea{min-height:64px;resize:vertical}
label{display:block;color:var(--muted);font-size:12px;margin-bottom:4px}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.hint{color:var(--muted);font-size:12px;margin-top:8px}
.toast{position:fixed;right:20px;bottom:20px;background:#1d2531;border:1px solid var(--line);border-left:3px solid var(--accent);padding:10px 16px;border-radius:8px;font-size:13px;opacity:0;transition:.25s;pointer-events:none;max-width:360px}
.toast.show{opacity:1}
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="logo">SG</div>
    <div><h1>SubGate</h1><p>Clash · sing-box · 单节点链接 → 一个订阅</p></div>
  </div>
  <div class="actions">
    <span class="tag" id="portTag">端口 —</span>
    <button class="primary" id="refreshBtn">立即刷新</button>
  </div>
</header>

<main>
  <section class="cards" id="cards"></section>

  <section class="panel">
    <h2>对外订阅地址 <small id="subHint">订阅端口 3317</small></h2>
    <table id="linksTable"><tbody></tbody></table>
    <p class="hint">每行右侧可一键复制。客户端只需填其中任意一条；Base64 适合 v2rayN / Shadowrocket 等通用客户端。</p>
  </section>

  <section class="panel">
    <h2>订阅源 <small id="srcCount"></small></h2>
    <form class="grid" id="srcForm">
      <div class="full"><label>订阅链接（http/https，可留空只填下方节点内容）</label><input id="fUrl" placeholder="https://example.com/api/v1/client/subscribe?token=..."></div>
      <div><label>备注</label><input id="fRemark" placeholder="例如：机场 A / 自建"></div>
      <div><label>类型</label>
        <select id="fType">
          <option value="auto">自动识别</option>
          <option value="clash">Clash / mihomo</option>
          <option value="singbox">sing-box / bingbox</option>
          <option value="links">节点链接 / base64</option>
        </select>
      </div>
      <div class="full"><label>手动节点内容（可选，支持 ss/vmess/vless/trojan/hysteria2/tuic/naive/http2 等任意多行）</label><textarea id="fContent" placeholder="http2://user:pass@example.com:443#节点名"></textarea></div>
      <div class="full"><div class="row"><button class="primary" type="submit">添加订阅源</button><span class="hint">http2:// 会被当作 naive 的别名，等价于 naive+https://</span></div></div>
    </form>
    <table id="srcTable" style="margin-top:14px"><thead><tr><th>状态</th><th>备注</th><th>地址 / 内容</th><th>节点</th><th style="width:150px">操作</th></tr></thead><tbody></tbody></table>
  </section>

  <section class="panel">
    <h2>节点池 <small id="nodeHint"></small></h2>
    <div class="row" style="margin-bottom:10px"><input id="search" placeholder="搜索名称 / 服务器 / 协议…" style="max-width:320px"></div>
    <table id="nodeTable"><thead><tr><th>名称</th><th>协议</th><th>服务器</th><th>端口</th><th>来源</th></tr></thead><tbody></tbody></table>
  </section>

  <section class="panel">
    <h2>设置</h2>
    <form class="grid" id="cfgForm">
      <div><label>订阅访问令牌（留空表示不校验）</label><input id="cToken" placeholder="可选"></div>
      <div><label>对外订阅域名（留空自动用当前访问地址 + 3317）</label><input id="cBase" placeholder="http://1.2.3.4:3317"></div>
      <div><label>自动刷新间隔（秒，0 表示不自动刷新）</label><input id="cInterval" type="number" min="0"></div>
      <div><label>拉取订阅用的 UA</label><input id="cUa"></div>
      <div class="full"><div class="row"><button class="primary" type="submit">保存设置</button><span class="hint" id="outDir"></span></div></div>
    </form>
  </section>
</main>
<div class="toast" id="toast"></div>

<script>
let STATUS = null;
let NODES = [];
const $ = (id) => document.getElementById(id);

function toast(msg){
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(window.__t);
  window.__t = setTimeout(() => el.classList.remove('show'), 2600);
}
async function api(path, opts){
  const init = Object.assign({headers: {'Content-Type': 'application/json'}}, opts || {});
  const res = await fetch(path, init);
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch(e) { data = {raw: text}; }
  if (!res.ok) throw new Error((data && (data.error || data.raw)) || ('HTTP ' + res.status));
  return data;
}
function esc(s){
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function copyText(text){
  navigator.clipboard.writeText(text).then(() => toast('已复制')).catch(() => toast('复制失败，请手动选择'));
}

async function load(){
  STATUS = await api('/api/status');
  NODES = await api('/api/nodes');
  render();
}
function render(){
  const st = STATUS;
  $('portTag').textContent = '面板 ' + st.ports.panel + ' · 订阅 ' + st.ports.sub;
  $('subHint').textContent = '订阅端口 ' + st.ports.sub;
  $('outDir').textContent = '订阅文件输出目录：' + st.output_dir;

  const summary = st.summary || {total: 0, by_type: {}};
  const typeLine = Object.entries(summary.by_type || {}).map(([k, v]) => k + ' × ' + v).join(' · ') || '暂无节点';
  $('cards').innerHTML = [
    card('节点总数', summary.total || 0, st.last_refresh ? '上次刷新 ' + st.last_refresh : '尚未刷新'),
    card('订阅源', (st.sources || []).length, '已启用 ' + (st.sources || []).filter(s => s.enabled).length + ' 个'),
    card('协议分布', Object.keys(summary.by_type || {}).length, typeLine),
    card('订阅服务', '3317', st.settings.token_set ? '已开启令牌校验' : '未设令牌')
  ].join('');

  const links = st.endpoints;
  const rows = [
    ['Clash / mihomo', links.clash],
    ['sing-box / bingbox', links.singbox],
    ['Base64（通用）', links.base64],
    ['明文链接', links.links],
    ['生成状态 manifest', links.manifest]
  ].map(([label, url]) => '<tr><td style="width:180px">' + esc(label) + '</td><td class="mono"><a href="' + esc(url) + '" target="_blank">' + esc(url) + '</a></td><td style="width:70px"><button data-copy="' + esc(url) + '">复制</button></td></tr>').join('');
  $('linksTable').querySelector('tbody').innerHTML = rows;
  $('linksTable').querySelectorAll('button[data-copy]').forEach(btn => btn.onclick = () => copyText(btn.dataset.copy));

  const sources = st.sources || [];
  $('srcCount').textContent = '共 ' + sources.length + ' 个';
  $('srcTable').querySelector('tbody').innerHTML = sources.length ? sources.map(s => {
    const state = s.stats || {};
    const dot = !s.enabled ? 'off' : (state.ok ? 'ok' : 'err');
    const info = state.ok ? (state.count + ' 个节点') : (state.error || '待刷新');
    const target = s.url ? '<span class="mono">' + esc(s.url) + '</span>' : '<span class="tag">手动节点</span>';
    return '<tr><td><span class="dot ' + dot + '"></span>' + (s.enabled ? '启用' : '停用') + '</td>'
      + '<td>' + esc(s.remark) + '<div class="hint">' + esc(s.type) + '</div></td>'
      + '<td>' + target + '<div class="hint">' + esc(info) + '</div></td>'
      + '<td>' + (state.count || 0) + '</td>'
      + '<td><div class="row"><button data-toggle="' + s.id + '">' + (s.enabled ? '停用' : '启用') + '</button>'
      + '<button class="danger" data-del="' + s.id + '">删除</button></div></td></tr>';
  }).join('') : '<tr><td colspan="5" class="hint">还没有订阅源，先在上面添加一个吧。</td></tr>';
  $('srcTable').querySelectorAll('button[data-del]').forEach(btn => btn.onclick = () => delSource(btn.dataset.del));
  $('srcTable').querySelectorAll('button[data-toggle]').forEach(btn => btn.onclick = () => toggleSource(btn.dataset.toggle));

  $('cToken').value = st.settings.token || '';
  $('cBase').value = st.settings.public_base || '';
  $('cInterval').value = st.settings.auto_interval;
  $('cUa').value = st.settings.ua || '';
  renderNodes();
}
function card(k, v, s){
  return '<div class="card"><div class="k">' + esc(k) + '</div><div class="v">' + esc(v) + '</div><div class="s">' + esc(s) + '</div></div>';
}
function renderNodes(){
  const q = ($('search').value || '').toLowerCase();
  const list = NODES.filter(n => !q || [n.name, n.server, n.type, n.source].join(' ').toLowerCase().includes(q));
  $('nodeHint').textContent = '显示 ' + Math.min(list.length, 300) + ' / ' + NODES.length + ' 个';
  $('nodeTable').querySelector('tbody').innerHTML = list.slice(0, 300).map(n => {
    const cls = n.type === 'naive' ? 'tag naive' : 'tag ' + n.type;
    return '<tr><td>' + esc(n.name) + '</td><td><span class="' + cls + '">' + esc(n.type) + '</span></td>'
      + '<td class="mono">' + esc(n.server) + '</td><td>' + esc(n.port) + '</td><td class="hint">' + esc(n.source) + '</td></tr>';
  }).join('') || '<tr><td colspan="5" class="hint">节点池为空，点右上角「立即刷新」。</td></tr>';
}

async function refreshNow(){
  const btn = $('refreshBtn');
  btn.disabled = true; btn.textContent = '刷新中…';
  try {
    const result = await api('/api/refresh', {method: 'POST'});
    const failed = (result.sources || []).filter(s => !s.ok);
    toast('刷新完成：' + (result.summary ? result.summary.total : 0) + ' 个节点' + (failed.length ? '，' + failed.length + ' 个源失败' : ''));
    await load();
  } catch (e) {
    toast('刷新失败：' + e.message);
  } finally {
    btn.disabled = false; btn.textContent = '立即刷新';
  }
}
async function addSource(ev){
  ev.preventDefault();
  try {
    await api('/api/sources', {method: 'POST', body: JSON.stringify({
      url: $('fUrl').value.trim(),
      remark: $('fRemark').value.trim(),
      type: $('fType').value,
      content: $('fContent').value.trim()
    })});
    $('fUrl').value = ''; $('fRemark').value = ''; $('fContent').value = '';
    toast('已添加，记得点「立即刷新」');
    await load();
  } catch (e) { toast('添加失败：' + e.message); }
}
async function delSource(id){
  if (!confirm('确定删除这个订阅源？')) return;
  try { await api('/api/sources/' + id, {method: 'DELETE'}); toast('已删除'); await load(); }
  catch (e) { toast('删除失败：' + e.message); }
}
async function toggleSource(id){
  try { await api('/api/sources/' + id + '/toggle', {method: 'POST'}); await load(); }
  catch (e) { toast('操作失败：' + e.message); }
}
async function saveConfig(ev){
  ev.preventDefault();
  try {
    await api('/api/config', {method: 'POST', body: JSON.stringify({
      token: $('cToken').value.trim(),
      public_base: $('cBase').value.trim(),
      auto_interval: Number($('cInterval').value || 0),
      ua: $('cUa').value.trim()
    })});
    toast('设置已保存');
    await load();
  } catch (e) { toast('保存失败：' + e.message); }
}

$('refreshBtn').onclick = refreshNow;
$('srcForm').onsubmit = addSource;
$('cfgForm').onsubmit = saveConfig;
$('search').oninput = renderNodes;
load().catch(e => toast('加载失败：' + e.message));
</script>
</body>
</html>
"""


class _PanelHandler(BaseHTTPRequestHandler):
    server_version = "SubGate-Panel"
    protocol_version = "HTTP/1.1"

    store: Store = None

    # ---- 基础 -------------------------------------------------------- #
    def _send(self, status: int, body, content_type: str = "application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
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

    def _auth_ok(self) -> bool:
        username = str(self.store.config.get("panel.username") or "").strip()
        password = str(self.store.config.get("panel.password") or "").strip()
        if not username and not password:
            return True
        header = self.headers.get("Authorization") or ""
        if not header.startswith("Basic "):
            return False
        try:
            raw = base64.b64decode(header[6:]).decode("utf-8", "ignore")
        except ValueError:
            return False
        supplied_user, _, supplied_pass = raw.partition(":")
        return supplied_user == username and supplied_pass == password

    def _require_auth(self) -> bool:
        if self._auth_ok():
            return True
        self._send(
            401,
            {"error": "需要登录"},
            extra={"WWW-Authenticate": 'Basic realm="SubGate"'},
        )
        return False

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    # ---- GET --------------------------------------------------------- #
    def do_GET(self):  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query, keep_blank_values=True)

        if path == "/":
            if not self._require_auth():
                return
            html = PAGE.replace("__TITLE__", str(self.store.config.get("panel.title") or "SubGate"))
            self._send(200, html, "text/html; charset=utf-8")
            return

        if not path.startswith("/api/"):
            self._send(404, {"error": "not found"})
            return
        if not self._require_auth():
            return

        if path == "/api/status":
            self._send(200, self._status_payload())
            return
        if path == "/api/nodes":
            nodes = self.store.nodes or self.store.load_node_index()
            payload = [
                node.as_dict() if hasattr(node, "as_dict") else node for node in nodes
            ]
            self._send(200, payload)
            return
        if path == "/api/sources":
            self._send(200, self.store.sources())
            return
        if path == "/api/config":
            self._send(200, self._settings_payload())
            return
        if path == "/api/manifest":
            manifest = self.store.config.output_dir / MANIFEST
            if manifest.exists():
                self._send(200, manifest.read_text(encoding="utf-8"), "application/json; charset=utf-8")
            else:
                self._send(404, {"error": "尚未生成"})
            return
        self._send(404, {"error": "not found", "path": path})

    # ---- POST -------------------------------------------------------- #
    def do_POST(self):  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        if not path.startswith("/api/"):
            self._send(404, {"error": "not found"})
            return
        if not self._require_auth():
            return

        if path == "/api/sources":
            data = self._read_json()
            try:
                source = self.store.add_source(
                    url=str(data.get("url") or ""),
                    kind=str(data.get("type") or "auto"),
                    remark=str(data.get("remark") or ""),
                    content=str(data.get("content") or ""),
                    ua=str(data.get("ua") or ""),
                    enabled=bool(data.get("enabled", True)),
                )
            except ValueError as exc:
                self._send(400, {"error": str(exc)})
                return
            self._send(200, source)
            return

        if path.startswith("/api/sources/"):
            parts = path[len("/api/sources/") :].split("/")
            source_id = parts[0]
            action = parts[1] if len(parts) > 1 else ""
            try:
                if action == "toggle":
                    source = self.store.get_source(source_id)
                    if source is None:
                        self._send(404, {"error": "订阅源不存在"})
                        return
                    self._send(200, self.store.update_source(source_id, enabled=not source.get("enabled", True)))
                    return
                data = self._read_json()
                self._send(200, self.store.update_source(source_id, **data))
            except KeyError as exc:
                self._send(404, {"error": str(exc)})
            return

        if path == "/api/refresh":
            data = self._read_json()
            only = data.get("only") or None
            if isinstance(only, str):
                only = [only]
            try:
                result = self.store.refresh(only=only)
            except OSError as exc:
                self._send(500, {"error": "刷新失败: %s" % exc})
                return
            self._send(200, result)
            return

        if path == "/api/config":
            data = self._read_json()
            mapping = {
                "token": "sub.token",
                "public_base": "sub.public_base",
                "auto_interval": "refresh.interval",
                "ua": "refresh.ua",
                "userinfo": "sub.userinfo",
                "prefix": "naming.prefix",
                "suffix": "naming.suffix",
            }
            for key, dotted in mapping.items():
                if key in data:
                    value = data[key]
                    if key == "auto_interval":
                        try:
                            value = int(value)
                        except (TypeError, ValueError):
                            value = 0
                    self.store.config.set(dotted, value)
            self.store.config.save()
            self._send(200, {"ok": True, "settings": self._settings_payload()})
            return

        self._send(404, {"error": "not found", "path": path})

    # ---- DELETE ------------------------------------------------------ #
    def do_DELETE(self):  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        if not self._require_auth():
            return
        if path.startswith("/api/sources/"):
            source_id = path[len("/api/sources/") :]
            ok = self.store.delete_source(source_id)
            self._send(200 if ok else 404, {"ok": ok})
            return
        self._send(404, {"error": "not found"})

    # ---- 内部 -------------------------------------------------------- #
    def _settings_payload(self) -> dict:
        cfg = self.store.config
        return {
            "token": str(cfg.get("sub.token") or ""),
            "token_set": bool(str(cfg.get("sub.token") or "").strip()),
            "public_base": str(cfg.get("sub.public_base") or ""),
            "auto_interval": int(cfg.get("refresh.interval") or 0),
            "ua": str(cfg.get("refresh.ua") or ""),
            "userinfo": str(cfg.get("sub.userinfo") or ""),
            "prefix": str(cfg.get("naming.prefix") or ""),
            "suffix": str(cfg.get("naming.suffix") or ""),
            "ports": {"panel": cfg.panel_port, "sub": cfg.sub_port},
        }

    def _status_payload(self) -> dict:
        store = self.store
        cfg = store.config
        host = self.headers.get("Host") or ""
        stats = store.state.get("source_stats") or {}
        sources = []
        for source in store.sources():
            item = dict(source)
            item["stats"] = stats.get(source.get("id"), {})
            sources.append(item)
        files = {}
        for filename in list(FILES.values()) + [MANIFEST]:
            path = cfg.output_dir / filename
            files[filename] = path.stat().st_size if path.exists() else 0
        return {
            "version": __version__,
            "ports": {"panel": cfg.panel_port, "sub": cfg.sub_port},
            "last_refresh": store.state.get("last_refresh", ""),
            "summary": store.state.get("summary", {"total": 0, "by_type": {}}),
            "sources": sources,
            "endpoints": store.endpoints(host),
            "output_dir": str(cfg.output_dir),
            "files": files,
            "settings": self._settings_payload(),
        }

    def log_message(self, fmt, *args):
        return


def _make_handler(store: Store):
    class Handler(_PanelHandler):
        pass

    Handler.store = store
    return Handler


class PanelServer:
    """面板服务封装（3316）。"""

    def __init__(self, store: Store):
        config = store.config
        host = str(config.get("panel.host") or "0.0.0.0")
        port = config.panel_port
        self.httpd = ThreadingHTTPServer((host, port), _make_handler(store))
        self.httpd.daemon_threads = True

    def serve_forever(self) -> None:
        self.httpd.serve_forever()

    def start_thread(self) -> threading.Thread:
        thread = threading.Thread(target=self.serve_forever, name="subgate-panel", daemon=True)
        thread.start()
        return thread

    def shutdown(self) -> None:
        self.httpd.shutdown()


def serve_panel(store: Store) -> None:
    server = PanelServer(store)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
