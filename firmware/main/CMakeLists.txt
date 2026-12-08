idf_component_register(
    SRCS "app_main.c" "sensor.c" "sequence.c" "queue.c"
         "telemetry.c" "delivery.c" "../transport.c"
    INCLUDE_DIRS "." ".." "../.pio/network"
    REQUIRES esp_driver_i2c nvs_flash esp_timer esp_wifi esp_event esp_netif mqtt esp_app_format
)
