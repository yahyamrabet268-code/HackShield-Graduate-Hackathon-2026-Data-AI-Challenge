# VeriClaim - HackShield E2 Data & AI

VeriClaim is a local CPU prototype for traceable automobile-insurance claim triage. It combines a guided claim form, document extraction, image evidence, cited policy rules, an explainable fraud-risk score and human-review routing. A separate assistant routes general questions to policy retrieval or directs customers to claim intake.

The implementation is integrated on `BRANCH_tetouanelit`. This is the team-approved **provisional** branch name; the registered squad name still needs confirmation. VeriClaim is the project name.

## Install from a fresh clone

The verified environment is Ubuntu under WSL, Python 3.12, CPU only. Run all commands from the repository root. Install [uv](https://docs.astral.sh/uv/getting-started/installation/) first if it is not already available. The team fork is:

https://github.com/yahyamrabet268-code/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge

After the release branch has been published:

```bash
git -c core.autocrlf=false clone --branch BRANCH_tetouanelit --single-branch \
  https://github.com/yahyamrabet268-code/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge.git
cd HackShield-Graduate-Hackathon-2026-Data-AI-Challenge
uv python install 3.12
uv sync --locked --extra llm --python 3.12
```

Use the branch, not GitHub `main`, which contains the starter. The release `.gitattributes` requests LF checkout bytes for the supplied policy contract: the workflow verifies its original SHA-256 before applying automatic rules. The clone command also avoids automatic CRLF conversion. A manually converted copy can cause a safe review instead of the expected automatic outcome. Do not change the contract or disable its check to conceal this. A clean organizer-machine install remains unverified.

No API key, external database or VehiDE download is required for the four supplied synthetic claims. The virtual environment is created locally and is excluded from Git. `uv.lock` locks the base dependencies. The app requirements are a version-range overlay in `requirements-app.txt`; they are not fully locked by `--locked`. Versions observed in the release check are recorded in `results/release-2026-12-11/runtime.json`.

First use of the optional local models needs internet access and disk space: Granite GGUF is about 1.55 GB and CLIP weights about 605 MB. Model files remain in the local Hugging Face cache and are not committed. Model revisions are not pinned. Fully offline FAQ/photo inference requires a previously populated cache. A clean-machine installation and fresh model download have not been verified for this release.

## Run the demo

```bash
uv run --locked --extra llm --with-requirements requirements-app.txt \
  streamlit run app/streamlit_app.py --server.address 127.0.0.1
```

Open the URL printed by Streamlit, usually `http://127.0.0.1:8501`. If the port is occupied, use the printed alternative. The terminal stays running while the app is available; stop it with Ctrl+C. To demonstrate synthetic claims without enabling CLIP:

```bash
VERICLAIM_VISION=off uv run --locked --extra llm \
  --with-requirements requirements-app.txt \
  streamlit run app/streamlit_app.py --server.address 127.0.0.1
```

In **Test cases**, choose **Supplied cases** and leave file-reuse history off for reproducible independent results. Select each claim and click **Process claim**:

| Claim | Decision | Route | Eligible amount |
| --- | --- | --- | --- |
| CLM-SYN-001 | covered | automatic | EUR 1,550 |
| CLM-SYN-002 | undetermined | human_review | none |
| CLM-SYN-003 | undetermined | fraud_review | none |
| CLM-SYN-004 | not_covered | automatic | none |

Inspect the decision, policy-clause references, fraud explanations and EvidenceStore. For the degraded demo, select CLM-SYN-001 and **Remove the repair estimate**: expect human review. Missing evidence alone is not proof of fraud. Reviewed cases appear in the review queue. Queue/history files are outside the repository under `~/.vericlaim/`; do not upload them. Do not use real customer documents or reviewer details in the demonstration.

The separate `CLM-DEMO-001` starter example uses a policy reference absent from the integrated policy catalog and can route to review; use the four supplied cases for the expected outcomes above. The dashboard currently looks for a different vision-report filename; inspect the saved validation report directly.

## Run the existing test suite

```bash
uv run --locked --extra llm --with-requirements requirements-app.txt \
  python -B -m unittest discover -s tests -v
```

The release check ran 69 tests with no failures or skips. Model-related guard tests use mocks; this is not a live model benchmark. The deliberately malformed-PDF test can print `EOF marker not found` while still passing.

Run the existing integrated workflow on the four supplied claims:

```bash
uv run --locked --extra llm --with-requirements requirements-app.txt python -B - <<'PY'
import json
from pathlib import Path
from vericlaim.evidence import validate_store
from vericlaim.workflow import process_claim

base = Path("data/synthetic-dataset")
for claim in json.loads((base / "claims.json").read_text()):
    result = process_claim(claim, base, allowed_root=Path("data"))
    store, decision = result["evidence_store"], result["decision"]
    assert not validate_store(store)
    ids = {item["evidence_id"] for item in store["evidences"]}
    assert decision["citations"] and set(decision["citations"]) <= ids
    print(claim["claim_id"], decision["decision"], decision["route"],
          decision["eligible_amount_eur"], decision["clause_ids"])
PY
```

## Policy questions and models

```bash
uv run --locked --extra llm python -m vericlaim ask "What is the deductible?"
uv run --locked --extra llm python -m vericlaim chat "What is my deductible?" --active-claim
```

BM25 retrieves clauses from `data/synthetic-dataset/contracts/auto-policy-synthetic.md`. Local Granite (`ibm-granite/granite-3.3-2b-instruct-GGUF`, `granite-3.3-2b-instruct-Q4_K_M.gguf`) selects retrieved clause IDs through constrained JSON; the answer renders the exact policy wording. The selector is intended to abstain when information is missing; the Streamlit error fallback instead displays retrieval-only quotations, so abstention is not guaranteed on model failure. Intent routing distinguishes a general question, an explicit claim request, and an unclear message. CLI claim routing directs the customer to intake; the Streamlit form runs the actual workflow.

Real photos optionally use zero-shot `openai/clip-vit-base-patch32`. No model was trained for this submission. CLIP is a baseline, not a damage detector or fraud proof. Real photos do not qualify for the current synthetic-SVG automatic-acceptance path.

## Evidence, results and limits

The arbiter in `src/vericlaim/workflow.py` reads only the EvidenceStore. Its policy facts are sourced from the supplied catalog and clauses. Payout uses the extracted estimate minus the verified deductible; the LLM does not calculate payouts. Fraud weights and thresholds are hand-set and uncalibrated. Review reasons and decision citations must reference existing evidence IDs.

Current release evidence is in `results/release-2026-12-11/`. The four-case run matched all four expected decisions/routes/payouts, with 50% sent to review and valid decision citation IDs. **Known unmet expectation:** CLM-SYN-003 cites C-04 but omits C-01, which `expected-results.json` also requires. Citation completeness passes for three of four cases; see `expected-results-comparison.json`. This was recorded without changing the implementation or expectations. These four synthetic examples do not establish real-world accuracy.

`results/intake-evaluation.json` contains an older, separate intake-component experiment. Its generated dev/test sets share an author with the rules and are not an independent insurance benchmark. `results/vision-vehide-validation.json` records a 20-image validation smoke test: damage recall 15/20, gated top-1 label membership 4/20, classification-only membership 5/20. All images were damage-positive; precision and false-positive rate were not measured. This is not multilabel accuracy or mAP.

Audio, scanned-document OCR and calibrated photo severity are unsupported. Fresh-machine installation, concurrent use, real-world fraud/coverage accuracy, model cost including energy, and complete reviewer save/reopen behavior remain unverified. The release checklist lists known source risks without changing their implementation.

See the [baseline/release checklist](docs/release-checklist.md) and **team-review draft** [report text](docs/vericlaim-report-review.md). The unfinished PDF is preserved locally and excluded from this baseline commit; no final submission PDF is supplied yet. The existing `docs/report-intake-sections.md` and `docs/demo-script.md` are historical source notes with outdated integration/measurement claims; use this walkthrough and the marked draft for review. Team identity, member-contact handling, outside-help/AI-assistance eligibility, model/dataset licensing and report wording require team review before submission. Baseline publication is separate from final submission approval.

## Reference material

- [BRIEF.md](BRIEF.md), [EVALUATION.md](EVALUATION.md), [RESULTS_EXPECTATIONS.md](RESULTS_EXPECTATIONS.md), [SUBMISSION.md](SUBMISSION.md)
- [EvidenceStore schema](contracts/evidence-store.schema.json) and [integration format](docs/shared-format.md)
- [Synthetic data](data/synthetic-dataset/README.md) and [VehiDE download/source notes](data/vehide/README.md)

Keep `.env`, credentials, real claims, local environments, caches, downloaded models and VehiDE images/annotations out of Git. The project uses synthetic demonstration data. A local CPU deployment is supported; no external inference service is required.
