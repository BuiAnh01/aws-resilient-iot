#ifndef CO3141_SENSOR_H
#define CO3141_SENSOR_H

#include "esp_err.h"

// Kết quả của một lần đọc thành công.
typedef struct {
    float temperature_c;
    float humidity_pct;
} sensor_reading_t;

// Chuẩn bị tài nguyên I2C.
esp_err_t sensor_init(void);

// Đọc một mẫu, kiểm CRC và chuyển đổi đơn vị.
// Chỉ sử dụng dữ liệu trong out khi kết quả là ESP_OK.
esp_err_t sensor_read(sensor_reading_t *out);

#endif