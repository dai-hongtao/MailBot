# MailBot

本项目是一个基于 LM Studio 本地大模型的电子邮件 AI 助手，目标是：

- 通过 IMAP 监听多个邮箱的新邮件
- 对邮件和附件做清洗、分类、摘要和重要度判断
- 将重要内容通过企业微信发送给用户
- 每天固定时间生成最近 24 小时邮件摘要
- 在后续 beta 阶段支持企业微信对话式 Agent

详细设计、模块边界、规则文件方案、SQLite 存储设计和开发阶段规划见：

- `docs/development.md`

## 快速运行

手动抓取所有启用邮箱邮件：

```bash
./venv/bin/python -m app.main fetch --no-send
```

按配置加载 LM Studio 模型，并设置更长上下文长度：

```bash
./venv/bin/python -m app.main lm-load
```

生成最近 24 小时摘要：

```bash
./venv/bin/python -m app.main digest --hours 24 --no-send
```

搜索已经入库的邮件：

```bash
./venv/bin/python -m app.main search invoice --limit 5
```

使用 IMAP IDLE 持续监听：

```bash
./venv/bin/python -m app.main listen
```

持续监听并按配置时间自动发送日报：

```bash
./venv/bin/python -m app.main run
```

## Gmail 代理

如果 Gmail API 需要走本地代理，可以在 `config.py` 里配置：

```python
GMAIL_PROXY_ENABLED = False
GMAIL_HTTP_PROXY = "http://127.0.0.1:1087"
GMAIL_HTTPS_PROXY = "http://127.0.0.1:1087"
GMAIL_ALL_PROXY = "socks5://127.0.0.1:1080"
```

启用后，Gmail 账号会按 `gmail_https_proxy -> gmail_all_proxy -> gmail_http_proxy` 的优先级选择代理；也可以在单个 Gmail 账号配置里用同名字段覆盖全局值。

注意：当前 Gmail API 客户端底层使用 `httplib2`，如果要启用代理，需要先在虚拟环境里安装 `PySocks`，例如：

```bash
./venv/bin/pip install PySocks
```

## Docker

1. 复制示例配置：

```bash
cp config-example.py config.py
```

2. 把真实凭据放进 `secrets/`：

- `secrets/google_oauth_client.json`
- `secrets/<你的_gmail_token>.json`

3. 编辑 `config.py`。

4. 启动：

```bash
docker compose up --build -d
```

容器默认执行的是单进程入口：

```bash
python -m app.main run
```

## 当前实现范围

- 多账号、多 IMAP 服务器配置入口已经具备
- 支持 Gmail API OAuth 接入
- SQLite、邮件清洗、附件落地、摘要、检索都已接通
- OCR 接口已预留，目标模型是 `mlx-community/GLM-OCR-bf16`
- 企业微信接收消息的 Agent 只保留了查询接口，不进入当前主链路
