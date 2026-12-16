#!/usr/bin/env bash
# watchdog.sh [MAX_QUIET_S=900]: stop this pod when the laptop goes quiet. Started by session-up.sh, runs as root.
# lab.py touches /root/heartbeat on every poll (30 s). If the file is older than MAX_QUIET_S the laptop is gone
# (lid closed, session ended) and nobody will stop the pod, so the pod stops itself with the pod-scoped key
# Runpod puts in the container's environment. A stop wipes the container disk: the laptop's 5-minute snapshots
# are what survives. `touch /root/watchdog.off` disables it.
# Session 2 lost a run to an empty balance and session 3 had to be cut short for a closing laptop.
Q=${1:-900}
K=$(tr "\0" "\n" < /proc/1/environ | sed -n "s/^RUNPOD_API_KEY=//p"); ID=$(tr "\0" "\n" < /proc/1/environ | sed -n "s/^RUNPOD_POD_ID=//p")
touch /root/heartbeat
while sleep 30; do
  [ -f /root/watchdog.off ] && exit 0
  AGE=$(( $(date +%s) - $(stat -c %Y /root/heartbeat) ))
  if [ $AGE -gt $Q ]; then
    echo "$(date -u +%FT%TZ) no heartbeat for $AGE s: stopping pod $ID" >> /root/watchdog.log
    RUNPOD_API_KEY=$K runpodctl stop pod "$ID" >> /root/watchdog.log 2>&1 || RUNPOD_API_KEY=$K runpodctl pod stop "$ID" >> /root/watchdog.log 2>&1
    sleep 120
  fi
done
