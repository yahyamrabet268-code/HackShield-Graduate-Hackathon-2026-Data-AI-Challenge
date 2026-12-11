"""Consistency audit and explainable fraud-risk score.

Both functions read ONLY the collected evidence, never the raw files.

Fraud score = 1 - (1 - BASE) * product(1 - weight) over the signals found
("noisy-OR"): every signal adds risk, no single signal reaches 1, and the
result is always explainable as a list of weighted, cited reasons.
A high score routes the claim to fraud review; it never proves fraud (C-04).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from .evidence import Evidence, EvidenceCollector, FraudSignal, Issue, ReviewFlag
from .extractors import plain


BASE_RISK = 0.05
LOW_THRESHOLD = 0.30
FRAUD_REVIEW_THRESHOLD = 0.60
HIGH_AMOUNT_EUR = 5000
LATE_DECLARATION_DAYS = 30

# One material contradiction alone reaches the review threshold (C-04).
WEIGHTS = {
    "amount_mismatch": 0.60,
    "amount_difference": 0.15,
    "estimate_predates_incident": 0.60,
    "declared_before_incident": 0.60,
    "severity_mismatch": 0.20,
    "declared_damage_not_visible": 0.15,
    "estimate_zone_mismatch": 0.15,
    "late_declaration": 0.15,
    "vague_circumstances": 0.10,
    "high_amount": 0.10,
    "estimate_unrelated": 0.05,
    "document_injection": 0.30,
    "document_reused": 0.35,
    "photo_predates_incident": 0.60,
    "photo_edited": 0.20,
}

_AREA_WORDS = {
    "left": ("left", "gauche"),
    "right": ("right", "droite", "droit"),
    "front": ("front", "avant", "frontal", "face", "hood", "capot", "windshield", "brise",
              "headlight", "grille", "calandre"),
    "rear": ("rear", "arriere", "back", "behind", "trunk", "coffre", "tailgate", "hayon"),
    "side": ("lateral", "side", "cote", "portiere", "door"),
}
_BODYWORK = ("aile", "portiere", "porte", "pare-chocs", "carrosserie", "capot", "coffre",
             "retroviseur", "door", "bumper", "fender", "panel", "bodywork", "hood")
_MECHANICAL = ("moteur", "engine", "boite", "gearbox", "embrayage", "clutch", "transmission",
               "courroie", "belt", "turbo", "injecteur", "injector", "radiator", "radiateur")
_SEVERE_WORDS = ("major", "severe", "heavy", "serious", "important", "grave", "lourd",
                 "totale", "total loss", "destroyed", "detruit")
_VAGUE_WORDS = ("alleged", "overnight", "unknown", "inconnu", "during the night", "pendant la nuit",
                "no witness", "sans temoin", "not sure", "pas sur")
_SEVERITY_RANK = {"none": 0, "minor": 1, "moderate": 2, "severe": 3}


@dataclass
class CheckResult:
    issues: list[Issue] = field(default_factory=list)
    signals: list[FraudSignal] = field(default_factory=list)
    flags: list[ReviewFlag] = field(default_factory=list)
    missing_documents: list[str] = field(default_factory=list)


def areas(text: str) -> set[str]:
    """Car areas named in a text, matched on whole words (so 'inside' is not 'side')."""
    tokens = set(re.findall(r"[a-z]+", plain(text)))
    found = {name for name, words in _AREA_WORDS.items() if tokens & set(words)}
    if found & {"left", "right"}:
        found.add("side")
    return found


def _view_areas(view: str) -> set[str]:
    return {"left-side": {"left", "side"}, "right-side": {"right", "side"}, "side": {"side"},
            "front": {"front"}, "rear": {"rear"}}.get(view, set())


def _attr(store: EvidenceCollector, evidence_id: str, key: str):
    item = store.get(evidence_id)
    return item.attributes.get(key) if item else None


def _as_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def run_checks(store: EvidenceCollector, *, intake_blocking: bool = False) -> CheckResult:
    """Find missing documents and contradictions; collect fraud signals.

    May add ``ev-form-missing-*`` evidence so that review decisions can cite
    the absence of a document.
    """
    result = CheckResult()

    def issue(code: str, severity: str, message: str, ids: list[str]) -> None:
        result.issues.append(Issue(code, severity, message, ids))

    def signal(code: str, description: str, ids: list[str]) -> None:
        result.signals.append(FraudSignal(code, WEIGHTS[code], description, ids))

    incident_type = _attr(store, "ev-form-incident-type", "incident_type") or "other"
    incident_date = _as_date(_attr(store, "ev-form-incident-date", "incident_date"))
    declared_amount = _attr(store, "ev-form-estimated-amount", "amount_eur")
    description = _attr(store, "ev-form-description", "description") or ""

    estimate_amount = _attr(store, "ev-pdf-estimate-amount", "amount_eur")
    estimate_date = _as_date(_attr(store, "ev-pdf-estimate-date", "document_date"))
    estimate_zone = _attr(store, "ev-pdf-estimate-zone", "zone") or ""
    estimate_present = any(e.evidence_id.startswith("ev-pdf-estimate") for e in store.all())

    images = store.by_source("image")
    usable_images = [e for e in images if e.attributes.get("usable")]
    assessed = [e for e in usable_images if e.attributes.get("severity") in _SEVERITY_RANK]

    # ---- 1. Missing or unusable evidence (C-03: review, never fraud) ----
    def missing(code: str, what: str, statement: str) -> None:
        evidence_id = store.add(Evidence(
            f"ev-form-missing-{code}", "form", statement, 1.0,
            "claim.json#/attachments", {"missing": what}))
        result.missing_documents.append(what)
        issue(f"missing_{what}", "medium", statement, [evidence_id])
        result.flags.append(ReviewFlag(
            f"missing_{what}", "human_review",
            f"{statement} Missing evidence does not prove fraud; a person must review the claim.",
            [evidence_id], "C-03"))

    if not description:
        missing("description", "description", "The claim has no description of the incident.")
    if not estimate_present:
        missing("repair-estimate", "repair_estimate", "No repair estimate was provided.")
    elif estimate_amount is None:
        missing("estimate-amount", "repair_estimate_amount", "The repair estimate has no readable total amount.")
    if incident_type == "collision" and not usable_images:
        if images:
            missing("usable-photo", "usable_damage_photo", "No damage photo is usable (poor quality).")
        else:
            missing("damage-photo", "damage_photo", "No damage photo was provided.")

    # ---- 2. Is the estimate about this incident? ----
    estimate_relevant = True
    if estimate_zone and incident_type == "mechanical_failure":
        zone_text = plain(estimate_zone)
        if any(w in zone_text for w in _BODYWORK) and not any(w in zone_text for w in _MECHANICAL):
            estimate_relevant = False
            ids = ["ev-form-incident-type", "ev-pdf-estimate-zone"]
            message = ("The repair estimate describes bodywork, not mechanical parts; "
                       "it cannot be used to check this mechanical-failure claim.")
            issue("estimate_unrelated", "low", message, ids)
            signal("estimate_unrelated", message, ids)

    # ---- 3. Amount and date contradictions ----
    if estimate_relevant and declared_amount and estimate_amount:
        ratio = max(declared_amount, estimate_amount) / max(min(declared_amount, estimate_amount), 1)
        ids = ["ev-form-estimated-amount", "ev-pdf-estimate-amount"]
        message = (f"Declared amount {declared_amount:g} EUR vs repair estimate "
                   f"{estimate_amount:g} EUR (x{ratio:.1f}).")
        if ratio > 1.5:
            issue("amount_mismatch", "high", message, ids)
            signal("amount_mismatch", message, ids)
        elif ratio > 1.15:
            issue("amount_difference", "medium", message, ids)
            signal("amount_difference", message, ids)

    if estimate_relevant and estimate_date and incident_date and estimate_date < incident_date:
        ids = ["ev-pdf-estimate-date", "ev-form-incident-date"]
        message = (f"The repair estimate ({estimate_date}) is dated before the "
                   f"declared incident ({incident_date}).")
        issue("estimate_predates_incident", "high", message, ids)
        signal("estimate_predates_incident", message, ids)

    declared_at = _attr(store, "ev-form-declared-at", "declared_at")
    if declared_at and incident_date:
        declared_day = datetime.fromisoformat(declared_at).date()
        ids = ["ev-form-declared-at", "ev-form-incident-date"]
        if declared_day < incident_date:
            message = f"The claim was declared ({declared_day}) before the incident date ({incident_date})."
            issue("declared_before_incident", "high", message, ids)
            signal("declared_before_incident", message, ids)
        elif (declared_day - incident_date).days > LATE_DECLARATION_DAYS:
            days = (declared_day - incident_date).days
            signal("late_declaration", f"The claim was declared {days} days after the incident.", ids)

    # ---- 4. Description vs photos vs estimate ----
    described = areas(description)
    damaged = [e for e in assessed if e.attributes.get("damage_detected")]
    clear = [e for e in assessed if not e.attributes.get("damage_detected")]
    damaged_areas = set().union(*(_view_areas(e.attributes.get("view", "")) for e in damaged)) if damaged else set()

    if described and assessed and not (described & damaged_areas):
        clear_match = [e for e in clear if _view_areas(e.attributes.get("view", "")) & described]
        if clear_match:
            ids = ["ev-form-description"] + [e.evidence_id for e in clear_match]
            message = (f"The customer describes damage on {', '.join(sorted(described))}, "
                       "but the photo of that area shows no notable damage.")
            issue("declared_damage_not_visible", "medium", message, ids)
            signal("declared_damage_not_visible", message, ids)

    severity_assessed = [
        e for e in assessed
        if e.attributes.get("severity_basis") != "heuristic_from_damage_type_not_measured"
    ]
    if description and severity_assessed and any(w in plain(description) for w in _SEVERE_WORDS):
        worst = max(severity_assessed, key=lambda e: _SEVERITY_RANK[e.attributes["severity"]])
        if _SEVERITY_RANK[worst.attributes["severity"]] < _SEVERITY_RANK["severe"]:
            ids = ["ev-form-description", worst.evidence_id]
            message = (f"The description reports major damage, but the photos show at most "
                       f"{worst.attributes['severity']} damage.")
            issue("severity_mismatch", "medium", message, ids)
            signal("severity_mismatch", message, ids)

    if estimate_relevant and estimate_zone and damaged_areas:
        zone_areas = areas(estimate_zone)
        if zone_areas and not (zone_areas & damaged_areas):
            ids = ["ev-pdf-estimate-zone"] + [e.evidence_id for e in damaged]
            message = f"The estimate covers '{estimate_zone}', which does not match the damaged area in the photos."
            issue("estimate_zone_mismatch", "medium", message, ids)
            signal("estimate_zone_mismatch", message, ids)

    # ---- 5. Photo metadata (EXIF) ----
    for item in images:
        taken = _as_date(item.attributes.get("exif_taken_at"))
        if taken and incident_date and taken < incident_date:
            ids = [item.evidence_id, "ev-form-incident-date"]
            message = f"The photo was taken on {taken}, before the declared incident ({incident_date})."
            issue("photo_predates_incident", "high", message, ids)
            signal("photo_predates_incident", message, ids)
        if item.attributes.get("edited_with_software"):
            message = f"The photo was saved by editing software ({item.attributes.get('exif_software')})."
            issue("photo_edited", "low", message, [item.evidence_id])
            signal("photo_edited", message, [item.evidence_id])

    # ---- 6. Document integrity ----
    for item in store.all():
        if item.attributes.get("injection_detected"):
            message = ("A document contains instructions addressed to an automated system. "
                       "They were ignored; a person must check the document.")
            issue("document_injection", "medium", message, [item.evidence_id])
            signal("document_injection", message, [item.evidence_id])
            result.flags.append(ReviewFlag("document_injection", "human_review", message, [item.evidence_id]))
        if item.attributes.get("reused_in_claims"):
            others = ", ".join(item.attributes["reused_in_claims"])
            message = f"The file {item.attributes.get('file')} was already submitted with claim(s) {others}."
            issue("document_reused", "medium", message, [item.evidence_id])
            signal("document_reused", message, [item.evidence_id])

    # ---- 7. Weak signals from the form ----
    if description and any(w in plain(description) for w in _VAGUE_WORDS):
        signal("vague_circumstances", "The circumstances are vague (time, place or witnesses unclear).",
               ["ev-form-description"])
    if declared_amount and declared_amount > HIGH_AMOUNT_EUR:
        signal("high_amount", f"The declared amount ({declared_amount:g} EUR) is above {HIGH_AMOUNT_EUR} EUR.",
               ["ev-form-estimated-amount"])

    if intake_blocking:
        result.flags.append(ReviewFlag(
            "invalid_input", "human_review", "The claim form is incomplete or invalid.", [], "C-03"))
    return result


def fraud_assessment(result: CheckResult, *, intake_blocking: bool = False) -> dict:
    """Combine the signals into a score, a level and a review flag."""
    remaining = 1 - BASE_RISK
    for item in result.signals:
        remaining *= 1 - item.weight
    score = round(1 - remaining, 2)

    if intake_blocking or result.missing_documents:
        level = "unknown"
    elif score >= FRAUD_REVIEW_THRESHOLD:
        level = "high"
    elif score >= LOW_THRESHOLD:
        level = "medium"
    else:
        level = "low"

    contradictions = [i for i in result.issues if i.severity == "high"]
    if score >= FRAUD_REVIEW_THRESHOLD or contradictions:
        cited = sorted({ref for s in result.signals for ref in s.evidence_ids})
        result.flags.append(ReviewFlag(
            "fraud_risk", "fraud_review",
            "Material contradictions or a high fraud-risk score require a fraud review. "
            "This is a risk indicator, not proof of fraud.",
            cited, "C-04"))
    elif level == "medium":
        result.flags.append(ReviewFlag(
            "fraud_risk_medium", "human_review",
            "Some fraud signals were found; a person should check the claim.",
            sorted({ref for s in result.signals for ref in s.evidence_ids})))

    signals = sorted(result.signals, key=lambda s: -s.weight)
    return {
        "score": score,
        "level": level,
        "signals": [
            f"{s.description} (+{s.weight:.2f}) [{', '.join(s.evidence_ids)}]" for s in signals
        ] or ["No fraud signal detected in the available evidence."],
        "details": [s.to_dict() for s in signals],
        "method": "rule-based noisy-OR",
        "base_risk": BASE_RISK,
        "review_threshold": FRAUD_REVIEW_THRESHOLD,
        "disclaimer": "A fraud-risk score is not proof of fraud (clause C-04).",
    }


def consistency_assessment(result: CheckResult) -> dict:
    severities = {i.severity for i in result.issues}
    if "high" in severities:
        status = "inconsistent"
    elif "medium" in severities or result.missing_documents:
        status = "ambiguous"
    else:
        status = "consistent"
    return {
        "status": status,
        "issues": [f"{i.message} [{', '.join(i.evidence_ids)}]" for i in result.issues],
        "details": [i.to_dict() for i in result.issues],
    }
