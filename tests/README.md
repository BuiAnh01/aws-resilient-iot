# Tests · Executable checks

## Purpose

Keep tests the team writes to check behavior and prevent regressions. Component owners write relevant checks and request peer review. No framework or tests are preinstalled.

## Before starting

For each check, state the initial state, inputs, expected behavior and observations needed for a conclusion. Distinguish unit/local, live AWS integration and physical hardware checks. A passing mock does not prove real TLS, permissions or latency.

## Suggested first steps

1. Pick a specific risk: sequence reuse after reboot, queue overflow, an invalid array element, redelivery or a partial dual-store write.
2. Test the normal case and the most meaningful boundary/failure case.
3. Run small local checks before integration; retain a focused regression test for important logic.
4. Identify what requires a real AWS or hardware test.

Possible files include `test_validation.py`, `test_dual_write.py` or C queue/sequence tests, depending on team choices. Add a framework only when useful. Do not inherit the old repository's test layout automatically.

## Outputs and verification

Commands actually run, expected outcomes and regression checks for repaired faults. Test code belongs here; result logs and provenance belong in `evidence/`. Label fake inputs and never present them as measurements.
