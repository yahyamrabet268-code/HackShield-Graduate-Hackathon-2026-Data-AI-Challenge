"""Ask policy questions or route customer messages."""

import argparse
from pathlib import Path

from .generation import generate_answer
from .intent_router import Intent, classify_intent
from .policy_loader import load_policy_clauses
from .retrieval import BM25Retriever


DEFAULT_POLICY = (
    "data/synthetic-dataset/contracts/auto-policy-synthetic.md"
)


def show_policy_answer(
    message: str, policy_path: str, top_k: int
) -> None:
    clauses = load_policy_clauses(
        policy_path,
        source_root=Path.cwd(),
    )
    retriever = BM25Retriever(clauses)
    hits = retriever.search(message, top_k=top_k)
    answer = generate_answer(message, hits)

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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    ask = commands.add_parser(
        "ask", help="Ask a general policy question directly."
    )
    chat = commands.add_parser(
        "chat", help="Classify a message and select its workflow."
    )

    for command in (ask, chat):
        command.add_argument("message")
        command.add_argument("--policy", default=DEFAULT_POLICY)
        command.add_argument("--top-k", type=int, default=3)

    chat.add_argument(
        "--active-claim",
        action="store_true",
        help="Indicate that the conversation already has a claim.",
    )

    args = parser.parse_args()

    try:
        if args.command == "ask":
            show_policy_answer(
                args.message, args.policy, args.top_k
            )
            return

        intent = classify_intent(
            args.message,
            has_active_claim=args.active_claim,
        )
        print(f"Route: {intent.value}")

        if intent == Intent.GENERAL_QUESTION:
            show_policy_answer(
                args.message, args.policy, args.top_k
            )

        elif intent == Intent.CLAIM:
            if args.active_claim:
                print(
                    "Next step: continue the current claim "
                    "with its details or supporting documents."
                )
            else:
                print(
                    "Next step: start claim intake with the policy "
                    "reference, accident details, and supporting documents."
                )

        else:
            print(
                "Would you like a policy explanation "
                "or help with an accident claim?"
            )

    except (OSError, ValueError, RuntimeError, ImportError) as error:
        parser.exit(2, f"Could not process the message: {error}\n")


if __name__ == "__main__":
    main()