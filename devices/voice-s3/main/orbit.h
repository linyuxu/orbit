/* Orbit voice on a Waveshare ESP32-S3-Touch-AMOLED-1.8: a call with an Orbit session over the server's audio relay
 * (orbit/server/watch.py): POST /api/live/watch/start {sid} → {call}; POST …/<call>/up raw PCM 16-bit mono 24 kHz;
 * GET …/<call>/down frames (1 byte type: 'a' audio PCM, 'j' JSON event; 4 bytes big-endian length; the payload);
 * POST …/<call>/stop. The token as Authorization: Bearer. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_codec_dev.h"

#define ORBIT_RATE 24000          /* the relay's PCM: 16-bit mono, little-endian */
#define ORBIT_CHUNK_MS 100        /* an upload: 100 ms of the microphone */

typedef enum { CALL_IDLE, CALL_STARTING, CALL_LIVE, CALL_ENDING } call_state_t;

extern esp_codec_dev_handle_t g_spk, g_mic;

/* relay.c */
void relay_init(void);
void call_toggle(void);           /* the button and the screen's tap: start a call, or end the one running */
call_state_t call_state(void);

/* ui.c */
void ui_init(void);
void ui_status(const char *big, const char *small);   /* the call's state, and a line under it ("" leaves it) */
