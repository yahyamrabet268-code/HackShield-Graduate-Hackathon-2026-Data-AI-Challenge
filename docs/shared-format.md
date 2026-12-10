# Shared format: claim intake ↔ policy reasoning

Proposal from Mahdi (intake, evidence, fraud, screen) for Yahya (policy RAG,
decision, workflow, evaluation). Please confirm or change it before we connect.

## 1. The handover function

```python
from vericlaim.evidence_builder import build_evidence_store

store = build_evidence_store(raw_claim, base_dir, allowed_root=data_dir)
```

- `raw_claim`: a claim dict, in the format of `data/sample-claim/claim.json`
  **or** `data/synthetic-dataset/claims.json` (both are accepted).
- `base_dir`: the folder the attachment paths are relative to.
- `allowed_root`: files outside this folder are refused (default: `base_dir`).
- `history=ClaimHistory()` (optional): detects a file already used in another claim.
- It **never raises** on bad input. Problems go to `store["processing"]["errors"]`.
- No LLM and no network. Pillow / pypdf / CLIP are optional, and each one only adds more evidence.

## 2. What the EvidenceStore contains

It follows `contracts/evidence-store.schema.json` exactly. It also has
some extra blocks, which the schema allows:

| Field | Content |
| --- | --- |
| `evidences[]` | `evidence_id`, `source_type` (`form`/`image`/`pdf`), `claim`, `confidence`, `source_ref`, `attributes` |
| `fraud.score` / `fraud.signals` | As in the schema. Signals are strings and cite evidence IDs in `[...]` |
| `fraud.level` | `low` / `medium` / `high` / `unknown` (`unknown` = key evidence missing) |
| `fraud.details[]` | `code`, `weight`, `description`, `evidence_ids` |
| `consistency.status` / `issues` | As in the schema |
| `consistency.details[]` | `code`, `severity` (`low`/`medium`/`high`), `message`, `evidence_ids` |
| `processing.status` | `complete` / `partial` / `invalid_input` / `schema_invalid` |
| `processing.errors[]` | `code` (`invalid_input`, `low_quality`, `extraction_failed`, …), `stage`, `message`, `source_ref` |
| `processing.missing_documents` | e.g. `["repair_estimate"]` |
| `processing.review_flags[]` | `code`, `route_hint` (`human_review`/`fraud_review`), `reason`, `evidence_ids`, `clause_hint` |
| `processing.policy_id`, `incident_type` | Copied from the form so the policy side can pick the policy |
| `processing.agents` | Per agent: `status`, `ms`, `runs` (for latency and failure-rate metrics) |

### Evidence IDs you can rely on

| ID | Attributes |
| --- | --- |
| `ev-form-incident-date` | `incident_date` (ISO) |
| `ev-form-incident-type` | `incident_type`: `collision`, `mechanical_failure`, `theft`, `glass`, `other` |
| `ev-form-description` | `description` |
| `ev-form-estimated-amount` | `amount_eur` (declared by the customer) |
| `ev-form-policy-id` | `policy_id` |
| `ev-form-declared-at`, `ev-form-location` | when present |
| `ev-form-attachments` | `files[]` with `sha256`, `damage_photos`, `repair_estimates` |
| `ev-form-missing-<what>` | the absence of a document. Cite it for a C-03 human review |
| `ev-form-file-reused-<n>` | the file was already used in another claim (only with `history`) |
| `ev-pdf-estimate-amount` | `amount_eur` from the repair estimate (total incl. VAT). **Use this for the payout** |
| `ev-pdf-estimate-date`, `-zone`, `-reference` | `document_date`, `zone`, `reference` |
| `ev-pdf-estimate-suspicious-instructions` | the document tried to give orders to an AI (prompt injection) |
| `ev-image-<name>-damage` / `-clear` | `view`, `zone`, `severity` (`none`…`severe`), `damage_detected`, `method` |
| `ev-image-<name>-received` / `-unusable` / `-not-a-vehicle` | real photos: quality and CLIP results, EXIF date and software |

The contract evidence (`source_type: "contract"`, e.g. `ev-contract-c-01`) is **added by the policy side**.

## 3. How the policy side should use the flags (suggestion)

1. `processing.status == "invalid_input"` → `needs_human_review`.
2. Any flag with `route_hint == "fraud_review"` → route `fraud_review`, cite `C-04`. Never decide "fraud".
3. Any flag with `route_hint == "human_review"` → route `human_review`, cite `C-03`.
4. Otherwise, coverage from policy + clauses. Payout = `ev-pdf-estimate-amount` − deductible (`C-05`).
5. Exclusions (e.g. `mechanical_failure` → `C-02`) can still give an automatic `not_covered`.

Results on the four supplied cases (`results/intake/*.json`):

| Case | fraud level / score | consistency | review flags |
| --- | --- | --- | --- |
| CLM-SYN-001 | low / 0.05 | consistent | none |
| CLM-SYN-002 | unknown / 0.19 | ambiguous | human_review (C-03), estimate missing |
| CLM-SYN-003 | high / 0.90 | inconsistent | fraud_review (C-04) |
| CLM-SYN-004 | low / 0.10 | consistent | none |

## 4. What the screen expects from the workflow

`app/streamlit_app.py` uses this function automatically, once it exists:

```python
# src/vericlaim/workflow.py  (policy side)
def process_claim(raw_claim: dict, base_dir, *, allowed_root=None) -> dict:
    return {
        "evidence_store": store,   # intake store + contract evidence
        "decision": {              # RESULTS_EXPECTATIONS.md format
            "claim_id": "...", "decision": "covered|not_covered|undetermined",
            "route": "automatic|human_review|fraud_review",
            "fraud_score": 0.05, "fraud_signals": [...],
            "eligible_amount_eur": 1550, "citations": ["ev-...", "C-01"],
            "confidence": 0.9, "needs_human_review": False,
            "explanation": "...", "letter": "optional draft letter",
        },
    }
```

The screen puts every claim routed to a person into the review queue
(`vericlaim.review_queue.ReviewQueue.submit(store, decision)`).

## 5. Fraud score: how it works

`score = 1 − (1 − 0.05) × Π(1 − weight)` over the signals found ("noisy-OR").
Every signal adds risk, no single signal reaches 1, and each one is cited.

| Signal | Weight |
| --- | --- |
| Declared amount > 1.5 × estimate | 0.60 |
| Estimate dated before the incident | 0.60 |
| Claim declared before the incident | 0.60 |
| Photo EXIF date before the incident | 0.60 |
| Same file already used in another claim | 0.35 |
| Instructions for an AI hidden in a document | 0.30 |
| Description says "major" but photos show less | 0.20 |
| Photo saved by editing software (EXIF) | 0.20 |
| Declared damage not visible on the photo of that area | 0.15 |
| Estimate parts do not match the damaged area | 0.15 |
| Amount 1.15–1.5 × estimate | 0.15 |
| Declared > 30 days after the incident | 0.15 |
| Vague circumstances ("overnight", "no witness") | 0.10 |
| Amount above 5000 EUR | 0.10 |
| Estimate about bodywork for an engine claim | 0.05 |

Levels: `< 0.30` low, `< 0.60` medium (human review), `≥ 0.60` high (fraud review).
One material contradiction is enough to reach the threshold (C-04). A score is a
reason to look again, **not proof of fraud**. Weights are set by hand and must be
re-checked on real data.

## 6. Known limits

- SVG images: vector analysis. It finds red damage markers, measures their area and reads
  the view labels. This works for the synthetic illustrations only.
- Real photos: quality checks (size, brightness, blur), EXIF metadata, and optional CLIP
  zero-shot analysis (is it a car, damaged or not, damage type, view). CLIP cannot tell
  left from right and is not a trained damage detector. `scripts/evaluate_vision_vehide.py`
  measures it on VehiDE.
- PDF: text PDFs via `pypdf`. Scanned PDFs need OCR (not supported → `low_quality`).
- Audio statements are refused with `invalid_input` (not in scope).
