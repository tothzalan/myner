#!/usr/bin/env bash
# Starts the AWS Emulator on 127.0.0.1:9297 and waits until healthy. State is in memory only:
# after a restart run `make seed` again.
set -euo pipefail
IMAGE="${EMULATOR_IMAGE:-myner/aws-emulator:latest}"
mkdir -p "$HOME/.aws/emulator"
docker rm -f myner-aws-emulator >/dev/null 2>&1 || true
docker run -d --name myner-aws-emulator --memory=2g --memory-swap=2g \
  -p 127.0.0.1:9297:9297 -e HOME="$HOME" -v "$HOME/.aws/emulator:$HOME/.aws/emulator" \
  "$IMAGE" -p 9297 --telemetry off >/dev/null
for _ in $(seq 1 60); do
  if curl -sf --cacert "$HOME/.aws/emulator/9297/ca.pem" https://127.0.0.1:9297/__admin/health >/dev/null 2>&1; then
    echo "emulator healthy on https://127.0.0.1:9297"; exit 0
  fi
  sleep 1
done
echo "emulator did not become healthy"; docker logs --tail 30 myner-aws-emulator; exit 1
