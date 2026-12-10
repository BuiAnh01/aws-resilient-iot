#include "delivery.h"
#include <inttypes.h>
#include <string.h>
#include "esp_log.h"

static const char *TAG = "delivery";

esp_err_t delivery_init(delivery_t *d, telemetry_identity_t identity)
{
    if (!d || !identity.device_id || !identity.boot_id) return ESP_ERR_INVALID_ARG;
    memset(d, 0, sizeof(*d));
    d->identity = identity;
    return ESP_OK;
}

esp_err_t delivery_flush(delivery_t *d, sample_queue_t *queue)
{
    if (!d || !queue) return ESP_ERR_INVALID_ARG;
    int64_t started = transport_now_ms();
    const int64_t deadline = started + DELIVERY_BUDGET_MS;
    esp_err_t result = ESP_OK;
    unsigned sent = 0;
    uint64_t first_sent = 0, last_sent = 0;
    while (transport_now_ms() < deadline) {
        if (d->pending_count == 0) {
            result = queue_peek_batch(queue, d->pending, STORE_BATCH_MAX, &d->pending_count);
            if (result != ESP_OK || d->pending_count == 0) break;
            ESP_LOGD(TAG, "Prepared count=%u first=%" PRIu64 " last=%" PRIu64,
                     (unsigned)d->pending_count, d->pending[0].seq,
                     d->pending[d->pending_count - 1].seq);
        }
        // On failure keep pending for the next cycle; never ask for a new seq.
        if (transport_connect(deadline) != TRANSPORT_READY) {
            result = ESP_ERR_TIMEOUT;
            break;
        }
        bool clock_synced;
        int64_t epoch;
        transport_clock(&clock_synced, &epoch);
        char payload[TELEMETRY_BUFFER_SIZE];
        size_t size;
        // Only the publish_ts metadata is fresh; every sample field is frozen.
        result = telemetry_encode(&d->identity, d->pending, d->pending_count,
                                  clock_synced, epoch, payload, sizeof(payload), &size);
        if (result != ESP_OK) break;
        publish_token_t token;
        if (transport_publish(payload, size, deadline, &token) != TRANSPORT_READY) {
            result = ESP_ERR_TIMEOUT;
            break;
        }
        ESP_LOGD(TAG, "Published session=%" PRIu64 " packet=%d bytes=%u",
                 token.session, token.packet_id, (unsigned)size);
        bool confirmed = false;
        while (transport_now_ms() < deadline) {
            transport_event_t event;
            transport_result_t received = transport_next_event(deadline, &event);
            // The adapter must also keep the deadline, but never trust a late event.
            if (received != TRANSPORT_READY || transport_now_ms() >= deadline) break;
            if (event.kind == TRANSPORT_EVENT_PUBACK &&
                event.session == token.session && event.packet_id == token.packet_id) {
                confirmed = true;
                break;
            }
            d->ignored_acks++;
            ESP_LOGW(TAG, "Ignored event session=%" PRIu64 " packet=%d", event.session, event.packet_id);
        }
        if (!confirmed) {
            result = ESP_ERR_TIMEOUT;
            break;
        }
        // Do not blindly delete the first pending_count samples: the queue may have dropped old ones.
        result = queue_remove_acked(queue, d->pending, d->pending_count);
        if (result != ESP_OK) break;
        d->acknowledged_samples += d->pending_count;
        if (sent == 0) first_sent = d->pending[0].seq;
        last_sent = d->pending[d->pending_count - 1].seq;
        sent += d->pending_count;
        ESP_LOGD(TAG, "ACK matched; count=%u queue=%u dropped=%" PRIu64,
                 (unsigned)d->pending_count, (unsigned)queue->count, queue->dropped);
        d->pending_count = 0;
        // If a backlog remains, send the next batch within the same 20 s budget.
    }
    if (d->pending_count || queue->count) {
        if (result == ESP_OK) result = ESP_ERR_TIMEOUT;
        // Cancelling the attempt does not block the app; the next one starts a new session.
        transport_close();
    }
    const int64_t elapsed_ms = transport_now_ms() - started;
    if (result == ESP_OK) {
        ESP_LOGI(TAG, "sent %u sample(s) seq=%" PRIu64 "-%" PRIu64 ", ACK in %" PRId64 " ms | queue=%u pending=0",
                 sent, first_sent, last_sent, elapsed_ms, (unsigned)queue->count);
    } else {
        // Samples ACKed before the failure are already removed from the queue.
        ESP_LOGW(TAG, "not sent: %s after %" PRId64 " ms (%u sent before) | queue=%u pending=%u, retry next cycle",
                 esp_err_to_name(result), elapsed_ms, sent, (unsigned)queue->count,
                 (unsigned)d->pending_count);
    }
    return result;
}
