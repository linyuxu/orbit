"""GPT Live voice settings (Settings → Voice): each a desk setting named live_*, read when a call starts.

The voice, model, standby and wake settings go into the session's create body (fixed for the call's life); language,
answer length, the spoken acknowledgement and the user's own instructions shape the instructions and the delegation
handling. Ranges are the API's (POST /v1/live/sessions).
"""

from __future__ import annotations

from typing import Any

MODELS = ("gpt-live-1.2", "gpt-live-1.1", "gpt-live-1")
PROVIDERS = ("openai", "gemini")  # GPT Live (WebRTC, the page or the app to OpenAI) · Gemini Live (services/live/gemini.py: the server holds it)
GEMINI_MODELS = ("gemini-4-live", "gemini-3.8-live", "gemini-3.1-flash-live-preview")
GEMINI_VOICES = ("Puck", "Charon", "Kore", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr")  # (prebuilt; "": the model's own)
GEMINI_RATES = {"in": 0.005, "out": 0.018}  # USD a minute of audio, in and out (Google's price for gemini-4-live)

# The built-in voices: (name, what the guide's voice table says about it; "" where it says nothing).
VOICES: tuple[tuple[str, str], ...] = (
    ("marin", "default"), ("cedar", ""), ("alloy", ""), ("ash", ""), ("ballad", ""), ("coral", ""), ("echo", ""),
    ("sage", ""), ("shimmer", ""), ("verse", ""),
    ("gleam", "English, North American, feminine"), ("meridian", "English, North American, masculine"),
    ("halo", "English, British, feminine"), ("vesper", "English, British, masculine"),
    ("pearl", "English, Australian, feminine"), ("quartz", "English, Australian, feminine"),
    ("ripple", "English, Australian, masculine"), ("willow", "English, Irish, feminine"),
    ("stone", "English, Irish, masculine"), ("delta", "English, Southern U.S., feminine"),
    ("cinder", "English, Southern U.S., masculine"), ("beacon", "English, Filipino, masculine"),
    ("harema", "Japanese, feminine"), ("shida", "Japanese, masculine"), ("noeul", "Korean, feminine"),
    ("nira", "Hindi, feminine"), ("nuri", "German, feminine"), ("juni", "German, feminine"),
    ("flitz", "German, masculine"), ("brise", "French, feminine"), ("sillage", "French, masculine"),
    ("bossa", "Portuguese, Brazilian, feminine"), ("tempo", "Portuguese, Brazilian, masculine"),
    ("calandria", "Spanish, Argentine, feminine"), ("compas", "Spanish, Argentine, masculine"),
    ("hornero", "Spanish, Argentine, masculine"), ("luciernaga", "Spanish, Mexican, feminine"),
    ("destello", "Spanish, Mexican, masculine"),
)
VOICE_NAMES = tuple(v for v, _ in VOICES)

# The language it speaks: "auto" follows the user; otherwise the instructions name the language.
LANGUAGES = {"auto": "", "zh": "Mandarin Chinese (Simplified)", "en": "English", "ja": "Japanese", "ko": "Korean",
             "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese"}
EAGERNESS = ("low", "medium", "high")  # speech_eagerness: how soon it takes its turn after the user pauses
WAKE = (0.3, 0.5, 0.7)  # vad_threshold: wakes on quieter speech · normal · needs clear speech
PROMPT_MAX = 4000  # characters of the user's own instructions (the API allows 16 384 tokens in all)
RATES = {"active": 0.05, "standby": 0.02, "video": 0.02}  # USD a minute, billed by the second (OpenAI's price for gpt-live-1, 1.1 and 1.2; video, 1.2 only: 0.02 more while shown)

DEFAULTS: dict[str, Any] = {
    "live_provider": "openai",  # whose voice model: openai (GPT Live) | gemini (Gemini Live, a Gemini API key)
    "live_gemini_model": "gemini-4-live",
    "live_gemini_voice": "",    # a prebuilt voice; "": the model's own
    "live_model": "gpt-live-1.2",
    "live_voice": "marin",
    "live_language": "auto",
    "live_idle_s": 30,       # standby after this many seconds without speech either way; 0: never (always active)
    "live_hangup_min": 10,   # hang up after this many minutes with nothing said either way (a call left on by mistake costs $1.20 an hour in standby); 0: never
    "live_wake": 0.5,        # how clear speech must be to wake it from standby (vad_threshold)
    "live_eagerness": "medium",  # how soon GPT Live answers when the user pauses (speech_eagerness): low waits longer (room to think) · medium · high
    "live_turn_pause": 1.5,  # seconds without words that end what the user says: a request waits for it (GPT Live hands over sooner)
    "live_ack": True,
    "live_switch_focus": False,  # a switch or transfer ("切到 X") brings X's conversation to the front on every screen        # say a short "on it" when a task starts (off: silent until there is something to say)
    "live_chime": True,      # the page's sounds: a rising ding when the call is connected (speak now), a falling one at its end
    "live_chime_sound": "single",  # which (the page makes them: web/src/voice-core.js CHIMES)
    "live_detail": "brief",  # results: brief (one to three sentences) | detailed (the key details too)
    "live_dictate": "light",  # dictation (the input's 🎤, services/dictate.py): raw | light (fixed) | rewrite (reorganized)
    "live_dictate_sound": True,  # dictation's tick as it starts listening and as it stops (the page makes it: dictate.js)
    "live_context": True,    # the session's recent requests and answers at the call's start
    "live_prompt": "",       # the user's own instructions, after Orbit's
    "live_budget": 0.0,      # what the user said is left on their OpenAI account (USD; 0: not given); an API key cannot read it
    "live_budget_at": 0.0,   # when they said so (set by the desk): calls since count down from it
}


CHIME_SOUNDS = ("wood", "bell", "single", "bowl", "temple")


def check(k: str, v: Any) -> None:
    """ValueError when v is not a value for setting k (the type is checked by the desk)."""
    if k == "live_model" and v not in MODELS:
        raise ValueError(f"live_model is one of {', '.join(MODELS)}")
    if k == "live_provider" and v not in PROVIDERS:
        raise ValueError(f"live_provider is one of {', '.join(PROVIDERS)}")
    if k == "live_gemini_model" and v not in GEMINI_MODELS:
        raise ValueError(f"live_gemini_model is one of {', '.join(GEMINI_MODELS)}")
    if k == "live_gemini_voice" and v and v not in GEMINI_VOICES:
        raise ValueError(f"live_gemini_voice is one of {', '.join(GEMINI_VOICES)} (or \"\")")
    if k == "live_voice" and v not in VOICE_NAMES:
        raise ValueError(f"no such voice: {v}")
    if k == "live_language" and v not in LANGUAGES:
        raise ValueError(f"live_language is one of {', '.join(LANGUAGES)}")
    if k == "live_idle_s" and not (v == 0 or 5 <= v <= 60):
        raise ValueError("live_idle_s is 5–60 seconds, or 0 (never standby)")
    if k == "live_hangup_min" and not (v == 0 or 1 <= v <= 120):
        raise ValueError("live_hangup_min is 1–120 minutes, or 0 (never)")
    if k == "live_turn_pause" and not 0.5 <= v <= 5:
        raise ValueError("live_turn_pause is 0.5–5 seconds")
    if k == "live_eagerness" and v not in EAGERNESS:
        raise ValueError(f"live_eagerness is one of {', '.join(EAGERNESS)}")
    if k == "live_wake" and v not in WAKE:
        raise ValueError(f"live_wake is one of {', '.join(map(str, WAKE))}")
    if k == "live_chime_sound" and v not in CHIME_SOUNDS:
        raise ValueError(f"live_chime_sound is one of {', '.join(CHIME_SOUNDS)}")
    if k == "live_detail" and v not in ("brief", "detailed"):
        raise ValueError("live_detail is brief or detailed")
    if k == "live_dictate" and v not in ("raw", "light", "rewrite"):
        raise ValueError("live_dictate is raw, light or rewrite")
    if k == "live_budget" and not 0 <= v <= 100000:
        raise ValueError("live_budget is 0–100000 (USD)")
    if k == "live_prompt" and len(v) > PROMPT_MAX:
        raise ValueError(f"live_prompt is at most {PROMPT_MAX} characters")


def current(settings: dict | None) -> dict[str, Any]:
    """The live settings in force: the user's where valid, else the default."""
    out = dict(DEFAULTS)
    for k, d in DEFAULTS.items():
        v = (settings or {}).get(k, d)
        if type(v) is type(d) or (type(d) is float and type(v) is int):
            try:
                check(k, float(v) if type(d) is float else v)
                out[k] = float(v) if type(d) is float else v
            except ValueError:
                pass
    return out
