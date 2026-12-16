

The lines starting [CI ...] failed in the repo's own pull-request CI jobs, run in containers the way the workflow file runs them (its Python version and its installs), on this change and not on the base. Your `run-tests` may pass them, because it runs on a newer Python: go by the CI log below, not by a green run here. Fix the code so the test passes on both.

{log}
