from __future__ import annotations

from app.storage.db import Database


class QueryService:
    """
    预留给未来企业微信 Agent beta 的查询接口。
    当前阶段只提供本地搜索，不接入企业微信接收能力。
    """

    def __init__(self, db: Database):
        self.db = db

    def search(self, query: str, limit: int = 10) -> list[dict]:
        rows = self.db.search(query, limit=limit)
        return [
            {
                "email_id": int(row["email_id"]),
                "subject": row["subject_clean"],
                "from_address": row["from_address"],
                "received_at": row["received_at"],
            }
            for row in rows
        ]

