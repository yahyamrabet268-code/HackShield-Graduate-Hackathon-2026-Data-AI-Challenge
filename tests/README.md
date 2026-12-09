# VeriClaim tests

Run the current tests from the repository root in Ubuntu/WSL:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

The policy-loader tests check the five supplied clauses, complete coverage
conditions, source line references, original-file hashes, formatting, and rejection
of malformed inputs. No additional Python packages are required for these tests.

Inspect the loaded clauses as JSON:

```bash
PYTHONPATH=src python3 -m vericlaim.policy_loader --source-root .
```

Add retrieval, unsupported-question, and generated-answer citation tests as those
components are implemented. The supplied synthetic claims will be used when the
claim workflow is connected.
