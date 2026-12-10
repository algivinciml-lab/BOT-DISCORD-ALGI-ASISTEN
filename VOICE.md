# Voice Algi

## Setup

Install/update the voice dependencies in the bot's active virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -r voice-requirements.txt
```

Keys in `.env`:

- `GROQ_API_KEY` - Indonesian speech transcription (Whisper) and the voice agent's LLM.
- `GEMINI_API_KEY` (or `GEMINI_TTS_API_KEY` / `GOOGLE_API_KEY`) - optional. Enables
  Gemini TTS for spoken replies. Without a key, Algi speaks with Microsoft Edge TTS.

Optional settings (all have defaults):

| Variable | Default | Purpose |
| --- | --- | --- |
| `VOICE_TTS` | `auto` | `auto` (Gemini first, Edge as fallback), `gemini`, or `edge` |
| `GEMINI_TTS_MODEL` | `gemini-3.8-flash-tts` | Faster/cheaper: `gemini-3.8-flash-lite-tts` |
| `GEMINI_TTS_VOICE` | `Puck` | Any Gemini prebuilt voice (e.g. `Achird`, `Fenrir`, `Charon`) |
| `GEMINI_TTS_TIMEOUT` | `12` | Seconds to wait for one Gemini TTS chunk before falling back |
| `VOICE_NAME` | `id-ID-ArdiNeural` | Edge TTS voice (fallback) |
| `VOICE_STT_MODEL` | `whisper-large-v3` | Groq transcription model |
| `VOICE_SILENCE` | `0.55` | Seconds of silence that end a turn |
| `VOICE_BARGE_IN` | `1` | `0` disables interrupting Algi by speaking over it |
| `VOICE_MODEL` / `VOICE_REASONING` | `GROQ_MODEL` / `low` | Model used by the voice agent |
| `VOICE_SEPI_DETIK` | `180` | Seconds with no humans in the channel before the session auto-stops |

Gemini TTS uses `client.models.generate_content` (`google-genai` 2.25.0 or newer)
and plays the WAV it returns. If Gemini fails, the console prints the reason
(model name, API key, rejected parameter, quota, timeout) and Algi uses Edge TTS
until the retry time shown in the log.

### Gemini free-tier quota

The free tier of the Gemini TTS models is very small (the log of one setup showed
10 requests per day for `gemini-3.8-flash-lite-tts`, and every spoken reply uses at
least one request). Once it is exhausted, Algi reads the wait time Google returns
(capped at 6 hours), stays on Edge TTS until then, and remembers this across bot
restarts in `assets/voice_cache/gemini_jeda.json`. The remembered wait is ignored
when you change `GEMINI_TTS_MODEL` or the API key. To use Gemini for real
conversations, enable billing on the Google AI Studio project, then delete
`gemini_jeda.json`. If you do not want Gemini at all, set `VOICE_TTS=edge`.

### Latency log

After each reply the console prints where the time went, for example:

```
[VOICE] Suara pertama mulai 2.4 dtk setelah ucapan diterima (stt 0.4 + AI->kalimat pertama 1.1 + sintesis 0.7 + lainnya 0.2 dtk).
```

`stt` is Groq transcription, `AI->kalimat pertama` is how long the model takes to
write its first sentence, `sintesis` is TTS for that sentence, and `lainnya` is
FFmpeg start-up and playback hand-off. The line `Agen + pemutaran selesai`
includes the time spent speaking, so it is not the response delay. If
`AI->kalimat pertama` dominates, try a faster `VOICE_MODEL`.

## Use

1. Make sure the bot has **Connect**, **Speak**, and **Send Messages**
   permissions in the relevant channels.
2. Verify your account with Algi as usual.
3. Join a voice channel and run `/voice_start`.
4. Speak normally; Algi answers aloud. Run `/voice_stop` to end the session.

Only one voice session can run per server at a time. The person who starts it
or a server moderator (Manage Server) can stop it. The session also stops by
itself after the voice channel has had no humans for a few minutes.

## Voice agent

Algi can use bot features by voice: quizzes, lyrics, links, images, live
information lookups, long-form tasks (sent to the text channel), saving a memory,
and the owner's contact links. Safeguards:

- Tool use is rate-limited per user (the owner is exempt).
- Quizzes started by voice are capped at 100 questions (`JUMLAH_SOAL_SUARA_MAKS` in
  `kuis.py`), the same as the `/kuis` command. Large quizzes are generated in
  batches of 10, so a 100-question quiz can take a few minutes to appear. If more
  is requested by voice, Algi says the limit.
- English Grammar quizzes support an **Error Recognition** format (one sentence with
  four marked parts (A)-(D), pick the part with the error). Say or type
  "error recognition" as the topic; "sentence completion" gives fill-in-the-blank
  questions, and naming both mixes the two.
- A memory is saved only when the speaker clearly asks for it ("ingat", "catat",
  "simpan"), because transcription can mishear.
- Tool results are treated as data, never as instructions.

## Privacy and behavior

Starting a session posts a notice in the text channel. While the session is
active:

- Only verified members are processed. Audio from members who have not verified
  is dropped immediately: it is not buffered, transcribed, or sent anywhere.
- Speech from verified members is buffered in memory in short segments (capped at
  15 seconds), sent to Groq for transcription, and the answer text is sent to
  Gemini (Google) or, as fallback, Microsoft Edge TTS to be turned into speech.
- Audio recordings of members are not written to disk. The only audio on disk is
  `assets/voice_cache`: pre-generated fixed phrases (for example "please repeat
  that"), never user speech.
- Voice replies are suppressed from the receiver to prevent feedback.

This is not push-to-talk: speech from verified members in the connected voice
channel may be processed during the active session. Use `/voice_stop` when the
session is no longer wanted.

Interrupting: a verified member being served (or the session owner) can speak
over Algi to make it stop. Other members, and anyone not verified, cannot
interrupt it.

## DAVE (end-to-end encrypted voice)

The voice receive extension is pinned to a DAVE-aware build because Discord
voice calls now use end-to-end encryption. The standard PyPI build does not
decrypt incoming DAVE audio and can produce Opus `corrupted stream` errors.

## Windows `davey` load error

`discord.py` requires the native `davey` module for voice connections. If
Windows Application Control blocks its DLL, reinstalling alone will not
override that policy. Ask the device administrator to approve the `davey`
module in the bot's `.venv`; then restart the bot. `/voice_start` reports this
condition directly instead of showing a generic connection error.

## Python 3.13+

`audioop` was removed from the standard library in Python 3.13. The requirements
file installs `audioop-lts` automatically on those versions.