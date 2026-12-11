# VeriClaim release checklist - team review required

Safe cutoff: **11 December 2026, noon Morocco time**. A later instruction says midnight; use noon for planning.

## Ready locally

- [x] Integrated local version preserved; no reset, stash, clean, rebase or discarded changes.
- [x] Origin verified as the team's public fork: `yahyamrabet268-code/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge`.
- [x] User explicitly approved provisional `BRANCH_tetouanelit`; created from local integrated commit `17b29315e5c39803f9132e2d7d2c18d39eb42aaa`.
- [x] Existing suite rerun exactly: **69 passed, 0 failed, 0 skipped, 3.641 s**.
- [x] Four existing synthetic workflows rerun: 001 covered/automatic/EUR 1,550; 002 undetermined/human_review; 003 undetermined/fraud_review; 004 not_covered/automatic. All four outcomes matched.
- [x] All decision citation IDs existed. All four stores passed the official Draft 2020-12 schema. Cited contract files, line ranges and byte hashes checked.
- [x] Streamlit AppTest initial page and normal claim smoke passed offline, with history off and CLIP disabled. No full browser/deployment claim is made.
- [x] README now describes WSL/Python 3.12 setup, demo, test commands, four-case workflow and installation caveats.
- [x] A packaging `.gitattributes` rule requests LF checkout of the existing hash-pinned policy. The policy, source modules, tests and evaluation logic were not changed by release work.
- [x] Seven-page PDF and matching Markdown compiled as TEAM REVIEW DRAFT. The PDF is preserved locally and excluded from the baseline; only the clearly marked draft Markdown is proposed. An approved final PDF is still missing.
- [x] Existing prior app/file evidence copied with provenance distinguished from today's rerun. No models or datasets redownloaded; no training performed.

## Actual and historical measurements

- Current: `results/release-2026-12-11/unit-tests.txt`, `unit-tests-run.json`, four `CLM-SYN-00*.json`, `synthetic-summary.json`, `official-schema-check.json`, `streamlit-smoke.json`, `runtime.json`.
- Earlier browser/degraded/model evidence: `prior-app-checks.json`. Those actions were not all repeated today.
- Earlier VehiDE file inventory: `prior-vehide-file-checks.json`. Dataset contents were not re-audited or packaged today.
- Existing intake metrics: `results/intake-evaluation.json` generated 10 December. These measure intake recommendations on synthetic data, not final real-world coverage decisions.
- Existing live CLIP run: `results/vision-vehide-validation.json`, 20 validation images, seed 7; damage recall 15/20, gated label membership 4/20, classification-only membership 5/20. Positive-only sample: precision/FPR unknown. Do not present it as deployment accuracy.
- Not rerun: live Granite/CLIP inference, whole dataset evaluation, training, clean-machine installation, concurrency, full reviewer save/reopen flow. API fee is not total compute cost.

## Remaining submission items and permissions

- [ ] Resolve or explicitly acknowledge the supplied citation-completeness mismatch: CLM-SYN-003 decision cites C-04 only, while `expected-results.json` requires C-01 and C-04. Three of four cases meet all required clause sets. No code, fixture or expectation was changed to hide this.
- [ ] Confirm the exact registered squad name. `tetouanelit` remains provisional; VeriClaim is the project name.
- [ ] Review and approve **all new submission prose**, including README and report. Replace the review status only after team approval.
- [ ] Complete the report's member/identity/contact table through a privacy-approved route. Do not commit private emails to the public fork just because the report instructions ask for emails; resolve this conflict with the organizer.
- [ ] Clarify whether the event's outside-help restriction allows the AI assistance used in the chat. This release work is checking/packaging only and cannot establish eligibility. Do not claim unaided authorship.
- [ ] Confirm external source/model attribution and applicable licenses. Source links are in the report; dataset license statement is currently attributed to the starter notes, not certified by this release check.
- [ ] Rehearse the 5-8 minute presentation. The original `docs/report-intake-sections.md` and `docs/demo-script.md` contain stale statements; the current README/report supersede them for release review.
- [ ] Approve the exact 30-file baseline list for commit and push to the team fork. Nothing is staged, committed or pushed yet. This approval does not authorize code changes or final submission.

## Known limitations left unchanged

Source review found potential UI errors when a failure-store lacks fields the UI indexes, closed queue cases remaining closed after resubmission, and a dashboard filename mismatch (`vision-vehide.json` versus `vision-vehide-validation.json`). The retrieval-only fallback can mask model errors. These were not triggered by the successful normal-claim smoke check. Real-photo automatic acceptance, OCR/audio, calibrated fraud scores and production concurrency are unsupported/unverified. App dependency overlay and model revisions are not fully pinned.

## Proposed release file list

The companion `release-files.txt` lists exactly 30 baseline paths, including the original eight local files. It is an explicit allowlist, not `git add .`. `release-manifest.json` records hashes and the excluded local draft PDF. The integrated teammate commit and original supplied synthetic fixtures remain in the base repository. Downloaded VehiDE data, environments, model weights, secrets, private emails and local queue/history are excluded. The previous 31-file review ZIP is historical and includes the local draft PDF; it is not the current baseline allowlist.

Before staging, the exact proposed files/diffs were checked for recognizable credentials, private emails, real-data additions and large binary artifacts. This is a targeted release review, not a guarantee that all possible secrets in historic Git objects were audited. Existing Git author metadata is not rewritten.

## After explicit release approval only

From the repository root, review `git status` and the proposed paths, stage only the approved files, review `git diff --cached`, and create a release commit. **Pushing the current HEAD without committing would omit the local code and documents.**

After that reviewed commit exists, the exact push command is:

```bash
git push -u origin BRANCH_tetouanelit
```

This targets only the team fork. No force push and no central-repository push. Verify the remote branch SHA equals the new local commit SHA and that it contains workflow.py, README and test results. Do not call the baseline a complete submission: the approved final PDF and team confirmations remain outstanding. The baseline commit SHA is unknown until approval and commit.

## Two-step baseline and citation procedure

1. After explicit approval of these exact 30 files, stage only the allowlist, inspect the staged diff, commit the tested baseline on BRANCH_tetouanelit (or the exact registered branch if provided), push only to the team fork and verify the remote SHA. Preserve the excluded local PDF; do not submit it as final.
2. Only after the baseline is safely on the fork, start a maximum 15-minute read-only trace of CLM-SYN-003. It already routes to fraud_review; required citations are C-01 and C-04. AI-assisted code changes are not confirmed as allowed. Without that confirmation, show the relevant source location and stop. Baseline approval is not AI-code-change permission.
3. If code changes are expressly permitted, make only a small general relevance-based citation fix, without case-ID hard-coding, unsupported clauses, fixture/expectation edits, route or payout changes. Rerun the four supplied claims and full suite; show the diff/results and stop for separate approval before a second push. If not clean within 15 minutes, keep the pushed baseline unchanged and report 4/4 correct routes and 3/4 complete required clause sets.

Final submission still needs the approved PDF, registered squad-name confirmation, consented roster/contact handling, outside-help/AI-assistance clarification and reviewed source attribution. Noon Morocco time remains the safe cutoff.
