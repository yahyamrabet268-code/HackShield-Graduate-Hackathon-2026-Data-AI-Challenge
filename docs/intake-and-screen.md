# Claim intake, evidence, fraud score and screen — how to run

Everything runs in WSL (Ubuntu) from the repository root.

## Install

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-app.txt
# optional photo model (CLIP), CPU only:
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install "transformers>=4.51,<5"
```

The core (intake, extraction of TXT/SVG, checks, fraud score) needs **no package**.
Pillow adds real photos, pypdf adds PDF, torch + transformers add CLIP.

## Run

| What | Command |
| --- | --- |
| Screen | `PYTHONPATH=src streamlit run app/streamlit_app.py` → http://localhost:8501 |
| One claim to JSON | `PYTHONPATH=src python3 -m vericlaim.evidence_builder data/synthetic-dataset/claims.json --claim CLM-SYN-003` |
| All supplied claims to files | `PYTHONPATH=src python3 -m vericlaim.evidence_builder data/synthetic-dataset/claims.json --out results/intake` |
| Generate held-out claims | `python3 scripts/generate_heldout.py` |
| Evaluation | `PYTHONPATH=src python3 scripts/evaluate_intake.py` → `results/intake-evaluation.md` |
| Photo model on VehiDE | `PYTHONPATH=src python3 scripts/evaluate_vision_vehide.py --limit 200` |
| Tests | `PYTHONPATH=src python3 -m unittest discover -s tests -v` |

Set `VERICLAIM_VISION=off` to disable CLIP.

## Uploads

Accepted: SVG, PNG, JPG, JPEG, WEBP (photos), PDF, TXT (repair estimate), max 15 MB each.
Uploaded files go to a temporary folder, never into the repository. The review queue and the
optional file-reuse history are stored in `~/.vericlaim/`, outside Git.
**Use synthetic data only.**

## Files

| File | Role |
| --- | --- |
| `src/vericlaim/evidence.py` | Shared format, evidence IDs, validator (`validate_store`) |
| `src/vericlaim/claim_intake.py` | Form validation, file type and path checks |
| `src/vericlaim/extractors.py` | Form, document and image specialists |
| `src/vericlaim/vision.py` | Optional CLIP photo analysis |
| `src/vericlaim/checks.py` | Consistency checks, fraud signals and score |
| `src/vericlaim/history.py` | Optional file-reuse detection across claims |
| `src/vericlaim/evidence_builder.py` | `build_evidence_store()`: the one entry point |
| `src/vericlaim/review_queue.py` | Human review queue and audit trail |
| `app/streamlit_app.py` | The screen |
| `scripts/` | Held-out generator, evaluations |
| `tests/test_claim_intake.py`, `tests/test_intake_extras.py` | 33 tests |
| `docs/shared-format.md` | Agreement with the policy side |
