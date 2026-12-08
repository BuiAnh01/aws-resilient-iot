#include "esp_err.h"
#include "esp_log.h"
#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include "esp_app_desc.h"
#include "esp_random.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "queue.h"
#include "sensor.h"
#include "sequence.h"
#include "delivery.h"
#include "network_config.h"

static const char *TAG = "task1";
// Một task duy nhất sở hữu queue và delivery; MQTT callback chỉ gửi event.
static sample_queue_t sample_queue;
static delivery_t delivery;

static void log_source_sample(const telemetry_identity_t *identity,
                              const sample_t *sample, int64_t measured_ms)
{
    // Dùng cùng encoder với MQTT để nội dung ledger tính ra cùng hash.
    // publish_ts=null vì ở đây mẫu vừa được tạo, chưa gửi.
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
    // Dấu vân tay của image giúp kiểm tra board chạy đúng bản bàn thử.
    const esp_app_desc_t *app = esp_app_get_description();
    char hash[2 * sizeof(app->app_elf_sha256) + 1];
    for (size_t i = 0; i < sizeof(app->app_elf_sha256); i++) {
        snprintf(hash + 2 * i, 3, "%02x", (unsigned)app->app_elf_sha256[i]);
    }
    ESP_LOGI(TAG, "A_BOOT {\"device_id\":\"%s\",\"boot_id\":\"%s\","
                 "\"elf_sha256\":\"%s\",\"network_enabled\":%s}",
             NETWORK_DEVICE_ID, boot_id, hash, NETWORK_ENABLED ? "true" : "false");
}

void app_main(void)
{
    //tạo log cho thấy thiết bị đã khởi động
    // ESP_LOGI("task1", "My firmware has started");
    ESP_LOGI(TAG, "Starting I2C check");
    bool sensor_ready = false;
    uint32_t consecutive_errors = 0;
    const TickType_t period = pdMS_TO_TICKS(60000); //cycle 60s
    TickType_t last_wake = xTaskGetTickCount();

    //---xử lý seq---//
    esp_err_t seq_result = sequence_init(); //lấy bộ cấp seq
    //kiểm tra init
    if (seq_result != ESP_OK) {
        ESP_LOGE(TAG, "Sequence init failed: %s", esp_err_to_name(seq_result));
        return;
    }
    //init queue
    // Chỉ khởi tạo một lần; khởi tạo trong while sẽ làm mất mẫu chờ gửi.
    ESP_ERROR_CHECK(queue_init(&sample_queue));

    // boot_id phân biệt lần boot; seq vẫn lấy từ NVS, không lấy từ số random.
    uint32_t random[2];
    esp_fill_random(random, sizeof(random));
    static char boot_id[32];
    snprintf(boot_id, sizeof(boot_id), "boot-%08" PRIx32 "%08" PRIx32, random[0], random[1]);
    telemetry_identity_t identity = { NETWORK_DEVICE_ID, boot_id };
    log_bench_boot(boot_id);
    ESP_ERROR_CHECK(delivery_init(&delivery, identity));
    ESP_ERROR_CHECK(transport_init());
    // Vùng giữ batch và cờ pending trước đây chuyển vào delivery_t.
    // Bỏ các vòng cấp seq/test queue tổng hợp khỏi đường chạy production.

    //đọc sensor
    while (true) {
        // cấp seq mỗi cycles
        uint64_t seq;
        seq_result = sequence_next(&seq); //lưu nvs thành công mới giao seq
        if (seq_result != ESP_OK) {
            ESP_LOGE(TAG, "Sequence allocation failed: %s; acquisition stopped", //case báo lỗi
                     esp_err_to_name(seq_result));
            transport_close();
            return;
        }
        // khởi tạo sample và gán giá trị ban đầu trước khi đọc sensor
        // Khởi tạo lại mỗi chu kỳ: lỗi đọc không dùng lại dữ liệu/trạng thái cũ.
        sample_t sample = { .seq = seq, .read_ok = false };
        const int64_t measured_ms = transport_now_ms();
        transport_clock(&sample.clock_synced, &sample.sample_epoch_s);
        // Giờ chưa đồng bộ phải giữ UNSYNCED kể cả khi NTP thành công sau này.
        sensor_reading_t reading;
        esp_err_t result = ESP_OK;
        // Thử khởi tạo lại nếu lần trước chưa thành công.
        if (!sensor_ready) {
            result = sensor_init();
            sensor_ready = (result == ESP_OK);
        }
        if (result == ESP_OK) result = sensor_read(&reading);
        // Chặn NaN/Inf/ngoài contract trước khi đổi float sang số nguyên milli.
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
            //lấy result lưu vào trong queue
            // Dùng kiểu milli-unit chung của B. Ví dụ 32.325 C -> 32325.
            sample.temperature_milli_c = (int32_t)lroundf(reading.temperature_c * 1000.0f);
            sample.humidity_milli_pct = (int32_t)lroundf(reading.humidity_pct * 1000.0f);
            sample.read_ok = true;
            ESP_LOGI(TAG, "status=OK Temperature: %.2f C, Humidity: %.2f %%RH",
                     reading.temperature_c, reading.humidity_pct);
        } else {
            if (consecutive_errors < UINT32_MAX) consecutive_errors++;
            ESP_LOGE(TAG, "status=READ_ERROR reason=%s consecutive=%lu",
                     esp_err_to_name(result), (unsigned long)consecutive_errors);
            // Cảnh báo khi vừa đạt ba lỗi liên tiếp.
            if (consecutive_errors == 3) ESP_LOGW(TAG, "Three consecutive sensor read errors");
        }
        //thêm sample vào queue và thông báo kết quả
        // READ_ERROR cũng được lưu; encoder chuyển giá trị của mẫu lỗi thành null.
        // Ghi ngay lúc tạo mẫu, kể cả khi queue đầy hoặc WiFi đang mất.
        log_source_sample(&identity, &sample, measured_ms);
        ESP_ERROR_CHECK(queue_push(&sample_queue, &sample));
        ESP_LOGI(TAG, "Queued seq=%" PRIu64 " status=%s count=%u dropped=%" PRIu64,
                 sample.seq, sample.read_ok ? "OK" : "READ_ERROR",
                 (unsigned)sample_queue.count, sample_queue.dropped);

        // Delivery tự chọn batch <=6, giữ bản sao và chỉ xóa sau ACK đúng phiên/gói.
        // Một deadline 20s cho cả connect + encode/publish + ACK + drain backlog.
        // Lỗi mạng được log rồi chờ chu kỳ tiếp theo, không reboot hoặc cấp lại seq.
        esp_err_t sent = delivery_flush(&delivery, &sample_queue);
        // queue=0 và pending=0 cho thấy ESP32 đã gửi hết tới broker.
        ESP_LOGI(TAG, "A_STATE {\"boot_id\":\"%s\",\"seq\":\"%" PRIu64
                     "\",\"queue\":%u,\"pending\":%u,\"dropped\":\"%" PRIu64
                     "\",\"ok\":%s}",
                 boot_id, sample.seq, (unsigned)sample_queue.count,
                 (unsigned)delivery.pending_count, sample_queue.dropped,
                 sent == ESP_OK ? "true" : "false");
        if (sent != ESP_OK) ESP_LOGW(TAG, "Delivery retained pending data: %s", esp_err_to_name(sent));
        // Chờ tới mốc đọc tiếp theo.
        xTaskDelayUntil(&last_wake, period);
    }
}
