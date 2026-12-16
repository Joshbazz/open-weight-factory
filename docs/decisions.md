# The decisions the harness grew from

The harness was not designed in one go. It started in November 2026 as an experiment on one ticket and was changed
one numbered decision at a time, each made after a run showed something. This is that list, rewritten without the
names of the private work it was run on. Tickets are `T-<number>`; "the production factory" is the Claude-only
factory the experiment was compared against; "the lab" is this harness as it ran privately.

Some entries were later replaced. They are kept, marked, because the reason a thing was dropped is as useful as the
reason it was added. Three entries of the original 32 are left out: they only chose which private ticket to run
next.

## Before the first run

**The question.** Can a hybrid factory, where a frontier model plans and judges and an open-weight model on a
rented GPU builds, reach the same verdict as a factory that uses the frontier model for everything, for less time
and money?

**Parts are packets, built at the same time. Never a chain.** The planner splits a ticket into parts that do not
depend on each other's code, only on a stated contract. Each part is a packet: the ticket, the part's files, the
contract. A chain of parts would wait on its slowest link and gains nothing from a GPU that can serve several
sessions.

**The builder runs on the rented machine, beside the model, and is cut off from the internet.** The fence is on
the builder's own process tree (`pod/jail.py`: Landlock plus a seccomp filter). A firewall rule was the first
choice; the provider's container refuses it.

**The suite runs off the GPU box.** Assembly and the whole test suite run on the laptop, so GPU time is spent on
generation. (Later versions also run the suite on the pod's CPU; see the version files.)

**No re-plan, ever. One repair session, one retry with the plan kept.** The same rule the production factory has.

1. **Quality bar, written before any build:** a judge's `pass` and a green suite. The ticket's holdout checks,
   which the builder never sees, are scored one by one by the judge and reported.
2. **Cost bar, written before any build:** hybrid cost (frontier tokens at API prices plus GPU time for the
   ticket) at most 0.75 of what the production factory spent on the same tickets.
3. A first session that only tests the infrastructure, with no build in it.
4. Two runs at once on one card only if a slot keeps at least 80% of its solo speed.
5. Traces go to a local file, kept with the records. Nothing is sent anywhere.
6. The planner's reading is not capped. It is measured.
7. Each part writes its own tests.
8. No re-plan. One repair session, one retry.
9. A part's description is capped (600 characters, one line per interface): the planner divides the ticket and
   does not design the answer.
10. When a split needs an interface the ticket does not name, the planner may name it: one line, marked
    `invented`, counted per plan. A builder may edit a file outside its part when it cannot finish otherwise;
    every such file is recorded, and two parts editing the same file counts as a contract mismatch.

## Getting anything to work

11. **The model is told its real window.** The first run overflowed the server's context twice and produced
    nothing. The agent program is told the window, so it compacts and keeps working. "It should know its limit,
    compact, and keep working. That's a more truthful test."
12. **Thinking off for the builder.** Until then every run had been at the model's default, the highest reasoning
    effort, which nobody had chosen. *(Replaced by 16, then came back in 29.)*
13. The order of the next changes: thinking off; one large context slot; then vLLM in place of llama.cpp's
    server for real parallel generation. Each its own session and its own change.
14. Any data center will do: the server is rebuilt from a pinned commit when the cached one is absent.
15. **A builder setup that suits the model.** Four runs with the production factory's own builder prompt and
    tools, written for a frontier model, ended with no verdict (an overflow, a run stopped at 102 minutes, a
    repeat loop, 19 minutes with no edit). What changed: search tools on (the old setup said "read a file to
    search it", and one run guessed file names: 113 of 493 calls failed); a short system prompt and six tools in
    place of fourteen (a one-line question had cost 18,206 prompt tokens); a task prompt that starts from the
    files the plan names; a guard that refuses the third identical read with no edit in between. The comparison
    stopped being "same instructions, different model" and became "each model with a setup that suits it".
16. **Reasoning effort low.** Maximum was too slow; off looped without a plan. *(Replaced by 29.)*
17. **A different agent program for the builder.** After reading that the harness around an open-weight model
    may matter more than the model, the builder moved from Claude Code to an open agent program that brings a
    todo tool, a pruner for long tool results, a reminder when a call repeats and its own compaction. The agent
    program is a setting: one small adapter each.
18. Builders no longer run the whole suite (the gate does), and are told which tests cannot pass inside the
    fence: 27% of one build had been spent outside the model with the GPU idle. A watchdog stops the machine
    when the laptop stops sending a heartbeat.
19. A calibration session before building in parallel: does multi-token prediction speed the server up, and
    does vLLM let several sessions share one GPU?
20. **Parts in parallel on vLLM.** Two sessions started together on a 48 GB card, each with a window sized so
    both fit the card's cache. First run to end in a pass with every session finishing under its own power.
    One part took 97 minutes: it made no edit until minute 50.

## Making it fast

21. **A time budget with an automatic stop.** Once a session is past the point where its time is unacceptable,
    running it on only burns GPU. A stopped run counts as a failure on time; its change is still collected.
    Known cost: two earlier runs that ended in a pass would have been stopped.
22. **Several changes at once, then split backwards.** "Add multiple pieces and see whether we can get the gains
    we're after. If we do, we split backwards to isolate. If we don't, we move on." In one run: a planner that
    carries the ticket's rules per part and says where in each file the change goes (the locating that one part
    had spent 50 minutes on); the time budget; multi-token prediction.
23. **A bigger card, to test three sessions at once.** The only intended change from the run before. Whole build
    14.7 minutes, a pass after a 2.6-minute retry, 27.8 minutes from round start to final verdict, against the
    production factory's 54 on the same ticket. Written before the run: a bigger card pays only if it is filled.
24. The same setup on a different ticket, so the only thing that changes is the spec.
25. **After a part stalled** (90 reads and searches, one file read 15 times, no edit in 20 minutes): a size rule
    for parts, enforced by code and not only by the prompt (at most two existing source files a part); a read
    budget, after which the session is interrupted once and told to edit; a stopped part with nothing written is
    run once more; no second verdict on a change the retry did not change.
26. Draft five tokens a step in place of three; and the retry resumes the builders' own sessions, since they
    already hold the context. *(The second half was reverted in 27: it stalled once.)*
27. Shell reads count toward the read budget; a nudge on time alone when nothing has changed in the work tree;
    "has it edited" is asked of the work tree, not of the edit tool.
28. **Four fixes from one failed run.** A report written with the wrong punctuation no longer fails a run by
    itself. The judge ends each finding with a sentence starting "After the fix:", and the retry is told that
    sentence is the test of its change. A nudge for a stall in the middle of a session. A clock on every event,
    so time writing, time in tools and time in tests can be told apart.
29. **The full context window, and thinking off for the build.** The agent program had been condensing every
    conversation at 62,464 tokens, up to a third of a session's time and the likely cause of the re-reading.
    And the model writing was 64% to 92% of a session, half or more of it reasoning.
30. **Thinking off for the retry too.** The retry with thinking on wrote 31,185 tokens before its first edit;
    the thinking-off parts wrote 1,300 to 3,400. Thinking had not shown that it buys exactness: the retries that
    misread a finding all had it on. A second retry was tried here and dropped: it made the change worse.
31. **The gate runs the ticket's own verification command,** not only the whole suite. In one run the suite
    passed and the ticket's own command failed 19 tests, and the first anyone heard of it was a blocker in the
    review. The production factory's gate does not do this.

## Making it right

32. **Two open-weight steps between the build and the judge,** after a round where two parts merged cleanly,
    passed every test and did not work together. One session writes a test that drives the parts together. A
    reviewer, in a fresh session, lists where the code does not do what a sentence of the ticket says. Because
    a reviewer invents problems, five guards, in order:
    1. *The prompt:* only ticket sentences the code does not satisfy; an empty list is a good answer.
    2. *A mechanical check, no model:* a finding is thrown away unless its file is part of the change, its
       quoted line really is a line of that file, and its quoted sentence really is in the ticket.
    3. *Reproduce before fixing:* the fix session must first write a test that fails because of the problem. If
       it cannot make a fair test fail, it changes no code and records `not_reproduced`.
    4. *Do no harm:* the suite runs again after the fix; if new failures remain, the fixes are thrown away.
    5. *Counted:* raised, dropped (with each reason), fixed, not reproduced, thrown away, so it can be seen how
       much of what the reviewer says is real.

## After the numbered list

From session 40 on, a change to how rounds run is a new version file in `harness/versions/`, and a change to
what is true of a model is a file in `harness/models/`. Each carries a note saying what changed and why; read
them in order for the rest of the history. The harness itself was rewritten once, on 2026-11-26, from one long
script into ports and adapters ([how it works](how-it-works.md)), with the saved rounds replayed through both
to show they agree.
