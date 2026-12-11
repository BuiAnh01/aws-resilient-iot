#include "esp_err.h"
#include "esp_log.h"
#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <time.h>
#include "esp_app_desc.h"
#include "esp_random.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "queue.h"
#include "sensor.h"
#include "sequence.h"
#include "delivery.h"
#include "network_config.h"

static const char *TAG = "app";
// A single task owns the queue and delivery; the MQTT callback only sends events.
static sample_queue_t sample_queue;
static delivery_t delivery;

static void log_source_sample(const telemetry_identity_t *identity,
                              const sample_t *sample, int64_t measured_ms)
{
    // Use the same encoder as MQTT so the ledger content gives the same hash.
    // publish_ts=null because the sample was just created and is not sent yet.
    static char payload[TELEMETRY_BUFFER_SIZE];
    size_t size;
    esp_err_t result = telemetry_encode(identity, sample, 1, false, 0,
                                        payload, sizeof(payload), &size);
    if (result == ESP_OK) {
        ESP_LOGI(TAG, "A_SAMPLE {\"measured_ms\":%" PRId64 ",\"payload\":%s}",
                 measured_ms, payload);
    } else {
        ESP_LOGE(TAG, "A_SAMPLE_ERROR seq=%" PRIu64 " reason=%s",
                 sample->seq, esp_err_to_name(result));
    }
}

static void log_bench_boot(const char *boot_id)
{
    // The image fingerprint shows the board runs the bench build.
    const esp_app_desc_t *app = esp_app_get_description();
    char hash[2 * sizeof(app->app_elf_sha256) + 1];
    for (size_t i = 0; i < sizeof(app->app_elf_sha256); i++) {
        snprintf(hash + 2 * i, 3, "%02x", (unsigned)app->app_elf_sha256[i]);
    }
    ESP_LOGI(TAG, "A_BOOT {\"device_id\":\"%s\",\"boot_id\":\"%s\","
                 "\"elf_sha256\":\"%s\",\"network_enabled\":%s}",
             NETWORK_DEVICE_ID, boot_id, hash, NETWORK_ENABLED ? "true" : "false");
}

// One readable line per sample. The A_* JSON lines are read by firmware/tools/bench.py.
static void log_sample_summary(const sample_t *sample, esp_err_t read_result,
                               uint32_t consecutive_errors)
{
    char when[24] = "UNSYNCED";
    if (sample->clock_synced) {
        time_t epoch = (time_t)sample->sample_epoch_s;
        struct tm utc;
        gmtime_r(&epoch, &utc);
        strftime(when, sizeof(when), "%Y-%m-%dT%H:%M:%SZ", &utc);
    }
    if (sample->read_ok) {
        ESP_LOGI(TAG, "seq=%" PRIu64 " OK %.2f C %.2f %%RH %s | queue=%u dropped=%" PRIu64,
                 sample->seq, sample->temperature_milli_c / 1000.0,
                 sample->humidity_milli_pct / 1000.0, when,
                 (unsigned)sample_queue.count, sample_queue.dropped);
    } else {
        ESP_LOGE(TAG, "seq=%" PRIu64 " READ_ERROR %s (%lu in a row) %s | queue=%u dropped=%" PRIu64,
                 sample->seq, esp_err_to_name(read_result), (unsigned long)consecutive_errors,
                 when, (unsigned)sample_queue.count, sample_queue.dropped);
    }
}

void app_main(void)
{
    // ESP-IDF libraries (WiFi, TLS, MQTT) print only warnings and errors; our tags keep INFO.
    esp_log_level_set("*", ESP_LOG_WARN);
    esp_log_level_set(TAG, ESP_LOG_INFO);
    esp_log_level_set("sensor", ESP_LOG_INFO);
    esp_log_level_set("delivery", ESP_LOG_INFO);
    esp_log_level_set("TRANSPORT", ESP_LOG_INFO);

    bool sensor_ready = false;
    uint32_t consecutive_errors = 0;
    const TickType_t period = pdMS_TO_TICKS(60000); // 60 s cycle
    TickType_t last_wake = xTaskGetTickCount();

    // Sequence allocator
    esp_err_t seq_result = sequence_init();
    if (seq_result != ESP_OK) {
        ESP_LOGE(TAG, "Sequence init failed: %s", esp_err_to_name(seq_result));
        return;
    }
    // Initialise once only; initialising inside the loop would lose samples waiting to be sent.
    ESP_ERROR_CHECK(queue_init(&sample_queue));

    // boot_id tells boots apart; seq still comes from NVS, never from the random number.
    uint32_t random[2];
    esp_fill_random(random, sizeof(random));
    static char boot_id[32];
    snprintf(boot_id, sizeof(boot_id), "boot-%08" PRIx32 "%08" PRIx32, random[0], random[1]);
    telemetry_identity_t identity = { NETWORK_DEVICE_ID, boot_id };
    log_bench_boot(boot_id);
    ESP_ERROR_CHECK(delivery_init(&delivery, identity));
    ESP_ERROR_CHECK(transport_init());

    while (true) {
        // One seq per cycle; it is handed out only after NVS saved it.
        uint64_t seq;
        seq_result = sequence_next(&seq);
        if (seq_result != ESP_OK) {
            ESP_LOGE(TAG, "Sequence allocation failed: %s; acquisition stopped",
                     esp_err_to_name(seq_result));
            transport_close();
            return;
        }
        // Reset the sample every cycle so a read error never reuses old data or state.
        sample_t sample = { .seq = seq, .read_ok = false };
        const int64_t measured_ms = transport_now_ms();
        transport_clock(&sample.clock_synced, &sample.sample_epoch_s);
        // A sample taken before time sync stays UNSYNCED even if NTP succeeds later.
        sensor_reading_t reading;
        esp_err_t result = ESP_OK;
        // Retry initialisation if the last attempt failed.
        if (!sensor_ready) {
            result = sensor_init();
            sensor_ready = (result == ESP_OK);
        }
        if (result == ESP_OK) result = sensor_read(&reading);
        // Reject NaN/Inf/out-of-contract values before converting float to integer milli-units.
        if (result == ESP_OK && (!isfinite(reading.temperature_c) ||
            !isfinite(reading.humidity_pct) || reading.temperature_c < -40.0f ||
            reading.temperature_c > 125.0f || reading.humidity_pct < 0.0f ||
            reading.humidity_pct > 100.0f)) result = ESP_ERR_INVALID_RESPONSE;
        if (result == ESP_OK) {
            if (consecutive_errors > 0) {
                ESP_LOGI(TAG, "Sensor recovered after %lu consecutive errors",
                         (unsigned long)consecutive_errors);
            }
            consecutive_errors = 0;
            // Milli-units, as in contracts/telemetry.h. Example: 32.325 C -> 32325.
            sample.temperature_milli_c = (int32_t)lroundf(reading.temperature_c * 1000.0f);
            sample.humidity_milli_pct = (int32_t)lroundf(reading.humidity_pct * 1000.0f);
            sample.read_ok = true;
        } else if (consecutive_errors < UINT32_MAX) {
            consecutive_errors++;
        }
        // READ_ERROR samples are stored too; the encoder turns their values into null.
        // Log right when the sample is created, even if the queue is full or WiFi is down.
        log_source_sample(&identity, &sample, measured_ms);
        ESP_ERROR_CHECK(queue_push(&sample_queue, &sample));
        log_sample_summary(&sample, result, consecutive_errors);
        // Warn once, when the third read error in a row happens.
        if (consecutive_errors == 3) ESP_LOGW(TAG, "Three consecutive sensor read errors");

        // Delivery picks batches of up to 6, keeps a copy and deletes only after the matching ACK.
        // One 20 s deadline covers connect + encode/publish + ACK + backlog drain.
        // A network error is logged by delivery; the next cycle retries, with no reboot or new seq.
        esp_err_t sent = delivery_flush(&delivery, &sample_queue);
        // queue=0 and pending=0 mean the ESP32 has handed everything to the broker.
        ESP_LOGI(TAG, "A_STATE {\"boot_id\":\"%s\",\"seq\":\"%" PRIu64
                     "\",\"queue\":%u,\"pending\":%u,\"dropped\":\"%" PRIu64
                     "\",\"ok\":%s}",
                 boot_id, sample.seq, (unsigned)sample_queue.count,
                 (unsigned)delivery.pending_count, sample_queue.dropped,
                 sent == ESP_OK ? "true" : "false");
        // Wait for the next sampling tick.
        xTaskDelayUntil(&last_wake, period);
    }
}
