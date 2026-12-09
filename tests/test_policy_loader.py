"""Contract tests for loading the supplied Markdown insurance policy."""

import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from vericlaim.policy_loader import PolicyClause, load_policy_clauses


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SUPPLIED_POLICY = Path(
    os.environ.get(
        "VERICLAIM_TEST_POLICY_PATH",
        str(
            PROJECT_ROOT
            / "data"
            / "synthetic-dataset"
            / "contracts"
            / "auto-policy-synthetic.md"
        ),
    )
)


class SuppliedPolicyTests(unittest.TestCase):
    def test_five_supplied_clauses_preserve_all_conditions(self) -> None:
        clauses = load_policy_clauses(SUPPLIED_POLICY)

        expected = [
            (
                "C-01",
                "Collision damage",
                "Collision damage is covered when the incident occurs between "
                "the policy effective dates and the reported damage is "
                "consistent with the declared event.",
            ),
            (
                "C-02",
                "Mechanical failure",
                "Mechanical failure without an insured collision is excluded "
                "from `collision_damage` coverage.",
            ),
            (
                "C-03",
                "Evidence requirement",
                "The claimant must provide a description of the incident and "
                "reasonable evidence of the damage. Missing evidence does not "
                "prove fraud; it requires human review.",
            ),
            (
                "C-04",
                "Fraud review",
                "Material contradictions between the declared date, the damage "
                "description, the repair estimate and available history require "
                "a fraud review. A fraud signal is not, by itself, proof of fraud.",
            ),
            (
                "C-05",
                "Deductible",
                "When a covered claim is accepted, the deductible stated in the "
                "policy is subtracted from the eligible repair amount.",
            ),
        ]

        self.assertEqual(
            [(item.clause_id, item.title, item.text) for item in clauses],
            expected,
        )
        self.assertTrue(all(isinstance(item, PolicyClause) for item in clauses))

    def test_supplied_citations_and_hash_identify_original_source(self) -> None:
        clauses = load_policy_clauses(
            SUPPLIED_POLICY, source_root=SUPPLIED_POLICY.parent
        )
        expected_spans = [(3, 5), (7, 9), (11, 13), (15, 17), (19, 21)]
        original_bytes = SUPPLIED_POLICY.read_bytes()
        expected_hash = hashlib.sha256(original_bytes).hexdigest()
        source_lines = original_bytes.decode("utf-8-sig").splitlines()

        self.assertEqual(len(clauses), len(expected_spans))
        self.assertEqual(len({item.source_ref for item in clauses}), 5)
        for clause, (start, end) in zip(clauses, expected_spans):
            with self.subTest(clause_id=clause.clause_id):
                self.assertEqual((clause.start_line, clause.end_line), (start, end))
                self.assertEqual(
                    clause.source_ref,
                    f"{SUPPLIED_POLICY.name}#L{start}-L{end}",
                )
                self.assertEqual(clause.source_sha256, expected_hash)
                self.assertEqual(
                    source_lines[start - 1],
                    f"## Clause {clause.clause_id} - {clause.title}",
                )
                self.assertEqual(source_lines[end - 1], clause.text)


class PolicyLoaderValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.root = Path(temporary_directory.name)

    def write_policy(self, content: str | bytes, name: str = "policy.md") -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        return path

    def test_internal_formatting_and_body_line_range_are_preserved(self) -> None:
        body = "Coverage requires both conditions.\n\n- A valid date.\n  Keep this indentation."
        path = self.write_policy(
            "# Policy\n\n## Clause C-01 - Collision damage\n\n" + body + "\n\n\n"
        )

        clause = load_policy_clauses(path)[0]

        self.assertEqual(clause.text, body)
        self.assertEqual((clause.start_line, clause.end_line), (3, 8))

    def test_utf8_bom_crlf_and_original_byte_hash_are_supported(self) -> None:
        original_bytes = (
            "\ufeff# Policy\r\n\r\n## Clause C-01 - Collision damage\r\n\r\n"
            "Résumé of coverage.\r\n\r\nSubject to the policy dates.\r\n"
        ).encode("utf-8")
        path = self.write_policy(original_bytes)

        clause = load_policy_clauses(path)[0]

        self.assertEqual(clause.clause_id, "C-01")
        self.assertEqual(
            clause.text.splitlines(),
            ["Résumé of coverage.", "", "Subject to the policy dates."],
        )
        self.assertEqual((clause.start_line, clause.end_line), (3, 7))
        self.assertEqual(clause.source_sha256, hashlib.sha256(original_bytes).hexdigest())

    def test_source_root_produces_portable_relative_citation(self) -> None:
        path = self.write_policy(
            "## Clause C-01 - Collision damage\nCovered conditionally.\n",
            "contracts/auto-policy.md",
        )

        clause = load_policy_clauses(path, source_root=self.root)[0]

        self.assertEqual(clause.source_ref, "contracts/auto-policy.md#L1-L2")

    def test_absolute_path_defaults_to_filename_citation(self) -> None:
        path = self.write_policy(
            "## Clause C-01 - Collision damage\nCovered conditionally.\n",
            "contracts/auto-policy.md",
        )

        clause = load_policy_clauses(path.resolve())[0]

        self.assertEqual(clause.source_ref, "auto-policy.md#L1-L2")

    def test_relative_path_preserves_its_portable_path_in_citation(self) -> None:
        self.write_policy(
            "## Clause C-01 - Collision damage\nCovered conditionally.\n",
            "contracts/auto-policy.md",
        )
        previous_directory = Path.cwd()
        try:
            os.chdir(self.root)
            clause = load_policy_clauses("contracts/auto-policy.md")[0]
        finally:
            os.chdir(previous_directory)

        self.assertEqual(clause.source_ref, "contracts/auto-policy.md#L1-L2")

    def test_file_outside_source_root_is_rejected(self) -> None:
        path = self.write_policy("## Clause C-01 - Collision damage\nCovered.\n")
        restricted_root = self.root / "allowed"
        restricted_root.mkdir()

        with self.assertRaises(ValueError):
            load_policy_clauses(path, source_root=restricted_root)

    def test_missing_file_raises_file_not_found(self) -> None:
        with self.assertRaises(FileNotFoundError):
            load_policy_clauses(self.root / "missing.md")

    def test_document_without_clauses_is_rejected(self) -> None:
        path = self.write_policy("# Policy\n\nThis document has no clause headings.\n")

        with self.assertRaises(ValueError):
            load_policy_clauses(path)

    def test_duplicate_clause_ids_are_rejected(self) -> None:
        path = self.write_policy(
            "## Clause C-01 - First condition\nFirst body.\n\n"
            "## Clause C-01 - Another condition\nAnother body.\n"
        )

        with self.assertRaises(ValueError):
            load_policy_clauses(path)

    def test_empty_clause_body_is_rejected(self) -> None:
        path = self.write_policy(
            "## Clause C-01 - Empty condition\n\n\n"
            "## Clause C-02 - Another condition\nNonempty body.\n"
        )

        with self.assertRaises(ValueError):
            load_policy_clauses(path)

    def test_malformed_or_unsupported_level_two_headings_are_rejected(self) -> None:
        invalid_headings = [
            "## Notes",
            "## Clause C-01 Collision damage",
            "## Clause C-01 - ",
        ]
        for heading in invalid_headings:
            with self.subTest(heading=heading):
                path = self.write_policy(heading + "\nSome policy text.\n")
                with self.assertRaises(ValueError):
                    load_policy_clauses(path)

    def test_fenced_heading_is_body_text_not_an_extra_clause(self) -> None:
        body = (
            "Example only:\n\n```markdown\n"
            "## Clause C-99 - Fake clause\nThis is quoted text.\n```\n\n"
            "The actual condition remains in this clause."
        )
        path = self.write_policy("## Clause C-01 - Collision damage\n\n" + body + "\n")

        clauses = load_policy_clauses(path)

        self.assertEqual(len(clauses), 1)
        self.assertEqual(clauses[0].clause_id, "C-01")
        self.assertEqual(clauses[0].text, body)


if __name__ == "__main__":
    unittest.main()
