"""
Tracks which emails have already been processed to avoid duplicates
across multiple 6-hour scan cycles.
"""

import json
import logging
import os
from datetime import datetime, timedelta

from config import PROCESSED_EMAILS_FILE

logger = logging.getLogger(__name__)

# How many days to keep processed email IDs before pruning
RETENTION_DAYS = 30


class StateManager:
    def __init__(self):
        self._data: dict = self._load()

    def _load(self) -> dict:
        if os.path.exists(PROCESSED_EMAILS_FILE):
            try:
                with open(PROCESSED_EMAILS_FILE, "r") as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError) as e:
                logger.warning(f"Could not load state file: {e}. Starting fresh.")
        return {"processed": {}}

    def _save(self):
        try:
            with open(PROCESSED_EMAILS_FILE, "w") as f:
                json.dump(self._data, f, indent=2)
        except OSError as e:
            logger.error(f"Could not save state file: {e}")

    def is_processed(self, email_id: str) -> bool:
        return email_id in self._data["processed"]

    def mark_processed(self, email_id: str, category: str):
        self._data["processed"][email_id] = {
            "category": category,
            "timestamp": datetime.utcnow().isoformat(),
        }
        self._save()

    def prune_old_entries(self):
        """Remove entries older than RETENTION_DAYS to keep the file small."""
        cutoff = datetime.utcnow() - timedelta(days=RETENTION_DAYS)
        to_remove = [
            eid
            for eid, meta in self._data["processed"].items()
            if datetime.fromisoformat(meta["timestamp"]) < cutoff
        ]
        for eid in to_remove:
            del self._data["processed"][eid]
        if to_remove:
            logger.info(f"Pruned {len(to_remove)} old state entries.")
            self._save()
