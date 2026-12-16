
## An earlier attempt at this fix did not work

Another session was given the same problems and {why}. Its work was thrown away: /work holds the change as it was before that attempt. Tests it left failing:

{failures}

Those tests pass now. Keep them passing: after each edit run the test file for the code you touched, and undo an edit that breaks a test you did not mean to change. Make the smallest change that fixes each problem. Do not write probe scripts; if you need to see what a function returns, add one assertion to a test and run that test.
