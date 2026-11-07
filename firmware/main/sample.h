#ifndef CO3141_SAMPLE_H
#define CO3141_SAMPLE_H

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    uint64_t seq;
    float temperature_c;
    float humidity_pct;
    bool read_ok;
} sample_t;

#endif