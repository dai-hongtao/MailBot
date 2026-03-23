# Secrets Directory

把运行所需的真实凭据放在这个目录里。

文件名：

- `google_oauth_client.json`
- `your_gmail_token.json`

其中：

- `google_oauth_client.json` 来自 Google OAuth client 配置
- `*_gmail_token.json` 由 `./venv/bin/python -m app.main gmail-auth --account "<账号名>"` 生成

仓库里提供了示例占位文件。
