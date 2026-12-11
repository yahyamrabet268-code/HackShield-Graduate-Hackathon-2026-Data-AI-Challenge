"""Offline guards for CLIP scoring and validation-only evaluation."""

import importlib.util
import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from vericlaim import vision
from vericlaim.checks import run_checks
from vericlaim.evidence import Evidence, EvidenceCollector

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("vehide_evaluation", ROOT / "scripts/evaluate_vision_vehide.py")
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


def prediction(vehicle=0.9, damage=0.8, detected=True):
    scores = {label: 0.05 for label in evaluation.CLASS_MAP.values()}
    scores["torn"] = 0.7
    return {"is_vehicle": vehicle, "damage_probability": damage,
            "damage_detected": detected, "damage_type_scores": scores}


class ScoringTests(unittest.TestCase):
    def test_heuristic_severity_does_not_create_a_claim_contradiction(self):
        for heuristic in (False, True):
            collector = EvidenceCollector()
            collector.add(Evidence("ev-form-description", "form", "Major damage reported.", 1.0,
                                   attributes={"description": "Major damage reported."}))
            attributes = {"usable": True, "severity": "moderate", "damage_detected": True, "view": "front"}
            if heuristic:
                attributes["severity_basis"] = "heuristic_from_damage_type_not_measured"
            collector.add(Evidence("ev-image-test-damage", "image", "Moderate damage.", 0.8,
                                   attributes=attributes))
            codes = {item.code for item in run_checks(collector).issues}
            self.assertEqual("severity_mismatch" in codes, not heuristic)

    def test_equal_logits_do_not_favor_more_prompts(self):
        for sizes in ((5, 2), (3, 6)):
            groups = tuple(tuple(str(i) for i in range(n)) for n in sizes)
            with patch.object(vision, "_probabilities", return_value=[1 / sum(sizes)] * sum(sizes)):
                scores = vision._group_probabilities(None, groups)
            self.assertAlmostEqual(scores[0], 0.5)
            self.assertAlmostEqual(scores[1], 0.5)

    def test_bad_group_scores_are_rejected(self):
        for values in ([0.0, 0.0], [float("nan"), 1.0], [-1.0, 2.0], [1.0]):
            with patch.object(vision, "_probabilities", return_value=values):
                with self.assertRaises(ValueError):
                    vision._group_probabilities(None, (("a",), ("b",)))

    def test_damage_gate_is_separate_from_type_ranking(self):
        fake_torch = SimpleNamespace(no_grad=nullcontext)
        with patch.dict("sys.modules", {"torch": fake_torch}), \
             patch.object(vision, "_image_features", return_value=None), \
             patch.object(vision, "_group_probabilities", side_effect=([0.9, 0.1], [0.5, 0.5])), \
             patch.object(vision, "_probabilities", side_effect=([1 / 7] * 7, [0.2, 0.3, 0.5])):
            result = vision.analyse_photo(None)
        self.assertFalse(result["damage_detected"])
        self.assertIsNone(result["damage_type"])
        self.assertEqual(len(result["damage_type_scores"]), 7)

    def test_all_seven_ground_truth_labels_remain_distinct(self):
        self.assertEqual(set(evaluation.CLASS_MAP.values()), set(vision.DAMAGE))
        self.assertEqual(len(set(evaluation.CLASS_MAP.values())), 7)
        self.assertNotIn("crushed", evaluation.CLASS_MAP.values())


class ValidationDataTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "validation/validation").mkdir(parents=True)
        (self.root / "validation/validation/a.jpg").write_bytes(b"fixture")
        self.records = {"record": {"name": "a.jpg", "regions": [{"class": "rach"}]}}
        self.write_annotations()

    def write_annotations(self):
        (self.root / "0Val_via_annos.json").write_text(json.dumps(self.records), encoding="utf-8")

    def test_training_annotations_and_images_are_not_used(self):
        (self.root / "0Train_via_annos.json").write_text("invalid train data", encoding="utf-8")
        (self.root / "image").mkdir()
        (self.root / "image/a.jpg").write_bytes(b"train fixture")
        labels, images = evaluation.load_validation(self.root)
        self.assertEqual(labels, {"a.jpg": ["torn"]})
        self.assertIn("validation", images["a.jpg"].parts)

    def test_missing_validation_image_is_rejected(self):
        self.records["record"]["name"] = "missing.jpg"
        self.write_annotations()
        with self.assertRaisesRegex(ValueError, "missing"):
            evaluation.load_validation(self.root)

    def test_duplicate_basenames_are_rejected(self):
        (self.root / "validation/another").mkdir()
        (self.root / "validation/another/a.jpg").write_bytes(b"duplicate")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            evaluation.load_validation(self.root)

    def test_unknown_and_empty_annotations_are_rejected(self):
        for regions in ([{"class": "unknown"}], []):
            self.records["record"]["regions"] = regions
            self.write_annotations()
            with self.assertRaises(ValueError):
                evaluation.load_validation(self.root)

    def test_sampling_is_reproducible_and_limits_checked(self):
        labels = {"c.jpg": [], "a.jpg": [], "b.jpg": []}
        self.assertEqual(evaluation.select_sample(labels, 2, 7),
                         evaluation.select_sample(dict(reversed(list(labels.items()))), 2, 7))
        for limit in (0, 4):
            with self.assertRaises(ValueError):
                evaluation.select_sample(labels, limit, 7)


class MetricTests(unittest.TestCase):
    def test_detection_gates_cannot_be_ignored_in_end_to_end_metric(self):
        for result in (prediction(vehicle=0.1), prediction(damage=0.1), prediction(detected=False)):
            scores = evaluation.score_result(result, ["scratch", "torn"])
            self.assertTrue(scores["classification_only_match"])
            self.assertFalse(scores["end_to_end_match"])

    def test_membership_accepts_any_annotated_label(self):
        scores = evaluation.score_result(prediction(), ["scratch", "torn"])
        self.assertTrue(scores["end_to_end_match"])
        self.assertFalse(evaluation.score_result(prediction(), ["dent"])["end_to_end_match"])

    def test_invalid_inference_output_is_rejected(self):
        for value in (float("nan"), -1, True):
            with self.assertRaises(ValueError):
                evaluation.score_result(prediction(vehicle=value), ["torn"])

    def test_inference_errors_stay_in_end_to_end_denominator(self):
        good = {**evaluation.score_result(prediction(), ["torn"]), "inference_ms": 100}
        summary = evaluation.summarize([good, {"error": "failed"}], 2000)
        self.assertEqual(summary["end_to_end_top1_label_membership_rate"], 0.5)
        self.assertEqual(summary["classification_only_top1_membership_rate"], 1.0)
        self.assertEqual(summary["classification_only_denominator"], 1)
        self.assertIsNone(summary["false_positive_rate"])
        self.assertEqual(summary["initialization_download_and_warmup_ms"], 2000)

    def test_all_failures_produce_finite_report(self):
        report = evaluation.summarize([{"error": "failed"}], 10)
        self.assertEqual(report["failed"], 1)
        self.assertEqual(report["end_to_end_damage_recall"], 0)
        self.assertIsNone(report["classification_only_top1_membership_rate"])
        json.dumps(report, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
