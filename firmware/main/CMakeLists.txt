idf_component_register(
    SRCS "app_main.c" "sensor.c" "sequence.c" "queue.c"
    INCLUDE_DIRS "."
    REQUIRES esp_driver_i2c nvs_flash
)