# Simulator

Load runner that plays 10 or 100 virtual devices against the dev stack. Each device connects with its own AWS IoT certificate and sends one sample per minute for 5 minutes, using the same payload schema as the ESP32. The runner records every sample it generates, so `scripts/reconcile.py` can later check that each one reached both stores.

| File | Role |
| --- | --- |
| `runner.py` | Command line: `plan` writes a device list, `run` runs one load test |
| `limits.py` | Rate limits from the config, and the checks a live run needs |
| `identities.py` | Loads device certificates and checks them before connecting |
| `mqtt.py` | One MQTT/TLS connection per device (paho-mqtt) |
| `checkpoint.py` | SQLite file that hands out `seq` numbers, so a later run never reuses one |
| `inventories/` | Device lists used in the load runs ([T4.4](../docs/tasks.md)): `cohort-100.json`, `cohort-10.json` (its first 10 devices), `sim-001.json` |
| `config.example.json` | Rate limits and the live-run gate |

## How one run works

1. **Ramp:** connect every device, at most 10 CONNECTs per second, within 300 s. If any device fails to connect, the run stops with status `ramp_incomplete` and sends nothing.
2. **Window:** 5 slots of 60 s. In each slot every device sends one QoS 1 message, waits for the PUBACK, closes the connection, and reconnects before the next slot.
3. A sample is written to `generated.jsonl` before it is sent. If its PUBACK never arrives, it stays in the ledger and is not resent; the slot is marked as missed.

The output folder holds:

| File | Contents |
| --- | --- |
| `generated.jsonl` | One line per generated sample: `env`, `device_id`, `seq`, `sample_hash`, payload |
| `events.jsonl` | Every connect and publish attempt and its result |
| `manifest.json` | Status (`completed` only if every slot got every PUBACK), peak connections, connection-minutes, CPU time |

## Try it offline

No AWS needed. CONNACK and PUBACK are simulated, and time is simulated, so it finishes in seconds:

```bash
python -m simulator.runner plan local-test --count 10 --output .local/simulator/local-test.json
python -m simulator.runner run --inventory .local/simulator/local-test.json --seed 3141 \
  --output .local/simulator/local-test-run01
```

Expect `offline: completed (10/10 ready)` and 50 lines in `generated.jsonl`.

## Run against AWS dev

1. **Create certificates** for the cohort and add the devices to `infra/inventory.json`:

   ```bash
   python scripts/provision_sim.py simulator/inventories/cohort-100.json
   ```

   For each device without one, the script creates an active certificate in `.local/certs/<device_id>/` (the layout Terraform reads). It also copies the files to `.local/simulator/private-dev/` (the layout the runner reads) and writes `provisioned.json` there. Running it again keeps existing certificates.

2. **Apply Terraform** (see `infra/README.md`) to create the Things and policies. Each new device adds 4 resources.

3. **Fill in the live config.** Copy `simulator/config.example.json` to `.local/simulator/config.dev.json`. Under `aws_dev`, set the account ID, region and IoT endpoint, the quota headroom you checked in Service Quotas (`available_*`), and a short reference to the evidence for quotas, generator machine, budget and pipeline. Then set `approved` to `true`. The runner refuses a live run until all of these are filled and the limits fit within the headroom.

4. **Run, then reconcile** once the queue has drained:

   ```bash
   python -m simulator.runner run --live --inventory simulator/inventories/cohort-10.json \
     --approved-inventory infra/inventory.json --config .local/simulator/config.dev.json \
     --private-dir .local/simulator/private-dev --checkpoint .local/simulator/dev-seq.sqlite3 \
     --seed 3141 --output .local/simulator/dev-cohort10-run01 --init-checkpoint
   python scripts/reconcile.py .local/simulator/dev-cohort10-run01
   ```

   Use `--init-checkpoint` only on the first run; later runs reuse the same checkpoint so `seq` keeps increasing. Use a new output folder each time.

`reconcile.py` prints one line per missing or mismatched sample and ends with, for example, `50/50 samples complete in DynamoDB and S3 with matching hash`.

Results of the six accepted runs and one failed run: [`evidence/T4.4/run.md`](../evidence/T4.4/run.md). Certificates, keys and the checkpoint stay in `.local/`, outside Git.
