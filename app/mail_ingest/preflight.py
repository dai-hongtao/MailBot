from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed

from app.logging_utils import get_logger
from app.mail_ingest.client_factory import build_mail_client
from app.types import AccountSettings


logger = get_logger("mailbot.preflight")


def check_accounts(accounts: tuple[AccountSettings, ...]) -> dict[tuple[str, str], tuple[bool, str]]:
    enabled_targets = [
        (account, mailbox)
        for account in accounts
        if account.enabled
        for mailbox in account.mailboxes
    ]
    if not enabled_targets:
        return {}

    logger.info("Account preflight start targets=%s", len(enabled_targets))
    results: dict[tuple[str, str], tuple[bool, str]] = {}
    with ThreadPoolExecutor(max_workers=min(8, len(enabled_targets))) as executor:
        future_map = {
            executor.submit(_check_one, account, mailbox): (account.name, mailbox)
            for account, mailbox in enabled_targets
        }
        for future in as_completed(future_map):
            key = future_map[future]
            try:
                ok, detail = future.result()
            except Exception as exc:
                ok, detail = False, str(exc)
            results[key] = (ok, detail)
            level = logger.info if ok else logger.warning
            level("Account preflight account=%s mailbox=%s ok=%s detail=%s", key[0], key[1], ok, detail)

    return results


def _check_one(account: AccountSettings, mailbox: str) -> tuple[bool, str]:
    client = build_mail_client(account)
    return client.validate_connection(mailbox)
