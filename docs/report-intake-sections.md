# Report sections — intake, extraction, fraud, interface (Mahdi)

For the final PDF report (Yahya compiles it). The numbers come from
`results/intake-evaluation.md` (regenerate with `scripts/evaluate_intake.py`).

## 1. Claim intake and validation

A claim arrives as a JSON form plus files, from the web form or the test data.
`claim_intake.py` accepts both supplied formats. It checks the claim ID, policy ID,
incident date and amount, then classifies each file by extension (image, document;
audio is refused for now). It refuses files outside the claim folder, empty files,
files over 15 MB and unsupported types. An invalid form never stops the run: the
store is still produced, with `processing.status = invalid_input` and a human-review flag.

## 2. Extraction (three modalities)

| Modality | Method | Output |
| --- | --- | --- |
| Form | Direct read of declared fields | Date, type, description, amount, policy, file list with SHA-256 |
| Documents (TXT, text PDF) | Label/value parsing; French and English labels; amounts like `1 850,00`, `1.250,50 €`, `EUR 2,340.00`; ISO, European and written dates; total *including* VAT preferred | Amount, date, damaged parts, reference |
| Synthetic images (SVG) | Vector analysis: red damage markers, damage area / image area → severity; view from title, then description | View, zone, severity, damage yes/no |
| Real photos (PNG/JPG/WEBP) | Quality checks (resolution, brightness, blur), EXIF (capture date, editing software), optional CLIP zero-shot (vehicle?, damaged?, damage type, view) | Usable yes/no, damage, metadata |

The specialists run in parallel threads. Each one returns evidence and errors; a
crashing specialist is recorded as `extraction_failed`, and the run continues.

## 3. Consistency checks and fraud score

The checks read **only the EvidenceStore**. They detect:
- missing documents (estimate, photo, description) → human review (C-03, never fraud);
- material contradictions: declared amount vs estimate, estimate or photo dated before the
  incident, claim declared before the incident → fraud review (C-04);
- weaker inconsistencies: damage described but not visible, exaggerated severity, estimate parts
  vs damaged area, vague circumstances, large amounts, late declarations;
- integrity: instructions for an AI hidden in a document (prompt injection), files reused across
  claims (SHA-256, optional history), photos saved by editing software.

Score = 1 − 0.95 × Π(1 − wᵢ). Thresholds: 0.30 (medium → human review) and 0.60
(high → fraud review). Each signal has a weight, an explanation and the cited evidence IDs.
The output always says that a score is not proof of fraud.

## 4. Interface

Streamlit, five pages:
1. **Test cases**: supplied and held-out claims, plus a "degrade on purpose" menu (remove a file, shift a
   date, inflate the amount, corrupt a photo, hide an AI instruction).
2. **New claim**: guided form with uploads. Files are stored in a temporary folder, outside Git.
3. **Review queue**: claims routed to a person; the reviewer records a decision and a note; full audit trail.
4. **Evaluation dashboard**: metrics, confusion matrix, score per claim, errors; can rerun the evaluation.
5. **Assistant**: intent routing to policy Q&A or claim intake (uses the policy-RAG modules when merged).

## 5. Evaluation protocol

- **Supplied cases** (4): expected routing from `expected-results.json`.
- **Held-out synthetic claims** (`scripts/generate_heldout.py`): 17 scenarios, 37 claims per split,
  new wording in two languages, TXT and PDF estimates, several number and date formats, other views and
  damage sizes, injected contradictions and degraded files. Labels known by construction.
  `dev` (seed 1) was used to fix bugs; `test` (seed 2) was run once for the final numbers.

| Metric | supplied | dev | test |
| --- | --- | --- | --- |
| Routing accuracy (intake recommendation) | 100% | 100% | 100% |
| Fraud precision / recall / F1 (threshold 0.60) | 100 / 100 / 100% | 100 / 100 / 100% | 100 / 100 / 100% |
| Missing-document detection | 100% | 100% | 100% |
| Field extraction (amount, dates, image view/severity) | – | 100% | 100% |
| Valid citations / schema errors | 100% / 0 | 100% / 0 | 100% / 0 |
| Latency p95 | ≈ 50 ms | ≈ 125 ms | ≈ 80 ms |
| Cost per claim | 0 EUR | 0 EUR | 0 EUR |

Bugs found on `dev` and fixed before running `test`: the total "incl. VAT" label was ignored; a generic
"side" view was not refined to left/right; a generator label kept cents that the document had rounded;
single material contradictions scored 0.43, below the threshold, so their weights were raised to 0.60,
in line with C-04.

## 6. Limits and risks

- **Same author bias**: we wrote both the rules and the generator. The 100% shows robustness to formats and
  wording, not real-world accuracy.
- **Thin margin**: fraud cases score 0.62–0.75 against 0.60. The weights are hand-set; with labelled real data
  they should be learned (for example by logistic regression on the same signals) and calibrated.
- **Photos**: SVG analysis works only on the synthetic illustrations. CLIP is zero-shot. It is not a trained
  detector, cannot tell left from right, and has not been measured yet on real photos
  (`scripts/evaluate_vision_vehide.py` is ready for VehiDE).
- **Fairness**: no personal attributes are used by the score; this was not audited further.
- **Not supported**: audio statements, scanned PDFs (OCR), multi-page estimates with several totals.
- **Latency/cost**: everything runs locally on CPU; CLIP adds about 0.4 s per real photo after an
  initial 9 s model load (600 MB download the first time).
