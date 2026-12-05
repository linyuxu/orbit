# Dictation

**Speech as text for an input, the way a dictation app cleans it up, in Orbit only (the Mac app, a browser, the phone).**
Held or tapped, the 🎤 of an input (or its key: right ⌥) records; the server transcribes and cleans it up; the text goes in at the
cursor; nothing is sent. Not a call (`gpt-live.md`): no voice answers, no requests made.

## Where and how

| Where | Start / finish | Cancel |
|---|---|---|
| Every input that sends to an agent (`interaction.md` §1 #10): the main input, an Ask box, a follow-up field, a PDF's or a page's card; Mac and phone | the 🎤: held, talk while it is down; tapped, until tapped again | Esc |
| The phone's input: its 🎤 turns the bar into **Dictation mode** (no keyboard: the input is not focused): Keyboard · Talk · Cancel under the input (a call's view's discs), listening at once; the words go in after what is there, Send beside them | Talk: tapped, until tapped again; held, while it is down. The mode stays (sending, another conversation, a reload: `LS dictMode`); Keyboard or a tap in the input leaves it | Cancel |
| The editor in front (any CodeMirror editor: an input, a Markdown file) | its key (right ⌥ by default): held or tapped, the same; ⌘⇧P → Dictate | Esc |

While it listens the 🎤 is red (on a light tint) and a pill over the field gives the time and how to finish (on the
phone a tap on the pill cancels). Done, the pill says "Thinking…" over a bar that runs for the time it should take
(1.8 s + a tenth of the recording, 2–10 s), waits at 90% for the answer, then fills (the server says nothing in
between: one request). Under 0.4 s is no dictation. **Sounds** (as Typeless; `live_dictate_sound`, Settings → Voice →
Dictation → Sounds, on by default): a short rising tick (A5 → E6, ~0.15 s) as it starts listening, a falling one as it
stops (cancelled: softer), lighter than a call's ding; made and played as a call's chime is (`voice-core.js chimeUrl`,
an element a tap unlocked: on an iPhone with the microphone open Web Audio is faint).

**Keys** (Settings → Voice → Keys, `key_dictate` / `key_voice`, every screen of the server): the dictation key and the
voice call's (⌘⇧V by default), as `keys.js` `comboOf` writes them, with a modifier; a right-hand modifier alone
(`"AltRight"`: right ⌥, dictation's default; the left ones are typing's), or two or more modifiers alone (`"CAS:"`:
⌃⌥⇧), as Typeless's fn; a click on the setting takes the next key pressed, or the modifiers held as they are
let go (one alone is refused: typing's; Esc cancels), refuses one another shortcut has (saying whose) or the other's,
and Reset gives the default back. Modifiers alone (`dictate.js` CHORD): held 0.25 s, dictation listens until one is
let go; tapped, until the next tap; the voice call's is a tap; a key pressed with them (⌃⌥⇧K) makes it a shortcut, and
drops a recording the hold began. The ⌘/ sheet, ⌘⇧P and the buttons' titles follow (`commands.js` `rebindCustomKeys`). A site's page beside
(`framekeys.js`) still hands Orbit only ⌘⇧V.

## Pipeline (`orbit/services/dictate.py`, `POST /api/dictate?sid=&level=`, the body is the recording)

1. **Record** (`web/src/dictate.js`): MediaRecorder, webm/opus (Chrome) or mp4 (Safari, WebKit), sent as it is.
2. **Transcribe**: OpenAI `gpt-transcribe` ($0.0045 a minute, by the second rounded up) with `keywords`: the session's
   name, its folder's, and the words of its last 8 requests with a digit, a dot, a dash, an underscore or a capital
   (`ml-docker`, `asides.js`, `GitHub`), 40 at most. Keywords, not `prompt`: measured, they fix the terms in Chinese and
   English alike; a prompt as well made it worse.
3. **Clean up** (`live_dictate`: `raw` · `light` (default) · `rewrite`): `gpt-6-luna` ($0.10 / $0.50 per 1M tokens),
   no reasoning: the speaker's self-corrections applied, fillers, false starts and repeats out, punctuation; the
   keywords spelled as given; the meaning, words and languages kept (no translation, no answer); `rewrite` also makes
   clear sentences and a list when the speaker lists things. Failed: the transcript as it is (`polish_error`).
4. **Insert** (`CM.dictated`): the transcript at the selection, then the cleaned text over it, each its own undo step:
   ⌘Z gives back the words as said. A field closed meanwhile: the text is copied.

Orbit's OpenAI keys (Settings → Voice) are used in order, as for calls; the page never sees them.

## Choices (measured 2026-12-03, this key)

| Question | Measured | Chosen |
|---|---|---|
| Transcriber | `gpt-4o-transcribe` (shut down 2027-02-26) got the terms right only with a prompt; `gpt-transcribe` with `keywords` got them right in both languages | `gpt-transcribe` + `keywords` |
| Clean-up model | on four transcripts with corrections, a list and a question: `gpt-5.4-nano` kept a corrected word; `gpt-5.4-mini` made no list; `gpt-4.1-mini` (retired 2027-01-14) and `gpt-6-luna` right, ~0.8–1.2 s | `gpt-6-luna` |
| Live text while talking | the corrections can only be applied once the speaker is done | after letting go (a later step could show the transcript as it comes) |
