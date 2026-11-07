#include "sequence.h"

#include <stdbool.h>
#include <stddef.h>

#include "nvs.h"
#include "nvs_flash.h"

static uint64_t next_seq = 0;
static bool initialized = false;
static bool exhausted = false;
static bool write_failed = false; //ghi lỗi lưu trạng thái

static nvs_handle_t sequence_handle;//handle truy cập nvs

esp_err_t sequence_init(void)
{
    // Không tiếp tục cấp số sau lỗi ghi trong cùng lần chạy.
    if (write_failed) {
        return ESP_ERR_INVALID_STATE;
    }

    if (initialized) {//if này chuẩn bị cho nvs
        return ESP_OK;
    }

    esp_err_t result = nvs_flash_init_partition("seq_nvs");
    //lỗi thì dừng và báo lỗi
    if (result != ESP_OK) {
        return result;
    }
    // mở namespace để đọc và ghi
    result = nvs_open_from_partition(
        "seq_nvs", //partition cần truy cập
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
        "next_seq", //số tiếp theo có thể cấp ,"next_seq" khác next_seq, không trùng
        &stored_next
    );

    if (result == ESP_ERR_NVS_NOT_FOUND) {
        // Khóa chưa tồn tại: bắt đầu trạng thái cấp số mới.
        stored_next = 0;
    } else if (result != ESP_OK) {      // lỗi khác thì đóng handle và báo lỗi luôn
        nvs_close(sequence_handle);
        return result;
    }

    next_seq = stored_next;

    // Dành UINT64_MAX làm trạng thái hết số.
    exhausted = (next_seq == UINT64_MAX);

    initialized = true;
    return ESP_OK;
}

//cấp seq cho bên gọi rồi chuẩn bị số tiếp theo
esp_err_t sequence_next(uint64_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    if (!initialized || exhausted || write_failed) {
        return ESP_ERR_INVALID_STATE;
    }

    uint64_t new_next = next_seq + 1;

    // Ghi trạng thái tiếp theo vào NVS trước khi giao số.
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

    // Giao số hiện tại cho bên gọi.
    *out = next_seq;

    // Chuẩn bị cho lần cấp tiếp theo.
    next_seq = new_next;

    if (next_seq == UINT64_MAX) {
        exhausted = true;
    }

    return ESP_OK;
}