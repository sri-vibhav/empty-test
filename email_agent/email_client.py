"""
Gmail API client for reading emails and saving drafts.
Handles OAuth authentication, email fetching, and draft creation.
"""

import base64
import json
import logging
import os
import re
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from config import GMAIL_CREDENTIALS_FILE, GMAIL_SCOPES, GMAIL_TOKEN_FILE

logger = logging.getLogger(__name__)


class GmailClient:
    def __init__(self):
        self.service = self._authenticate()

    def _authenticate(self):
        """Authenticate with Gmail API using OAuth 2.0."""
        creds = None

        if os.path.exists(GMAIL_TOKEN_FILE):
            creds = Credentials.from_authorized_user_file(GMAIL_TOKEN_FILE, GMAIL_SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not os.path.exists(GMAIL_CREDENTIALS_FILE):
                    raise FileNotFoundError(
                        f"Gmail credentials file not found: {GMAIL_CREDENTIALS_FILE}\n"
                        "Run setup_gmail.py first to authenticate."
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    GMAIL_CREDENTIALS_FILE, GMAIL_SCOPES
                )
                creds = flow.run_local_server(port=0)

            with open(GMAIL_TOKEN_FILE, "w") as token:
                token.write(creds.to_json())

        return build("gmail", "v1", credentials=creds)

    def get_unread_emails(self, max_results: int = 50) -> list[dict]:
        """Fetch unread emails from inbox (excluding sent/drafts/spam)."""
        try:
            results = self.service.users().messages().list(
                userId="me",
                labelIds=["INBOX", "UNREAD"],
                maxResults=max_results,
            ).execute()

            messages = results.get("messages", [])
            if not messages:
                logger.info("No unread emails found.")
                return []

            emails = []
            for msg in messages:
                email_data = self._get_email_details(msg["id"])
                if email_data:
                    emails.append(email_data)

            logger.info(f"Fetched {len(emails)} unread emails.")
            return emails

        except HttpError as e:
            logger.error(f"Gmail API error fetching emails: {e}")
            return []

    def _get_email_details(self, message_id: str) -> Optional[dict]:
        """Get full details for a single email."""
        try:
            msg = self.service.users().messages().get(
                userId="me",
                id=message_id,
                format="full",
            ).execute()

            headers = {h["name"]: h["value"] for h in msg["payload"].get("headers", [])}
            body = self._extract_body(msg["payload"])

            return {
                "id": message_id,
                "thread_id": msg.get("threadId", ""),
                "subject": headers.get("Subject", "(No Subject)"),
                "from": headers.get("From", ""),
                "to": headers.get("To", ""),
                "cc": headers.get("Cc", ""),
                "date": headers.get("Date", ""),
                "body": body[:8000],  # Limit to avoid excessive tokens
                "snippet": msg.get("snippet", ""),
            }

        except HttpError as e:
            logger.error(f"Error fetching email {message_id}: {e}")
            return None

    def _extract_body(self, payload: dict) -> str:
        """Recursively extract plain text body from email payload."""
        body = ""

        if payload.get("mimeType") == "text/plain":
            data = payload.get("body", {}).get("data", "")
            if data:
                body = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
        elif payload.get("mimeType") == "text/html":
            data = payload.get("body", {}).get("data", "")
            if data:
                html = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
                body = self._strip_html(html)
        elif payload.get("mimeType", "").startswith("multipart/"):
            for part in payload.get("parts", []):
                extracted = self._extract_body(part)
                if extracted:
                    body = extracted
                    break

        return body.strip()

    def _strip_html(self, html: str) -> str:
        """Strip HTML tags and clean up whitespace."""
        text = re.sub(r"<[^>]+>", " ", html)
        text = re.sub(r"&nbsp;", " ", text)
        text = re.sub(r"&amp;", "&", text)
        text = re.sub(r"&lt;", "<", text)
        text = re.sub(r"&gt;", ">", text)
        text = re.sub(r"\s+", " ", text)
        return text.strip()

    def create_draft_reply(self, original_email: dict, draft_body: str) -> Optional[str]:
        """
        Save a draft reply to an email thread.
        Returns the draft ID if successful.
        """
        try:
            message = MIMEMultipart("alternative")
            message["to"] = original_email["from"]
            message["subject"] = (
                original_email["subject"]
                if original_email["subject"].lower().startswith("re:")
                else f"Re: {original_email['subject']}"
            )
            if original_email.get("cc"):
                message["cc"] = original_email["cc"]

            # Add the drafted body as plain text
            message.attach(MIMEText(draft_body, "plain"))

            raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
            draft = self.service.users().drafts().create(
                userId="me",
                body={
                    "message": {
                        "raw": raw,
                        "threadId": original_email["thread_id"],
                    }
                },
            ).execute()

            logger.info(
                f"Draft saved for email: {original_email['subject'][:60]} | Draft ID: {draft['id']}"
            )
            return draft["id"]

        except HttpError as e:
            logger.error(f"Error creating draft for '{original_email['subject']}': {e}")
            return None

    def create_digest_draft(self, digest_content: str, subject: str) -> Optional[str]:
        """Create a draft email containing the informative emails digest."""
        try:
            my_email = self._get_my_email()
            message = MIMEText(digest_content, "plain")
            message["to"] = my_email
            message["from"] = my_email
            message["subject"] = subject

            raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
            draft = self.service.users().drafts().create(
                userId="me",
                body={"message": {"raw": raw}},
            ).execute()

            logger.info(f"Digest draft created | Draft ID: {draft['id']}")
            return draft["id"]

        except HttpError as e:
            logger.error(f"Error creating digest draft: {e}")
            return None

    def _get_my_email(self) -> str:
        """Get the authenticated user's email address."""
        try:
            profile = self.service.users().getProfile(userId="me").execute()
            return profile.get("emailAddress", "me")
        except HttpError:
            return "me"

    def mark_as_read(self, message_id: str):
        """Remove UNREAD label from a message."""
        try:
            self.service.users().messages().modify(
                userId="me",
                id=message_id,
                body={"removeLabelIds": ["UNREAD"]},
            ).execute()
        except HttpError as e:
            logger.warning(f"Could not mark email {message_id} as read: {e}")
