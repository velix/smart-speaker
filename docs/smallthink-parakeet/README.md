# Parakeet-STT on smallthink — deployment package

An OpenAI-compatible STT endpoint is deployed on smallthink (x86_64, 4 cores, 14GB RAM, Ubuntu 26.04). It is CPU-only. No GPU is needed. It replaces speakes on gpu-machine (which no longer fits in VRAM). 9.3GB of 12GB is held by the Strata engine.

Model: **NVIDIA Parakeet TDT 0.6B v3** (multilingual, CC-BY-4.0)
Runtime: **onnx-asr** (istupakov/onnx-asr) with CPU ONNX backend

## Files

| File | Destination on smallthink | Purpose |
|---|---|---|
| `compose.yml` | `/mnt/cifs/appdata/stacks/parakeet-stt/compose.yml` | Stack definition (CIFS, box conventions are followed) |
| `Dockerfile` | `/srv/parakeet-stt/src/Dockerfile` | Build context (local ext4, CIFS build issues are avoided) |
| `server.py` | `/srv/parakeet-stt/src/server.py` | FastAPI app, OpenAI-compatible `/v1/audio/transcriptions` |
| `predownload.py` | `/srv/parakeet-stt/src/predownload.py` | Build-time script: the model is downloaded into the image |
| `deploy.sh` | (run from repo) | One-shot deploy script |

Model files are **baked into the Docker image** at build time via `predownload.py`. The container is run with `HF_HUB_OFFLINE=1`. There is zero network dependency at runtime. No HF Hub calls are made. No cache mount is needed.

## Deploy

```bash
./docs/smallthink-parakeet/deploy.sh
```

Or the deployment is done manually:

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

The Pi's existing `WhisperSTT` client (`src/voice_assistant/whisper_stt.py`) works unchanged. Only `stt.whisper.base_url` in config.yaml must be updated:

```yaml
stt:
  whisper:
    base_url: "http://smallthink:8070/v1"  # was: http://gpu-machine.local:8070/v1
    model: "nemo-parakeet-tdt-0.6b-v3"       # was: deepdml/faster-whisper-large-v3-turbo-ct2
```

## Conventions followed (from existing smallthink stacks)

- The stack dir is on CIFS (`/mnt/cifs/appdata/stacks/`). The build context is on local ext4 (`/srv/`). The workout-logger and budget-debt-app patterns are followed
- `container_name`, `restart: unless-stopped`, `image: name:latest` with `build:` are used
- python urllib is used for the healthcheck (no curl dependency in the image)
- Model files are baked into the image at build time (predownload.py)
- `HF_HUB_OFFLINE=1` is set at runtime. No network calls are made. No cache mount is needed
- Port 8070 is the same as the old speakes STT port. It was verified free on smallthink
- json-file logging with rotation is used (uptime-kuma pattern)
