"""Load complete, traceable clauses from the supplied Markdown policies."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PolicyClause:
    """One policy clause and the source information needed to cite it."""

    clause_id: str
    title: str
    text: str
    source_ref: str
    start_line: int
    end_line: int
    source_sha256: str


_CLAUSE_HEADING = re.compile(
    r"^ {0,3}##[ \t]+Clause[ \t]+(?P<id>C-[0-9]+)"
    r"[ \t]+[-\u2013\u2014][ \t]+(?P<title>\S.*?)[ \t]*$",
    re.IGNORECASE,
)
_LEVEL_TWO_HEADING = re.compile(r"^ {0,3}##(?:[ \t]+|$)")
_FENCE = re.compile(r"^ {0,3}(?P<marker>`{3,}|~{3,})(?P<rest>.*)$")


def load_policy_clauses(
    path: str | Path, *, source_root: str | Path | None = None
) -> list[PolicyClause]:
    """Read a UTF-8 policy containing ``## Clause C-01 - Title`` sections.

    Every level-two heading must identify a clause. Nested headings and fenced
    examples stay within their clause. Duplicate IDs, missing bodies, malformed
    sections, and unclosed code fences are rejected instead of partially indexed.

    With ``source_root``, relative paths are resolved under that directory and
    citations use paths relative to it. Without it, a relative input is preserved
    and an absolute input is cited using only its filename.
    """
    policy_path = Path(path)
    if source_root is not None:
        root = Path(source_root).resolve()
        if not policy_path.is_absolute():
            policy_path = root / policy_path
        policy_path = policy_path.resolve()
        try:
            source_name = policy_path.relative_to(root).as_posix()
        except ValueError:
            raise ValueError("The policy file must be inside source_root.") from None
    else:
        source_name = (
            policy_path.name if policy_path.is_absolute() else policy_path.as_posix()
        )

    original_bytes = policy_path.read_bytes()
    source_sha256 = hashlib.sha256(original_bytes).hexdigest()
    lines = original_bytes.decode("utf-8-sig").splitlines(keepends=True)
    headers: list[tuple[int, str, str]] = []
    seen_ids: set[str] = set()
    fence_marker: str | None = None

    for index, line in enumerate(lines):
        line_text = line.rstrip("\r\n")
        fence = _FENCE.match(line_text)
        if fence_marker is not None:
            if (
                fence is not None
                and fence["marker"][0] == fence_marker[0]
                and len(fence["marker"]) >= len(fence_marker)
                and not fence["rest"].strip()
            ):
                fence_marker = None
            continue
        if fence is not None:
            fence_marker = fence["marker"]
            continue
        if not _LEVEL_TWO_HEADING.match(line_text):
            continue
        heading = _CLAUSE_HEADING.fullmatch(line_text)
        if heading is None:
            raise ValueError(f"Expected a clause heading at line {index + 1}.")
        clause_id = heading["id"].upper()
        if clause_id in seen_ids:
            raise ValueError(f"Duplicate clause ID: {clause_id}.")
        seen_ids.add(clause_id)
        headers.append((index, clause_id, heading["title"]))

    if fence_marker is not None:
        raise ValueError("The policy contains an unclosed code fence.")
    if not headers:
        raise ValueError("No policy clauses were found.")

    clauses: list[PolicyClause] = []
    for position, (header_index, clause_id, title) in enumerate(headers):
        first_body_line = header_index + 1
        after_body_line = (
            headers[position + 1][0] if position + 1 < len(headers) else len(lines)
        )
        while first_body_line < after_body_line and not lines[first_body_line].strip():
            first_body_line += 1
        while after_body_line > first_body_line and not lines[after_body_line - 1].strip():
            after_body_line -= 1
        if first_body_line == after_body_line:
            raise ValueError(f"Clause {clause_id} has no body.")
        body = "".join(lines[first_body_line:after_body_line]).rstrip("\r\n")
        start_line = header_index + 1
        end_line = after_body_line
        clauses.append(
            PolicyClause(
                clause_id=clause_id,
                title=title,
                text=body,
                source_ref=f"{source_name}#L{start_line}-L{end_line}",
                start_line=start_line,
                end_line=end_line,
                source_sha256=source_sha256,
            )
        )
    return clauses


def main() -> None:
    """Print the loaded clauses as JSON for local inspection."""
    import argparse
    import json
    from dataclasses import asdict

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "path", nargs="?",
        default="data/synthetic-dataset/contracts/auto-policy-synthetic.md",
    )
    parser.add_argument("--source-root", type=Path)
    args = parser.parse_args()
    try:
        clauses = load_policy_clauses(args.path, source_root=args.source_root)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Could not load policy: {exc}\n")
    print(json.dumps([asdict(clause) for clause in clauses], indent=2))


if __name__ == "__main__":
    main()
