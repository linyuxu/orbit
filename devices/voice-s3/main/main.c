/* Start-up: Wi-Fi (menuconfig: Orbit voice), the screen, the audio codec at the relay's 24 kHz, the BOOT button. */
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/event_groups.h"
#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_event.h"
#include "nvs_flash.h"
#include "driver/gpio.h"
#include "bsp/esp-bsp.h"
#include "orbit.h"

static const char *TAG = "orbit";
esp_codec_dev_handle_t g_spk, g_mic;

static EventGroupHandle_t s_net;
#define NET_UP BIT0

static void on_wifi(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && (id == WIFI_EVENT_STA_START || id == WIFI_EVENT_STA_DISCONNECTED)) {
        xEventGroupClearBits(s_net, NET_UP);
        if (id == WIFI_EVENT_STA_DISCONNECTED) ui_status("No Wi-Fi", "reconnecting…");
        esp_wifi_connect();
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(s_net, NET_UP);
        ESP_LOGI(TAG, "Wi-Fi up");
        if (call_state() == CALL_IDLE) ui_status("Ready", "tap or press to call");
    }
}

static void wifi_start(void)
{
    s_net = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_wifi, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_wifi, NULL));
    wifi_config_t wc = {0};
    strlcpy((char *)wc.sta.ssid, CONFIG_ORBIT_WIFI_SSID, sizeof(wc.sta.ssid));
    strlcpy((char *)wc.sta.password, CONFIG_ORBIT_WIFI_PASS, sizeof(wc.sta.password));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    ESP_ERROR_CHECK(esp_wifi_start());
    esp_wifi_set_ps(WIFI_PS_MIN_MODEM);  /* (asleep between beacons when nothing flows: the battery) */
}

static void audio_start(void)
{
    i2s_std_config_t i2s = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(ORBIT_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {  /* (the BSP's pins: bsp/esp32_s3_touch_amoled_1_8.h) */
            .mclk = BSP_I2S_MCLK, .bclk = BSP_I2S_SCLK, .ws = BSP_I2S_LCLK, .dout = BSP_I2S_DOUT, .din = BSP_I2S_DSIN,
            .invert_flags = { .mclk_inv = false, .bclk_inv = false, .ws_inv = false },
        },
    };
    ESP_ERROR_CHECK(bsp_audio_init(&i2s));
    g_spk = bsp_audio_codec_speaker_init();
    g_mic = bsp_audio_codec_microphone_init();
    esp_codec_dev_sample_info_t fs = { .sample_rate = ORBIT_RATE, .channel = 1, .bits_per_sample = 16 };
    ESP_ERROR_CHECK(esp_codec_dev_open(g_spk, &fs) == ESP_CODEC_DEV_OK ? ESP_OK : ESP_FAIL);
    ESP_ERROR_CHECK(esp_codec_dev_open(g_mic, &fs) == ESP_CODEC_DEV_OK ? ESP_OK : ESP_FAIL);
    esp_codec_dev_set_out_vol(g_spk, 70);
    esp_codec_dev_set_in_gain(g_mic, 30.0);
}

/* The BOOT button (GPIO0, pressed: low): a press starts or ends the call. */
static void button_task(void *arg)
{
    gpio_config_t io = { .pin_bit_mask = 1ULL << GPIO_NUM_0, .mode = GPIO_MODE_INPUT, .pull_up_en = GPIO_PULLUP_ENABLE };
    gpio_config(&io);
    int was = 1;
    for (;;) {
        int now = gpio_get_level(GPIO_NUM_0);
        if (was && !now) call_toggle();
        was = now;
        vTaskDelay(pdMS_TO_TICKS(30));  /* (also the debounce) */
    }
}

void app_main(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
    ui_init();
    ui_status("Starting", "");
    audio_start();
    relay_init();
    if (!strlen(CONFIG_ORBIT_WIFI_SSID) || !strlen(CONFIG_ORBIT_HOST) || !strlen(CONFIG_ORBIT_TOKEN)) {
        ui_status("Not set up", "idf.py menuconfig → Orbit voice");
        return;
    }
    wifi_start();
    xTaskCreate(button_task, "button", 3072, NULL, 5, NULL);
}
