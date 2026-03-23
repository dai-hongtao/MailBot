from __future__ import annotations

import json
import re
from typing import Any

import requests

from app.llm.http_client import request_with_local_bypass
from app.llm.model_cache import mark_model_failed, mark_model_healthy, resolve_candidate_models
from app.llm.output_cleaner import strip_model_meta_output
from app.llm.runtime import ensure_model_loaded, invalidate_loaded_model
from app.logging_utils import get_logger
from app.types import AppSettings


JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)
DIGEST_SCHEMA = {
    "name": "daily_digest",
    "schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
        },
        "required": ["summary"],
        "additionalProperties": False,
    },
}
DIGEST_SYSTEM_PROMPT = (
    "你是一个负责电子邮件理解、总结、整理的 AI 助手。"
    "你的任务是根据最近一段时间内已经完成分类的收件箱邮件，生成一段适合企业微信阅读的中文每日摘要。"
    "你会同时收到两类信息：一类是邮件原始信息在系统中的保留结果，例如原始主题、清洗后的正文、最新回复、引用历史、附件摘要等；"
    "另一类是第一次邮件理解后写入数据库的结构化结果，例如标签、重要度、摘要、是否需要通知、原因等。"
    "你必须结合这两类信息一起总结。"
    "不要编造不存在的信息。"
    "importance 为 urgent 和 high 的，必须在写在总结中，并以邮件为单位，逐一简单地描述邮件内容。"
    "importance 为 medium，即中等重要的内容，也可以在“其次”里，简短地一笔带过，避免漏信息。但无需逐个邮件逐一描述。"
    "importance 为 low 或 ignore 的，如营销信息、社交平台常规推送、普通 newsletter，直接忽略，连提都不要提到！"
    "如果邮件内容和速卖通、Lazada 相关、阿里巴巴国际站相关，直接忽略，连提都不要提到！"
    "在邮件的最开头，请先告诉我今天的日期。"
    "在邮件最后，请一笔带过、简略地说一下除了重要邮件之外，还有什么中等重要或不重要的信息，几个关键词就够了。"
    "语气自然一点，像真人助理，不要太严肃，不要太有班味。"
    "如果确实没有值得关注的内容，可以明确说今天没有什么需要特别关注的。"
    "输出要清晰、美观、有条理，要段落清楚、易于阅读。总结会以纯文本格式发送，所以不要用任何MD语法，也不要用任何换行符。"
    "必须按给定 JSON Schema 返回。"
)
DIGEST_USER_PROMPT_PREFIX = (
    "下面是收件箱近 24 小时邮件的原始信息与第一次理解结果。"
    "请生成每日总结正文，准备发送到用户的企业微信："
)
logger = get_logger("mailbot.digest")


class DigestLLMService:
    def __init__(self, settings: AppSettings):
        self.settings = settings
        self._resolved_model: str | None = None

    def build_summary(
        self,
        *,
        rows: list[dict[str, Any]],
        window_start: str,
        window_end: str,
        hours: int,
    ) -> str | None:
        if not self.settings.allow_llm_classification or not self.settings.lm_studio_model:
            return None

        ensure_model_loaded(self.settings)

        payload = {
            "window_start": window_start,
            "window_end": window_end,
            "hours": hours,
            "emails": rows,
        }
        messages = [
            {"role": "system", "content": DIGEST_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": DIGEST_USER_PROMPT_PREFIX + json.dumps(payload, ensure_ascii=False),
            },
        ]
        request_body = {
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 520,
            "response_format": {
                "type": "json_schema",
                "json_schema": DIGEST_SCHEMA,
            },
        }
        url = f"{self.settings.lm_studio_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.lm_studio_api_key}",
            "Content-Type": "application/json",
        }

        for model in self._candidate_models():
            logger.info("Digest LLM request start model=%s emails=%s", model, len(rows))
            try:
                response = request_with_local_bypass(
                    "POST",
                    url,
                    headers=headers,
                    json={**request_body, "model": model},
                    timeout=240,
                )
                body = response.json()
            except requests.RequestException as exc:
                logger.warning("Digest LLM request failed model=%s error=%s", model, exc)
                invalidate_loaded_model(self.settings, model=model)
                mark_model_failed(model)
                continue
            except ValueError as exc:
                logger.warning("Digest LLM returned non-JSON body model=%s error=%s", model, exc)
                continue

            error_payload = body.get("error")
            if not response.ok or error_payload:
                error_message = ""
                if isinstance(error_payload, dict):
                    error_message = str(error_payload.get("message", "")).strip()
                elif error_payload:
                    error_message = str(error_payload).strip()
                logger.warning(
                    "Digest LLM request error model=%s status=%s error=%s",
                    model,
                    response.status_code,
                    error_message or "unknown",
                )
                if "channel error" in error_message.lower():
                    invalidate_loaded_model(self.settings, model=model)
                    mark_model_failed(model)
                if "model has crashed" in error_message.lower():
                    invalidate_loaded_model(self.settings, model=model)
                continue

            content = (
                body.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
            )
            extracted = self._extract_summary_payload(str(content or ""))
            summary_text = str(extracted.get("summary", "")).strip() if extracted else ""
            if not summary_text:
                logger.warning("Digest LLM response empty summary model=%s", model)
                continue
            if summary_text in {"...", "。。。"}:
                logger.warning("Digest LLM response placeholder summary model=%s", model)
                continue

            self._resolved_model = model
            mark_model_healthy(model)
            logger.info("Digest LLM request done model=%s", model)
            return summary_text

        logger.warning("Digest LLM request exhausted all candidate models")
        return None

    def _candidate_models(self) -> list[str]:
        return resolve_candidate_models(
            self.settings,
            [
                candidate
                for candidate in [self._resolved_model, self.settings.lm_studio_model, *self.settings.lm_studio_model_fallbacks]
                if candidate
            ],
        )

    @staticmethod
    def _extract_summary_payload(content: str) -> dict[str, Any] | None:
        cleaned = strip_model_meta_output(content)
        if not cleaned:
            return None

        try:
            payload = json.loads(cleaned)
            if isinstance(payload, dict):
                return payload
        except json.JSONDecodeError:
            pass

        match = JSON_BLOCK_RE.search(cleaned)
        if not match:
            return None
        try:
            payload = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
        return payload if isinstance(payload, dict) else None
