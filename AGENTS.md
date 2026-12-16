# For an agent working in this repo

This is a software factory harness: a frontier model plans a ticket and gives the verdict, an open-weight model on
a rented GPU builds it. A person has probably pointed you here to look around, replay the recorded rounds, or run
one. Everything runs from `harness/`. `README.md` says what it is; this file says how to drive it.

## Start here (free, offline, about a minute)

    cd harness
    python3 -m openfactory capabilities          # every command, its arguments and what it returns, as JSON
    python3 -m openfactory replay DEMO-001 1     # the recorded round that FAILED
    python3 -m openfactory replay DEMO-001 2     # the recorded round that PASSED
    python3 check.py fast                        # the harness's own tests (needs pytest)

Every command prints one JSON object on stdout; errors are one JSON object on stderr (a command line that does not parse prints the usage text there instead). Exit codes: 0 done (for a
round: PASS), 1 a round ran and FAILED, 2 bad command line, 3 refused, 4 this machine or the pod is not ready.
A refusal says why in its `message`: read it, do not retry the same command.

## Explaining the two recorded rounds

If asked what happened, read the records, not only the replay's one line:

| To see | Read |
|---|---|
| the ticket, and the holdout checks no builder saw | `tickets/DEMO-001/ticket.md`, `tickets/DEMO-001/holdouts.verifier-only.md` |
| how each round's plan cut the ticket into parts | `tickets/DEMO-001/plans/demo.json` (round 1), `demo2.json` (round 2) |
| the order of events and how long each stage took | `runs/records/DEMO/DEMO-001-D-1/timeline.jsonl`, `runs/records/DEMO2/DEMO-001-D-2/timeline.jsonl` |
| what each builder session was told and what it reported | `parts/<id>/prompt.md` and `report.md` (every part's report) in the same folders |
| each verdict and the judge's own notes | `score.json`, `score-2.json`, `verification.md`, `verification-2.md` |
| what the open-weight reviewers raised | `part-review.json` |
| the change after the build and after the retry | `change.diff`, `change-2.diff` |
| the account in prose, with costs | `docs/results.md`, last section |

`summary`, `rounds` and `charts` read this machine's own runs folder (`~/open-weight-factory-work/runs`), which is
empty until a round has been run here. They do not read the recorded rounds.

## What costs money

| | Commands |
|---|---|
| Free, no network | `capabilities`, `replay`, `profile`, `preflight`, `summary`, `rounds`, `charts`, `check.py` |
| Free, needs the person's Runpod account (`runpodctl`) | `quote-machine` (live price and stock), `machines` (what bills now) |
| Spends Claude tokens (through the person's `claude` login) | `plan` (about $0.25), `examine` when it asks the judge, `write-spec`, and the verdicts inside `round` (about $0.50 each) |
| **Starts GPU billing** | `rent-machine`, and only that. `prepare-pod` and `round` then use the time; `stop-machine` ends it |

## Rules for spending the person's money

1. **Never run `rent-machine` on your own.** First run `machines` and `quote-machine`, tell the person the hourly
   price and how long you expect to need, and wait for them to say go. Pass the price they agreed to as
   `--approved-usd-per-hour`.
2. **Ask before any command that spends Claude tokens** unless the person already asked for that exact thing.
3. **A rented machine is yours to stop.** Read the round's `status` while it runs, `collect` before stopping, then
   `stop-machine ID` and a fresh `machines` read that says `"billing": 0`. Tell the person that read.
4. The harness backs you up (it refuses above the agreed price, on battery, or while another machine bills, and
   the machine stops itself after 15 minutes without a heartbeat), but do not lean on that.
5. A round is never overwritten: run a ticket again under the next number (`round DEMO-001 3 ...`).

The full session, command by command: `RUNBOOK.md`.

## Changing the harness

- `openfactory/application/round.py` is the whole round on one screen. `docs/how-it-works.md` maps the rest.
- Ports and adapters, and the import rule is a test (`tests/architecture/`): the domain imports nothing, the
  application imports only the domain and the ports, and only `adapters/outbound/` touches ssh, git, the judge or
  the disk.
- A change to how rounds run is a new file in `harness/versions/`; a version that has run is never edited.
- Run `python3 check.py full` before saying a change works. It needs no pod, no Claude and no network.
