# Simulator · Virtual sources and runner

## Purpose

A owns the runner, inventory/manifests and load runs. B supports identities/transport; C supports measurement/reconciliation. Virtual sources test load; they never replace real-sensor evidence.

## Before starting

Distinguish identity from connection, messages from samples, and publish from completed storage. Agree on schema, certificate/policy handling, rate, budget and stop conditions before running.

## Suggested first steps

1. Send from one virtual source using the team-designed schema; record created samples and transmission attempts.
2. Use separate identities/connections and measure actual peak concurrency.
3. Add bounded duration/message counts, checkpoints and reproducible manifests.
4. Run ten sources, then one hundred, only after pipeline/permission/fault checks and account gates pass.

Possible files include `runner.py`, `inventory.example.json` and `manifest.py`. Create examples when needed and label them as synthetic; keep real private keys outside Git/state/CI.

## Outputs and verification

Ten and one hundred identities, three five-minute runs per level, one sample/message/minute, with reconnect behavior. Follow the guide's ramp/send-slot rules, drain between runs and report actual peak connections separately. Keep CPU/RAM, connection-minutes, message/sample rates, errors, costs, manifests and final reconciliation for all six runs. The 1,000-source extension is deferred.
