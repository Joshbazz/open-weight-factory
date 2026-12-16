"""The kit: the rules, scripts and prompt a ticket is checked and judged with when it brings none of its own.

A ticket can come with a snapshot of the factory it was first built by (harness/factory/<ticket>/); then that
factory's own files are used, unmodified. A ticket without one gets this folder, which has the same layout, so
nothing that reads a snapshot knows the difference. What the harness reads from either:

    SOURCE                          one line: where these files came from (kept in the pod kit's kit.json)
    profiles.json                   per repo: its suites (name, cwd, install, pytest), and "container": false
                                    for a repo whose suite runs in a plain venv instead of the test container
    verdict.schema.json             the shape of the judge's answer
    prompts/verifier.md             the judge's prompt, with {ticket_key} {write_list} {read_list} {suite_list}
                                    {base_note} {verification_path} {holdout_checks} filled in by the judge
                                    adapter, and its holdout section after the holdout mark
    image/settings/builder.json     what a builder's session may do: edit the repo, run its tests, nothing else
    image/settings/verifier.json    what the judge's session may do
    image/bin/run-tests             run a repo's suite; PROFILES, DEPS and WORK are one fixed line each, which
    image/bin/remove-file           the pod kit and the plain checker swap for a read of the environment
    rules/gates.py                  report, junit_failures, new_failures, changed_lines, test_edits,
                                    forbidden_paths, secrets_in, evaluate, REPORT_FIELDS, MAX_CHANGED_LINES
    rules/services.py               split_checks

Not here, and so off for a kit ticket: the span builder (a round keeps no spans.jsonl), and the rules a factory
keeps per kind of repo (they are asked for only when a ticket writes several repos).
"""
