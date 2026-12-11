# Firmware

ESP-IDF application for an ESP32 DevKit V1 with an SHT40 sensor, built with PlatformIO. `platformio.ini`, `main/idf_component.yml` and `dependencies.lock` pin the platform and libraries; PlatformIO itself is in `requirements-dev.txt`.

Every 60 s the board:

1. takes the next `seq` from its own flash partition (`seq_nvs`), saving the next value before using this one;
2. reads the SHT40 (I2C, SDA 21, SCL 22, address 0x44). A failed read still becomes a sample, with status `READ_ERROR` and null values;
3. puts the sample in a RAM queue of 20. When the queue is full, the oldest sample is dropped and counted;
4. sends up to 6 queued samples per MQTT message (QoS 1) and deletes them only after the PUBACK for that packet arrives. Connecting, sending and draining the backlog share one 20 s budget per cycle.

TLS needs the correct time, so the board waits for SNTP (`time.google.com`) before it connects. Samples taken before the clock is set are sent as `UNSYNCED` with `sample_ts = null`.

| File | Role |
| --- | --- |
| `main/app_main.c` | 60 s loop: seq, read, queue, send, log |
| `main/sequence.c` | Persistent `seq` in NVS |
| `main/sensor.c` | SHT40 driver with CRC check |
| `main/queue.c` | RAM ring buffer, drop-oldest |
| `main/telemetry.c` | JSON encoder for `contracts/telemetry-v1.schema.json` |
| `main/delivery.c` | Batch, publish, match PUBACK, retry next cycle |
| `transport.c` | WiFi, SNTP and MQTT client on a separate task |
| `tools/prepare_network.py` | Build step: turns `.local/firmware-network.json` into a C header |
| `tools/bench.py` | Records the serial log and checks a long run on the board (see below) |

## Build and flash

From the repository root:

```bash
pio run -d firmware -e p0                                     # build
pio run -d firmware -e p0 -t upload --upload-port COM5        # flash; use your port
pio device monitor -d firmware -e p0 --port COM5              # serial log
```

Without a network config the build still works: the board samples and queues but never connects. This is how CI builds it.

## Connect it to AWS

1. Deploy the dev stack and put the device certificate in `.local/certs/esp32-01/` (see `infra/README.md`).
2. Copy `firmware/network.example.json` to `.local/firmware-network.json`. Set `enabled` to `true`, fill in the 2.4 GHz WiFi name and password, and set `mqtt_endpoint` to the output of `terraform -chdir=infra output -raw iot_endpoint`.
3. Build and flash again.

The certificate and private key are compiled into the binary, so `.local/`, `firmware/.pio/` and any binary built with real keys stay out of Git.

A healthy board prints two lines per minute, for example:

```text
I (60123) app: seq=627 OK 33.88 C 58.18 %RH 2026-12-10T08:17:30Z | queue=1 dropped=0
I (61021) delivery: sent 1 sample(s) seq=627-627, ACK in 890 ms | queue=0 pending=0
```

When the network is down the second line becomes `not sent: ... retry next cycle` and `queue` grows by one per minute. After three failed sensor reads in a row the board warns `Three consecutive sensor read errors`.

The `A_BOOT`, `A_SAMPLE` and `A_STATE` lines carry the same data as JSON, one per boot, per sample and per send attempt. `tools/bench.py` reads them.

## Check a long run with `bench.py`

The unit tests cannot show that the board really samples every 60 s for hours, or loses nothing during a WiFi outage. `bench.py` records the serial log with the laptop's UTC time on each line, then checks it:

```bash
python -m firmware.tools.bench capture runs/p0-01 --port COM5   # record until Ctrl+C
python -m firmware.tools.bench p0 runs/p0-01                    # 100-cycle check
```

`p0` looks at the last boot in the log and writes `p0-report.json`: whether 100 samples arrived 60 s apart (within 1 s), whether any `seq` repeats, and when the queue first overflowed. The status is `READY_FOR_REVIEW`, `FAIL`, or `INSUFFICIENT_EVIDENCE` when the run is too short or the network was off.

For a WiFi outage test, mark the moments in a second terminal while `capture` runs (`python -m firmware.tools.bench mark runs/out-01 wifi_off`, then `wifi_on`, `wifi_recovered`, `end`). Add a `run.json` (fields as in `setUp` of `tests/test_bench_evidence.py`, with `task` set to `T1.5`), and `dynamodb.jsonl` and `s3.jsonl` exported from both stores. `report` then compares every sample the board logged with both stores by `seq` and hash, and writes `manifest.json` with the loss and downtime.

## Tests

`tests/test_firmware_delivery.py` and `tests/test_firmware_sequence.py` compile the firmware logic with gcc and run it on a PC; `tests/test_bench_evidence.py` checks `bench.py` on made-up logs (see `tests/README.md`).
