"""Receive a claim, normalize its two supported formats and validate it.

Supported inputs:
- the starter sample (``data/sample-claim/claim.json``): nested ``incident``
  and ``policy`` objects, attachments as ``{"type": ..., "path": ...}``;
- the synthetic pack (``data/synthetic-dataset/claims.json``): ``policy_id``
  at the top level, attachments as plain path strings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .evidence import ProcessingError


IMAGE_EXTENSIONS = {".svg", ".png", ".jpg", ".jpeg", ".webp"}
DOCUMENT_EXTENSIONS = {".pdf", ".txt"}
AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg"}
MAX_FILE_BYTES = 15 * 1024 * 1024

INCIDENT_TYPES = ("collision", "mechanical_failure", "theft", "glass", "other")
CLAIM_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,63}$")
ESTIMATE_NAME_HINTS = ("estimate", "devis", "quote", "facture", "invoice", "repair")


@dataclass
class Attachment:
    """One file of the claim after type detection."""

    path: Path
    ref: str
    kind: str  # image | document | audio
    role: str  # damage_photo | repair_estimate | document | audio


@dataclass
class NormalizedClaim:
    claim_id: str
    policy_id: str
    incident_date: date | None
    incident_type: str
    description: str
    location: str
    estimated_amount_eur: float | None
    declared_at: datetime | None
    reported_by: str
    attachments: list[Attachment] = field(default_factory=list)


@dataclass
class IntakeResult:
    claim: NormalizedClaim
    errors: list[ProcessingError] = field(default_factory=list)
    blocking: bool = False


def _parse_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _normalize_type(value: Any) -> str:
    text = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "accident": "collision",
        "crash": "collision",
        "breakdown": "mechanical_failure",
        "panne": "mechanical_failure",
        "panne_mecanique": "mechanical_failure",
        "vol": "theft",
        "bris_de_glace": "glass",
    }
    text = aliases.get(text, text)
    return text if text in INCIDENT_TYPES else ("collision" if not text else "other")


def _classify(path: Path, declared_type: str) -> tuple[str, str] | None:
    """Return (kind, role) from the extension, or None if unsupported."""
    suffix = path.suffix.lower()
    name = path.name.lower()
    if suffix in IMAGE_EXTENSIONS:
        return "image", "damage_photo"
    if suffix in DOCUMENT_EXTENSIONS:
        is_estimate = declared_type in {"estimate", "repair_estimate"} or any(
            hint in name for hint in ESTIMATE_NAME_HINTS
        )
        return "document", "repair_estimate" if is_estimate else "document"
    if suffix in AUDIO_EXTENSIONS:
        return "audio", "audio"
    return None


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def normalize_claim(
    raw: Any,
    base_dir: str | Path,
    *,
    allowed_root: str | Path | None = None,
) -> IntakeResult:
    """Validate a raw claim dict and resolve its attachments.

    ``base_dir`` is the folder the attachment paths are relative to.
    ``allowed_root`` (default: ``base_dir``) is the only folder files may come
    from; paths that escape it are rejected.
    """
    errors: list[ProcessingError] = []

    def error(code: str, message: str, ref: str = "") -> None:
        errors.append(ProcessingError(code=code, stage="intake", message=message, source_ref=ref))

    if not isinstance(raw, dict):
        empty = NormalizedClaim("UNKNOWN", "", None, "other", "", "", None, None, "")
        error("invalid_input", "The claim must be a JSON object.")
        return IntakeResult(claim=empty, errors=errors, blocking=True)

    blocking = False
    incident = raw.get("incident") if isinstance(raw.get("incident"), dict) else {}
    policy = raw.get("policy") if isinstance(raw.get("policy"), dict) else {}

    claim_id = str(raw.get("claim_id") or "").strip()
    if not CLAIM_ID_PATTERN.fullmatch(claim_id):
        error("invalid_input", "claim_id is missing or has an invalid format.", "claim#/claim_id")
        claim_id = claim_id if claim_id and len(claim_id) <= 64 else "UNKNOWN"
        blocking = True

    policy_id = str(raw.get("policy_id") or policy.get("policy_id") or "").strip()
    if not policy_id:
        error("invalid_input", "policy_id is missing.", "claim#/policy_id")
        blocking = True

    raw_date = incident.get("date")
    incident_date = _parse_date(raw_date)
    if incident_date is None:
        error("invalid_input", f"The incident date is missing or invalid: {raw_date!r}.", "claim#/incident/date")
        blocking = True

    amount_value = raw.get("estimated_amount_eur", incident.get("estimated_amount_eur"))
    amount: float | None = None
    if amount_value is not None:
        if isinstance(amount_value, bool) or not isinstance(amount_value, (int, float)) or amount_value < 0:
            error("invalid_input", f"The declared amount is not a valid number: {amount_value!r}.", "claim#/estimated_amount_eur")
            blocking = True
        else:
            amount = float(amount_value)

    declared_raw = raw.get("declared_at")
    declared_at = _parse_datetime(declared_raw)
    if declared_raw and declared_at is None:
        error("invalid_input", f"declared_at is not a valid date-time: {declared_raw!r}.", "claim#/declared_at")

    description = str(incident.get("description") or "").strip()
    raw_type = incident.get("type") or policy.get("coverage")
    incident_type = _normalize_type(
        "collision" if isinstance(raw_type, str) and "collision" in raw_type.lower() else raw_type
    )

    base = Path(base_dir).resolve()
    root = Path(allowed_root).resolve() if allowed_root is not None else base
    attachments: list[Attachment] = []
    raw_attachments = raw.get("attachments") or []
    if not isinstance(raw_attachments, list):
        error("invalid_input", "attachments must be a list.", "claim#/attachments")
        raw_attachments = []

    for index, entry in enumerate(raw_attachments):
        ref_where = f"claim#/attachments/{index}"
        if isinstance(entry, str):
            rel, declared_type = entry, ""
        elif isinstance(entry, dict) and isinstance(entry.get("path"), str):
            rel, declared_type = entry["path"], str(entry.get("type") or "").lower()
        else:
            error("invalid_input", "An attachment entry has no file path.", ref_where)
            continue

        path = (base / rel).resolve()
        if not _inside(path, root):
            error("invalid_input", f"Attachment path is outside the allowed folder: {rel}.", ref_where)
            continue
        classified = _classify(path, declared_type)
        if classified is None:
            error("invalid_input", f"Unsupported file type: {path.suffix or 'none'} ({path.name}).", ref_where)
            continue
        kind, role = classified
        if kind == "audio":
            error("invalid_input", f"Audio statements are not supported in this prototype: {path.name}.", ref_where)
            continue
        if not path.is_file():
            error("invalid_input", f"Attachment not found: {path.name}.", ref_where)
            continue
        size = path.stat().st_size
        if size == 0:
            error("low_quality", f"Attachment is empty: {path.name}.", ref_where)
            continue
        if size > MAX_FILE_BYTES:
            error("invalid_input", f"Attachment is larger than 15 MB: {path.name}.", ref_where)
            continue
        attachments.append(Attachment(path=path, ref=path.name, kind=kind, role=role))

    claim = NormalizedClaim(
        claim_id=claim_id,
        policy_id=policy_id,
        incident_date=incident_date,
        incident_type=incident_type,
        description=description,
        location=str(incident.get("location") or "").strip(),
        estimated_amount_eur=amount,
        declared_at=declared_at,
        reported_by=str(raw.get("reported_by") or "").strip(),
        attachments=attachments,
    )
    return IntakeResult(claim=claim, errors=errors, blocking=blocking)
