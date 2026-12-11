#ifndef CO3141_SEQUENCE_H
#define CO3141_SEQUENCE_H

#include <stdint.h>
#include "esp_err.h"

// Open the seq_nvs partition. Call once.
esp_err_t sequence_init(void);

// Write the next seq to out. Use it only on ESP_OK.
esp_err_t sequence_next(uint64_t *out);

#endif