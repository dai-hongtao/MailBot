from __future__ import annotations

import imaplib
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default

from app.types import AccountSettings


class ImapClient:
    def __init__(self, account: AccountSettings):
        self.account = account

    def connect(self) -> imaplib.IMAP4_SSL:
        client = imaplib.IMAP4_SSL(
            self.account.imap_host,
            self.account.imap_port,
            timeout=20,
        )
        client.login(self.account.username, self.account.password)
        return client

    def fetch_recent(self, mailbox: str, limit: int = 5, unseen_only: bool = False) -> list[dict]:
        client = self.connect()
        try:
            status, _ = client.select(mailbox)
            if status != "OK":
                raise RuntimeError(f"无法打开邮箱 {mailbox}")
            uidvalidity = self._extract_uidvalidity(client)

            criteria = "UNSEEN" if unseen_only else "ALL"
            status, data = client.uid("search", None, criteria)
            if status != "OK":
                raise RuntimeError("搜索邮件失败")

            raw_uids = [item.decode() for item in data[0].split()]
            recent_uids = raw_uids if limit <= 0 else raw_uids[-limit:]
            results = []
            for uid in recent_uids:
                status, msg_data = client.uid("fetch", uid, "(RFC822)")
                if status != "OK":
                    continue
                raw_bytes = self._extract_message_bytes(msg_data)
                if not raw_bytes:
                    continue
                results.append(
                    {
                        "uidvalidity": uidvalidity,
                        "uid": uid,
                        "raw_bytes": raw_bytes,
                    }
                )
            return results
        finally:
            try:
                client.logout()
            except Exception:
                pass

    def fetch_since_uid(self, mailbox: str, last_uid: str | None, limit: int = 0) -> tuple[list[dict], str | None]:
        client = self.connect()
        try:
            status, _ = client.select(mailbox)
            if status != "OK":
                raise RuntimeError(f"无法打开邮箱 {mailbox}")
            uidvalidity = self._extract_uidvalidity(client)

            status, data = client.uid("search", None, "ALL")
            if status != "OK":
                raise RuntimeError("搜索邮件失败")

            raw_uids = [item.decode() for item in data[0].split()]
            latest_uid = raw_uids[-1] if raw_uids else None
            if not raw_uids:
                return [], None

            if last_uid:
                threshold = self._parse_uid(last_uid)
                selected_uids = [uid for uid in raw_uids if self._parse_uid(uid) > threshold]
            else:
                selected_uids = raw_uids if limit <= 0 else raw_uids[-limit:]

            results = []
            for uid in selected_uids:
                status, msg_data = client.uid("fetch", uid, "(RFC822)")
                if status != "OK":
                    continue
                raw_bytes = self._extract_message_bytes(msg_data)
                if not raw_bytes:
                    continue
                results.append(
                    {
                        "uidvalidity": uidvalidity,
                        "uid": uid,
                        "raw_bytes": raw_bytes,
                    }
                )
            return results, latest_uid
        finally:
            try:
                client.logout()
            except Exception:
                pass

    def validate_connection(self, mailbox: str) -> tuple[bool, str]:
        client = self.connect()
        try:
            status, _ = client.select(mailbox)
            if status != "OK":
                return False, f"无法打开邮箱 {mailbox}"
            return True, "ok"
        finally:
            try:
                client.logout()
            except Exception:
                pass

    @staticmethod
    def parse_message(raw_bytes: bytes) -> EmailMessage:
        return BytesParser(policy=default).parsebytes(raw_bytes)

    @staticmethod
    def _extract_message_bytes(msg_data) -> bytes:
        for part in msg_data:
            if isinstance(part, tuple):
                return part[1]
        return b""

    @staticmethod
    def _extract_uidvalidity(client: imaplib.IMAP4_SSL) -> str:
        value = getattr(client, "untagged_responses", {}).get("UIDVALIDITY")
        if not value:
            return ""
        first = value[0] if isinstance(value, list) and value else value
        if isinstance(first, bytes):
            return first.decode(errors="ignore")
        return str(first)

    @staticmethod
    def _parse_uid(uid: str) -> int:
        try:
            return int(str(uid).strip())
        except (TypeError, ValueError):
            return -1
