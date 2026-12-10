#include "queue.h"

#include <string.h>
#include <stdbool.h>

esp_err_t queue_init(sample_queue_t *queue)
{
    if (queue == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    memset(queue, 0, sizeof(*queue));
    return ESP_OK;
}

esp_err_t queue_push(
    sample_queue_t *queue,
    const sample_t *sample
)
{
    if (queue == NULL || sample == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    // A new sample must have a larger seq than the last one held.
    if (queue->count > 0) {
        size_t last =
            (queue->head + queue->count - 1)
            % SAMPLE_QUEUE_CAPACITY;

        if (sample->seq <= queue->items[last].seq) {
            return ESP_ERR_INVALID_ARG;
        }
    }

    // Queue full: drop the oldest sample.
    if (queue->count == SAMPLE_QUEUE_CAPACITY) {
        if (queue->dropped == UINT64_MAX) {
            return ESP_ERR_INVALID_STATE;
        }

        queue->head =
            (queue->head + 1) % SAMPLE_QUEUE_CAPACITY;

        queue->count--;
        queue->dropped++;
    }

    // Copy the sample into the next free slot.
    size_t tail =
        (queue->head + queue->count)
        % SAMPLE_QUEUE_CAPACITY;

    queue->items[tail] = *sample;
    queue->count++;

    return ESP_OK;
}
esp_err_t queue_peek_batch(
    const sample_queue_t *queue,
    sample_t *out,
    size_t out_capacity,
    size_t *out_count
)
{
    if (out_count == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    *out_count = 0;

    if (queue == NULL || out == NULL || out_capacity == 0) {
        return ESP_ERR_INVALID_ARG;
    }

    size_t number = queue->count;
    if (number > SAMPLE_QUEUE_BATCH_MAX) {
        number = SAMPLE_QUEUE_BATCH_MAX;
    }
    if (number > out_capacity) {
        number = out_capacity;
    }

    // Copy from the oldest sample.
    for (size_t i = 0; i < number; i++) {
        size_t index =
            (queue->head + i) % SAMPLE_QUEUE_CAPACITY;

        out[i] = queue->items[index];
    }

    *out_count = number;
    return ESP_OK;
}

esp_err_t queue_remove_acked(sample_queue_t *queue,
                             const sample_t *batch, size_t batch_count)
{
    if (!queue || !batch || batch_count == 0 ||
        batch_count > SAMPLE_QUEUE_BATCH_MAX) {
        return ESP_ERR_INVALID_ARG;
    }
    for (size_t i = 1; i < batch_count; i++) {
        if (batch[i].seq <= batch[i - 1].seq) return ESP_ERR_INVALID_ARG;
    }
    // Compact the unacknowledged samples in ring order, keeping head.
    // The destination is never ahead of the source, so no unread sample is overwritten.
    size_t kept = 0;
    const size_t original_count = queue->count;
    for (size_t i = 0; i < original_count; i++) {
        size_t source = (queue->head + i) % SAMPLE_QUEUE_CAPACITY;
        bool acked = false;
        for (size_t j = 0; j < batch_count; j++) {
            if (queue->items[source].seq == batch[j].seq) {
                acked = true;
                break;
            }
        }
        if (!acked) {
            queue->items[(queue->head + kept) % SAMPLE_QUEUE_CAPACITY] =
                queue->items[source];
            kept++;
        }
    }
    queue->count = kept;
    if (kept == 0) queue->head = 0;
    return ESP_OK;
}
