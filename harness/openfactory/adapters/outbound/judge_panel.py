"""Several judges standing behind the one Judge port. Each is asked in turn about the same case and never sees
another's answer; the panel's verdict is the rule in domain/judging.py (most pass).

The round does not know a panel from one judge. The judges need not be alike: any mix of Judge adapters works.
"""
from __future__ import annotations

from typing import Sequence

from ...domain.judging import panel_verdict
from ...domain.records import JudgeCase, Verdict
from ...ports import Judge


class JudgePanel:
    def __init__(self, judges: Sequence[Judge]):
        if not judges:
            raise ValueError("a panel needs at least one judge")
        self.judges = tuple(judges)

    def judge(self, case: JudgeCase) -> Verdict:
        return panel_verdict([one.judge(case) for one in self.judges])
