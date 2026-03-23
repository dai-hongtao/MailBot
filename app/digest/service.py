from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app.digest.llm_service import DigestLLMService
from app.logging_utils import get_logger
from app.storage.db import Database
from app.types import AppSettings

logger = get_logger("mailbot.digest")


class DigestService:
    def __init__(self, db: Database, settings: AppSettings):
        self.db = db
        self.llm_service = DigestLLMService(settings)

    def build_summary(self, hours: int = 24) -> tuple[str, str, str]:
        rows = self.db.recent_classified_emails(hours, mailbox="INBOX")
        window_end = datetime.now(timezone.utc)
        window_start = window_end - timedelta(hours=hours)
        logger.info("Digest build start hours=%s rows=%s", hours, len(rows))

        if not rows:
            logger.info("Digest build empty")
            return (
                window_start.isoformat(),
                window_end.isoformat(),
                "最近 24 小时没有已分类邮件。",
            )

        llm_rows = self._build_llm_rows(rows)
        llm_summary = self.llm_service.build_summary(
            rows=llm_rows,
            window_start=window_start.isoformat(),
            window_end=window_end.isoformat(),
            hours=hours,
        )
        if llm_summary:
            logger.info("Digest build success source=llm")
            return window_start.isoformat(), window_end.isoformat(), llm_summary


        raise RuntimeError("Digest LLM 生成失败，未返回可用摘要")

    def _build_llm_rows(self, rows: list) -> list[dict]:
        llm_rows: list[dict] = []
        skipped_low_priority = 0
        for row in rows:
            importance = str(row["importance"] or "").strip().lower()
            if importance in {"low", "ignore"}:
                skipped_low_priority += 1
                continue

            payload = {
                "email_id": row["id"],
                "account_name": row["account_name"],
                "mailbox": row["mailbox"],
                "received_at": row["received_at"],
                "from_name": row["from_name"],
                "from_address": row["from_address"],
                "subject_clean": self._clip_text(row["subject_clean"], 300),
                "snippet": self._clip_text(row["snippet"], self.llm_service.settings.lm_studio_prompt_reply_max_chars),
                "attachment_summary": self._clip_text(
                    row["attachment_summary"],
                    self.llm_service.settings.lm_studio_prompt_attachment_max_chars * 4,
                ),
                "classification_source": row["source"],
                "category": row["category"],
                "tags": self._safe_json_loads(row["tags_json"], []),
                "importance": importance,
                "notify_now": bool(row["notify_now"]),
                "action_required": bool(row["action_required"]),
                "action_type": row["action_type"],
                "summary": self._clip_text(row["summary"], 600),
                "compact_notification": self._clip_text(row["compact_notification"], 300),
                "reason": self._clip_text(row["reason"], 600),
                "body_text_clean": row["body_text_clean"] or "",
            }

            if importance in {"urgent", "high"}:
                payload["body_text_latest_reply"] = self._clip_text(
                    row["body_text_latest_reply"],
                    self.llm_service.settings.lm_studio_prompt_reply_max_chars,
                )
                payload["quoted_history_text"] = self._clip_text(
                    row["quoted_history_text"],
                    self.llm_service.settings.lm_studio_prompt_quote_max_chars,
                )
            else:
                payload["body_text_latest_reply"] = self._clip_text(
                    row["body_text_latest_reply"],
                    min(1200, self.llm_service.settings.lm_studio_prompt_reply_max_chars),
                )

            llm_rows.append(payload)

        logger.info(
            "Digest payload prepared total_rows=%s llm_rows=%s skipped_low_priority=%s",
            len(rows),
            len(llm_rows),
            skipped_low_priority,
        )
        return llm_rows

    @staticmethod
    def _safe_json_loads(raw: str | None, default):
        if not raw:
            return default
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return default

    @staticmethod
    def _clip_text(raw: str | None, limit: int) -> str:
        value = (raw or "").strip()
        if limit <= 0 or len(value) <= limit:
            return value
        return f"{value[:limit].rstrip()}\n...[truncated]"
