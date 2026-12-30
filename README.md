# SubGate · 多源订阅聚合网关

把 **Clash 订阅**、**sing-box（bingbox）配置** 和 **单条代理节点链接** 里的节点全部收进一个节点池，再去重合并成一份订阅，通过一个固定的对外链接同时输出 Clash / sing-box / Base64 / 明文链接四种格式。

纯 Python 标准库实现，**零第三方依赖**，不需要 pyyaml、requests、flask。

- 管理面板：`http://<host>:3316`
- 对外订阅：`http://<host>:3317`
- 订阅产物目录：`dy/wbdy/`

## 核心特性

- **三类来源一个池**：Clash/mihomo YAML、sing-box JSON、单节点链接（ss / ssr / vmess / vless / trojan / hysteria / hysteria2 / tuic / naive / http / socks5），可混合添加，自动识别类型。
- **`http2://` 就是 naive**：所有解析入口（链接 scheme、Clash `type: http2`、sing-box `"type": "http2"`）统一当作 **naive 的别名**，等价于 `naive+https://`；输出时反向写回 `naive+https://`（QUIC 变体为 `naive+quic://`）。
- **一个对外链接复用四种格式**：`/clash`、`/singbox`、`/base64`、`/links`，路径别名兼容各家客户端。
- **节点去重与重命名**：按协议+服务器+端口+关键凭据去重，支持 `{source}`、`{index:02d}`、`{type}` 命名模板。
- **面板 + 命令行双入口**：网页上管源、刷新、看节点池；命令行适合写进 cron / systemd。
- **可选访问令牌**：`?token=xxx` 或请求头 `X-Sub-Token`。

## 快速开始

```bash
# 1. 进入项目目录（本仓库就是 dy 目录）
cd dy

# 2. 直接把已有订阅或节点链接加进来
python run.py add "https://example.com/api/v1/client/subscribe?token=xxx" --remark "机场A"
python run.py add --nodes-file examples/nodes.txt --type links --remark "自建节点"
python run.py add "https://example.com/singbox.json" --type singbox --remark "singbox源"

# 3. 拉取并生成订阅文件（写入 wbdy/）
python run.py refresh

# 4. 启动面板 3316 + 订阅服务 3317
python run.py serve
```

不带子命令直接 `python run.py` 等于 `serve`。首次启动如果没有 `config.json` 会自动生成默认配置。

### 常用命令

| 命令 | 说明 |
| --- | --- |
| `python run.py serve` | 启动面板（3316）与订阅服务（3317） |
| `python run.py refresh` | 拉取全部订阅并重写 `wbdy/` |
| `python run.py add <url> --type auto|clash|singbox|links --remark 备注` | 添加订阅源 |
| `python run.py add --nodes-file nodes.txt --type links` | 从文件导入多行节点链接 |
| `python run.py sources` | 列出订阅源 |
| `python run.py remove <id>` | 删除订阅源 |
| `python run.py nodes [--json]` | 查看合并后的节点池 |
| `python run.py links --host 1.2.3.4` | 打印对外订阅地址 |

`serve` 还支持 `--panel-port`、`--sub-port`、`--refresh-on-start`、`--no-timer`。

## 对外订阅地址（端口 3317）

| 格式 | 路径 | 适用客户端 |
| --- | --- | --- |
| Clash / mihomo | `/clash`（别名 `/clash.yaml`、`/mihomo`、`/sub/clash`） | Clash Verge、mihomo、FlClash |
| sing-box / bingbox | `/singbox`（别名 `/singbox.json`、`/bingbox`、`/sub/singbox`） | sing-box、SFA、SFI |
| Base64 订阅 | `/base64`（别名 `/v2ray`、`/sub`） | v2rayN、Shadowrocket、小火箭 |
| 明文链接 | `/links` | 任意识别 URI 的客户端 |
| 生成状态 | `/manifest`、`/status` | 自检用 |

根路径 `/` 是一个订阅入口页，直接列出上面四条地址。设了 `sub.token` 后需要在后面拼 `?token=xxx`。

```text
http://1.2.3.4:3317/clash
http://1.2.3.4:3317/singbox
http://1.2.3.4:3317/base64
http://1.2.3.4:3317/links
```

## 面板接口（端口 3316）

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/` | 管理页面 |
| GET | `/api/status` | 端口、节点统计、源状态、订阅地址 |
| GET | `/api/nodes` | 节点池（不含凭据） |
| GET/POST | `/api/sources` | 列出 / 新增订阅源 |
| POST | `/api/sources/<id>` | 修改订阅源 |
| POST | `/api/sources/<id>/toggle` | 启用 / 停用 |
| DELETE | `/api/sources/<id>` | 删除 |
| POST | `/api/refresh` | 立即刷新 |
| GET/POST | `/api/config` | 读 / 写设置 |
| GET | `/api/manifest` | 最近一次的生成清单 |

面板可设 Basic Auth：把 `panel.username` / `panel.password` 填上即生效。

## 目录结构

```text
dy/
├── run.py                     # 入口脚本
├── config.json                # 运行配置（首次启动自动生成，已 gitignore）
├── config.example.json        # 配置模板
├── wbdy/                      # 订阅产物（对外服务读这里）
│   ├── all_clash.yaml         # Clash 完整配置
│   ├── all_clash_proxies.yaml # 只有 proxies，可当 proxy-provider
│   ├── all_singbox.json       # sing-box 完整配置
│   ├── all_links.txt          # 明文节点链接
│   ├── all_base64.txt         # Base64 订阅
│   └── manifest.json          # 生成时间、端口、节点统计
├── data/                      # state.json / nodes.json（运行时生成）
├── examples/                  # 示例输入
├── deploy/subgate.service     # systemd 单元
├── tests/test_core.py         # 单元与端到端测试
└── subgate/
    ├── parsers/               # links.py / clash.py / singbox.py
    ├── render/                # clash_render.py / singbox_render.py / link_render.py
    ├── yamlmini.py            # 纯标准库 YAML 子集解析器（不依赖 PyYAML）
    ├── models.py  merger.py   # 节点模型与合并去重
    ├── fetcher.py  store.py   # 拉取与刷新流水线
    ├── panel.py               # 3316 面板
    ├── subserver.py           # 3317 订阅服务
    └── cli.py                 # 命令行
```

## 配置说明（config.json）

```json
{
  "panel": {"host": "0.0.0.0", "port": 3316, "username": "", "password": ""},
  "sub": {
    "host": "0.0.0.0",
    "port": 3317,
    "output_dir": "wbdy",
    "token": "",
    "public_base": "",
    "update_interval": 6
  },
  "refresh": {"interval": 900, "timeout": 15, "ua": "clash.meta/1.19.4", "max_nodes": 0},
  "render": {
    "clash": {"include_naive": false},
    "singbox": {"enabled": true},
    "links": {"enabled": true}
  }
}
```

- `sub.output_dir` 默认 `wbdy`，相对项目根目录，也就是 **`dy/wbdy`**。
- `sub.public_base` 填上对外域名（如 `http://sub.example.com:3317`）后，面板里展示的订阅地址就用它。
- `refresh.interval` 是自动刷新间隔（秒），`0` 表示不自动刷新。
- `render.clash.include_naive`：默认 `false`，因为**原版 Clash 内核不认 `naive` 类型**，此时会在 `all_clash.yaml` 头部注明“已跳过 Clash 不支持的节点: naive×N”；用 mihomo 并确认支持时可设为 `true`。

## http2 → naive 的判定规则

| 位置 | 写法 | 识别结果 |
| --- | --- | --- |
| 节点链接 | `http2://user:pass@host:443#name` | `type=naive`、`tls=true`、`quic=false` |
| 节点链接 | `naive+https://...` | 同上 |
| 节点链接 | `naive+quic://...` | `type=naive`、`quic=true`（HTTP/3） |
| Clash 配置 | `type: http2` | `type=naive` |
| sing-box 配置 | `"type": "http2"` | `type=naive` |

反向输出：naive 节点统一写成 `naive+https://user:pass@host:port?...#name`，QUIC 节点写 `naive+quic://`，不再回写 `http2://`。

## 测试

```bash
python -m unittest discover -s tests -v
```

共 32 项：http2/naive 别名、各协议链接解析、YAML 子集解析、Clash/sing-box 解析、去重命名、四种渲染、链接↔节点往返、端到端（刷新 → wbdy → 3317 接口 → 3316 API）。

## 部署

```bash
sudo cp -r dy /opt/subgate
sudo cp /opt/subgate/deploy/subgate.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now subgate
```

`deploy/subgate.service` 默认以 `/opt/subgate` 为工作目录，按实际情况改 `WorkingDirectory` 与 `ExecStart`。

## 注意

- `config.json`、`data/`、`wbdy/` 里的产物已加入 `.gitignore`，节点凭据不会进仓库。
- 面向公网部署时请务必设 `sub.token`，并考虑用 Nginx/Caddy 反向代理 + TLS。
- 本项目只做“聚合与分发”，不提供任何节点，也不修改节点本身的参数。

## License

MIT
