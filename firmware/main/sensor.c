#include "sensor.h"

#include <stddef.h>
#include <stdint.h>

#include "driver/i2c_master.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "sensor";

static i2c_master_bus_handle_t bus = NULL;
static i2c_master_dev_handle_t sensor = NULL;

// SHT40 CRC-8 over 2 data bytes
static uint8_t sht40_crc8(const uint8_t data[2])
{
    uint8_t crc = 0xFF; // initial value 255

    for (int i = 0; i < 2; i++) { // 2 bytes
        crc ^= data[i];

        for (int bit = 0; bit < 8; bit++) { // 8 bits
            if (crc & 0x80) {  // top bit is 1
                crc = (uint8_t)((crc << 1) ^ 0x31);
            } else { // top bit is 0
                crc = (uint8_t)(crc << 1);
            }
        }
    }

    return crc;
}

// Release resources when initialisation fails.
static void cleanup_after_init_failure(void)
{
    // Remove the device before freeing the bus.
    if (sensor != NULL) {
        esp_err_t result = i2c_master_bus_rm_device(sensor);

        if (result != ESP_OK) {
            ESP_LOGE(TAG, "Remove device failed: %s",
                     esp_err_to_name(result));
            return;
        }

        sensor = NULL;
    }

    if (bus != NULL) {
        esp_err_t result = i2c_del_master_bus(bus);

        if (result == ESP_OK) {
            bus = NULL;
        } else {
            ESP_LOGE(TAG, "Remove bus failed: %s",
                     esp_err_to_name(result));
        }
    }
}

esp_err_t sensor_init(void)
{
    if (sensor != NULL) {
        return ESP_OK;
    }

    if (bus == NULL) {
        // Bus wiring as in the circuit (GPIO 21, 22)
        i2c_master_bus_config_t bus_config = {
            .i2c_port = I2C_NUM_0,
            .sda_io_num = GPIO_NUM_21,
            .scl_io_num = GPIO_NUM_22,
            .clk_source = I2C_CLK_SRC_DEFAULT, // default clock
            .glitch_ignore_cnt = 7, // glitch filter threshold
            .flags.enable_internal_pullup = false, // external pull-ups on the board
        };

        esp_err_t result =
            i2c_new_master_bus(&bus_config, &bus);

        if (result != ESP_OK) {
            return result;
        }
    }

    // Probe the device at 7-bit address 0x44.
    esp_err_t result = i2c_master_probe(bus, 0x44, 100);

    if (result != ESP_OK) {
        cleanup_after_init_failure();
        return result;
    }

    ESP_LOGI(TAG, "SHT40 found at I2C address 0x44");

    // Register the device for read/write transactions.
    i2c_device_config_t device_config = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7, // SHT40 uses a 7-bit address
        .device_address = 0x44,
        .scl_speed_hz = 100000,
    };

    result = i2c_master_bus_add_device(
        bus,
        &device_config,
        &sensor
    );

    if (result != ESP_OK) {
        cleanup_after_init_failure();
    }

    return result;
}

esp_err_t sensor_read(sensor_reading_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    if (sensor == NULL) {
        return ESP_ERR_INVALID_STATE;
    }

    // 0xFD: measure temperature and humidity with high repeatability (SHT40 datasheet).
    uint8_t command = 0xFD;

    esp_err_t result = i2c_master_transmit(
        sensor,
        &command,
        sizeof(command),
        100
    );

    if (result != ESP_OK) {
        return result;
    }

    // Wait at least 20 ms for the measurement to finish.
    vTaskDelay(pdMS_TO_TICKS(20) + 1);

    // Read the 6-byte response defined by the SHT40.
    uint8_t rx[6] = {0};

    result = i2c_master_receive(
        sensor,
        rx,
        sizeof(rx),
        100
    );

    if (result != ESP_OK) {
        return result;
    }

    uint8_t crc_temperature = sht40_crc8(&rx[0]);
    uint8_t crc_humidity = sht40_crc8(&rx[3]);

    // Raw bytes only at DEBUG level, for sensor troubleshooting.
    ESP_LOGD(TAG, "RAW %02X %02X %02X %02X %02X %02X | CRC T calc=%02X H calc=%02X",
             rx[0], rx[1], rx[2], rx[3], rx[4], rx[5], crc_temperature, crc_humidity);

    if (crc_temperature != rx[2] || crc_humidity != rx[5]) {
        ESP_LOGE(TAG, "CRC mismatch (T %02X/%02X, H %02X/%02X calc/recv): measurement discarded",
                 crc_temperature, rx[2], crc_humidity, rx[5]);
        return ESP_ERR_INVALID_CRC;
    } else {
        // Raw 16-bit values
        uint16_t raw_temperature = ((uint16_t)rx[0] << 8) | rx[1];
        uint16_t raw_humidity = ((uint16_t)rx[3] << 8) | rx[4];

        // SHT40 conversion formulas (divide by 65535)
        float temperature_c =
            -45.0f + 175.0f * raw_temperature / 65535.0f;

        float humidity_pct =
            -6.0f + 125.0f * raw_humidity / 65535.0f;

        if (humidity_pct < 0.0f) {
            humidity_pct = 0.0f;
        } else if (humidity_pct > 100.0f) {
            humidity_pct = 100.0f;
        }

        out->temperature_c = temperature_c;
        out->humidity_pct = humidity_pct;
    }

    return ESP_OK;
}