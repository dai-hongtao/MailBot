from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent

DEFAULT_MAILBOXES = ["INBOX"]
DEFAULT_POLL_INTERVAL_SECONDS = 60

GMAIL_PROXY_ENABLED = False
GMAIL_HTTP_PROXY = "http://host.docker.internal:1087"
GMAIL_HTTPS_PROXY = "http://host.docker.internal:1087"
GMAIL_ALL_PROXY = "socks5://host.docker.internal:1080"

# 多邮箱、多 IMAP 服务器配置示例：
ACCOUNTS = [
    {
        "name": "YourName",
        "email_address": "your@email.com",
        "provider": "imap",
        "imap_host": "imap.email.com",
        "imap_port": 993,
        "username": "your@email.com",
        "password": "yourpassword",
        "mailboxes": ["INBOX"],
        "enabled": True,
    },
    {
        "name": "Gmail",
        "email_address": "your@gmail.com",
        "provider": "gmail_api",
        "mailboxes": ["INBOX"],
        "oauth_client_secret_path": "secrets/google_oauth_client.json",
        "oauth_token_path": "secrets/your_gmail_token.json",
        "gmail_user_id": "me",
        # 可选：也可在账号级别覆盖全局 GMAIL_* 代理配置
        # "gmail_proxy_enabled": True,
        # "gmail_https_proxy": "http://host.docker.internal:1087",
        # "gmail_all_proxy": "socks5://host.docker.internal:1080",
        "poll_interval_seconds": 60,
        "enabled": True,
    },
]


LM_STUDIO_BASE_URL = "http://host.docker.internal:1234/v1"
LM_STUDIO_MODEL = "qwen3.5-35b-a3b"
LM_STUDIO_MODEL_FALLBACKS = [
    # "qwen3.5-35b-a3b-heretic-mlx",
    # "TheCluster/Qwen3.5-35B-A3B-Heretic-MLX-bf16-no-thinking",
    # "TheCluster/Qwen3.5-35B-A3B-Heretic-MLX-bf16",
]
LM_STUDIO_API_KEY = "lm-studio"
LM_STUDIO_LOAD_CONTEXT_LENGTH = 32768
LM_STUDIO_PROMPT_BODY_MAX_CHARS = 6000
LM_STUDIO_PROMPT_REPLY_MAX_CHARS = 4000
LM_STUDIO_PROMPT_QUOTE_MAX_CHARS = 1200
LM_STUDIO_PROMPT_ATTACHMENT_MAX_CHARS = 300
ALLOW_LLM_CLASSIFICATION = True

WECHAT_WEBHOOK_URL = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=your-webhook-key"
WECHAT_SEND_ENABLED = bool(WECHAT_WEBHOOK_URL)
DIGEST_SEND_ENABLED = bool(WECHAT_WEBHOOK_URL)

DB_PATH = str(BASE_DIR / "data" / "mailbot.db")
RAW_EMAIL_DIR = str(BASE_DIR / "storage" / "raw_eml")
ATTACHMENTS_DIR = str(BASE_DIR / "storage" / "attachments")
ATTACHMENT_TEXT_DIR = str(BASE_DIR / "storage" / "attachment_text")

TIMEZONE = "Asia/Shanghai"
DIGEST_HOUR = 9
DIGEST_MINUTE = 0
IDLE_RESET_MINUTES = 25
LIVE_FETCH_LIMIT = 20

ATTACHMENT_SAVE_MAX_MB = 50
ATTACHMENT_OCR_MAX_MB = 50
OCR_MODEL = "mlx-community/GLM-OCR-bf16"

# Example:
# OCR_COMMAND_TEMPLATE = "python3 /absolute/path/to/glm_ocr_runner.py --model {model} --input {input}"
OCR_COMMAND_TEMPLATE = ""
