#ifndef CO3141_TELEMETRY_ENCODER_H
#define CO3141_TELEMETRY_ENCODER_H
#include <stddef.h>
#include "esp_err.h"
#include "sample.h"

// The consumer rejects payloads of 2048 bytes or more, so the wire limit is 2047 bytes
// plus one NUL byte in the buffer (the NUL is not sent).
#define TELEMETRY_BUFFER_SIZE 2048u
typedef struct {
    const char *device_id;
    const char *boot_id;
} telemetry_identity_t;

// Encode samples as telemetry-v1 JSON. Does not change the samples.
esp_err_t telemetry_encode(const telemetry_identity_t *identity,
                           const sample_t *samples, size_t count,
                           bool publish_synced, int64_t publish_epoch_s,
                           char *out, size_t capacity, size_t *out_size);
#endif
