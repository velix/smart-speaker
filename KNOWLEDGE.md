---
name: smart-speaker
description: Smart speaker project — ReSpeaker 2-Mic HAT (KS0314, WM8960) on Raspberry Pi 3 Model B; actual build status, power findings, project library contents, and next steps.
---

# Smart Speaker project

## Compression-path latency test (2026-12-27 — STRATA MODEL SWITCHED TO QWEN4-35B-A3B)
- **The Strata backend model was switched to `qwen4-35b-a3b-ud-q4_k_xl`.** The Pi config still pinned `inkling-2-mini-sq-10`, so every over-budget turn failed compression with 404 `model_not_found` and spoke the full reply. The config was fixed and the service was restarted.
- **Measured compression latency (harness: `scripts/compress-latency-test.py`)**: 1.833s mean for a 114-word reply. 3.005s mean for a 208-word reply. 3.8-7.8s on 552-863-word replies. A live turn on 2026-12-27 measured 3.58s for a 236-word reply (236 to 138 words). A previous real turn on the Inkling model was reported at ~8s compression for the same question (input size not recorded). A speedup is suggested but not proven. Results: `compress-corpus/results-qwen4-35b-a3b-20261227.md`.
- **A true old-vs-new A/B is impossible**: the Inkling weights were deleted from gpu-machine.

## Open issues (as of 2026-12-27)

### 1. Compression does not enforce the reply word budget
- **Symptom**: compressed replies stay far over `server.max_reply_words: 60`. Measured outputs were 138-285 words from 236-863-word inputs.
- **Cause**: the compression prompt asks for "roughly half the original length". It never mentions the budget. The prompt was loosened in commit 1769e39 because a strict prompt lost half the content (117 to 58 words).
- **Impact**: long playback. The live turn played 66.3 s of audio for a 138-word reply.
- **Candidate fixes**: pass the budget into the prompt. Compress iteratively until under budget. Raise the budget to match reality. Truncate at a sentence boundary. Tighten the jarvis system prompt for shorter replies. Each fix trades content against latency. See also the parked sentinel-compression option in `docs/openwebui-api-notes.md`.
- **Evidence**: `compress-corpus/results-qwen4-35b-a3b-20261227.md` (Findings and live turn).

### 2. Intermittent LLM provider streaming error breaks server_chat turns
- **Symptom**: on 2026-12-27 03:18 CET the provider returned a streaming error after tool calls. The chat record got an empty done message. The daemon polled 16.3 s, then fell back to plain completion. A retry at 03:23 succeeded.
- **Cause**: unknown. The upstream provider for `ministral-8b-2512` was not identified. OpenWebUI logged only "Provider returned an error".
- **Impact**: 16.6 s of dead time plus loss of the tool path. The fallback reply stayed under the word budget, so compression was skipped.
- **Candidate fixes**: identify the upstream provider and check its logs. Fail fast on an error status in the chat record. Retry server_chat once before falling back.
- **Evidence**: `compress-corpus/results-qwen4-35b-a3b-20261227.md` (live turn). OpenWebUI log on smallthink, 2026-12-27 02:18:52 UTC.

### 3. Web-search backend returns errors
- **Symptom**: OpenWebUI logged "Error in External search: 400 Bad Request" for the search backend on 2026-12-27 03:11 CET.
- **Cause**: unknown. The search backend configuration was not checked.
- **Impact**: the `web_search` feature on voice turns may return no results. It is enabled in `config.yaml`. The error occurred during the Part B latency test and may have added a round trip to one LLM call.
- **Candidate fixes**: check the search backend configuration in the OpenWebUI admin panel. Run a web-search turn to verify.
- **Evidence**: OpenWebUI log on smallthink, 2026-12-27 02:11:19 UTC.

### 4. Terminal machine unreachable from OpenWebUI
- **Symptom**: OpenWebUI logged repeated "Terminal proxy error: Connection timeout" on 2026-12-27 03:12 CET.
- **Cause**: unknown. The terminal machine did not answer. The jarvis model has a `machineId` set. The source session of the attempts is unknown.
- **Impact**: tool turns can wait on terminal proxy timeouts when a machine is configured.
- **Candidate fixes**: check whether the terminal machine is online. Clear the `machineId` on jarvis if the terminal is not used. The daemon-side `terminal_id` opt-in is unset in `config.yaml`.
- **Evidence**: OpenWebUI log on smallthink, 2026-12-27 02:12:39-02:12:51 UTC.

### 5. LED colors unverified on the 64-bit system
- **Symptom**: LED colors were listed for verification after the 64-bit migration. Wake word and button were verified since. The LEDs were not.
- **Impact**: unknown. The LEDs are optional (the daemon runs without them).
- **Candidate fixes**: trigger each LED state (wakeup, think, speak, off) and check the colors on the HAT.
- **Evidence**: KNOWLEDGE.md 2026-10-26 section (removed during cleanup on 2026-12-27).

### 6. Chotu voice quality listening test pending
- **Symptom**: the 2026-12-22 A/B results file marks the listening test as PENDING. Chotu-TTS was promoted to production the same day.
- **Cause**: a verification gap, not a defect.
- **Impact**: voice quality vs the retired Kokoro engine is unjudged in the repo record.
- **Candidate fixes**: run the listening test on the Pi (WAVs in `tts-corpus/`). Record the judgment in the results file.
- **Evidence**: `tts-corpus/results-chotu-ab-20261222.md` (Listening test section).

## Actual build status (as of 2026-12-22 — CHOTU-TTS + PARAKEET STT IN PRODUCTION)
- **Chotu-TTS v0.3 is the production TTS engine (2026-12-22).** `tts.engine: "chotu"` is live on the Pi.
  - **A/B latency**: the first-chunk latency is 0.19s (5x faster than Kokoro's 0.95s). The total is 0.90s. Piper was 2.75s/3.15s.
  - **CPU contention**: the latency is 0.078s idle → 0.150s with 3/4 cores busy (<2x degradation).
  - **Zero network dependency**: in-process ONNX inference. The model is cached on the Pi. `HF_HUB_OFFLINE=1` is set.
  - **Fallback chain**: chotu (Pi) → piper (Pi). smallthink:8881 is available as a manual override.
- **Parakeet TDT 0.6B v3 is the production STT engine (2026-12-22).** `stt.engine: "whisper"` → smallthink:8070.
  - **A/B latency**: the mean is 0.40s (vs 0.49s speakes GPU baseline). 7-8/8 were correct on the 8-utterance corpus.
  - **Zero VRAM**: CPU-only on smallthink (Ryzen 3 PRO 2200GE). The gpu-machine STT dependency is eliminated entirely.
  - **Runtime**: onnx-asr 0.13.0. The model is baked into the Docker image. `HF_HUB_OFFLINE=1` is set.
  - **Deploy**: the deploy docs are `docs/smallthink-parakeet/` (same pattern as smallthink-chotu).
  - **Results**: the results are in `stt-corpus/results-parakeet-ab-20261222.md`.
  - **gpu-machine fully released**: the Strata engine now has all 12GB VRAM. No STT/TTS containers are needed there.
- **Kokoro retired**: the GPU box VRAM is filled by Strata (~9.3GB). Kokoro needed 1-2GB.
- **gemma4:e4b retired**: it needed 9.6GB VRAM and never fit alongside Strata.

## Actual build status (as of 2026-10-26 — POST 64-BIT MIGRATION)
- **rpi-mic is now Raspberry Pi OS trixie (Debian 13), 64-bit aarch64, kernel 6.18.50+rpt-rpi-v8.** The IP is the same: pi-speaker.local. The SSH alias pi-speaker works. The host key changed after the reimage. Passwordless sudo is enabled for <user>. Power is clean on fresh boot (get_throttled=0x0).
- **Audio driver solution (the hard-won part):**
  - The Keyestudio wiki's seeed-voicecard-6.1 zip is dead on modern Pi OS.
  - The upstream respeaker/seeed-voicecard `install_arm64.sh` needed 3 patches on trixie:
    - The symlink /boot/kernel8.img→/boot/firmware/kernel8.img is added.
    - A usr-merge fix is applied to its `awk` header-version parsing: `print $(NF-1)`.
    - The function `get_kernel_version` is stubbed to `uname -r`.
  - Even then, seeed's overlay uses old-style literal phandles that the 2026 firmware drops. The wm8960 node loses `clocks` → "No MCLK configured" → capture EINVAL.
  - The installer's seeed-voicecard.service re-applies the overlay at runtime. This makes it worse.
  - **WORKING: `dtoverlay=wm8960-soundcard` (kernel-bundled generic WM8960 overlay) in config.txt.** seeed-voicecard.service is disabled. SPI is re-enabled (`dtparam=spi=on` — it was commented out).
  - The card enumerates as `wm8960soundcard` at **card 1**. config.yaml is updated to match.
  - The mixer must be set manually. The old seeed asound.state does not match. The settings are: Capture Switch on, Capture Volume 39, ADC PCM 195, Headphone 127.
  - All details are in docs/migration-64bit-checklist.md.
- **64-bit payoffs realized:**
  - openwakeword + onnxruntime 1.31 install and WORK. Predict latency was 36.9 ms per 80 ms frame (RTF 0.46). Real-time wake word is viable on the Pi 3B.
  - inference_framework="onnx" is used. tflite_runtime is broken on aarch64.
  - The piper aarch64 binary runs at RTF 0.68 (vs ~1.0-1.3 on armv7).
  - lgpio was added. RPi.GPIO edge detection is broken on 64-bit (gpiozero "Failed to add edge detection"). lgpio>=0.2.2 is required (PyPI is 0.2.x!).
  - openwakeword is now a default dependency via the marker (linux + aarch64). Plain `uv sync` keeps it.
- **Systemd is LIVE (phase 6 done during migration):** voice-assistant.service is enabled and running. Wake word + button + health endpoint are all green. The uptime-kuma monitor is at http://pi-speaker.local:8310/health. `journalctl -u voice-assistant -f` gives live logs. `scripts/pi-update.sh` auto-restarts the service on deploy.
- **Knowledge-miss via speaker FIXED (2026-11-01):**
  - Symptom: the jarvis workspace model used its attached Knowledge in the OpenWebUI chat UI but never through the speaker.
  - Root cause (per OpenWebUI docs "Server-Side Tool Calling (API)"): `/api/chat/completions` has three modes. A plain `{model, messages, stream:false}` request runs NO tools server-side. Workspace-model knowledge silently never triggers.
  - The fix is Path A: `chat_id` + `id` + `stream:true` + **`session_id` (the built-in-tools switch — without it built-in tools are not offered)**.
  - This was implemented in openwebui_client (`server_chat: true`). A throwaway chat is created per turn. The async completion is fired and `/api/tasks/chat/{id}` is polled. The answer is read from the chat record, and the chat is deleted. It reverts to plain completion on any failure.
  - Latency: the LLM step increased from 0.52s to 1.03s (round trips through the task API). Knowledge retrieval turns will take longer by design.
- **Personality/memory via OpenWebUI workspace model (2026-11-01):**
  - The speaker's LLM is now the workspace model **"jarvis"** (base ministral-8b-2512, created in OpenWebUI).
  - It owns the system prompt (personality + facts + the voice-format rules). It optionally owns attached Knowledge collections (RAG) for durable facts.
  - Daemon changes: `openwebui.model: "jarvis"` + `server.send_system_prompt: false`. Only conversation turns are sent. History trimming handles the system-less message list.
  - Verified: the workspace prompt applies to API calls. The model replied "Greetings, the user..." unprompted. The chat returned 200 in 0.52s.
  - Personality and memory are now edited in the OpenWebUI UI. The change takes effect on the next voice turn. No redeploy is needed.
- **TTS A/B RESULT (2026-11-01): B WON, production flipped.**
  - Kokoro-FastAPI was deployed on gpu-machine (port 8880, GPU).
  - Verified first: Ollama Phonon TTS is macOS/MLX-only (API-level check: "requires MLX support"). Kokoro-FastAPI (remsky) is the Linux GPU choice (deploy doc: docs/kokoro-tts-deploy.md).
  - Harness (scripts/tts-ab-test.py synth/play): Kokoro first-chunk mean was **0.95 s** (total 0.99 s, streaming, voice af_heart). Piper measured ~1.7 s in production (~3 s in-harness under contention). Voice B was judged clearly better.
  - Production: `tts.engine: "openai"` (generic OpenAI-compatible streaming engine in openai_tts.py, also suitable for Phonon-on-Linux later). `tts.fallback: "piper"` (the local engine is used if the GPU server is down).
  - Engineering note: streamed TTS chunks split at arbitrary byte boundaries. The engine carries the odd byte so that int16 samples never split. This was a real bug: "buffer size must be a multiple of element size".
  - Expected end-of-speech → first audio is now ~1.6 s (STT 0.35 + LLM 0.3 + TTS ~1.0). The voice catalog at /v1/audio/voices (~20 voices) can be used if af_heart should be swapped.
- **STT A/B RESULT (2026-11-01): B WON, production flipped.**
  - Real-voice corpus (8 natural commands at the HAT): gemma4:e4b via Ollama, mean **0.32 s** (0.29–0.38, steady warm). Quality was 6/8 usable.
  - 2 transcripts were outright better than whisper: "how many lights are on", "plants" vs "blanths". 1 miss: "what's the time"→"what's the divine".
  - whisper-base on app_server: mean 1.91 s, 5/8 usable.
  - No language hallucination occurred on clear real speech (earlier Hindi drift only on mumbled placeholder audio).
  - Production: `stt.engine: "ollama"` (gemma4:e4b, keep_alive 30m). The health endpoint reports stt_engine.
  - Expected end-of-speech → first audio: ~2.4 s (was 3.7 s). A revert is one config line.
- **STT A/B harness + landscape correction (2026-11-01):**
  - `scripts/stt-ab-test.py` records a real-mic corpus. It runs both engines over identical audio. It produces a transcript+latency report.
  - Config switch: `stt.engine` openwebui|ollama. The daemon dispatch and the health endpoint expose it.
  - **Landscape correction: voxtral is NOT distributed on Ollama**. The registry returns 404. An earlier `ollama pull voxtral-mini` was wrong.
  - Ollama 0.40.x "speech models" = Phonon (Gradium TTS), **macOS-only as of 0.40.12, Linux "coming soon"**. Phonon is not usable on gpu-machine. GPU TTS stays piper-on-Pi until Phonon is available on Linux (or Kokoro-FastAPI if wanted sooner).
  - Ollama's `input_audio` chat path works with audio-capable chat models. **gemma4:e4b (already on gpu-machine) transcribed a synthetic piper sentence PERFECTLY at 0.31 s warm** (vs 1.78–1.81 s whisper-base on app_server, 5.8×). Cold load was 43 s (9.6 GB model from NAS CIFS). This was mitigated with `keep_alive: 30m` in the STT payload.
  - Caveats: gemma4 is a chat model doing transcription as a party trick. Quality on real mic + fan audio was unverified. VRAM residency contends with other models on the 12 GB card.
- **Latency — final measured state (2026-10-26, accepted as good enough):**
  - 6 real-world wake-word turns were measured after the streaming rework + tightened prompt.
  - End-of-speech → first audio: **3.2–4.1 s, avg ~3.7 s** (was ~6.4 s pre-streaming, ~9 s before any streaming).
  - Component split: STT ~1.65 s (45%, server-side whisper-base — now the floor). TTS first sentence ~1.75 s (47%, tracks first-sentence length). LLM ~0.3 s (8%).
  - One outlier turn: STT 3.9 s with a garbled transcript (server-side hiccup or muddy utterance).
  - Known benign behavior: openWakeWord's rolling buffer scores the utterance tail right after capture resumes (0.96–1.00). The playback-start `wake.reset()` wipes it before it can trigger anything.
- **Piper now runs the MAINTAINED wheel (2026-10-26):**
  - piper-tts 1.8.0 (OHF piper1-gpl) was installed on aarch64 (default dependency via marker, like openwakeword).
  - piper_engine.py was rewritten on its Python API. PiperVoice.synthesize() natively yields one AudioChunk per sentence. The subprocess + select + idle-gap detection is GONE. Feeder-thread + queue pipelining was kept.
  - Measured: first audio 2.5 s (same as the rhasspy-binary streaming version). The wall time was 9.9 s for 5.5 s speech.
  - Trade-off: model load is 22 s at boot prewarm (vs 4 s with the old binary). It is off the critical path. The first turn after a service restart within the load window bears that cost.
  - The archived rhasspy binary is no longer used by the daemon (setup-pi-tts.sh still downloads it as a standalone test tool). Voice models still originate from rhasspy/piper-voices HF.
- **TTS latency analysis + streaming fix (2026-10-26):**
  - Measured turn breakdown: LLM 332 ms, piper 8.9 s (6.5 s audio, RTF ~1.38 in-daemon: subprocess model reload per turn + wake-loop CPU contention). Playback was exactly audio length.
  - Resident piper + streaming playback was implemented (piper_engine.py). Piper only streams at SENTENCE granularity. Replies are split into sentences. Sentences are fed line-by-line through a queue-pipelined feeder thread. Sentence N plays while N+1 synthesizes.
  - The model prewarms at daemon boot (4.1 s, off critical path). Barge-in kills the resident process (lazy respawn).
  - Measured: first audio 2.2 s (was 8.9 s, ~4×). The turn wall time was 10.6 s for 6 s speech (was 15.4 s).
- **Reproducibility (2026-10-26): the complete fresh-install runbook is `docs/pi-setup-from-scratch.md`.**
  - The minimal validated path needs NO seeed-voicecard repo at all (the kernel ships the wm8960 driver + `wm8960-soundcard` overlay).
  - The migration checklist (`docs/migration-64bit-checklist.md`) documents why the migration was needed.
  - AGENTS.md now documents the SSH pkill/pgrep self-match hazard (the session was repeatedly killed by its own command). The rule is: systemctl for services. Exact-name matches are used. The kill runs in its own ssh invocation.
- **Mic-silence issue RESOLVED (2026-10-26):**
  - Root cause: `Left/Right Input Mixer Boost Switch`. This is the final boost→ADC gate on the wm8960. It defaults to OFF on a fresh card (the seeed state always had them ON).
  - With them enabled, speech records at rms ~2800 / peak ~full-scale, both channels.
  - The mixer was persisted via a fresh `alsactl store`. This replaced the stale seeed asound.state symlink.
  - The full mixer recipe is in docs/pi-setup-from-scratch.md §4. This is the step most likely to be missed on a fresh install.

## Actual build status (2026-10-25, pre-migration — superseded above)
- SSH access was established from the Mac: host alias `pi-speaker` (<user>@pi-speaker.local, ed25519 key auth).
- The Pi hostname is `rpi-mic`. The system is Raspbian 11 bullseye, 32-bit armv7, kernel 6.1.21-v7+, Python 3.9.2.
- The Pi had 921 MB RAM and 26 GB free disk. `/opt` was empty. `uv` and `ffmpeg` were not yet installed. git was present.
- ALSA on rpi-mic: card 0 = bcm2835 Headphones, card 1 = vc4-hdmi, **card 2 = seeed-2mic-voicecard (WM8960)**. config.yaml `audio.card` was set to 2 accordingly.
- Secrets policy (2026-10-25, standing rule): the repo is PUBLIC. Secrets (OpenWebUI URL, API keys, anything credential-like) are never committed. config.yaml has empty `openwebui.base_url`/`api_key`.
- Secrets reach the daemon via the layered config in `load_config` (assistant.py). A gitignored `config.local.yaml` next to the config overlays it. OPENWEBUI_BASE_URL / OPENWEBUI_API_KEY env vars override both (the systemd unit loads optional /etc/voice-assistant.env). On the Pi, the real values are stored in /opt/voice-assistant/config.local.yaml (untracked) or /etc/voice-assistant.env.
- Deployment strategy (2026-10-25, changed): developed locally → pushed to GitHub (public repo **https://github.com/velix/smart-speaker**) → pulled from GitHub by the Pi. Manual tar/scp copies are retired. The dev machine pushes via a dedicated SSH key (ssh config: Host github.com). The push was verified as user <user>. The Pi-side update is `scripts/pi-update.sh` (git pull --ff-only + uv sync + service restart). The Pi deploy target is the `/opt/voice-assistant` git checkout.
- Observability (2026-10-26): every pipeline step logs a clean INFO line:
  - `turn N started: trigger=button|wake_word|manual`
  - `capture:` (listening, utterance duration/bytes, no-speech)
  - `network:` warm-up
  - `stt: transcript=`
  - `llm: reply=` (full model response)
  - `tts:` (engine, fallbacks, byte count)
  - `playback:` (start/barge-in/done)
  - The trigger is attributed in wake_word.py (`_fire(source)`, `last_trigger()`).
  - The health endpoint is GET /health on port 8310 (config `health:`). It returns 200 while capture+playback streams are active. It returns 503 otherwise.
  - The JSON fields are uptime, capture_mic, output_speaker, trigger availability, tts_engine, and turn count. output_speaker is a playback-stream proxy. There is no physical jack detection on WM8960. uptime-kuma is an HTTP(s) monitor against it.
- Pi deploy feasibility (2026-10-25, probed via SSH): uv was installed on rpi-mic (0.13.5, armv7 build). It can manage Python 3.11.17 (linux-armv7) despite system Python 3.9. All default daemon dependencies resolve on armv7 (numpy, sounddevice, webrtcvad-wheels, gpiozero, RPi.GPIO, spidev).
- BLOCKER: openwakeword requires onnxruntime. onnxruntime has no 32-bit armv7 wheels. openwakeword was moved to an optional `wakeword` extra (dev/Mac only). wake_word.py runs button-only with a clear error if the engine is missing. The Pi wake-word engine (Porcupine or tflite-based) is a follow-up decision.
- Power finding update (2026-10-25, SSH survey): `vcgencmd get_throttled` = 0xd0008 at idle. Bit 3 (currently undervolted) is set NOW, not only at boot. Undervoltage is active during normal operation. The power fix is a blocker for stable daemon operation.
- Pi provisioning result (2026-10-25): uv sync on rpi-mic COMPLETED. The venv is ready at /opt/voice-assistant with Python 3.11.17, and cffi/RPi.GPIO/spidev were built from source. The needed apt packages are: gcc, python3-dev, libffi-dev, pkg-config, libportaudio2, ffmpeg. During the compile, the Pi undervolted and frequency-capped, and throttled reached 0xf0008 with bit 3 still set at idle after. The session was stopped over throttling. Heavy jobs must NOT be run on the Pi until the power fix is in place. The acceptance is: get_throttled = 0x0 after reboot.
- Power finding correction (2026-10-25): bit 3 (0x8) in `get_throttled` is the **soft temperature limit** (60 °C on Pi 3B), NOT undervoltage. Undervoltage bits are 0 (current) and 16 (occurred). The earlier 0xd0008/0xf0008 readings indicated real undervoltage history + thermal soft-limit active.
- POWER FIX VERIFIED (2026-10-25): after the power work and reboot, `get_throttled` = 0x80008 at idle and under a 30 s 4-core load. Only the thermal soft-limit bit was set. There were ZERO undervoltage/throttle/freq-cap bits. dmesg was clean. ARM held 1.2 GHz under load. The acceptance criterion was met for power.
- Thermal recheck (2026-10-25, sustained 4-core 60 s): idle 54.8 °C, peaks at 60.1 °C. The 60 °C soft limit trips briefly. ARM never drops clocks (boosted to 1.4 GHz). The temperature recovers to 59.1 °C by the end of load and to 49.4 °C after 30 s cooldown. Zero undervoltage bits throughout. A small heatsink would remove the soft-limit flicker, and this is not a blocker for the daemon workload.
- Pi deploy state (2026-10-25): `/opt/voice-assistant` is now a proper git checkout of https://github.com/velix/smart-speaker (branch main, tracking origin, clean status, `git pull --ff-only` verified). The venv is intact and complete (Python 3.11.17 + all dependencies). The pull-based deploy workflow is live. A dev push is followed by `scripts/pi-update.sh` on the Pi.
- Board: **Raspberry Pi 3 Model B** (NOT the Pi Zero WH from the design docs).
- HAT: **Keyestudio/Seeed ReSpeaker 2-Mic HAT (KS0314)** is mounted on the 40-pin header. Hardware details, ALSA setup, and a walkthrough of every example script are in [respeaker-hat-reference.md](respeaker-hat-reference.md).
- Drivers: `seeed-voicecard` is installed and validated. The mic, codec, and LEDs all work.
- Power: Pi is fed via **micro-USB from a dedicated 65 W PD brick**.
- Power finding (2026-10-25): `vcgencmd get_throttled` = 0xd0000. dmesg shows "Undervoltage detected!" ~22 s after boot, then "Voltage normalised". Undervoltage + throttle events occur at boot inrush (CPU + WiFi + HAT enumeration). The suspects are: legacy 5 V path from PD brick, cable drop, Pi 3B polyfuse (F1).
- Agreed next steps: 5 V is measured at header pin 2 vs GND during reboot. A thicker/shorter micro-USB cable is tried. 5 V injection via GPIO is considered (it bypasses the polyfuse). A dedicated 5.1 V/2.5 A supply is considered. The acceptance criterion is: get_throttled returns 0x0 after reboot.
- Audio-out: HAT 3.5 mm jack → **powered standalone speaker** (connected 2026-10-25). No amp HAT/MT3608 is needed for this path.
- Outstanding: the boot-time undervoltage is fixed. The daemon is started on the Pi. The software is written and dev-tested. Phases 1–6 are not yet run on the Pi.
- Software build (2026-10-25): the Phase-1 daemon was drafted and scaffolded as a uv-managed project at `~/projects/smart-speaker` (git repo, commit `b3d597b`).
  - The layout is: `pyproject.toml` + `uv.lock` + `tests/` + `config.yaml` + `voice-assistant.service`.
  - `src/voice_assistant/` contents:
    - assistant.py implements the state machine with barge-in.
    - audio_io.py converts stereo→mono via sounddevice.
    - vad.py uses webrtcvad.
    - wake_word.py uses openWakeWord + the GPIO17 button.
    - openwebui_client.py handles STT/chat/TTS.
    - leds.py implements the APA102 UX.
    - The vendored `interfaces/` are seeed mic_hat apa102.py + pixels.py.
  - The daemon is run via the `voice-assistant` console script (`uv run voice-assistant`). `--phase 3` means record-only. The default is 4, the full pipeline. `--config` defaults to `./config.yaml`.
  - Pi-only dependencies (`spidev`, `RPi-GPIO`) carry linux platform markers. The project syncs and tests on macOS. LEDs degrade gracefully there.
  - Verified on Mac: `uv sync` runs, 5 smoke tests pass, `--help` works, and the LED module degrades. It is NOT yet run or tested on the Pi.
  - Deploy path: the repo is copied to `/opt/voice-assistant` and `uv sync` is run. The README phases are then followed: audio loopback → API smoke → VAD capture → full pipeline → wake word → systemd.
  - The original build plan is kept as `smart-speaker-daemon-pi-3b-+-respeaker-2-mic-hat(1).md`.

## Project library (primary reference material)
All 17 project files are stored in the read-only project library **"Smart speaker Library"** (`doclib://01a02656-9f60-776c-86b8-11b98ec1884e`). They are the base for the build. Contents: seeed-voicecard README, mic_hat README, keyestudio KS0314 wiki page, requirements.txt. Also included are the Cursor conversation on the smart-speaker architecture (Aug 2026) and one build photo (20260821_235701.jpg). Example Python scripts: record/play, one-channel extraction, device-index lookup, APA102 LED driver, Google-Home-style pixels UX, GPIO17 button, Google Assistant, Alexa+Snowboy, mic coherence, GCC-PHAT phase/TDOA.
- What each file does and how the HAT works is described in [respeaker-hat-reference.md](respeaker-hat-reference.md).

## How the HAT works (short version — details in reference file)
- **WM8960 codec** over I2S (driver: seeed-voicecard) → one ALSA card for both stereo mic capture and playback via 3.5 mm jack or XH2.54-2P speaker header. The capture standard for all examples is 16 kHz / 2 ch / 16-bit. Mono extraction is via channel slicing.
- **3 × APA102 LEDs** on SPI (spidev, bus 0 CS1): start frame → per-LED 32-bit frames → end frame. `pixels.py` provides wakeup/think/speak/off UX states on a background thread.
- The **User button** is on GPIO17 (active-low).
- Speaker out is headphone-class only. For a real speaker, the HAT needs either the powered-speaker/line-in approach or an amp stage. These are described in the design plans below.

## Software plan (agreed direction)
- Edge (Pi 3B) stays thin. Local components are the wake word (openWakeWord or Porcupine — Snowboy in the examples is deprecated), VAD end-of-utterance, 16 kHz mono capture, and playback. The remote server runs STT (faster-whisper) → LLM (Ollama) → TTS (Piper/Kokoro), ideally behind OpenWebUI as the single API gateway. Turn-based HTTPS comes first. A streaming WebSocket orchestrator comes later. Full architecture, daemon layout, latency budget, and startup order are in the reference file (mirrored from the Cursor conversation in the library).
- Useful building blocks are already in the library. They are `record_one_channel.py` (mono capture pattern), `pixels.py` (assistant UX states), `button.py` (push-to-talk fallback), and `phase_test.py`/`coherence.py` (2-mic verification / DOA groundwork).
- Modernization notes: `np.fromstring` is replaced with `np.frombuffer`. sounddevice/ALSA is preferred over ffplay subprocess for low-latency playback. The Phase-1 daemon already follows both. `np.frombuffer` is in audio_io.py. Playback is sounddevice. ffplay is only the MP3 fallback path.

## Earlier design plans (reference only — not the current build)
From earlier project chats and design docs: Pi Zero WH, 5 V/4 A wall adapter, MT3608 boost to 6 V for the speaker. The speaker was connected via 3.5 mm from the HAT. The Cursor architecture doc additionally assumed a Pi Zero 2 W and an old RCA powered (active) speaker needing only line-level input. That doc hence said "no amp HAT needed". That speaker/amp reasoning does NOT apply to the current build until the speaker in use is confirmed. The MT3608 or external speaker stage must NOT be assumed to exist until that confirmation.

## Differences to remember
- Design said Pi Zero WH. The build is Pi 3B (higher idle current, ~1.2–1.5 A peaks). It also has far more headroom, so local wake word + VAD run comfortably.
- Design included MT3608 + powered speaker. The build currently has neither.
- When the MT3608 stage is added later, its input must be wired directly to the adapter. The wiring must not use the Pi's 5 V rail. Amp spikes then do not lower the Pi supply voltage.

## Next steps (agreed)
1. ~~Fix boot-time undervoltage~~ DONE (verified 2026-10-25: no undervoltage bits at idle or under load).
2. The speaker + audio-out path is decided/confirmed (HAT 3.5 mm to powered speaker, or an amp stage is added).
3. The daemon is started on the Pi per the phased plan. The deploy is DONE — /opt/voice-assistant is a git checkout. Updates are applied via `scripts/pi-update.sh`. The phases are: audio path → API smoke test → VAD loop → full STT/LLM/TTS pipeline → wake word → systemd.
   - Phase 1 (audio loopback) PASSED (2026-10-25). A 6 s record was made from the HAT mic (plughw:2,0) with playback through the HAT jack to the powered speaker. The recorded voice was audible. Notes: the capture level ran hot (peak 32758/32767, near digital clipping — mixer Capture Volume 39/39, ADC PCM 195/195). The level is lowered if STT quality suffers. A fan is pointed straight at the Pi for thermals, and the mic captures its noise. The fan noise is recorded as not a blocker, but it is considered for VAD sensitivity and wake-word tuning.
   - Phase 2 (API smoke test) PASSED (2026-10-25). On the Pi, the layered config in load_config loaded config.local.yaml (secrets outside repo). GET /api/models returned 200 with the full model list. Chat model `llama3.2:3b` was NOT on the server. This was resolved by setting `ministral-3b-2512` as instructed. The server also has voxtral STT/TTS models (good for the audio endpoints).
   - Phase 3 (button + VAD capture) PASSED (2026-10-25). The GPIO17 button trigger works (gpiozero fallback to RPi.GPIO pin factory). VAD recorded a clean 6.03 s mono 16 kHz utterance at a healthy level (peak −9 dBFS, no clipping despite fan noise). It saved /tmp/utterance.wav, and playback was confirmed fine. Fixes were made en route: sounddevice needs PortAudio device names (`hw:2,0`), not ALSA `plughw` strings. The LEDs are now deactivated after a record-only capture.
   - Phase 4 (full pipeline):
     - The chat model was set to ministral-3b-2512 as instructed. STT + LLM were verified working on-Pi (button → speech transcribed → ministral replied).
     - TTS: OpenWebUI had no engine configured (404). After MistralAI was enabled, it returned 400. OpenWebUI sends OpenAI defaults (`tts-1`/`alloy`). Mistral Voxtral TTS is voice-cloning. It requires a `voice_id` from a voice created in the Mistral console (full findings + future recipe: docs/tts-notes.md).
     - The built-in OpenWebUI "Transformers.js" TTS is SpeechT5 and broken on current images (`datasets` dropped script-based datasets). Still broken on main.
     - DECISION (2026-10-26): on-Pi TTS with piper. `tts.engine: "piper"` was set in config.yaml. An engine layer with automatic fallback to the other engine was added (assistant._synthesize). The install is done via `scripts/setup-pi-tts.sh` (piper armv7l → /opt/piper).
     - Phase 4 PASSED end-to-end (2026-10-26): button → warm-up → VAD capture → STT 200 → ministral reply in ~0.4 s → piper TTS → playback through the speaker. The full conversation was confirmed.
     - Latency finding: lessac-medium synthesizes at RTF ~1.3 on the Pi 3B (a 5 s reply takes ~6.5 s). The voice was switched to `en_US-lessac-low` as instructed (faster, and 16 kHz so no resample).
     - Piper provenance (2026-10-26, flagged): the binary is from the ARCHIVED rhasspy/piper repo (Nov 2023 armv7l release — the only prebuilt 32-bit piper ever). The maintained successor OHF-Voice/piper1-gpl (v1.8.0) has NO armv7 builds and needs onnxruntime from source. That is the same armv7 gap as openwakeword, and the Pi's piper is frozen but self-contained and working (RTF ~1). Voices are sourced from the maintained rhasspy/piper-voices HF dataset. A 64-bit OS would unlock maintained piper AND openwakeword together (reinforces phase 5 option C).
     - Next: phase 5 wake word. openwakeword is NOT installable on armv7 (onnxruntime). The per-startup ERROR line "openwakeword not installed — wake word disabled, button trigger still active" is EXPECTED, not a fault.
     - Options agreed for phase 5:
       - (A) Porcupine — pvporcupine has 32-bit Pi wheels, includes pretrained "Jarvis", and needs a free key for personal access from picovoice.ai
       - (B) tflite-based openWakeWord models — tflite-runtime has armv7 wheels, "hey jarvis" .tflite is available, more DIY
       - (C) the Pi is reinstalled with 64-bit Raspberry Pi OS (Pi 3B SoC is 64-bit capable). This gives aarch64 onnxruntime wheels and openwakeword as originally designed. The cost is a full OS rebuild incl. the seeed-voicecard driver.
     - Driver research (2026-10-26): the Keyestudio KS0314 wiki pins the 2022-09-06 raspios-bullseye-armhf-lite image + a Dropbox zip (`seeed-voicecard-6.1`) — exactly what rpi-mic runs today. That frozen package fails on modern Pi OS (confirmed by trying). For 64-bit, the keyestudio zip is NOT used. UPSTREAM respeaker/seeed-voicecard is used instead (actively maintained, updated Oct 2026): `git clone` + `sudo ./install_arm64.sh`. It officially supports 32-bit Pi OS and 64-bit Pi OS ("experimental"), Pi 3 all models.
     - Validation-first plan for option C: 64-bit is flashed, install_arm64.sh is run, `arecord -l` must show the seeed card. Only then is the rest rebuilt (all scripted).
- Persistent chat followup (2026-11-01): voice turns now append to ONE persistent OpenWebUI chat. The id is stored in .speaker-chat.json on the Pi (gitignored). History stays visible in the sidebar for reference/debugging. If the stored chat id is missing (404), a fresh one is created and stored. Verified live: user+assistant messages are added to the record each turn, with a linear tree and an auto-generated title. LLM latency is unchanged (~1s).
- TTS latency saga resolved (2026-11-02): long knowledge replies blocked first audio for ~7.3s. Kokoro-FastAPI synthesizes the whole request before streaming. Three fixes compounded:
  - (1) sentence-pipelined requests in openai_tts (feeder thread, one request per clause). Clause 1 plays while the rest synthesizes — same architecture as piper_engine.
  - (2) clause-level splitting on [.!?;:] (colon/semicolon are read as natural pauses).
  - (3) the Kokoro container was moved to the GPU. The missing line was 'runtime: nvidia'. NVIDIA_VISIBLE_DEVICES alone is ignored by stock runc. The nvidia container runtime itself was verified working via the cuda image nvidia-smi test.
  - Measured: RTF 0.31 (CPU) → 0.021 (GPU, 15x). First audio on a 35s-speech reply: 7288ms → 1150ms (pipelining) → 163ms (GPU).
  - Also fixed: markdown list bullets were spoken (clean_for_tts strips ' - ' now). Barge-in stops the openai engine in-flight.
- Reply-compression thinking-spiral fixed (2026-11-02). The 5s compress latency was NOT model eviction. The pushback was correct. /api/ps showed gemma4 resident with 30m keep_alive honored.
  - Root cause: gemma4:e4b randomly spends 200-600 hidden thinking tokens (2-7s) on the compression prompt. The same request produced 21 tokens in one run, 474 in another.
  - The OpenAI-compatible endpoint IGNORES think:false (verified). max_tokens truncation is unsafe.
  - Fix: compression is sent via Ollama's NATIVE /api/chat endpoint (not under /v1 — it needs an absolute URL from the /v1 base) with think:false. Result: 0.28-0.33s stable.
  - NOTE: STT transcription has never spiraled (the 'reply with only the transcript' prompt suppresses thinking across dozens of observed calls). Transcribe stays on the OpenAI-compat path. If a multi-second STT spike ever appears in logs, this is the first suspect.
- Documentation overhaul + code review (2026-11-02):
  - README was rewritten to the current architecture (engine table: openwakeword/gemma4:e4b-STT/jarvis server-side chat/Kokoro-GPU/piper fallback, ~1.5-2s end-to-end). Stale 32-bit-era wake-word notes and the "undervoltage outstanding" gotcha were removed. Server-side chat Path A, terminal_id opt-in, STT hints, and native /api/chat compression were documented.
  - docs/kokoro-tts-deploy.md was updated from "proposed" to deployed, with the actual working compose (runtime: nvidia line) and the whole-request-synthesis gotcha.
  - docs/tts-notes.md "Current setup" was corrected (Kokoro primary, piper fallback). Piper provenance was updated for the 64-bit wheel.
  - migration-64bit-checklist.md was marked COMPLETED, with a pointer to pi-setup-from-scratch.md as the living runbook. The pyproject wakeword extra comment was fixed (dev-only on non-Pi now).
  - Dead code was removed after review. Removed items include a no-op try/except wrapper in OpenWebUIClient._server_chat (except: raise). Leds.listen() was removed too. It was never called by the daemon, and wake word 'hey jarvis' uses wakeup/think/speak/off only. The record_utterance(max_s) parameter was unused and removed, and the one-use self._last_capture_s attribute is now a local. 47/47 tests passed after removal.
- Workspace-tool miss via speaker fixed (2026-11-02):
  - Symptom: a workspace tool attached to the jarvis model was invoked correctly from the chat UI but never through voice. The model "saw" it (its prompt mentions it).
  - Root cause (docs: Server-Side Tool Calling): on Path A, `tool_ids` is a REQUEST field. The browser frontend sends the model's attached tool ids automatically. Raw API callers must list them. The server does not apply the model's tool attachment for API requests (same rule as terminal_id, which was already opt-in for that reason).
  - `_server_chat` sent no `tool_ids`. The tool schema was never offered on voice turns.
  - Fix: `openwebui.tool_ids` in the Path A payload. `auto` (default) mirrors the chat UI by reading the model's `meta.toolIds` via GET /api/v1/models/model?id=jarvis (cached). An explicit list (ids from GET /api/v1/tools/, MCP as `server:mcp:<id>`) overrides. `[]` sends none.
  - Built-in tools (knowledge etc.) were never affected. `session_id` covers those. 50/50 tests passed.
- STT timeout incident + guardrails (2026-11-27):
  - Symptom: a voice turn failed with `httpx.ReadTimeout` after exactly 60 s inside `ollama_stt.transcribe` (POST `/v1/chat/completions` to Ollama on gpu-machine).
  - Root cause: 33 h of idle turns let `keep_alive: 30m` expire. gemma4:e4b was evicted from VRAM. The STT request triggered a cold load of the 9.6 GB model from NAS CIFS. Skyrim started on gpu-machine at 13:49 (214% CPU). Cold load + inference exceeded the hardcoded 60 s httpx read timeout. No STT fallback exists, so the turn was lost.
  - Measurements: a control text request at 13:58 took 50.3 s wall for 18 prompt tokens (load 0.17 s, prompt eval 49.9 s). A 1 s audio clip right after transcribed in 9.3 s. The previous warm turn (2026-11-26 04:14) took 12.3 s for a 386 KB utterance.
  - Fix (deployed 2026-11-27): `stt.ollama.timeout` is set to 180 s (was hardcoded 60 s). A background ping (`stt.ollama.keep_alive_interval`, default 600 s) sends a bare native `/api/generate` with `model` + `keep_alive` (`done_reason: "load"` on Ollama 0.40.18). The model stays in VRAM between turns.
  - Known limitation (accepted): other workloads on the GPU box (e.g. games) slow inference. The timeout + ping guard against the cold-load failure mode only. An STT fallback to openwebui remains on the backlog.
- Server-side chat empty-answer incident (2026-11-27):
  - Symptom: two voice turns logged `server-side chat failed — falling back to plain completion` with `RuntimeError: empty assistant message in chat record`.
  - Root cause: both utterances were vague project ideas. The jarvis model answered with a pending `ask_user` function call instead of text. `tool_approval_mode: "full"` was in effect server-side (OpenWebUI 0.13.3). The call stays `status: "pending"` over the API. The chat record saved the assistant message with empty content and `done: false`. The daemon read the empty content and raised.
  - Fix (deployed 2026-11-27): with no text in the record, `_server_chat` reads the question from a pending `ask_user` call in the message `output`. That question is returned as the reply. The speaker asks the clarification aloud. Any other empty record still reverts to plain completion. Approval mode is unchanged: voice-triggered tool execution stays approval-gated.
