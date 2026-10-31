# Evidence · Verification records

## Purpose

Let another person trace what was tested, under which conditions, and why a conclusion is justified. Keep **passed, failed and insufficient-data** results, not just screenshots of successful runs. No real results have been collected here yet.

## Before starting

Choose the check and expected outcome before execution. Distinguish illustrations, synthetic fixtures, local tests, live AWS and physical hardware. Completing a lesson does not verify a project requirement.

## Suggested organization after the first run

Create a folder such as `<date>-<experiment>/` only when it has real content. It may contain:

- A note identifying requirement, author/reviewer, commit/versions, configuration, UTC window and fault/recovery steps.
- Original source ledgers, logs, manifests, measurements and relevant photographs of the real circuit.
- Expected versus observed behavior, calculation method, conclusion and limits.

Names such as `run.md`, `manifest.json` and `measurements.csv` are suggestions. Do not create empty output folders or placeholder results in advance.

## Outputs and verification

A reviewer can trace the conclusion to original data and recompute it. Dual-store agreement requires key/hash comparison over the same drained run, not matching count screenshots. A circuit photograph shows a setup; it does not prove sensor accuracy. State incomplete-ledger or invalid-clock limits explicitly.

Review secrets/private account information before committing and describe redactions. Large/private artifacts may stay in shared internal storage with stable links and appropriate integrity identifiers. Never use AI-generated measurements as evidence. For a CV, publish appropriate results and explain known limits.
