#!/usr/bin/env bash
# Deploy Parakeet-STT on smallthink. Run from the smart-speaker repo root.
# Usage: ./docs/smallthink-parakeet/deploy.sh
set -euo pipefail

HOST=smallthink
STACK_DIR=/mnt/cifs/appdata/stacks/parakeet-stt
SRV_DIR=/srv/parakeet-stt
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Deploying Parakeet-STT to ${HOST} ==="

# 1. Create directories on smallthink
#    CIFS stacks dir is world-writable — no sudo needed.
#    /srv/ is root-owned — sudo + chown to velix (uid 1000).
#    Model files are baked into the Docker image — no hf-cache dir needed.
ssh "$HOST" "mkdir -p ${STACK_DIR}"
ssh "$HOST" "sudo mkdir -p ${SRV_DIR}/src && sudo chown -R \$USER:\$USER ${SRV_DIR}"

# 2. Copy compose.yml to the CIFS stack dir
scp "${SCRIPT_DIR}/compose.yml" "${HOST}:${STACK_DIR}/compose.yml"

# 3. Copy Dockerfile + server.py + predownload.py to local ext4 build context
scp "${SCRIPT_DIR}/Dockerfile" "${HOST}:${SRV_DIR}/src/Dockerfile"
scp "${SCRIPT_DIR}/server.py"  "${HOST}:${SRV_DIR}/src/server.py"
scp "${SCRIPT_DIR}/predownload.py" "${HOST}:${SRV_DIR}/src/predownload.py"

# 4. Build and start
ssh "$HOST" "cd ${STACK_DIR} && docker compose up -d --build"

# 5. Wait for healthcheck
echo "=== Waiting for healthcheck ==="
for i in $(seq 1 60); do
    if ssh "$HOST" "docker inspect --format='{{.State.Health.Status}}' parakeet-stt" 2>/dev/null | grep -q healthy; then
        echo "healthy"
        break
    fi
    sleep 2
done

# 6. Verify endpoint
echo "=== Verifying endpoint ==="
ssh "$HOST" "curl -s http://127.0.0.1:8070/health"
echo ""
echo "=== Done. Test from the Pi: ==="
echo "  curl http://smallthink:8070/health"
echo "  curl -s http://smallthink:8070/v1/audio/transcriptions \\"
echo "    -F file=@/path/to/audio.wav \\"
echo "    -F model=nemo-parakeet-tdt-0.6b-v3 \\"
echo "    -F language=en"
