#!/usr/bin/env bash
# addr.sh PROXY_USER: the pod's direct ssh ip and port, read over the proxy. PROXY_USER is the name the Runpod
# console shows for "SSH over exposed TCP"/proxy, e.g. ekjbzl1zray11n-64410c90. `get-pod` shows ssh.direct empty
# for minutes after a start, so ask the pod itself. Prints "IP PORT". No `timeout` (macOS has none).
set -uo pipefail
U=${1:?proxy user, e.g. ekjbzl1zray11n-64410c90}
for i in 1 2 3 4 5 6 7 8 9; do
  OUT=$(ssh -tt -i ~/.ssh/runpod_ed25519 -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 "$U@ssh.runpod.io" \
        'echo ADDR $RUNPOD_PUBLIC_IP $RUNPOD_TCP_PORT_22; exit' 2>/dev/null | tr -d '\r' | grep '^ADDR ' | tail -1)
  set -- $OUT
  if [ -n "${2:-}" ] && [ -n "${3:-}" ]; then echo "$2 $3"; exit 0; fi
  sleep 10
done
echo "addr.sh: the pod did not answer over the proxy" >&2; exit 1
