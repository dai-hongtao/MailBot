from __future__ import annotations

import hashlib
import re
from pathlib import Path

from app.ocr.service import OcrService
from app.types import AppSettings, AttachmentRecord


def sanitize_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "attachment.bin"


class AttachmentService:
    def __init__(self, settings: AppSettings, ocr_service: OcrService):
        self.settings = settings
        self.ocr_service = ocr_service
        self.save_limit_bytes = settings.attachment_save_max_mb * 1024 * 1024
        self.ocr_limit_bytes = settings.attachment_ocr_max_mb * 1024 * 1024

    def process(self, message, *, email_id: int, account_name: str) -> list[AttachmentRecord]:
        records: list[AttachmentRecord] = []
        account_dir = self.settings.attachments_dir / sanitize_filename(account_name)
        text_dir = self.settings.attachment_text_dir
        account_dir.mkdir(parents=True, exist_ok=True)
        text_dir.mkdir(parents=True, exist_ok=True)

        for index, part in enumerate(message.iter_attachments(), start=1):
            filename = sanitize_filename(part.get_filename() or f"attachment_{index}.bin")
            mime_type = part.get_content_type()
            payload = part.get_payload(decode=True) or b""
            sha256 = hashlib.sha256(payload).hexdigest()
            size_bytes = len(payload)
            too_large = size_bytes > self.save_limit_bytes

            saved_path = None
            text_path = None
            text_preview = ""
            summary = ""
            extract_status = "not_attempted"

            if not too_large:
                target = account_dir / f"{email_id}_{index}_{filename}"
                target.write_bytes(payload)
                saved_path = str(target)

                if size_bytes <= self.ocr_limit_bytes:
                    ocr_result = self.ocr_service.extract_text(target, mime_type)
                    extract_status = ocr_result.status
                    if ocr_result.text:
                        preview = ocr_result.text.strip()
                        text_preview = preview[:300]
                        summary = preview[:500]
                        text_file = text_dir / f"{email_id}_{index}_{filename}.txt"
                        text_file.write_text(ocr_result.text, encoding="utf-8")
                        text_path = str(text_file)
                else:
                    extract_status = "ocr_skipped_size_limit"
            else:
                extract_status = "save_skipped_size_limit"

            records.append(
                AttachmentRecord(
                    filename=filename,
                    mime_type=mime_type,
                    size_bytes=size_bytes,
                    sha256=sha256,
                    saved_path=saved_path,
                    text_path=text_path,
                    text_preview=text_preview,
                    summary=summary,
                    extract_status=extract_status,
                    too_large=too_large,
                )
            )

        return records

