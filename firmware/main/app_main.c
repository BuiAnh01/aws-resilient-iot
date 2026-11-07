#include "esp_err.h"
#include "esp_log.h"
#include <stdbool.h>
#include <stdint.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <inttypes.h>
//chỉ dùng để test queue
#include "queue.h"


#include "sensor.h"
#include "sequence.h"

static const char *TAG = "task1";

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
        ESP_LOGE(
            "sequence_test",
            "Init failed: %s",
            esp_err_to_name(seq_result)
        );
        return;
    }
    //khởi tạo cấp seq, xin 3 số sau đó in ra log
    for (int i = 0; i < 3; i++) { //3 số
        uint64_t seq;
        
        seq_result = sequence_next(&seq);
        //case failed
        if (seq_result != ESP_OK) {
            ESP_LOGE(
                "sequence_test",
                "Allocation failed: %s",
                esp_err_to_name(seq_result)
            );
            break;
        }
        
        ESP_LOGI("sequence_test", "seq=%" PRIu64, seq);
    }



    
    // ///---đoạn này dùng để test queue---///
    // static sample_queue_t test_queue;
    
    // ESP_ERROR_CHECK(queue_init(&test_queue));
    
    // for (uint64_t i = 1; i <= 21; i++) {
    //     sample_t sample = {
    //         .seq = i,
    //         .temperature_c = 25.0f,
    //         .humidity_pct = 50.0f,
    //         .read_ok = true,
    //     };
        
    //     ESP_ERROR_CHECK(queue_push(&test_queue, &sample));
    // }
    
    // ESP_LOGI(
    //     "queue_test",
    //     "SYNTHETIC count=%u dropped=%" PRIu64,
    //     (unsigned)test_queue.count,
    //     test_queue.dropped
    // );
    
    // sample_t batch[SAMPLE_QUEUE_BATCH_MAX];
    // size_t batch_count;
    
    // ESP_ERROR_CHECK(
    //     queue_peek_batch(
    //         &test_queue,
    //         batch,
    //         SAMPLE_QUEUE_BATCH_MAX,
    //         &batch_count
    //     )
    // );
    
    // for (size_t i = 0; i < batch_count; i++) {
    //     ESP_LOGI("queue_test", "seq=%" PRIu64, batch[i].seq);
    // }
    // ///---hết test---///
    


    
    //đọc sensor
    while (true) {
        sensor_reading_t reading;
        esp_err_t result = ESP_OK;
        
        // Thử khởi tạo lại nếu lần trước chưa thành công.
        if (!sensor_ready) {
            result = sensor_init();
            sensor_ready = (result == ESP_OK);
        }
        
        if (result == ESP_OK) {
            result = sensor_read(&reading);
        }
        
        if (result == ESP_OK) {
            if (consecutive_errors > 0) {
                ESP_LOGI(
                    TAG,
                    "Sensor recovered after %lu consecutive errors",
                    (unsigned long)consecutive_errors
                );
            }
            
            consecutive_errors = 0;
            
            ESP_LOGI(
                TAG,
                "status=OK Temperature: %.2f C, Humidity: %.2f %%RH",
                reading.temperature_c,
                reading.humidity_pct
            );
        } else {
            if (consecutive_errors < UINT32_MAX) {
                consecutive_errors++;
            }
            
            ESP_LOGE(
                TAG,
                "status=READ_ERROR reason=%s consecutive=%lu",
                esp_err_to_name(result),
                (unsigned long)consecutive_errors
            );
            
            // Cảnh báo khi vừa đạt ba lỗi liên tiếp.
            if (consecutive_errors == 3) {
                ESP_LOGW(TAG, "Three consecutive sensor read errors");
            }
        }
        
        // Chờ tới mốc đọc tiếp theo.
        xTaskDelayUntil(&last_wake, period);
    }
}