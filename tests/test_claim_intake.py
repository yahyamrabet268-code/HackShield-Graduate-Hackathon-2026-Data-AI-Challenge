"""Tests for claim intake, extraction, consistency checks and the fraud score."""

import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from vericlaim.evidence import validate_store
from vericlaim.evidence_builder import build_evidence_store, load_claims


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SYNTHETIC = DATA / "synthetic-dataset"
SAMPLE = DATA / "sample-claim"


def synthetic_claims() -> dict:
    return {claim["claim_id"]: claim for claim in load_claims(SYNTHETIC / "claims.json")}


def build(claim, base_dir=SYNTHETIC, allowed_root=DATA):
    return build_evidence_store(claim, base_dir, allowed_root=allowed_root)


def ids(store) -> set:
    return {item["evidence_id"] for item in store["evidences"]}


def routes(store) -> set:
    return {flag["route_hint"] for flag in store["processing"]["review_flags"]}


def clauses(store) -> set:
    return {flag["clause_hint"] for flag in store["processing"]["review_flags"]}


class SyntheticCaseTests(unittest.TestCase):
    """The four required cases from data/synthetic-dataset."""

    @classmethod
    def setUpClass(cls):
        cls.stores = {cid: build(claim) for cid, claim in synthetic_claims().items()}

    def test_every_store_is_valid_against_the_contract(self):
        for claim_id, store in self.stores.items():
            with self.subTest(claim_id=claim_id):
                self.assertEqual(validate_store(store), [])
                self.assertNotEqual(store["processing"]["status"], "schema_invalid")

    def test_syn_001_complete_low_risk_no_review(self):
        store = self.stores["CLM-SYN-001"]
        self.assertTrue({"ev-form-incident-date", "ev-pdf-estimate-amount",
                         "ev-image-left-side-damage"} <= ids(store))
        self.assertEqual(store["fraud"]["level"], "low")
        self.assertEqual(store["consistency"]["status"], "consistent")
        self.assertEqual(store["processing"]["review_flags"], [])

    def test_syn_002_missing_estimate_goes_to_human_review_not_fraud(self):
        store = self.stores["CLM-SYN-002"]
        self.assertIn("repair_estimate", store["processing"]["missing_documents"])
        self.assertIn("ev-form-missing-repair-estimate", ids(store))
        self.assertEqual(routes(store), {"human_review"})
        self.assertIn("C-03", clauses(store))
        self.assertEqual(store["fraud"]["level"], "unknown")

    def test_syn_003_contradictions_go_to_fraud_review(self):
        store = self.stores["CLM-SYN-003"]
        codes = {d["code"] for d in store["fraud"]["details"]}
        self.assertTrue({"amount_mismatch", "estimate_predates_incident"} <= codes)
        self.assertEqual(store["fraud"]["level"], "high")
        self.assertGreaterEqual(store["fraud"]["score"], 0.6)
        self.assertEqual(store["consistency"]["status"], "inconsistent")
        self.assertIn("fraud_review", routes(store))
        self.assertIn("C-04", clauses(store))
        self.assertIn("not proof", store["fraud"]["disclaimer"])

    def test_syn_004_low_risk_and_no_review_flag(self):
        store = self.stores["CLM-SYN-004"]
        self.assertEqual(store["fraud"]["level"], "low")
        self.assertEqual(store["processing"]["review_flags"], [])
        self.assertEqual(store["processing"]["incident_type"], "mechanical_failure")

    def test_every_signal_and_issue_cites_existing_evidence(self):
        for claim_id, store in self.stores.items():
            known = ids(store)
            cited = [ref for d in store["fraud"]["details"] for ref in d["evidence_ids"]]
            cited += [ref for d in store["consistency"]["details"] for ref in d["evidence_ids"]]
            with self.subTest(claim_id=claim_id):
                self.assertTrue(set(cited) <= known)


class SampleClaimTests(unittest.TestCase):
    def test_sample_claim_produces_the_expected_evidence_ids(self):
        store = build(load_claims(SAMPLE / "claim.json")[0], SAMPLE)
        expected = json.loads((SAMPLE / "expected-evidence-store.json").read_text(encoding="utf-8"))
        claim_side = {e["evidence_id"] for e in expected["evidences"] if e["source_type"] != "contract"}
        self.assertTrue(claim_side <= ids(store), claim_side - ids(store))
        self.assertEqual(store["fraud"]["level"], "low")
        self.assertEqual(store["consistency"]["status"], "consistent")

    def test_image_analysis_finds_moderate_left_door_damage(self):
        store = build(load_claims(SAMPLE / "claim.json")[0], SAMPLE)
        item = next(e for e in store["evidences"] if e["evidence_id"] == "ev-image-left-side-damage")
        self.assertEqual(item["attributes"]["severity"], "moderate")
        self.assertEqual(item["attributes"]["view"], "left-side")
        clear = next(e for e in store["evidences"] if e["evidence_id"] == "ev-image-rear-view-clear")
        self.assertFalse(clear["attributes"]["damage_detected"])


class PerturbationTests(unittest.TestCase):
    """Degraded inputs: the system must explain the problem and keep going."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        for name in ("damage-left-side.svg", "repair-estimate.txt"):
            shutil.copy(SAMPLE / name, self.dir / name)
        self.claim = copy.deepcopy(synthetic_claims()["CLM-SYN-001"])
        self.claim["attachments"] = ["damage-left-side.svg", "repair-estimate.txt"]

    def run_claim(self):
        store = build_evidence_store(self.claim, self.dir)
        self.assertEqual(validate_store(store), [])
        return store

    def test_deleted_attachment_is_reported_and_routed_to_review(self):
        (self.dir / "repair-estimate.txt").unlink()
        store = self.run_claim()
        self.assertIn("Attachment not found", json.dumps(store["processing"]["errors"]))
        self.assertIn("human_review", routes(store))

    def test_changed_incident_date_creates_a_contradiction(self):
        self.claim["incident"]["date"] = "2026-11-30"
        store = self.run_claim()
        codes = {d["code"] for d in store["consistency"]["details"]}
        self.assertIn("estimate_predates_incident", codes)
        self.assertIn("fraud_review", routes(store))

    def test_unreadable_document_is_extraction_failed(self):
        (self.dir / "repair-estimate.txt").write_text("random words without fields", encoding="utf-8")
        store = self.run_claim()
        self.assertIn("extraction_failed", {e["code"] for e in store["processing"]["errors"]})
        self.assertEqual(store["processing"]["status"], "partial")
        self.assertIn("human_review", routes(store))

    def test_corrupted_image_is_low_quality(self):
        (self.dir / "damage-left-side.svg").write_text("<svg><broken", encoding="utf-8")
        store = self.run_claim()
        self.assertIn("low_quality", {e["code"] for e in store["processing"]["errors"]})
        self.assertIn("damage_photo", store["processing"]["missing_documents"])

    def test_unsupported_file_type_is_rejected(self):
        (self.dir / "virus.exe").write_bytes(b"MZ")
        self.claim["attachments"].append("virus.exe")
        store = self.run_claim()
        self.assertIn("Unsupported file type", json.dumps(store["processing"]["errors"]))

    def test_path_outside_the_claim_folder_is_rejected(self):
        self.claim["attachments"].append("../../secret.txt")
        store = self.run_claim()
        self.assertIn("outside the allowed folder", json.dumps(store["processing"]["errors"]))

    def test_svg_with_entities_is_refused(self):
        (self.dir / "damage-left-side.svg").write_text(
            '<!DOCTYPE svg [<!ENTITY x "boom">]><svg viewBox="0 0 10 10">&x;</svg>', encoding="utf-8")
        store = self.run_claim()
        self.assertIn("DOCTYPE", json.dumps(store["processing"]["errors"]))

    def test_invalid_form_is_blocking_but_still_returns_a_valid_store(self):
        self.claim["incident"]["date"] = "not-a-date"
        self.claim["estimated_amount_eur"] = -5
        store = self.run_claim()
        self.assertEqual(store["processing"]["status"], "invalid_input")
        self.assertEqual(store["fraud"]["level"], "unknown")
        self.assertIn("human_review", routes(store))

    def test_not_a_claim_object(self):
        store = build_evidence_store(["not", "a", "claim"], self.dir)
        self.assertEqual(validate_store(store), [])
        self.assertEqual(store["processing"]["status"], "invalid_input")


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.store = build(synthetic_claims()["CLM-SYN-003"])

    def test_unknown_citation_is_rejected(self):
        self.store["fraud"]["details"][0]["evidence_ids"].append("ev-invented-proof")
        self.assertTrue(any("unknown evidence_id" in e for e in validate_store(self.store)))

    def test_duplicate_and_malformed_ids_are_rejected(self):
        self.store["evidences"].append(dict(self.store["evidences"][0]))
        self.store["evidences"][1]["evidence_id"] = "Bad ID"
        errors = validate_store(self.store)
        self.assertTrue(any("Duplicate" in e for e in errors))
        self.assertTrue(any("invalid evidence_id" in e for e in errors))

    def test_confidence_and_score_ranges_are_checked(self):
        self.store["evidences"][0]["confidence"] = 1.5
        self.store["fraud"]["score"] = -0.1
        errors = validate_store(self.store)
        self.assertTrue(any("confidence" in e for e in errors))
        self.assertTrue(any("fraud.score" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
