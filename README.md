# open-weight-factory

A software factory where the builder is an open-weight model. A frontier model (Claude Opus) splits a ticket into
parts and gives the final verdict; an open-weight model (Qwen 3.8 27B) on a GPU rented by the hour writes the
code, several parts at the same time. This is the harness that runs it, with two recorded rounds you can replay: one that failed and one that passed.

It was built in November and December 2026 to find out whether such a factory reaches the same verdict as one
that uses a frontier model for everything, and what it costs. The private work it ran on is not here: the tickets,
the code and the fifty sessions of records stay private. The harness is the real one, and
[what it found](docs/results.md) is written up with the figures.

## What one round does

```
plan (Opus, once per ticket)
  └─ build      the plan's parts, at the same time, on the rented GPU        open-weight
  └─ check      join the parts; run the test suite; one repair if red        open-weight
  └─ review     one reviewer per part; findings checked mechanically; one fix open-weight
  └─ verdict    the ticket, the change, and holdout checks no builder saw    Opus
  └─ retry      once, if sent back; then a second verdict                    open-weight, Opus
  └─ PASS or FAIL
```

The builder runs fenced off from the internet (Landlock and seccomp), with a read budget, a time budget and a
nudge when it stalls. Every stage writes a record; a saved round can be run again from its records alone.
More: [how it works](docs/how-it-works.md), [the decisions it grew from](docs/decisions.md).

## Replay the two recorded rounds in 30 seconds

You need Python 3.10 or newer and `git`. No accounts, no GPU, no network.

```
git clone https://github.com/Joshbazz/open-weight-factory
cd open-weight-factory/harness
python3 -m openfactory replay DEMO-001 1
python3 -m openfactory replay DEMO-001 2
```

Each prints one JSON object:

```
{"ticket": "DEMO-001", "replayed": "FAIL: needs a person (draft PR)", "saved": "FAIL: needs a person (draft PR)", "same": true, ...}
{"ticket": "DEMO-001", "replayed": "PASS: ready to merge", "saved": "PASS: ready to merge", "same": true, ...}
```

Those are the two rounds of 2026-12-15 run again through the same code, stage by stage, with the pod, the test
suite and the judge answering from the record. `same` says the replay ended the way the real round did.

Both rounds are the same ticket: reservations for a small library app, 11 acceptance criteria, 12 holdout checks.

**Round 1 failed.** Three parts were built at once in 8.3 minutes, the suite was green without a repair, all 12
holdout checks passed, and the open-weight reviewers found nothing. Opus sent the change back twice: first for
tests written against stand-ins, then for a real defect (a member's reservations come back in a different order
after a save and load).

**Round 2 passed,** 21 minutes from start to verdict. One thing changed: the planner was asked again, and this
time kept the two files that depend on each other in one part. The open-weight reviewers caught round 1's defect
themselves and it was fixed, with a failing test first, before the judge saw the change. Opus sent it back once,
for one test file still using a stand-in, and passed it after the retry.

Both are kept because the pair is the honest picture: the same reviewers that caught the defect in round 2 had
missed it in round 1. The full account is at the end of [the results](docs/results.md). The records are in
[`runs/records/DEMO/`](runs/records/DEMO/) and [`runs/records/DEMO2/`](runs/records/DEMO2/): each part's prompt
and report, every change, both verdicts with the judge's notes, the timeline, the pod's logs.

**Or let your agent drive.** Open Claude Code, or any coding agent, in the cloned folder and ask it to walk you
through the two rounds. [`AGENTS.md`](AGENTS.md) tells it which commands are free, where each round's records
are, and that it must not rent a GPU without telling you the price and getting your go.

To run the harness's own tests (about 30 seconds, also offline): `pip install pytest`, then
`python3 check.py full`.

## Run a round for real

You need a Runpod account (`runpodctl`, with your ssh key registered) and Claude Code (`claude`, logged in). The
round that passed cost **$1.20 of GPU** (26.7 minutes of an RTX PRO 6000 96 GB at $2.69 an hour, setup included)
and **$1.05 of Claude** for two verdicts, after $0.26 for the plan. The commands, in order, with what each costs:
[RUNBOOK.md](RUNBOOK.md).

The harness is careful with a rented machine because it has been burnt: it will not rent above the price you
state, on battery, or while another machine bills, and the machine stops itself after 15 minutes without a
heartbeat from your laptop.

## What the experiments found

- A 97-minute build became a 15-minute one on the same ticket, and round start to final verdict went to 27.8
  minutes against the all-frontier factory's 54.
- Cost on that ticket came out level with the all-frontier baseline ($4.18 against $4.26), not below it. Filling
  one GPU with several tickets brought GPU cost to $0.57 to $0.95 a round; the judge is then the larger cost.
- Correctness is the gap. Over the last recorded sessions 28 of 47 rounds ended in a pass inside the time limit.
  What fails is rarely a stalled build or a red suite: it is a requirement read almost exactly.

Each figure, the session it came from, and what did not work: [docs/results.md](docs/results.md).

## Under the hood

The short form of what the month taught. The headline figures have their sessions in
[the results](docs/results.md) and the reasons are in [the decisions](docs/decisions.md); the finer figures here
come from the session log of the private work, which is not in this repo.

**Ports and adapters.** The round (build, check, review, verdict, retry) is plain Python that has never heard of
a rented machine, a model server or Claude. Everything it needs from outside is a port in
[`ports.py`](harness/openfactory/ports.py); the code that does the job is an adapter; one file,
[`bootstrap.py`](harness/openfactory/bootstrap.py), plugs them together, and a test fails if the middle reaches
outside. The model server, the agent program, the model, the judge and the checker have each been swapped this
way. Replay is the same round with adapters that answer from a saved round's records.

**The model server.** llama.cpp could not share the GPU: two builders each ran at about a seventh of one
builder's speed. vLLM (one pinned version) runs three builders each as fast as one alone. It serves Qwen's own
FP8 weights with 262,144 tokens of context, twelve slots and prefix caching; in a build about 90% of what is
sent is read from the cache. A second engine was quicker on short prompts and slower on build-sized ones (28
tokens a second against 68), so engines are compared by playing recorded build sessions back through them.

**Token drafting.** Qwen's multi-token prediction head, drafting three tokens a step, took one builder from 29.6
to 48.9 tokens a second. Five tokens was no faster: the fifth was right 6% to 17% of the time.

**The builder's agent program.** The builder runs in the DeepSeek Harness inside a wrapper of guards, each one
there because of something a session showed:

- a read budget: 45 reads and searches without an edit brings one nudge to edit now (reads through the shell count);
- a nudge after 10 minutes without a change, and one more after 20,000 tokens written with nothing changed;
- deadlines that end a session and still collect its work;
- a refusal to run the whole test suite, enforced in the test runner;
- the real context size passed to the program, so it stops summarising its conversation at 62,000 tokens;
- the model's interrupted thinking handed back to it after a nudge, so the next thing it writes is the edit.

**Watching sessions.** Every step and tool call is an event with a time. One status command gives, per builder:
steps, tokens, reads, edits, test runs, thinking, tokens before the first edit and which nudges fired. A healthy
builder edits within 13,000 to 28,000 tokens and 6 to 37 reads.

**Profiling the GPU.** The pod records GPU load, memory, power and temperature, CPU load and the server's own
counters every five seconds. That showed the GPU idle for 41% of a round while the laptop ran tests and waited
on the judge; moving the tests onto the pod and reusing free slots brought it to 14%. GPU utilisation reads 100%
with one builder or twelve, so power draw and tokens per second are the gauges to watch. One builder alone
writes 76 tokens a second; eight write 56 to 70 each and about 500 together, so the GPU pays for itself only
when it is full. A queue that starts the next round as slots free up took slots in use from 1.15 of 8 to 5.9 of 8.

**Feeding sessions back in.** Every round keeps everything: prompts, session files, test reports, the judge's
transcripts, the timeline and the pod's readings. Those records are where the changes came from. The 97-minute
build became a 15-minute one after a session showed a builder that made no edit until minute 50, and the planner
was changed to say where each change goes.

**What did not work.** Having the same builders do the retry; a second retry; the open-weight reviewers as the
safety net (none or one of four known defects found); more stages before the first verdict; a list of past
mistakes given to the builder (3 of 6 passed with it, 5 of 6 without, with a stricter judge instruction changed
in the same arm).

## How the repo is laid out

```
README.md, RUNBOOK.md        what this is; every command, in order, with what each costs
AGENTS.md, CLAUDE.md         what a coding agent opened here is told
docs/
  how-it-works.md            the round, stage by stage, and how the code is arranged
  results.md                 every figure, with the session it came from
  decisions.md               the decisions, in the order they were made
harness/
  openfactory/               the program: python3 -m openfactory <command>
    domain/                  plain rules and data: plans, findings, failures, charts
    application/             the round and its stages: plan, build, check, review, judge, retry, replay
    ports.py                 what the round needs from outside
    adapters/inbound/        the command line
    adapters/outbound/       Runpod, ssh, git, vLLM, the agent program, the Claude planner and judge, replay
    bootstrap.py             which adapter is plugged into which port
  pod/                       what runs on the rented machine: install and serve vLLM, the fence, the
                             agent wrapper, the guards, the samplers, the self-stop
  prompts/                   every prompt: planner, builder, reviewer, repair, retry, verifier
  versions/                  one file per setup that was run; v11 and v12 run here
  models/, machines/         the facts about each model and each GPU
  kit/                       a small stand-in for the production factory's checker and judge prompt
  samples/bookshelf/         the sample app the demo ticket changes
  tests/                     the harness's own tests, by layer, with the import rule under architecture/
  check.py                   runs them
tickets/DEMO-001/            the demo ticket: its text, its plans, its holdout checks
runs/records/DEMO, DEMO2/    the two recorded rounds, complete
```

## What is and is not here

| Here | Not here |
|---|---|
| The harness: the round, its stages, the pod scripts, the prompts, every model and version file | The production factory it was compared with |
| `harness/kit/`: a small stand-in for the production factory's checker and judge prompt, written for this release | The tickets, code and records of the private work |
| A sample app and ticket written for this release (`harness/samples/bookshelf`, `tickets/DEMO-001`) | The step that ran the private repo's CI jobs before the verdict |
| Two real recorded rounds, redacted ([what was changed](runs/records/DEMO/REDACTIONS.md)) | About 60 tests that replay private rounds |

Comments and tests still mention tickets as `T-<number>`: those are the private tickets, renamed. The earlier
version files (`harness/versions/`) are history and name steps that are not shipped; `qwen3.8-27b.v11` and `v12` are
the ones that run here.

## Limits

This is a reference release of a research harness, not a product. It has run on one provider (Runpod), one GPU
type, two open-weight models and macOS as the laptop. Issues and pull requests are not promised a reply.

MIT licence. Built by Josh Bazzano, with Claude Code.
