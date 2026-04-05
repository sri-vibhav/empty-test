"""
One-time Gmail OAuth setup script.

Run this ONCE before starting the agent to authorize it to access your Gmail.
It will open a browser for you to log in and grant permissions.

Usage:
    python setup_gmail.py
"""

import os
import sys

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from config import GMAIL_CREDENTIALS_FILE, GMAIL_SCOPES, GMAIL_TOKEN_FILE


def setup():
    if not os.path.exists(GMAIL_CREDENTIALS_FILE):
        print(f"ERROR: '{GMAIL_CREDENTIALS_FILE}' not found.\n")
        print("To set up Gmail access:")
        print("  1. Go to https://console.cloud.google.com/")
        print("  2. Create a project (or select an existing one)")
        print("  3. Enable the Gmail API")
        print("  4. Create OAuth 2.0 credentials (Desktop App type)")
        print(f"  5. Download the credentials JSON and save it as '{GMAIL_CREDENTIALS_FILE}'")
        print("  6. Re-run this script")
        sys.exit(1)

    print("Starting Gmail OAuth flow...")
    print("A browser window will open. Log in and grant the requested permissions.\n")

    flow = InstalledAppFlow.from_client_secrets_file(GMAIL_CREDENTIALS_FILE, GMAIL_SCOPES)
    creds = flow.run_local_server(port=0)

    with open(GMAIL_TOKEN_FILE, "w") as f:
        f.write(creds.to_json())

    # Verify the connection
    service = build("gmail", "v1", credentials=creds)
    profile = service.users().getProfile(userId="me").execute()
    email_address = profile.get("emailAddress", "unknown")

    print(f"\n✓ Successfully authenticated as: {email_address}")
    print(f"✓ Token saved to: {GMAIL_TOKEN_FILE}")
    print("\nYou can now run the agent with: python main.py")


if __name__ == "__main__":
    setup()
