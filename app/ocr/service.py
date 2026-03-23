from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from app.types import AppSettings, OcrResult


TEXT_SUFFIXES = {".txt", ".md", ".csv", ".json", ".log"}


class OcrService:
    def __init__(self, settings: AppSettings):
        self.settings = settings

    def extract_text(self, file_path: Path, mime_type: str) -> OcrResult:
        if file_path.suffix.lower() in TEXT_SUFFIXES or mime_type.startswith("text/"):
            try:
                text = file_path.read_text(encoding="utf-8", errors="replace")
                return OcrResult(status="text_direct", text=text.strip(), model="direct")
            except OSError as exc:
                return OcrResult(status=f"text_read_failed:{exc}", text="", model="direct")

        if not self.settings.ocr_command_template.strip():
            return OcrResult(
                status="ocr_backend_not_configured",
                text="",
                model=self.settings.ocr_model,
            )

        command = self.settings.ocr_command_template.format(
            input=str(file_path),
            model=self.settings.ocr_model,
        )
        try:
            result = subprocess.run(
                shlex.split(command),
                capture_output=True,
                text=True,
                timeout=600,
                check=False,
            )
        except Exception as exc:
            return OcrResult(status=f"ocr_runner_error:{exc}", text="", model=self.settings.ocr_model)

        if result.returncode != 0:
            return OcrResult(
                status=f"ocr_failed:{result.stderr.strip() or result.returncode}",
                text="",
                model=self.settings.ocr_model,
            )

        return OcrResult(
            status="ocr_success",
            text=result.stdout.strip(),
            model=self.settings.ocr_model,
        )

