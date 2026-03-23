# MailBot

这是一个基于 LM Studio 本地大模型的电子邮件 AI 助手，目标是：

- 通过 IMAP 监听多个邮箱的新邮件
- 用 LLM 对邮件和附件做清洗、分类、摘要和重要度判断
- 将重要内容通过企业微信发送给用户
- 每天固定时间生成最近 24 小时邮件摘要，并通过企业微信发送给用户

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
GMAIL_HTTP_PROXY = "http://host.docker.internal:1087"
GMAIL_HTTPS_PROXY = "http://host.docker.internal:1087"
GMAIL_ALL_PROXY = "socks5://host.docker.internal:1080"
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

如果 LM Studio 和代理都跑在宿主机上，Docker 里请使用：

```python
LM_STUDIO_BASE_URL = "http://host.docker.internal:1234/v1"
GMAIL_HTTP_PROXY = "http://host.docker.internal:1087"
GMAIL_HTTPS_PROXY = "http://host.docker.internal:1087"
GMAIL_ALL_PROXY = "socks5://host.docker.internal:1080"
```

4. 启动：

```bash
docker compose up --build -d
```

容器默认执行的是单进程入口：

```bash
python -m app.main run
```

