
## Possible problems to check, and fix only if they are real

The change for this ticket is already in /work (see it with `git diff`). A reviewer read it and listed the possible problems below. **The reviewer is another model and can be wrong.** Do not take its word. For each problem, in order:

1. Write one test that fails because of the problem, using the scenario it gives and the real code of the change (stand-ins only for the outside world, removed when the test ends). Run it.
2. **If the test passes, or you cannot make a fair test fail, the problem is not real.** Delete that test, change no code for it, and record it as `not_reproduced`, with `why` (one sentence: what the code does for the scenario) and `tried` (the inputs your test used). Do not bend the test to make it fail.
3. If the test fails for the reason the reviewer gave, fix the code with the smallest change that makes it pass, keep the test, and record it as `fixed`. Make what `after_the_fix` says true and keep what it says must stay.

Change nothing else. Do not delete or weaken any existing test. Then run the test files you touched.

{findings}

End your report with the five report lines as usual, and after them exactly this block, one entry per problem:

```json
{{"results": [{{"n": 1, "outcome": "fixed", "test": "tests/test_x.py::test_name"}}, {{"n": 2, "outcome": "not_reproduced", "test": null, "why": "...", "tried": "..."}}]}}
```
