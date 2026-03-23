from __future__ import annotations

from app.llm.lm_studio import LMStudioClient
from app.types import AttachmentRecord, ClassificationResult, CleanedEmail


class Classifier:
    def __init__(self, llm_client: LMStudioClient):
        self.llm_client = llm_client

    def classify(self, cleaned: CleanedEmail, attachments: list[AttachmentRecord]) -> ClassificationResult:
        llm_output = self.llm_client.classify(
            cleaned=cleaned,
            attachments=attachments,
        )
        if llm_output:
            return ClassificationResult(
                category=str(llm_output.get("primary_tag", "personal")),
                tags=list(llm_output.get("tags", [])),
                importance=str(llm_output.get("importance", "medium")),
                notify_now=bool(llm_output.get("notify_now", False)),
                action_required=bool(llm_output.get("action_required", False)),
                action_type=str(llm_output.get("action_type", "review")),
                summary=str(llm_output.get("summary", self._default_summary(cleaned))),
                compact_notification=str(llm_output.get("compact_notification", self._compact_notification(cleaned))),
                reason=str(llm_output.get("reason", "LM Studio 分类")),
                confidence=float(llm_output.get("confidence", 0.8)),
                source="llm",
                llm_output=llm_output,
            )

        return self._fallback_classify(cleaned)

    def _fallback_classify(self, cleaned: CleanedEmail) -> ClassificationResult:
        if cleaned.otp_code:
            brand = cleaned.detected_brand or cleaned.from_name or cleaned.from_address
            compact = f"{brand}验证码：{cleaned.otp_code}"
            return ClassificationResult(
                category="otp",
                tags=["otp"],
                importance="urgent",
                notify_now=True,
                action_required=True,
                action_type="review",
                summary=compact,
                compact_notification=compact,
                reason="LLM 不可用，使用验证码保底识别",
                confidence=0.95,
                source="fallback",
                llm_output={},
            )

        return ClassificationResult(
            category="personal",
            tags=["personal"],
            importance="medium",
            notify_now=False,
            action_required=False,
            action_type="review",
            summary=self._default_summary(cleaned),
            compact_notification=self._compact_notification(cleaned),
            reason="LLM 不可用，使用通用保底分类",
            confidence=0.3,
            source="fallback",
            llm_output={},
        )

    @staticmethod
    def _default_summary(cleaned: CleanedEmail) -> str:
        sender = cleaned.from_name or cleaned.from_address
        if cleaned.snippet:
            return f"{sender}：{cleaned.subject_clean}。{cleaned.snippet}"
        return f"{sender}：{cleaned.subject_clean}"

    @staticmethod
    def _compact_notification(cleaned: CleanedEmail) -> str:
        if cleaned.otp_code:
            brand = cleaned.detected_brand or cleaned.from_name or cleaned.from_address
            return f"{brand}验证码：{cleaned.otp_code}"
        sender = cleaned.from_name or cleaned.from_address
        return f"{sender}：{cleaned.subject_clean}"
