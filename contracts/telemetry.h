#ifndef TELEMETRY_CONTRACT_H
#define TELEMETRY_CONTRACT_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define STORE_CAPACITY 20u    /* RAM buffer capacity for intermittent network outages */
#define STORE_BATCH_MAX 6u    /* Maximum samples per catch-up batch */

typedef enum {
    CLOCK_SYNCED,
    CLOCK_UNSYNCED
} clock_quality_t;

typedef enum {
    STATUS_OK,
    STATUS_READ_ERROR
} sensor_status_t;

/* Single measurement representation in memory */
typedef struct {
    uint64_t seq;                 /* Monotonic non-reusable sequence allocated from NVS */
    int32_t temperature_milli_c;  /* Milli-Celsius (e.g. 28400 -> 28.4 C) */
    int32_t humidity_milli_pct;   /* Milli-percent (e.g. 65200 -> 65.2 %) */
    bool read_ok;                 /* true if I2C sensor read succeeded */
    bool clock_synced;            /* true if SNTP time sync succeeded */
    int64_t sample_epoch_s;       /* Unix epoch timestamp in seconds, 0 if UNSYNCED */
} sample_t;

#endif /* TELEMETRY_CONTRACT_H */
