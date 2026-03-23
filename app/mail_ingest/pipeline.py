from __future__ import annotations

import hashlib
import json
import re
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default

from app.attachments.service import AttachmentService, sanitize_filename
from app.classifier.service import Classifier
from app.cleaner.service import EmailCleaner
from app.digest.service import DigestService
from app.llm.lm_studio import LMStudioClient
from app.logging_utils import get_logger
from app.notifier.wecom import WeComNotifier
from app.ocr.service import OcrService
from app.settings import load_settings
from app.storage.db import Database

logger = get_logger("mailbot.pipeline")


def build_stable_uid(raw_bytes: bytes, fallback_key: str) -> str:
    digest = hashlib.sha256(raw_bytes + fallback_key.encode("utf-8")).hexdigest()[:20]
    return digest


class ProcessingPipeline:
    def __init__(self):
        self.settings = load_settings()
        self.db = Database(self.settings.db_path)
        self.cleaner = EmailCleaner()
        self.ocr_service = OcrService(self.settings)
        self.attachment_service = AttachmentService(self.settings, self.ocr_service)
        self.llm_client = LMStudioClient(self.settings)
        self.classifier = Classifier(self.llm_client)
        self.notifier = WeComNotifier(self.settings)
        self.digest_service = DigestService(self.db, self.settings)

    def process_raw_email(
        self,
        *,
        raw_bytes: bytes,
        account_name: str,
        mailbox: str,
        uidvalidity: str = "",
        uid: str = "",
        notify_enabled: bool = True,
    ) -> dict:
        message = BytesParser(policy=default).parsebytes(raw_bytes)
        return self.process_message(
            message=message,
            raw_bytes=raw_bytes,
            account_name=account_name,
            mailbox=mailbox,
            uidvalidity=uidvalidity,
            uid=uid or build_stable_uid(raw_bytes, account_name + mailbox),
            notify_enabled=notify_enabled,
        )

    def process_message(
        self,
        *,
        message: EmailMessage,
        raw_bytes: bytes,
        account_name: str,
        mailbox: str,
        uidvalidity: str,
        uid: str,
        notify_enabled: bool,
    ) -> dict:
        cleaned = self.cleaner.clean(message)
        logger.info(
            "开始处理邮件 account=%s mailbox=%s uid=%s\n"
            "  发件人: %s\n"
            "  主题: %s",
            account_name,
            mailbox,
            uid,
            cleaned.from_address,
            cleaned.subject_clean,
        )
        raw_path = self._write_raw_email(account_name, uid, raw_bytes, cleaned.message_id)

        email_id = self.db.upsert_email(
            account_name=account_name,
            mailbox=mailbox,
            uidvalidity=uidvalidity,
            uid=uid,
            cleaned=cleaned,
            raw_eml_path=str(raw_path),
            raw_eml_blob=raw_bytes,
            has_attachments=bool(list(message.iter_attachments())),
        )
        logger.info("Email stored email_id=%s raw_path=%s", email_id, raw_path)

        attachments = self.attachment_service.process(
            message,
            email_id=email_id,
            account_name=account_name,
        )
        self.db.replace_attachments(email_id, attachments)
        logger.info("Attachments processed email_id=%s count=%s", email_id, len(attachments))

        attachment_summary = "\n".join(
            f"{item.filename}: {item.summary or item.extract_status}"
            for item in attachments
        ).strip()
        self.db.update_attachment_summary(email_id, attachment_summary)

        classification = self.classifier.classify(cleaned, attachments)
        self.db.upsert_classification(email_id, classification)
        logger.info(
            "邮件处理完成 email_id=%s\n"
            "  来源: %s\n"
            "  分类: %s\n"
            "  标签: %s\n"
            "  重要度: %s\n"
            "  立即通知: %s\n"
            "  摘要: %s",
            email_id,
            classification.source,
            classification.category,
            ", ".join(classification.tags) or "-",
            classification.importance,
            classification.notify_now,
            classification.summary,
        )

        notification_status = "not_needed"
        notification_error = None
        notification_text = ""
        if classification.notify_now:
            notification_text = self.llm_client.compose_notification(
                cleaned=cleaned,
                classification=classification,
                attachments=attachments,
            ) or self.notifier.build_message(cleaned, classification)
            notification_status, notification_error = self.notifier.send_text(
                notification_text,
                send_enabled=notify_enabled and self.settings.wechat_send_enabled,
            )
            self.db.insert_notification(
                email_id,
                channel="wecom",
                payload_text=notification_text,
                status=notification_status,
                error_message=notification_error,
            )
            logger.info(
                "通知处理完成 email_id=%s\n"
                "  状态: %s\n"
                "  错误: %s\n"
                "  文案: %s",
                email_id,
                notification_status,
                notification_error or "",
                notification_text,
            )
        else:
            logger.info("本邮件无需通知 email_id=%s", email_id)

        return {
            "email_id": email_id,
            "account_name": account_name,
            "mailbox": mailbox,
            "subject": cleaned.subject_clean,
            "from_address": cleaned.from_address,
            "classification": classification,
            "attachment_count": len(attachments),
            "notification_status": notification_status,
            "notification_text": notification_text,
        }

    def build_and_send_digest(self, *, hours: int = 24, notify_enabled: bool = True) -> tuple[str, str, str, str]:
        logger.info("Digest send start hours=%s notify_enabled=%s", hours, notify_enabled)
        window_start, window_end, summary = self.digest_service.build_summary(hours)
        status, error = self.notifier.send_text(
            summary,
            send_enabled=notify_enabled and self.settings.digest_send_enabled,
        )
        self.db.insert_digest(window_start, window_end, summary, status if not error else f"{status}:{error}")
        logger.info(
            "Digest 处理完成\n"
            "  状态: %s\n"
            "  错误: %s\n"
            "  内容预览: %s",
            status,
            error or "",
            summary[:300],
        )
        return window_start, window_end, summary, status

    def _write_raw_email(self, account_name: str, uid: str, raw_bytes: bytes, message_id: str) -> Path:
        safe_account = sanitize_filename(account_name)
        message_key = sanitize_filename(message_id or uid or "message")
        if not message_key.endswith(".eml"):
            message_key = f"{message_key}.eml"
        target_dir = self.settings.raw_email_dir / safe_account
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / message_key
        target_path.write_bytes(raw_bytes)
        return target_path
