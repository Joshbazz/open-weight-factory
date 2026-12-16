
## Your share of this check

You are one of {n} checkers working at the same time, each on one part of this change. After you, a final verifier
judges the whole change, and what it sends back costs a whole extra round. Your job is to find first what it would
find in your part.

Your part: {title}
Its files: {files}
The items you own: {ids}

Work the way the final verifier does, on your items:
1. Each item you own: is it met? "Met" needs evidence you can name: a test that exercises it and that you ran and saw
   pass (`run-tests {repo} {suite} -- tests/<file> -k <name>`), or a short case you ran through the code. A test that
   exists is not evidence until you have read what it asserts.
2. Correctness: read your part of the diff for bugs a test would not catch. The ones the final verifier has sent back
   most: a second run that does the thing twice; two rules that read or write the same stored text or row; a check
   made on a copy that has gone stale by the time of the write; an edge value just inside or outside a limit.
3. What the repo did before, in code this part changed: is it the same as before whenever the new feature is not in
   play? Read every existing function the diff edits, not only the new ones.
4. Every existing test the change edited or deleted: does it now accept something it used to reject?

Report only what you have confirmed, as the final verifier would: `blocker` when the main path does not work or data
is wrong, `should_fix` when a stated rule is not kept in some case. You have about {mins} minutes. Take the items most
likely to be wrong first, and save each confirmed problem at once.

