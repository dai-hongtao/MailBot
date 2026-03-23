from __future__ import annotations

import re


THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
FINAL_BLOCK_RE = re.compile(r"<final>(.*?)</final>", re.DOTALL | re.IGNORECASE)
CODE_FENCE_RE = re.compile(r"^```(?:\w+)?\s*|\s*```$", re.DOTALL)
FINAL_ANSWER_MARKERS = (
    "最终答案：",
    "最终回答：",
    "最终输出：",
    "答案：",
    "答复：",
    "Final answer:",
    "Final Answer:",
)
REASONING_PREFIX_PATTERNS = (
    r"(?is)^思考过程[:：].*$",
    r"(?is)^推理过程[:：].*$",
    r"(?is)^分析[:：].*$",
    r"(?is)^reasoning[:：].*$",
    r"(?is)^thinking[:：].*$",
)


def strip_model_meta_output(content: str) -> str:
    value = THINK_BLOCK_RE.sub("", content or "").strip()
    if not value:
        return ""

    final_match = FINAL_BLOCK_RE.search(value)
    if final_match:
        return final_match.group(1).strip()

    for marker in FINAL_ANSWER_MARKERS:
        if marker in value:
            value = value.split(marker, 1)[1].strip()

    value = CODE_FENCE_RE.sub("", value).strip()

    for pattern in REASONING_PREFIX_PATTERNS:
        value = re.sub(pattern, "", value).strip()

    if value.lower().startswith("thinking process:"):
        return ""

    return value
