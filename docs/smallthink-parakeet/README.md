# Parakeet-STT on smallthink — deployment package

OpenAI-compatible STT endpoint on smallthink (x86_64, 4 cores, 14GB RAM,
Ubuntu 26.04). CPU-only, no GPU needed. Replaces speakes on gpu-machine
(which no longer fits in VRAM — Strata engine holds 9.3GB of 12GB).

Model: **NVIDIA Parakeet TDT 0.6B v3** (multilingual, CC-BY-4.0)
Runtime: **onnx-asr** (istupakov/onnx-asr) with CPU ONNX backend

## Files

| File | Destination on smallthink | Purpose |
|---|---|---|
| `compose.yml` | `/mnt/cifs/appdata/stacks/parakeet-stt/compose.yml` | Stack definition (CIFS, follows box conventions) |
| `Dockerfile` | `/srv/parakeet-stt/src/Dockerfile` | Build context (local ext4, avoids CIFS build issues) |
| `server.py` | `/srv/parakeet-stt/src/server.py` | FastAPI app, OpenAI-compatible `/v1/audio/transcriptions` |
| `predownload.py` | `/srv/parakeet-stt/src/predownload.py` | Build-time script: downloads model into the image |
| `deploy.sh` | (run from repo) | One-shot deploy script |

Model files are **baked into the Docker image** at build time via
`predownload.py`. The container runs with `HF_HUB_OFFLINE=1` — zero runtime
network dependency, no HF Hub calls, no cache mount needed.

## Deploy

```bash
./docs/smallthink-parakeet/deploy.sh
```

Or manually:

```bash
ssh smallthink "mkdir -p /mnt/cifs/appdata/stacks/parakeet-stt"
ssh smallthink "sudo mkdir -p /srv/parakeet-stt/src && sudo chown -R \$USER:\$USER /srv/parakeet-stt"
scp compose.yml smallthink:/mnt/cifs/appdata/stacks/parakeet-stt/
scp Dockerfile server.py predownload.py smallthink:/srv/parakeet-stt/src/
ssh smallthink "cd /mnt/cifs/appdata/stacks/parakeet-stt && docker compose up -d --build"
```

## Verify

```bash
curl http://smallthink:8070/health
curl -s http://smallthink:8070/v1/audio/transcriptions \
  -F file=@/path/to/audio.wav \
  -F model=nemo-parakeet-tdt-0.6b-v3 \
  -F language=en
```

## Client integration

The Pi's existing `WhisperSTT` client (`src/voice_assistant/whisper_stt.py`)
works unchanged — just update `stt.whisper.base_url` in config.yaml:

```yaml
stt:
  whisper:
    base_url: "http://smallthink:8070/v1"  # was: http://192.168.10.239:8070/v1
    model: "nemo-parakeet-tdt-0.6b-v3"       # was: deepdml/faster-whisper-large-v3-turbo-ct2
```

## Conventions followed (from existing smallthink stacks)

- Stack dir on CIFS (`/mnt/cifs/appdata/stacks/`), build context on
  local ext4 (`/srv/`) — per workout-logger and budget-debt-app patterns
- `container_name`, `restart: unless-stopped`, `image: name:latest` with `build:`
- Healthcheck via python urllib (no curl dependency in the image)
- Model files baked into the image at build time (predownload.py)
- `HF_HUB_OFFLINE=1` at runtime — no network calls, no cache mount
- Port 8070 — same as old speakes STT port, verified free on smallthink
- Logging: json-file with rotation (uptime-kuma pattern)
