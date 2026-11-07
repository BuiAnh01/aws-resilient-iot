#ifndef CO3141_SEQUENCE_H
#define CO3141_SEQUENCE_H

#include <stdint.h>
#include "esp_err.h"

// Khởi tạo bộ cấp số một lần.
esp_err_t sequence_init(void);

// Cấp một seq vào out.
// Chỉ sử dụng giá trị đó nếu hàm trả ESP_OK.
esp_err_t sequence_next(uint64_t *out);

#endif