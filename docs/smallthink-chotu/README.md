# Chotu-TTS on smallthink — deployment package

OpenAI-compatible TTS endpoint on smallthink (x86_64, 4 cores, 14GB RAM,
Ubuntu 26.04). CPU-only, no GPU needed. Used as the remote/A-B target for
the dual Chotu-TTS deployment (Pi = primary, smallthink = remote).

## Files

| File | Destination on smallthink | Purpose |
|---|---|---|
| `compose.yml` | `/mnt/cifs/appdata/stacks/chotu-tts/compose.yml` | Stack definition (CIFS, follows box conventions) |
| `Dockerfile` | `/srv/chotu-tts/src/Dockerfile` | Build context (local ext4, avoids CIFS build issues) |
| `server.py` | `/srv/chotu-tts/src/server.py` | FastAPI app, OpenAI-compatible `/v1/audio/speech` |
| `deploy.sh` | (run from repo) | One-shot deploy script |

## Deploy

```bash
./docs/smallthink-chotu/deploy.sh
```

Or manually:

```bash
ssh smallthink "mkdir -p /mnt/cifs/appdata/stacks/chotu-tts /srv/chotu-tts/src /srv/chotu-tts/hf-cache"
scp compose.yml smallthink:/mnt/cifs/appdata/stacks/chotu-tts/
scp Dockerfile server.py smallthink:/srv/chotu-tts/src/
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

- Stack dir on CIFS (`/mnt/cifs/appdata/stacks/`), build context + data on
  local ext4 (`/srv/`) — per workout-logger and budget-debt-app patterns
- `container_name`, `restart: unless-stopped`, `image: name:latest` with `build:`
- Healthcheck via python urllib (no curl dependency in the image)
- HF cache as bind mount on local ext4 (sub-1MB model, but keeps CIFS clean)
- Port 8881 verified free (2026-12-22)
- Logging: json-file with rotation (uptime-kuma pattern)
- Explanatory comments for non-obvious decisions
