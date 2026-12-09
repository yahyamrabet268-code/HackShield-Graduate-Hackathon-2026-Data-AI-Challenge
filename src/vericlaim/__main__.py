"""Command-line interface for VeriClaim."""

import argparse
from pathlib import Path

from .generation import generate_answer
from .policy_loader import load_policy_clauses
from .retrieval import BM25Retriever


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ask questions about the supplied insurance policy."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    ask = commands.add_parser("ask", help="Ask a general policy question.")
    ask.add_argument("question")
    ask.add_argument(
        "--policy",
        default=(
            "data/synthetic-dataset/contracts/"
            "auto-policy-synthetic.md"
        ),
    )
    ask.add_argument("--top-k", type=int, default=3)

    args = parser.parse_args()

    try:
        clauses = load_policy_clauses(
            args.policy,
            source_root=Path.cwd(),
        )
        retriever = BM25Retriever(clauses)
        hits = retriever.search(args.question, top_k=args.top_k)
        answer = generate_answer(args.question, hits)
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        parser.exit(2, f"Could not answer the question: {error}\n")

    print(answer)

    cited = [
        hit.clause
        for hit in hits
        if f"[{hit.clause.clause_id}]" in answer
    ]

    if cited:
        print("\nSources:")
        for clause in cited:
            print(f"- {clause.clause_id}: {clause.source_ref}")


if __name__ == "__main__":
    main()