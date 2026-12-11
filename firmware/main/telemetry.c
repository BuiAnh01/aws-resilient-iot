#include "telemetry.h"
#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

// IDs are limited to [A-Za-z0-9_-], so they need no JSON escaping.
static bool valid_id(const char *s)
{
    if (!s) return false;
    size_t n = strlen(s);
    if (n == 0 || n > 64) return false;
    for (size_t i = 0; i < n; i++) {
        char c = s[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '-' || c == '_')) return false;
    }
    return true;
}

static bool append(char *out, size_t capacity, size_t *used,
                   const char *format, ...)
{
    if (*used >= capacity) return false;
    va_list args;
    va_start(args, format);
    int n = vsnprintf(out + *used, capacity - *used, format, args);
    va_end(args);
    if (n < 0 || (size_t)n >= capacity - *used) return false;
    *used += (size_t)n;
    return true;
}

static bool timestamp(int64_t epoch, char out[24])
{
    if (epoch <= 0) return false;
    time_t value = (time_t)epoch;
    if ((int64_t)value != epoch) return false;
    struct tm utc;
#ifdef _WIN32
    if (gmtime_s(&utc, &value) != 0) return false;
#else
    if (!gmtime_r(&value, &utc)) return false;
#endif
    // Limit the year so the string is exactly YYYY-MM-DDTHH:MM:SSZ.
    if (utc.tm_year < 70 || utc.tm_year > 8099) return false;
    return strftime(out, 24, "%Y-%m-%dT%H:%M:%SZ", &utc) == 20;
}

esp_err_t telemetry_encode(const telemetry_identity_t *identity,
                           const sample_t *samples, size_t count,
                           bool publish_synced, int64_t publish_epoch_s,
                           char *out, size_t capacity, size_t *out_size)
{
    if (out_size) *out_size = 0;
    if (!identity || !valid_id(identity->device_id) || !valid_id(identity->boot_id) ||
        !samples || !out || !out_size || capacity == 0 || count == 0 ||
        count > STORE_BATCH_MAX) return ESP_ERR_INVALID_ARG;
    out[0] = '\0';
    if (capacity > TELEMETRY_BUFFER_SIZE) capacity = TELEMETRY_BUFFER_SIZE;
    char publish_time[24];
    if (publish_synced && !timestamp(publish_epoch_s, publish_time))
        return ESP_ERR_INVALID_ARG;
    size_t used = 0;
    if (!append(out, capacity, &used,
        "{\"schema_version\":1,\"device_id\":\"%s\",\"boot_id\":\"%s\",\"publish_ts\":",
        identity->device_id, identity->boot_id)) return ESP_ERR_INVALID_SIZE;
    if (publish_synced) {
        if (!append(out, capacity, &used, "\"%s\"", publish_time)) return ESP_ERR_INVALID_SIZE;
    } else if (!append(out, capacity, &used, "null")) return ESP_ERR_INVALID_SIZE;
    if (!append(out, capacity, &used, ",\"power_profile\":\"P0\",\"samples\":["))
        return ESP_ERR_INVALID_SIZE;
    for (size_t i = 0; i < count; i++) {
        const sample_t *s = &samples[i];
        if ((i && s->seq <= samples[i - 1].seq) ||
            (s->read_ok && (s->temperature_milli_c < -40000 ||
             s->temperature_milli_c > 125000 || s->humidity_milli_pct < 0 ||
             s->humidity_milli_pct > 100000))) return ESP_ERR_INVALID_ARG;
        if (!append(out, capacity, &used, "%s{\"seq\":\"%" PRIu64 "\",\"sample_ts\":",
                    i ? "," : "", s->seq)) return ESP_ERR_INVALID_SIZE;
        if (s->clock_synced) {
            char sample_time[24];
            if (!timestamp(s->sample_epoch_s, sample_time)) return ESP_ERR_INVALID_ARG;
            if (!append(out, capacity, &used, "\"%s\"", sample_time)) return ESP_ERR_INVALID_SIZE;
        } else if (!append(out, capacity, &used, "null")) return ESP_ERR_INVALID_SIZE;
        if (!append(out, capacity, &used, ",\"clock_quality\":\"%s\",\"status\":\"%s\",",
                    s->clock_synced ? "SYNCED" : "UNSYNCED",
                    s->read_ok ? "OK" : "READ_ERROR")) return ESP_ERR_INVALID_SIZE;
        if (s->read_ok) {
            if (!append(out, capacity, &used, "\"temperature_c\":%.3f,\"humidity_pct\":%.3f}",
                        s->temperature_milli_c / 1000.0, s->humidity_milli_pct / 1000.0))
                return ESP_ERR_INVALID_SIZE;
        } else if (!append(out, capacity, &used, "\"temperature_c\":null,\"humidity_pct\":null}"))
            return ESP_ERR_INVALID_SIZE;
    }
    if (!append(out, capacity, &used, "]}")) return ESP_ERR_INVALID_SIZE;
    *out_size = used;
    return ESP_OK;
}
