#ifndef CO3141_TELEMETRY_ENCODER_H
#define CO3141_TELEMETRY_ENCODER_H
#include <stddef.h>
#include "esp_err.h"
#include "sample.h"

// Consumer của B hiện từ chối >=2048 byte, nên dùng tối đa 2047 byte wire.
// Buffer cần thêm một byte NUL; NUL không được đưa vào độ dài MQTT.
#define TELEMETRY_BUFFER_SIZE 2048u
typedef struct {
    const char *device_id;
    const char *boot_id;
} telemetry_identity_t;

// Encoder không sửa mẫu, không đọc sensor và không cấp seq mới.
esp_err_t telemetry_encode(const telemetry_identity_t *identity,
                           const sample_t *samples, size_t count,
                           bool publish_synced, int64_t publish_epoch_s,
                           char *out, size_t capacity, size_t *out_size);
#endif
