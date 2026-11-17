#include "transport.h"
#include <string.h>
#include "esp_log.h"
#include "esp_timer.h"
#include "mqtt_client.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"

static const char *TAG = "TRANSPORT";

#define MAX_PAYLOAD_SIZE 2048
#define EVENT_QUEUE_DEPTH 10

static esp_mqtt_client_handle_t s_mqtt_client = NULL;
static uint64_t s_current_sessions = 0;
static bool s_is_connected = false;
static QueueHandle_t s_event_queue = NULL;
static SemaphoreHandle_t s_lock = NULL;
static char s_payload_copy_buffer[MAX_PAYLOAD_SIZE];

static int64_t get_monotonic_time_ms(void) {
    return esp_timer_get_time() / 1000;
}

static void mqtt_event_handler(void *handler_args, esp_event_base_t base, int32_t event_id, void *event_data) {
    esp_mqtt_event_handle_t event = (esp_mqtt_event_handle_t)event_data;

    switch ((esp_mqtt_event_id_t)event_id) {
    case MQTT_EVENT_CONNECTED:
        ESP_LOGI(TAG, "MQTT TLS connected to AWS IoT Core");
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_is_connected = true;
        s_current_sessions++; // Tăng session mới khi kết nối lại
        xSemaphoreGive(s_lock);
        break;

    case MQTT_EVENT_DISCONNECTED:
        ESP_LOGW(TAG, "MQTT disconnected");
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_is_connected = false;
        xSemaphoreGive(s_lock);
        if (s_event_queue != NULL) {
            transport_event_t evt = { .kind = TRANSPORT_EVENT_ERROR, .session = s_current_sessions, .packet_id = -1 };
            xQueueSend(s_event_queue, &evt, 0);
        }
        break;

    case MQTT_EVENT_PUBLISHED:
        ESP_LOGI(TAG, "Received PUBACK from broker, msg_id=%d", event->msg_id);
        if (s_event_queue != NULL) {
            transport_event_t evt = { .kind = TRANSPORT_EVENT_PUBACK, .session = s_current_sessions, .packet_id = event->msg_id };
            xQueueSend(s_event_queue, &evt, 0);
        }
        break;

    default:
        break;
    }
}

transport_result_t transport_connect(int64_t deadline_ms) {
    if (get_monotonic_time_ms() >= deadline_ms) return TRANSPORT_TIMEOUT;
    if (s_lock == NULL) s_lock = xSemaphoreCreateMutex();
    if (s_event_queue == NULL) s_event_queue = xQueueCreate(EVENT_QUEUE_DEPTH, sizeof(transport_event_t));

    if (s_mqtt_client == NULL) {
        // Cấu hình endpoint và chứng chỉ (load từ NVS hoặc header cấu hình ngoài Git)
        const esp_mqtt_client_config_t mqtt_cfg = {
            .broker.address.uri = "mqtts://YOUR_AWS_IOT_ENDPOINT:8883",
            // .broker.verification.certificate = (const char *)server_root_ca_pem,
            // .credentials.authentication.certificate = (const char *)client_cert_pem,
            // .credentials.authentication.key = (const char *)client_key_pem,
        };
        s_mqtt_client = esp_mqtt_client_init(&mqtt_cfg);
        if (!s_mqtt_client) return TRANSPORT_AUTH_ERROR;
        esp_mqtt_client_register_event(s_mqtt_client, ESP_EVENT_ANY_ID, mqtt_event_handler, NULL);
        esp_mqtt_client_start(s_mqtt_client);
    }

    while (get_monotonic_time_ms() < deadline_ms) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        bool connected = s_is_connected;
        xSemaphoreGive(s_lock);
        if (connected) return TRANSPORT_READY;
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    return TRANSPORT_TIMEOUT;
}

transport_result_t transport_publish(const char *payload, size_t size, int64_t deadline_ms, publish_token_t *token) {
    if (!payload || !token || size == 0 || size >= MAX_PAYLOAD_SIZE) return TRANSPORT_NETWORK_ERROR;
    if (get_monotonic_time_ms() >= deadline_ms) return TRANSPORT_TIMEOUT;

    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (!s_is_connected || !s_mqtt_client) {
        xSemaphoreGive(s_lock);
        return TRANSPORT_NETWORK_ERROR;
    }

    // 1. Copy payload vào buffer độc lập trước khi return
    memcpy(s_payload_copy_buffer, payload, size);
    s_payload_copy_buffer[size] = '\0';

    // 2. Publish QoS 1
    const char *topic = "cc/dev/esp32-01/telemetry";
    int msg_id = esp_mqtt_client_publish(s_mqtt_client, topic, s_payload_copy_buffer, (int)size, 1, 0);
    if (msg_id < 0) {
        xSemaphoreGive(s_lock);
        return TRANSPORT_NETWORK_ERROR;
    }

    token->session = s_current_sessions;
    token->packet_id = msg_id;
    xSemaphoreGive(s_lock);
    return TRANSPORT_READY;
}

transport_result_t transport_next_event(int64_t deadline_ms, transport_event_t *event) {
    if (!event || !s_event_queue) return TRANSPORT_NETWORK_ERROR;
    int64_t now = get_monotonic_time_ms();
    if (now >= deadline_ms) return TRANSPORT_TIMEOUT;

    TickType_t wait_ticks = pdMS_TO_TICKS(deadline_ms - now);
    if (xQueueReceive(s_event_queue, event, wait_ticks) == pdTRUE) {
        return (event->kind == TRANSPORT_EVENT_PUBACK) ? TRANSPORT_READY : TRANSPORT_NETWORK_ERROR;
    }
    return TRANSPORT_TIMEOUT;
}