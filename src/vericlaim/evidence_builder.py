"""Claim intake entry point: raw claim -> validated EvidenceStore.

    store = build_evidence_store(claim_dict, base_dir)

The result follows ``contracts/evidence-store.schema.json``. The policy side
(contract evidence, decision) adds to it afterwards. Errors never stop the
run: they are recorded in ``processing.errors`` and the store stays usable.

Command line (from the repository root, in WSL):

    PYTHONPATH=src python3 -m vericlaim.evidence_builder data/synthetic-dataset/claims.json
    PYTHONPATH=src python3 -m vericlaim.evidence_builder data/sample-claim/claim.json --claim CLM-DEMO-001
"""

from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .checks import CheckResult, consistency_assessment, fraud_assessment, run_checks
from .claim_intake import normalize_claim
from .evidence import Evidence, EvidenceCollector, ProcessingError, ReviewFlag, validate_store
from .extractors import extract_document, extract_form, extract_image
from .history import ClaimHistory


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_evidence_store(
    raw_claim: Any,
    base_dir: str | Path,
    *,
    allowed_root: str | Path | None = None,
    history: ClaimHistory | None = None,
    parallel: bool = True,
) -> dict[str, Any]:
    """Run intake, the specialists and the checks. Never raises on bad input.

    history: optional ClaimHistory to detect files reused across claims.
    parallel: run the image and document specialists in parallel threads.
    """
    started = time.perf_counter()
    timings: dict[str, dict[str, Any]] = {}
    errors: list[ProcessingError] = []
    collector = EvidenceCollector()

    def timed(agent: str, function, *args, **kwargs):
        begin = time.perf_counter()
        try:
            result = function(*args, **kwargs)
            status = "ok"
        except Exception as exc:  # an agent crash must stay observable
            result = None
            status = "failed"
            errors.append(ProcessingError(
                "extraction_failed", agent, f"Agent crashed: {exc.__class__.__name__}: {exc}"))
        entry = timings.setdefault(agent, {"status": "ok", "ms": 0.0, "runs": 0})
        entry["ms"] = round(entry["ms"] + (time.perf_counter() - begin) * 1000, 2)
        entry["runs"] += 1
        if status == "failed" or (result is not None and getattr(result, "errors", None)):
            entry["status"] = "failed" if status == "failed" else "partial"
        return result

    intake = timed("intake", normalize_claim, raw_claim, base_dir, allowed_root=allowed_root)
    if intake is None:
        intake = normalize_claim(None, base_dir)
    errors.extend(intake.errors)
    claim = intake.claim

    hashes = [_sha256(attachment.path) for attachment in claim.attachments]
    form = timed("form", extract_form, claim)
    if form:
        for item in form.evidences:
            if item.evidence_id == "ev-form-attachments":
                for entry, digest in zip(item.attributes["files"], hashes):
                    entry["sha256"] = digest
            collector.add(item)

    if history is not None:
        for index, (attachment, digest) in enumerate(zip(claim.attachments, hashes)):
            others = history.other_claims(digest, claim.claim_id)
            if others:
                collector.add(Evidence(
                    f"ev-form-file-reused-{index + 1}", "form",
                    f"The file {attachment.ref} is identical (SHA-256) to a file of claim(s) {', '.join(others)}.",
                    1.0, f"claim.json#/attachments/{index}",
                    {"file": attachment.ref, "sha256": digest, "reused_in_claims": others},
                ))

    def specialist(attachment):
        agent = "image" if attachment.kind == "image" else "document"
        extractor = extract_image if agent == "image" else extract_document
        return timed(agent, extractor, attachment)

    if parallel and len(claim.attachments) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(claim.attachments))) as pool:
            extractions = list(pool.map(specialist, claim.attachments))
    else:
        extractions = [specialist(attachment) for attachment in claim.attachments]
    for extraction in extractions:  # kept in attachment order: deterministic IDs
        if extraction:
            for item in extraction.evidences:
                collector.add(item)
            errors.extend(extraction.errors)

    checks = timed("checks", run_checks, collector, intake_blocking=intake.blocking)
    if checks is None:
        checks = CheckResult()
    fraud = fraud_assessment(checks, intake_blocking=intake.blocking)
    consistency = consistency_assessment(checks)

    if any(e.code in {"extraction_failed", "low_quality"} for e in errors):
        checks.flags.append(ReviewFlag(
            "extraction_problem", "human_review",
            "At least one file could not be fully read; a person should check it.",
            [], "C-03"))

    status = "invalid_input" if intake.blocking else ("partial" if errors else "complete")
    store: dict[str, Any] = {
        "claim_id": claim.claim_id,
        "domain": "auto",
        "evidences": [item.to_dict() for item in collector.all()],
        "fraud": fraud,
        "consistency": consistency,
        "processing": {
            "status": status,
            "policy_id": claim.policy_id,
            "incident_type": claim.incident_type,
            "errors": [e.to_dict() for e in errors],
            "missing_documents": checks.missing_documents,
            "review_flags": [f.to_dict() for f in checks.flags],
            "agents": timings,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
            "raw_files_needed_downstream": False,
        },
    }

    if history is not None and not intake.blocking:
        history.record(claim.claim_id, hashes)

    problems = validate_store(store)
    if problems:
        store["processing"]["status"] = "schema_invalid"
        store["processing"]["errors"].append(ProcessingError(
            "schema_invalid", "validation", "; ".join(problems)).to_dict())
    return store


def load_claims(path: str | Path) -> list[dict[str, Any]]:
    """Read a claims file that holds one claim object or a list of claims."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data if isinstance(data, list) else [data]


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Build EvidenceStores for claims.")
    parser.add_argument("claims_file", type=Path)
    parser.add_argument("--claim", help="Only this claim_id.")
    parser.add_argument("--allowed-root", type=Path, default=Path("data"),
                        help="Attachments must be inside this folder (default: data).")
    parser.add_argument("--out", type=Path, help="Write one <claim_id>.json per claim here.")
    args = parser.parse_args()

    try:
        claims = load_claims(args.claims_file)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Could not read claims: {exc}\n")

    stores = [
        build_evidence_store(claim, args.claims_file.parent, allowed_root=args.allowed_root)
        for claim in claims
        if not args.claim or claim.get("claim_id") == args.claim
    ]
    if not stores:
        parser.exit(2, "No matching claim.\n")
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        for store in stores:
            (args.out / f"{store['claim_id']}.json").write_text(
                json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Wrote {len(stores)} file(s) to {args.out}")
    else:
        print(json.dumps(stores[0] if len(stores) == 1 else stores, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
