#ifndef CO3141_DELIVERY_H
#define CO3141_DELIVERY_H
#include "queue.h"
#include "telemetry.h"
#include "transport.h"

#define DELIVERY_BUDGET_MS 20000
typedef struct {
    sample_t pending[STORE_BATCH_MAX];
    size_t pending_count;
    // boot_id is fixed for one boot; a retry never changes sample fields.
    telemetry_identity_t identity;
    uint64_t acknowledged_samples;
    uint64_t ignored_acks;
} delivery_t;

esp_err_t delivery_init(delivery_t *delivery, telemetry_identity_t identity);
// Call only from the task that owns the queue, never from an MQTT callback.
// One deadline covers connect, publish, ACK and backlog drain.
esp_err_t delivery_flush(delivery_t *delivery, sample_queue_t *queue);
#endif
