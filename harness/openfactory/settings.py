"""The settings of a round: one typed object, read once, at the edge, and handed in.

A harness version file (../versions/<id>.json) is the source. Its `round_env` block still uses the old LAB_*
names, so old and new code read the same file. A switch for a feature that was not carried over must be off;
a version file that turns one on is refused, not half-obeyed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

# Features of the old harness that were not carried over (design note, 2026-11-26), and the value that means "off".
NOT_CARRIED = {"LAB_SPEC": "0", "LAB_INTEGRATE": "0", "LAB_SIDE_REVIEW": "0", "LAB_PART_REVIEW": "0",
               "LAB_FINDING_TESTS": "0", "LAB_ESCALATE": "0", "LAB_VERDICT_MEMORY": "0", "LAB_RETRY_NOTES": "0",
               "LAB_VERDICTS": "1"}


@dataclass(frozen=True)
class RoundSettings:
    review: bool = True             # reviewers and a fix before the first verdict              LAB_SUBVERIFY
    ci_at_gate: bool = True         # CI runs whenever the suite is green, not only after a pass   LAB_GATE_CI
    ci_after_pass: bool = True      # a pass is only a PASS with green CI                           LAB_CI
    ci_retry: bool = True           # a pass with red CI spends the one retry on the CI failure     LAB_CI_RETRY
    max_retries: int = 1            # the factory's rule is one                                     LAB_MAX_RETRIES
    review_split: str = "per-part"  # one reviewer's share per plan part, or "whole": one share      LAB_REVIEW_SPLIT
    reviewers_each: int = 1         # reviewers on each share, working apart                        LAB_REVIEWERS_EACH
    judges: int = 1                 # judges on each verdict; the change passes when most pass          LAB_JUDGES
    judge: str = "claude"           # which judge, by its name in bootstrap.JUDGES                        LAB_JUDGE
    keep_reasoning: bool = False    # a nudge hands the cut thinking back; a restart gets it       LAB_KEEP_REASONING
    build_nudge_s: int = 0          # a builder's first nudge after this many s (0: build's own)  LAB_BUILD_NUDGE_S
    build_first_edit_s: int = 0     # a builder with no edit by now is stopped (0: build's own)   LAB_BUILD_FIRST_EDIT_S

    @classmethod
    def from_env(cls, env: dict) -> "RoundSettings":
        switched_on = [name for name, off in NOT_CARRIED.items() if env.get(name, off) != off]
        if switched_on:
            raise ValueError("these switches are for features that were not carried over: "
                             + ", ".join(sorted(switched_on)))
        is_on = lambda name: env.get(name, "0") == "1"
        return cls(review=is_on("LAB_SUBVERIFY"),
                   ci_at_gate=is_on("LAB_GATE_CI"),
                   ci_after_pass=is_on("LAB_CI"),
                   ci_retry=is_on("LAB_CI_RETRY"),
                   max_retries=int(env.get("LAB_MAX_RETRIES", "1")),
                   review_split=env.get("LAB_REVIEW_SPLIT", "per-part"),
                   reviewers_each=int(env.get("LAB_REVIEWERS_EACH", "1")),
                   judges=int(env.get("LAB_JUDGES", "1")),
                   judge=env.get("LAB_JUDGE", "claude"),
                   keep_reasoning=is_on("LAB_KEEP_REASONING"),
                   build_nudge_s=int(env.get("LAB_BUILD_NUDGE_S", "0")),
                   build_first_edit_s=int(env.get("LAB_BUILD_FIRST_EDIT_S", "0")))

    @classmethod
    def from_version(cls, version_file: Path) -> "RoundSettings":
        return cls.from_env(json.loads(Path(version_file).read_text())["round_env"])
