#!/bin/sh
# Disposable JobOps and collector share only a loopback network.
set -eu
cd "$(dirname "$0")/.."
docker build -f deploy/Dockerfile -t job-searcher:local .
jobops=$(docker run -d --rm --network none --tmpfs /app/data:rw,size=256m \
  ghcr.io/dakheera47/job-ops@sha256:4e94e734b03030a6299b4562d9d52b21185d7e3b797342bb30926039dfc92ab1)
trap 'docker stop -t 2 "$jobops" >/dev/null' EXIT
attempt=0
until docker exec "$jobops" curl -fsS -o /dev/null http://127.0.0.1:3001/health 2>/dev/null; do
  attempt=$((attempt+1))
  if [ "$attempt" -ge 45 ]; then echo "JobOps não ficou disponível." >&2; exit 1; fi
  sleep 1
done
docker run --rm --network "container:$jobops" \
  --mount "type=bind,source=$PWD/config,target=/app/config,readonly" \
  --mount "type=bind,source=$PWD/tests,target=/app/tests,readonly" \
  --entrypoint python job-searcher:local -m tests.smoke_jobops
