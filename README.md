# boxdy · 多源订阅聚合网关

把**多个 Clash 订阅**、**多个 sing-box（兼容 bingbox）配置**、**一条条散装代理节点链接**里的节点，
全部抽出来汇成一个节点池，再去重、改名、渲染成一份对外订阅地址。
客户端只需要填一个链接，就能拿到你所有机场、自建和零散节点的合集。

纯 Python 标准库实现，**零第三方依赖**，Python 3.9+ 直接跑。

## 核心特性

- **三类来源统一入口**：Clash / mihomo YAML、sing-box / bingbox JSON、单条节点链接或整段 Base64，添加时选「自动识别」即可
- **`http2://` 即 naive**：任何解析入口都把 `http2` 当作 naive 的别名（等价 `naive+https://`）——包括链接 scheme、Clash 的 `type: http2`、sing-box 的 `"type": "http2"`
- **节点池去重**：按 `协议+服务器+端口+凭据` 判重，同名自动加序号，支持重命名模板
- **多格式输出**：Clash / mihomo、sing-box、Base64（通用客户端）、明文链接，一份节点池全部生成
- **一个对外订阅链接**：`3317` 端口直接对外提供订阅，页面上每行一键复制
- **可视化面板**：`3316` 端口管理订阅源、看协议分布、搜索节点、改令牌和自动刷新
- 支持令牌校验、`Subscription-Userinfo` 流量头、自定义订阅域名、定时自动刷新

## 端口与目录约定

| 用途 | 端口 | 说明 |
| --- | --- | --- |
| 管理面板 | **3316** | 浏览器打开 `http://<你的IP>:3316` |
| 对外订阅 | **3317** | 给客户端填的订阅地址都在这上面 |

| 路径 | 内容 |
| --- | --- |
| `dy/` | 项目根目录 |
| `dy/wbdy/` | **订阅产物输出目录**（`all_clash.yaml`、`all_singbox.json`、`all_links.txt`、`all_base64.txt`、`manifest.json`） |
| `dy/data/` | 运行态数据（`state.json`、`nodes.json`），已 gitignore |
| `dy/config.json` | 你的配置，首次启动自动生成 |

## 快速开始

```bash
cd dy
python run.py serve
```

打开 `http://127.0.0.1:3316`：

1. 在「订阅源」里填入机场订阅链接，或把散装节点直接粘进文本框，类型选「自动识别」
2. 点右上角「**立即刷新**」，节点会合并成池并写入 `wbdy/`
3. 在「对外订阅地址」里复制任意一条，填进客户端

命令行也可以直接加源和刷新：

```bash
python run.py add --url "https://example.com/api/v1/client/subscribe?token=xxx" --remark "机场A"
python run.py add --nodes-file examples/nodes.txt --type links --remark "散装节点"
python run.py refresh
python run.py sources        # 列出订阅源
python run.py nodes          # 看节点池统计
python run.py links          # 输出全部明文链接
python run.py serve --no-timer
```

## 对外订阅地址一览（端口 3317）

| 客户端 | 地址 |
| --- | --- |
| Clash / mihomo | `http://<IP>:3317/clash`（也可 `/clash.yaml`、`/sub/clash`、`/mihomo`） |
| sing-box / bingbox | `http://<IP>:3317/singbox`（也可 `/singbox.json`、`/sub/singbox`、`/bingbox`） |
| 通用客户端（Base64） | `http://<IP>:3317/base64`（也可 `/v2ray`、`/sub`、`/sub/base64`） |
| 明文链接 | `http://<IP>:3317/links` |
| 生成状态 | `http://<IP>:3317/manifest`、`/status` |
| 订阅入口页 | `http://<IP>:3317/` |

设置了 `sub.token` 后，请求需带 `?token=xxx` 或请求头 `X-Sub-Token: xxx`。

## 配置说明（`config.json` 常用字段）

```json
{
  "panel": { "host": "0.0.0.0", "port": 3316, "title": "boxdy" },
  "sub":   { "host": "0.0.0.0", "port": 3317, "output_dir": "wbdy",
             "token": "", "public_base": "", "userinfo": "" },
  "refresh": { "interval": 3600, "timeout": 20, "ua": "clash.meta" },
  "render":  { "clash": { "include_naive": false, "mixed_port": 7890 } },
  "naming":  { "template": "{name}-{index:02d}", "prefix": "", "suffix": "" }
}
```

- `sub.public_base`：对外域名，留空则用访问面板时的 Host 自动拼 `:3317`
- `refresh.interval`：秒，`0` 表示不自动刷新
- `render.clash.include_naive`：是否把 naive 节点写进 Clash 配置，默认关闭（见下节）

## 关于 naive 与 Clash

原版 Clash 内核不支持 `naive` 类型，所以 Clash 输出**默认跳过** naive 节点，并在文件头注明
「已跳过 Clash 不支持的节点: naive×N」。如果你用的 mihomo 等内核支持，把
`render.clash.include_naive` 设为 `true` 即可输出。
sing-box 输出、Base64、明文链接都**完整包含** naive 节点（反向输出为 `naive+https://`，quic 时为 `naive+quic://`）。

## 部署为 systemd 服务

```bash
sudo cp -r dy /opt/boxdy
sudo cp /opt/boxdy/deploy/boxdy.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now boxdy
systemctl status boxdy
```

日志：`journalctl -u boxdy -f`。

## 目录结构

```
dy/
├── run.py                  启动入口（serve / refresh / add / sources / nodes / links）
├── config.example.json     配置模板
├── subgate/                核心包
│   ├── models.py           节点模型与协议能力表
│   ├── parsers/            links / clash / singbox 三类解析器
│   ├── render/             clash / singbox / links 三种渲染器
│   ├── merger.py           去重与重命名
│   ├── store.py            刷新流水线：拉取→解析→合并→渲染→写 wbdy
│   ├── panel.py            3316 面板与 /api/*
│   ├── subserver.py        3317 订阅服务
│   └── yamlmini.py         自带 YAML 子集解析器（无第三方依赖）
├── tests/test_core.py      32 项单元 + 端到端测试
├── examples/               示例节点、Clash、sing-box 输入
└── wbdy/                   订阅产物
```

## 测试

```bash
cd dy
python -m unittest discover -s tests -v
```

覆盖：`http2→naive` 三类入口、ss/vmess/vless/trojan/hysteria2/tuic 解析与反向、YAML 往返、
去重改名、三种渲染、完整流水线写 `wbdy/`、3316 面板 API、3317 订阅接口。
GitHub Actions 会在每次 push 时跑同一套测试（`.github/workflows/ci.yml`）。

## License

MIT
