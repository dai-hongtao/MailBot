from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from app.types import AttachmentRecord, ClassificationResult, CleanedEmail


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.initialize()

    @contextmanager
    def connect(self) -> Iterable[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS emails (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_name TEXT NOT NULL,
                    mailbox TEXT NOT NULL,
                    uidvalidity TEXT NOT NULL DEFAULT '',
                    uid TEXT NOT NULL DEFAULT '',
                    message_id TEXT NOT NULL DEFAULT '',
                    from_name TEXT NOT NULL DEFAULT '',
                    from_address TEXT NOT NULL DEFAULT '',
                    to_addresses TEXT NOT NULL DEFAULT '',
                    reply_to TEXT NOT NULL DEFAULT '',
                    subject_raw TEXT NOT NULL DEFAULT '',
                    subject_clean TEXT NOT NULL DEFAULT '',
                    received_at TEXT NOT NULL DEFAULT '',
                    raw_eml_path TEXT NOT NULL DEFAULT '',
                    raw_eml_blob BLOB,
                    body_text_clean TEXT NOT NULL DEFAULT '',
                    body_text_latest_reply TEXT NOT NULL DEFAULT '',
                    quoted_history_text TEXT NOT NULL DEFAULT '',
                    snippet TEXT NOT NULL DEFAULT '',
                    otp_code TEXT,
                    detected_brand TEXT,
                    attachment_summary TEXT NOT NULL DEFAULT '',
                    has_attachments INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'processed',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(account_name, mailbox, uidvalidity, uid)
                );

                CREATE TABLE IF NOT EXISTS attachments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email_id INTEGER NOT NULL,
                    filename TEXT NOT NULL,
                    mime_type TEXT NOT NULL DEFAULT '',
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    sha256 TEXT NOT NULL DEFAULT '',
                    saved_path TEXT,
                    text_path TEXT,
                    text_preview TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    extract_status TEXT NOT NULL DEFAULT '',
                    too_large INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(email_id) REFERENCES emails(id)
                );

                CREATE TABLE IF NOT EXISTS classifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email_id INTEGER NOT NULL UNIQUE,
                    category TEXT NOT NULL,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    importance TEXT NOT NULL,
                    notify_now INTEGER NOT NULL DEFAULT 0,
                    action_required INTEGER NOT NULL DEFAULT 0,
                    action_type TEXT NOT NULL DEFAULT 'none',
                    summary TEXT NOT NULL DEFAULT '',
                    compact_notification TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL DEFAULT '',
                    confidence REAL NOT NULL DEFAULT 0,
                    source TEXT NOT NULL DEFAULT 'heuristic',
                    llm_output_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(email_id) REFERENCES emails(id)
                );

                CREATE TABLE IF NOT EXISTS notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email_id INTEGER NOT NULL,
                    channel TEXT NOT NULL,
                    payload_text TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    error_message TEXT,
                    sent_at TEXT NOT NULL,
                    FOREIGN KEY(email_id) REFERENCES emails(id)
                );

                CREATE TABLE IF NOT EXISTS digests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    window_start TEXT NOT NULL,
                    window_end TEXT NOT NULL,
                    summary_text TEXT NOT NULL,
                    status TEXT NOT NULL,
                    sent_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sync_state (
                    state_key TEXT PRIMARY KEY,
                    state_value TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );
                """
            )
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS email_search
                    USING fts5(email_id UNINDEXED, subject, body, attachments, summary);
                    """
                )
            except sqlite3.OperationalError:
                pass
            self._ensure_column(conn, "emails", "raw_eml_blob", "BLOB")
            self._ensure_column(conn, "classifications", "tags_json", "TEXT NOT NULL DEFAULT '[]'")

    @staticmethod
    def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl_suffix: str) -> None:
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column in columns:
            return
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_suffix}")

    def upsert_email(
        self,
        *,
        account_name: str,
        mailbox: str,
        uidvalidity: str,
        uid: str,
        cleaned: CleanedEmail,
        raw_eml_path: str,
        raw_eml_blob: bytes,
        has_attachments: bool,
    ) -> int:
        now = utcnow_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO emails (
                    account_name, mailbox, uidvalidity, uid, message_id, from_name, from_address,
                    to_addresses, reply_to, subject_raw, subject_clean, received_at, raw_eml_path, raw_eml_blob,
                    body_text_clean, body_text_latest_reply, quoted_history_text, snippet, otp_code,
                    detected_brand, has_attachments, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(account_name, mailbox, uidvalidity, uid) DO UPDATE SET
                    message_id=excluded.message_id,
                    from_name=excluded.from_name,
                    from_address=excluded.from_address,
                    to_addresses=excluded.to_addresses,
                    reply_to=excluded.reply_to,
                    subject_raw=excluded.subject_raw,
                    subject_clean=excluded.subject_clean,
                    received_at=excluded.received_at,
                    raw_eml_path=excluded.raw_eml_path,
                    raw_eml_blob=excluded.raw_eml_blob,
                    body_text_clean=excluded.body_text_clean,
                    body_text_latest_reply=excluded.body_text_latest_reply,
                    quoted_history_text=excluded.quoted_history_text,
                    snippet=excluded.snippet,
                    otp_code=excluded.otp_code,
                    detected_brand=excluded.detected_brand,
                    has_attachments=excluded.has_attachments,
                    updated_at=excluded.updated_at
                """,
                (
                    account_name,
                    mailbox,
                    uidvalidity,
                    uid,
                    cleaned.message_id,
                    cleaned.from_name,
                    cleaned.from_address,
                    json.dumps(cleaned.to_addresses, ensure_ascii=False),
                    cleaned.reply_to,
                    cleaned.subject_raw,
                    cleaned.subject_clean,
                    cleaned.received_at,
                    raw_eml_path,
                    sqlite3.Binary(raw_eml_blob),
                    cleaned.body_text_clean,
                    cleaned.body_text_latest_reply,
                    cleaned.quoted_history_text,
                    cleaned.snippet,
                    cleaned.otp_code,
                    cleaned.detected_brand,
                    int(has_attachments),
                    now,
                    now,
                ),
            )
            row = conn.execute(
                """
                SELECT id FROM emails
                WHERE account_name = ? AND mailbox = ? AND uidvalidity = ? AND uid = ?
                """,
                (account_name, mailbox, uidvalidity, uid),
            ).fetchone()
            return int(row["id"])

    def update_attachment_summary(self, email_id: int, attachment_summary: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE emails SET attachment_summary = ?, updated_at = ? WHERE id = ?",
                (attachment_summary, utcnow_iso(), email_id),
            )

    def replace_attachments(self, email_id: int, attachments: list[AttachmentRecord]) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM attachments WHERE email_id = ?", (email_id,))
            now = utcnow_iso()
            for item in attachments:
                conn.execute(
                    """
                    INSERT INTO attachments (
                        email_id, filename, mime_type, size_bytes, sha256, saved_path, text_path,
                        text_preview, summary, extract_status, too_large, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        email_id,
                        item.filename,
                        item.mime_type,
                        item.size_bytes,
                        item.sha256,
                        item.saved_path,
                        item.text_path,
                        item.text_preview,
                        item.summary,
                        item.extract_status,
                        int(item.too_large),
                        now,
                    ),
                )

    def upsert_classification(self, email_id: int, result: ClassificationResult) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO classifications (
                    email_id, category, tags_json, importance, notify_now, action_required, action_type,
                    summary, compact_notification, reason, confidence, source, llm_output_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(email_id) DO UPDATE SET
                    category=excluded.category,
                    tags_json=excluded.tags_json,
                    importance=excluded.importance,
                    notify_now=excluded.notify_now,
                    action_required=excluded.action_required,
                    action_type=excluded.action_type,
                    summary=excluded.summary,
                    compact_notification=excluded.compact_notification,
                    reason=excluded.reason,
                    confidence=excluded.confidence,
                    source=excluded.source,
                    llm_output_json=excluded.llm_output_json,
                    created_at=excluded.created_at
                """,
                (
                    email_id,
                    result.category,
                    json.dumps(result.tags, ensure_ascii=False),
                    result.importance,
                    int(result.notify_now),
                    int(result.action_required),
                    result.action_type,
                    result.summary,
                    result.compact_notification,
                    result.reason,
                    result.confidence,
                    result.source,
                    json.dumps(result.llm_output, ensure_ascii=False),
                    utcnow_iso(),
                ),
            )

            try:
                email_row = conn.execute(
                    "SELECT subject_clean, body_text_clean, attachment_summary FROM emails WHERE id = ?",
                    (email_id,),
                ).fetchone()
                conn.execute("DELETE FROM email_search WHERE email_id = ?", (str(email_id),))
                conn.execute(
                    """
                    INSERT INTO email_search (email_id, subject, body, attachments, summary)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        str(email_id),
                        email_row["subject_clean"],
                        email_row["body_text_clean"],
                        email_row["attachment_summary"],
                        result.summary,
                    ),
                )
            except sqlite3.OperationalError:
                pass

    def insert_notification(
        self,
        email_id: int,
        *,
        channel: str,
        payload_text: str,
        status: str,
        error_message: str | None = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO notifications (email_id, channel, payload_text, status, error_message, sent_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (email_id, channel, payload_text, status, error_message, utcnow_iso()),
            )

    def insert_digest(self, window_start: str, window_end: str, summary_text: str, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO digests (window_start, window_end, summary_text, status, sent_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (window_start, window_end, summary_text, status, utcnow_iso()),
            )

    def get_sync_state(self, state_key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT state_value FROM sync_state WHERE state_key = ?",
                (state_key,),
            ).fetchone()
            if not row:
                return None
            return str(row["state_value"])

    def set_sync_state(self, state_key: str, state_value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_state (state_key, state_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(state_key) DO UPDATE SET
                    state_value=excluded.state_value,
                    updated_at=excluded.updated_at
                """,
                (state_key, state_value, utcnow_iso()),
            )

    def recent_classified_emails(self, hours: int = 24, mailbox: str = "INBOX") -> list[sqlite3.Row]:
        window_start = datetime.now(timezone.utc) - timedelta(hours=hours)
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    e.*,
                    c.category,
                    c.tags_json,
                    c.importance,
                    c.notify_now,
                    c.summary,
                    c.compact_notification,
                    c.reason,
                    c.source,
                    c.action_required,
                    c.action_type,
                    c.llm_output_json
                FROM emails e
                JOIN classifications c ON c.email_id = e.id
                WHERE e.mailbox = ?
                  AND COALESCE(e.received_at, '') >= ?
                ORDER BY e.received_at DESC
                """,
                (mailbox, window_start.isoformat()),
            ).fetchall()
            return list(rows)

    def search(self, query: str, limit: int = 10) -> list[sqlite3.Row]:
        with self.connect() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT s.email_id, e.subject_clean, e.from_address, e.received_at
                    FROM email_search s
                    JOIN emails e ON e.id = CAST(s.email_id AS INTEGER)
                    WHERE email_search MATCH ?
                    LIMIT ?
                    """,
                    (query, limit),
                ).fetchall()
                return list(rows)
            except sqlite3.OperationalError:
                rows = conn.execute(
                    """
                    SELECT id AS email_id, subject_clean, from_address, received_at
                    FROM emails
                    WHERE subject_clean LIKE ? OR body_text_clean LIKE ? OR attachment_summary LIKE ?
                    ORDER BY received_at DESC
                    LIMIT ?
                    """,
                    (f"%{query}%", f"%{query}%", f"%{query}%", limit),
                ).fetchall()
                return list(rows)
