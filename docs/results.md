# What the experiments found

The harness was built to answer one question on private work: can a factory where an open-weight model on a
rented GPU builds, and a frontier model only plans and judges, reach the same verdict as a factory that uses the
frontier model for everything, for less time and money?

The short answer after about fifty sessions on rented GPUs: **on small tickets, usually yes on the verdict; not yet on time and cost
together; and the open-weight builder's remaining gap is exactness, not speed.**

Every figure below comes from a session in the private log. The session is named (S5, S48) so each can be checked
there; the tickets are private and are called by number only. The two rounds anyone can check are the last
section.

Most cells are one run. Where the same thing was run twice, results sometimes differed. Treat every comparison
here as one run against one run unless it says otherwise.

## Speed: a 97-minute build became a 15-minute one

One ticket, the same plan family, changed one decision at a time ([decisions](decisions.md) 20 to 23):

| session | setup | build | round start to final verdict | outcome |
|---|---|---|---|---|
| S5 | two parts at once on a 48 GB card | part A 17.7 min, part B 97.3 min | about 2.9 h of GPU | pass after a 52.9-minute retry |
| S7 | three parts at once on a 96 GB card, a planner that says where each change goes, a time budget | 14.7 min for all three | 27.8 min | pass after a 2.6-minute retry |

The production factory took 54 minutes on the same ticket.

What moved the number, in the order it was found: the part that took 97 minutes made no edit until minute 50, so
the planner was changed to do the locating; the agent program had been condensing its context every 62,000
tokens; and the model's own reasoning was half or more of what it wrote, so it was turned down and then off for
the build.

## Cost: level with the frontier baseline on that ticket, not below it

S7, the whole ticket: about **$4.18** (GPU $1.85, plan $1.09, two verdicts $1.24). The production factory's own
run of it: **$4.26**. The bar written before any build was 0.75 of the baseline; this did not meet it.

Later sessions put several tickets on one machine at once, which is where a rented GPU pays:

| session | rounds on one machine | GPU per round | passed |
|---|---|---|---|
| S44 | 4, two at a time | $0.79 | 3 of 4 |
| S46 | 8, through a queue that fills free slots | $0.95 | 4 of 8 |
| S47 | 8 | $0.65 | 4 of 8 |
| S48 | 12 (six tickets, two harness versions) | $0.57 | 8 of 12 |

The judge is the larger cost in those sessions: about $9 to $12 of frontier tokens a session at API prices,
against $5 to $8 of GPU (S46 to S48).

## Correctness: the gap that is left

- **After the first 16 sessions, 1 of 3 tickets had passed independent review.** The first passed (S5, S7). The
  second did not pass in seven runs (S8 to S14). The third was sent back in both of its runs (S15, S16).
- **Verdict parity, sessions S29 to S39:** nine full runs on four tickets the production factory had passed. The
  final verdict matched the factory's in 7 of 9; with CI counted, 6 of 9. Three of the four tickets were small.
- **Goodput** (a round that ends PASS inside the time limit, over all rounds run): 22 of 35 after S47, 28 of 47
  after S48.
- What fails is rarely the build stopping or the tests going red. It is a requirement read almost exactly: a
  bound left off, an ordering lost, a finding fixed in a way the finding did not ask for.

## What did not work

- **The production factory's own builder setup, given to the open-weight model.** Four runs, no verdict
  (decision 15).
- **Resuming the builders' sessions for the retry.** It stalled; a fresh session is the retry (decisions 26, 27).
- **A second retry.** It made the change worse (decision 30).
- **Open-weight reviewers as a safety net.** Precise and unreliable: no false alarm on clean changes, and on
  changes with known defects they found 0 or 1 of 4 (S38). The same reviewers found a defect once and missed it
  once on the same change. They cost about five minutes of every round.
- **A list of past pitfalls for the builder, with a stricter judge instruction** ("report every finding"),
  against neither, six tickets each: 3 of 6 passed against 5 of 6 (S48). The two changes were made together, so
  the result cannot be credited to either one. The extra findings were real defects, in changes the production
  factory had merged.
- **Two tickets sharing one machine, early on:** GPU cost for the pair fell from $3.88 to $2.70 and both failed
  (S39). One run.

## What held up

- **The judge is stable on a fixed change:** the same change judged 12 times gave the same verdict 12 times
  (S37). Its labels are looser than its verdict: the same issue is a blocker in one call and a should-fix in the
  next.
- **CI belongs before the verdict.** A change passed the judge and then failed CI on a Python-version test
  (S31). With CI at the gate the same class of failure is found and repaired first.
- **A second model needed only a new server file.** The harness ran another open-weight model unchanged (S33,
  S34). Neither model was clearly better.
- **A rented machine stops itself** when the laptop goes quiet (seen to fire, S43). Added after a closed laptop
  lid left a machine billing for three hours (S42).

## The two rounds you can check: DEMO-001, 2026-12-15 (S51, S52)

The sample ticket (`tickets/DEMO-001`: reservations for a small library app, 11 acceptance criteria, 12 holdout
checks the builder never sees), run twice from this tree as published.

### Round 1: `qwen3.8-27b.v11`, plan `demo` (three parts). FAIL

| min | stage | what happened |
|---|---|---|
| 0.0 – 8.3 | build | three parts at once (250 s, 474 s, 150 s). Joined with 0 conflicts |
| 8.3 – 8.4 | check | suite: 78 tests run, 0 new failures. No repair needed |
| 8.4 – 11.6 | review | three open-weight reviewers: 0 findings |
| 11.6 – 13.2 | verdict 1 | **fix.** Behaviour correct, 12 of 12 holdouts. Two parts had tested against stand-ins of the third part's code, and one left a test seam in the code |
| 13.2 – 15.9 | retry | one session, 2.6 min; suite 79 run, 0 new failures |
| 15.9 – 17.0 | verdict 2 | **fix.** After a save and load, a member's reservations come back in a different order (criterion 10) |

The defect was reproduced by hand afterwards: before a save `[('Zed', 1), ('Ada', 1)]`, after a load
`[('Ada', 1), ('Zed', 1)]`. None of the 12 holdout checks covers it.

Cost: 32.5 minutes of GPU, **$1.46**, of which 13 minutes ($0.58) was a setup fault of the harness's own (a quote
inside a shell default stopped the pod's setup script; fixed, with a test, and the laptop now notices a setup
script that has died). Frontier tokens: $0.20 for the plan, $0.68 and $0.42 for the two verdicts.

### Round 2: `qwen3.8-27b.v12`, plan `demo2` (two parts). PASS

Both of round 1's verdicts traced back to the plan: it built storage without the reservation code it stores, and
its contract between the two let the order be lost. So the one thing changed was the plan. The planner was asked
again, with the ticket, its prompt and the model unchanged, and its answer was used as it came: two parts, with
the two files that depend on each other in one.

| min | stage | what happened |
|---|---|---|
| 0.0 – 6.1 | build | two parts at once (336 s, 164 s). Joined with 0 conflicts |
| 6.1 – 6.3 | check | suite green, 0 new failures. No repair needed |
| 6.3 – 11.4 | review | two open-weight reviewers: **2 findings kept.** One is round 1's ordering defect |
| 11.4 – 15.4 | fix | both reproduced with a failing test first, then fixed |
| 15.4 – 16.6 | verdict 1 | **fix.** Every criterion met, 12 of 12 holdouts. One test file still used a stand-in library |
| 16.6 – 19.6 | retry | one session, 3.0 min; suite 70 run, 0 new failures |
| 19.6 – 21.0 | verdict 2 | **pass** |

Checked by hand afterwards: round 1's ordering case holds after a save and load, and the 12 holdout checks pass
as tests.

Cost: 26.7 minutes of GPU including a 5.3-minute setup from nothing, **$1.20**. Frontier tokens: $0.26 for the
plan, $0.50 and $0.55 for the two verdicts.

### What the pair shows, and what it does not

- The factory took this ticket to a pass in 21 minutes for $1.20 of GPU and $1.05 of verdicts.
- How a ticket is cut into parts decides what the builders can get right. Parts built at the same time cannot
  see each other's code, so anything that crosses between them has to be in the plan's contract or it is lost.
- The open-weight reviewers caught in round 2 the defect they missed in round 1. That is the "precise and
  unreliable" finding above, seen again; it is not evidence that the second setup reviews better.
- It is one round against one round. The planner's second answer could have been different again.

The records are in `runs/records/DEMO/` and `runs/records/DEMO2/` and replay with one command each (see the
README). What was redacted from them is listed in each folder's `REDACTIONS.md`.
