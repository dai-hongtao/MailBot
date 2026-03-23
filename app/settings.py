from __future__ import annotations

import importlib.util
from pathlib import Path

from app.types import AccountSettings, AppSettings


def load_settings() -> AppSettings:
    base_dir = Path(__file__).resolve().parents[1]
    config_path = base_dir / "config.py"

    spec = importlib.util.spec_from_file_location("mailbot_user_config", config_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载配置文件: {config_path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    accounts = []
    for raw in getattr(module, "ACCOUNTS", []):
        provider = str(raw.get("provider", "imap")).strip() or "imap"
        accounts.append(
            AccountSettings(
                name=raw["name"],
                email_address=raw["email_address"],
                mailboxes=tuple(raw.get("mailboxes", getattr(module, "DEFAULT_MAILBOXES", ["INBOX"]))),
                provider=provider,
                imap_host=str(raw.get("imap_host", "")),
                imap_port=int(raw.get("imap_port", 993)),
                username=str(raw.get("username", "")),
                password=str(raw.get("password", "")),
                oauth_client_secret_path=str(raw.get("oauth_client_secret_path", "")),
                oauth_token_path=str(raw.get("oauth_token_path", "")),
                gmail_user_id=str(raw.get("gmail_user_id", "me")),
                gmail_proxy_enabled=bool(raw.get("gmail_proxy_enabled", getattr(module, "GMAIL_PROXY_ENABLED", False))),
                gmail_http_proxy=str(raw.get("gmail_http_proxy", getattr(module, "GMAIL_HTTP_PROXY", ""))),
                gmail_https_proxy=str(raw.get("gmail_https_proxy", getattr(module, "GMAIL_HTTPS_PROXY", ""))),
                gmail_all_proxy=str(raw.get("gmail_all_proxy", getattr(module, "GMAIL_ALL_PROXY", ""))),
                poll_interval_seconds=int(
                    raw.get("poll_interval_seconds", getattr(module, "DEFAULT_POLL_INTERVAL_SECONDS", 60))
                ),
                enabled=bool(raw.get("enabled", True)),
            )
        )

    settings = AppSettings(
        base_dir=base_dir,
        db_path=Path(getattr(module, "DB_PATH")),
        raw_email_dir=Path(getattr(module, "RAW_EMAIL_DIR")),
        attachments_dir=Path(getattr(module, "ATTACHMENTS_DIR")),
        attachment_text_dir=Path(getattr(module, "ATTACHMENT_TEXT_DIR")),
        timezone=str(getattr(module, "TIMEZONE", "Asia/Shanghai")),
        digest_hour=int(getattr(module, "DIGEST_HOUR", 10)),
        digest_minute=int(getattr(module, "DIGEST_MINUTE", 0)),
        idle_reset_minutes=int(getattr(module, "IDLE_RESET_MINUTES", 25)),
        live_fetch_limit=int(getattr(module, "LIVE_FETCH_LIMIT", 5)),
        attachment_save_max_mb=int(getattr(module, "ATTACHMENT_SAVE_MAX_MB", 25)),
        attachment_ocr_max_mb=int(getattr(module, "ATTACHMENT_OCR_MAX_MB", 15)),
        lm_studio_base_url=str(getattr(module, "LM_STUDIO_BASE_URL", "http://127.0.0.1:1234/v1")),
        lm_studio_model=str(getattr(module, "LM_STUDIO_MODEL", "")),
        lm_studio_model_fallbacks=tuple(getattr(module, "LM_STUDIO_MODEL_FALLBACKS", [])),
        lm_studio_api_key=str(getattr(module, "LM_STUDIO_API_KEY", "lm-studio")),
        lm_studio_load_context_length=int(getattr(module, "LM_STUDIO_LOAD_CONTEXT_LENGTH", 32768)),
        lm_studio_prompt_body_max_chars=int(getattr(module, "LM_STUDIO_PROMPT_BODY_MAX_CHARS", 6000)),
        lm_studio_prompt_reply_max_chars=int(getattr(module, "LM_STUDIO_PROMPT_REPLY_MAX_CHARS", 4000)),
        lm_studio_prompt_quote_max_chars=int(getattr(module, "LM_STUDIO_PROMPT_QUOTE_MAX_CHARS", 1200)),
        lm_studio_prompt_attachment_max_chars=int(
            getattr(module, "LM_STUDIO_PROMPT_ATTACHMENT_MAX_CHARS", 300)
        ),
        allow_llm_classification=bool(getattr(module, "ALLOW_LLM_CLASSIFICATION", True)),
        wechat_webhook_url=str(getattr(module, "WECHAT_WEBHOOK_URL", "")),
        wechat_send_enabled=bool(getattr(module, "WECHAT_SEND_ENABLED", False)),
        digest_send_enabled=bool(getattr(module, "DIGEST_SEND_ENABLED", False)),
        ocr_model=str(getattr(module, "OCR_MODEL", "mlx-community/GLM-OCR-bf16")),
        ocr_command_template=str(getattr(module, "OCR_COMMAND_TEMPLATE", "")),
        accounts=tuple(accounts),
    )

    for directory in (
        settings.db_path.parent,
        settings.raw_email_dir,
        settings.attachments_dir,
        settings.attachment_text_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    return settings
