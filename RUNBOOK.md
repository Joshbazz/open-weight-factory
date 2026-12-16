# Running a round yourself

Everything below runs from `harness/`. Every command prints one JSON object; `python3 -m openfactory capabilities`
lists them all. A real round rents a GPU by the hour and asks Claude for the plan and the verdict: read the costs
first.

## What you need

| | |
|---|---|
| Python 3.10 or newer, `git`, `ssh` | on this machine. `pip install pytest` to run the harness's own tests |
| `runpodctl` | Runpod's command line, given your API key (`runpodctl config --apiKey ...`). The harness never reads the key. Your ssh public key must be registered with the account: the pod is reached as `root` over ssh |
| `claude` | Claude Code, logged in. The planner and the judge are sessions of it |

Folders the harness makes outside this repo: `~/open-weight-factory-work/runs` (rounds in progress) and
`~/open-weight-factory-work/bookshelf` (the sample repo, as a git repo). `LAB_RUNS` and `LAB_REPO` move them.

## Once

    python3 check.py fast                       # the harness's own checks: no pod, no Claude
    samples/make-repo.sh                        # the sample repo, as one commit: DEMO-001's base
    python3 -m openfactory profile DEMO-001
    python3 -m openfactory preflight DEMO-001 --plan demo2

The plans for DEMO-001 are kept in `../tickets/DEMO-001/plans/`: `demo2.json` is the one `qwen3.8-27b.v12` names
(`demo.json` is the first recorded round's). To have the planner make one of your own
(about $0.25 of Claude), the suite must have run on the base once, so a check comes first:

    python3 -m openfactory examine DEMO-001 base-check --ask check --diff /dev/null    # makes the base folder; see below
    python3 -m openfactory plan DEMO-001 mine

## A session

1. Laptop on power, lid open. `python3 -m openfactory machines` (what bills now) and
   `python3 -m openfactory quote-machine` (the live price and stock of `machines/rtx-pro-6000-96gb.json`).
2. Rent it at the price you just read. The command refuses above that price, with no stock, on battery, or while
   another machine bills. It returns when the machine answers over ssh, with its `id`, `ip` and `port`:

        python3 -m openfactory rent-machine demo --approved-usd-per-hour 2.69 --record MINE

3. Prepare the pod, run the round, collect what it left:

        python3 -m openfactory prepare-pod IP PORT DEMO-001 --version qwen3.8-27b.v12 --record MINE
        python3 -m openfactory round DEMO-001 3 --version qwen3.8-27b.v12 --record MINE
        python3 -m openfactory collect MINE DEMO-001 3

   While it runs, `python3 -m openfactory status MINE DEMO-001 3` gives both wall clocks, the stages finished and
   each session's steps, tokens, edits and tests.
4. Stop the machine and read back that nothing bills:

        python3 -m openfactory stop-machine ID --record MINE
        python3 -m openfactory machines

The machine also stops itself: `rent-machine` puts `pod/self-stop.sh` on it, and 15 minutes without a heartbeat
from this laptop (every command is one) makes it run the provider's stop command on itself.

## What a round leaves

In `~/open-weight-factory-work/runs/DEMO-001/D-3/out/`: `ready.json` (PASS or FAIL), `score*.json` (each verdict),
`gate*.json` (each check), `change*.diff`, `timeline.jsonl`, `env.json` (what decided how it ran), and under
`parts/` every session's packet and what it sent back. `collect` copies the round into `../runs/records/MINE/`.

## Replaying a round

    python3 -m openfactory replay DEMO-001 3

runs a saved round's stages again on this machine, with the pod, the suite and the judge answering from the
record. No GPU, no Claude, no network. It reads the round from `~/open-weight-factory-work/runs/DEMO-001/D-<n>`
when this machine ran it, and otherwise from the rounds that ship in `tests/fixtures/runs/DEMO-001/` (1 and 2,
the recorded rounds of 2026-12-15); the result's `from` says which. A machine that never ran
`samples/make-repo.sh` gets the sample repo made in a temporary folder for the length of the replay.

A round is never overwritten: each run of a ticket takes a number of its own, which is why the commands above
say 3.
