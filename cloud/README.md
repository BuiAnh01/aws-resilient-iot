# Cloud · Ingestion and storage

## Purpose

B owns TLS transport, schema, consumer, validation, idempotency, retry/DLQ, dual-store persistence and logs, integrating with A/C. This area also provides the local text viewer. No implementation or final schema exists yet.

## Before starting

Learn topic/QoS/ACK basics, authentication versus authorization, redelivery, and the consequences of writing two independent services. Agree on sample identity, immutable content, timestamps, trusted device identity and handoffs. Previous repository APIs and field names are not requirements.

## Suggested first steps

1. Write and review a few valid/invalid payload examples, distinguishing samples from send attempts.
2. Exercise validation locally; validate the entire sample array before writing anything.
3. Map possible outcomes when each store succeeds or fails. Decide what must be true before reporting success.
4. Integrate real AWS resources from C, then test retries, duplicate/conflicting samples and denied permissions.

Possible files include a schema, `consumer.py`, `transport.c`, `viewer.py` and storage modules as needed. The team must design/review the schema; no prewritten schema is provided as a solution. Language choices and module boundaries remain team decisions.

## Outputs and verification

Rule → SQS → Lambda, whole-payload validation, stable sample identity, conflict detection and recovery of a missing store on retry. Test the Rule error path separately from source-queue DLQ. The text viewer shows ten recent samples with acquisition/receive/display UTC times and refreshes every ten seconds. Hand C the consumer artifact, its hash, runtime/entry point and required configuration; exchange secrets outside Git. Record live AWS evidence in `evidence/`.
