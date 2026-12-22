#!/usr/bin/env bash
# Deploy Chotu-TTS on smallthink. Run from the smart-speaker repo root.
# Usage: ./docs/smallthink-chotu/deploy.sh
set -euo pipefail

HOST=smallthink
STACK_DIR=/mnt/cifs/appdata/stacks/chotu-tts
SRV_DIR=/srv/chotu-tts
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "=== Deploying Chotu-TTS to ${HOST} ==="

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
for i in $(seq 1 30); do
    if ssh "$HOST" "docker inspect --format='{{.State.Health.Status}}' chotu-tts" 2>/dev/null | grep -q healthy; then
        echo "healthy"
        break
    fi
    sleep 2
done

# 6. Verify endpoint
echo "=== Verifying endpoint ==="
ssh "$HOST" "curl -s http://127.0.0.1:8881/v1/audio/voices"
echo ""
echo "=== Done. Test from the Pi: ==="
echo "  curl http://smallthink:8881/v1/audio/voices"
echo "  curl -s http://smallthink:8881/v1/audio/speech \\"
echo "    -H 'Content-Type: application/json' \\"
echo "    -d '{\"model\":\"chotu\",\"voice\":\"af_bella\",\"input\":\"Hello from smallthink.\"}' \\"
echo "    --output /tmp/chotu-test.wav"
