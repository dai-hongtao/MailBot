from __future__ import annotations

import argparse
import json
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from app.agent_beta.interfaces import QueryService
from app.llm.runtime import load_model
from app.logging_utils import configure_logging, get_logger
from app.mail_ingest.client_factory import build_mail_client
from app.mail_ingest.gmail_client import GmailApiClient
from app.mail_ingest.pipeline import ProcessingPipeline
from app.mail_ingest.preflight import check_accounts
from app.mail_listener.service import IdleListener

logger = get_logger("mailbot.cli")


def reset_database(pipeline: ProcessingPipeline) -> None:
    if pipeline.settings.db_path.exists():
        pipeline.settings.db_path.unlink()
    pipeline.db = pipeline.db.__class__(pipeline.settings.db_path)


def command_fetch(args: argparse.Namespace) -> None:
    pipeline = ProcessingPipeline()
    all_results = []
    logger.info("Fetch command start limit=%s unseen_only=%s no_send=%s", args.limit, args.unseen_only, args.no_send)
    preflight = check_accounts(pipeline.settings.accounts)

    for account in pipeline.settings.accounts:
        if not account.enabled:
            continue
        client = build_mail_client(account)
        for mailbox in account.mailboxes:
            ok, detail = preflight.get((account.name, mailbox), (False, "preflight missing"))
            if not ok:
                logger.warning("Fetch mailbox skipped account=%s mailbox=%s reason=%s", account.name, mailbox, detail)
                all_results.append(
                    {
                        "account": account.name,
                        "mailbox": mailbox,
                        "error": detail,
                    }
                )
                continue
            try:
                logger.info("Fetch mailbox start account=%s provider=%s mailbox=%s", account.name, account.provider, mailbox)
                for item in client.fetch_recent(mailbox, limit=args.limit, unseen_only=args.unseen_only):
                    result = pipeline.process_raw_email(
                        raw_bytes=item["raw_bytes"],
                        account_name=account.name,
                        mailbox=mailbox,
                        uidvalidity=item["uidvalidity"],
                        uid=item["uid"],
                        notify_enabled=not args.no_send,
                    )
                    all_results.append(
                        {
                            "account": account.name,
                            "mailbox": mailbox,
                            "email_id": result["email_id"],
                            "subject": result["subject"],
                            "category": result["classification"].category,
                            "tags": result["classification"].tags,
                            "importance": result["classification"].importance,
                            "notify_now": result["classification"].notify_now,
                            "source": result["classification"].source,
                            "notification_status": result["notification_status"],
                        }
                    )
                logger.info("Fetch mailbox done account=%s mailbox=%s", account.name, mailbox)
            except Exception as exc:
                logger.warning("Fetch mailbox failed account=%s mailbox=%s error=%s", account.name, mailbox, exc)
                all_results.append(
                    {
                        "account": account.name,
                        "mailbox": mailbox,
                        "error": str(exc),
                    }
                )

    print(json.dumps(all_results, ensure_ascii=False, indent=2))


def command_digest(args: argparse.Namespace) -> None:
    pipeline = ProcessingPipeline()
    logger.info("Digest command start hours=%s no_send=%s", args.hours, args.no_send)
    window_start, window_end, summary, status = pipeline.build_and_send_digest(
        hours=args.hours,
        notify_enabled=not args.no_send,
    )
    print(
        json.dumps(
            {
                "window_start": window_start,
                "window_end": window_end,
                "status": status,
                "summary": summary,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def command_search(args: argparse.Namespace) -> None:
    pipeline = ProcessingPipeline()
    logger.info("Search command query=%s limit=%s", args.query, args.limit)
    service = QueryService(pipeline.db)
    print(json.dumps(service.search(args.query, limit=args.limit), ensure_ascii=False, indent=2))


def command_listen(_: argparse.Namespace) -> None:
    pipeline = ProcessingPipeline()
    logger.info("Listen command start")
    listener = IdleListener(pipeline)
    listener.listen_forever(preflight=check_accounts(pipeline.settings.accounts))


def command_run(args: argparse.Namespace) -> None:
    pipeline = ProcessingPipeline()
    logger.info("Run command start no_send=%s", args.no_send)
    preflight = check_accounts(pipeline.settings.accounts)

    digest_thread = threading.Thread(
        target=_run_digest_loop,
        args=(pipeline, not args.no_send),
        daemon=True,
    )
    digest_thread.start()

    listener = IdleListener(pipeline)
    listener.listen_forever(preflight=preflight, notify_enabled=not args.no_send)


def command_gmail_auth(args: argparse.Namespace) -> None:
    pipeline = ProcessingPipeline()
    account = next(
        (item for item in pipeline.settings.accounts if item.name == args.account and item.enabled),
        None,
    )
    if account is None:
        raise RuntimeError(f"找不到启用中的账号: {args.account}")
    if account.provider != "gmail_api":
        raise RuntimeError(f"账号 {args.account} 不是 gmail_api provider")

    logger.info("Gmail auth start account=%s", account.name)
    GmailApiClient(account).authorize_interactively()
    print(
        json.dumps(
            {
                "account": account.name,
                "provider": account.provider,
                "status": "authorized",
                "token_path": account.oauth_token_path,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def command_lm_load(args: argparse.Namespace) -> None:
    pipeline = ProcessingPipeline()
    target_model = args.model or pipeline.settings.lm_studio_model
    body = load_model(pipeline.settings, model=target_model)
    print(
        json.dumps(
            {
                "model": target_model,
                "context_length": pipeline.settings.lm_studio_load_context_length,
                "response": body,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def _run_digest_loop(pipeline: ProcessingPipeline, notify_enabled: bool) -> None:
    timezone_name = pipeline.settings.timezone or "Asia/Shanghai"
    zone = ZoneInfo(timezone_name)
    last_run_key = ""
    logger.info(
        "Digest loop start timezone=%s schedule=%02d:%02d notify_enabled=%s",
        timezone_name,
        pipeline.settings.digest_hour,
        pipeline.settings.digest_minute,
        notify_enabled,
    )
    while True:
        now = datetime.now(zone)
        run_key = now.strftime("%Y-%m-%d")
        if (
            now.hour == pipeline.settings.digest_hour
            and now.minute == pipeline.settings.digest_minute
            and run_key != last_run_key
        ):
            try:
                logger.info("Digest loop trigger date=%s", run_key)
                pipeline.build_and_send_digest(notify_enabled=notify_enabled)
                last_run_key = run_key
            except Exception as exc:
                logger.warning("Digest loop failed date=%s error=%s", run_key, exc)
        time.sleep(20)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="MailBot CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    fetch_parser = subparsers.add_parser("fetch", help="手动抓取所有启用邮箱邮件")
    fetch_parser.add_argument("--limit", type=int, default=0, help="0 表示不限制数量")
    fetch_parser.add_argument("--unseen-only", action="store_true")
    fetch_parser.add_argument("--no-send", action="store_true")
    fetch_parser.set_defaults(func=command_fetch)

    digest_parser = subparsers.add_parser("digest", help="生成最近 24 小时摘要")
    digest_parser.add_argument("--hours", type=int, default=24)
    digest_parser.add_argument("--no-send", action="store_true")
    digest_parser.set_defaults(func=command_digest)

    search_parser = subparsers.add_parser("search", help="搜索已入库邮件")
    search_parser.add_argument("query")
    search_parser.add_argument("--limit", type=int, default=10)
    search_parser.set_defaults(func=command_search)

    listen_parser = subparsers.add_parser("listen", help="使用 IMAP IDLE 长连接监听")
    listen_parser.set_defaults(func=command_listen)

    run_parser = subparsers.add_parser("run", help="持续监听并按配置时间自动发送日报")
    run_parser.add_argument("--no-send", action="store_true")
    run_parser.set_defaults(func=command_run)

    gmail_auth_parser = subparsers.add_parser("gmail-auth", help="为 Gmail API 账号完成 OAuth 登录")
    gmail_auth_parser.add_argument("--account", required=True, help="config.py 里的账号 name")
    gmail_auth_parser.set_defaults(func=command_gmail_auth)

    lm_load_parser = subparsers.add_parser("lm-load", help="按配置加载 LM Studio 模型并设置上下文长度")
    lm_load_parser.add_argument("--model", help="可选，覆盖 config.py 里的 LM_STUDIO_MODEL")
    lm_load_parser.set_defaults(func=command_lm_load)

    return parser


def main() -> None:
    configure_logging()
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
