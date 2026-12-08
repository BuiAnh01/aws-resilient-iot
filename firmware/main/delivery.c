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
    while (transport_now_ms() < deadline) {
        if (d->pending_count == 0) {
            result = queue_peek_batch(queue, d->pending, STORE_BATCH_MAX, &d->pending_count);
            if (result != ESP_OK || d->pending_count == 0) break;
            ESP_LOGI(TAG, "Prepared count=%u first=%" PRIu64 " last=%" PRIu64,
                     (unsigned)d->pending_count, d->pending[0].seq,
                     d->pending[d->pending_count - 1].seq);
        }
        // Thất bại thì giữ nguyên pending cho chu kỳ sau; không xin seq mới.
        if (transport_connect(deadline) != TRANSPORT_READY) {
            result = ESP_ERR_TIMEOUT;
            break;
        }
        bool clock_synced;
        int64_t epoch;
        transport_clock(&clock_synced, &epoch);
        char payload[TELEMETRY_BUFFER_SIZE];
        size_t size;
        // Chỉ metadata publish_ts được lấy mới; tất cả field mẫu đã đóng băng.
        result = telemetry_encode(&d->identity, d->pending, d->pending_count,
                                  clock_synced, epoch, payload, sizeof(payload), &size);
        if (result != ESP_OK) break;
        publish_token_t token;
        if (transport_publish(payload, size, deadline, &token) != TRANSPORT_READY) {
            result = ESP_ERR_TIMEOUT;
            break;
        }
        ESP_LOGI(TAG, "Published session=%" PRIu64 " packet=%d bytes=%u",
                 token.session, token.packet_id, (unsigned)size);
        bool confirmed = false;
        while (transport_now_ms() < deadline) {
            transport_event_t event;
            transport_result_t received = transport_next_event(deadline, &event);
            // Adapter cũng phải tuân deadline, nhưng không tin event quá hạn.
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
        // Không xóa mù pending_count mẫu đầu: queue có thể đã drop mẫu cũ.
        result = queue_remove_acked(queue, d->pending, d->pending_count);
        if (result != ESP_OK) break;
        d->acknowledged_samples += d->pending_count;
        ESP_LOGI(TAG, "ACK matched; count=%u queue=%u dropped=%" PRIu64,
                 (unsigned)d->pending_count, (unsigned)queue->count, queue->dropped);
        d->pending_count = 0;
        // Còn backlog thì tiếp tục batch mới trong cùng ngân sách 20 giây.
    }
    if (d->pending_count || queue->count) {
        if (result == ESP_OK) result = ESP_ERR_TIMEOUT;
        // Hủy attempt không chặn app; lần sau bắt đầu phiên mới.
        transport_close();
    }
    ESP_LOGI(TAG, "Attempt elapsed_ms=%" PRId64 " pending=%u queue=%u result=%s",
             transport_now_ms() - started, (unsigned)d->pending_count,
             (unsigned)queue->count, esp_err_to_name(result));
    return result;
}
