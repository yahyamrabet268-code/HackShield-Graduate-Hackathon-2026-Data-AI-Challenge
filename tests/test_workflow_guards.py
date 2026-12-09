"""Test answer and routing safeguards without loading an LLM."""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

from vericlaim.generation import NO_INFORMATION, generate_answer
from vericlaim.intent_router import Intent, classify_intent
from vericlaim.policy_loader import load_policy_clauses
from vericlaim.retrieval import SearchHit


ROOT = Path(__file__).resolve().parents[1]


def completion(payload):
    """Simulate the runtime's response format."""
    return {
        "choices": [
            {
                "finish_reason": "stop",
                "message": {"content": json.dumps(payload)},
            }
        ]
    }


class AnswerGuardTests(unittest.TestCase):
    def setUp(self):
        clauses = load_policy_clauses(
            ROOT / "data/synthetic-dataset/contracts/auto-policy-synthetic.md"
        )
        self.clause = next(
            clause for clause in clauses if clause.clause_id == "C-05"
        )
        self.hits = [SearchHit(clause=self.clause, score=1.0)]

    def generate_with(self, payload):
        with patch("vericlaim.generation.load_model") as loader:
            loader.return_value.create_chat_completion.return_value = (
                completion(payload)
            )
            return generate_answer("What is the deductible?", self.hits)

    def test_answer_preserves_exact_policy_wording(self):
        answer = self.generate_with({"clause_ids": ["C-05"]})
        self.assertEqual(answer, f"{self.clause.text} [C-05]")

    def test_no_retrieval_hits_skips_the_model(self):
        with patch("vericlaim.generation.load_model") as loader:
            answer = generate_answer("Is theft covered?", [])
            self.assertEqual(answer, NO_INFORMATION)
            loader.assert_not_called()

    def test_model_can_abstain_despite_related_clauses(self):
        answer = self.generate_with({"clause_ids": []})
        self.assertEqual(answer, NO_INFORMATION)

    def test_unretrieved_clause_is_rejected(self):
        with self.assertRaises(ValueError):
            self.generate_with({"clause_ids": ["C-99"]})


class IntentGuardTests(unittest.TestCase):
    def test_active_claim_cannot_override_a_clear_policy_question(self):
        def biased_classifier(message, *, has_active_claim=False):
            return (
                Intent.CLAIM
                if has_active_claim
                else Intent.GENERAL_QUESTION
            )

        with patch(
            "vericlaim.intent_router._classify_message",
            side_effect=biased_classifier,
        ):
            result = classify_intent(
                "What is my deductible?",
                has_active_claim=True,
            )

        self.assertEqual(result, Intent.GENERAL_QUESTION)

    def test_active_claim_can_resolve_an_ambiguous_update(self):
        def contextual_classifier(message, *, has_active_claim=False):
            return Intent.CLAIM if has_active_claim else Intent.UNCLEAR

        with patch(
            "vericlaim.intent_router._classify_message",
            side_effect=contextual_classifier,
        ):
            result = classify_intent(
                "Here is my repair estimate.",
                has_active_claim=True,
            )

        self.assertEqual(result, Intent.CLAIM)

    def test_ambiguity_without_an_active_claim_stays_unclear(self):
        def contextual_classifier(message, *, has_active_claim=False):
            return Intent.CLAIM if has_active_claim else Intent.UNCLEAR

        with patch(
            "vericlaim.intent_router._classify_message",
            side_effect=contextual_classifier,
        ):
            result = classify_intent(
                "I had an accident.",
                has_active_claim=False,
            )

        self.assertEqual(result, Intent.UNCLEAR)


if __name__ == "__main__":
    unittest.main()