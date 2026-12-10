"""Shared EvidenceStore format: evidence items, issues, fraud signals, validation.

This module is the contract between claim intake (Mahdi) and policy reasoning
(Yahya). It follows ``contracts/evidence-store.schema.json`` and adds three
optional, documented blocks: ``fraud.details``, ``consistency.details`` and
``processing``. The JSON schema allows these extra properties.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any


SOURCE_TYPES = ("form", "image", "pdf", "audio", "contract")
CONSISTENCY_STATUSES = ("consistent", "ambiguous", "inconsistent")
FRAUD_LEVELS = ("low", "medium", "high", "unknown")
ISSUE_SEVERITIES = ("low", "medium", "high")
ROUTE_HINTS = ("human_review", "fraud_review")

# Error states named in ARCHITECTURE.md, plus one for our own invalid output.
ERROR_CODES = (
    "invalid_input",
    "low_quality",
    "extraction_failed",
    "citation_invalid",
    "needs_human_review",
    "schema_invalid",
)

EVIDENCE_ID_PATTERN = re.compile(r"^ev-[a-z0-9-]+$")


def slug(text: str) -> str:
    """Return a lowercase ``a-z0-9-`` identifier part."""
    normalized = unicodedata.normalize("NFKD", str(text).lower())
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-") or "item"


@dataclass
class Evidence:
    """One structured finding. Downstream agents cite it by ``evidence_id``."""

    evidence_id: str
    source_type: str
    claim: str
    confidence: float
    source_ref: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Issue:
    """A missing document, a contradiction or another consistency finding."""

    code: str
    severity: str
    message: str
    evidence_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FraudSignal:
    """One explainable reason that raises the fraud-risk score."""

    code: str
    weight: float
    description: str
    evidence_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProcessingError:
    """An observable failure. The workflow records it and continues."""

    code: str
    stage: str
    message: str
    source_ref: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ReviewFlag:
    """A reason the decision engine should consider routing to a person."""

    code: str
    route_hint: str
    reason: str
    evidence_ids: list[str] = field(default_factory=list)
    clause_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EvidenceCollector:
    """Collect evidence while guaranteeing unique identifiers."""

    def __init__(self) -> None:
        self._items: dict[str, Evidence] = {}

    def add(self, evidence: Evidence) -> str:
        base = evidence.evidence_id
        candidate = base
        counter = 2
        while candidate in self._items:
            candidate = f"{base}-{counter}"
            counter += 1
        evidence.evidence_id = candidate
        self._items[candidate] = evidence
        return candidate

    def get(self, evidence_id: str) -> Evidence | None:
        return self._items.get(evidence_id)

    def by_source(self, source_type: str) -> list[Evidence]:
        return [item for item in self._items.values() if item.source_type == source_type]

    def all(self) -> list[Evidence]:
        return list(self._items.values())

    def ids(self) -> set[str]:
        return set(self._items)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_store(store: Any) -> list[str]:
    """Return every problem found in an EvidenceStore dict. Empty means valid.

    Checks the official JSON schema rules, unique evidence IDs, and that every
    ``evidence_ids`` reference in fraud, consistency and processing blocks
    points to an evidence item that exists.
    """
    errors: list[str] = []
    if not isinstance(store, dict):
        return ["The EvidenceStore must be a JSON object."]

    for key in ("claim_id", "domain", "evidences", "fraud", "consistency"):
        if key not in store:
            errors.append(f"Missing required field: {key}.")
    if errors:
        return errors

    if not isinstance(store["claim_id"], str) or not store["claim_id"]:
        errors.append("claim_id must be a non-empty string.")
    if store["domain"] != "auto":
        errors.append("domain must be 'auto'.")

    known_ids: set[str] = set()
    evidences = store["evidences"]
    if not isinstance(evidences, list):
        errors.append("evidences must be a list.")
        evidences = []
    for index, item in enumerate(evidences):
        where = f"evidences[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{where} must be an object.")
            continue
        for key in ("evidence_id", "source_type", "claim", "confidence"):
            if key not in item:
                errors.append(f"{where} is missing {key}.")
        evidence_id = item.get("evidence_id")
        if not isinstance(evidence_id, str) or not EVIDENCE_ID_PATTERN.fullmatch(evidence_id):
            errors.append(f"{where} has an invalid evidence_id: {evidence_id!r}.")
        elif evidence_id in known_ids:
            errors.append(f"Duplicate evidence_id: {evidence_id}.")
        else:
            known_ids.add(evidence_id)
        if item.get("source_type") not in SOURCE_TYPES:
            errors.append(f"{where} has an invalid source_type: {item.get('source_type')!r}.")
        if not isinstance(item.get("claim"), str) or not item.get("claim", "").strip():
            errors.append(f"{where} must have a non-empty claim text.")
        confidence = item.get("confidence")
        if not _is_number(confidence) or not 0 <= confidence <= 1:
            errors.append(f"{where} confidence must be a number between 0 and 1.")
        if "source_ref" in item and not isinstance(item["source_ref"], str):
            errors.append(f"{where} source_ref must be a string.")
        if "attributes" in item and not isinstance(item["attributes"], dict):
            errors.append(f"{where} attributes must be an object.")

    def check_refs(where: str, refs: Any) -> None:
        if not isinstance(refs, list):
            errors.append(f"{where}.evidence_ids must be a list.")
            return
        for ref in refs:
            if ref not in known_ids:
                errors.append(f"{where} cites an unknown evidence_id: {ref!r}.")

    fraud = store["fraud"]
    if not isinstance(fraud, dict):
        errors.append("fraud must be an object.")
    else:
        score = fraud.get("score")
        if not _is_number(score) or not 0 <= score <= 1:
            errors.append("fraud.score must be a number between 0 and 1.")
        signals = fraud.get("signals")
        if not isinstance(signals, list) or not all(isinstance(s, str) for s in signals):
            errors.append("fraud.signals must be a list of strings.")
        if "level" in fraud and fraud["level"] not in FRAUD_LEVELS:
            errors.append(f"fraud.level must be one of {FRAUD_LEVELS}.")
        for index, detail in enumerate(fraud.get("details", [])):
            if isinstance(detail, dict):
                check_refs(f"fraud.details[{index}]", detail.get("evidence_ids", []))

    consistency = store["consistency"]
    if not isinstance(consistency, dict):
        errors.append("consistency must be an object.")
    else:
        if consistency.get("status") not in CONSISTENCY_STATUSES:
            errors.append(f"consistency.status must be one of {CONSISTENCY_STATUSES}.")
        issues = consistency.get("issues")
        if not isinstance(issues, list) or not all(isinstance(i, str) for i in issues):
            errors.append("consistency.issues must be a list of strings.")
        for index, detail in enumerate(consistency.get("details", [])):
            if isinstance(detail, dict):
                check_refs(f"consistency.details[{index}]", detail.get("evidence_ids", []))

    processing = store.get("processing", {})
    if isinstance(processing, dict):
        for index, flag in enumerate(processing.get("review_flags", [])):
            if isinstance(flag, dict):
                check_refs(f"processing.review_flags[{index}]", flag.get("evidence_ids", []))
                if flag.get("route_hint") not in ROUTE_HINTS:
                    errors.append(f"processing.review_flags[{index}] has an invalid route_hint.")

    return errors
