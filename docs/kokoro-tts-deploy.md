# Kokoro-FastAPI deployment — gpu-machine (TTS engine, deployed)

Kokoro-FastAPI (remsky/Kokoro-FastAPI) is the GPU TTS server: a single-purpose container with an OpenAI-compatible `/v1/audio/speech` endpoint and streaming responses. It is actively maintained.

It replaced the earlier Ollama/Phonon idea. Phonon is macOS/MLX-only as of Ollama 0.40.12. This was verified at the API level.

It won the A/B against local piper. The voice was better, and first audio was ~160 ms vs ~1.7 s. Measurements are in KNOWLEDGE.md (2026-11-01).

**Status: deployed and in production.** It runs as a compose stack on gpu-machine (gpu-machine.local:8880). It is selected by `tts.engine: "openai"` in config.yaml. The automatic fallback is piper.

## Deploy on gpu-machine (gpu-machine.local)

The actual working config is `/mnt/cifs/appdata/stacks/kokoro/compose.yml`:

```yaml
services:
  kokoro-tts:
    image: ghcr.io/remsky/kokoro-fastapi-gpu:latest
    container_name: kokoro-tts
    ports:
      - "8880:8880"
    environment:
      - NVIDIA_VISIBLE_DEVICES=all
    volumes:
      - ./data:/app/api/src/data
    restart: unless-stopped
    runtime: nvidia          # REQUIRED for GPU — see gotcha below
```

```bash
mkdir -p ~/stacks/kokoro/data && cd ~/stacks/kokoro
# paste the compose.yml above, then:
docker compose up -d
# verify (first pull + model download takes a few minutes):
curl http://localhost:8880/v1/audio/voices
curl -s http://localhost:8880/v1/audio/speech \
  -H "Content-Type: application/json" \
  -d '{"model":"kokoro","voice":"af_heart","input":"Hello from the GPU."}' \
  --output /tmp/test.wav
```

The model load on CUDA is verified with: `docker compose logs kokoro-tts | grep -i
"Initializing Kokoro"` — "on cuda" is expected. If cpu is reported, the gotcha below applies.

## Gotchas found during deployment (2026-11-01)

- **`NVIDIA_VISIBLE_DEVICES=all` alone does NOT give the container a GPU.**
  Without `runtime: nvidia` (or a `deploy.resources.devices` equivalent), the
  container starts fine but synthesizes on CPU. That is slower, and the GPU
  sits idle. `nvidia-smi` inside a plain `cuda` test container can work while
  the compose stack still lacks `runtime: nvidia`. The logs are checked, not
  just the host.
- **The endpoint synthesizes the whole request before streaming the body.**
  Long replies would block first audio for the full synthesis time. The
  speaker client pipelines sentence by sentence instead, in `src/voice_assistant/openai_tts.py`.
- The WAV response streams in network chunks that split at arbitrary byte
  boundaries. The client carries odd bytes between reads (whole int16 samples
  only). The RIFF header is skipped by sentinel (`data` chunk).
- Available voices include `af_heart` (in use), `af_bella`, `af_sarah`, `am_adam`, `bm_george`, and others. The full list is at `/v1/audio/voices`.
- The server is LAN-only and has no auth by default. It must not be port-forwarded.

## Client side (the Pi)

config.yaml is set as follows:

```yaml
tts:
  engine: "openai"
  fallback: "piper"        # automatic fallback if the GPU server is down
  openai:
    base_url: "http://gpu-machine.local:8880/v1"
    model: "kokoro"
    voice: "af_heart"
    sample_rate: 24000
```

The A/B harness (`scripts/tts-ab-test.py`) replays identical text through
both engines for latency comparison and listening tests.
