"""
AI processor using Claude to:
1. Classify emails (needs_response / informative / irrelevant)
2. Draft professional replies for action-required emails
3. Summarize informative emails into a digest
"""

import json
import logging
from typing import Literal

import anthropic

from config import (
    ANTHROPIC_API_KEY,
    CLAUDE_MODEL,
    YOUR_NAME,
    YOUR_ORGANIZATION,
    YOUR_ROLE,
)

logger = logging.getLogger(__name__)

EmailCategory = Literal["needs_response", "informative", "irrelevant"]

CLASSIFICATION_SYSTEM_PROMPT = """You are an intelligent email classifier for a Senior Program Manager in Ops Excellence.

Your job is to classify each email into exactly one of three categories:

1. **needs_response** — The sender is explicitly asking a question, requesting action, approval, feedback, input, or a decision. The email is awaiting a reply from you.

2. **informative** — The email is a notification, update, newsletter, report, announcement, FYI, or status update. No reply is expected from you.

3. **irrelevant** — Spam, promotional, automated system alerts, or anything that does not require attention.

Respond with a JSON object in this exact format:
{
  "category": "<needs_response|informative|irrelevant>",
  "reason": "<one concise sentence explaining your classification>"
}"""

DRAFT_SYSTEM_PROMPT = """You are drafting email replies on behalf of a {role}{org_suffix}.

Write in a professional, confident, and concise style — the way a seasoned Senior Program Manager responds to emails:
- Direct and to the point. No fluff or filler.
- Sharp and decisive. Provide clear next steps or answers.
- Professional yet warm — not robotic.
- Use short paragraphs. Avoid bullet points unless genuinely needed.
- Never start with "I hope this email finds you well" or similar hollow openers.
- Close with a clear call to action or firm statement when appropriate.
- Sign off with "{name}" if a name is provided, otherwise omit the sign-off line.

Draft ONLY the body of the email — do not include "To:", "Subject:", or any headers.
Do not add [PLACEHOLDER] instructions. Write a complete, ready-to-review draft."""

SUMMARIZE_SYSTEM_PROMPT = """You are summarizing an email for a Senior Program Manager in Ops Excellence.

Write a concise summary (2–4 sentences max) that captures:
- What this email is about
- Any key data points, decisions, or deadlines mentioned
- Why it matters or what to watch for

Be direct. Skip pleasantries."""

DIGEST_SYSTEM_PROMPT = """You are compiling a daily email digest for a Senior Program Manager in Ops Excellence.

Create a clean, structured digest from the provided email summaries. Format it as:

DAILY EMAIL DIGEST — [DATE]
===============================

[Group emails by theme/topic if possible, otherwise list sequentially]

For each email:
• Subject: <subject>
  From: <sender>
  Summary: <2-3 line summary>

End with a brief "Key Takeaways" section (3–5 bullet points) highlighting the most important items across all emails."""


class AIProcessor:
    def __init__(self):
        self.client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    def _build_email_context(self, email: dict) -> str:
        """Format email details into a readable context block."""
        return (
            f"From: {email['from']}\n"
            f"To: {email['to']}\n"
            f"Subject: {email['subject']}\n"
            f"Date: {email['date']}\n"
            f"\n"
            f"{email['body'] or email['snippet']}"
        ).strip()

    def classify_email(self, email: dict) -> tuple[EmailCategory, str]:
        """
        Classify an email into needs_response, informative, or irrelevant.
        Returns (category, reason).
        """
        email_context = self._build_email_context(email)

        try:
            response = self.client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=256,
                thinking={"type": "adaptive"},
                system=CLASSIFICATION_SYSTEM_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": f"Classify this email:\n\n{email_context}",
                    }
                ],
            )

            # Extract text block (thinking blocks come first with adaptive thinking)
            text = next(
                (b.text for b in response.content if b.type == "text"), "{}"
            )

            # Strip markdown code fences if present
            text = text.strip()
            if text.startswith("```"):
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            text = text.strip()

            result = json.loads(text)
            category = result.get("category", "irrelevant")
            reason = result.get("reason", "")

            if category not in ("needs_response", "informative", "irrelevant"):
                category = "irrelevant"

            return category, reason

        except (json.JSONDecodeError, Exception) as e:
            logger.error(f"Classification error for '{email['subject']}': {e}")
            return "irrelevant", "Classification failed — skipping."

    def draft_reply(self, email: dict) -> str:
        """
        Generate a professional draft reply for an email that needs a response.
        Returns the draft body text.
        """
        email_context = self._build_email_context(email)

        org_suffix = f" at {YOUR_ORGANIZATION}" if YOUR_ORGANIZATION else ""
        name_line = YOUR_NAME if YOUR_NAME else ""

        system = DRAFT_SYSTEM_PROMPT.format(
            role=YOUR_ROLE,
            org_suffix=org_suffix,
            name=name_line,
        )

        user_prompt = (
            f"Draft a professional reply to this email.\n\n"
            f"--- ORIGINAL EMAIL ---\n{email_context}\n--- END EMAIL ---\n\n"
            f"Write only the email body. Make it sharp, professional, and complete."
        )

        try:
            with self.client.messages.stream(
                model=CLAUDE_MODEL,
                max_tokens=1024,
                thinking={"type": "adaptive"},
                system=system,
                messages=[{"role": "user", "content": user_prompt}],
            ) as stream:
                response = stream.get_final_message()

            draft = next(
                (b.text for b in response.content if b.type == "text"), ""
            )
            return draft.strip()

        except Exception as e:
            logger.error(f"Draft generation error for '{email['subject']}': {e}")
            return (
                "[Auto-draft failed — please write your reply manually.]\n\n"
                f"Original email from: {email['from']}\n"
                f"Subject: {email['subject']}"
            )

    def summarize_email(self, email: dict) -> str:
        """
        Generate a concise summary of an informative email.
        Returns the summary text.
        """
        email_context = self._build_email_context(email)

        try:
            response = self.client.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=256,
                thinking={"type": "adaptive"},
                system=SUMMARIZE_SYSTEM_PROMPT,
                messages=[
                    {
                        "role": "user",
                        "content": f"Summarize this email:\n\n{email_context}",
                    }
                ],
            )

            summary = next(
                (b.text for b in response.content if b.type == "text"), ""
            )
            return summary.strip()

        except Exception as e:
            logger.error(f"Summarization error for '{email['subject']}': {e}")
            return email.get("snippet", "(Summary unavailable)")

    def compile_digest(self, email_summaries: list[dict], date_str: str) -> str:
        """
        Compile multiple email summaries into a single digest.
        email_summaries: list of {"subject": ..., "from": ..., "summary": ...}
        Returns the full digest text.
        """
        if not email_summaries:
            return f"DAILY EMAIL DIGEST — {date_str}\n\nNo informative emails to report."

        summaries_text = "\n\n".join(
            f"Subject: {item['subject']}\nFrom: {item['from']}\nSummary: {item['summary']}"
            for item in email_summaries
        )

        user_prompt = (
            f"Today is {date_str}. Compile a digest from these {len(email_summaries)} email summaries:\n\n"
            f"{summaries_text}"
        )

        try:
            with self.client.messages.stream(
                model=CLAUDE_MODEL,
                max_tokens=2048,
                thinking={"type": "adaptive"},
                system=DIGEST_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_prompt}],
            ) as stream:
                response = stream.get_final_message()

            digest = next(
                (b.text for b in response.content if b.type == "text"), ""
            )
            return digest.strip()

        except Exception as e:
            logger.error(f"Digest compilation error: {e}")
            # Fallback: plain list of summaries
            lines = [f"DAILY EMAIL DIGEST — {date_str}", "=" * 40, ""]
            for item in email_summaries:
                lines.append(f"• {item['subject']} (from {item['from']})")
                lines.append(f"  {item['summary']}")
                lines.append("")
            return "\n".join(lines)
