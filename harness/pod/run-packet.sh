#!/usr/bin/env bash
# run-packet.sh ID: unpack /root/packets/ID into /home/builder/runs/ID and start its builder session, detached,
# as the builder user, inside jail.py (network: the model's port only). Returns at once; the session writes out/done.json when it ends. Run as root.
set -euo pipefail
asb() { runuser -u builder -- env HOME=/home/builder USER=builder LOGNAME=builder "$@"; }   # runuser keeps root's HOME otherwise
ID=$1; P=/root/packets/$ID; B=/home/builder; R=$B/runs/$ID
[ -d "$P" ] || { echo "run-packet: no packet $P"; exit 1; }
[ -e "$R" ] && { echo "run-packet: $R exists; a run id is never reused"; exit 1; }
. "$(dirname "$0")/repos.sh"
install -d -o builder -g builder "$R" "$R/work" "$R/ticket" "$R/ticket/inputs" "$R/out"
cp "$P/prompt.md" "$P/settings.json" "$P/meta.json" "$R/"
cp "$P/ticket.md" "$R/ticket/ticket.md"
[ -f "$P/start.diff" ] && cp "$P/start.diff" "$R/start.diff"
[ -f "$P/notes.md" ] && cp "$P/notes.md" "$R/ticket/notes.md"    # S23: the build notes view (read-only, like the ticket)
[ -d "$P/finding_tests" ] && cp -r "$P/finding_tests" "$R/ticket/finding_tests"   # S27 prep: the checker's failing cases, read-only
[ -d "$P/guard" ] && cp -r "$P/guard" "$R/guard"           # S23: the earlier test files for a retry guard session
chown -R builder:builder "$R"
while read -r NAME BASE; do      # 12-01: every repo the run writes (repos.sh); one for most
  asb git clone -q "$B/src/$NAME.git" "$R/work/$NAME"
  asb git -C "$R/work/$NAME" checkout -q -b "loop/$ID" "$BASE"
done < <(repos_of "$P/meta.json")
if [ -f "$R/start.diff" ]; then asb bash -c ". $B/tools/repos.sh; apply_start $R/meta.json $R/work $R/start.diff"; fi
chmod -R a-w "$R/ticket"
# The agent program is the one the packet names: tools/agent-<name>.sh when there is one, else agent.sh (Claude Code).
# A new agent program is one more agent-<name>.sh in the kit; nothing here changes.
NAME=$(python3 -c "import json,re;print(re.sub(r'[^a-z0-9_-]', '', str(json.load(open('$P/meta.json')).get('harness') or '')))")
AGENT=agent.sh; [ -n "$NAME" ] && [ -f "$B/tools/agent-$NAME.sh" ] && AGENT=agent-$NAME.sh
setsid nohup runuser -u builder -- env HOME=$B USER=builder LOGNAME=builder python3 /usr/local/lib/lab/jail.py 9931 -- "$B/tools/$AGENT" "$R" > "$R/out/agent.log" 2>&1 < /dev/null &
echo "started $ID at $(date -u +%FT%TZ)"
