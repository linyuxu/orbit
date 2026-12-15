# Orbit voice on a Waveshare ESP32-S3-Touch-AMOLED-1.8

A pocket device for voice calls with an Orbit session: a tap on the screen (or the BOOT button) calls, another ends it.
It talks to the Orbit server over its audio relay (`orbit/server/watch.py`, the watch's): raw PCM 16-bit mono 24 kHz up,
frames down. No WebRTC on the device; the server holds the GPT Live (or Gemini) session.

The board: ESP32-S3 (8 MB PSRAM, 16 MB flash), ES8311 codec with a microphone and a speaker, 1.8" AMOLED (LVGL),
AXP2101 for its lithium battery. Waveshare's BSP (`waveshare/esp32_s3_touch_amoled_1_8`) drives it.

## The server

The device cannot join Tailscale: it reaches the Mac on the home network. On the Mac: Settings → Machines → This
server → **Home network** on (plain HTTP on the Mac's private LAN address, with the token). Its address is shown there
(e.g. `http://192.168.1.20:8770`). The token: `orbit url` on the Mac, the part after `token=`.

## Build and flash

Once: ESP-IDF 5.4 (`git clone -b v5.4.2 --recursive https://github.com/espressif/esp-idf ~/esp/esp-idf`, then
`./install.sh esp32s3` from outside any Python virtualenv).

```sh
. ~/esp/esp-idf/export.sh
cd devices/voice-s3
idf.py menuconfig        # Orbit voice: Wi-Fi network and password, the Mac's LAN address, port 8770, the token,
                         # the session (empty: the last call's)
idf.py build flash monitor
```

The settings land in `sdkconfig` (git-ignored: it holds the Wi-Fi password and the token).

## What it does now

- Calls the configured session, or the last call's (`GET /api/live`), with `POST /api/live/watch/start`.
- Uploads the microphone in 100 ms chunks on one kept-alive connection; plays the down stream through a 20 s ring
  buffer in PSRAM; shows the call's phase (Listening, Speaking, Standby) and ends with the call.
- Echo: half-duplex for now (the microphone sends silence while the speaker plays, and 400 ms after), so the model
  does not hear itself; you cannot talk over it. Next: ESP-SR's AEC with the playback as its reference.
- Power: CPU at 160 MHz, Wi-Fi modem sleep between beacons when nothing flows.

Not yet: the battery level (AXP2101), Wi-Fi set up from the phone instead of menuconfig, AEC.
