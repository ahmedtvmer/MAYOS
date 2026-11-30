"""One-off owner announcements (server move: ADR 072, #373; policy notice: #880).

Each Account gets each template once: a delivery is recorded after it is sent,
so a rerun after a failure skips Accounts that already have it.

Usage:
    python scripts/announce_move.py --template privacy-policy-1.17 --dry-run
    python scripts/announce_move.py --template update-required --move-date 2026-11-03 --dry-run
    python scripts/announce_move.py --template move-day --window "2026-11-03 08:00–10:00 Cairo time" --send
"""

import argparse
import os
from datetime import UTC, datetime
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

from database.database_manager import (  # noqa: E402
    DEFAULT_BACKUPS_DIR,
    DEFAULT_CATALOG_PATH,
    DEFAULT_LEDGERS_DIR,
    DatabaseManager,
)
from service import audit_log, email_sender  # noqa: E402
from utils.logger import MayosLogger  # noqa: E402

logger = MayosLogger().get_logger(__name__)
DEFAULT_PLAY_URL = "https://play.google.com/store/apps/details?id=com.mayos.mayos_mobile"
DEFAULT_PRIVACY_URL = "https://api.mayos.online/privacy"

TEMPLATES = {
    "privacy-policy-1.17": {
        "en": {
            "subject": "We updated the MAYOS Privacy Policy",
            "body": (
                "Hello,\n\n"
                "We updated the MAYOS Privacy Policy (version 1.17). The main changes:\n\n"
                "MAYOS can now read all of your data: your account details, your "
                "training ledger (workouts, programs, Nutrition plans, food logs, injuries and "
                "health-screening answers) and your assistant chat. This is used to improve the "
                "assistant, to check that its advice is safe, to fix errors and to support you. "
                "Only authorized MAYOS staff have this access, your data is never sold or used for "
                "advertising, and each time your data is opened it is recorded in an audit log. "
                "By continuing to use MAYOS, you accept the updated policy. "
                "Coaches still never see your assistant chat.\n\n"
                "The assistant now also gets a short summary built from your training ledger with "
                "every message: your name, profile, injuries, current program, recent sessions and "
                "today's Nutrition, plus facts about you that you confirmed in chat. It also learns how "
                "you talk (your language and tone, never your words) so it can talk to you the same "
                "way. It asks before saving a fact, and you can see or change all of this in Settings.\n\n"
                "Read the full policy here:\n{privacy_url}\n\n"
                "If you don't agree, you can delete your account in Settings, or here:\n"
                "{privacy_url_base}/account/delete-request\n\n"
                "Thank you,\nThe MAYOS team"
            ),
        },
        "ar": {
            "subject": "حدّثنا سياسة الخصوصية في MAYOS",
            "body": (
                "أهلاً،\n\n"
                "حدّثنا سياسة الخصوصية في MAYOS (الإصدار 1.17). أهم التغييرات:\n\n"
                "MAYOS يقدر دلوقتي يقرا كل بياناتك: بيانات حسابك، وسجل تدريبك (التمارين والبرامج "
                "وخطط التغذية وسجل الأكل والإصابات وإجابات أسئلة الصحة)، ومحادثتك مع المساعد. "
                "ده بيستخدم عشان نحسّن المساعد، ونتأكد إن نصايحه آمنة، ونصلّح الأخطاء، ونساعدك. "
                "الصلاحية دي لفريق MAYOS المصرّح له بس، وبياناتك عمرها ما هتتباع أو تستخدم في إعلانات، "
                "وكل مرة حد يفتح بياناتك بتتسجل في سجل المراجعة. "
                "لو كمّلت استخدام MAYOS، تبقى موافق على السياسة الجديدة. "
                "الكوتش لسه عمره ما بيشوف محادثتك مع المساعد.\n\n"
                "كمان المساعد بقى بياخد مع كل رسالة ملخص قصير من سجل تدريبك: اسمك، وبياناتك، وإصاباتك، "
                "وبرنامجك الحالي، وآخر تمارينك، وتغذية النهارده، والمعلومات اللي أكدتها عنك في المحادثة. "
                "وبيتعلم طريقة كلامك (اللغة والأسلوب بس، مش كلامك نفسه) عشان يكلمك بنفس الطريقة. "
                "المساعد بيسألك قبل ما يحفظ أي معلومة، وتقدر تشوف ده كله وتغيّره من الإعدادات.\n\n"
                "اقرا السياسة كاملة من هنا:\n{privacy_url}\n\n"
                "لو مش موافق، تقدر تمسح حسابك من الإعدادات، أو من هنا:\n"
                "{privacy_url_base}/account/delete-request\n\n"
                "شكرًا،\nفريق MAYOS"
            ),
        },
    },
    "update-required": {
        "en": {
            "subject": "Please update MAYOS before the move",
            "body": (
                "Hello,\n\n"
                "MAYOS is moving to a faster server on {move_date}. Please update the app before then "
                "to keep using MAYOS. You can download the latest version here:\n{play_url}\n\n"
                "Thank you,\nThe MAYOS team"
            ),
        },
        "ar": {
            "subject": "حدّث MAYOS قبل النقل",
            "body": (
                "أهلاً،\n\n"
                "MAYOS هيتنقل على سيرفر أسرع يوم {move_date}. من فضلك حدّث التطبيق قبل اليوم ده "
                "عشان تفضل تستخدم MAYOS من غير مشاكل. تقدر تنزّل آخر إصدار من هنا:\n{play_url}\n\n"
                "شكرًا،\nفريق MAYOS"
            ),
        },
    },
    "maintenance-notice": {
        "en": {
            "subject": "MAYOS maintenance on Monday 16 November",
            "body": (
                "Hello,\n\n"
                "MAYOS is moving to a new server on Monday 16 November, between 08:00 and 10:00 Cairo time.\n\n"
                "MAYOS will be unavailable for part of that window. Your account and your training data move "
                "with it, and you don't need to do anything. After the move, just open MAYOS as usual.\n\n"
                "Thank you,\nThe MAYOS team"
            ),
        },
        "ar": {
            "subject": "صيانة MAYOS يوم الاثنين 16 نوفمبر",
            "body": (
                "أهلاً،\n\n"
                "MAYOS هيتنقل على سيرفر جديد يوم الاثنين 16 نوفمبر، بين الساعة 8 و10 الصبح بتوقيت القاهرة.\n\n"
                "MAYOS هيبقى متوقف جزء من الوقت ده. حسابك وبيانات تدريبك هيتنقلوا معاه، ومش محتاج تعمل أي حاجة. "
                "بعد النقل افتح MAYOS عادي.\n\n"
                "شكرًا،\nفريق MAYOS"
            ),
        },
    },
    "move-day": {
        "en": {
            "subject": "MAYOS move-day service notice",
            "body": (
                "Hello,\n\n"
                "MAYOS is moving to a faster server{date_phrase}. The service will be unavailable "
                "during this window: {window}. Workouts you log in the Android app during this time stay saved "
                "on your phone and sync automatically once MAYOS is back.\n\n"
                "Thank you,\nThe MAYOS team"
            ),
        },
        "ar": {
            "subject": "MAYOS هيقف مؤقتًا يوم النقل",
            "body": (
                "أهلاً،\n\n"
                "MAYOS بيتنقل على سيرفر أسرع{date_phrase}. الخدمة هتكون واقفة في الفترة دي: {window}. "
                "الحصص التدريبية اللي هتسجّلها على تطبيق Android في الوقت ده هتفضل محفوظة على موبايلك، "
                "وهتتزامن لوحدها أول ما MAYOS يرجع.\n\n"
                "شكرًا،\nفريق MAYOS"
            ),
        },
    },
}


@dataclass(frozen=True)
class AnnouncementRequest:
    template: str
    mode: str
    move_date: str | None
    window: str | None
    play_url: str
    privacy_url: str = DEFAULT_PRIVACY_URL


@dataclass(frozen=True)
class AnnouncementRecipient:
    account_id: str
    email: str
    language: str


def _eligible_recipients(db: DatabaseManager) -> list[AnnouncementRecipient]:
    recipients = []
    for account in db.list_accounts():
        if not (account["is_player"] or account["is_coach"]):
            continue
        account_id = account["account_id"]
        if not db.is_recovery_email_verified(account_id):
            continue
        email = db.get_account_email(account_id)
        if email:
            language = account["display_language"] if account["display_language"] in ("en", "ar") else "en"
            recipients.append(AnnouncementRecipient(account_id, email, language))
    return recipients


def _render_email(request: AnnouncementRequest, language: str) -> tuple[str, str]:
    template = TEMPLATES[request.template][language]
    date_phrase = ""
    if request.move_date is not None:
        date_phrase = f" on {request.move_date}" if language == "en" else f" يوم {request.move_date}"
    values = {
        "move_date": request.move_date or "",
        "date_phrase": date_phrase,
        "window": request.window or "",
        "play_url": request.play_url,
        "privacy_url": request.privacy_url,
        "privacy_url_base": request.privacy_url.removesuffix("/privacy"),
    }
    return template["subject"], template["body"].format(**values)


def _print_summary(recipients: list[AnnouncementRecipient]) -> None:
    language_counts = {language: sum(recipient.language == language for recipient in recipients) for language in ("en", "ar")}
    print(f"Recipients: {len(recipients)}")
    print(f"English: {language_counts['en']}")
    print(f"Arabic: {language_counts['ar']}")


def _print_previews(request: AnnouncementRequest) -> None:
    for language, label in (("en", "English"), ("ar", "Arabic")):
        subject, body = _render_email(request, language)
        print(f"\n--- {label} preview ---")
        print(f"Subject: {subject}\n\n{body}")


def _deliver_recipients(
    db: DatabaseManager,
    request: AnnouncementRequest,
    recipients: list[AnnouncementRecipient],
    rendered: dict[str, tuple[str, str]],
) -> tuple[int, int]:
    sent = 0
    failed = 0
    for recipient in recipients:
        subject, body = rendered[recipient.language]
        delivered = email_sender.send_announcement_email(recipient.email, subject, body, account_id=recipient.account_id)
        if delivered:
            db.record_announcement_sent(recipient.account_id, request.template, datetime.now(UTC).isoformat())
            sent += 1
            logger.info("Announcement email sent account_id=%s template=%s", recipient.account_id, request.template)
        else:
            failed += 1
            logger.error("Announcement email failed account_id=%s template=%s", recipient.account_id, request.template)
    return sent, failed


def _send_announcements(db: DatabaseManager, request: AnnouncementRequest, recipients: list[AnnouncementRecipient]) -> int:
    rendered = {language: _render_email(request, language) for language in ("en", "ar")}
    sent, failed = _deliver_recipients(db, request, recipients, rendered)
    reason = f"template={request.template}; recipients={len(recipients)}; sent={sent}; failed={failed}"
    try:
        audit_log.write_audit_entry(db, audit_log.AuditEvent(actor="cli", action="announcement_email_run", reason=reason))
    except sqlite3.Error as exc:
        logger.error("Announcement audit entry failed error_class=%s", type(exc).__name__)
        print("error: announcement emails were processed, but the admin audit entry could not be written.", file=sys.stderr)
        return 1

    print(f"Sent: {sent}; failed: {failed}")
    return 1 if failed else 0


def _request_from_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> AnnouncementRequest:
    if args.template == "update-required" and not (args.move_date and args.move_date.strip()):
        parser.error("--move-date is required for update-required.")
    if args.template == "move-day" and not (args.window and args.window.strip()):
        parser.error("--window is required for move-day.")
    if args.template == "update-required" and not args.play_url.strip():
        parser.error("--play-url must not be empty.")
    return AnnouncementRequest(
        template=args.template,
        mode="dry-run" if args.dry_run else "send",
        move_date=args.move_date,
        window=args.window,
        play_url=args.play_url,
        privacy_url=args.privacy_url,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Send or preview MAYOS move announcements.")
    parser.add_argument("--template", choices=tuple(TEMPLATES), required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="Print recipient counts and rendered previews without sending.")
    mode.add_argument("--send", action="store_true", help="Send one private email per eligible Account.")
    parser.add_argument("--move-date", help="Move date shown in the update-required and optional move-day email.")
    parser.add_argument("--window", help="Move-day downtime window, including its timezone.")
    parser.add_argument("--play-url", default=DEFAULT_PLAY_URL, help="Google Play URL for the update-required email.")
    parser.add_argument("--privacy-url", default=DEFAULT_PRIVACY_URL, help="Public Privacy Policy URL for the policy notice.")
    parser.add_argument("--catalog", default=os.getenv("CATALOG_PATH", str(DEFAULT_CATALOG_PATH)))
    parser.add_argument("--users-dir", dest="ledgers_dir", default=os.getenv("USERS_DIR", str(DEFAULT_LEDGERS_DIR)))
    parser.add_argument("--backups-dir", default=os.getenv("BACKUPS_DIR", str(DEFAULT_BACKUPS_DIR)))
    return parser


def _run_request(db: DatabaseManager, request: AnnouncementRequest) -> int:
    recipients = [
        recipient for recipient in _eligible_recipients(db)
        if not db.announcement_sent(recipient.account_id, request.template)
    ]
    _print_summary(recipients)
    if request.mode == "dry-run":
        _print_previews(request)
        return 0
    return _send_announcements(db, request, recipients)


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    request = _request_from_args(parser, args)
    db = DatabaseManager(catalog_path=args.catalog, ledgers_dir=args.ledgers_dir, backups_dir=args.backups_dir)
    try:
        return _run_request(db, request)
    finally:
        db.catalog_conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
