# T1.5 · Wi-Fi outage and MQTT recovery

- **task:** [T1.5](../../docs/tasks.md). Owner Tran Le Tuan Anh, reviewer Ngo Duc Anh.
- **date:** 2026-12-10, about 07:22 to 07:27 UTC
- **device:** `esp32-01` on USB power, AWS dev, boot `boot-bbb27c79ad3a0c26`
- **result:** PASS. No sample was lost: `seq` 583 to 586 are complete in both DynamoDB and S3.

## Procedure

Wi-Fi was switched off while the ESP32 stayed powered over USB. Before that, sample 583 had its PUBACK and the queue was empty. Wi-Fi was switched on again after the board had queued samples in RAM. The serial log was watched until the queue drained.

## What happened

Times in brackets are ESP32 uptime in milliseconds, from the serial log.

| Stage | Serial log | Screenshot |
| --- | --- | --- |
| Before | (60959) `ACK matched` for 583; `A_STATE` shows `queue 0`, `pending 0`, `dropped 0` | `wifi-outage-start.png` |
| Wi-Fi off | (73949) `WiFi disconnected`, then the MQTT session closes. The board keeps retrying Wi-Fi | `wifi-outage-start.png` |
| During the outage | (180629) 585 queued, 2 samples waiting. The DNS lookup for the IoT endpoint fails, the send attempt times out after 6.2 s, and the board keeps the data: `queue 2`, `pending 1`, `dropped 0` | `wifi-outage-buffering.png` |
| Wi-Fi back | (240629) 586 queued, 3 samples waiting. (240699) Wi-Fi connected, (244959) MQTT connected in session 4 | `wifi-outage-recovery.png` |
| Drain | (246189) PUBACK for the pending sample 584. (247409) PUBACK for the batch 585 to 586. `A_STATE` shows `queue 0`, `pending 0`, `dropped 0` | `wifi-outage-recovery.png` |

Wi-Fi was down for 166.75 s (73949 to 240699 ms). The last PUBACK came 2.45 s after the MQTT connection.

## Cloud check

Each sample was looked up by key in DynamoDB (`pk = dev#esp32-01`) and in S3 under `raw/env=dev/source=real/run_id=esp32-dev-01/device_id=esp32-01/`:

| `seq` | DynamoDB `complete` | `stored_ts` (UTC) | S3 object |
| --- | --- | --- | --- |
| 583 | true | 07:23:05.5 | `seq=583.json`, 404 bytes |
| 584 | true | 07:26:10.7 | `seq=584.json`, 404 bytes |
| 585 | true | 07:26:12.0 | `seq=585.json`, 402 bytes |
| 586 | true | 07:26:12.0 | `seq=586.json`, 404 bytes |

584 to 586, the samples taken while the board was offline, were all stored within 2 s of each other after the drain. Screenshots of the DynamoDB console for 583 and 586: `wifi-dynamodb-583.png`, `wifi-dynamodb-586.png`.

## Limits

- One short outage (under 3 minutes, 3 queued samples). A longer outage would fill more of the 20-sample queue but follows the same code path; past 20 samples the oldest are dropped and counted in `dropped`.
- The samples were matched by key only. Their hashes were not compared with the content the board logged, because the serial log was kept as screenshots, not as a text file.
- The log comes from the firmware build of that day, which printed more lines per cycle (`Queued`, `Prepared`, `Attempt elapsed_ms`) than the current one. The `A_STATE` lines are the same.
- The endpoint name in `wifi-outage-buffering.png` is blacked out.
