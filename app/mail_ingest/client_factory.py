from __future__ import annotations

from app.mail_ingest.gmail_client import GmailApiClient
from app.mail_ingest.imap_client import ImapClient
from app.types import AccountSettings


def build_mail_client(account: AccountSettings) -> ImapClient | GmailApiClient:
    if account.provider == "gmail_api":
        return GmailApiClient(account)
    return ImapClient(account)
