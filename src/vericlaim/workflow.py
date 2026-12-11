"""Claim intake, sourced policy facts, and decisions for the synthetic policy.

The final arbiter reads only the EvidenceStore. No LLM is used to calculate
payouts. Automatic image decisions currently support synthetic SVG evidence.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from .evidence import Evidence, validate_store
from .evidence_builder import build_evidence_store
from .policy_loader import load_policy_clauses


ROOT = Path(__file__).resolve().parents[2]
POLICY_DIR = Path("data/synthetic-dataset")

# Version the executable rules against the supplied contract.
# A changed contract requires review before applying automatic decisions.
RULESET_SHA256 = (
    "b6cbb4cb10a143c7ccc60ef38c4979aba9ba069db5145b78f89c76cc9235aaed"
)


def _money(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("Expected a monetary amount.")

    try:
        amount = Decimal(str(value))

        if not amount.is_finite() or amount < 0:
            raise ValueError("Amounts must be finite and non-negative.")

        return amount.quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
    except InvalidOperation:
        raise ValueError("Invalid monetary amount.") from None


def _add(
    store,
    evidence_id,
    source_type,
    claim,
    attributes,
    source_ref,
):
    if any(
        e["evidence_id"] == evidence_id
        for e in store["evidences"]
    ):
        raise ValueError(
            f"Reserved evidence ID already exists: {evidence_id}"
        )

    store["evidences"].append(
        Evidence(
            evidence_id,
            source_type,
            claim,
            1.0,
            source_ref,
            attributes,
        ).to_dict()
    )


def _error(store, code, message):
    processing = store["processing"]

    processing["errors"].append(
        {
            "code": code,
            "stage": "workflow",
            "message": message,
            "source_ref": "",
        }
    )

    if processing["status"] == "complete":
        processing["status"] = "partial"


def _failed_store(raw_claim, message):
    claim_id = (
        raw_claim.get("claim_id")
        if isinstance(raw_claim, dict)
        else None
    )

    store = {
        "claim_id": (
            claim_id
            if isinstance(claim_id, str) and claim_id.strip()
            else "INVALID-CLAIM"
        ),
        "domain": "auto",
        "evidences": [],
        "fraud": {
            "score": 0.0,
            "level": "unknown",
            "signals": [],
            "details": [],
        },
        "consistency": {
            "status": "ambiguous",
            "issues": [],
            "details": [],
        },
        "processing": {
            "status": "schema_invalid",
            "errors": [],
            "review_flags": [],
            "missing_documents": [],
            "agents": {},
            "assessment_failed": True,
            "raw_files_needed_downstream": False,
        },
    }

    _error(store, "schema_invalid", message)
    return store


def _validate(store):
    json.dumps(store, allow_nan=False)

    problems = validate_store(store)

    if problems:
        raise ValueError(
            "Invalid EvidenceStore: " + "; ".join(problems)
        )

    processing = store.get("processing")

    if (
        not isinstance(processing, dict)
        or processing.get("status")
        not in {
            "complete",
            "partial",
            "invalid_input",
            "schema_invalid",
        }
    ):
        raise ValueError(
            "Missing or invalid intake processing status."
        )

    for key in ("errors", "review_flags", "missing_documents"):
        if not isinstance(processing.get(key), list):
            raise ValueError(
                f"processing.{key} must be a list."
            )

    if not all(
        isinstance(flag, dict)
        for flag in processing["review_flags"]
    ):
        raise ValueError("Review flags must be objects.")


def _add_assessment(store):
    _add(
        store,
        "ev-workflow-assessment",
        "form",
        "Recorded intake and workflow assessment.",
        {
            "status": store["processing"]["status"],
            "errors": list(store["processing"]["errors"]),
            "review_flags": list(
                store["processing"]["review_flags"]
            ),
            "missing_documents": list(
                store["processing"]["missing_documents"]
            ),
            "fraud": store["fraud"],
            "consistency": store["consistency"],
        },
        "EvidenceStore#/processing",
    )


def _add_policy_evidence(store):
    contract = (
        POLICY_DIR / "contracts/auto-policy-synthetic.md"
    )

    clauses = load_policy_clauses(
        contract,
        source_root=ROOT,
    )

    for clause in clauses:
        _add(
            store,
            f"ev-contract-{clause.clause_id.lower()}",
            "contract",
            clause.text,
            {
                "clause_id": clause.clause_id,
                "source_sha256": clause.source_sha256,
            },
            clause.source_ref,
        )

    if any(
        clause.source_sha256 != RULESET_SHA256
        for clause in clauses
    ):
        raise ValueError(
            "Contract version changed; automatic rules require review."
        )

    evidence = {
        e["evidence_id"]: e
        for e in store["evidences"]
    }

    policy_id = (
        evidence.get("ev-form-policy-id", {})
        .get("attributes", {})
        .get("policy_id")
    )

    catalog_path = POLICY_DIR / "policies.json"
    catalog_bytes = (ROOT / catalog_path).read_bytes()
    catalog = json.loads(
        catalog_bytes.decode("utf-8-sig")
    )

    if (
        not isinstance(catalog, list)
        or not all(isinstance(p, dict) for p in catalog)
    ):
        raise ValueError(
            "The policy catalog must contain a list of policy records."
        )

    matches = [
        (index, policy)
        for index, policy in enumerate(catalog)
        if policy.get("policy_id") == policy_id
    ]

    if not isinstance(policy_id, str) or len(matches) != 1:
        raise ValueError(
            "Policy reference is missing, unknown, "
            "or duplicated in the catalog."
        )

    index, policy = matches[0]

    start = date.fromisoformat(policy["effective_from"])
    end = date.fromisoformat(policy["effective_to"])
    coverage = policy["coverage"]

    if (
        start > end
        or not isinstance(coverage, list)
        or not all(isinstance(c, str) for c in coverage)
    ):
        raise ValueError(
            "Invalid policy dates or coverage list."
        )

    _money(policy["deductible_eur"])

    _add(
        store,
        "ev-policy-record",
        "contract",
        (
            f"Policy {policy_id}: effective {start} through {end}; "
            f"coverage {coverage}; "
            f"deductible {policy['deductible_eur']} EUR."
        ),
        {
            **policy,
            "source_sha256": hashlib.sha256(
                catalog_bytes
            ).hexdigest(),
        },
        f"{catalog_path.as_posix()}#/{index}",
    )


def decide_from_evidence(store):
    """Apply policy rules without reading files or raw customer input."""
    _validate(store)

    evidence = {
        e["evidence_id"]: e
        for e in store["evidences"]
    }

    processing = store["processing"]
    fraud = store["fraud"]
    flags = processing["review_flags"]

    def attrs(evidence_id):
        return evidence.get(
            evidence_id, {}
        ).get("attributes", {})

    def finish(
        outcome,
        route,
        reason,
        refs=(),
        clauses=(),
        amount=None,
    ):
        clause_ids = [
            clause_id
            for clause_id in clauses
            if evidence.get(
                f"ev-contract-{clause_id.lower()}", {}
            ).get("source_type") == "contract"
            and attrs(
                f"ev-contract-{clause_id.lower()}"
            ).get("clause_id") == clause_id
            and attrs(
                f"ev-contract-{clause_id.lower()}"
            ).get("source_sha256") == RULESET_SHA256
        ]

        if (
            route == "automatic"
            and len(clause_ids) != len(clauses)
        ):
            return review(
                "Required supported policy-clause evidence "
                "is unavailable.",
                refs,
            )

        citations = list(
            dict.fromkeys(
                [
                    "ev-workflow-assessment",
                    *refs,
                    *(
                        ref
                        for detail in fraud.get("details", [])
                        for ref in detail.get("evidence_ids", [])
                    ),
                    *(
                        f"ev-contract-{clause_id.lower()}"
                        for clause_id in clause_ids
                    ),
                ]
            )
        )

        if any(ref not in evidence for ref in citations):
            raise ValueError(
                "Decision cites an unknown evidence ID."
            )

        automatic = route == "automatic"

        return {
            "claim_id": store["claim_id"],
            "decision": outcome,
            "route": route,
            "fraud_score": (
                None
                if processing.get("assessment_failed")
                else fraud["score"]
            ),
            "fraud_signals": list(fraud["signals"]),
            "fraud_level": fraud.get("level", "unknown"),
            "eligible_amount_eur": (
                float(amount)
                if amount is not None
                else None
            ),
            "citations": citations,
            "clause_ids": clause_ids,
            "confidence": (
                min(
                    evidence[ref]["confidence"]
                    for ref in citations
                )
                if automatic
                else 0.0
            ),
            "confidence_basis": (
                "Zero for abstention; otherwise minimum cited "
                "extraction confidence. Uncalibrated."
            ),
            "needs_human_review": not automatic,
            "explanation": (
                reason
                + " "
                + " ".join(
                    f"[{ref}]" for ref in citations
                )
            ),
        }

    def review(reason, refs=(), fraud_review=False):
        return finish(
            "undetermined",
            "fraud_review" if fraud_review else "human_review",
            reason,
            refs,
            ("C-04",) if fraud_review else ("C-03",),
        )

    if processing["status"] in {
        "invalid_input",
        "schema_invalid",
    }:
        return review(
            "Input or evidence validation failed; a person "
            "must inspect the recorded errors."
        )

    flag_refs = [
        ref
        for flag in flags
        for ref in flag.get("evidence_ids", [])
    ]

    if (
        any(
            flag.get("route_hint") == "fraud_review"
            for flag in flags
        )
        or fraud["score"] >= 0.60
    ):
        return review(
            "Risk signals require a fraud review. "
            "They do not prove fraud.",
            flag_refs,
            True,
        )

    if (
        processing["status"] != "complete"
        or processing["errors"]
        or flags
        or processing["missing_documents"]
        or fraud["score"] >= 0.30
        or fraud.get("level") in {
            "medium", "high", "unknown"
        }
        or store["consistency"]["status"] != "consistent"
    ):
        reasons = "; ".join(
            flag.get("reason", "")
            for flag in flags
            if flag.get("reason")
        )

        return review(
            reasons
            or (
                "Missing, uncertain, or unreadable evidence "
                "requires human review."
            ),
            flag_refs,
        )

    policy = attrs("ev-policy-record")

    if not policy:
        return review(
            "Verified policy terms are unavailable.",
            (
                ("ev-form-policy-id",)
                if "ev-form-policy-id" in evidence
                else ()
            ),
        )

    incident_type = attrs(
        "ev-form-incident-type"
    ).get("incident_type")

    basic_refs = [
        ref
        for ref in (
            "ev-form-policy-id",
            "ev-policy-record",
            "ev-form-incident-type",
            "ev-form-description",
            "ev-form-incident-date",
        )
        if ref in evidence
    ]

    description = attrs(
        "ev-form-description"
    ).get("description", "")

    if (
        not isinstance(description, str)
        or not description.strip()
    ):
        return review(
            "An incident description is required.",
            basic_refs,
        )

    if incident_type == "mechanical_failure":
        text = description.lower()

        uncertain = re.search(
            r"\b(?:if|whether|maybe|perhaps|possibly|probably|"
            r"possible|uncertain|unsure|unclear|might|could|"
            r"suspect|alleged|apparently|think|believe|not sure|"
            r"not confirmed|no idea|do not know|don't know|"
            r"do not remember|don't remember|cannot confirm|"
            r"can't confirm)\b",
            text,
        ) or "?" in text

        no_collision = (
            r"\b(?:without|no) "
            r"(?:an? )?(?:insured )?collision\b"
        )

        explicit = (
            re.search(no_collision, text)
            and not re.search(
                r"\bnot\s+without\b",
                text,
            )
        )

        remainder = re.sub(no_collision, "", text)

        if (
            explicit
            and not uncertain
            and not re.search(
                r"\b(?:collision|crash|impact|hit)\b",
                remainder,
            )
        ):
            return finish(
                "not_covered",
                "automatic",
                (
                    "Declared mechanical failure without an "
                    "insured collision is excluded from "
                    "collision_damage coverage."
                ),
                basic_refs,
                ("C-02",),
            )

        return review(
            "The relationship between the mechanical failure "
            "and any collision needs clarification.",
            basic_refs,
        )

    if incident_type != "collision":
        return review(
            "Automatic rules for this incident type are "
            "not implemented in this prototype.",
            basic_refs,
        )

    try:
        incident_date = date.fromisoformat(
            attrs("ev-form-incident-date")["incident_date"]
        )
        start = date.fromisoformat(
            policy["effective_from"]
        )
        end = date.fromisoformat(
            policy["effective_to"]
        )
    except (KeyError, TypeError, ValueError):
        return review(
            "Valid incident and policy effective dates "
            "are required.",
            basic_refs,
        )

    if not start <= incident_date <= end:
        return finish(
            "not_covered",
            "automatic",
            "The collision occurred outside the policy "
            "effective dates.",
            basic_refs,
            ("C-01",),
        )

    if "collision_damage" not in policy["coverage"]:
        return finish(
            "not_covered",
            "automatic",
            "The verified policy record does not include "
            "collision_damage coverage.",
            basic_refs,
        )

    photos = [
        item
        for item in evidence.values()
        if item["source_type"] == "image"
        and item.get("attributes", {}).get("method")
        == "svg-vector-analysis"
        and item["attributes"].get("usable") is True
        and item["attributes"].get("damage_detected") is True
    ]

    estimates = [
        item
        for item in evidence.values()
        if item["evidence_id"] == "ev-pdf-estimate-amount"
        or item["evidence_id"].startswith(
            "ev-pdf-estimate-amount-"
        )
    ]

    if not photos or len(estimates) != 1:
        return review(
            "Automatic acceptance needs supported damage "
            "evidence and one unambiguous repair estimate.",
            basic_refs,
        )

    try:
        estimate = _money(
            estimates[0]["attributes"]["amount_eur"]
        )
        deductible = _money(
            policy["deductible_eur"]
        )
    except (KeyError, TypeError, ValueError):
        return review(
            "A valid extracted repair total and policy "
            "deductible are required.",
            basic_refs,
        )

    amount = max(
        Decimal("0.00"),
        estimate - deductible,
    )

    refs = [
        *basic_refs,
        estimates[0]["evidence_id"],
        *(item["evidence_id"] for item in photos),
    ]

    return finish(
        "covered",
        "automatic",
        (
            "The collision meets the supported policy checks. "
            f"Eligible amount: {estimate:.2f} EUR repair estimate "
            f"minus {deductible:.2f} EUR deductible "
            f"= {amount:.2f} EUR (minimum zero)."
        ),
        refs,
        ("C-01", "C-05"),
        amount,
    )


def process_claim(
    raw_claim,
    base_dir,
    *,
    allowed_root=None,
    history=None,
):
    """Return the enriched EvidenceStore and a cited decision."""
    started = time.perf_counter()

    try:
        store = build_evidence_store(
            raw_claim,
            base_dir,
            allowed_root=allowed_root,
            history=history,
        )

        _validate(store)

        if any(
            item["evidence_id"]
            in {
                "ev-workflow-assessment",
                "ev-policy-record",
            }
            or item["evidence_id"].startswith("ev-contract-")
            for item in store["evidences"]
        ):
            raise ValueError(
                "Intake output contains reserved workflow "
                "evidence IDs."
            )

    except Exception as exc:
        store = _failed_store(
            raw_claim,
            f"Intake rejected: {type(exc).__name__}: {exc}",
        )

    try:
        _add_policy_evidence(store)
    except Exception as exc:
        _error(
            store,
            "policy_unavailable",
            f"Policy lookup failed: {type(exc).__name__}: {exc}",
        )

    try:
        _add_assessment(store)
        decision = decide_from_evidence(store)
    except Exception as exc:
        store = _failed_store(
            raw_claim,
            f"Decision rejected: {type(exc).__name__}: {exc}",
        )
        _add_assessment(store)
        decision = decide_from_evidence(store)

    store["processing"]["workflow_latency_ms"] = round(
        (time.perf_counter() - started) * 1000,
        2,
    )

    return {
        "evidence_store": store,
        "decision": decision,
    }