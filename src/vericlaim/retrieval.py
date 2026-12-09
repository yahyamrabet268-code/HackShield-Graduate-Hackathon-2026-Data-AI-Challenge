"""Retrieve relevant policy clauses for a customer's general question.

Adapt the existing RAG project's BM25 here, then evaluate hybrid retrieval.
"""
"""Rank complete policy clauses using BM25."""

from collections import Counter
from dataclasses import dataclass
from math import log1p

from .policy_loader import PolicyClause
from .tokenization import tokenize


@dataclass(frozen=True)
class SearchHit:
    clause: PolicyClause
    score: float


class BM25Retriever:
    def __init__(self, clauses: list[PolicyClause]) -> None:
        if not clauses:
            raise ValueError("Provide at least one policy clause.")

        self.clauses = tuple(clauses)
        self.lengths: list[int] = []
        self.postings: dict[str, dict[int, int]] = {}

        for index, clause in enumerate(self.clauses):
            searchable_text = (
                f"{clause.clause_id} {clause.title}\n{clause.text}"
            )
            counts = Counter(tokenize(searchable_text))
            self.lengths.append(sum(counts.values()))

            for token, count in counts.items():
                self.postings.setdefault(token, {})[index] = count

        self.average_length = sum(self.lengths) / len(self.clauses)

    def search(
        self, question: str, top_k: int = 3
    ) -> list[SearchHit]:
        """Return ranked candidates while preserving their source details."""
        if not isinstance(question, str) or not question.strip():
            raise ValueError("Provide a non-empty question.")
        if type(top_k) is not int or top_k < 1:
            raise ValueError("top_k must be a positive integer.")

        if self.average_length == 0:
            return []

        scores: dict[int, float] = {}
        total_clauses = len(self.clauses)
        k1 = 1.2
        b = 0.75

        for token in sorted(set(tokenize(question))):
            matches = self.postings.get(token, {})
            if not matches:
                continue

            document_frequency = len(matches)
            idf = log1p(
                (total_clauses - document_frequency + 0.5)
                / (document_frequency + 0.5)
            )

            for index, frequency in matches.items():
                length_ratio = (
                    self.lengths[index] / self.average_length
                )
                adjustment = 1 - b + b * length_ratio
                contribution = (
                    idf * frequency * (k1 + 1)
                    / (frequency + k1 * adjustment)
                )
                scores[index] = scores.get(index, 0.0) + contribution

        ranked = sorted(
            scores,
            key=lambda index: (-scores[index], index),
        )[:top_k]

        return [
            SearchHit(clause=self.clauses[index], score=scores[index])
            for index in ranked
        ]