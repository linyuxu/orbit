/* A call over Orbit's audio relay (orbit/server/watch.py). Three tasks while it runs: the call's own (start, read the
 * down stream: audio into a ring buffer, events to the screen; its end), the microphone's (100 ms uploads, on one
 * kept-alive connection) and the speaker's (the ring buffer to the codec).
 *
 * Echo, for now: half-duplex. While the speaker plays (and 400 ms after), the upload is silence, so the model does not
 * hear itself; the cost is no talking over it. (Next: ESP-SR's AEC with the playback as its reference.) */
#include <string.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/ringbuf.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "cJSON.h"
#include "orbit.h"

static const char *TAG = "relay";
#define CHUNK_BYTES (ORBIT_RATE * 2 * ORBIT_CHUNK_MS / 1000)   /* 4800: 100 ms of 16-bit mono */
#define PLAY_BUF (ORBIT_RATE * 2 * 20)                          /* 20 s of the model's voice, in PSRAM */
#define MUTE_TAIL_MS 400

static volatile call_state_t s_state = CALL_IDLE;
static volatile bool s_hangup;
static volatile int64_t s_played_ms;      /* when the speaker last played (the half-duplex) */
static char s_call[48];
static RingbufHandle_t s_play;
static TaskHandle_t s_up_task, s_play_task;

call_state_t call_state(void) { return s_state; }
static int64_t now_ms(void) { return esp_timer_get_time() / 1000; }

static void url(char *out, size_t n, const char *path)
{
    snprintf(out, n, "http://%s:%d%s", CONFIG_ORBIT_HOST, CONFIG_ORBIT_PORT, path);
}

static esp_http_client_handle_t client(const char *path, esp_http_client_method_t m, int timeout_ms)
{
    char u[160];
    url(u, sizeof u, path);
    esp_http_client_config_t c = { .url = u, .method = m, .timeout_ms = timeout_ms, .keep_alive_enable = true,
                                   .buffer_size = 4096, .buffer_size_tx = 2048 };
    esp_http_client_handle_t h = esp_http_client_init(&c);
    esp_http_client_set_header(h, "Authorization", "Bearer " CONFIG_ORBIT_TOKEN);
    return h;
}

/* A JSON call: its answer (cJSON, the caller frees it) or NULL; *status: the HTTP status (0: no answer). */
static cJSON *call_json(const char *path, esp_http_client_method_t m, const char *body, int *status)
{
    esp_http_client_handle_t h = client(path, m, 15000);
    if (body) esp_http_client_set_header(h, "Content-Type", "application/json");
    cJSON *out = NULL;
    *status = 0;
    if (esp_http_client_open(h, body ? strlen(body) : 0) == ESP_OK) {
        if (body) esp_http_client_write(h, body, strlen(body));
        int len = esp_http_client_fetch_headers(h);
        *status = esp_http_client_get_status_code(h);
        int cap = len > 0 ? len + 1 : 8192;
        char *buf = heap_caps_malloc(cap, MALLOC_CAP_SPIRAM);
        int got = 0, r;
        while (buf && got < cap - 1 && (r = esp_http_client_read(h, buf + got, cap - 1 - got)) > 0) got += r;
        if (buf) { buf[got] = 0; out = cJSON_Parse(buf); free(buf); }
    }
    esp_http_client_close(h);
    esp_http_client_cleanup(h);
    return out;
}

static bool read_exact(esp_http_client_handle_t h, uint8_t *buf, int n)
{
    int got = 0;
    while (got < n) {
        int r = esp_http_client_read(h, (char *)buf + got, n - got);
        if (r <= 0) return false;
        got += r;
    }
    return true;
}

/* ------------------------------------------------------------------ the microphone and the speaker */
static void up_task(void *arg)
{
    char path[96];
    snprintf(path, sizeof path, "/api/live/watch/%s/up", s_call);
    esp_http_client_handle_t h = client(path, HTTP_METHOD_POST, 5000);
    esp_http_client_set_header(h, "Content-Type", "application/octet-stream");
    uint8_t *pcm = heap_caps_malloc(CHUNK_BYTES, MALLOC_CAP_INTERNAL);
    while (s_state == CALL_LIVE && pcm) {
        if (esp_codec_dev_read(g_mic, pcm, CHUNK_BYTES) != ESP_CODEC_DEV_OK) break;
        if (now_ms() - s_played_ms < MUTE_TAIL_MS) memset(pcm, 0, CHUNK_BYTES);  /* (the half-duplex) */
        esp_http_client_set_post_field(h, (const char *)pcm, CHUNK_BYTES);
        if (esp_http_client_perform(h) != ESP_OK) ESP_LOGW(TAG, "an upload failed");
    }
    free(pcm);
    esp_http_client_cleanup(h);
    s_up_task = NULL;
    vTaskDelete(NULL);
}

static void play_task(void *arg)
{
    while (s_state == CALL_LIVE || s_state == CALL_ENDING) {
        size_t n = 0;
        uint8_t *d = xRingbufferReceiveUpTo(s_play, &n, pdMS_TO_TICKS(100), 4800);
        if (!d) continue;
        s_played_ms = now_ms();
        esp_codec_dev_write(g_spk, d, n);
        s_played_ms = now_ms();
        vRingbufferReturnItem(s_play, d);
    }
    s_play_task = NULL;
    vTaskDelete(NULL);
}

static void play_flush(void)
{
    size_t n;
    void *d;
    while ((d = xRingbufferReceiveUpTo(s_play, &n, 0, PLAY_BUF))) vRingbufferReturnItem(s_play, d);
}

/* ------------------------------------------------------------------ an event on the down stream */
static void on_event(const char *json, int len)
{
    cJSON *e = cJSON_ParseWithLength(json, len);
    if (!e) return;
    const char *t = cJSON_GetStringValue(cJSON_GetObjectItem(e, "t"));
    if (t && !strcmp(t, "flush")) play_flush();  /* (the user spoke over the voice) */
    if (t && !strcmp(t, "live")) {
        cJSON *st = cJSON_GetObjectItem(e, "state");
        const char *phase = st ? cJSON_GetStringValue(cJSON_GetObjectItem(st, "phase")) : NULL;
        if (phase && !strcmp(phase, "ended")) s_hangup = true;
        else if (phase) {
            static const char *words[][2] = { {"connecting", "Connecting"}, {"listening", "Listening"},
                                             {"speaking", "Speaking"}, {"standby", "Standby"} };
            for (int i = 0; i < 4; i++)
                if (!strcmp(phase, words[i][0])) ui_status(words[i][1], NULL);
        }
    }
    cJSON_Delete(e);
}

/* ------------------------------------------------------------------ the call */
static void call_task(void *arg)
{
    int status;
    char body[160];
    const char *sid = CONFIG_ORBIT_SID;
    char last[96] = "";
    if (!strlen(sid)) {  /* the last call's session (GET /api/live: its state, ended or not, says whose) */
        cJSON *live = call_json("/api/live", HTTP_METHOD_GET, NULL, &status);
        const char *s = live ? cJSON_GetStringValue(cJSON_GetObjectItem(live, "sid")) : NULL;
        if (s) strlcpy(last, s, sizeof last);
        cJSON_Delete(live);
        sid = last;
    }
    if (!strlen(sid)) { ui_status("No session", "set one: menuconfig → Orbit voice"); goto done; }
    snprintf(body, sizeof body, "{\"sid\": \"%s\"}", sid);
    cJSON *r = call_json("/api/live/watch/start", HTTP_METHOD_POST, body, &status);
    const char *call = r ? cJSON_GetStringValue(cJSON_GetObjectItem(r, "call")) : NULL;
    if (!call) {
        const char *why = r ? cJSON_GetStringValue(cJSON_GetObjectItem(r, "error")) : NULL;
        ESP_LOGW(TAG, "start: %d %s", status, why ? why : "");
        ui_status(status == 401 ? "Token refused" : status == 0 ? "Orbit unreachable" : "Could not call", why ? why : "");
        cJSON_Delete(r);
        goto done;
    }
    strlcpy(s_call, call, sizeof s_call);
    cJSON_Delete(r);
    ESP_LOGI(TAG, "call %s", s_call);

    char path[96];
    snprintf(path, sizeof path, "/api/live/watch/%s/down", s_call);
    esp_http_client_handle_t down = client(path, HTTP_METHOD_GET, 20000);  /* (a ping every 10 s) */
    if (esp_http_client_open(down, 0) != ESP_OK || esp_http_client_fetch_headers(down) < 0 ||
        esp_http_client_get_status_code(down) != 200) {
        ui_status("Could not call", "the voice stream did not open");
        esp_http_client_cleanup(down);
        goto stop;
    }
    s_state = CALL_LIVE;
    ui_status("Listening", "");
    xTaskCreatePinnedToCore(play_task, "play", 4096, NULL, 7, &s_play_task, 1);
    xTaskCreatePinnedToCore(up_task, "up", 6144, NULL, 6, &s_up_task, 0);

    uint8_t head[5];
    uint8_t *payload = heap_caps_malloc(64 * 1024, MALLOC_CAP_SPIRAM);
    while (!s_hangup && payload && read_exact(down, head, 5)) {
        uint32_t n = (uint32_t)head[1] << 24 | head[2] << 16 | head[3] << 8 | head[4];
        if (n > 64 * 1024 || !read_exact(down, payload, n)) break;
        if (head[0] == 'a') xRingbufferSend(s_play, payload, n, pdMS_TO_TICKS(2000));
        else if (head[0] == 'j') on_event((const char *)payload, n);
    }
    free(payload);
    esp_http_client_close(down);
    esp_http_client_cleanup(down);
stop:
    s_state = CALL_ENDING;
    ui_status("Ending", "");
    snprintf(path, sizeof path, "/api/live/watch/%s/stop", s_call);
    cJSON_Delete(call_json(path, HTTP_METHOD_POST, "{}", &status));  /* (ended there already: a 404, fine) */
done:
    s_state = CALL_ENDING;
    for (int i = 0; i < 50 && (s_up_task || s_play_task); i++) vTaskDelay(pdMS_TO_TICKS(100));
    play_flush();
    s_state = CALL_IDLE;
    s_hangup = false;
    ui_status("Ready", "tap or press to call");
    vTaskDelete(NULL);
}

void call_toggle(void)
{
    if (s_state == CALL_IDLE) {
        s_state = CALL_STARTING;
        s_hangup = false;
        ui_status("Calling", "");
        xTaskCreatePinnedToCore(call_task, "call", 8192, NULL, 5, NULL, 0);
    } else if (s_state == CALL_LIVE || s_state == CALL_STARTING) {
        s_hangup = true;  /* (the down stream's next frame, a ping at most 10 s later, ends it; stop says so at once) */
        if (s_state == CALL_LIVE && s_call[0]) {
            char path[96];
            int status;
            snprintf(path, sizeof path, "/api/live/watch/%s/stop", s_call);
            cJSON_Delete(call_json(path, HTTP_METHOD_POST, "{}", &status));
        }
    }
}

void relay_init(void)
{
    s_play = xRingbufferCreateWithCaps(PLAY_BUF, RINGBUF_TYPE_BYTEBUF, MALLOC_CAP_SPIRAM);
}
