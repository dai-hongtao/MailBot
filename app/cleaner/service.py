from __future__ import annotations

import html
import re
from email.header import decode_header
from email.message import EmailMessage, Message
from email.utils import getaddresses, parsedate_to_datetime

from app.types import CleanedEmail


URL_RE = re.compile(r"https?://[^\s<>()\"]+")
OTP_RE = re.compile(r"(?<!\d)(\d{4,8})(?!\d)")
MONEY_RE = re.compile(r"(?:[$€£¥]|RMB|USD|CNY)\s?\d[\d,]*(?:\.\d+)?", re.IGNORECASE)
QUOTE_SPLIT_RE = re.compile(
    r"\n(?:On .+? wrote:|From: .+?Sent: .+?|发件人: .+?|-----Original Message-----)",
    re.IGNORECASE | re.DOTALL,
)
OTP_HINTS = (
    "验证码",
    "verification code",
    "login code",
    "one-time password",
    "otp",
    "security code",
    "登录码",
)


def decode_mime_header(value: str | None) -> str:
    if not value:
        return ""

    parts = []
    for chunk, encoding in decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(encoding or "utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts).strip()


def _payload_to_text(part: Message) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        raw = part.get_payload()
        return raw if isinstance(raw, str) else ""

    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def html_to_text(source: str) -> str:
    cleaned = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", source)
    cleaned = re.sub(r"(?i)<br\s*/?>", "\n", cleaned)
    cleaned = re.sub(r"(?i)</p\s*>", "\n", cleaned)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html.unescape(cleaned)
    return normalize_text(cleaned)


def normalize_text(source: str) -> str:
    text = source.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_latest_reply(body: str) -> tuple[str, str]:
    match = QUOTE_SPLIT_RE.search(body)
    if not match:
        return body, ""
    return body[: match.start()].strip(), body[match.start() :].strip()


def detect_language(text: str) -> str:
    if re.search(r"[\u4e00-\u9fff]", text):
        return "zh"
    return "en"


def detect_otp(subject: str, body: str) -> str | None:
    merged = f"{subject}\n{body}"
    merged_lower = merged.lower()
    if not any(hint in merged_lower for hint in OTP_HINTS):
        return None

    match = OTP_RE.search(merged)
    return match.group(1) if match else None


def detect_brand(from_name: str, from_address: str, subject: str) -> str | None:
    if from_name:
        return from_name
    domain = from_address.split("@")[-1] if "@" in from_address else ""
    if domain:
        return domain.split(".")[0].capitalize()
    if subject:
        return subject.split()[0]
    return None


class EmailCleaner:
    def clean(self, message: EmailMessage) -> CleanedEmail:
        subject_raw = decode_mime_header(message.get("Subject"))
        subject_clean = normalize_text(subject_raw)

        from_pairs = getaddresses(message.get_all("From", []))
        from_name, from_address = ("", "")
        if from_pairs:
            from_name = decode_mime_header(from_pairs[0][0])
            from_address = from_pairs[0][1]

        to_pairs = getaddresses(message.get_all("To", []))
        to_addresses = [addr for _, addr in to_pairs if addr]

        reply_to_pairs = getaddresses(message.get_all("Reply-To", []))
        reply_to = reply_to_pairs[0][1] if reply_to_pairs else ""

        received_at = ""
        raw_date = message.get("Date")
        if raw_date:
            try:
                received_at = parsedate_to_datetime(raw_date).astimezone().isoformat()
            except Exception:
                received_at = raw_date

        plain_parts: list[str] = []
        html_parts: list[str] = []
        for part in message.walk():
            if part.is_multipart():
                continue
            if part.get_content_disposition() == "attachment":
                continue
            content_type = part.get_content_type()
            text = _payload_to_text(part)
            if content_type == "text/plain":
                plain_parts.append(text)
            elif content_type == "text/html":
                html_parts.append(text)

        body_text = "\n\n".join(filter(None, plain_parts))
        if not body_text and html_parts:
            body_text = html_to_text("\n\n".join(html_parts))

        body_text_clean = normalize_text(body_text)
        body_text_latest_reply, quoted_history_text = split_latest_reply(body_text_clean)
        urls = URL_RE.findall(body_text_clean)
        otp_code = detect_otp(subject_clean, body_text_clean)
        detected_brand = detect_brand(from_name, from_address, subject_clean)
        money_hints = MONEY_RE.findall(body_text_clean)
        snippet = normalize_text((body_text_latest_reply or body_text_clean)[:240])
        message_id = (message.get("Message-ID") or "").strip()
        language = detect_language(f"{subject_clean}\n{body_text_clean}")

        return CleanedEmail(
            message_id=message_id,
            subject_raw=subject_raw,
            subject_clean=subject_clean,
            from_name=from_name,
            from_address=from_address,
            to_addresses=to_addresses,
            reply_to=reply_to,
            received_at=received_at,
            body_text_clean=body_text_clean,
            body_text_latest_reply=body_text_latest_reply or body_text_clean,
            quoted_history_text=quoted_history_text,
            snippet=snippet,
            urls=urls,
            otp_code=otp_code,
            detected_brand=detected_brand,
            money_hints=money_hints,
            language=language,
        )
