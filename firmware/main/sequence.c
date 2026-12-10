#include "sequence.h"

#include <stdbool.h>
#include <stddef.h>

#include "nvs.h"
#include "nvs_flash.h"

static uint64_t next_seq = 0;
static bool initialized = false;
static bool exhausted = false;
static bool write_failed = false;

static nvs_handle_t sequence_handle;

esp_err_t sequence_init(void)
{
    // After a failed write, hand out no more numbers until reboot.
    if (write_failed) {
        return ESP_ERR_INVALID_STATE;
    }

    if (initialized) {
        return ESP_OK;
    }

    esp_err_t result = nvs_flash_init_partition("seq_nvs");
    if (result != ESP_OK) {
        return result;
    }
    result = nvs_open_from_partition(
        "seq_nvs",
        "sequence", //namespace seq
        NVS_READWRITE,
        &sequence_handle
    );

    if (result != ESP_OK) {
        return result;
    }

    uint64_t stored_next;

    result = nvs_get_u64(
        sequence_handle,
        "next_seq",
        &stored_next
    );

    if (result == ESP_ERR_NVS_NOT_FOUND) {
        // First boot: start from 0.
        stored_next = 0;
    } else if (result != ESP_OK) {
        nvs_close(sequence_handle);
        return result;
    }

    next_seq = stored_next;

    // UINT64_MAX means no numbers are left.
    exhausted = (next_seq == UINT64_MAX);

    initialized = true;
    return ESP_OK;
}

// Hand out one seq. The next value is saved to NVS first, so a reboot never reuses it.
esp_err_t sequence_next(uint64_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    if (!initialized || exhausted || write_failed) {
        return ESP_ERR_INVALID_STATE;
    }

    uint64_t new_next = next_seq + 1;

    // Save the next value before handing out this one.
    esp_err_t result = nvs_set_u64(
        sequence_handle,
        "next_seq",
        new_next
    );

    if (result == ESP_OK) {
        result = nvs_commit(sequence_handle);
    }

    if (result != ESP_OK) {
        write_failed = true;
        return result;
    }

    *out = next_seq;

    next_seq = new_next;

    if (next_seq == UINT64_MAX) {
        exhausted = true;
    }

    return ESP_OK;
}