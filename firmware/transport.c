#include "transport.h"
#include <stdio.h>
#include <stdlib.h>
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

// Relative file paths for TLS credentials and configuration
#define PATH_ROOT_CA     ".local/certs/root-ca.pem"
#define PATH_PRIVATE_KEY ".local/certs/private-key.pem"
#define PATH_DEVICE_CERT ".local/certs/device-cert.pem"
#define PATH_MQTT_CONFIG ".local/mqtt.json"
#define PATH_ENDPOINT    ".local/endpoint.txt"

static esp_mqtt_client_handle_t s_mqtt_client = NULL;
static uint64_t s_current_sessions = 0;
static bool s_is_connected = false;
static QueueHandle_t s_event_queue = NULL;
static SemaphoreHandle_t s_lock = NULL;
static char s_payload_copy_buffer[MAX_PAYLOAD_SIZE];

static int64_t get_monotonic_time_ms(void) {
    return esp_timer_get_time() / 1000;
}

/**
 * Dynamically loads an entire text/PEM file into a heap-allocated buffer.
 * If the file is missing or unreadable, prints clear error messages to console
 * and returns NULL.
 */
static char *load_file_to_string(const char *filepath) {
    FILE *f = fopen(filepath, "rb");
    if (!f) {
        ESP_LOGE(TAG, "[MISSING CREDENTIAL] File not found: %s", filepath);
        printf("\n=======================================================\n");
        printf("[ERROR] Missing credential file: %s\n", filepath);
        printf("[ERROR] Please place certs in '.local/certs/' or create '%s'.\n", filepath);
        printf("=======================================================\n\n");
        return NULL;
    }

    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    fseek(f, 0, SEEK_SET);

    if (size <= 0) {
        ESP_LOGE(TAG, "File is empty: %s", filepath);
        fclose(f);
        return NULL;
    }

    char *buf = (char *)malloc(size + 1);
    if (!buf) {
        ESP_LOGE(TAG, "Out of memory reading: %s", filepath);
        fclose(f);
        return NULL;
    }

    size_t read_bytes = fread(buf, 1, size, f);
    buf[read_bytes] = '\0';
    fclose(f);

    // Strip trailing carriage return, newline, or whitespace (vital for single-line endpoint.txt)
    while (read_bytes > 0 && (buf[read_bytes - 1] == '\r' || buf[read_bytes - 1] == '\n' || buf[read_bytes - 1] == ' ')) {
        buf[--read_bytes] = '\0';
    }

    return buf;
}

/**
 * Extracts a string value by key from a simple JSON string (e.g., "endpoint": "value").
 * Returns a heap-allocated string if found, or NULL if not found.
 */
static char *extract_json_field(const char *json_str, const char *key) {
    if (!json_str || !key) return NULL;
    char pattern[64];
    snprintf(pattern, sizeof(pattern), "\"%s\"", key);
    const char *key_pos = strstr(json_str, pattern);
    if (!key_pos) return NULL;

    const char *colon_pos = strchr(key_pos + strlen(pattern), ':');
    if (!colon_pos) return NULL;

    const char *quote_start = strchr(colon_pos, '\"');
    if (!quote_start) return NULL;
    quote_start++; // Move past opening quote

    const char *quote_end = strchr(quote_start, '\"');
    if (!quote_end) return NULL;

    size_t len = quote_end - quote_start;
    char *value = (char *)malloc(len + 1);
    if (!value) return NULL;

    strncpy(value, quote_start, len);
    value[len] = '\0';
    return value;
}

static void mqtt_event_handler(void *handler_args, esp_event_base_t base, int32_t event_id, void *event_data) {
    esp_mqtt_event_handle_t event = (esp_mqtt_event_handle_t)event_data;

    switch ((esp_mqtt_event_id_t)event_id) {
    case MQTT_EVENT_CONNECTED:
        ESP_LOGI(TAG, "MQTT TLS connected to AWS IoT Core");
        xSemaphoreTake(s_lock, portMAX_DELAY);
        s_is_connected = true;
        s_current_sessions++; // Increment session count on reconnection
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
        // Step 1: Resolve AWS IoT endpoint (prefer .local/mqtt.json, fallback to .local/endpoint.txt or AWS_IOT_ENDPOINT env var)
        char *endpoint_str = NULL;
        char *config_json = load_file_to_string(PATH_MQTT_CONFIG);
        if (config_json) {
            endpoint_str = extract_json_field(config_json, "endpoint");
            free(config_json);
        }

        if (!endpoint_str) {
            endpoint_str = load_file_to_string(PATH_ENDPOINT);
        }

        if (!endpoint_str) {
            const char *env_ep = getenv("AWS_IOT_ENDPOINT");
            if (env_ep && strlen(env_ep) > 0) {
                endpoint_str = strdup(env_ep);
            }
        }

        if (!endpoint_str) {
            ESP_LOGE(TAG, "Failed to resolve AWS IoT Endpoint. Please provide %s, %s, or set AWS_IOT_ENDPOINT.", PATH_MQTT_CONFIG, PATH_ENDPOINT);
            return TRANSPORT_AUTH_ERROR;
        }

        // Step 2: Dynamically load TLS credentials (Root CA, Device Certificate, Private Key)
        char *root_ca = load_file_to_string(PATH_ROOT_CA);
        char *device_cert = load_file_to_string(PATH_DEVICE_CERT);
        char *private_key = load_file_to_string(PATH_PRIVATE_KEY);

        if (!root_ca || !device_cert || !private_key) {
            ESP_LOGE(TAG, "One or more TLS credentials missing. Connection aborted.");
            free(endpoint_str);
            if (root_ca) free(root_ca);
            if (device_cert) free(device_cert);
            if (private_key) free(private_key);
            return TRANSPORT_AUTH_ERROR;
        }

        // Step 3: Format broker address URI and configure MQTT client with in-memory certs
        char broker_uri[256];
        snprintf(broker_uri, sizeof(broker_uri), "mqtts://%s:8883", endpoint_str);

        const esp_mqtt_client_config_t mqtt_cfg = {
            .broker.address.uri = broker_uri,
            .broker.verification.certificate = (const char *)root_ca,
            .credentials.authentication.certificate = (const char *)device_cert,
            .credentials.authentication.key = (const char *)private_key,
        };

        s_mqtt_client = esp_mqtt_client_init(&mqtt_cfg);

        // Step 4: Clean up temporary buffers allocated on heap
        free(endpoint_str);
        free(root_ca);
        free(device_cert);
        free(private_key);

        if (!s_mqtt_client) {
            ESP_LOGE(TAG, "esp_mqtt_client_init failed.");
            return TRANSPORT_AUTH_ERROR;
        }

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

    // 1. Copy payload into independent buffer before returning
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