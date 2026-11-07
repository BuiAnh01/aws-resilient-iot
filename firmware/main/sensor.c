#include "sensor.h"

#include <stddef.h>
#include <stdint.h>

#include "driver/i2c_master.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "task1";

static i2c_master_bus_handle_t bus = NULL;
static i2c_master_dev_handle_t sensor = NULL;

//crc
static uint8_t sht40_crc8(const uint8_t data[2])//output 8 bit, dự kiến nhận 2 byte
{
    uint8_t crc = 0xFF; //giá trị khởi đầu 255

    for (int i = 0; i < 2; i++) { //xử lý 2 byte
        crc ^= data[i];

        for (int bit = 0; bit < 8; bit++) { //loop 8 lần cho 8 bit
            if (crc & 0x80) {  //bit cao nhất là 1
                crc = (uint8_t)((crc << 1) ^ 0x31);
            } else { //bit là 0
                crc = (uint8_t)(crc << 1);
            }
        }
    }

    return crc;
}

// Dọn tài nguyên khi khởi tạo thất bại.
static void cleanup_after_init_failure(void)
{
    // Gỡ thiết bị trước khi giải phóng bus.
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
        // config bus theo sơ đồ mạch đã làm (GPIO 21,22)
        i2c_master_bus_config_t bus_config = {
            .i2c_port = I2C_NUM_0,
            .sda_io_num = GPIO_NUM_21,
            .scl_io_num = GPIO_NUM_22,
            .clk_source = I2C_CLK_SRC_DEFAULT, //config clock mặc định
            .glitch_ignore_cnt = 7, //đặt ngưỡng lọc xung nhiễu, nếu <7 thì có thể bị loại bỏ
            .flags.enable_internal_pullup = false, //không bật pullup
        };

        esp_err_t result =
            i2c_new_master_bus(&bus_config, &bus); //config i2c theo khai báo rồi kiểm tra xem thành công chưa

        if (result != ESP_OK) {
            return result;
        }
    }

    // Kiểm tra thiết bị tại địa chỉ 7-bit 0x44.
    esp_err_t result = i2c_master_probe(bus, 0x44, 100);

    if (result != ESP_OK) {
        cleanup_after_init_failure();
        return result;
    }

    ESP_LOGI(TAG, "Device responded at address 0x44");

    //---đoạn này thêm để check cụ thể data trong sht40---//
    // Đăng ký thiết bị để thực hiện giao dịch đọc/ghi.
    i2c_device_config_t device_config = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7, //chọn i2c dài 7 bit để phù hợp với sht40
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

    // Gửi một byte lệnh đo.
    uint8_t command = 0xFD;     //0xFD là hãng quy định để sensor đo t, độ ẩm lặp lại cường độ cao

    //lệnh đo
    esp_err_t result = i2c_master_transmit(
        sensor,
        &command,
        sizeof(command),
        100
    );

    if (result != ESP_OK) {
        return result;
    }

    // Chờ khoảng 20 ms trở lên để cảm biến hoàn thành phép đo.
    vTaskDelay(pdMS_TO_TICKS(20) + 1);

    // Đọc sáu byte (do sht40 quy định) phản hồi.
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

    ESP_LOGI(
        "task1",
        "RAW: %02X %02X %02X %02X %02X %02X",
        rx[0], rx[1], rx[2], rx[3], rx[4], rx[5]
    );

    uint8_t crc_temperature = sht40_crc8(&rx[0]);
    uint8_t crc_humidity = sht40_crc8(&rx[3]);

    //lấy nhiệt độ
    ESP_LOGI(
        "task1",
        "Temperature CRC: calculated=%02X received=%02X",
        crc_temperature, rx[2]
    );

    // lấy độ ẩm
    ESP_LOGI(
        "task1",
        "Humidity CRC: calculated=%02X received=%02X",
        crc_humidity, rx[5]
    );

    //dành cho case mà crc khác nhau
    if (crc_temperature != rx[2] || crc_humidity != rx[5]) {
        ESP_LOGE("task1", "CRC mismatch: discard this measurement");
        return ESP_ERR_INVALID_CRC;
    } else {
        ESP_LOGI("task1", "Both CRC checks passed");

        //công thức conver từ hexadecimal sang decimal
        uint16_t raw_temperature = ((uint16_t)rx[0] << 8) | rx[1];
        uint16_t raw_humidity = ((uint16_t)rx[3] << 8) | rx[4];

        //lấy decimal nhận được áp theo công thức của sht40 rồi chia cho 65535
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