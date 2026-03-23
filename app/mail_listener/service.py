from __future__ import annotations

import select
import socket
import threading
import time

from app.logging_utils import get_logger
from app.mail_ingest.gmail_client import GmailApiClient
from app.mail_ingest.imap_client import ImapClient
from app.mail_ingest.pipeline import ProcessingPipeline
from app.types import AccountSettings

logger = get_logger("mailbot.listener")


class IdleListener:
    def __init__(self, pipeline: ProcessingPipeline):
        self.pipeline = pipeline

    def listen_forever(
        self,
        preflight: dict[tuple[str, str], tuple[bool, str]] | None = None,
        *,
        notify_enabled: bool = True,
    ) -> None:
        threads = []
        logger.info("Listener start accounts=%s", len(self.pipeline.settings.accounts))
        for account in self.pipeline.settings.accounts:
            if not account.enabled:
                continue
            for mailbox in account.mailboxes:
                ok, detail = (preflight or {}).get((account.name, mailbox), (True, ""))
                if not ok:
                    logger.warning("Listener skip account=%s mailbox=%s reason=%s", account.name, mailbox, detail)
                    continue
                target = self._listen_gmail_account if account.provider == "gmail_api" else self._listen_imap_account
                logger.info("Listener spawn account=%s provider=%s mailbox=%s", account.name, account.provider, mailbox)
                thread = threading.Thread(
                    target=target,
                    args=(account, mailbox, notify_enabled),
                    daemon=True,
                )
                thread.start()
                threads.append(thread)

        for thread in threads:
            thread.join()

    def _listen_imap_account(self, account: AccountSettings, mailbox: str, notify_enabled: bool) -> None:
        client = ImapClient(account)
        idle_reset_seconds = max(1, self.pipeline.settings.idle_reset_minutes) * 60
        fetch_limit = max(1, self.pipeline.settings.live_fetch_limit)
        state_key = f"imap_uid:{account.name}:{mailbox}"
        while True:
            mail = None
            try:
                logger.info("IMAP listen connecting account=%s mailbox=%s", account.name, mailbox)
                mail = client.connect()
                status, _ = mail.select(mailbox)
                if status != "OK":
                    raise RuntimeError(f"无法打开邮箱 {mailbox}")

                self._fetch_missed_messages(client, account, mailbox, fetch_limit, state_key, notify_enabled)

                tag = mail._new_tag()
                mail.send(f"{tag} IDLE\r\n".encode())
                ack = mail.readline()
                if b"+" not in ack:
                    raise RuntimeError("IDLE 启动失败")
                idle_started_at = time.monotonic()
                logger.info("IMAP idle entered account=%s mailbox=%s", account.name, mailbox)

                while True:
                    if time.monotonic() - idle_started_at >= idle_reset_seconds:
                        logger.info("IMAP idle reset account=%s mailbox=%s reason=scheduled", account.name, mailbox)
                        raise RuntimeError("IDLE 到达重置时间，主动重连")

                    if hasattr(mail, "sock") and mail.sock:
                        readable, _, _ = select.select([mail.sock], [], [], 60)
                        if not readable:
                            continue
                    try:
                        line = mail.readline()
                    except (socket.timeout, OSError) as exc:
                        logger.warning("IMAP idle read failed account=%s mailbox=%s error=%s", account.name, mailbox, exc)
                        continue
                    if not line:
                        raise RuntimeError("IDLE 连接断开")

                    line_str = line.decode(errors="ignore").strip()
                    if "EXISTS" not in line_str:
                        continue
                    logger.info("IMAP new mail signal account=%s mailbox=%s line=%s", account.name, mailbox, line_str)

                    mail.send(b"DONE\r\n")
                    mail.readline()

                    self._fetch_missed_messages(client, account, mailbox, fetch_limit, state_key, notify_enabled)

                    tag = mail._new_tag()
                    mail.send(f"{tag} IDLE\r\n".encode())
                    ack = mail.readline()
                    if b"+" not in ack:
                        raise RuntimeError("IDLE 重启失败")
                    idle_started_at = time.monotonic()
            except Exception as exc:
                logger.warning("IMAP listen reconnect account=%s mailbox=%s error=%s retry_in=5s", account.name, mailbox, exc)
                time.sleep(5)
            finally:
                try:
                    if mail:
                        mail.logout()
                except Exception:
                    pass

    def _fetch_missed_messages(
        self,
        client: ImapClient,
        account: AccountSettings,
        mailbox: str,
        limit: int,
        state_key: str,
        notify_enabled: bool,
    ) -> None:
        last_uid = self.pipeline.db.get_sync_state(state_key)
        logger.info(
            "Fetch missed mail start account=%s mailbox=%s limit=%s last_uid=%s",
            account.name,
            mailbox,
            limit,
            last_uid or "",
        )
        fetch_limit = 0 if last_uid else limit
        items, latest_uid = client.fetch_since_uid(mailbox, last_uid=last_uid, limit=fetch_limit)
        for item in items:
            logger.info("Fetch missed mail item account=%s mailbox=%s uid=%s", account.name, mailbox, item["uid"])
            self.pipeline.process_raw_email(
                raw_bytes=item["raw_bytes"],
                account_name=account.name,
                mailbox=mailbox,
                uidvalidity=item["uidvalidity"],
                uid=item["uid"],
                notify_enabled=notify_enabled,
            )
        if latest_uid:
            self.pipeline.db.set_sync_state(state_key, latest_uid)

    def _listen_gmail_account(self, account: AccountSettings, mailbox: str, notify_enabled: bool) -> None:
        client = GmailApiClient(account)
        fetch_limit = max(1, self.pipeline.settings.live_fetch_limit)
        poll_seconds = max(5, account.poll_interval_seconds)
        state_key = f"gmail_history:{account.name}:{mailbox}"

        while True:
            try:
                logger.info("Gmail listen poll account=%s mailbox=%s", account.name, mailbox)
                history_id = self.pipeline.db.get_sync_state(state_key)
                if not history_id:
                    logger.info("Gmail listen bootstrap account=%s mailbox=%s", account.name, mailbox)
                    for item in client.fetch_recent(mailbox, limit=fetch_limit, unseen_only=True):
                        logger.info("Gmail bootstrap item account=%s mailbox=%s uid=%s", account.name, mailbox, item["uid"])
                        self.pipeline.process_raw_email(
                            raw_bytes=item["raw_bytes"],
                            account_name=account.name,
                            mailbox=mailbox,
                            uidvalidity=item["uidvalidity"],
                            uid=item["uid"],
                            notify_enabled=notify_enabled,
                        )
                        if item.get("history_id"):
                            history_id = str(item["history_id"])

                    latest_history_id = client.get_latest_history_id(mailbox)
                    if latest_history_id:
                        self.pipeline.db.set_sync_state(state_key, latest_history_id)
                else:
                    items, latest_history_id = client.fetch_added_since(mailbox, history_id)
                    logger.info(
                        "Gmail listen delta account=%s mailbox=%s new_items=%s",
                        account.name,
                        mailbox,
                        len(items),
                    )
                    for item in items:
                        logger.info("Gmail delta item account=%s mailbox=%s uid=%s", account.name, mailbox, item["uid"])
                        self.pipeline.process_raw_email(
                            raw_bytes=item["raw_bytes"],
                            account_name=account.name,
                            mailbox=mailbox,
                            uidvalidity=item["uidvalidity"],
                            uid=item["uid"],
                            notify_enabled=notify_enabled,
                        )

                    if latest_history_id:
                        self.pipeline.db.set_sync_state(state_key, latest_history_id)
                    else:
                        refreshed_history_id = client.get_latest_history_id(mailbox)
                        if refreshed_history_id:
                            self.pipeline.db.set_sync_state(state_key, refreshed_history_id)
            except Exception as exc:
                logger.warning(
                    "Gmail listen retry account=%s mailbox=%s error=%s retry_in=%ss",
                    account.name,
                    mailbox,
                    exc,
                    poll_seconds,
                )

            time.sleep(poll_seconds)
