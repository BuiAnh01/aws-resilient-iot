#ifndef TRANSPORT_H
#define TRANSPORT_H
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include "esp_err.h"

// Gọi một lần từ app_main. Không tự xóa NVS khi lỗi.
esp_err_t transport_init(void);
int64_t transport_now_ms(void);
void transport_clock(bool *synced, int64_t *epoch_s);
// Hủy phiên hiện tại qua worker, không chờ stop/TLS trên task thu thập.
void transport_close(void);


typedef enum{
    TRANSPORT_READY,
    TRANSPORT_TIMEOUT,
    TRANSPORT_AUTH_ERROR,
    TRANSPORT_NETWORK_ERROR
}transport_result_t ;

typedef struct {
    uint64_t session;
    int packet_id;
} publish_token_t;

typedef enum {
    TRANSPORT_EVENT_PUBACK,
    TRANSPORT_EVENT_TIMEOUT,
    TRANSPORT_EVENT_ERROR
} transport_event_kind_t;

typedef struct{
    transport_event_kind_t kind;
    uint64_t session;
    int packet_id;
} transport_event_t;

// deadline_ms là thời điểm TUYỆT ĐỐI theo esp_timer, không phải duration.
// Các API chỉ được gọi bởi một task sở hữu delivery.
transport_result_t transport_connect(int64_t deadline_ms);

transport_result_t transport_publish(const char *payload, size_t size, int64_t deadline_ms, publish_token_t *token);

transport_result_t transport_next_event(int64_t deadline_ms, transport_event_t *event);
#endif
