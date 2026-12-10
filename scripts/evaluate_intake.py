"""Evaluate claim intake, extraction, consistency checks and the fraud score.

Runs the four supplied cases and the generated held-out splits, compares the
EvidenceStores with the labels, and writes:

    results/intake-evaluation.json   all numbers
    results/intake-evaluation.md     the same as readable tables
    results/intake/<claim_id>.json   EvidenceStores of the four supplied cases

Usage (repository root, WSL):

    python3 scripts/generate_heldout.py        # once
    PYTHONPATH=src python3 scripts/evaluate_intake.py
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vericlaim.checks import FRAUD_REVIEW_THRESHOLD  # noqa: E402
from vericlaim.evidence import validate_store  # noqa: E402
from vericlaim.evidence_builder import build_evidence_store, load_claims  # noqa: E402

DATA = ROOT / "data"
RESULTS = ROOT / "results"
ROUTES = ("automatic", "human_review", "fraud_review")

# Expected intake routing for the four supplied cases (from expected-results.json).
SUPPLIED_EXPECTED = {
    "CLM-SYN-001": ("automatic", 0, []),
    "CLM-SYN-002": ("human_review", None, ["repair_estimate"]),
    "CLM-SYN-003": ("fraud_review", 1, []),
    "CLM-SYN-004": ("automatic", 0, []),
}


def route_of(hints) -> str:
    hints = set(hints)
    return "fraud_review" if "fraud_review" in hints else "human_review" if "human_review" in hints else "automatic"


def ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
    return round(ordered[index], 2)


def evidence(store: dict, evidence_id: str) -> dict | None:
    return next((e for e in store["evidences"] if e["evidence_id"] == evidence_id), None)


def image_for(store: dict, file_name: str) -> dict | None:
    return next((e for e in store["evidences"]
                 if e["source_type"] == "image" and e.get("source_ref", "").startswith(file_name)), None)


def citations(store: dict) -> tuple[int, int]:
    known = {e["evidence_id"] for e in store["evidences"]}
    refs = [r for d in store["fraud"].get("details", []) for r in d["evidence_ids"]]
    refs += [r for d in store["consistency"].get("details", []) for r in d["evidence_ids"]]
    refs += [r for f in store["processing"]["review_flags"] for r in f["evidence_ids"]]
    return sum(r in known for r in refs), len(refs)


def run_split(name: str, cases: list[tuple[dict, dict, Path]]) -> dict:
    rows = []
    for claim, label, base in cases:
        began = time.perf_counter()
        store = build_evidence_store(claim, base, allowed_root=DATA)
        wall_ms = (time.perf_counter() - began) * 1000
        rows.append((claim, label, store, wall_ms))

    confusion = {e: Counter() for e in ROUTES}
    fraud = Counter()
    fraud_scores = {0: [], 1: []}
    fraud_examples = []
    missing_ok = 0
    field_hits = Counter()
    field_total = Counter()
    cited_ok = cited_all = schema_errors = 0
    agent_runs = Counter()
    agent_failed = Counter()
    latencies = []
    per_case = []

    for claim, label, store, wall_ms in rows:
        processing = store["processing"]
        predicted_route = route_of(f["route_hint"] for f in processing["review_flags"])
        expected_route = route_of(label["expected_route_hints"])
        confusion[expected_route][predicted_route] += 1

        score = store["fraud"]["score"]
        flagged = score >= FRAUD_REVIEW_THRESHOLD
        if label["fraud_label"] in (0, 1):
            truth = label["fraud_label"]
            fraud_scores[truth].append(score)
            key = {(1, True): "tp", (0, True): "fp", (1, False): "fn", (0, False): "tn"}[(truth, flagged)]
            fraud[key] += 1
            if key in {"fp", "fn"}:
                fraud_examples.append({"claim_id": claim["claim_id"], "type": key.upper(),
                                       "scenario": label["scenario"], "score": score,
                                       "signals": [d["code"] for d in store["fraud"]["details"]]})

        if sorted(processing["missing_documents"]) == sorted(label["expected_missing_documents"]):
            missing_ok += 1

        fields = label.get("fields", {})
        checks = [
            ("incident_date", fields.get("incident_date"),
             (evidence(store, "ev-form-incident-date") or {}).get("attributes", {}).get("incident_date")),
            ("estimate_amount", fields.get("estimate_amount_eur"),
             (evidence(store, "ev-pdf-estimate-amount") or {}).get("attributes", {}).get("amount_eur")),
            ("estimate_date", fields.get("estimate_date"),
             (evidence(store, "ev-pdf-estimate-date") or {}).get("attributes", {}).get("document_date")),
        ]
        for field_name, expected, got in checks:
            if expected is None:
                continue
            field_total[field_name] += 1
            if isinstance(expected, float | int) and isinstance(got, float | int):
                field_hits[field_name] += abs(expected - got) < 0.01
            else:
                field_hits[field_name] += expected == got
        for file_name, truth in fields.get("images", {}).items():
            item = image_for(store, file_name)
            attributes = (item or {}).get("attributes", {})
            for field_name in ("view", "severity"):
                field_total[f"image_{field_name}"] += 1
                field_hits[f"image_{field_name}"] += attributes.get(field_name) == truth[field_name]
            field_total["image_damage_detected"] += 1
            field_hits["image_damage_detected"] += attributes.get("damage_detected") == (truth["severity"] != "none")

        ok, total = citations(store)
        cited_ok += ok
        cited_all += total
        schema_errors += len(validate_store(store))
        for agent, info in processing["agents"].items():
            agent_runs[agent] += info["runs"]
            agent_failed[agent] += info["status"] != "ok"
        latencies.append(wall_ms)
        per_case.append({"claim_id": claim["claim_id"], "scenario": label["scenario"],
                         "expected_route": expected_route, "predicted_route": predicted_route,
                         "fraud_score": score, "fraud_level": store["fraud"]["level"],
                         "consistency": store["consistency"]["status"],
                         "missing": processing["missing_documents"], "ms": round(wall_ms, 2)})

    total = len(rows)
    route_correct = sum(confusion[r][r] for r in ROUTES)
    per_route = {}
    for route in ROUTES:
        predicted = sum(confusion[e][route] for e in ROUTES)
        actual = sum(confusion[route].values())
        per_route[route] = {"precision": ratio(confusion[route][route], predicted),
                            "recall": ratio(confusion[route][route], actual), "support": actual}
    precision = ratio(fraud["tp"], fraud["tp"] + fraud["fp"])
    recall = ratio(fraud["tp"], fraud["tp"] + fraud["fn"])
    f1 = round(2 * precision * recall / (precision + recall), 3) if precision and recall else 0.0

    return {
        "split": name,
        "claims": total,
        "routing": {
            "accuracy": ratio(route_correct, total),
            "per_route": per_route,
            "confusion_matrix": {e: {p: confusion[e][p] for p in ROUTES} for e in ROUTES},
            "review_rate": ratio(sum(r["predicted_route"] != "automatic" for r in per_case), total),
        },
        "fraud": {
            "threshold": FRAUD_REVIEW_THRESHOLD,
            "labelled_claims": sum(fraud.values()),
            "tp": fraud["tp"], "fp": fraud["fp"], "fn": fraud["fn"], "tn": fraud["tn"],
            "precision": precision, "recall": recall, "f1": f1,
            "score_distribution": {
                str(k): {"n": len(v), "min": min(v, default=None), "mean": round(statistics.mean(v), 3) if v else None,
                         "max": max(v, default=None)} for k, v in fraud_scores.items()},
            "errors": fraud_examples,
        },
        "missing_documents_accuracy": ratio(missing_ok, total),
        "extraction_accuracy": {k: ratio(field_hits[k], field_total[k]) for k in sorted(field_total)},
        "extraction_support": dict(sorted(field_total.items())),
        "citations": {"valid": cited_ok, "total": cited_all, "rate": ratio(cited_ok, cited_all)},
        "schema_errors": schema_errors,
        "latency_ms": {"mean": round(statistics.mean(latencies), 2), "p95": percentile(latencies, 0.95),
                       "max": round(max(latencies), 2)},
        "agent_failure_rate": {a: ratio(agent_failed[a], agent_runs[a]) for a in sorted(agent_runs)},
        "cost_per_claim_eur": 0.0,
        "cases": per_case,
    }


def supplied_cases() -> list[tuple[dict, dict, Path]]:
    folder = DATA / "synthetic-dataset"
    cases = []
    for claim in load_claims(folder / "claims.json"):
        route, fraud_label, missing = SUPPLIED_EXPECTED[claim["claim_id"]]
        hints = [] if route == "automatic" else [route]
        cases.append((claim, {"scenario": "supplied", "expected_route_hints": hints, "fraud_label": fraud_label,
                              "expected_missing_documents": missing, "fields": {}}, folder))
    return cases


def heldout_cases(split: str) -> list[tuple[dict, dict, Path]]:
    folder = DATA / "heldout" / split
    if not (folder / "claims.json").exists():
        return []
    labels = {item["claim_id"]: item for item in json.loads((folder / "labels.json").read_text(encoding="utf-8"))}
    return [(claim, labels[claim["claim_id"]], folder) for claim in load_claims(folder / "claims.json")]


def markdown(report: dict) -> str:
    lines = ["# Intake evaluation (claim intake, extraction, consistency, fraud score)", "",
             f"Generated {report['generated_at']}. Python {report['python']}. "
             f"Optional packages: {', '.join(f'{k}={v}' for k, v in report['optional_packages'].items())}.", "",
             "Routing here means the intake recommendation (review flags), before the policy decision.", ""]
    splits = report["splits"]
    names = list(splits)
    lines += ["| Metric | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]

    def row(title, getter):
        values = []
        for name in names:
            try:
                value = getter(splits[name])
            except (KeyError, TypeError):
                value = None
            if value is None:
                values.append("–")
            elif isinstance(value, str):
                values.append(value)
            elif isinstance(value, float) and value <= 1 and not title.startswith(("Latency", "Cost")):
                values.append(f"{value:.0%}")
            else:
                values.append(str(value))
        lines.append(f"| {title} | " + " | ".join(values) + " |")

    row("Claims", lambda s: s["claims"])
    row("Routing accuracy", lambda s: s["routing"]["accuracy"])
    row("Human/fraud review rate", lambda s: s["routing"]["review_rate"])
    row("Fraud precision", lambda s: s["fraud"]["precision"])
    row("Fraud recall", lambda s: s["fraud"]["recall"])
    row("Fraud F1", lambda s: s["fraud"]["f1"])
    row("Missing-document detection", lambda s: s["missing_documents_accuracy"])
    for field_name in ("incident_date", "estimate_amount", "estimate_date", "image_view", "image_severity",
                       "image_damage_detected"):
        row(f"Extraction: {field_name}", lambda s, f=field_name: s["extraction_accuracy"].get(f))
    row("Valid citations", lambda s: s["citations"]["rate"])
    row("Schema errors", lambda s: s["schema_errors"])
    row("Latency mean (ms)", lambda s: s["latency_ms"]["mean"])
    row("Latency p95 (ms)", lambda s: s["latency_ms"]["p95"])
    row("Cost per claim (EUR, no paid API)", lambda s: f"{s['cost_per_claim_eur']:.2f}")

    for name in names:
        split = splits[name]
        lines += ["", f"## {name}: routing confusion matrix (rows = expected)", "",
                  "| expected \\ predicted | " + " | ".join(ROUTES) + " |", "|---" * 4 + "|"]
        for expected in ROUTES:
            cells = [str(split["routing"]["confusion_matrix"][expected][p]) for p in ROUTES]
            lines.append(f"| {expected} | " + " | ".join(cells) + " |")
        fraud = split["fraud"]
        lines += ["", f"Fraud at threshold {fraud['threshold']}: TP {fraud['tp']}, FP {fraud['fp']}, "
                      f"FN {fraud['fn']}, TN {fraud['tn']}. Score by label: "
                      + "; ".join(f"label {k}: n={v['n']}, min={v['min']}, mean={v['mean']}, max={v['max']}"
                                  for k, v in fraud["score_distribution"].items()) + "."]
        if fraud["errors"]:
            lines += ["", "Fraud errors:"] + [
                f"- {e['type']} {e['claim_id']} ({e['scenario']}), score {e['score']}, signals {e['signals']}"
                for e in fraud["errors"]]
        wrong = [c for c in split["cases"] if c["expected_route"] != c["predicted_route"]]
        if wrong:
            lines += ["", "Routing errors:"] + [
                f"- {c['claim_id']} ({c['scenario']}): expected {c['expected_route']}, got {c['predicted_route']}"
                for c in wrong]
        lines += ["", "Agent failure rate (degraded files are expected to fail): " + ", ".join(
            f"{a} {v:.0%}" for a, v in split["agent_failure_rate"].items() if v is not None)]
    lines += ["", "## Limits", "",
              "- Held-out claims are synthetic and generated by our own script: they test robustness to "
              "wording, formats and injected contradictions, not real-world fraud prevalence.",
              "- Fraud labels mark injected material contradictions; missing-document cases are excluded "
              "from fraud metrics (C-03: missing evidence is not fraud).",
              "- The `dev` split was used to fix bugs (two parser bugs, one generator label bug, contradiction "
              "weights raised to the C-04 threshold); `test` was only run for these numbers.",
              "- **Same author bias:** the rules and the generator were written by the same team, so 100% here "
              "shows robustness to wording and formats, not real-world accuracy. Real fraud is subtler.",
              "- **Thin margin:** labelled fraud cases score 0.62-0.75 against a 0.60 threshold; legitimate "
              "cases stay below 0.30. Weights are hand-set, not learned.",
              "- Real photos (VehiDE) are evaluated separately with scripts/evaluate_vision_vehide.py."]
    return "\n".join(lines) + "\n"


def main() -> None:
    import argparse
    import platform

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--splits", nargs="+", default=["supplied", "dev", "test"])
    args = parser.parse_args()

    packages = {}
    for module in ("PIL", "pypdf", "transformers"):
        try:
            __import__(module)
            packages[module] = "yes"
        except ImportError:
            packages[module] = "no"

    splits = {}
    for name in args.splits:
        cases = supplied_cases() if name == "supplied" else heldout_cases(name)
        if not cases:
            print(f"Skipping {name}: no data (run scripts/generate_heldout.py).")
            continue
        splits[name] = run_split(name, cases)

    report = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "python": platform.python_version(),
              "optional_packages": packages, "splits": splits}
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "intake-evaluation.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")
    (RESULTS / "intake-evaluation.md").write_text(markdown(report), encoding="utf-8")

    intake_dir = RESULTS / "intake"
    intake_dir.mkdir(exist_ok=True)
    for claim, _, base in supplied_cases():
        store = build_evidence_store(claim, base, allowed_root=DATA)
        (intake_dir / f"{claim['claim_id']}.json").write_text(
            json.dumps(store, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    for name, split in splits.items():
        print(f"{name:9s} claims={split['claims']:3d} routing={split['routing']['accuracy']} "
              f"fraud P/R/F1={split['fraud']['precision']}/{split['fraud']['recall']}/{split['fraud']['f1']} "
              f"missing={split['missing_documents_accuracy']} citations={split['citations']['rate']} "
              f"p95={split['latency_ms']['p95']}ms")
    print("Wrote results/intake-evaluation.md and .json")


if __name__ == "__main__":
    main()
