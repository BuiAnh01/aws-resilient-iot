#include <assert.h>
#include <stdbool.h>
#include <string.h>
#include "sequence.h"
#include "nvs.h"
#include "nvs_flash.h"

// Two builds of sequence.c have separate RAM and share one fake NVS, like a reboot.
esp_err_t reboot_sequence_init(void);
esp_err_t reboot_sequence_next(uint64_t *out);

static bool has_value;
static bool fail_commit;
static uint64_t durable_next;
static uint64_t staged_next;

esp_err_t nvs_flash_init_partition(const char *partition)
{
    assert(strcmp(partition, "seq_nvs") == 0);
    return ESP_OK;
}

esp_err_t nvs_open_from_partition(const char *partition, const char *name,
                                  int mode, nvs_handle_t *out)
{
    assert(strcmp(partition, "seq_nvs") == 0);
    assert(strcmp(name, "sequence") == 0 && mode == NVS_READWRITE);
    *out = 1;
    return ESP_OK;
}

esp_err_t nvs_get_u64(nvs_handle_t handle, const char *key, uint64_t *out)
{
    assert(handle == 1 && strcmp(key, "next_seq") == 0);
    if (!has_value) return ESP_ERR_NVS_NOT_FOUND;
    *out = durable_next;
    return ESP_OK;
}

esp_err_t nvs_set_u64(nvs_handle_t handle, const char *key, uint64_t value)
{
    assert(handle == 1 && strcmp(key, "next_seq") == 0);
    staged_next = value;
    return ESP_OK;
}

esp_err_t nvs_commit(nvs_handle_t handle)
{
    assert(handle == 1);
    if (fail_commit) return ESP_ERR_TIMEOUT;
    has_value = true;
    durable_next = staged_next;
    return ESP_OK;
}

void nvs_close(nvs_handle_t handle)
{
    assert(handle == 1);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    uint64_t seq = 123;
    if (strcmp(argv[1], "boundary") == 0) {
        has_value = true;
        durable_next = UINT64_MAX - 2;
        assert(sequence_init() == ESP_OK);
        assert(sequence_next(&seq) == ESP_OK && seq == UINT64_MAX - 2);
        assert(sequence_next(&seq) == ESP_OK && seq == UINT64_MAX - 1);
        assert(durable_next == UINT64_MAX);
        assert(sequence_next(&seq) == ESP_ERR_INVALID_STATE);
        assert(reboot_sequence_init() == ESP_OK);
        assert(reboot_sequence_next(&seq) == ESP_ERR_INVALID_STATE);
    } else if (strcmp(argv[1], "reboot") == 0) {
        assert(sequence_init() == ESP_OK);
        assert(sequence_next(&seq) == ESP_OK && seq == 0);
        assert(durable_next == 1);
        assert(reboot_sequence_init() == ESP_OK);
        assert(reboot_sequence_next(&seq) == ESP_OK && seq == 1);
        assert(durable_next == 2);
    } else {
        assert(strcmp(argv[1], "commit_failure") == 0);
        assert(sequence_init() == ESP_OK);
        assert(sequence_next(&seq) == ESP_OK && seq == 0);
        fail_commit = true;
        seq = 123;
        // A failed write hands out no seq and blocks further seqs in this boot.
        assert(sequence_next(&seq) == ESP_ERR_TIMEOUT && seq == 123);
        assert(sequence_next(&seq) == ESP_ERR_INVALID_STATE && durable_next == 1);
        fail_commit = false;
        assert(reboot_sequence_init() == ESP_OK);
        assert(reboot_sequence_next(&seq) == ESP_OK && seq == 1);
    }
    return 0;
}
