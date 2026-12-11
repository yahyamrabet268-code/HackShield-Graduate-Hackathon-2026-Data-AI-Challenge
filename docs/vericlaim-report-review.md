# VeriClaim submission report - TEAM REVIEW DRAFT

## 1. Release status and mandatory team review

REVIEW DRAFT - not approved for submission. Prepared on 11 December 2026 by compiling the existing local implementation, teammate report material, saved experiments and release checks. No feature, model, scoring rule, fixture or evaluation logic was changed during release packaging. A Git attribute was added to preserve LF checkout bytes for the original contract.

Project: VeriClaim. Provisional branch: BRANCH_tetouanelit, explicitly approved by the user. The exact registered squad name remains unconfirmed. Base local integration commit: 17b29315e5c39803f9132e2d7d2c18d39eb42aaa. The release includes local changes not represented by that commit; the reviewed file manifest identifies them.

Team fork: https://github.com/yahyamrabet268-code/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge . The fork was verified public during release preparation. No push or submission has been performed.

TEAM REVIEW REQUIRED: confirm the registered name, fill the member table using consented details, and resolve the request for report emails versus the prohibition on committing personal data. Private member emails are deliberately absent from this public-repository draft. Obtain organizer guidance on the outside-help rule and unclear AI-assistance policy; this draft makes no eligibility or unaided-authorship claim.

Safe cutoff: 11 December at noon Morocco time, as requested by the team. A later instruction says midnight; the earlier cutoff is used for planning. Team approval of this text and of submission is outstanding.

| Member | Verified responsibility | Identity/contact status |
| --- | --- | --- |
| Member A | Policy QA, intent routing, local integration | Team to confirm / supply privately |
| Member B | Claim intake, evidence, fraud checks, Streamlit | Team to confirm / supply privately |

## 2. Implemented architecture and starter changes

The assistant classifies a message as a general policy question, explicit claim request or unclear request. A clear policy question stays a question even while a claim is active. Ambiguity triggers clarification; CLI claim routing directs users to the intake flow.

Policy path: Markdown clauses -> portable line references and source SHA-256 -> BM25 retrieval -> local Granite selects allowed clause IDs through constrained JSON -> exact policy wording and citations, or abstention. Retrieval uses BM25 only; embeddings and hybrid search were discussed but not implemented.

Claim path: form plus attachments -> intake validation -> parallel form/document/image specialists -> EvidenceStore -> consistency and fraud checks -> sourced policy facts -> deterministic arbiter -> cited coverage/review decision -> Streamlit display and optional local review queue. The final arbiter receives the EvidenceStore, not the raw attachments.

Intake checks identifiers, dates, monetary fields, file types, file boundaries, size and readability. TXT and text-PDF extraction handles labelled amounts, dates and damaged parts. SVG analysis reads synthetic vector damage marks; optional real-photo analysis combines quality/metadata checks and CLIP. Errors and missing evidence are recorded for review.

The workflow adds verified policy catalog and contract evidence. It uses the extracted repair estimate and the policy deductible with decimal rounding; no LLM calculates the payout. Automatic collision acceptance currently supports the synthetic SVG evidence path. Unsupported/uncertain cases go to a person.

Added to the starter: the src/vericlaim package; CLI QA and intent routes; intake, extractors, evidence validation, checks, policy workflow, history and review queue; Streamlit form/test cases/dashboard/assistant; CPU dependencies and uv lock; synthetic evaluation tooling and regression tests. Principal paths: src/vericlaim/workflow.py, evidence_builder.py, generation.py, intent_router.py, vision.py; app/streamlit_app.py; scripts/evaluate_intake.py and evaluate_vision_vehide.py.

## 3. Data, sources and models

Supplied synthetic material: data/synthetic-dataset/claims.json (four claims), policies.json, the five-clause auto-policy-synthetic.md contract, SVG damage illustrations and TXT estimates. These fixtures establish reproducible software behavior, not real insurance validity. The separate starter sample has a policy reference missing from the integrated catalog and can safely route to review.

Generated synthetic material: scripts/generate_heldout.py creates 37 dev and 37 test examples across 17 scenarios. The saved teammate experiment says dev was used for fixes and test for final intake numbers. This history is from the existing report and artifact; the release preparation did not regenerate, tune on or independently audit those test labels. Rules and generator share an author, so generalization is unproven.

VehiDE source: https://www.kaggle.com/datasets/hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection . The starter notes describe about 13,945 images and cite Apache 2.0; the team must confirm dataset licensing and acknowledge the source before final submission. Downloaded images and full annotation files are excluded from Git and this review package; selected per-image ground-truth labels appear in the saved evaluation results. The saved CLIP run uses validation annotations only, with 20 selected images and seed 7.

Granite: ibm-granite/granite-3.3-2b-instruct-GGUF, file granite-3.3-2b-instruct-Q4_K_M.gguf, about 1.55 GB, via llama-cpp-python on CPU. It selects policy clauses and classifies intent; constrained output is validated before use. Source: https://huggingface.co/ibm-granite/granite-3.3-2b-instruct-GGUF .

CLIP: openai/clip-vit-base-patch32, about 605 MB weights, via Transformers/PyTorch CPU, zero-shot prompts for vehicle/damage/type. Source: https://huggingface.co/openai/clip-vit-base-patch32 . Prompt-group means prevent group-size bias; binary gates and seven-type ranking are separate. Scores and severity heuristics are uncalibrated. Neither model was trained or fine-tuned here. Model revisions are not pinned; model-license confirmation remains a team review item.

Explainable fraud aggregation: 1 - 0.95 * product(1 - signal_weight), with medium review threshold 0.30 and fraud-review threshold 0.60. Weights are hand-set. Missing evidence alone is a review reason, not a fraud signal. A score is a risk indicator, never proof of fraud.

## 4. Actual release verification

The specified existing command was run from the integrated project root: uv run --locked --extra llm --with-requirements requirements-app.txt python -B -m unittest discover -s tests -v . Result: 69 tests passed, no failures or skips, in 3.641 seconds. The intentionally invalid-PDF case emits an EOF warning but passes. Model guard tests use mocks; the suite is not 69 live inference cases.

The existing process_claim workflow was run on all four supplied claims at 2026-12-11T02:17:17.945073+00:00. All four matched expected decision, route and payout. Review rate was 2/4 (50%). Existing store validation, decision-citation references and official Draft 2020-12 JSON Schema checks passed for all four. Every cited contract source file, line range and original-byte hash checked successfully.

UNMET EXPECTATION: a separate comparison against data/synthetic-dataset/expected-results.json found CLM-SYN-003 cites C-04 but omits required C-01. Required-clause completeness passes for three of four cases. Citation-ID existence and schema success do not establish completeness. The missing clause is recorded in expected-results-comparison.json; no implementation, fixture or expectation was changed to hide it.

Streamlit AppTest exercised the initial Test cases page and processing CLM-SYN-001 offline with CLIP disabled and history off. It rendered without exceptions and displayed COVERED / automatic / 1550 EUR. This is an application smoke check, not a browser deployment, concurrency test or complete review-queue test. Live Granite and CLIP inference were not rerun in this release check.

Evidence: results/release-2026-12-11/unit-tests.txt, unit-tests-run.json, synthetic-summary.json, CLM-SYN-001.json through CLM-SYN-004.json, official-schema-check.json, streamlit-smoke.json and runtime.json. Four-case metrics are descriptive fixture checks; do not call them deployment accuracy.

| Claim | Decision / route | Payout | Risk | Clauses |
| --- | --- | --- | --- | --- |
| CLM-SYN-001 | covered / automatic | EUR 1,550 | 0.05 | C-01, C-05 |
| CLM-SYN-002 | undetermined / human_review | none | 0.19 | C-03 |
| CLM-SYN-003 | undetermined / fraud_review | none | 0.90 | C-04 |
| CLM-SYN-004 | not_covered / automatic | none | 0.10 | C-02 |

## 5. Saved experiments, errors and their scope

Earlier intake-component experiment: results/intake-evaluation.json, generated 2026-12-10 15:03:14 (artifact timestamp; timezone not recorded). Supplied/dev/test routing was 1.0; the two generated splits each contain 37 claims and report fraud precision/recall/F1 of 1.0 on 28 labelled examples. Citation validity and store-schema success were 100%. These are historical intake-recommendation results, not a newly rerun integrated coverage benchmark. The 100% values do not establish real-world performance.

The report source describes dev fixes for VAT totals, side-view refinement, amount rounding and weights for material contradictions. This is teammate-authored history, not an independently reconstructed sequence. No evaluation threshold or expectation was changed during release preparation.

Earlier live CLIP validation smoke test, as saved and shown in the chat: 20 attempted / 20 successful / 0 failed; vehicle gate accepted 20/20; end-to-end damage recall 15/20 (75%); gated top-1 label membership 4/20 (20%); classification-only membership 5/20 (25%). All images are damage-positive. Damage precision and false-positive rate are null/unmeasured; no healthy controls exist in this run. This is neither full multilabel accuracy nor object-detection mAP.

Concrete vision error: 15102020_085343image84950.jpg is annotated with missing_part and scratch, while the saved predicted type is torn. The low type-membership result is a known baseline limitation. No real fraud/coverage false-positive rate was measured. Do not invent a false-positive example from an unlabelled real claim.

Behavior examples: CLM-SYN-001 is accepted using C-01/C-05 and 1850 - 300 = 1550 EUR; CLM-SYN-002 needs documents under C-03; CLM-SYN-003 has amount/date contradictions and routes to fraud review under C-04; CLM-SYN-004 is mechanically excluded under C-02. Earlier app-check evidence also records missing/corrupt evidence routing to human review, and an injected AI instruction routing to review. Those degraded runs were not repeated in this release run.

## 6. Runtime, latency, cost and reproducibility

Verified release runtime: Ubuntu/WSL Linux x86_64, Python 3.12.13. Packages: Streamlit 1.68.0, Pillow 13.0.0, pypdf 7.3.1, Torch 2.14.1+cpu, Transformers 4.57.6, llama-cpp-python 0.3.38. Exact observed metadata is saved in runtime.json; CPU model and total hardware costs were not recorded.

The four sequential workflow calls reported 40.61, 31.32, 39.89, 31.05 ms, respectively (mean 35.72 ms). This is a single synthetic run after imports, with SVG/TXT inputs and no LLM/CLIP inference. It is not a percentile benchmark or model-inclusive end-to-end latency.

Historical intake p95 values in the JSON are 26.59 ms supplied, 53.31 ms dev and 46.28 ms test. They supersede approximate timing prose in the old draft for that experiment only. Historical CLIP inference mean was 103.5 ms and p95 170.2 ms, with initialization/download/warmup recorded separately as 213578.5 ms. Image IO and all background setup downloads were not covered by that inference timing. Hardware/runtime detail for that earlier CLIP run is incomplete.

No paid inference API is required. Zero API fees in a local experiment do not mean zero compute, energy, hardware or operating cost; these costs were not measured. Live Granite latency and total cold installation/model-download time were not benchmarked for this release.

Fresh-clone setup and demo commands are in README.md. uv.lock locks base dependencies; requirements-app.txt uses version ranges applied as a runtime overlay and is not fully fixed by --locked. Model revisions are not pinned. The synthetic demo works without downloading VehiDE or loading a model, but first dependency installation needs package access; model-enabled FAQ/photo inference needs cached weights or internet. No clean-machine or organizer-server installation has been run.

The contract's byte-level hash is pinned. A release .gitattributes rule requests LF checkout bytes for this original file, and the README clone command also disables automatic CRLF conversion. The existing policy bytes and hash guard are unchanged. A manually converted copy can safely disable automatic outcomes. A clean organizer-machine installation has not been tested.

## 7. Limitations, unresolved source risks and final checklist

Supported scope: synthetic automobile collision/mechanical examples, text documents and SVG markers; optional real-photo baseline and local policy QA. No audio, OCR for scanned PDFs, calibrated damage severity, trained detector, production access control, concurrency guarantee or audited fairness. Real-photo automatic acceptance is outside the current workflow path.

Source risks found in review and left unchanged: the workflow's failure-store shape can lack fields indexed by the UI; resubmitting a previously closed review case may preserve its closed status; the dashboard expects results/vision-vehide.json while the saved report is vision-vehide-validation.json; retrieval-only answer fallback can mask a model error. These are source findings, not failures observed in the 69-test or normal-claim smoke runs.

Earlier approaches: small Qwen generation returned NOT_FOUND or omitted valid citations for answerable questions. The team switched to a CPU-sized quantized Granite model and constrained clause selection with verbatim policy rendering. An intent-context regression routed a deductible question to claim; the two-pass router now consults active-claim context only for ambiguity. Kaggle CLI first lacked six, then WSL could not open a browser; authentication and download were completed earlier. These points are confirmed by chat, not a record of offline work.

Chronology verified by Git: f7728b8 (9 Dec) adds local cited policy QA; d390fb0 (9 Dec) adds intent routing/guards, both by the user's author identity. 961fb0b (10 Dec) by the teammate's author identity adds intake/evidence/fraud/Streamlit. Local merge 17b2931 (10 Dec) integrates both branches. Current workflow, vision/evaluation corrections and validation report were local changes at the start of release work. The chat documents joint copy/paste/testing; uncommitted authorship and offline conversations cannot be determined from Git.

Final team tasks: review the missing required C-01 citation on case 003 and this entire draft; confirm exact registered name; supply consented roster contacts through an organizer-approved channel; clarify outside-help/AI assistance; verify external data/model license attribution; rehearse the 5-8 minute demonstration and reviewer interaction; approve the exact release file list and then authorize commit/push/submission. Improvements such as a trained photo detector or calibrated fraud weights are future work and were not added.

At packaging time, no release commit or push has occurred. The provisional branch remains local. Until a reviewed commit is published, a fresh GitHub clone will not contain the current workflow and release evidence. Preserve the integrated local working copy and use the explicit reviewed file list; never push to the central organizer repository.
