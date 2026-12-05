"""Frozen, dated job-postings snapshot: offline and reproducible (the default job source)."""
import hashlib
import json
from pathlib import Path

from ..config import get_settings
from .base import JobProvider, Posting

MIN_POSTINGS = 10


class SnapshotJobProvider(JobProvider):
    def __init__(self, directory: Path | None = None) -> None:
        directory = Path(directory or get_settings().snapshot_dir)
        self._files: dict[str, dict] = {}  # role.lower() -> file contents
        digest = hashlib.sha256()
        for path in sorted(directory.glob("*.json")):
            raw = path.read_bytes()
            data = json.loads(raw.decode("utf-8"))
            n = min(data.get("n_postings", 0), len(data.get("postings", [])))
            if n < MIN_POSTINGS:
                raise ValueError(f"snapshot {path.name} has only {n} postings")
            digest.update(raw)
            self._files[data["role"].lower()] = data
        self.snapshot_id = digest.hexdigest()[:12]

    def fetch(self, role: str, limit: int = 50) -> list[Posting]:
        data = self._files.get(role.lower())
        postings = data["postings"] if data else []
        return postings[:limit] if limit else list(postings)

    def available_roles(self) -> list[str]:
        return sorted(d["role"] for d in self._files.values())

    def as_of(self, role: str) -> str:
        return self._files[role.lower()]["fetched_at"][:10]
