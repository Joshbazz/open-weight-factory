#!/usr/bin/env bash
# agent-dsh.sh RUN_DIR: one headless DeepSeek Harness session (@deepseek-ai/dsh, pinned by session-up.sh) as the
# builder user, served by the model on this pod through its OpenAI-compatible endpoint. Same contract as agent.sh:
# writes out/change.diff, out/done.json, and an out/builder.jsonl the laptop can read. The harness's own run
# events are in out/dsh-events.jsonl and its session files in out/dsh-sessions/.
set -uo pipefail
R=$1; B=/home/builder
BASE=$(python3 -c "import json;print(json.load(open('$R/meta.json'))['base'])")
. "$(dirname "$0")/repos.sh"                          # 12-01: the run's repos
REPO_NAMES=$(repos_of "$R/meta.json" | cut -d" " -f1 | tr "\n" " "); REPOS_RE=$(repos_pattern "$R/meta.json")
T=$(python3 -c "import json;print(json.load(open('$R/meta.json'))['timeout_s'])")
export PATH=$B/tools:$B/node/bin:$B/dsh/node_modules/.bin:/usr/local/bin:/usr/bin:/bin HOME=$B DSH_HOME=$B/.dsh
# Decision 26: a resumed session works in the folder it was first started in (meta work_dir) and adopts its
# harness session (meta resume_session); its own packet, prompt and output live in R as for any session.
WORK=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('work_dir') or '$R/work')")
RS=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('resume_session') or '')")
export LAB_WORK=$WORK LAB_DEPS=$B/deps LAB_PROFILES=$B/tools/profiles.json LAB_API_KEY=lab-local
export PYTHONDONTWRITEBYTECODE=1 DO_NOT_TRACK=1
# Whole-suite runs are refused by a pytest plugin, not a prompt line (S21: repair ignored the line; see lab_narrow.py).
export PYTEST_PLUGINS=lab_narrow PYTHONPATH=$B/tools/pyplug LAB_MAX_TESTS=${LAB_MAX_TESTS:-300}
FE=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('first_edit_s') or 0)")
# S48 (12-01): a nudge or a stop interrupts the session mid-answer, and dsh writes an answer down only when it ends, so
# the thinking the model was in the middle of was lost (one ticket's part a: ~11k-20k tokens at each nudge). With
# force_write in the packet and the stream tap running (pod/stream-tap.py, LAB_STREAM_TAP=1), the tap has kept that
# thinking as it streamed. A start or stall nudge then hands it back as the start of the model's own next answer,
# thinking closed, so the next thing it writes is the action. The first-edit stop keeps it for the restart.
FW=$(python3 -c "import json;print(1 if json.load(open('$R/meta.json')).get('force_write') else 0)")
TAP=/tmp/stream-tap/$(basename "$(dirname "$WORK")")
cut_thinking() {   # the answer in flight was not one that ended (state streaming, or cut once dsh is gone) -> copy its
  [ "$FW" = 1 ] || return 1                 # thinking so far to $1
  case "$(cat "$TAP/state" 2>/dev/null)" in streaming|cut) ;; *) return 1;; esac
  [ -s "$TAP/reasoning.txt" ] && cp "$TAP/reasoning.txt" "$1"
}
cd "$WORK" || exit 1
START=$(date +%s.%N)
# Decision 22, the time budget: no edit to a repo file by FE seconds -> the session is stopped (its work so far is
# still collected below). The whole-build limit is the `timeout` on the next line. Both come from the packet.
if [ "$FE" -gt 0 ]; then
  ( sleep "$FE"
    # S20 fix: one grep, not `grep | grep -q`. Under `set -o pipefail` the -q reader exits on its first match, the
    # writer dies of SIGPIPE when it still has more than a pipe buffer to write (34 edits with their old/new text),
    # the pipeline returns 141 and `!` read that as "no edit": S20's retry was stopped at 720 s after 34 edits.
    if ! grep -qE "\"tool\": ?\"(edit|write)\".*$REPOS_RE" "$R/out/dsh-events.jsonl" 2>/dev/null; then
      echo "{\"reason\": \"no edit by ${FE} s\", \"at\": $(date +%s)}" > "$R/out/stopped.json"
      cut_thinking "$R/out/partial-stop.txt"    # before the kill, while it is still streaming: for the part's restart
      for p in $(pgrep -u "$(id -u)" -f "dsh headless"); do          # this session's processes only: same work folder
        [ "$(readlink /proc/$p/cwd 2>/dev/null)" = "$WORK" ] && kill -TERM "$p" 2>/dev/null
      done
    fi ) &
  WATCH=$!
fi
# workspace-write: the harness's own sandbox keeps writes inside the run's work folder (plus the test deps and /tmp);
# approval "never": no question is ever asked. LAB_DSH_MODE=danger-full-access is the fallback if the sandbox cannot
# start inside the jail (decided by the smoke test, recorded in the session's ledger entry).
EV=$R/out/dsh-events.jsonl
# Decision 28: every event line gets the time it arrived ("ts", seconds since the epoch, put first in the object), so
# a step can be timed: how long the model wrote, how long a tool ran. The line is otherwise untouched.
stamp() { python3 -u -c '
import sys, time
for line in sys.stdin:
    sys.stdout.write(("{\"ts\":%.2f," % time.time() + line[1:]) if line.startswith("{") else line); sys.stdout.flush()'; }
LAST=0
run() {   # run SECONDS [dsh args...]: one headless run, task on stdin, events appended; returns the harness exit code
  LAST=$(wc -l < "$EV" 2>/dev/null || echo 0)   # S27 prep: bad_call reads only the events of the latest run
  timeout "$1" dsh headless --json --permission-mode "${LAB_DSH_MODE:-workspace-write}" --approval-policy never \
    --add-dir "$B/deps" --add-dir /tmp "${@:2}" - 2>> "$R/out/builder.stderr" | stamp >> "$EV"
  return "${PIPESTATUS[0]}"
}
# "Has this session changed a repo file?" Decision 27: asked of the work tree, not only of the edit tool, so a change
# made through the shell counts and a session is not stopped for it. SNAP0 is the tree as the session found it.
snap() { for n in $REPO_NAMES; do git -C "$WORK/$n" status --porcelain; git -C "$WORK/$n" diff HEAD; done 2>/dev/null | sha1sum | cut -d" " -f1; }
SNAP0=$(snap)
edited() { [ "$(snap)" != "$SNAP0" ] || grep -qE "\"tool\": ?\"(edit|write)\".*$REPOS_RE" "$EV" 2>/dev/null; }   # S20: one grep (pipefail + grep -q, see the first-edit watcher)
# Reads so far: the read, grep and glob tools, and (decision 27) shell commands that only look: S10's stalled retry
# read with sed and grep inside bash 31 times and the count never saw it.
reads() { python3 - "$EV" <<'PY'
import json, re, sys
n = 0
look = re.compile(r"\b(sed -n|cat|head|tail|grep|rg|awk|less|ls|find|wc|nl)\b")
write = re.compile(r"run-tests|pytest|sed -i|>>?\s*[\w./]|\btee\b|git (apply|checkout|stash|commit|add)|\b(mv|cp|rm|mkdir|touch|chmod)\b")
try:
    for line in open(sys.argv[1], errors="replace"):
        try: e = json.loads(line)
        except ValueError: continue
        if e.get("type") != "tool_call": continue
        if e.get("tool") in ("read", "grep", "glob"): n += 1
        elif e.get("tool") == "bash":
            c = str((e.get("input") or {}).get("command", ""))
            if look.search(c) and not write.search(c): n += 1
except OSError:
    pass
print(n)
PY
}
kill_session() {          # this session's processes only: same work folder
  for p in $(pgrep -u "$(id -u)" -f "dsh headless"); do
    [ "$(readlink /proc/$p/cwd 2>/dev/null || lsof -a -p $p -d cwd -Fn 2>/dev/null | sed -n 's/^n//p')" = "$WORK" ] && kill -TERM "$p" 2>/dev/null
  done
}
# The nudges. A session that is not getting anywhere is interrupted and the same session is resumed (--session-id)
# with one instruction. Two kinds, each at most once per session:
#   start (decisions 25, 27): no change to a repo file after RB look-only calls, or after NS seconds.
#   stall (decision 28): the work tree has not changed for ST output tokens, after a first change. S11's retry edited in
#         90 seconds, then wrote about 44,000 tokens choosing between two designs before it edited again.
RB=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('read_budget') or 0)")
NS=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('nudge_s') or 0)")
ST=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('stall_tokens') or 0)")
# S20 (Josh 11-20: "they should still be added towards the overall software factory build"): a third kind, once,
#   time: WS seconds into a T-second budget the session is told to wrap up. If it still runs out of time, it is resumed
#   once for GS seconds and asked only for its answer (the grace turn, after the loop). S19's reviewer ran its 12
#   minutes out and every finding it had was lost.
WS=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('warn_s') or 0)")
GS=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('grace_s') or 0)")
ROLE=$(python3 -c "import json;print(json.load(open('$R/meta.json')).get('role') or 'build')")
RG=$B/tools/repeat-guard.py
sid() { python3 -c "
import json
s=''
for l in open('$EV'):
    try: e=json.loads(l)
    except ValueError: continue
    if e.get('type')=='session': s=e['sessionId']
print(s)" 2>/dev/null; }
out_tokens() { python3 - "$EV" <<'PY'
import json, sys
n = 0
try:
    for line in open(sys.argv[1], errors="replace"):
        try: e = json.loads(line)
        except ValueError: continue
        if e.get("type") == "status" and e.get("phase") == "step_end": n += (e.get("usage") or {}).get("outputTokens") or 0
except OSError:
    pass
print(n)
PY
}
: > "$EV"
if [ "$RB" -gt 0 ] || [ "$NS" -gt 0 ] || [ "$ST" -gt 0 ] || [ "$WS" -gt 0 ]; then
  ( started=0; stalled=0; warned=0; last=$SNAP0; mark=0; looped=0; lcall=0
    while sleep 5; do
      [ -f "$R/out/ended" ] && exit 0
      [ -f "$R/out/nudge.pending" ] && continue                      # one is being delivered
      el=$(( $(date +%s) - ${START%.*} )); cur=$(snap); why=""; kind=""
      # S24 prep: a fourth kind, loop. S23 part b ran the same two shell steps in turn (add debug prints / remove
      # them) 43 times in its last 51 calls; every one changed the tree, so no check above could see it. The same
      # shell step 6 times in the last 20 calls (pod/repeat-guard.py) -> one nudge naming it; 6 times again in the
      # calls after that nudge -> the session is stopped and its work so far collected.
      lw=""; [ -f "$RG" ] && [ "$ROLE" != review ] && lw=$(python3 "$RG" "$EV" --plain --after "$lcall" 2>/dev/null)
      if [ -n "$lw" ] && [ "$looped" = 1 ]; then
        echo "{\"reason\": \"repeat loop went on after its nudge: ${lw#*|}\", \"at\": $(date +%s), \"after_s\": $el}" > "$R/out/stopped.json"
        cp "$R/out/stopped.json" "$R/out/loop.json"; kill_session; exit 0
      elif [ -n "$lw" ]; then
        looped=1; lcall=${lw%%|*}; why="the same shell step ${lw#*|} (times|step) in the last 20 calls"; kind=loop; n=$(reads)
      elif [ "$WS" -gt 0 ] && [ "$warned" = 0 ] && [ "$el" -ge "$WS" ]; then
        why="$el s of $T s used"; kind=time; warned=1; n=$(reads)
      elif [ "$cur" = "$SNAP0" ] && [ "$started" = 0 ]; then
        n=$(reads)
        [ "$RB" -gt 0 ] && [ "${n:-0}" -ge "$RB" ] && why="$n reads and no edit"
        [ -z "$why" ] && [ "$NS" -gt 0 ] && [ "$el" -ge "$NS" ] && why="no edit after $el s ($n reads)"
        [ -n "$why" ] && { kind=start; started=1; }
      elif [ "$cur" != "$SNAP0" ]; then
        started=1; o=$(out_tokens)
        if [ "$cur" != "$last" ]; then last=$cur; mark=$o
        elif [ "$ST" -gt 0 ] && [ "$stalled" = 0 ] && [ $(( o - mark )) -ge "$ST" ]; then
          why="$(( o - mark )) output tokens since the last change to a file"; kind=stall; stalled=1; n=$(reads)
        fi
      fi
      if [ -n "$why" ]; then
        J="{\"kind\": \"$kind\", \"reason\": \"$why\", \"reads\": ${n:-0}, \"budget\": $RB, \"nudge_s\": $NS, \"stall_tokens\": $ST, \"warn_s\": $WS, \"at\": $(date +%s), \"after_s\": $el}"
        echo "$J" >> "$R/out/nudges.jsonl"; [ "$kind" = start ] && echo "$J" > "$R/out/nudge.json"
        echo "$J" > "$R/out/nudge.pending"; kill_session
      fi
    done ) &
  NUDGE=$!
fi
if [ -n "$RS" ]; then run "$T" --session-id "$RS" < "$R/prompt.md"; else run "$T" < "$R/prompt.md"; fi
RC=$?
K=0
nudge_once() {
  K=$((K+1)); KIND=$(python3 -c "import json;print(json.load(open('$R/out/nudge.pending'))['kind'])")
  MIN=$(python3 -c "import json;print(round(json.load(open('$R/out/nudge.pending'))['after_s']/60))")
  NREADS=$(python3 -c "import json;print(json.load(open('$R/out/nudge.pending'))['reads'])")
  SID=$(sid)
  FIRST=$(python3 -c "
import re
m=re.search(r'Files you own.*?\n((?:\s*-.*\n)+)', open('$R/prompt.md').read(), re.S)
fs=[l.strip('- \n') for l in (m.group(1).splitlines() if m else [])]
src=[f for f in fs if '/tests/' not in f]
print((src or fs or ['the first file your task changes'])[0])")
  LEFTMIN=$(( ( T - ( $(date +%s) - ${START%.*} ) ) / 60 ))
  # S48: a start or stall nudge that cut an answer short hands its thinking back through the tap (see cut_thinking).
  PREFILL=0
  if { [ "$KIND" = start ] || [ "$KIND" = stall ]; } && sleep 1 && cut_thinking "$R/out/partial-$K.txt"; then
    python3 - "$R/out/partial-$K.txt" "$TAP/prefill.json" <<'PY2' && PREFILL=1
import json, os, sys
thinking = open(sys.argv[1], errors="replace").read()
line = "I have planned enough. I will carry out that plan now, starting with the next edit."
tmp = sys.argv[2] + ".tmp"
json.dump({"reasoning": thinking, "content": line}, open(tmp, "w"))
os.replace(tmp, sys.argv[2])
PY2
  fi
  if [ "$KIND" = time ] && [ "$ROLE" = review ]; then cat > "$R/out/nudge-$K.md" <<NUDGE
You have used $MIN of your $(( T / 60 )) minutes; about $LEFTMIN are left, and when they run out the session ends.

Do this now:
1. Write every finding you have so far to \`$WORK/REVIEW_FINDINGS.json\`, in the format the task gave, before anything else. A finding not in that file when time runs out is lost.
2. Then finish only the check you are in the middle of; start no new area. Add to the file as you go.
3. End with your final answer in the format the task asked for.
NUDGE
  elif [ "$KIND" = time ]; then cat > "$R/out/nudge-$K.md" <<NUDGE
You have used $MIN of your $(( T / 60 )) minutes; about $LEFTMIN are left, and when they run out the session ends. Your work so far is kept either way.

Wrap up now:
1. Start nothing new. Finish the edit you are on.
2. Run the tests for the files you touched with run-tests and fix what fails, if it is quick.
3. Write the report: five lines that each start with the field name and a colon (STATUS: ..., CHANGED: ..., TESTS: ..., ACCEPTANCE: ..., BLOCKERS: ...). Name anything unfinished under BLOCKERS.
NUDGE
  elif [ "$KIND" = loop ]; then cat > "$R/out/nudge-$K.md" <<NUDGE
You are going round in a circle: you have run the same shell step again and again (your last calls repeat each other), and each round leaves the files where the round before left them.

Stop and do this instead, once:
1. Take out any debug output you added (print lines, probe copies of files). Do that one time and do not add it back.
2. Read the one failing assertion and the few lines of code it exercises, once. Say in one line which of the two is wrong: the test's expectation or the code.
3. Make that one fix. Run that one test. If it still fails after two more tries, leave it, name the test and what you saw under BLOCKERS, and carry on with the rest of your task.

Do not repeat a step you have already run more than once. End with the same report as before: five lines that each start with the field name and a colon (STATUS: ..., CHANGED: ..., TESTS: ..., ACCEPTANCE: ..., BLOCKERS: ...).
NUDGE
  elif [ "$PREFILL" = 1 ]; then cat > "$R/out/nudge-$K.md" <<NUDGE
You have been planning for a long time without changing a file. Stop planning: carry out the plan you were working out, starting with the next edit, now (the first file you own is \`$FIRST\`). Then work one file at a time: edit it, run that file's tests with run-tests, fix what fails. End with the same report as before: five lines that each start with the field name and a colon (STATUS: ..., CHANGED: ..., TESTS: ..., ACCEPTANCE: ..., BLOCKERS: ...).
NUDGE
  elif [ "$KIND" = start ]; then cat > "$R/out/nudge-$K.md" <<NUDGE
You have been working for $MIN minutes, have looked at files $NREADS times, and have not changed a file. That is enough reading and enough planning: you have what you need.

Do this now, in this order:
1. Make your first edit now, in \`$FIRST\`, with what you already know. Do not open any file again before that edit, through a tool or through the shell, and do not write out a plan first: the next thing you produce is the edit.
2. Then work one file at a time: edit it, run that file's tests with run-tests, fix what fails.
3. Read a file again only when a test failure or an edit error tells you which lines you need, and read only those lines.

A change that is nearly right and tested beats a perfect plan with nothing written. Carry on with the task and end with the same report as before: five lines that each start with the field name and a colon (STATUS: ..., CHANGED: ..., TESTS: ..., ACCEPTANCE: ..., BLOCKERS: ...).
NUDGE
  else cat > "$R/out/nudge-$K.md" <<NUDGE
You have written a great deal since you last changed a file, and no file has changed in that time. You are weighing options instead of building.

Decide now and do not reopen the decision:
1. If you are choosing between designs, take the one that changes the least: no new table, no new column, no new file, reuse what the code already records. If the task text names an approach, take that one exactly.
2. Make the next edit now. The next thing you produce is an edit, not a plan and not another read.
3. Then run the tests for the files you touched, fix what fails, and finish.

If the work is in fact done, write the report now. It is five lines that each start with the field name and a colon (STATUS: ..., CHANGED: ..., TESTS: ..., ACCEPTANCE: ..., BLOCKERS: ...), with no headings and no bold.
NUDGE
  fi
  rm -f "$R/out/nudge.pending"
  LINES=$(wc -l < "$EV")
  LEFT=$(( T - ( $(date +%s) - ${START%.*} ) )); [ "$LEFT" -lt 60 ] && LEFT=60
  run "$LEFT" --session-id "$SID" < "$R/out/nudge-$K.md"
  RC=$?
  rm -f "$TAP/prefill.json"                 # used by that resume's first request, or not at all: never by a later one
  if [ $(( $(wc -l < "$EV") - LINES )) -lt 3 ] && [ ! -f "$R/out/stopped.json" ] && [ "$KIND" = start ]; then      # the resume did not take: start again with the nudge up front
    echo "resume of $SID failed (rc $RC); fresh session with the nudge" >> "$R/out/builder.stderr"
    LEFT=$(( T - ( $(date +%s) - ${START%.*} ) )); [ "$LEFT" -lt 60 ] && LEFT=60
    { cat "$R/prompt.md"; printf '\n\n## Start writing early\n\nA first session on this task looked at files %s times and never changed one. Read at most ten files, then make your first edit. Work one file at a time: edit, test, fix.\n' "$NREADS"; } > "$R/out/prompt-fresh.md"
    run "$LEFT" < "$R/out/prompt-fresh.md"; RC=$?
    [ -f "$R/out/nudge.json" ] && python3 -c "import json;d=json.load(open('$R/out/nudge.json'));d['resumed']=False;json.dump(d,open('$R/out/nudge.json','w'))"
  elif [ "$KIND" = start ] && [ -f "$R/out/nudge.json" ]; then
    python3 -c "import json;d=json.load(open('$R/out/nudge.json'));d['resumed']=True;json.dump(d,open('$R/out/nudge.json','w'))"
  fi
}
# S21: a malformed tool call is recoverable. dsh ends the turn when the model's tool-call arguments are not valid JSON
# (S20 repair-2: 'Tool call "bash": Unterminated string in JSON', a heredoc with nested quotes). The parse fails before
# the tool runs, so nothing was executed and resuming cannot replay an action. Resume the same session, up to twice,
# with the time left, and ask it to resend the call in a simpler form. Recorded in out/json-resumes.jsonl.
bad_call() { python3 - "$EV" "${LAST:-0}" <<'PY'
import json, sys
last = None
for i, l in enumerate(open(sys.argv[1], errors="replace")):
    if i < int(sys.argv[2]): continue          # S27 prep: only the latest run's events (see the note above the loop)
    try: e = json.loads(l)
    except ValueError: continue
    if e.get("type") == "final": last = e
m = (((last or {}).get("reason") or {}).get("error") or {}).get("message") or ""
k = ((last or {}).get("reason") or {}).get("kind")
print("json" if k == "error" and m.startswith("Tool call") and "JSON" in m else "maxtok" if k == "max-tokens" else "no")
PY
}
# S24 prep: a step cut at the output cap is recoverable the same way. S23 part a wrote 32,000 tokens in one step (six
# minutes), the harness threw the step away and ended the session ("max-tokens") with one of its two files untouched.
# The same session is resumed, up to twice between the two kinds, and told to work in small pieces. The cap itself is
# LAB_DSH_MAX_OUT in session-up.sh (32000 unless set): lower it and a runaway costs less before this fires.
# S27 prep: one loop for both kinds of resume. S26's retry showed what two loops in a row do. The stall watcher
# interrupted the session during a malformed-call resume; the nudge loop had already been passed, so the nudge was never
# delivered; bad_call then read the session's OLD "final" event (it read the whole file) and sent "your call was not
# valid JSON" a second time; that used the last of two allowed resumes and the session ended with 1,136 s of 1,500 left.
# Now: after every run, a pending nudge is delivered first (at most 3); otherwise the latest run's own ending decides.
# A cut or malformed step is resumed up to LAB_JSON_RESUMES times (6) while a minute of clock is left, and if a resume
# does not take (under 3 events), one fresh session is started in the same work folder with the task and a note.
J=0; FRESH=0; JMAX=${LAB_JSON_RESUMES:-6}
while [ "$RC" != 124 ] && [ ! -f "$R/out/stopped.json" ]; do
  if [ -f "$R/out/nudge.pending" ]; then
    if [ "$K" -ge 3 ]; then rm -f "$R/out/nudge.pending"; break; fi
    nudge_once; continue
  fi
  WHY=$(bad_call); [ "$WHY" = no ] && break
  [ "$J" -ge "$JMAX" ] && break
  J=$((J+1)); SID=$(sid)
  LEFT=$(( T - ( $(date +%s) - ${START%.*} ) ))
  { [ "$LEFT" -lt 60 ] || [ -z "$SID" ]; } && break
  if [ "$WHY" = maxtok ]; then cat > "$R/out/json-resume-$J.md" <<'JR'
Your last step was cut off: it ran to the output limit before it finished, so it was thrown away. No tool ran and no file changed in that step.

Do the same work again in small pieces. One edit or one new function per step. A new file goes in with a first write of at most about 150 lines and then edits that add to it. Do not write out a whole file, a long plan or a long explanation in one step. Carry on with the task from where you were.
JR
  else cat > "$R/out/json-resume-$J.md" <<'JR'
Your last tool call was not sent: its arguments were cut off before the end, so the tool did not run and nothing changed.

Send it again, shorter. Do not put a multi-line script inside a shell command: write the script to a file with the write tool, then run that file. Keep each command on one line. Then carry on with the task from where you were.
JR
  fi
  LINES=$(wc -l < "$EV")
  run "$LEFT" --session-id "$SID" < "$R/out/json-resume-$J.md"; RC=$?
  NEW=$(( $(wc -l < "$EV") - LINES ))
  echo "{\"n\": $J, \"why\": \"$WHY\", \"rc\": $RC, \"left_s\": $LEFT, \"events\": $NEW, \"at\": $(date +%s)}" >> "$R/out/json-resumes.jsonl"
  if [ "$NEW" -lt 3 ] && [ "$FRESH" = 0 ] && [ "$RC" != 124 ] && [ ! -f "$R/out/stopped.json" ] && [ ! -f "$R/out/nudge.pending" ]; then
    FRESH=1; LEFT=$(( T - ( $(date +%s) - ${START%.*} ) )); [ "$LEFT" -lt 120 ] && break
    { cat "$R/prompt.md"; printf '\n\n## You are picking this task up part-way\n\nAn earlier session worked on this task in this same folder and stopped. Whatever it changed is still here: run `git status` and `git diff` once to see it, keep what is right, and carry on from there. Do not start again from nothing. Keep shell commands short and on one line; write a script to a file before you run it.\n'; } > "$R/out/prompt-restart.md"
    run "$LEFT" < "$R/out/prompt-restart.md"; RC=$?
    echo "{\"n\": $J, \"why\": \"fresh session after a resume that did not take\", \"rc\": $RC, \"left_s\": $LEFT, \"events\": $(( $(wc -l < "$EV") - LAST )), \"at\": $(date +%s)}" >> "$R/out/json-resumes.jsonl"
  fi
done
touch "$R/out/ended"; [ -n "${NUDGE:-}" ] && kill $NUDGE 2>/dev/null
[ -n "${WATCH:-}" ] && kill $WATCH 2>/dev/null
# (S20 fix: RC used to be re-read here, after the kill above, so it held the kill's status, never 124: done.json's
# rc/timed_out and this stopped.json line never saw a timeout.)
if [ "$RC" = 124 ] && [ ! -f "$R/out/stopped.json" ]; then
  GNOTE=""
  SID=$(sid)
  if [ "$GS" -gt 0 ] && [ -n "$SID" ]; then          # S20: the grace turn
    if [ "$ROLE" = review ]; then
      printf 'Time is up. Do not call any tool. Write your final answer now: every finding you have, in the format the task asked for. Findings you do not write now are lost.\n' > "$R/out/grace.md"
    else
      printf 'Time is up. Do not call any tool and do not edit anything; your changes so far are kept. Write the report now: five lines that each start with the field name and a colon (STATUS: ..., CHANGED: ..., TESTS: ..., ACCEPTANCE: ..., BLOCKERS: ...). Name anything unfinished under BLOCKERS.\n' > "$R/out/grace.md"
    fi
    G0=$(date +%s); LINES=$(wc -l < "$EV")
    run "$GS" --session-id "$SID" < "$R/out/grace.md"; GRC=$?
    echo "{\"rc\": $GRC, \"s\": $(( $(date +%s) - G0 )), \"grace_s\": $GS, \"events\": $(( $(wc -l < "$EV") - LINES ))}" > "$R/out/grace.json"
    GNOTE="; grace turn rc $GRC"
  fi
  echo "{\"reason\": \"build over ${T} s$GNOTE\", \"at\": $(date +%s)}" > "$R/out/stopped.json"
fi
END=$(date +%s.%N)
collect_change "$R/meta.json" "$WORK" "$R/out"   # delta.diff: what this session changed; differs only for a resumed one
cp "$WORK/REVIEW_FINDINGS.json" "$R/out/" 2>/dev/null || true   # S19: the reviewer saves findings as it goes
dsh --version > "$R/out/dsh-version.txt" 2>&1
cp -r "$DSH_HOME/sessions" "$R/out/dsh-sessions" 2>/dev/null
python3 - "$R" "$RC" "$START" "$END" <<'PY'
import json, sys
r, rc, s, e = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
final, steps, out_tok, in_tok, calls, errs = None, 0, 0, 0, 0, 0
try:
    for l in open(f"{r}/out/dsh-events.jsonl"):
        try: ev = json.loads(l)
        except ValueError: continue
        t = ev.get("type")
        if t == "final": final = ev
        elif t == "tool_call": calls += 1
        elif t == "tool_result" and ev.get("status") == "error": errs += 1
        elif t == "status" and ev.get("phase") == "step_end":
            steps += 1; u = ev.get("usage") or {}
            out_tok += u.get("outputTokens") or 0; in_tok = max(in_tok, u.get("inputTokens") or 0)
except OSError:
    pass
reason = ((final or {}).get("reason") or {}).get("kind")
with open(f"{r}/out/builder.jsonl", "w") as f:          # the two lines lab.py reads; type "lab" keeps the span builder off it
    f.write(json.dumps({"type": "lab", "subtype": "init", "harness": "dsh", "model": "qwen3.8-27b"}) + "\n")
    if final is not None or rc == 0:
        f.write(json.dumps({"type": "result", "subtype": "success", "harness": "dsh", "is_error": (reason != "completed") if final is not None else rc != 0,   # the harness's own word beats the exit code (C-3)
                            "terminal_reason": reason, "num_turns": steps, "result": (final or {}).get("text") or "",
                            "usage": {"output_tokens": out_tok, "peak_input_tokens": in_tok}, "tool_calls": calls, "tool_errors": errs}) + "\n")
json.dump({"rc": rc, "timed_out": rc == 124 and reason != "completed", "final_reason": reason, "start": s, "end": e, "s": round(e - s, 1), "harness": "dsh"}, open(f"{r}/out/done.json", "w"))
PY
