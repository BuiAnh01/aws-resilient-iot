#ifndef TRANSPORT_H
#define TRANSPORT_H
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>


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

transport_result_t transport_connect(int64_t deadline_ms);

transport_result_t transport_publish(const char *payload, size_t size, int64_t deadline_ms, publish_token_t *token);

transport_result_t transport_next_event(int64_t deadline_ms, transport_event_t *event);
#endif