from __future__ import annotations

import base64
import json
import socket
import urllib.parse
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import httplib2

from app.logging_utils import get_logger
from app.types import AccountSettings


GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_HTTP_TIMEOUT_SECONDS = 30
logger = get_logger("mailbot.gmail")


class GmailApiClient:
    def __init__(self, account: AccountSettings):
        self.account = account

    def authorize_interactively(self) -> None:
        creds = self._load_credentials(interactive=True)
        self._save_credentials(creds)

    def fetch_recent(self, mailbox: str, limit: int = 5, unseen_only: bool = False) -> list[dict]:
        logger.info("Gmail fetch start account=%s mailbox=%s limit=%s", self.account.name, mailbox, limit)
        service = self._build_service()
        user_id = self.account.gmail_user_id or "me"
        max_results = 100 if limit <= 0 else min(max(1, limit), 100)
        query = "is:unread" if unseen_only else None
        items: list[dict] = []
        page_token: str | None = None

        while True:
            response = (
                service.users()
                .messages()
                .list(
                    userId=user_id,
                    labelIds=[mailbox],
                    q=query,
                    maxResults=max_results,
                    pageToken=page_token,
                )
                .execute()
            )
            items.extend(response.get("messages", []))
            page_token = response.get("nextPageToken")
            if limit > 0 or not page_token:
                break

        selected = items if limit <= 0 else items[:limit]
        selected.reverse()
        results = [self._fetch_message(service, mailbox, item["id"]) for item in selected]
        logger.info("Gmail fetch done account=%s mailbox=%s count=%s", self.account.name, mailbox, len(results))
        return results

    def fetch_added_since(self, mailbox: str, start_history_id: str) -> tuple[list[dict], str | None]:
        service = self._build_service()
        user_id = self.account.gmail_user_id or "me"
        page_token: str | None = None
        message_ids: list[str] = []
        latest_history_id: str | None = None

        while True:
            try:
                response = (
                    service.users()
                    .history()
                    .list(
                        userId=user_id,
                        startHistoryId=start_history_id,
                        labelId=mailbox,
                        historyTypes=["messageAdded"],
                        maxResults=100,
                        pageToken=page_token,
                    )
                    .execute()
                )
            except HttpError as exc:
                if getattr(exc, "status_code", None) == 404 or getattr(getattr(exc, "resp", None), "status", None) == 404:
                    logger.warning("Gmail history expired account=%s mailbox=%s", self.account.name, mailbox)
                    return [], None
                raise

            latest_history_id = str(response.get("historyId") or latest_history_id or "")
            for history in response.get("history", []):
                for entry in history.get("messagesAdded", []):
                    message = entry.get("message", {})
                    message_id = str(message.get("id", "")).strip()
                    if message_id and message_id not in message_ids:
                        message_ids.append(message_id)

            page_token = response.get("nextPageToken")
            if not page_token:
                break

        if not latest_history_id:
            latest_history_id = self.get_latest_history_id(mailbox)

        results = [self._fetch_message(service, mailbox, message_id) for message_id in message_ids]
        logger.info(
            "Gmail delta done account=%s mailbox=%s new_count=%s latest_history_id=%s",
            self.account.name,
            mailbox,
            len(results),
            latest_history_id or "",
        )
        return results, latest_history_id

    def get_latest_history_id(self, mailbox: str) -> str:
        service = self._build_service()
        user_id = self.account.gmail_user_id or "me"
        response = (
            service.users()
            .messages()
            .list(userId=user_id, labelIds=[mailbox], maxResults=1)
            .execute()
        )
        messages = response.get("messages", [])
        if messages:
            message = (
                service.users()
                .messages()
                .get(userId=user_id, id=messages[0]["id"], format="metadata")
                .execute()
            )
            history_id = str(message.get("historyId", "")).strip()
            if history_id:
                return history_id

        profile = service.users().getProfile(userId=user_id).execute()
        history_id = str(profile.get("historyId", "")).strip()
        return history_id

    def _fetch_message(self, service, mailbox: str, message_id: str) -> dict:
        payload = (
            service.users()
            .messages()
            .get(userId=self.account.gmail_user_id or "me", id=message_id, format="raw")
            .execute()
        )
        raw_bytes = self._decode_raw_message(payload["raw"])
        return {
            "uidvalidity": "gmail-api",
            "uid": str(payload.get("id", message_id)),
            "history_id": str(payload.get("historyId", "")),
            "mailbox": mailbox,
            "raw_bytes": raw_bytes,
        }

    def _build_service(self):
        proxy_url = self._select_proxy_url()
        logger.info(
            "Gmail build service start account=%s timeout=%ss proxy_enabled=%s proxy_url=%s",
            self.account.name,
            GMAIL_HTTP_TIMEOUT_SECONDS,
            self.account.gmail_proxy_enabled,
            self._mask_proxy_url(proxy_url),
        )
        credentials = self._load_credentials(interactive=False)
        http = httplib2.Http(timeout=GMAIL_HTTP_TIMEOUT_SECONDS, proxy_info=self._build_proxy_info(proxy_url))
        authed_http = AuthorizedHttp(credentials, http=http)
        service = build("gmail", "v1", http=authed_http, cache_discovery=False)
        logger.info("Gmail build service done account=%s", self.account.name)
        return service

    def _load_credentials(self, *, interactive: bool) -> Credentials:
        token_path = self._token_path()
        creds: Credentials | None = None
        if token_path.exists():
            logger.info("Gmail load token account=%s token_path=%s", self.account.name, token_path)
            creds = Credentials.from_authorized_user_file(str(token_path), [GMAIL_READONLY_SCOPE])

        if creds and creds.expired and creds.refresh_token:
            logger.info("Gmail token refresh start account=%s", self.account.name)
            creds.refresh(Request())
            self._save_credentials(creds)
            logger.info("Gmail token refresh done account=%s", self.account.name)
            return creds

        if creds and creds.valid:
            logger.info("Gmail token valid account=%s expiry=%s", self.account.name, getattr(creds, "expiry", None))
            return creds

        if not interactive:
            raise RuntimeError(
                f"Gmail 账号 {self.account.name} 尚未授权，请先执行 gmail-auth --account {json.dumps(self.account.name, ensure_ascii=False)}"
            )

        client_secret_path = self._client_secret_path()
        flow = InstalledAppFlow.from_client_secrets_file(
            str(client_secret_path),
            [GMAIL_READONLY_SCOPE],
        )
        logger.info("Gmail interactive auth start account=%s client_secret=%s", self.account.name, client_secret_path)
        creds = flow.run_local_server(port=0)
        logger.info("Gmail interactive auth done account=%s", self.account.name)
        return creds

    def _save_credentials(self, creds: Credentials) -> None:
        token_path = self._token_path()
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
        logger.info("Gmail token saved account=%s token_path=%s", self.account.name, token_path)

    def validate_connection(self, mailbox: str) -> tuple[bool, str]:
        try:
            logger.info("Gmail preflight start account=%s mailbox=%s", self.account.name, mailbox)
            service = self._build_service()
            logger.info("Gmail preflight request start account=%s mailbox=%s user_id=%s", self.account.name, mailbox, self.account.gmail_user_id or "me")
            response = (
                service.users()
                .messages()
                .list(
                    userId=self.account.gmail_user_id or "me",
                    labelIds=[mailbox],
                    maxResults=1,
                )
                .execute()
            )
            count = len(response.get("messages", []))
            logger.info("Gmail preflight request done account=%s mailbox=%s messages=%s", self.account.name, mailbox, count)
            return True, f"ok messages={count}"
        except Exception as exc:
            detail = self._format_exception_detail(exc)
            logger.warning(
                "Gmail preflight failed account=%s mailbox=%s error_type=%s detail=%s",
                self.account.name,
                mailbox,
                type(exc).__name__,
                detail,
                exc_info=True,
            )
            return False, detail

    def _client_secret_path(self) -> Path:
        if not self.account.oauth_client_secret_path:
            raise RuntimeError(f"Gmail 账号 {self.account.name} 缺少 oauth_client_secret_path 配置")
        path = Path(self.account.oauth_client_secret_path)
        if not path.is_absolute():
            path = Path.cwd() / path
        if not path.exists():
            raise RuntimeError(f"Gmail OAuth client 文件不存在: {path}")
        return path

    def _token_path(self) -> Path:
        if not self.account.oauth_token_path:
            raise RuntimeError(f"Gmail 账号 {self.account.name} 缺少 oauth_token_path 配置")
        path = Path(self.account.oauth_token_path)
        if not path.is_absolute():
            path = Path.cwd() / path
        return path

    @staticmethod
    def _decode_raw_message(raw_text: str) -> bytes:
        padded = raw_text + "=" * (-len(raw_text) % 4)
        return base64.urlsafe_b64decode(padded.encode("utf-8"))

    def _select_proxy_url(self) -> str | None:
        if not self.account.gmail_proxy_enabled:
            return None
        for value in (
            self.account.gmail_https_proxy,
            self.account.gmail_all_proxy,
            self.account.gmail_http_proxy,
        ):
            proxy_url = value.strip()
            if proxy_url:
                return proxy_url
        raise RuntimeError(
            f"Gmail 账号 {self.account.name} 已启用代理，但未配置 gmail_https_proxy / gmail_all_proxy / gmail_http_proxy"
        )

    def _build_proxy_info(self, proxy_url: str | None):
        if not proxy_url:
            return None
        if httplib2.socks is None:
            raise RuntimeError(
                "Gmail 代理已启用，但当前环境缺少 PySocks 依赖，无法让 httplib2 通过 HTTP/SOCKS5 代理访问网络"
            )

        parsed = urllib.parse.urlparse(proxy_url)
        scheme = parsed.scheme.lower()
        if scheme in {"http", "https"}:
            proxy_type = 3
        elif scheme in {"socks5", "socks"}:
            proxy_type = 2
        elif scheme == "socks4":
            proxy_type = 1
        else:
            raise RuntimeError(f"Gmail 代理协议不支持: {scheme or '<empty>'}")

        if not parsed.hostname:
            raise RuntimeError(f"Gmail 代理地址缺少 host: {proxy_url}")

        if parsed.port is None:
            default_port = 1080 if scheme.startswith("socks") else 8080
        else:
            default_port = parsed.port

        return httplib2.ProxyInfo(
            proxy_type=proxy_type,
            proxy_host=parsed.hostname,
            proxy_port=default_port,
            proxy_rdns=True,
            proxy_user=urllib.parse.unquote(parsed.username) if parsed.username else None,
            proxy_pass=urllib.parse.unquote(parsed.password) if parsed.password else None,
            proxy_headers=None,
        )

    @staticmethod
    def _mask_proxy_url(proxy_url: str | None) -> str:
        if not proxy_url:
            return ""
        parsed = urllib.parse.urlparse(proxy_url)
        if not parsed.hostname:
            return proxy_url
        auth = ""
        if parsed.username:
            auth = urllib.parse.quote(parsed.username)
            if parsed.password:
                auth += ":***"
            auth += "@"
        port = f":{parsed.port}" if parsed.port is not None else ""
        return f"{parsed.scheme}://{auth}{parsed.hostname}{port}"

    @staticmethod
    def _format_exception_detail(exc: Exception) -> str:
        parts = [type(exc).__name__]
        message = str(exc).strip()
        if message:
            parts.append(message)
        if isinstance(exc, socket.timeout):
            parts.append("socket timeout")
        reason = getattr(exc, "reason", None)
        if reason:
            parts.append(f"reason={reason!r}")
        resp = getattr(exc, "resp", None)
        status = getattr(resp, "status", None)
        if status is not None:
            parts.append(f"http_status={status}")
        uri = getattr(exc, "uri", None)
        if uri:
            parts.append(f"uri={uri}")
        return " | ".join(parts)
