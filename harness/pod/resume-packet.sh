#!/usr/bin/env bash
# resume-packet.sh ID: decision 26. Resume the builder session of an earlier run (meta.json "resume_of") with a new
# task, in that run's own work folder, so the model keeps what it learned while building. Before it starts, the work
# folder's repo is set to the whole assembled change (start.diff against base) and committed, so the session sees
# every part together and `git diff HEAD` afterwards is exactly what this session changed (out/delta.diff).
# Detached, as the builder user, inside jail.py. Run as root.
set -euo pipefail
asb() { runuser -u builder -- env HOME=/home/builder USER=builder LOGNAME=builder "$@"; }
ID=$1; P=/root/packets/$ID; B=/home/builder; R=$B/runs/$ID
[ -d "$P" ] || { echo "resume-packet: no packet $P"; exit 1; }
[ -e "$R" ] && { echo "resume-packet: $R exists; a run id is never reused"; exit 1; }
FROM=$(python3 -c "import json;print(json.load(open('$P/meta.json'))['resume_of'])")
. "$(dirname "$0")/repos.sh"                      # 12-01: every repo the run writes
O=$B/runs/$FROM
FIRST=$(repos_of "$P/meta.json" | head -1 | cut -d" " -f1)
[ -d "$O/work/$FIRST" ] || { echo "resume-packet: no work folder for $FROM"; exit 1; }
SID=$(python3 -c "
import json
for l in open('$O/out/dsh-events.jsonl'):
    try: e = json.loads(l)
    except ValueError: continue
    if e.get('type') == 'session': print(e['sessionId']); break")
[ -n "$SID" ] || { echo "resume-packet: no harness session id in $O/out/dsh-events.jsonl"; exit 1; }
install -d -o builder -g builder "$R" "$R/out" "$R/ticket"
cp "$P/prompt.md" "$P/settings.json" "$R/"; cp "$P/ticket.md" "$R/ticket/ticket.md"; cp "$P/start.diff" "$R/start.diff"; [ -f "$P/notes.md" ] && cp "$P/notes.md" "$R/ticket/notes.md"
python3 -c "
import json
m = json.load(open('$P/meta.json')); m['work_dir'] = '$O/work'; m['resume_session'] = '$SID'
json.dump(m, open('$R/meta.json', 'w'))"
chown -R builder:builder "$R"
while read -r NAME BASE; do
  asb git -C "$O/work/$NAME" reset -q --hard "$BASE"
  asb git -C "$O/work/$NAME" clean -fdq
done < <(repos_of "$P/meta.json")
asb bash -c ". $B/tools/repos.sh; apply_start $R/meta.json $O/work $R/start.diff"
while read -r NAME BASE; do
  asb git -C "$O/work/$NAME" add -A
  asb git -C "$O/work/$NAME" -c user.name=lab -c user.email=lab@localhost commit -q --allow-empty \
    -m "the assembled change, before the resumed session"
done < <(repos_of "$P/meta.json")
setsid nohup runuser -u builder -- env HOME=$B USER=builder LOGNAME=builder python3 /usr/local/lib/lab/jail.py 9931 -- "$B/tools/agent-dsh.sh" "$R" > "$R/out/agent.log" 2>&1 < /dev/null &
echo "resumed $FROM as $ID (session $SID) at $(date -u +%FT%TZ)"
