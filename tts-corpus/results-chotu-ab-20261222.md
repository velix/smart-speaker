# TTS A/B Results — Chotu-TTS dual deployment (2026-12-22)

The test was run on the Pi 3B via `scripts/tts-ab-test-chotu.py synth`.
All engines were warmed before measurement. 5 sample replies were used.

## Latency results

| Engine | First-chunk mean | Total mean | First-chunk range |
|---|---|---|---|
| A: piper (Pi, baseline) | 2.75s | 3.15s | 0.93–3.57s |
| B: chotu-local (Pi, in-process) | **0.19s** | **0.90s** | 0.10–0.28s |
| C: chotu-remote (smallthink, HTTP) | 0.21s | 0.98s | 0.18–0.22s |

## vs historical Kokoro reference (2026-11-01)

| Metric | Kokoro (GPU) | Chotu-local (Pi) | Delta |
|---|---|---|---|
| First-chunk mean | 0.95s | 0.19s | **5.0x faster** |
| Total mean | 0.99s | 0.90s | ~same |
| RTF | 0.021 | ~0.20 | 10x higher (still fast) |
| VRAM | ~1-2GB | 0 (CPU) | N/A |

## Key findings

1. **Chotu-local on the Pi is faster than Kokoro-on-GPU on first-chunk latency** (0.19s vs 0.95s).
   The in-process engine has zero network/HTTP overhead.
2. **Pi in-process is faster than smallthink remote** (0.19s vs 0.21s first chunk).
   The network hop adds only ~0.02s. smallthink is a viable warm fallback.
3. **Piper is the slowest** — 2.75s first chunk is 14x slower than Chotu.
4. **Pi 3B RTF ~0.20** (~5x real-time) — better than the pessimistic 12-25x
   estimate, worse than the x86 claim of 125x. Cortex-A53 is ~6x slower than
   the x86 cores used for vendor benchmarks.
5. **Model load on Pi: ~16s** (one-time, includes HF download + ONNX init).
   This load is removed from the critical path by prewarming at daemon start.

## Listening test — PENDING

WAVs are in `tts-corpus/` on the Pi (A-01..05.wav, B-01..05.wav, C-01..05.wav).
The command is run on the Pi with physical speaker access:

```bash
cd /opt/voice-assistant
~/.local/bin/uv run python scripts/tts-ab-test-chotu.py play
```

The daemon is stopped by the command. Each sample pair is played (A then B
then C). The daemon is restarted.

Voice quality is judged: naturalness, clarity, prosody. The key question is
whether Chotu's voice quality matches Kokoro's ("clearly better than piper"
in the 2026-11-01 blind listening test).
