# podstat.py RUN [SERVER_LOG] [EVENTS_FILE]: each session's figures and the server's, as one JSON line.
#   SERVER_LOG    the inference engine's log (default /root/vllm.log). Throughput is read in vLLM's words, and in
#                 llama.cpp's when there are none of vLLM's. SGLang's are not known here: no log of a working SGLang
#                 server was kept. An engine whose words are not known gives an empty "server" block.
#   EVENTS_FILE   the agent program's own event log in a session's out/ folder (default dsh-events.jsonl; dsh's format
#                 is the one read). A session without one is counted from builder.jsonl, which every agent program
#                 writes: its turns and tokens, and not its reads, edits or tests. "counted" says which it was.
import glob, json, os, re, sys, time
pref = sys.argv[1]; rows = []
SERVER_LOG = sys.argv[2] if len(sys.argv) > 2 else "/root/vllm.log"
EVENTS = sys.argv[3] if len(sys.argv) > 3 else "dsh-events.jsonl"
look = re.compile(r"\b(sed -n|cat|head|tail|grep|rg|awk|less|ls|find|wc|nl)\b"); wr = re.compile(r"run-tests|pytest|sed -i|>>?\s*[\w./]|\btee\b|git (apply|checkout|stash|commit|add)|\b(mv|cp|rm|mkdir|touch|chmod)\b")
RUNS = os.environ.get("LAB_POD_RUNS", "/home/builder/runs")       # elsewhere only in this script's own test
for d in sorted(glob.glob(f"{RUNS}/{pref}-*/out")):
    f = d + "/" + EVENTS
    counted = os.path.exists(f)
    if not counted:
        f = next((d + "/" + n for n in ("agent.log", "done.json") if os.path.exists(d + "/" + n)), None)
        if f is None: continue           # no event log of this name: the times below are read off what the session left
    r = dict(part=d.split("/")[-2].replace(pref + "-", ""), steps=0, out=0, peak=0, last_in=0, reads=0, shell_reads=0, edits=0, tests=0, whole_suite=0, think_chars=0, big_step=0, first_edit_step=None, out_before_edit=None)
    g_s = t_s = x_s = 0.0; t0 = None; wrote = False; calls = {}
    for line in (open(f, errors="replace") if counted else ()):
        try: e = json.loads(line)
        except ValueError: continue
        t = e.get("type"); ts = e.get("ts")
        if ts is not None:
            if t == "status" and e.get("phase") == "step_start": t0, wrote = ts, False
            elif t == "tool_call":
                if t0 is not None and not wrote: g_s += ts - t0; wrote = True
                calls[e.get("callId")] = (ts, e.get("tool") == "bash" and "run-tests" in json.dumps(e.get("input")))
            elif t == "tool_result" and e.get("callId") in calls:
                c0, is_test = calls.pop(e["callId"]); t_s += ts - c0; x_s += (ts - c0) if is_test else 0
            elif t == "status" and e.get("phase") == "step_end" and t0 is not None:
                if not wrote: g_s += ts - t0
                t0 = None
        r.update(writing_s=round(g_s), tools_s=round(t_s), tests_s=round(x_s))
        if t == "status" and e.get("phase") == "step_end":
            u = e.get("usage") or {}; o = u.get("outputTokens") or 0
            r["steps"] += 1; r["out"] += o; r["big_step"] = max(r["big_step"], o)
            r["peak"] = max(r["peak"], u.get("totalTokens") or 0); r["last_in"] = u.get("inputTokens") or 0
        elif t == "thinking": r["think_chars"] += len(e.get("text", ""))
        elif t == "tool_call":
            tool = e.get("tool"); c = str((e.get("input") or {}).get("command", ""))
            if tool in ("read", "grep", "glob"): r["reads"] += 1
            elif tool in ("edit", "write"):
                r["edits"] += 1
                if r["first_edit_step"] is None: r["first_edit_step"] = r["steps"] + 1; r["out_before_edit"] = r["out"]
            elif tool == "bash":
                if "run-tests" in c:
                    r["tests"] += 1
                    # S25: only a real whole-suite run counts: run-tests as the command word of some part of the line, with no
                    # `--` target. `command -v run-tests`, `head .../run-tests` and `run-tests --help` were counted (S23, S24, S25).
                    r["whole_suite"] += any(re.match(r"\s*(?:\w+=\S+\s+)*(?:\S*/)?run-tests\b", q) and " -- " not in q and not re.search(r"\s(--help|-h)(\s|$)", q + " ")
                                            for q in re.split(r"&&|;|\|\||\n", c))
                elif look.search(c) and not wr.search(c): r["shell_reads"] += 1
    done = json.load(open(d + "/done.json")) if os.path.exists(d + "/done.json") else None
    start = os.path.getctime(d + "/agent.log") if os.path.exists(d + "/agent.log") else os.path.getmtime(f)
    r["elapsed_s"] = round(done["s"] if done else time.time() - start)
    r["state"] = ("stopped: " + json.load(open(d + "/stopped.json"))["reason"]) if os.path.exists(d + "/stopped.json") else (done.get("final_reason") or "ended") if done else "running"
    r["idle_s"] = None if done else round(time.time() - os.path.getmtime(f))
    r["nudge"] = json.load(open(d + "/nudge.json")).get("reason") if os.path.exists(d + "/nudge.json") else None
    r["tok_s"] = round(r["out"] / max(r["elapsed_s"], 1), 1)
    r["tok_s_writing"] = round(r["out"] / r["writing_s"], 1) if r.get("writing_s") else None
    r["nudges"] = [json.loads(l).get("kind") + ": " + json.loads(l).get("reason") for l in open(d + "/nudges.jsonl")] if os.path.exists(d + "/nudges.jsonl") else []
    if not counted and os.path.exists(d + "/builder.jsonl"):
        # No event log of this agent program's: count what every program must write, the "result" line that closes each
        # turn of builder.jsonl (its turns, its output tokens, its largest prompt). Reads, edits and tests stay uncounted.
        for line in open(d + "/builder.jsonl", errors="replace"):
            try: e = json.loads(line)
            except ValueError: continue
            if isinstance(e, dict) and e.get("type") == "result":
                u = e.get("usage") or {}
                r["steps"] += e.get("num_turns") or 0; r["out"] += u.get("output_tokens") or u.get("outputTokens") or 0
                r["peak"] = max(r["peak"], u.get("peak_input_tokens") or u.get("input_tokens") or 0)
        r["tok_s"] = round(r["out"] / max(r["elapsed_s"], 1), 1)
    r["counted"] = "events" if counted else "builder.jsonl" if r["steps"] else "nothing"
    rows.append(r)
srv = {}
log = open(SERVER_LOG, errors="replace").read().splitlines()[-400:] if os.path.exists(SERVER_LOG) else []
for l in reversed(log):
    m = re.search(r"Avg prompt throughput: ([\d.]+) tokens/s, Avg generation throughput: ([\d.]+) tokens/s, Running: (\d+) reqs, Waiting: (\d+) reqs, GPU KV cache usage: ([\d.]+)%, Prefix cache hit rate: ([\d.]+)%", l)
    if m: srv.update(prompt_tok_s=float(m[1]), gen_tok_s=float(m[2]), running=int(m[3]), waiting=int(m[4]), kv_pct=float(m[5]), prefix_hit_pct=float(m[6])); break
for l in reversed(log):
    m = re.search(r"Mean acceptance length: ([\d.]+).*Per-position acceptance rate: ([\d., ]+), Avg Draft acceptance rate: ([\d.]+)%", l)
    if m: srv.update(accept_len=float(m[1]), accept_by_pos=m[2], draft_accept_pct=float(m[3])); break
gens = [float(m[1]) for l in log for m in [re.search(r"Avg generation throughput: ([\d.]+)", l)] if m][-30:]
srv["gen_tok_s_last_5min_avg"] = round(sum(gens) / max(len(gens), 1), 1)
if not gens:
    # llama.cpp's words (its server log, as S0 to S16 kept it): one "eval time" line per finished request.
    said = lambda what: [float(m[1]) for l in log for m in [re.search(what + r" eval time =.*?([\d.]+) tokens per second", l)] if m]
    out, prompt = said(r"\|\s+"), said("prompt")
    if out: srv.update(gen_tok_s=out[-1], gen_tok_s_last_5min_avg=round(sum(out[-30:]) / len(out[-30:]), 1))
    if prompt: srv.update(prompt_tok_s=prompt[-1])
print(json.dumps({"sessions": rows, "server": srv}))
