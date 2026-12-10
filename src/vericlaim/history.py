"""Local claim history: detect a file that was already used in another claim.

Reusing the same photo or repair estimate in several claims is a classic fraud
signal. Files are compared by SHA-256, so renaming a file does not hide it.

The history is a small JSON file (default ``~/.vericlaim/history.json``),
outside the repository, so no claim data is committed. It is opt-in: the
evaluation runs without history so that results do not depend on run order.
"""

from __future__ import annotations

import json
from pathlib import Path

DEFAULT_PATH = Path.home() / ".vericlaim" / "history.json"


class ClaimHistory:
    def __init__(self, path: str | Path = DEFAULT_PATH) -> None:
        self.path = Path(path)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.files: dict[str, list[str]] = data.get("files", {}) if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self.files = {}

    def other_claims(self, sha256: str, claim_id: str) -> list[str]:
        return [cid for cid in self.files.get(sha256, []) if cid != claim_id]

    def record(self, claim_id: str, hashes: list[str]) -> None:
        for digest in hashes:
            claims = self.files.setdefault(digest, [])
            if claim_id not in claims:
                claims.append(claim_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"files": self.files}, indent=1), encoding="utf-8")

    def clear(self) -> None:
        self.files = {}
        if self.path.exists():
            self.path.unlink()
