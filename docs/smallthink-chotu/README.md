# Chotu-TTS on smallthink — deployment package

An OpenAI-compatible TTS endpoint is deployed on smallthink (x86_64, 4 cores, 14GB RAM, Ubuntu 26.04). It is CPU-only. No GPU is needed. It is used as the remote/A-B target for the dual Chotu-TTS deployment (Pi = primary, smallthink = remote).

## Files

| File | Destination on smallthink | Purpose |
|---|---|---|
| `compose.yml` | `/mnt/cifs/appdata/stacks/chotu-tts/compose.yml` | Stack definition (CIFS, box conventions are followed) |
| `Dockerfile` | `/srv/chotu-tts/src/Dockerfile` | Build context (local ext4, CIFS build issues are avoided) |
| `server.py` | `/srv/chotu-tts/src/server.py` | FastAPI app, OpenAI-compatible `/v1/audio/speech` |
| `predownload.py` | `/srv/chotu-tts/src/predownload.py` | Build-time script: all model files are downloaded into the image |
| `deploy.sh` | (run from repo) | One-shot deploy script |

Model files (ONNX model, vocab, all 8 voices) are **baked into the Docker image** at build time via `predownload.py`. The container is run with `HF_HUB_OFFLINE=1`. There is zero network dependency at runtime. No HF Hub calls are made. No cache mount is needed.

## Deploy

```bash
./docs/smallthink-chotu/deploy.sh
```

Or the deployment is done manually:

```bash
ssh smallthink "mkdir -p /mnt/cifs/appdata/stacks/chotu-tts"
ssh smallthink "sudo mkdir -p /srv/chotu-tts/src && sudo chown -R \$USER:\$USER /srv/chotu-tts"
scp compose.yml smallthink:/mnt/cifs/appdata/stacks/chotu-tts/
scp Dockerfile server.py predownload.py smallthink:/srv/chotu-tts/src/
ssh smallthink "cd /mnt/cifs/appdata/stacks/chotu-tts && docker compose up -d --build"
```

## Verify

```bash
curl http://smallthink:8881/v1/audio/voices
curl -s http://smallthink:8881/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"model":"chotu","voice":"af_bella","input":"Hello from smallthink."}' \
  --output /tmp/chotu-test.wav
```

## Conventions followed (from existing smallthink stacks)

- The stack dir is on CIFS (`/mnt/cifs/appdata/stacks/`). The build context and data are on local ext4 (`/srv/`). The workout-logger and budget-debt-app patterns are followed
- `container_name`, `restart: unless-stopped`, `image: name:latest` with `build:` are used
- python urllib is used for the healthcheck (no curl dependency in the image)
- HF model files are baked into the image at build time (predownload.py)
- `HF_HUB_OFFLINE=1` is set at runtime. No network calls are made. No cache mount is needed
