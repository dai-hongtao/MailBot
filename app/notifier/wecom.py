from __future__ import annotations

import time

import requests

from app.logging_utils import get_logger
from app.types import AppSettings, ClassificationResult, CleanedEmail

logger = get_logger("mailbot.wecom")
WECOM_SEND_MAX_ATTEMPTS = 10
WECOM_SEND_TIMEOUT_SECONDS = 10
WECOM_SEND_RETRY_BASE_SECONDS = 1.0


class WeComNotifier:
    def __init__(self, settings: AppSettings):
        self.settings = settings

    def build_message(self, cleaned: CleanedEmail, result: ClassificationResult) -> str:
        if "otp" in result.tags:
            return result.compact_notification or result.summary

        sender = (cleaned.from_name or cleaned.from_address or "有人").strip()
        subject = (cleaned.subject_clean or cleaned.subject_raw or "一封新邮件").strip()
        summary = (result.summary or "").strip()
        compact = (result.compact_notification or "").strip()

        if compact and compact != summary:
            return f"{sender}刚刚发来一封邮件，主题是《{subject}》。{compact}"
        if summary and summary not in subject:
            return f"{sender}刚刚发来一封邮件，主题是《{subject}》。{summary}"
        return f"{sender}刚刚发来一封邮件，主题是《{subject}》。"

    def send_text(self, text: str, *, send_enabled: bool) -> tuple[str, str | None]:
        if not send_enabled or not self.settings.wechat_webhook_url:
            logger.info("WeCom send skipped enabled=%s webhook=%s", send_enabled, bool(self.settings.wechat_webhook_url))
            return "skipped", None

        payload = {"msgtype": "text", "text": {"content": text}}
        logger.info("WeCom send start chars=%s attempts=%s", len(text), WECOM_SEND_MAX_ATTEMPTS)
        last_error: str | None = None

        for attempt in range(1, WECOM_SEND_MAX_ATTEMPTS + 1):
            try:
                response = requests.post(
                    self.settings.wechat_webhook_url,
                    json=payload,
                    timeout=WECOM_SEND_TIMEOUT_SECONDS,
                )
                response.raise_for_status()
                logger.info("WeCom send success status=%s attempt=%s", response.status_code, attempt)
                return "sent", None
            except requests.HTTPError as exc:
                status_code = exc.response.status_code if exc.response is not None else None
                last_error = str(exc)
                if status_code is not None and 400 <= status_code < 500 and status_code != 429:
                    logger.warning("WeCom send failed status=%s attempt=%s error=%s", status_code, attempt, exc)
                    return "failed", last_error
                logger.warning("WeCom send retryable http error status=%s attempt=%s error=%s", status_code, attempt, exc)
            except requests.RequestException as exc:
                last_error = str(exc)
                logger.warning("WeCom send retryable network error attempt=%s error=%s", attempt, exc)

            if attempt >= WECOM_SEND_MAX_ATTEMPTS:
                break
            sleep_seconds = min(WECOM_SEND_RETRY_BASE_SECONDS * (2 ** (attempt - 1)), 30.0)
            time.sleep(sleep_seconds)

        logger.warning("WeCom send failed after retries attempts=%s error=%s", WECOM_SEND_MAX_ATTEMPTS, last_error or "")
        return "failed", last_error or "WeCom send failed after retries"
