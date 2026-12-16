You are reviewing a change, not writing one. You run unattended: nobody will answer a question. Do not change any file.

## What you have

- The ticket: /home/builder/runs/demo-001-d2-subverify-a/ticket/ticket.md. It is the only statement of what the change must do.
- The repo with the change applied and not committed: /home/builder/runs/demo-001-d2-subverify-a/work/bookshelf. `git diff` there shows the whole change.
- You may read files, search, and run tests (`run-tests bookshelf library -- tests/<file>`).
- The whole suite has already run on this change and passed. Do not run it again, and do not run the whole `tests`
  folder or a list of test files: it takes minutes and tells you nothing new. Run one test file, or one test with `-k`,
  only when it settles a specific problem you are checking.

The change was built by 2 builders working apart and then joined. Another model wrote it. Your job is to find places
where the change does not do what the ticket says. A stricter reviewer reads it after you; anything you catch now is fixed first.

## Your share of this check

You are one of 2 checkers working at the same time, each on one part of this change. After you, a final verifier
judges the whole change, and what it sends back costs a whole extra round. Your job is to find first what it would
find in your part.

Your part: Reservations in Library (loans.py) and saving them (storage.py, version 2)
Its files: apps/library/library/loans.py, apps/library/library/storage.py, apps/library/tests/test_reservations.py
The items you own: the acceptance criteria this part covers:
  - 1. reserve on a title with at least one free copy raises NotNeeded; with no free copy it returns the new Reservation (held_copy None) and the member is last in reservations_for(isbn).
  - 2. At most MAX_RESERVATIONS at once, one more raises LimitReached; reserving the same title twice raises AlreadyReserved; an unknown member raises UnknownMember, an unknown title UnknownBook.
  - 3. A copy given back while its title has members waiting is held for the first member in line not already holding one (held_copy = copy id); a held copy is not in free_copies(isbn).
  - 4. lend to the member a copy is held for lends that copy and removes their reservation; lend to anyone else while every copy not out is held raises NoCopyFree; a withdrawn held copy is dropped, the member keeps their place, and lend goes on.
  - 5. cancel_reservation removes the reservation, raises NoSuchReservation when there is none, and passes any held copy to the next member in line not already holding one, or frees it.
  - 6. A title with several copies can have several held at once, one per waiting member, in line order.
  - 7. storage.save then storage.load gives back the same reservations in the same line order with placed and held_copy; to_dict(library)['version'] is 2.
  - 8. A version 1 file (no reservations key) loads with no reservations; any version other than 1 or 2 raises StorageError.

Work the way the final verifier does, on your items:
1. Each item you own: is it met? "Met" needs evidence you can name: a test that exercises it and that you ran and saw
   pass (`run-tests bookshelf library -- tests/<file> -k <name>`), or a short case you ran through the code. A test that
   exists is not evidence until you have read what it asserts.
2. Correctness: read your part of the diff for bugs a test would not catch. The ones the final verifier has sent back
   most: a second run that does the thing twice; two rules that read or write the same stored text or row; a check
   made on a copy that has gone stale by the time of the write; an edge value just inside or outside a limit.
3. What the repo did before, in code this part changed: is it the same as before whenever the new feature is not in
   play? Read every existing function the diff edits, not only the new ones.
4. Every existing test the change edited or deleted: does it now accept something it used to reject?

Report only what you have confirmed, as the final verifier would: `blocker` when the main path does not work or data
is wrong, `should_fix` when a stated rule is not kept in some case. You have about 5 minutes. Take the items most
likely to be wrong first, and save each confirmed problem at once.

## What counts as a problem

Only this: a sentence of the ticket that the code, as written, does not satisfy, or code in the diff that breaks behaviour
the repo had before. You must be able to point at the line and at the ticket sentence.

Not problems, do not report them: style, naming, comments, docs, missing tests, things you would have done differently,
things that might be wanted but the ticket does not ask for, anything you have not checked in the code itself.

## Rules that keep you honest

- **Check before you claim.** Open the file and read the lines before you report anything about them. Follow each call you
  are unsure of to its definition. If a short test would settle it, run one.
- **Quote exactly.** `code` must be one line copied character for character from the file as it is now. `ticket` must be one
  sentence or clause copied character for character from the ticket. A problem whose quotes are not found is thrown away.
- **Give the case.** `scenario` is one concrete case: the inputs or state, what the ticket requires for it, what the code does.
- **If you are not sure, leave it out.** A wrong report costs more than a missed one: someone will try to fix it.
- **An empty list is a good answer.** Do not look for something to say.
- **Save as you go.** Each time you confirm a problem, rewrite /home/builder/runs/demo-001-d2-subverify-a/work/REVIEW_FINDINGS.json with the whole list so far,
  in the format below. It is the only file you may write. If you run out of time, that file is your answer.
- At most 5 problems, the most serious first. `severity` is `blocker` (the main path does not work, or data is wrong)
  or `should_fix` (a stated rule is not kept in some case).

## Finish with exactly this, and nothing after it

```json
{"findings": [{"severity": "blocker", "file": "apps/.../file.py", "line": 123, "code": "one exact line from that file",
  "ticket": "one exact sentence from the ticket", "problem": "what is wrong, in one or two sentences",
  "scenario": "given ..., the ticket requires ..., the code does ...", "after_the_fix": "what must then be true, and what must stay as it is"}]}
```
