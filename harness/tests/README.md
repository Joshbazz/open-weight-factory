# The tests

One command runs them, from `harness/`:

```
python3 check.py fast       about 3 seconds
python3 check.py full       about 40 seconds; this is what a commit must pass
python3 check.py archive    the replay tests over every saved round on this machine
python3 check.py live       the real suite runner in docker; a minute or two, no GPU
python3 check.py mutate     do the tests notice when the code is wrong? (slow)
python3 check.py coverage   which lines the tests run, by ring
```

Nothing is installed to run them: they use Python's own `unittest`. A test that is skipped counts as a failure,
because a check that did not run proved nothing.

## The folders match the shape of the code

The code is a hexagon: a core (`domain/`, `application/`) that reaches the world only through ports, and adapters
around it. Each folder of tests checks one ring, in the way that suits it.

| Folder | What it checks | How | Needs |
|---|---|---|---|
| `domain/` | One rule at a time: the outcome rule, which findings are believed, do the parts fit, the ledger's audit rule. | Small made-up inputs to a plain function. | nothing |
| `application/` | One stage or use case: the check, the judge, the build, planning, preparing a pod. | The real stage, with made-up objects standing in for the pod, the tests and the judge. | nothing |
| `adapters/` | Each adapter does what its port promises, and so does each stand-in. The exact commands sent to a pod and to docker. | The real adapter, with only ssh, scp and docker replaced by a recorder. A scratch folder; a scratch git repo. | git |
| `architecture/` | The core imports no adapter and touches no file. | Reads the import lines. | nothing |
| `cli/` | Each command's exit code and the JSON it prints. | Calls the command line as a user or an agent does. | git |
| `pod/` | The scripts that run on the pod: the two loop guards behave, every script parses, the kit sends what exists. | Runs the guard scripts themselves. | bash |
| `replay/` | A whole round, and each stage, gives what a real saved round recorded: every packet, every record file, the outcome. | Feeds a saved round's inputs through the code and compares with what that round wrote. | `fixtures/` |
| `repo/` | The evidence ledger still matches the files it names. | Audits the real ledger. | git |
| `live/` | The real suite runner in docker gives the recorded result on a known good change. | Runs it. Not part of `full`. | docker, the real checkout |

`fast` is the first four. `full` adds `cli`, `pod`, `replay` and `repo`.

## Which kind is which

- **Unit test** (`domain/`, most of `application/`): one small piece, on made-up inputs. Fast and exact. It says the
  piece does what its author thought it should. It cannot say the pieces work together.
- **Contract test** (`adapters/test_port_contracts.py`, `cli/`): a promise made to someone else is kept. A port's
  promise to the core; the command line's promise to whoever reads its output. When the same test class is run
  against a real adapter and against its stand-in, a stand-in can no longer drift from the real thing unnoticed.
- **Regression test** (`replay/`): the code still does what it did. The reference is a real round that ran on a GPU
  and was saved, so it is independent of the code and of whoever wrote the test. These are the strongest tests here
  and the ones to trust most when changing a stage.
- **Architecture test** (`architecture/`): a rule about the code's shape, checked by a machine so it cannot erode.
- **Live test** (`live/`): the real thing, on purpose. Slow, and it can fail for reasons outside the code.
- **Mutation check** (`mutate.py`): not a test of the code. A test of the tests. It changes the code in small wrong
  ways and counts how many changes a test caught.

## Reading one

A test's class name and method name are a sentence: `TheOutcomeRule` / `test_a_second_retry_never_decides`. Start
with `domain/test_outcome_rule.py`: seven tests, each one line, of the rule the whole lab turns on.

`support.py` holds what several tests share: where things are, the saved runs, a small git repo to build in, and
`FakePod`, which stands where ssh to a pod would and records what it is told.

## The fixtures

`fixtures/runs/` is four real rounds, two controls and two reviewer cases, trimmed to what a replay reads: record
files, packets, and what each session sent back. `fixtures/base/` is the source files those rounds read or changed,
as they were at each ticket's base commit; `support.fixture_repo()` commits them into a scratch repo for the test
run. About 20 MB. They are in the repo so the replay tests run anywhere and never skip.

| Round | What happened in it |
|---|---|
| T-1322 D-1 | repaired, sent back once, the retry passed: PASS on the second verdict |
| T-1322 D-3 | repaired, fixed, sent back, two retries left CI red: FAIL |
| T-1216 D-2 | another ticket: repaired and fixed, PASS on the first verdict |
| T-1346 D-1 | a third ticket: nothing repaired or fixed, PASS, with the outcome wording from before 11-23 |

`python3 tests/fixtures/make.py <the runs folder>` rebuilds them from the archive. Do that only to add a round or
when a replay starts reading a file it did not read before.

`python3 check.py archive` runs the same replay tests over every round the old harness saved on this machine (nine),
with the real `first-repo` checkout. Run it before a paid session, or after changing a stage.

## When to run what

| When | What |
|---|---|
| while editing | `fast` |
| before every commit | the git hook runs `fast`, or `full` when code, tests, pod scripts or prompts changed |
| before a paid pod session | `full`, `archive` and `live` |
| now and then | `mutate`, and close the gaps it lists |

Install the hook once per clone: `python3 check.py install-hook`. To commit past a red check once:
`git commit --no-verify`.

## Adding a test

Put it in the folder for the ring the code is in. If it needs a pod, docker or Claude, give it a stand-in and
put the real thing in `live/`. If a new port is added, `adapters/test_port_contracts.py` fails until the port is
listed there with the adapters behind it. If a command's output changes, `cli/` fails until `capabilities` says so.

## What is not tested

- The pod's shell scripts are checked for syntax only, with one exception: `pod/serve-vllm.sh` is run with `LAB_DRY_RUN=1` and held to the command lines paid sessions recorded (`tests/pod/test_serve_vllm.py`). Whether the jail holds, the model serves and a session runs
  is found out on a pod.
- The Claude judge and planner are run with everything but the model call. The call itself is not made.
- `pod/podstat.py` is run over one saved round's sessions and held to what it counted before it took the engine's log and the agent program's event log by name (`tests/pod/test_podstat.py`). Its reading of a live pod is not tested.
