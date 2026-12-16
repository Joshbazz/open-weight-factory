#!/usr/bin/env bash
# self-stop.sh [LIMIT_S]: the machine stops itself when it has not heard from the laptop for LIMIT_S seconds.
#
# The laptop touches a heartbeat file with every command it sends and once a minute while a round, an examine or
# a plan runs. This loop reads the file's age. When it is older than the limit, it runs SELF_STOP_CMD, the command
# that stops this machine from inside it (the provider's adapter supplies it), and keeps trying once a minute.
#
# Why it exists: in S42 the laptop slept with its lid closed two minutes after a machine was rented. Every guard on
# the money was on the laptop, and the machine billed for 3 h 9 min. This one runs where the money is spent.
set -u
LIMIT=${1:-900}
HEARTBEAT=${SELF_STOP_HEARTBEAT:-/root/heartbeat}
EVERY=${SELF_STOP_EVERY:-20}
LOG=${SELF_STOP_LOG:-/root/self-stop.log}
: "${SELF_STOP_CMD:?SELF_STOP_CMD must be the command that stops this machine}"

touch "$HEARTBEAT"
echo "$(date -u +%FT%TZ) armed: stop after ${LIMIT}s without a heartbeat" >> "$LOG"
while true; do
  # GNU stat on the pod, BSD stat on a laptop (the test runs it there)
  SEEN=$(stat -c %Y "$HEARTBEAT" 2>/dev/null || stat -f %m "$HEARTBEAT" 2>/dev/null || echo 0)
  AGE=$(( $(date +%s) - SEEN ))
  if [ "$AGE" -gt "$LIMIT" ]; then
    echo "$(date -u +%FT%TZ) no heartbeat for ${AGE}s (limit ${LIMIT}s): stopping this machine" >> "$LOG"
    bash -c "$SELF_STOP_CMD" >> "$LOG" 2>&1
    echo "$(date -u +%FT%TZ) the stop command ended with exit $?" >> "$LOG"
    [ -n "${SELF_STOP_ONCE:-}" ] && exit 0
    sleep 60
  fi
  sleep "$EVERY"
done
