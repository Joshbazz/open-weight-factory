
## Your part of this ticket

A planner divided this ticket into {n} parts. **You build part {id} only: {title}.** The other parts are being
built right now by other builders, each from the same unchanged repo as yours. You cannot see their work and
they cannot see yours. All parts are put together afterwards. The planner wrote a contract, not a design: read
the ticket and the code, and design and write your part yourself.

Scope: {scope}

Files you own (create or change only these; if your part truly cannot be finished without another file, change
it and name it under BLOCKERS):
{write}

Worth reading first:
{read}

What your part must provide (the other parts rely on these names and this behaviour exactly):
{provides}

Rules from the ticket that bind your part. Follow each one exactly and write a test for it where it can be tested:
{constraints}

Where each change goes. The planner has read the code. Open each place, check it is right, and make the change:
do not work the location out again from scratch. If a line is wrong, say so under BLOCKERS and use your judgement.
{where}

What the other parts will provide. It does not exist in your copy and will exist when the parts are put
together. Do not write it. Where your tests need it, use a stand-in:
{relies}

A stand-in must still work once the real module exists, because your tests will run again after the parts are put
together. Install it in both places Python can find it, with the monkeypatch fixture so it is removed afterwards:
`monkeypatch.setitem(sys.modules, "package.module", stub)` and `monkeypatch.setattr(package, "module", stub,
raising=False)`. In your code, import the other part's module, not names from it (`from ..pkg import module`, then
`module.func(...)`), so the stand-in and the real module are reached the same way.

The other parts (not yours; do not touch their files):
{others}

Test your own files only. A test that needs another part's real code cannot pass here; say so under TESTS.

When all parts are together: {integration}

Your part covers these acceptance criteria. Report ACCEPTANCE on these only:
{acceptance}
