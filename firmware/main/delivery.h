#ifndef CO3141_DELIVERY_H
#define CO3141_DELIVERY_H
#include "queue.h"
#include "telemetry.h"
#include "transport.h"

#define DELIVERY_BUDGET_MS 20000
typedef struct {
    sample_t pending[STORE_BATCH_MAX];
    size_t pending_count;
    // Cùng boot_id tồn tại suốt lần boot; sample_ts không được sửa khi retry.
    telemetry_identity_t identity;
    uint64_t acknowledged_samples;
    uint64_t ignored_acks;
} delivery_t;

esp_err_t delivery_init(delivery_t *delivery, telemetry_identity_t identity);
// Một task sở hữu cả queue và delivery. Không gọi từ callback MQTT.
// Mỗi lần gọi dùng duy nhất một deadline cho connect/publish/ACK/drain.
esp_err_t delivery_flush(delivery_t *delivery, sample_queue_t *queue);
#endif
