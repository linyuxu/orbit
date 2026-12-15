idf_component_register(SRCS "main.c" "relay.c" "ui.c"
                       INCLUDE_DIRS "."
                       REQUIRES esp_wifi nvs_flash esp_http_client json esp_ringbuf esp_driver_gpio esp_driver_i2s esp_timer)
