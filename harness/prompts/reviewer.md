You are reviewing a change, not writing one. You run unattended: nobody will answer a question. Do not change any file.

## What you have

- The ticket: {root}/ticket/ticket.md. It is the only statement of what the change must do.
- The repo with the change applied and not committed: {root}/work/{repo}. `git diff` there shows the whole change.
- You may read files, search, and run tests (`run-tests {repo} {suite} -- tests/<file>`).
- The whole suite has already run on this change and passed. Do not run it again, and do not run the whole `tests`
  folder or a list of test files: it takes minutes and tells you nothing new. Run one test file, or one test with `-k`,
  only when it settles a specific problem you are checking.

The change was built by {n} builders working apart and then joined. Another model wrote it. Your job is to find places
where the change does not do what the ticket says. A stricter reviewer reads it after you; anything you catch now is fixed first.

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
- **Save as you go.** Each time you confirm a problem, rewrite {root}/work/REVIEW_FINDINGS.json with the whole list so far,
  in the format below. It is the only file you may write. If you run out of time, that file is your answer.
- At most {max} problems, the most serious first. `severity` is `blocker` (the main path does not work, or data is wrong)
  or `should_fix` (a stated rule is not kept in some case).

{spec}## Finish with exactly this, and nothing after it

```json
{{"findings": [{{"severity": "blocker", "file": "apps/.../file.py", "line": 123, "code": "one exact line from that file",
  "ticket": "one exact sentence from the ticket",{contract_field} "problem": "what is wrong, in one or two sentences",
  "scenario": "given ..., the ticket requires ..., the code does ...", "after_the_fix": "what must then be true, and what must stay as it is"}}]}}
```
