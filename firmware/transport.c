#include "transport.h"
#include <inttypes.h>
#include <string.h>
#include <time.h>
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "mqtt_client.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "network_config.h" // Generated from local config; no secrets in Git.

static const char *TAG = "transport";
#define WIRE_CAPACITY 2048

typedef enum { REQUEST_CONNECT, REQUEST_PUBLISH } request_kind_t;
typedef struct {
    request_kind_t kind;
    uint32_t id;
    uint32_t generation;
    int64_t deadline;
    size_t size;
    char payload[WIRE_CAPACITY];
} request_t;
typedef struct {
    uint32_t id;
    transport_result_t result;
    publish_token_t token;
} response_t;

static QueueHandle_t requests, responses, events;
static portMUX_TYPE state_lock = portMUX_INITIALIZER_UNLOCKED;
static bool connected, failed, clock_valid, network_active;
static uint32_t generation, request_id;
static uint64_t session_counter;
// Each client belongs to exactly ONE session; never relabel it on reconnect.
// The worker rewrites this context only after destroying the old client.
typedef struct { uint64_t session; } client_context_t;
static client_context_t client_context;
static esp_mqtt_client_handle_t client;

int64_t transport_now_ms(void) { return esp_timer_get_time() / 1000; }

void transport_clock(bool *synced, int64_t *epoch_s)
{
    portENTER_CRITICAL(&state_lock);
    bool valid = clock_valid;
    portEXIT_CRITICAL(&state_lock);
    if (synced) *synced = valid;
    if (epoch_s) *epoch_s = valid ? (int64_t)time(NULL) : 0;
}

// Round down: do not wait an extra tick past the deadline.
static TickType_t remaining_ticks(int64_t deadline)
{
    int64_t left = deadline - transport_now_ms();
    return left > 0 ? pdMS_TO_TICKS(left) : 0;
}

static bool current(const request_t *request)
{
    portENTER_CRITICAL(&state_lock);
    bool valid = request->generation == generation;
    portEXIT_CRITICAL(&state_lock);
    return valid && transport_now_ms() < request->deadline;
}

static void on_sync(struct timeval *value)
{
    (void)value;
    portENTER_CRITICAL(&state_lock);
    clock_valid = true;
    portEXIT_CRITICAL(&state_lock);
}

static void on_wifi(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg; (void)data;
    portENTER_CRITICAL(&state_lock);
    bool active = network_active;
    portEXIT_CRITICAL(&state_lock);
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED && active) {
        wifi_event_sta_disconnected_t *disconnected = data;
        ESP_LOGW(TAG, "WiFi disconnected reason=%u", (unsigned)disconnected->reason);
        // No unbounded retry loop on the application task.
        esp_wifi_connect();
    }
    if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP && active) {
        ESP_LOGI(TAG, "WiFi got IP; starting SNTP");
        // Start/restart SNTP after getting an IP, so no DNS query is sent before the network is up.
        esp_netif_sntp_start();
    }
}

static void on_mqtt(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)base;
    esp_mqtt_event_handle_t event = data;
    // The context belongs to the client that raised the event; never use the
    // "latest" session to label an old client's ACK.
    uint64_t session = ((client_context_t *)arg)->session;
    portENTER_CRITICAL(&state_lock);
    if (id == MQTT_EVENT_CONNECTED) connected = true;
    if (id == MQTT_EVENT_DISCONNECTED || id == MQTT_EVENT_ERROR) {
        connected = false;
        failed = true;
    }
    portEXIT_CRITICAL(&state_lock);
    if (id == MQTT_EVENT_CONNECTED)
        ESP_LOGI(TAG, "MQTT connected session=%" PRIu64, session);
    if (id == MQTT_EVENT_DISCONNECTED || id == MQTT_EVENT_ERROR)
        ESP_LOGW(TAG, "MQTT %s session=%" PRIu64,
                 id == MQTT_EVENT_ERROR ? "error" : "disconnected", session);
    if (id == MQTT_EVENT_PUBLISHED) {
        transport_event_t ack = {
            .kind = TRANSPORT_EVENT_PUBACK,
            .session = session,
            .packet_id = event->msg_id,
        };
        // If the event queue is full, fail closed: never fake a successful ACK.
        if (xQueueSend(events, &ack, 0) != pdTRUE) {
            portENTER_CRITICAL(&state_lock);
            failed = true;
            portEXIT_CRITICAL(&state_lock);
        }
    }
}

static esp_err_t network_init(void)
{
    // Do not erase to "fix" NVS errors; seq_nvs is not touched either.
    esp_err_t result = nvs_flash_init();
    if (result != ESP_OK) return result;
    result = esp_netif_init();
    if (result != ESP_OK) return result;
    result = esp_event_loop_create_default();
    if (result != ESP_OK) return result;
    if (!esp_netif_create_default_wifi_sta()) return ESP_ERR_NO_MEM;
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    if ((result = esp_wifi_init(&init)) != ESP_OK) return result;
    if ((result = esp_wifi_set_storage(WIFI_STORAGE_RAM)) != ESP_OK) return result;
    wifi_config_t wifi = {0};
    memcpy(wifi.sta.ssid, NETWORK_WIFI_SSID, strlen(NETWORK_WIFI_SSID));
    memcpy(wifi.sta.password, NETWORK_WIFI_PASSWORD, strlen(NETWORK_WIFI_PASSWORD));
    if ((result = esp_wifi_set_mode(WIFI_MODE_STA)) != ESP_OK) return result;
    if ((result = esp_wifi_set_config(WIFI_IF_STA, &wifi)) != ESP_OK) return result;
    if ((result = esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_wifi, NULL)) != ESP_OK)
        return result;
    if ((result = esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_wifi, NULL)) != ESP_OK)
        return result;
    // pool.ntp.org did not answer over the 4G hotspot (2026-12-10); time.google.com did.
    esp_sntp_config_t sntp = ESP_NETIF_SNTP_DEFAULT_CONFIG("time.google.com");
    sntp.sync_cb = on_sync;
    sntp.start = false;
    // SNTP runs in the background once there is an IP; the clock is marked SYNCED only after a real callback.
    if ((result = esp_netif_sntp_init(&sntp)) != ESP_OK) return result;
    return esp_wifi_start();
}

static void destroy_client(void)
{
    if (client) {
        // These calls can block: only the worker calls them, never the sampling task.
        esp_mqtt_client_stop(client);
        esp_mqtt_client_destroy(client);
        client = NULL;
    }
    portENTER_CRITICAL(&state_lock);
    connected = false;
    portEXIT_CRITICAL(&state_lock);
}

static transport_result_t connect_worker(const request_t *request)
{
    portENTER_CRITICAL(&state_lock);
    bool ready = connected && !failed;
    network_active = true;
    portEXIT_CRITICAL(&state_lock);
    if (ready) return TRANSPORT_READY;
    destroy_client();
    portENTER_CRITICAL(&state_lock);
    failed = false;
    portEXIT_CRITICAL(&state_lock);
    esp_wifi_connect();
    // TLS needs a valid time to check certificate dates. Do not disable verification to skip NTP.
    while (current(request)) {
        bool synced;
        transport_clock(&synced, NULL);
        if (synced) break;
        vTaskDelay(1);
    }
    if (!current(request)) return TRANSPORT_TIMEOUT;
    int64_t remaining_ms = request->deadline - transport_now_ms();
    if (remaining_ms <= 0) return TRANSPORT_TIMEOUT;
    // TLS over WiFi can take more than 1 s. Bound it by the batch deadline.
    int socket_timeout_ms = remaining_ms < 5000 ? (int)remaining_ms : 5000;
    if (session_counter == UINT64_MAX) return TRANSPORT_NETWORK_ERROR;
    client_context.session = ++session_counter;
    const esp_mqtt_client_config_t config = {
        .broker.address.uri = NETWORK_MQTT_URI,
        .broker.verification.certificate = NETWORK_ROOT_CA,
        .credentials.client_id = NETWORK_DEVICE_ID,
        .credentials.authentication.certificate = NETWORK_CLIENT_CERT,
        .credentials.authentication.key = NETWORK_PRIVATE_KEY,
        .session.protocol_ver = MQTT_PROTOCOL_V_3_1_1,
        .session.disable_clean_session = false,
        // Delivery drives each attempt; do not auto-reconnect and relabel an old ACK.
        .network.disable_auto_reconnect = true,
        .network.timeout_ms = socket_timeout_ms,
        .buffer.size = 4096,
        .outbox.limit = 4096,
    };
    client = esp_mqtt_client_init(&config);
    if (!client) return TRANSPORT_AUTH_ERROR;
    if (esp_mqtt_client_register_event(client, ESP_EVENT_ANY_ID, on_mqtt, &client_context) != ESP_OK ||
        esp_mqtt_client_start(client) != ESP_OK) return TRANSPORT_NETWORK_ERROR;
    while (current(request)) {
        portENTER_CRITICAL(&state_lock);
        ready = connected;
        bool error = failed;
        portEXIT_CRITICAL(&state_lock);
        if (error) return TRANSPORT_NETWORK_ERROR;
        if (ready) return TRANSPORT_READY;
        vTaskDelay(1);
    }
    return TRANSPORT_TIMEOUT;
}

static void worker(void *arg)
{
    (void)arg;
    esp_err_t init = network_init();
    if (init != ESP_OK) ESP_LOGE(TAG, "Network init failed: %s", esp_err_to_name(init));
    for (;;) {
        request_t request;
        if (xQueueReceive(requests, &request, pdMS_TO_TICKS(20)) != pdTRUE) {
            portENTER_CRITICAL(&state_lock);
            bool active = network_active;
            portEXIT_CRITICAL(&state_lock);
            if (!active) destroy_client();
            continue;
        }
        response_t reply = { .id = request.id, .result = TRANSPORT_TIMEOUT };
        if (init != ESP_OK) reply.result = TRANSPORT_NETWORK_ERROR;
        else if (current(&request)) {
            if (request.kind == REQUEST_CONNECT) reply.result = connect_worker(&request);
            else {
                portENTER_CRITICAL(&state_lock);
                bool ready = connected && !failed;
                portEXIT_CRITICAL(&state_lock);
                if (ready) {
                    // enqueue copies the payload into the outbox, so a synchronous publish does not
                    // block the socket on the application task. The worker also isolates the internal lock.
                    int id = esp_mqtt_client_enqueue(client, NETWORK_TOPIC,
                        request.payload, (int)request.size, 1, 0, true);
                    reply.result = id > 0 ? TRANSPORT_READY : TRANSPORT_NETWORK_ERROR;
                    reply.token = (publish_token_t){client_context.session, id};
                } else reply.result = TRANSPORT_NETWORK_ERROR;
            }
        }
        // Do not report an expired or cancelled operation as a success.
        if (!current(&request)) reply.result = TRANSPORT_TIMEOUT;
        xQueueSend(responses, &reply, 0);
    }
}

esp_err_t transport_init(void)
{
    if (!NETWORK_ENABLED) {
        ESP_LOGW(TAG, "Network disabled: create .local/firmware-network.json to enable AWS");
        return ESP_OK;
    }
    requests = xQueueCreate(2, sizeof(request_t));
    responses = xQueueCreate(4, sizeof(response_t));
    events = xQueueCreate(16, sizeof(transport_event_t));
    if (!requests || !responses || !events) return ESP_ERR_NO_MEM;
    return xTaskCreate(worker, "network_worker", 8192, NULL, 4, NULL) == pdPASS
        ? ESP_OK : ESP_ERR_NO_MEM;
}

static transport_result_t exchange(request_t *request, publish_token_t *token)
{
    if (!requests) return TRANSPORT_AUTH_ERROR;
    if (transport_now_ms() >= request->deadline) return TRANSPORT_TIMEOUT;
    request->id = ++request_id;
    portENTER_CRITICAL(&state_lock);
    request->generation = generation;
    portEXIT_CRITICAL(&state_lock);
    if (xQueueSend(requests, request, 0) != pdTRUE) return TRANSPORT_NETWORK_ERROR;
    while (transport_now_ms() < request->deadline) {
        response_t reply;
        if (xQueueReceive(responses, &reply, remaining_ticks(request->deadline)) != pdTRUE)
            return TRANSPORT_TIMEOUT;
        if (reply.id != request->id) continue; // Late result of an old request.
        if (transport_now_ms() >= request->deadline) return TRANSPORT_TIMEOUT;
        if (token && reply.result == TRANSPORT_READY) *token = reply.token;
        return reply.result;
    }
    return TRANSPORT_TIMEOUT;
}

transport_result_t transport_connect(int64_t deadline_ms)
{
    request_t request = { .kind = REQUEST_CONNECT, .deadline = deadline_ms };
    return exchange(&request, NULL);
}

transport_result_t transport_publish(const char *payload, size_t size,
                                     int64_t deadline_ms, publish_token_t *token)
{
    if (!payload || !token || size == 0 || size >= WIRE_CAPACITY)
        return TRANSPORT_NETWORK_ERROR;
    request_t request = { .kind = REQUEST_PUBLISH, .deadline = deadline_ms, .size = size };
    memcpy(request.payload, payload, size); // Copy before returning; do not keep the caller's pointer.
    return exchange(&request, token);
}

transport_result_t transport_next_event(int64_t deadline_ms, transport_event_t *event)
{
    if (!events || !event) return TRANSPORT_NETWORK_ERROR;
    while (transport_now_ms() < deadline_ms) {
        portENTER_CRITICAL(&state_lock);
        bool error = failed;
        portEXIT_CRITICAL(&state_lock);
        if (error) return TRANSPORT_NETWORK_ERROR;
        TickType_t ticks = remaining_ticks(deadline_ms);
        if (ticks == 0) return TRANSPORT_TIMEOUT;
        if (ticks > pdMS_TO_TICKS(20)) ticks = pdMS_TO_TICKS(20);
        if (xQueueReceive(events, event, ticks) == pdTRUE)
            return transport_now_ms() < deadline_ms ? TRANSPORT_READY : TRANSPORT_TIMEOUT;
    }
    return TRANSPORT_TIMEOUT;
}

void transport_close(void)
{
    portENTER_CRITICAL(&state_lock);
    generation++; // An old request must not return success after a cancel.
    network_active = false;
    connected = false;
    portEXIT_CRITICAL(&state_lock);
}
