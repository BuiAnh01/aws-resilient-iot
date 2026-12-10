#ifndef CO3141_QUEUE_H
#define CO3141_QUEUE_H

#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "sample.h"

#define SAMPLE_QUEUE_CAPACITY STORE_CAPACITY
#define SAMPLE_QUEUE_BATCH_MAX STORE_BATCH_MAX

typedef struct {
    sample_t items[SAMPLE_QUEUE_CAPACITY];
    size_t head;
    size_t count;
    uint64_t dropped;
} sample_queue_t;

// Start with an empty queue.
esp_err_t queue_init(sample_queue_t *queue);

// Add a sample; when full, drop the oldest and increment dropped.
esp_err_t queue_push(sample_queue_t *queue, const sample_t *sample);

// Copy up to out_capacity of the oldest samples without removing them.
// out_count receives the number copied.
esp_err_t queue_peek_batch(
    const sample_queue_t *queue,
    sample_t *out,
    size_t out_capacity,
    size_t *out_count
);

// Call only after the PUBACK for this exact packet. Removes by seq, not the first N items,
// because the queue may have dropped some of the batch meanwhile. dropped does not change.
esp_err_t queue_remove_acked(sample_queue_t *queue,
                             const sample_t *batch, size_t batch_count);

#endif
