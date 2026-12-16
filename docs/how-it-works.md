# How it works

## One round

`python3 -m openfactory round TICKET REP --version V`, from `harness/`:

1. **Build.** The plan's parts go to the rented machine as packets (the ticket, the part's files, the contract
   between parts) and are built at the same time, one agent session per part, all served by one model server.
   Each session is fenced off from the internet and watched: a read budget, a time budget, a nudge when it stalls.
2. **Assemble and check.** The parts' changes are joined into one. The repo's test suite runs; failures that the
   base commit does not have are new failures.
3. **Repair,** once, if the check is red: a new session is given the failures.
4. **Review.** One open-weight reviewer per part lists where the code does not do what a sentence of the ticket
   says. Findings that do not survive a mechanical check (the quoted line exists, the quoted sentence is in the
   ticket) are dropped.
5. **Fix,** once, of what the reviewers' findings kept: a failing test first, then the change.
6. **Verdict.** One frontier-model judge reads the ticket, the change, the check's result and the ticket's
   holdout checks, which no builder ever saw. It answers `pass`, or `fix` with findings.
7. **Retry,** once, if sent back, and a second verdict.
8. **`out/ready.json`:** PASS or FAIL, and why.

Which of these stages run, how many reviewers and judges there are, and which model and agent program build is
decided by a version file (`harness/versions/`), not by code.

## The code: ports and adapters

The round is plain Python that knows nothing about ssh, git, a model server or a judge. It talks to the outside
through ports, and one file says which adapter stands behind each. That is what makes a saved round replayable:
`replay` runs the same application code with adapters that answer from the record.

| Read this | For |
|---|---|
| `openfactory/application/round.py` | the whole round on one screen: the order of the stages |
| `openfactory/domain/records.py` | the vocabulary: every record a stage takes or returns |
| `openfactory/application/` | the use cases: the round and its stages (build, check and repair, review and fix, judge, retry), and replay |
| `openfactory/ports.py` | what the application needs from outside: builder, checker, judge, workspace, misfits, notes, run store |
| `openfactory/adapters/outbound/` | the only code that touches ssh, git, the judge or the disk; and the fakes that replay a saved run |
| `openfactory/adapters/inbound/cli.py` | the command line: arguments in, one JSON object out, nothing decided |
| `openfactory/bootstrap.py` | the one place that says which adapter stands behind which port |
| `openfactory/settings.py` | the settings of a round, loaded from a harness version file |

The import rule (domain imports nothing; application imports only domain and ports) is a test:
`tests/architecture/`.

## Where things are

| What | Where |
|---|---|
| Harness versions | `harness/versions/<model>.v<N>.json`: the model, its server, the pod settings and the round's switches |
| Models | `harness/models/<name>.json`: everything that is true of one set of weights and of nothing else (where it downloads from, the engine build it needs, parsers, chat template, reasoning efforts). A new model is one file here and a version file; no pod script names a model |
| The rented machine | `harness/machines/`: the GPU, the image, the disk |
| What runs on the pod | `harness/pod/`: `session-up.sh` (setup), `install-vllm.sh` and `serve-vllm.sh` (the model server), `run-packet.sh`, the builder's jail and guards, `self-stop.sh` |
| Prompts | `harness/prompts/` |
| The kit | `harness/kit/`: what a ticket is checked and judged with (the judge's prompt and verdict schema, the test runner, the gate rules). In the private lab each ticket was judged with a snapshot of the production factory's own code; the kit is a small stand-in written for this release |
| The sample | `harness/samples/bookshelf` (a small library app) and `tickets/DEMO-001` (the ticket, its plan, its holdout checks) |
| The recorded round | `runs/records/DEMO/` |
| Tests | `harness/tests/`, one folder per ring of the code. `python3 check.py fast` or `full` runs them |

## What keeps a rented machine from billing all night

- `rent-machine` refuses above the price you state, while another machine bills, or from a laptop on battery.
- Before it returns it puts `pod/self-stop.sh` on the machine: 15 minutes without a heartbeat from the laptop and
  the machine stops itself. Every command is a heartbeat; a running round beats once a minute.
- `stop-machine` returns only when the provider's own read says the machine no longer bills.

## Commands

`python3 -m openfactory capabilities` lists every command with its arguments and results as JSON. Each prints one
JSON object. Exit codes: 0 done (a round: PASS), 1 a round ran and FAILED, 2 bad command line, 3 refused, 4 this
machine or the pod is not ready.
