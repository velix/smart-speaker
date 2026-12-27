# voice-assistant

Smart speaker daemon for **Raspberry Pi 3 Model B + ReSpeaker 2-Mic HAT (KS0314)**,
running 64-bit Raspberry Pi OS (trixie).
Audio in/out via the HAT (mic capture, 3.5 mm jack to a powered speaker).

Wake word, VAD capture, and playback are run locally.
STT is hosted on smallthink (Parakeet, CPU). TTS is run locally on the Pi
(Chotu). Reasoning, personality, and knowledge are behind OpenWebUI.
Reply compression is run on the Strata engine (gpu-machine).

Pipeline: **openWakeWord (local) → webrtcvad → STT → LLM → TTS → playback**,
with barge-in and a health endpoint for uptime-kuma.
Barge-in means playback is stopped by the wake word or the HAT button.

Current engine choices (all swappable in `config.yaml`, A/B validated
2026-11-01 to 2026-12-27 — measurements in `KNOWLEDGE.md`):

| Stage | Engine | Where | Measured |
|---|---|---|---|
| Wake word | openWakeWord `hey_jarvis` (onnx) | Pi | RTF ~0.5 (real-time) |
| STT | Parakeet TDT 0.6B v3 (onnx-asr), `stt.engine: "whisper"` | smallthink (CPU) | mean 0.40 s |
| LLM | OpenWebUI workspace model `jarvis` (server-side chat) | OpenWebUI | ~1 s plain, 14 s live tool turn |
| Reply compression | Strata engine `qwen4-35b-a3b-ud-q4_k_xl` | gpu-machine | 3.58 s live (236-word reply) |
| TTS | Chotu-TTS v0.3 (in-process ONNX), `tts.engine: "chotu"` | Pi (CPU) | first chunk 0.19 s |
| TTS fallback | piper (maintained `piper-tts` wheel) | Pi (local) | first chunk 2.75 s (A/B), automatic |

End-to-end: roughly **1.5–2.5 s** from end of speech to first audio on short
turns (component estimate). Tool turns with compression measured **19.0 s** on
2026-12-27 (see `KNOWLEDGE.md`).

Managed with [uv](https://docs.astral.sh/uv/).

## Layout

```
pyproject.toml            # deps, console script, build config
config.yaml               # runtime configuration (all engine switches)
voice-assistant.service   # systemd unit
src/voice_assistant/
    assistant.py          # main daemon: wake/button → VAD → STT → LLM → TTS → playback
    audio_io.py           # mic capture (stereo → mono), playback, PCM/WAV/MP3 conversion
    vad.py                # webrtcvad end-of-speech detection
    wake_word.py          # openWakeWord + GPIO17 button trigger
    ollama_stt.py         # reply compression client (Strata) + dormant Ollama STT path
    whisper_stt.py        # STT via OpenAI-compatible /v1/audio/transcriptions (Parakeet)
    openwebui_client.py   # OpenWebUI client: server-side chat (Path A), STT/TTS fallbacks
    openai_tts.py         # TTS via OpenAI-compatible /v1/audio/speech (dormant — Kokoro retired)
    chotu_tts.py          # Chotu-TTS v0.3 in-process on the Pi (production TTS)
    piper_engine.py       # local piper TTS (fallback engine), sentence-streamed
    leds.py               # APA102 status LEDs (optional)
    health.py             # GET /health JSON endpoint
    interfaces/           # vendored seeed mic_hat apa102.py + pixels.py
docs/                     # runbooks + experiment notes (see below)
scripts/                  # pi-update.sh, setup-pi-tts.sh, STT/TTS A/B harnesses
tests/                    # unit tests (no hardware needed)
```

## Development (any machine)

```bash
uv sync                          # creates .venv, installs deps + the package (editable)
uv run pytest                    # unit tests
uv run voice-assistant --help
```

`spidev`, `RPi-GPIO`, `lgpio`, `openwakeword`, and `piper-tts` are installed only
on Linux (`sys_platform`/`platform_machine` markers). The project therefore
syncs and tests fine on macOS. LEDs and the wake-word model are disabled
there. On the aarch64 Pi, everything is installed by `uv sync`, wake word
included.

## Deploy on the Pi (git pull workflow)

A checkout of this repo lives at `/opt/voice-assistant` on the Pi. Updates are
pulled from GitHub. No manual file copying is needed. First-time setup:
**`docs/pi-setup-from-scratch.md`** is the validated, reproducible runbook
(OS flash, `wm8960-soundcard` overlay, mixer gates, deploy, systemd).

After a push from the dev machine, the Pi is updated with:

```bash
./scripts/pi-update.sh        # git pull --ff-only + uv sync (+ service restart if running)
```

### Secrets (this repo is public — no secrets in it)

`config.yaml` ships with empty `openwebui.base_url` / `api_key`. The real
values are provided on the Pi in **either** (or both) of:

1. **`/opt/voice-assistant/config.local.yaml`** (gitignored, overlays config.yaml)
2. **`/etc/voice-assistant.env`** (loaded by the systemd unit):
   `OPENWEBUI_BASE_URL=...`, `OPENWEBUI_API_KEY=...`

Precedence order: env vars, then the local file, then config.yaml.

## STT

Selected by `stt.engine` in config.yaml:

- `"ollama"` (dormant) — any audio-capable Ollama chat model via the
  OpenAI-compatible `/v1/chat/completions` with an `input_audio` part
  (`gemma4:e4b`: warm ~0.3 s, better accuracy than whisper-base in the A/B
  test). Because the transcriber is an LLM, `stt.ollama.hints` is applied to
  bias it toward the configured proper nouns (hostnames, projects, names)
  that generic ASR mangles.
  - The model is kept in VRAM between turns by `keep_alive`.
  - A background ping that refreshes `keep_alive` is run by
    `stt.ollama.keep_alive_interval` (default `600` s, `0` disables). The
    ping is a bare native `/api/generate` with only `model` + `keep_alive`
    (`done_reason: "load"`). The cold-load cost is paid in the background,
    not on a voice turn.
  - `stt.ollama.timeout` (default `180` s) is the read timeout for STT and
    compression calls. The default is sized to cover a cold model load while
    the GPU box is busy (measured over 60 s on 2026-11-27).
  - Historical: this warm model was also used as the **reply compressor**
    before 2026-12-23. Compression now uses `stt.whisper.compress` (Strata
    engine). The native `/api/chat` path with `think: false` remains available
    for Ollama-style compressors.
- `"whisper"` (**current** since 2026-12-22) — Parakeet TDT 0.6B v3
  (onnx-asr, CPU) on smallthink, OpenAI-compatible `/v1/audio/transcriptions`
  (`stt.whisper.base_url`, host port 8070). Zero VRAM.
  - Measured 2026-12-22 on the corpus: 7-8/8 correct transcripts, mean 0.40 s.
    Results: `stt-corpus/results-parakeet-ab-20261222.md`.
    Deploy: `docs/smallthink-parakeet/`.
  - `stt.whisper.hints` are sent as `prompt` and `hotwords` fields. The
    Parakeet server accepts but ignores them.
  - Reply compression is configured under `stt.whisper.compress`. It uses the
    Strata engine on gpu-machine (OpenAI-compatible `/v1/chat/completions`).
- `"openwebui"` — server-side Whisper (fallback — ~1.9 s with `base`).

## LLM (OpenWebUI server-side chat)

Replies are produced by an OpenWebUI **workspace model** (e.g. `jarvis`). The
personality and the Knowledge-collection RAG are owned by the model.
Personality and RAG are edited in the OpenWebUI UI. No redeploy is needed.
The documented "server-side tool calling" path is used (`chat_id` + message
`id` + `stream: true` + `session_id`). **Without these, no tools are run
server-side by OpenWebUI, and knowledge is silently never triggered.**

Every voice turn is appended to one persistent sidebar chat (id kept in
`.speaker-chat.json`, gitignored). The chat is a readable log of what jarvis
heard and answered.

If the chat record holds no text but a pending `ask_user` call, that question
is spoken aloud by the daemon. The call is left pending over the API by tool
approval mode "full". Plain completion is used as a fallback for any other
empty record.

OpenTerminal is supported but **opt-in** (`openwebui.terminal_id` in
config.yaml). `terminal_id` must be sent explicitly by API callers. The
setting is left unset unless voice-triggered shell execution is accepted.

Workspace tools / MCP servers attached to the model are **not** applied to
API requests automatically. The model's attached tool ids are sent in the
request by the browser UI. `tool_ids` must be included in raw API calls. The
client default is `openwebui.tool_ids: auto`.

This mirrors the UI. The model's `meta.toolIds` is read for this
(`GET /api/v1/models/model?id=...`). An explicit list can be set to override
(ids from `GET /api/v1/tools/`, MCP servers as `server:mcp:<id>`). None are
sent with `[]`.

## TTS

Selected by `tts.engine` in config.yaml:

- `"chotu"` (**current** since 2026-12-22) — Chotu-TTS v0.3 in-process ONNX
  on the Pi. First chunk 0.19 s, zero network dependency. Deploy notes:
  `docs/chotu-tts-deploy.md`. A remote instance on smallthink:8881 is a
  manual override.
- `"openai"` (dormant) — any OpenAI-compatible `/v1/audio/speech`
  endpoint. It was Kokoro-FastAPI on the GPU box until 2026-12-22 (retired:
  no VRAM left beside the Strata engine). Deploy notes:
  `docs/kokoro-tts-deploy.md` (historical).
  - A whole request is synthesized by the endpoint before streaming. It is
    therefore pipelined **sentence by sentence** on a feeder thread.
  - Playback is started on the first sentence while the rest is still
    generated. Network chunks are split at arbitrary byte boundaries. Odd
    bytes are carried so playback always gets whole int16 samples.
- `"piper"` — local on the Pi. The maintained `piper-tts` (OHF piper1-gpl)
  wheel is used. One chunk per sentence is streamed. The voice is installed
  by `./scripts/setup-pi-tts.sh`.
- `"openwebui"` — server-side via OpenWebUI. A working TTS engine is required
  there. Why the built-in one is broken is documented in `docs/tts-notes.md`.

If the primary engine fails, `tts.fallback` is used (default: `piper`).
Speech from the speaker continues when the primary engine is down.

## Health endpoint (uptime-kuma)

`GET http://<pi>:8310/health` is served when `health.enabled` is true.
**200** while both the mic capture stream and the playback stream are active,
**503** otherwise. Example response:

```json
{
  "status": "ok",
  "uptime_s": 3600,
  "capture_mic": "ready",
  "output_speaker": "ready",
  "trigger": {"wake_word": true, "button": true},
  "tts_engine": "chotu",
  "stt_engine": "whisper",
  "turns": 12
}
```

In uptime-kuma, an **HTTP(s)** monitor is added for
`http://pi-speaker.local:8310/health`.
Note: the playback stream state on the HAT's jack is reflected by
"output_speaker". Physical plug detection is not exposed by the WM8960. A
disconnected cable downstream of the jack cannot be detected.

## Bring-up phases (fresh hardware)

The full runbook is `docs/pi-setup-from-scratch.md`. The short version:

1. **Audio loopback** — `arecord`/`aplay` is run through the HAT (after the
   overlay + mixer gates, per the runbook). The input boost switches are set
   to OFF by default. Silence is recorded by the mics without them.
2. **API smoke test** — `curl -H "Authorization: Bearer $KEY" .../api/models`.
3. **Capture + VAD** — `uv run voice-assistant --phase 3` is run. The HAT
   button is pressed. Speech is captured. `/tmp/utterance.wav` playback is
   verified.
4. **Full pipeline** — `uv run voice-assistant` is run. The button trigger is
   used first (`wake_word.enabled: false` is set).
5. **Wake word** — `wake_word.enabled: true` is set. The model `hey_jarvis`
   (bundled) is used. `threshold` is raised if false triggers occur.
6. **systemd** — `sudo cp voice-assistant.service /etc/systemd/system/ && sudo
   systemctl enable --now voice-assistant`.

## Gotchas

- **PortAudio device names** (`hw:N,0`) are matched by sounddevice, not ALSA
  strings (`plughw:N,0`). `audio.card` is set to the HAT's card number.
- The device list is cached by PortAudio at import time, and busy devices are
  **dropped entirely**. `arecord`/`aplay` is stopped before the daemon starts.
- RPi.GPIO edge detection is broken on 64-bit kernels. `lgpio` is used via
  gpiozero.
- If OpenWebUI knowledge/tools seem dead from the API, the server-side chat
  path is not in use ("LLM" above — `session_id` is the switch).
- Process management over SSH: the SSH session's own command line is matched
  by `pkill -f` patterns. `systemctl` is used instead (details in AGENTS.md).

## Docs

- `docs/pi-setup-from-scratch.md` — full fresh-Pi runbook (overlay, mixer, deploy)
- `docs/migration-64bit-checklist.md` — the 32→64-bit migration, as executed
- `docs/smallthink-parakeet/` — Parakeet STT deployment on smallthink (production)
- `docs/chotu-tts-deploy.md` — Chotu-TTS deployment (production TTS)
- `docs/kokoro-tts-deploy.md` — Kokoro-FastAPI GPU deployment (retired engine, historical)
- `docs/openwebui-api-notes.md` — OpenWebUI API findings + parked options
- `docs/tts-notes.md` — why OpenWebUI/Mistral TTS didn't work. Engine survey
- `compress-corpus/` — compression-path latency results
- `KNOWLEDGE.md` — append-only engineering log: measurements, A/B results, root causes
