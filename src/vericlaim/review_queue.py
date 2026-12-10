"""Human review queue with an audit trail (human in the loop).

Claims that intake (or the decision engine) routes to a person are queued
here. A reviewer records a decision and a note; every action is appended to
the claim's audit trail with a UTC timestamp. Nothing is ever deleted.

Stored as JSON outside the repository (default ``~/.vericlaim/review-queue.json``).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path.home() / ".vericlaim" / "review-queue.json"
REVIEW_DECISIONS = ("approve_covered", "decline_not_covered", "request_documents", "open_fraud_investigation",
                    "no_fraud_continue")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ReviewQueue:
    def __init__(self, path: str | Path = DEFAULT_PATH) -> None:
        self.path = Path(path)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.items: list[dict[str, Any]] = data if isinstance(data, list) else []
        except (OSError, ValueError):
            self.items = []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.items, indent=1, ensure_ascii=False), encoding="utf-8")

    def get(self, claim_id: str) -> dict[str, Any] | None:
        return next((item for item in self.items if item["claim_id"] == claim_id), None)

    def submit(self, store: dict[str, Any], decision: dict[str, Any] | None = None) -> bool:
        """Queue a claim if it needs a person. Returns True when queued or updated."""
        flags = store.get("processing", {}).get("review_flags", [])
        route = (decision or {}).get("route")
        hints = {f["route_hint"] for f in flags}
        if route in {"human_review", "fraud_review"}:
            hints.add(route)
        if not hints:
            return False
        entry = {
            "claim_id": store["claim_id"],
            "route": "fraud_review" if "fraud_review" in hints else "human_review",
            "reasons": [f["reason"] for f in flags],
            "clauses": sorted({f["clause_hint"] for f in flags if f.get("clause_hint")}),
            "fraud_score": store["fraud"]["score"],
            "fraud_level": store["fraud"]["level"],
            "store": store,
            "decision": decision,
        }
        existing = self.get(store["claim_id"])
        if existing:
            existing.update(entry)
            existing["audit"].append({"at": _now(), "action": "resubmitted", "by": "system"})
        else:
            entry.update({"status": "open", "queued_at": _now(),
                          "audit": [{"at": _now(), "action": "queued", "by": "system",
                                     "note": f"route {entry['route']}"}]})
            self.items.append(entry)
        self._save()
        return True

    def review(self, claim_id: str, reviewer: str, decision: str, note: str) -> dict[str, Any]:
        if decision not in REVIEW_DECISIONS:
            raise ValueError(f"Unknown review decision: {decision}")
        if not reviewer.strip():
            raise ValueError("Reviewer name is required.")
        item = self.get(claim_id)
        if item is None:
            raise KeyError(claim_id)
        item["status"] = "waiting_documents" if decision == "request_documents" else "closed"
        item["review"] = {"decision": decision, "reviewer": reviewer.strip(), "note": note.strip(), "at": _now()}
        item["audit"].append({"at": _now(), "action": decision, "by": reviewer.strip(), "note": note.strip()})
        self._save()
        return item

    def open_items(self) -> list[dict[str, Any]]:
        return [item for item in self.items if item["status"] != "closed"]
