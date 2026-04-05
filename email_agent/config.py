"""
Configuration for the Email Auto-Draft Agent.
All settings are loaded from environment variables or .env file.
"""

import os
from dotenv import load_dotenv

load_dotenv()

# Anthropic API
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")

# Gmail OAuth paths
GMAIL_CREDENTIALS_FILE = os.getenv("GMAIL_CREDENTIALS_FILE", "credentials.json")
GMAIL_TOKEN_FILE = os.getenv("GMAIL_TOKEN_FILE", "token.json")

# Gmail scopes required
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.modify",
]

# Agent behavior
SCAN_INTERVAL_HOURS = int(os.getenv("SCAN_INTERVAL_HOURS", "6"))
MAX_EMAILS_PER_SCAN = int(os.getenv("MAX_EMAILS_PER_SCAN", "50"))

# State tracking file (tracks which emails have been processed)
PROCESSED_EMAILS_FILE = os.getenv("PROCESSED_EMAILS_FILE", "processed_emails.json")

# Digest email label/subject
DIGEST_SUBJECT_PREFIX = "[EMAIL AGENT DIGEST]"

# Your name / role — used to personalize draft responses
YOUR_NAME = os.getenv("YOUR_NAME", "")
YOUR_ROLE = os.getenv("YOUR_ROLE", "Senior Program Manager, Ops Excellence")
YOUR_ORGANIZATION = os.getenv("YOUR_ORGANIZATION", "")

# Claude model
CLAUDE_MODEL = "claude-opus-4-6"
