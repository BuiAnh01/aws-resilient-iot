#ifndef CO3141_QUEUE_H
#define CO3141_QUEUE_H

#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "sample.h"

#define SAMPLE_QUEUE_CAPACITY STORE_CAPACITY
#define SAMPLE_QUEUE_BATCH_MAX STORE_BATCH_MAX

typedef struct {
    sample_t items[SAMPLE_QUEUE_CAPACITY];
    size_t head;
    size_t count;
    uint64_t dropped;
} sample_queue_t;

// Khởi tạo queue rỗng.
esp_err_t queue_init(sample_queue_t *queue);

// Thêm mẫu mới; đầy thì bỏ mẫu cũ nhất và tăng dropped.
esp_err_t queue_push(sample_queue_t *queue, const sample_t *sample);

// Sao chép các mẫu cũ nhất, không xóa khỏi queue.
// out_capacity là số phần tử mà mảng out chứa được.
// out_count nhận số phần tử thực tế đã sao chép.
esp_err_t queue_peek_batch(
    const sample_queue_t *queue,
    sample_t *out,
    size_t out_capacity,
    size_t *out_count
);

// Chỉ gọi sau ACK đã được delivery kiểm đúng packet/session.
// batch là bản sao riêng; xóa theo seq, không xóa mù N phần tử đầu.
// Những seq đã bị drop trước đó được bỏ qua; dropped không thay đổi.
esp_err_t queue_remove_acked(sample_queue_t *queue,
                             const sample_t *batch, size_t batch_count);

#endif
