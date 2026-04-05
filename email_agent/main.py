"""
Email Auto-Draft Agent — Main Entry Point

Scans your Gmail inbox every 6 hours (configurable) and:
  1. Classifies each unread email
  2. Saves a professional draft reply for emails needing a response
  3. Summarizes informative emails and saves a digest draft
  4. Ignores irrelevant/spam emails

Run once:     python main.py --once
Run daemon:   python main.py
"""

import argparse
import logging
import sys
from datetime import datetime

import schedule
import time

from ai_processor import AIProcessor
from config import (
    DIGEST_SUBJECT_PREFIX,
    MAX_EMAILS_PER_SCAN,
    SCAN_INTERVAL_HOURS,
)
from email_client import GmailClient
from state_manager import StateManager

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("email_agent.log"),
    ],
)
logger = logging.getLogger("email_agent")


def run_scan():
    """
    Core scan cycle:
    1. Fetch unread emails
    2. Skip already-processed ones
    3. Classify each email
    4. Draft replies for action-required emails
    5. Summarize informative emails
    6. Create a digest draft
    """
    logger.info("=" * 60)
    logger.info("Starting email scan cycle...")
    logger.info("=" * 60)

    state = StateManager()
    state.prune_old_entries()

    try:
        gmail = GmailClient()
    except FileNotFoundError as e:
        logger.error(str(e))
        return
    except Exception as e:
        logger.error(f"Failed to connect to Gmail: {e}")
        return

    ai = AIProcessor()

    # --- Step 1: Fetch unread emails ---
    emails = gmail.get_unread_emails(max_results=MAX_EMAILS_PER_SCAN)
    if not emails:
        logger.info("No unread emails found. Scan complete.")
        return

    new_emails = [e for e in emails if not state.is_processed(e["id"])]
    logger.info(
        f"Found {len(emails)} unread emails, {len(new_emails)} new (unprocessed)."
    )

    if not new_emails:
        logger.info("All emails already processed. Scan complete.")
        return

    # --- Step 2: Classify and process each email ---
    needs_response_count = 0
    informative_summaries: list[dict] = []

    for email in new_emails:
        subject_preview = email["subject"][:70]
        logger.info(f"Processing: '{subject_preview}' | From: {email['from'][:50]}")

        category, reason = ai.classify_email(email)
        logger.info(f"  → Category: {category.upper()} | {reason}")

        if category == "needs_response":
            # Generate a professional draft reply
            logger.info("  → Generating draft reply...")
            draft_body = ai.draft_reply(email)
            draft_id = gmail.create_draft_reply(email, draft_body)

            if draft_id:
                needs_response_count += 1
                logger.info(f"  ✓ Draft saved (ID: {draft_id})")
            else:
                logger.warning("  ✗ Failed to save draft.")

        elif category == "informative":
            # Summarize for the digest
            logger.info("  → Summarizing for digest...")
            summary = ai.summarize_email(email)
            informative_summaries.append(
                {
                    "subject": email["subject"],
                    "from": email["from"],
                    "date": email["date"],
                    "summary": summary,
                }
            )
            logger.info(f"  ✓ Summarized: {summary[:100]}...")

        else:  # irrelevant
            logger.info("  → Skipping (irrelevant/spam).")

        # Mark as processed regardless of category
        state.mark_processed(email["id"], category)

    # --- Step 3: Compile and save the digest draft ---
    if informative_summaries:
        date_str = datetime.now().strftime("%A, %B %d %Y — %I:%M %p")
        digest_subject = (
            f"{DIGEST_SUBJECT_PREFIX} {datetime.now().strftime('%Y-%m-%d %H:%M')}"
        )

        logger.info(
            f"Compiling digest from {len(informative_summaries)} informative emails..."
        )
        digest_text = ai.compile_digest(informative_summaries, date_str)
        digest_draft_id = gmail.create_digest_draft(digest_text, digest_subject)

        if digest_draft_id:
            logger.info(f"✓ Digest draft saved (ID: {digest_draft_id})")
        else:
            logger.warning("✗ Failed to save digest draft.")

    # --- Summary ---
    logger.info("=" * 60)
    logger.info("Scan cycle complete.")
    logger.info(
        f"  • Emails processed    : {len(new_emails)}"
    )
    logger.info(
        f"  • Drafts created      : {needs_response_count}"
    )
    logger.info(
        f"  • Informative emails  : {len(informative_summaries)}"
    )
    logger.info(
        f"  • Irrelevant/skipped  : "
        f"{len(new_emails) - needs_response_count - len(informative_summaries)}"
    )
    if informative_summaries:
        logger.info("  • Digest draft        : ✓ saved to your Drafts folder")
    logger.info("=" * 60)
    logger.info(
        f"Next scan in {SCAN_INTERVAL_HOURS} hour(s). "
        "Check your Gmail Drafts folder for replies and digest."
    )


def main():
    parser = argparse.ArgumentParser(description="Email Auto-Draft Agent")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single scan and exit (instead of running as a daemon).",
    )
    args = parser.parse_args()

    if args.once:
        logger.info("Running in single-scan mode.")
        run_scan()
        return

    # Daemon mode: run immediately, then every N hours
    logger.info(
        f"Email Auto-Draft Agent starting. "
        f"Scanning every {SCAN_INTERVAL_HOURS} hour(s)."
    )
    logger.info("Press Ctrl+C to stop.\n")

    # Run immediately on startup
    run_scan()

    # Schedule recurring scans
    schedule.every(SCAN_INTERVAL_HOURS).hours.do(run_scan)

    while True:
        try:
            schedule.run_pending()
            time.sleep(60)  # Check every minute for due jobs
        except KeyboardInterrupt:
            logger.info("Agent stopped by user.")
            break
        except Exception as e:
            logger.error(f"Unexpected error in scheduler loop: {e}", exc_info=True)
            time.sleep(300)  # Wait 5 min before retrying on unexpected errors


if __name__ == "__main__":
    main()
