# Harness versions

One file per harness version, named `<model>.v<N>.json`. A version is the whole recipe a round ran with: the builder
model and its server, the pod settings, the round switches, and the hashes of the files that carry the behaviour.

Rules (Josh, 2026-11-24: "we should start version controlling our harness, and by which models we're using inside of
it ... your reviewers and self checking upgrades should be versioned specifically for inkling"):

- Every GPU run names the version it ran in its log entry and its record.
- A version file is never edited after a run has used it. A change makes `v<N+1>` for that model only.
- Tuning for one model does not change another model's version.
- The same shape with a different model is a different version (`qwen3.8-27b.v1`, `inkling-2-mini.v1`).

## How a version is used (since 2026-11-24)

- `--version <id>` on `python3 -m openfactory round` and `prepare-pod` makes `versions/<id>.json` the source of the round's
  settings (`round_env`) and the pod's (`pod_env`). The keys are still the old `LAB_*` names. A switch for a feature that
  was not carried into `openfactory` must be off, or the version is refused.
- The v1 files give the plan as `plans/<ticket>.s29.json`, the layout of the time; the loader reads that as the plan
  named `s29` in `tickets/<ticket>/plans/`. `files_sha256_12` in the v1 files names paths as they were then
  (`runs/records/moved.json` maps them).

- Two settings share out the review (since 2026-11-26; a version that names neither gets one reviewer per plan part,
  as every version so far): `LAB_REVIEW_SPLIT` is `per-part` or `whole` (one share, every file and criterion), and
  `LAB_REVIEWERS_EACH` is how many reviewers work on each share. Reviewers = shares x each. `LAB_SUBVERIFY=0` is none.

- `LAB_JUDGE` is which judge gives the verdict, by its name in `bootstrap.JUDGES` (since 2026-11-27; default
  `claude`, the Opus verifier; `open-weight` is the same verifier session with the pod's model answering,
  not yet run against a model). The planner is not picked here: a version names a
  plan (`LAB_PLAN`), and the plan's own `planned_by` says which planner and model made it. Plans kept before
  2026-11-27 have no `planned_by`; all of them were made by the Opus planner.
- `LAB_JUDGES` is how many judges give each verdict (since 2026-11-27; default 1). With more than one, the change
  passes when most of them pass it (more than half: two who disagree do not pass it). Each judge's own answer is in
  `score.json` under `panel`; the second judge's logs are `verifier-j2.jsonl`, and so on. Every judge is a full
  verdict's cost in Claude.
- The `v2` files (first: `qwen3.8-27b.v2`, 2026-11-27) go with pod scripts that take the engine and the agent program
  by name. `v1` files name the scripts as they were; a `v2` has not run on a pod until its `first_run` says so.

- `qwen3.8-27b.v3` (2026-11-27, not yet run): the pod runs a suite on several workers only where the factory's profile
  does, so `factory` is no longer refused there. `v2` is frozen by S41.
- `qwen3.8-27b.v4` (first run S46): CI on the pod's CPU (`LAB_CI_WHERE=pod`, `LAB_CI_WORKERS`).
- `qwen3.8-27b.v5` (2026-12-01, not yet run): v4 with the Postgres CI job excused by the base like the other jobs,
  `LAB_CI_PG_WORKERS` (the Postgres job's worker count; 4 when unset, as in the repo's workflow, and 4 in v5), the pod's test
  Postgres not waiting on its disk, and `cpu.csv` from the sampler. `v4` is frozen by S46.

- `qwen3.8-27b.v10` (2026-12-02, not yet run): `v9-control` plus the force-write, and nothing else. `LAB_STREAM_TAP=1` (pod) puts `pod/stream-tap.py` in front of vLLM; `LAB_KEEP_REASONING=1` (round) makes a build nudge hand the model its cut thinking back, closed, and gives a stopped part's restart its earlier reasoning. `LAB_BUILD_NUDGE_S` / `LAB_BUILD_FIRST_EDIT_S` set the build's first nudge and no-edit stop (420 s / 1,500 s here; unset, the build keeps 600 / 1,200). `qwen3.8-27b.v10-smoke` (S49) was the same with a 120 s nudge, a smoke test only.

- **Which model** (since 2026-12-04): `pod_env.LAB_MODEL` is a model's name in `../models/` (`qwen4-35b-a3b`; a version
  that names none is Qwen 3.8, and `inkling` is still read as `inkling-2-mini`). `prepare-pod` reads that model's file,
  refuses a setting the model does not take (a reasoning effort it lacks) before a pod is rented, and writes the
  model's facts for the version's engine to the pod as `/root/kit/model.env`. The pod's scripts read that file and
  name no model themselves. The top-level `"model"` and `"server"` lines of a version file are a description for
  people; `models/<name>.json` is what runs. A model file is frozen by the first run that uses it, as a version is.
- `qwen4-35b-a3b.v1` (2026-12-04, not yet run): `qwen3.8-27b.v7`'s shape with Qwen4-35B-A3B. What differs and why is in
  its `note`.

Sessions S29 to S39 set their switches as exports in a per-session script, kept in each record folder.
