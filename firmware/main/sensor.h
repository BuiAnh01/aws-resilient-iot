#ifndef CO3141_SENSOR_H
#define CO3141_SENSOR_H

#include "esp_err.h"

typedef struct {
    float temperature_c;
    float humidity_pct;
} sensor_reading_t;

// Set up the I2C bus and probe the SHT40.
esp_err_t sensor_init(void);

// Read one measurement and check its CRC. out is valid only on ESP_OK.
esp_err_t sensor_read(sensor_reading_t *out);

#endif