from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class AccountSettings:
    name: str
    email_address: str
    mailboxes: tuple[str, ...]
    provider: str = "imap"
    imap_host: str = ""
    imap_port: int = 993
    username: str = ""
    password: str = ""
    oauth_client_secret_path: str = ""
    oauth_token_path: str = ""
    gmail_user_id: str = "me"
    gmail_proxy_enabled: bool = False
    gmail_http_proxy: str = ""
    gmail_https_proxy: str = ""
    gmail_all_proxy: str = ""
    poll_interval_seconds: int = 60
    enabled: bool = True


@dataclass(frozen=True)
class AppSettings:
    base_dir: Path
    db_path: Path
    raw_email_dir: Path
    attachments_dir: Path
    attachment_text_dir: Path
    timezone: str
    digest_hour: int
    digest_minute: int
    idle_reset_minutes: int
    live_fetch_limit: int
    attachment_save_max_mb: int
    attachment_ocr_max_mb: int
    lm_studio_base_url: str
    lm_studio_model: str
    lm_studio_model_fallbacks: tuple[str, ...]
    lm_studio_api_key: str
    lm_studio_load_context_length: int
    lm_studio_prompt_body_max_chars: int
    lm_studio_prompt_reply_max_chars: int
    lm_studio_prompt_quote_max_chars: int
    lm_studio_prompt_attachment_max_chars: int
    allow_llm_classification: bool
    wechat_webhook_url: str
    wechat_send_enabled: bool
    digest_send_enabled: bool
    ocr_model: str
    ocr_command_template: str
    accounts: tuple[AccountSettings, ...] = field(default_factory=tuple)


@dataclass
class CleanedEmail:
    message_id: str
    subject_raw: str
    subject_clean: str
    from_name: str
    from_address: str
    to_addresses: list[str]
    reply_to: str
    received_at: str
    body_text_clean: str
    body_text_latest_reply: str
    quoted_history_text: str
    snippet: str
    urls: list[str]
    otp_code: str | None
    detected_brand: str | None
    money_hints: list[str]
    language: str


@dataclass
class OcrResult:
    status: str
    text: str
    model: str


@dataclass
class AttachmentRecord:
    filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    saved_path: str | None
    text_path: str | None
    text_preview: str
    summary: str
    extract_status: str
    too_large: bool = False


@dataclass
class ClassificationResult:
    category: str
    tags: list[str]
    importance: str
    notify_now: bool
    action_required: bool
    action_type: str
    summary: str
    compact_notification: str
    reason: str
    confidence: float
    source: str
    llm_output: dict[str, Any] = field(default_factory=dict)
