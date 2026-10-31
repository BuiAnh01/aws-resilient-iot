# Analytics · Reconciliation and queries

## Purpose

C owns Athena/Parquet, benchmarks and reconciliation. B supplies raw data and dual-store status; A supplies source ledgers and run manifests. No SQL, dataset or benchmark results exist yet.

## Before starting

Understand sample keys/hashes, UTC run windows, open versus closed datasets, columnar storage and scanned bytes. Equal row counts do not prove equal content. Agree on run closure and queue drain before comparing results.

## Suggested first steps

1. Make a tiny paper example with a missing key, extra key and changed content under the same key.
2. Agree on three equivalent query questions across the storage paths.
3. After a real run is closed and reconciled, define the catalog and manually convert raw data to Parquet with CTAS.
4. Measure each query path, keeping runtime, bytes/capacity and actual results.

Possible files include `reconcile.py`, `queries.sql` and `create_parquet.sql`. These are suggestions, not files or fixtures available for reuse.

## Outputs and verification

Compare complete source set G with final set F present in both stores by key/hash. Report insufficient data when the source ledger is incomplete. Benchmark the same closed dataset, five runs per question/path, with Athena result reuse off; report median/min/max and record configuration. Use a new output generation for late data or reruns. Do not assume Parquet must be faster on a small dataset, or infer a 24-hour/99.9% result from a short bench run.
