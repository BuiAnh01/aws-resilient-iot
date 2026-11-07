# Firmware · The real device

## Purpose

Read a real sensor on ESP32, identify each sample, buffer it and send through MQTT/TLS. A owns firmware/sequence/store/P0; B provides TLS transport. The current minimal firmware and PlatformIO configuration build successfully on A's machine; sensor acquisition, sequence allocation, buffering and networking remain unimplemented.

## Before starting

Confirm the exact board, sensor, voltages, pull-ups and wiring against datasheets. Select and record an ESP-IDF version. Understand sample versus transmission, RAM buffering versus durable sequence state, and PUBACK versus completed cloud storage. Agree with B on payload, read errors, clock state and ACK events.

## Suggested first steps

1. Read one real sample and report its status. Disconnect the sensor to observe an actual failure.
2. Design sequence allocation that does not reuse identifiers after reboot, independently of the RAM queue.
3. Exercise a small queue locally: which sample is dropped on overflow, how is that counted, and which ACK permits removal?
4. Integrate B's transport, then compare normal operation with network loss and recovery.

Possible files include `main.c` for the application, `sensor.c` for readings, `sample_queue.c` for buffering and `sequence.c` for identifier allocation. Create them only when their responsibilities become clear. Names, interfaces and build layout are suggestions, not inherited contracts.

## Outputs and verification

Use the internal guide's Tier 0 criteria: one sample/minute, read status/three-error warning, durable sequence numbers, RAM capacity 20, catch-up batches up to six, ACK/retry/reconnect, a ten-minute WiFi outage and 100 real P0 cycles. Keep wiring, versions, source ledger, retained/dropped samples and observed results in `evidence/`. RAM buffering does not promise sample survival after power loss. Without a reference instrument, do not claim verified sensor accuracy.

## Minimal firmware build

Current application: prints one startup log message.
Sensor acquisition and networking are not implemented yet.

### Build environment

- PlatformIO Core: 6.2.0
- Platform: espressif32@8.0.0
- Framework: ESP-IDF 6.1.0
- Board profile: esp32doit-devkit-v1
- Environment: p0
- Configured flash size: 4 MB

### Build

From the repository root, with PlatformIO Core installed:

    pio run -d firmware -e p0

The firmware build completed locally with exit code 0.

### Configuration

Source code is in firmware/main.
sdkconfig.defaults selects 4 MB flash.
This build requires no Wi-Fi credentials, certificates or AWS access.
