"""openfactory: the open-weight factory harness, in three rings. Code in a ring uses only the rings inside it.

    domain/     records and rules. Plain data and pure functions. No files, no network, no subprocess.
    ports.py    what the stages need from the outside world, as small interfaces.
    adapters/   the only code that touches the world. Each adapter implements one port.

The stages and the round (the middle ring) are not moved here yet: they still live in ../parts/.
Design: ../../docs/design/2026-11-26-harness-ports-and-records.md. Map of the old code: ../FLOW.md.
"""
