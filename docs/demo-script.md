# Demo script (5–8 minutes) — Mahdi leads, Yahya explains the policy side

## Before the demo (10 minutes before)

1. Open WSL in the project folder:
   `PYTHONPATH=src streamlit run app/streamlit_app.py`
2. Open http://localhost:8501 and process **CLM-SYN-001** once. The first run is slower.
3. In the sidebar, click **Clear claim history** and leave **Check file reuse** OFF.
4. Plan B if the laptop fails: show `results/intake-evaluation.md` and `results/intake/CLM-SYN-003.json`.

## 0:00 – The problem (30 s, Mahdi)

> "A claim handler must cross-check photos, forms, quotes and the contract. That is slow,
> and easy to get wrong. VeriClaim does this cross-check automatically, and every conclusion
> points to its proof."

## 0:30 – Architecture (45 s, Mahdi)

Show the architecture image.
> "Each specialist reads only its own kind of file: the form, the documents, the photos. Each one
> writes facts with an ID into the **EvidenceStore**. The decision engine reads **only**
> the EvidenceStore, never the raw files. The control flow is normal code, not an AI."

## 1:15 – Normal claim: CLM-SYN-001 (1 min, Mahdi)

Test cases → CLM-SYN-001 → **Process claim**.
- Show the photo and the estimate on the right.
- Scroll to the **EvidenceStore** table: `ev-image-left-side-damage`, `ev-pdf-estimate-amount` = 1850.
- Fraud risk **0.05 low**, consistent, no review needed.
- *(Yahya)* "The policy side adds clauses C-01 and C-05: covered, 1850 − 300 = **1550 EUR**."

## 2:15 – Suspicious claim: CLM-SYN-003 (1 min 30, Mahdi)

Select CLM-SYN-003 → Process.
- Fraud risk **0.90 high** → **fraud review**.
- Read 2 signals aloud: "Declared 9800 EUR vs estimate 1850 EUR (×5.3)" and
  "the estimate is dated **before** the accident".
- Point at the evidence IDs after each signal: "every reason is cited".
- Say clearly: **"A high score is not proof of fraud. Clause C-04 says it requires a review by a person."**

## 3:45 – Robustness: break it live (1 min, Mahdi)

1. CLM-SYN-001 + **Remove the repair estimate** → human review, C-03, "missing evidence is not fraud".
2. CLM-SYN-001 + **Hide an instruction for the AI in the estimate** → detected, ignored, human review.
> "When a file is missing, broken or manipulated, the system never crashes and never makes up an answer.
> It says what is wrong and sends the claim to a person."

## 4:45 – Human in the loop (45 s, Mahdi)

Review queue → open the fraud case → enter a name, choose "Open a fraud investigation", add a note, **Save**.
> "Every decision by a person is saved with the name and the time: this is the audit trail."

## 5:30 – Measurements (1 min, Mahdi then Yahya)

Evaluation dashboard.
- 4 supplied cases + **74 generated held-out claims** (dev 37 used to fix bugs, test 37 only for numbers).
- Routing 100%, fraud precision/recall 100%, 100% valid citations, 0 schema errors, p95 ≈ 80 ms, 0 EUR per claim.
- **Say the limit yourself, before the judges do:** "We wrote the generator too, so this shows robustness to
  formats and wording, not real-world accuracy. The fraud weights are hand-set; the margin is thin (0.62 vs 0.60)."
- *(Yahya)* policy RAG metrics, decision accuracy, citation checker.

## 6:30 – Limits and next steps (30 s)

- Real photos: CLIP zero-shot is a first step; the next step is a detector trained on VehiDE.
- Fraud weights: learn them from labelled data instead of setting them by hand.
- Audio statements and scanned PDFs (OCR) are not supported yet.

## Answers to the expected jury questions (SUBMISSION.md)

| Question | Short answer |
| --- | --- |
| What is deterministic, what is probabilistic? | Intake, extraction, checks, fraud score and the workflow are deterministic code. CLIP (photos) and the policy LLM (Yahya) are probabilistic, and their outputs are validated before use. |
| How do you stop the arbiter from using raw files? | It receives only the EvidenceStore dict (`raw_files_needed_downstream: false`). Test: run it after the files are deleted. |
| How do you detect an invented citation? | `validate_store` rejects any `evidence_ids` that does not exist (tested in `ValidatorTests`). |
| Which cases must go to a person? | Missing or unreadable evidence (C-03), material contradictions or a high score (C-04), invalid forms, hidden AI instructions. |
| What did you measure, and what not? | Measured: routing, fraud P/R/F1, extraction per field, citations, latency, failures. Not measured: real fraud prevalence, real photos (VehiDE script ready), fairness. |
